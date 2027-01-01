"""Saved work this app wrote, now or in an older form, loads and saves without a message or a copy."""

from __future__ import annotations

import json

import pytest

pytest.importorskip("PySide6")

from review.core import cell_gating_controller, load_controller, sample_definitions_controller  # noqa: E402
from review.core.persistence_domains import build_persistence_registry  # noqa: E402
from review.features.multivariate.state import MultivariateState  # noqa: E402
from review.features.nanowell.state import NanowellState  # noqa: E402
from tests.fixtures.mini_dataset import build_mini_dataset  # noqa: E402
from tests.test_a_dataset_load_that_fails_part_way import build_shell  # noqa: E402

DOC = "persistence.json"
INFO = "pipeline_info.json"


@pytest.fixture
def shell(qtbot, monkeypatch):
    ctx, window, said = build_shell(qtbot, monkeypatch)
    window._load_sample_definitions_from_pipeline_info = lambda: sample_definitions_controller.load_from_pipeline_info(ctx)
    window._load_gating_from_pipeline_info = lambda: cell_gating_controller.load_from_pipeline_info(ctx)
    return ctx, window, said


def _nanowell(**values):
    return {"nanowell": values}


_LAYOUT = {"name": "mine", "rows": 1, "cols": 2, "cells": [{"row": 0, "col": 0, "wells": ["A01"]}],
           "row_labels": None, "col_labels": ["a", "b"], "later_key": 1}

#: ``case: (sections of persistence.json, blocks of pipeline_info.json)``.
HEALTHY = {
    "nothing saved": ({}, {}),
    "null sections": (dict.fromkeys(("ratios", "plot_groups", "export_groups", "line_order", "heatmap_layouts",
                                     "saved_plots", "nanowell", "multivariate", "view_state")), {}),
    "empty sections": ({"ratios": [], "plot_groups": [], "export_groups": {}, "line_order": {}, "saved_plots": [],
                        "heatmap_layouts": {}, "nanowell": {}, "multivariate": {}, "view_state": {}},
                       {"sample_definitions": {}, "variables": {}, "cell_gating": {}}),
    "null blocks": ({}, dict.fromkeys(("sample_definitions", "variables", "cell_gating"))),
    "two nanowells chosen": (_nanowell(selected_sites=[["A01", 1, 2], ["A01", 3, 4]]), {}),
    "views of older builds": (_nanowell(view="array_qc", qc_montage=False, qc_overlay=True), {}),
    "the Array map": (_nanowell(view="array_map"), {}),
    "the Donor choice": (_nanowell(rare_donor="", rare_qc_excluded=True), {}),
    "only Starting cells": (_nanowell(start_min=6, start_max=None), {}),
    "a window over its cap": (_nanowell(moving=4, moving_centred=True, violin_smooth=1000, hist_bins=2.5), {}),
    "a key from a later build": (_nanowell(from_later=[1], cohort=True), {}),
    "multivariate": ({"multivariate": {"mode": "pca", "feature_cols": ["a"], "timepoints": [0, 24.0],
                                       "standardize": False, "cluster_count": 3, "facet_value_col": ""}}, {}),
    "a saved view": ({"view_state": {"schema_version": 1, "use_sem": True, "time_scale": 1, "time_offset": 0,
                                     "focus_timepoint": None, "selected_wells": ["A02"], "active_metric": "",
                                     "export_style_prefs": {}, "export_axis_prefs": {}, "tabs": {},
                                     "from_later": 5}}, {}),
    "heat map": ({"heatmap_layouts": {"layouts": [_LAYOUT], "settings": {"cmap": "magma", "vmin": None,
                                                                         "tp_value": 24, "repset_avg": True}}}, {}),
    "export groups of the older slots": ({"export_groups": {"line": [{"name": "g", "members": ["a"]}],
                                                            "bar": [{"name": "h", "solo_wells": ["a1"]}]}}, {}),
    "definitions before selections": ({}, {"sample_definitions": {
        "rep_sets": [{"name": "r", "wells": ["a1", "A02"]}], "groups": [{"name": "g", "members": ["r"]}],
        "well_labels": {"A01": "x", "A02": ""}}}),
    "definitions": ({}, {"sample_definitions": {
        "schema_version": 2, "selections": [{"id": "a", "name": "a", "wells": ["A01"], "replicates": [["A01"]],
                                             "labels": {}, "later": 1}],
        "current_id": "a", "well_labels": {}, "notes": "", "plot_groups": [{"id": "p", "name": "p", "wells": ["A1"]}]}}),
    "variables": ({}, {"variables": {"version": 1, "variables": [
        {"id": "d", "name": "Dose", "kind": "number", "unit": "nM",
         "values": [{"id": "v", "label": "1", "number": None}, {"id": "w", "label": "2", "number": 2}]}],
        "assignments": {"d": {"A01": "w", "H12": "v"}}}}),
    "gates": ({}, {"cell_gating": {"thresh_frac_on": {"gfp": 11.0}, "fov_selection": ["1"]}}),
    "ratios": ({"ratios": [{"name": "r", "numerator_channel": "gfp", "denominator_channel": "mcherry"}]}, {}),
}


def _dataset(root, sections, blocks, encoding="utf-8"):
    build_mini_dataset(root)
    info = json.loads((root / INFO).read_text())
    info.update(blocks)
    (root / INFO).write_text(json.dumps(info))
    (root / DOC).write_text(json.dumps({"schema_version": 1, **sections}), encoding=encoding)
    return root


def _save_everything(ctx, window):
    for name in ("multivariate", "nanowell"):
        window._persistence.load(name)
    for name in sorted(build_persistence_registry(ctx)._save):
        window._persistence.save(name)
    cell_gating_controller.save_to_pipeline_info(ctx)
    ctx.persistence.flush_all()


def _load_and_save(shell, qtbot, root):
    ctx, window, said = shell
    said.clear()
    load_controller.load_directory(ctx, root)
    _save_everything(ctx, window)
    qtbot.wait(1)
    complaints = [line for line in said
                  if any(word in line for word in ("unreadable", "kept as", "missing", "could not", "Could not"))]
    assert not complaints, complaints
    assert not sorted(root.glob("*.unreadable-*")), said


@pytest.mark.parametrize("case", sorted(HEALTHY))
def test_healthy_saved_work_gets_no_message_and_no_copy(shell, qtbot, tmp_path, case):
    _load_and_save(shell, qtbot, _dataset(tmp_path / "x", *HEALTHY[case]))


def test_what_the_pages_write_by_default_is_all_taken():
    for state in (NanowellState, MultivariateState):
        lost: list = []
        state().apply_config(json.loads(json.dumps(state().to_config())), lost=lost)
        assert lost == []


def test_a_byte_order_mark_on_the_saved_work_is_no_damage(shell, qtbot, tmp_path):
    _load_and_save(shell, qtbot, _dataset(tmp_path / "x", *HEALTHY["ratios"], encoding="utf-8-sig"))
