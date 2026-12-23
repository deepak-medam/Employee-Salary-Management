"""Database schema.

Every effective-dated record (assignment, status, compensation, salary band) is an append-only
version table: a new effective date adds revision 1, and a same-date correction adds the next
revision number. Nothing is updated in place, so any past date can be reproduced exactly.
An employee's first assignment, status and salary take effect on their joining date.
"""

from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    Numeric,
    String,
    Table,
    Text,
    UniqueConstraint,
)

# Compensation components, in the order they build up to annual CTC.
COMPONENTS = (
    "base_amount",
    "fixed_allowance_amount",
    "annual_variable",
    "annual_employer_contributions",
    "annual_benefits",
    "annual_equity",
)
ASSIGNMENT_FIELDS = ("country", "department_id", "job_title_id", "grade_id")


def uid():
    return str(uuid4())


def utcnow():
    return datetime.now(UTC)


def primary_key(table):
    return next(iter(table.primary_key.columns))


metadata = MetaData(
    naming_convention={
        "ix": "ix_%(table_name)s_%(column_0_name)s",
        "uq": "uq_%(table_name)s_%(column_0_name)s",
        "ck": "ck_%(table_name)s_%(constraint_name)s",
        "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
        "pk": "pk_%(table_name)s",
    }
)
ID = String(36)
MONEY = Numeric(24, 4)


def _id_column():
    return Column("id", ID, primary_key=True, default=uid)


def _recorded_at():
    return Column("recorded_at", DateTime(timezone=True), nullable=False, default=utcnow)


def _foreign_key(name, target, nullable=False, type_=ID):
    return Column(name, type_, ForeignKey(target), nullable=nullable)


def _reference_table(name, *columns):
    return Table(
        name,
        metadata,
        _id_column(),
        Column("code", String(60), unique=True, nullable=False),
        Column("name", String(120), nullable=False),
        Column("active", Boolean, nullable=False, default=True),
        *columns,
    )


def _version_table(name, parent, parent_target, *fields, parent_type=ID):
    table = Table(
        name,
        metadata,
        _id_column(),
        _foreign_key(parent, parent_target, type_=parent_type),
        Column("effective_date", Date, nullable=False),
        Column("revision_no", Integer, nullable=False),
        Column("reason", String(500), nullable=False),
        _recorded_at(),
        _foreign_key("recorded_by", "users.id"),
        _foreign_key("import_batch_id", "import_batches.id", nullable=True),
        *fields,
        UniqueConstraint(parent, "effective_date", "revision_no"),
        CheckConstraint("revision_no > 0", name="positive_revision"),
    )
    Index(f"ix_{name}_history", table.c[parent], table.c.effective_date.desc(), table.c.revision_no.desc())
    return table


# --- Accounts and sessions ---------------------------------------------------------------------

users = Table(
    "users",
    metadata,
    _id_column(),
    Column("email", String(254), unique=True, nullable=False),
    Column("password_hash", Text, nullable=False),
    Column("active", Boolean, nullable=False, default=True),
)
sessions = Table(
    "sessions",
    metadata,
    Column("token_hash", String(64), primary_key=True),
    _foreign_key("user_id", "users.id"),
    Column("csrf_hash", String(64), nullable=False),
    Column("expires_at", DateTime(timezone=True), nullable=False),
)
login_attempts = Table(
    "login_attempts",
    metadata,
    Column("key", String(64), primary_key=True),
    Column("attempts", Integer, nullable=False),
    Column("reset_at", DateTime(timezone=True), nullable=False),
)

# --- Organization reference data ---------------------------------------------------------------

countries = Table(
    "countries",
    metadata,
    Column("code", String(2), primary_key=True),
    Column("name", String(100), nullable=False),
    Column("active", Boolean, nullable=False, default=True),
)
departments = _reference_table("departments")
job_titles = _reference_table("job_titles")
# Grades are ordered by level (1 is the most junior), which pay progression is measured along.
job_grades = _reference_table("job_grades", Column("level", Integer, nullable=False))

# Singleton row whose data_revision increments on every write, for optimistic concurrency.
settings = Table(
    "organization_settings",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("data_revision", Integer, nullable=False, default=0),
    CheckConstraint("id = 1", name="singleton"),
)

