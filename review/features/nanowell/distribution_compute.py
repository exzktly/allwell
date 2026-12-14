"""What the Distribution view draws, as data: panels, swarms, the per-well line and statistics, and every
exclusion counted by reason (tracker V3b, V3d, V3e; decisions U1, U2, U3, U11, U13).

The renderer turns a :class:`DistributionModel` into a figure and adds nothing of its own, so everything a
reader could count on the figure — dots, exclusions, the used total, the statistic over wells — is decided
here and testable without a screen.

**Two layouts, one figure** (U3). *Along x: Time* draws one panel per well — or, when replicate sets are
defined, one panel per set with each member well its own sub-swarm (U2) — and timepoints along the axis, the
well medians joined over time. *Along x: Wells* draws one panel at one timepoint (the latest by default, U13)
with each group along the axis, its member wells as sub-swarms, and the group's centre and 95% interval over
**wells** beside it (U11). Nanowells are never pooled across wells into one swarm.

**Every nanowell is accounted for** (V3e). A swarm's ``excluded`` counts its nanowells with no value by
:func:`series_compute.exclusion_reason`, labelled by :func:`reason_label`; ``drawn + hidden + excluded`` is
the swarm's roster. ``hidden`` are dots with a value that did not fit the slot, stated on the figure as
"+N more at v" (:mod:`beeswarm_compute`).
"""

from __future__ import annotations

import math
from util.timepoint import hours_label
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from review.domain.qc_params import SIZE_UNITS
from review.features.nanowell import background_compute, moving_compute, size_class_compute
from review.features.nanowell.collect import VOLUME_COLUMN, is_volume, volume_of  # noqa: F401  (the page's one predicate)
from review.features.nanowell.decorate_compute import Decoration, band_spans, order_groups, sub_band_spans
from review.features.nanowell.series_compute import NO_BASELINE_TIMEPOINT, NO_VOLUME, exclusion_reason
from review.features.nanowell.summary_compute import (LOG_METRICS, group_summary, names_its_hours, timepoint_phrase,
                                                       well_statistic, well_summary)

TIME, WELLS = "time", "wells"

#: The page's metrics: key -> (label, needs a channel). A channel metric's column is ``<key>_<channel>``.
METRICS = {
    "n": ("Cell count", False),
    "c": ("Confluence", False),
    "brightness": ("Cell fluorescence (mean per cell)", True),
    "signal": ("Nanowell fluorescence (total)", True),
    "count_fc": ("Count fold change", False),
    "log2_count_fc": ("log₂ count fold change, (n + 1) / (n₀ + 1)", False),
    "confluence_fc": ("Confluence fold change", False),
    "brightness_fc": ("Cell fluorescence fold change", True),
    "signal_fc": ("Nanowell fluorescence fold change", True),
    "growth_rate": ("Growth rate (per hour, from ln n)", False),
    "occupancy_class": ("Occupancy at baseline (cells)", False),
    # The size classes Cell Gating defines (``size_class_compute``), named "Size class 1/2" until the user's labels
    # replace them (:func:`metric_label`'s *sizes*).
    **{key: (label, False) for key, label in size_class_compute.LABELS.items()},
    # The mean volume of a nanowell's cells: measured only by a whole-volume run, so it is offered only on one
    # (:func:`available_metrics`).
    "volume": ("Cell volume (mean per cell)", False),
    "volume_fc": ("Cell volume fold change", False),
}
#: The metrics only a whole-volume run measures: left out of the Metric list of every other dataset.
VOLUME_ONLY = frozenset({"volume", "volume_fc"})
#: What a whole-volume run's measures are of, which the 2-D wording does not say: the cell fluorescence is a mean over a
#: cell's voxels, the nanowell fluorescence a total over the volume, the confluence is read on the locating plane
#: (``pipeline.nanowell_measure``), and the volume is in µm³ (voxels where the voxel's size is unknown: ``{unit}`` is filled from
#: ``qc_params.SIZE_UNITS`` by :func:`metric_name`). Written once, here.
VOLUME_LABELS = {
    "brightness": "Cell fluorescence (mean per cell, over its volume)",
    "signal": "Nanowell fluorescence (total over the volume)",
    "c": "Confluence (on the locating plane)",
    "volume": "Cell volume (mean per cell, {unit})",
    "volume_fc": "Cell volume fold change",
}


