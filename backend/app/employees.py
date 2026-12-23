"""Employees: identity, effective-dated assignment/status/salary history, the directory, and the
detail view. ``new_employee_rows`` is shared with spreadsheet imports so both create identical records.
"""

from datetime import date, datetime
from typing import Literal

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field
from sqlalchemy import select, update

from . import models as m
from .auth import Actor
from .bands import BandVersion
from .core import (
    Amount,
    Code,
    Country,
    Db,
    Page,
    PageNumber,
    PageSize,
    Reason,
    Strict,
    Text,
    fetch_one,
    insert_many,
    query_page,
    require,
    response,
)
from .money import annual_amounts, validate_package
from .organization import (
    ASSIGNMENT_REFERENCES,
    Dated,
    Revision,
    Version,
    active_reference,
    add_version,
    audit_row,
    check_dates,
    check_reason,
    current_revision,
    latest_version,
    lock_organization,
    mutation_response,
    record_audit,
    version_history,
    version_row,
)
from .population import (
    BandPosition,
    EmploymentStatus,
    Filters,
    as_of_day,
    population_query,
    resolve_rows,
    sql_amounts,
)

PAY_FIELDS = ("frequency", *m.COMPONENTS, "equity_valuation_note", "equity_valuation_date")
STATUSES = ("active", "archived")
INITIAL_REASON = "Initial employment record"


# --- Request shapes ------------------------------------------------------------------------------


class AssignmentFields(Strict):
    country: Country
    department_id: Code
    job_title_id: Code
    grade_id: Code


class AssignmentChange(Dated, AssignmentFields):
    pass


class StatusChange(Dated):
    status: EmploymentStatus


class PayFields(Strict):
    frequency: Literal["annual", "monthly"]
    base_amount: Amount
    fixed_allowance_amount: Amount
    annual_variable: Amount
    annual_employer_contributions: Amount
    annual_benefits: Amount
    annual_equity: Amount
    equity_valuation_note: str | None = Field(default=None, max_length=500)
    equity_valuation_date: date | None = None


class Pay(Dated, PayFields):
    pass


class EmployeeCreate(Revision, AssignmentFields):
    employee_code: Code
    full_name: Text
    work_email: str | None = Field(default=None, max_length=254)
    joining_date: date
    reason: Reason = INITIAL_REASON
    compensation: PayFields | None = None


class IdentityEdit(Revision):
    full_name: Text | None = None
    work_email: str | None = Field(default=None, max_length=254)
    reason: Reason


# --- Response shapes -----------------------------------------------------------------------------


class Employee(BaseModel):
    id: str
    employee_code: str
    full_name: str
    work_email: str | None
    joining_date: date
    recorded_at: datetime


class EmployeeMutation(Employee):
    data_revision: int


class SalaryBandRange(BaseModel):
    comparison_basis: str
    minimum: str
    maximum: str


class EmployeeRow(Employee):
    country: str
    department_id: str
    job_title_id: str
    grade_id: str
    status: str
    frequency: str | None
    compensation_version_id: str | None
    salary_effective_date: date | None
    amount_inr: str | None
    annualized: dict[str, str]
    band_position: str
    compa_ratio: str | None
    band_version_id: str | None
    band_range: SalaryBandRange | None
    band_gap: str | None


class EmployeeVersion(Version):
    employee_id: str


class Assignment(EmployeeVersion):
    country: str
    department_id: str
    job_title_id: str
    grade_id: str


class Status(EmployeeVersion):
    status: str


class Compensation(EmployeeVersion):
    frequency: str
    base_amount: str
    fixed_allowance_amount: str
    annual_variable: str
    annual_employer_contributions: str
    annual_benefits: str
    annual_equity: str
    equity_valuation_note: str | None
    equity_valuation_date: date | None
    annualized: dict[str, str]


class EmployeeDetail(Employee):
    as_of: date
    resolved: EmployeeRow | None
    compensation: Compensation | None
    salary_band: BandVersion | None
    data_revision: int
    custom_fields: dict[str, str] = Field(default_factory=dict)


