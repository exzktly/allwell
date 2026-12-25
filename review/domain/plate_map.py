"""A plate map: what each well of a plate was given, understood from the cells of a spreadsheet or text file.

Two layouts are read, by what the cells say and never by the file's name: a **grid** (row letters down the side, column
numbers across the top, one grid per variable, any number on a sheet) and a **list** (a column of wells, or a row column
and a column column, with one variable per further column). :func:`understand` answers with a :class:`PlateMap`, whose
variables are the app's own :class:`~review.domain.sample_variables.VariableSet` and whose groups are what the Variables
tab's *Make replicates from variables* would make of it. Nothing here opens a file (``review/data/plate_map_file.py``
does) or changes a dataset.

**Nothing is guessed in silence.** A question only the person can settle is a :class:`PlateMapError` naming the cells: two
values for one well, a comma that could be a decimal mark, two columns of wells. What was settled by a rule is a sentence
in ``notes``, and every cell that was not used is in ``not_used`` with the reason.

* **Empty is "not stated".** It is no value, and never zero. A well with nothing stated is in no group. A well with
  *some* values is grouped as the app groups it, with the wells that lack the same ones: a vehicle well that names no
  dose is a condition.
* **Unreadable is not empty.** A well with a date, an error or an unsaved formula where a value should be is left out of
  every group, because it may differ from the wells it would otherwise be pooled with.

Qt-free.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field, replace

from review.domain import sample_variables as sv
from review.domain.plate_map_values import (
    NOT_STATED_REASON, Amount, counts_cells, names_a_blank, names_a_control, number_text, read_amount, read_wells, says_not_stated, split_heading,
    unusable)
from util.well_token import canonical_well_label


class PlateMapError(ValueError):
    """The map cannot be used as it stands, for a reason the person can settle."""

    def __init__(self, message: str, available: list | None = None) -> None:
        super().__init__(message)
        self.available = available


# ── the file, as cells ───────────────────────────────────────────────────────
@dataclass(frozen=True)
class Cell:
    """One cell that is not empty. *exact*: *text* was written from a stored number, so its point is a decimal point."""

    text: str
    exact: bool = False
    #: Why the cell holds no usable value, as the rest of a sentence about it; ``""`` for one that does.
    problem: str = ""
    #: The merged range this cell belongs to (``B2:D2``). Every cell of the range holds the value.
    merged: str = ""


@dataclass
class Sheet:
    name: str
    #: ``(row, column)``, both from 1.
    cells: dict[tuple[int, int], Cell]
    hidden: bool = False
    #: What separated the fields of a text file; ``""`` for a workbook's sheet.
    delimiter: str = ""

    def text(self, row: int, column: int) -> str:
        cell = self.cells.get((row, column))
        return cell.text if cell else ""

    def at(self, row: int, column: int) -> str:
        """The address a person finds the cell by."""
        place = f"{column_letters(column)}{row}"
        return place if self.delimiter else f"{self.name}!{place}"


def column_letters(column: int) -> str:
    letters = ""
    while column:
        column, rest = divmod(column - 1, 26)
        letters = chr(65 + rest) + letters
    return letters


# ── what was understood ──────────────────────────────────────────────────────
@dataclass(frozen=True)
class Unused:
    where: str
    text: str
    reason: str


@dataclass(frozen=True)
class Source:
    """Where a variable was read, and what its name was taken from."""

    variable: str
    where: str
    named_by: str


@dataclass(frozen=True)
class MapGroup:
    """Wells with the same record: the same value of each variable, and no value of the same ones."""

    name: str
    wells: tuple[str, ...]
    #: The variables these wells give no value for.
    not_stated: tuple[str, ...]


@dataclass(frozen=True)
class PlateMap:
    layout: str
    variables: sv.VariableSet
    #: Every well given a value, or a value that could not be read, in plate order.
    wells: tuple[str, ...]
    groups: tuple[MapGroup, ...]
    #: ``{well: why it is in no group}`` for the wells with a value that could not be read.
    unreadable: dict[str, str]
    #: ``(group name, reason)``: a suggestion, never a decision.
    likely_controls: tuple[tuple[str, str], ...]
    #: ``(wells, reason)``: wells that seem to hold no cells, a suggestion too. They are in no group unless that was asked for.
    likely_blanks: tuple[tuple[tuple[str, ...], str], ...]
    sources: tuple[Source, ...]
    not_used: tuple[Unused, ...]
    notes: tuple[str, ...]


@dataclass(frozen=True)
class _Entry:
    """One value for one well."""

    well: str
    cell: Cell
    where: str
    #: The unit in the heading the value stands under.
    unit: str


@dataclass
class _Reading:
    """What the sheets have given so far."""

    layouts: list[str] = field(default_factory=list)
    entries: dict[str, list[_Entry]] = field(default_factory=dict)
    sources: list[Source] = field(default_factory=list)
    not_used: list[Unused] = field(default_factory=list)
    #: By variable, what to ask about its name. Settled by naming it.
    unsure: dict[str, str] = field(default_factory=dict)

    def variable(self, heading: str, where: str, named_by: str, or_else: str = "") -> tuple[str, str]:
        """``(name, unit)`` of the variable under *heading*; the same name twice is one variable."""
        name, unit = split_heading(heading)
        if not name:
            taken = {n.casefold() for n in self.entries}
            name = next(n for n in ("Variable", *(f"Variable {i}" for i in range(2, 999))) if n.casefold() not in taken)
            self.unsure[name] = (f"What {where} shows is not named in the file, so it is called {name!r} here. Ask the person "
                                 "what it is.")
        name = next((n for n in self.entries if n.casefold() == name.casefold()), name)
        if or_else and split_heading(or_else)[0].casefold() != name.casefold():
            self.unsure[name] = (f"What {where} shows is called {name!r} here, after {named_by}. That can be a title for the whole "
                                 f"plate, and the sheet is named {or_else!r}. Ask the person what to call it, and give the "
                                 "answer in rename.")
        self.entries.setdefault(name, [])
        self.sources.append(Source(name, where, named_by))
        return name, unit

    def add(self, name: str, unit: str, wells: Iterable[str], cell: Cell, where: str) -> None:
        self.entries[name] += [_Entry(w, cell, where, unit) for w in wells]

    def leave(self, sheet: Sheet, cells: Iterable[tuple[int, int]], reason: str) -> None:
        """Report *cells*, a merged one once."""
        for row, column in sorted(cells):
            cell = sheet.cells[row, column]
            if not cell.merged or cell.merged.split(":")[0] == f"{column_letters(column)}{row}":
                self.not_used.append(Unused(sheet.at(row, column), cell.text, reason))


# ── grids ────────────────────────────────────────────────────────────────────
#: Up to a 384-well plate's, so that one is refused by name instead of being read as its first quarter.
_ROW_LETTER = re.compile(r"[A-P]", re.IGNORECASE)
_COLUMN_NUMBER = re.compile(r"0?[1-9]|1[0-9]|2[0-4]")
#: A sheet's or corner's name that says nothing about what is in it.
_SAYS_NOTHING = re.compile(r"(?:sheet|tabelle|feuil|hoja|foglio|planilha|plate ?map|plate|layout|map|rows?|col(?:umn)?s?|wells?"
                           r"|[\s\d/\\|<>_-])*", re.IGNORECASE)


@dataclass(frozen=True)
class _Grid:
    top: int
    left: int
    columns: tuple[int, ...]
    rows: tuple[int, ...]

    def covers(self) -> set[tuple[int, int]]:
        """The grid's cells with its letters and numbers, without the corner."""
        return {(r, c) for r in (self.top, *self.rows) for c in (self.left, *self.columns)} - {(self.top, self.left)}


