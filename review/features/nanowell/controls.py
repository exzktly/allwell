"""The Nanowells page's controls as specs: the band's Metric, Channel, Where (Well and Timepoint) and Along x, and
the Data page's Baseline, Cohort and Smoothing rows (``ui.controls``).

What each control is — its kind, its label, its state path, its home, when it is shown and why it is greyed — is
written here once, as data; ``tab_view.build_nanowell_tab`` renders the specs into the band and the Data page's
sections (``ui.controls.build``) and one :class:`ui.controls.binding.Binder` keeps every one on the page's state.
The state is read and written through :class:`NanowellStore`, the only place that knows how a path maps onto
``NanowellState`` and the controller's setters (which save, refresh and redraw).

The section controls — the Plot section's Show, Smoothing and Bins, the Statistics section, Rim focus, Exclude, the QC
view's Show, One per well, Re-run and Resolve, and the Identity view's Compare, Color and Reset zoom — are in
``_section_controls.py``, whose ``SECTION_SPECS`` join :data:`SPECS` below. The page's other controls — Subset, Go to, the
Array and Extremes sections, Pictures, the pop-out, the window strip and the anchor walk — are still built by hand in
their ``*_view`` modules (ARCHITECTURE.md, *The control specs*).
"""

from __future__ import annotations

from typing import Any

from ui.controls import spec as k
from ui.controls.spec import ControlSpec, Option
from ui.text_roles import NOT_SET

from review.features.nanowell import _anchor_queue as aq
from review.features.nanowell import controller as nwc
from review.features.nanowell import moving_compute as mvc
from review.features.nanowell import _section_controls
from review.features.nanowell.distribution_compute import (
    BASELINE_METRICS, METRICS, PER_NANOWELL, available_metrics, format_cut, metric_name, volume_of,
)
from review.features.nanowell.identity_compute import worst_verdict
from review.features.nanowell.moving_compute import MAX_WINDOW
from review.features.nanowell.series_compute import baseline_at, baseline_timepoint
from review.features.nanowell import qc_view
from review.features.nanowell import display_range_view
from util.timepoint import hours_label

#: The views the page draws, in the order the switch lists them.
VIEWS = (("distribution", "Distribution"), ("qc", "QC"), ("array", "Array"), ("trajectories", "Trajectories"),
         ("position", "Position"), ("extremes", "Extremes"), ("identity", "Identity"), ("statistics", "Statistics"))
#: The views that show one well, and so offer the well picker and the timepoint slider.
ONE_WELL_VIEWS = ("array", "identity")
#: The views that show one well at one timepoint chosen from a list: the well picker and the timepoint combo.
RANKED_WELL_VIEWS = ("extremes",)
#: The views that draw no nanowell's value: Identity draws the identity check's distances and the montages, QC the
#: plate's run records. Every control that chooses or narrows the values — Metric, Channel, Baseline, Rim focus,
#: Subset — has no role there and is not shown. (On a view that does draw values, a control the current settings
#: leave unused — the Metric on an Array whose layers draw no value — is greyed instead and says why, so turning a
#: layer on or off never moves the controls beside it.)
NO_VALUE_VIEWS = ("identity", "qc")
#: The views that draw values over time, where a metric with one value per nanowell has nothing to draw.
OVER_TIME_VIEWS = ("trajectories", "extremes")

_AXES = (("time", "Time"), ("wells", "Wells"))
_BASELINES = (("earliest", "Earliest"), ("first_measurable", "First measurable"))
#: The Metric box's ceiling: its longest entry ("Cell fluorescence (mean per cell)") is wider than the band's one row
#: leaves it beside Channel, Subset and Where, so the box elides a long name and the tooltip says it whole. A ceiling,
#: not a width: it yields on a phone.
_METRIC_CB_MAX_W = 210
_RESPONDING_W = 90