# --- Validation ----------------------------------------------------------------------------------


def check_email(email):
    require(
        email is None or (isinstance(email, str) and len(email) <= 254 and "@" in email),
        "INVALID_EMAIL",
        "Enter a valid work email or leave it blank.",
        field="work_email",
    )


def check_status(status):
    require(status in STATUSES, "INVALID_STATUS", "Status must be active or archived.", field="status")


def require_active(status):
    require(
        status == "active", "INACTIVE_EMPLOYEE", "The employee is not active on this date, so their pay cannot change."
    )


def pay_package(values):
    """Validate a pay package, including its optional equity valuation details."""
    package = validate_package(values)
    valuation_date = package.get("equity_valuation_date")
    require(
        valuation_date is None or valuation_date <= date.today(),
        "INVALID_VALUATION_DATE",
        "Equity valuation date cannot be in the future.",
    )
    note = package.get("equity_valuation_note")
    require(note is None or len(note) <= 500, "INVALID_VALUATION_NOTE", "Equity valuation note is too long.")
    return {key: package.get(key) for key in PAY_FIELDS}


# --- Writing records -----------------------------------------------------------------------------


def get_employee(db, employee_id):
    return fetch_one(db, m.employees, employee_id)


def compensation_view(row):
    return {**row, "annualized": annual_amounts(row)}


def new_employee_rows(values, actor, *, batch_id=None):
    """Validate a new employee and build its identity, initial versions and audit rows.

    Assignment references must already be resolved to ids. The first assignment, status and
    (optional) salary take effect on the joining date. Returns ``{table: [rows]}``.
    """
    code = str(values.get("employee_code") or "").strip()
    name = str(values.get("full_name") or "").strip()
    require(0 < len(code) <= 100, "MISSING_EMPLOYEE_ID", "Employee ID is required.", field="employee_code")
    require(0 < len(name) <= 200, "MISSING_NAME", "Full name is required.", field="full_name")
    joining = values.get("joining_date")
    require(joining is not None, "MISSING_JOINING_DATE", "Joining date is required.", field="joining_date")
    check_dates(joining, field="joining_date")
    check_email(values.get("work_email"))
    reason = check_reason(values.get("reason") or INITIAL_REASON)
    status = values.get("status") or "active"
    check_status(status)

    employee = {
        "id": m.uid(),
        "employee_code": code,
        "full_name": name,
        "joining_date": joining,
        "work_email": values.get("work_email"),
        "custom_fields": values.get("custom_fields") or {},
    }
    rows = {
        m.employees: [employee],
        m.audit: [audit_row(actor, "employee", employee["id"], "create", reason, None, batch_id)],
    }

    def add_initial_version(table, entity_type, fields):
        version = version_row("employee_id", employee["id"], joining, reason, actor, fields, batch_id=batch_id)
        rows.setdefault(table, []).append(version)
        rows[m.audit].append(audit_row(actor, entity_type, employee["id"], "revision", reason, version["id"], batch_id))

    add_initial_version(m.assignments, "assignment", {key: values[key] for key in m.ASSIGNMENT_FIELDS})
    add_initial_version(m.statuses, "status", {"status": status})
    if values.get("compensation"):
        require_active(status)
        add_initial_version(m.compensations, "compensation", pay_package(values["compensation"]))
    return rows


def write_rows(db, rows_by_table):
    """Insert planned rows, parents before children."""
    order = (
        m.departments,
        m.job_titles,
        m.job_grades,
        m.employees,
        m.assignments,
        m.statuses,
        m.compensations,
        m.audit,
    )
    for table in order:
        insert_many(db, table, rows_by_table.get(table, []))


