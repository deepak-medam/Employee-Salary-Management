"""Spreadsheet-safe CSV and XLSX files, and the table layouts of compensation exports."""

import csv
from datetime import date, datetime
from decimal import Decimal
from io import BytesIO, StringIO

from fastapi.responses import Response
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell

from .models import COMPONENTS
from .population import BAND_POSITIONS

XLSX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
CSV_MEDIA_TYPE = "text/csv; charset=utf-8"
# Leading characters that make spreadsheet applications evaluate a cell as a formula.
FORMULA_PREFIXES = ("=", "+", "-", "@")
SUMMARY_METRICS = (
    "headcount",
    "covered_headcount",
    "missing_measure",
    "total",
    "mean",
    "median",
    "min",
    "max",
    "p25",
    "p75",
    "p90",
)
COMPONENT_FIELDS = ("total", "covered_headcount")
EMPLOYEE_COLUMNS = (
    "employee_code",
    "full_name",
    "country",
    "department_id",
    "job_title_id",
    "grade_id",
    "amount_inr",
    "band_position",
)
BAND_GAP_COLUMNS = ("band_basis", "band_minimum_inr", "band_maximum_inr", "band_gap_inr")


def text_value(value):
    if value is None:
        return ""
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return format(value, "f")
    return str(value)


def safe_csv(value):
    """Prefix a quote so spreadsheet applications show formula-like text instead of running it."""
    value = text_value(value)
    if value.startswith(("\t", "\r", "\n")) or value.lstrip().startswith(FORMULA_PREFIXES):
        return "'" + value
    return value


def _csv_bytes(headers, rows):
    out = StringIO()
    writer = csv.writer(out)
    writer.writerow(safe_csv(value) for value in headers)
    writer.writerows([safe_csv(value) for value in row] for row in rows)
    return out.getvalue().encode("utf-8-sig")


def _xlsx_bytes(headers, rows):
    # Every cell is typed as a string, so no value can be evaluated as a formula.
    workbook = Workbook(write_only=True)
    sheet = workbook.create_sheet("Data")
    for row in (headers, *rows):
        cells = []
        for value in row:
            cell = WriteOnlyCell(sheet, value=text_value(value))
            cell.data_type = "s"
            cells.append(cell)
        sheet.append(cells)
    out = BytesIO()
    workbook.save(out)
    return out.getvalue()


def export_file(headers, rows, format="xlsx", filename="report"):
    if format == "csv":
        data, media_type = _csv_bytes(headers, rows), CSV_MEDIA_TYPE
    else:
        data, media_type = _xlsx_bytes(headers, rows), XLSX_MEDIA_TYPE
    return Response(
        data,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}.{format}"'},
    )


def summary_table(report, body):
    """One row per report group and point, with optional band and component columns."""
    band_columns = BAND_POSITIONS if "band_counts" in body.metrics else ()
    component_columns = COMPONENTS if "component_mix" in body.metrics else ()
    headers = [
        "as_of",
        "measure",
        "group",
        *SUMMARY_METRICS,
        *(f"band_{key}" for key in band_columns),
        *(f"{key}_{field}" for key in component_columns for field in COMPONENT_FIELDS),
    ]
    rows = []
    for point in report.get("points", [report]):
        for group in point["groups"]:
            band_counts = group.get("band_counts") or {}
            component_mix = group.get("component_mix") or {}
            rows.append(
                [
                    point["as_of"],
                    report["measure"],
                    group["label"],
                    *(group.get(metric) for metric in SUMMARY_METRICS),
                    *(band_counts.get(key, 0) for key in band_columns),
                    *(component_mix.get(key, {}).get(field) for key in component_columns for field in COMPONENT_FIELDS),
                ]
            )
    return headers, rows


def employee_table(employees, body, day, data_revision):
    """One row per employee, optionally with band-gap and additional-field columns."""
    headers = [*EMPLOYEE_COLUMNS, "as_of", "measure", "data_revision"]
    rows = [
        [*(employee.get(key) for key in EMPLOYEE_COLUMNS), day, body.measure, data_revision] for employee in employees
    ]
    if body.sort_by == "band_gap":
        headers.extend(BAND_GAP_COLUMNS)
        for row, employee in zip(rows, employees, strict=True):
            band = employee["band_range"] or {}
            row.extend((band.get("comparison_basis"), band.get("minimum"), band.get("maximum"), employee["band_gap"]))
    if body.include_custom_fields:
        custom_headers, custom_rows = custom_field_columns([e["custom_fields"] for e in employees], headers)
        headers.extend(custom_headers)
        for row, values in zip(rows, custom_rows, strict=True):
            row.extend(values)
    return headers, rows


def custom_field_columns(field_sets, existing_headers):
    """Merge per-employee additional fields into sorted, case-insensitively unique columns.

    Returns (headers, rows). A field that collides with an existing header is prefixed "Extra: ".
    """
    labels, normalized = {}, []
    for fields in field_sets:
        for name in fields:
            labels.setdefault(name.casefold(), name)
        normalized.append({name.casefold(): value for name, value in fields.items()})
    keys = sorted(labels)
    used = {header.casefold() for header in existing_headers}
    headers = []
    for key in keys:
        heading = labels[key]
        while heading.casefold() in used:
            heading = "Extra: " + heading
        headers.append(heading)
        used.add(heading.casefold())
    return headers, [[values.get(key) for key in keys] for values in normalized]
