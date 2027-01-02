"""What this session wrote into ``pipeline_info.json`` stays known as its own whatever another writer of the file does, and
what another writer put there never passes for it. Real loads, real savers and real files."""

from __future__ import annotations

import json

import pytest

pytest.importorskip("PySide6")

from pipeline import io as pipeline_io  # noqa: E402
from pipeline.run_report import merge_into_pipeline_info  # noqa: E402
from review.core import cell_gating_controller, load_controller, view_state_controller  # noqa: E402
from review.domain.sample_variables import from_block  # noqa: E402
from review.persistence import _io, smfish  # noqa: E402
from review.persistence.checked_update import replace_blocks  # noqa: E402
from tests.test_a_damaged_curation_file_is_kept import _copies  # noqa: E402
from tests.test_saved_blocks_and_rows_are_kept import (  # noqa: E402, F401
    COPY, GOOD_BLOCKS, INFO, _agent, _block, _copy_setup, _dataset, _definitions, _edit_definitions, _edit_gates, _explicit_save,
    _gap_line, _said_kept, _selection, _stop, shell,
)

UNREAD = "could not be read in full when this dataset was opened"


def _name_a_variable(ctx, window, name):
    block = json.loads(json.dumps(GOOD_BLOCKS["variables"]))
    block["variables"][0]["name"] = name
    ctx.state.selection.variables = from_block(block)
    window._persistence.save("sample_variables")
    ctx.persistence.flush_all()


def _name_a_selection(ctx, window, name):
    ctx.state.selection.selections = [_selection(name, "A02")]
    window._persistence.save("sample_definitions")
    ctx.persistence.flush_all()


def _kept_lines(said):
    return [line for line in said if "It was kept as" in line]


def _one_bad_row(tmp_path, **blocks):
    return _dataset(tmp_path, "x", {**GOOD_BLOCKS, "sample_definitions": _definitions(_selection("X_GROUP", "A01"), 5),
                                    **blocks})


def _save_a_spot_threshold(ctx, root, number):
    smfish.save_threshold(ctx, "cy5", 100.0 + number)
    assert _block(root, "smfish_thresholds") == {"cy5": 100.0 + number}


def _end_a_run(_ctx, root, number):
    merge_into_pipeline_info(root / INFO, {"run_report": {"wells": number}},
                             atomic_writer=pipeline_io._safe_atomic_text_write)
    assert _block(root, "run_report") == {"wells": number}


OTHER_WRITERS = {"a spot threshold": _save_a_spot_threshold, "the end of a run": _end_a_run}


@pytest.mark.parametrize("other", sorted(OTHER_WRITERS))
def test_a_dataset_that_had_no_sidecar_is_saved_without_a_copy(shell, tmp_path, other):
    ctx, window, said = shell
    x = _dataset(tmp_path, "x")
    (x / INFO).unlink()
    load_controller.load_directory(ctx, x)

    for number in range(4):
        _name_a_variable(ctx, window, f"DOSE_{number}")
        OTHER_WRITERS[other](ctx, x, number)
    _name_a_variable(ctx, window, "LAST")

    assert _copies(x) == [] and _kept_lines(said) == []
    assert _block(x, "variables")["variables"][0]["name"] == "LAST"


@pytest.mark.parametrize("other", sorted(OTHER_WRITERS))
def test_a_bad_row_is_copied_once_whatever_else_writes_the_file(shell, tmp_path, other):
    ctx, window, said = shell
    x = _one_bad_row(tmp_path)
    content = (x / INFO).read_bytes()
    load_controller.load_directory(ctx, x)

    for number in range(4):
        _name_a_selection(ctx, window, f"GROUP_{number}")
        _name_a_variable(ctx, window, f"DOSE_{number}")
        _edit_gates(ctx, window)
        OTHER_WRITERS[other](ctx, x, number)

    assert _copies(x) == [COPY] and (x / COPY).read_bytes() == content
    assert _kept_lines(said) == [_said_kept("sample definitions", UNREAD)]