def _starts_grid(sheet: Sheet, row: int, column: int) -> bool:
    """Whether the cell at *row*, *column* is a grid's corner: two rising numbers to its right and a letter under it."""
    first, second, corner = sheet.text(row, column + 1), sheet.text(row, column + 2), sheet.text(row, column)
    return bool(_COLUMN_NUMBER.fullmatch(first) and _COLUMN_NUMBER.fullmatch(second) and int(second) > int(first)
                and _ROW_LETTER.fullmatch(sheet.text(row + 1, column))
                and not _ROW_LETTER.fullmatch(corner))


def _find_grids(sheet: Sheet) -> list[_Grid]:
    out: list[_Grid] = []
    for row, left in sorted((r - 1, c) for r, c in sheet.cells):
        # A grid's own numbers stand over its values, which may be letters too.
        if any((row, left) in g.covers() for g in out) or not _starts_grid(sheet, row, left):
            continue
        columns = [left + 1]
        while _COLUMN_NUMBER.fullmatch(sheet.text(row, columns[-1] + 1)):
            columns.append(columns[-1] + 1)
        rows = [row + 1]
        while (_ROW_LETTER.fullmatch(sheet.text(rows[-1] + 1, left))
               and sheet.text(rows[-1] + 1, left).upper() > sheet.text(rows[-1], left).upper()):
            rows.append(rows[-1] + 1)
        grid = _Grid(row, left, tuple(columns), tuple(rows))
        _refuse_odd_grid(sheet, grid)
        out.append(grid)
    return out


