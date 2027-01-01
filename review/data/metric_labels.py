"""Centralized labels for the global intensity-property dropdown.

The CSV produced by ``process_microscopy`` carries five intensity columns
per fluorescence channel (``_total_intensity``, ``_mean_intensity``,
``_max_intensity``, ``_min_intensity``, ``_std_intensity``) plus an optional
``_smfish_count`` for smFISH channels. The global "Property" combo in the
Plotting's control band lets the user pick which of these drives every plot, stat,
and CSV export — by swapping the ``_active_metric`` suffix that
``_active_val_col`` is built from.

These label / key / suffix tables are *derived* from the single declarative
metric catalogue in :mod:`review.domain.metric_registry` — add a metric
there and it flows through here (and into every Property combo) automatically.
This module remains the import site the axis / stats / scatter label helpers
reach for, and owns the column-splitting + title-wording helpers below.
"""

from __future__ import annotations


from pipeline.shape_features import is_shape_column
from review.domain.gating_state import bank_counts_voxels, COUNT_CUTOFF_BANKS
from review.domain.metric_registry import (
    METRICS,
    intensity_keys,
    metric_labels_in_order,
    metric_column_exists_here,
)
from review.domain.ratio_models import is_ratio_key, ratio_name_from_key
from util.timepoint import label as timepoint_label

METRIC_LABEL_TO_KEY = {m.label: m.key for m in METRICS}

METRIC_KEY_TO_LABEL = {m.key: m.label for m in METRICS}

METRIC_ORDER = metric_labels_in_order()

INTENSITY_METRIC_KEYS = intensity_keys()

INTENSITY_SUFFIXES = tuple(f"_{k}" for k in INTENSITY_METRIC_KEYS)

SMFISH_SUFFIX = "_smfish_count"

#: The column a whole-volume run's smFISH counting writes beside ``_smfish_count``: connected spots, each counted once.
SMFISH_SPOTS3D_SUFFIX = "_smfish_spots3d"

#: What each smFISH count is, in a whole-volume dataset, for a Details line and the saved-plot note. Neither is
#: presented as comparable with a 2-D run's pixel count.
SMFISH_COUNT_VOLUME_NOTE = ("Counted in 3-D cells: voxels above the threshold, "
                            "not comparable with a 2-D run's pixel count.")
SMFISH_SPOTS3D_NOTE = "Connected spots in each 3-D cell, each counted once."
_VOLUME_METRIC_NOTES = {"smfish_count": SMFISH_COUNT_VOLUME_NOTE, "smfish_spots3d": SMFISH_SPOTS3D_NOTE}


#: The prefix of the aggregate scatter's stat string (``"smFISH Count MCHERRY"``) for each metric that has a column of its own.
#: Free of parentheses on purpose: the scatter's parser splits a trailing ``" (…)"`` off a stat string as the intensity property,
#: so a prefix written ``smFISH Spots (3-D)`` would be read as the property ``3-D)`` and name a column that does not exist.
COLUMN_METRIC_STAT_PREFIX = {"smfish_count": "smFISH Count", "smfish_spots3d": "smFISH Spots 3D"}


def listable_metric_labels(*, volume: bool) -> list[str]:
    """The Property labels a list offers (:data:`METRIC_ORDER`): in a dataset that is not a whole-volume run the metrics a
    volume run alone writes (:data:`review.domain.metric_registry.VOLUME_ONLY_METRICS`) are left out, not greyed, since no
    channel of such a dataset could ever carry their column."""
    return [label for label in METRIC_ORDER if metric_column_exists_here(METRIC_LABEL_TO_KEY.get(label, ""), volume)]


def metric_display_label(metric_key: str, *, volume: bool = False) -> str:
    """The words a Property list shows for *metric_key*; ``""`` for a key that is not a metric. In a whole-volume dataset
    ``smFISH Count`` reads ``smFISH Count (voxels)``, since its cells are 3-D and it counts voxels there. The metric's own
    label (:data:`METRIC_KEY_TO_LABEL`, what saved selections and :data:`METRIC_LABEL_TO_KEY` hold) is never changed."""
    label = METRIC_KEY_TO_LABEL.get(metric_key, "")
    bank = next((b for b in COUNT_CUTOFF_BANKS if b.metric_key == metric_key), None)
    return f"{label} (voxels)" if bank is not None and bank_counts_voxels(bank, volume) else label


def volume_metric_note(metric_key: str, *, volume: bool) -> str:
    """The sentence that says what *metric_key* counts in a whole-volume dataset, ``""`` for any other metric or dataset."""
    return _VOLUME_METRIC_NOTES.get(metric_key, "") if volume else ""

