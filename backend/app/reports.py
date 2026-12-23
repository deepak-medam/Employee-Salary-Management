"""Compensation reports: grouped snapshot and trend metrics (Overview), employee drill-downs,
workforce change between two dates, recent salary changes, and report exports.
"""

from datetime import date, datetime
from decimal import Decimal, localcontext
from typing import Annotated, Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import Numeric, and_, func, literal, select
from sqlalchemy.dialects.postgresql import array_agg

from . import models as m
from .auth import Actor
from .core import Db, Page, Strict, paginated, require, response
from .employees import EmployeeRow
from .exports import employee_table, export_file, summary_table
from .money import annual_amounts, percentile
from .organization import lock_organization
from .population import (
    BAND_POSITIONS,
    Filters,
    Snapshot,
    Trend,
    population_query,
    report_dates,
    require_active_population,
    resolve,
    sql_amounts,
)

DIMENSIONS = {
    "country": "country",
    "department": "department_id",
    "job_title": "job_title_id",
    "grade": "grade_id",
    "band_position": "band_position",
}
GROUP_TABLES = {"country": m.countries, "department": m.departments, "job_title": m.job_titles, "grade": m.job_grades}
PERCENTILES = (("median", ".5"), ("p25", ".25"), ("p75", ".75"), ("p90", ".9"))
BUCKETS = 10


# --- Request shapes ------------------------------------------------------------------------------

Measure = Literal[
    "base",
    "fixed_cash",
    "target_cash",
    "ctc",
    "base_amount",
    "fixed_allowance_amount",
    "annual_variable",
    "annual_employer_contributions",
    "annual_benefits",
    "annual_equity",
]
GroupBy = Literal["organization", "country", "department", "job_title", "grade", "band_position"]
Metric = Literal[
    "headcount",
    "total",
    "mean",
    "median",
    "min",
    "max",
    "p25",
    "p75",
    "p90",
    "distribution",
    "compa_ratio",
    "band_counts",
    "component_mix",
]


class Report(Strict):
    time: Annotated[Snapshot | Trend, Field(discriminator="mode")] = Field(default_factory=Snapshot)
    filters: Filters = Field(default_factory=Filters)
    measure: Measure = "ctc"
    group_by: GroupBy = "organization"
    metrics: list[Metric] = Field(default_factory=lambda: ["headcount", "total", "mean", "median"])
    expected_data_revision: int | None = Field(default=None, ge=0)


class EmployeeReport(Report):
    exceptions_only: bool = False
    sort_by: Literal["employee_code", "band_gap"] = "employee_code"


class DrilldownQuery(EmployeeReport):
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=25, ge=1, le=100)


class Export(EmployeeReport):
    format: Literal["xlsx", "csv"] = "xlsx"
    kind: Literal["employees", "summary"] = "employees"
    include_custom_fields: bool = False


class WorkforceChangeQuery(Strict):
    from_date: date = Field(alias="from")
    as_of: date
    filters: Filters = Field(default_factory=Filters)
    expected_data_revision: int | None = Field(default=None, ge=0)


# --- Response shapes -----------------------------------------------------------------------------


class Bucket(BaseModel):
    min: str
    max: str
    count: int
    upper_inclusive: bool


class ComponentTotal(BaseModel):
    total: str | None
    covered_headcount: int


class Group(BaseModel):
    key: str
    label: str
    headcount: int
    covered_headcount: int
    missing_measure: int
    total: str | None = None
    mean: str | None = None
    median: str | None = None
    min: str | None = None
    max: str | None = None
    p25: str | None = None
    p75: str | None = None
    p90: str | None = None
    compa_ratio: str | None = None
    band_counts: dict[str, int] | None = None
    distribution: list[Bucket] | None = None
    component_mix: dict[str, ComponentTotal] | None = None


class Point(BaseModel):
    as_of: date
    groups: list[Group]


class ReportBase(BaseModel):
    data_revision: int
    measure: str


class SnapshotReport(ReportBase, Point):
    pass


class TrendReport(ReportBase):
    points: list[Point]


class WorkforceSnapshot(BaseModel):
    as_of: date
    headcount: int
    covered_headcount: int
    total_ctc: str | None


class WorkforceDriver(BaseModel):
    employees: int
    change_inr: str


class WorkforceChange(BaseModel):
    data_revision: int
    before: WorkforceSnapshot
    after: WorkforceSnapshot
    net_change_inr: str
    drivers: dict[str, WorkforceDriver]


class Drilldown(Page[EmployeeRow]):
    as_of: date


class CompensationChange(BaseModel):
    id: str
    employee_id: str
    employee_code: str
    full_name: str
    effective_date: date
    annual_ctc: str | None
    recorded_at: datetime
    action: str
    reason: str


# --- Grouped reports -----------------------------------------------------------------------------


def group_labels(db, group):
    table = GROUP_TABLES.get(group)
    if table is None:
        return {"organization": "Organization"}
    return dict(db.execute(select(m.primary_key(table), table.c.name)).all())


