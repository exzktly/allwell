"""One mode of the Batch Export page, built for a request and thrown away: what an agent can set on it, and a run of it.

The page's own panel is built for each run (``batch_export.tab_view``) and never shown, so the figures, the files and the
refusals are the page's, and nothing a request sets is there for the next. What a request does not say is what the page has:
the dataset's saved view and Properties, the starting ON cutoff of a channel with none saved, the export groups the page
keeps. The app's view is held while the panel exists (``_draw_state``); the page's saved export groups are put back as they
were, because a run writes the ones it drew into the document that keeps them.
"""

from __future__ import annotations

import copy
from collections.abc import Iterator
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass, field, replace

import shiboken6

from agent.protocol import CellRules, NanowellRules, Refused
from agent.settings import Settings, Source
from domain.tp_match import tp_close
from review.core.channel_state_controller import on_cut_not_set
from review.core.lazy import lazy
from review.core.plot_style import plot_style_of
from review.data.metric_labels import SYNTHETIC_METRIC_LABEL_TO_KEY
from review.domain.batch_models import BarGroup
from review.domain.gating_state import COUNT_BANK, SPOTS3D_BANK, resolve_gate_key
from review.domain.plot_members import plot_replicate_sets_loaded
from review.persistence.view_state import apply_pending_tab_state
from ui.controls.spec import ControlSpec

from ._cutoffs import own_cutoff, starting_cutoff
from ._draw_state import held_view, make_neutral
from ._draw_values import METRIC
from .draw import put_groups

_offered_modes = lazy("review.features.batch_export.tab_view", "_offered_modes")
_build_panel = lazy("review.features.batch_export.tab_view", "_build_mode_panel")

#: Before a kind's name where its settings are listed: ``Batch Export: Bar Plots``.
PAGE = "Batch Export: "
#: ``{spec id: the field of the request that sets it}``. The pairs of a channel and its property are named by :func:`_named`.
FIELDS = {"channel": "channels", "channel_x": "channels", "channel_y": "channel_y", "timepoints": "timepoints_h",
          "stat_fov": "replicate_unit", "out_dir": "destination", "x_var": "variable", "nw_subset": "rules",
          "to_files": "destination", "to_deck": "deck", "to_gallery": "saved_plots"}
#: ``{spec id: why an agent does not set it}``.
WITHHELD: dict[str, str] = {}
_COUNTED = {COUNT_BANK.metric_key: "spot_cutoffs", SPOTS3D_BANK.metric_key: "spot_cutoffs_3d"}


@dataclass(frozen=True)
class Mode:
    """What a kind of figure takes. A ``no_*`` sentence says why it does not use that field."""

    key: str
    #: The plot it exports, by its tab.
    tab: str
    no_timepoints: str = ""
    no_replicate_unit: str = ""
    no_cells: str = ""
    #: Neither a deck nor Saved Plots takes it.
    no_saving: str = ""
    two_channels: bool = False
    needs_variable: bool = False
    #: Every group on one figure when the request does not say: a curve is drawn through the groups.
    together: bool = False
    #: Which hour its figures print, where the dataset's Interval and Offset correct those of the file names.
    prints: str = "corrected_h"


#: Of both scatter kinds.
_TITLE_ONLY = "corrected_h in the title of a figure of one timepoint; timepoint_h in a legend"

MODES: dict[str, Mode] = {
    "Bar Plots": Mode("bar", "Bar Plots"),
    "Line Graphs": Mode("line", "Line Graphs", no_timepoints="it always draws every timepoint of the dataset"),
    "Response Curves": Mode("response", "Response Curves", needs_variable=True, together=True),
    "Scatter Plot (cells)": Mode("scatter_cells", "Scatter Plot", no_replicate_unit="it draws one point per cell",
                                 two_channels=True, prints=_TITLE_ONLY),
    "Scatter Plot (aggregate)": Mode("scatter_agg", "Scatter Plot", two_channels=True, prints=_TITLE_ONLY),
    # Neither reads a plot's state, so the plot held for them is any.
    "Nanowells": Mode(
        "nanowell", "Line Graphs", no_timepoints="its setting nw_timepoint says which one a view of one timepoint draws",
        no_replicate_unit="its replicates are wells", no_cells="its cells are counted by the dataset's own gates, and rules says "
        "which nanowells are used", prints="timepoint_h"),
    "Segmentation (side views)": Mode(
        "side_views", "Line Graphs", no_timepoints="it draws every field of the wells at every timepoint",
        no_replicate_unit="it draws images", no_cells="it draws images, and counts no cell",
        no_saving="a figure of images can be put in neither, and is only written as a file", prints="timepoint_h"),
}


