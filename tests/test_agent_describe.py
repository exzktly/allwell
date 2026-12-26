"""What ``agent.describe`` says of the open dataset (``review/features/agent/describe.py``).

Driven against the production context with the mini dataset loaded. The restores that put saved state on that context are
the app's, and ``tests/test_agent_worker_app.py`` goes through them.
"""

from __future__ import annotations

import dataclasses
import json
from types import SimpleNamespace

import pytest

from agent.protocol import encode_result
from review.domain.ratio_models import RatioMetric
from review.domain.sample_variables import Variable, VariableSet, VariableValue


def describe(ctx) -> dict:
    """Through the registry and the wire format, so a value with no JSON form fails here."""
    return json.loads(encode_result(1, ctx.features.query("agent.describe", ctx, None)))["result"]


@pytest.fixture
def ctx(shell_ctx):
    from review.data.data_loading import get_rows
    from review.data.well_summary import summarize_frame

    ctx = shell_ctx[0]
    # The app's load keeps each well's summary; the minimal shell's does not.
    ctx.state.dataset.summaries = {w: summarize_frame(get_rows(ctx, w)) for w in ctx.state.dataset.well_paths}
    return ctx


def test_a_dataset_nobody_configured_says_it_has_none_of_each(ctx, mini_dataset):
    got = describe(ctx)
    assert got["path"] == got["results"] == str(mini_dataset) and got["name"] == mini_dataset.name
    assert got["wells"] == ["A01", "A02", "B01", "B02"] and got["cells"] == 72
    assert got["timepoints_h"] == [0.0, 24.0, 48.0]
    assert got["fields_per_well"] == {w: ["1"] for w in got["wells"]}
    assert got["replicate_unit"] == "well"
    for empty in ("groups", "variables", "gates", "quality_filters", "saved_plots", "notices"):
        assert got[empty] == [], empty
    assert got["nanowells"] is None and got["complete"] is None and "No completeness record" in got["complete_note"]
    assert got["cutoffs"] == [{"channel": "gfp", "on_above": None, "app_starts_at": 50.0},
                              {"channel": "mcherry", "on_above": None, "app_starts_at": 50.0},
                              {"channel": "dapi", "on_above": None, "app_starts_at": 0.0}]


def test_the_path_is_the_folder_a_person_names_and_fields_are_in_order(ctx, mini_dataset, monkeypatch):
    (mini_dataset / "in").mkdir()
    (mini_dataset / "out").mkdir()
    monkeypatch.setattr(ctx.state.dataset, "data_dir", mini_dataset / "out")
    ctx.state.dataset.summaries["A01"] = dataclasses.replace(
        ctx.state.dataset.summaries["A01"], fovs=("f0", "f10", "f2", "f1", "f3"))
    got = describe(ctx)
    assert (got["path"], got["results"]) == (str(mini_dataset), str(mini_dataset / "out"))
    assert got["fields_per_well"]["A01"] == ["f0", "f1", "f2", "f3", "f10"]


def test_a_window_with_the_dataset_open_is_told(ctx, mini_dataset, tmp_path):
    from core.open_datasets import WindowRecord

    window = WindowRecord()
    got = describe(ctx)["open_in_a_window"]
    assert got["open"] is False and "another computer" in got["note"]
    window.holds(tmp_path)
    assert describe(ctx)["open_in_a_window"] == got
    window.holds(mini_dataset)
    got = describe(ctx)["open_in_a_window"]
    window.close()
    assert got["open"] is True and "are refused until" in got["note"]


