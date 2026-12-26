"""Plate map files as Excel and a text editor write them, for the tests of the reader."""

from __future__ import annotations

import zipfile
from pathlib import Path

from openpyxl import Workbook


def put(ws, values: dict, *, merge=(), formats: dict | None = None) -> None:
    for at, value in values.items():
        ws[at] = value
    for area in merge:
        ws.merge_cells(area)
    for at, number_format in (formats or {}).items():
        ws[at].number_format = number_format


def grid(ws, top: int, title, rows: dict[str, list], *, columns=None) -> None:
    """*title* on line *top*, then the column numbers, then one line per letter of *rows*, in column A onwards."""
    ws.cell(top, 1, title)
    for i, number in enumerate(columns or range(1, max(map(len, rows.values())) + 1), 2):
        ws.cell(top + 1, i, number)
    for r, (letter, values) in enumerate(rows.items(), top + 2):
        ws.cell(r, 1, letter)
        for c, value in enumerate(values, 2):
            ws.cell(r, c, value)


def workbook(path: Path, **sheets) -> Path:
    """A workbook with one sheet per keyword: a dict of cells, or a function that is given the sheet."""
    wb = Workbook()
    wb.remove(wb.active)
    for name, fill in sheets.items():
        ws = wb.create_sheet(name.replace("_", " "))
        put(ws, fill) if isinstance(fill, dict) else fill(ws)
    wb.save(path)
    return path


def calculated(path: Path, results: dict[str, str]) -> Path:
    """Store a result beside each formula of the first sheet, as Excel does when it saves; openpyxl writes none."""
    with zipfile.ZipFile(path) as archive:
        members = {n: archive.read(n) for n in archive.namelist()}
    sheet = "xl/worksheets/sheet1.xml"
    text = members[sheet].decode()
    for formula, result in results.items():
        before = f"<f>{formula}</f><v />"
        assert text.count(before) == 1, text
        text = text.replace(before, f"<f>{formula}</f><v>{result}</v>")
    members[sheet] = text.encode()
    with zipfile.ZipFile(path, "w") as archive:
        for name, data in members.items():
            archive.writestr(name, data)
    return path