METRIC_TIP = ("What each dot is.\n"
              "Cell fluorescence (mean per cell): how bright the cells are — the average of the counted cells' mean intensities, the same "
              "for one cell or ten equally bright ones; blank for a nanowell with no counted cell.\n"
              "Nanowell fluorescence: how much light the whole nanowell gives off — every interior pixel summed, no "
              "segmentation needed; near zero when empty, and it grows with both the number of cells and their "
              "brightness.\n"
              "Both are measured above the same background, which the axis names: the nanowell floor of the well's "
              "own tile, or the empty well's floor at the same timepoint (Analyze ▸ Nanowells ▸ Fluorescence "
              "background). A run from before that choice existed left the background in its cell fluorescence, "
              "which pulls a cell fluorescence fold change toward 1; its axis says \"background included\".\n"
              "Both, and their fold changes, are of the channel chosen beside this (Channel); they are greyed when "
              "the run measured no fluorescence.")
CHANNEL_TIP = ("The fluorescence channel Cell fluorescence and Nanowell fluorescence (and their fold changes) are drawn for, on every "
               "view and in the site detail. A channel the run read but did not measure in the nanowells is listed "
               "greyed, with why.")
WELL_TIP = "The well the Array view shows (one of the wells the page draws)."
TP_TIP = ("The timepoint drawn on Along x: Wells and Position (the latest by default), the one Extremes ranks the "
          "nanowells at (the well's latest by default), and the one the Array view shows (the well's first by "
          "default).")
AXIS_TIP = ("Time: one panel per well (or replicate set), timepoints along x, the well medians joined.\n"
            "Wells: one timepoint, wells and replicate sets along x, with each group's centre and 95% "
            "interval over wells — wells are the replicate unit, nanowells are not.")
BASELINE_TIP = ("The timepoint a fold change and the occupancy class are measured from.\n"
                "Earliest: the well's first timepoint; a nanowell unmeasurable there has no fold change.\n"
                "First measurable: each nanowell's first timepoint at which the measurement exists.\n"
                "A timepoint: that timepoint for every nanowell — a well without it has no fold change.")
COHORT_TIP = ("Use only the nanowells with a value at every timepoint of their well, so each line over time follows "
              "one set of nanowells. Off, each timepoint's median is over whichever nanowells could be measured "
              "then. The others are counted as outside the fixed cohort. See also Subset, which chooses nanowells "
              "by how many cells they held at the baseline, a metric, their position or their imaging field.")
MOVING_TIP = ("Moving average: each nanowell's value at a timepoint becomes the mean of its values at that timepoint "
              "and the ones before it, this many in all (timepoints, not hours). A value is averaged only when the "
              "nanowell has a value at every timepoint of its window, so the first timepoints and any window with "
              "a gap have none; they are counted among the exclusions. For a fold change the window starts after "
              "the baseline, so the baseline's own value of 1 is never averaged in. 1 is off: each timepoint is "
              "drawn as measured.")
MOVING_KIND_TIP = (
    "Moving average: the window trails — a timepoint's value is the mean of it and the ones before it, so no later timepoint — one that may "
    "already show a treatment — reaches it, but every change is drawn about half a window late. Centred average: the mean "
    "of it, as many before it and as many after it, so the line does not lag; only an odd window has a middle, so "
    "the window is 3, 5, 7 or 9, and the last timepoints, without a full window after them, have no value. The "
    "Baseline average always looks back only.")
BASELINE_MOVING_TIP = (
    "Baseline average: a fold change's baseline becomes the mean of the nanowell's measured values over this many "
    "timepoints, of the Moving average's kind — the baseline timepoint and the ones before it, or, centred, the "
    "baseline timepoint and as many after it as before it (an odd window). "
    "1 is off: the baseline is its one measured value and only the endpoint is averaged. Like the endpoint's window it is "
    "used only when every timepoint of it has a value; the others are counted among the exclusions.")
