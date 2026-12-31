"""The Tracking page as one request would have it, for an AI agent (``_agent_draw``, ``_agent_table``).

:class:`AskedPage` stands in for the app's ``ctx``. What it holds is a copy of what the page holds: its settings, the groups
and the wells selected, Group by, and the Appearance settings saved for its figure. A request that asks for nothing else
is therefore the page itself, and what a request does ask for is written on the copy through the page's own stores
(``controls.TrackingStore``, the Appearance panel's ``StyleStore``), with the same limits and reasons. Nothing is saved, and the
person's page is never touched. The page's own functions then collect and draw from it.

Which settings there are is read off the page's control descriptions (``agent/settings.py``). What is written here is what a field
of the request says already (:data:`FIELDS`) and what an agent is not given (:data:`WITHHELD`).
"""

from __future__ import annotations

import copy
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from types import SimpleNamespace
from typing import Any

from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure

from agent.protocol import Refused, need
from agent.settings import Settings, Source
from domain.selections_format import make_selection
from review.core.lazy import lazy
from review.core.plot_style import DEFAULT_EXPORT_STYLE_PREFS
from review.data import track_store
from review.data.metric_labels import METRIC_KEY_TO_LABEL
from ui import theme
from util.timepoint import hours_label

from . import collect, controls, renderer, table_compute
from . import controller as trc
from ._page_reads import channel_options, chosen
from ._table_page import plan_table
from .state import VIEW_LABELS, VIEWS, TrackingState
from .time_compute import steps_from_hours

#: The Agent feature is removable, so what it lends is reached when called.
_style_source = lazy("review.features.agent._settings_pages", "style_source")
_coerce = lazy("review.features.export._pref_controls", "_coerce")
_rules_for = lazy("review.features.agent._cell_rules", "for_this_request")

#: Inches wide: a desk's figure, which the page draws side by side (``renderer.NARROW_IN``).
WIDTH_IN = 10.0
#: ``{what list_settings calls it: the view}``.
KINDS = {"Tracking traces": "traces", "Tracking lineage": "lineage", "Tracking divisions": "divisions",
         "Tracking motility": "motility", "Tracking table": "table"}
#: ``{spec id: the field of the request that sets it}``.
FIELDS = {"channel": "channel", "metric": "metric"}
#: Controls that hold a value and that an agent is not given, with the reason it is told.
WITHHELD = {
    "editor": "it chooses the program a person corrects tracks in, and no figure depends on it.",
    "axis_target": "it chooses which panel the other settings are for. Give those a value for each panel instead, as "
                   '{"1": 10, "2": 12}.',
}
_ONLY_COUNTED = ("The Tracking page draws every cell that counts, ON or OFF, so {name} changes nothing in it. To leave cells out, use "
                 "inclusion_floors, gates_to_count, fields or quality.")
#: Seconds spent on finding out which settings changed nothing, past which that is not said.
IDLE_SECONDS = 15.0


# ── the stand-in for ctx ─────────────────────────────────────────────────────
class _Canvas(FigureCanvasAgg):
    """The page's canvas: its height is what a view needs, never less than the card's own."""

    def __init__(self, figure: Figure) -> None:
        super().__init__(figure)
        self._properties: dict[str, Any] = {}

    def property(self, name: str) -> Any:
        return self._properties.get(name)

    def setProperty(self, name: str, value: Any) -> None:  # noqa: N802 — Qt naming
        self._properties[name] = value

    def setMinimumHeight(self, pixels: int) -> None:  # noqa: N802 — Qt naming
        self.figure.set_figheight(max(renderer.BASE_HEIGHT_IN, pixels / self.figure.dpi))

    def draw_idle(self, *_args: Any, **_kw: Any) -> None:
        """Drawn once, when it is saved."""


class _Widgets:
    """The page's figure and what the Appearance panel is found by. The canvas is there only while the figure is drawn, so a
    setting that is written does not draw it again."""

    def __init__(self, held: dict[str, Any]) -> None:
        self._held = held
        self.drawing = False

    def get_or_none(self, name: str) -> Any:
        return None if name == "_tr_canvas" and not self.drawing else self._held.get(name)

    def register(self, name: str, widget: Any) -> Any:
        self._held[name] = widget
        return widget