def offered_metrics(volume: bool | str) -> tuple[str, ...]:
    """The keys of :data:`METRICS` a dataset offers, in the page's order: every one but those only a whole-volume run
    measures (:data:`VOLUME_ONLY`), unless *volume*."""
    return tuple(key for key in METRICS if volume or key not in VOLUME_ONLY)


def available_metrics(data) -> tuple[str, ...]:
    """The metrics the page offers for *data* (``collect.NanowellData``): :func:`offered_metrics` for its ``is_volume``.
    Every list of metrics a person chooses from is built from this, never from :data:`METRICS` directly."""
    return offered_metrics(is_volume(data))


def metric_name(metric: str, volume: bool | str = False) -> str:
    """*metric*'s label with no channel or background: :data:`VOLUME_LABELS`' wording on a whole-volume dataset where it
    has one, else :data:`METRICS`'. *volume* is ``False`` for a dataset that is not a whole-volume run's, and for one
    that is ``True`` or the column its cells' volume is read from (``collect.volume_of``), whose unit the volume label
    names (``qc_params.SIZE_UNITS``; µm³ for ``True``)."""
    if not (volume and metric in VOLUME_LABELS):
        return METRICS[metric][0]
    return VOLUME_LABELS[metric].format(unit=SIZE_UNITS[volume if isinstance(volume, str) else VOLUME_COLUMN])


def metric_label(metric: str, channel: str | None = None, modes=(), sizes=None, volume: bool | str = False) -> str:
    """*metric*'s axis label for wells whose fluorescence was measured under *modes* (``background_compute``, one per
    well): a fluorescence metric names what its background was — "Cell fluorescence (mean per cell, empty-well
    background subtracted) · GFP" — and a channel metric names its channel. *sizes* (Cell Gating's
    ``SizeClassRule``) puts the user's class labels in a size metric's name. *volume* (a whole-volume dataset) names
    the volume a measure comes from (:data:`VOLUME_LABELS`)."""
    needs = METRICS[metric][1]
    label = metric_name(metric, volume)
    if sizes is not None:
        label = sizes.name(label)
    words = background_compute.clause(metric, modes)
    if words:
        label = f"{label[:-1]}, {words})" if label.endswith(")") else f"{label} ({words})"
    return label + (f" · {channel}" if needs and channel else "")


def metric_labels(sizes=None, volume: bool | str = False) -> dict:
    """``metric -> label``, in the page's order — for a caller outside this feature (Batch Export) that reaches
    it through a lazy proxy, which can only call. *sizes* names the size classes (:func:`metric_label`); *volume* is
    a whole-volume dataset's, whose list holds the volume metric and the wording of :data:`VOLUME_LABELS`."""
    labels = {key: metric_name(key, volume) for key in offered_metrics(volume)}
    return {key: (label if sizes is None else sizes.name(label)) for key, label in labels.items()}


#: Metrics with one value per nanowell, not per timepoint: drawn across wells only (interface plan §6.2 #4).
PER_NANOWELL = frozenset({"growth_rate", "occupancy_class"})
#: Metrics that depend on the baseline (the Baseline control is greyed for the others).
BASELINE_METRICS = frozenset({"count_fc", "log2_count_fc", "confluence_fc", "brightness_fc", "signal_fc",
                              "volume_fc", "occupancy_class", *size_class_compute.FC_COLUMNS})
_OCCUPANCY_VALUE = {"0": 0.0, "1": 1.0, "2": 2.0, "3+": 3.0}
#: Metrics whose values are whole numbers by definition, packed into bands (U1). Decided by the metric, not by
#: the values: a fold change on one timepoint is all 1.0 and is still a continuous quantity.
INTEGER_METRICS = frozenset({"n", "occupancy_class", *size_class_compute.INTEGER_COLUMNS})
#: The timepoint label the per-nanowell metrics are summarised under (each well's own first timepoint).
PER_NANOWELL_LABEL = "per nanowell"

#: Short labels for :func:`series_compute.exclusion_reason`'s strings, as the figure prints them.
#: The reason a value is left out under the fixed cohort (tracker I8): its nanowell lacks one at some timepoint.
COHORT_REASON = "not measured at every timepoint"

