from datetime import date
from decimal import Decimal
from io import BytesIO

import pytest
from openpyxl import load_workbook

from app.exports import custom_field_columns, employee_table, export_file, safe_csv, summary_table, text_value
from app.models import COMPONENTS
from app.reports import Export


@pytest.mark.parametrize("value", ["=SUM(1,2)", "  =1+2", "+1", "-1", "@cmd", "\tx", "\rx", "\nx"])
def test_safe_csv_neutralizes_formula_like_text(value):
    assert safe_csv(value) == "'" + value


@pytest.mark.parametrize(("value", "expected"), [("Avery", "Avery"), ("1.5", "1.5"), (None, ""), (Decimal(-5), "'-5")])
def test_safe_csv_leaves_plain_values(value, expected):
    assert safe_csv(value) == expected


def test_text_value_formats_dates_and_exact_decimals():
    assert text_value(date(2025, 1, 2)) == "2025-01-02"
    assert text_value(Decimal("1E+3")) == "1000"
    assert text_value(Decimal("0.1000")) == "0.1000"
    assert text_value(7) == "7"


def test_csv_export_has_bom_headers_and_attachment_name():
    result = export_file(["name", "ctc"], [["=1+2", Decimal("10.5")]], "csv", "report")
    assert result.media_type.startswith("text/csv")
    assert result.headers["content-disposition"] == 'attachment; filename="report.csv"'
    assert result.body.decode("utf-8-sig").splitlines() == ["name,ctc", "'=1+2,10.5"]
    assert result.body.startswith(b"\xef\xbb\xbf")


def test_xlsx_export_stores_every_cell_as_text():
    result = export_file(["name", "amount"], [["=1+2", Decimal(5)]])
    sheet = load_workbook(BytesIO(result.body)).active
    assert sheet.title == "Data"
    assert sheet["A2"].data_type == "s" and sheet["A2"].value == "=1+2"
    assert sheet["B2"].value == "5"


def group(key, label, **values):
    return {"key": key, "label": label, "headcount": 2, "total": Decimal(300), **values}


def test_summary_table_columns_follow_requested_metrics():
    body = Export(kind="summary", metrics=["headcount", "band_counts", "component_mix"])
    report = {
        "measure": "ctc",
        "as_of": date(2025, 1, 31),
        "groups": [
            group(
                "organization",
                "Organization",
                band_counts={"within": 2},
                component_mix={"base_amount": {"total": Decimal(200), "covered_headcount": 2}},
            )
        ],
    }
    headers, rows = summary_table(report, body)
    assert headers[:5] == ["as_of", "measure", "group", "headcount", "covered_headcount"]
    assert "band_within" in headers and "base_amount_total" in headers
    assert len(headers) == len(rows[0]) == 3 + 11 + 5 + 2 * len(COMPONENTS)
    record = dict(zip(headers, rows[0], strict=True))
    assert record["group"] == "Organization" and record["total"] == 300
    assert record["band_within"] == 2 and record["band_below"] == 0
    assert record["base_amount_total"] == 200 and record["annual_equity_total"] is None


def test_summary_table_flattens_trend_points():
    body = Export(kind="summary")
    report = {
        "measure": "base",
        "points": [
            {"as_of": date(2025, 1, 31), "groups": [group("ENG", "Engineering"), group("OPS", "Operations")]},
            {"as_of": date(2025, 2, 28), "groups": [group("ENG", "Engineering")]},
        ],
    }
    headers, rows = summary_table(report, body)
    assert len(headers) == 14
    assert [(r[0], r[2]) for r in rows] == [
        (date(2025, 1, 31), "Engineering"),
        (date(2025, 1, 31), "Operations"),
        (date(2025, 2, 28), "Engineering"),
    ]


def employee(code, **values):
    return {
        "employee_code": code,
        "full_name": f"Employee {code}",
        "amount_inr": Decimal(100),
        "band_range": None,
        "band_gap": None,
        "custom_fields": {},
        **values,
    }


def test_employee_table_adds_band_gap_and_custom_field_columns():
    body = Export(sort_by="band_gap", include_custom_fields=True)
    rows_in = [
        employee(
            "1",
            band_range={"comparison_basis": "base", "minimum": 10, "maximum": 20},
            band_gap=Decimal(5),
            custom_fields={"Office": "Pune", "employee_code": "x"},
        ),
        employee("2", custom_fields={"office": "Delhi"}),
    ]
    headers, rows = employee_table(rows_in, body, date(2025, 1, 1), 9)
    assert headers[8:11] == ["as_of", "measure", "data_revision"]
    assert headers[11:15] == ["band_basis", "band_minimum_inr", "band_maximum_inr", "band_gap_inr"]
    assert headers[15:] == ["Extra: employee_code", "Office"]
    first, second = (dict(zip(headers, r, strict=True)) for r in rows)
    assert first["band_gap_inr"] == 5 and first["band_basis"] == "base" and first["Office"] == "Pune"
    assert second["band_basis"] is None and second["Office"] == "Delhi"
    assert first["data_revision"] == 9 and first["measure"] == "ctc"


def test_custom_field_columns_merge_case_insensitively():
    headers, rows = custom_field_columns([{"Team": "A"}, {"team": "B", "Cost": "1"}, {}], ["full_name"])
    assert headers == ["Cost", "Team"]
    assert rows == [[None, "A"], ["1", "B"], [None, None]]