def _refuse_odd_grid(sheet: Sheet, grid: _Grid) -> None:
    where = _range(sheet, grid)
    last = sheet.text(grid.rows[-1], grid.left).upper()
    farthest = f"{last}{max(int(sheet.text(grid.top, c)) for c in grid.columns)}"
    if canonical_well_label(farthest) is None:
        raise PlateMapError(f"The grid at {where} runs to {farthest}, so it is a larger "
                            "plate than 96 wells (A1 to H12), the only size All-Well reads.")
    below = grid.rows[-1] + 1
    end = max(r for r, _c in sheet.cells)
    numbers = [sheet.text(grid.top, c) for c in grid.columns]
    while below <= end:
        if _starts_grid(sheet, below, grid.left) and (
                sheet.text(below + 1, grid.left).upper() <= last
                or [sheet.text(below, c) for c in grid.columns] == numbers):
            return                              # a grid of its own; one that goes on from this letter repeats the numbers
        letter = sheet.text(below, grid.left)
        # An earlier letter further down is a legend's, or anything else that is not this grid.
        if _ROW_LETTER.fullmatch(letter) and (letter.upper() > last or letter.upper() == last and below == grid.rows[-1] + 1):
            raise PlateMapError(f"The grid at {where} is followed by another line for row {letter.upper()} at "
                                f"{sheet.at(below, grid.left)}. A grid needs one line per plate row with none between them; "
                                "give each variable a grid of its own.")
        below += 1


def _range(sheet: Sheet, grid: _Grid) -> str:
    return f"{sheet.at(grid.top, grid.left)}:{column_letters(grid.columns[-1])}{grid.rows[-1]}"


def _title(sheet: Sheet, grid: _Grid, taken: set, only_one: bool) -> tuple[str, str, set[tuple[int, int]]]:
    """``(heading, what it was taken from, the cells it was in)``: the corner, the nearest line above, then the sheet."""
    corner = sheet.text(grid.top, grid.left)
    if not _SAYS_NOTHING.fullmatch(corner):
        return corner, f"the grid's corner, {sheet.at(grid.top, grid.left)}", {(grid.top, grid.left)}
    for row in (grid.top - 1, grid.top - 2):
        found = {(row, c) for c in (grid.left, *grid.columns) if (row, c) in sheet.cells}
        if found:
            texts = {sheet.cells[at].text for at in found}
            if len(texts) == 1 and not found & taken and not _SAYS_NOTHING.fullmatch(*texts):
                return *texts, f"the title above it, {sheet.at(*min(found))}", found
            break
    if only_one and not sheet.delimiter and not _SAYS_NOTHING.fullmatch(sheet.name):
        return sheet.name, "the sheet's name", set()
    return "", "nothing in the file", set()


