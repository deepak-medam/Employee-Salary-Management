"""Organization-wide records: the data revision, the audit trail, reference data (countries,
departments, job titles, grades), and the effective-dated versioning shared by employees and bands.
"""

from datetime import date, datetime
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import func, select, update

from . import models as m
from .auth import Actor
from .core import (
    Code,
    Db,
    Page,
    PageNumber,
    PageSize,
    Reason,
    Strict,
    Text,
    fetch_one,
    insert_many,
    insert_row,
    query_page,
    require,
    response,
)
from .population import latest_versions

REFERENCE_TABLES = {
    "countries": m.countries,
    "departments": m.departments,
    "job_titles": m.job_titles,
    "job_grades": m.job_grades,
}
ASSIGNMENT_REFERENCES = dict(zip(m.ASSIGNMENT_FIELDS, REFERENCE_TABLES.values(), strict=True))
# The assignment column that refers to each kind of reference.
REFERENCE_COLUMNS = dict(zip(REFERENCE_TABLES, m.ASSIGNMENT_FIELDS, strict=True))
# Columns of a version table that are set by the service, never copied from the request.
SYSTEM_COLUMNS = {"id", "revision_no", "recorded_at", "recorded_by", "import_batch_id"}


# --- Request and response shapes -----------------------------------------------------------------


class Revision(Strict):
    """A write that must be based on the organization's current data revision."""

    expected_data_revision: int = Field(ge=0)


class Dated(Revision):
    """A new effective-dated version, or a correction of the latest version on its date."""

    effective_date: date
    reason: Reason
    operation: Literal["revision", "correction"] = "revision"
    corrected_version_id: str | None = None


class ReferenceCreate(Revision):
    code: Code
    name: Text
    level: int | None = Field(default=None, ge=1, le=1000, description="Grades only; defaults to the next level.")


class ReferenceEdit(Revision):
    name: Text | None = None
    active: bool | None = None
    level: int | None = Field(default=None, ge=1, le=1000, description="Grades only.")


class ReferenceArchive(Revision):
    """Archive a reference, first moving the active employees assigned to it to ``move_to``."""

    move_to: str | None = None
    effective_date: date | None = None
    reason: Reason | None = None


class Reference(BaseModel):
    code: str
    name: str
    active: bool
    id: str | None = None
    level: int | None = None
    data_revision: int | None = None


class ArchivedReference(Reference):
    moved_employees: int


class References(BaseModel):
    countries: list[Reference]
    departments: list[Reference]
    job_titles: list[Reference]
    job_grades: list[Reference]
    data_revision: int


class Version(BaseModel):
    id: str
    effective_date: date
    revision_no: int
    reason: str
    recorded_at: datetime
    recorded_by: str
    import_batch_id: str | None
    data_revision: int | None = None


class AuditEvent(BaseModel):
    id: str
    actor_id: str
    entity_type: str
    entity_id: str
    action: str
    reason: str
    import_batch_id: str | None
    version_id: str | None
    recorded_at: datetime


# --- Data revision and audit ---------------------------------------------------------------------


def lock_organization(db, expected=None, *, read=False):
    """Lock the organization row; reject the write if the client's revision is stale."""
    organization = dict(
        db.execute(select(m.settings).where(m.settings.c.id == 1).with_for_update(read=read)).mappings().one()
    )
    require(
        expected is None or expected == organization["data_revision"],
        "STALE_REVISION",
        "Organization data has changed; refresh and retry.",
        409,
    )
    return organization


def current_revision(db):
    return lock_organization(db, read=True)["data_revision"]


def bump_revision(db):
    return db.execute(
        update(m.settings)
        .where(m.settings.c.id == 1)
        .values(data_revision=m.settings.c.data_revision + 1)
        .returning(m.settings.c.data_revision)
    ).scalar_one()


def mutation_response(db, value, status=200):
    """Respond to a successful write, advancing the organization's data revision."""
    return response({**value, "data_revision": bump_revision(db)}, status)


def audit_row(actor, entity_type, entity_id, action, reason, version_id=None, batch_id=None):
    return {
        "id": m.uid(),
        "actor_id": actor,
        "entity_type": entity_type,
        "entity_id": entity_id,
        "action": action,
        "reason": reason,
        "version_id": version_id,
        "import_batch_id": batch_id,
    }


def record_audit(db, actor, entity_type, entity_id, action, reason, *, version_id=None, batch_id=None):
    return insert_row(db, m.audit, audit_row(actor, entity_type, entity_id, action, reason, version_id, batch_id))


# --- Reference data ------------------------------------------------------------------------------


def reference_table(kind):
    require(kind in REFERENCE_TABLES, "UNKNOWN_REFERENCE_TYPE", "Unknown reference type.", 404)
    return REFERENCE_TABLES[kind]


def next_grade_level(db):
    return (db.scalar(select(func.max(m.job_grades.c.level))) or 0) + 1


def grade_levels(db):
    """Each grade's level by id, for ordering grades from junior to senior."""
    return dict(db.execute(select(m.job_grades.c.id, m.job_grades.c.level)).all())


