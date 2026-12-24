"""One mode of the Batch Export page, built for a request and thrown away: what an agent can set on it, and a run of it.

The page's own panel is built for each run (``batch_export.tab_view``) and never shown, so the figures, the files and the
refusals are the page's, and nothing a request sets is there for the next. The app's view is held while it exists
(``_draw_state``), with the request's groups in place of the dataset's; the page's saved export groups are not read, and are
put back as they were, because a run writes the ones it drew into the document that keeps them.
"""

from __future__ import annotations

import copy
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field, replace

import shiboken6

from agent.protocol import CellRules, Refused
from agent.settings import Settings, Source
from domain.tp_match import tp_close
from review.core.channel_state_controller import on_cut_not_set
from review.core.lazy import lazy
from review.data.metric_labels import SYNTHETIC_METRIC_LABEL_TO_KEY
from review.domain.batch_models import BarGroup
from review.domain.gating_state import COUNT_BANK, SPOTS3D_BANK
from review.domain.plot_members import plot_replicate_sets
from ui.controls.spec import ControlSpec

from ._cutoffs import leave_out_starting_cutoffs
from ._draw_state import held_view, make_neutral
from ._draw_values import METRIC
from .draw import put_groups

_build_panel = lazy("review.features.batch_export.tab_view", "_build_mode_panel")

#: Before a kind's name where its settings are listed: ``Batch Export: Bar Plots``.
PAGE = "Batch Export: "
#: ``{spec id: the field of the request that sets it}``. The pairs of a channel and its property are named by :func:`_named`.
FIELDS = {"channel": "channels", "channel_x": "channels", "channel_y": "channel_y", "timepoints": "timepoints_h",
          "stat_fov": "replicate_unit", "out_dir": "destination"}
_ELSEWHERE = "batch_export writes image files and tables."
#: ``{spec id: why an agent does not set it}``.
WITHHELD = {"to_files": _ELSEWHERE, "to_deck": _ELSEWHERE, "to_gallery": f"{_ELSEWHERE} save_plot puts a figure in Saved Plots."}
_COUNTED = {COUNT_BANK.metric_key: "spot_cutoffs", SPOTS3D_BANK.metric_key: "spot_cutoffs_3d"}


@dataclass(frozen=True)
class Mode:
    """What a kind of figure takes. A ``no_*`` sentence says why it does not use that field."""

    key: str
    #: The plot it exports, by its tab.
    tab: str
    no_timepoints: str = ""
    no_replicate_unit: str = ""
    two_channels: bool = False


MODES: dict[str, Mode] = {
    "Bar Plots": Mode("bar", "Bar Plots"),
    "Line Graphs": Mode("line", "Line Graphs", no_timepoints="it always draws every timepoint of the dataset"),
    "Scatter Plot (cells)": Mode("scatter_cells", "Scatter Plot", no_replicate_unit="it draws one point per cell",
                                 two_channels=True),
    "Scatter Plot (aggregate)": Mode("scatter_agg", "Scatter Plot", two_channels=True),
}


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
    #: What each setting read before the request's own were set.
    before: dict
    #: What of the person's saved view is not on the figures.
    taken_off: list[str]

    def said(self) -> list[dict]:
        return self.settings.not_default(self.wanted.settings, self.before, self.before)

    def columns(self) -> list[str]:
        """The column of each axis's values, or a ratio's key."""
        panel = self.panel
        if self.wanted.mode.two_channels:
            return [panel._scatter_axis_col(attr) for attr in panel._axis_attrs]
        return [panel._export_val_col_for(next(iter(panel._picks)))]

    def metrics(self) -> list[str]:
        panel = self.panel
        read = panel._scatter_metric_key if self.wanted.mode.two_channels else panel._selected_export_metric_key
        return [read(attr) for attr in panel._picks]

    def cutoffs_used(self) -> set[tuple[str, str]]:
        """``(the field of cells that gives it, channel)`` of each ON cutoff that says something on these figures: a point per
        cell is where it is either way, and only the table of every cell says which are ON."""
        if self.wanted.kind == "Scatter Plot (cells)" and not self.panel._out.cell_rows:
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
        return len(panel.planned)

    def run(self, folder: str):
        """Make the figures in *folder*; how it ended (``batch_export._run.EndedRun``)."""
        panel = self.panel
        self._write("batch.out_dir", folder)
        panel.run_here, panel.ended = True, None
        panel._run_batch()
        if panel.ended is None:
            raise RuntimeError(f"{self.wanted.kind}: the page did not start a run and did not say why")
        return panel.ended

    def _write(self, path: str, value) -> None:
        # Through the page's binder: a run reads its text fields again, which would put back what they still show.
        self.panel._cmd_binder.write(path, value)


@contextmanager
def batch_page(ctx, wanted: Wanted) -> Iterator[BatchPage]:
    """The page with *wanted* on it, until the block ends."""
    batch = ctx.runtime.batch_export
    kept = copy.deepcopy(batch.export_groups_doc)
    panel = None
    with held_view(ctx, wanted.mode.tab):
        try:
            taken_off = make_neutral(ctx)
            leave_out_starting_cutoffs(ctx)
            put_groups(ctx, list(wanted.groups.items()))
            if wanted.replicate_unit is not None:
                ctx.state.plot.use_fov_replicates = wanted.replicate_unit == "field"
            # A mode's own Property list starts on the page's, which is what a person last looked at.
            ctx.state.channel.active_channel, ctx.state.channel.active_metric = wanted.channel, METRIC
            panel = _build_panel(ctx, wanted.mode.key, None)
            page = BatchPage(ctx, wanted, panel, _settings(ctx, wanted, panel), {}, taken_off)
            _fill_in(page)
            page.before = page.settings.values()
            page.settings.apply(wanted.settings)
            panel._cmd_binder.refresh()
            yield page
        finally:
            batch.export_groups_doc = kept
            if panel is not None:
                (ctx.runtime.sem.binders or set()).discard(panel._cmd_binder)
                shiboken6.delete(panel)


def _fill_in(page: BatchPage) -> None:
    """The fields of the request, on the panel."""
    panel, wanted = page.panel, page.wanted
    sets = {rs.name: rs for rs in plot_replicate_sets(page.ctx)}
    # Each group as a replicate set, so its wells are averaged and counted as they are on the plot of that name.
    panel._groups = [BarGroup(name, members=[sets[g] for g in groups]) for name, groups in wanted.figures.items()]
    labels = _channel_labels(page.ctx)
    channels = [c for c in (wanted.channel, wanted.channel_y) if c]
    for attr, channel in zip(panel._picks, channels, strict=True):
        page._write(f"pick.{attr}.channel", labels[channel])
    if panel._tps.options:
        chosen = [o for o in panel._tps.options if any(tp_close(float(o), t) for t in wanted.timepoints)]
        if len(chosen) != len(wanted.timepoints):
            raise RuntimeError(f"{wanted.kind} offers {panel._tps.options}, not all of {wanted.timepoints}")
        page._write("tp.chosen", chosen)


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
