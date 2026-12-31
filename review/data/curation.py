"""Manual per-cell curation, projected onto the row cache.

The user's include/exclude decisions from the Segmentation tab live in
``ctx.runtime.review.included_overrides`` — a ``(well, fov, tp, nid) -> "0"/"1"``
map that is the source of truth. Nothing reads that map when it aggregates,
though: every consumer reads ``row["Included"]`` through the inclusion chokepoint
(``data_loading.df_included_mask``). :func:`apply_curation_to_cache` is what
carries the decision from the one to the other.

**Why this lives in the data layer rather than under the Review Image feature.**
It is a cache projector, in the same sense as QC's ``QC_Pass`` and the crop's
``Crop_Pass``: a verdict written onto a freshly-built frame so the chokepoint
sees a complete row. Registering it beside them (``features/registry``)
means the roster of things applied to a new frame is a single list, and a frame
rebuilt after a cache clear carries the same three layers as one built during the
dataset load. While this projection was owned by the feature it was applied only
where the feature happened to be called — the dataset load, a toggle, and the
end of a gating pass — so a well the row cache dropped and reloaded came back
with the curation silently missing and the override map still holding it.

It writes a verdict column of its own, ``Curation_Pass`` (0 = deleted by hand),
beside QC's ``QC_Pass`` and the crop's ``Crop_Pass``. It used to write
``Included``, the column the intensity gate writes too, so a cell the user
deleted and a cell below the gate were the same 0: no surface could say which
had happened, the inclusion funnel could only report "Curation + intensity
gate" as one step, and curation survived a reloaded well only because its
projector was registered after the gate's. The column is written only for a
well that has overrides; absent means nothing was curated there, which every
reader treats as all-pass.

An override of ``"1"`` — which no surface writes any more, but an older
``cell_overrides.json`` can hold — still forces ``Included = 1`` as it always
did, so such a file keeps the meaning it was saved with.
"""

from __future__ import annotations

from collections.abc import Callable

import pandas as pd

from core.safe import swallowed
from review.data.data_loading import get_rows
from domain.image_identity import cell_key_tuples_for_dataframe


#: The verdict column hand curation writes (``data_loading.VERDICT_LAYERS``).
CURATION_COLUMN = "Curation_Pass"


def _coerce_included(val: object) -> int:
    """An override value as the 0/1 ``Included`` writes."""
    try:
        return int(float(str(val).strip() or "1"))
    except (TypeError, ValueError):
        return 1 if str(val).strip() == "1" else 0


def curation_input_columns(ctx, label: str | None = None) -> tuple[str, ...]:
    """Nothing beyond the identity columns: the overrides key on field, timepoint
    and nucleus id and write ``Included``, all of which every narrow read carries."""
    return ()


def _write_now(write: Callable[[], None]) -> bool:
    write()
    return True


