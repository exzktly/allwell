"""A saved block of ``pipeline_info.json`` that a load did not read, and a bad row among good ones are
copied beside the file before they are saved over; the load says what it could not use. A good dataset gets neither.

Driven through ``load_controller.load_directory`` with a production ``ViewerContext``, each domain's real loader and saver
and real files.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6")

from review.core import cell_gating_controller, load_controller, sample_definitions_controller  # noqa: E402
from review.core.persistence_domains import build_persistence_registry  # noqa: E402
from review.persistence import _doc, recipe  # noqa: E402
from review.persistence.checked_update import replace_blocks  # noqa: E402
from tests.fixtures.mini_dataset import build_mini_dataset  # noqa: E402
from tests.test_a_damaged_curation_file_is_kept import _copies  # noqa: E402
from tests.test_a_dataset_load_that_fails_part_way import build_shell  # noqa: E402

DOC = _doc.PERSISTENCE_FILENAME
INFO = "pipeline_info.json"
COPY = "pipeline_info.unreadable-1.json"


@pytest.fixture
def shell(qtbot, monkeypatch):
    ctx, window, said = build_shell(qtbot, monkeypatch)
    window._load_sample_definitions_from_pipeline_info = lambda: sample_definitions_controller.load_from_pipeline_info(ctx)
    window._load_gating_from_pipeline_info = lambda: cell_gating_controller.load_from_pipeline_info(ctx)
    return ctx, window, said


def _selection(name, well):
    return {"id": name, "name": name, "color": "#112233", "hidden": False, "wells": [well], "replicates": None,
            "source": "user"}


def _definitions(*rows):
    return {"schema_version": 2, "selections": [*rows], "current_id": "X_GROUP", "well_labels": {"A01": "x"},
            "notes": "", "plot_groups": []}


GOOD_BLOCKS = {
    "sample_definitions": _definitions(_selection("X_GROUP", "A01")),
    "variables": {"version": 1, "variables": [{"id": "dose", "name": "X_DOSE", "kind": "text", "unit": "",
                                               "values": [{"id": "lo", "label": "lo", "number": None}]}],
                  "assignments": {"dose": {"A01": "lo"}}},
    "cell_gating": {"thresh_frac_on": {"gfp": 11.0}, "fov_selection": ["1"]},
}


def _dataset(tmp_path, name, blocks=None, doc=None):
    root = build_mini_dataset(tmp_path / name)
    info = json.loads((root / INFO).read_text())
    info.update(blocks or {})
    (root / INFO).write_text(json.dumps(info))
    if doc is not None:
        (root / DOC).write_text(json.dumps({"schema_version": 1, **doc}))
    return root


def _edit_definitions(ctx, window):
    ctx.state.selection.selections = [_selection("NEW_GROUP", "A02")]
    window._persistence.save("sample_definitions")


def _edit_variables(ctx, window):
    ctx.state.selection.variables = None
    window._persistence.save("sample_variables")


def _edit_gates(ctx, window):
    ctx.state.cell_gating.fov_selection = {"2"}
    cell_gating_controller.save_to_pipeline_info(ctx)


EDITS = {"sample_definitions": (_edit_definitions, "sample definitions"),
         "variables": (_edit_variables, "sample variables"),
         "cell_gating": (_edit_gates, "gates and ON cutoffs")}


def _block(root, key):
    return json.loads((root / INFO).read_text()).get(key)


def _stop(*_a, **_k):
    raise RuntimeError("injected")


def _fail_the_load(ctx, monkeypatch, root):
    with monkeypatch.context() as m:
        m.setattr(load_controller, "_open_wells", _stop)
        with pytest.raises(RuntimeError, match="injected"):
            load_controller.load_directory(ctx, root)


def _said_kept(name, why="was not read, because this dataset did not finish loading", file=INFO, copy=COPY):
    return f"{file} ({name}) {why}. It was kept as {copy} before saving over it."


@pytest.mark.parametrize("block", sorted(EDITS))
def test_the_first_edit_after_a_failed_load_keeps_the_saved_block(shell, qtbot, tmp_path, monkeypatch, block):
    ctx, window, said = shell
    y = _dataset(tmp_path, "y")
    x = _dataset(tmp_path, "x", GOOD_BLOCKS)
    content = (x / INFO).read_bytes()
    load_controller.load_directory(ctx, y)
    _fail_the_load(ctx, monkeypatch, x)
    assert _copies(x) == []
    edit, name = EDITS[block]

    edit(ctx, window)
    qtbot.wait(1)

    assert _block(x, block) != GOOD_BLOCKS[block]
    assert _copies(x) == [COPY] and (x / COPY).read_bytes() == content, said[-3:]
    assert said[-1] == _said_kept(name), said[-3:]
    edit(ctx, window)
    assert _copies(x) == [COPY], "what this session wrote is not copied again"


def test_each_block_is_judged_on_its_own(shell, qtbot, tmp_path, monkeypatch):
    """One copy holds all three; a block repaired by hand afterwards is copied again."""
    ctx, window, _said = shell
    x = _dataset(tmp_path, "x", GOOD_BLOCKS)
    _fail_the_load(ctx, monkeypatch, x)
    _edit_definitions(ctx, window)
    _edit_variables(ctx, window)
    assert _copies(x) == [COPY], "the first copy holds this block too"
    info = json.loads((x / INFO).read_text())
    info["cell_gating"] = {"thresh_frac_on": {"gfp": 77.0}}           # by hand, after the copy
    (x / INFO).write_text(json.dumps(info))
    repaired = (x / INFO).read_bytes()

    _edit_gates(ctx, window)

    second = "pipeline_info.unreadable-2.json"
    assert _copies(x) == [COPY, second] and (x / second).read_bytes() == repaired


def test_no_copy_can_be_made_so_the_block_is_left_as_it_is(shell, qtbot, tmp_path, monkeypatch):
    ctx, window, said = shell
    x = _dataset(tmp_path, "x", GOOD_BLOCKS)
    _fail_the_load(ctx, monkeypatch, x)
    content = (x / INFO).read_bytes()

    def _refuse(_p):
        raise OSError("disk full")

    monkeypatch.setattr("review.persistence.keep_copy.keep_copy", _refuse)
    for edit, _name in EDITS.values():
        edit(ctx, window)

    assert (x / INFO).read_bytes() == content and ctx.state.cell_gating.unsaved
    assert any("no copy of it could be made: disk full" in line for line in said), said[-3:]


def test_a_block_read_before_the_load_stopped_needs_no_copy(shell, qtbot, tmp_path, monkeypatch):
    ctx, window, _said = shell
    x = _dataset(tmp_path, "x", GOOD_BLOCKS)
    with monkeypatch.context() as m:
        m.setattr(load_controller, "_kick_off_gating_owing", _stop)
        with pytest.raises(RuntimeError, match="injected"):
            load_controller.load_directory(ctx, x)

    for edit, _name in EDITS.values():
        edit(ctx, window)

    assert _copies(x) == []


BAD_BLOCKS = {
    "sample_definitions": (_definitions(_selection("X_GROUP", "A01"), "junk", _selection("SECOND", "A02")),
                           "sample definitions: 1 of 4 records unreadable"),
    "variables": ({**GOOD_BLOCKS["variables"], "variables": [*GOOD_BLOCKS["variables"]["variables"], {"name": "no id"}]},
                  "sample variables: 1 of 4 records unreadable"),
    "cell_gating": ({"thresh_frac_on": {"gfp": "high", "nir": 12.0}}, "ThreshFracOn: 1 of 2 values unreadable"),
}


def _gap_line(said):
    return next((line for line in said if line.startswith("Loaded with ")), "")


def test_a_bad_row_in_a_block_is_named_by_the_load_and_the_file_is_kept(shell, qtbot, tmp_path):
    ctx, window, said = shell
    x = _dataset(tmp_path, "x", {key: value for key, (value, _line) in BAD_BLOCKS.items()})
    content = (x / INFO).read_bytes()

    load_controller.load_directory(ctx, x)

    assert all(line in _gap_line(said) for _value, line in BAD_BLOCKS.values()), _gap_line(said)
    assert _copies(x) == []
    for edit, _name in EDITS.values():
        edit(ctx, window)
    assert _copies(x) == [COPY] and (x / COPY).read_bytes() == content


def test_a_block_of_the_wrong_type_is_kept(shell, qtbot, tmp_path):
    ctx, window, _said = shell
    x = _dataset(tmp_path, "x", {"sample_definitions": ["X_GROUP"]})
    content = (x / INFO).read_bytes()
    load_controller.load_directory(ctx, x)

    _edit_definitions(ctx, window)

    assert _copies(x) == [COPY] and (x / COPY).read_bytes() == content


def test_a_record_that_could_not_be_read_at_all_and_was_repaired_since_is_kept(shell, qtbot, tmp_path):
    ctx, window, _said = shell
    x = _dataset(tmp_path, "x")
    good = (x / INFO).read_text()
    (x / INFO).write_text("{")
    load_controller.load_directory(ctx, x)
    repaired = json.dumps({**json.loads(good), "sample_definitions": GOOD_BLOCKS["sample_definitions"]}).encode()
    (x / INFO).write_bytes(repaired)

    _edit_definitions(ctx, window)

    assert _copies(x) == [COPY] and (x / COPY).read_bytes() == repaired


def _written(ctx, window):
    """Fill every saved thing through the app's own writers."""
    ctx.state.selection.selections = [_selection("X_GROUP", "A01")]
    ctx.state.selection.selected_wells = {"A02"}
    ctx.state.plot.line_order_wells = ["A02", "A01"]
    ctx.state.plot.focus_timepoint = 24.0
    ctx.state.cell_gating.fov_selection = {"1"}
    for name in ("multivariate", "nanowell"):
        window._persistence.load(name)
    for name in sorted(build_persistence_registry(ctx)._save):
        window._persistence.save(name)
    cell_gating_controller.save_to_pipeline_info(ctx)


