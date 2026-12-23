from decimal import Decimal

import pytest

from app.core import DomainError
from app.money import annual_amounts, decimal_amount, paise, percentile, ratio, share, total, validate_package


def package(**overrides):
    return {
        "frequency": "monthly",
        "base_amount": "80000",
        "fixed_allowance_amount": "20000",
        "annual_variable": "120000",
        "annual_employer_contributions": "96000",
        "annual_benefits": "24000",
        "annual_equity": "60000",
        **overrides,
    }


def error_code(call):
    with pytest.raises(DomainError) as info:
        call()
    return info.value.code


@pytest.mark.parametrize(
    ("value", "expected"),
    [(None, None), ("0", Decimal(0)), ("12.3456", Decimal("12.3456")), (Decimal("7.5"), Decimal("7.5")), (42, 42)],
)
def test_decimal_amount_accepts_exact_values(value, expected):
    assert decimal_amount(value) == expected


@pytest.mark.parametrize(
    ("value", "code"),
    [
        ("NaN", "INVALID_AMOUNT"),
        ("Infinity", "INVALID_AMOUNT"),
        ("-1", "INVALID_AMOUNT"),
        ("1e30", "INVALID_AMOUNT"),
        ("abc", "INVALID_AMOUNT"),
        (True, "INVALID_AMOUNT"),
        (0.1, "INVALID_AMOUNT"),
        ("1.00001", "INVALID_PRECISION"),
    ],
)
def test_decimal_amount_rejects_unsafe_values(value, code):
    assert error_code(lambda: decimal_amount(value)) == code


def test_monthly_package_annualizes_base_and_allowance_only():
    amounts = annual_amounts(validate_package(package()))
    assert amounts["base_amount"] == amounts["base"] == 960000
    assert amounts["fixed_allowance_amount"] == 240000
    assert amounts["annual_variable"] == 120000  # Already annual: not multiplied.
    assert (amounts["fixed_cash"], amounts["target_cash"], amounts["ctc"]) == (1200000, 1320000, 1500000)


def test_annual_package_is_not_scaled():
    amounts = annual_amounts(validate_package(package(frequency="annual")))
    assert amounts["base"] == 80000
    assert amounts["ctc"] == 80000 + 20000 + 120000 + 96000 + 24000 + 60000


def test_validate_package_returns_exact_amounts():
    normalized = validate_package(package(annual_equity="0"))
    assert normalized["annual_equity"] == Decimal(0) and isinstance(normalized["base_amount"], Decimal)


@pytest.mark.parametrize(
    ("values", "code", "field"),
    [
        (package(frequency="weekly"), "INVALID_FREQUENCY", "frequency"),
        (package(annual_equity=None), "INCOMPLETE_PAY", "annual_equity"),
        (package(base_amount="0"), "INVALID_BASE", "base_amount"),
        (package(annual_benefits="-5"), "INVALID_AMOUNT", None),
    ],
)
def test_invalid_packages(values, code, field):
    with pytest.raises(DomainError) as info:
        validate_package(values)
    assert (info.value.code, info.value.field) == (code, field)


def test_percentiles_interpolate_exactly():
    values = [Decimal(40), Decimal(10), Decimal(30), Decimal(20)]  # Order does not matter.
    assert percentile(values, ".25") == Decimal("17.5")
    assert percentile(values, ".5") == 25
    assert percentile(values, ".9") == Decimal("37")
    assert percentile([Decimal(7)], ".9") == 7
    assert percentile([], ".5") is None


def test_decimal_helpers_round_consistently():
    assert ratio(Decimal(2) / Decimal(3)) == Decimal("0.6667") and ratio(None) is None
    assert share(Decimal(1), Decimal(3)) == Decimal("0.3333")
    assert share(Decimal(1), 0) is None  # No denominator, no share.
    assert total([Decimal("1.5"), Decimal("2.25")]) == Decimal("3.75") and total([]) == 0
    assert paise(Decimal("10.005")) == Decimal("10.00")  # Banker's rounding to the nearest paisa.
