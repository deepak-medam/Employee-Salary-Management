"""Spreadsheet imports. Each row describes one employee, identified by Employee ID.

* A new Employee ID creates the employee. Their first assignment, status and (optional) salary
  take effect on the joining date.
* An existing Employee ID updates name, work email and additional fields directly, and adds a
  dated assignment, status or salary version at the row's Effective Date when those values
  change. Blank cells keep the current values.
* Rows for the same employee apply in file order, so one file can also load history.
* Unrecognized columns are stored as additional fields (for example Office or Cost centre).
  Unknown departments, job titles and grades are created.

Preview validates every row without writing. Import validates again against current data and
writes all rows in one transaction, or nothing if any row is invalid.
"""

import csv
import re
from collections import defaultdict
from contextlib import suppress
from datetime import date, datetime
from decimal import Decimal
from hashlib import sha256
from io import BytesIO, StringIO
from pathlib import Path, PureWindowsPath
from typing import Annotated
from zipfile import BadZipFile, ZipFile

from fastapi import APIRouter, File, Form, Request, UploadFile
from openpyxl import load_workbook
from openpyxl.xml import DEFUSEDXML
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import bindparam, func, select, update

from . import models as m
from .auth import Actor
from .core import Db, DomainError, Page, PageNumber, PageSize, Strict, insert_row, query_page, require, response
from .employees import PAY_FIELDS, check_email, check_status, new_employee_rows, pay_package, require_active, write_rows
from .exports import export_file
from .organization import (
    ASSIGNMENT_REFERENCES,
    audit_row,
    bump_revision,
    check_dates,
    check_reason,
    lock_organization,
    next_grade_level,
    version_row,
)
from .population import latest_versions

# --- Response shapes -----------------------------------------------------------------------------


class ImportColumn(BaseModel):
    header: str
    field: str | None  # Template column it fills; None for an additional field.


class Corrections(Strict):
    """Edits made while previewing: cell values by row number and column name, and rows to leave out."""

    cells: dict[int, dict[str, str]] = Field(default_factory=dict)
    skip: list[int] = Field(default_factory=list)


class ImportRowError(BaseModel):
    row: int
    column: str | None
    value: str | None = None
    message: str


class ImportPreview(BaseModel):
    file_name: str
    data_revision: int
    row_count: int
    columns: list[ImportColumn]
    created_employees: int
    updated_employees: int
    unchanged_employees: int
    new_references: list[str]
    errors: list[ImportRowError]
    skipped_rows: int = 0
    imported_before: bool


class ImportRecord(BaseModel):
    id: str
    actor_id: str
    source_name: str
    source_hash: str
    row_count: int
    created_employees: int
    updated_employees: int
    recorded_at: datetime
    data_revision: int | None = None


# --- Reading files -------------------------------------------------------------------------------

MAX_COLUMNS = 250
MAX_CELL_LENGTH = 4000
MAX_ARCHIVE_ENTRIES = 3000


def check_upload(name, blob, config):
    require(name.lower().endswith((".xlsx", ".csv")), "UNSUPPORTED_FILE", "Upload an XLSX or CSV file.", 415)
    require(0 < len(blob) <= config.upload_limit, "UPLOAD_LIMIT", "File is empty or exceeds the upload limit.", 413)
    if name.lower().endswith(".xlsx"):
        _check_archive(blob, config)


def _check_archive(blob, config):
    """Reject zip bombs, path traversal, and encrypted or macro-enabled workbooks."""
    require(DEFUSEDXML, "XML_PROTECTION_UNAVAILABLE", "XML protection is not available.", 500)
    try:
        with ZipFile(BytesIO(blob)) as archive:
            entries = archive.infolist()
    except BadZipFile as exc:
        raise DomainError("INVALID_WORKBOOK", "Save the workbook as a standard XLSX or CSV.") from exc
    require(
        len(entries) <= MAX_ARCHIVE_ENTRIES and sum(e.file_size for e in entries) <= config.expanded_limit,
        "EXPANDED_LIMIT",
        "Workbook exceeds expanded-size limits.",
        413,
    )
    require(
        not any(e.flag_bits & 1 or "vbaProject" in e.filename or _escapes_archive(e.filename) for e in entries),
        "UNSAFE_WORKBOOK",
        "Encrypted or macro-enabled workbooks are not supported.",
    )


