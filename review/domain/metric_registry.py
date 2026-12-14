"""Single declarative catalogue of the per-cell measurement *metrics*.

Adding (or renaming) a metric used to be a 6–8-file change: its key, its combo
label, its display order, whether it's an intensity flavour, and whether it
bypasses the per-channel fluorescence gate were each spelled out separately in
``data/metric_labels.py``, ``core/channel_state_controller.populate_metric_combo``,
and inline ``col.endswith("_smfish_count")`` checks scattered through the plot
controllers. This module collapses all of that into one table: declare a
:class:`MetricDef` here and the combos, label maps, suffix lists, and
gate-exemption rule all follow.

This is foundational, Qt-free business data — it lives in ``domain`` so every
layer (``data/metric_labels`` derives its public tables from here; the plot
controllers read the gate-exemption helper) can import it *downward*.

The CSV produced by ``process_microscopy`` carries the five intensity columns
per fluorescence channel (``_total_intensity`` / ``_mean_intensity`` /
``_max_intensity`` / ``_min_intensity`` / ``_std_intensity``) plus an optional
``_smfish_count`` on smFISH channels. Ratios and shape/morphology features are
*not* listed here — they are single computed values per cell with no
intensity-flavour choice, so their Property combo collapses to a single entry
(handled by ``populate_metric_combo`` via ``is_ratio_key`` / ``is_shape_column``).
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class MetricDef:
    """One selectable per-cell measurement.

    ``key`` is the CSV column suffix (``<channel>_<key>``) and the value stored
    in ``app._app_state.channel.active_metric``. ``label`` is the Property-combo
    display text. ``kind`` is ``"intensity"`` (the fluorescence flavours that
    share the threshold/fraction machinery) or ``"count"`` (integer tallies like
    smFISH spots). ``gating_exempt`` marks metrics that must bypass the
    per-channel fluorescence gate — an intensity floor like 50–1500 would wrongly
    exclude every cell of a non-intensity metric.
    """

    key: str
    label: str
    kind: str           # "intensity" | "count"
    gating_exempt: bool


# The order here is the order the Property combos present. Append new metrics to
# extend the dropdown everywhere at once.
METRICS: tuple[MetricDef, ...] = (
    MetricDef("mean_intensity",  "Mean Intensity",  "intensity", False),
    MetricDef("total_intensity", "Total Intensity", "intensity", False),
    MetricDef("max_intensity",   "Max Intensity",   "intensity", False),
    MetricDef("min_intensity",   "Min Intensity",   "intensity", False),
    MetricDef("std_intensity",   "Std Intensity",   "intensity", False),
    MetricDef("smfish_count",    "smFISH Count",    "count",     True),
    MetricDef("smfish_spots3d",  "smFISH Spots (3-D)", "count",  True),
)

METRIC_BY_KEY: dict[str, MetricDef] = {m.key: m for m in METRICS}
METRIC_BY_LABEL: dict[str, MetricDef] = {m.label: m for m in METRICS}


def metric_labels_in_order() -> list[str]:
    """Combo labels in declaration order (drives ``METRIC_ORDER``)."""
    return [m.label for m in METRICS]


def intensity_keys() -> tuple[str, ...]:
    """Keys of the intensity-flavour metrics (drives ``INTENSITY_METRIC_KEYS``)."""
    return tuple(m.key for m in METRICS if m.kind == "intensity")


def metric_key_gating_exempt(metric_key: str) -> bool:
    """True when the *active metric key* (e.g. ``"smfish_count"``) bypasses the
    fluorescence gate. Centralises the ``active_metric == "smfish_count"`` check
    duplicated across the line / bar / heatmap / distribution controllers — they
    OR this with the app's ``is_shape_active()`` (shape state isn't a metric key).
    """
    m = METRIC_BY_KEY.get(metric_key)
    return bool(m and m.gating_exempt)


def column_gating_exempt(col: str) -> bool:
    """True when a value column must bypass the per-channel fluorescence gate.

    Centralises the rule previously duplicated inline as
    ``col.endswith("_smfish_count") or is_shape_column(col)``: gate-exempt metric
    columns (counts) plus shape/morphology features are not intensities, so the
    fluorescence intensity-floor gate would gate out every such cell.
    """
    if not isinstance(col, str):
        return False
    from review.domain.observation import is_nanowell_cell_column
    if is_nanowell_cell_column(col):
        return True                     # a cell's own nanowell's metric is not a fluorescence intensity
    for m in METRICS:
        if m.gating_exempt and col.endswith(f"_{m.key}"):
            return True
    # Shape/morphology columns aren't metrics in the combo sense, but share the
    # same "not an intensity → don't fluor-gate" property.
    from pipeline.shape_features import is_shape_column
    return is_shape_column(col)


#: The metric a FluorGating floor is defined on: the Cell Gating tab's floor for
#: a channel is a minimum on that channel's **mean** intensity, and every
#: aggregate applies it to ``<channel>_mean_intensity`` whatever it is plotting.
FLUOR_GATE_METRIC_KEY = "mean_intensity"


def fluor_floor_judges_column(col: str, floor: float) -> bool:
    """Whether a channel's FluorGating *floor* may be compared against *col*'s own values.

    Only when the floor is on (``0.0`` is the off value, not a floor at zero: a
    background-subtracted channel legitimately runs at or below it) and *col*
    is the column the floor is defined on, ``<channel>_mean_intensity``. A
    floor of 50 on a channel's mean says nothing about its total or its
    maximum, which are on other scales; a cell failing the floor is already out
    of the ``Included`` layer the gating pass writes, whichever metric is drawn.
    """
    from review.domain.gating_state import FLUOR_GATE_OFF
    if not isinstance(col, str) or float(floor) == FLUOR_GATE_OFF:
        return False
    return col.endswith(f"_{FLUOR_GATE_METRIC_KEY}") and not column_gating_exempt(col)


# ── The ON cutoff a value column is measured against ────────────────────────
#
# Three kinds, because there are three scales. A ``shape_*`` morphology value has
# no ON/OFF question attached to it at all. A ``<channel>_smfish_count`` is an
# integer spot tally, typically a handful per cell. A ``<channel>_mean_intensity``
# is a fluorescence reading in the hundreds or thousands. Feeding one kind's
# cutoff to another does not merely give a wrong answer: an intensity cutoff sits
# above the entire range a count can occupy, so it empties the ON population and
# the plot draws nothing at all.

CUTOFF_NONE = "none"            # shape / morphology — no ON cutoff, keep every cell
CUTOFF_COUNT = "count"          # integer tallies — the per-channel ThreshCountOn
CUTOFF_INTENSITY = "intensity"  # fluorescence — the per-channel ThreshFracOn


def cutoff_kind_for_metric_key(metric_key: str) -> str:
    """Which ON cutoff the metric named by *metric_key* is measured against.

    Unknown keys answer :data:`CUTOFF_INTENSITY`: every metric in the combo that
    is not a declared count is an intensity flavour, and the shape features that
    would answer :data:`CUTOFF_NONE` are not metric keys at all (they are column
    names, so they reach :func:`cutoff_kind_for_column` instead).
    """
    m = METRIC_BY_KEY.get(metric_key)
    if m is not None and m.kind == "count":
        return CUTOFF_COUNT
    return CUTOFF_INTENSITY


#: The intensity metric the per-channel ThreshFracOn cutoff is defined against.
#: Stated once, here, because it is a fact about the gating model rather than
#: about any one plot: the Cell Gating tab's cutoff is a *mean* intensity, which
#: is why the other intensity flavours have no ON cutoff of their own.
GATING_ANCHOR_METRIC = "mean_intensity"


def metric_has_own_cutoff(metric_key: str) -> bool:
    """True when *metric_key* is measured against a cutoff defined on itself.

    The question the threshold-based aggregations ("mean above threshold",
    "fraction above threshold") actually need answered, and it is not the same
    as :func:`cutoff_kind_for_metric_key`. Every count metric qualifies: its
    cutoff, ThreshCountOn, is a spot tally compared against spot tallies. Of the
    intensity flavours only :data:`GATING_ANCHOR_METRIC` does, because
    ThreshFracOn is a mean intensity — comparing a *total* intensity (area ×
    mean, orders of magnitude larger) against it is the same units error that
    feeding a spot tally a brightness was, relocated.

    Derived from ``kind`` rather than a literal pair of keys, so a second count
    metric is covered the day it is declared in :data:`METRICS`.
    """
    m = METRIC_BY_KEY.get(metric_key)
    if m is None:
        return False
    return m.kind == "count" or m.key == GATING_ANCHOR_METRIC


def cutoff_kind_for_column(col: str) -> str:
    """Which ON cutoff the value column *col* is measured against.

    This is the single predicate; ``channel_state_controller.on_cutoff_for_column``
    is the single resolver that turns its answer into a number, and every
    aggregate plot path reaches its cutoff through that resolver rather than
    deciding for itself. ``tests/test_on_cutoff_sweep.py`` fails when a new path
    asks the question its own way.

    Ratio keys answer :data:`CUTOFF_INTENSITY`. They are computed values with no
    cutoff of their own, and each call site already handles them in front of the
    resolver — the three that exist disagree with one another, so folding them in
    here would silently change what those plots draw.
    """
    if not isinstance(col, str):
        return CUTOFF_INTENSITY
    from review.domain.observation import is_nanowell_cell_column
    if is_nanowell_cell_column(col):
        return CUTOFF_NONE              # a nanowell metric has no ON cutoff
    if count_metric_of_column(col):
        return CUTOFF_COUNT
    from pipeline.shape_features import is_shape_column
    if is_shape_column(col):
        return CUTOFF_NONE
    return CUTOFF_INTENSITY


#: The metrics that exist only where a dataset's CSVs carry their column, each with the ``ChannelState`` attribute that
#: lists the channels that do. Every other metric is offered for every channel. ``smfish_spots3d`` is written only for a
#: whole-volume run (``review.features.smfish.worker``), so a 2-D dataset never offers it.
COLUMN_METRIC_CHANNELS: dict[str, str] = {
    "smfish_count": "smfish_channels",
    "smfish_spots3d": "smfish_spots3d_channels",
}


def count_metric_of_column(col: str) -> str:
    """The count metric whose column *col* is (``smfish_count`` or ``smfish_spots3d``), ``""`` for any other column.

    Each count metric is judged against its own cutoff (the voxel count's ThreshCountOn and the 3-D spot count's
    ThreshSpots3DOn): a cell's voxels and the spots they form are tallies of different things, so neither number is the
    other's threshold. :func:`cutoff_kind_for_column` answers *what kind* of cutoff (:data:`CUTOFF_COUNT` for both); this
    answers *which*."""
    if not isinstance(col, str):
        return ""
    return next((m.key for m in METRICS if m.kind == "count" and col.endswith(f"_{m.key}")), "")


#: The metrics only a whole-volume run writes. A Property list leaves them out of any other dataset (they are not greyed:
#: nothing in a 2-D dataset could make them available).
VOLUME_ONLY_METRICS = frozenset({"smfish_spots3d"})


def metric_column_exists_here(metric_key: str, volume: bool) -> bool:
    """Whether a dataset (a whole-volume one when *volume*) can carry *metric_key*'s column at all: a metric only a
    whole-volume run writes (:data:`VOLUME_ONLY_METRICS`) has none in any other. The one rule the Property lists, the Cell
    Gating table's headers and cells and the rebuild's dead-edit sweep ask."""
    return volume or metric_key not in VOLUME_ONLY_METRICS


def channel_supports_metric(metric_key: str, channel_entry: str, channel_state) -> bool:
    """True when *metric_key* can be drawn for *channel_entry*: always for a metric that is not in
    :data:`COLUMN_METRIC_CHANNELS`, else only when the dataset carries that metric's column for the channel (case-folded as
    :func:`channel_supports_smfish` does). *channel_state* is ``ctx.state.channel``."""
    attribute = COLUMN_METRIC_CHANNELS.get(metric_key)
    if attribute is None:
        return True
    return channel_supports_smfish(channel_entry, getattr(channel_state, attribute, ()))


def channel_supports_smfish(channel_entry: str, smfish_channels) -> bool:
    """True when *channel_entry* names one of the dataset's smFISH channels.

    Every Property combo greys out ``smFISH Count`` for channels that carry no
    ``<channel>_smfish_count`` column, and each combo asks this question about
    whatever string its own channel dropdown holds. Those strings disagree on
    case: the global combo passes the normalised token (``"gfp"``) while the
    scatter, stats, and batch-export combos pass the *displayed* label
    (``"GFP"``), because their dropdowns are built from upper-cased channel
    names. ``smfish_channels`` is always normalised, so a raw ``in`` test left
    smFISH Count permanently disabled on the upper-case side. Case-fold both
    ends here, once, rather than at each call site.
    """
    if not channel_entry:
        return False
    target = str(channel_entry).strip().lower()
    return any(str(c).strip().lower() == target for c in (smfish_channels or ()))
