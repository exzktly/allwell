"""A figure of the Multivariate or the Spatial page, drawn for a request by the page's own code.

Neither page has a saved plot that draws it again, so a request is described on the page itself: :func:`page_figure` holds
the app's state, starts the page as All-Well does, puts the groups and the request's fields there, and puts everything back
however the request ends. :meth:`PageFigure.draw` then sets the request's ``settings`` through the page's own controls and
has the page compute and draw. What was drawn is read back by the module of each page (``draw_multivariate``,
``draw_spatial``), which refuses a figure that is not the one asked for.
"""

from __future__ import annotations

import base64
import copy
import io
import time
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field, fields
from importlib import import_module
from typing import Any

from matplotlib import rcParams

from agent.protocol import CellRules, Group, ListSettings, Refused, jsonable, need
from agent.settings import REQUEST, Settings, Source
from domain.tp_match import tp_close
from review.core.lazy import lazy
from review.core.timepoint_sync import plottable_timepoints
from review.domain.plot_members import plot_replicate_sets
from review.domain.state_defaults import restore_defaults
from review.domain.time_rescale import rescale_for, stated, why_not_a_filename_hour
from util.timepoint import hours_label
from widgets.rc_lock import rc_overrides

from ._cell_rules import for_this_request
from ._draw_filters import that_count
from ._draw_groups import put_groups
from ._draw_params import _check_groups, check_dpi
from ._draw_state import held_view, make_neutral
from ._figures import _in_words, keep
from ._settings_pages import WITHHELD, _style_source
from .state import DrawnFigure

_saved_gates = lazy("review.features.saved_plots.collect", "_capture_gating_block")

#: What a request is drawn at: a desk window's room. A page never shown has less, where names of groups give way to each other,
#: and one that was shown has whatever the person's window left it, so the same request would draw differently.
SIZE_INCHES = (11.0, 7.0)

#: Longer than this and the figure is not drawn again to see which settings changed nothing on it.
RECHECK_SECONDS = 40.0
#: The parts of ``cells`` that say which cells are ON, which nothing on these pages is by.
_SAYS_WHICH_ARE_ON = ("on_cutoffs", "spot_cutoffs", "spot_cutoffs_3d", "gates_to_be_on")

NOT_INDEPENDENT = ("Each cell is measured on its own here, and cells of one well are not independent samples: a well is one sample, "
                   "however many cells it has. Compare the wells' values. Nothing on this page tests a difference.")
ONE_WELL_A_GROUP = ("Each group has one well here, so nothing says whether the groups differ more than two wells treated alike "
                    "would.")


@dataclass(frozen=True)
class About:
    """What one page is made of."""

    kind: str
    #: Its state slice, and the prefix its widgets are registered under.
    slice: str
    prefix: str
    #: The key of its Appearance panel (``export/style.py``).
    style: str
    controls: str
    store: str
    recompute: Callable[[Any], None]
    #: Draws again what the page last computed.
    render: Callable[[Any], None]
    refresh_inputs: Callable[[Any], None]
    #: ``{spec id: the request's field}``.
    fields: Mapping[str, str]
    #: Puts what is saved for the page on its state, as showing the page the first time does.
    load: Callable[[Any], None]
    #: Why a control the page hides is hidden, and why one it shows is of no use: ``(state, spec) -> words``.
    why_hidden: Callable[[Any, Any], str]
    no_use: Callable[[Any, Any], str] = lambda _st, _spec: ""


