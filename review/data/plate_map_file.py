"""Read the cells of a plate map file: an Excel workbook, or comma-, tab- or semicolon-delimited text.

What the file is comes from its bytes, never its name. The file is read whole and closed before anything is made of it, so
it is not locked and never written. What the cells mean is ``review/domain/plate_map.py``'s.

**A cell's text is what the person sees**, where the two differ: ``10%`` for a stored 0.1 under a percent format, ``10 µM``
for a 10 whose format adds the unit. A formula gives the value Excel last stored. What has no such value (an error, a date
Excel made, a formula never calculated) keeps a ``problem`` saying so, because an empty cell would read as "not stated".

Qt-free.
"""

from __future__ import annotations

import csv
import datetime
import io
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from review.domain.plate_map import Cell, PlateMapError, Sheet, column_letters
from review.domain.plate_map_values import DATE_REASON, ERROR_REASON, number_text

#: A plate map is a page or two. This stops a measurement table, or an archive that is no workbook, being read whole.
MAX_BYTES = 20 * 2**20

_DELIMITERS = {"\t": "tab", ";": "semicolon", ",": "comma"}


@dataclass(frozen=True)
class PlateMapFile:
    #: What the file turned out to be, for a person: ``Excel workbook``, ``tab-delimited text (UTF-16)``.
    kind: str
    sheets: list[Sheet]


def read_file(path: Path, sheet: str | None = None) -> PlateMapFile:
    """The sheets of *path*, or only the one named *sheet*, which may be a hidden one. Raises :class:`PlateMapError`."""
    if not path.is_file():
        raise PlateMapError(f"{path} is not a file.")
    try:
        size = path.stat().st_size
        data = path.read_bytes() if size <= MAX_BYTES else b""
    except OSError as exc:
        raise PlateMapError(f"{path.name} could not be read ({exc.strerror or exc}). If it is open in another program, close "
                            "it there.") from exc
    if size > MAX_BYTES:
        raise PlateMapError(f"{path.name} is {size / 2**20:.0f} MB, which is too large for a plate map.")
    if data.startswith(b"\xd0\xcf\x11\xe0"):
        raise PlateMapError(f"{path.name} is an old Excel workbook (.xls) or one with a password. Save it in Excel as an "
                            "Excel Workbook (.xlsx) without a password.")
    if data.startswith(b"PK"):
        return PlateMapFile("Excel workbook", _pick(_workbook(path.name, data), sheet))
    if sheet is not None:
        raise PlateMapError(f"{path.name} is a text file, which has no sheets. Leave sheet out.")
    return _text(path, data)


def _pick(sheets: list[Sheet], name: str | None) -> list[Sheet]:
    if name is None:
        return sheets
    found = [s for s in sheets if s.name == name]
    if not found:
        raise PlateMapError(f"There is no sheet {name!r}.", [s.name for s in sheets])
    found[0].hidden = False
    return found


# ── text ─────────────────────────────────────────────────────────────────────
def _decode(name: str, data: bytes) -> tuple[str, str]:
    """``(text, encoding)``: by its byte order mark, else UTF-8, else the Windows code page Excel's CSV is written in."""
    marked = next((e for mark, e in ((b"\xef\xbb\xbf", "utf-8-sig"), (b"\xff\xfe", "utf-16"), (b"\xfe\xff", "utf-16"))
                   if data.startswith(mark)), None)
    for encoding in (marked,) if marked else ("utf-8", "cp1252"):
        try:
            text = data.decode(encoding)
        except UnicodeDecodeError:
            continue
        if "\0" not in text:
            return text, {"utf-8-sig": "UTF-8", "cp1252": "Windows-1252"}.get(encoding, encoding.upper())
    raise PlateMapError(f"{name} is neither an Excel workbook nor a text file All-Well can read.")


def _text(path: Path, data: bytes) -> PlateMapFile:
    text, encoding = _decode(path.name, data)
    delimiter = _delimiter(text)
    cells = {}
    try:
        for r, line in enumerate(csv.reader(io.StringIO(text, newline=""), delimiter=delimiter), 1):
            for c, field in enumerate(line, 1):
                if field.strip():
                    cells[r, c] = Cell(" ".join(field.split()))
    except csv.Error as exc:
        raise PlateMapError(f"{path.name} could not be read as delimited text: {exc}.") from exc
    return PlateMapFile(f"{_DELIMITERS[delimiter]}-delimited text ({encoding})",
                        [Sheet(path.stem, cells, delimiter=delimiter)])