_REASON_LABELS = {
    "occluded": "occluded", "clipped": "clipped", "unaddressed": "no address", "not_located": "not located",
    "absent": "not in roster", "never measured": "never measured",
    "identity_contradicted": "identity contradicted", "field_excluded": "field excluded",
    "out_of_focus": "rim out of focus",
    "fused (no count)": "fused, no count", "no count": "no count", "no confluence": "no confluence",
    "no cells": "no cells", "no fluorescence": "no fluorescence", NO_VOLUME: NO_VOLUME,
    "no volume at baseline": "no volume at baseline",
    "seeded later": "no cells at baseline", "empty at baseline": "empty at baseline",
    "no confluence at baseline": "no confluence at baseline",
    "no signal above background at baseline": "no signal at baseline",
    "fewer than three timepoints with cells and a time": "< 3 timepoints with cells",
    "no count at baseline": "no count at baseline",
    # A named-timepoint baseline on a well never imaged at that timepoint (reached as "baseline <this>").
    NO_BASELINE_TIMEPOINT: "timepoint not in this well",
    COHORT_REASON: "outside the fixed cohort",
    moving_compute.EARLY_REASON: "before the first full moving window",
    moving_compute.LATE_REASON: "after the last full moving window",
    moving_compute.GAP_REASON: "moving window has a gap",
    moving_compute.IDENTITY_REASON: "moving window not joinable",
    moving_compute.BASELINE_REASON: "moving window reaches the baseline",
    moving_compute.BASE_EARLY_REASON: "baseline window before the first timepoint",
    moving_compute.BASE_GAP_REASON: "baseline window has a gap",
    moving_compute.BASE_IDENTITY_REASON: "baseline window not joinable",
    moving_compute.BASE_LATE_REASON: "baseline window after the last timepoint",
    size_class_compute.NOT_SET: "size classes not set",
    size_class_compute.NOT_READ: "cells not read",
    size_class_compute.NOT_JOINED: "cells not joined",
    size_class_compute.MISMATCH: "classes exceed the count",
    size_class_compute.SECOND_EMPTY: "second class empty",
    size_class_compute.NONE_CLASSIFIED: "no classified cells",
    "size class empty at baseline": "class empty at baseline",
    # A fold change's baseline value missing for a reason the value's own table did not give ("baseline: no value").
    "no value": "no value",
    "size ratio zero at baseline": "ratio zero at baseline",
}


def reason_label(reason: str) -> str:
    """The figure's label for an exclusion reason. Raises ``KeyError`` for one it has never seen, so a new
    reason cannot reach a figure unlabelled (a test enumerates every reason the data layer can produce)."""
    if reason in _REASON_LABELS:
        return _REASON_LABELS[reason]
    if reason.startswith("baseline: "):
        return "baseline: " + _REASON_LABELS[reason[len("baseline: "):]]
    if reason.startswith("baseline "):
        return "baseline " + _REASON_LABELS[reason[len("baseline "):]]
    raise KeyError(reason)


def moving_window_for(metric: str, window: int) -> int:
    """The moving average's window a figure of *metric* uses: *window* clamped (``moving_compute``), and 0 for a
    per-nanowell metric, which has no values over time to average. Batch Export writes it beside each summary row."""
    return 0 if metric in PER_NANOWELL else moving_compute.clamp_window(window)


def metric_column(metric: str, channel: str | None) -> str:
    """The metrics-frame column for a page metric; a channel metric needs a channel."""
    label, needs = METRICS[metric]
    if not needs:
        return metric
    if not channel:
        raise ValueError(f"{label} needs a fluorescence channel")
    return f"{metric}_{channel}"


def match_channel(active: str | None, channels) -> str | None:
    """The data's channel spelled as the app's shared selector names it (case-insensitive), or ``None``."""
    wanted = (active or "").strip().lower()
    return next((c for c in channels if c.lower() == wanted), None)


@dataclass
class Swarm:
    label: str                       # the timepoint (time axis) or the well (wells axis)
    well: str
    x: float                         # the slot's centre on the panel's x axis
    values: np.ndarray               # the metric, one per nanowell with a value
    sites: list                      # (well, q, r) for each value
    occupancy: list                  # occupancy class for each value ("0" / "1" / "2" / "3+" / None)
    n_roster: int
    excluded: dict = field(default_factory=dict)       # label -> count
    group: str = ""                  # the group (replicate set or lone well) the swarm is drawn for

    @property
    def n_excluded(self) -> int:
        return int(sum(self.excluded.values()))


