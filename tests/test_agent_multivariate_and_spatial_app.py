"""``draw_multivariate`` and ``draw_spatial`` on a real app: what they leave of a person's own pages, and what is too much for a
request. What the views answer is in ``tests/test_agent_multivariate_and_spatial.py``. One app for everything.
"""

from __future__ import annotations

import base64
import copy
import io
import shutil
from dataclasses import fields

import numpy as np
import pytest
from PIL import Image

from agent.protocol import DrawMultivariate, DrawPlot, DrawSpatial, Group, ListSettings, Refused
from tests import _planted_cells as planted
from tests._agent_worker import AgentProcess
from tests.test_agent_draw_plot_app import _assert_same, _files, _let_saves_run_out, _live
from review.core.selection_controller import sel_add

GROUPS = [Group("drug", ["B02", "B01"]), Group("control", ["A02", "A01"])]
AT = 24.0
SHAPE = ["shape_area", "shape_eccentricity"]


def _pages(ctx):
    """The two pages' own state, what they last computed by identity."""
    out = {}
    for name in ("multivariate", "spatial"):
        state = ctx.state.feature_slice(name)
        saved = set(state.to_config())
        for f in fields(state):
            value = getattr(state, f.name)
            out[f"{name}.{f.name}"] = copy.deepcopy(value) if f.name in saved else (id(value) if isinstance(value, dict) else repr(value))
    return out