def _read_grids(sheet: Sheet, grids: list[_Grid], reading: _Reading) -> set[tuple[int, int]]:
    """Read every grid; the cells that were used."""
    used = set().union(*(g.covers() for g in grids))
    for grid in grids:
        heading, named_by, at = _title(sheet, grid, used, len(grids) == 1)
        used |= at
        # A line above the grid's corner names its values or the plate, and a sheet that is named for them tells the two apart.
        also = sheet.name if named_by.startswith("the title above") and len(grids) == 1 and not sheet.delimiter \
            and not _SAYS_NOTHING.fullmatch(sheet.name) else ""
        name, unit = reading.variable(heading, _range(sheet, grid), named_by, also)
        for r in grid.rows:
            for c in grid.columns:
                if (r, c) in sheet.cells:
                    well = canonical_well_label(sheet.text(r, grid.left) + sheet.text(grid.top, c))
                    reading.add(name, unit, [well], sheet.cells[r, c], sheet.at(r, c))
    return used


# ── lists ────────────────────────────────────────────────────────────────────
_WELL_HEADINGS = {"well", "wells", "well id", "well name", "well position", "well no", "well number", "well label",
                  "destination well", "position", "coordinate"}
_ROW_HEADINGS = {"row", "rows", "well row", "plate row"}
_COLUMN_HEADINGS = {"column", "columns", "col", "cols", "well column", "well col", "plate column"}


@dataclass(frozen=True)
class _List:
    #: 0 for a list whose first line is already a well.
    heading_row: int
    #: The column of wells, or the row column and the column column.
    well_columns: tuple[int, ...]


def _plain(text: str) -> str:
    return " ".join(text.replace("_", " ").rstrip(".:#").casefold().split())


def _find_list(sheet: Sheet) -> _List | None:
    by_column: dict[int, list[int]] = {}
    for row, column in sorted(sheet.cells):
        by_column.setdefault(column, []).append(row)
    first_well, headed = {}, {}
    for column, rows in by_column.items():
        good = [r for r in rows if read_wells(sheet.text(r, column))[0]]
        if good and len(good) * 2 > sum(r >= good[0] for r in rows):
            first_well[column] = good[0]
            named = [r for r in rows if r < good[0] and _plain(sheet.text(r, column)) in _WELL_HEADINGS]
            if named:
                headed[column] = named[-1]
    chosen = headed or first_well
    if len(chosen) > 1:
        raise PlateMapError(f"{sheet.name} has more than one column of wells ({', '.join(map(column_letters, chosen))}), so "
                            "which one its values belong to is not clear. Keep one, headed \"Well\".")
    for column in chosen:
        above = [r for r, _c in sheet.cells if r < first_well[column]]
        return _List(headed.get(column, max(above, default=0)), (column,))
    for row in sorted({r for r, _c in sheet.cells}):
        here = {_plain(cell.text): c for (r, c), cell in sheet.cells.items() if r == row}
        letters, numbers = [here[h] for h in here if h in _ROW_HEADINGS], [here[h] for h in here if h in _COLUMN_HEADINGS]
        if len(letters) == len(numbers) == 1:
            return _List(row, (letters[0], numbers[0]))
    return None


