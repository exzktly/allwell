"""The Analyze form's *Whole volume (3-D)* choice and its rows (row V10), driven through the real ``AnalyzeTab``.

The card is built by the form's own builder and fed by the real input scan, as ``tests/test_zstack_card.py`` does. Controls
are driven through their widgets (the *Measure on* pop-up, the segmentation method pop-up, the Z step box) and what is
asserted is what reached the run's arguments, the run problems, the folded summary and the cost sentences. It builds an
``AnalyzeTab``, not a ``ReviewApp``.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from tests._analyze_tab import tab  # noqa: F401
from tests.test_zstack_card import CARD, DEPTH, _argv, _card, _choose, _land, _plate, _problems, _row_of, _z_args
from tests.test_zstack_input_probe import _z_record

pytest.importorskip("PySide6")

from analyze import z_stack_controls as zc  # noqa: E402
from analyze.z_volume_preflight import volume_cost_report  # noqa: E402
from ui.controls.binding import REASON_PROPERTY  # noqa: E402
from util.acquisition_record import write_record  # noqa: E402


def _method(tab, value: str) -> None:
    combo = tab._seg_method_cb
    index = combo.findData(value)
    assert index >= 0, f"Segmentation offers no {value!r}"
    combo.setCurrentIndex(index)


def _smfish(tab, name: str = "GFP") -> None:
    row = tab._form_state.channels[0]
    tab._form_binder.write(f"analyze.channel.{row.uid}.name", name)
    tab._form_binder.write(f"analyze.channel.{row.uid}.smfish", True)


def _option(combo, value):
    index = combo.findData(value)
    assert index >= 0
    return index, combo.model().item(index)


def _recorded(tab, qtbot, tmp_path, step: float = 0.5) -> Path:
    root = _plate(tmp_path / "rec", {"A01": DEPTH, "A02": DEPTH})
    write_record(root, _z_record(z_planes=DEPTH, z_step_um=step))
    tab._input_edit.setText(str(root))
    qtbot.waitUntil(lambda: tab._z_probe is not None and tab._form_state.z_stacks == DEPTH, timeout=10000)
    return root


def test_whole_volume_is_offered_under_every_plane(tab, qtbot, tmp_path):
    _land(tab, qtbot, tmp_path)
    combo = tab._z_handling_combo
    texts = [combo.itemText(i) for i in range(combo.count())]
    assert texts == ["One image per stack", "Max projection", "Mean projection", "Best-focus plane", "One plane",
                     "Every plane", "Whole volume (3-D)"]
    assert "Each plane separately" not in texts
    index, _item = _option(combo, "volume")
    assert combo.itemData(index, 3) == zc.VOLUME_TIP or zc.VOLUME_TIP == (
        "Segments and measures each cell as one 3-D object. Cellpose works in 3-D. Other methods segment each plane and "
        "join the pieces that overlap.")


def test_the_z_step_row_shows_only_under_whole_volume(tab, qtbot, tmp_path):
    _land(tab, qtbot, tmp_path)
    row = _row_of(tab._z_step_um_edit)
    assert row.isHidden()
    for other in ("mean", "best_focus", "plane"):
        _choose(tab, other)
        assert row.isHidden(), other
    _choose(tab, "volume")
    assert not row.isHidden()
    # the Planes range and the stride apply to a whole volume as to every handling but One plane
    assert not _row_of(tab._z_range_control).isHidden() and not _row_of(tab._z_step_edit).isHidden()


def test_volume_method_shows_for_classical_and_seeded_only(tab, qtbot, tmp_path):
    _land(tab, qtbot, tmp_path)
    row = _row_of(tab._z_volume_method_combo)
    _choose(tab, "volume")
    shown = {}
    for method in ("stardist_nuclei", "stardist_seeded_watershed_cell", "classical_threshold", "cellpose",
                  "cellpose_labelfree"):
        _method(tab, method)
        shown[method] = not row.isHidden()
    assert shown == {"stardist_nuclei": False, "stardist_seeded_watershed_cell": True, "classical_threshold": True,
                     "cellpose": False, "cellpose_labelfree": False}
    _method(tab, "classical_threshold")
    _choose(tab, "mean")
    assert row.isHidden()


def test_the_smfish_filter_shows_only_with_an_smfish_channel(tab, qtbot, tmp_path):
    _land(tab, qtbot, tmp_path)
    row = _row_of(tab._z_smfish_filter_combo)
    _choose(tab, "volume")
    assert row.isHidden()
    _smfish(tab)
    assert not row.isHidden()
    _choose(tab, "max")
    assert row.isHidden()


def test_without_a_step_3d_is_disabled_with_its_reason_and_linked_is_emitted(tab, qtbot, tmp_path):
    _land(tab, qtbot, tmp_path)
    _method(tab, "classical_threshold")
    _smfish(tab)
    _choose(tab, "volume")
    combo, filt = tab._z_volume_method_combo, tab._z_smfish_filter_combo
    for box, three_d, other in ((combo, "3d", "linked"), (filt, "3d", "per_plane")):
        index, item = _option(box, three_d)
        assert not item.isEnabled()
        assert box.itemData(index, 3) == zc.NEEDS_Z_STEP == "Needs the Z step. Enter it in Z step (µm)."
        assert box.currentData() == other, "the row must show what will run"
    assert tab._form_state.z_volume_method == "3d"             # the ask is kept; the row and the argv say what runs
    argv = _argv(tab)
    assert _z_args(argv) == ["--z_handling", "volume", "--z_volume_method", "linked"]
    assert argv[argv.index("--smfish_filter_z") + 1] == "per_plane"
    assert "--z_step_um" not in argv


def test_typing_a_step_enables_3d_and_emits_it(tab, qtbot, tmp_path):
    _land(tab, qtbot, tmp_path)
    _method(tab, "classical_threshold")
    _choose(tab, "volume")
    assert tab._z_volume_method_combo.currentData() == "linked"
    tab._z_step_um_edit.setText("0.5")
    combo = tab._z_volume_method_combo
    assert _option(combo, "3d")[1].isEnabled()
    assert combo.currentData() == "3d"
    assert _z_args(_argv(tab)) == ["--z_handling", "volume", "--z_volume_method", "3d", "--z_step_um", "0.5"]
    # choosing the plane-linked one by hand sticks, even with a step to hand
    combo.setCurrentIndex(combo.findData("linked"))
    assert _z_args(_argv(tab))[-4:] == ["--z_volume_method", "linked", "--z_step_um", "0.5"]


def test_a_recorded_step_enables_3d_and_shows_as_the_placeholder_and_is_not_sent(tab, qtbot, tmp_path):
    _recorded(tab, qtbot, tmp_path, step=0.5)
    _method(tab, "classical_threshold")
    _choose(tab, "volume")
    assert tab._z_step_um_edit.placeholderText() == "0.5"
    assert tab._z_volume_method_combo.currentData() == "3d"
    assert _z_args(_argv(tab)) == ["--z_handling", "volume", "--z_volume_method", "3d"]    # the record is the run's to read


def test_cellpose_without_a_step_is_a_run_problem(tab, qtbot, tmp_path):
    _land(tab, qtbot, tmp_path)
    _method(tab, "cellpose")
    _choose(tab, "volume")
    assert _problems(tab) == ["Whole volume needs the Z step. Enter it in Z step (µm)."]
    tab._z_step_um_edit.setText("0.5")
    assert _problems(tab) == ["Whole volume is not available yet."]        # until the 3-D Cellpose path exists
    _method(tab, "classical_threshold")
    assert _problems(tab) == []


@pytest.mark.parametrize("text", ["abc", "0", "-1", "inf", "nan"])
def test_a_step_that_is_not_a_length_is_a_run_problem_and_is_not_sent(tab, qtbot, tmp_path, text):
    _land(tab, qtbot, tmp_path)
    _method(tab, "classical_threshold")
    _choose(tab, "volume")
    tab._z_step_um_edit.setText(text)
    assert _problems(tab) == ["Z step must be a number of micrometres greater than zero, or blank."]
    assert "--z_step_um" not in _argv(tab)


def test_whole_volume_with_tracking_or_nanowell_is_a_run_problem(tab, qtbot, tmp_path):
    _land(tab, qtbot, tmp_path)
    _method(tab, "classical_threshold")
    _choose(tab, "volume")
    tab._form_binder.write("analyze.track_on", True)
    assert _problems(tab) == ["Whole volume is not yet available with tracking."]
    tab._form_binder.write("analyze.track_on", False)
    tab._form_binder.write("analyze.nanowell_on", True)
    assert _problems(tab)[0].splitlines()[-1] == "Whole volume is not yet available in nanowell mode."
    tab._form_binder.write("analyze.nanowell_on", False)
    _choose(tab, "mean")                                                       # a projection is not refused
    assert _problems(tab) == []


# ── the cost ─────────────────────────────────────────────────────────────────

class _Probe:
    planes = DEPTH
    member_bytes = 1_000_000


def test_the_worker_line_uses_the_runs_own_cap(monkeypatch):
    """The sentence's numbers follow ``volume_worker_cap`` (the run's), not a figure of the form's own."""
    from pipeline import parallelism

    opts = {"segmentation_method": "classical_threshold", "z_volume_method": "linked", "channels": 2}
    seen = []

    def cap(bytes_per_group, available=None, peak_key="linked"):
        seen.append((bytes_per_group, available, peak_key))
        return 3

    monkeypatch.setattr(parallelism, "volume_worker_cap", cap)
    _problems_, lines = volume_cost_report(_Probe, opts, available=10**9, cpu_workers=8)
    assert lines[0] == "Whole volume holds 11 planes per image in memory."
    assert lines[1] == "Wells in parallel reduced from 8 to 3 to fit memory."
    assert seen == [(2_000_000, 10**9, "linked")]
    monkeypatch.setattr(parallelism, "volume_worker_cap", lambda *a, **k: 5)
    assert volume_cost_report(_Probe, opts, available=10**9, cpu_workers=8)[1][1] == (
        "Wells in parallel reduced from 8 to 5 to fit memory.")
    monkeypatch.setattr(parallelism, "volume_worker_cap", lambda *a, **k: 9)
    assert not any("Wells in parallel" in line for line in volume_cost_report(_Probe, opts, available=10**9, cpu_workers=8)[1])


