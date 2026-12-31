"""An entry of the ``cell_gating`` block that cannot be used is counted and named and left unset, and a sidecar that
cannot be read during a session takes no gate off the screen.

Real files through the real load (``tests/test_a_dataset_load_that_fails_part_way.build_shell``)."""

from __future__ import annotations

import builtins
import json
import math
import sys

import pytest

pytest.importorskip("PySide6")

from review.core import load_controller  # noqa: E402
from review.core.channel_state_controller import recalculate_threshold  # noqa: E402
from review.features.home.cell_gating import controller  # noqa: E402
from review.core import cell_gating_controller  # noqa: E402
from review.persistence import cell_gating
from tests.fixtures.mini_dataset import build_mini_dataset  # noqa: E402
from tests.test_a_dataset_load_that_fails_part_way import build_shell  # noqa: E402

GATE = {"x0": 1.0, "x1": 5.0, "y0": 2.0, "y1": 6.0, "x_col": "gfp_mean_intensity", "y_col": "mcherry_mean_intensity",
        "name": "Gate 1", "wells": ["A01"]}
#: A gate of the first versions that drew one: no columns, no name.
BARE_GATE = {"x0": 0, "x1": 1, "y0": 0, "y1": 1}
#: Readings of ``pipeline_info.json`` by one save and by one reload of the gating, as before the unreadable case.
READS = {"save": 5, "channel switch": 1}


@pytest.fixture
def shell(qtbot, monkeypatch):
    return build_shell(qtbot, monkeypatch)


def _dataset(folder, block):
    root = build_mini_dataset(folder)
    info = json.loads((root / "pipeline_info.json").read_text())
    info["cell_gating"] = block
    (root / "pipeline_info.json").write_text(json.dumps(info))
    return root


def _block(root):
    return json.loads((root / "pipeline_info.json").read_text()).get("cell_gating")


def _load(shell, tmp_path, block):
    ctx, _window, said = shell
    root = _dataset(tmp_path / "mini", block)
    load_controller.load_directory(ctx, root)
    return ctx.state.cell_gating, said, root


@pytest.mark.parametrize("bad", ["high", "5", True, None, {"x": 1}, [3]])
@pytest.mark.parametrize(("key", "name"), [("fluor_gates", "FluorGating floors"), ("thresh_frac_on", "ThreshFracOn"),
                                           ("thresh_count_on", "ThreshCountOn"),
                                           ("thresh_spots3d_on", "ThreshSpots3DOn")])
def test_a_value_of_the_wrong_type_is_left_unset_and_counted(shell, tmp_path, key, name, bad):
    cg, said, _root = _load(shell, tmp_path, {key: {"gfp": 40, "mcherry": bad}})

    assert getattr(cg, key).get("gfp") == 40.0
    assert getattr(cg, key).get("mcherry") != 1.0 and getattr(cg, key).get("mcherry") != 5.0
    assert said[-1] == f"Loaded with 1 item(s) missing: {name}: 1 of 2 values unreadable", said[-3:]


def test_bad_scatter_gates_fields_of_view_and_names_are_counted(shell, tmp_path):
    cg, said, _root = _load(shell, tmp_path, {
        "scatter_gates": [GATE, BARE_GATE, "Gate 2", {**GATE, "x0": "1"}, {k: v for k, v in GATE.items() if k != "y1"},
                          {**GATE, "x_col": 3}],
        "fov_selection": ["1", 2, None, True],
        "scatter_gate_choices_gating": ["Gate 1", 7],
    })

    assert cg.scatter_gates == [GATE, BARE_GATE]
    assert cg.fov_selection == {"1", "2"}
    assert cg.gating_choices == {"Gate 1"}
    assert said[-1] == (
        "Loaded with 3 item(s) missing: scatter gates: 4 of 6 gates unreadable; "
        "gates chosen for inclusion: 1 of 2 names unreadable; fields of view: 2 of 4 labels unreadable"), said[-3:]


