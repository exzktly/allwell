"""``agent.draw_plot``'s checks and readings that need no app: which params a plot takes, and what a row says."""

from __future__ import annotations

import math
import re
from types import SimpleNamespace

import numpy as np
import pytest

from agent.protocol import DrawPlot, Group, Refused
from review.features.agent import _draw_filters, _draw_params, _draw_values, draw
from review.features.agent._draw_params import KINDS, Offered, check_names, check_shape

GROUP = [Group("a", ["A01"])]
OFFERED = Offered(["gfp", "mcherry"], ["A01", "B02"], [0.0, 1 / 3, 24.0], ["Dose"])
#: The least each kind can be asked.
LEAST = {"Bar Plots": {}, "Line Graphs": {}, "Distribution": {"timepoints_h": [24.0]}, "Scatter Plot": {"channel_y": "gfp"},
         "Heat Map": {"timepoints_h": [24.0]}, "Response Curves": {"variable": "Dose"}}


def _ask(kind, **params):
    return DrawPlot(kind=kind, channel=params.pop("channel", "gfp"), **{**LEAST[kind], **params})


def test_the_least_request_of_each_kind_is_accepted():
    assert set(LEAST) == set(KINDS)
    for kind in LEAST:
        check_shape(_ask(kind))
        check_names(_ask(kind), OFFERED)


@pytest.mark.parametrize("kind, params, message", [
    ("Line Graphs", {"timepoints_h": [24.0]},
     "Line Graphs does not use timepoints_h: it always draws every timepoint of the dataset. Leave it out."),
    ("Heat Map", {"groups": GROUP},
     "Heat Map does not use groups: it draws the plate layout, one square per well. Leave it out."),
    ("Distribution", {"replicate_unit": "well"},
     "Distribution does not use replicate_unit: it pools the cells of a group's wells. Leave it out."),
    ("Scatter Plot", {"replicate_unit": "field"},
     "Scatter Plot does not use replicate_unit: it draws one point per cell. Leave it out."),
    *[(kind, {"channel_y": "gfp"}, f"{kind} does not use channel_y: it draws one channel. Leave it out.")
      for kind in KINDS if kind != "Scatter Plot"],
    *[(kind, {"variable": "Dose"}, f"{kind} does not use variable: only Response Curves has a sample variable on its x "
                                   "axis. Leave it out.") for kind in KINDS if kind != "Response Curves"],
    ("Scatter Plot", {"channel_y": None}, "Scatter Plot needs channel_y, the channel on its y axis."),
    ("Response Curves", {"variable": None},
     "Response Curves needs variable, the numeric sample variable on its x axis."),
    ("Distribution", {"timepoints_h": [0.0, 24.0]}, "Distribution draws one timepoint; timepoints_h names 2."),
    ("Bar Plots", {"dpi": 29}, "dpi must be from 30 to 300, not 29."),
    ("Bar Plots", {"dpi": 301}, "dpi must be from 30 to 300, not 301."),
    ("Bar Plots", {"groups": [Group("a", ["A01"]), Group("a", ["B02"])]},
     "Two groups are named 'a'. Give each its own name."),
    ("Bar Plots", {"groups": [Group("a", ["A01"]), Group("b", [])]}, "Group 'b' has no wells."),
    ("Bar Plots", {"groups": [Group(" a", ["A01"])]}, "groups[0] needs a name without spaces around it, not ' a'."),
    ("Bar Plots", {"groups": [Group("", ["A01"])]}, "groups[0] needs a name without spaces around it, not ''."),
    ("Bar Plots", {"groups": [Group("a", ["B02", "A01", "B02"])]}, "Group 'a' lists B02 more than once."),
])
def test_a_request_no_dataset_could_answer_is_refused(kind, params, message):
    with pytest.raises(Refused) as refused:
        check_shape(_ask(kind, **params))
    assert str(refused.value) == message