def need_kind(ctx, kind: str) -> None:
    if MODES[kind].key not in {key for _label, key in _offered_modes(ctx)}:
        raise Refused(f"This build of All-Well makes no {kind}.")


@dataclass(frozen=True)
class Wanted:
    """A run of one kind on one channel (or one pair), with every name settled."""

    kind: str
    #: ``{name of a figure: the groups on it}`` and ``{name of a group: its wells}``, in order.
    figures: dict[str, list[str]]
    groups: dict[str, list[str]]
    timepoints: list[float]
    channel: str
    channel_y: str | None = None
    replicate_unit: str | None = None
    settings: dict = field(default_factory=dict)
    #: The sample variable on the x axis, by its id.
    variable: str = ""
    rules: NanowellRules = NanowellRules()
    #: The groups are the request's own, and are put in the place of the dataset's while its figures are made.
    new_groups: bool = True
    #: ``figures`` and ``groups`` are what the page's own list of export groups holds, which the panel reads itself.
    of_the_page: bool = False
    #: What was read for one run of the request and serves the next.
    tables: dict = field(default_factory=dict)

    @property
    def mode(self) -> Mode:
        return MODES[self.kind]


@dataclass
class BatchPage:
    """The panel as the request filled it in."""

    ctx: object
    wanted: Wanted
    panel: object
    settings: Settings
    #: What each setting read before the request's own were set, and what it reads on a dataset with no saved view.
    before: dict
    defaults: dict
    #: What of the dataset's saved view is on the figures and is no setting of theirs, and what they are drawn without, by name.
    in_force: list[str]
    not_drawn: list[str]
    #: The plot's own Properties that its batch figures are drawn with, where they differ from All-Well's.
    style: dict
    #: The nanowells of the request (``nanowell._agent_batch.BatchPlate``), of the kind that draws them.
    plate: object = None

    def said(self) -> list[dict]:
        """What differs from a page with no saved view."""
        said = self.settings.not_default(self.wanted.settings, self.defaults, self.before)
        for row in said:
            # A control saved by an older version is in force and is none of the list's entries.
            if row["name"] == "fc_control" and row["value"] is None and self.panel._fc_vs_control_on and self.panel._fc_control:
                row["value"] = self.panel._fc_control.display_name
        return said

    def columns(self) -> list[str]:
        """The column of each axis's values, or a ratio's key."""
        panel = self.panel
        if self.wanted.mode.no_cells:
            return []
        if self.wanted.mode.two_channels:
            return [panel._scatter_axis_col(attr) for attr in panel._axis_attrs]
        return [panel._export_val_col_for(next(iter(panel._picks)))]

    def metrics(self) -> list[str]:
        """The property on each axis; of a kind that has a list of them, those ticked."""
        panel = self.panel
        if self.wanted.kind == "Nanowells":
            return panel._selected_metrics()
        if self.wanted.mode.no_cells:
            return ["image"]
        read = panel._scatter_metric_key if self.wanted.mode.two_channels else panel._selected_export_metric_key
        return [read(attr) for attr in panel._picks]

    def spans(self) -> bool:
        """Whether each figure is of every timepoint asked for."""
        if self.wanted.mode.two_channels:
            return not self.panel._scat.split_tp
        return self.wanted.kind in ("Line Graphs", "Response Curves")

    def cutoffs_used(self) -> set[tuple[str, str]]:
        """``(the field of cells that gives it, channel)`` of each ON cutoff that says something on these figures: a point per
        cell is where it is either way, and only the table of every cell says which are ON."""
        if self.wanted.kind == "Scatter Plot (cells)" and not self.panel._out.cell_rows:
            return set()
        if self.wanted.mode.no_cells:
            return set()
        channels = [c for c in (self.wanted.channel, self.wanted.channel_y) if c]
        return {(_COUNTED.get(metric, "on_cutoffs"), channel) for metric, channel in zip(self.metrics(), channels, strict=True)}

    def count(self) -> int:
        """How many figures a run would make, once the page has checked everything it checks before one."""
        panel = self.panel
        panel.plan_only, panel.planned = True, None
        try:
            panel._run_batch()
        finally:
            panel.plan_only = False
        if panel.planned is None:
            raise RuntimeError(f"{self.wanted.kind}: the page would not start and did not say why")
        if self.wanted.kind == "Nanowells":
            self.plate.need_drawable(panel._nw.view, self.metrics(), self.ctx.state.channel.active_channel)
            maps = panel._nw.view == "array"        # one for each well
            return len(self.metrics()) * sum(len(g.wells) if maps else 1 for g in panel.planned)
        if self.wanted.kind == "Segmentation (side views)":
            return panel.figure_count(panel.planned, self.ctx.state.channel.active_image_channel)
        return len(panel.planned)

    def run(self, folder: str, *, deck: bool = False, take_captures=None, describe=None):
        """Make the figures in *folder*; how it ended (``batch_export._run.EndedRun``). *take_captures* is handed what the
        page would file in Saved Plots, and *describe* says, of a figure's name, what stands beside it there and in the deck:
        the page's own words would be of the plotting tab's view, which is another timepoint's and another channel's."""
        panel = self.panel
        self._write("batch.out_dir", folder)
        panel.describe = describe
        if deck:
            self._write("batch.to_deck", True)
        if take_captures is not None:
            self._write("batch.to_gallery", True)
            panel.take_captures = take_captures
        panel.run_here, panel.ended = True, None
        panel._run_batch()
        if panel.ended is None:
            raise RuntimeError(f"{self.wanted.kind}: the page did not start a run and did not say why")
        return panel.ended

    def _write(self, path: str, value) -> None:
        # Through the page's binder: a run reads its text fields again, which would put back what they still show.
        self.panel._cmd_binder.write(path, value)


