"""The Nanowells page as one request would have it, and the settings an agent can put on it.

:class:`AskedPage` stands in for the app's ``ctx`` with a page state, a plot state and a quality-filter rule of its own. The
page state starts as the dataset has it saved (:func:`saved_state`), so what a request does not name is what the page shows
when a person opens the dataset. The page's own store and setters (``controls.NanowellStore``, ``controller.set_*``) write a
request's settings on it exactly as a person's choices are written, with the same limits, couplings and reasons. It is a
copy, so the person's page is never touched and nothing is left for the next request. It has no widget but the figure it
draws, saves nothing and loads nothing. What it then holds is handed to the page's draw functions as arguments
(``_agent_data``).

Which settings there are is read off the page's specs (``agent/settings.py``). What is written here is which sections of the
page each request is about (:data:`SECTIONS`), what a field of the request says already (:data:`FIELDS`), and what an agent
is not given (:data:`WITHHELD`).
"""

from __future__ import annotations

import copy
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass, field, replace
from typing import Any

from agent.protocol import Refused
from agent.settings import Settings, Source
from review.core import decoration_specs
from review.core.lazy import lazy
from review.domain.qc_params import default_exclude_soft_nanowells
from ui.controls import spec as k
from ui.controls.spec import ControlSpec, Option

from . import controller as nwc
from . import controls
from . import display_range_view as drv
from . import exclude_view as ev
from ._layers_controls import colour_spec, layer_spec
from .series_compute import EARLIEST, baseline_timepoint
from .state import NanowellState

PAGE = "Nanowells"
_VALUES_OVER_TIME = {"Baseline", "Cohort", "Smoothing", "Wells"}
#: The Array view's layers, as the page lists them.
tab_layers = lazy("review.features.nanowell.tab_view", "array_layers")
#: ``{view: the sections of the page (``spec.place.section``) whose controls act on it}``.
SECTIONS: dict[str, set[str]] = {
    "distribution": _VALUES_OVER_TIME | {"Plot", "Color & split"},
    "statistics": _VALUES_OVER_TIME | {"Statistics"},
    "array": {"Baseline", "Cohort", "Array", "Layers"},
    "extremes": {"Baseline", "Cohort", "Extremes", "Crops"},
    "gallery": _VALUES_OVER_TIME | {"Pop-out", "Crops"},
    "crops": set(),             # nanowell_image composes its own picture, from fields of its own
}
#: ``{view: the controls of those sections that the page does not show on it}``.
NOT_THERE = {"statistics": {"responding"}, "gallery": {"responding"}, "array": {"cohort", "baseline_moving"},
             "extremes": {"cohort", "baseline_moving"}}
#: The page's own view under a picture that is not one: the pop-out shows what the Distribution view's window holds.
_VIEW_UNDER = {"gallery": "distribution"}
#: ``{what list_settings calls it: the view}``, and the request that makes each view, for a setting given to another.
KINDS = {"Nanowells": "distribution", "Nanowell test": "statistics", "Nanowell array": "array",
         "Nanowell extremes": "extremes", "Nanowell gallery": "gallery"}
REQUESTS = {"distribution": "draw_nanowells", "statistics": "test_nanowells",
            **{view: f'nanowell_view with view "{view}"' for view in ("array", "extremes", "gallery")}}
#: ``{view: {spec id: the field of the request that sets it}}``.
_WINDOW = {"display_range_value": "window_low and window_high"}
_COMMON = {"metric": "metric", "channel": "channel", "timepoint": "timepoint_h", "subset_choice": "rules"}
FIELDS: dict[str, dict[str, str]] = {
    "distribution": {**_COMMON, "axis": "axis", "dist_show": "style"},
    "statistics": {**_COMMON, "control": "control", "stats_unit": "compare", "stats_test": "test",
                   "rare_direction": "direction", "rare_strata": "stratify_by"},
    "array": {**_COMMON, "well": "well", "array_image_channel": "image_channel", "image_channel": "image_channel", **_WINDOW},
    "extremes": {**_COMMON, "well": "well", "image_channel": "image_channel", **_WINDOW},
    "gallery": {**_COMMON, "image_channel": "image_channel", "popout_source": "view", "popout_tps": "timepoints_h", **_WINDOW},
    "crops": {},
}
#: Controls that hold a value and that an agent is not given, with the reason it is told.
_WALK = "it is for the walk through timepoints that wait for an anchor, which a person sets by clicking on the image."
WITHHELD = {
    "qc_per_well": _WALK, "queue_per_well": _WALK, "qc_wells": _WALK,
    "popout_channels": "the gallery is of one image channel. nanowell_image shows a nanowell in several.",
    "goto": "it moves the page to one nanowell. nanowell_image shows nanowells by their addresses.",
}