def test_channels_carry_the_metrics_their_tables_hold(ctx):
    ctx.state.channel.ratio_metrics = [RatioMetric("G/R", "gfp", "mean_intensity", "mcherry", "mean_intensity")]
    ctx.state.channel.shape_features = ["shape_area"]
    ctx.state.channel.smfish_channels = {"mcherry"}
    summaries = ctx.state.dataset.summaries
    for well, s in list(summaries.items()):
        summaries[well] = type(s)(**{**vars(s), "columns": (*s.columns, "gfp_total_intensity", "mcherry_smfish_count")})
    by_name = {c["name"]: c for c in describe(ctx)["channels"]}
    assert list(by_name) == ["gfp", "mcherry", "dapi", "ratio:G/R", "shape_area"]
    assert by_name["gfp"]["metrics"] == ["mean_intensity", "total_intensity"]
    assert by_name["mcherry"]["metrics"] == ["mean_intensity", "smfish_count"]
    assert (by_name["ratio:G/R"]["kind"], by_name["shape_area"]["kind"]) == ("ratio", "shape")


def test_a_phase_channel_is_not_called_fluorescence(ctx):
    ctx.state.dataset.pipeline_info = {**(ctx.state.dataset.pipeline_info or {}), "phase_token": "DAPI"}
    kinds = {c["name"]: c["kind"] for c in describe(ctx)["channels"]}
    assert kinds == {"gfp": "fluorescence", "mcherry": "fluorescence", "dapi": "phase"}


def test_groups_and_variables_name_their_wells(ctx):
    sel = ctx.state.selection
    # Neither the groups nor their wells are in plate order, and one well is not on this plate.
    sel.selections = [{"id": "s1", "name": "Treated", "wells": ["B02", "A02"]},
                      {"id": "s2", "name": "Control", "wells": ["B01", "H12"], "hidden": True}]
    dose = Variable("v1", "Dose", "number", "µM", (VariableValue("a", "10", 10.0), VariableValue("b", "0", 0.0)))
    sel.variables = VariableSet((dose, Variable("v2", "Line")), {"v1": {"A01": "b", "B02": "a", "A02": "a"}})
    got = describe(ctx)
    assert got["groups"] == [
        {"name": "Treated", "wells": ["B02", "A02"]},
        {"name": "Control", "wells": ["B01"], "hidden": True, "wells_not_in_dataset": ["H12"]}]
    assert got["variables"][0] == {
        "name": "Dose", "kind": "number", "unit": "µM", "wells_without_a_value": ["B01"],
        "values": [{"label": "10 µM", "number": 10.0, "wells": ["A02", "B02"]},
                   {"label": "0 µM", "number": 0.0, "wells": ["A01"]}]}
    assert got["variables"][1]["wells_without_a_value"] == ["A01", "A02", "B01", "B02"]


def test_gates_are_the_ones_in_force(ctx):
    gating = ctx.state.cell_gating
    gating.fluor_gates.update(gfp=115.0, mcherry=0.0)
    gating.thresh_frac_on.update(gfp=130.0)
    gating.thresh_count_on.update(mcherry=4.0)
    gating.fov_selection = {"3", "1"}
    # The two spot counts have cutoffs of their own, and neither is the other's.
    gating.thresh_spots3d_on.update(mcherry=2.0)
    ctx.state.channel.smfish_channels = ctx.state.channel.smfish_spots3d_channels = {"mcherry"}
    fields = {"kind": "fields", "keeps_fields": ["1", "3"]}
    got = describe(ctx)
    assert got["gates"] == [{"kind": "fluorescence", "channel": "gfp", "keeps_above": 115.0}, fields]
    assert got["cutoffs"][:2] == [{"channel": "gfp", "on_above": 130.0},
                                  {"channel": "mcherry", "on_above": None, "app_starts_at": 50.0, "spots_on_above": 4.0,
                                   "spots3d_on_above": 2.0}]

    # Under scatter gates the brightness floors are not applied, and each layer uses its own choice of gates.
    box = dict(x_col="gfp_mean_intensity", y_col="mcherry_mean_intensity", y0=1.0, y1=9.0)
    gating.scatter_gates = [dict(box, name="High", x0=200.0, x1=150.0), dict(box, name="Low", x0=0.0, x1=50.0)]
    gating.use_scatter_gates = gating.use_scatter_thresh = True
    gating.gating_choices = {"High"}
    got = describe(ctx)
    assert got["gates"] == [{"kind": "scatter", "name": "High", "x": "gfp_mean_intensity", "y": "mcherry_mean_intensity",
                             "x_range": [150.0, 200.0], "y_range": [1.0, 9.0]}, fields]
    assert [c["on_inside_gates_instead"] for c in got["cutoffs"]] == [["High", "Low"]] * 3
    ctx.state.plot.use_fov_replicates = True
    assert describe(ctx)["replicate_unit"] == "field"


