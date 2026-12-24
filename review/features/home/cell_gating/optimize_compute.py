"""The ON-cutoff optimizer without its window: what can be asked of it, what it refuses, and the scan of two wells.

The Cell Gating window (``optimizer_view`` + ``controller``) and an agent's request (``features/agent/suggest_cutoff``) both
call :func:`refusal`, :func:`fitted_range` and :func:`scan`, so the two cannot answer the same question differently. Nothing
here touches a widget or changes the dataset, so a scan can run on any thread.
"""

from __future__ import annotations

import numpy as np

from pipeline.threshold_optimize import DEFAULT_MAX_CANDIDATES, DEFAULT_SPECIFICITY_WEIGHT
from review.core.channel_state_controller import ratio_label_for
from review.data.data_loading import get_rows
from review.data.plate_scan import per_well
from review.features.home.cell_gating.gating_compute import (
    VALIDITY_COLUMNS,
    _distinct_timepoints,
    _earliest_timepoint,
    _optimize_thresh_frac_on_between_wells,
    _timepoint_label,
    _valid_values_for_channel,
)

#: The baseline that is each well's own earliest timepoint.
FIRST_TIMEPOINT = "__t0__"
#: The control that is none.
NO_CONTROL = "—"
MIN_MAX_POINTS = 10
#: What the optimizer does when nothing else is asked of it: the raw fraction-on, no fold change.
NO_FOLD_CHANGE = {"ctrl_label": "", "baseline": None, "op_ctrl": "ratio", "op_t0": "ratio", "order": "ctrl_first"}


class InputsNotReady(Exception):
    """The control or baseline wells of a fold change could not be read."""


def channels(ctx) -> list[tuple[str, str]]:
    """What can be optimized: ``(key, label)`` of every channel, then every ratio."""
    specs: list[tuple[str, str]] = [
        (ch, ch.upper()) for ch in list(ctx.state.channel.fluor_channels)
    ]
    for ratio in list(ctx.state.channel.ratio_metrics or []):
        try:
            label = ratio_label_for(ctx, ratio)
        except Exception:
            label = ratio.name
        specs.append((ratio.key(), f"{label} (ratio)"))
    return specs


def refusal(channel_key: str, well_a: str, well_b: str, *, steps: int, weight: float) -> str | None:
    """Why the optimizer cannot run with these, or ``None``."""
    if not channel_key:
        return "choose a channel first."
    if not well_a or not well_b:
        return "choose two wells first."
    if well_a == well_b:
        return "choose two different wells."
    # Max points is a CEILING on the candidate grid, which the data itself sets
    # (one cut between each pair of neighbouring cell values). A tiny ceiling
    # subsamples that grid down to a handful of cuts and the best of those is
    # then whichever happened to be sampled, which is a useless answer — so the
    # floor stays, with a message that states what the field now means.
    if steps < MIN_MAX_POINTS:
        return (
            f"“Max points” must be at least {MIN_MAX_POINTS} — it caps "
            "how many of the thresholds the data offers get scanned, and a cap "
            "that small leaves nothing to choose between."
        )
    if not (weight > 0):
        return (
            "“Spec. weight” must be greater than 0 — it "
            "is what a cell counted ON in “Well B” costs relative to a cell "
            "missed in “Well A”. Use 1 to weigh the two alike."
        )
    return None


def fitted_range(ctx, channel_key: str, well_a: str, well_b: str, timepoint) -> tuple[float, float] | None:
    """``(min, max)`` of the channel's values over both wells as Min and Max hold them, or ``None`` when neither has one."""
    ratios = getattr(ctx.state.channel, "ratio_index", None) or {}
    extents = [e for e in (_well_value_extent(ctx, well, channel_key, ratios, timepoint)
                           for well in (well_a, well_b)) if e is not None]
    if not extents:
        return None
    lo = min(e[0] for e in extents)
    hi = max(e[1] for e in extents)
    if not (np.isfinite(lo) and np.isfinite(hi)):
        return None
    return float(f"{lo:.6g}"), float(f"{hi if hi > lo else lo + 1.0:.6g}")


def cutoff_of(result) -> float:
    """The number a cutoff box holds once *result* is applied."""
    return float(f"{result.threshold:.6g}")


def scan(ctx, channel_key: str, well_a: str, well_b: str, *, lo: float, hi: float, steps: int = DEFAULT_MAX_CANDIDATES,
         weight: float = DEFAULT_SPECIFICITY_WEIGHT, timepoint=None, fold_change: dict | None = None,
         report=None) -> tuple | None:
    """The cut that best separates *well_a* (positive) from *well_b*: ``(result, fold-change inputs, note)``.

    ``ValueError`` says why the data has none, and :class:`InputsNotReady` that a control could not be read. *report* is
    the progress popup's, asked between the read and the scan whether it was cancelled (``None`` is then the answer).
    """
    ratios = getattr(ctx.state.channel, "ratio_index", None) or {}
    if report is not None:
        report.stage(f"Reading {well_a} and {well_b}…")
    try:
        fc_kwargs, fc_note = _fold_change_inputs(
            ctx, fold_change or NO_FOLD_CHANGE, channel_key=channel_key, well_a=well_a,
            well_b=well_b, timepoint=timepoint, ratios=ratios,
        )
    except Exception as exc:
        raise InputsNotReady(str(exc)) from exc
    rows_a = get_rows(ctx, well_a)
    rows_b = get_rows(ctx, well_b)
    if report is not None:
        if report.cancelled:
            return None
        report.stage(f"Scanning {channel_key} thresholds between {well_a} and {well_b}…")
    result = _optimize_thresh_frac_on_between_wells(
        rows_a,
        rows_b,
        channel_key=channel_key,
        min_threshold=lo,
        max_threshold=hi,
        steps=steps,
        ratios=ratios,
        timepoint=timepoint,
        weight=weight,
        **fc_kwargs,
    )
    return result, fc_kwargs, fc_note


