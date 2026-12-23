from datetime import date, timedelta
from decimal import Decimal

from support import BASE, api, create_employee, employee_body, pay_body, status_body

from app.employees import EmployeeDetail


def test_employee_directory_pages_by_ctc_with_nulls_last(client, configured):
    refs, revision = configured
    first = create_employee(client, refs, revision, code="0001")
    tied = create_employee(client, refs, first["data_revision"], code="0002")
    highest = create_employee(client, refs, tied["data_revision"], code="0003", base="200000")
    create_employee(client, refs, highest["data_revision"], code="0004", pay=False)
    query = "/employees?sort=ctc&order=desc&page_size=2"
    page_one = api(client, "GET", query)
    page_two = api(client, "GET", query + "&page=2")
    expected = ["0003", *(e["employee_code"] for e in sorted((first, tied), key=lambda e: e["id"])), "0004"]
    assert page_one["total"] == page_two["total"] == 4
    assert [e["employee_code"] for e in page_one["items"] + page_two["items"]] == expected
    assert page_two["items"][-1]["amount_inr"] is None


def test_directory_search_sort_and_filters(client, configured):
    refs, revision = configured
    first = create_employee(client, refs, revision, code="A-100")
    create_employee(client, refs, first["data_revision"], code="B_200", country="US")
    assert api(client, "GET", "/employees?q=a-1")["total"] == 1
    assert api(client, "GET", "/employees?q=_")["total"] == 1  # Wildcards are matched literally.
    assert api(client, "GET", "/employees?country=US")["items"][0]["employee_code"] == "B_200"
    codes = [e["employee_code"] for e in api(client, "GET", "/employees?sort=employee_code&order=desc")["items"]]
    assert codes == ["B_200", "A-100"]
    future = (date.today() + timedelta(days=1)).isoformat()
    assert api(client, "GET", f"/employees?as_of={future}", expected=422)["error"]["code"] == "FUTURE_DATE"


def test_create_employee_rejections(client, configured):
    refs, revision = configured
    created = create_employee(client, refs, revision)
    current = created["data_revision"]

    def code_of(body, status):
        return api(client, "POST", "/employees", body, status)["error"]["code"]

    assert code_of(employee_body(refs, revision, code="0002"), 409) == "STALE_REVISION"
    assert code_of(employee_body(refs, current), 409) == "DUPLICATE_EMPLOYEE"
    unknown_grade = {**employee_body(refs, current, code="0003"), "grade_id": "missing"}
    assert code_of(unknown_grade, 422) == "INVALID_REFERENCE"
    future = (date.today() + timedelta(days=1)).isoformat()
    assert code_of(employee_body(refs, current, code="0004", joining=future), 422) == "FUTURE_DATE"
    assert api(client, "GET", "/employees")["total"] == 1


def test_identity_edit_records_changes_only(client, configured):
    refs, revision = configured
    employee = create_employee(client, refs, revision)
    path = f"/employees/{employee['id']}"
    body = {"expected_data_revision": employee["data_revision"], "full_name": "Avery Renamed", "reason": "Name change"}
    edited = api(client, "PATCH", path, {**body, "work_email": "avery@example.test"})
    assert edited["full_name"] == "Avery Renamed" and edited["work_email"] == "avery@example.test"
    unchanged = api(client, "PATCH", path, {**body, "expected_data_revision": edited["data_revision"]})
    assert unchanged["full_name"] == "Avery Renamed"
    updates = api(client, "GET", f"/audit-events?entity_id={employee['id']}&action=update")
    assert updates["total"] == 1
    invalid = {**body, "expected_data_revision": unchanged["data_revision"], "work_email": "no-at"}
    assert api(client, "PATCH", path, invalid, 422)["error"]["code"] == "INVALID_EMAIL"
    api(client, "PATCH", "/employees/missing", {**body, "expected_data_revision": unchanged["data_revision"]}, 404)