@pytest.mark.parametrize(("key", "value", "name"), [
    ("fluor_gates", [5.0], "FluorGating floors"), ("thresh_frac_on", 60, "ThreshFracOn"),
    ("thresh_count_on", "4", "ThreshCountOn"), ("thresh_spots3d_on", [], "ThreshSpots3DOn"),
    ("scatter_gates", {"a": [1]}, "scatter gates"), ("fov_selection", "1", "fields of view"),
    ("scatter_gate_choices_gating", "Gate 1", "gates chosen for inclusion"),
    ("scatter_gate_choices_thresh", 1, "gates chosen for thresholding"),
    ("use_scatter_gates", "false", "the scatter-gate inclusion switch"),
    ("use_scatter_thresh", 1, "the scatter-gate thresholding switch"),
    ("thresh_frac_on_set", 5, "which ON cutoffs were set by hand"),
])
def test_an_entry_that_is_not_the_right_kind_at_all_is_named(shell, tmp_path, key, value, name):
    cg, said, _root = _load(shell, tmp_path, {key: value})

    assert said[-1] == f"Loaded with 1 item(s) missing: {name}", said[-3:]
    assert not cg.use_scatter_gates and not cg.use_scatter_thresh
    assert cg.fov_selection is None and cg.gating_choices is None and cg.thresh_choices is None
    assert not cg.scatter_gates


def test_a_field_selection_with_nothing_usable_keeps_every_field(shell, tmp_path):
    cg, said, _root = _load(shell, tmp_path, {"fov_selection": [None, {}]})

    assert cg.fov_selection is None, "an empty selection keeps no field at all"
    assert said[-1] == "Loaded with 1 item(s) missing: fields of view: 2 of 2 labels unreadable", said[-3:]


def test_a_block_every_writer_could_have_written_reports_nothing(shell, tmp_path):
    cg, said, root = _load(shell, tmp_path, {
        "fluor_gates": {"gfp": 5.5, "mcherry": 0}, "thresh_frac_on": {"gfp": 60, "mcherry": math.nan},
        "thresh_count_on": {"gfp": -1.0}, "thresh_spots3d_on": None, "thresh_frac_on_set": ["gfp"],
        "thresh_frac_on_auto": {"gfp": {"value": 60, "z_setting": {}}},
        "scatter_gates": [GATE, BARE_GATE, {**GATE, "x_col": None, "y_col": None}], "use_scatter_gates": False,
        "scatter_gate_choices_gating": [], "scatter_gate_choice": "Gate 1", "fov_selection": ["1"],
        "cell_area_threshold": "300",
    })

    assert said[-1].startswith("Loaded 4 well(s)"), said[-3:]
    assert cg.fluor_gates == {"gfp": 5.5, "mcherry": 0.0} and len(cg.scatter_gates) == 3
    assert cg.fov_selection == {"1"} and cg.gating_choices == set()


def test_a_saved_plot_does_not_bring_a_bad_gate_of_the_file_back(shell, tmp_path):
    ctx, _window, _said = shell
    cg, _said, _root = _load(shell, tmp_path, {"scatter_gates": [GATE, {**GATE, "name": "bad", "x0": "1"}]})

    cell_gating_controller.restore_gating_block(ctx, {})
    cell_gating_controller.set_own_gates_aside(ctx)

    assert cg.own_gates_aside == [GATE]


# ── the sidecar stops being readable during a session ────────────────────────


@pytest.fixture
def session(shell, tmp_path):
    ctx, window, said = shell
    cg, _said, root = _load(shell, tmp_path, {"fluor_gates": {"gfp": 500.0}, "thresh_frac_on": {"gfp": 12.0}})
    toasts = []
    window._toast = lambda msg, **kw: toasts.append(msg)
    return ctx, cg, said, root, toasts


def _damage(root, how):
    path = root / "pipeline_info.json"
    good = path.read_text()
    if how == "cut short":
        path.write_text(good[:20])
    elif how == "gone":
        path.unlink()
    else:
        path.write_text(json.dumps({**json.loads(good), "cell_gating": 5}))
    return good


