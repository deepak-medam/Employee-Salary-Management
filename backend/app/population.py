"""The as-of population: who is employed on a date, in which role, at what pay, against which band.

An employee's state on a date is the latest assignment, status and compensation versions effective
on or before it. Every view (directory, reports, insights, bands) starts from ``population_query``.
SQL aggregates use ``sql_amounts``, a mirror of ``money.annual_amounts``; row-level views call
``resolve_rows``, which annualizes pay in Python and positions each employee in their band.
"""

from calendar import monthrange
from datetime import date
from typing import Literal

from pydantic import Field
from sqlalchemy import and_, case, func, select
from sqlalchemy.dialects import postgresql

from . import models as m
from .core import Strict, require
from .money import annual_amounts

EmploymentStatus = Literal["active", "archived"]
BandPosition = Literal["below", "within", "above", "unassigned", "unavailable"]
BAND_POSITIONS = ("below", "within", "above", "unassigned", "unavailable")
COMPARED = ("below", "within", "above")  # Positions of employees whose pay could be compared.
BAND_RANGE = ("comparison_basis", "minimum", "maximum")
MAX_POINTS = 60


class Filters(Strict):
    countries: list[str] = Field(default_factory=list, max_length=100)
    department_ids: list[str] = Field(default_factory=list, max_length=100)
    job_title_ids: list[str] = Field(default_factory=list, max_length=100)
    grade_ids: list[str] = Field(default_factory=list, max_length=100)
    search: str = Field(default="", max_length=200)
    statuses: list[EmploymentStatus] = Field(default_factory=lambda: ["active"])
    band_position: BandPosition | None = None


class Snapshot(Strict):
    mode: Literal["snapshot"] = "snapshot"
    as_of: date = Field(default_factory=date.today)


class Trend(Strict):
    mode: Literal["trend"]
    from_date: date = Field(alias="from")
    to_date: date = Field(alias="to")
    interval: Literal["month", "year"] = "month"


def require_active_population(filters):
    require(filters.statuses == ["active"], "INVALID_REPORT_POPULATION", "Analytics use known active employees.")


# --- Dates ---------------------------------------------------------------------------------------


def as_of_day(as_of=None):
    """The requested snapshot date (default today), which may not be in the future."""
    day = as_of or date.today()
    require(day <= date.today(), "FUTURE_DATE", "Report date cannot be in the future.")
    return day


def report_dates(time):
    """Snapshot dates for a report: one date, or the end of each month/year in a trend period."""
    if isinstance(time, Snapshot):
        return [as_of_day(time.as_of)]
    require(time.from_date <= time.to_date <= date.today(), "INVALID_PERIOD", "Invalid report period.")
    result, current = [], time.from_date
    while True:
        if time.interval == "month":
            end = date(current.year, current.month, monthrange(current.year, current.month)[1])
        else:
            end = date(current.year, 12, 31)
        end = min(end, time.to_date)
        result.append(end)
        require(len(result) <= MAX_POINTS, "TOO_MANY_POINTS", "Reports support at most 60 snapshot points.")
        if end == time.to_date:
            return result
        current = date(end.year + 1, 1, 1) if end.month == 12 else date(end.year, end.month + 1, 1)


# --- Queries -------------------------------------------------------------------------------------


def latest_versions(table, parent, day):
    """Subquery of each parent's version in effect on ``day``."""
    key = table.c[parent]
    return (
        select(*table.c)
        .where(table.c.effective_date <= day)
        .order_by(key, table.c.effective_date.desc(), table.c.revision_no.desc())
        .ext(postgresql.distinct_on(key))
        .subquery()
    )


def active_bands(day):
    versions = latest_versions(m.band_versions, "band_id", day)
    return (
        select(m.bands.c.country, m.bands.c.grade_id, m.bands.c.job_title_id, *versions.c)
        .join(versions, versions.c.band_id == m.bands.c.id)
        .where(versions.c.active.is_(True))
    )