def test_history_as_of_and_correction(client, configured):
    refs, rev = configured
    e = create_employee(client, refs, rev)
    path = f"/employees/{e['id']}/compensation"
    p = api(client, "POST", path, pay_body(e["data_revision"]), 201)
    assert api(client, "POST", path, pay_body(p["data_revision"]), 409)["error"]["code"] == "DATE_CONFLICT"
    wrong_target = pay_body(p["data_revision"], operation="correction", corrected_version_id=e["id"])
    assert api(client, "POST", path, wrong_target, 409)["error"]["code"] == "CORRECTION_CONFLICT"
    corrected = api(
        client,
        "POST",
        path,
        pay_body(p["data_revision"], operation="correction", corrected_version_id=p["id"], base_amount="160000"),
        201,
    )
    assert corrected["revision_no"] == 2
    assert corrected["annualized"]["ctc"] == "190000.0000"
    old = api(client, "GET", f"/employees/{e['id']}?as_of=2024-12-31")
    assert Decimal(old["resolved"]["amount_inr"]) == 130000
    current = api(client, "GET", f"/employees/{e['id']}?as_of=2025-01-02")
    assert Decimal(current["resolved"]["amount_inr"]) == 190000
    history = api(client, "GET", f"/employees/{e['id']}/compensation")
    assert history["total"] == 3
    assert [item["revision_no"] for item in history["items"]] == [2, 1, 1]
    recent = api(client, "GET", "/analytics/recent-compensation")
    assert [row["employee_id"] for row in recent] == [e["id"]] * 3
    assert recent[0]["full_name"] == "Avery Test" and recent[0]["employee_code"] == "0001"
    assert recent[0]["action"] == "correction" and recent[0]["effective_date"] == "2025-01-01"
    assert [Decimal(row["annual_ctc"]) for row in recent] == [190000, 180000, 130000]
    stale = client.patch(
        BASE + f"/employees/{e['id']}", json={"expected_data_revision": rev, "full_name": "new", "reason": "Edit"}
    )
    assert stale.status_code == 409


def test_compensation_validation(client, configured):
    refs, rev = configured
    e = create_employee(client, refs, rev)
    path = f"/employees/{e['id']}/compensation"
    revision = e["data_revision"]
    assert api(client, "POST", path, pay_body(revision, base_amount="0"), 422)["error"]["code"] == "INVALID_BASE"
    before_joining = pay_body(revision, effective_date="2023-12-31")
    assert api(client, "POST", path, before_joining, 422)["error"]["code"] == "BEFORE_JOINING_DATE"
    bad_amount = api(client, "POST", path, pay_body(revision, base_amount="1.23456"), 422)
    assert bad_amount["error"]["code"] == "INVALID_REQUEST"
    monthly = api(client, "POST", path, pay_body(revision, frequency="monthly", base_amount="10000"), 201)
    assert Decimal(monthly["annualized"]["base"]) == 120000


def test_transfer_archive_and_restore(client, configured):
    refs, rev = configured
    e = create_employee(client, refs, rev)
    a = api(
        client,
        "POST",
        f"/employees/{e['id']}/assignments",
        {
            "expected_data_revision": e["data_revision"],
            "effective_date": "2025-01-01",
            "country": "IN",
            "department_id": refs["OPS"],
            "grade_id": refs["G1"],
            "job_title_id": refs["DEV"],
            "reason": "Transfer",
        },
        201,
    )
    assert api(client, "GET", f"/employees/{e['id']}/assignments")["total"] == 2
    archived = api(
        client, "POST", f"/employees/{e['id']}/statuses", status_body(a["data_revision"], "archived", "2025-06-01"), 201
    )
    assert api(client, "GET", "/employees")["total"] == 0
    assert api(client, "GET", "/employees?status=archived")["total"] == 1
    during = pay_body(archived["data_revision"], effective_date="2025-07-01")
    inactive = api(client, "POST", f"/employees/{e['id']}/compensation", during, 422)
    assert inactive["error"]["code"] == "INACTIVE_EMPLOYEE"
    restored = api(
        client,
        "POST",
        f"/employees/{e['id']}/statuses",
        status_body(archived["data_revision"], "active", "2026-01-01", "Returned"),
        201,
    )
    assert [s["status"] for s in api(client, "GET", f"/employees/{e['id']}/statuses")["items"]] == [
        "active",
        "archived",
        "active",
    ]
    report = api(
        client,
        "POST",
        "/analytics/query",
        {"time": {"mode": "snapshot", "as_of": "2024-12-31"}, "group_by": "department"},
    )
    assert report["groups"][0]["key"] == refs["ENG"]
    assert report["groups"][0]["label"] == "Engineering"
    assert Decimal(report["groups"][0]["total"]) == 130000
    today = api(client, "POST", "/analytics/query", {"group_by": "department"})
    assert today["groups"][0]["key"] == refs["OPS"]
    assert today["data_revision"] == restored["data_revision"]
    drill = api(
        client,
        "POST",
        "/analytics/employees",
        {"filters": {"department_ids": [refs["OPS"]]}, "expected_data_revision": today["data_revision"]},
    )
    assert drill["total"] == 1
    assert Decimal(drill["items"][0]["amount_inr"]) == Decimal(today["groups"][0]["total"])