#: Of what :func:`make_neutral` names, the kinds whose batch figures have it: Batch Export does not follow a plot in all of
#: it. The error band is not here, nor the fold changes of bars and lines, being settings, which :meth:`BatchPage.said` gives.
_CELLS = ("Bar Plots", "Line Graphs", "Response Curves", "Scatter Plot (cells)", "Scatter Plot (aggregate)")
_DRAWN_IN = {"group by variable": _CELLS, "color by variable": ("Bar Plots",),
             "split by variable": ("Bar Plots",), "replicates drawn separately": ("Response Curves",),
             "nanowells as observations": ("no kind",), "fold change vs control": ("Response Curves",),
             "fold change vs a timepoint": ("Response Curves",)}


@contextmanager
def batch_page(ctx, wanted: Wanted) -> Iterator[BatchPage]:
    """The page with *wanted* on it, until the block ends."""
    batch, own = ctx.runtime.batch_export, nullcontext()
    if wanted.kind == "Nanowells":
        own = ctx.features.query("agent.nanowell_batch", ctx, wanted.groups, wanted.rules, wanted.tables)
    kept = copy.deepcopy(batch.export_groups_doc)
    panel = None
    with own as plate:
        defaults, saved, plain = _without_a_saved_view(ctx, wanted, plate)
    if wanted.kind == "Nanowells":
        own = ctx.features.query("agent.nanowell_batch", ctx, wanted.groups, wanted.rules, wanted.tables)
    with own as plate, held_view(ctx, wanted.mode.tab):
        try:
            # What was saved with the plot's tab reaches the app when a person opens it.
            apply_pending_tab_state(ctx, wanted.mode.tab)
            panel = _panel(ctx, wanted, plate)
            page = BatchPage(ctx, wanted, panel, _settings(ctx, wanted, panel), {}, defaults, [], [], {}, plate)
            page.style = {k: v for k, v in plot_style_of(ctx, panel._mode_key()).items() if v != plain.get(k)}
            for name in saved:
                own = name.startswith("fold change") and wanted.kind in ("Bar Plots", "Line Graphs")
                if (kinds := _DRAWN_IN.get(name)) and not own:
                    (page.in_force if wanted.kind in kinds else page.not_drawn).append(name)
            _fill_in(page)
            page.before = page.settings.values()
            page.settings.apply(wanted.settings)
            panel._cmd_binder.refresh()
            yield page
        finally:
            batch.export_groups_doc = kept
            _throw_away(ctx, panel)


