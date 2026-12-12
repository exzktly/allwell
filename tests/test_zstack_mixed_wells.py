"""A dataset mixing wells an earlier version measured at page 0 with re-run wells says so (row R15).

Qt-free: the rung is read off a light ctx whose selection is the app's real ``SelectionState``, and ``Show wells``
goes through the real ``run_home_action`` and the real ``set_selected_wells``. No ``ReviewApp`` is built.
"""

from __future__ import annotations

import json
import types

import pytest

from review.core.z_note import mixed_line
from review.domain.z_view import ZView, chip_text, mixed_wells
from review.features.home import collect as hc
from review.features.home.controller import run_home_action

# A02 and B03 are not a prefix of the plate, so "the first N wells" cannot pass for them.
PLATE = ("A01", "A02", "A03", "B01", "B02", "B03", "B04", "C01")
OLD = ("A02", "B03")
Z = {"handling": "max", "planes_total": 11, "plane_indices": list(range(11)), "page0_wells": list(OLD)}


def _ctx(z=Z, wells=PLATE, selected=()):
    from review.core.selection_state import SelectionState

    selection = SelectionState()
    selection.selected_wells = set(selected)
    run_check = {"version": 1, "skipped": False, "partial_scan": False, "suspended": False, "wells": {},
                 "totals": {}, "errors": {"files": 0, "by_type": {}}, "findings": []}
    info = {"run_check": run_check}
    if z is not None:
        info["z"] = z
    bus = types.SimpleNamespace(selection_changed=types.SimpleNamespace(emit=lambda *_: None))
    return types.SimpleNamespace(
        state=types.SimpleNamespace(
            dataset=types.SimpleNamespace(data_dir="/data/plate", pipeline_info=info, well_paths=dict.fromkeys(wells, "x"),
                                          well_labels={}),
            selection=selection),
        coordinator=types.SimpleNamespace(refresh_sidebar_map=lambda: None),
        bus=bus, window=types.SimpleNamespace())


@pytest.mark.parametrize(("page0", "loaded", "expected"), [
    pytest.param(list(PLATE), PLATE, (), id="all page 0 is not mixed"),
    pytest.param([], PLATE, (), id="none page 0"),
    pytest.param(["A02", "B03"], PLATE, ("A02", "B03"), id="two of eight"),
    pytest.param(["B03", "A02"], PLATE, ("A02", "B03"), id="sorted"),
    pytest.param(["A02", "ZZ9"], PLATE, ("A02",), id="a page-0 well with no results is not counted"),
    pytest.param(["ZZ9"], PLATE, (), id="only a result-less page-0 well"),
    pytest.param(["A02", "A03"], ("A02", "A03"), (), id="every loaded well is page 0"),
])
def test_mixed_wells(page0, loaded, expected):
    assert mixed_wells({"handling": "max", "page0_wells": page0}, loaded) == expected


def test_a_run_with_no_handling_is_not_mixed():
    """H2 records page0_wells with handling None; every well was page 0 then, so there are not two ways."""
    assert mixed_wells({"handling": None, "page0_wells": ["A02", "B03"]}, PLATE) == ()


def test_no_z_block_is_not_mixed():
    assert mixed_wells(None, PLATE) == ()


def test_the_home_notice_says_the_count():
    step = hc.next_step(_ctx())
    assert step["text"] == ("2 of 8 wells were measured on plane 1 by an earlier version; the rest on max projection. "
                            "To re-measure them, run again with Redo it.")
    assert (step["action"], step["label"], step["severity"]) == ("show_wells", "Show wells", "warn")


def test_the_rung_is_absent_when_not_mixed():
    for z in (None, {**Z, "page0_wells": []}, {**Z, "page0_wells": list(PLATE)}):
        assert hc.next_step(_ctx(z=z))["action"] != "show_wells"


def test_no_notice_when_the_run_has_no_handling():
    assert hc.next_step(_ctx(z={"handling": None, "planes_total": 11, "page0_wells": list(OLD)}))["action"] != "show_wells"