def band(refs, revision, **overrides):
    return {
        "expected_data_revision": revision,
        "country": "IN",
        "grade_id": refs["G1"],
        "effective_date": "2024-01-01",
        "comparison_basis": "base",
        "minimum": "100000",
        "midpoint": "150000",
        "maximum": "200000",
        "reason": "Test",
        **overrides,
    }


def test_band_boundaries_listing_and_validation(client, configured):
    refs, rev = configured
    e = create_employee(client, refs, rev)
    created = api(client, "POST", "/salary-bands", band(refs, e["data_revision"]), 201)
    revision = created["data_revision"]
    report = api(client, "POST", "/analytics/query", {"metrics": ["total", "band_counts", "compa_ratio"]})
    assert Decimal(report["groups"][0]["total"]) == 130000
    assert report["groups"][0]["band_counts"]["within"] == 1
    assert Decimal(report["groups"][0]["compa_ratio"]).quantize(Decimal("0.0001")) == Decimal("0.6667")
    [cell] = api(client, "GET", "/salary-bands")["cells"]
    assert (cell["band_id"], cell["version"]["midpoint"], cell["within"]) == (created["id"], "150000.0000", 1)
    assert api(client, "GET", "/salary-bands?as_of=2023-12-31")["cells"] == []  # Not yet effective.
    assert api(client, "GET", f"/salary-bands/{created['id']}/versions")["total"] == 1
    api(client, "GET", "/salary-bands/missing/versions", expected=404)

    assert api(client, "POST", "/salary-bands", band(refs, revision), 409)["error"]["code"] == "DUPLICATE_BAND"
    inverted = band(refs, revision, job_title_id=refs["DEV"], minimum="300000")
    assert api(client, "POST", "/salary-bands", inverted, 422)["error"]["code"] == "INVALID_BAND"
    unknown_title = band(refs, revision, job_title_id="missing")
    assert api(client, "POST", "/salary-bands", unknown_title, 422)["error"]["code"] == "INVALID_REFERENCE"


