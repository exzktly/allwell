"""``agent.same_as_page``: whether an agent's figures and tests of the open dataset are the ones its own pages show.

Each kind of plot is asked for as an agent asks, with nothing named that need not be, and then its page is opened in the
same app as a person opens it. What is held against each other is every mark and word on the two figures and every number
read off them; of a test, its numbers. :func:`on`, :func:`differ` and :func:`asked_both` are how the suite does it on made-up
datasets (``tests/test_agent_is_the_page_app.py``), and the check a person runs on their own (``agent/check``).

Nothing is saved: the dataset is open under the worker's write suspension. It leaves the pages where it opened them, so it is
for a process that asks nothing else afterwards.
"""

from __future__ import annotations

import importlib
import io
from collections.abc import Callable
from contextlib import contextmanager

import numpy as np

from agent.protocol import CompareGroups, DrawPlot, Group, Refused, jsonable
from review.core.headless_session import settle
from review.domain.batch_models import BarGroup
from review.core import view_state_controller as view_state
from widgets.rc_lock import rc_overrides

from . import _other_tests, draw
from ._draw_groups import put_groups
from ._draw_values import READERS

#: The groups made for a dataset that has none, of this many wells each: enough for every test, few enough to be quick.
MADE_GROUPS, WELLS_EACH = ("first wells", "last wells"), 4


# ── what is on a figure ──────────────────────────────────────────────────────
def on(fig) -> list:
    """Every mark and word of *fig* as it is seen, and the axes they are on; not where on the paper an axes lies, which the size
    decides. A hidden page is not painted by itself, and labels are thinned and marks colored as a figure is."""
    from matplotlib.collections import Collection, QuadMesh
    from matplotlib.colors import to_hex
    from matplotlib.image import AxesImage
    from matplotlib.lines import Line2D
    from matplotlib.patches import Patch
    from matplotlib.text import Text

    def hexes(colours) -> list:
        return [to_hex(c, keep_alpha=True) for c in np.atleast_2d(colours)] if len(colours) else []

    def of(artist) -> object | None:
        if not artist.get_visible():
            return None
        if isinstance(artist, Line2D):
            return "line", _nums(artist.get_xydata()), to_hex(artist.get_color()), artist.get_marker()
        if isinstance(artist, Text):
            return ("text", " ".join(artist.get_text().split())) if artist.get_text().strip() else None
        if isinstance(artist, Patch):
            return ("patch", _nums(artist.get_path().vertices), to_hex(artist.get_facecolor(), keep_alpha=True),
                    None if artist.axes is None else _nums(_data_box(artist)))
        if isinstance(artist, AxesImage):
            return "image", _nums(artist.get_array()), _nums(artist.get_extent()), _nums(artist.get_clim())
        if isinstance(artist, Collection):
            grid = _nums(artist.get_array()) if isinstance(artist, QuadMesh) else None
            return ("collection", _nums(artist.get_offsets()), [_nums(p.vertices) for p in artist.get_paths()][:50],
                    hexes(artist.get_facecolor()), grid)
        return None

    for _until_it_settles in range(6):
        fig.canvas.draw()
    out = [found for a in fig.texts if (found := of(a))]
    for ax in fig.axes:
        marks = [found for a in (*ax.get_children(), *(ax.get_legend().get_texts() if ax.get_legend() else ()))
                 if (found := of(a))]
        out.append((*(" ".join(label.split()) for label in (ax.get_xlabel(), ax.get_ylabel())), _nums(ax.get_xlim()), _nums(ax.get_ylim()), ax.get_yscale(),
                    [t.get_text() for t in ax.get_xticklabels()], marks))
    return out


def _data_box(patch):
    corners = patch.get_patch_transform().transform(patch.get_path().vertices)
    return np.concatenate([corners.min(axis=0), corners.max(axis=0)])


def _nums(values):
    """To six digits, a mark of no value being ``None``."""
    array = np.ma.filled(np.ma.asarray(values, dtype=float), np.nan)
    return [None if np.isnan(v) else float(f"{v:.6g}") for v in array.ravel()]