def _panel(ctx, wanted: Wanted, plate):
    """The page's panel of the kind, on the request's groups and channel."""
    if wanted.new_groups:
        put_groups(ctx, list(wanted.groups.items()))
        # One group for each value of a sample variable would be other groups than those asked for.
        ctx.state.plot.group_by_variable = ""
    if wanted.replicate_unit is not None:
        ctx.state.plot.use_fov_replicates = wanted.replicate_unit == "field"
    if wanted.channel:              # a nanowell metric of no channel leaves the app's, which its table names
        channel = plate.channel(wanted.channel) if plate is not None else wanted.channel
        ctx.state.channel.active_channel = ctx.state.channel.active_image_channel = channel
    return _build_panel(ctx, wanted.mode.key, None)


def _throw_away(ctx, panel) -> None:
    if panel is not None:
        (ctx.runtime.sem.binders or set()).discard(panel._cmd_binder)
        shiboken6.delete(panel)


def _without_a_saved_view(ctx, wanted: Wanted, plate) -> tuple[dict, list[str], dict]:
    """What each setting reads where nobody has saved a view, to tell the dataset's own by; what is saved, by name; and the
    plot's Properties where nobody has changed them."""
    key = f"defaults of {wanted.kind}"
    if key not in wanted.tables:
        panel, kept = None, copy.deepcopy(ctx.runtime.batch_export.export_groups_doc)
        with held_view(ctx, wanted.mode.tab):
            try:
                saved = make_neutral(ctx)
                ctx.state.channel.active_metric = METRIC
                if plate is not None:
                    plate.forget_the_page()
                panel = _panel(ctx, wanted, plate)
                page = BatchPage(ctx, wanted, panel, _settings(ctx, wanted, panel), {}, {}, [], [], {}, plate)
                _fill_in(page)
                wanted.tables[key] = page.settings.values(), saved, plot_style_of(ctx, panel._mode_key())
            finally:
                ctx.runtime.batch_export.export_groups_doc = kept
                _throw_away(ctx, panel)
    return wanted.tables[key]


def groups_of_the_page(ctx) -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    """``{name of a figure: its groups}`` and ``{name of a group: its wells}`` of the export groups the page keeps for this
    dataset; both empty when it keeps none. A well in one by itself is a group of its own name."""
    if not ctx.runtime.batch_export.export_groups_doc:
        return {}, {}
    figures, groups, panel, kept = {}, {}, None, copy.deepcopy(ctx.runtime.batch_export.export_groups_doc)
    try:
        panel = _build_panel(ctx, "line", None)
        for of in panel._groups:
            on_it = {**{rs.name: list(rs.wells) for rs in of.members}, **{well: [well] for well in of.solo_wells}}
            if on_it:
                figures[of.name] = list(on_it)
                groups |= on_it
    finally:
        ctx.runtime.batch_export.export_groups_doc = kept
        _throw_away(ctx, panel)
    return figures, groups


@contextmanager
def cut_where_the_page_does(ctx, lifted: list[str]) -> Iterator[None]:
    """Until the block ends, every channel at its own ON cutoff or at the one All-Well starts it at, and the *lifted* ones, by
    the request, at none."""
    gating = ctx.state.cell_gating
    kept, starting = dict(gating.thresh_frac_on), gating.starting_cutoffs
    without = {resolve_gate_key(gating, channel) for channel in lifted}
    try:
        for channel in _channel_labels(ctx):
            key, starts_at = resolve_gate_key(gating, channel), starting_cutoff(ctx, channel)
            if own_cutoff(ctx, channel) is None and not starts_at:
                # Cell Gating writes down where each channel it lists starts. A 0 written so would read as a cutoff.
                gating.thresh_frac_on.pop(key, None)
            elif lifted and key not in without:
                gating.thresh_frac_on.setdefault(key, starts_at)
        if lifted:
            gating.starting_cutoffs = False
        yield
    finally:
        gating.thresh_frac_on, gating.starting_cutoffs = kept, starting