def _escapes_archive(name):
    """Whether a zip entry name is absolute or climbs out of the archive, on any platform."""
    path = PureWindowsPath(name)  # Understands both separators, drives and roots.
    return bool(path.drive or path.root) or ".." in path.parts


def _cell_value(cell):
    value = cell.value
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, int) and re.fullmatch("0{2,100}", cell.number_format or ""):
        # A zero-padded number format such as 000000 keeps the leading zeros of employee IDs.
        return str(value).zfill(len(cell.number_format))
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return Decimal(str(value))
    return value


def _csv_rows(blob):
    try:
        yield from csv.reader(StringIO(blob.decode("utf-8-sig"), newline=""), strict=True)
    except (UnicodeError, csv.Error) as exc:
        raise DomainError("INVALID_CSV", "Use a valid UTF-8 comma-separated CSV file.") from exc


def _xlsx_rows(blob):
    try:
        workbook = load_workbook(BytesIO(blob), read_only=True, data_only=True, keep_links=False)
    except Exception as exc:  # openpyxl raises many types for malformed files
        raise DomainError("INVALID_WORKBOOK", "Unable to read the workbook; save it as XLSX or CSV.") from exc
    try:
        sheet = workbook.worksheets[0]
        sheet.reset_dimensions()  # Some writers save wrong dimensions; read what is really there.
        for cells in sheet.iter_rows():
            yield [_cell_value(cell) for cell in cells]
    finally:
        workbook.close()


def read_rows(name, blob, config):
    """Return (headers, rows) where each row is (spreadsheet row number, {header: value}).

    Blank cells are left out of a row, blank rows are skipped, and text is stripped.
    """
    check_upload(name, blob, config)
    raw = _csv_rows(blob) if name.lower().endswith(".csv") else _xlsx_rows(blob)
    headers, rows = None, []
    for number, values in enumerate(raw, 1):
        values = [(value.strip() or None) if isinstance(value, str) else value for value in values]
        require(
            len(values) <= MAX_COLUMNS and all(len(str(v)) <= MAX_CELL_LENGTH for v in values if v is not None),
            "SHEET_LIMIT",
            f"Keep files within {MAX_COLUMNS} columns and {MAX_CELL_LENGTH} characters per cell.",
            413,
        )
        if headers is None:
            headers = [str(value) if value is not None else None for value in values]
            require(any(headers), "MISSING_HEADER", "Row 1 must contain column headers.")
            continue
        cells = {header: value for header, value in zip(headers, values, strict=False) if header and value is not None}
        if not cells:
            continue
        rows.append((number, cells))
    require(headers is not None, "MISSING_HEADER", "Row 1 must contain column headers.")
    return [header for header in headers if header], rows


def parse_date(value):
    """A spreadsheet date cell or ISO YYYY-MM-DD text."""
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value))
    except ValueError as exc:
        raise DomainError("INVALID_DATE", "Use a date cell or YYYY-MM-DD.") from exc


def parse_amount(value):
    """A number cell, or text such as "₹ 1,23,456.50" (amounts are always INR)."""
    if isinstance(value, Decimal):
        return value
    text = re.sub(r"^(₹|INR)\s*", "", str(value), flags=re.IGNORECASE).replace(",", "").strip()
    require(re.fullmatch(r"\d+(\.\d+)?", text), "INVALID_AMOUNT", "Enter a plain INR amount.")
    return Decimal(text)


# --- Columns ------------------------------------------------------------------------------------