def test_the_cost_uses_the_3d_engines_memory_factor_and_the_planes_held(monkeypatch):
    from pipeline import parallelism

    seen = []
    monkeypatch.setattr(parallelism, "volume_worker_cap", lambda b, a=None, k="linked": seen.append((b, k)) or 1)
    opts = {"segmentation_method": "classical_threshold", "z_volume_method": "3d", "channels": 1, "z_range_index": "0:4",
            "z_step_every": 2}
    _p, lines = volume_cost_report(_Probe, opts, available=10**9, cpu_workers=4)
    assert lines[0] == "Whole volume holds 3 planes per image in memory."      # planes 0, 2, 4 of the range
    assert seen == [(1_000_000 * 3 // DEPTH, "classical_3d")]


def test_the_card_shows_the_cost_lines_for_the_form_as_it_reads(tab, qtbot, tmp_path, monkeypatch):
    import analyze.z_stack_section as section
    from pipeline import parallelism

    monkeypatch.setattr(section, "memory_available", lambda: 10**10)
    monkeypatch.setattr(parallelism, "volume_worker_cap", lambda *a, **k: 1)
    monkeypatch.setattr(parallelism, "plan_parallelism", lambda args, log: SimpleNamespace(workers=8))
    _land(tab, qtbot, tmp_path)
    _method(tab, "classical_threshold")
    assert tab._z_cost_lbl.isHidden()
    _choose(tab, "volume")
    assert tab._z_probe.member_bytes
    text = tab._z_cost_lbl.text()
    assert not tab._z_cost_lbl.isHidden()
    assert text.splitlines()[0] == "Whole volume holds 11 planes per image in memory."
    assert text.splitlines()[1] == "Wells in parallel reduced from 8 to 1 to fit memory."
    assert text.splitlines()[2].startswith("Each field group's output takes about ")
    _choose(tab, "max")
    assert tab._z_cost_lbl.isHidden()


# ── summary and restore ──────────────────────────────────────────────────────

def test_the_folded_summary_with_and_without_a_step(tab, qtbot, tmp_path):
    _land(tab, qtbot, tmp_path)
    _choose(tab, "volume")
    assert tab._z_folded_summary() == "Whole volume (3-D) · 11 planes · Z step not set"
    tab._z_step_um_edit.setText("0.5")
    assert tab._z_folded_summary() == "Whole volume (3-D) · 11 planes · 0.5 µm apart"
    tab._z_range_control.low.setValue(3)
    assert tab._z_folded_summary() == "Whole volume (3-D) · planes 3 to 11 · 0.5 µm apart"


def test_restore_of_3d_on_a_dataset_without_a_step_shows_linked_with_the_reason(tab, qtbot, tmp_path):
    _land(tab, qtbot, tmp_path)
    _method(tab, "classical_threshold")
    tab._apply_pipeline_info({"execution_options": {"z_handling": "volume", "z_volume_method": "3d"}})
    assert tab._z_handling_combo.currentData() == "volume"
    assert tab._z_volume_method_combo.currentData() == "linked"
    assert "need the Z step" in tab._z_restore_lbl.text() and "3-D watershed" in tab._z_restore_lbl.text()
    assert _z_args(_argv(tab))[-2:] == ["--z_volume_method", "linked"]
    tab._apply_pipeline_info({"execution_options": {"z_handling": "volume", "z_volume_method": "3d", "z_step_um": 0.5}})
    assert tab._z_step_um_edit.text() == "0.5"
    assert tab._z_volume_method_combo.currentData() == "3d"
    assert tab._z_restore_lbl.text() == ""
    tab._apply_pipeline_info({"execution_options": {"z_handling": "max"}})
    assert (tab._z_step_um_edit.text(), tab._form_state.z_volume_method) == ("", "3d")


def test_the_remote_argv_keeps_the_three_flags():
    from services.remote_process import _auto_threshold_args_from_argv as _auto_threshold_args

    ns = _auto_threshold_args(["--z_handling", "volume", "--z_volume_method", "linked", "--smfish_filter_z", "per_plane",
                               "--z_step_um", "0.5"])
    assert (ns.z_handling, ns.z_volume_method, ns.smfish_filter_z, ns.z_step_um) == ("volume", "linked", "per_plane", 0.5)


def test_a_flat_plates_argv_is_unchanged(tab, qtbot, tmp_path):
    root = _plate(tmp_path / "flat", {"A01": 1})
    tab._input_edit.setText(str(root))
    qtbot.waitUntil(lambda: tab._form_state.z_stacks == 1, timeout=10000)
    assert all(not a.startswith(("--z_", "--smfish_filter_z")) for a in _argv(tab))
    assert _card(tab).isHidden() and CARD
    assert REASON_PROPERTY
