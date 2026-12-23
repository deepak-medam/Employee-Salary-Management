from datetime import date, datetime
from decimal import Decimal
from io import BytesIO
from zipfile import ZipFile

import pytest
from openpyxl import Workbook
from support import make_settings, xlsx_bytes

from app.core import DomainError
from app.imports import check_upload, parse_amount, parse_date, read_rows

SETTINGS = make_settings()


def error_code(call):
    with pytest.raises(DomainError) as info:
        call()
    return info.value.code


def zip_bytes(*names):
    out = BytesIO()
    with ZipFile(out, "w") as archive:
        for name in names:
            archive.writestr(name, "x")
    return out.getvalue()


# --- Upload checks -------------------------------------------------------------------------------


def test_check_upload_rejects_unsupported_or_oversized_files():
    assert error_code(lambda: check_upload("legacy.xls", b"123", SETTINGS)) == "UNSUPPORTED_FILE"
    assert error_code(lambda: check_upload("x.xlsm", b"123", SETTINGS)) == "UNSUPPORTED_FILE"
    assert error_code(lambda: check_upload("x.csv", b"", SETTINGS)) == "UPLOAD_LIMIT"
    assert error_code(lambda: check_upload("x.csv", b"123", make_settings(upload_limit=2))) == "UPLOAD_LIMIT"
    assert error_code(lambda: check_upload("x.xlsx", b"not a zip", SETTINGS)) == "INVALID_WORKBOOK"


@pytest.mark.parametrize(
    "entry",
    [
        "xl/vbaProject.bin",
        "../escape.xml",
        "xl/../../escape.xml",
        "/absolute.xml",
        "C:/evil.xml",
        "xl\\..\\..\\evil.xml",
    ],
)
def test_check_upload_rejects_unsafe_archives(entry):
    blob = zip_bytes("[Content_Types].xml", entry)
    assert error_code(lambda: check_upload("x.xlsx", blob, SETTINGS)) == "UNSAFE_WORKBOOK"


def test_check_upload_accepts_ordinary_workbooks():
    check_upload("x.xlsx", zip_bytes("[Content_Types].xml", "xl/worksheets/sheet1.xml"), SETTINGS)
    check_upload("x.xlsx", xlsx_bytes(["ID"], ["1"]), SETTINGS)


def test_check_upload_rejects_archives_that_expand_too_far():
    blob = zip_bytes("a.xml", "b.xml")
    assert error_code(lambda: check_upload("x.xlsx", blob, make_settings(expanded_limit=1))) == "EXPANDED_LIMIT"


# --- Reading rows --------------------------------------------------------------------------------


def test_csv_rows_skip_blanks_and_keep_row_numbers():
    data = "\ufeffEmployee ID, Name ,,Office\n 001 ,Avery,ignored,\n\n,,,\n002,Taylor,,Pune\n".encode()
    headers, rows = read_rows("people.csv", data, SETTINGS)
    assert headers == ["Employee ID", "Name", "Office"]
    assert rows == [
        (2, {"Employee ID": "001", "Name": "Avery"}),
        (5, {"Employee ID": "002", "Name": "Taylor", "Office": "Pune"}),
    ]


def test_workbook_cells_keep_their_types():
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["ID", "Joined", "Salary", "Bonus", "Total"])
    sheet.append([123, datetime(2025, 1, 2), 1234.5, 10, "=C2+D2"])
    sheet["A2"].number_format = "000000"
    workbook.create_sheet("Ignored").append(["Not read"])
    out = BytesIO()
    workbook.save(out)
    _, [(number, cells)] = read_rows("pay.xlsx", out.getvalue(), SETTINGS)
    assert number == 2
    assert cells["ID"] == "000123"  # Zero-padded format keeps leading zeros.
    assert cells["Joined"] == date(2025, 1, 2)
    assert cells["Salary"] == Decimal("1234.5") and cells["Bonus"] == Decimal(10)
    assert "Total" not in cells  # openpyxl saves no calculated value, so the formula cell is blank.


def test_file_level_problems():
    assert error_code(lambda: read_rows("x.csv", b",,\n1,2,3\n", SETTINGS)) == "MISSING_HEADER"
    assert error_code(lambda: read_rows("x.csv", b"\xff\xfe\x00bad", SETTINGS)) == "INVALID_CSV"
    wide = (",".join(f"c{i}" for i in range(251)) + "\n").encode()
    assert error_code(lambda: read_rows("x.csv", wide, SETTINGS)) == "SHEET_LIMIT"


# --- Values --------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("₹ 1,23,456.78", Decimal("123456.78")),
        ("INR 5000", Decimal(5000)),
        ("1,234,567", Decimal(1234567)),
        (Decimal("99.5"), Decimal("99.5")),
    ],
)
def test_parse_amount(value, expected):
    assert parse_amount(value) == expected


@pytest.mark.parametrize("value", ["USD 100", "12a", "-5", "1.2.3", ""])
def test_parse_amount_rejects_other_text(value):
    assert error_code(lambda: parse_amount(value)) == "INVALID_AMOUNT"


def test_parse_date():
    assert parse_date("2025-03-02") == date(2025, 3, 2)
    assert parse_date(date(2024, 1, 1)) == date(2024, 1, 1)
    for value in ("02/03/2025", "2025-02-30", Decimal(45000)):
        assert error_code(lambda value=value: parse_date(value)) == "INVALID_DATE"
