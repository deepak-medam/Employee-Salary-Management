from decimal import Decimal
from io import BytesIO
from pathlib import Path

from openpyxl import load_workbook
from support import BASE, api, create_employee, csv, import_file, preview, preview_and_import, status_body

EXAMPLES = Path(__file__).parents[3] / "examples"
PAY_HEADERS = "Base Salary,Fixed Allowance,Annual Variable,Employer Contributions,Annual Benefits,Annual Equity"
NEW_HIRES = (
    f"Employee ID,Full Name,Joining Date,Country,Division,Job Title,Grade,{PAY_HEADERS},Office\n"
    "00001,Avery,2025-01-01,IN,Engineering,Developer,G1,100000,10000,10000,10000,0,0,Pune\n"
    "00002,Taylor,2025-02-01,IN,Field Sales,Developer,G1,200000,0,0,0,0,0,\n"
)


def employee_by_code(client, code, as_of=None):
    [row] = api(client, "GET", f"/employees?q={code}&status=active&status=archived")["items"]
    return api(client, "GET", f"/employees/{row['id']}" + (f"?as_of={as_of}" if as_of else ""))


def test_template_lists_the_import_columns(client):
    result = client.get(BASE + "/imports/template")
    assert result.status_code == 200
    assert result.headers["content-disposition"] == 'attachment; filename="employee-import-template.xlsx"'
    [headers] = list(load_workbook(BytesIO(result.content)).active.values)
    assert headers[:3] == ("Employee ID", "Full Name", "Work Email") and "Base Salary" in headers


def test_new_employees_are_previewed_then_imported(client, configured):
    _, revision = configured
    result = preview(client, csv(NEW_HIRES))
    assert result["row_count"] == 2 and result["created_employees"] == 2 and result["errors"] == []
    assert result["data_revision"] == revision and result["imported_before"] is False
    assert result["new_references"] == ["Department: Field Sales"]  # Engineering, Developer and G1 exist.
    columns = {c["header"]: c["field"] for c in result["columns"]}
    assert columns["Division"] == "Department" and columns["Office"] is None
    assert api(client, "GET", "/employees")["total"] == 0  # Preview writes nothing.

    record = import_file(client, csv(NEW_HIRES), revision)
    assert (record["row_count"], record["created_employees"], record["updated_employees"]) == (2, 2, 0)
    assert record["data_revision"] == revision + 1
    avery = employee_by_code(client, "00001")
    assert avery["custom_fields"] == {"Office": "Pune"}
    assert avery["resolved"]["status"] == "active"
    assert Decimal(avery["resolved"]["amount_inr"]) == 130000
    assert avery["compensation"]["effective_date"] == "2025-01-01"
    assert "Field Sales" in {d["name"] for d in api(client, "GET", "/reference-data")["departments"]}
    [listed] = api(client, "GET", "/imports")["items"]
    assert listed["id"] == record["id"] and listed["source_name"] == "people.csv"
    events = api(client, "GET", f"/audit-events?import_batch_id={record['id']}&page_size=100")
    assert events["total"] == 1 + 2 * 4  # New department, then employee + three versions each.

    again = preview(client, csv(NEW_HIRES))
    assert again["imported_before"] is True
    assert (again["created_employees"], again["updated_employees"], again["unchanged_employees"]) == (0, 0, 2)


def test_updates_change_only_what_the_file_changes(client, configured):
    refs, revision = configured
    employee = create_employee(client, refs, revision)
    data = csv(
        "Staff ID,Name,Email,Effective Date,Department,Base Salary,Status,Cost centre,Reason\n"
        "0001,Avery Renamed,avery@example.test,2025-06-01,Operations,150000,,ENG-1,Mid-year review\n"
    )
    result = preview(client, data)
    assert result["updated_employees"] == 1 and result["errors"] == []
    import_file(client, data, result["data_revision"])

    detail = employee_by_code(client, "0001", as_of="2025-06-02")
    assert detail["full_name"] == "Avery Renamed" and detail["work_email"] == "avery@example.test"
    assert detail["custom_fields"] == {"Cost centre": "ENG-1"}
    assert detail["resolved"]["department_id"] == refs["OPS"]
    assert detail["resolved"]["grade_id"] == refs["G1"]  # Blank cells keep current values.
    pay = detail["compensation"]
    assert Decimal(pay["base_amount"]) == 150000 and Decimal(pay["fixed_allowance_amount"]) == 10000
    assert pay["reason"] == "Mid-year review"
    before = employee_by_code(client, "0001", as_of="2025-05-31")
    assert Decimal(before["resolved"]["amount_inr"]) == 130000  # History is preserved.
    assert api(client, "GET", f"/employees/{employee['id']}/compensation")["total"] == 2