def register_employee(db, values, actor):
    code = str(values.get("employee_code") or "").strip()
    require(
        fetch_one(db, m.employees, code, m.employees.c.employee_code, required=False) is None,
        "DUPLICATE_EMPLOYEE",
        "Employee code already exists.",
        409,
    )
    for key, table in ASSIGNMENT_REFERENCES.items():
        active_reference(db, table, values.get(key))
    rows = new_employee_rows(values, actor)
    write_rows(db, rows)
    return rows[m.employees][0]


def edit_employee(db, employee, values, actor):
    fields = {k: v for k, v in values.items() if k in ("full_name", "work_email")}
    require(fields, "NO_CHANGES", "Provide a name or work email.")
    if "full_name" in fields:
        name = fields["full_name"]
        require(isinstance(name, str) and 0 < len(name.strip()) <= 200, "MISSING_NAME", "Full name is required.")
    if "work_email" in fields:
        check_email(fields["work_email"])
    if all(employee[k] == v for k, v in fields.items()):
        return employee
    db.execute(update(m.employees).where(m.employees.c.id == employee["id"]).values(**fields))
    record_audit(db, actor, "employee", employee["id"], "update", values["reason"])
    return {**employee, **fields}


def _employee_version(db, table, employee, values, actor, entity_type):
    return add_version(
        db, table, "employee_id", employee["id"], values, actor, entity_type, joining=employee["joining_date"]
    )


def assign_employee(db, employee, values, actor):
    # Keeping an archived department, title, grade or country is allowed; moving someone into one is not.
    current = latest_version(db, m.assignments, "employee_id", employee["id"], values["effective_date"]) or {}
    for key, table in ASSIGNMENT_REFERENCES.items():
        if values[key] != current.get(key):
            active_reference(db, table, values[key])
    return _employee_version(db, m.assignments, employee, values, actor, "assignment")


def set_status(db, employee, values, actor):
    check_status(values["status"])
    return _employee_version(db, m.statuses, employee, values, actor, "status")


def revise_compensation(db, employee, values, actor):
    # Eligibility depends on the status in effect on the revision's date, not today's.
    check_dates(values["effective_date"], employee["joining_date"])
    status = latest_version(db, m.statuses, "employee_id", employee["id"], values["effective_date"])
    require_active(status and status["status"])
    package = pay_package(values)
    version = _employee_version(db, m.compensations, employee, {**values, **package}, actor, "compensation")
    return compensation_view(version)


# --- Reading records -----------------------------------------------------------------------------


def directory_query(day, filters, sort, order):
    population = population_query(day, filters).subquery()
    if sort == "ctc":
        sort_by = sql_amounts(population)["ctc"]
    else:
        sort_by = population.c[sort]
        if sort in ("employee_code", "full_name"):
            sort_by = sort_by.collate("C")
    direction = sort_by.desc() if order == "desc" else sort_by.asc()
    return select(population).order_by(direction.nulls_last(), population.c.id)


def employee_detail(db, employee, day):
    """An employee's resolved state, compensation and salary band on ``day``."""
    filters = Filters(statuses=list(STATUSES))
    rows = resolve_rows(
        db, db.execute(population_query(day, filters).where(m.employees.c.id == employee["id"])).mappings(), day, "ctc"
    )
    resolved = rows[0] if rows else None
    pay = latest_version(db, m.compensations, "employee_id", employee["id"], day)
    band_version_id = resolved["band_version_id"] if resolved else None
    return {
        **employee,
        "as_of": day,
        "resolved": resolved,
        "compensation": compensation_view(pay) if pay else None,
        "salary_band": fetch_one(db, m.band_versions, band_version_id) if band_version_id else None,
    }


# --- Endpoints -----------------------------------------------------------------------------------

router = APIRouter()