class _NoSaves:
    def __getattr__(self, _name: str) -> Callable[..., None]:
        """The page is thrown away with the request, so whatever it would save is not."""
        return lambda *_args, **_kw: None


class _State:
    def __init__(self, state, page: TrackingState) -> None:
        self._state, self._page = state, page
        self.plot, self.selection = copy.copy(state.plot), copy.copy(state.selection)
        self.export_prefs = copy.deepcopy(state.export_prefs)
        self.image_view = replace(state.image_view, _z_view_listeners=[])       # the page's image viewers do not hear this one

    def feature_slice(self, name: str) -> Any:
        return self._page if name == "tracking" else self._state.feature_slice(name)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._state, name)


class AskedPage:
    """``ctx`` for the page's own functions, over a copy of what the page holds."""

    def __init__(self, ctx, view: str) -> None:
        self._ctx = ctx
        self.st = TrackingState.from_config(ctx.state.feature_slice("tracking").to_config())
        self.st.view = view
        self.state = _State(ctx.state, self.st)
        self.figure = Figure(figsize=(WIDTH_IN, renderer.BASE_HEIGHT_IN), dpi=100, facecolor=theme.CPub.bg)
        canvas = _Canvas(self.figure)
        panels: dict[int, Any] = {}
        self.widgets = _Widgets({"_tr_fig": self.figure, "_tr_canvas": canvas, "_export_style_sidebars": panels})
        self.persistence = _NoSaves()
        self.notify = SimpleNamespace(set_status=lambda *_args, **_kw: None)
        self.runtime = SimpleNamespace(export=SimpleNamespace(custom_profiles=dict(ctx.runtime.export.custom_profiles or {})))
        self.window = SimpleNamespace(_ctx=self, _app_state=self.state, _tr_fig=self.figure, _tr_canvas=canvas,
                                      _export_style_sidebars=panels, _set_status=self.notify.set_status)
        self._style: Source | None = None

    def __getattr__(self, name: str) -> Any:
        return getattr(self._ctx, name)

    # ── what it is about ───────────────────────────────────────────────────

    def draw_groups(self, groups: list) -> None:
        """The page with *groups* in place of its own. One that the dataset has saved keeps its color."""
        selection, taken = self.state.selection, (set(), set(), set())
        saved = {(s.get("name"), tuple(s.get("wells") or ())): s for s in selection.selections}
        made = []
        for i, group in enumerate(groups):
            known = saved.get((group.name, tuple(group.wells)), {})
            made.append(make_selection(
                name=group.name, wells=list(group.wells), name_is_verbatim=True, color=known.get("color"),
                used_names=taken[0], used_ids=taken[1], used_colors=taken[2], fallback_color_idx=i))
        selection.selections, selection.current_selection_id = made, None
        selection.selected_wells = {w for g in groups for w in g.wells}
        selection.active_solo_wells = set()
        self.state.plot.group_by_variable = ""

    def show_wells(self, wells: list[str]) -> None:
        """The page with *wells* selected, for one that has no group and none selected."""
        self.state.selection.selected_wells = set(wells)

    def measure(self, channel: str | None, metric: str | None) -> None:
        """The Channel and Property lists set to these, by the lists' own words or by the names ``describe_dataset`` gives."""
        ctx, settings = self, self.settings()          # the page's own functions take the request's page for their context
        for name, asked, known in (("channel", channel, _channel_names(ctx)), ("metric", metric, METRIC_KEY_TO_LABEL)):
            if asked is None:
                continue
            setting = settings.every()[name]
            if why := setting.why_not():
                raise Refused(f"{name} changes nothing in the {VIEW_LABELS[self.st.view]} view: {why}")
            setting.write(setting.read_given(known.get(asked, asked)))

    def collect(self, kept: dict) -> None:
        """Read the tracks of the page's wells, as showing the page does. *kept* holds what was read for this request."""
        wells, column = tuple(collect.page_wells(self)), chosen(self).column
        if (wells, column) not in kept:
            kept[wells, column] = collect.collect_wells(self, list(wells), column)
        self.st.data = kept[wells, column]
        if self.st.focus is not None and self.st.focus[0] not in wells:         # the page lets go of a track it no longer shows
            self.st.focus = None
        trc._forget_missing_focus(self)

    def need_something(self, *, named: bool) -> None:
        """Refuse, in the page's words, when it has nothing to draw."""
        reason = trc.tracking_empty_reason(self)
        if reason is None:
            return
        hint = reason.hint
        if not collect.page_wells(self) and not named and track_store.record_wells(self.state.dataset.data_dir):
            hint = ("This dataset has no saved groups and no wells selected, so name groups. Wells with tracks: "
                    f"{', '.join(track_store.record_wells(self.state.dataset.data_dir))}.")
        raise Refused(f"{reason.title}. {hint}".strip())

    def follow(self, track) -> None:
        """Focus *track* (``TrackAddress``), as clicking it does."""
        wells = collect.page_wells(self)
        need(track.well, wells, "well of track among those drawn")
        held = self.st.data[track.well]
        if held.status.kind != "usable":
            raise Refused(f"{track.well} has no track to follow: {held.status.reason}.")
        ids = held.table["track_id"].astype("int64")
        if track.track_id not in set(ids):
            raise Refused(f"{track.well} has no track {track.track_id}. Its {len(ids):,} tracks are numbered {ids.min()} to {ids.max()}.")
        self.st.focus, self.st.lineage = (track.well, track.track_id), None

    # ── drawing and setting ────────────────────────────────────────────────

    def draw(self) -> None:
        """The view, by the page's own drawing."""
        from review.core.plot_style import mark_style_view

        ctx = self          # the page's own functions take the request's page for their context
        if self.st.view == "table":                 # rows, not a figure: only what the page says of them is kept
            self.st.summary = table_compute.status_text(plan_table(ctx, self.st))
            return
        self.widgets.drawing = True
        try:
            mark_style_view(ctx, self.figure, self.st.view)
            trc._draw_view(self)
        finally:
            self.widgets.drawing = False

    def settings(self) -> Settings:
        return Settings(f"Tracking, {VIEW_LABELS[self.st.view]}", self._sources, FIELDS, WITHHELD, where="in this view")

    def in_whole_frames(self, given: Mapping[str, Any]) -> dict[str, Any]:
        """*given* with each length of time at the whole number of frames it is, which is what the page keeps. Its box shows a
        tenth of an hour, so a number that is a frame count to a tenth is taken, and any other is refused."""
        out, hours = dict(given), _Store(self).interval_hours
        for name in controls._STEP_BOXES & set(given) if hours else ():
            value = given[name]
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                continue                        # refused with what it takes
            whole = steps_from_hours(value, hours) * hours
            if abs(whole - value) > 0.05 + 1e-9:
                raise Refused(f"{name} must be a whole number of frames, and the frame interval is {hours_label(hours)}: the nearest to "
                              f"{hours_label(value)} is {hours_label(whole)}.")
            out[name] = round(whole, _PLACES)
        return out

    def _sources(self) -> Iterator[Source]:
        view = self.st.view
        yield Source(lambda: _SPECS, _Store(self), absent=lambda spec: "" if spec.visible(SimpleNamespace(view=view)) else _of(spec),
                     why_hidden=_of)
        if view not in ("table", "cells"):           # neither draws a figure for the style to be of
            if self._style is None:
                self._style = _style_source(self, "tracking")
            yield self._style

    def discard(self) -> None:
        """Delete the Appearance panel built for this request."""
        park = self.widgets.get_or_none("_style_park")
        if park is not None:
            delete_now(park)