def _read_list(sheet: Sheet, found: _List, reading: _Reading) -> set[tuple[int, int]]:
    """Read the list; the cells that were used or already reported."""
    top = found.heading_row
    data = sorted({r for r, _c in sheet.cells if r > top})
    used = {(top, c) for c in found.well_columns}
    wells_at: dict[int, list[str]] = {}
    for row in data:
        parts = [sheet.text(row, c) for c in found.well_columns]
        line = {(row, c) for r, c in sheet.cells if r == row}
        wells, why = read_wells("".join(parts)) if all(parts) else ([], "this line names no well")
        used |= {(row, c) for c in found.well_columns}
        if wells:
            wells_at[row] = wells
            continue
        used |= line
        said = "; ".join(sheet.cells[at].text for at in sorted(line))
        reading.not_used.append(Unused(sheet.at(*min(line)), said, f"{why}, so the line was not used"))
    for column in sorted({c for r, c in sheet.cells if r in wells_at} - set(found.well_columns)):
        heading = sheet.text(top, column)
        if len(found.well_columns) == 1 and _plain(heading) in _ROW_HEADINGS | _COLUMN_HEADINGS:
            used |= {(r, column) for r in (top, *wells_at)}
            continue
        if top and not heading:
            continue
        where = f"{sheet.at(min(wells_at), column)}:{column_letters(column)}{max(wells_at)}"
        named_by = f"its heading, {sheet.at(top, column)}" if heading else "nothing in the file"
        name, unit = reading.variable(heading, where, named_by)
        used.add((top, column))
        for row, wells in wells_at.items():
            if (row, column) in sheet.cells:
                used.add((row, column))
                reading.add(name, unit, wells, sheet.cells[row, column], sheet.at(row, column))
    empty = {(r, c) for r, c in sheet.cells if r == top} - used
    reading.leave(sheet, empty, "heads a column with nothing in it")
    return used | empty


# ── from values to variables ─────────────────────────────────────────────────
def _some(items: Iterable[str], most: int = 5) -> str:
    items = list(dict.fromkeys(items))
    return ", ".join(items[:most]) + (f" and {len(items) - most} more" if len(items) > most else "")


def _amounts(name: str, entries: list[_Entry], decimal_mark: str | None) -> list[Amount | None]:
    """Each entry as an amount or ``None``. Refuses a comma or point that could mean two things."""
    def read(entry: _Entry, mark: str | None) -> Amount | None:
        return read_amount(entry.cell.text, mark, exact=entry.cell.exact)

    got = [read(e, decimal_mark) for e in entries]
    if any(a is None and not names_a_control(e.cell.text) for a, e in zip(got, entries)):
        return got                              # these are names, whatever some of them look like
    if decimal_mark is None:
        # A decimal comma elsewhere in the variable makes 1.500 as doubtful as 1,500 is on its own.
        commas = any(a and a.decimal_comma for a in got)
        doubtful = [e for e, a in zip(entries, got)
                    if a and (a.number is None or commas and read(e, ",") != read(e, "."))]
        if doubtful:
            raise PlateMapError(
                f"In {name!r}, {_some(f'{e.cell.text!r} ({e.where})' for e in doubtful)} could be a number of thousands or a "
                "decimal. Ask the person which, and give decimal_mark: \".\" if a comma separates thousands, \",\" if it is "
                "the decimal mark.")
    return got


@dataclass(frozen=True)
class _Value:
    label: str
    number: float | None


