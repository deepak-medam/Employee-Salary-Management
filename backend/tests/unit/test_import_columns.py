"""Header matching and cell parsing of imports; whole-file behaviour is in integration tests."""

from datetime import date
from decimal import Decimal

import pytest

from app.core import DomainError
from app.imports import COLUMNS, _parse_row, match_columns, reference_code, template_headers


def error(call):
    with pytest.raises(DomainError) as info:
        call()
    return info.value.code, info.value.field


def test_template_lists_every_field_except_currency():
    assert template_headers()[0] == "Employee ID"
    assert set(template_headers()) == set(COLUMNS.values()) - {"Currency"}
    assert match_columns(template_headers()) == {
        label: field for field, label in COLUMNS.items() if field != "currency"
    }


@pytest.mark.parametrize(
    ("header", "field"),
    [
        ("Employee ID", "employee_code"),
        ("  staff_ID ", "employee_code"),
        ("employee-number", "employee_code"),
        ("Name", "full_name"),
        ("Division", "department"),
        ("Fixed Allowance Amount", "fixed_allowance_amount"),
        ("annual_employer_contributions", "annual_employer_contributions"),
        ("Employment Status", "status"),
        ("Pay Currency", "currency"),
        ("Office", None),
    ],
)
def test_headers_match_template_names_field_names_and_aliases(header, field):
    assert match_columns(["Employee ID", header] if field != "employee_code" else [header])[header] == field


def test_column_problems():
    assert error(lambda: match_columns(["Name", "Office"])) == ("MISSING_EMPLOYEE_ID", None)
    with pytest.raises(DomainError, match="Full Name") as info:
        match_columns(["Employee ID", "Name", "Full Name"])
    assert info.value.code == "DUPLICATE_COLUMN"


@pytest.mark.parametrize(
    ("name", "code"),
    [("Field Sales", "FIELD_SALES"), (" R&D / Labs ", "R_D_LABS"), ("grade-1", "GRADE_1"), ("x" * 80, "X" * 60)],
)
def test_reference_code(name, code):
    assert reference_code(name) == code


FIELDS = {
    "ID": "employee_code",
    "Joined": "joining_date",
    "Country": "country",
    "Status": "status",
    "Base": "base_amount",
    "Currency": "currency",
    "Office": None,
}


def test_parse_row_types_known_fields_and_keeps_others_as_extra():
    cells = {
        "ID": Decimal(7),
        "Joined": "2025-01-31",
        "Country": "in",
        "Status": "ACTIVE",
        "Base": "1,00,000",
        "Currency": "inr",
        "Office": "Pune",
    }
    values, extra = _parse_row(cells, FIELDS)
    assert values == {
        "employee_code": "7",
        "joining_date": date(2025, 1, 31),
        "country": "IN",
        "status": "active",
        "base_amount": Decimal(100000),
    }
    assert extra == {"Office": "Pune"}


@pytest.mark.parametrize(
    ("cells", "expected"),
    [
        ({"Joined": "31/01/2025"}, ("INVALID_DATE", "joining_date")),
        ({"Base": "USD 10"}, ("INVALID_AMOUNT", "base_amount")),
        ({"Currency": "USD"}, ("INR_REQUIRED", "currency")),
        ({"Office": "x" * 501}, ("TOO_LONG", "Office")),
        ({"ID": "x" * 101}, ("TOO_LONG", "employee_code")),
    ],
)
def test_parse_row_errors_name_the_column(cells, expected):
    assert error(lambda: _parse_row(cells, FIELDS)) == expected


@pytest.mark.parametrize(
    "headers",
    [
        ["Employee ID", "Full Name", "Full Name"],
        ["Employee ID", "Base Salary", "base  salary"],
        ["Employee ID", "Office", "OFFICE"],
    ],
)
def test_repeated_headers_are_rejected_instead_of_overwriting(headers):
    assert error(lambda: match_columns(headers)) == ("DUPLICATE_COLUMN", None)