@dataclass
class GroupStat:
    group: str
    x: float
    centre: float
    ci_low: float
    ci_high: float
    n_wells: int
    df: int | None
    vs_control: float
    wells_without_value: list


@dataclass
class Panel:
    title: str
    swarms: list
    ticks: list                      # (x, label)
    medians: dict = field(default_factory=dict)        # well -> [(x, median)], joined over time
    stats: list = field(default_factory=list)          # GroupStat, wells axis only
    #: ``(x first, x last, label)`` per *Split by* band along the wells axis, and per *Then by* sub-band
    #: (``decorate_compute.band_spans``); empty when not split, and always along time, where each group is a panel.
    bands: list = field(default_factory=list)
    sub_bands: list = field(default_factory=list)


@dataclass
class DistributionModel:
    metric: str
    column: str
    label: str
    axis: str
    integer: bool
    panels: list
    timepoint: str = ""
    timepoint_h: float = math.nan                      # *timepoint*'s hours, NaN when unknown or not one timepoint
    control: str = ""
    baseline: str = "earliest"
    notes: list = field(default_factory=list)          # sentences printed in the footer: how to read the figure
    #: Sentences printed in the footer whatever the page's *Notes* switch: what changes or leaves out the values drawn
    #: (wells with no table, excluded fields, gated cells, rims out of focus, the Subset's count, a fixed cohort, a
    #: moving average), the results stated beside them (the fraction responding at a cut), and the keys to what is
    #: drawn (the identity marks, the timepoint names under an axis of hours, where those hours came from).
    alerts: list = field(default_factory=list)
    x_label: str = ""                                  # what the x axis is, written once under the bottom row
    time_note: str = ""                                # the timepoint names at their hours, the footer's last note
    #: The cut the user set for this metric (tracker I9), or ``None``: then no fraction responding is computed.
    responding_above: float | None = None
    #: ``(group, fraction, timepoint)`` per group: the mean of its wells' fractions responding at *timepoint*.
    responding: list = field(default_factory=list)
    #: The count at the baseline the *Subset* holds every kept nanowell to (``Subset.start_bounds``; ``(None, None)``:
    #: no bound), for the occupancy key, which greys the classes the subset removes.
    starting: tuple = (None, None)
    #: ``(well, timepoint) -> verdict`` for the timepoints whose nanowell identity is not confirmed, which the time
    #: axis hatches (``identity_compute.timepoint_marks``); empty along wells.
    identity_marks: dict = field(default_factory=dict)
    #: *Colour by* / *Split by* / *Then by* (``decorate_compute``): the dots' inks and the bands. Undecorated by default.
    decoration: Decoration = field(default_factory=Decoration)
    #: ``well -> what the figure calls it`` (``controller.well_names``), for the Statistics samples of the
    #: ``nanowells`` unit; a well missing from it prints itself. (A sub-swarm under a group prints the bare well:
    #: the group's name is on the tick above it.)
    well_names: dict = field(default_factory=dict)
    #: Set when the moving average left no value of the drawn ones (``moving_compute.nothing_left_text``): the
    #: figure says this in place of an empty plot.
    empty: str = ""

    def swarms(self):
        return [s for p in self.panels for s in p.swarms]

    @property
    def n_roster(self) -> int:
        return sum(s.n_roster for s in self.swarms())

    @property
    def n_used(self) -> int:
        return sum(len(s.values) for s in self.swarms())

    def excluded(self) -> dict:
        out: dict[str, int] = {}
        for s in self.swarms():
            for k, v in s.excluded.items():
                out[k] = out.get(k, 0) + v
        return dict(sorted(out.items(), key=lambda kv: (-kv[1], kv[0])))


def _values(rows: pd.DataFrame, column: str) -> pd.Series:
    if column == "occupancy_class":
        return rows[column].map(_OCCUPANCY_VALUE).astype(float)
    return pd.to_numeric(rows[column], errors="coerce")


def _swarm(rows: pd.DataFrame, column: str, reasons: pd.Series, *, label: str, well: str, x: float,
           group: str = "") -> Swarm:
    values = _values(rows, column)
    has = values.notna()
    excluded: dict[str, int] = {}
    for reason, count in reasons[~has].value_counts().items():
        excluded[reason_label(str(reason))] = excluded.get(reason_label(str(reason)), 0) + int(count)
    kept = rows[has]
    occupancy = [None if pd.isna(v) else str(v) for v in kept["occupancy_class"]]
    sites = list(zip(kept["well"], kept["nw_q"].astype(int), kept["nw_r"].astype(int)))
    return Swarm(label, well, x, values[has].to_numpy(dtype=float), sites, occupancy, len(rows), excluded, group)


