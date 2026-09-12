"""Tests for bounded CSV and XLSX ZIP extraction."""

from io import BytesIO

import pytest
from openpyxl import Workbook

from ecusa_lead_engine.adapters.bulk import BulkUploadError, extract_zip_codes


def test_csv_extracts_raw_zip_values() -> None:
    content = b"zip_code,name\n01234,First\n 56789 ,Second\n01234,Duplicate\n"

    assert extract_zip_codes(content, "zips.csv", "text/csv") == [
        "01234",
        "56789",
        "01234",
    ]


def test_xlsx_preserves_leading_zero_from_string_and_number_format() -> None:
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["zip_code"])
    sheet.append(["01234"])
    sheet.append([1234])
    sheet["A3"].number_format = "00000"
    output = BytesIO()
    workbook.save(output)

    assert extract_zip_codes(
        output.getvalue(),
        "zips.xlsx",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ) == ["01234", "01234"]


def test_bulk_adapter_rejects_empty_upload() -> None:
    with pytest.raises(BulkUploadError, match="empty"):
        extract_zip_codes(b"", "zips.csv", "text/csv")


def test_bulk_adapter_rejects_unsupported_type() -> None:
    with pytest.raises(BulkUploadError, match="unsupported"):
        extract_zip_codes(b"not a PDF", "zips.pdf", "application/pdf")


def test_bulk_adapter_rejects_file_without_zip_values() -> None:
    with pytest.raises(BulkUploadError, match="no ZIP codes"):
        extract_zip_codes(b"zip_code\n", "zips.csv", "text/csv")