@pytest.mark.parametrize("how", ["cut short", "gone", "block of the wrong kind"])
def test_gates_stay_while_the_sidecar_cannot_be_read_and_are_saved_once_it_can(session, how):
    ctx, cg, said, root, toasts = session
    good = _damage(root, how)

    cg.thresh_frac_on["gfp"] = 13.0
    assert cell_gating_controller.save_to_pipeline_info(ctx) is False

    assert cg.fluor_gates == {"gfp": 500.0} and cg.thresh_frac_on["gfp"] == 13.0
    assert said[-1] == cell_gating.CANNOT_BE_READ and toasts[-1] == cell_gating.CANNOT_BE_READ
    assert cg.notice_after_pass == cell_gating.CANNOT_BE_READ
    # A channel switch reads the sidecar again; it takes nothing off the screen, and nothing is forgotten.
    cell_gating_controller.load_from_pipeline_info(ctx)
    assert cg.fluor_gates == {"gfp": 500.0} and cg.thresh_frac_on["gfp"] == 13.0

    (root / "pipeline_info.json").write_text(good)
    cell_gating_controller.load_from_pipeline_info(ctx)
    assert cg.thresh_frac_on["gfp"] == 13.0, "the file's value replaced the edit it does not hold"

    controller._cell_gating_on_finished(ctx)
    assert said[-1] == cell_gating.NOT_YET_SAVED, said[-3:]
    _damage(root, how)
    controller._cell_gating_on_finished(ctx)
    assert said[-1] == cell_gating.CANNOT_BE_READ, said[-3:]
    (root / "pipeline_info.json").write_text(good)

    cg.fluor_gates["gfp"] = 501.0
    assert cell_gating_controller.save_to_pipeline_info(ctx) is False

    assert _block(root) == {"fluor_gates": {"gfp": 501.0}, "thresh_frac_on": {"gfp": 13.0}}
    assert said[-1] == cell_gating.SAVED_AGAIN
    controller._cell_gating_on_finished(ctx)
    assert said[-1] == cell_gating.SAVED_AGAIN, "the pass's own line replaced it"
    del said[:]
    controller._cell_gating_on_finished(ctx)
    assert cell_gating.SAVED_AGAIN not in said, "said at every pass"
    del said[:]
    cg.fluor_gates["gfp"] = 502.0
    cell_gating_controller.save_to_pipeline_info(ctx)
    assert said == [] and cg.notice_after_pass is None, "said again with nothing left unsaved"


def test_a_channel_switch_takes_nothing_off_the_screen_with_no_edit_made(session):
    ctx, cg, _said, root, _toasts = session
    good = _damage(root, "cut short")

    cell_gating_controller.load_from_pipeline_info(ctx)

    assert cg.fluor_gates == {"gfp": 500.0} and cg.thresh_frac_on["gfp"] == 12.0
    # The file as it was before is not a file that changed, so the edit made after the repair is saved.
    (root / "pipeline_info.json").write_text(good)
    cg.fluor_gates["gfp"] = 501.0
    assert cell_gating_controller.save_to_pipeline_info(ctx) is False
    assert _block(root)["fluor_gates"] == {"gfp": 501.0}


def test_a_repair_that_holds_other_values_says_which_changes_are_gone(session):
    ctx, cg, said, root, _toasts = session
    good = _damage(root, "cut short")
    cg.thresh_frac_on["gfp"] = 13.0
    cell_gating_controller.save_to_pipeline_info(ctx)
    info = json.loads(good)
    info["cell_gating"] = {"fluor_gates": {"gfp": 7.0, "mcherry": "high"}}
    (root / "pipeline_info.json").write_text(json.dumps(info))

    cg.fluor_gates["gfp"] = 501.0
    assert cell_gating_controller.save_to_pipeline_info(ctx) is True

    assert cg.fluor_gates == {"gfp": 7.0}
    assert said[-1] == (cell_gating_controller.MOVED_AFTER_UNSAVED
                        + " Not read from the file: FluorGating floors: 1 of 2 values unreadable."), said[-3:]
    assert cg.notice_after_pass == said[-1]
    # Nothing is unsaved after that, so a later change of the file is told in the usual words.
    info["cell_gating"] = {"fluor_gates": {"gfp": 8.0}}
    (root / "pipeline_info.json").write_text(json.dumps(info))
    cell_gating_controller.save_to_pipeline_info(ctx)
    assert said[-1] == cell_gating_controller.SIDECAR_MOVED_NOTICE


def test_a_file_unreadable_at_the_load_is_not_written_over_when_it_is_repaired(shell, tmp_path):
    ctx, window, said = shell
    window._toast = lambda msg, **kw: None
    root = _dataset(tmp_path / "mini", {"fluor_gates": {"gfp": 500.0}})
    good = _damage(root, "cut short")
    load_controller.load_directory(ctx, root)
    cg = ctx.state.cell_gating
    cg.fluor_gates["gfp"] = 3.0
    cell_gating_controller.save_to_pipeline_info(ctx)
    assert said[-1] == cell_gating.CANNOT_BE_READ
    (root / "pipeline_info.json").write_text(good)

    assert cell_gating_controller.save_to_pipeline_info(ctx) is True
    assert cg.fluor_gates == {"gfp": 500.0} and said[-1] == cell_gating_controller.MOVED_AFTER_UNSAVED

    # The next dataset owes nothing for the one that was left.
    cg.unsaved = True
    load_controller.load_directory(ctx, _dataset(tmp_path / "next", {}))
    assert cg.unsaved is False


