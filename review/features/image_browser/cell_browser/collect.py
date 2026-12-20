"""Cell Browser data collection (Qt-free; pandas/numpy only).

Pure layer for the Cell Browser tab: enumerate the per-cell properties a dataset
exposes, and gather the ordered set of cells that satisfy a list of min/max
criteria for the selected timepoints / FOVs within the selected well(s). No Qt,
no image IO here — the worker (``worker.py``) turns the returned descriptors into
thumbnails. Mirrors ``features/scatter/collect.py``'s per-well iteration so the
two stay consistent.
"""

from __future__ import annotations

from review.data.data_loading import get_rows

from review.domain.viewer_state import parse_rc
from review.domain.plot_members import plot_replicate_sets, variable_grouping_in_force

from dataclasses import dataclass

import numpy as np
import pandas as pd

from review.data.data_loading import (
    detect_fluor_channels,
    detect_shape_features,
    detect_smfish_channels,
    df_included_mask,
    resolve_value_series,
)
from review.data.metric_labels import split_metric_col
from review.data.observations import nanowell_gate_values
from review.domain.metric_registry import intensity_keys
from domain.tp_match import tp_close_mask
# The one gate predicate (below the features, so no reach into Scatter).
from review.domain.gates import compute_gate_inclusion


def _scatter_selected_timepoints(ctx) -> list[float] | None:
    """The timepoints the per-cell scatter is currently drawn over, read from
    ``ctx.runtime.scatter.tp_selections`` (a ``{tp_str: bool}`` map).

    Returns the list of checked timepoints (floats), or ``None`` when the scatter
    runtime / selection map is unavailable (scatter is a removable feature, so
    guard defensively). Used in gate mode so the gated gallery mirrors the scatter
    cloud's timepoint subset instead of pulling every timepoint.
    """
    scatter_rt = getattr(ctx.runtime, "scatter", None)
    sel = getattr(scatter_rt, "tp_selections", None) if scatter_rt is not None else None
    if not sel:
        return None
    out: list[float] = []
    for tp_str, on in sel.items():
        if on:
            try:
                out.append(float(tp_str))
            except (TypeError, ValueError):
                continue
    return out


@dataclass(frozen=True)
class Criterion:
    """One filter row: keep cells with ``min <= value(column) <= max``.

    ``column`` is anything ``resolve_value_series`` understands — a real CSV
    column (``gfp_mean_intensity``, ``shape_circularity``, ``cy5_smfish_count``)
    or a ratio key (``ratio:<name>``). ``lo`` / ``hi`` are ``None`` for "no
    bound".
    """

    column: str
    lo: float | None = None
    hi: float | None = None


@dataclass(frozen=True)
class SortKey:
    """One sort row: order cells by ``field``, ascending or descending.

    ``field`` is either an intrinsic token (``"well"`` / ``"timepoint"`` /
    ``"fov"``) or anything ``resolve_value_series`` understands — a real CSV
    column (``gfp_mean_intensity``, ``shape_area``) or a ratio key
    (``ratio:<name>``). Cells with no measurable value for the field (NaN /
    missing) always sort **last**, regardless of direction.
    """

    field: str
    ascending: bool = True


@dataclass(frozen=True)
class CellDescriptor:
    """A single cell that passed the filter — enough to load + locate its image.

    ``tp_token`` is the raw ``timepoint`` filename token (for image lookup);
    ``timepoint_h`` is the numeric hours (for display / dedup).
    """

    well: str
    fov: str
    tp_token: str
    timepoint_h: float
    filename: str
    nucleus_id: str
    row_idx: int
    centroid_row: float | None
    centroid_col: float | None
    # Active-channel smFISH spot count for the caption (N9); None when the
    # label mode is off or the channel has no ``_smfish_count`` column.
    spot_count: int | None = None


def _probe_wells(ctx) -> list[str]:
    """The wells whose columns describe the page: the gallery's own wells, else every loaded well.

    What the property picker describes (``_sample_df``), and it is the gallery's: :func:`cell_browser_source_wells`
    follows the visible groups in group mode and the plate selection otherwise, so a stale ``selected_wells`` under
    groups cannot decide which properties are offered. It falls back to every loaded well when that is empty (every
    group hidden), so the picker still describes the dataset. Whether a row's column is *gone* is a different question,
    asked of the whole dataset (:func:`dataset_columns`).
    """
    return cell_browser_source_wells(ctx) or list(ctx.state.dataset.well_paths.keys())