def differ(agent: list, page: list) -> str:
    """Where the two first differ, or ``""``."""
    def walk(a, b, at):
        if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)) and len(a) == len(b):
            return next((said for i, (x, y) in enumerate(zip(a, b)) if (said := walk(x, y, [*at, i]))), "")
        return "" if a == b else f"at {at}: the agent has {str(a)[:400]}, the page {str(b)[:400]}"
    return walk(agent, page, [])


@contextmanager
def seen_at(module, name: str, look: Callable):
    """What *look* finds each time *module*'s *name* has run, with its arguments and its result."""
    real, found = getattr(module, name), []

    def spied(*args, **kwargs):
        got = real(*args, **kwargs)
        found.append(look(got, *args, **kwargs))
        return got

    setattr(module, name, spied)
    try:
        yield found
    finally:
        setattr(module, name, real)


# ── the plots ────────────────────────────────────────────────────────────────
def go_to(ctx, page: str) -> None:
    view_state._activate_tab(ctx, page)
    settle(ctx)


def same_as_page(ctx, params: dict) -> dict:
    """One comparison: *params* ``{"plot": kind}``, with ``"anonymous"``, a function of a text, for a picture too; or
    ``{"test": label, "channel": …, "timepoint_h": …}``. Answers ``same`` (``None``: nothing could be held against anything),
    ``says`` and what was compared."""
    if "plot" in params:
        return _plot(ctx, params["plot"], params.get("anonymous"))
    return _test(ctx, params["test"], params["channel"], params["timepoint_h"])


