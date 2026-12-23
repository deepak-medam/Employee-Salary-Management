"""Helpers shared by unit and integration tests."""

import json
from io import BytesIO

from openpyxl import Workbook

from app.core import Settings

BASE = "/api/v1"
HR_EMAIL = "hr@example.test"
PASSWORD = "correct-horse-demo-password"
COMPONENT_VALUES = {
    "base_amount": "100000",
    "fixed_allowance_amount": "10000",
    "annual_variable": "10000",
    "annual_employer_contributions": "10000",
    "annual_benefits": "0",
    "annual_equity": "0",
}


def make_settings(**overrides):
    """Settings isolated from the developer's .env file."""
    return Settings(_env_file=None, secure_cookies=False, local_postgres=False, **overrides)


def api(client, method, path, body=None, expected=200, **kwargs):
    """Call the API and assert the status code; returns the decoded JSON body (or None)."""
    result = client.request(method, BASE + path, json=body, **kwargs)
    assert result.status_code == expected, result.text
    return result.json() if result.content else None


def sign_in(client):
    """Sign in as the HR account and attach the CSRF header for later writes."""
    auth = client.post(BASE + "/auth/login", json={"email": HR_EMAIL, "password": PASSWORD})
    assert auth.status_code == 200, auth.text
    client.headers["X-CSRF-Token"] = auth.json()["csrf_token"]
    return auth.json()


def xlsx_bytes(*rows, title=None):
    workbook = Workbook()
    sheet = workbook.active
    if title:
        sheet.title = title
    for row in rows:
        sheet.append(row)
    out = BytesIO()
    workbook.save(out)
    return out.getvalue()


def pay_package(**overrides):
    return {"frequency": "annual", **COMPONENT_VALUES, **overrides}


def employee_body(refs, revision, code="0001", country="IN", base="100000", joining="2024-01-01", pay=True):
    body = {
        "expected_data_revision": revision,
        "employee_code": code,
        "full_name": "Avery Test",
        "joining_date": joining,
        "country": country,
        "department_id": refs["ENG"],
        "job_title_id": refs["DEV"],
        "grade_id": refs["G1"],
    }
    if pay:
        body["compensation"] = pay_package(base_amount=base)
    return body


def create_employee(client, refs, revision, **kwargs):
    return api(client, "POST", "/employees", employee_body(refs, revision, **kwargs), 201)


def pay_body(revision, **overrides):
    return {
        "expected_data_revision": revision,
        "effective_date": "2025-01-01",
        "reason": "Review",
        **pay_package(base_amount="150000"),
        **overrides,
    }


def status_body(revision, status, effective_date, reason="Status change"):
    return {"expected_data_revision": revision, "effective_date": effective_date, "status": status, "reason": reason}


def csv(text):
    return text.encode()


def preview(client, data, name="people.csv", expected=200, corrections=None):
    form = {"corrections": json.dumps(corrections)} if corrections else None
    return api(client, "POST", "/imports/preview", expected=expected, files={"file": (name, data)}, data=form)


def import_file(client, data, revision, name="people.csv", expected=201, corrections=None):
    form = {"expected_data_revision": str(revision)}
    if corrections:
        form["corrections"] = json.dumps(corrections)
    return api(client, "POST", "/imports", expected=expected, files={"file": (name, data)}, data=form)


def preview_and_import(client, data, name="people.csv", corrections=None):
    result = preview(client, data, name, corrections=corrections)
    assert result["errors"] == [], result["errors"]
    return import_file(client, data, result["data_revision"], name, corrections=corrections)