def _sample_df(ctx) -> pd.DataFrame | None:
    """The first of :func:`_probe_wells` with rows, for column probing."""
    for lbl in _probe_wells(ctx):
        df = get_rows(ctx, lbl)
        if df is not None and not df.empty:
            return df
    return None


def dataset_columns(ctx) -> set[str]:
    """Every column present in any loaded well of the dataset: the basis for calling a criterion's or sort key's
    column gone.

    The whole dataset, not the gallery's wells (user ruling Q190): hiding a group or narrowing the selection must
    never delete a row, so a column is gone only when no well of the dataset has it. Each well is answered by
    ``narrow_rows.well_column_names``, a held frame's columns or else its current Parquet cache's schema, so on a
    dataset whose caches are current this reads no rows; a well with no current cache (no pyarrow, or a CSV changed
    since its cache was written) is read whole, once, and its cache written. The caller asks only when a row's column
    is missing from the picker, which describes one well."""
    from review.data.narrow_rows import well_column_names

    cols: set[str] = set()
    for lbl in list(ctx.state.dataset.well_paths.keys()):
        cols |= well_column_names(ctx, lbl)
    return cols


#: Sort fields that are image dimensions rather than measured properties, and the columns that carry each (``None``:
#: always present). Never offered as a criterion.
INTRINSIC_SORT_FIELDS: dict[str, tuple[str, ...] | None] = {
    "well": None,
    "timepoint": ("timepoint_hours", "timepoint"),
    "fov": ("fov",),
}


def field_columns(field: str) -> tuple[str, ...] | None:
    """The columns whose presence makes a criterion column or sort field exist (``None``: it always exists)."""
    if field in INTRINSIC_SORT_FIELDS:
        return INTRINSIC_SORT_FIELDS[field]
    return (field,)


def _kept_fields(ctx) -> dict[str, str]:
    """Fields rows are on that the picker's one probed well lacks but another loaded well has (``field -> label``),
    as the last sidebar refresh decided them (``criteria_view.refresh_rows``)."""
    rt = getattr(ctx.runtime, "cell_browser", None)
    return dict(getattr(rt, "kept_fields", None) or {}) if rt is not None else {}


def page_properties(ctx) -> list[tuple[str, str]]:
    """The criteria picker's ``[(column, label)]``: :func:`enumerate_properties` (one probed well) plus every measured
    column a row is on that another loaded well has. The one list the criteria rows, a newly added criterion row and
    the sort picker offer, so a column kept for one row can be chosen everywhere."""
    out = enumerate_properties(ctx)
    have = {col for col, _l in out}
    for col, label in _kept_fields(ctx).items():
        if col not in have and col not in INTRINSIC_SORT_FIELDS:
            out.append((col, label))
            have.add(col)
    return out


def no_match_sentence(label: str) -> str:
    """User ruling Q195's sentence for a criterion whose column no well the gallery draws from has."""
    return f"No cells match: the selected wells have no {label} column."


def absent_criteria(ctx, criteria) -> list[str]:
    """The labels of the *criteria* (``Criterion`` list) that match nothing because no well the gallery draws from has
    their column (user ruling Q195), in order.

    Only a criterion that filters (a bound set: ``_passes_criteria`` ignores one with neither), on a measured column (a
    ratio is a definition the picker always offers), with at least one well in the gallery. The caller decides that the
    Source is Criteria (a gate or a saved set ignores the criteria). A column the picker offers is in its probed well,
    the first of the gallery's, so the gallery wells' column names (``narrow_rows.well_column_names``: held frames,
    else Parquet schemas) are read only for a criterion off the picker. Labels are the picker's
    (:func:`page_properties`), else :func:`property_label` when a selection changed since the last refresh."""
    from review.domain.ratio_models import is_ratio_key

    asked = [c for c in criteria if (c.lo is not None or c.hi is not None) and not is_ratio_key(c.column)]
    if not asked:
        return []
    props = page_properties(ctx)
    offered = {col for col, _label in enumerate_properties(ctx)}
    asked = [c for c in asked if c.column not in offered]
    if not asked:
        return []
    wells = cell_browser_source_wells(ctx)
    if not wells:
        return []
    from review.data.narrow_rows import well_column_names

    present = set().union(*(well_column_names(ctx, w) for w in wells))
    labels = dict(props)
    return [labels.get(c.column) or property_label(c.column) for c in asked if c.column not in present]