#: Why the baseline's window is greyed, when it is.
BASELINE_MOVING_OFF = {
    "moving": "Turn on the Moving average first: the baseline's window refines it.",
    "metric": "Only a fold change has a baseline to average.",
    "earliest": "The Earliest and First measurable baselines have no measured timepoint before them to average: "
                "every timepoint before the first measurable one has no value. Choose a timepoint as the baseline.",
}
RESPONDING_TIP = ("A nanowell counts as responding when its value is above this number. Set one for each metric — "
                  "a fold change, a count, a confluence, an intensity — and the figure states each group's fraction "
                  "responding at it; empty, no fraction is computed. Kept per metric and channel.")

#: Why a control that chooses or measures the values is greyed on an Array view whose layers draw none.
NO_LAYER_DRAWS_VALUES = ("No layer of the Array view draws a value: color the nanowells by the metric, or turn on "
                         "Values, in Layers.")
NO_CHANNEL_MEASURED = "This run measured no fluorescence channel in the nanowells."
METRIC_HAS_NO_CHANNEL = "The Metric is not a fluorescence metric, so it is drawn for no channel."
BASELINE_UNUSED = "Only a fold change, the occupancy class and a size class's fold change are measured from a baseline."
ONE_TIMEPOINT = "There is one timepoint here to show."
PER_NANOWELL_HAS_NO_TIME = "This metric has one value per nanowell."


def timepoint_text(tp: str, times_h: dict) -> str:
    """How the timepoint control names *tp*: by its hours, as the Plotting tabs' control does (``24 h``), or by its
    own name when the acquisition record gives it no time."""
    hours = times_h.get(tp)
    return hours_label(hours) if isinstance(hours, (int, float)) and hours == hours else str(tp)


def baseline_moving_greyed(st, column: str | None) -> str | None:
    """Why the Baseline average control is greyed (a key of :data:`BASELINE_MOVING_OFF`), or ``None`` when it
    reaches the figure: the moving average on, a fold change drawn, and a baseline with timepoints before it —
    exactly where ``moving_compute.baseline_window_for`` lets the window act, so a greyed control never changes a
    figure."""
    if not mvc.is_on(st.moving):
        return "moving"
    if not column or mvc.base_value(column) is None:
        return "metric"
    if mvc.baseline_window_for(st.moving, MAX_WINDOW, st.baseline) == 0:
        return "earliest"
    return None