def population_query(day, filters: Filters, *, include_custom_fields=False, include_band=False):
    """One row per employee who had joined by ``day``, with their in-effect versions joined.

    Compensation is optional, so its columns are null for employees without a salary yet.
    """
    a = latest_versions(m.assignments, "employee_id", day)
    s = latest_versions(m.statuses, "employee_id", day)
    c = latest_versions(m.compensations, "employee_id", day)
    e = m.employees
    query = (
        select(
            *(column for column in e.c if include_custom_fields or column.name != "custom_fields"),
            *(a.c[key] for key in m.ASSIGNMENT_FIELDS),
            s.c.status,
            *(c.c[key] for key in ("frequency", *m.COMPONENTS)),
            c.c.id.label("compensation_version_id"),
            c.c.effective_date.label("salary_effective_date"),
        )
        .select_from(
            e.join(a, a.c.employee_id == e.c.id)
            .join(s, s.c.employee_id == e.c.id)
            .outerjoin(c, c.c.employee_id == e.c.id)
        )
        .where(s.c.status.in_(filters.statuses))
    )
    for column, allowed in (
        (a.c.country, filters.countries),
        (a.c.department_id, filters.department_ids),
        (a.c.job_title_id, filters.job_title_ids),
        (a.c.grade_id, filters.grade_ids),
    ):
        if allowed:
            query = query.where(column.in_(allowed))
    if filters.search:
        pattern = "%" + filters.search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        query = query.where(e.c.employee_code.ilike(pattern, escape="\\") | e.c.full_name.ilike(pattern, escape="\\"))
    if filters.band_position or include_band:
        row = query.subquery()
        source, position, ratio = sql_band(day, row)
        query = select(row).select_from(source)
        if filters.band_position:
            query = query.where(position == filters.band_position)
        if include_band:
            query = query.add_columns(position.label("band_position"), ratio.label("compa_ratio"))
    return query


def sql_amounts(row):
    """SQL mirror of ``money.annual_amounts``; null for employees without a salary."""
    factor = case((row.c.frequency == "monthly", 12), else_=1)
    amounts = {key: row.c[key] for key in m.COMPONENTS}
    amounts["base_amount"] = amounts["base_amount"] * factor
    amounts["fixed_allowance_amount"] = amounts["fixed_allowance_amount"] * factor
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


def sql_band(day, row):
    """Join each row to its band (title-specific first, then the grade default).

    Returns (joined source, band position expression, compa-ratio expression).
    """
    amounts = sql_amounts(row)
    band = active_bands(day).subquery()
    exact, default = band.alias("exact"), band.alias("default")
    source = row.outerjoin(
        exact,
        and_(
            exact.c.country == row.c.country,
            exact.c.grade_id == row.c.grade_id,
            exact.c.job_title_id == row.c.job_title_id,
        ),
    ).outerjoin(
        default,
        and_(
            default.c.country == row.c.country,
            default.c.grade_id == row.c.grade_id,
            default.c.job_title_id.is_(None),
        ),
    )
    resolved = {
        key: func.coalesce(exact.c[key], default.c[key])
        for key in ("id", "comparison_basis", "minimum", "midpoint", "maximum")
    }
    value = case((resolved["comparison_basis"] == "base", amounts["base"]), else_=amounts["ctc"])
    position = case(
        (resolved["id"].is_(None), "unassigned"),
        (value.is_(None), "unavailable"),
        (value < resolved["minimum"], "below"),
        (value > resolved["maximum"], "above"),
        else_="within",
    )
    return source, position, value / resolved["midpoint"]


# --- Resolving rows ------------------------------------------------------------------------------


def band_lookup(db, day):
    """Active bands on ``day`` keyed by (country, grade, job title or None)."""
    rows = db.execute(active_bands(day)).mappings()
    return {(r["country"], r["grade_id"], r["job_title_id"]): dict(r) for r in rows}


def band_result(amounts, band):
    """Return (position, compa ratio, gap to the nearest band edge) for annual amounts."""
    if not band:
        return "unassigned", None, None
    value = amounts.get(band["comparison_basis"])
    if value is None:
        return "unavailable", None, None
    ratio = value / band["midpoint"]
    if value < band["minimum"]:
        return "below", ratio, band["minimum"] - value
    if value > band["maximum"]:
        return "above", ratio, value - band["maximum"]
    return "within", ratio, None


def resolve_rows(db, rows, day, measure):
    """Annualize pay and position each population row in its band.

    Raw pay columns are replaced by the ``annualized`` amounts.
    """
    bands = band_lookup(db, day)
    result = []
    for raw in rows:
        row = dict(raw)
        amounts = annual_amounts(row) if row["frequency"] else {}
        band = bands.get((row["country"], row["grade_id"], row["job_title_id"])) or bands.get(
            (row["country"], row["grade_id"], None)
        )
        position, ratio, gap = band_result(amounts, band)
        for key in m.COMPONENTS:
            del row[key]
        row.update(
            amount_inr=amounts.get(measure),
            annualized=amounts,
            band_position=position,
            compa_ratio=ratio,
            band_gap=gap,
            band_version_id=band["id"] if band else None,
            band_range={key: band[key] for key in BAND_RANGE} if band else None,
        )
        result.append(row)
    return result


def resolve(db, day, filters, measure, *, include_custom_fields=False):
    """The resolved population for a date and filters."""
    query = population_query(day, filters, include_custom_fields=include_custom_fields)
    return resolve_rows(db, db.execute(query).mappings(), day, measure)