def property_label(col: str) -> str:
    """The picker's label for a measured column it does not list now (the probed well lacks it): the same naming
    :func:`enumerate_properties` gives each family."""
    if col.startswith("shape_"):
        from review.domain.size_classes import shape_column_label
        return shape_column_label(col)
    parts = split_metric_col(col)
    return parts[2] if parts else col


def cell_browser_channels(ctx) -> list[str]:
    """Fluorescence channels for the Cell Browser chips.

    Prefers ``ctx.state.channel.fluor_channels`` (the ctx-wide detected
    list), but falls back to detecting channels from a loaded well's columns so
    the chips still appear if that list isn't populated when the tab builds /
    refreshes."""
    chans = list(getattr(ctx.state.channel, "fluor_channels", None) or [])
    if chans:
        return [str(c) for c in chans]
    df = _sample_df(ctx)
    if df is not None:
        return [str(c) for c in detect_fluor_channels(df)]
    return []


def enumerate_properties(ctx) -> list[tuple[str, str]]:
    """Ordered ``[(column_or_ratiokey, label)]`` of every measured per-cell
    property available in the current dataset, for the criteria-property picker.

    Families, in order: fluorescence intensity metrics, smFISH counts, shape
    features, ratios. Empty when no dataset is loaded.
    """
    df = _sample_df(ctx)
    out: list[tuple[str, str]] = []
    if df is not None:
        for ch in detect_fluor_channels(df):
            for key in intensity_keys():
                col = f"{ch}_{key}"
                if col in df.columns:
                    parts = split_metric_col(col)
                    out.append((col, parts[2] if parts else col))
        for ch in detect_smfish_channels(df):
            col = f"{ch}_smfish_count"
            parts = split_metric_col(col)
            out.append((col, parts[2] if parts else f"{ch.upper()} (spots)"))
        from review.domain.size_classes import shape_column_label
        for col in detect_shape_features(df):
            out.append((col, shape_column_label(col)))
    # Ratios are virtual columns (no df column); offer every defined ratio.
    ratios = getattr(ctx.state.channel, "ratio_index", None) or {}
    for key, ratio in ratios.items():
        label = getattr(ratio, "name", None) or str(key)
        out.append((key, f"{label} (ratio)"))
    # Dedup preserving order.
    seen: set = set()
    deduped: list[tuple[str, str]] = []
    for col, lbl in out:
        if col not in seen:
            seen.add(col)
            deduped.append((col, lbl))
    return deduped


def sort_field_options(ctx) -> list[tuple[str, str]]:
    """Ordered ``[(field, label)]`` for the sort-key picker.

    The intrinsic image dimensions (Well, plus Timepoint / FOV when the dataset
    has them, or a sort row is kept on one another loaded well has) followed by every property the criteria
    picker offers (``page_properties``), so
    a sort key can be any of well / timepoint / filter value / metric value.
    """
    df = _sample_df(ctx)
    kept = _kept_fields(ctx)
    out: list[tuple[str, str]] = [("well", "Well")]
    for field, label in (("timepoint", "Timepoint"), ("fov", "FOV")):
        if (df is not None and any(c in df.columns for c in INTRINSIC_SORT_FIELDS[field])) or field in kept:
            out.append((field, label))
    out.extend(page_properties(ctx))
    return out


def _natural_key(s: str):
    """Numeric-first natural sort key (mirrors criteria_view._sort_key)."""
    try:
        return (0, float(s))
    except (TypeError, ValueError):
        return (1, str(s))


def _is_missing(v) -> bool:
    """True for sort values we treat as "unmeasurable" → always sorted last."""
    if v is None:
        return True
    try:
        return bool(np.isnan(v))
    except (TypeError, ValueError):
        return False