class NanowellStore:
    """The Nanowells page's state as paths: each read is what the page shows for that setting, each write the
    controller's setter for it (which saves, refreshes the page's controls and redraws)."""

    def __init__(self, ctx) -> None:
        self.ctx = ctx

    @property
    def st(self):
        return self.ctx.state.feature_slice("nanowell")

    # ── what the predicates ask ───────────────────────────────────────────

    @property
    def loaded(self) -> bool:
        return self.st is not None and self.st.data is not None

    @property
    def view(self) -> str:
        view = self.st.view
        return view if view in dict(VIEWS) else VIEWS[0][0]

    @property
    def per_nanowell(self) -> bool:
        return self.st.metric in PER_NANOWELL

    @property
    def draws_values(self) -> bool:
        return self.view not in NO_VALUE_VIEWS

    @property
    def metric_reaches_figure(self) -> bool:
        """Whether the Metric and Baseline controls change what the view draws: on the Array view only through the
        nanowells' fill or their written values, so not when neither is drawn; never on a view that draws no
        value."""
        view = self.view
        if view in NO_VALUE_VIEWS:
            return False
        layers = nwc.drawn_layers(self.st)
        return view != "array" or (layers.nanowells and layers.colour == "metric") or layers.values

    @property
    def over_time_or_tested(self) -> bool:
        """Where the cohort and the moving averages apply: where values over time are drawn (a per-nanowell metric
        has one, and a one-well view is one time — Trajectories draws Cell count in place of a per-nanowell metric,
        and the cohort applies to what it draws), and on Statistics, which tests one timepoint's values as
        Distribution draws them."""
        view, per = self.view, self.per_nanowell
        return (view == "distribution" and not per) or view == "trajectories" or (view == "statistics" and not per)

    def shows_well(self) -> bool:
        return self.view in ONE_WELL_VIEWS or self.view in RANKED_WELL_VIEWS

    def shows_timepoint(self) -> bool:
        view, per = self.view, self.per_nanowell
        wells_axis = view == "distribution" and (self.st.axis == "wells" or per)
        at_one_timepoint = wells_axis or view == "statistics"
        return ((at_one_timepoint and not per) or view == "position" or view in RANKED_WELL_VIEWS
                or view in ONE_WELL_VIEWS)

    def walking(self) -> bool:
        return self.view == aq.current_view(self.ctx)

    # ── read and write by path ────────────────────────────────────────────

    def read(self, path: str) -> Any | None:
        st, ctx = self.st, self.ctx
        if st is None:
            return None
        if path == "nanowell.metric":
            return st.metric
        if path == "nanowell.channel":
            return nwc.page_channel(ctx)
        if path == "nanowell.well":
            # No well is chosen while the page has none to offer (a dataset with no nanowell run): the page's remembered
            # well is not a choice the control could show.
            return nwc.page_well(ctx) if self.loaded else None
        if path == "nanowell.timepoint":
            return nwc.shown_timepoint(ctx)[1]
        if path == "nanowell.axis":
            return "wells" if self.per_nanowell else st.axis
        if path == "nanowell.baseline":
            return st.baseline
        if path == "nanowell.baseline_moving":
            return max(st.baseline_moving, 1)
        if path == "nanowell.cohort":
            return bool(st.cohort)
        if path == "nanowell.moving_centred":
            return bool(st.moving_centred)
        if path == "nanowell.moving":
            return max(st.moving, 1)
        if path == "nanowell.responding_above":
            column = nwc.drawn_metric_column(ctx)
            cut = st.thresholds.get(column) if column else None
            return "" if cut is None else format_cut(cut)
        if path == "nanowell.popout_tps":
            return popout_tps_shown(st)
        if path == "nanowell.popout_channels":
            drawn = nwc.popout_channels(st)
            return [c for c in _popout_channel_keys(st) if c in drawn]
        if path == "nanowell.layers_colour":
            return str(st.layers.colour)
        if path.startswith("nanowell.layer."):
            return bool(getattr(st.layers, path.rpartition(".")[2]))
        if path == "nanowell.display_range":

            return display_range_view.read_range(ctx)
        if path == "nanowell.qc_problem":

            return qc_view.chosen_problem(ctx)
        return _section_controls.read(self, path)

    def write(self, path: str, value) -> None:
        ctx = self.ctx
        if path in SECTION_PATHS:
            _section_controls.write(self, path, value)
            return
        if path == "nanowell.layers_colour":
            nwc.set_layer(ctx, "colour", str(value))
            return
        if path.startswith("nanowell.layer."):
            nwc.set_layer(ctx, path.rpartition(".")[2], bool(value))
            return
        setter = {
            "nanowell.metric": lambda v: nwc.set_metric(ctx, v or "n"),
            "nanowell.channel": lambda v: nwc.set_channel(ctx, v or ""),
            "nanowell.well": lambda v: nwc.set_well(ctx, v or ""),
            "nanowell.timepoint": lambda v: nwc.set_timepoint(ctx, v or ""),
            "nanowell.axis": lambda v: nwc.set_axis(ctx, v),
            "nanowell.baseline": lambda v: nwc.set_page_baseline(ctx, v or "earliest"),
            "nanowell.baseline_moving": lambda v: nwc.set_baseline_moving(ctx, v),
            "nanowell.cohort": lambda v: nwc.set_cohort(ctx, v),
            "nanowell.moving_centred": lambda v: nwc.set_moving_centred(ctx, bool(v)),
            "nanowell.moving": lambda v: nwc.set_moving(ctx, v),
            "nanowell.responding_above": lambda v: nwc.set_responding_above(ctx, v),
            "nanowell.popout_tps": lambda v: _write_popout_tps(ctx, v),
            "nanowell.popout_channels": lambda v: _write_popout_channels(ctx, v),
            "nanowell.qc_problem": lambda v: _write_problem(ctx, v),
            "nanowell.display_range": lambda v: nwc.set_display_range(ctx, v[0], v[1]),
        }[path]
        setter(value)

    def write_many(self, values: dict) -> None:
        """Several paths as one change (*All* / *None* on the Layers page, ``Binder.write_many``): the layers through
        one :func:`controller.set_layers` — one save, one refresh of the controls, one redraw — the rest one by one."""
        layers = {path.rpartition(".")[2]: bool(v) for path, v in values.items() if path.startswith("nanowell.layer.")}
        if layers:
            nwc.set_layers(self.ctx, layers)
        for path, value in values.items():
            if not path.startswith("nanowell.layer."):
                self.write(path, value)