def delete_now(widget) -> None:
    from PySide6.QtCore import QCoreApplication, QEvent

    widget.deleteLater()
    QCoreApplication.sendPostedEvents(widget, QEvent.Type.DeferredDelete)


# ── the page's controls as an agent sets them ─────────────────────────────────
#: Decimal places of a length of time. The page's box shows one, which a movie with a frame every 20 minutes cannot be told in.
_PLACES = 4


class _Store(controls.TrackingStore):
    def read(self, path: str) -> Any:
        hours = self.interval_hours if path in controls._STEP_BOXES else None
        return round(getattr(self, path) * hours, _PLACES) if hours else super().read(path)


def _in_frames(spec):
    if spec.id not in controls._STEP_BOXES:
        return spec
    return replace(spec, decimals=lambda s: _PLACES if s.interval_hours else 0,
                   minimum=lambda s, low=spec: round(low.minimum_for(s), _PLACES))


_SPECS = tuple(map(_in_frames, controls.SPECS))


def _of(spec) -> str:
    """Which of the views an agent can ask for (``KINDS``: not Cells, which shows images) a control is of."""
    views = [VIEW_LABELS[v] for v in VIEWS if v in KINDS.values() and spec.visible(SimpleNamespace(view=v))]
    return f"it is a setting of the {' and '.join(views)} view{'s' if len(views) > 1 else ''}."