def empty_organization(metrics):
    """The organization group of a report over an empty population."""
    result = {
        "key": "organization",
        "label": "Organization",
        "headcount": 0,
        "covered_headcount": 0,
        "missing_measure": 0,
    }
    optional = {"band_counts": dict.fromkeys(BAND_POSITIONS, 0), "distribution": [], "component_mix": {}}
    result.update({metric: optional.get(metric) for metric in metrics if metric not in result})
    return result


def distribution(values):
    """A ten-bucket histogram of equal width; the last bucket includes its upper bound."""
    if not values:
        return []
    low, high = min(values), max(values)
    width = (high - low) / BUCKETS if high != low else Decimal(1)
    counts = [0] * BUCKETS
    for value in values:
        counts[min(BUCKETS - 1, int((value - low) / width))] += 1
    return [
        {"min": low + i * width, "max": low + (i + 1) * width, "count": count, "upper_inclusive": i == BUCKETS - 1}
        for i, count in enumerate(counts)
    ]


def _snapshot_query(day, request):
    """Per-group aggregate query for one snapshot date."""
    metrics = set(request.metrics)
    include_band = request.group_by == "band_position" or bool({"band_counts", "compa_ratio"} & metrics)
    row = population_query(day, request.filters, include_band=include_band).subquery()
    amounts = sql_amounts(row)
    components = m.COMPONENTS if "component_mix" in metrics else ()
    band_position = row.c.band_position if include_band else literal("unassigned")
    ratio = row.c.compa_ratio if include_band else literal(None, type_=Numeric())
    if request.group_by == "organization":
        group = literal("organization")
    elif request.group_by == "band_position":
        group = band_position
    else:
        group = row.c[DIMENSIONS[request.group_by]]

    data = (
        select(
            group.label("group_key"),
            amounts[request.measure].label("amount"),
            band_position.label("band_position"),
            ratio.label("ratio"),
            *(amounts[key].label(key) for key in components),
        )
        .select_from(row)
        .subquery()
    )
    count = func.count
    columns = [
        data.c.group_key,
        count().label("headcount"),
        count(data.c.amount).label("covered_headcount"),
        count().filter(data.c.amount.is_(None)).label("missing_measure"),
    ]
    for metric, expression in (
        ("total", func.sum(data.c.amount)),
        ("mean", func.avg(data.c.amount)),
        ("min", func.min(data.c.amount)),
        ("max", func.max(data.c.amount)),
        ("compa_ratio", func.avg(data.c.ratio)),
    ):
        if metric in metrics:
            columns.append(expression.label(metric))
    if metrics & {"median", "p25", "p75", "p90", "distribution"}:
        columns.append(array_agg(data.c.amount).filter(data.c.amount.is_not(None)).label("values"))
    if "band_counts" in metrics:
        columns.extend(count().filter(data.c.band_position == p).label(p) for p in BAND_POSITIONS)
    for key in components:
        columns.extend((func.sum(data.c[key]).label(key), count(data.c[key]).label(f"{key}_covered")))
    return select(*columns).group_by(data.c.group_key).order_by(data.c.group_key)


def _shape_group(item, metrics, labels):
    """Turn an aggregate result row into the public group shape."""
    group = dict(item)
    key = group.pop("group_key")
    values = group.pop("values", None) or []
    for metric, p in PERCENTILES:
        if metric in metrics:
            group[metric] = percentile(values, p)
    if "distribution" in metrics:
        group["distribution"] = distribution(values)
    if "band_counts" in metrics:
        group["band_counts"] = {position: group.pop(position) for position in BAND_POSITIONS}
    if "component_mix" in metrics:
        group["component_mix"] = {
            k: {"total": group.pop(k), "covered_headcount": group.pop(f"{k}_covered")} for k in m.COMPONENTS
        }
    return {"key": key, "label": labels.get(key, key), **group}


def aggregate_snapshot(db, day, request, labels):
    metrics = set(request.metrics)
    groups = [_shape_group(item, metrics, labels) for item in db.execute(_snapshot_query(day, request)).mappings()]
    if not groups and request.group_by == "organization":
        groups = [empty_organization(request.metrics)]
    return groups


def build_report(db, request):
    organization = lock_organization(db, request.expected_data_revision, read=True)
    labels = group_labels(db, request.group_by)
    with localcontext() as ctx:
        ctx.prec = 50
        points = [
            {"as_of": day, "groups": aggregate_snapshot(db, day, request, labels)} for day in report_dates(request.time)
        ]
    body = points[0] if isinstance(request.time, Snapshot) else {"points": points}
    return {"data_revision": organization["data_revision"], "measure": request.measure, **body}


# --- Employee-level views ------------------------------------------------------------------------


def drilldown_rows(db, request, *, include_custom_fields=False):
    """Employees behind a report, as of its last date. Returns (rows, organization, day)."""
    organization = lock_organization(db, request.expected_data_revision, read=True)
    day = report_dates(request.time)[-1]
    rows = resolve(db, day, request.filters, request.measure, include_custom_fields=include_custom_fields)
    if request.exceptions_only:
        rows = [r for r in rows if r["band_gap"] is not None]
    rows.sort(key=lambda r: (r["employee_code"], r["id"]))
    if request.sort_by == "band_gap":
        rows.sort(key=lambda r: r["band_gap"] or 0, reverse=True)
    return rows, organization, day


