"""What a Batch Export panel's Output form holds, as typed state (Qt-free).

Every mode's panel has one :class:`OutputState`: where the run's files go and in what format, the style preset its
figures take, and which destinations it writes to. The form's controls (``controls.py``) are bound to it, and the
runner reads it — never a widget — so a run is what the state says, whatever the controls are drawn as.

``to_files`` is the **Image files** destination, which defaults on; the deck and the gallery are offered only where the
build has Saved Plots, and are off until ticked. ``running`` is set for the length of a run: it locks the destination
boxes and the per-cell box, so what they show is what the run is using (``base_panel._destinations`` snapshots the same
answer, which is what keeps a mid-run click harmless).
"""

from __future__ import annotations

from dataclasses import dataclass, field

#: The image formats a run can write, in the order the Format list offers them.
FORMATS = ("png", "svg", "eps", "pdf")
#: What each format is, in the words beside the Format list.
FORMAT_HINTS = {"png": "300 DPI raster", "svg": "vector — text editable",
                "eps": "vector — text editable", "pdf": "vector"}


@dataclass
class OutputState:
    out_dir: str = ""
    fmt: str = "png"
    profile: str = "Custom"
    to_files: bool = True
    to_deck: bool = False
    to_gallery: bool = False
    cell_rows: bool = False
    running: bool = False


@dataclass
class ChannelPick:
    """One Channel / Property pair of a Plot form: what a figure's value axis is read from.

    ``channel`` is the entry the Channel list shows (a bare fluor token, or a ratio's display label) and ``metric`` the
    label the Property list shows (``Mean Intensity``, ``Calculated Val`` for a ratio, and ``Fraction above threshold``
    on a row that *include_fraction* offers). Both are what the run resolves its column from
    (``base_panel._export_val_col_for``); neither is read off a widget. ``include_fraction`` is a fact about the row —
    whether its Property list offers the entries that are not intensity columns — and travels with the pair so the list
    is the same whichever path rebuilds it.
    """

    channel: str = ""
    metric: str = ""
    include_fraction: bool = False


@dataclass
class AxisFields:
    """One row of the Axes block as typed: the bounds as the user wrote them, and the scale entry.

    ``low`` / ``high`` are text because blank is a value (*leave this bound to the figure*) and a half-typed number is
    not a number yet; the run parses them once (``base_panel._parse_limit``). ``scale`` indexes the three entries every
    mode offers (``base_panel._SCALE_CHOICES``: Auto, Linear, Log). ``included`` is a panel's tick — whether the figure
    draws that panel at all — and is unused on the x row."""

    included: bool = True
    low: str = ""
    high: str = ""
    scale: int = 0


@dataclass
class AxesState:
    """The Axes block: the shared x row and one row per panel the mode declares, keyed by the panel's key."""

    x: AxisFields = field(default_factory=AxisFields)
    panels: dict = field(default_factory=dict)


@dataclass
class TimepointsState:
    """The Timepoints list of a Plot form: what the plate offers, and which of it this run exports.

    ``options`` are the entries as the mode spells them (``24.0`` on a scatter, ``24`` on a bar); ``chosen`` is the
    subset ticked. A run reads the ticked options in the options' own order (``base_panel._selected_tps``), never the list widget."""

    options: list = field(default_factory=list)
    chosen: frozenset = frozenset()


@dataclass
class BarOptions:
    """The Bar mode's own rows: its layout options and how the mean panel is drawn.

    The defaults are the legacy batch behaviour — one figure per (group, timepoint), replicate sets pooled, bars.
    ``display`` is one of ``bar`` / ``beeswarm`` / ``violin`` / ``histogram``; ``violin_smooth`` is the bandwidth in
    hundredths (100 reads 1.00) and ``hist_bins`` the histogram's bin count. A run reads them once, at its start."""

    multi_tp: bool = False
    cluster: str = "well"
    pool_reps: bool = True
    display: str = "bar"
    violin_smooth: int = 100
    hist_bins: int = 30


@dataclass
class ScatterOptions:
    """The Scatter modes' own rows: the split toggle and the display options of the cells and aggregate figures.

    Defaults match the on-tab scatter (log axes on and gates shown on the cells figure, overlay layout) and, for the
    aggregate figure, linear axes. ``layout`` is ``overlay`` or ``separate``; the cells figure also goes separate
    whenever ``color_tp`` is on."""

    split_tp: bool = True
    density: bool = False
    xlog: bool = True
    ylog: bool = True
    color_tp: bool = False
    gates: bool = True
    layout: str = "overlay"
    agg_xlog: bool = False
    agg_ylog: bool = False


@dataclass
class ResponseOptions:
    """The Response mode's own rows: the x variable, the series split and the fit.

    ``x_var`` and ``series`` are variable **ids** (a name is renamed and an index moves the moment another variable is
    defined); ``series`` is ``""`` for no series. ``fit_model`` is the tab's model key (``""`` until the offer is read,
    when it becomes the first, "no fit") and ``top`` / ``bottom`` are the pinned plateaus as typed, blank meaning free
    (parsed once, at the start of a run)."""

    x_var: str = ""
    series: str = ""
    fit_model: str = ""
    top: str = ""
    bottom: str = ""


#: The Nanowells views a batch run can draw, as the page names them (see ``nanowell_panel`` for why the page's
#: Extremes and Identity views are not offered), the Distribution's x axis, and what a fold change is measured from.
VIEWS = (("distribution", "Distribution"), ("array", "Array map"), ("trajectories", "Trajectories"),
         ("position", "Position"))
AXES = (("time", "Time"), ("wells", "Wells"))
BASELINES = (("earliest", "Earliest timepoint"), ("first_measurable", "First measurable"))
#: The timepoint Position, *Along x: Wells* and the Array map are drawn at, when no one timepoint is chosen.
LATEST, EARLIEST = "__latest__", "__earliest__"


@dataclass
class NanowellOptions:
    """The Nanowells mode's rows: view, axis, baseline, timepoint, cohort, moving averages, subset, metrics and cuts.

    The defaults are the page's: the Distribution view along time, from each well's earliest timepoint, at the latest
    one, no moving average (1 is off), the page's subset, and the cell count metric. ``metrics`` is the set of ticked
    metric keys and ``thresholds`` each metric's "responding above" cut **as typed** (blank until seeded from the
    page's; a typed one survives its metric being unticked). A run reads them once, at its start."""

    view: str = "distribution"
    axis: str = "time"
    baseline: str = "earliest"
    timepoint: str = LATEST
    cohort: bool = False
    moving: int = 1
    centred: bool = False
    baseline_moving: int = 1
    subset: bool = True
    metrics: frozenset = frozenset({"n"})
    thresholds: dict = field(default_factory=dict)