def test_the_rest_of_the_plate_is_named_with_its_range():
    step = hc.next_step(_ctx(z={**Z, "range_index": [2, 8]}))
    assert step["text"].startswith("2 of 8 wells were measured on plane 1 by an earlier version; the rest on "
                                   "max projection of planes 3 to 9. To re-measure")


def _gated_ctx(tmp_path, stamp):
    """The mixed dataset, with gates saved on disk carrying *stamp* as the Z setting they were set on."""
    from pipeline.zstack_record import Z_SETTING_STAMP_KEY

    (tmp_path / "pipeline_info.json").write_text(json.dumps({"schema_version": 2, "cell_gating": {
        "thresh_frac_on": {"gfp": 90.0}, "fluor_gates": {"gfp": 40.0}, Z_SETTING_STAMP_KEY: stamp}}))
    ctx = _ctx()
    ctx.state.dataset.data_dir = str(tmp_path)
    ctx.state.qc = types.SimpleNamespace(focus_cut_reset_from=None)
    return ctx


def test_the_z_setting_notice_comes_before_the_mixed_notice(tmp_path):
    from pipeline.zstack_record import z_setting

    other = z_setting(block={"handling": "mean"})
    assert hc.next_step(_gated_ctx(tmp_path, other))["lead"] == "Z setting changed."
    assert hc.next_step(_gated_ctx(tmp_path, z_setting(block=Z)))["action"] == "show_wells"


def test_a_failed_well_is_not_hidden_by_the_notice():
    ctx = _ctx()
    ctx.state.dataset.pipeline_info["run_check"]["wells"] = {"A01": {
        "intent": 8, "covered_any": 4, "covered_csv": 4, "missing_count": 4, "missing": [], "csv_state": "ok",
        "has_in": True, "has_out_zip": True, "has_out_folder": False, "failed": ["boom"], "health": "partial"}}
    assert hc.next_step(ctx)["action"] == "complete"


def test_show_wells_selects_exactly_those_wells():
    ctx = _ctx(selected={"C01"})
    run_home_action(ctx, "show_wells")
    assert ctx.state.selection.selected_wells == {"A02", "B03"}


def test_show_wells_leaves_out_a_page0_well_that_has_no_results():
    ctx = _ctx(z={**Z, "page0_wells": ["A02", "B03", "ZZ9"]})
    run_home_action(ctx, "show_wells")
    assert ctx.state.selection.selected_wells == {"A02", "B03"}


def test_a_figure_says_so_only_when_it_includes_an_old_well():
    ctx = _ctx()
    assert mixed_line(ctx, ["A01", "A02"]) == "1 of the 2 wells shown was measured on plane 1 by an earlier version."
    assert mixed_line(ctx, ["A01", "A03"]) == ""
    assert mixed_line(ctx, ["A02", "B03", "A01", "A03"]) == (
        "2 of the 4 wells shown were measured on plane 1 by an earlier version.")


def test_a_figure_of_an_unmixed_dataset_says_nothing():
    assert mixed_line(_ctx(z={**Z, "page0_wells": list(PLATE)}), ["A02"]) == ""


def test_the_old_well_chip():
    kw = {"z_block": Z, "field_record": None}
    assert chip_text(ZView.MEASURED, well="A02", **kw) == "Plane 1 of 11 · measured by an earlier version"
    assert chip_text(ZView.MEASURED, well="A01", **kw) == "As measured · max of 11 planes"
    assert chip_text(ZView("max"), well="A02", **kw) == "Max of 11 planes · measured on plane 1"


# ── R15b: Pipeline info's Measured on row, the Plotting band's line and the saved-plot note ─────────────────────────

CLAUSE = "2 wells on plane 1 (earlier version)"


def test_pipeline_info_measured_on_names_the_old_wells():
    from review.domain.z_view import pipeline_info_z_rows

    rows = dict(pipeline_info_z_rows(Z, None, wells=PLATE))
    assert rows["Measured on"] == f"Max projection; {CLAUSE}"