def _passes_criteria(df, criteria: list[Criterion], ratios) -> np.ndarray:
    """Boolean mask over *df* of cells satisfying every criterion (AND).

    A criterion with both bounds unset is ignored. NaN values fail any set
    bound (we never include a cell we can't measure against an active filter).
    """
    mask = np.ones(len(df), dtype=bool)
    for crit in criteria:
        if crit.lo is None and crit.hi is None:
            continue
        vals = resolve_value_series(df, crit.column, ratios).to_numpy()
        if crit.lo is not None:
            mask &= np.greater_equal(vals, crit.lo, where=np.isfinite(vals),
                                     out=np.zeros_like(vals, dtype=bool))
        if crit.hi is not None:
            mask &= np.less_equal(vals, crit.hi, where=np.isfinite(vals),
                                  out=np.zeros_like(vals, dtype=bool))
    return mask


def _gate_nanowell_values(ctx, gate_mode: bool, gates) -> pd.DataFrame | None:
    """The nanowell rows a gate on a nanowell metric reads in gate mode (``observations.nanowell_gate_values``),
    else ``None``."""
    return nanowell_gate_values(ctx, gates) if gate_mode and gates else None


def cell_browser_source_wells(ctx) -> list[str]:
    """Wells the Cell Browser draws from — it MIRRORS what the plotting tabs draw.

    * **Group mode** (sample-definition groups exist): the union of the visible
      (non-hidden) replicate-set groups (``_rep_sets_active``) + the active solo
      wells — exactly the set the Scatter plots and the sidebar plate paints. So
      the gallery follows the scatter live (toggling a group on the plate updates
      both), and focus changes never "lose" wells because both panes read the
      same source. May be empty when every group is hidden — mirroring the
      (also-empty) scatter.
    * **No groups**: the explicit individual plate selection (``selected_wells``).
    * **Neither** (first open): every loaded well, so the gallery / FOV picker
      still populate before anything is defined.
    """
    paths = ctx.state.dataset.well_paths
    sel = ctx.state.selection
    # ``getattr`` guards keep this importable for lightweight test stubs that
    # only populate ``selected_wells`` — the real ctx always provides all three.
    selections = getattr(sel, "selections", None)
    selected_wells = getattr(sel, "selected_wells", None) or ()
    if selections or variable_grouping_in_force(ctx):
        # ``plot_replicate_sets`` carries the solo wells too, and under a
        # variable grouping the visible values — the plate's own active set.
        wells: list[str] = []
        seen: set = set()
        for rset in plot_replicate_sets(ctx):
            for w in rset.wells:
                if w in paths and w not in seen:
                    seen.add(w)
                    wells.append(w)
    elif selected_wells:
        wells = [lbl for lbl in selected_wells if lbl in paths]
    else:
        wells = list(paths.keys())
    key = parse_rc
    return sorted(wells, key=key)