def _write_problem(ctx, state) -> None:

    if state:
        qc_view.set_problem(ctx, state)


# ── the option lists ─────────────────────────────────────────────────────────

def _metric_options(s: NanowellStore) -> list[Option]:
    """Every metric, named by Cell Gating's size-class labels where it is one, each greyed — with the reason as its
    tooltip — where the view cannot draw it: a channel metric with no site intensities for the page's channel, and
    a metric with one value per nanowell on a view of values over time."""
    rule = nwc.size_rule(s.ctx)
    channel = nwc.page_channel(s.ctx) if s.loaded else None
    view = s.view
    data = s.st.data if s.st is not None else None
    volume = volume_of(data)
    out = []
    for key in available_metrics(data):
        label, uses_channel = metric_name(key, volume), METRICS[key][1]
        has_channel = not uses_channel or channel is not None
        over_time = not (view in OVER_TIME_VIEWS and key in PER_NANOWELL)
        tip = ("" if has_channel and over_time else
               "One value per nanowell: no fold change to follow over time." if has_channel else
               f"No site intensities for the channel ({nwc.page_channel_name(s.ctx) or 'none'}): this run measured "
               "no fluorescence in the nanowells.")
        out.append(Option(key, rule.name(label), has_channel and over_time, tip))
    return out


def _channel_options(s: NanowellStore) -> list[Option]:
    """Every fluorescence channel with site intensities, then — greyed, with why — each channel the run read and
    did not measure in the nanowells."""
    data = s.st.data if s.st is not None else None
    if data is None:
        return []
    out = [Option(name, name) for name in data.channels]
    for name, why in (getattr(data, "unmeasured_channels", None) or {}).items():
        out.append(Option(name, f"{name} (not measured)", False, why))
    return out


def _well_options(s: NanowellStore) -> list[Option]:
    """The wells the page draws, each by its label as the plot tabs name it; on the Identity view each says its
    worst verdict, so a contradicted one is found at a glance."""
    if not s.loaded:
        return []
    identity = s.view == "identity"
    out = []
    for well in nwc.page_wells(s.ctx):
        worst = worst_verdict(s.st.data, well) if identity else None
        name = nwc.well_caption(s.ctx, well)
        out.append(Option(well, f"{name} · {worst.replace('_', ' ')}" if worst else name))
    return out


def _timepoint_options(s: NanowellStore) -> list[Option]:
    """The view's timepoints in time order, each named by its hours and carrying its own name as its tooltip."""
    if not s.loaded:
        return []
    tps, _shown = nwc.shown_timepoint(s.ctx)
    times_h = s.st.data.times_h
    return [Option(tp, timepoint_text(tp, times_h), True, f"Timepoint {tp}") for tp in tps]


