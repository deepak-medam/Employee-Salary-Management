"""Compensation arithmetic on exact decimals.

Annual CTC builds up in layers: base -> fixed cash (+ allowance) -> target cash (+ variable)
-> CTC (+ employer contributions, benefits and equity).
"""

from decimal import Decimal, InvalidOperation

from .core import DomainError, require
from .models import COMPONENTS

FREQUENCIES = ("annual", "monthly")
RATIO = Decimal("0.0001")
PAISE = Decimal("0.01")
# Components quoted per pay period; the others are always annual amounts.
PERIODIC = ("base_amount", "fixed_allowance_amount")


def decimal_amount(value, *, scale=4, digits=20):
    """Parse a non-negative exact amount; None passes through as unknown."""
    if value is None:
        return None
    try:
        require(not isinstance(value, (float, bool)), "INVALID_AMOUNT", "Use an exact decimal string.")
        amount = Decimal(str(value))
        require(amount.is_finite(), "INVALID_AMOUNT", "Amount must be finite.")
        require(0 <= amount < Decimal(10) ** digits, "INVALID_AMOUNT", "Amount outside allowed range.")
        require(
            amount == amount.quantize(Decimal(1).scaleb(-scale)),
            "INVALID_PRECISION",
            "Too many decimal places.",
        )
        return amount
    except (InvalidOperation, ValueError) as exc:
        raise DomainError("INVALID_AMOUNT", "Invalid decimal amount.") from exc


def annual_amounts(package):
    """Annualized components plus the base, fixed cash, target cash and CTC totals."""
    factor = 12 if package["frequency"] == "monthly" else 1
    amounts = {key: package[key] * (factor if key in PERIODIC else 1) for key in COMPONENTS}
    amounts["base"] = amounts["base_amount"]
    amounts["fixed_cash"] = amounts["base"] + amounts["fixed_allowance_amount"]
    amounts["target_cash"] = amounts["fixed_cash"] + amounts["annual_variable"]
    amounts["ctc"] = (
        amounts["target_cash"]
        + amounts["annual_employer_contributions"]
        + amounts["annual_benefits"]
        + amounts["annual_equity"]
    )
    return amounts


def validate_package(package):
    """Return the package with exact amounts; all six components and a positive base are required."""
    require(
        package.get("frequency") in FREQUENCIES, "INVALID_FREQUENCY", "Choose annual or monthly pay.", field="frequency"
    )
    amounts = {key: decimal_amount(package.get(key)) for key in COMPONENTS}
    missing = [key for key, value in amounts.items() if value is None]
    require(not missing, "INCOMPLETE_PAY", "Enter all six pay components.", field=missing[0] if missing else None)
    require(amounts["base_amount"] > 0, "INVALID_BASE", "Base salary must be positive.", field="base_amount")
    return {**package, **amounts}


def total(values):
    return sum(values, Decimal(0))


def ratio(value):
    """A ratio rounded to four decimal places (0.0001 = 0.01%)."""
    return value.quantize(RATIO) if value is not None else None


def share(part, whole):
    return ratio(part / whole) if whole else None


def paise(amount):
    return amount.quantize(PAISE)


def percentile(values, p):
    """Linear-interpolated percentile (p in 0..1, as a decimal string) of exact values."""
    if not values:
        return None
    ordered = sorted(values)
    rank = Decimal(len(ordered) - 1) * Decimal(str(p))
    low = int(rank)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (rank - low)