def test_what_the_app_wrote_is_read_back_without_a_message_or_a_copy(shell, qtbot, tmp_path):
    ctx, window, said = shell
    x = _dataset(tmp_path, "x", GOOD_BLOCKS)
    load_controller.load_directory(ctx, x)
    _written(ctx, window)
    qtbot.wait(1)
    assert set(json.loads((x / DOC).read_text())) >= {"view_state", "heatmap_layouts", "nanowell", "multivariate",
                                                     "line_order", "plot_groups", "ratios"}
    said.clear()

    load_controller.load_directory(ctx, x)
    _written(ctx, window)

    assert not [line for line in said if "unreadable" in line or "kept as" in line or "missing" in line], said
    assert _copies(x) == [] and ctx.state.dataset.unread.keys() <= {"persistence.json", "cell_overrides.json",
                                                                   "cell_sets.json"}


def test_a_block_loaded_after_the_load_stopped_is_on_screen_and_needs_no_copy(shell, tmp_path, monkeypatch):
    ctx, _window, _said = shell
    x = _dataset(tmp_path, "x", GOOD_BLOCKS)
    _fail_the_load(ctx, monkeypatch, x)

    cell_gating_controller.load_from_pipeline_info(ctx)         # as a channel switch does
    _edit_gates(ctx, window=None)

    assert _copies(x) == []