# ── the stand-in for ctx ─────────────────────────────────────────────────────
class _OneFigure:
    """The page's widgets, of which a request has only the figure it is drawing: its Appearance settings are kept by name."""

    figure: Any = None

    def get_or_none(self, name: str) -> Any:
        return self.figure if name == "_nw_fig" else None


class _NoSaves:
    def schedule_save(self, *_what: Any) -> None:
        """The page is thrown away with the request."""


class _Said:
    """What the page's setters would have shown in the status bar: why a value came out other than it was given."""

    def __init__(self) -> None:
        self.said: list[str] = []

    def set_status(self, text: str, *_more: Any, **_kw: Any) -> None:
        self.said.append(str(text))


class _Features:
    """The app's services, with the quality filters' parameters replaced by the request's own copy."""

    def __init__(self, ctx) -> None:
        self._ctx = ctx
        self.qc = ctx.features.query("qc.get_params", ctx, default=None)

    def query(self, key: str, *args: Any, default: Any = None, **kw: Any) -> Any:
        return self.qc if key == "qc.get_params" else self._ctx.features.query(key, *args, default=default, **kw)

    def call(self, key: str, *args: Any, **_kw: Any) -> bool:
        if key != "qc.set_params_with_progress":
            raise AssertionError(f"a request's page has no use for {key}, which would act on the app")
        self.qc = args[1]
        return True


class _State:
    def __init__(self, state, page: NanowellState) -> None:
        self._state, self._page = state, page
        self.plot = copy.copy(state.plot)
        #: Its own, because reading a figure's Appearance settings makes an entry for the figure.
        self.export_prefs = copy.deepcopy(state.export_prefs)

    def feature_slice(self, name: str) -> Any:
        return self._page if name == "nanowell" else self._state.feature_slice(name)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._state, name)


class AskedPage:
    """``ctx`` for the page's own functions, over *st*."""

    #: What the brightness its pictures are drawn with is, in an answer's words (``_agent_look``).
    window_is = ""
    #: What the page says where it could not draw the metric it was saved with.
    metric_note = ""
    #: Whether the groups are the request's, not the ones the page shows.
    names_groups = True
    #: Whether the request asked to lift the base rules.
    lift_asked = False

    def __init__(self, ctx, st: NanowellState, about: str) -> None:
        #: What it is asked for: a key of :data:`SECTIONS`.
        self.about = about
        self._ctx, self.st = ctx, st
        self.state = _State(ctx.state, st)
        self.features = _Features(ctx)
        self.widgets, self.persistence, self.notify = _OneFigure(), _NoSaves(), _Said()

    def as_started(self) -> AskedPage:
        """Such a page as All-Well starts it, of the same data and groups, about the same things."""
        st = fresh_state(self.st.data, self.st.given_groups, self.about)
        for name in ("metric", "channel", "axis", "dist_style", "stats_test", "stats_unit", "well", "image_channel", "z_view"):
            setattr(st, name, getattr(self.st, name))           # what a request has fields for decides what can be set
        page = AskedPage(self._ctx, st, self.about)
        for name in decoration_specs.FIELDS:
            setattr(page.state.plot, name, "")
        return page

    def style(self, fig) -> None:
        """What the page does to a figure it has drawn: the Appearance settings saved for this view of it."""
        from review.core.plot_style import apply_export_style_to_current

        ctx = self          # the app's own functions take the request's page for their context
        apply_export_style_to_current(ctx, self.takes(fig))

    def takes(self, fig):
        """*fig* as the page's figure, showing this view, so that its saved Appearance settings are found."""
        from review.core.plot_style import mark_style_view, set_pref_scope

        ctx = self          # the app's own functions take the request's page for their context
        self.widgets.figure = fig
        set_pref_scope(ctx, fig, "" if self.st.view == "distribution" else self.st.view)
        mark_style_view(ctx, fig, self.st.view)
        return fig

    def __getattr__(self, name: str) -> Any:
        if name in ("window", "runtime"):
            raise AttributeError(f"a request's page has no {name}")
        return getattr(self._ctx, name)