def _baseline_options(s: NanowellStore) -> list[Option]:
    """The two rules, then every timepoint of the dataset in time order; a named timepoint the dataset does not have
    (a restore onto another dataset) is listed too, marked, so the control shows what the figure is measured
    from."""
    out = [Option(key, label) for key, label in _BASELINES]
    data = s.st.data if s.st is not None else None
    tps = list(data.timepoints()) if data is not None else []
    times_h = data.times_h if data is not None else {}
    out += [Option(baseline_at(tp), timepoint_text(tp, times_h), True,
                   f"Every fold change measured from timepoint {tp}") for tp in tps]
    baseline = s.st.baseline if s.st is not None else ""
    chosen = baseline_timepoint(baseline)
    if chosen is not None and chosen not in {str(tp) for tp in tps}:
        out.append(Option(baseline, f"{chosen} (not in this dataset)"))
    return out


def _axis_options(s: NanowellStore) -> list[Option]:
    per = s.st is not None and s.per_nanowell
    return [Option("time", "Time", not per, PER_NANOWELL_HAS_NO_TIME if per else ""), Option("wells", "Wells")]


# ── the reasons ──────────────────────────────────────────────────────────────

def _metric_disabled(s: NanowellStore) -> str | None:
    return None if s.metric_reaches_figure else NO_LAYER_DRAWS_VALUES


def _channel_disabled(s: NanowellStore) -> str | None:
    if not _channel_options(s):
        return NO_CHANNEL_MEASURED
    if not METRICS.get(s.st.metric, ("", False))[1]:
        return METRIC_HAS_NO_CHANNEL
    return None if s.metric_reaches_figure else NO_LAYER_DRAWS_VALUES


def _baseline_disabled(s: NanowellStore) -> str | None:
    # Extremes ranks every metric by its fold change, so the baseline always matters there.
    if not (s.st.metric in BASELINE_METRICS or s.view in RANKED_WELL_VIEWS):
        return BASELINE_UNUSED
    return None if s.metric_reaches_figure else NO_LAYER_DRAWS_VALUES


def _timepoint_disabled(s: NanowellStore) -> str | None:
    return None if len(_timepoint_options(s)) > 1 else ONE_TIMEPOINT


def _baseline_moving_disabled(s: NanowellStore) -> str | None:
    greyed = baseline_moving_greyed(s.st, nwc.drawn_metric_column(s.ctx))
    return BASELINE_MOVING_OFF[greyed] if greyed else None


def _odd_while_centred(s: NanowellStore) -> int:
    """Centred, a window box steps through the odd windows (1 is off, then 3, 5, 7, 9)."""
    return 2 if s.st is not None and s.st.moving_centred else 1


def _draws_values(s: NanowellStore) -> bool:
    return s.st is not None and s.draws_values


def _over_time_or_tested(s: NanowellStore) -> bool:
    return s.st is not None and s.over_time_or_tested