def _fold_change_inputs(ctx, settings, *, channel_key, well_a, well_b, timepoint, ratios):
    """Resolve the optimizer's fold-change config into optimizer kwargs + a note.

    *settings* is what the optimizer's own fold-change
    controls hold (independent of the plot tabs). This resolves
    the chosen control label into a pooled control population at the scan
    timepoint, and each well's baseline-timepoint population; it reads wells and
    no widget, so it runs on the optimizer's thread. Returns ``(kwargs, note)``
    where *kwargs* feeds ``_optimize_thresh_frac_on_between_wells`` /
    ``_scan_fc_fractions`` (empty ⇒ raw fraction-on) and *note* is a status
    suffix describing the active normalisation.
    """
    from review.domain.fold_change import resolve_control_wells

    ctrl_label = settings["ctrl_label"]
    baseline_data = settings["baseline"]
    kwargs: dict = {
        "op_ctrl": settings["op_ctrl"],
        "op_t0": settings["op_t0"],
        "order": settings["order"],
    }
    notes: list = []

    # vs control — pool the resolved control wells' valid values at this scan tp.
    if ctrl_label and ctrl_label != NO_CONTROL:
        ctrl_wells = resolve_control_wells(ctx, ctrl_label)
        chunks = [
            _valid_values_for_channel(get_rows(ctx, w), channel_key, ratios, timepoint)
            for w in ctrl_wells if w in (ctx.state.dataset.well_paths or {})
        ]
        chunks = [c for c in chunks if c.size]
        if chunks:
            kwargs["ctrl_values"] = np.concatenate(chunks)
            notes.append(f"vs {ctrl_label}")

    # vs baseline timepoint — each well's own population at the baseline tp.
    if baseline_data is not None:
        def _base_vals(well):
            df = get_rows(ctx, well)
            tp = _earliest_timepoint(df) if baseline_data == FIRST_TIMEPOINT else baseline_data
            if tp is None:
                return np.array([], dtype=float)
            return _valid_values_for_channel(df, channel_key, ratios, tp)
        kwargs["base_values_a"] = _base_vals(well_a)
        kwargs["base_values_b"] = _base_vals(well_b)
        notes.append("vs t0" if baseline_data == FIRST_TIMEPOINT
                     else f"vs {_timepoint_label(baseline_data)}")

    note = f" (fold change {', '.join(notes)})" if notes else ""
    return kwargs, note


def timepoints_of(ctx, wells: list[str]) -> list:
    """The distinct timepoints of *wells*, in order."""
    tps = {tp for label in wells if label in (ctx.state.dataset.well_paths or {}) for tp in _well_timepoints(ctx, label)}
    return sorted(tps, key=lambda t: (0, t[1]) if t[0] == "hours" else (1, str(t[1])))


def _well_timepoints(ctx, label: str) -> list:
    """*label*'s distinct timepoints, from a narrow read, remembered per well (``plate_scan``).

    The identity columns every narrow read carries hold both timepoint spellings
    ``_distinct_timepoints`` reads, so nothing else is asked for.
    """
    return per_well(ctx, "cell_gating_timepoints", label, (), _distinct_timepoints,
                    columns=VALIDITY_COLUMNS) or []


def _well_value_extent(ctx, label: str, channel_key: str, ratios, timepoint) -> tuple | None:
    """``(min, max)`` of *label*'s valid values for *channel_key*, or ``None`` when it has none.

    The optimizer's Min/Max fit pools two wells and takes two numbers from the
    pool, which the two wells' own extents answer exactly. Read narrowly — the
    value's inputs, the identity columns and the verdicts' — and remembered per
    well until its rows change; a ratio the index does not know reads the whole
    frame, as ``value_inputs`` asks.
    """
    from review.data.narrow_rows import value_inputs
    from review.domain.ratio_models import is_ratio_key

    val_col = channel_key if is_ratio_key(channel_key) else f"{channel_key}_mean_intensity"
    want = value_inputs(val_col, ratios)
    ratio = (ratios or {}).get(channel_key) if is_ratio_key(channel_key) else None
    params = (channel_key, timepoint,
              tuple(sorted(ratio.to_dict().items())) if ratio is not None else None)

    def _extent(df) -> tuple[float, float] | None:
        values = _valid_values_for_channel(df, channel_key, ratios, timepoint)
        if values.size == 0:
            return None
        return float(np.nanmin(values)), float(np.nanmax(values))

    return per_well(ctx, "cell_gating_value_extent", label, params, _extent,
                    columns=None if want is None else want | VALIDITY_COLUMNS)