# Display label used in Property combos when a ratio channel is the
# active selection. Ratios have a single computed value per cell
# (``ratio:<name>``), so none of the intensity flavours apply — the
# combo collapses to this single entry.
CALCULATED_VAL_LABEL = "Calculated Val"

#: The Property entry that is not a column at all: the share of cells whose
#: mean intensity clears the ON cutoff. Offered by the aggregate Scatter axis,
#: by Response Curves, and by the batch exports of both — and stated once,
#: here, because the three read the *same* user choice and a literal spelled
#: separately in each is how one of them comes to mean something else. Its key
#: is :data:`FRACTION_METRIC_KEY`, which the column resolvers map back to the
#: channel's mean-intensity column.
FRACTION_LABEL = "Fraction above threshold"

#: The key :data:`FRACTION_LABEL` resolves to. Deliberately not in
#: ``METRIC_LABEL_TO_KEY``: it is not one of the intensity flavours, and a
#: metric combo that offered it everywhere would hand Bar, Line, Distribution
#: and Heat Map a metric their collectors resolve to ``f"{channel}_{metric}"``
#: and cannot read.
FRACTION_METRIC_KEY = "fraction_above_threshold"

#: The second Property entry that is not a column: how many cells clear the ON
#: cutoff — the number the Bar and Line tabs' Events panels draw. Offered
#: wherever :data:`FRACTION_LABEL` is, and resolved the same way (to the
#: channel's mean-intensity column, which the ON cutoff is defined on). Its
#: value for a group is the mean of the per-replicate counts, with the spread
#: across those replicates — ``ReplicateStat.n_above`` reduced like every other
#: field — never the cross-well total, so a set of two wells counting 27 and 33
#: plots 30 here exactly as it does on the Bar tab.
EVENTS_LABEL = "Events above threshold"

#: The key :data:`EVENTS_LABEL` resolves to — kept out of
#: ``METRIC_LABEL_TO_KEY`` for the reason given under
#: :data:`FRACTION_METRIC_KEY`.
EVENTS_METRIC_KEY = "events_above_threshold"

#: Every synthetic (non-column) Property label paired with its key, in the order
#: a Property combo lists them after the intensity flavours.
SYNTHETIC_METRIC_LABEL_TO_KEY = {
    FRACTION_LABEL: FRACTION_METRIC_KEY,
    EVENTS_LABEL: EVENTS_METRIC_KEY,
}

#: The synthetic keys, for the column resolvers that map each back to the
#: channel's mean-intensity column.
SYNTHETIC_METRIC_KEYS = tuple(SYNTHETIC_METRIC_LABEL_TO_KEY.values())


def split_metric_col(col: str) -> tuple[str, str, str] | None:
    """Split ``<channel>_<metric_suffix>`` into ``(channel, metric_key, label)``.

    Returns ``None`` when *col* does not end in one of the known intensity
    or smFISH suffixes (e.g. when it's a ratio key or an unrelated column).
    The smFISH branch uses the legacy ``"(spots)"`` formatting so existing
    stats output stays stable.
    """
    if col.endswith(SMFISH_SUFFIX):
        ch = col[: -len(SMFISH_SUFFIX)]
        return ch, "smfish_count", f"{ch.upper()} (spots)"
    if col.endswith(SMFISH_SPOTS3D_SUFFIX):
        ch = col[: -len(SMFISH_SPOTS3D_SUFFIX)]
        return ch, "smfish_spots3d", f"{ch.upper()} (3-D spots)"
    for suf, key in zip(INTENSITY_SUFFIXES, INTENSITY_METRIC_KEYS, strict=True):
        if col.endswith(suf):
            ch = col[: -len(suf)]
            return ch, key, f"{ch.upper()} {METRIC_KEY_TO_LABEL[key]}"
    return None


# ── Title qualifiers ────────────────────────────────────────────────────────
#
# Plot titles say things like "(above threshold)" / "Fraction above threshold"
# because the bar / line / heat-map data path filters cells by an ON cutoff —
# ThreshFracOn for the intensity metrics, ThreshCountOn for the spot counts. A
# cell is "on" when its value exceeds whichever applies, so the generic "above
# threshold" wording is accurate wherever a cutoff applies. Where none does (a
# shape, a spot count at its starting cutoff, a channel whose cutoff nobody set)
# the mean is of every included cell and the qualifier is left out:
# ``core.threshold_note.cut_applies`` answers that for a column. The other helpers
# keep the ``metric_key`` param in case a future metric needs distinct phrasing.