@pytest.mark.parametrize("params, message", [
    ({"channel": "GFP"}, "Unknown channel 'GFP'. Available: gfp, mcherry."),
    ({"groups": [Group("a", ["A01", "b02"])]}, "Unknown well in group 'a' 'b02'. Available: A01, B02."),
    ({"timepoints_h": [0.0, 23.0]}, "Unknown timepoint 23.0."),
    ({"timepoints_h": [24.0, 24.00001]}, "timepoints_h names 24 h more than once."),
])
def test_a_name_the_dataset_lacks_is_refused_with_what_it_has(params, message):
    with pytest.raises(Refused, match=re.escape(message)):
        check_names(_ask("Bar Plots", **params), OFFERED)


def test_timepoints_come_back_as_the_dataset_spells_them():
    assert check_names(_ask("Bar Plots", timepoints_h=[24.0, 0.3333]), OFFERED) == [1 / 3, 24.0]
    assert check_names(_ask("Bar Plots"), OFFERED) == [0.0, 1 / 3, 24.0]
    one = Offered(["gfp"], ["A01"], [6.0], [])
    assert check_names(_ask("Heat Map", timepoints_h=[]), one) == [6.0]
    with pytest.raises(Refused, match="Heat Map draws one timepoint, so timepoints_h must name one. Available: 0, 0.33"):
        check_names(_ask("Heat Map", timepoints_h=[]), OFFERED)
    with pytest.raises(Refused, match="has no timepoints"):
        check_names(_ask("Bar Plots"), Offered(["gfp"], ["A01"], [], []))


def test_each_page_is_told_its_timepoints_in_its_own_spelling():
    """Bars write 0.3333, Scatter 0.3 and Response 0.333333; an offered one not asked for is turned off."""
    for kind, key, spelled in (("Bar Plots", "timepoint_selections", "0.3333"), ("Scatter Plot", "tp_selections", "0.3"),
                               ("Response Curves", "tp_selections", "0.333333")):
        block = draw._tab_block(draw._Plan(_ask(kind), [1 / 3], [], "dose-id"), {key: {"24": True}, "own": 1})
        assert block[key] == {"24": False, spelled: True} and block["own"] == 1
    assert block["x_variable_id"] == "dose-id"


def test_a_figure_that_is_not_the_one_asked_for_is_refused_naming_both():
    def shown(**over):
        return _draw_values.Shown(**{"channel": "gfp", "timepoints": [24.0], "groups": [("a", ["A01", "B02"])],
                                     "replicate_unit": "well", "values": [], "value_is": "", **over})
    asked = _ask("Bar Plots", groups=[Group("a", ["B02", "A01"])], replicate_unit="well")
    plan = draw._Plan(asked, [24.0], [("a", ["B02", "A01"])])
    draw._compare(plan, shown())
    for over, message in (
        ({"channel": "dapi"}, "The app drew another channel: asked for 'gfp', drew 'dapi'."),
        ({"replicate_unit": "field"}, "The app drew another replicate_unit: asked for 'well', drew 'field'."),
        ({"groups": [("a", ["A01"])]},
         "The app drew other groups: asked for [('a', ['A01', 'B02'])], drew [('a', ['A01'])]."),
        ({"timepoints": [24.0, 48.0]}, "The app drew other timepoints: asked for 24 h, drew 24 h, 48 h."),
        ({"timepoints": []}, "The app drew other timepoints: asked for 24 h, drew none."),
        ({"timepoints": [48.0]}, "The app drew other timepoints: asked for 24 h, drew 48 h."),
    ):
        with pytest.raises(Refused) as refused:
            draw._compare(plan, shown(**over))
        assert str(refused.value) == message
    for kind, key, value in (("Scatter Plot", "channel_y", "gfp"), ("Response Curves", "variable", "Dose")):
        plan = draw._Plan(_ask(kind), [24.0], [("a", ["A01", "B02"])])
        draw._compare(plan, shown(**{key: value}))
        with pytest.raises(Refused, match=f"The app drew another {key}: asked for '{value}', drew 'x'."):
            draw._compare(plan, shown(**{key: "x"}))