@pytest.mark.parametrize("save", [_explicit_save, _copy_setup, _agent], ids=["Save", "a setup copy", "the agent"])
def test_what_every_other_writer_of_definitions_writes_is_known_too(shell, tmp_path, save):
    ctx, window, said = shell
    x = _one_bad_row(tmp_path)
    load_controller.load_directory(ctx, x)
    for number in range(2):
        save(ctx)
        _save_a_spot_threshold(ctx, x, number)
    _name_a_selection(ctx, window, "LAST")

    assert _copies(x) == [COPY] and len(_kept_lines(said)) == 1


def test_gates_this_session_saved_are_known_after_another_writer(shell, tmp_path):
    ctx, _window, said = shell
    x = _dataset(tmp_path, "x", {**GOOD_BLOCKS, "cell_gating": {**GOOD_BLOCKS["cell_gating"],
                                                               "thresh_frac_on": {"gfp": 11.0, "nir": "high"}}})
    load_controller.load_directory(ctx, x)
    for number in range(3):
        ctx.state.cell_gating.fov_selection = {str(number + 1)}
        cell_gating_controller.save_to_pipeline_info(ctx)
        assert _block(x, "cell_gating")["fov_selection"] == [str(number + 1)]
        _save_a_spot_threshold(ctx, x, number)

    assert _copies(x) == [COPY] and _kept_lines(said) == [_said_kept("gates and ON cutoffs", UNREAD)]


def test_the_agent_makes_no_claim_about_a_block_it_wrote_when_another_block_changed(shell, tmp_path):
    ctx, window, said = shell
    x = _one_bad_row(tmp_path, variables={**GOOD_BLOCKS["variables"],
                                          "variables": [*GOOD_BLOCKS["variables"]["variables"], 5]})
    load_controller.load_directory(ctx, x)
    _name_a_selection(ctx, window, "MINE")
    _name_a_variable(ctx, window, "MINE")
    info = json.loads((x / INFO).read_text())
    (x / INFO).write_text(json.dumps({**info, "variables": GOOD_BLOCKS["variables"]}))      # another window's edit
    theirs = (x / INFO).read_bytes()

    for name in ("AGENT_1", "AGENT_2"):
        replace_blocks(ctx, x / INFO, {"sample_definitions": _definitions(_selection(name, "A01"))},
                       {"sample_definitions": _block(x, "sample_definitions")})
    assert _copies(x) == [COPY] and len(_kept_lines(said)) == 1

    _name_a_variable(ctx, window, "MINE_AGAIN")
    second = json.loads((x / "pipeline_info.unreadable-2.json").read_text())
    assert second["variables"] == json.loads(theirs)["variables"] and len(_copies(x)) == 2
    assert _kept_lines(said)[1:] == [_said_kept("sample variables", UNREAD, copy="pipeline_info.unreadable-2.json")]


def _write_in_the_gap(monkeypatch, write):
    """Run *write* once after a save has looked at the file and before it reads it to change it."""
    real = _io._update_json_now
    owed = [write]

    def update(path, mutate, **kwargs):
        if owed:
            owed.pop()()
        return real(path, mutate, **kwargs)

    monkeypatch.setattr(_io, "_update_json_now", update)


def test_what_another_window_writes_between_the_check_and_the_write_is_still_owed_a_copy(shell, tmp_path, monkeypatch):
    ctx, window, _said = shell
    x = _one_bad_row(tmp_path, variables={**GOOD_BLOCKS["variables"],
                                          "variables": [*GOOD_BLOCKS["variables"]["variables"], 5]})
    load_controller.load_directory(ctx, x)
    _name_a_selection(ctx, window, "MINE")
    _name_a_variable(ctx, window, "MINE")
    assert _copies(x) == [COPY]

    def other_window():
        info = json.loads((x / INFO).read_text())
        (x / INFO).write_text(json.dumps({**info, "variables": GOOD_BLOCKS["variables"]}))

    _write_in_the_gap(monkeypatch, other_window)
    _name_a_selection(ctx, window, "MINE_TOO")
    assert _block(x, "variables") == GOOD_BLOCKS["variables"]
    _name_a_variable(ctx, window, "MINE_AGAIN")

    assert json.loads((x / "pipeline_info.unreadable-2.json").read_text())["variables"] == GOOD_BLOCKS["variables"]