def test_one_file_can_create_an_employee_and_load_their_history(client, configured):
    data = csv(
        f"Employee ID,Full Name,Joining Date,Effective Date,Country,Department,Job Title,Grade,Status,{PAY_HEADERS}\n"
        "H1,Harper,2024-01-01,,IN,Engineering,Developer,G1,,100000,0,0,0,0,0\n"
        "H1,,,2024-07-01,,,,,,120000,,,,,\n"
        "H1,,,2025-03-01,,,,,archived,,,,,,\n"
        "H1,,,2025-01-01,,,,,active,130000,,,,,\n"
        "H1,,,2025-05-01,,,,,active,150000,,,,,\n"
        "H1,,,2025-06-01,,,,,,160000,,,,,\n"
    )
    record = preview_and_import(client, data)
    assert record["created_employees"] == 1
    assert Decimal(employee_by_code(client, "H1", "2024-06-30")["resolved"]["amount_inr"]) == 100000
    assert Decimal(employee_by_code(client, "H1", "2024-07-01")["resolved"]["amount_inr"]) == 120000
    assert Decimal(employee_by_code(client, "H1", "2025-01-01")["resolved"]["amount_inr"]) == 130000
    assert employee_by_code(client, "H1", "2025-03-01")["resolved"]["status"] == "archived"
    current = employee_by_code(client, "H1")["resolved"]
    assert current["status"] == "active" and Decimal(current["amount_inr"]) == 160000


def test_bulk_salary_changes_use_status_on_the_effective_date(client, configured):
    refs, revision = configured
    employee = create_employee(client, refs, revision)
    statuses = f"/employees/{employee['id']}/statuses"
    archived = api(client, "POST", statuses, status_body(employee["data_revision"], "archived", "2025-02-01"), 201)
    historical_pay = csv("Employee ID,Effective Date,Base Salary\n0001,2025-01-01,150000\n")
    record = preview_and_import(client, historical_pay)
    assert record["updated_employees"] == 1 and record["data_revision"] == archived["data_revision"] + 1

    restored = api(client, "POST", statuses, status_body(record["data_revision"], "active", "2025-06-01"), 201)
    inactive_pay = csv("Employee ID,Effective Date,Base Salary\n0001,2025-03-01,160000\n")
    [error] = preview(client, inactive_pay)["errors"]
    assert error["row"] == 2 and "not active on this date" in error["message"]
    rejected = import_file(client, inactive_pay, restored["data_revision"], expected=422)
    assert rejected["error"]["code"] == "IMPORT_INVALID"
    assert employee_by_code(client, "0001")["compensation"]["effective_date"] == "2025-01-01"


def test_any_invalid_row_blocks_the_whole_import(client, configured):
    refs, revision = configured
    create_employee(client, refs, revision)
    data = csv(
        f"Employee ID,Full Name,Joining Date,Effective Date,Country,Department,Job Title,Grade,{PAY_HEADERS}\n"
        "N1,New Person,2025-01-01,,IN,Engineering,Developer,G1,100000,0,0,0,0,0\n"  # Valid.
        "N2,Missing Grade,2025-01-01,,IN,Engineering,Developer,,100000,0,0,0,0,0\n"
        "N3,Wrong Date,2025-01-01,2025-02-01,IN,Engineering,Developer,G1,,,,,,\n"
        "N4,Bad Pay,2025-01-01,,IN,Engineering,Developer,G1,100000,,,,,\n"
        "N5,Bad Country,2025-01-01,,ZZ,Engineering,Developer,G1,,,,,,\n"
        "0001,,2023-01-01,,,,,,,,,,,\n"  # Joining date of an existing employee.
        "0001,,,,,,,,200000,,,,,\n"  # Salary change without an effective date.
        "0001,,,2023-06-01,,,,,200000,,,,,\n"  # Before the current salary.
    )
    result = preview(client, data)
    assert result["created_employees"] == 1
    assert [(e["row"], e["column"]) for e in result["errors"]] == [
        (3, "Grade"),
        (4, "Effective Date"),
        (5, "Fixed Allowance"),
        (6, "Country"),
        (7, "Joining Date"),
        (8, "Effective Date"),
        (9, "Effective Date"),
    ]
    assert "Grade" in result["errors"][0]["message"]
    rejected = import_file(client, data, result["data_revision"], expected=422)
    assert rejected["error"]["code"] == "IMPORT_INVALID"
    assert api(client, "GET", "/employees")["total"] == 1  # Nothing from the file was written.
    assert api(client, "GET", "/imports")["total"] == 0