def test_salary_band_title_override_and_retirement(client, configured):
    refs, rev = configured
    e = create_employee(client, refs, rev)
    default = api(
        client,
        "POST",
        "/salary-bands",
        band(refs, e["data_revision"], minimum="90000", midpoint="120000", maximum="150000"),
        201,
    )
    override = api(
        client,
        "POST",
        "/salary-bands",
        band(
            refs,
            default["data_revision"],
            job_title_id=refs["DEV"],
            minimum="150000",
            midpoint="180000",
            maximum="200000",
        ),
        201,
    )
    before = api(client, "GET", f"/employees/{e['id']}?as_of=2024-12-31")
    assert before["resolved"]["band_position"] == "below"
    assert before["salary_band"]["band_id"] == override["id"]
    assert Decimal(before["salary_band"]["midpoint"]) == 180000
    listed = api(client, "GET", "/employees?as_of=2024-12-31")["items"][0]
    assert listed["band_position"] == "below"
    assert listed["band_range"]["comparison_basis"] == "base"
    assert Decimal(listed["band_range"]["minimum"]) == 150000
    assert Decimal(listed["band_range"]["maximum"]) == 200000
    query = "/employees?as_of=2024-12-31&page_size=1&band_position="
    assert api(client, "GET", query + "below")["total"] == 1
    assert api(client, "GET", query + "within")["total"] == 0
    filtered_report = {
        "time": {"mode": "snapshot", "as_of": "2024-12-31"},
        "filters": {"band_position": "below"},
        "metrics": ["headcount", "band_counts"],
    }
    snapshot = api(client, "POST", "/analytics/query", filtered_report)
    assert snapshot["groups"][0]["band_counts"]["below"] == 1
    assert api(client, "POST", "/analytics/employees", filtered_report)["total"] == 1
    filtered_report["filters"]["band_position"] = "within"
    assert api(client, "POST", "/analytics/query", filtered_report)["groups"][0]["headcount"] == 0
    assert api(client, "POST", "/analytics/employees", filtered_report)["total"] == 0
    drill = api(
        client,
        "POST",
        "/analytics/employees",
        {"time": {"mode": "snapshot", "as_of": "2024-12-31"}, "exceptions_only": True, "sort_by": "band_gap"},
    )
    assert drill["total"] == 1 and Decimal(drill["items"][0]["band_gap"]) == 50000
    api(
        client,
        "POST",
        f"/salary-bands/{override['id']}/versions",
        {
            "expected_data_revision": override["data_revision"],
            "effective_date": "2025-01-01",
            "comparison_basis": "base",
            "minimum": "150000",
            "midpoint": "180000",
            "maximum": "200000",
            "active": False,
            "reason": "Retired",
        },
        201,
    )
    after = api(client, "GET", f"/employees/{e['id']}?as_of=2025-01-02")
    assert after["resolved"]["band_position"] == "within"
    assert after["salary_band"]["band_id"] == default["id"]
    assert Decimal(after["salary_band"]["midpoint"]) == 120000
    listed = api(client, "GET", "/employees?as_of=2025-01-02")["items"][0]
    assert listed["band_position"] == "within"
    assert Decimal(listed["band_range"]["minimum"]) == 90000


def test_employee_detail_matches_the_response_contract(client, configured):
    refs, rev = configured
    employee = create_employee(client, refs, rev)
    detail = api(client, "GET", f"/employees/{employee['id']}")
    parsed = EmployeeDetail.model_validate(detail)
    assert parsed.resolved.amount_inr is not None and parsed.compensation.frequency == "annual"
    assert detail["salary_band"] is None
    assert api(client, "GET", "/employees/missing", expected=404)["error"]["code"] == "NOT_FOUND"


def test_same_day_restore_corrects_the_archive(client, configured):
    refs, revision = configured
    e = create_employee(client, refs, revision)
    statuses = f"/employees/{e['id']}/statuses"
    archived = api(client, "POST", statuses, status_body(e["data_revision"], "archived", "2025-06-01"), 201)
    # A second change on the same date must say which version it replaces.
    again = api(client, "POST", statuses, status_body(archived["data_revision"], "active", "2025-06-01"), 409)
    assert again["error"]["code"] == "DATE_CONFLICT"
    restored = api(
        client,
        "POST",
        statuses,
        {
            **status_body(archived["data_revision"], "active", "2025-06-01", "Archived by mistake"),
            "operation": "correction",
            "corrected_version_id": archived["id"],
        },
        201,
    )
    assert restored["revision_no"] == 2
    assert [s["status"] for s in api(client, "GET", statuses)["items"]] == ["active", "archived", "active"]
    assert api(client, "GET", "/employees")["total"] == 1


def test_salary_eligibility_follows_the_status_on_the_effective_date(client, configured):
    refs, revision = configured
    e = create_employee(client, refs, revision, joining="2024-01-01")
    statuses, pay = f"/employees/{e['id']}/statuses", f"/employees/{e['id']}/compensation"
    left = api(client, "POST", statuses, status_body(e["data_revision"], "archived", "2025-06-01"), 201)
    back = api(client, "POST", statuses, status_body(left["data_revision"], "active", "2026-01-01", "Returned"), 201)
    # Restored now, but archived on the revision's date.
    while_away = pay_body(back["data_revision"], effective_date="2025-09-01")
    assert api(client, "POST", pay, while_away, 422)["error"]["code"] == "INACTIVE_EMPLOYEE"
    # Archived today, but active on the revision's date.
    today = date.today().isoformat()
    gone = api(client, "POST", statuses, status_body(back["data_revision"], "archived", today), 201)
    api(client, "POST", pay, pay_body(gone["data_revision"], effective_date="2025-03-01"), 201)