def collect_cells(
    ctx,
    criteria: list[Criterion],
    timepoints: list[float] | None = None,
    fovs: list[str] | None = None,
    sort_keys: list[SortKey] | None = None,
    *,
    live_sync: bool = False,
) -> list[CellDescriptor]:
    """Ordered list of cells (across selected wells) matching *criteria* within
    the selected *timepoints* and *fovs*.

    ``timepoints`` / ``fovs`` are a strict include-list (tri-state):

    * ``None`` → that dimension isn't filtered (e.g. a dataset with no timepoint
      column, so there's nothing to choose);
    * ``[]`` → options exist but none are selected → **no cells** match;
    * non-empty → only cells in those timepoints / FOVs.

    ``sort_keys`` defines the gallery order: an ordered list of
    :class:`SortKey` (well / timepoint / fov / any metric, ascending or
    descending). When empty/None the cells keep their natural per-well row
    order. Cells with no measurable value for a key sort **last** for that key.

    Criteria-only filtering per the feature spec: the ctx-wide Included/QC/Crop
    inclusion verdicts are intentionally NOT applied to the *criteria* path, so a cell
    that failed one of those is still listed. The one verdict that is applied, in every
    source, is ``MaskEdit_Pass`` (a cell erased in the track editor has no mask left to
    cut a tile from, and it is the only thing that writes that column), so an erased cell
    is never a tile; the count line's edit notice still says how many were removed. In **scatter-
    gate mode**, the gate must mirror the scatter cloud, which is drawn
    only over ``df_included_mask``-passing cells — so that path additionally
    intersects the gate with QC/crop/cell-gating inclusion.
    """
    ratios = getattr(ctx.state.channel, "ratio_index", None) or {}
    target = (None if timepoints is None
              else np.asarray([float(t) for t in timepoints], dtype=float))
    fov_set = None if fovs is None else {str(f) for f in fovs}
    keys = list(sort_keys or [])

    # N9: caption each crop with the active channel's smFISH spot count.
    st = getattr(ctx.runtime.cell_browser, "state", None)
    label_spot = bool(getattr(st, "label_spot_count", False))
    active_ch = str(getattr(ctx.state.channel, "active_channel", "") or "").strip().lower()
    spot_col = f"{active_ch}_smfish_count" if active_ch else ""

    # N1: source cells from the active scatter gate(s) instead of the criteria.
    # The gate is the numeric filter (criteria are ignored — "gate overrides
    # criteria"); timepoint/FOV still narrow, but an empty include-list relaxes
    # to "all" in gate mode so the gated cells aren't hidden by the deselected
    # default. With the mode on but no gate drawn, no cells match (the caller
    # shows a "draw a gate" hint).
    gate_mode = bool(getattr(st, "scatter_gate_mode", False))
    # Saved cells as the source: exactly the set's usable cells (those in
    # wells re-segmented since it was saved are left out — they may be other
    # cells now), from the wells that hold them, with no criteria and no
    # inclusion layer: the set is the user's own list.
    set_cells = None if gate_mode else _saved_set_cells(ctx, getattr(st, "saved_cells", None))
    gates = []
    if gate_mode:
        all_gates = list(ctx.state.cell_gating.scatter_gates or [])
        # Only the gate(s) the user picked in the sidebar (None ⇒ all gates).
        chosen = getattr(ctx.runtime.cell_browser, "gate_choices", None)
        if chosen is None:
            gates = all_gates
        else:
            gates = [g for g in all_gates if str(g.get("name") or "") in chosen]

    # Relax an empty timepoint/FOV include-list on the live auto-sync path (and
    # in gate mode), so a Split View selection change shows the cells immediately
    # instead of a silently-blank gallery — the tp/FOV pickers start fully
    # deselected. The explicit Generate button keeps the strict tri-state (empty →
    # "pick timepoints" hint) so its deliberate affordance is unchanged.
    if gate_mode:
        # Gate mode mirrors the scatter cloud, which is drawn over the scatter's
        # own selected timepoint subset. When the Cell Browser's own picker is at
        # its (deselected) default, honour that subset rather than relaxing to
        # "all timepoints" — otherwise the gallery loads cells from timepoints the
        # gate was never drawn over. An explicit browser-picker selection still
        # wins (it stays in ``target``).
        if target is None or target.size == 0:
            scatter_tps = _scatter_selected_timepoints(ctx)
            if scatter_tps is None:
                # No scatter subset available → relax to "all" (old fallback).
                target = None
            else:
                target = np.asarray([float(t) for t in scatter_tps], dtype=float)
        if fov_set is not None and not fov_set:
            fov_set = None
    elif _relaxes_empty_pickers(live_sync, set_cells):
        if target is not None and target.size == 0:
            target = None
        if fov_set is not None and not fov_set:
            fov_set = None

    out: list[CellDescriptor] = []
    # One parallel value list per sort key (aligned with ``out``), filled per
    # well so the cross-well sort below has a value for every cell.
    sort_cols: list[list] = [[] for _ in keys]
    # Source from the LIVE well selection (shared ctx state) in every mode,
    # including gate mode. The selection is global, so in Split View the Cell
    # Browser and the Scatter stay in sync — changing the wells on either pane
    # drives both. (An earlier attempt froze the gallery to the wells stamped on
    # the gate at draw time; that decoupled the panes, which is the opposite of
    # what's wanted.)
    selected = _source_wells(ctx, set_cells)
    # A gate drawn on a nanowell metric reads each cell's own nanowell's value, as Cell Gating applies it.
    nanowell_values = _gate_nanowell_values(ctx, gate_mode, gates)
    for well in selected:
        df = get_rows(ctx, well)
        if df is None or df.empty:
            continue
        mask = _source_mask(df, well, gate_mode=gate_mode, gates=gates, ratios=ratios,
                            nanowell_values=nanowell_values, set_cells=set_cells,
                            criteria=criteria)
        mask &= _not_erased(df)
        if target is not None and "timepoint_hours" in df.columns:
            if target.size == 0:
                mask &= False  # options exist, none selected → no cells
            else:
                tp = pd.to_numeric(df["timepoint_hours"], errors="coerce").to_numpy()
                tp_match = np.zeros(len(df), dtype=bool)
                for t in target:
                    tp_match |= tp_close_mask(tp, t)
                mask &= tp_match
        if fov_set is not None and "fov" in df.columns:
            if not fov_set:
                mask &= False  # options exist, none selected → no cells
            else:
                mask &= df["fov"].astype(str).isin(fov_set).to_numpy()
        if not mask.any():
            continue
        sel = df.loc[mask]
        cols = sel.columns

        def _col(name, default=""):
            return (sel[name].astype(str).to_numpy() if name in cols
                    else np.array([default] * len(sel)))

        fnames = _col("filename")
        nids = _col("nucleus_id")
        fov_vals = _col("fov", "1")
        tp_tokens = _col("timepoint")
        tph = (pd.to_numeric(sel["timepoint_hours"], errors="coerce").to_numpy()
               if "timepoint_hours" in cols else np.full(len(sel), np.nan))
        crow = (pd.to_numeric(sel["shape_centroid_row"], errors="coerce").to_numpy()
                if "shape_centroid_row" in cols else np.full(len(sel), np.nan))
        ccol = (pd.to_numeric(sel["shape_centroid_col"], errors="coerce").to_numpy()
                if "shape_centroid_col" in cols else np.full(len(sel), np.nan))
        spots = (pd.to_numeric(sel[spot_col], errors="coerce").to_numpy()
                 if (label_spot and spot_col in cols) else None)
        ridx = sel.index.to_numpy()
        # Per-key sort values for this well's cells (aligned with the appends
        # below). Intrinsic dimensions are read off the arrays we already have;
        # anything else resolves through the shared value resolver (handles
        # ratios + case-folding) exactly like the criteria filter does.
        key_vals = []
        for sk in keys:
            if sk.field == "well":
                key_vals.append([well] * len(sel))
            elif sk.field == "timepoint":
                key_vals.append(tph.tolist())
            elif sk.field == "fov":
                key_vals.append([str(v) for v in fov_vals])
            else:
                key_vals.append(
                    resolve_value_series(sel, sk.field, ratios).to_numpy().tolist())
        for i in range(len(sel)):
            out.append(CellDescriptor(
                well=well, fov=str(fov_vals[i]), tp_token=str(tp_tokens[i]),
                timepoint_h=float(tph[i]) if np.isfinite(tph[i]) else float("nan"),
                filename=str(fnames[i]), nucleus_id=str(nids[i]),
                row_idx=int(ridx[i]),
                centroid_row=float(crow[i]) if np.isfinite(crow[i]) else None,
                centroid_col=float(ccol[i]) if np.isfinite(ccol[i]) else None,
                spot_count=(int(spots[i]) if spots is not None and np.isfinite(spots[i])
                            else None),
            ))
            for k in range(len(keys)):
                sort_cols[k].append(key_vals[k][i])

    if keys and out:
        out = _apply_sort(ctx, out, keys, sort_cols)
    return out


