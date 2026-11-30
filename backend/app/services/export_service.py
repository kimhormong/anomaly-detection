"""Excel (.xlsx) workbook for the device data export.

Values keep their types (numbers stay numbers, timestamps are Excel dates in
UTC) and every text cell is written as text, so nothing a device sends can run
as a formula.
"""

import tempfile
from datetime import UTC, datetime

from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

from app.models.anomaly import AnomalyRecord

# Excel's row limit, less the header.
MAX_ROWS = 1_048_575

COLUMNS: list[tuple[str, str, int]] = [
    # (field, header, width)
    ("timestamp", "Timestamp (UTC)", 24),
    ("product_id", "Product ID", 44),
    ("raw_score", "Raw score", 12),
    ("normalized_score", "Normalized score", 17),
    ("latency_ms", "Latency (ms)", 13),
    ("model_name", "Model name", 18),
    ("model_version", "Model version", 26),
    ("review", "Review", 11),
    ("image_url", "Image", 60),
    ("id", "Result ID", 36),
]
NUMBER_FORMATS = {
    "raw_score": "0.0000",
    "normalized_score": "0.0000",
    "latency_ms": "0.0",
    "timestamp": "yyyy-mm-dd hh:mm:ss",
}


def _cell(sheet, value, field: str | None = None, bold: bool = False):
    if isinstance(value, datetime):
        # Excel has no time zones; store UTC wall-clock time.
        value = value.astimezone(UTC).replace(tzinfo=None)
    cell = WriteOnlyCell(sheet, value=value)
    if isinstance(value, str):
        cell.data_type = "s"  # never a formula
    if field in NUMBER_FORMATS:
        cell.number_format = NUMBER_FORMATS[field]
    if bold:
        cell.font = Font(bold=True)
    return cell


def build_workbook(
    rows: list[tuple[AnomalyRecord, str | None]],
    about: list[tuple[str, str]],
    truncated: bool,
):
    """Returns an open temporary file holding the workbook, positioned at the start."""
    book = Workbook(write_only=True)
    data = book.create_sheet("Data")
    for index, (_, _, width) in enumerate(COLUMNS, start=1):
        data.column_dimensions[get_column_letter(index)].width = width
    data.freeze_panes = "A2"
    data.auto_filter.ref = f"A1:{get_column_letter(len(COLUMNS))}{len(rows) + 1}"
    data.append([_cell(data, header, bold=True) for _, header, _ in COLUMNS])
    for record, review in rows:
        values = {**record.model_dump(), "review": review}
        data.append([_cell(data, values[field], field) for field, _, _ in COLUMNS])

    info = book.create_sheet("About")
    info.column_dimensions["A"].width = 20
    info.column_dimensions["B"].width = 60
    lines = about + [("Rows", f"{len(rows):,}")]
    if truncated:
        lines.append(("Note", f"Only the first {MAX_ROWS:,} rows fit in one Excel sheet."))
    lines.append(("Times", "All timestamps are UTC."))
    for label, value in lines:
        info.append([_cell(info, label, bold=True), _cell(info, value)])

    handle = tempfile.SpooledTemporaryFile(max_size=16 * 1024 * 1024)
    book.save(handle)
    handle.seek(0)
    return handle