def _channel_names(ctx) -> dict[str, str]:
    """``describe_dataset``'s name of each channel and shape feature, and the Channel list's entry for it."""
    entries = {o.value for o in channel_options(ctx)}
    return {key: label for label, key in ctx.state.channel.label_to_channel_key.items() if label in entries}


@contextmanager
def page_of(ctx, view: str, *, groups=(), cells=None) -> Iterator[AskedPage]:
    """A page of its own on *view*, with *groups* and the rules of *cells* in force until the block ends."""
    for name in ("on_cutoffs", "spot_cutoffs", "spot_cutoffs_3d"):
        if cells is not None and getattr(cells, name):
            raise Refused(_ONLY_COUNTED.format(name=name))
    if cells is not None and cells.gates_to_be_on is not None:
        raise Refused(_ONLY_COUNTED.format(name="gates_to_be_on"))
    if not track_store.record_wells(ctx.state.dataset.data_dir):
        raise Refused(f"{trc.NO_TRACKS.title}. {trc.NO_TRACKS.hint}")
    with _rules_for(ctx, cells, []):
        page = AskedPage(ctx, view)
        try:
            if groups:
                for group in groups:
                    for well in group.wells:
                        need(well, sorted(ctx.state.dataset.well_paths or {}), f"well in group {group.name!r}")
                page.draw_groups(groups)
            yield page
        finally:
            page.discard()


# ── the settings of a request ────────────────────────────────────────────────
@dataclass
class InForce:
    """A request's settings on its page, and what the answer says of them."""

    page: AskedPage
    given: Mapping[str, Any]
    #: What each setting read without the request's.
    before: dict[str, Any]
    defaults: dict[str, Any]
    idle: dict[str, bool | None] = field(default_factory=dict)

    @classmethod
    def put(cls, page: AskedPage, given: Mapping[str, Any]) -> InForce:
        """Write *given* on *page*, which is drawn already, and draw it with them; or :class:`Refused` in the app's words."""
        settings, given = page.settings(), page.in_whole_frames(given)
        made = cls(page, given, settings.values(), _defaults(page, settings))
        if not given:
            return made
        settings.need_offered(given)
        # The page's own first: which panels there are to style can depend on them.
        own = {spec.id for spec in controls.SPECS}
        if first := {name: value for name, value in given.items() if name in own}:
            settings.apply(first)
            page.draw()
        if len(first) < len(given):
            settings.apply(given)
            page.draw()
        settings.need_held(given)
        return made

    def find_idle(self, without: Callable[[dict], Any], made: Any) -> None:
        """Note each setting without which the result is *made* all the same; ``None`` where there was no time to find out."""
        now, until = self.page.settings().values(), time.monotonic() + IDLE_SECONDS
        for name in self.given:
            if now.get(name) == self.before.get(name):
                continue
            if time.monotonic() > until:
                self.idle[name] = None
                continue
            try:
                self.idle[name] = without({n: v for n, v in self.given.items() if n != name}) == made
            except Refused:
                continue            # it is what makes the others possible

    def said(self) -> list[dict]:
        rows = self.page.settings().not_default(self.given, self.defaults, self.before)
        for row in rows:
            if self.idle.get(row["name"], False) is not False:
                row["changed_nothing"] = self.idle[row["name"]] or "not checked: the figure takes too long to draw again"
        return rows


def _defaults(page: AskedPage, settings: Settings) -> dict[str, Any]:
    """Each setting as All-Well starts it, on the wells drawn."""
    fresh, reads = TrackingState(view=page.st.view, data=page.st.data), {}
    kept, page.state._page = page.state._page, fresh
    try:
        for name, setting in settings.offered().items():
            path = setting.spec.bind
            reads[name] = setting.said(_plain(path.removeprefix("pref."))) if path.startswith("pref.") else setting.said()
    finally:
        page.state._page = kept
    return reads


def _plain(key: str) -> Any:
    return _coerce(key, DEFAULT_EXPORT_STYLE_PREFS[key])