def _values(name: str, entries: list[_Entry], decimal_mark: str | None, notes: list[str]) -> tuple[str, list[_Value]]:
    """``(unit, each entry's value)``. Numbers only when every value is one, in one unit, or names a control."""
    amounts = _amounts(name, entries, decimal_mark)
    as_text = [_Value(e.cell.text, None) for e in entries]
    numbers = [a for a in amounts if a]
    if not numbers:
        return "", as_text
    # "0.1% DMSO" starts with a number the variable's own reading would take for a dose.
    names = [e.cell.text for e, a in zip(entries, amounts)
             if a is None and not (names_a_control(e.cell.text) and sv.parse_number(e.cell.text) is None)]
    if names:
        notes.append(f"{name!r} holds both amounts and names ({_some(names)}), so it was read as text and has no number scale.")
        return "", as_text
    units = [a.unit or e.unit if a else "" for a, e in zip(amounts, entries)]
    # Zero is zero in any unit.
    stated = list(dict.fromkeys(u for u, a in zip(units, amounts) if u and a and a.number)) or [u for u in units if u][:1]
    if len(stated) > 1:
        notes.append(f"{name!r} is written in more than one unit ({', '.join(stated)}), so it was read as text and has no "
                     "number scale. Written in one unit in the file, it would have one.")
        return "", [_Value(f"{number_text(a.number)} {u}".strip(), None) if a else t
                    for a, u, t in zip(amounts, units, as_text)]
    unit = stated[0] if stated else ""
    heading = next((e.unit for e, a in zip(entries, amounts) if a and a.unit and e.unit and a.unit != e.unit), "")
    if heading:
        notes.append(f"The heading of {name!r} says {heading} and its values say {unit}, which was used.")
    bare = [e.cell.text for e, a, u in zip(entries, amounts, units) if a and a.number and not u]
    if unit and bare:
        notes.append(f"In {name!r}, {_some(bare)} had no unit and was read as {unit}, like the values that have one.")
    commas = [e.cell.text for e, a in zip(entries, amounts) if a and a.decimal_comma]
    if commas:
        notes.append(f"In {name!r}, a comma was read as the decimal mark: {_some(commas)}.")
    return unit, [_Value(number_text(a.number), a.number) if a else t for a, t in zip(amounts, as_text)]


def _add_variable(vset: sv.VariableSet, name: str, entries: list[_Entry], decimal_mark: str | None,
                  notes: list[str]) -> sv.VariableSet:
    unit, values = _values(name, entries, decimal_mark, notes)
    numeric = any(v.number is not None for v in values)

    def key(value: _Value):
        return value.label.casefold() if value.number is None else value.number

    given: dict[str, tuple[_Value, _Entry]] = {}
    clashes = []
    for entry, value in zip(entries, values):
        first, at = given.setdefault(entry.well, (value, entry))
        if key(first) != key(value):
            clashes.append(f"{entry.well} is {at.cell.text!r} ({at.where}) and {entry.cell.text!r} ({entry.where})")
    if clashes:
        raise PlateMapError(f"The map gives two values of {name!r} to one well: {_some(clashes)}. Ask the person which is "
                            "right. If the file covers several plates, give it one plate at a time or name one sheet.")
    firsts: dict = {}
    for value in values:
        firsts.setdefault(key(value), value)
    distinct = list(firsts.values())
    if numeric:
        distinct.sort(key=lambda v: (v.number is not None, v.number or 0.0))
    vset, variable = sv.new_variable(vset, name, kind=sv.NUMBER if numeric else sv.TEXT, unit=unit)
    ids = {}
    for value in distinct:
        vset = sv.add_value(vset, variable, value.label)
        ids[key(value)] = vset.by_id(variable).values[-1].id
    for value in distinct:
        vset = sv.assign(vset, variable, [w for w, (v, _e) in given.items() if key(v) == key(value)], ids[key(value)])
    return vset


def _likely_blanks(vset: sv.VariableSet, wells: Iterable[str]) -> dict[str, str]:
    """``{well: why it seems to hold no cells}``."""
    out: dict[str, str] = {}
    for variable in vset.variables:
        for value in variable.values:
            if names_a_blank(value.label) or (value.number == 0 and counts_cells(variable.name)):
                for well in wells:
                    if vset.value_id_for(variable.id, well) == value.id:
                        out.setdefault(well, f"their {variable.name} is {variable.display_label(value.id)!r}")
    return out


def _likely_controls(vset: sv.VariableSet, groups: Iterable[MapGroup]) -> Iterator[tuple[str, str]]:
    for group in groups:
        reasons = []
        for variable in vset.variables:
            value = variable.value_by_id(vset.value_id_for(variable.id, group.wells[0]) or "")
            # A value every well holds, such as the solvent, tells no group from another.
            if value and len(variable.values) > 1 and (value.label == "0" or names_a_control(value.label)):
                reasons.append(f"its {variable.name} is {variable.display_label(value.id)!r}")
        if reasons:
            yield group.name, " and ".join(reasons)


