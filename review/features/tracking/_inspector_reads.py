"""Reading what the cell inspector shows, for one field-frame: the rows, and what the mask edits did to them.

Everything the inspector says about a cell's measurements is one :class:`~.inspector_compute.FrameRows`, read **on a worker**
(the inspector's feed calls :func:`read_frame_rows` through ``core.worker_bridge.run_off_thread``, as the editor reads its
frames): ``data_loading.get_rows`` may parse the well's CSV, and ``_mask_projector.plan_for`` may re-measure edited cells from
the raw frames, and neither belongs on the GUI thread. Both are memoised, so the second frame of a well costs a slice.

**The effective row.** The well's cached row is what every page shows, and once an edit has been *landed* the projector has
already carried it onto that row. Between a save and the landing the cache still holds the old values, so the plan's own
record is laid over the row of each reshaped or created cell, and a cell the plan could not measure has its measurements
blanked (a value from before the edit is never shown for a cell the edit changed). Applying the plan to a row the projector
already wrote changes nothing, so for a saved edit the read is right on either side of the landing. A **withdrawn** edit is
not: no plan is left to lay over the row, and until the landing the held row still carries what the withdrawn edit projected
onto it. The caller shows only the plan-covered cells' values then (``InspectorFeed`` keeps the rows of ``reshaped | created`` while
``controller.mask_landing_pending`` holds) and drops every read taken before the landing.

**Not measured is not zero.** A cell the plan could not measure carries ``NaN`` in every measurement and the projector's reason
in ``FrameRows.reasons``; a column the re-measurement could not produce at all (``MaskPlan.shortfalls``) is ``NaN`` with its
reason on each edited cell; an untouched cell's ``qc_region_area`` is ``NaN`` with the frame's reason when the frame could not be
re-measured (``MaskPlan.neighbours_unmeasured``).
"""

from __future__ import annotations

import math

import numpy as np

from domain.image_identity import normalize_fov
from review.data import track_join
from review.features.tracking import _mask_projector
from review.features.tracking.inspector_compute import FrameRows
from review.features.tracking.mask_projection_compute import REGION_AREA_COLUMN, measurement_columns


def _in_frame(cells, fov: str, timepoint: str) -> frozenset:
    """The labels of the ``(field, timepoint, label)`` *cells* that are on this field-frame."""
    return frozenset(int(n) for f, t, n in cells if f == fov and str(t) == timepoint)


def read_frame_rows(ctx, well: str, fov: str, timepoint: str) -> FrameRows:
    """The effective rows of field *fov* at *timepoint* of *well* (see the module docstring). Call it on a worker."""
    from review.data.data_loading import get_rows

    want, tp = normalize_fov(fov), str(timepoint)
    frame = get_rows(ctx, well)
    rows: dict[int, dict] = {}
    columns: list[str] = []
    if frame is not None and len(frame):
        keys = track_join.frame_keys(frame)
        hit = np.flatnonzero((keys.get_level_values(0) == want) & (keys.get_level_values(1) == tp))
        ids = keys.get_level_values(2)
        for position in hit:
            label = int(ids[position])
            if label >= 0 and label not in rows:
                rows[label] = frame.iloc[int(position)].to_dict()
        columns = measurement_columns(frame)
    plan = _mask_projector.plan_for(ctx, well)
    reshaped = created = removed = frozenset()
    reasons: dict[int, dict[str, str]] = {}
    if plan is not None:
        reshaped, created = _in_frame(plan.reshaped, want, tp), _in_frame(plan.created, want, tp)
        removed = _in_frame(plan.removed, want, tp)
        nan = math.nan
        for label in reshaped | created:
            cell = (want, tp, label)
            record = plan.measured.get(cell)
            if record is not None:
                rows[label] = {**rows.get(label, {}), **record}
                for column, why in plan.shortfalls.items():
                    rows[label][column] = nan
                    reasons.setdefault(label, {})[column] = why
            else:
                rows[label] = {**rows.get(label, {}), **{c: nan for c in columns}}
                reasons.setdefault(label, {})["*"] = plan.unmeasured.get(cell, "the edit was not measured")
        for label, row in rows.items():
            if label in reshaped or label in created:
                continue
            changed = plan.neighbours.get((want, tp, label))
            if changed:
                row.update(changed)
            why = plan.neighbours_unmeasured.get((want, tp))
            if why and REGION_AREA_COLUMN in row:
                row[REGION_AREA_COLUMN] = nan
                reasons.setdefault(label, {})[REGION_AREA_COLUMN] = why
    deleted = track_join.load_for(ctx, well).deleted
    untracked = frozenset()
    if deleted is not None and len(deleted):
        gone = deleted[(deleted["fov"].astype(str).map(normalize_fov) == want) & (deleted["timepoint"].astype(str) == tp)]
        untracked = frozenset(int(n) for n in gone["nucleus_id"])
    return FrameRows(fov=want, timepoint=tp, rows=rows, reshaped=reshaped, created=created, removed=removed,
                     untracked=untracked, reasons=reasons)
