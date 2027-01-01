"""Saved work a load did not get, or got only in part, is named and copied before it is saved over."""

from __future__ import annotations

import json

import pytest

pytest.importorskip("PySide6")

from datasets.core.inclusion_carry import InclusionSource, carry_inclusion  # noqa: E402
from review.core import load_controller, view_state_controller  # noqa: E402
from review.core.persistence_domains import build_persistence_registry  # noqa: E402
from review.domain.saved_shapes import usable_heat_map_settings  # noqa: E402
from review.domain.viewer_state import SAVED_BLOCKS  # noqa: E402
from review.features.multivariate.state import MultivariateState  # noqa: E402
from review.features.nanowell.state import NanowellState  # noqa: E402
from review.persistence import _doc, keep_copy, losses, sample_variables  # noqa: E402
from tests.test_a_damaged_curation_file_is_kept import _copies  # noqa: E402
from tests.test_saved_blocks_and_rows_are_kept import (  # noqa: E402, F401
    COPY, DOC, GOOD_BLOCKS, INFO, _dataset, _edit_definitions, _edit_gates, _edit_variables, _gap_line, shell,
)

DOC_COPY = "persistence.unreadable-1.json"


@pytest.mark.parametrize("edit", [_edit_definitions, _edit_variables], ids=["definitions", "variables"])
def test_a_sidecar_that_was_not_there_at_opening_is_copied_before_its_block_is_replaced(shell, tmp_path, edit):
    ctx, window, _said = shell
    x = _dataset(tmp_path, "x", GOOD_BLOCKS)
    later = (x / INFO).read_bytes()
    (x / INFO).unlink()
    load_controller.load_directory(ctx, x)
    (x / INFO).write_bytes(later)

    edit(ctx, window)
    ctx.persistence.flush_all()

    assert _copies(x) == [COPY] and (x / COPY).read_bytes() == later


def _stop(*_a, **_k):
    raise RuntimeError("injected")


def test_a_block_whose_loader_got_nothing_is_still_owed(shell, tmp_path):
    """The loader runs while the file cannot be read; the file is repaired before the first save."""
    ctx, window, _said = shell
    x = _dataset(tmp_path, "x", GOOD_BLOCKS)
    good = (x / INFO).read_bytes()
    load_controller.load_directory(ctx, x)
    (x / INFO).write_text("{")
    sample_variables.load_from_data_dir(ctx)
    (x / INFO).write_bytes(good)

    _edit_variables(ctx, window)
    ctx.persistence.flush_all()

    assert _copies(x) == [COPY] and (x / COPY).read_bytes() == good


def test_a_definitions_loader_that_raises_is_named_and_its_block_kept(shell, tmp_path):
    ctx, window, said = shell
    x = _dataset(tmp_path, "x", GOOD_BLOCKS)
    content = (x / INFO).read_bytes()
    window._load_sample_definitions_from_pipeline_info = _stop
    load_controller.load_directory(ctx, x)

    assert "sample definitions" in _gap_line(said), said[-3:]
    _edit_definitions(ctx, window)
    ctx.persistence.flush_all()
    assert _copies(x) == [COPY] and (x / COPY).read_bytes() == content


@pytest.mark.parametrize("module, name", [("plot_groups", "saved selections"), ("line_order", "line order")])
def test_a_section_loader_that_raises_is_named_and_the_section_kept(shell, tmp_path, monkeypatch, module, name):
    ctx, window, said = shell
    doc = {"plot_groups": [{"id": "a", "name": "a", "wells": ["A01"]}], "line_order": {"wells": ["A02"]}}
    x = _dataset(tmp_path, "x", doc=doc)
    content = (x / DOC).read_bytes()
    monkeypatch.setattr(f"review.persistence.{module}.load_from_data_dir", _stop)
    window._persistence = build_persistence_registry(ctx)

    load_controller.load_directory(ctx, x)
    assert name in _gap_line(said), said[-3:]
    window._persistence.save(module)

    assert _copies(x) == [DOC_COPY] and (x / DOC_COPY).read_bytes() == content


def _definitions(**block):
    return {"sample_definitions": {"schema_version": 2, "selections": [], "plot_groups": [], **block}}


def _group(wells):
    return [{"id": "a", "name": "a", "wells": ["A01"]}, {"id": "b", "name": "b", "wells": wells}]


def _number_as_text():
    return {"variables": {"version": 1, "variables": [{"id": "d", "name": "D", "kind": "number", "values": [
        {"id": "v", "label": "1", "number": "1"}]}], "assignments": {}}}