def _delimiter(text: str) -> str:
    """The delimiter that cuts the most lines into the same number of fields; of two that tie, the one less used in prose.

    ``Well;Dose`` over ``A1;0,5`` is cut alike by every semicolon and not by every comma, and the other way round for
    ``Well,Dose`` over ``"A1;A2",10``.
    """
    def alike(delimiter: str) -> int:
        try:
            counts = Counter(len(line) for line in csv.reader(io.StringIO(text, newline=""), delimiter=delimiter))
        except csv.Error:
            return 0
        return max((n for fields, n in counts.items() if fields > 1), default=0)

    return max(_DELIMITERS, key=alike)


# ── Excel ────────────────────────────────────────────────────────────────────
def _workbook(name: str, data: bytes) -> list[Sheet]:
    try:
        import openpyxl
    except ImportError as exc:
        raise PlateMapError("This All-Well cannot read Excel workbooks, because the openpyxl package is not installed. "
                            "Install it, or save the plate map as CSV or tab-delimited text.") from exc
    try:
        # A workbook opened for its stored values does not say which of them are formulas.
        stored = openpyxl.load_workbook(io.BytesIO(data), data_only=True)
        written = openpyxl.load_workbook(io.BytesIO(data))
        return [_sheet(ws, written[ws.title]) for ws in stored.worksheets]
    except Exception as exc:
        # openpyxl raises whatever its parser met first: KeyError for a zip that is no workbook, ValueError, BadZipFile.
        raise PlateMapError(f"{name} could not be read as an Excel workbook ({type(exc).__name__}: {exc}).") from exc


def _sheet(stored, written) -> Sheet:
    cells = {}
    # ``_cells`` holds the cells the file names. Walking the sheet's rectangle instead would create every cell up to the
    # last formatted one, which can be the last of the sheet's 17 billion.
    for (r, c), cell in stored._cells.items():
        read = _cell(cell, written._cells.get((r, c)))
        if read is not None:
            cells[r, c] = read
    if cells:
        _fill_merged(cells, stored.merged_cells.ranges)
    return Sheet(stored.title, cells, hidden=stored.sheet_state != "visible")


def _fill_merged(cells: dict[tuple[int, int], Cell], ranges) -> None:
    """Give every cell of a merged range its value, as far as the sheet has anything in it."""
    bottom, right = max(r for r, _c in cells), max(c for _r, c in cells)
    for area in ranges:
        first = cells.get((area.min_row, area.min_col))
        if first is None:
            continue
        where = f"{column_letters(area.min_col)}{area.min_row}:{column_letters(area.max_col)}{area.max_row}"
        whole = Cell(first.text, first.exact, first.problem, merged=where)
        for r in range(area.min_row, min(area.max_row, bottom) + 1):
            for c in range(area.min_col, min(area.max_col, right) + 1):
                cells[r, c] = whole


def _cell(stored, written) -> Cell | None:
    """One cell as the person sees it, or ``None`` for an empty one."""
    value = stored.value
    if value is None or value == "":
        if written is not None and written.data_type == "f":
            formula = getattr(written.value, "text", written.value)
            return Cell(str(formula), problem="is a formula whose result is not stored in the file; open the file in Excel "
                                              "and save it, or type the value")
        return None
    if stored.data_type == "e":
        return Cell(str(value), problem=ERROR_REASON)
    if isinstance(value, (datetime.date, datetime.time, datetime.timedelta)):
        return Cell(str(value).removesuffix(" 00:00:00"), problem=DATE_REASON)
    if isinstance(value, bool):
        return Cell(str(value).upper())
    if isinstance(value, (int, float)):
        return _number(value, stored.number_format)
    text = " ".join(str(value).split())
    return Cell(text) if text else None


def _number(value: float, number_format: str) -> Cell:
    if "%" in re.sub(r'"[^"]*"|\\.', "", number_format):
        return Cell(f"{number_text(value * 100)}%", exact=True)
    suffix = re.fullmatch(r'[#0.,]+\s*(?:"([^"]+)"|\\ )+', number_format)
    words = " ".join(re.findall(r'"([^"]+)"', number_format)) if suffix else ""
    return Cell(f"{number_text(value)} {words.strip()}".strip(), exact=True)