@dataclass
class PageFigure:
    """The page with a request on it."""

    ctx: Any
    about: About
    #: The page as the app shows it for this dataset, which a request begins from (``_as_it_is``).
    shown: dict[str, dict[str, Any]]
    groups: list[tuple[str, list[str]]] = field(default_factory=list)
    #: Puts the request's own fields on the page's state.
    put: Callable[[Any], None] = lambda _st: None
    #: Refuses, from the page's state with every setting on it, what would take too long to compute.
    allow: Callable[[Any], None] = lambda _st: None
    #: The fields the request left to the page.
    from_the_page: list[str] = field(default_factory=list)
    #: What each setting reads in a page nobody has set anything on, and what it reads with none of the request's.
    defaults: dict[str, Any] = field(default_factory=dict)
    before: dict[str, Any] = field(default_factory=dict)
    given: Mapping[str, Any] = field(default_factory=dict)
    idle: list[str] = field(default_factory=list)
    not_rechecked: list[str] = field(default_factory=list)

    @property
    def state(self):
        return self.ctx.state.feature_slice(self.about.slice)

    @property
    def figure(self):
        return self.ctx.widgets.get(f"{self.about.prefix}_fig")

    @property
    def card(self):
        return self.ctx.widgets.get(f"{self.about.prefix}_card")

    @property
    def store(self):
        return self.ctx.widgets.get(f"{self.about.prefix}_binder").store

    @property
    def settings(self) -> Settings:
        return Settings(self.about.kind, self._sources, self.about.fields, WITHHELD)

    def _sources(self) -> Iterator[Source]:
        controls = import_module(self.about.controls)
        yield Source(lambda: controls.SPECS, self.store, why_hidden=lambda spec: self.about.why_hidden(self.state, spec),
                     no_use=lambda spec: self.about.no_use(self.state, spec))
        yield _style_source(self.ctx, self.about.style)

    def start(self) -> None:
        """The page as the app shows it for this dataset, with the request's fields and none of its settings; nothing is drawn."""
        _put_back(self.ctx, self.about, self.shown)
        self.about.refresh_inputs(self.ctx)
        self.put(self.state)

    def _read_defaults(self) -> dict[str, Any]:
        """What each setting of the figure drawn last would read had nobody set anything. Telling the page's Appearance panel so styles the
        figure that way too, so the caller draws it again."""
        with self.quiet():
            make_neutral(self.ctx)
            chosen = set(self.state.to_config())
            restore_defaults(self.state, keep=frozenset(f.name for f in fields(self.state) if f.name not in chosen))     # what it computed stays
            self.about.refresh_inputs(self.ctx)
            self.put(self.state)
            defaults = self.settings.values()
            self.start()
        return defaults

    def compute(self) -> None:
        self._level()
        self.about.recompute(self.ctx)

    def _level(self) -> None:
        """The margins as a new figure has them. A cleared one keeps the last layout's, which the next starts from: a map's limits follow
        them, so the same request would draw differently the second time."""
        self.figure.subplots_adjust(**{side: rcParams[f"figure.subplot.{side}"] for side in ("left", "right", "bottom", "top", "wspace", "hspace")})

    @contextmanager
    def quiet(self) -> Iterator[None]:
        """The page computes at each write; several are made before one computation by leaving it no canvas meanwhile."""
        name = f"{self.about.prefix}_canvas"
        canvas = self.ctx.widgets.get(name)
        self.ctx.widgets.register(name, None)
        try:
            yield
        finally:
            self.ctx.widgets.register(name, canvas)

    def lay(self, given: Mapping[str, Any]) -> None:
        with self.quiet():
            self.start()
            self.settings.apply(given)

    def draw(self, given: Mapping[str, Any], *, find_idle: bool = True) -> None:
        """The figure with the settings *given*. Drawn without them first: what can be set is read off that figure."""
        with self.quiet():
            self.start()
        self.allow(self.state)
        self.compute()
        self.before, self.given = self.settings.values(), given
        self.defaults = self._read_defaults()
        if not given:
            self._level()
            self.about.render(self.ctx)
            return
        self.settings.need_offered(given)
        with self.quiet():
            self.settings.apply(given)
        self.allow(self.state)
        began = time.monotonic()
        self.compute()
        self.settings.need_held(given)
        if find_idle:
            self.png(60)
            self._find_idle(time.monotonic() - began)

    def _find_idle(self, seconds: float) -> None:
        """Which of the settings given the figure, made in so many *seconds*, is the same without."""
        now = self.settings.values()
        moved = [n for n in self.given if isinstance(self.given[n], dict) or now.get(n) != self.before.get(n)]
        if seconds * (len(moved) + 2) > RECHECK_SECONDS:
            self.not_rechecked = moved
            return

        def drawn_with(given: Mapping[str, Any]) -> bytes:
            self.lay(given)
            self.compute()
            return self.png(60)

        # Every one of them is laid out from the same start, this one too: the axes a control was written over leave their mark on the next.
        made = drawn_with(self.given) if moved else b""
        for name in moved:
            try:
                without = drawn_with({n: v for n, v in self.given.items() if n != name})
            except Refused:
                continue            # it is what makes another possible
            if without == made:
                self.idle.append(name)
        if moved:
            self.lay(self.given)
            self.compute()

    def settings_said(self) -> list[dict]:
        rows = self.settings.not_default(self.given, self.defaults, self.before)
        for row in rows:
            if row["name"] in self.idle:
                row["changed_nothing"] = True
            if row["name"] in self.not_rechecked:
                row["not_checked"] = "Whether the figure is the same without it was not checked: drawing it takes long."
        return rows

    def listed(self, group: str | None, given: Mapping[str, Any]) -> dict:
        """What ``list_settings`` answers of the page as it stands."""
        self.draw(given, find_idle=False)
        return jsonable(self.settings.listed(group, self.defaults) | {"settings_in_force": self.settings_said()})

    def png(self, dpi: int) -> bytes:
        return self._saved("png", dpi)

    def _saved(self, format_: str, dpi: int) -> bytes:
        buf = io.BytesIO()
        with self.card._publication_capture(), rc_overrides({"svg.fonttype": "none"}):
            self.figure.savefig(buf, format=format_, dpi=dpi, bbox_inches="tight", facecolor=self.figure.get_facecolor())
        return buf.getvalue()

    def answer(self, dpi: int, drawn: dict, said: list[str]) -> dict:
        """The answer of the figure as it is now. *said* are the caption's sentences about what is on it."""
        drawn["settings_in_force"] = self.settings_said()
        figure = DrawnFigure(tab=self.about.kind, png=self.png(300), svg=self._saved("svg", 100), caption=_caption(drawn, said))
        return jsonable({"png": base64.b64encode(self.png(dpi)).decode("ascii"), "drawn": drawn,
                         "figure_id": keep(self.ctx, figure, drawn)})