def test_quality_filters_name_each_rule_in_force(ctx):
    from pipeline.shape_features import BORDER_COLUMN

    ds = ctx.state.dataset
    qc = ctx.features.query("qc.get_params", ctx)
    assert qc.exclude_border_cells, "on by default, and this table has no column for it to act on"
    ctx.state.qc.params = _params(qc)
    s = ds.summaries["B01"]
    ds.summaries["B01"] = type(s)(**{**vars(s), "columns": (*s.columns, BORDER_COLUMN)})
    ds.crop_region = (0, 0, 50, 60)
    ds.field_exclusions = {("A01", "1", "0"): {}, ("A01", "1", "24"): {}}
    ctx.state.cell_sets.exclude = "Debris"
    assert describe(ctx)["quality_filters"] == [
        "Debris gate: keeps cells with area at least 80 px, circularity at most 0.9.",
        "Cells cut by the edge of the image are left out.",
        "Fields the run flagged for poor quality are left out.",
        "Cells with an outline focus below 0.4 are left out.",
        "Only cells of the size class 'Small' are kept.",
        "Only cells inside the crop (0, 0, 50, 60) (pixels) are kept, on the frames it covers.",
        "2 field(s) the person excluded by hand are left out.",
        "The saved cells 'Debris' are left out."]
    # A nanowell run judges its rims; the same switch on any other run does nothing.
    ds.pipeline_info = {**(ds.pipeline_info or {}), "nanowell": {"scheme_version": 1}}
    assert any("rim is out of focus (below 0.6" in x for x in describe(ctx)["quality_filters"])


def _params(qc):
    from dataclasses import replace

    from review.domain.size_classes import SizeClassRule

    return replace(qc, enabled=True, min_area=80.0, max_circularity=0.9, exclude_flagged_fields=True,
                   exclude_soft_cells=True, focus_min=0.4, exclude_soft_nanowells=True, nanowell_focus_fraction=0.6,
                   size_classes=SizeClassRule.of(("Small", 10, 90), ("Large", 100, 900)), population=0)


def _record(health: dict, **extra) -> dict:
    from pipeline.completeness import build_block

    return build_block({w: {"health": h} for w, h in health.items()}, **extra)


@pytest.mark.parametrize("record, complete, says", [
    (_record({"A01": "complete", "A02": "complete"}), True, "2 of 2 well(s) were recorded complete."),
    (_record({"A01": "complete", "B02": "partial", "A02": "missing"}), False,
     "1 of 3 well(s) were recorded complete. Not complete: A02, B02."),
    (_record({"A01": "complete"}, unreadable=2), False, "1 of 3 well(s) were recorded complete. 2 well(s) could not be read"),
    (_record({"A01": "complete"}, partial_scan=True), False, "The check itself stopped before the last well."),
    (_record({"A01": "complete"}, ended_early=True), False, "The run stopped before its end."),
    (_record({"A01": "no_output"}), False, "0 of 1 well(s) were recorded complete."),
    ({"skipped": True}, None, "The completeness check was turned off for this run"),
])
def test_completeness_is_the_recorded_one(ctx, record, complete, says):
    ctx.state.dataset.pipeline_info = {**(ctx.state.dataset.pipeline_info or {}), "run_check": record}
    got = describe(ctx)
    assert got["complete"] is complete and says in got["complete_note"]