# ── what no spec of the page describes ──────────────────────────────────────
EXCLUDED = ControlSpec(
    id="excluded_wells", kind=k.MULTI, label="Exclude wells", place=k.data("Wells"), bind="asked.excluded_wells",
    options=lambda s: [Option(w, w) for wells in s.st.given_groups.values() for w in wells], tooltip=ev.EXCLUDE_TIP)


class ExcludedStore:
    """**Exclude** is a button for the one well shown; an agent gives the wells left out as a list."""

    def __init__(self, page: AskedPage) -> None:
        self.ctx, self.st = page, page.st

    def read(self, _path: str) -> list[str]:
        return list(self.st.excluded_wells)

    def write(self, _path: str, wells) -> None:
        for well in nwc.active_wells(self.ctx):
            nwc.set_well_excluded(self.ctx, well, well in wells)


# ── the settings ─────────────────────────────────────────────────────────────
#: Settings that are a field of the request only when it uses that field: ``{the field: the spec}``. Otherwise the setting can
#: be given among the others, which can also take away what the dataset has saved.
OWN_IF_NAMED = {"first_timepoint_h": "baseline", "responding_above": "responding"}


def settings_of(page: AskedPage, named: Iterable[str] = ()) -> Settings:
    """What can be set on *page*'s view. *named*: the fields of :data:`OWN_IF_NAMED` that the request uses."""
    view = page.about
    fields = FIELDS[view] | {OWN_IF_NAMED[name]: name for name in named}
    return Settings(PAGE, lambda: sources_of(page), fields, WITHHELD)


def absent_from(about: str, spec: ControlSpec) -> str:
    """Why *spec* is no setting of what *about* names, or ``""``."""
    section = spec.place.section

    def is_of(view: str) -> bool:
        return spec.id in FIELDS[view] or (section in SECTIONS[view] and spec.id not in NOT_THERE.get(view, ()))

    if is_of(about):
        return ""
    of = [REQUESTS[view] for view in REQUESTS if is_of(view)]
    return f"it is a setting of {' and '.join(dict.fromkeys(of))}." if of else "it does not act on this figure."


def with_absent(source: Source, absent: Callable[[ControlSpec], str]) -> Source:
    return replace(source, absent=absent)


def sources_of(page: AskedPage) -> Iterator[Source]:
    store = controls.NanowellStore(page)

    def absent(spec: ControlSpec) -> str:
        return absent_from(page.about, spec)

    yield Source(lambda: controls.SPECS, store, absent=absent, why_hidden=lambda spec: _why_hidden(store, spec))
    yield Source(lambda: [*(layer_spec(*layer) for layer in tab_layers()), colour_spec()], store, absent=absent,
                 why_hidden=lambda _spec: "")
    yield Source(lambda: [drv.DISPLAY_RANGE], store, absent=absent)
    extra = ExcludedStore(page)
    yield Source(lambda: [EXCLUDED], extra, absent=absent)
    yield Source(decoration_specs.specs, decoration_specs.DecorationStore(page, lambda name, value: _decorate(page, name, value)),
                 absent=absent, why_hidden=lambda _spec: "this dataset has no sample variables. save_groups can add them.")