def reference_labels(db):
    """Names of countries, departments, titles and grades by their codes or ids."""
    labels = {}
    for table in REFERENCE_TABLES.values():
        labels.update(db.execute(select(m.primary_key(table), table.c.name)).all())
    return labels


def active_reference(db, table, key):
    """Resolve an organization reference that must exist and be active."""
    row = fetch_one(db, table, key, m.primary_key(table), required=False)
    require(row is not None and row["active"], "INVALID_REFERENCE", f"Unknown or inactive {table.name} reference.")
    return row


def create_reference(db, kind, values, actor):
    table = reference_table(kind)
    code = values["code"].strip().upper()
    name = values["name"].strip()
    require(0 < len(code) <= 60 and 0 < len(name) <= 120, "INVALID_REFERENCE", "Invalid code or name.")
    require(
        fetch_one(db, table, code, table.c.code, required=False) is None,
        "DUPLICATE_REFERENCE",
        "Code already exists.",
        409,
    )
    if kind == "countries":
        require(len(code) == 2 and code.isalpha(), "INVALID_COUNTRY", "Use a two-letter country code.")
    row = {"code": code, "name": name}
    if kind == "job_grades":
        row["level"] = values.get("level") or next_grade_level(db)
    else:
        require(values.get("level") is None, "LEVEL_FOR_GRADES_ONLY", "Only grades have a level.", field="level")
    row = insert_row(db, table, row)
    record_audit(db, actor, kind, row.get("id", code), "create", "Reference setup")
    return row


def assigned_employees(db, kind, key):
    """Current assignments of active employees that use a reference."""
    today = date.today()
    assignment = latest_versions(m.assignments, "employee_id", today)
    status = latest_versions(m.statuses, "employee_id", today)
    query = (
        select(assignment)
        .join(status, status.c.employee_id == assignment.c.employee_id)
        .where(assignment.c[REFERENCE_COLUMNS[kind]] == key, status.c.status == "active")
    )
    return [dict(row) for row in db.execute(query).mappings()]


def archive_reference(db, kind, key, values, actor):
    """Archive a reference. Active employees still assigned to it must be moved to another one,
    which is recorded as a dated assignment change (or a correction on a date that already has one)."""
    table = reference_table(kind)
    primary_key = m.primary_key(table)
    reference = fetch_one(db, table, key, primary_key)
    require(reference["active"], "ALREADY_ARCHIVED", f"{reference['name']} is already archived.", 409)
    reason = check_reason(values.get("reason") or f"{reference['name']} archived")
    assigned = assigned_employees(db, kind, key)
    target = values.get("move_to")
    if assigned:
        require(
            target,
            "REFERENCE_IN_USE",
            f"{len(assigned)} active employees are assigned to {reference['name']}; choose where to move them.",
            409,
            field="move_to",
        )
        require(target != key, "INVALID_MOVE", "Move employees to a different entry.", field="move_to")
        active_reference(db, table, target)
        effective = values.get("effective_date") or date.today()
        check_dates(effective)
        require(
            all(current["effective_date"] <= effective for current in assigned),
            "NOT_AFTER_LATEST",
            "Some employees have assignment changes after this date; choose a later effective date.",
            field="effective_date",
        )
        column = REFERENCE_COLUMNS[kind]
        versions, audits = [], []
        for current in assigned:
            same_date = current["effective_date"] == effective
            fields = {**{field: current[field] for field in m.ASSIGNMENT_FIELDS}, column: target}
            revision_no = current["revision_no"] + 1 if same_date else 1
            version = version_row(
                "employee_id", current["employee_id"], effective, reason, actor, fields, revision_no=revision_no
            )
            versions.append(version)
            action = "correction" if same_date else "revision"
            audits.append(audit_row(actor, "assignment", current["employee_id"], action, reason, version["id"]))
        insert_many(db, m.assignments, versions)
        insert_many(db, m.audit, audits)
    db.execute(update(table).where(primary_key == key).values(active=False))
    record_audit(db, actor, kind, key, "update", reason)
    return {**reference, "active": False, "moved_employees": len(assigned)}


# --- Effective-dated versions --------------------------------------------------------------------


def check_dates(effective, joining=None, field="effective_date"):
    require(effective <= date.today(), "FUTURE_DATE", "Future dates are not supported.", field=field)
    require(
        joining is None or effective >= joining,
        "BEFORE_JOINING_DATE",
        "Effective date predates joining date.",
        field=field,
    )


def check_reason(reason):
    require(
        isinstance(reason, str) and 0 < len(reason.strip()) <= 500,
        "MISSING_REASON",
        "Provide a change reason.",
        field="reason",
    )
    return reason.strip()


def version_row(parent, parent_id, effective, reason, actor, fields, *, revision_no=1, batch_id=None):
    return {
        "id": m.uid(),
        parent: parent_id,
        "effective_date": effective,
        "revision_no": revision_no,
        "reason": reason,
        "recorded_by": actor,
        "import_batch_id": batch_id,
        **fields,
    }