def _refuse_writes(monkeypatch):
    from review.domain import gating_state

    monkeypatch.setattr(gating_state, "update_json_atomic", lambda *_a, **_k: False)


def test_an_edit_the_file_refuses_is_kept_through_a_channel_switch(session, monkeypatch):
    ctx, cg, said, root, _toasts = session
    with monkeypatch.context() as refused:
        _refuse_writes(refused)
        cg.fluor_gates["gfp"] = 9.0
        assert cell_gating_controller.save_to_pipeline_info(ctx) is False
        assert "could not be saved to disk" in said[-1], said[-3:]

        recalculate_threshold(ctx)
        assert cg.fluor_gates == {"gfp": 9.0}, "the channel switch put the file's value back"

    cg.thresh_frac_on["gfp"] = 13.0
    assert cell_gating_controller.save_to_pipeline_info(ctx) is False
    assert _block(root) == {"fluor_gates": {"gfp": 9.0}, "thresh_frac_on": {"gfp": 13.0}}
    assert said[-1] == cell_gating.SAVED_AGAIN


@pytest.mark.parametrize("sequence", ["no gating saved, then deleted", "unreadable at the load, then deleted",
                                      "unreadable, deleted, then edited"])
def test_an_edit_not_saved_because_the_file_is_gone_is_said(shell, tmp_path, sequence):
    ctx, window, said = shell
    window._toast = lambda msg, **kw: None
    root = _dataset(tmp_path / "mini", {} if sequence.startswith("no gating") else {"fluor_gates": {"gfp": 5.0}})
    if sequence.startswith("unreadable at"):
        _damage(root, "cut short")
    load_controller.load_directory(ctx, root)
    cg = ctx.state.cell_gating
    if sequence.startswith("unreadable, "):
        _damage(root, "cut short")
        cell_gating_controller.load_from_pipeline_info(ctx)
    (root / "pipeline_info.json").unlink()

    cg.fluor_gates["gfp"] = 9.0
    assert cell_gating_controller.save_to_pipeline_info(ctx) is False

    assert said[-1] == cell_gating.CANNOT_BE_READ, said[-3:]
    assert cg.fluor_gates["gfp"] == 9.0 and cg.unsaved


def test_a_file_that_appeared_broken_and_went_away_is_not_called_saved(shell, tmp_path):
    ctx, window, said = shell
    window._toast = lambda msg, **kw: None
    bare = build_mini_dataset(tmp_path / "bare")
    sidecar = bare / "pipeline_info.json"
    sidecar.unlink()
    load_controller.load_directory(ctx, bare)
    cg = ctx.state.cell_gating
    sidecar.write_text("{")
    cg.fluor_gates["gfp"] = 9.0
    cell_gating_controller.save_to_pipeline_info(ctx)
    assert said[-1] == cell_gating.CANNOT_BE_READ
    sidecar.unlink()

    cg.fluor_gates["gfp"] = 10.0
    cell_gating_controller.save_to_pipeline_info(ctx)

    assert said[-1] == cell_gating.CANNOT_BE_READ and cg.unsaved
    assert not sidecar.exists()


def test_an_edit_after_a_reset_with_the_file_gone_is_said(session):
    from review.persistence import reset_scopes

    ctx, cg, said, root, _toasts = session
    (root / "pipeline_info.json").unlink()
    reset_scopes.clear_analysis(ctx, ["gating"])

    cg.fluor_gates["gfp"] = 9.0
    cell_gating_controller.save_to_pipeline_info(ctx)

    assert said[-1] == cell_gating.CANNOT_BE_READ and cg.unsaved


def test_a_dataset_that_never_had_the_file_is_told_nothing_even_after_one_that_did(shell, tmp_path):
    ctx, window, said = shell
    window._toast = lambda msg, **kw: None
    load_controller.load_directory(ctx, _dataset(tmp_path / "had", {"fluor_gates": {"gfp": 5.0}}))
    bare = build_mini_dataset(tmp_path / "bare")
    (bare / "pipeline_info.json").unlink()
    load_controller.load_directory(ctx, bare)
    before = list(said)

    ctx.state.cell_gating.fluor_gates["gfp"] = 9.0
    assert cell_gating_controller.save_to_pipeline_info(ctx) is False

    assert said == before and ctx.state.cell_gating.unsaved is False