# Recognized fields and their template headers.
COLUMNS = {
    "employee_code": "Employee ID",
    "full_name": "Full Name",
    "work_email": "Work Email",
    "joining_date": "Joining Date",
    "effective_date": "Effective Date",
    "country": "Country",
    "department": "Department",
    "job_title": "Job Title",
    "grade": "Grade",
    "status": "Status",
    "frequency": "Pay Frequency",
    "base_amount": "Base Salary",
    "fixed_allowance_amount": "Fixed Allowance",
    "annual_variable": "Annual Variable",
    "annual_employer_contributions": "Employer Contributions",
    "annual_benefits": "Annual Benefits",
    "annual_equity": "Annual Equity",
    "reason": "Reason",
    "currency": "Currency",
}
# Other common spellings, written in normalized form (see _normalize).
ALIASES = {
    "staff id": "employee_code",
    "staff number": "employee_code",
    "employee code": "employee_code",
    "employee number": "employee_code",
    "name": "full_name",
    "employee name": "full_name",
    "email": "work_email",
    "division": "department",
    "title": "job_title",
    "job grade": "grade",
    "employment status": "status",
    "frequency": "frequency",
    "pay currency": "currency",
}
# Name columns resolved to organization references, by the assignment field they fill.
REFERENCE_COLUMNS = {"department": "department_id", "job_title": "job_title_id", "grade": "grade_id"}
# Dated record kinds: (version table, audit entity type).
VERSIONED = {
    "assignment": (m.assignments, "assignment"),
    "status": (m.statuses, "status"),
    "pay": (m.compensations, "compensation"),
}
DEFAULT_REASON = "Spreadsheet import"
MAX_EXTRA_FIELDS = 250


def _normalize(header):
    return re.sub(r"[\s_-]+", " ", header.strip().casefold())


KNOWN_HEADERS = {
    **{_normalize(field): field for field in COLUMNS},
    **{_normalize(label): field for field, label in COLUMNS.items()},
    **ALIASES,
}


def match_columns(headers):
    """Map each header to its field, or to None for an additional field."""
    seen, repeated = set(), []
    for header in headers:
        key = _normalize(header)
        if key in seen and header not in repeated:
            repeated.append(header)
        seen.add(key)
    require(not repeated, "DUPLICATE_COLUMN", f"Columns appear more than once: {', '.join(repeated)}.")
    fields = {header: KNOWN_HEADERS.get(_normalize(header)) for header in headers}
    matched = [field for field in fields.values() if field]
    duplicates = sorted({COLUMNS[field] for field in matched if matched.count(field) > 1})
    require(not duplicates, "DUPLICATE_COLUMN", f"More than one column means: {', '.join(duplicates)}.")
    require("employee_code" in matched, "MISSING_EMPLOYEE_ID", "Add an Employee ID column.")
    return fields


def template_headers():
    return [label for field, label in COLUMNS.items() if field != "currency"]


def _natural_order(row):
    """Sort key for names with numbers: "Grade 2" before "Grade 10"."""
    return [int(part) if part.isdigit() else part.casefold() for part in re.split(r"(\d+)", row["name"])]


def reference_code(name):
    """A reference code derived from a display name, e.g. "Field Sales" -> "FIELD_SALES"."""
    return re.sub(r"[^A-Z0-9]+", "_", name.upper()).strip("_")[:60]


# --- Cells ---------------------------------------------------------------------------------------


def _text(limit):
    def parse(value):
        text = value.isoformat() if isinstance(value, date) else str(value)
        require(len(text) <= limit, "TOO_LONG", f"Use at most {limit} characters.")
        return text

    return parse


PARSERS = {
    "employee_code": _text(100),
    "full_name": _text(200),
    "work_email": _text(254),
    "joining_date": parse_date,
    "effective_date": parse_date,
    "country": lambda value: str(value).upper(),
    "department": _text(120),
    "job_title": _text(120),
    "grade": _text(120),
    "status": lambda value: str(value).lower(),
    "frequency": lambda value: str(value).lower(),
    "reason": _text(500),
    **dict.fromkeys(m.COMPONENTS, parse_amount),
}


def _parse_row(cells, fields):
    """Split a row into parsed known fields and additional fields. Errors name their field."""
    values, extra = {}, {}
    for header, value in cells.items():
        field = fields[header]
        try:
            if field is None:
                extra[header] = _text(500)(value)
            elif field == "currency":
                require(str(value).upper() in ("INR", "₹"), "INR_REQUIRED", "Amounts must be in INR.")
            else:
                values[field] = PARSERS[field](value)
        except DomainError as exc:
            exc.field = exc.field or field or header
            raise
    return values, extra