#: ``case: (sections, blocks, what the load says)``.
INSIDE = {
    "selection wells as text": ({}, _definitions(selections=_group("A02")), "sample definitions: 1 of 2"),
    "selection wells as a number": ({}, _definitions(selections=_group(7)), "sample definitions: 1 of 2"),
    "a selection member that is no text": ({}, _definitions(selections=_group(["A02", 5])), "sample definitions: 1 of 2"),
    "replicates of another type": ({}, _definitions(selections=[
        {"id": "a", "wells": ["A01"], "replicates": "two"}]), "sample definitions: 1 of 1"),
    "a block group member": ({}, _definitions(plot_groups=_group(["A02", None])), "sample definitions: 1 of 2"),
    "a document group member": ({"plot_groups": _group(["A02", 3])}, {}, "saved selections: 1 of 2"),
    "a number as text": ({}, _number_as_text(), "sample variables: 1 of 2"),
    "a row of an old block": ({}, {"sample_definitions": {"rep_sets": [{"name": "r", "wells": ["A01"]}, 5]}},
                              "sample definitions: 1 of 2"),
    "an infinite count": ({"multivariate": {"cluster_count": float("inf"), "mode": "pca"}}, {},
                          "Multivariate settings: 1 of 2 values"),
    "values that are a number": ({}, {"variables": {"version": 1, "variables": [
        {"id": "d", "name": "D", "values": 5}]}}, "sample variables: 1 of 2"),
    "style preferences of another type": ({"view_state": {"export_style_prefs": 5, "use_sem": True}}, {},
                                          "saved view: 1 of 2 values"),
    "axis preferences of another type": ({"view_state": {"export_axis_prefs": [1]}}, {}, "saved view: 1 of 1 value"),
    "a focused timepoint that is no number": ({"view_state": {"focus_timepoint": "noon", "use_sem": True}}, {},
                                              "saved view: 1 of 2 values"),
    "a saved plot's settings": ({"saved_plots": [{"id": "a", "params": {}}, {"id": "b", "params": 5}]}, {},
                                "Saved Plots: 1 of 2"),
    "a ratio that is no record": ({"ratios": [{"name": "r", "numerator_channel": "a", "denominator_channel": "b"},
                                              {"name": "s"}]}, {}, "ratios: 1 of 2"),
    "a heat-map cell": ({"heatmap_layouts": {"layouts": [{"name": "m", "rows": 1, "cols": 1, "cells": [
        {"row": 5, "col": 0, "wells": ["A01"]}]}], "settings": {"vmin": "low"}}}, {}, "2 of 3 values"),
    "an export group's members": ({"export_groups": {"line": [{"name": "g", "members": None, "solo_wells": 5}]}}, {},
                                  "1 of 1"),
    "a line order entry": ({"line_order": {"wells": ["A01", 5]}}, {}, "line order: 1 of 2 values"),
    "a value that is no record": ({}, {"variables": {"variables": [{"id": "d", "name": "D", "values": [5]}],
                                                    "assignments": {"d": {"A01": "gone"}}}}, "sample variables: 2 of"),
}


@pytest.mark.parametrize("case", sorted(INSIDE))
def test_a_bad_value_inside_a_record_is_named_and_the_file_kept(shell, tmp_path, case):
    ctx, window, said = shell
    sections, blocks, line = INSIDE[case]
    x = _dataset(tmp_path, "x", blocks, doc=sections or None)
    path = x / (DOC if sections else INFO)
    content = path.read_bytes()

    load_controller.load_directory(ctx, x)

    assert line in _gap_line(said), said[-3:]
    if sections:
        _doc.set_section(ctx, next(iter(sections)), None)
        assert (x / DOC_COPY).read_bytes() == content
    else:
        (_edit_definitions if "sample_definitions" in blocks else _edit_variables)(ctx, window)
        ctx.persistence.flush_all()
        assert (x / COPY).read_bytes() == content


def test_a_view_value_that_cannot_be_read_is_not_applied(shell, tmp_path):
    ctx, _window, _said = shell
    plain = _dataset(tmp_path, "plain")
    load_controller.load_directory(ctx, plain)
    default = view_state_controller.snapshot(ctx)["use_sem"]
    wrong = 0.0 if default else "yes"                # bool() of it is the other setting
    x = _dataset(tmp_path, "x", doc={"view_state": {"use_sem": wrong}})

    load_controller.load_directory(ctx, x)

    assert view_state_controller.snapshot(ctx)["use_sem"] is default


def test_a_reader_that_raises_while_counting_does_not_fail_the_load(shell, tmp_path, monkeypatch):
    ctx, _window, said = shell
    x = _dataset(tmp_path, "x", doc={"ratios": [1]})
    monkeypatch.setattr(losses, "ratios_from_dict", _stop)
    monkeypatch.setattr(losses, "_BLOCKS", {"variables": _stop})
    (x / INFO).write_text(json.dumps({**json.loads((x / INFO).read_text()), "variables": {}}))

    load_controller.load_directory(ctx, x)

    assert "ratios: 1 of 1 record unreadable" in _gap_line(said), said[-3:]
    assert "sample variables: 1 of 1 record unreadable" in _gap_line(said), said[-3:]