@router.get("/employees", response_model=Page[EmployeeRow])
def employees(
    db: Db,
    actor: Actor,
    page: PageNumber = 1,
    page_size: PageSize = 25,
    q: str = "",
    as_of: date | None = None,
    country: list[str] = Query(default=[]),  # noqa: B008
    department_id: list[str] = Query(default=[]),  # noqa: B008
    job_title_id: list[str] = Query(default=[]),  # noqa: B008
    grade_id: list[str] = Query(default=[]),  # noqa: B008
    status: list[EmploymentStatus] = Query(default=["active"]),  # noqa: B008
    band_position: BandPosition | None = None,
    sort: Literal["employee_code", "full_name", "joining_date", "ctc"] = "employee_code",
    order: Literal["asc", "desc"] = "asc",
):
    revision = current_revision(db)
    day = as_of_day(as_of)
    filters = Filters(
        search=q,
        countries=country,
        department_ids=department_id,
        job_title_ids=job_title_id,
        grade_ids=grade_id,
        statuses=status,
        band_position=band_position,
    )
    result = query_page(db, directory_query(day, filters, sort, order), page, page_size)
    rows = resolve_rows(db, result["items"], day, "ctc")
    return response({**result, "items": rows, "data_revision": revision})


@router.post("/employees", status_code=201, response_model=EmployeeMutation)
def create_employee(body: EmployeeCreate, db: Db, actor: Actor):
    lock_organization(db, body.expected_data_revision)
    return mutation_response(db, register_employee(db, body.model_dump(), actor["id"]), 201)


@router.get("/employees/{employee_id}", response_model=EmployeeDetail)
def employee(employee_id: str, db: Db, actor: Actor, as_of: date | None = None):
    revision = current_revision(db)
    record = get_employee(db, employee_id)
    return response({**employee_detail(db, record, as_of_day(as_of)), "data_revision": revision})


@router.patch("/employees/{employee_id}", response_model=EmployeeMutation)
def edit(employee_id: str, body: IdentityEdit, db: Db, actor: Actor):
    lock_organization(db, body.expected_data_revision)
    record = get_employee(db, employee_id)
    return mutation_response(db, edit_employee(db, record, body.model_dump(exclude_unset=True), actor["id"]))


def _history(db, employee_id, table, page, size):
    revision = current_revision(db)
    get_employee(db, employee_id)
    result = version_history(db, table, "employee_id", employee_id, page, size)
    if table is m.compensations:
        result["items"] = [compensation_view(row) for row in result["items"]]
    return response({**result, "data_revision": revision})


def _add_version(db, employee_id, body, actor, write):
    """Shared POST handler for assignment, status and compensation versions."""
    lock_organization(db, body.expected_data_revision)
    record = get_employee(db, employee_id)
    return mutation_response(db, write(db, record, body.model_dump(), actor["id"]), 201)


@router.get("/employees/{employee_id}/assignments", response_model=Page[Assignment])
def assignments(employee_id: str, db: Db, actor: Actor, page: PageNumber = 1, page_size: PageSize = 25):
    return _history(db, employee_id, m.assignments, page, page_size)


@router.post("/employees/{employee_id}/assignments", status_code=201, response_model=Assignment)
def assign(employee_id: str, body: AssignmentChange, db: Db, actor: Actor):
    return _add_version(db, employee_id, body, actor, assign_employee)


@router.get("/employees/{employee_id}/statuses", response_model=Page[Status])
def statuses(employee_id: str, db: Db, actor: Actor, page: PageNumber = 1, page_size: PageSize = 25):
    return _history(db, employee_id, m.statuses, page, page_size)


@router.post("/employees/{employee_id}/statuses", status_code=201, response_model=Status)
def status(employee_id: str, body: StatusChange, db: Db, actor: Actor):
    return _add_version(db, employee_id, body, actor, set_status)


@router.get("/employees/{employee_id}/compensation", response_model=Page[Compensation])
def compensation(employee_id: str, db: Db, actor: Actor, page: PageNumber = 1, page_size: PageSize = 25):
    return _history(db, employee_id, m.compensations, page, page_size)


@router.post("/employees/{employee_id}/compensation", status_code=201, response_model=Compensation)
def pay(employee_id: str, body: Pay, db: Db, actor: Actor):
    return _add_version(db, employee_id, body, actor, revise_compensation)