def recent_compensation_changes(db, limit=5):
    audit, employee, pay = m.audit, m.employees, m.compensations
    query = (
        select(
            audit.c.id,
            audit.c.recorded_at,
            audit.c.action,
            audit.c.reason,
            pay.c.employee_id,
            pay.c.effective_date,
            employee.c.employee_code,
            employee.c.full_name,
            pay.c.frequency,
            *(pay.c[key] for key in m.COMPONENTS),
        )
        .select_from(audit)
        .join(pay, (pay.c.id == audit.c.version_id) & (pay.c.employee_id == audit.c.entity_id))
        .join(employee, employee.c.id == pay.c.employee_id)
        .where(audit.c.entity_type == "compensation")
        .order_by(audit.c.recorded_at.desc(), audit.c.id)
        .limit(limit)
    )
    changes = []
    for row in db.execute(query).mappings():
        change = {k: v for k, v in row.items() if k not in m.COMPONENTS and k != "frequency"}
        changes.append({**change, "annual_ctc": annual_amounts(row)["ctc"]})
    return changes


def reconcile_workforce(db, request):
    """Reconcile active headcount and CTC between two dates into entry, exit and pay drivers."""
    organization = lock_organization(db, request.expected_data_revision, read=True)
    require(
        request.from_date <= request.as_of <= date.today(),
        "INVALID_PERIOD",
        "Choose a comparison date on or before the report date.",
    )

    def snapshot(day):
        row = population_query(day, request.filters).subquery()
        return select(row.c.id, sql_amounts(row)["ctc"].label("ctc")).subquery()

    before, after = snapshot(request.from_date), snapshot(request.as_of)
    continuing = and_(before.c.id.is_not(None), after.c.id.is_not(None))
    drivers = {
        "entered": before.c.id.is_(None),
        "left": after.c.id.is_(None),
        "continuing_pay": and_(continuing, before.c.ctc != after.c.ctc),
        "coverage": and_(continuing, before.c.ctc.is_(None) != after.c.ctc.is_(None)),
    }
    change = func.coalesce(after.c.ctc, 0) - func.coalesce(before.c.ctc, 0)
    columns = [func.coalesce(func.sum(change), 0).label("net_change_inr")]
    for name, side in (("before", before), ("after", after)):
        columns.extend(
            (
                func.count(side.c.id).label(f"{name}_headcount"),
                func.count(side.c.ctc).label(f"{name}_covered_headcount"),
                func.sum(side.c.ctc).label(f"{name}_total_ctc"),
            )
        )
    for key, condition in drivers.items():
        columns.extend(
            (
                func.count().filter(condition).label(f"{key}_employees"),
                func.coalesce(func.sum(change).filter(condition), 0).label(f"{key}_change_inr"),
            )
        )
    values = (
        db.execute(select(*columns).select_from(before.join(after, before.c.id == after.c.id, full=True)))
        .mappings()
        .one()
    )
    return {
        "data_revision": organization["data_revision"],
        "net_change_inr": values["net_change_inr"],
        **{
            name: {
                "as_of": day,
                **{key: values[f"{name}_{key}"] for key in ("headcount", "covered_headcount", "total_ctc")},
            }
            for name, day in (("before", request.from_date), ("after", request.as_of))
        },
        "drivers": {
            key: {"employees": values[f"{key}_employees"], "change_inr": values[f"{key}_change_inr"]} for key in drivers
        },
    }


def compensation_export(db, body):
    if body.kind == "summary":
        headers, rows = summary_table(build_report(db, body), body)
    else:
        employees, organization, day = drilldown_rows(db, body, include_custom_fields=body.include_custom_fields)
        headers, rows = employee_table(employees, body, day, organization["data_revision"])
    return export_file(headers, rows, body.format, "compensation-report-inr")


# --- Endpoints -----------------------------------------------------------------------------------

router = APIRouter()


@router.post("/analytics/query", response_model=SnapshotReport | TrendReport)
def report(body: Report, db: Db, actor: Actor):
    require_active_population(body.filters)
    return response(build_report(db, body))


@router.post("/analytics/workforce-change", response_model=WorkforceChange)
def workforce_change(body: WorkforceChangeQuery, db: Db, actor: Actor):
    require_active_population(body.filters)
    return response(reconcile_workforce(db, body))


@router.post("/analytics/employees", response_model=Drilldown)
def drilldown(body: DrilldownQuery, db: Db, actor: Actor):
    require_active_population(body.filters)
    rows, organization, day = drilldown_rows(db, body)
    return response({**paginated(rows, body.page, body.page_size, organization["data_revision"]), "as_of": day})


@router.post("/analytics/export")
def export(body: Export, db: Db, actor: Actor):
    require_active_population(body.filters)
    return compensation_export(db, body)


@router.get("/analytics/recent-compensation", response_model=list[CompensationChange])
def recent_compensation(db: Db, actor: Actor):
    return response(recent_compensation_changes(db))
