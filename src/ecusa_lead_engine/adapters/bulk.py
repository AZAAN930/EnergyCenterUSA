"""Bounded in-memory CSV and XLSX ZIP extraction."""

import csv
from io import BytesIO, StringIO
from pathlib import Path
from typing import Final
from zipfile import BadZipFile

from openpyxl import load_workbook
from openpyxl.cell.cell import Cell
from openpyxl.utils.exceptions import InvalidFileException

ZIP_HEADERS: Final = {"zip", "zip_code", "zipcode", "postal_code", "postalcode"}
CSV_CONTENT_TYPES: Final = {
    "application/csv",
    "application/vnd.ms-excel",
    "text/csv",
    "text/plain",
}
XLSX_CONTENT_TYPE: Final = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


class BulkUploadError(ValueError):
    """Raised when an uploaded file cannot safely produce ZIP values."""


def extract_zip_codes(data: bytes, filename: str | None, content_type: str | None) -> list[str]:
    """Detect supported content and extract raw ZIP strings without saving the upload."""
    if not data:
        raise BulkUploadError("uploaded file is empty")

    media_type = (content_type or "").partition(";")[0].strip().lower()
    suffix = Path(filename or "").suffix.lower()
    if data.startswith(b"PK\x03\x04"):
        if media_type and media_type not in {XLSX_CONTENT_TYPE, "application/octet-stream"}:
            raise BulkUploadError("uploaded content type does not match an XLSX file")
        return _extract_xlsx(data)
    if suffix == ".xlsx" or media_type == XLSX_CONTENT_TYPE:
        raise BulkUploadError("uploaded file is not a valid XLSX workbook")
    if media_type and media_type not in CSV_CONTENT_TYPES | {"application/octet-stream"}:
        raise BulkUploadError("unsupported upload type; use CSV or XLSX")
    return _extract_csv(data)


def _extract_csv(data: bytes) -> list[str]:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise BulkUploadError("CSV files must use UTF-8 encoding") from exc
    if "\x00" in text:
        raise BulkUploadError("unsupported binary upload; use CSV or XLSX")

    try:
        rows = list(csv.reader(StringIO(text)))
    except csv.Error as exc:
        raise BulkUploadError("CSV content could not be parsed") from exc
    return _values_from_rows(rows)


def _extract_xlsx(data: bytes) -> list[str]:
    try:
        workbook = load_workbook(BytesIO(data), read_only=True, data_only=True)
    except (BadZipFile, InvalidFileException, OSError, ValueError) as exc:
        raise BulkUploadError("XLSX content could not be parsed") from exc

    try:
        worksheet = workbook.active
        if worksheet is None:
            raise BulkUploadError("XLSX workbook has no active worksheet")
        rows = [list(row) for row in worksheet.iter_rows()]
        return _values_from_cells(rows)
    finally:
        workbook.close()


def _values_from_rows(rows: list[list[str]]) -> list[str]:
    nonempty = [row for row in rows if any(value.strip() for value in row)]
    if not nonempty:
        raise BulkUploadError("uploaded file contains no ZIP codes")
    header_index = _header_index(nonempty[0])
    start = 1 if header_index is not None else 0
    column = header_index or 0
    values = [row[column].strip() for row in nonempty[start:] if len(row) > column]
    return _require_values(values)


def _values_from_cells(rows: list[list[Cell]]) -> list[str]:
    nonempty = [row for row in rows if any(cell.value not in (None, "") for cell in row)]
    if not nonempty:
        raise BulkUploadError("uploaded file contains no ZIP codes")
    header_values = [
        str(cell.value).strip() if cell.value is not None else "" for cell in nonempty[0]
    ]
    header_index = _header_index(header_values)
    start = 1 if header_index is not None else 0
    column = header_index or 0
    values = [
        _xlsx_cell_text(row[column])
        for row in nonempty[start:]
        if len(row) > column and row[column].value not in (None, "")
    ]
    return _require_values(values)


def _header_index(row: list[str]) -> int | None:
    for index, value in enumerate(row):
        if value.strip().lower().replace(" ", "_") in ZIP_HEADERS:
            return index
    return None


def _xlsx_cell_text(cell: Cell) -> str:
    value = cell.value
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, int) and _uses_five_digit_number_format(cell.number_format):
        return f"{value:05d}"
    if isinstance(value, float) and value.is_integer():
        integer = int(value)
        if _uses_five_digit_number_format(cell.number_format):
            return f"{integer:05d}"
        return str(integer)
    return str(value).strip()


def _uses_five_digit_number_format(number_format: str) -> bool:
    return number_format.split(";")[0].strip() == "00000"


def _require_values(values: list[str]) -> list[str]:
    usable = [value for value in values if value]
    if not usable:
        raise BulkUploadError("uploaded file contains no ZIP codes")
    return usable