SPECS: tuple[ControlSpec, ...] = (
    # ── the band: what is plotted ──
    ControlSpec(id="metric", kind=k.CHOICE, label="Metric", place=k.band(), bind="nanowell.metric",
                options=_metric_options, visible=_draws_values, disabled=_metric_disabled, tooltip=METRIC_TIP,
                max_width=_METRIC_CB_MAX_W, registry="_nw_metric_cb"),
    ControlSpec(id="channel", kind=k.CHOICE, label="Channel", place=k.band(), bind="nanowell.channel",
                options=_channel_options, visible=_draws_values, disabled=_channel_disabled, tooltip=CHANNEL_TIP,
                registry="_nw_channel_cb"),
    # *Where*: the well and the timepoint, one flow item, so "A01 at 5 h" never wraps apart.
    ControlSpec(id="well", kind=k.CHOICE, label="Well", place=k.band("where"), bind="nanowell.well",
                options=_well_options, visible=lambda s: s.st is not None and s.shows_well(), tooltip=WELL_TIP,
                # Sized to its entry, as the timepoint beside it is: Identity names each well with its check's verdict
                # ("A01 · not checked"), and a box sized when it first showed "A01" cut the verdict off.
                compact=True, registry="_nw_well_cb"),
    ControlSpec(id="timepoint", kind=k.CHOICE, label="Timepoint", place=k.band("where"), bind="nanowell.timepoint",
                options=_timepoint_options, visible=lambda s: s.st is not None and s.shows_timepoint(),
                disabled=_timepoint_disabled, tooltip=TP_TIP, compact=True, registry="_nw_tp_cb"),
    # Along x is on the band, after the Where controls: what the view plots against is chosen beside what it plots.
    ControlSpec(id="axis", kind=k.SEGMENTED, label="Along x", place=k.band(), bind="nanowell.axis",
                options=_axis_options, visible=lambda s: s.st is not None and s.view == "distribution",
                tooltip=AXIS_TIP, registry="_nw_axis_seg"),
    # ── the Data page: what changes the numbers ──
    ControlSpec(id="baseline", kind=k.CHOICE, label="Baseline", place=k.data("Baseline"), bind="nanowell.baseline",
                options=_baseline_options, visible=_draws_values, disabled=_baseline_disabled, tooltip=BASELINE_TIP,
                registry="_nw_baseline_cb"),
    ControlSpec(id="baseline_moving", kind=k.NUMBER, label="Average over", place=k.data("Baseline"),
                bind="nanowell.baseline_moving", minimum=1, maximum=MAX_WINDOW, step=_odd_while_centred,
                visible=_over_time_or_tested, disabled=_baseline_moving_disabled, tooltip=BASELINE_MOVING_TIP,
                registry="_nw_baseline_moving_spin"),
    ControlSpec(id="cohort", kind=k.CHECKBOX, label="Fixed cohort", place=k.data("Cohort"), bind="nanowell.cohort",
                visible=_over_time_or_tested, tooltip=COHORT_TIP, registry="_nw_cohort_box"),
    # Trailing or centred, chosen where the window's caption would be, so the window and its kind read as one setting.
    ControlSpec(id="moving_kind", kind=k.CHOICE, label="Moving average kind", place=k.data("Smoothing", "moving"),
                bind="nanowell.moving_centred",
                options=(Option(False, "Moving average"), Option(True, "Centred average")),
                visible=_over_time_or_tested, tooltip=MOVING_KIND_TIP, registry="_nw_moving_kind_cb",
                label_hidden="its value names it: Moving average or Centred average, in the caption's place"),
    # 1 is off: a window of one timepoint averages nothing. The box holds the bare number and its label says what it
    # counts — no "Off" or unit inside the box, which Qt's spin box refuses to type over.
    ControlSpec(id="moving", kind=k.NUMBER, label="Moving average window", place=k.data("Smoothing", "moving"),
                bind="nanowell.moving", minimum=1, maximum=MAX_WINDOW, step=_odd_while_centred,
                visible=_over_time_or_tested, tooltip=MOVING_TIP, registry="_nw_moving_spin",
                label_hidden="the kind beside it is its caption"),
    ControlSpec(id="responding", kind=k.TEXT, label="Responding above", place=k.data("Smoothing"),
                bind="nanowell.responding_above", placeholder=NOT_SET,
                visible=lambda s: s.st is not None and s.view == "distribution", tooltip=RESPONDING_TIP,
                max_width=_RESPONDING_W, registry="_nw_responding_edit", extra={"sample": "2.5"}),
)



# ── The pop-out's Timepoints and Channels pickers ──────────────────────────────────────────────────────────────

POPOUT_TPS_TIP = ("Which of the timepoints the pop-out shows, one panel each (in the Hex layout, one composite each, side "
            "by side). Fewer panels are drawn larger. All shows every timepoint; None clears every tick, so a few can "
            "be ticked from nothing.")
POPOUT_CHANNELS_TIP = ("Channels drawn beside the image channel, a row of crops each, every row on a brightness scale of "
                 "its own (the channel's Display range when it has one). The image channel is always drawn first.")


def _popout_timepoints(st) -> list:
    return [str(tp) for tp in st.data.timepoints()] if st is not None and st.data is not None else []


def _popout_channel_keys(st) -> list:
    """Every image channel the run read: ``""`` for phase, then its fluorescence channels."""
    if st is None or st.data is None:
        return []
    return [""] + list(getattr(st.data, "image_channels", None) or [])