def test_a_distribution_row_is_null_without_cells_and_exact_when_sampled():
    assert _draw_values._spread_of_cells([np.nan], None) == {
        "n_cells": 0, "median": None, "q1": None, "q3": None, "min": None, "max": None}
    exact = SimpleNamespace(n=900, lo=-5.0, hi=99.0, median=7.0)
    row = _draw_values._spread_of_cells([1.0, 2.0, np.nan, 3.0], exact)
    assert row == {"n_cells": 900, "median": 7.0, "q1": 1.5, "q3": 2.5, "min": -5.0, "max": 99.0,
                   "quartiles_from_a_sample_of": 3}
    assert _draw_values.number(math.nan) is None and _draw_values.number(None) is None


def _shell(shell_ctx):
    ctx, _window = shell_ctx
    ctx.state.cell_gating.thresh_frac_on.clear()
    return ctx


def test_a_channel_with_no_saved_cutoff_is_cut_nowhere_for_an_agent(shell_ctx):
    """The app's starting cutoff of 50 is not the dataset's, so an agent's figure leaves it out."""
    from review.core.channel_state_controller import on_cut_not_set, on_cutoff_for_column

    ctx = _shell(shell_ctx)
    assert on_cutoff_for_column(ctx, "gfp_mean_intensity") == 50.0
    assert not on_cut_not_set(ctx, "gfp_mean_intensity")
    ctx.state.cell_gating.starting_cutoffs = False
    assert on_cutoff_for_column(ctx, "gfp_mean_intensity") == -math.inf
    assert on_cut_not_set(ctx, "gfp_mean_intensity")
    # Scatter gates can say which cells are ON; a layer whose chosen gate is gone says nothing.
    cg = ctx.state.cell_gating
    cg.scatter_gates, cg.use_scatter_thresh = [{"name": "P1"}], True
    assert not on_cut_not_set(ctx, "gfp_mean_intensity")
    cg.thresh_choices = {"gone"}
    assert on_cut_not_set(ctx, "gfp_mean_intensity")
    cg.thresh_frac_on["gfp"] = 0.0
    assert on_cutoff_for_column(ctx, "gfp_mean_intensity") == 0.0 and not on_cut_not_set(ctx, "gfp_mean_intensity")


def test_the_starting_cutoff_the_gating_page_writes_is_not_the_datasets(shell_ctx):
    """Cell Gating writes 50 into the live state for every channel it lists, so finding it there proves nothing."""
    from review.core.channel_state_controller import on_cutoff_for_column
    from review.features.agent._cutoffs import leave_out_starting_cutoffs, own_cutoff

    ctx = _shell(shell_ctx)
    ctx.state.cell_gating.thresh_frac_on.update(gfp=50.0, mcherry=61.0)
    assert (own_cutoff(ctx, "gfp"), own_cutoff(ctx, "mcherry")) == (None, 61.0)
    leave_out_starting_cutoffs(ctx)
    assert on_cutoff_for_column(ctx, "gfp_mean_intensity") == -math.inf
    assert on_cutoff_for_column(ctx, "mcherry_mean_intensity") == 61.0
    assert "no ON cutoff saved for gfp" in " ".join(_draw_filters.in_force(ctx, {"fluor_gates": {}, "x": 1}, "gfp")["in_words"])