def fixed_cohort(frame: pd.DataFrame, column: str, reasons: pd.Series) -> tuple[pd.DataFrame, pd.Series, int, int]:
    """Only the nanowells with a value at every timepoint of their well (tracker I8): ``(frame, reasons, kept,
    sites)``. A value of any other nanowell becomes undefined with :data:`COHORT_REASON`, so it is counted among
    the exclusions rather than vanishing, and every line over time follows one set of nanowells — without it the
    median at each timepoint is over whichever nanowells could be measured then, which can move with no
    nanowell changing."""
    values = pd.to_numeric(frame[column], errors="coerce") if column != "occupancy_class" else frame[column]
    has = values.notna()
    key = [frame["well"], frame["nw_q"], frame["nw_r"]]
    complete = has.groupby(key).transform("all")
    out = has & ~complete
    frame = frame.copy()
    frame.loc[out, column] = np.nan
    reasons = reasons.copy()
    reasons[out] = COHORT_REASON
    sites = frame.drop_duplicates(["well", "nw_q", "nw_r"])
    kept = int(complete.groupby(key).first().sum())
    return frame, reasons, kept, len(sites)


def wells_summary(metrics: pd.DataFrame, wells, metric: str, *, channels=(), channel: str | None = None,
                  cohort: bool = False, responding_above: float | None = None, moving: int = 0,
                  baseline_moving: int = 0, moving_centred: bool = False) -> pd.DataFrame:
    """``summary_compute.well_summary`` for *wells*, prepared exactly as the Distribution view prepares it: a
    per-nanowell metric at each well's own first timepoint, labelled :data:`PER_NANOWELL_LABEL`; for the others the
    baseline's own window (*baseline_moving*, ``moving_compute.rebase``), the fixed cohort when *cohort* (its
    exclusions then counted under :data:`COHORT_REASON`), then the moving average over *moving* timepoints
    (``moving_compute``; 0 is off; centred on each timepoint with *moving_centred*). Batch Export's
    Nanowells mode writes this beside each figure (tracker I4), so the CSV's numbers are the figure's.
    *responding_above* is the user's cut for the metric; without one the fraction responding is undefined."""
    column = metric_column(metric, channel)
    frame = metrics[metrics["well"].isin(list(wells))]
    reasons = exclusion_reason(frame, column, channels)
    if metric in PER_NANOWELL:
        first = frame["tp_order"] == 0
        frame, reasons = frame[first].assign(timepoint=PER_NANOWELL_LABEL), reasons[first]
    else:
        frame, reasons = _rebased(frame, column, reasons, moving, baseline_moving, moving_centred)
        if cohort:
            frame, reasons, _kept, _sites = fixed_cohort(frame, column, reasons)
        frame, reasons = moving_compute.apply(frame, column, reasons, moving, moving_centred)
    return well_summary(frame, column, channels, reasons=reasons, responding_above=responding_above)


def _rebased(frame: pd.DataFrame, column: str, reasons: pd.Series, moving: int, baseline_moving: int,
             centred: bool = False):
    """The baseline's own window applied (``moving_compute.rebase``) — only while the endpoint's moving average is
    on, since the baseline's window refines it. *baseline_moving* is already what
    ``moving_compute.baseline_window_for`` allows for the figure's baseline."""
    if not moving_compute.is_on(moving):
        return frame, reasons
    return moving_compute.rebase(frame, column, reasons, baseline_moving, centred)