# --- Preloaded data ------------------------------------------------------------------------------


class References:
    """Countries, plus departments, titles and grades matched by name or code (ignoring case).

    Unknown department, title and grade names become new references.
    """

    def __init__(self, db):
        self.countries = {row.code: row.active for row in db.execute(select(m.countries))}
        self.tables = {column: ASSIGNMENT_REFERENCES[key] for column, key in REFERENCE_COLUMNS.items()}
        self.keys = {column: {} for column in REFERENCE_COLUMNS}
        for column, table in self.tables.items():
            for row in db.execute(select(table)).mappings():
                for key in (row["code"], row["name"]):
                    self.keys[column].setdefault(key.casefold(), dict(row))

    def country(self, code):
        require(code in self.countries, "INVALID_REFERENCE", f"Unknown country {code}.", field="country")
        return {"id": code, "name": code, "active": self.countries[code]}

    def resolve(self, column, name):
        """Return the reference row for a name or code, creating an unsaved one if unknown."""
        keys, code = self.keys[column], reference_code(name)
        row = keys.get(name.casefold()) or keys.get(code.casefold())
        if row is None:
            require(code, "INVALID_REFERENCE", "Use a name with letters or digits.", field=column)
            row = {"id": m.uid(), "code": code, "name": name, "active": True, "unsaved": True}
            keys[name.casefold()] = keys[code.casefold()] = row
        return row


def _load_employees(db, codes):
    """Preload current assignments and pay, plus the effective status on each recorded date."""
    rows = db.execute(select(m.employees).where(m.employees.c.employee_code.in_(codes))).mappings()
    states = {row["id"]: {"row": dict(row), "pay": None, "statuses": {}} for row in rows}
    day = date.today()
    for kind, table in (("assignment", m.assignments), ("pay", m.compensations)):
        latest = latest_versions(table, "employee_id", day)
        for version in db.execute(select(latest).where(latest.c.employee_id.in_(states))).mappings():
            states[version["employee_id"]][kind] = dict(version)
    statuses = m.statuses.c
    history = (
        select(statuses.employee_id, statuses.effective_date, statuses.status)
        .where(statuses.employee_id.in_(states), statuses.effective_date <= day)
        .order_by(statuses.effective_date, statuses.revision_no)
    )
    for employee_id, effective, status in db.execute(history):
        states[employee_id]["statuses"][effective] = status
    return {state["row"]["employee_code"]: state for state in states.values()}


# --- Planning ------------------------------------------------------------------------------------