def test_every_rule_that_leaves_cells_out_is_said(shell_ctx):
    """In the words of ``open_dataset``'s answer (``test_agent_describe.py`` has each), and none that does nothing here: the
    border rule is on by default, and a table without its column has no cell for it to leave out."""
    from pipeline.shape_features import BORDER_COLUMN
    from review.domain.qc_params import QCParams

    ctx = _shell(shell_ctx)
    ctx.state.qc.params = QCParams()
    # What a figure records says that no starting cutoff was used, with or without a gate; that is not one.
    for nothing in ({}, {"starting_cutoffs": False}):
        assert _draw_filters.in_force(ctx, nothing, "gfp") == {
            "saved": False, "inclusion_floors": {}, "on_cutoff": None, "in_words": [_draw_filters.NONE_SAVED],
            "other_exclusions": []}
    ctx.state.qc.params = QCParams(exclude_border_cells=True)
    assert _draw_filters.in_force(ctx, {}, "gfp")["other_exclusions"] == []
    ds = ctx.state.dataset
    was, ds.summaries = ds.summaries, {"B01": SimpleNamespace(columns=(BORDER_COLUMN,))}
    assert _draw_filters.in_force(ctx, {}, "gfp")["other_exclusions"] == ["Cells cut by the edge of the image are left out."]
    ds.summaries = was

    said = _draw_filters.in_force(ctx, {"fluor_gates": {"mcherry": 5.0}}, "gfp")
    assert said["inclusion_floors"] == {"mcherry": 5.0} and said["in_words"] == [
        "A cell counts only when its mcherry is > 5.", "This dataset has no ON cutoff saved for gfp, so none was applied."]

    # Scatter gates replace the floors, which are then not in force; each layer has its own choice of gates.
    ctx.state.cell_gating.thresh_frac_on["gfp"] = 60.0
    gates = {"scatter_gates": [{"name": "P1"}, {"name": "P2"}], "use_scatter_gates": True,
             "fluor_gates": {"mcherry": 5.0}, "fov_selection": ["2", "3"]}
    said = _draw_filters.in_force(ctx, gates, "gfp")
    assert said["inclusion_floors"] == {} and said["on_cutoff"] == 60.0 and said["in_words"] == [
        "Only cells inside the scatter gates count: P1, P2.", "Only these fields count: 2, 3.",
        "A cell is ON when its gfp is > 60."]
    cg = ctx.state.cell_gating
    cg.scatter_gates, cg.use_scatter_gates = gates["scatter_gates"], True
    cg.use_scatter_thresh, cg.thresh_choices = True, {"P2"}
    said = _draw_filters.in_force(ctx, {**gates, "use_scatter_thresh": True, "scatter_gate_choices_thresh": ["P2"]}, "gfp")
    assert said["in_words"][-1] == "A cell is ON inside the scatter gates: P2."
    cg.gating_choices = {"P2"}
    said = _draw_filters.in_force(ctx, {**gates, "use_scatter_thresh": True, "scatter_gate_choices_thresh": ["P2"]}, "gfp")
    assert said["in_words"][-1] == "Gate P1 is drawn on this dataset and not used."
    cg.gating_choices = None

    ctx.state.qc.params = QCParams(enabled=True, min_area=20.0, max_circularity=0.9)
    ctx.state.cell_sets.exclude = "odd ones"
    ctx.state.dataset.crop_region = (0, 0, 5, 5)
    ctx.state.dataset.field_exclusions[("A01", "1", "0h")] = {"reason": ""}
    assert _draw_filters.in_force(ctx, {}, "gfp")["other_exclusions"] == [
        "Debris gate: keeps cells with area at least 20 px, circularity at most 0.9.",
        "Only cells inside the crop (0, 0, 5, 5) (pixels) are kept, on the frames it covers.",
        "1 field(s) the person excluded by hand are left out.", "The saved cells 'odd ones' are left out."]


def test_nothing_in_review_puts_its_own_folder_on_the_import_path():
    """``review/features`` there makes ``import agent`` find ``review/features/agent``, in a process that has loaded a
    dataset and not yet imported the protocol."""
    import ast

    from tests._repo_scan import REPO_ROOT, parse_source

    # Only an insert reaches the app: tracking's launcher takes a folder off the path, in a process of its own.
    at = [f"{path.relative_to(REPO_ROOT)}:{node.lineno}" for path in sorted((REPO_ROOT / "review").rglob("*.py"))
          for node in ast.walk(parse_source(path))
          if isinstance(node, ast.Call) and ast.unparse(node.func).lstrip("_") in ("sys.path.insert", "sys.path.append")]
    assert at == []


def test_the_kinds_are_the_protocol_s_and_each_has_a_reader():
    import typing

    from agent.protocol import PlotKind

    assert tuple(KINDS) == typing.get_args(PlotKind) and set(_draw_values.READERS) == set(KINDS)
    assert _draw_params.DPI_RANGE[0] <= DrawPlot(kind="Bar Plots", channel="gfp").dpi <= _draw_params.DPI_RANGE[1]