def distribution_model(metrics: pd.DataFrame, metric: str, *, channels=(), channel: str | None = None,
                       axis: str = TIME, groups: dict, timepoint: str = "", control: str = "",
                       time_source: str | None = None, baseline: str = "earliest",
                       cohort: bool = False, responding_above: float | None = None,
                       moving: int = 0, baseline_moving: int = 0, moving_centred: bool = False,
                       backgrounds: dict | None = None,
                       decoration: Decoration | None = None, sizes=None, volume: bool | str = False) -> DistributionModel:
    """The Distribution view for *groups* (``name -> wells``, as ``controller.replicate_groups`` gives).

    A group of one well is that well; a group of several is a replicate set. Only the wells named in
    *groups* are drawn. *responding_above* is the cut the user set for this metric (tracker I9): the footer
    states each group's fraction responding at it, or says that no cut is set. *moving* is the moving average's
    window in timepoints (``moving_compute``; 0 is off), applied after the fixed cohort; a per-nanowell metric has
    no values over time and ignores it; *moving_centred* centres each window on its timepoint
    (``moving_compute``'s *Trailing or centred*). *baseline_moving* gives a fold change's baseline a window of its own
    (``moving_compute.rebase``, as ``moving_compute.baseline_window_for`` allows it), applied first, so the cohort
    is decided on the fold changes from that baseline and the endpoint's average is taken over them.
    *backgrounds* (``well -> background_compute`` mode, ``NanowellData.fluor_backgrounds``) decides what the label says
    the fluorescence was measured above. *sizes* (Cell Gating's ``SizeClassRule``) names the size classes. *volume* (the
    dataset is a whole-volume run's) has the label say which plane or volume the measure comes from.

    *decoration* is the page's *Colour by* / *Split by* / *Then by* (``decorate_compute.decoration_for``). Splitting
    re-orders *groups* so each band is contiguous; along wells each band becomes a labelled span
    (``Panel.bands``), along time each group's panel title is prefixed with its band. Colouring is carried on the
    model for the renderer and named in the footer, since it replaces the occupancy colours. No value changes.
    """
    decoration = decoration or Decoration()
    groups = order_groups(groups, decoration)
    column = metric_column(metric, channel)
    wells = [w for members in groups.values() for w in members]
    label = metric_label(metric, channel, [(backgrounds or {}).get(w, background_compute.FLOOR) for w in wells],
                         sizes, volume)
    frame = metrics[metrics["well"].isin(wells)]
    reasons = exclusion_reason(frame, column, channels)
    if metric in PER_NANOWELL:
        # One row per nanowell: each well's own first timepoint (``tp_order`` is per well), summarised under one
        # label so wells imaged from different first timepoints are still one comparison.
        axis = WELLS
        first = frame["tp_order"] == 0
        frame, reasons = frame[first].assign(timepoint=PER_NANOWELL_LABEL), reasons[first]
    model = DistributionModel(metric, column, label, axis, metric in INTEGER_METRICS, [], control=control,
                              baseline=baseline, responding_above=responding_above, decoration=decoration)
    before_baseline_window = frame
    if metric not in PER_NANOWELL:
        frame, reasons = _rebased(frame, column, reasons, moving, baseline_moving, moving_centred)
    if cohort and metric not in PER_NANOWELL:
        frame, reasons, kept, sites = fixed_cohort(frame, column, reasons)
        model.alerts.append(f"Fixed cohort: only the {kept:,} of {sites:,} nanowells with a value at every timepoint "
                           "of their well are used; the rest are counted as outside the fixed cohort.")
    averaged_over = None
    if moving_compute.is_on(moving) and metric not in PER_NANOWELL:
        averaged_over = frame
        frame, reasons = moving_compute.apply(frame, column, reasons, moving, moving_centred)
        model.alerts.append(moving_compute.describe(moving, column, baseline_moving, moving_centred)
                           + " The rest are counted among the exclusions.")
    if axis == TIME:
        _time_panels(model, frame, column, reasons, groups, channels)
    else:
        _wells_panel(model, frame, column, reasons, groups, timepoint, control, channels)
    if averaged_over is not None and not any(len(s.values) for s in model.swarms()):
        drawn_at = model.timepoint if axis == WELLS else ""
        # The baseline's window first: when it emptied everything, the moving average had nothing to average.
        model.empty = (moving_compute.baseline_nothing_left_text(before_baseline_window, column, baseline_moving,
                                                                 timepoint=drawn_at, centred=moving_centred)
                       or moving_compute.nothing_left_text(averaged_over, column, moving, timepoint=drawn_at,
                                                           baseline_window=baseline_moving, centred=moving_centred))
        if model.empty:
            model.alerts.append(model.empty)
    _notes(model, metric, time_source)
    return model


def _order(frame: pd.DataFrame) -> list[str]:
    tps = frame.drop_duplicates("timepoint").sort_values(["time_h", "tp_order", "timepoint"], na_position="last")
    return list(tps["timepoint"])