# ── the whole map ────────────────────────────────────────────────────────────
def _read_sheet(sheet: Sheet, reading: _Reading) -> None:
    headed = any(_plain(cell.text) in _WELL_HEADINGS and read_wells(sheet.text(r + 1, c))[0]
                 for (r, c), cell in sheet.cells.items())
    grids = [] if headed else _find_grids(sheet)
    found = None if grids else _find_list(sheet)
    if not grids and found is None:
        reason = "holds no plate grid and no list of wells" if sheet.cells else "is empty"
        reading.not_used.append(Unused(sheet.name, "", reason))
        return
    reading.layouts.append("grid" if grids else "list")
    used = _read_grids(sheet, grids, reading) if grids else _read_list(sheet, found, reading)
    rest = set(sheet.cells) - used
    if sheet.delimiter == ",":
        lines = {r for g in grids for r in g.rows} if grids else {r for r, _c in sheet.cells if r > found.heading_row}
        unnamed = set(sheet.cells) if found and not found.heading_row else rest
        _refuse_split_decimals(sheet, {(r, c) for r, c in unnamed if r in lines})
    reading.leave(sheet, rest, "is outside the grid" if grids else "has no heading above it, or is above the list")


def _refuse_split_decimals(sheet: Sheet, unnamed: set[tuple[int, int]]) -> None:
    """``A1,0,5`` in a comma-delimited file: 0.5 cut into a 0 that would be used and a 5 with no heading."""
    for row, column in sorted(unnamed):
        left, right = sheet.text(row, column - 1), sheet.text(row, column)
        if left.isdecimal() and right.isdecimal():
            raise PlateMapError(f"Line {row} has {left!r} and {right!r} side by side with no heading to say that they are two "
                                "values. If a comma is the decimal mark in this file as well as what separates its fields, "
                                "save it again as an Excel workbook or as tab-delimited text. If they are two values, give "
                                "each column a heading.")


def _merged_notes(entries: Iterable[_Entry]) -> Iterator[str]:
    wells: dict[tuple[str, str], list[str]] = {}
    for e in entries:
        if e.cell.merged:
            wells.setdefault((e.cell.merged, e.cell.text), []).append(e.well)
    for (where, text), held in wells.items():
        if len(held) > 1:
            yield f"The merged cell {where} ({text!r}) was read as the value of each well it covers: {_some(held, 12)}."


def understand(sheets: list[Sheet], *, leave_out: Iterable[str] = (), decimal_mark: str | None = None,
               rename: Iterable[tuple[str, str]] = (), blanks_in_groups: bool = False) -> PlateMap:
    """What *sheets* say. Wells that seem to hold no cells are in a group only with *blanks_in_groups*. *leave_out* names variables to ignore, such as a sample number that every well has its own of, and
    *rename* gives others ``(the name read, the name it gets)``."""
    reading = _Reading()
    for sheet in sheets:
        if sheet.hidden:
            reading.not_used.append(Unused(sheet.name, "", "is hidden; name it as the sheet to read it"))
        else:
            _read_sheet(sheet, reading)
    if not reading.layouts:
        raise PlateMapError("No plate map was found: "
                            + "; ".join(f"{u.where!r} {u.reason}" for u in reading.not_used)
                            + ". A map is a grid with the row letters A to H down the side and the column numbers across the "
                              "top, or a list with a column of wells such as A1.")
    known = {n.casefold(): n for n in reading.entries}
    for name in leave_out:
        if name.casefold() not in known:
            raise PlateMapError(f"There is no variable {name!r} to leave out.", list(reading.entries))
        reading.entries.pop(known[name.casefold()], None)
        reading.unsure.pop(known[name.casefold()], None)
        reading.sources = [s for s in reading.sources if s.variable.casefold() != name.casefold()]
        reading.not_used.append(Unused(known[name.casefold()], "", "was left out as asked"))
    _rename(reading, list(rename))
    return _assemble(reading, decimal_mark, blanks_in_groups)