@pytest.mark.parametrize(("z", "wells", "expected"), [
    pytest.param({**Z, "page0_wells": list(PLATE)}, PLATE, "Plane 1 (earlier version)", id="every well old: no clause"),
    pytest.param({**Z, "page0_wells": []}, PLATE, "Max projection", id="none old: no clause"),
    pytest.param({**Z, "page0_wells": ["A02"]}, PLATE, "Max projection; 1 well on plane 1 (earlier version)", id="one is singular"),
    pytest.param({**Z, "page0_wells": ["A02", "ZZ9"]}, PLATE, "Max projection; 1 well on plane 1 (earlier version)",
                 id="a well with no results is not counted"),
])
def test_pipeline_info_clause_cases(z, wells, expected):
    from review.domain.z_view import pipeline_info_z_rows

    assert dict(pipeline_info_z_rows(z, None, wells=wells))["Measured on"] == expected


def test_the_plotting_band_line_and_the_saved_note_carry_the_clause():
    """One function builds both, so the clause is on both; the count of planes still follows the handling."""
    from review.core.z_note import measured_on_line
    from review.features.saved_plots.collect import build_summary

    line = measured_on_line(_ctx())
    assert line == f"Measured on: max projection (11 planes); {CLAUSE}"
    summary = build_summary("Heat Map", {"active_channel": "GFP", "active_metric": "Mean", "z_measured_on": line}, {})
    assert line in str(summary)


def test_the_line_of_an_unmixed_dataset_is_unchanged():
    from review.core.z_note import measured_on_line

    assert measured_on_line(_ctx(z={**Z, "page0_wells": []})) == "Measured on: max projection (11 planes)"


# ── R15b: only for the wells the figure draws ──────────────────────────────────────────────────────────────────────

ONE_OLD = "Measured on: max projection (11 planes); 1 well on plane 1 (earlier version)"
RERUN = "Measured on: max projection (11 planes)"


def _figure_ctx(selected):
    ctx = _ctx(selected=selected)
    ctx.state.plot = types.SimpleNamespace(group_by_variable=None, observations="cells")
    ctx.state.replicate_sets = []
    return ctx


def test_figure_wells_are_the_ones_the_plot_draws():
    from review.core.z_note import figure_wells

    assert figure_wells(_figure_ctx({"A01", "A03"}), "Bar Plots") == ["A01", "A03"]


def test_the_band_line_says_so_only_for_a_figure_with_an_old_well():
    from review.core.z_note import figure_wells, measured_on_line

    for selected, expected in (({"A01", "A03"}, RERUN), ({"A01", "A02"}, ONE_OLD)):
        ctx = _figure_ctx(selected)
        assert measured_on_line(ctx, figure_wells(ctx, "Bar Plots")) == expected


def test_heat_map_and_nanowells_count_the_whole_dataset():
    from review.core.z_note import figure_wells, measured_on_line

    ctx = _figure_ctx({"A01", "A03"})
    for tab in ("Heat Map", "Nanowells"):
        assert figure_wells(ctx, tab) is None
    assert measured_on_line(ctx, None) == f"Measured on: max projection (11 planes); {CLAUSE}"


@pytest.mark.parametrize(("selected", "expected"), [({"A01", "A03"}, RERUN), ({"A01", "A02"}, ONE_OLD)])
def test_the_saved_note_is_captured_for_the_figure_s_wells(monkeypatch, selected, expected):
    from review.features.saved_plots import collect

    monkeypatch.setattr(collect.view_state, "snapshot", lambda ctx: {})
    params, _thresholds = collect.capture_params(_figure_ctx(selected), "Bar Plots")
    assert params["z_measured_on"] == expected


@pytest.mark.parametrize(("selected", "expected"), [({"A01", "A03"}, RERUN), ({"A01", "A02"}, ONE_OLD)])
def test_the_cell_export_header_is_written_for_the_plotted_wells(monkeypatch, selected, expected):
    from review.features.export import service

    ctx = _figure_ctx(selected)
    wells = [("g", w) for w in sorted(selected)]
    from review.features.export import cell_scope_compute as csc

    monkeypatch.setattr(service, "_dataset_signature", lambda _ctx: ())   # the signature is not what is under test
    scope = csc.CellScope(plot="Bar Plots", val_col="v", ratios={}, threshold=0.0, fluor_gates={})
    lines = service._scope_block(ctx, scope, wells=wells, missing_verdicts=(), header_len=1)
    assert f"# {expected}" in lines