def apply_curation_to_cache(ctx, label: str | None = None, *, note_change: bool = True,
                            guarded: Callable[[Callable[[], None]], bool] = _write_now) -> None:
    """Project the override map onto the cached rows' ``Curation_Pass``.

    With *label* given, only that well — the form the projector registry calls
    on a freshly-loaded frame; it is fetched through :func:`data_loading.get_rows`,
    which re-enters this function as a projector and terminates, because
    ``get_rows`` stores the frame in the cache *before* it runs the projectors,
    so the inner call is a hit.

    Without *label*, every **held** well the map mentions — the form the dataset
    load and the end of a gating pass use to re-assert curation over rows that
    were just rewritten from thresholds. A well the bounded row cache does not
    hold is not read: this function is also a registered projector, so the next
    read of that well applies the overrides as it loads, and reading it whole
    here only to write into a frame the cache then evicts was a full read from
    disk per curated well for nothing (``REREAD_TRACKER.md``, R9). Such a well
    still counts as changed: ``rows_version`` is bumped for it, so a remembered
    aggregate of it is not served.

    *note_change* is what the registered-projector path turns off. Writing onto
    a frame that ``load_and_project`` built a moment ago cannot invalidate a
    memoized aggregate of that well — there is none yet — while bumping
    ``rows_version`` does strand the entries every *other* well already has,
    because that counter is part of the ``aggregate_well`` cache key. A plate
    re-read one well at a time after a cache clear would then discard the
    running total once per well. QC and crop avoid the same trap by never
    bumping at all (``cache_projectors.project_verdict_column`` says why); this
    projection cannot take that route, because its other callers — the dataset
    loader above all — do not invalidate afterwards and depend on the bump.

    *guarded(step)* runs each step that takes or writes a well's frame and says whether it ran; once it says no, the
    projection stops. A gating pass passes its check for a cancel (``GatingWorker._write_unless_cancelled``), so a
    cancelled pass writes nothing, and one well's columns are all a cancel can wait for: the matching of rows to
    overrides runs between the two steps. The verdicts are written to the frame that was taken, by its row labels,
    so a well read again in between gets none from here. A frame the row cache holds is never sorted or extended in
    place, which is what keeps those labels naming the same cells.

    A no-op when the map is empty, which is also why it never *un-writes* a 0:
    clearing curation goes through ``persistence.reset_scopes.clear_curation``,
    which drops the row cache so the frames reload their original ``Included``.
    """
    overrides = ctx.runtime.review.included_overrides
    if not overrides:
        return
    keys_by_label: dict[str, list[tuple]] = {}
    # ``list``: a snapshot, since the window's thread adds keys while a gating pass is in here.
    for key in list(overrides):
        if label is None or key[0] == label:
            keys_by_label.setdefault(key[0], []).append(key)
    unheld_curated = False
    for lbl, curated in keys_by_label.items():
        if lbl not in ctx.state.dataset.well_paths:
            continue
        taken: list = []

        def take() -> None:
            df = _curated_frame(ctx, lbl, held_only=label is None)
            # A shallow copy to read from, so a column assigned meanwhile does not disturb the matching.
            taken.append((df, None if df is None else df.copy(deep=False)))

        if not guarded(take):
            return
        df, rows = taken[0]
        if df is None:
            unheld_curated = unheld_curated or label is None       # projected when it is next read
            continue
        keys = cell_key_tuples_for_dataframe(rows)        # ``None`` also for a frame with no rows
        if keys is None:
            continue
        # The values are read now, after the frame was taken: a map cleared meanwhile has nothing left to write,
        # and a frame read again after that clear must not get the old verdicts.
        lookup = {key[1:]: val for key in curated if (val := overrides.get(key)) is not None}
        override_for_row = keys.map(pd.Series(lookup, dtype=object))
        mask = override_for_row.notna()
        if not mask.any():
            continue
        verdict = override_for_row[mask].map(_coerce_included).astype(int)

        def write() -> None:
            if CURATION_COLUMN not in df.columns:
                df[CURATION_COLUMN] = 1
            df.loc[mask, CURATION_COLUMN] = verdict
            kept = verdict.eq(1)
            if kept.any():
                df.loc[kept.index[kept], "Included"] = 1
            # Manual curation just changed which cells this well contributes, so a
            # memoized aggregation of it is stale. The bump lives here rather than
            # in the callers because there are several of them and one — the dataset
            # loader — does not invalidate afterwards. The exception is the fresh
            # frame the projector path hands over; see *note_change* above.
            if note_change:
                ctx.state.dataset.note_rows_changed()

        if not guarded(write):
            return
    if unheld_curated and note_change:
        ctx.state.dataset.note_rows_changed()


def _curated_frame(ctx, label: str, *, held_only: bool) -> pd.DataFrame | None:
    """*label*'s frame: only if the row cache holds it when *held_only*, else read if need be."""
    if held_only:
        repo = getattr(ctx.state, "repo", None)
        return repo.rows_or_none(label) if repo is not None else None
    try:
        return get_rows(ctx, label)
    except Exception:
        swallowed()  # silent except
        return None