def _relaxes_empty_pickers(live_sync: bool, set_cells) -> bool:
    """Whether an empty timepoint / FOV picker means "all" rather than "none":
    on the live auto-sync path, and for a saved set, which is its own list."""
    return bool(live_sync) or set_cells is not None


def _source_wells(ctx, set_cells) -> list:
    """The selected wells, or for a saved set the loaded wells that hold its cells."""
    if set_cells is None:
        return cell_browser_source_wells(ctx)
    return sorted({c[0] for c in set_cells} & set(ctx.state.dataset.well_paths or ()), key=parse_rc)


def gallery_source_wells(ctx, st) -> list:
    """The wells the gallery draws from as it is set now (its saved set's, or the plate selection's)."""
    set_cells = None if st.scatter_gate_mode else _saved_set_cells(ctx, getattr(st, "saved_cells", None))
    return _source_wells(ctx, set_cells)


def _saved_set_cells(ctx, name) -> frozenset | None:
    """The usable cells of the saved set *name* (``None`` when no set is the source).

    Cells in wells segmented again since the set was saved are left out — they
    may be other cells now (``core/cell_sets.usable_cells``)."""
    if not name:
        return None
    from review.core.cell_sets import find, usable_cells
    found = find(ctx, name)
    return usable_cells(ctx, found) if found is not None else frozenset()