def threshold_qualifier(applies: bool) -> str:
    """Suffix for the mean-axis title: ``" (above threshold)"`` when a cutoff *applies* to the column drawn, else ``""``."""
    return " (above threshold)" if applies else ""


def fraction_title(metric_key: str) -> str:
    """Title for the fraction-of-cells axis."""
    return "Fraction of cells above threshold"


def events_per_fov_title(metric_key: str, band_lbl: str) -> str:
    """Title for the per-FOV events axis."""
    return f"Mean events above threshold per FOV ± {band_lbl}"


def events_total_title(metric_key: str) -> str:
    """Title for the per-timepoint total events axis."""
    return "Events above threshold (N)"


def spread_label(use_sem) -> str:
    """What the ``±`` in a plot title is measuring: ``"SEM"`` or ``"SD"``.

    Two words, and it was written out at eight call sites — every plot title
    that carries an error band, plus the collectors that hand the label on and
    the two export panels that redraw the same figures for a whole plate. Eight
    copies of a two-branch expression is eight places for the vocabulary to
    drift, and a figure whose title says SD over a band drawn as SEM is the
    silent substitution §7 of ``CLAUDE.md`` is about. One answer, here, beside
    the rest of the title wording.
    """
    return "SEM" if use_sem else "SD"


def timepoint_title(timepoints, tp_str: str) -> str:
    """The ``t = …`` clause a plot title ends with, or ``""`` for no timepoint.

    Each timepoint is written as the interface writes one (``util.timepoint``): ``24 h``, and ``24 h, 48 h`` for
    several. *tp_str* is the already-formatted number (or comma-joined numbers) the caller drew with, so the title
    cannot round differently from the axis.
    """
    if not list(timepoints or ()):
        return ""
    return ", ".join(timepoint_label(part.strip()) for part in str(tp_str).split(","))


def value_column_label(col: str) -> str:
    """Human-readable name for any scatter/plot value column.

    Handles all three kinds a value column can be: a ``<channel>_<metric>``
    intensity or count column (``"gfp_mean_intensity"`` → ``"GFP Mean
    Intensity"``), a ratio key (``"ratio:GFP/MCHERRY"`` → ``"GFP/MCHERRY"``),
    and a shape/morphology column (``"shape_area"`` → its catalogue label).
    Anything unrecognised comes back unchanged, so a caller can always show the
    result rather than deciding whether it got one.
    """
    text = str(col or "").strip()
    if not text:
        return ""
    if is_ratio_key(text):
        return ratio_name_from_key(text)
    if is_shape_column(text):
        # heavy: would load numpy, pandas
        from review.domain.size_classes import shape_column_label
        return shape_column_label(text)
    parts = split_metric_col(text)
    return parts[2] if parts else text


def gate_axes_label(x_col: str | None, y_col: str | None) -> str:
    """``"x: <label>  ·  y: <label>"`` for a scatter gate's stored axes.

    A gate is a rectangle in one specific (x, y) metric pair, recorded on the
    gate as ``x_col`` / ``y_col`` when it was drawn — so it keeps filtering on
    those columns after the axis combos move on. The gate list shows this so
    the user can tell which pair each gate belongs to. Returns ``""`` when
    neither axis was recorded (a gate from an older session), so the caller can
    simply omit the line.
    """
    x_label = value_column_label(x_col or "")
    y_label = value_column_label(y_col or "")
    if not x_label and not y_label:
        return ""
    return f"x: {x_label or '—'}  ·  y: {y_label or '—'}"


def column_label(col: str) -> str:
    """A readable name for a per-cell column a plot or gate reads: a metric
    ("GFP Mean Intensity"), a shape feature, a nanowell column, or the column
    itself when it is none of those. The Scatter labels its axes with it and the
    Saved Cells page names each gate's axes with it, so the two agree."""
    # heavy: would load numpy, pandas
    from review.data.observations import is_nanowell_cell_column, nanowell_cell_label
    col = str(col or "")
    if is_nanowell_cell_column(col):
        return nanowell_cell_label(col)
    if is_shape_column(col):
        # heavy: would load numpy, pandas
        from review.domain.size_classes import shape_column_label
        return shape_column_label(col)
    parts = split_metric_col(col)
    if parts is None:
        return col
    _ch, metric_key, label = parts
    if metric_key == "smfish_count":
        return f"{label.split(' ')[0]} smFISH Count"
    if metric_key == "smfish_spots3d":
        return f"{label.split(' ')[0]} smFISH Spots (3-D)"
    return label