def test_saved_state_that_did_not_come_back_is_said(ctx):
    ds = ctx.state.dataset
    ds.persistence_doc_degraded = True
    ds.fov_integrity["B01"] = SimpleNamespace(trusted=False, reason="3 images share one label")
    first, second = describe(ctx)["notices"]
    assert "could not be read" in first and "B01" in second and "3 images share one label" in second
    ds.persistence_doc_foreign = True
    assert "different version of All-Well" in describe(ctx)["notices"][0]


def test_nanowell_choices_are_the_saved_ones(ctx):
    from review.features.nanowell.subset_compute import Condition, Subset

    ctx.state.dataset.pipeline_info = {**(ctx.state.dataset.pipeline_info or {}), "nanowell": {"scheme_version": 1}}
    got = describe(ctx)["nanowells"]
    assert {"name": "count_fc", "label": "Count fold change", "needs_channel": False} in got["metrics"]
    assert not [m for m in got.pop("metrics") if m["name"].startswith("size_")], "no size classes are set, so those are empty"
    assert got == {
        "saved_subsets": [], "baseline": "earliest",
        "active_subset": {"name": None, "conditions": "Ring (steps from the centre) ≤21 and Starting cells ≥6", "app_default": True}}
    st = ctx.state.feature_slice("nanowell")
    near, busy = Subset((Condition("ring", "le", 21),)).validated(), Subset((Condition("n0", "ge", 6),)).validated()
    st.saved_subsets = {"Near": near, "Busy": busy}
    st.subset, st.baseline = busy, "tp:24h"
    rows = [{"name": "Near", "conditions": "Ring (steps from the centre) ≤21"}, {"name": "Busy", "conditions": "Starting cells ≥6"}]
    assert {k: v for k, v in describe(ctx)["nanowells"].items() if k != "metrics"} == {"saved_subsets": rows, "active_subset": {**rows[1], "app_default": False}, "baseline": "tp:24h"}
    st.subset = Subset((Condition("ring", "le", 3),)).validated()
    assert describe(ctx)["nanowells"]["active_subset"] == {"name": None, "conditions": "Ring (steps from the centre) ≤3", "app_default": False}
    st.subset = Subset()
    assert describe(ctx)["nanowells"]["active_subset"] is None, "every nanowell, chosen"


def test_the_persons_own_populations_are_named_with_the_metrics_of_each(ctx):
    from dataclasses import replace

    from review.domain.size_classes import SizeClassRule

    assert describe(ctx)["size_classes"] == []
    ctx.state.dataset.pipeline_info = {**(ctx.state.dataset.pipeline_info or {}), "nanowell": {"scheme_version": 1}}
    ctx.state.qc.params = replace(ctx.state.qc.params, size_classes=SizeClassRule.of(("DCs", 351, None), ("T cells", 80, 250)))
    got = describe(ctx)
    assert got["size_classes"] == [{"name": "DCs", "size": "≥ 351 px"}, {"name": "T cells", "size": "80–250 px"}]
    names = {m["name"]: m["label"] for m in got["nanowells"]["metrics"]}
    assert names["size_2_fc"] == "T cells count fold change" and names["size_1"] == "DCs count" and "volume" not in names
    ctx.state.qc.params = replace(ctx.state.qc.params, size_classes=SizeClassRule.of(("DCs", 351, None), ("", 80, 250)))
    assert describe(ctx)["size_classes"] == [], "half a rule classifies nothing"


def test_a_build_without_the_nanowells_page_does_not_say_there_are_no_subsets(ctx, monkeypatch):
    ctx.state.dataset.pipeline_info = {**(ctx.state.dataset.pipeline_info or {}), "nanowell": {"scheme_version": 1}}
    query = type(ctx.features).query
    monkeypatch.setattr(type(ctx.features), "query", lambda self, key, *a, default=None: (
        default if key.startswith("nanowell.") else query(self, key, *a, default=default)))
    assert describe(ctx)["nanowells"] == {"saved_subsets": None, "active_subset": None, "baseline": None}
