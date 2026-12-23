"""Archiving reference data: employees still assigned must be moved first, and history is kept."""

from support import api, create_employee, csv, preview, preview_and_import, status_body


def archive(client, refs, revision, key="ENG", expected=200, **body):
    return api(
        client,
        "POST",
        f"/reference-data/departments/{refs[key]}/archive",
        {"expected_data_revision": revision, **body},
        expected,
    )


def department(client, employee_id, as_of=None):
    query = f"?as_of={as_of}" if as_of else ""
    return api(client, "GET", f"/employees/{employee_id}{query}")["resolved"]["department_id"]


def test_archiving_requires_moving_assigned_employees(client, configured):
    refs, revision = configured
    first = create_employee(client, refs, revision, code="0001")
    second = create_employee(client, refs, first["data_revision"], code="0002")

    in_use = archive(client, refs, second["data_revision"], expected=409)
    assert in_use["error"]["code"] == "REFERENCE_IN_USE"
    patch = {"expected_data_revision": second["data_revision"], "active": False}
    blocked = api(client, "PATCH", f"/reference-data/departments/{refs['ENG']}", patch, 409)
    assert blocked["error"]["code"] == "REFERENCE_IN_USE"
    same = archive(client, refs, second["data_revision"], expected=422, move_to=refs["ENG"])
    assert same["error"]["code"] == "INVALID_MOVE"

    archived = archive(
        client, refs, second["data_revision"], move_to=refs["OPS"], effective_date="2025-01-01", reason="Merged"
    )
    assert archived["active"] is False and archived["moved_employees"] == 2
    for employee in (first, second):
        assert department(client, employee["id"]) == refs["OPS"]
        assert department(client, employee["id"], as_of="2024-06-01") == refs["ENG"]  # History is kept.
        [moved, original] = api(client, "GET", f"/employees/{employee['id']}/assignments")["items"]
        assert (moved["reason"], moved["revision_no"], original["department_id"]) == ("Merged", 1, refs["ENG"])
    assert api(client, "GET", "/audit-events?entity_type=assignment&action=revision")["total"] >= 2
    again = archive(client, refs, archived["data_revision"], expected=409)
    assert again["error"]["code"] == "ALREADY_ARCHIVED"


def test_a_move_on_the_assignment_date_corrects_it(client, configured):
    refs, revision = configured
    employee = create_employee(client, refs, revision, joining="2024-01-01")
    archived = archive(client, refs, employee["data_revision"], move_to=refs["OPS"], effective_date="2024-01-01")
    [corrected, original] = api(client, "GET", f"/employees/{employee['id']}/assignments")["items"]
    assert (corrected["revision_no"], corrected["department_id"]) == (2, refs["OPS"])
    assert original["department_id"] == refs["ENG"]
    assert archived["moved_employees"] == 1


def test_an_unused_entry_is_archived_without_a_move(client, configured):
    refs, revision = configured
    archived = archive(client, refs, revision, key="OPS")
    assert archived["active"] is False and archived["moved_employees"] == 0


def test_employees_may_keep_but_not_join_an_archived_entry(client, configured):
    refs, revision = configured
    leaver = create_employee(client, refs, revision, code="0001")
    statuses = f"/employees/{leaver['id']}/statuses"
    left = api(client, "POST", statuses, status_body(leaver["data_revision"], "archived", "2024-06-01"), 201)
    stayer = create_employee(client, refs, left["data_revision"], code="0002")
    archived = archive(client, refs, stayer["data_revision"], move_to=refs["OPS"], effective_date="2025-01-01")
    assert archived["moved_employees"] == 1  # Only active employees are moved.
    assert department(client, leaver["id"]) == refs["ENG"]

    # The returning employee keeps the archived department while other details change.
    back = api(client, "POST", statuses, status_body(archived["data_revision"], "active", "2025-02-01"), 201)
    change = {
        "expected_data_revision": back["data_revision"],
        "effective_date": "2025-03-01",
        "reason": "New role",
        "country": "US",
        "department_id": refs["ENG"],
        "job_title_id": refs["DEV"],
        "grade_id": refs["G1"],
    }
    kept = api(client, "POST", f"/employees/{leaver['id']}/assignments", change, 201)
    # Nobody can be moved into it.
    join = {**change, "expected_data_revision": kept["data_revision"], "effective_date": "2025-04-01"}
    stayer_url = f"/employees/{stayer['id']}/assignments"
    assert api(client, "POST", stayer_url, join, 422)["error"]["code"] == "INVALID_REFERENCE"


def test_imports_may_keep_but_not_assign_an_archived_entry(client, configured):
    refs, revision = configured
    employee = create_employee(client, refs, revision, code="0001")
    statuses = f"/employees/{employee['id']}/statuses"
    left = api(client, "POST", statuses, status_body(employee["data_revision"], "archived", "2024-06-01"), 201)
    archive(client, refs, left["data_revision"])

    # Re-importing the current department is fine; moving someone into it is not.
    preview_and_import(client, csv("Employee ID,Full Name,Department\n0001,Avery Renamed,Engineering\n"))
    new_hire = csv(
        "Employee ID,Full Name,Joining Date,Country,Department,Job Title,Grade\n"
        "0002,Riley,2025-01-01,IN,Engineering,Developer,G1\n"
    )
    [error] = preview(client, new_hire)["errors"]
    assert (error["column"], error["message"]) == ("Department", "Engineering is archived.")
