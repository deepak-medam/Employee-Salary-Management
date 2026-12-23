"""Employee validation and record building (no database needed)."""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from support import pay_package

from app import models as m
from app.core import DomainError
from app.employees import check_email, check_status, new_employee_rows
from app.employees import pay_package as validated_pay
from app.organization import ASSIGNMENT_REFERENCES, check_dates, check_reason

TOMORROW = date.today() + timedelta(days=1)


def error(call):
    with pytest.raises(DomainError) as info:
        call()
    return info.value.code, info.value.field


def values(**overrides):
    return {
        "employee_code": " E-1 ",
        "full_name": " Avery ",
        "work_email": "avery@example.test",
        "joining_date": date(2024, 1, 1),
        "country": "IN",
        "department_id": "dept",
        "job_title_id": "title",
        "grade_id": "grade",
        **overrides,
    }


def test_assignment_fields_map_to_their_reference_tables():
    assert {key: table.name for key, table in ASSIGNMENT_REFERENCES.items()} == {
        "country": "countries",
        "department_id": "departments",
        "job_title_id": "job_titles",
        "grade_id": "job_grades",
    }


def test_check_dates():
    check_dates(date(2024, 1, 1), date(2024, 1, 1))
    assert error(lambda: check_dates(TOMORROW)) == ("FUTURE_DATE", "effective_date")
    assert error(lambda: check_dates(TOMORROW, field="joining_date")) == ("FUTURE_DATE", "joining_date")
    assert error(lambda: check_dates(date(2023, 12, 31), date(2024, 1, 1)))[0] == "BEFORE_JOINING_DATE"


def test_simple_field_checks():
    check_email(None)
    check_email("a@b")
    for email in ("no-at-sign", "x@" + "a" * 260, 5):
        assert error(lambda email=email: check_email(email)) == ("INVALID_EMAIL", "work_email")
    assert check_reason("  Promotion ") == "Promotion"
    for reason in (None, "   ", "x" * 501):
        assert error(lambda reason=reason: check_reason(reason)) == ("MISSING_REASON", "reason")
    check_status("archived")
    assert error(lambda: check_status("retired")) == ("INVALID_STATUS", "status")


def test_pay_package_keeps_only_pay_fields_and_checks_valuation():
    package = validated_pay({**pay_package(), "reason": "ignored", "equity_valuation_note": "409A"})
    assert "reason" not in package and package["equity_valuation_note"] == "409A"
    assert package["base_amount"] == Decimal(100000)
    future = {**pay_package(), "equity_valuation_date": TOMORROW}
    assert error(lambda: validated_pay(future))[0] == "INVALID_VALUATION_DATE"
    assert error(lambda: validated_pay({**pay_package(), "equity_valuation_note": "x" * 501}))[0] == (
        "INVALID_VALUATION_NOTE"
    )


def test_new_employee_rows_build_identity_versions_and_audit_trail():
    rows = new_employee_rows(values(compensation=pay_package()), "actor", batch_id="batch")
    [employee] = rows[m.employees]
    assert employee["employee_code"] == "E-1" and employee["full_name"] == "Avery"
    assert employee["custom_fields"] == {}

    [assignment], [status], [pay] = rows[m.assignments], rows[m.statuses], rows[m.compensations]
    assert assignment["department_id"] == "dept" and status["status"] == "active"
    assert pay["base_amount"] == Decimal(100000)
    for version in (assignment, status, pay):
        assert version["employee_id"] == employee["id"] and version["effective_date"] == date(2024, 1, 1)
        assert version["revision_no"] == 1 and version["import_batch_id"] == "batch"
        assert version["reason"] == "Initial employment record"

    audit = rows[m.audit]
    assert [(a["entity_type"], a["action"]) for a in audit] == [
        ("employee", "create"),
        ("assignment", "revision"),
        ("status", "revision"),
        ("compensation", "revision"),
    ]
    assert [a["version_id"] for a in audit[1:]] == [assignment["id"], status["id"], pay["id"]]
    assert {a["entity_id"] for a in audit} == {employee["id"]}


def test_new_employee_without_pay_has_no_salary_version():
    rows = new_employee_rows(values(status="archived"), "actor")
    assert m.compensations not in rows
    assert rows[m.statuses][0]["status"] == "archived"


@pytest.mark.parametrize(
    ("overrides", "expected"),
    [
        ({"employee_code": "  "}, ("MISSING_EMPLOYEE_ID", "employee_code")),
        ({"full_name": None}, ("MISSING_NAME", "full_name")),
        ({"joining_date": None}, ("MISSING_JOINING_DATE", "joining_date")),
        ({"joining_date": TOMORROW}, ("FUTURE_DATE", "joining_date")),
        ({"work_email": "invalid"}, ("INVALID_EMAIL", "work_email")),
        ({"status": "retired"}, ("INVALID_STATUS", "status")),
        ({"status": "archived", "compensation": pay_package()}, ("INACTIVE_EMPLOYEE", None)),
        ({"compensation": pay_package(annual_equity=None)}, ("INCOMPLETE_PAY", "annual_equity")),
    ],
)
def test_invalid_new_employees(overrides, expected):
    assert error(lambda: new_employee_rows(values(**overrides), "actor")) == expected