def test_import_rejects_stale_data_and_bad_files(client, configured):
    _, revision = configured
    stale = import_file(client, csv(NEW_HIRES), revision - 1, expected=409)
    assert stale["error"]["code"] == "STALE_REVISION"
    assert preview(client, b"123", "legacy.xls", expected=415)["error"]["code"] == "UNSUPPORTED_FILE"
    assert preview(client, csv("Name\nAvery\n"), expected=422)["error"]["code"] == "MISSING_EMPLOYEE_ID"
    duplicate = preview(client, csv("Employee ID,Name,Full Name\n1,a,b\n"), expected=422)
    assert duplicate["error"]["code"] == "DUPLICATE_COLUMN"
    usd = preview(client, csv("Employee ID,Currency,Base Salary\n1,USD,10\n"))
    assert usd["errors"][0]["column"] == "Currency"


def test_example_workbook_with_10000_employees(client):
    blob = (EXAMPLES / "synthetic-employees-10000.xlsx").read_bytes()
    record = preview_and_import(client, blob, "synthetic-employees-10000.xlsx")
    assert record["created_employees"] == 10000
    report = api(client, "POST", "/analytics/query", {"group_by": "department", "metrics": ["headcount", "total"]})
    assert sum(group["headcount"] for group in report["groups"]) == 10000


def test_errors_can_be_corrected_or_skipped_in_the_preview(client, configured):
    data = csv(
        f"Employee ID,Full Name,Joining Date,Country,Department,Job Title,{PAY_HEADERS}\n"
        "C1,Casey,2025-01-01,IN,Engineering,Developer,100000,0,0,0,0,0\n"  # No Grade column at all.
        "C2,Drew,2025-01-01,IN,Engineering,Developer,lots,0,0,0,0,0\n"
        "C3,Eden,2025-13-01,IN,Engineering,Developer,100000,0,0,0,0,0\n"
    )
    errors = preview(client, data)["errors"]
    assert [(e["row"], e["column"], e["value"]) for e in errors] == [
        (2, "Grade", None),
        (3, "Base Salary", "lots"),
        (4, "Joining Date", "2025-13-01"),
    ]

    fixes = {"cells": {"2": {"Grade": "G1"}, "3": {"Grade": "G1", "Base Salary": "90000"}}, "skip": [4]}
    result = preview(client, data, corrections=fixes)
    assert result["errors"] == []
    assert (result["row_count"], result["skipped_rows"], result["created_employees"]) == (2, 1, 2)
    record = preview_and_import(client, data, corrections=fixes)
    assert record["row_count"] == 2
    [row] = api(client, "GET", "/employees?q=C2")["items"]
    assert row["annualized"]["base"] == "90000.0000"
    assert api(client, "GET", "/employees?q=C3")["total"] == 0

    # Corrections are checked like the file itself.
    unknown = preview(client, data, expected=422, corrections={"cells": {"2": {"Shoe size": "9"}}})
    assert unknown["error"]["code"] == "UNKNOWN_COLUMN"
    form = {"corrections": "not json"}
    bad = api(client, "POST", "/imports/preview", expected=422, files={"file": ("p.csv", data)}, data=form)
    assert bad["error"]["code"] == "INVALID_CORRECTIONS"


def test_an_overlong_employee_id_is_a_correctable_row_error(client, configured):
    long_id = "X" * 101
    data = csv(
        "Employee ID,Full Name,Joining Date,Country,Department,Job Title,Grade\n"
        f"{long_id},Avery,2025-01-01,IN,Engineering,Developer,G1\n"
        "L2,Blake,2025-01-01,IN,Engineering,Developer,G1\n"
    )
    [error] = preview(client, data)["errors"]
    assert (error["row"], error["column"], error["value"]) == (2, "Employee ID", long_id)
    fixed = preview(client, data, corrections={"cells": {"2": {"Employee ID": "L1"}}})
    assert fixed["errors"] == [] and fixed["created_employees"] == 2


def test_new_grades_are_levelled_in_natural_order(client, configured):
    data = csv(
        "Employee ID,Full Name,Joining Date,Country,Department,Job Title,Grade\n"
        "N1,Avery,2025-01-01,IN,Engineering,Developer,Grade 10\n"
        "N2,Blake,2025-01-01,IN,Engineering,Developer,Grade 2\n"
    )
    preview_and_import(client, data)
    grades = api(client, "GET", "/reference-data")["job_grades"]
    assert [(g["name"], g["level"]) for g in grades] == [("Grade 1", 1), ("Grade 2", 2), ("Grade 10", 3)]