def latest_version(db, table, parent, key, as_of):
    """The version of a parent record in effect on a date: latest date, then highest revision."""
    row = (
        db.execute(
            select(table)
            .where(table.c[parent] == key, table.c.effective_date <= as_of)
            .order_by(table.c.effective_date.desc(), table.c.revision_no.desc())
            .limit(1)
        )
        .mappings()
        .first()
    )
    return dict(row) if row else None


def add_version(db, table, parent, key, values, actor, entity_type, *, joining=None):
    """Append a version. A new date needs a revision; an existing date needs an explicit correction
    of the latest version on that date."""
    effective = values["effective_date"]
    check_dates(effective, joining)
    previous = latest_version(db, table, parent, key, effective)
    same_date = previous is not None and previous["effective_date"] == effective
    correction = values.get("operation") == "correction"
    require(
        correction == same_date,
        "DATE_CONFLICT",
        "Same-date changes require an explicit correction; new dates require a revision.",
        409,
    )
    require(
        not correction or values.get("corrected_version_id") == previous["id"],
        "CORRECTION_CONFLICT",
        "Correction must target the latest version on that date.",
        409,
    )
    reason = check_reason(values.get("reason"))
    fields = {k: v for k, v in values.items() if k in table.c and k not in SYSTEM_COLUMNS | {parent, "reason"}}
    revision_no = previous["revision_no"] + 1 if same_date else 1
    version = insert_row(db, table, version_row(parent, key, effective, reason, actor, fields, revision_no=revision_no))
    action = "correction" if same_date else "revision"
    record_audit(db, actor, entity_type, key, action, reason, version_id=version["id"])
    return version


def version_history(db, table, parent, key, page, size):
    condition = table.c[parent] == key
    total = db.scalar(select(func.count()).select_from(table).where(condition))
    items = db.execute(
        select(table)
        .where(condition)
        .order_by(table.c.effective_date.desc(), table.c.revision_no.desc())
        .offset((page - 1) * size)
        .limit(size)
    ).mappings()
    return {"items": [dict(row) for row in items], "total": total, "page": page, "page_size": size}


# --- Endpoints -----------------------------------------------------------------------------------

router = APIRouter()


def _reference_order(table):
    return (table.c.level, table.c.name) if "level" in table.c else (table.c.code,)


@router.get("/reference-data", response_model=References)
def refs(db: Db, actor: Actor):
    revision = current_revision(db)
    references = {
        kind: [dict(row) for row in db.execute(select(table).order_by(*_reference_order(table))).mappings()]
        for kind, table in REFERENCE_TABLES.items()
    }
    return response({**references, "data_revision": revision})


@router.post("/reference-data/{kind}", status_code=201, response_model=Reference)
def create_ref(kind: str, body: ReferenceCreate, db: Db, actor: Actor):
    lock_organization(db, body.expected_data_revision)
    return mutation_response(db, create_reference(db, kind, body.model_dump(), actor["id"]), 201)


@router.patch("/reference-data/{kind}/{key}", response_model=Reference)
def edit_ref(kind: str, key: str, body: ReferenceEdit, db: Db, actor: Actor):
    lock_organization(db, body.expected_data_revision)
    table = reference_table(kind)
    primary_key = m.primary_key(table)
    previous = fetch_one(db, table, key, primary_key)
    values = body.model_dump(exclude_unset=True, exclude={"expected_data_revision"})
    require(values and all(v is not None for v in values.values()), "NO_CHANGES", "Provide reference changes.")
    require(
        "level" not in values or kind == "job_grades",
        "LEVEL_FOR_GRADES_ONLY",
        "Only grades have a level.",
        field="level",
    )
    if previous["active"] and values.get("active") is False:
        require(
            not assigned_employees(db, kind, key),
            "REFERENCE_IN_USE",
            "Active employees are assigned to this entry; archive it with a move instead.",
            409,
        )
    db.execute(update(table).where(primary_key == key).values(**values))
    record_audit(db, actor["id"], kind, key, "update", "Reference update")
    return mutation_response(db, {**previous, **values})


@router.post("/reference-data/{kind}/{key}/archive", response_model=ArchivedReference)
def archive_ref(kind: str, key: str, body: ReferenceArchive, db: Db, actor: Actor):
    lock_organization(db, body.expected_data_revision)
    return mutation_response(db, archive_reference(db, kind, key, body.model_dump(), actor["id"]))


@router.get("/audit-events", response_model=Page[AuditEvent])
def audit(
    db: Db,
    actor: Actor,
    page: PageNumber = 1,
    page_size: PageSize = 25,
    entity_type: str | None = None,
    entity_id: str | None = None,
    action: str | None = None,
    actor_id: str | None = None,
    import_batch_id: str | None = None,
):
    filters = {
        "entity_type": entity_type,
        "entity_id": entity_id,
        "action": action,
        "actor_id": actor_id,
        "import_batch_id": import_batch_id,
    }
    events = m.audit
    query = (
        select(events)
        .where(*(events.c[column] == value for column, value in filters.items() if value))
        .order_by(events.c.recorded_at.desc(), events.c.id)
    )
    return response(query_page(db, query, page, page_size))


@router.get("/audit-events/{key}", response_model=AuditEvent)
def audit_detail(key: str, db: Db, actor: Actor):
    return response(fetch_one(db, m.audit, key))