def _source_mask(df, well, *, gate_mode, gates, ratios, nanowell_values, set_cells, criteria):
    """Which of a well's rows the chosen source admits, before timepoint / FOV narrowing."""
    if gate_mode:
        if not gates:
            return np.zeros(len(df), dtype=bool)
        mask = compute_gate_inclusion(df, gates, ratios, nanowell_values=nanowell_values)
        # Mirror the scatter cloud exactly: the per-cell scatter pre-filters
        # by df_included_mask (QC / crop / cell-gating "Included") before
        # drawing the gate, so a cell that fails those layers is invisible on
        # the plot even when it sits inside the rectangle. The gate gallery
        # must apply the same base inclusion or it shows cells the user can't
        # see on the scatter they gated from (include_gate=False: we apply our
        # own gate above, so don't also require Gate_Pass).
        return mask & df_included_mask(df, include_gate=False).to_numpy()
    if set_cells is not None:
        # The set is the user's own list: no criteria and no inclusion layer (``collect_cells`` still drops a cell the
        # track editor erased, which has no mask left).
        from domain.image_identity import cell_key_tuples_for_dataframe
        keys_of = cell_key_tuples_for_dataframe(df)
        if keys_of is None:
            return np.zeros(len(df), dtype=bool)
        return keys_of.map(lambda k: (well, *k) in set_cells).to_numpy(dtype=bool)
    return _passes_criteria(df, criteria, ratios)


#: The verdict the track editor writes for a cell it erased (``features/tracking/mask_projection_compute.MASK_PASS``;
#: the Cell Browser may not import a sibling feature, and the column is also named in ``data_loading.VERDICT_LAYERS``).
_ERASED_VERDICT = "MaskEdit_Pass"


def _not_erased(df) -> np.ndarray:
    """True for each row whose cell was not erased in the track editor (``MaskEdit_Pass`` 0 is an erased cell; an
    absent or unreadable column reads as all-pass, like every verdict)."""
    if _ERASED_VERDICT not in df.columns:
        return np.ones(len(df), dtype=bool)
    return pd.to_numeric(df[_ERASED_VERDICT], errors="coerce").fillna(1).eq(1).to_numpy()


def _apply_sort(ctx, out, keys: list[SortKey], sort_cols: list[list]):
    """Stable multi-key sort of *out* by *keys* (sort_cols holds each key's
    per-cell value, aligned with *out*).

    Implemented as successive stable passes from least- to most-significant key
    (Python's ``sort`` is stable, so earlier passes break ties in later ones).
    Missing/NaN values are pushed to the end on every pass, so a cell that can't
    be measured against the primary key always lands last.
    """

    order = list(range(len(out)))
    for k in range(len(keys) - 1, -1, -1):
        sk = keys[k]
        vals = sort_cols[k]
        present = [i for i in order if not _is_missing(vals[i])]
        missing = [i for i in order if _is_missing(vals[i])]
        if sk.field == "well":
            present.sort(key=lambda i: parse_rc(str(vals[i])), reverse=not sk.ascending)
        elif sk.field == "fov":
            present.sort(key=lambda i: _natural_key(vals[i]), reverse=not sk.ascending)
        else:
            present.sort(key=lambda i: vals[i], reverse=not sk.ascending)
        order = present + missing
    return [out[i] for i in order]