def _popout_channel_name(st, channel: str) -> str:
    if channel:
        return channel
    phase = (getattr(st.data, "phase_token", "") or "") if st is not None and st.data is not None else ""
    return f"Phase ({phase})" if phase else "Phase"


def _popout_tp_options(s) -> list[Option]:
    st = s.st
    times = st.data.times_h if st is not None and st.data is not None else {}
    return [Option(tp, timepoint_text(tp, times)) for tp in _popout_timepoints(st)]


def _popout_channel_options(s) -> list[Option]:
    st = s.st
    drawn = nwc.popout_channels(st)
    return [Option(ch, _popout_channel_name(st, ch)
                   + (" (image channel, always drawn)" if bool(drawn) and ch == drawn[0] else ""))
            for ch in _popout_channel_keys(st)]


def popout_tps_shown(st) -> list:
    """The timepoints the pop-out shows, in option order: none when None was chosen, every one when none are listed
    as chosen."""
    if st is None or st.popout_tps_none:
        return []
    tps = _popout_timepoints(st)
    chosen = set(st.popout_tps) & set(tps)
    return [tp for tp in tps if tp in chosen] if chosen else tps


def _popout_hex(s) -> bool:
    """The hex composite draws the image channel alone, one composite per timepoint in a row, on tiles too small for a
    line of numbers: Channels, Grid and Metrics would change nothing there, so they are not offered."""
    return s.st is not None and s.st.popout_source == "window" and s.st.popout_layout == "hex"


def _popout_channels_reason(s) -> str | None:
    return None if len(_popout_channel_keys(s.st)) > 1 else "The run read no fluorescence channel: phase is all there is."


POPOUT_PICKER_SPECS: tuple[ControlSpec, ...] = (
    ControlSpec(id="popout_tps", kind=k.MULTI, label="Timepoints", place=k.appearance("Pop-out"),
                bind="nanowell.popout_tps", options=_popout_tp_options, tooltip=POPOUT_TPS_TIP,
                registry="_nw_popout_tps_btn"),
    ControlSpec(id="popout_channels", kind=k.MULTI, label="Channels", place=k.appearance("Pop-out"),
                bind="nanowell.popout_channels", options=_popout_channel_options, visible=lambda s: not _popout_hex(s),
                disabled=_popout_channels_reason, tooltip=POPOUT_CHANNELS_TIP, registry="_nw_popout_channels_btn"),
)


def _write_popout_tps(ctx, chosen) -> None:
    """A tick, All or None in the Timepoints list."""
    shown = set(chosen)
    if not shown:
        # The last tick taken away is None, said on the figure, not All: an empty list would read as every timepoint.
        nwc.set_popout_no_timepoints(ctx)
        return
    every = _popout_timepoints(ctx.state.feature_slice("nanowell"))
    # Every timepoint ticked is stored as the empty list ("all"), so a timepoint the run gains later is shown too.
    nwc.set_popout_timepoints(ctx, [] if shown >= set(every) else [t for t in every if t in shown])


def _write_popout_channels(ctx, chosen) -> None:
    """A tick in the Channels list."""
    st = ctx.state.feature_slice("nanowell")
    drawn = nwc.popout_channels(st)
    first = drawn[0] if drawn else None
    # The page's image channel is always drawn, first, by ``shown_channels``: it is never kept in the stored list, and
    # unticking it does nothing (the binder's next refresh puts its tick back from the state).
    nwc.set_popout_channels(ctx, [c for c in _popout_channel_keys(st) if c in set(chosen) and c != first])


SPECS = SPECS + _section_controls.SECTION_SPECS
SPECS = SPECS + POPOUT_PICKER_SPECS
SECTION_PATHS = frozenset(spec.bind for spec in _section_controls.SECTION_SPECS if spec.bind)


def where_visible(s: NanowellStore) -> bool:
    """The Where item stands aside while the anchor walk's controls stand in its place."""
    return s.st is not None and not s.walking()