def _why_hidden(store: controls.NanowellStore, spec: ControlSpec) -> str:
    if store.ctx.about == "gallery" and spec.place.section == "Pop-out":
        return ("it is of the hexagon: set popout_layout to hex." if store.st.popout_layout != "hex" else
                "it is of the rows of crops: set popout_layout to rows.")
    if spec.place.section in _VALUES_OVER_TIME and store.per_nanowell:
        return controls.PER_NANOWELL_HAS_NO_TIME
    return ""


def _decorate(page: AskedPage, name: str, variable: str) -> None:
    setattr(page.state.plot, name, variable)
    decoration_specs.settle(page)


@dataclass
class InForce:
    """A request's settings on its page, and what the answer says of them."""

    page: AskedPage
    settings: Settings
    given: Mapping[str, Any]
    before: dict[str, Any]
    #: Each setting as All-Well starts it.
    fresh: dict[str, Any]
    #: Those of *given* without which the result is the same.
    idle: list[str] = field(default_factory=list)

    @classmethod
    def put(cls, page: AskedPage, given: Mapping[str, Any], named: Iterable[str] = ()) -> InForce:
        """Write *given* on *page*, or :class:`Refused` in the app's words."""
        settings = settings_of(page, named)
        made = cls(page, settings, given, settings.values(), settings_of(page.as_started(), named).values())
        settings.need_offered(given)
        try:
            settings.apply(given)
        except Refused as exc:
            # What the page itself said on the way, such as a centred window being made odd.
            said = [text for text in dict.fromkeys(page.notify.said) if text not in str(exc)]
            raise Refused(" ".join([str(exc), *said]), exc.available) from exc
        return made

    @property
    def defaults(self) -> dict[str, Any]:
        """Each setting as All-Well starts it."""
        qc = self.page.features.qc
        if qc is None:
            return self.fresh
        new = type(qc)(exclude_soft_nanowells=default_exclude_soft_nanowells(self.page.state.dataset.pipeline_info))
        rule = new.nanowell_focus_rule()
        return self.fresh | {"rim_focus": rule.enabled, "rim_pct": round(100 * rule.fraction)}

    def moved(self) -> list[str]:
        """The settings of the request that are other than they would have been without it."""
        now = self.settings.values()
        return [name for name in self.given if now.get(name) != self.before.get(name)]

    def find_idle(self, without: Callable[[dict], Any], made: Any) -> None:
        """Note each setting without which the result is *made* all the same. *without* makes the result of other settings."""
        for name in self.moved():
            try:
                same = without({n: v for n, v in self.given.items() if n != name}) == made
            except Refused:
                continue            # it is what makes the others possible
            if same:
                self.idle.append(name)

    def said(self) -> list[dict]:
        rows = self.settings.not_default(self.given, self.defaults, self.before)
        for row in rows:
            if row["name"] in self.idle:
                row["changed_nothing"] = True
        return rows


def _on(st: NanowellState, data, groups: dict[str, list[str]] | None, view: str) -> NanowellState:
    """*st* on *view* of *data*, drawing *groups* (``None``: those the page shows)."""
    st.view, st.data, st.given_groups = _VIEW_UNDER.get(view, view), data, groups
    if view == "gallery":
        st.popout_source = "window"
    return st


def fresh_state(data, groups: dict[str, list[str]] | None, view: str) -> NanowellState:
    """The page as All-Well starts it."""
    return _on(NanowellState(), data, groups, view)


def saved_state(ctx, data, groups: dict[str, list[str]] | None, view: str) -> NanowellState:
    """The page as the open dataset has it saved, which is as All-Well starts it for a dataset with nothing saved. The page
    of this process is only ever loaded from the dataset, never set, so no earlier request is in it."""
    st = NanowellState()
    st.apply_config(copy.deepcopy(ctx.state.feature_slice("nanowell").to_config()))
    return _on(st, data, groups, view)


def baseline_words(baseline: str) -> str | None:
    """What a baseline that is no timepoint is, in an answer's words; ``None`` for a timepoint or each well's earliest."""
    if baseline == EARLIEST or baseline_timepoint(baseline) is not None:
        return None
    return "each nanowell's own first timepoint at which it was measured"