@pytest.mark.timeout(300)
def test_a_persons_pages_are_as_they_were_and_too_much_is_refused(viewer_app, tmp_path, monkeypatch):
    from review.core.tab_controller import current_centre_tab
    from review.features.agent import _page_figure, draw_multivariate, draw_spatial
    from review.features.spatial import controller as spatial_controller

    data = planted.build(tmp_path / "data")
    ctx = viewer_app._ctx
    viewer_app._load_path(data)

    def ask(method, params):
        return ctx.features.query(f"agent.{method}", ctx, params)

    def multivariate(**params):
        return ask("draw_multivariate", DrawMultivariate(**{"features": SHAPE, "groups": GROUPS, "view": "Dimension reduction", "timepoint_h": AT, **params}))["drawn"]

    def spatial(**params):
        return ask("draw_spatial", DrawSpatial(**{"groups": GROUPS, "view": "Nearest neighbour", "timepoint_h": AT, **params}))["drawn"]

    def refused(call, said, **params):
        with pytest.raises(Refused, match=said):
            call(**params)

    refused(multivariate, "The dataset has no group or selected well; name groups.", groups=[])

    # A page a person has used: its own choices, saved, with a figure on it, and another page in front.
    sel_add(ctx, name="kept", wells=["A01"], replicates=None, source="user", make_current=True)
    ctx.window._notebook.setCurrentByName("Multivariate")
    from review.features.multivariate import controller as mv

    mv.mv_set_features(ctx, ["gfp_mean_intensity", "mcherry_mean_intensity"])
    mv.mv_set_mode(ctx, "dimred")
    mv.mv_set_standardize(ctx, False)
    mv.mv_set_color_by(ctx, "well")
    ctx.window._notebook.setCurrentByName("Plotting")
    # draw_plot moves the Plotting page to the plot it drew, which is not what is asked here.
    bars = DrawPlot(kind="Bar Plots", channel="gfp", groups=GROUPS, timepoints_h=[AT])
    ask("draw_plot", bars)
    front = current_centre_tab(ctx)
    assert front not in ("Multivariate", "Spatial")
    figure = ctx.widgets.get("_mv_fig")
    figure.set_size_inches(4.0, 3.0, forward=False)             # a small window
    _let_saves_run_out()
    before, pages, files = _live(ctx), _pages(ctx), _files(data)

    def controls():
        return {b.spec.id: b.adapter.value() for b in ctx.widgets.get("_mv_binder").controls()}

    shown = controls()
    assert shown["color_by"] == "well"
    plot = ask("draw_plot", bars)["drawn"]
    assert current_centre_tab(ctx) == front

    answer = ask("draw_multivariate", DrawMultivariate(features=SHAPE, groups=GROUPS, view="Dimension reduction", timepoint_h=AT))
    drawn = answer["drawn"]
    assert current_centre_tab(ctx) == front
    # The person's window does not decide the picture, and is as it was.
    width, height = Image.open(io.BytesIO(base64.b64decode(answer["png"]))).size
    assert width > 700 and height > 450 and tuple(figure.get_size_inches()) == (4.0, 3.0)
    # What the person chose is in it, and it is said whose choice it was.
    assert drawn["standardized"] is False and drawn["coloured_by"] == "well"
    assert [(s["name"], s["value"], s["default"], s["from"]) for s in drawn["settings_in_force"]] == [
        ("color_by", "well", "group", "the dataset"), ("standardize", False, True, "the dataset")]
    assert spatial(view="Colony size", settings={"eps": 5.0})["wells"][0]["joined_within"] == 100.0
    refused(multivariate, "cluster_count", settings={"cluster_count": 9})
    ask("list_settings", ListSettings(kind="Spatial"))
    ask("list_settings", ListSettings(kind="Multivariate", settings={"view": "Clustering", "cluster_count": 7}))
    # With no groups named, the dataset's own.
    assert [g["name"] for g in multivariate(groups=[], settings={"color_by": "group"})["groups"]] == ["kept"]

    _let_saves_run_out()
    _assert_same(ctx, before)
    assert _pages(ctx) == pages and _files(data) == files
    assert ask("draw_plot", bars)["drawn"] == plot
    assert current_centre_tab(ctx) == front
    # The controls of the pages show the person's choices again.
    assert controls() == shown

    # The page draws so many wells at a time; the rest are named, and their group says it is not whole.
    with monkeypatch.context() as patch:
        patch.setattr(spatial_controller, "_MAX_FRAME_PANELS", 3)
        drawn = spatial()
    assert drawn["wells_not_drawn"] == [{"well": "B02", "why": "The page draws 3 wells at a time. Ask for this one in another request."}]
    assert [(g["group"], g["wells_drawn"], g["wells_asked"]) for g in drawn["groups_are"]] == [("drug", 1, 2), ("control", 2, 2)]

    # Too much for a request, said before it is computed.
    for module, limit, value, call, params, said in (
            (draw_multivariate, "MAX_CELLS", 100, multivariate, {}, "about 112 cells at that timepoint, and at most 100 can be drawn in one"),
            (draw_multivariate, "MAX_CELLS", 200, multivariate, {"timepoint_h": None, "all_timepoints": True}, "about 224 cells, .* or one timepoint."),
            (draw_multivariate, "MAX_PAIRED", 100, multivariate, {"view": "Correlation", "settings": {"corr_view": "splom"}}, "as pair plots"),
            (draw_spatial, "MAX_CELLS", 100, spatial, {}, "about 112 cells at that timepoint"),
            (draw_spatial, "MAX_CELLS", 200, spatial, {"view": "Summary", "timepoint_h": None}, "about 224 cells, "),
            (draw_spatial, "MAX_PAIRS", 1000, spatial, {"view": "Ripley"}, "have 1.8 times as many pairs"),
            (draw_spatial, "MAX_LINKED", 18, spatial, {"view": "Colony size", "settings": {"method": "single_linkage"}},
             "A field of A01 has 19 cells, and single-linkage can take at most 18"),
            (draw_spatial, "MAX_COLONIES", 11, spatial, {"view": "Colony map"}, "make 12 colonies, and at most 11")):
        with monkeypatch.context() as patch:
            patch.setattr(module, limit, value)
            refused(call, said, **params)
    # At the limit, or where the limit is not about the view, it is drawn.
    for module, limit, value, call, params in (
            (draw_multivariate, "MAX_PAIRED", 1, multivariate, {"view": "Correlation"}), (draw_spatial, "MAX_LINKED", 1, spatial, {}),
            (draw_spatial, "MAX_PAIRS", 1, spatial, {}), (draw_spatial, "MAX_COLONIES", 12, spatial, {"view": "Colony map"}),
            (draw_spatial, "MAX_COLONIES", 1, spatial, {"view": "Colony size"})):
        with monkeypatch.context() as patch:
            patch.setattr(module, limit, value)
            assert call(**params)["wells" if module is draw_spatial or "view" not in params else "pairs"]

    # A figure slow to draw is not drawn again for each setting, and the answer says what was not looked at.
    with monkeypatch.context() as patch:
        patch.setattr(_page_figure, "RECHECK_SECONDS", 0.0)
        row = multivariate(settings={"color_by": "timepoint"})["settings_in_force"][0]
    assert row["not_checked"].startswith("Whether the figure is the same without it was not checked")

    # A figure of other cells than were asked for is refused.
    from review.features.multivariate import collect

    with monkeypatch.context() as patch:
        real = collect.collect_feature_matrix

        def another(ctx, **asked):
            found = real(ctx, **asked)
            found["group"][:] = "drug"
            return found
        patch.setattr(mv, "collect_feature_matrix", another)
        refused(multivariate, "The app drew other groups")
    with monkeypatch.context() as patch:
        real_payload = spatial_controller._compute_frame_payload
        patch.setattr(spatial_controller, "_compute_frame_payload", lambda *a: {**real_payload(*a), "timepoint": 0.0})
        refused(spatial, "The app drew something else: A01 at 0 h")


_LOOK = ("title", "x label", "y label", "size of tick labels", "points", "images", "bars")


def _look(fig):
    """What a figure shows, but for what depends on how large it is drawn."""
    panels = [ax for ax in fig.axes if not getattr(ax, "_aw_colorbar", False)]
    return [(ax.get_title() or ax.get_title(loc="left"), ax.get_xlabel(), ax.get_ylabel(), [t.get_fontsize() for t in ax.get_xticklabels()[:1]],
             [(np.ma.getdata(c.get_offsets()).tolist(), c.get_facecolors().tolist()) for c in ax.collections],
             [np.ma.filled(image.get_array().astype(float), -9.0).tolist() for image in ax.images],
             [(b.get_x(), b.get_height(), b.get_facecolor()) for b in ax.patches if hasattr(b, "get_height")]) for ax in panels]


