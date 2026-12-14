"""The Analyze form's *Z stack* card (row P5), driven through the real ``AnalyzeTab``.

The card is built by the form's own builder and fed by the real input scan: each test sets the input field to a plate
folder and waits for the probe's answer, so the card is shown (or not) the way a user's folder shows it. Controls are
set through their widgets (the pop-up, the text boxes, the range's two boxes) and what is asserted is what reached the
run options and the argument list ``services.pipeline_service.build_pipeline_args`` builds from them. It builds an
``AnalyzeTab``, not a ``ReviewApp``.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests._analyze_tab import tab  # noqa: F401
from tests._remotes import add_remote
from tests.test_zstack_input_probe import _bf_beside_stacks, _plate, _z_record

pytest.importorskip("PySide6")

from analyze import z_stack_controls as zc  # noqa: E402
from services.pipeline_service import build_pipeline_args  # noqa: E402
from ui.controls.binding import REASON_PROPERTY  # noqa: E402
from util.acquisition_record import new_timepoint, write_record  # noqa: E402

DEPTH = 11
CARD = "Z stack"


def _land(tab, qtbot, tmp_path, depth: int = DEPTH, *, name: str = "plate") -> Path:
    """Set the input field to a plate of *depth*-plane wells and wait for the input scan to answer."""
    root = _plate(tmp_path / name, {"A01": depth, "A02": depth})
    tab._input_edit.setText(str(root))
    qtbot.waitUntil(lambda: tab._form_state.z_stacks is not None, timeout=10000)
    return root


def _card(tab):
    return tab._section_widgets[CARD]


def _row_of(widget):
    """The form row (``AnalyzeFormRow``) holding *widget*."""
    while widget is not None and widget.objectName() != "AnalyzeFormRow":
        widget = widget.parentWidget()
    assert widget is not None, "the control is in no form row"
    return widget


def _choose(tab, value: str) -> None:
    combo = tab._z_handling_combo
    index = combo.findData(value)
    assert index >= 0, f"Measure on offers no {value!r}"
    combo.setCurrentIndex(index)


def _argv(tab) -> list[str]:
    return build_pipeline_args(Path("pm.py"), Path("in"), Path("out"), tab._collect_run_spec().opts)


def _z_args(argv: list[str]) -> list[str]:
    """Every ``--z_*`` flag with its value, in argv order."""
    out: list[str] = []
    for i, a in enumerate(argv):
        if a.startswith("--z_"):
            out += [a, argv[i + 1]]
    return out


def _problems(tab) -> list[str]:
    return [p.message for p in tab._run_problems() if p.section == CARD]


def _make_phase(tab, name: str = "BF") -> None:
    row = tab._form_state.channels[0]
    tab._form_binder.write(f"analyze.channel.{row.uid}.name", name)
    tab._form_binder.write(f"analyze.channel.{row.uid}.phase", True)


# ── shown or hidden ──────────────────────────────────────────────────────────

def test_the_card_is_hidden_on_a_flat_input(tab, qtbot, tmp_path):
    assert _card(tab).isHidden()                             # before any input
    root = _plate(tmp_path / "flat", {"A01": 1, "A02": 1})
    tab._input_edit.setText(str(root))
    qtbot.waitUntil(lambda: tab._form_state.z_stacks is not None, timeout=10000)
    assert tab._form_state.z_stacks == 1
    assert _card(tab).isHidden()
    assert tab._z_option_values() == {"z_handling": None, "z_plane_index": None, "z_range_index": None,
                                      "z_step_every": None}


def test_the_card_shows_for_a_one_page_bf_first_by_name_beside_five_page_gfp(tab, qtbot, tmp_path):
    """The path the user takes: the input field is set, the scan probes one image per channel, the form decides the card."""
    tab._input_edit.setText(str(_bf_beside_stacks(tmp_path / "bf", 5)))
    qtbot.waitUntil(lambda: tab._form_state.z_stacks is not None, timeout=10000)
    assert tab._form_state.z_stacks == 5
    assert not _card(tab).isHidden()
    assert (tab._z_range_control.low.value(), tab._z_range_control.high.value()) == (1, 5)


def test_the_card_stays_hidden_when_every_channel_is_one_page(tab, qtbot, tmp_path):
    tab._input_edit.setText(str(_bf_beside_stacks(tmp_path / "flat", 1)))
    qtbot.waitUntil(lambda: tab._form_state.z_stacks is not None, timeout=10000)
    assert tab._form_state.z_stacks == 1
    assert _card(tab).isHidden()


def test_the_card_shows_on_a_stack_input_at_max(tab, qtbot, tmp_path):
    _land(tab, qtbot, tmp_path)
    assert not _card(tab).isHidden()
    assert tab._z_handling_combo.currentData() == "max"
    assert [tab._z_handling_combo.itemText(i) for i in range(tab._z_handling_combo.count())] == [
        "One image per stack", "Max projection", "Mean projection", "Best-focus plane", "One plane",
        "Every plane", "Whole volume (3-D)"]
    assert (tab._z_range_control.low.value(), tab._z_range_control.high.value()) == (1, DEPTH)
    assert tab._z_range_control.high.maximum() == DEPTH
    assert tab._z_plane_edit.placeholderText() == "1 to 11"
    assert tab._z_option_values()["z_handling"] == "max"
    # Between Channels and Segmentation, in the form's own order.
    titles = list(tab._section_widgets)
    assert titles.index("Channels") < titles.index(CARD) < titles.index("Segmentation")


def test_the_card_stays_as_it_was_while_a_new_path_is_probed(tab, qtbot, tmp_path):
    _land(tab, qtbot, tmp_path)
    other = _plate(tmp_path / "other", {"A01": DEPTH})
    tab._input_edit.setText(str(other))
    assert tab._z_probe is None                              # the answer is forgotten at once ...
    assert not _card(tab).isHidden()                         # ... and the card does not flicker


def test_one_plane_shows_plane_and_hides_planes_and_step(tab, qtbot, tmp_path):
    _land(tab, qtbot, tmp_path)
    plane, planes, step = (_row_of(w) for w in (tab._z_plane_edit, tab._z_range_control, tab._z_step_edit))
    assert (plane.isHidden(), planes.isHidden(), step.isHidden()) == (True, False, False)
    _choose(tab, "plane")
    assert (plane.isHidden(), planes.isHidden(), step.isHidden()) == (False, True, True)
    _choose(tab, "best_focus")
    assert (plane.isHidden(), planes.isHidden(), step.isHidden()) == (True, False, False)


# ── what reaches the run ─────────────────────────────────────────────────────

def test_the_card_emits_the_flags(tab, qtbot, tmp_path):
    """Plane 6 is index 5: the number a person types is not the index the flag carries."""
    _land(tab, qtbot, tmp_path)
    assert _z_args(_argv(tab)) == ["--z_handling", "max"]
    _choose(tab, "mean")
    assert _z_args(_argv(tab)) == ["--z_handling", "mean"]
    _choose(tab, "best_focus")
    assert _z_args(_argv(tab)) == ["--z_handling", "best_focus"]
    _choose(tab, "plane")
    tab._z_plane_edit.setText("6")
    assert tab._collect_run_options()["z_plane_index"] == 5
    assert _z_args(_argv(tab)) == ["--z_handling", "plane", "--z_plane_index", "5"]
    assert _problems(tab) == []


def test_a_range_of_all_planes_emits_no_range_flag(tab, qtbot, tmp_path):
    _land(tab, qtbot, tmp_path)
    tab._z_range_control.low.setValue(4)
    tab._z_range_control.low.setValue(1)                     # back to the whole stack by the user's own hand
    assert tab._form_state.z_range == (1, DEPTH)
    assert _z_args(_argv(tab)) == ["--z_handling", "max"]


def test_a_narrowed_range_and_a_stride_emit_indices(tab, qtbot, tmp_path):
    _land(tab, qtbot, tmp_path)
    _choose(tab, "best_focus")
    tab._z_range_control.low.setValue(3)
    tab._z_range_control.high.setValue(9)
    tab._z_step_edit.setText("2")
    assert _z_args(_argv(tab)) == ["--z_handling", "best_focus", "--z_range_index", "2:8", "--z_step_every", "2"]
    tab._z_step_edit.setText("1")                            # every plane is the flag absent
    assert _z_args(_argv(tab)) == ["--z_handling", "best_focus", "--z_range_index", "2:8"]


def test_a_flat_input_emits_no_z_flag(tab, qtbot, tmp_path):
    root = _plate(tmp_path / "flat", {"A01": 1})
    tab._input_edit.setText(str(root))
    qtbot.waitUntil(lambda: tab._form_state.z_stacks == 1, timeout=10000)
    opts = tab._collect_run_spec().opts
    assert _z_args(_argv(tab)) == []
    # the argv equals the one the same form builds with no Z option in its opts at all (a form from before the card)
    stripped = {k: v for k, v in opts.items() if not k.startswith("z_")}
    assert _argv(tab) == build_pipeline_args(Path("pm.py"), Path("in"), Path("out"), stripped)
    # and a setting the form holds is dropped there, not sent: the card says it does not apply
    _choose(tab, "mean")
    assert _z_args(_argv(tab)) == []


def test_a_setting_the_form_holds_before_the_scan_answers_is_kept(tab):
    """A queued job being edited carries its handling before any scan has run for its folder."""
    tab._apply_z_settings({"z_handling": "plane", "z_plane_index": 4})
    assert tab._z_probe is None
    assert tab._collect_run_options()["z_handling"] == "plane"
    assert tab._collect_run_options()["z_plane_index"] == 4


# ── the notes ────────────────────────────────────────────────────────────────

def test_the_readout_names_the_planes(tab, qtbot, tmp_path):
    _land(tab, qtbot, tmp_path)
    assert tab._z_readout_lbl.isHidden()                     # the whole stack says nothing
    tab._z_step_edit.setText("2")
    assert not tab._z_readout_lbl.isHidden()
    assert tab._z_readout_lbl.text() == "6 of 11 planes: 1, 3, 5, 7, 9, 11"
    tab._z_range_control.low.setValue(3)
    tab._z_range_control.high.setValue(9)
    assert tab._z_readout_lbl.text() == "4 of 11 planes: 3, 5, 7, 9"
    _choose(tab, "plane")
    assert tab._z_readout_lbl.isHidden()


def test_the_phase_note_follows_the_handling(tab, qtbot, tmp_path):
    _land(tab, qtbot, tmp_path)
    assert tab._z_phase_lbl.isHidden()                       # no phase channel yet
    _make_phase(tab)
    assert not tab._z_phase_lbl.isHidden()
    assert tab._z_phase_lbl.text() == "The phase channel uses its own best-focus plane."
    _choose(tab, "best_focus")
    assert not tab._z_phase_lbl.isHidden()
    _choose(tab, "plane")
    assert tab._z_phase_lbl.isHidden()


def test_the_folded_summary(tab, qtbot, tmp_path):
    _land(tab, qtbot, tmp_path)
    card = tab._section_cards[CARD]
    summary = tab._section_summaries[CARD][1]
    card.setExpanded(False)
    tab.refresh_section_summaries()
    assert summary.toolTip() == "Max projection · 11 planes"
    _choose(tab, "plane")
    tab._z_plane_edit.setText("6")
    tab.refresh_section_summaries()
    assert summary.toolTip() == "One plane · 6 of 11"
    _choose(tab, "best_focus")
    tab._z_range_control.low.setValue(3)
    tab._z_range_control.high.setValue(9)
    tab.refresh_section_summaries()
    assert summary.toolTip() == "Best-focus plane · planes 3 to 9"


# ── restore ──────────────────────────────────────────────────────────────────

def test_restore_onto_a_stack_input(tab, qtbot, tmp_path):
    _land(tab, qtbot, tmp_path)
    tab._apply_pipeline_info({"execution_options": {"z_handling": "plane", "z_plane_index": 5}})
    assert tab._z_handling_combo.currentData() == "plane"
    assert tab._z_plane_edit.text() == "6"                   # index 5 is Plane 6
    tab._apply_pipeline_info({"execution_options": {
        "z_handling": "mean", "z_plane_index": None, "z_range_index": "2:8", "z_step_every": 2}})
    assert tab._z_handling_combo.currentData() == "mean"
    assert (tab._z_range_control.low.value(), tab._z_range_control.high.value()) == (3, 9)
    assert tab._z_step_edit.text() == "2"
    assert _z_args(_argv(tab)) == ["--z_handling", "mean", "--z_range_index", "2:8", "--z_step_every", "2"]


def test_a_sidecar_without_the_key_leaves_the_card_alone(tab, qtbot, tmp_path):
    _land(tab, qtbot, tmp_path)
    _choose(tab, "mean")
    tab._apply_pipeline_info({"execution_options": {"csv_prefix": "x"}})
    assert tab._z_handling_combo.currentData() == "mean"


def test_restore_beyond_the_stack_clamps_and_says_so(tab, qtbot, tmp_path):
    _land(tab, qtbot, tmp_path)
    tab._apply_pipeline_info({"execution_options": {"z_handling": "plane", "z_plane_index": 13}})
    assert tab._z_plane_edit.text() == "11"
    assert not tab._z_restore_lbl.isHidden()
    assert tab._z_restore_lbl.text() == "Plane 14 is not in this stack (11 planes). Using 11."
    tab._z_plane_edit.setText("4")                           # the person's own plane: the note is no longer true
    assert tab._z_restore_lbl.isHidden()


def test_a_plane_restored_before_the_scan_answers_is_clamped_when_it_does(tab, qtbot, tmp_path):
    tab._apply_z_settings({"z_handling": "plane", "z_plane_index": 13})
    assert tab._z_plane_edit.text() == "14"
    _land(tab, qtbot, tmp_path)
    assert tab._z_plane_edit.text() == "11"
    assert tab._z_restore_lbl.text() == "Plane 14 is not in this stack (11 planes). Using 11."


def test_restore_onto_a_flat_input_shows_the_row_disabled_with_its_reason(tab, qtbot, tmp_path):
    root = _plate(tmp_path / "flat", {"A01": 1})
    tab._input_edit.setText(str(root))
    qtbot.waitUntil(lambda: tab._form_state.z_stacks == 1, timeout=10000)
    assert _card(tab).isHidden()
    tab._apply_pipeline_info({"execution_options": {"z_handling": "plane", "z_plane_index": 5}})
    assert not _card(tab).isHidden()
    assert not tab._z_handling_combo.isEnabled()
    assert tab._z_handling_combo.property(REASON_PROPERTY) == zc.NO_STACKS == "This input has no Z stacks."
    assert not tab._z_plane_edit.isEnabled()
    assert _z_args(_argv(tab)) == []                         # the run drops what the card says does not apply
    assert _problems(tab) == []
    # and a fresh setting put back to the default hides the card again
    tab._apply_pipeline_info({"execution_options": {"z_handling": None}})
    assert _card(tab).isHidden()


def test_a_projected_dataset_gives_its_own_reason(tab, qtbot, tmp_path):
    root = _plate(tmp_path / "proj", {"A01": 1})
    write_record(root, _z_record(z_planes=DEPTH, z_step_um=0.5, z_import="max_projection"))
    tab._input_edit.setText(str(root))
    qtbot.waitUntil(lambda: tab._form_state.z_stacks == 1, timeout=10000)
    tab._apply_pipeline_info({"execution_options": {"z_handling": "mean"}})
    assert not _card(tab).isHidden()
    assert tab._z_handling_combo.property(REASON_PROPERTY) == zc.PROJECTED
    assert zc.PROJECTED == "This dataset was projected when it was converted."


def test_a_queued_plane_job_round_trips(tab):
    spec = tab.collect_spec()
    spec["opts"].update(z_handling="plane", z_plane_index=4, z_range_index=None, z_step_every=None)
    tab.hydrate_job(spec)
    assert tab._z_plane_edit.text() == "5"
    assert tab.collect_spec() == spec


# ── problems ─────────────────────────────────────────────────────────────────

def test_a_plane_outside_the_stack_is_a_problem(tab, qtbot, tmp_path):
    _land(tab, qtbot, tmp_path)
    _choose(tab, "plane")
    assert _problems(tab) == ["Plane needs a plane number (1 to 11)."]
    for typed in ("12", "0", "x", "2.5"):
        tab._z_plane_edit.setText(typed)
        assert _problems(tab) == ["Plane must be a whole number from 1 to 11."], typed
    tab._z_plane_edit.setText("11")
    assert _problems(tab) == []
    assert tab._collect_run_options()["z_plane_index"] == 10


def test_a_reversed_range_and_a_bad_stride_are_problems(tab, qtbot, tmp_path):
    _land(tab, qtbot, tmp_path)
    tab._z_range_control.low.setValue(8)
    tab._z_range_control.high.setValue(3)
    assert _problems(tab) == ["Planes run from a first plane to a later one, not 8 to 3."]
    tab._z_range_control.high.setValue(10)
    for typed in ("0", "-2", "x", "1.5"):
        tab._z_step_edit.setText(typed)
        assert _problems(tab) == ["Use every nth plane must be a whole number, 1 or more, or blank."], typed
    tab._z_step_edit.setText("")
    assert _problems(tab) == []


def test_z_with_tracking_is_not_a_run_problem(tab, qtbot, tmp_path):
    """The tracking step reads a stack as the run reduced it, so Track cells beside a Z handling is a valid run."""
    # The form has a Track cells control only when the profile ships Tracking and its section file is on disk; a
    # profile without Tracking keeps the file but builds the form without the section, so an import is no test.
    from analyze.tracking_hook import tracking_in_build
    from tests._track_section import require_section

    if not tracking_in_build():
        pytest.skip("the Tracking feature is not in this build")
    require_section()
    _land(tab, qtbot, tmp_path)
    add_remote(tab, "bench-box")
    tab._remote_cb.setCurrentIndex(tab._remote_cb.findData("bench-box"))
    tab._track_on_cb.setChecked(True)
    assert _problems(tab) == []
    tab._track_on_cb.setChecked(False)
    assert _problems(tab) == []


# ── the whole stack is not a setting (review round 1) ────────────────────────

def test_going_from_a_stack_to_a_flat_plate_leaves_no_setting_behind(tab, qtbot, tmp_path):
    _land(tab, qtbot, tmp_path)
    flat = _plate(tmp_path / "flat", {"A01": 1})
    tab._input_edit.setText(str(flat))
    assert tab._z_probe is None                              # the new scan has not answered
    assert tab._z_option_values()["z_range_index"] is None       # no `0:10` on a plate that may be flat
    qtbot.waitUntil(lambda: tab._z_probe is not None and tab._form_state.z_stacks == 1, timeout=10000)
    assert _card(tab).isHidden()
    assert tab._form_state.z_range is None
    assert tab._z_option_values() == {"z_handling": None, "z_plane_index": None, "z_range_index": None,
                                      "z_step_every": None}


def test_going_from_a_stack_to_a_deeper_one_measures_every_plane(tab, qtbot, tmp_path):
    _land(tab, qtbot, tmp_path)
    deeper = _plate(tmp_path / "deeper", {"A01": 20})
    tab._input_edit.setText(str(deeper))
    assert tab._z_option_values()["z_range_index"] is None   # before the answer
    qtbot.waitUntil(lambda: tab._z_probe is not None and tab._form_state.z_stacks == 20, timeout=10000)
    assert _z_args(_argv(tab)) == ["--z_handling", "max"]
    assert (tab._z_range_control.low.value(), tab._z_range_control.high.value()) == (1, 20)


def test_boxes_put_back_to_the_ends_by_hand_are_not_a_setting_on_a_new_input(tab, qtbot, tmp_path):
    _land(tab, qtbot, tmp_path)
    tab._z_range_control.low.setValue(4)
    tab._z_range_control.low.setValue(1)
    assert tab._form_state.z_range == (1, DEPTH)
    flat = _plate(tmp_path / "flat", {"A01": 1})
    tab._input_edit.setText(str(flat))
    assert tab._z_option_values()["z_range_index"] is None
    qtbot.waitUntil(lambda: tab._form_state.z_stacks == 1, timeout=10000)
    assert _card(tab).isHidden()


# ── what a restore cannot do as recorded is said ─────────────────────────────

def test_a_restored_range_beyond_the_stack_is_clamped_and_said_in_both_orders(tab, qtbot, tmp_path):
    said = "Planes 5 to 21 are not all in this stack (11 planes). Using 5 to 11."
    _land(tab, qtbot, tmp_path)                              # restore after the scan
    tab._apply_pipeline_info({"execution_options": {"z_handling": "mean", "z_range_index": "4:20"}})
    assert tab._form_state.z_range == (5, 11)
    assert (tab._z_range_control.low.value(), tab._z_range_control.high.value()) == (5, 11)
    assert tab._z_restore_lbl.text() == said and not tab._z_restore_lbl.isHidden()
    assert _z_args(_argv(tab))[-2:] == ["--z_range_index", "4:10"]

    from PySide6.QtWidgets import QApplication  # noqa: F401
    other = tab.__class__()                                  # restore before the scan
    qtbot.addWidget(other)
    other._apply_z_settings({"z_handling": "mean", "z_range_index": "4:20"})
    other._input_edit.setText(str(tmp_path / "plate"))
    qtbot.waitUntil(lambda: other._form_state.z_stacks == DEPTH, timeout=10000)
    assert other._form_state.z_range == (5, 11)
    assert (other._z_range_control.low.value(), other._z_range_control.high.value()) == (5, 11)
    assert other._z_restore_lbl.text() == said


def test_a_restored_range_wholly_inside_the_stack_is_not_a_note(tab, qtbot, tmp_path):
    _land(tab, qtbot, tmp_path)
    tab._apply_pipeline_info({"execution_options": {"z_handling": "mean", "z_range_index": "0:10"}})
    assert tab._form_state.z_range is None and tab._z_restore_lbl.isHidden()


@pytest.mark.parametrize("text", ["junk", "5:2", "-1:4", "1:2:3"])
def test_a_malformed_restored_range_is_said_not_dropped_silently(tab, qtbot, tmp_path, text):
    _land(tab, qtbot, tmp_path)
    tab._apply_pipeline_info({"execution_options": {"z_handling": "mean", "z_range_index": text}})
    assert tab._form_state.z_range is None
    assert tab._z_restore_lbl.text() == f"The recorded planes ({text!r}) could not be read. Using all planes."


def test_a_plane_index_that_is_not_an_integer_is_said(tab, qtbot, tmp_path):
    _land(tab, qtbot, tmp_path)
    tab._apply_pipeline_info({"execution_options": {"z_handling": "plane", "z_plane_index": "x"}})
    assert tab._z_plane_edit.text() == ""
    assert tab._z_restore_lbl.text() == "The recorded plane ('x') is not a plane index, so no plane is set."


@pytest.mark.parametrize("handling, what", [("planes", "each plane separately")])
def test_a_handling_the_card_does_not_offer_is_said(tab, qtbot, tmp_path, handling, what):
    _land(tab, qtbot, tmp_path)
    _choose(tab, "mean")
    tab._apply_pipeline_info({"execution_options": {"z_handling": handling}})
    assert tab._z_handling_combo.currentData() == "max"
    assert tab._z_restore_lbl.text() == f"This run measured {what}, which this card does not offer yet. Using Max projection."
    tab._apply_pipeline_info({"execution_options": {"z_handling": "bogus"}})
    assert "not one this card offers" in tab._z_restore_lbl.text()


def _land_cut(tab, qtbot, tmp_path, kept, acquired, *, name="cut") -> Path:
    """Set the input to a plate whose stacks hold *kept* (0-based acquisition indices) of *acquired* planes."""
    root = _plate(tmp_path / name, {"A01": len(kept), "A02": len(kept)})
    write_record(root, _z_record(z_planes=acquired, z_import="kept", z_plane_indices_kept=list(kept)))
    tab._input_edit.setText(str(root))
    qtbot.waitUntil(lambda: tab._form_state.z_stacks == len(kept) and tab._z_probe is not None, timeout=10000)
    return root


def _land_differing(tab, qtbot, tmp_path) -> Path:
    root = _plate(tmp_path / "mixed", {"A01": 3})
    record = _z_record(z_planes=9, z_import="kept", z_plane_indices_kept=[0, 4, 8])
    second = new_timepoint()
    second.update(z_planes=9, z_import="kept", z_plane_indices_kept=[0, 2, 4])
    record["timepoints"]["1h"] = second
    record["tiles"].append({**record["tiles"][0], "timepoint": "1h"})
    write_record(root, record)
    tab._input_edit.setText(str(root))
    qtbot.waitUntil(lambda: tab._z_probe is not None and tab._z_probe.planes_kept is None
                    and tab._z_probe.planes_subset and tab._form_state.z_stacks == 3, timeout=10000)
    return root


def test_a_dataset_that_kept_only_some_planes_names_the_planes_it_kept(tab, qtbot, tmp_path):
    _land(tab, qtbot, tmp_path)
    assert tab._z_kept_lbl.isHidden()
    _land_cut(tab, qtbot, tmp_path, [0, 4, 8], 9, name="kept")
    assert not tab._z_kept_lbl.isHidden()
    assert tab._z_kept_lbl.text() == ("This dataset keeps planes 1, 5, 9 of the 9 that were acquired. "
                                      "Plane numbers here are the acquisition's.")
    _land_differing(tab, qtbot, tmp_path)
    assert not tab._z_kept_lbl.isHidden()
    assert tab._z_kept_lbl.text() == ("The timepoints of this dataset keep different planes of the 9 that were "
                                      "acquired, so a plane number, a narrowed range or a stride would mean a different plane in each.")
    _land(tab, qtbot, tmp_path, name="whole")
    qtbot.waitUntil(lambda: not tab._z_kept, timeout=10000)
    assert tab._z_kept_lbl.isHidden()


def test_a_cut_dataset_offers_the_planes_that_were_kept_under_their_original_numbers(tab, qtbot, tmp_path):
    _land_cut(tab, qtbot, tmp_path, range(2, 9), 11)                       # planes 3 to 9 of 11
    widget = tab._z_range_control
    assert (widget.low.minimum(), widget.low.maximum(), widget.high.minimum(), widget.high.maximum()) == (3, 9, 3, 9)
    assert (widget.low.value(), widget.high.value()) == (3, 9)             # the whole of what it holds
    assert tab._z_plane_edit.placeholderText() == "3 to 9 of 11"
    assert tab._form_state.z_range is None and _z_args(_argv(tab)) == ["--z_handling", "max"]


def test_plane_5_of_a_cut_dataset_goes_to_the_run_as_index_4(tab, qtbot, tmp_path):
    _land_cut(tab, qtbot, tmp_path, range(2, 9), 11)
    _choose(tab, "plane")
    tab._z_plane_edit.setText("5")
    assert _problems(tab) == []
    assert _z_args(_argv(tab)) == ["--z_handling", "plane", "--z_plane_index", "4"]     # plane 2 of the file's pages
    assert tab._z_folded_summary() == "One plane · 5 of 11"


@pytest.mark.parametrize("typed, reason", [
    ("2", "Plane 2 was not kept in this dataset. It holds planes 3 to 9 of 11."),
    ("1", "Plane 1 was not kept in this dataset. It holds planes 3 to 9 of 11."),
    ("10", "Plane must be a whole number from 3 to 9 of 11."),
    ("0", "Plane must be a whole number from 3 to 9 of 11."),
])
def test_a_plane_a_cut_dataset_does_not_hold_is_refused_with_the_reason(tab, qtbot, tmp_path, typed, reason):
    _land_cut(tab, qtbot, tmp_path, range(2, 9), 11)
    _choose(tab, "plane")
    tab._z_plane_edit.setText(typed)
    assert _problems(tab) == [reason]
    assert "--z_plane_index" not in _argv(tab)


def test_a_range_and_stride_of_a_cut_dataset_are_original_numbers(tab, qtbot, tmp_path):
    _land_cut(tab, qtbot, tmp_path, range(2, 9), 11)
    tab._z_range_control.low.setValue(4)
    tab._z_range_control.high.setValue(8)
    tab._z_step_edit.setText("2")
    assert _problems(tab) == []
    assert _z_args(_argv(tab)) == ["--z_handling", "max", "--z_range_index", "3:7", "--z_step_every", "2"]
    assert tab._z_readout_lbl.text() == "7 planes in this dataset (planes 3 to 9 of 11 acquired); using 3: 4, 6, 8"
    assert tab._z_folded_summary() == "Max projection · planes 4 to 8"


def test_a_cut_datasets_planes_that_are_not_next_to_each_other_refuse_the_ones_between(tab, qtbot, tmp_path):
    _land_cut(tab, qtbot, tmp_path, [0, 2, 4, 6, 8], 9)                    # every 2nd of 9: planes 1, 3, 5, 7, 9
    assert tab._z_plane_edit.placeholderText() == "1, 3, 5, 7, 9 of 9"
    _choose(tab, "plane")
    tab._z_plane_edit.setText("4")
    assert _problems(tab) == ["Plane 4 was not kept in this dataset. It holds planes 1, 3, 5, 7, 9 of 9."]
    tab._z_plane_edit.setText("5")
    assert _problems(tab) == [] and _z_args(_argv(tab)) == ["--z_handling", "plane", "--z_plane_index", "4"]
    _choose(tab, "max")
    tab._z_range_control.low.setValue(2)
    assert _problems(tab) == ["Plane 2 was not kept in this dataset. It holds planes 1, 3, 5, 7, 9 of 9."]
    tab._z_range_control.low.setValue(3)
    tab._z_range_control.high.setValue(9)
    tab._z_step_edit.setText("2")
    assert _problems(tab) == []
    assert tab._z_readout_lbl.text() == "5 planes in this dataset (planes 1, 3, 5, 7, 9 of 9 acquired); using 2: 3, 7"


def test_timepoints_that_keep_different_planes_refuse_a_plane_choice_and_a_narrowed_range(tab, qtbot, tmp_path):
    _land_differing(tab, qtbot, tmp_path)
    from pipeline.zstack_record import PLANES_DIFFER_ACTION, planes_differ_note
    reason = f"{planes_differ_note(9)} {PLANES_DIFFER_ACTION}"      # the card's note, with its count, and what to do
    assert tab._z_kept_lbl.text() == planes_differ_note(9)
    assert _problems(tab) == []                                            # the whole range under a projection is fine
    _choose(tab, "plane")
    tab._z_plane_edit.setText("1")
    assert _problems(tab) == [reason]
    assert "--z_plane_index" not in _argv(tab)
    _choose(tab, "max")
    tab._z_range_control.low.setValue(2)
    assert _problems(tab) == [reason]
    tab._z_range_control.low.setValue(1)
    assert _problems(tab) == []
    tab._z_step_edit.setText("2")                                          # a stride counts planes the same way
    assert _problems(tab) == [reason]
    tab._z_step_edit.setText("")
    assert _problems(tab) == []


def test_z_with_nanowell_mode_is_not_a_run_problem(tab, qtbot, tmp_path):
    """Nanowell runs take a Z handling (row N1), so the mode alone reports nothing, and a card problem still does."""
    _land(tab, qtbot, tmp_path)
    tab._form_binder.write("analyze.nanowell_on", True)
    assert _problems(tab) == []
    _choose(tab, "plane")
    assert _problems(tab) == ["Plane needs a plane number (1 to 11)."]
    tab._form_binder.write("analyze.nanowell_on", False)
    assert _problems(tab) == ["Plane needs a plane number (1 to 11)."]
