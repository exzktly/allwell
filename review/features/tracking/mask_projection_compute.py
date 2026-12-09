"""What a well's saved mask edits do to its per-cell frame: the pure half of the mask-edit projector.

Described in ``_Docs/Markdowns/ARCHITECTURE.md`` §6.2m (*Mask edits on every page*) and
``_Docs/Markdowns/TRACK_EDITOR_TRACKER.md`` §6.3 and the *M0 design*. A well's mask edits change which cells exist and
what they look like; every Review page reads the per-cell frame (``data_loading.get_rows`` and ``narrow_rows``), so the
change reaches the pages by being written onto that frame, not by each page asking the editor. This module is the part
that writes: given a frame and a :class:`MaskPlan` (which cells were removed, reshaped and created, and what the
re-measurement of the last two returned) it changes the frame in place. It reads no file, builds no widget and imports
no Qt; the plan is built, and the projector registered, by ``_mask_projector``.

**Four things happen to a frame, each visible in it.**

* A **removed** cell (deleted, merged away, emptied by another cell's polygon) keeps its row and gets
  ``MaskEdit_Pass`` 0, which every chokepoint that counts cells already ANDs (``data_loading.VERDICT_LAYERS``). The
  column is written only when some cell was removed (an absent verdict reads as all-pass), and a column the file
  already carries is kept and zeroed rather than replaced.
* A **reshaped** cell (redrawn, painted, pixels taken, the ``into`` of a merge) has every measurement column of its row
  overwritten with the re-measured value, and ``mask_edited`` is 1 on its row. A measurement column the re-measurement
  does not produce is ``NaN`` on that row, never the old value: a number kept from the old shape beside numbers from the
  new one is the stale-value-that-looks-current failure CLAUDE.md §7 describes. The smFISH spot count is such a column
  (the run's count was made inside the previous outline) **unless the plan carries a count for the cell**: the plan
  builder counts it inside the effective outline at the threshold the last *Apply global threshold* saved
  (``_smfish_overlay``, tracker row M9), and then that count is the cell's, like any re-measured value. With no saved
  threshold, or no smFISH image for the frame, the column stays ``NaN`` and the plan's ``shortfalls`` says why. When no re-measurement is possible (the raw frames are not on this machine, a setting
  cannot be recovered) every measurement column of the cell is ``NaN``; the plan carries the reason per cell.
* A **created** cell (``add``, or ``paint`` of a new label) is appended to the frame **in place** (the frame object
  is the one held by the row cache and returned by ``load_and_project`` and ``narrow_rows``, so a copy would be lost),
  as the frame's last rows, labelled ``n, n + 1, ...`` where ``n`` is the frame's own length, in field, timepoint,
  label order, so a reload gives the same row numbers (which the scatter pools store as row indices). Its row carries
  ``mask_edited`` 1 and ``mask_created`` 1 (the latter column exists only on a frame that has created rows), ``Included``
  1, the field, timepoint and file identity of the field-frame it is in, and every measurement the re-measurement
  produced; a measurement it could not produce is ``NaN``, never 0. A created label the frame already has a row for
  (the pipeline was re-run after the edit) is refused, not duplicated, and returned in :attr:`Outcome.created_present`.
* ``mask_edited`` is written only on a frame whose well has edits that applied; an absent column reads as "nothing
  edited", like an absent verdict.

**Growing a frame changes dtypes, and this is what is decided.** Appending a row to a pandas frame in place keeps the
frame object and does not keep every dtype. A column that holds integers and gets a ``NaN`` for the new row becomes
``float64`` (the old rows' values are unchanged: ``1 == 1.0``); a ``bool`` column given ``NaN`` becomes ``object``. A
categorical or ``string`` column is cast back to its own dtype, because the loader stores the text columns as
categories and an ``object`` column of strings is eight times the memory. An integer column that receives only integers
(the area, the border flag, ``Included``, the label) stays an integer.

**What is never done here.** No file is read, no number is computed (the plan holds what was measured), and nothing
that is not a measurement is overwritten: the identity columns, every verdict column and the projected columns are
skipped by name (:func:`measurement_columns`).
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd
from pandas.api import types as pdt

from domain.image_identity import FOV_COLUMN_NAMES, NUCLEUS_ID_COLUMN_NAMES, resolve_identity_column
from review.data import track_join
from review.data.data_loading import VERDICT_LAYERS
from review.data.narrow_rows import IDENTITY_COLUMNS
from review.data.well_summary import PROJECTED_COLUMNS

#: ``1`` on a reshaped or created cell's row; written only on a frame whose well has edits that applied.
MASK_EDITED = "mask_edited"
#: ``1`` on a created cell's row, ``0`` on every other; written only on a frame that has created rows.
MASK_CREATED = "mask_created"
#: ``0`` on a removed cell's row (the verdict layer of ``data_loading.VERDICT_LAYERS``).
MASK_PASS = "MaskEdit_Pass"

#: The one measurement column that reads the whole label image (the connected bright region a cell sits in), so the one
#: an edit to another cell can change; ``NaN`` for the untouched cells of a field-frame that could not be re-measured.
REGION_AREA_COLUMN = "qc_region_area"

#: The columns this projector writes, which a summary of the CSV must leave out (``well_summary.PROJECTED_COLUMNS``).
PROJECTED = (MASK_EDITED, MASK_CREATED, MASK_PASS)

Cell = tuple[str, str, int]
"""``(normalised field, timepoint token, nucleus id)``: the key the track join and the frame use for a cell."""

_SMFISH_SUFFIX = "_smfish_count"


@dataclass(frozen=True)
class MaskPlan:
    """What a well's mask edits left and what re-measuring it gave.

    Every cell's field is normalised (``domain.image_identity.normalize_fov``) so a lookup is by the frame's own key.
    ``measured`` maps a reshaped or created cell to the record the pipeline's measurement returned for it (``None``
    already ``NaN``); ``unmeasured`` maps one that could not be measured to the reason; a cell in neither is a bug in
    the plan's builder. ``shortfalls`` names the columns the re-measurement could not produce at all (``NaN`` in every
    row it measured) with the reason.

    ``neighbours`` maps a cell **no edit touched**, in a field-frame an edit changed, to the measurement columns whose
    value the edit changed (a column that reads the whole label image, ``qc_region_area``, moves when an adjacent cell is
    added or removed while the cell's own pixels do not); only the changed columns are held and written, and the cell
    is not marked edited. ``neighbours_unmeasured`` maps a ``(field, timepoint)`` whose untouched cells could not be
    re-measured to the reason: their :data:`REGION_AREA_COLUMN` is ``NaN`` (it may have changed and cannot be recomputed),
    never the value measured before the edit.
    """

    removed: frozenset = frozenset()
    reshaped: frozenset = frozenset()
    created: frozenset = frozenset()
    measured: Mapping[Cell, Mapping[str, Any]] = field(default_factory=dict)
    unmeasured: Mapping[Cell, str] = field(default_factory=dict)
    shortfalls: Mapping[str, str] = field(default_factory=dict)
    neighbours: Mapping[Cell, Mapping[str, Any]] = field(default_factory=dict)
    neighbours_unmeasured: Mapping[tuple[str, str], str] = field(default_factory=dict)

    @property
    def empty(self) -> bool:
        """No cell was removed, reshaped or created: nothing is written onto the frame."""
        return not (self.removed or self.reshaped or self.created)


@dataclass(frozen=True)
class Outcome:
    """What :func:`project_mask_edits` did, for the caller to log and for tests to read."""

    overwritten: int = 0
    created: int = 0
    removed: int = 0
    already_projected: bool = False
    created_present: tuple = ()
    """Created cells refused because the frame already has a row with that key (the CSV changed under the edit)."""
    reshaped_without_row: tuple = ()
    """Reshaped cells the frame has no row for (nothing to overwrite)."""
    skipped: str = ""
    """Why nothing was done, when the frame cannot be keyed."""


def _is_integral(value: object) -> bool:
    if isinstance(value, (bool, np.bool_)):
        return False
    if isinstance(value, (int, np.integer)):
        return True
    return isinstance(value, (float, np.floating)) and math.isfinite(float(value)) and float(value).is_integer()


def measurement_columns(df: pd.DataFrame) -> list[str]:
    """The columns of *df* a cell's measurement fills: numeric, and not an identity, verdict or projected column.

    The identity columns (every spelling of the well, field, timepoint and label the resolver accepts, the text
    columns, ``timepoint_hours``) say which cell a row is and are never overwritten; ``Included`` and every verdict are
    decisions, not measurements; the projected columns are written after, by their own projector.
    """
    skip = {c.lower() for c in IDENTITY_COLUMNS} | {c.lower() for c in VERDICT_LAYERS}
    skip |= {c.lower() for c in PROJECTED_COLUMNS} | {c.lower() for c in PROJECTED} | {c.lower() for c in track_join.TRACK_COLUMNS}
    skip |= {"included"}
    return [
        c for c in df.columns
        if str(c).strip().lower() not in skip and pdt.is_numeric_dtype(df[c].dtype) and not pdt.is_bool_dtype(df[c].dtype)
    ]


def _set(df: pd.DataFrame, rows: np.ndarray, column: str, value: object) -> None:
    """``df[column]`` at positional *rows* becomes *value*; an integer column that must hold a ``NaN`` widens first."""
    position = df.columns.get_loc(column)
    if not isinstance(position, (int, np.integer)):
        return                                  # a duplicated column name: not one column to write
    if pdt.is_integer_dtype(df.dtypes.iloc[position]) and not _is_integral(value):
        df[column] = df[column].astype("float64")
    df.iloc[rows, position] = value


def _next_label(index: pd.Index) -> int:
    """The first index label a new row can take: one past the largest integer label, else the frame's length."""
    if len(index) == 0:
        return 0
    if pdt.is_integer_dtype(index.dtype):
        return int(index.max()) + 1
    return len(index)


def _cell_index(cells) -> pd.MultiIndex:
    return pd.MultiIndex.from_tuples(sorted(cells), names=["fov", "timepoint", "nucleus_id"])


def _first_rows(keys: pd.MultiIndex) -> dict[tuple[str, str], int]:
    """The position of the first row of each ``(field, timepoint)`` in *keys*: a created cell's siblings."""
    pairs = pd.Series(np.arange(len(keys)), index=keys.droplevel(2))
    return pairs[~pairs.index.duplicated()].to_dict()


def _created_row(df, cell: Cell, plan: MaskPlan, sibling: int | None, id_column: str | None, measure: set[str],
                 identity: set[str]) -> list:
    """The values of one created cell's row, in the frame's column order."""
    record = plan.measured.get(cell)
    verdicts = {c.lower() for c in VERDICT_LAYERS} | {"included"}
    row: list = []
    for column in df.columns:
        name = str(column).strip().lower()
        if column == id_column:
            row.append(cell[2] if pdt.is_numeric_dtype(df[column].dtype) else str(cell[2]))
        elif name in verdicts:
            row.append(1)
        elif name in identity:
            if sibling is not None:
                row.append(df[column].iloc[sibling])
            else:
                row.append(record.get(column, math.nan) if record is not None else math.nan)
        elif column in measure:
            row.append(record.get(column, math.nan) if record is not None else math.nan)
        else:
            row.append(math.nan)
    return row


def _restore_dtypes(df: pd.DataFrame, before: Mapping[Any, Any]) -> None:
    """Cast back the categorical and ``string`` columns that growing the frame turned into ``object``."""
    for column, old in before.items():
        if df[column].dtype == old:
            continue
        if isinstance(old, pd.CategoricalDtype):
            seen = set(old.categories)
            added = [v for v in df[column].dropna().unique() if v not in seen]
            df[column] = df[column].astype(pd.CategoricalDtype([*old.categories, *added], ordered=old.ordered))
        elif isinstance(old, pd.StringDtype):
            df[column] = df[column].astype(old)


def _write_neighbours(df: pd.DataFrame, keys: pd.MultiIndex, plan: MaskPlan, reshaped_hit: np.ndarray,
                      ordered_reshaped: list) -> None:
    """The untouched cells of an edited field-frame: the columns the edit changed take their re-measured value, and
    where the frame could not be re-measured the region-area column is ``NaN``. A reshaped cell is never written here
    (its own record already carries every column), and the cells are not marked edited."""
    if plan.neighbours:
        ordered = sorted(plan.neighbours)
        hit = _cell_index(ordered).get_indexer(keys)
        hit[reshaped_hit >= 0] = -1
        columns = set(measurement_columns(df))
        for k, cell in enumerate(ordered):
            rows = np.flatnonzero(hit == k)
            if not len(rows):
                continue
            for column, value in plan.neighbours[cell].items():
                if column in columns:
                    _set(df, rows, column, value)
    if plan.neighbours_unmeasured and REGION_AREA_COLUMN in set(measurement_columns(df)):
        frames = pd.MultiIndex.from_tuples(sorted(plan.neighbours_unmeasured), names=["fov", "timepoint"])
        rows = np.flatnonzero((frames.get_indexer(keys.droplevel(2)) >= 0) & (reshaped_hit < 0))
        if len(rows):
            _set(df, rows, REGION_AREA_COLUMN, math.nan)


def project_mask_edits(df: pd.DataFrame, plan: MaskPlan) -> Outcome:
    """Write *plan* onto *df* in place: overwrite the reshaped cells, append the created ones, mark the removed.

    A frame already carrying ``mask_edited`` has been projected, and the values this would have to restore were
    overwritten then: it is left as it is (``already_projected``); a well is re-projected by dropping its frame and
    reading it again (``_mask_projector.refresh_well``). A frame with no ``fov`` column is keyed by the one field the
    plan names, and with several is left alone (``skipped``), the way the track join does.
    """
    if plan.empty:
        return Outcome()
    if MASK_EDITED in df.columns:
        return Outcome(already_projected=True)
    fixed = None
    if resolve_identity_column(df, *FOV_COLUMN_NAMES) is None:
        fields = {c[0] for c in (*plan.removed, *plan.reshaped, *plan.created)}
        if len(fields) != 1:
            return Outcome(skipped=f"the cell table has no fov column and the edits name {len(fields)} fields")
        fixed = next(iter(fields))
    keys = track_join.frame_keys(df, fixed)
    n = len(df)

    reshaped_hit = np.full(n, -1, dtype="int64")
    ordered_reshaped = sorted(plan.reshaped)
    without_row: list[Cell] = []
    overwritten = 0
    if ordered_reshaped:
        reshaped_hit = _cell_index(ordered_reshaped).get_indexer(keys)
        columns = measurement_columns(df)
        for k, cell in enumerate(ordered_reshaped):
            rows = np.flatnonzero(reshaped_hit == k)
            if not len(rows):
                without_row.append(cell)
                continue
            record = plan.measured.get(cell)
            for column in columns:
                _set(df, rows, column, record.get(column, math.nan) if record is not None else math.nan)
            overwritten += 1

    _write_neighbours(df, keys, plan, reshaped_hit, ordered_reshaped)

    removed_hit = np.full(n, -1, dtype="int64")
    if plan.removed:
        removed_hit = _cell_index(plan.removed).get_indexer(keys)

    present: list[Cell] = []
    to_add: list[Cell] = []
    if plan.created:
        ordered = sorted(plan.created)
        taken = _cell_index(ordered).get_indexer(keys)
        present = [cell for k, cell in enumerate(ordered) if (taken == k).any()]
        to_add = [cell for cell in ordered if cell not in set(present)]
    if to_add:
        siblings = _first_rows(keys)
        id_column = resolve_identity_column(df, *NUCLEUS_ID_COLUMN_NAMES)
        measure = set(measurement_columns(df))
        identity = {c.lower() for c in IDENTITY_COLUMNS} - {c.lower() for c in NUCLEUS_ID_COLUMN_NAMES}
        before = dict(df.dtypes)
        start = _next_label(df.index)
        for i, cell in enumerate(to_add):
            df.loc[start + i] = _created_row(df, cell, plan, siblings.get((cell[0], cell[1])), id_column, measure,
                                             identity)
        _restore_dtypes(df, before)

    total = len(df)
    edited = np.zeros(total, dtype="int8")
    edited[:n] = reshaped_hit >= 0
    edited[n:] = 1                       # every appended row is a created cell
    if len(ordered_reshaped) or to_add:
        df[MASK_EDITED] = edited
    if to_add:
        created = np.zeros(total, dtype="int8")
        created[n:] = 1
        df[MASK_CREATED] = created
    removed_count = 0
    if plan.removed:
        gone = np.zeros(total, dtype=bool)
        gone[:n] = removed_hit >= 0
        removed_count = int(gone.sum())
        if MASK_PASS in df.columns:
            current = pd.to_numeric(df[MASK_PASS], errors="coerce").fillna(1).to_numpy()
        else:
            current = np.ones(total, dtype="int64")
        df[MASK_PASS] = np.where(gone, 0, current).astype("int64")
    return Outcome(
        overwritten=overwritten, created=len(to_add), removed=removed_count, created_present=tuple(present),
        reshaped_without_row=tuple(without_row),
    )