def test_a_reset_that_lands_owes_nothing(session, monkeypatch):
    from review.persistence import reset_scopes

    ctx, cg, _said, _root, _toasts = session
    with monkeypatch.context() as refused:
        _refuse_writes(refused)
        cg.fluor_gates["gfp"] = 9.0
        cell_gating_controller.save_to_pipeline_info(ctx)
    assert cg.unsaved

    assert reset_scopes.clear_analysis(ctx, ["gating"]) == ["gating"]

    assert cg.unsaved is False and cg.notice_after_pass is None


def test_the_gates_of_a_refused_reset_come_back_with_the_reload(session, monkeypatch):
    from review.persistence import reset_scopes

    ctx, _cg, _said, root, _toasts = session
    _refuse_writes(monkeypatch)
    assert reset_scopes.clear_analysis(ctx, ["gating"]) == []

    load_controller.load_directory(ctx, root)

    cg = ctx.state.cell_gating
    assert cg.fluor_gates == {"gfp": 500.0} and cg.thresh_frac_on["gfp"] == 12.0


@pytest.mark.parametrize("action", ["save", "channel switch"])
def test_the_sidecar_is_read_no_more_often_than_one_action_needs(session, monkeypatch, action):
    import io

    ctx, cg, _said, _root, _toasts = session
    reads = []
    real = io.open

    def counted(file, mode="r", *args, **kwargs):
        if str(file).endswith("pipeline_info.json") and "w" not in mode:
            reads.append(sys._getframe(2).f_code.co_name)
        return real(file, mode, *args, **kwargs)

    monkeypatch.setattr(io, "open", counted)
    monkeypatch.setattr(builtins, "open", counted)
    if action == "save":
        cg.fluor_gates["gfp"] = 9.0
        cell_gating_controller.save_to_pipeline_info(ctx)
    else:
        cell_gating_controller.load_from_pipeline_info(ctx)

    assert len(reads) == READS[action], reads


@pytest.mark.parametrize("how", ["cut short", "write refused"])
def test_a_refused_reset_is_reported_as_failed(session, monkeypatch, how):
    from review.domain import gating_state
    from review.persistence import reset_scopes

    ctx, cg, _said, root, _toasts = session
    good = (root / "pipeline_info.json").read_text()
    if how == "cut short":
        _damage(root, how)
    else:
        monkeypatch.setattr(gating_state, "update_json_atomic", lambda *_a, **_k: False)

    assert reset_scopes.clear_analysis(ctx, ["gating"]) == []

    assert ctx.state.qc.params is None and not cg.fluor_gates, "the rest of the reset did not run"
    if how == "cut short":
        (root / "pipeline_info.json").write_text(good)
    # The reset is not forgotten as if the file had been written.
    assert cg.sidecar_seen == json.loads(good)["cell_gating"]


@pytest.mark.parametrize("how", ["gone", "nothing saved"])
def test_a_reset_with_nothing_saved_to_remove_is_not_a_failure(session, monkeypatch, how):
    from review.domain import gating_state
    from review.persistence import reset_scopes

    ctx, _cg, _said, root, _toasts = session
    if how == "gone":
        (root / "pipeline_info.json").unlink()
    else:
        info = json.loads((root / "pipeline_info.json").read_text())
        del info["cell_gating"]
        (root / "pipeline_info.json").write_text(json.dumps(info))
        monkeypatch.setattr(gating_state, "update_json_atomic", lambda *_a, **_k: False)

    assert reset_scopes.clear_analysis(ctx, ["gating"]) == ["gating"]


def test_a_block_emptied_to_null_on_disk_is_a_change_not_an_unreadable_file(session):
    ctx, cg, said, root, _toasts = session
    info = json.loads((root / "pipeline_info.json").read_text())
    info["cell_gating"] = None
    (root / "pipeline_info.json").write_text(json.dumps(info))

    assert cell_gating_controller.save_to_pipeline_info(ctx) is True

    assert said[-1] == cell_gating_controller.SIDECAR_MOVED_NOTICE and not cg.fluor_gates