def _hours(frame: pd.DataFrame, tp: str) -> float:
    hours = frame.loc[frame["timepoint"] == tp, "time_h"]
    return float(hours.iloc[0]) if len(hours) and pd.notna(hours.iloc[0]) else math.nan


def _time_axis(model, frame) -> dict:
    """``timepoint -> tick label`` for the time panels, and the axis label on *model*. Hours alone when every
    timepoint has a recorded time — the timepoint names beside them ran five labels into one another in a panel a
    few centimetres wide — with the names said once in the footer when they are not the hours themselves; the
    names when any time is unknown, since hours for some and names for others would be two scales on one axis."""
    tps = _order(frame)
    hours = {tp: _hours(frame, tp) for tp in tps}
    if tps and all(math.isfinite(h) for h in hours.values()):
        model.x_label = "Time (h)"
        named = [tp for tp in tps if not names_its_hours(tp, hours[tp])]
        if named:
            model.time_note = "Timepoints: " + " · ".join(f"{hours_label(hours[tp])} {tp}" for tp in tps) + "."
        return {tp: f"{hours[tp]:g}" for tp in tps}
    model.x_label = "Timepoint"
    return {tp: str(tp) for tp in tps}


def _time_panels(model, frame, column, reasons, groups, channels) -> None:
    summary = (well_summary(frame, column, channels, reasons=reasons, responding_above=model.responding_above)
               if len(frame) else None)
    labels = _time_axis(model, frame)
    # One split of the frame into its (timepoint, well) cells, rather than a mask over every row for each pair: the
    # masks made a sixteen-well, ten-timepoint plate cost seconds per redraw.
    cells = dict(iter(frame.groupby(["timepoint", "well"], sort=False))) if len(frame) else {}
    for name, members in groups.items():
        rows = frame[frame["well"].isin(members)]
        tps = _order(rows)
        k = len(members)
        width = 1.0 / k
        panel = Panel(title=model.decoration.title_prefix(name) + (name if k == 1 else f"{name} ({k} wells)"),
                      swarms=[],
                      ticks=[(float(i), labels.get(tp, str(tp))) for i, tp in enumerate(tps)])
        for i, tp in enumerate(tps):
            for j, well in enumerate(members):
                part = cells.get((tp, well))
                if part is None or not len(part):
                    continue
                x = i + (j - (k - 1) / 2) * width
                panel.swarms.append(_swarm(part, column, reasons[part.index], label=tp, well=well, x=x,
                                           group=name))
        if summary is not None:
            for j, well in enumerate(members):
                mine = summary[summary["well"] == well].set_index("timepoint")
                panel.medians[well] = [(i + (j - (k - 1) / 2) * width, float(mine.loc[tp, "median"]))
                                       for i, tp in enumerate(tps) if tp in mine.index]
            if tps:
                # Over time, each group's fraction is stated at its latest timepoint: one number per group.
                last = summary[summary["well"].isin(members) & (summary["timepoint"] == tps[-1])]
                fractions = last["fraction_responding"].dropna()
                model.responding.append((name, float(fractions.mean()) if len(fractions) else math.nan, tps[-1]))
        model.panels.append(panel)


def drawn_timepoint(frame: pd.DataFrame, timepoint: str) -> str:
    """The timepoint a comparison across wells is made at: the page's *timepoint* when the wells of *frame* have it,
    else the latest they have (U13) — the page's one Timepoint serves every view, so it can name one chosen on a well
    that is not drawn here. ``""`` for a frame with no rows. Every Statistics test resolves it through this, the
    Rare responders test included (``_rare_controller.drawn_timepoint``)."""
    tps = _order(frame)
    return timepoint if timepoint in tps else (tps[-1] if tps else "")