def test_a_sidecar_with_a_byte_order_mark_gets_no_copy_and_no_claim_of_one(shell, tmp_path):
    ctx, window, said = shell
    x = _dataset(tmp_path, "x", GOOD_BLOCKS)
    content = b"\xef\xbb\xbf" + (x / INFO).read_bytes()
    (x / INFO).write_bytes(content)
    load_controller.load_directory(ctx, x)

    _edit_variables(ctx, window)
    ctx.persistence.flush_all()

    assert (x / INFO).read_bytes() == content and _copies(x) == []
    assert not [line for line in said if "It was kept as" in line], said


def test_once_the_copy_is_made_the_file_this_session_wrote_is_not_parsed_again(shell, tmp_path, monkeypatch):
    ctx, window, _said = shell
    x = _dataset(tmp_path, "x", GOOD_BLOCKS)
    with monkeypatch.context() as m:
        m.setattr(load_controller, "_open_wells", _stop)
        with pytest.raises(RuntimeError, match="injected"):
            load_controller.load_directory(ctx, x)
    _edit_definitions(ctx, window)
    ctx.persistence.flush_all()
    parsed = []
    real = _doc.parsed
    monkeypatch.setattr(_doc, "parsed", lambda *a: parsed.append(a) or real(*a))
    marked = []
    mark = keep_copy.section_mark
    monkeypatch.setattr(keep_copy, "section_mark", lambda *a: marked.append(a) or mark(*a))

    for edit in (_edit_definitions, _edit_variables, _edit_gates, _edit_definitions):
        edit(ctx, window)
        ctx.persistence.flush_all()

    assert parsed == [] and marked == [] and _copies(x) == [COPY]


def test_a_block_written_while_another_is_still_owed_is_known_at_the_next_save(shell, tmp_path):
    ctx, window, _said = shell
    x = _dataset(tmp_path, "x", GOOD_BLOCKS)
    info = json.loads((x / INFO).read_text())
    (x / INFO).unlink()
    load_controller.load_directory(ctx, x)
    for block in ("sample_definitions", "variables"):
        del info[block]
    (x / INFO).write_text(json.dumps(info))             # what appeared holds the gates only

    for _ in range(2):
        _edit_definitions(ctx, window)
        ctx.persistence.flush_all()

    assert _copies(x) == []


def test_every_saved_block_and_view_key_has_a_way_to_report_its_losses(shell):
    ctx, _window, _said = shell
    assert set(SAVED_BLOCKS) == set(losses._BLOCKS) | {"cell_gating"}
    assert set(_doc.SECTION_TYPES) == set(losses._SECTIONS) | set(losses._PAGE_SECTIONS) | {"view_state"}
    written = set(view_state_controller.snapshot(ctx))
    assert written - {"schema_version", "member_names_are_variable_names", "unit_on_numbers_only"} <= set(view_state_controller.VIEW_VALUES)


#: Valid JSON that is the right value of no setting.
_WRONG = [[None]]


@pytest.mark.parametrize("kind", [NanowellState, MultivariateState], ids=["nanowell", "multivariate"])
def test_every_setting_of_a_page_reports_a_value_it_cannot_read(kind):
    for key in kind().to_config():
        lost: list = []
        kind().apply_config({key: _WRONG}, lost=lost)
        assert lost == [key], key


def test_every_saved_view_and_heat_map_value_reports_what_it_cannot_read():
    for key in view_state_controller.VIEW_VALUES:
        lost: list = []
        kept = view_state_controller.usable_view({key: 1j}, lost)
        assert lost == [key] and (key in kept) == (key == "focus_timepoint"), key
    for key in ("cmap", "scale_mode", "repset_avg", "log_scale", "show_error", "label_from_sample_map", "vmin",
                "vmax", "tp_index", "tp_value"):
        lost = []
        assert usable_heat_map_settings({key: _WRONG}, lost) == {} and lost == [key], key


def test_a_dataset_tool_reads_a_source_with_a_byte_order_mark(tmp_path):
    for name in ("source", "dest"):
        (tmp_path / name).mkdir()
    (tmp_path / "source" / DOC).write_text(json.dumps({"crop_region": {"x": 1}}), encoding="utf-8-sig")
    (tmp_path / "source" / "qc_params.json").write_text(json.dumps({"min_area": 5}), encoding="utf-8-sig")

    carry_inclusion([InclusionSource(tmp_path / "source", "dataset 1")], tmp_path / "dest", lambda _line: None)

    carried = json.loads((tmp_path / "dest" / DOC).read_text())
    assert carried == {"crop_region": {"x": 1}, "qc_params": {"min_area": 5}}
