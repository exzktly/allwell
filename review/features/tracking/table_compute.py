"""The Table view's rows: one row per track of the usable wells, as the page and the saved file both list them.

Qt-free. :func:`table_rows` is the only place a row is made, so the grid the user sees and the CSV *Save track table…*
writes are the same strings: a value that was not computed is the empty string and never ``0`` (and never ``nan``), a
duration or a length comes from ``units_compute.to_display`` under that function's own label, and a time on the table is
the well's own clock.

**Units are the page's** (``_units_page.page_units``, the definition every view shares): lengths are micrometres only
when every usable well has a pixel size, and times are hours only when every one has hours, so one header is true of
every row. A well's values are converted with its own pixel size and interval where the page is in those units.

**Planes.** A table of a whole-volume run has a *Planes* column after *Straightness*: the planes the track's cells span, in
plane numbers (``4 to 8``, ``6``), as ``units_compute.planes_text`` words them. A 2-D dataset's table has no such column.

**Which tracks.** A track none of whose cells is included is left out, as everywhere on the page. *Net displacement*,
*Path* and *Straightness* are written for a track every one of whose cells is included, because the stored values count
the steps of cells the page has since excluded; with a cell excluded they are not computed, and the cell is empty. *Speed*
is Motility's (``motility_compute.track_speeds`` with no minimum), which counts only the steps between included cells,
so a track with an excluded cell keeps a speed; the cycle is the track's frames times the interval whichever cell is
excluded, as the Divisions view counts it.
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from review.features.tracking import motility_compute, units_compute
from review.features.tracking.state import TABLE_FATES, TABLE_STARTS

#: A start and a fate as the table writes them.
START_WORDS = {"first_frame": "first frame", "born": "born", "after_gap": "after gap", "appeared": "appeared"}
FATE_WORDS = {"divided": "divided", "present_at_end": "present at end", "before_gap": "before gap",
              "left_field": "left the field", "lost": "lost"}

#: The columns that are text, by header (they carry no unit, so the name is the same in every units); they sort as text.
#: Every other column is a number, and an empty cell is one that was not computed.
_TEXT_HEADERS = frozenset({"Well", "Field", "Start", "Fate", "Planes", "Corrected"})

#: Decimal places: times and lengths one, speed and straightness two.
_ONE, _TWO = 1, 2


@dataclass(frozen=True)
class TrackTable:
    """The Table view's rows, with the counts its status line speaks.

    ``rows`` are lists of strings in the order of ``header``; ``keys`` is the ``(well, track_id)`` of each row. ``n_all``
    is the tracks of the usable wells before any filter, ``n_one_frame`` those of them that are one frame long,
    ``n_wells`` the wells they are in, and ``filtered`` whether any of the three filters is on. ``numeric`` says, per
    column, whether it holds numbers (the view sorts those as numbers).
    """

    header: list
    rows: list
    keys: list
    n_all: int
    n_one_frame: int
    n_wells: int = 0
    filtered: bool = False
    numeric: tuple = ()


def _text(value, places: int) -> str:
    """*value* to *places* decimals, or ``""`` for a value that was not computed (missing, NaN or ``pd.NA``)."""
    if value is None or pd.isna(value):
        return ""
    return f"{float(value) + 0.0:.{places}f}"


def _whole(value) -> str:
    return "" if value is None or pd.isna(value) else str(int(value))


#: The header of the column a whole-volume run adds: the planes a track spans, in plane numbers (``4 to 8``).
PLANES = "Planes"


def headers(units: units_compute.Units, *, corrected: bool, planes: bool = False) -> list:
    """The table's header for *units*: the labels of ``units_compute.to_display`` for the four quantities it converts. *planes*
    adds the ``Planes`` column (a whole-volume run's) after Straightness."""
    empty = pd.DataFrame({c: pd.array([], dtype="float64")
                          for c in ("path_px", "net_px", "mean_step_px", "cycle_frames")})
    labels = units_compute.to_display(empty, units)[1]
    unit = units_compute.header_unit(units, "time")
    out = ["Well", "Field", "Track", "Parent", "Lineage", "Gen.", f"First ({unit})", f"Last ({unit})", "Frames", "Start",
           "Fate", labels["cycle"], labels["speed"], labels["net"], labels["path"], "Straightness"]
    out = out + [PLANES] if planes else out
    return out + ["Corrected"] if corrected else out


def _time_of(well, index, hours_known: bool) -> str:
    """A timepoint index as the table writes a time: the well's hours with one decimal, or the index itself, a whole
    number, in frames."""
    if index is None or pd.isna(index):
        return ""
    if not hours_known:
        return _whole(index)
    return _text(well.hours[int(index)], _ONE) if well.hours is not None else ""


def _edited_tracks(well) -> set:
    cells = well.cells
    if cells is None or not len(cells) or "track_edited" not in cells.columns:
        return set()
    return {int(t) for t in cells.loc[cells["track_edited"].astype(bool), "track_id"]}


def _kept(well) -> pd.DataFrame:
    """The well's per-track rows with an included cell, ordered by field and then track id."""
    table = well.table
    kept = table[table["any_included"].astype(bool)].copy()
    kept["_fov"] = kept["fov"].astype(str)
    return kept.sort_values(["_fov", "track_id"], kind="stable")


def _keeps(row, well_id: str, start: str, fate: str, needle: str) -> bool:
    if start and row["start"] != start:
        return False
    if fate and row["fate"] != fate:
        return False
    if needle:
        return any(needle in text for text in
                   (well_id.casefold(), str(int(row["track_id"])), str(int(row["root_track_id"]))))
    return True


def _planes_of(row) -> str:
    """The planes a track spans as ``units_compute.planes_text`` words; empty for a track with no Z position (a well that is
    not a volume run's, or a track of cells with none), never a plane the data does not give."""
    first, last = row.get("z_first"), row.get("z_last")
    if first is None or last is None or pd.isna(first) or pd.isna(last):
        return ""
    return units_compute.planes_text(first, last)


def _row(well_id: str, well, row, display, speed, units_time_known: bool, edited: set | None, planes: bool = False) -> list:
    track = int(row["track_id"])
    whole = bool(row["all_included"])
    out = [
        well_id, str(row["fov"]), str(track), _whole(row["parent_track_id"]), _whole(row["root_track_id"]),
        _whole(row["generation"]), _time_of(well, row["first_index"], units_time_known),
        _time_of(well, row["last_index"], units_time_known), _whole(row["n_cells"]),
        START_WORDS.get(str(row["start"]), str(row["start"])), FATE_WORDS.get(str(row["fate"]), str(row["fate"])),
        _text(display["cycle"], _ONE) if units_time_known else _whole(display["cycle"]),
        _text(speed, _TWO),
        _text(display["net"] if whole else None, _ONE), _text(display["path"] if whole else None, _ONE),
        _text(row["straightness"] if whole else None, _TWO),
    ]
    if planes:
        out.append(_planes_of(row))
    if edited is not None:
        out.append("yes" if track in edited else "")
    return out


def table_rows(wells: dict, units: dict, *, start: str = "", fate: str = "",
               search: str = "") -> TrackTable:
    """One row per track of the usable *wells* (``{well: WellData}``), ordered by well, field and ``track_id``.

    *units* is ``{well: Units}`` from ``_units_page.page_units``, one page's worth, and names the unit of every
    header. *start* and *fate* are the table's own
    words for them (``born``, ``present_at_end``; empty keeps every track), and *search* keeps a row when the text,
    case-folded and without its surrounding spaces, is contained in the row's well, its track id or its lineage id written
    as text. The ``Corrected`` column is present only when some track of the usable wells holds a cell a correction
    touched, whatever the filters keep.
    """
    start = start if start in TABLE_STARTS else ""
    fate = fate if fate in TABLE_FATES else ""
    needle = (search or "").strip().casefold()
    usable = {w: wells[w] for w in sorted(wells) if wells[w].status.kind == "usable"}
    edited = {w: _edited_tracks(wd) for w, wd in usable.items()}
    corrected = any(edited.values())
    planes = any("z_first" in wd.table.columns for wd in usable.values())
    page = next(iter(units.values()), units_compute.make_units(None, "", None))
    time_known = page.time == "h"
    rows: list = []
    keys: list = []
    n_all = n_one = 0
    for well_id, wd in usable.items():
        kept = _kept(wd)
        if kept.empty:
            continue
        display, _labels = units_compute.to_display(kept, units[well_id])
        speeds = motility_compute.display_speeds(
            motility_compute.track_speeds(wd, 0, three_d=units[well_id].distances_3d), units[well_id])[0]
        n_all += len(kept)
        n_one += int((kept["n_cells"] == 1).sum())
        converted = display[["cycle", "net", "path"]].to_dict("records")
        for row, shown in zip(kept.to_dict("records"), converted):
            if not _keeps(row, well_id, start, fate, needle):
                continue
            rows.append(_row(well_id, wd, row, shown, speeds.get(int(row["track_id"])), time_known,
                             edited[well_id] if corrected else None, planes))
            keys.append((well_id, int(row["track_id"])))
    header = headers(page, corrected=corrected, planes=planes)
    return TrackTable(header, rows, keys, n_all, n_one, len(usable), bool(start or fate or needle),
                      tuple(h not in _TEXT_HEADERS for h in header))


def _count(n: int, noun: str) -> str:
    return f"{n} {noun}" if n == 1 else f"{n} {noun}s"


def status_text(table: TrackTable) -> str:
    """The status line: the tracks and wells counted, or how many a filter keeps; how many are one frame long; and the
    way to follow one."""
    if table.filtered:
        lead = f"{len(table.rows)} of {_count(table.n_all, 'track')} shown"
    else:
        lead = f"{_count(table.n_all, 'track')} in {_count(table.n_wells, 'well')}"
    one = "1 is one frame long" if table.n_one_frame == 1 else f"{table.n_one_frame} are one frame long"
    return f"{lead} · {one} · Click a row to follow that cell"


def sort_key(text: str) -> float:
    """The number a numeric cell sorts by; an empty cell sorts after every number when ascending."""
    return float(text) if text else float("inf")