def _fill_in(page: BatchPage) -> None:
    """The fields of the request, on the panel."""
    panel, wanted = page.panel, page.wanted
    if not wanted.of_the_page:
        sets = {rs.name: rs for rs in plot_replicate_sets_loaded(page.ctx)}
        # Each group as a replicate set, so its wells are averaged and counted as they are on the plot of that name.
        panel._groups = [BarGroup(name, members=[sets[g] for g in groups if g in sets],
                                  solo_wells=[w for g in groups if g not in sets for w in wanted.groups[g]])
                         for name, groups in wanted.figures.items()]
    labels = _channel_labels(page.ctx)
    channels = [c for c in (wanted.channel, wanted.channel_y) if c]
    if not panel._picks:                # its channel is the app's
        channels = []
    for attr, channel in zip(panel._picks, channels, strict=True):
        page._write(f"pick.{attr}.channel", labels[channel])
    if panel._tps.options:
        chosen = [o for o in panel._tps.options if any(tp_close(float(o), t) for t in wanted.timepoints)]
        if len(chosen) != len(wanted.timepoints):
            raise RuntimeError(f"{wanted.kind} offers {panel._tps.options}, not all of {wanted.timepoints}")
        page._write("tp.chosen", chosen)
    if wanted.mode.needs_variable:
        page._write("response.x_var", wanted.variable)
    if page.plate is not None:
        panel._read = page.plate.read(panel._read)


def _channel_labels(ctx) -> dict[str, str]:
    """``{name in a request: entry in the page's Channel lists}``: the channels, and the dataset's ratios."""
    from ._stats_page import channel_entries

    channel = ctx.state.channel
    ratios = {r.key() for r in channel.ratio_metrics or ()}
    return {**{c: c for c in channel.fluor_channels}, **{k: v for k, v in channel_entries(ctx).items() if k in ratios}}


# ── its settings ───────────────────────────────────────────────────────────

def _settings(ctx, wanted: Wanted, panel) -> Settings:
    source = Source(lambda: [_named(panel, bound.spec) for bound in panel._cmd_binder.controls()], panel._cmd_binder.store,
                    refuses=_needs_cutoff(ctx, wanted, panel))
    return Settings(wanted.kind, lambda: [source], FIELDS, WITHHELD, where="for these figures")


def _named(panel, spec: ControlSpec) -> ControlSpec:
    """*spec*, the pair of a channel and its property by what they are and not by the widget that shows them."""
    if not spec.bind.startswith("pick."):
        return spec
    _pick, attr, part = spec.bind.split(".")
    axis = ("", "") if len(panel._picks) == 1 else ("_x", "_y")
    return replace(spec, id={"channel": "channel", "metric": "property"}[part] + axis[list(panel._picks).index(attr)])


def _needs_cutoff(ctx, wanted: Wanted, panel):
    """A share of ON cells needs a cutoff. With none every cell would be drawn as ON, which measures nothing."""
    channels = dict(zip(panel._picks, (wanted.channel, wanted.channel_y), strict=False))

    def why(spec: ControlSpec, value) -> str:
        if not spec.bind.endswith(".metric") or value not in SYNTHETIC_METRIC_LABEL_TO_KEY:
            return ""
        channel = channels[spec.bind.split(".")[1]]
        return (f"{channel} has no ON cutoff, so no cell of it is ON or OFF. Give one in cells, as on_cutoffs."
                if on_cut_not_set(ctx, f"{channel}_mean_intensity", channel=channel) else "")
    return why


def need_every_cutoff_used(cells: CellRules | None, used: set[tuple[str, str]]) -> None:
    """Refuse an ON cutoff that says nothing on any figure asked for. *used* is every run's :meth:`BatchPage.cutoffs_used`."""
    for name in ("on_cutoffs", *_COUNTED.values()):
        for channel in getattr(cells, name, None) or {}:
            if (name, channel) not in used:
                by = " or ".join(sorted(rule for rule, of in used if of == channel))
                raise Refused(f"{name} changes nothing on these figures of {channel}: " + (
                    f"whether a cell is ON is decided by {by} there." if by else "they do not tell ON cells from OFF ones."))