@contextmanager
def page_figure(ctx, about: About, params, groups: list[Group]) -> Iterator[PageFigure]:
    """*about*'s page with *groups* on it, until the block ends; with none, with what the app has on it. The caller says what else it
    puts there (``put``) and what is too much (``allow``) before it draws."""
    _need_counting_rules(params.cells, about.kind)
    with for_this_request(ctx, params.cells, []), held_view(ctx, about.kind), _held_page(ctx, about):
        about.load(ctx)
        about.refresh_inputs(ctx)
        if groups:
            put_groups(ctx, [(g.name, list(g.wells)) for g in groups])
            ctx.state.plot.group_by_variable = ""           # the groups are the request's, not a variable's values
        yield PageFigure(ctx, about, _as_it_is(ctx, about))


def _held(ctx, about: About) -> dict[str, tuple[Any, list[str]]]:
    """What a setting of the page is written on."""
    page = ctx.state.feature_slice(about.slice)
    return {"page": (page, list(page.to_config())),
            **{name: (part, [f.name for f in fields(part)])
               for name, part in (("plot", ctx.state.plot), ("export_prefs", ctx.state.export_prefs))}}


def _as_it_is(ctx, about: About) -> dict[str, dict[str, Any]]:
    return {name: {f: copy.deepcopy(getattr(part, f)) for f in names} for name, (part, names) in _held(ctx, about).items()}


def _put_back(ctx, about: About, kept: dict[str, dict[str, Any]]) -> None:
    for name, (part, names) in _held(ctx, about).items():
        for f in names:
            setattr(part, f, copy.deepcopy(kept[name][f]))


@contextmanager
def _held_page(ctx, about: About) -> Iterator[None]:
    slice_ = ctx.state.feature_slice(about.slice)
    config = set(slice_.to_config())
    # What it last computed can be the size of the dataset, and is replaced rather than changed.
    kept = {f.name: copy.deepcopy(value) if f.name in config else value
            for f in fields(slice_) for value in [getattr(slice_, f.name)]}
    fig = None
    try:
        # Built and not shown: showing it would compute what is saved for it before the request is known.
        if ctx.widgets.get_or_none(f"{about.prefix}_fig") is None:
            ctx.runtime.centre.build_pending(about.kind)
        fig = ctx.widgets.get(f"{about.prefix}_fig")
        size = tuple(fig.get_size_inches())
        fig.set_size_inches(*SIZE_INCHES, forward=False)
        yield
    finally:
        for name, value in kept.items():
            setattr(slice_, name, value)
        binder = ctx.widgets.get_or_none(f"{about.prefix}_binder")
        if fig is not None:
            fig.clear()             # its cells are the request's
            fig.set_size_inches(*size, forward=False)
        if binder is not None:
            binder.refresh()


# ── checking a request ─────────────────────────────────────────────────────

def _need_counting_rules(cells: CellRules | None, kind: str) -> None:
    if used := [name for name in _SAYS_WHICH_ARE_ON if cells is not None and getattr(cells, name) not in (None, {})]:
        raise Refused(f"{' and '.join(used)} in cells changes nothing on the {kind} page: no number there is by whether a cell is "
                      "ON. Which cells count is inclusion_floors, gates_to_count, fields and quality.",
                      ["inclusion_floors", "gates_to_count", "fields", "quality"])


def view_to_list(params: ListSettings, views: Iterable[str]) -> tuple[str | None, dict]:
    """The view whose settings are listed, which is given as a setting named ``view``, and the settings beside it; ``None`` is the page's."""
    if params.channel is not None:
        raise Refused(f"{params.kind} does not depend on a channel. Leave it out.")
    offered = list(views)
    given = dict(params.settings)
    return need(given.pop("view"), offered, "view") if "view" in given else None, given