@pytest.mark.timeout(300)
def test_with_nothing_asked_for_the_figure_is_the_pages_own(viewer_app, tmp_path, monkeypatch):
    """Ruling R17, on a dataset with settings saved that are not the defaults: the page as a person opens it, and the request."""
    from review.features.agent import _page_figure
    from review.features.multivariate import controller as mv
    from review.features.spatial import controller as sp

    data = planted.build(tmp_path / "data")
    ctx = viewer_app._ctx
    viewer_app._load_path(data)
    notebook = ctx.window._notebook
    for name, wells in (("drug", ["B02", "B01"]), ("control", ["A02", "A01"])):
        sel_add(ctx, name=name, wells=wells, replicates=None, source="user", make_current=True)
    notebook.setCurrentByName("Multivariate")
    mv.mv_set_features(ctx, ["shape_eccentricity", "gfp_mean_intensity", "shape_area"])
    mv.mv_set_mode(ctx, "clustering")
    mv.mv_set_cluster_count(ctx, 3)
    mv.mv_set_standardize(ctx, False)
    mv.mv_set_timepoints(ctx, [AT])
    # Its window as large as a request is drawn, since sizes of text follow it.
    ctx.widgets.get("_mv_fig").set_size_inches(*_page_figure.SIZE_INCHES, forward=False)
    ctx.state.export_prefs.axis_prefs = {"multivariate": {"tick_label_size": 15}, "spatial": {"tick_label_size": 13}}
    mv.mv_recompute(ctx)
    ctx.persistence.save("multivariate")
    ctx.persistence.save("view_state")
    page = _look(ctx.widgets.get("_mv_fig"))
    assert ctx.state.feature_slice("multivariate").last_result["kind"] == "clustering" and len(page) == 3

    seen = []
    answer = _page_figure.PageFigure.answer
    monkeypatch.setattr(_page_figure.PageFigure, "answer", lambda self, *a: seen.append(_look(self.figure)) or answer(self, *a))
    drawn = ctx.features.query("agent.draw_multivariate", ctx, DrawMultivariate())["drawn"]
    made = seen.pop()
    for mine, theirs in zip(made, page, strict=True):
        assert mine == theirs, [what for what, a, b in zip(_LOOK, mine, theirs, strict=True) if a != b]
    assert drawn["view"] == "Clustering" and [f["column"] for f in drawn["features"]] == ["shape_eccentricity", "gfp_mean_intensity", "shape_area"]
    assert drawn["timepoints_h"] == [AT] and drawn["groups"] == [{"name": "drug", "wells": ["B02", "B01"]}, {"name": "control", "wells": ["A02", "A01"]}]
    assert drawn["as_the_page_has_it"] == ["groups", "view", "features", "timepoint_h"]
    said = {s["name"]: (s["value"], s["from"]) for s in drawn["settings_in_force"]}
    assert said == {"cluster_count": (3, "the dataset"), "standardize": (False, "the dataset"), "tick_label_size": (15, "the dataset")}
    # A setting named is the page's setting, over what is saved; the rest stays.
    changed = ctx.features.query("agent.draw_multivariate", ctx, DrawMultivariate(settings={"cluster_count": 2}))["drawn"]
    assert changed["asked_for"] == 2 and changed["standardized"] is False
    seen.clear()

    notebook.setCurrentByName("Spatial")
    sp.sp_set_level(ctx, "colony")
    sp.sp_set_viz(ctx, "colony_size")
    ctx.state.feature_slice("spatial").colony_eps_mult = 5.0
    ctx.widgets.get("_sp_fig").set_size_inches(*_page_figure.SIZE_INCHES, forward=False)
    sp.sp_recompute(ctx)
    page = _look(ctx.widgets.get("_sp_fig"))
    assert len(page) == 4 and "Colony size" in page[0][0]
    spatial = ctx.features.query("agent.draw_spatial", ctx, DrawSpatial())["drawn"]
    made = seen.pop()
    for mine, theirs in zip(made, page, strict=True):
        assert mine == theirs, [what for what, a, b in zip(_LOOK, mine, theirs, strict=True) if a != b]
    assert spatial["view"] == "Colony size" and {row["joined_within"] for row in spatial["wells"]} == {50.0, 100.0}

    # The same dataset in the worker, where nobody has opened the page.
    _let_saves_run_out()
    with AgentProcess(tmp_path) as worker:
        assert worker.ask("open_dataset", path=str(shutil.copytree(data, tmp_path / "copy")))["ok"]
        reply = worker.ask("draw_multivariate")
        assert reply["ok"], reply
        assert reply["result"]["drawn"] == drawn
        # The same request is the same picture, the first time too.
        first, second = (worker.ask("draw_spatial", view="Cell map", timepoint_h=AT)["result"]["png"] for _ in range(2))
        assert first == second