def _rename(reading: _Reading, rename: list[tuple[str, str]]) -> None:
    now = {n.casefold(): n for n in reading.entries}
    to = {}
    for old, new in rename:
        if old.casefold() not in now:
            raise PlateMapError(f"There is no variable {old!r} to rename.", list(reading.entries))
        if not new.strip():
            raise PlateMapError(f"{old!r} needs a name to be renamed to.")
        to[now[old.casefold()]] = new.strip()
    names = [to.get(n, n) for n in reading.entries]
    twice = [n for n in names if [m.casefold() for m in names].count(n.casefold()) > 1]
    if twice:
        raise PlateMapError(f"Two variables would be called {twice[0]!r}.", list(reading.entries))
    reading.entries = dict(zip(names, reading.entries.values()))
    reading.sources = [replace(s, variable=to.get(s.variable, s.variable)) for s in reading.sources]
    for old in to:
        reading.unsure.pop(old, None)


def _assemble(reading: _Reading, decimal_mark: str | None, blanks_in_groups: bool) -> PlateMap:
    vset, notes, unreadable, seen = sv.VariableSet(), list(reading.unsure.values()), {}, set()
    for name, entries in reading.entries.items():
        good = []
        for e in entries:
            problem = e.cell.problem or unusable(e.cell.text)
            if problem or says_not_stated(e.cell.text):
                unused = Unused(e.where, e.cell.text, problem or NOT_STATED_REASON)
                if unused not in reading.not_used:                  # one line for a cell that covers several wells
                    reading.not_used.append(unused)
            else:
                good.append(e)
            if problem:
                unreadable.setdefault(e.well, f"its {name} ({e.where}) {problem}")
        notes += _merged_notes(good)
        if good:
            vset = _add_variable(vset, name, good, decimal_mark, notes)
        else:
            reading.not_used.append(Unused(name, "", "gives no well a value"))
        seen |= {e.well for e in good}
    if not vset.variables:
        raise PlateMapError("The map gives no well a value: "
                            + _some(f"{u.where} ({u.text!r}) {u.reason}" for u in reading.not_used if u.text) + ".")
    blanks = _likely_blanks(vset, sorted(seen))
    well_sets, _none = sv.replicate_groups(vset, sorted(seen - set(unreadable) - (set() if blanks_in_groups else set(blanks))))
    groups = tuple(MapGroup(name, tuple(wells), tuple(v.name for v in vset.variables
                                                      if vset.value_id_for(v.id, wells[0]) is None))
                   for name, wells in zip(sv.names_for_well_sets(vset, well_sets), well_sets))
    for group in groups:
        if group.not_stated:
            notes.append(f"The wells of {group.name!r} give no {' and no '.join(group.not_stated)}. Ask the person whether "
                         "that is meant, as for a vehicle that has no dose, or a value is missing.")
    if len(groups) > 1 and all(len(g.wells) == 1 for g in groups):
        notes.append("No two wells hold the same values, so every group has one well. If a variable only labels the wells (a "
                     "replicate number, a sample name), read the map again with it in leave_out.")
    return PlateMap(
        layout=" and ".join(dict.fromkeys(reading.layouts)), variables=vset, wells=tuple(sorted(seen | set(unreadable))),
        groups=groups, unreadable=unreadable, likely_controls=tuple(_likely_controls(vset, groups)),
        likely_blanks=tuple((tuple(w for w, y in blanks.items() if y == why), why) for why in dict.fromkeys(blanks.values())),
        sources=tuple(reading.sources), not_used=tuple(reading.not_used), notes=tuple(notes))