def test_one_unusable_gate_value_alone_keeps_the_file(shell, tmp_path):
    ctx, window, _said = shell
    x = _dataset(tmp_path, "x", {"cell_gating": BAD_BLOCKS["cell_gating"][0]})
    content = (x / INFO).read_bytes()
    load_controller.load_directory(ctx, x)

    _edit_gates(ctx, window)

    assert _copies(x) == [COPY] and (x / COPY).read_bytes() == content


def _agent(ctx):
    replace_blocks(ctx, _info_path(ctx), {"sample_definitions": _definitions(_selection("NEW_GROUP", "A02"))}, {})


def _explicit_save(ctx):
    sample_definitions_controller.save_to_pipeline_info(ctx)


def _reset(ctx):
    cell_gating_controller.clear_from_pipeline_info(ctx)


def _copy_setup(ctx):
    source = SimpleNamespace(blocks={("pipeline_info.json", "sample_definitions"):
                                     _definitions(_selection("NEW_GROUP", "A02"))}, label="other")
    recipe._apply_scope(ctx, SimpleNamespace(blocks=[("pipeline_info.json", "sample_definitions")]), source, [])


def _info_path(ctx):
    return Path(ctx.state.dataset.data_dir) / INFO


OTHER_WRITERS = {"the agent": _agent, "Save": _explicit_save, "a gating reset": _reset, "a setup copy": _copy_setup}


def _refuse_copies(monkeypatch):
    def _refuse(_p):
        raise OSError("disk full")

    monkeypatch.setattr("review.persistence.keep_copy.keep_copy", _refuse)


@pytest.mark.parametrize("writer", sorted(OTHER_WRITERS))
def test_every_other_writer_of_a_block_keeps_the_file_first(shell, tmp_path, monkeypatch, writer):
    ctx, _window, _said = shell
    x = _dataset(tmp_path, "x", GOOD_BLOCKS)
    content = (x / INFO).read_bytes()
    _fail_the_load(ctx, monkeypatch, x)

    OTHER_WRITERS[writer](ctx)

    assert _copies(x) == [COPY] and (x / COPY).read_bytes() == content
    assert (x / INFO).read_bytes() != content


@pytest.mark.parametrize("writer", sorted(OTHER_WRITERS))
def test_every_other_writer_leaves_the_file_when_no_copy_can_be_made(shell, tmp_path, monkeypatch, writer):
    ctx, _window, said = shell
    x = _dataset(tmp_path, "x", GOOD_BLOCKS)
    content = (x / INFO).read_bytes()
    _fail_the_load(ctx, monkeypatch, x)
    _refuse_copies(monkeypatch)

    try:
        OTHER_WRITERS[writer](ctx)
    except OSError as exc:
        said.append(str(exc))

    assert (x / INFO).read_bytes() == content and _copies(x) == []
    assert any("disk full" in line or "was left as it is" in line for line in said), said[-3:]


def test_the_agent_s_refusal_names_the_block_and_why(shell, tmp_path, monkeypatch):
    ctx, _window, _said = shell
    x = _dataset(tmp_path, "x", GOOD_BLOCKS)
    _fail_the_load(ctx, monkeypatch, x)
    _refuse_copies(monkeypatch)

    with pytest.raises(OSError) as refused:
        _agent(ctx)

    assert str(refused.value) == ("pipeline_info.json (sample definitions) was not read, because this dataset did not "
                                  "finish loading, and no copy of it could be made: disk full")
