"""A dataset whose file names do not say when its images were taken, asked about by an agent.

The person has set Interval and Offset, here so that the hour is four times the file name's and two more: 24 h is 98 h and
48 h is 194 h, numbers no figure of the file name's hours holds. Every figure, description and answer has to say the
corrected hour, every request goes on taking the file name's, and the next dataset has neither.
"""

from __future__ import annotations

import json
from itertools import takewhile

import pytest

from agent.protocol import CompareGroups, DrawPlot, Refused, RemoveSavedPlot, SavePlot
from tests.test_agent_draw_plot_app import GROUPS, _assert_same, _dataset, _files, _give_doses, _let_saves_run_out, _live

pytest.importorskip("PySide6")

WORDS = "filename value × 4 + 2"
AT = {24.0: 98.0, 48.0: 194.0}
REQUESTS = {
    "Bar Plots": {"timepoints_h": [24.0, 48.0]}, "Line Graphs": {}, "Distribution": {"timepoints_h": [48.0]},
    "Scatter Plot": {"channel_y": "gfp", "timepoints_h": [48.0]}, "Heat Map": {"timepoints_h": [48.0], "groups": []},
    "Response Curves": {"variable": "Dose", "timepoints_h": [48.0]},
}


def _ask(ctx, method, params):
    return ctx.features.query(f"agent.{method}", ctx, params)


def _request(kind, **more) -> DrawPlot:
    return DrawPlot(kind=kind, **{"channel": "mcherry", "groups": GROUPS, **REQUESTS[kind], **more})


def _texts(ctx, request) -> list[str]:
    """Everything written on the figure *request* draws."""
    from matplotlib.text import Text

    from review.features.agent.draw import _card, drawing

    with drawing(ctx, request):
        figure = _card(ctx, request.kind).figure
        figure.canvas.draw()
        return [t.get_text() for t in figure.findobj(Text) if t.get_visible() and t.get_text().strip()]


def test_every_figure_and_answer_says_when_the_images_were_taken(viewer_app, tmp_path):
    from review.core.headless_session import forget_view

    ctx = viewer_app._ctx
    folder = _dataset(tmp_path / "corrected", gated=False)
    (folder / "persistence.json").write_text(json.dumps({"view_state": {"time_scale": 4.0, "time_offset": 2.0}}))
    viewer_app._load_path(folder)
    assert (ctx.state.plot.time_scale, ctx.state.plot.time_offset) == (4.0, 2.0)
    _give_doses(ctx)
    _let_saves_run_out()
    before, files = _live(ctx), _files(folder)

    told = _ask(ctx, "describe", None)["time_correction"]
    assert (told["in_words"], told["factor"], told["offset_h"]) == (WORDS, 4.0, 2.0)
    assert told["timepoints"] == [{"timepoint_h": t, "corrected_h": c} for t, c in ((0.0, 2.0), *AT.items())]

    kept = {}
    for kind, asked in REQUESTS.items():
        drawn = (answer := _ask(ctx, "draw_plot", _request(kind)))["drawn"]
        hours = asked.get("timepoints_h", [0.0, 24.0, 48.0])
        said = drawn["time_correction"]
        assert drawn["timepoints_h"] == hours, kind
        assert said["timepoints"] == [{"timepoint_h": t, "corrected_h": AT.get(t, 2.0)} for t in hours], kind
        assert "time rescale" not in drawn["saved_view_settings_not_applied"]
        written = " | ".join(words := _texts(ctx, _request(kind)))
        if kind == "Scatter Plot":          # the app writes the file name's hour on this one; the words beside it tie them
            assert said["figure_prints"] == "timepoint_h" and "48 h" in written and "194" not in written
        elif kind == "Line Graphs":         # an axis of time, whose marks are round hours and not the timepoints
            axis = words[words.index("Time (hours, filename value × 4 + 2)") + 1:]
            assert max(float(t) for t in takewhile(lambda t: t.lstrip("-").isdigit(), axis)) > 100, axis
        else:
            assert said["figure_prints"] == "corrected_h" and WORDS in written, (kind, written)
            assert "194" in written and "48 h" not in written, (kind, written)
        kept[kind] = answer["figure_id"]
        _assert_same(ctx, before, kind)
    assert _files(folder) == files

    # The description a saved plot keeps, and the figure drawn of what was saved.
    for kind, figure in kept.items():
        saved = _ask(ctx, "save_plot", SavePlot(figure, kind))
        assert "194 h" in saved["description"] and WORDS in saved["description"], saved["description"]
        assert "at 48 h" not in saved["description"]
        assert saved["saved_as"] == "plot", saved["saved_as_picture_because"]
        record = next(r for r in json.loads((folder / "persistence.json").read_text())["saved_plots"]
                      if r["id"] == saved["plot_id"])
        assert (record["params"]["time_scale"], record["params"]["time_offset"]) == (4.0, 2.0)
        _ask(ctx, "remove_saved_plot", RemoveSavedPlot(saved["plot_id"]))

    # An hour that is only a corrected one is refused, with the hour to ask for; never read as that timepoint.
    words = r"194 h is the corrected hour of 48 h \(filename value × 4 \+ 2\)\. .* ask for 48\."
    with pytest.raises(Refused, match=words):
        _ask(ctx, "draw_plot", _request("Bar Plots", timepoints_h=[194.0]))
    compare = {"groups": GROUPS, "channel": "mcherry", "replicate_unit": "field", "test": "t-test (Welch, unequal var)"}
    with pytest.raises(Refused, match=words):
        _ask(ctx, "compare_groups", CompareGroups(timepoint_h=194.0, **compare))
    with pytest.raises(Refused, match="Unknown timepoint 96"):
        _ask(ctx, "draw_plot", _request("Bar Plots", timepoints_h=[96.0]))
    tested = _ask(ctx, "compare_groups", CompareGroups(timepoint_h=24.0, **compare))
    assert (tested["timepoint_h"], tested["time_correction"]["timepoints"]) == (24.0, [{"timepoint_h": 24.0, "corrected_h": 98.0}])

    # A request may replace the correction for its own figure, and the dataset keeps its own.
    rows = {r["name"]: r for r in _ask(ctx, "draw_plot", _request("Bar Plots"))["drawn"]["settings_in_force"]}
    assert [(rows[n]["value"], rows[n]["default"], rows[n]["from"]) for n in ("time_interval", "time_shift")] == [
        (96.0, 24.0, "the dataset"), (2.0, 0.0, "the dataset")]
    bare = _ask(ctx, "draw_plot", _request("Bar Plots", settings={"time_interval": 24.0, "time_shift": 0.0}))["drawn"]
    assert bare["time_correction"] is None
    other = _ask(ctx, "draw_plot", _request("Bar Plots", settings={"time_shift": 5.0}))["drawn"]["time_correction"]
    assert [t["corrected_h"] for t in other["timepoints"]] == [101.0, 197.0]
    _assert_same(ctx, before, "after an override")

    # The dataset opened next says nothing of its hours, so neither does anything drawn of it.
    forget_view(ctx)
    viewer_app._load_path(_dataset(tmp_path / "plain", gated=False))
    assert _ask(ctx, "describe", None)["time_correction"] is None
    assert _ask(ctx, "draw_plot", _request("Bar Plots"))["drawn"]["time_correction"] is None
    written = " | ".join(_texts(ctx, _request("Bar Plots")))
    assert "48 h" in written and "194" not in written and "filename value" not in written