class Plan:
    """All writes of an import, built and validated in memory before anything is written."""

    def __init__(self, db, actor, batch_id, fields, rows):
        self.actor, self.batch_id, self.fields = actor, batch_id, fields
        code_header = next(header for header, field in fields.items() if field == "employee_code")
        codes = set()
        for _, cells in rows:
            with suppress(KeyError, DomainError):  # The row reports its own missing or invalid Employee ID.
                codes.add(_text(100)(cells[code_header]))
        self.references = References(db)
        self.employees = _load_employees(db, codes)
        self.inserts = defaultdict(list)  # table -> new rows
        self.identity_updates = {}  # existing employee id -> updated employee row
        self.created, self.updated, self.unchanged = set(), set(), set()
        self.new_references = []
        self.errors = []

    def add(self, number, cells):
        """Validate and plan one row; an invalid row is recorded as an error and changes nothing."""
        try:
            values, extra = _parse_row(cells, self.fields)
            require(
                values.get("employee_code"), "MISSING_EMPLOYEE_ID", "Employee ID is required.", field="employee_code"
            )
            state = self.employees.get(values["employee_code"])
            if state is None:
                self._create(values, extra)
            else:
                self._update(state, values, extra)
        except DomainError as exc:
            self.errors.append({"row": number, "field": exc.field, "message": exc.message})

    def _assignment(self, values, current):
        """The row's assignment over the current one, and any new references it needs.

        An employee may keep an archived reference, but cannot be moved into one.
        """
        assignment, new = dict(current), []
        for column, key in {"country": "country", **REFERENCE_COLUMNS}.items():
            if column not in values:
                continue
            if column == "country":
                reference = self.references.country(values[column])
            else:
                reference = self.references.resolve(column, values[column])
            require(
                reference["active"] or reference["id"] == current.get(key),
                "INVALID_REFERENCE",
                f"{reference['name']} is archived.",
                field=column,
            )
            assignment[key] = reference["id"]
            if reference.get("unsaved"):
                new.append((column, reference))
        return assignment, new

    def _create(self, values, extra):
        missing = [
            field
            for field in ("full_name", "joining_date", "country", "department", "job_title", "grade")
            if field not in values
        ]
        require(
            not missing,
            "MISSING_ASSIGNMENT",
            f"New employees need: {', '.join(COLUMNS[field] for field in missing)}.",
            field=missing[0] if missing else None,
        )
        assignment, new = self._assignment(values, {})
        require(
            values.get("effective_date", values.get("joining_date")) == values.get("joining_date"),
            "EFFECTIVE_DATE_IS_JOINING_DATE",
            "A new employee's first records take effect on the Joining Date; leave Effective Date blank.",
            field="effective_date",
        )
        has_pay = any(key in values for key in m.COMPONENTS)
        rows = new_employee_rows(
            {
                **values,
                **assignment,
                "custom_fields": extra,
                "compensation": {"frequency": "annual", **values} if has_pay else None,
            },
            self.actor,
            batch_id=self.batch_id,
        )
        self._save_references(new)
        for table, table_rows in rows.items():
            self.inserts[table].extend(table_rows)
        employee = rows[m.employees][0]
        self.employees[employee["employee_code"]] = {
            "row": employee,  # Later rows for this employee edit the row before it is inserted.
            "assignment": rows[m.assignments][0],
            "statuses": {employee["joining_date"]: rows[m.statuses][0]["status"]},
            "pay": rows.get(m.compensations, [None])[0],
        }
        self.created.add(employee["id"])

    def _update(self, state, values, extra):
        employee = state["row"]
        require(
            values.get("joining_date", employee["joining_date"]) == employee["joining_date"],
            "JOINING_DATE_LOCKED",
            "An existing employee's joining date cannot be changed by import.",
            field="joining_date",
        )
        reason = check_reason(values.get("reason", DEFAULT_REASON))
        identity = self._identity_changes(employee, values, extra)
        assignment, new = self._assignment(values, {k: state["assignment"][k] for k in m.ASSIGNMENT_FIELDS})

        changes = {}  # kind -> version fields
        if any(state["assignment"][k] != v for k, v in assignment.items()):
            changes["assignment"] = assignment
        effective = values.get("effective_date")
        history = state["statuses"]
        status_on_date = next(
            (status for day, status in reversed(history.items()) if effective is None or day <= effective), None
        )
        if "status" in values:
            check_status(values["status"])
        status = values.get("status", status_on_date)
        if status != status_on_date:
            changes["status"] = {"status": status}
        if any(key in values for key in ("frequency", *m.COMPONENTS)):
            current = state["pay"] or {}
            pay = pay_package({key: values.get(key, current.get(key)) for key in PAY_FIELDS})
            if any(current.get(key) != pay[key] for key in ("frequency", *m.COMPONENTS)):
                changes["pay"] = pay

        if changes:
            require(effective, "MISSING_EFFECTIVE_DATE", "Enter the change's Effective Date.", field="effective_date")
            check_dates(effective, employee["joining_date"])
            for kind in changes:
                latest = (
                    next(reversed(history), None) if kind == "status" else (state[kind] or {}).get("effective_date")
                )
                require(
                    latest is None or effective > latest,
                    "NOT_AFTER_LATEST",
                    f"Effective Date must be after the current {kind} record ({latest}). "
                    "Correct earlier records in the app.",
                    field="effective_date",
                )
            if "pay" in changes:
                require_active(status)
        if not identity and not changes:
            if employee["id"] not in self.created | self.updated:
                self.unchanged.add(employee["id"])
            return

        self._save_references(new)
        if identity:
            employee.update(identity)
            if employee["id"] not in self.created:  # New employees are inserted with their final values.
                self.identity_updates[employee["id"]] = employee
            self._audit(employee["id"], "employee", "update", reason)
        for kind, fields in changes.items():
            table, entity_type = VERSIONED[kind]
            version = version_row(
                "employee_id", employee["id"], effective, reason, self.actor, fields, batch_id=self.batch_id
            )
            self.inserts[table].append(version)
            self._audit(employee["id"], entity_type, "revision", reason, version["id"])
            if kind == "status":
                history[effective] = fields["status"]
            else:
                state[kind] = version
        if employee["id"] not in self.created:
            self.updated.add(employee["id"])
            self.unchanged.discard(employee["id"])

    @staticmethod
    def _identity_changes(employee, values, extra):
        """Changed name, work email and additional fields (merged by name, ignoring case)."""
        identity = {key: values[key] for key in ("full_name", "work_email") if key in values}
        check_email(identity.get("work_email"))
        merged = dict(employee["custom_fields"])
        names = {name.casefold(): name for name in merged}
        for name, value in extra.items():
            merged[names.get(name.casefold(), name)] = value
        require(len(merged) <= MAX_EXTRA_FIELDS, "EXTRA_FIELD_LIMIT", "Use at most 250 additional fields.")
        identity["custom_fields"] = merged
        return {key: value for key, value in identity.items() if employee[key] != value}

    def _audit(self, entity_id, entity_type, action, reason, version_id=None):
        row = audit_row(self.actor, entity_type, entity_id, action, reason, version_id, self.batch_id)
        self.inserts[m.audit].append(row)

    def number_new_grades(self, next_level):
        """Give new grades the next levels in natural name order ("Grade 2" before "Grade 10"), so the
        order of rows in the file does not matter."""
        for level, row in enumerate(sorted(self.inserts[m.job_grades], key=_natural_order), next_level):
            row["level"] = level

    def _save_references(self, new):
        for column, reference in new:
            if reference.pop("unsaved", False):  # Another row may already have saved it.
                table = self.references.tables[column]
                self.inserts[table].append({key: reference[key] for key in ("id", "code", "name")})
                self.new_references.append(f"{COLUMNS[column]}: {reference['name']}")
                self._audit(reference["id"], table.name, "create", "Created by spreadsheet import")