# --- Employees and their effective-dated history -----------------------------------------------

employees = Table(
    "employees",
    metadata,
    _id_column(),
    Column("employee_code", String(100), unique=True, nullable=False),
    Column("full_name", String(200), nullable=False),
    Column("work_email", String(254)),
    Column("joining_date", Date, nullable=False),
    Column("custom_fields", JSON, nullable=False, server_default="{}"),
    _recorded_at(),
)

# --- Spreadsheet imports -----------------------------------------------------------------------

# One row per committed spreadsheet import; versions and audit events link back to it.
batches = Table(
    "import_batches",
    metadata,
    _id_column(),
    _foreign_key("actor_id", "users.id"),
    Column("source_name", String(255), nullable=False),
    Column("source_hash", String(64), nullable=False),
    Column("row_count", Integer, nullable=False),
    Column("created_employees", Integer, nullable=False),
    Column("updated_employees", Integer, nullable=False),
    _recorded_at(),
)

assignments = _version_table(
    "employee_assignment_versions",
    "employee_id",
    "employees.id",
    _foreign_key("country", "countries.code", type_=String(2)),
    _foreign_key("department_id", "departments.id"),
    _foreign_key("job_title_id", "job_titles.id"),
    _foreign_key("grade_id", "job_grades.id"),
)
statuses = _version_table(
    "employee_status_versions",
    "employee_id",
    "employees.id",
    Column("status", String(12), nullable=False),
    CheckConstraint("status in ('active','archived')", name="valid_status"),
)
compensations = _version_table(
    "compensation_versions",
    "employee_id",
    "employees.id",
    Column("frequency", String(8), nullable=False),
    *(Column(key, MONEY, nullable=False) for key in COMPONENTS),
    Column("equity_valuation_note", String(500)),
    Column("equity_valuation_date", Date),
    CheckConstraint("frequency in ('monthly','annual')", name="frequency"),
    CheckConstraint("base_amount > 0", name="positive_base"),
    *(CheckConstraint(f"{key} >= 0", name=f"nonnegative_{key}") for key in COMPONENTS[1:]),
)

# --- Salary bands ------------------------------------------------------------------------------

# A band applies to a country and grade, optionally narrowed to one job title.
bands = Table(
    "salary_bands",
    metadata,
    _id_column(),
    _foreign_key("country", "countries.code", type_=String(2)),
    _foreign_key("grade_id", "job_grades.id"),
    _foreign_key("job_title_id", "job_titles.id", nullable=True),
)
Index(
    "uq_salary_band_default",
    bands.c.country,
    bands.c.grade_id,
    unique=True,
    postgresql_where=bands.c.job_title_id.is_(None),
)
Index(
    "uq_salary_band_title",
    bands.c.country,
    bands.c.grade_id,
    bands.c.job_title_id,
    unique=True,
    postgresql_where=bands.c.job_title_id.is_not(None),
)
band_versions = _version_table(
    "salary_band_versions",
    "band_id",
    "salary_bands.id",
    Column("comparison_basis", String(4), nullable=False),
    Column("minimum", MONEY, nullable=False),
    Column("midpoint", MONEY, nullable=False),
    Column("maximum", MONEY, nullable=False),
    Column("active", Boolean, nullable=False),
    CheckConstraint("minimum > 0 and minimum < midpoint and midpoint < maximum", name="range"),
    CheckConstraint("comparison_basis in ('base','ctc')", name="basis"),
)

# --- Audit trail -------------------------------------------------------------------------------

audit = Table(
    "audit_events",
    metadata,
    _id_column(),
    _foreign_key("actor_id", "users.id"),
    Column("entity_type", String(40), nullable=False),
    Column("entity_id", String(100), nullable=False),
    Column("action", String(40), nullable=False),
    Column("reason", String(500), nullable=False),
    _foreign_key("import_batch_id", "import_batches.id", nullable=True),
    Column("version_id", ID),
    _recorded_at(),
)
Index("ix_audit_entity_time", audit.c.entity_type, audit.c.entity_id, audit.c.recorded_at.desc())