def _wells_panel(model, frame, column, reasons, groups, timepoint, control, channels) -> None:
    if model.metric not in PER_NANOWELL:
        timepoint = drawn_timepoint(frame, timepoint)
        frame = frame[frame["timepoint"] == timepoint]
        reasons = reasons[frame.index]
    model.timepoint = timepoint if model.metric not in PER_NANOWELL else ""
    at = _hours(frame, timepoint) if model.timepoint else math.nan
    model.timepoint_h = at
    panel = Panel(title=f"At {timepoint_phrase(timepoint, at)}" if model.timepoint else "One value per nanowell",
                  swarms=[], ticks=[])
    summary = (well_summary(frame, column, channels, reasons=reasons, responding_above=model.responding_above)
               if len(frame) else pd.DataFrame(columns=["well", "timepoint", "median", "n_used", "excluded", "time_h",
                                                        "tp_order", "fraction_responding", "statistic"]))
    stats = group_summary(summary, groups, metric=column if column in LOG_METRICS else "",
                          control=control if control in groups else None)
    for i, (name, members) in enumerate(groups.items()):
        k = len(members)
        width = 0.8 / max(k, 1)
        panel.ticks.append((float(i), name))
        for j, well in enumerate(members):
            sel = frame["well"] == well
            if not sel.any():
                continue
            x = i + (j - (k - 1) / 2) * width
            panel.swarms.append(_swarm(frame[sel], column, reasons[frame.index[sel]], label=well, well=well, x=x,
                                       group=name))
        row = stats[stats["group"] == name]
        if len(row):
            r = row.iloc[0]
            panel.stats.append(GroupStat(name, float(i), float(r["centre"]), float(r["ci_low"]), float(r["ci_high"]),
                                         int(r["n_wells"]), int(r["n_wells"]) - 1 if r["n_wells"] >= 2 else None,
                                         float(r["vs_control"]), list(r["wells_without_value"])))
            model.responding.append((name, float(r["fraction_responding"]), model.timepoint or PER_NANOWELL_LABEL))
    names = list(groups)
    # The groups sit at x = 0, 1, 2… in order, so a run of indices is a run of x.
    panel.bands = [(float(a), float(b), lbl) for a, b, lbl in band_spans(names, model.decoration.bands)]
    panel.sub_bands = [(float(a), float(b), lbl) for a, b, lbl in sub_band_spans(
        names, model.decoration.bands, model.decoration.sub_bands)]
    model.panels.append(panel)


def _notes(model: DistributionModel, metric: str, time_source: str | None) -> None:
    stat = well_statistic(model.column)                 # how a well's nanowells become its one value
    if model.integer:
        model.notes.append("Whole-number values are packed within ±0.4 of their value.")
    # Along x: Wells draws no line and no comparison with the control, so neither is footnoted there.
    if model.axis != WELLS:
        if any(n.startswith("Fixed cohort") for n in model.alerts):
            model.notes.append(f"The line joins each well's {stat} over its fixed cohort, the same nanowells at "
                               "every timepoint.")
        else:
            model.notes.append(f"The line joins each well's {stat} over the nanowells with a value at that timepoint.")
    # A cut set is a result, written whatever the page's Notes switch; "not computed" is only how to get one.
    (model.notes if model.responding_above is None else model.alerts).append(responding_note(model))
    if model.decoration.colours:
        model.notes.append(f"Dots colored by {model.decoration.colour_name or 'a sample variable'} (Decorate); "
                           "the occupancy colors return when Color by is off.")
    # The timepoint names are the key to an axis of hours, and where the times came from is what that axis means.
    if model.time_note:
        model.alerts.append(model.time_note)
    if time_source == "label":
        model.alerts.append("Times are read from the timepoint labels, not the acquisition record.")
    elif time_source is None:
        model.alerts.append("Times are unknown; timepoints are in label order.")


def format_cut(value: float) -> str:
    """A cut as text that reads back as exactly the same number.

    ``:g`` keeps six significant figures, so ``12345.67`` showed as ``12345.7`` — and the field, re-read on its
    next focus change, then stored the rounded number in place of the typed one. Fifteen significant figures
    hold any decimal a person types; ``repr`` is the fallback for a value that still would not round-trip.
    """
    text = f"{value:.15g}"
    return text if float(text) == value else repr(value)


def responding_note(model: DistributionModel) -> str:
    """The footer's fraction-responding sentence: each group's fraction at the user's cut, or that none is set."""
    if model.responding_above is None:
        return (f"Fraction responding is not computed: no threshold is set for {model.label} "
                "(Responding above).")
    parts = [f"{name} {fraction:.0%}" if math.isfinite(fraction) else f"{name} —"
             for name, fraction, _tp in model.responding]
    at = {tp for _n, _f, tp in model.responding}
    where = f" at {next(iter(at))}" if len(at) == 1 else " at each group's latest timepoint"
    return (f"Responding: above {format_cut(model.responding_above)}. Fraction responding (mean over wells){where}: "
            + (", ".join(parts) if parts else "no group has a value") + ".")
