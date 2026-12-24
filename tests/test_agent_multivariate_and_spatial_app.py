"""``draw_multivariate`` and ``draw_spatial`` on a real app: what they leave of a person's own pages, and what is too much for a
request. What the views answer is in ``tests/test_agent_multivariate_and_spatial.py``. One app for everything.
"""

from __future__ import annotations

import base64
import copy
import io
from dataclasses import fields

import pytest
from PIL import Image

from agent.protocol import DrawMultivariate, DrawPlot, DrawSpatial, Group, ListSettings, Refused
from tests import _planted_cells as planted
from tests.test_agent_draw_plot_app import _assert_same, _files, _let_saves_run_out, _live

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
        return ask("draw_multivariate", DrawMultivariate(**{"features": SHAPE, "groups": GROUPS, "timepoint_h": AT, **params}))["drawn"]

    def spatial(**params):
        return ask("draw_spatial", DrawSpatial(**{"groups": GROUPS, "timepoint_h": AT, **params}))["drawn"]

    def refused(call, said, **params):
        with pytest.raises(Refused, match=said):
            call(**params)

    refused(multivariate, "The dataset has no group or selected well; name groups.", groups=[])

    # A page a person has used: its own choices, saved, with a figure on it, and another page in front.
    ctx.window._sel_add(name="kept", wells=["A01"], replicates=None, source="user", make_current=True)
    ctx.window._notebook.setCurrentByName("Multivariate")
    from review.features.multivariate import controller as mv

    mv.mv_set_features(ctx, ["gfp_mean_intensity", "mcherry_mean_intensity"])
    mv.mv_set_mode(ctx, "dimred")
    mv.mv_set_standardize(ctx, False)
    mv.mv_set_color_by(ctx, "well")
    ctx.window._notebook.setCurrentByName("Bar Plots")
    figure = ctx.widgets.get("_mv_fig")
    figure.set_size_inches(4.0, 3.0, forward=False)             # a small window
    _let_saves_run_out()
    before, pages, files = _live(ctx), _pages(ctx), _files(data)
    plot = ask("draw_plot", DrawPlot(kind="Bar Plots", channel="gfp", groups=GROUPS, timepoints_h=[AT]))["drawn"]

    answer = ask("draw_multivariate", DrawMultivariate(features=SHAPE, groups=GROUPS, timepoint_h=AT))
    drawn = answer["drawn"]
    # The person's window does not decide the picture, and is as it was.
    width, height = Image.open(io.BytesIO(base64.b64decode(answer["png"]))).size
    assert width > 700 and height > 450 and tuple(figure.get_size_inches()) == (4.0, 3.0)
    # What the person chose is not in it, and it is said.
    assert drawn["standardized"] is True and drawn["coloured_by"] == "group"
    assert drawn["saved_view_settings_not_applied"] == ["the Multivariate page's saved choices"]
    assert spatial(view="Colony size", settings={"eps": 5.0})["wells"][0]["joined_within"] == 100.0
    assert spatial()["saved_view_settings_not_applied"] == []
    refused(multivariate, "cluster_count", settings={"cluster_count": 9})
    ask("list_settings", ListSettings(kind="Spatial"))
    ask("list_settings", ListSettings(kind="Multivariate", settings={"view": "Clustering", "cluster_count": 7}))
    # With no groups named, the dataset's own.
    assert [g["name"] for g in multivariate(groups=[])["groups"]] == ["kept"]

    _let_saves_run_out()
    _assert_same(ctx, before)
    assert _pages(ctx) == pages and _files(data) == files
    assert ask("draw_plot", DrawPlot(kind="Bar Plots", channel="gfp", groups=GROUPS, timepoints_h=[AT]))["drawn"] == plot
    assert current_centre_tab(ctx) == "Bar Plots"
    # The controls of the pages show the person's choices again.
    assert ctx.widgets.get("_mv_binder").store.read("multivariate.color_by") == "well"

    # The page draws so many wells at a time; the rest are named, and their group says it is not whole.
    with monkeypatch.context() as patch:
        patch.setattr(spatial_controller, "_MAX_FRAME_PANELS", 3)
        drawn = spatial()
    assert drawn["wells_not_drawn"] == [{"well": "B02", "why": "The page draws 3 wells at a time. Ask for this one in another request."}]
    assert [(g["group"], g["wells_drawn"], g["wells_asked"]) for g in drawn["groups_are"]] == [("drug", 1, 2), ("control", 2, 2)]

    # Too much for a request, said before it is computed.
    for module, limit, value, call, params, said in (
            (draw_multivariate, "MAX_CELLS", 100, multivariate, {}, "about 112 cells at that timepoint, and at most 100 can be drawn in one"),
            (draw_multivariate, "MAX_CELLS", 200, multivariate, {"timepoint_h": None}, "about 224 cells, .* or one timepoint."),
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
        row = multivariate(settings={"color_by": "well"})["settings_in_force"][0]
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