def groups_to_compare(ctx) -> dict:
    """Put groups on the plots where the dataset has none shown, and say which are there."""
    shown = [s for s in ctx.state.selection.selections if not s.get("hidden") and s.get("wells")]
    if shown:
        return {"made": False, "groups": [{"name": s.get("name"), "wells": list(s["wells"])} for s in shown]}
    wells = sorted(ctx.state.dataset.well_paths)
    if len(wells) < 2:
        made = [(MADE_GROUPS[0], wells)]
    else:
        each = min(len(wells) // 2, WELLS_EACH)
        made = [(MADE_GROUPS[0], wells[:each]), (MADE_GROUPS[1], wells[-each:])]
    put_groups(ctx, made)
    return {"made": True, "groups": [{"name": name, "wells": of} for name, of in made]}


def _plot(ctx, kind: str, anonymous: Callable[[str], str] | None) -> dict:
    with seen_at(draw, "_picture", lambda _png, ctx, params: on(draw._card(ctx, params.kind).figure)) as figures:
        try:
            drawn, refused = ctx.features.query("agent.draw_plot", ctx, DrawPlot(kind=kind))["drawn"], ""
        except Refused as why:
            drawn, refused = None, str(why)
    # As somebody comes to the page, from another one: a page reads the timepoints it offers when it is come to.
    go_to(ctx, next(leaf for leaf in ctx.features.sub_leaves("Plotting") if leaf != kind))
    go_to(ctx, kind)
    shown, card = READERS[kind](ctx), draw._card(ctx, kind)
    if refused:
        said = shown.empty or draw._nothing_shown(ctx, kind)
        empty = bool(said) and not any(row.get("value") for row in shown.values)
        return {"same": None if empty and said in refused else False, "says": (
            f"Neither the page nor the agent draws it: {refused}" if empty and said in refused else
            f"The agent refused what the page shows: {refused}")}
    apart = differ(figures.pop(), on(card.figure))
    values = jsonable(shown.values)
    if drawn["values"] != values:
        apart = f"other values {differ(drawn['values'], values)}; {apart}"
    out = {"same": not apart, "says": apart or "The same marks, words and values.", "values_compared": len(values)}
    if anonymous is not None:
        out["png"] = picture_without_names(card.figure, anonymous)
    return out


def picture_without_names(fig, anonymous: Callable[[str], str]) -> bytes:
    """*fig* as PNG with every text on it as *anonymous* writes it. The figure is not put back."""
    from matplotlib.text import Text
    from matplotlib.ticker import FixedFormatter, FixedLocator

    fig.canvas.draw()
    for ax in fig.axes:
        for axis in (ax.xaxis, ax.yaxis):
            labels = [label.get_text() for label in axis.get_ticklabels()]
            told = [anonymous(label) for label in labels]
            if told != labels:
                axis.set_major_locator(FixedLocator(list(axis.get_ticklocs())))
                axis.set_major_formatter(FixedFormatter(told))
    for text in fig.findobj(Text):
        text.set_text(anonymous(text.get_text()))
    out = io.BytesIO()
    with rc_overrides():        # a setting another figure's save has changed would reach this one
        fig.savefig(out, format="png", dpi=100, facecolor=fig.get_facecolor())
    return out.getvalue()


# ── the tests of the Statistics page ─────────────────────────────────────────
def _stats_page():
    return importlib.import_module("review.features.stats.controller")


def asked_both(ctx, ask: Callable, asked: CompareGroups, of_wells: dict[str, list[str]], page: dict) -> tuple[dict, list, list, str]:
    """*asked* answered for an agent by *ask*, and the same by the page's *Run test* with *page*'s other settings on it: the
    answer, what the engine gave the agent, what it gave the page, and the page's report."""
    stats_page = _stats_page()
    with seen_at(_other_tests, "_run", lambda got, *_a, **_k: got) as agents:
        got = ask("agent.compare_groups", asked)
    with seen_at(stats_page, "other_test", lambda got, *_a, **_k: got) as pages:
        stats = ctx.state.feature_slice("stats")
        stats.set_groups([BarGroup(n, solo_wells=list(w)) for n, w in of_wells.items()])
        stats_page.stats_update_tp_menu(ctx)
        stats.timepoint, stats.test, stats.statistic = f"{asked.timepoint_h:.4g}", asked.test, "Mean (above threshold)"
        stats.channel = next(o for o in stats_page.channel_options(ctx)
                             if ctx.state.channel.label_to_channel_key.get(o, o).lower() == asked.channel)
        for name, value in page.items():
            setattr(stats, name, value)
        stats.runs.clear()
        ctx.widgets.get("_stats_run_btn").click()
    return got, agents, pages, ctx.widgets.get("_stats_result_text").toPlainText()


def pairs_of(ctx, got: dict) -> tuple[list, list]:
    """The agent's pairs and the page's latest run's: who, p and the adjusted p."""
    latest = ctx.state.feature_slice("stats").latest_run()
    return ([(r["a"], r["b"], r["p"], r["p_adjusted"]) for r in got["comparisons"]],
            [(r["a"], r["b"], r["p"], r["p_adj"] if r["p_adj_applied"] else None) for r in latest])


def _test(ctx, label: str, channel: str, hours: float) -> dict:
    spec = _stats_page().test_spec(label)
    if set(spec["needs"]) - {"control"}:
        return {"same": None, "says": "It needs sample variables of a certain make, and was not tried."}
    groups = {g["name"]: g["wells"] for g in groups_to_compare(ctx)["groups"]}
    if spec["kind"] == "ks":
        firsts = [(name, wells[:1]) for name, wells in groups.items()][:2]
        groups = dict(firsts)
    settings = {"control": next(iter(groups))} if "control" in spec["needs"] else {}
    unit = "field" if ctx.state.plot.use_fov_replicates else "well"
    asked = CompareGroups(groups=[Group(n, w) for n, w in groups.items()], channel=channel, timepoint_h=hours, test=label,
                          replicate_unit=unit, settings=settings)
    go_to(ctx, "Statistics")

    def ask(service, params):
        return ctx.features.query(service, ctx, params)

    try:
        got, agents, pages, report = asked_both(ctx, ask, asked, groups, settings)
    except Refused as why:
        return {"same": None, "says": f"The agent did not run it, so there is nothing to hold against the page: {why}"}
    if spec["kind"] in ("pairwise", "ks"):
        mine, theirs = pairs_of(ctx, got)
        whole = mine == theirs and bool(mine) and all(r["in_words"].split("   ")[0] in report for r in got["comparisons"])
    else:
        mine, theirs = repr(agents), repr(pages)        # as text, since a number that was not computed is not itself
        whole = mine == theirs and len(pages) == 1
    return {"same": whole, "says": "The same numbers." if whole else f"The agent has {mine}, the page {theirs}",
            "p_values": [c.get("p") for c in got.get("comparisons") or []]}