#: Said with a page's list: what it offers depends on the view.
VIEW_NOTE = ('What can be set depends on the view. To list another one, give settings as {"view": its name}. A '
             "request takes view as a field.")


def a_few_wells(ctx, usable: Iterable[str]) -> list[Group]:
    """The dataset's groups by a well each, to list what a page offers without drawing the whole plate."""
    left = sorted(usable)
    groups = [Group(rset.name, here[:1]) for rset in plot_replicate_sets(ctx) if (here := [w for w in rset.wells if w in left])]
    return groups[:12] or [Group(w, [w]) for w in left[:1]]


def need_page(ctx, kind: str) -> None:
    if ctx.features.get(kind) is None:
        raise Refused(f"This build of All-Well has no {kind} page.")


def check_groups(ctx, params) -> None:
    """The groups named and the resolution, or :class:`Refused`."""
    check_dpi(params.dpi)
    _check_groups(params.groups)
    wells = sorted(ctx.state.dataset.well_paths or {})
    for group in params.groups:
        for well in group.wells:
            need(well, wells, f"well in group {group.name!r}")


def the_timepoint(ctx, asked: float | None) -> float | None:
    """*asked* as the dataset spells it, or :class:`Refused`; ``None`` stays."""
    offered = plottable_timepoints(ctx)
    if not offered:
        raise Refused("This dataset has no timepoints, so there is nothing to draw.", [])
    if asked is None:
        return None
    hit = next((t for t in offered if tp_close(t, asked)), None)
    if hit is None:
        if why := why_not_a_filename_hour(asked, offered, rescale_for(ctx.state.plot)):
            raise Refused(why, list(offered))
        need(asked, offered, "timepoint")
    return hit


# ── the parts every answer has ─────────────────────────────────────────────

def common(page: PageFigure, view: str, timepoints: list[float], *, prints_corrected: bool = False) -> dict:
    ctx = page.ctx
    correction = stated(timepoints, rescale_for(ctx.state.plot))
    if correction is not None:
        correction["figure_prints"] = "corrected_h" if prints_corrected else "timepoint_h"
    notes = [NOT_INDEPENDENT]
    if len(page.groups) > 1 and all(len(wells) == 1 for _name, wells in page.groups):
        notes.append(ONE_WELL_A_GROUP)
    return {"kind": page.about.kind, "view": view, "timepoints_h": timepoints, "time_correction": correction,
            "groups": [{"name": name, "wells": wells} for name, wells in page.groups],
            "sample_is": "well", "notes": notes, "as_the_page_has_it": page.from_the_page,
            "cells_counted": that_count(ctx, _saved_gates(ctx))}


def over_wells(values: list[float | None]) -> dict:
    """A group's own number: over the values of its wells, each once."""
    import numpy as np

    have = [v for v in values if v is not None and np.isfinite(v)]
    return {"wells": len(have), "mean_of_wells": float(np.mean(have)) if have else None,
            "sd_between_wells": float(np.std(have, ddof=1)) if len(have) > 1 else None}


def message_on(fig) -> str:
    """What the page says in place of its figure, or ``""``."""
    axes = [ax for ax in fig.axes if not getattr(ax, "_aw_colorbar", False)]
    return said_on(axes[0]) if len(axes) == 1 else ""


def said_on(ax) -> str:
    """The message a panel holds in place of a plot, or ``""``."""
    if ax.axison:
        return ""
    return " ".join(" ".join(text.get_text().split()) for text in ax.texts if text.get_text().strip()) or "It is empty."


def _caption(drawn: dict, said: list[str]) -> str:
    when = drawn["time_correction"]
    hours = ", ".join(map(hours_label, drawn["timepoints_h"]))
    if when is not None:
        hours += f" in the file names ({when['in_words']})"
    named = [f"{g['name']} ({', '.join(g['wells'])})" for g in drawn["groups"]]
    parts = [f"{drawn['kind']}: {drawn['view']}, at {hours}, groups {'; '.join(named)}", *said, *drawn["cells_counted"]["in_words"],
             *drawn["cells_counted"]["other_exclusions"]]
    if used := [f"{row['label']} {row.get('reads') or _in_words(row['value'])}" for row in drawn["settings_in_force"]
                if row["from"] == REQUEST and not row.get("changed_nothing")]:
        parts.append(f"Set for this figure: {', '.join(used)}")
    return " ".join(p if p.endswith(".") else f"{p}." for p in parts)


__all__ = ["VIEW_NOTE", "About", "PageFigure", "a_few_wells", "check_groups", "common", "message_on", "need_page", "over_wells", "page_figure", "said_on",
           "the_timepoint", "view_to_list"]