def apply_corrections(rows, fields, corrections):
    """Apply cell edits made in the preview and leave out skipped rows.

    An edit names a column by its header, or by a template column the file does not have (which
    adds it). A blank edit clears the cell.
    """
    labels = {label.casefold(): field for field, label in COLUMNS.items()}
    for edits in corrections.cells.values():
        for column in edits:
            if column not in fields:
                field = labels.get(column.casefold())
                require(
                    field is not None and field not in fields.values(),
                    "UNKNOWN_COLUMN",
                    f"Unknown column {column}.",
                )
                fields[column] = field
    skip = set(corrections.skip)
    corrected = []
    for number, cells in rows:
        if number in skip:
            continue
        cells = dict(cells)
        for column, value in corrections.cells.get(number, {}).items():
            if value.strip():
                cells[column] = value.strip()
            else:
                cells.pop(column, None)
        if cells:
            corrected.append((number, cells))
    return corrected


def plan_import(db, actor, name, blob, config, corrections, batch_id=None):
    """Read, correct and validate a whole file. Returns (plan, header-to-field mapping, rows, skipped)."""
    headers, rows = read_rows(name, blob, config)
    fields = match_columns(headers)
    corrected = apply_corrections(rows, fields, corrections)
    plan = Plan(db, actor, batch_id, fields, corrected)
    for number, cells in corrected:
        plan.add(number, cells)
    plan.number_new_grades(next_grade_level(db))
    return plan, fields, corrected, len(rows) - len(corrected)


def _display(value):
    """A cell value as the text a person would type to correct it."""
    if isinstance(value, datetime):
        value = value.date()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return None if value is None else str(value)


# --- Public operations ---------------------------------------------------------------------------