def test_a_sidecar_that_returns_between_the_check_and_the_write_is_still_owed_a_copy(shell, tmp_path, monkeypatch):
    ctx, window, _said = shell
    blocks = {key: GOOD_BLOCKS[key] for key in ("sample_definitions", "cell_gating")}
    x = _dataset(tmp_path, "x", blocks)
    content = (x / INFO).read_bytes()
    (x / INFO).unlink()
    load_controller.load_directory(ctx, x)

    _write_in_the_gap(monkeypatch, lambda: (x / INFO).write_bytes(content))
    _name_a_variable(ctx, window, "MINE")
    _edit_definitions(ctx, window)
    ctx.persistence.flush_all()

    assert _copies(x) == [COPY]
    assert json.loads((x / COPY).read_text())["sample_definitions"] == blocks["sample_definitions"]


def test_a_gates_loader_that_raises_is_named_and_its_block_kept(shell, tmp_path):
    ctx, window, said = shell
    x = _dataset(tmp_path, "x", GOOD_BLOCKS)
    content = (x / INFO).read_bytes()
    window._load_gating_from_pipeline_info = _stop
    load_controller.load_directory(ctx, x)

    assert "gates and ON cutoffs" in _gap_line(said), said[-3:]
    _edit_gates(ctx, window)
    assert _copies(x) == [COPY] and (x / COPY).read_bytes() == content


_VALUE = {"id": "v", "label": "1", "number": None}
_VARIABLE = {"id": "d", "name": "D", "kind": "text", "values": [_VALUE]}

#: ``case: (sections, blocks, what the load says)``.
INSIDE = {
    "an export group's member": ({"export_groups": {"line": [{"name": "g", "members": ["a", 5]}]}}, {},
                                 "Batch Export groups: 1 of 1 record"),
    "a group of an unknown replicate set": ({}, {"sample_definitions": {
        "rep_sets": [{"name": "a", "wells": ["A01"]}], "groups": [{"name": "g", "members": ["a", "gone"]}]}},
        "sample definitions: 1 of 2 records"),
    "assignments that are no table": ({}, {"variables": {"variables": [_VARIABLE], "assignments": ["A01"]}},
                                      "sample variables: 1 of 2 records"),
    "assignments of an unknown variable": ({}, {"variables": {
        "variables": [_VARIABLE], "assignments": {"d": {"A01": "v"}, "gone": {"A01": "v", "A02": "v"}}}},
        "sample variables: 2 of 5 records"),
    "a heat map with endless rows": ({"heatmap_layouts": {"layouts": [
        {"name": "a", "rows": float("inf"), "cols": 1}, {"name": "b", "rows": 1, "cols": 1}]}}, {},
        "1 of 2 values"),
}


@pytest.mark.parametrize("case", sorted(INSIDE))
def test_a_bad_value_inside_a_record_is_named(shell, tmp_path, case):
    ctx, _window, said = shell
    sections, blocks, line = INSIDE[case]
    load_controller.load_directory(ctx, _dataset(tmp_path, "x", blocks, doc=sections or None))
    assert line in _gap_line(said), said[-3:]


def test_the_good_names_of_a_damaged_list_in_the_saved_view_are_used(shell, tmp_path):
    ctx, _window, said = shell
    x = _dataset(tmp_path, "x", doc={"view_state": {"selected_wells": ["A01", 5], "line_order_wells": ["A02", None],
                                                    "line_order_rsets": ["a"]}})
    load_controller.load_directory(ctx, x)

    assert ctx.state.selection.selected_wells == {"A01"} and ctx.state.plot.line_order_wells == ["A02"]
    gaps = _gap_line(said)
    assert "saved view: 2 of 3 values unreadable" in gaps and "draw order" not in gaps, gaps


def test_a_restored_plot_says_which_settings_it_could_not_read(shell, tmp_path):
    ctx, _window, _said = shell
    load_controller.load_directory(ctx, _dataset(tmp_path, "x"))
    ctx.state.selection.selected_wells = {"A02"}

    failed = view_state_controller.restore(ctx, {
        "selected_wells": [5], "line_order_rsets": 5, "line_order_wells": 5, "significance_label_mode": "odd",
        "time_scale": "x", "focus_timepoint": "noon"})

    assert failed == ["selected wells", "draw order", "significance label mode", "time scale", "focus timepoint"]
    assert ctx.state.selection.selected_wells == {"A02"}
