from support import BASE, HR_EMAIL, PASSWORD, api, create_employee


def test_session_reflects_the_signed_in_user(client):
    user = api(client, "GET", "/auth/session")
    assert user["email"] == HR_EMAIL and user["role"] == "hr_manager"
    assert user["csrf_token"] == client.headers["X-CSRF-Token"]


def test_auth_csrf_logout(client):
    token = client.headers.pop("X-CSRF-Token")
    body = {"expected_data_revision": 0, "code": "OPS", "name": "Operations"}
    assert client.post(BASE + "/reference-data/departments", json=body).status_code == 403
    client.headers["X-CSRF-Token"] = "wrong"
    assert client.post(BASE + "/reference-data/departments", json=body).status_code == 403
    client.headers["X-CSRF-Token"] = token
    assert client.post(BASE + "/auth/logout").status_code == 204
    assert client.get(BASE + "/employees").status_code == 401
    assert client.get(BASE + "/auth/session").status_code == 401


def test_invalid_login(client):
    for credentials in (
        {"email": HR_EMAIL, "password": "incorrect"},
        {"email": "nobody@example.test", "password": "x"},
    ):
        result = client.post(BASE + "/auth/login", json=credentials)
        assert result.status_code == 401 and result.json()["error"]["code"] == "INVALID_CREDENTIALS"


def test_login_is_rate_limited_even_for_the_right_password(client):
    for _ in range(10):
        assert client.post(BASE + "/auth/login", json={"email": HR_EMAIL, "password": "wrong"}).status_code == 401
    blocked = client.post(BASE + "/auth/login", json={"email": HR_EMAIL.upper(), "password": PASSWORD})
    assert blocked.status_code == 429 and blocked.json()["error"]["code"] == "LOGIN_RATE_LIMIT"


def test_reference_data_lifecycle(client, configured):
    refs, revision = configured
    listed = api(client, "GET", "/reference-data")
    assert [d["code"] for d in listed["departments"]] == ["ENG", "OPS"]
    assert {c["code"] for c in listed["countries"]} >= {"IN", "US"}
    assert listed["data_revision"] == revision

    renamed = api(
        client,
        "PATCH",
        f"/reference-data/departments/{refs['OPS']}",
        {"expected_data_revision": revision, "name": "Operations & Support"},
    )
    assert renamed["name"] == "Operations & Support" and renamed["data_revision"] == revision + 1
    retired = api(
        client,
        "PATCH",
        f"/reference-data/departments/{refs['OPS']}",
        {"expected_data_revision": renamed["data_revision"], "active": False},
    )
    assert retired["active"] is False

    body = {"expected_data_revision": retired["data_revision"], "active": None}
    api(client, "PATCH", f"/reference-data/departments/{refs['OPS']}", body, 422)
    api(client, "PATCH", "/reference-data/departments/missing", {**body, "active": True}, 404)
    api(client, "PATCH", "/reference-data/teams/x", {**body, "active": True}, 404)

    transfer = {
        "expected_data_revision": retired["data_revision"],
        "effective_date": "2024-01-01",
        "country": "IN",
        "department_id": refs["OPS"],
        "job_title_id": refs["DEV"],
        "grade_id": refs["G1"],
        "reason": "Move",
    }
    employee = create_employee(client, refs, retired["data_revision"], pay=False)
    transfer["expected_data_revision"] = employee["data_revision"]
    rejected = client.post(BASE + f"/employees/{employee['id']}/assignments", json=transfer)
    assert rejected.json()["error"]["code"] == "INVALID_REFERENCE"


def test_reference_creation_rules(client, configured):
    _, revision = configured
    duplicate = {"expected_data_revision": revision, "code": "eng", "name": "Engineering again"}
    assert api(client, "POST", "/reference-data/departments", duplicate, 409)["error"]["code"] == "DUPLICATE_REFERENCE"
    country = {"expected_data_revision": revision, "code": "X1", "name": "Nowhere"}
    assert api(client, "POST", "/reference-data/countries", country, 422)["error"]["code"] == "INVALID_COUNTRY"
    added = api(client, "POST", "/reference-data/countries", {**country, "code": "fr", "name": "France"}, 201)
    assert added["code"] == "FR" and "id" not in added  # Countries are keyed by code.
    stale = {"expected_data_revision": revision, "code": "FIN", "name": "Finance"}
    assert api(client, "POST", "/reference-data/departments", stale, 409)["error"]["code"] == "STALE_REVISION"


def test_audit_events_filter_and_detail(client, configured):
    refs, revision = configured
    employee = create_employee(client, refs, revision)
    everything = api(client, "GET", "/audit-events?page_size=100")
    assert everything["total"] == 4 + 4  # Four references, then employee + three initial versions.
    created = api(client, "GET", f"/audit-events?entity_id={employee['id']}&entity_type=employee")
    assert [event["action"] for event in created["items"]] == ["create"]
    departments = api(client, "GET", "/audit-events?entity_type=departments")
    assert departments["total"] == 2
    detail = api(client, "GET", f"/audit-events/{created['items'][0]['id']}")
    assert detail["entity_id"] == employee["id"] and detail["reason"] == "Initial employment record"
    api(client, "GET", "/audit-events/unknown", expected=404)


def test_grades_are_ordered_by_level(client, configured):
    refs, revision = configured  # Grade 1 (G1) was created first, so it has level 1.
    senior = {"expected_data_revision": revision, "code": "G9", "name": "Grade 9", "level": 9}
    added = api(client, "POST", "/reference-data/job_grades", senior, 201)
    middle = {"expected_data_revision": added["data_revision"], "code": "G2", "name": "Grade 2"}
    second = api(client, "POST", "/reference-data/job_grades", middle, 201)
    assert (added["level"], second["level"]) == (9, 10)  # Unspecified levels come after the highest.
    edit = {"expected_data_revision": second["data_revision"], "level": 2}
    moved = api(client, "PATCH", f"/reference-data/job_grades/{second['id']}", edit)
    grades = api(client, "GET", "/reference-data")["job_grades"]
    assert [(g["name"], g["level"]) for g in grades] == [("Grade 1", 1), ("Grade 2", 2), ("Grade 9", 9)]
    department = {"expected_data_revision": moved["data_revision"], "code": "HR", "name": "People", "level": 1}
    assert (
        api(client, "POST", "/reference-data/departments", department, 422)["error"]["code"] == "LEVEL_FOR_GRADES_ONLY"
    )