def preview(db, actor, name, blob, config, corrections):
    """What importing the corrected file would do, and every row error, without writing anything."""
    revision = lock_organization(db, read=True)["data_revision"]
    plan, fields, rows, skipped = plan_import(db, actor, name, blob, config, corrections)
    headers = {field: header for header, field in fields.items() if field} | {
        header: header for header, field in fields.items() if field is None
    }
    cells = dict(rows)

    def row_error(error):
        column = headers.get(error["field"]) or COLUMNS.get(error["field"])
        value = cells[error["row"]].get(column) if column else None
        return {"row": error["row"], "column": column, "value": _display(value), "message": error["message"]}

    imported_before = db.scalar(
        select(func.count()).select_from(m.batches).where(m.batches.c.source_hash == sha256(blob).hexdigest())
    )
    return {
        "file_name": name,
        "data_revision": revision,
        "row_count": len(rows),
        "columns": [{"header": header, "field": COLUMNS.get(field)} for header, field in fields.items()],
        "created_employees": len(plan.created),
        "updated_employees": len(plan.updated),
        "unchanged_employees": len(plan.unchanged),
        "new_references": plan.new_references,
        "errors": [row_error(error) for error in plan.errors],
        "skipped_rows": skipped,
        "imported_before": bool(imported_before),
    }


def commit(db, actor, name, blob, config, expected_revision, corrections):
    """Import the corrected file against current data: everything is written, or nothing if any row is invalid."""
    lock_organization(db, expected_revision)
    batch_id = m.uid()
    plan, _, rows, _ = plan_import(db, actor, name, blob, config, corrections, batch_id)
    require(not plan.errors, "IMPORT_INVALID", f"{len(plan.errors)} rows have errors. Preview the file again.")
    batch = insert_row(
        db,
        m.batches,
        {
            "id": batch_id,
            "actor_id": actor,
            "source_name": name[:255],
            "source_hash": sha256(blob).hexdigest(),
            "row_count": len(rows),
            "created_employees": len(plan.created),
            "updated_employees": len(plan.updated),
        },
    )
    write_rows(db, plan.inserts)
    if plan.identity_updates:
        db.execute(
            update(m.employees).where(m.employees.c.id == bindparam("employee_id")),
            [
                {
                    "employee_id": e["id"],
                    "full_name": e["full_name"],
                    "work_email": e["work_email"],
                    "custom_fields": e["custom_fields"],
                }
                for e in plan.identity_updates.values()
            ],
        )
    return {**batch, "data_revision": bump_revision(db)}


# --- Endpoints -----------------------------------------------------------------------------------

router = APIRouter()
Upload = Annotated[UploadFile, File(description="XLSX or CSV file")]


CorrectionsForm = Annotated[str | None, Form(description="JSON corrections made in the preview")]


def _read(request, file):
    """The uploaded file's name and bytes; reading one byte past the limit is enough to reject it."""
    return Path(file.filename or "upload").name, file.file.read(request.app.state.config.upload_limit + 1)


def _corrections(text):
    try:
        return Corrections.model_validate_json(text) if text else Corrections()
    except ValidationError as exc:
        raise DomainError("INVALID_CORRECTIONS", "Corrections are not in the expected format.") from exc


@router.get("/imports/template")
def import_template(actor: Actor):
    return export_file(template_headers(), [], "xlsx", "employee-import-template")


@router.post("/imports/preview", response_model=ImportPreview)
def preview_import(request: Request, file: Upload, db: Db, actor: Actor, corrections: CorrectionsForm = None):
    name, blob = _read(request, file)
    return response(preview(db, actor["id"], name, blob, request.app.state.config, _corrections(corrections)))


@router.post("/imports", status_code=201, response_model=ImportRecord)
def import_file(
    request: Request,
    file: Upload,
    expected_data_revision: Annotated[int, Form(ge=0)],
    db: Db,
    actor: Actor,
    corrections: CorrectionsForm = None,
):
    name, blob = _read(request, file)
    config = request.app.state.config
    record = commit(db, actor["id"], name, blob, config, expected_data_revision, _corrections(corrections))
    return response(record, 201)


@router.get("/imports", response_model=Page[ImportRecord])
def import_history(db: Db, actor: Actor, page: PageNumber = 1, page_size: PageSize = 25):
    query = select(m.batches).order_by(m.batches.c.recorded_at.desc(), m.batches.c.id)
    return response(query_page(db, query, page, page_size))
