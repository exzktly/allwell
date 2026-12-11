"""A re-run on another Z handling says which saved settings were set on another intensity scale (row P9).

The rules, from the user's rulings (Z_STACK_TRACKER §8a Q40 to Q45): an automatic threshold the run wrote itself is
estimated again after a change of handling and records which handling it was estimated on; one the user typed or edited
is never touched; the focus cut the user set is dropped, with a note; colour ranges get nothing; the pre-flight says it
before Run, in the approved sentence; Home says it after, from the stamp saved beside the user's gates.

The auto-threshold cases drive ``_apply_thresholds_to_pipeline_info`` (the one function the pass writes through, which a
local run and the remote client's local pass both reach), the Review cases drive the writer Review saves gates with, and
the pre-flight cases drive a real ``AnalyzeTab``. No ``ReviewApp`` is built.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest

from tests._analyze_tab import tab  # noqa: F401
from tests.test_zstack_input_probe import _plate

pytest.importorskip("PySide6")

from pipeline.auto_threshold_pass import _apply_thresholds_to_pipeline_info  # noqa: E402
from pipeline.zstack_record import (  # noqa: E402
    AUTO_THRESHOLD_KEY, Z_HANDLING_STAMP_KEY, drop_focus_cut_override, forget_focus_cut, handling_changed,
    merge_z_block, rescale_sentence)

LOG = logging.getLogger("test_zstack_rescale_warning")

PREFLIGHT_MAX = ("This output was measured on Max projection. Thresholds you set and gates were set on those "
                 "intensities; check them after this run. Automatic thresholds are estimated again and the focus cut "
                 "is reset.")


def _sidecar(tmp_path: Path, **blocks) -> Path:
    path = tmp_path / "pipeline_info.json"
    path.write_text(json.dumps({"schema_version": 2, **blocks}))
    return path


def _gating(path: Path) -> dict:
    return json.loads(path.read_text())["cell_gating"]


def _auto(value, handling):
    return {"value": value, "z_handling": handling}


# ── the auto-threshold pass ─────────────────────────────────────────────────

def test_an_auto_threshold_is_re_estimated_after_a_handling_change(tmp_path):
    path = _sidecar(tmp_path, cell_gating={"thresh_frac_on": {"gfp": 100.0},
                                           AUTO_THRESHOLD_KEY: {"gfp": _auto(100.0, None)}})
    written = _apply_thresholds_to_pipeline_info(tmp_path, {"gfp": 250.0}, LOG, z_handling="max")
    assert written == {"gfp": 250.0}
    block = _gating(path)
    assert block["thresh_frac_on"] == {"gfp": 250.0}
    assert block[AUTO_THRESHOLD_KEY] == {"gfp": _auto(250.0, "max")}


def test_a_user_threshold_is_never_replaced(tmp_path):
    """No record: the user's, however old. A record whose value the user has since changed: the user's too."""
    path = _sidecar(tmp_path, cell_gating={"thresh_frac_on": {"gfp": 100.0, "mcherry": 80.0},
                                           AUTO_THRESHOLD_KEY: {"mcherry": _auto(60.0, None)}})
    written = _apply_thresholds_to_pipeline_info(tmp_path, {"gfp": 250.0, "mcherry": 250.0}, LOG, z_handling="max")
    assert written == {}
    block = _gating(path)
    assert block["thresh_frac_on"] == {"gfp": 100.0, "mcherry": 80.0}
    assert block[AUTO_THRESHOLD_KEY] == {"mcherry": _auto(60.0, None)}      # untouched, not refreshed


def test_the_same_handling_keeps_the_auto_value(tmp_path):
    path = _sidecar(tmp_path, cell_gating={"thresh_frac_on": {"gfp": 100.0},
                                           AUTO_THRESHOLD_KEY: {"gfp": _auto(100.0, "max")}})
    assert _apply_thresholds_to_pipeline_info(tmp_path, {"gfp": 250.0}, LOG, z_handling="max") == {}
    assert _gating(path)["thresh_frac_on"] == {"gfp": 100.0}


def test_a_new_channel_is_written_and_recorded_with_its_handling(tmp_path):
    path = _sidecar(tmp_path)
    assert _apply_thresholds_to_pipeline_info(tmp_path, {"gfp": 120.0}, LOG, z_handling="mean") == {"gfp": 120.0}
    assert _gating(path)[AUTO_THRESHOLD_KEY] == {"gfp": _auto(120.0, "mean")}


def test_a_value_with_no_record_is_the_users_on_the_first_run_after_this_lands(tmp_path):
    """Every sidecar written before the record existed: its thresholds do not change."""
    path = _sidecar(tmp_path, cell_gating={"thresh_frac_on": {"gfp": 100.0}})
    assert _apply_thresholds_to_pipeline_info(tmp_path, {"gfp": 250.0}, LOG, z_handling="max") == {}
    assert _gating(path) == {"thresh_frac_on": {"gfp": 100.0}}


def test_the_re_estimate_is_said_in_the_log(tmp_path, caplog):
    _sidecar(tmp_path, cell_gating={"thresh_frac_on": {"gfp": 100.0},
                                    AUTO_THRESHOLD_KEY: {"gfp": _auto(100.0, "mean")}})
    with caplog.at_level(logging.INFO, logger=LOG.name):
        _apply_thresholds_to_pipeline_info(tmp_path, {"gfp": 250.0}, LOG, z_handling="max")
    assert ("Auto-threshold: estimated again on Max projection for GFP (estimated on Mean projection)."
            in [r.getMessage() for r in caplog.records])


# ── Review's writer ─────────────────────────────────────────────────────────

def _save(tmp_path, thresh_frac_on):
    from review.domain.gating_state import build_gating_block, save_gating_to_pipeline_info

    save_gating_to_pipeline_info(tmp_path, build_gating_block({}, thresh_frac_on))


def test_editing_a_threshold_in_review_makes_it_the_user_s(tmp_path):
    path = _sidecar(tmp_path, z={"handling": "max"},
                    cell_gating={"thresh_frac_on": {"gfp": 100.0, "mcherry": 70.0},
                                 AUTO_THRESHOLD_KEY: {"gfp": _auto(100.0, "max"), "mcherry": _auto(70.0, "max")}})
    _save(tmp_path, {"gfp": 100.0, "mcherry": 75.0})          # the user edits mcherry only
    block = _gating(path)
    assert block["thresh_frac_on"] == {"gfp": 100.0, "mcherry": 75.0}
    assert block[AUTO_THRESHOLD_KEY] == {"gfp": _auto(100.0, "max")}
    # ... and so the next run on another handling replaces gfp and leaves mcherry alone
    _apply_thresholds_to_pipeline_info(tmp_path, {"gfp": 300.0, "mcherry": 300.0}, LOG, z_handling="mean")
    assert _gating(path)["thresh_frac_on"] == {"gfp": 300.0, "mcherry": 75.0}


def test_review_stamps_the_handling_its_values_were_saved_against(tmp_path):
    path = _sidecar(tmp_path, z={"handling": "mean", "planes_total": 5})
    _save(tmp_path, {"gfp": 90.0})
    assert _gating(path)[Z_HANDLING_STAMP_KEY] == "mean"
    page0 = tmp_path / "page0"
    page0.mkdir()
    path0 = _sidecar(page0, z={"handling": None, "planes_total": 5})
    _save(page0, {"gfp": 90.0})
    assert Z_HANDLING_STAMP_KEY in _gating(path0) and _gating(path0)[Z_HANDLING_STAMP_KEY] is None
    flat = tmp_path / "flat"
    flat.mkdir()
    path1 = _sidecar(flat)                                     # no z block: nothing to stamp
    _save(flat, {"gfp": 90.0})
    assert Z_HANDLING_STAMP_KEY not in _gating(path1)


# ── the words ───────────────────────────────────────────────────────────────

def test_handling_changed_returns_the_earlier_handlings_words():
    block = {"handling": "max", "planes_total": 11}
    assert handling_changed(block, {"z_handling": "mean"}) == "Max projection"
    assert handling_changed(block, {"z_handling": "max"}) is None
    assert handling_changed({"handling": None, "planes_total": 11}, {"z_handling": "max"}) == "Plane 1 (earlier version)"
    assert handling_changed({"handling": "best_focus", "planes_total": 4}, {"z_handling": "plane"}) == "Best-focus plane"


def test_handling_changed_says_nothing_for_an_output_with_no_stacks():
    assert handling_changed({"handling": "max", "planes_total": 1}, {"z_handling": "mean"}) is None
    assert handling_changed({"handling": None}, {"z_handling": "mean"}) is None
    assert handling_changed(None, {"z_handling": "mean"}) is None


def test_the_approved_sentence_is_exact():
    assert rescale_sentence("Max projection") == PREFLIGHT_MAX


# ── the focus cut ───────────────────────────────────────────────────────────

def _persistence(tmp_path, **section):
    path = tmp_path / "persistence.json"
    path.write_text(json.dumps({"schema_version": 1, "qc_params": section, "heatmap_layouts": {"vmin": 3.0}}))
    return path


def test_the_focus_cut_is_dropped_when_the_handling_changes(tmp_path):
    path = _persistence(tmp_path, focus_min=0.4, remove_debris=True)
    note = forget_focus_cut(tmp_path, {"handling": "max", "planes_total": 9}, {"z_handling": "mean"})
    assert note == ("Z handling changed from Max projection to Mean projection: the focus cut you set was removed, "
                    "so the default applies.")
    doc = json.loads(path.read_text())
    assert doc["qc_params"] == {"remove_debris": True}                      # only the cut went
    assert doc["heatmap_layouts"] == {"vmin": 3.0}                          # colour ranges get nothing


def test_the_focus_cut_stays_under_the_same_handling(tmp_path):
    path = _persistence(tmp_path, focus_min=0.4)
    assert forget_focus_cut(tmp_path, {"handling": "max", "planes_total": 9}, {"z_handling": "max"}) is None
    assert json.loads(path.read_text())["qc_params"] == {"focus_min": 0.4}


def test_a_run_that_changes_the_handling_drops_the_cut_through_the_z_block_merge(tmp_path):
    info = _sidecar(tmp_path)
    path = _persistence(tmp_path, focus_min=0.4)
    merge_z_block(info, {"z_handling": "mean"}, planes_total=9, prior_block={"handling": "max", "planes_total": 9})
    assert "focus_min" not in json.loads(path.read_text())["qc_params"]
    assert drop_focus_cut_override(tmp_path) is False                       # nothing left to drop


# ── Home ────────────────────────────────────────────────────────────────────

def _home_ctx(tmp_path, *, z, stamp="absent"):
    from tests.test_home_collect import _ctx

    block = {"thresh_frac_on": {"gfp": 90.0}}
    if stamp != "absent":
        block[Z_HANDLING_STAMP_KEY] = stamp
    _sidecar(tmp_path, cell_gating=block)
    return _ctx(None, info={"z": z}, data_dir=str(tmp_path))


def test_home_says_the_gates_were_set_on_another_handling(tmp_path):
    from review.features.home import collect as hc

    step = hc.z_rescale_notice(_home_ctx(tmp_path, z={"handling": "mean", "planes_total": 6}, stamp="max"))
    assert step["lead"] == "Z handling changed."
    assert step["text"] == ("Thresholds you set and gates were set when this output was measured on Max projection; "
                            "it is now measured on Mean projection. Check them.")
    assert (step["action"], step["severity"]) == ("gating", "warn")


@pytest.mark.parametrize("z,stamp", [
    ({"handling": "max", "planes_total": 6}, "max"),             # the same handling
    ({"handling": "mean", "planes_total": 6}, "absent"),         # gates saved before the stamp existed
    ({"handling": "mean", "planes_total": 1}, "max"),            # no stacks: every handling reads the same pixels
])
def test_home_says_nothing_when_the_scale_did_not_move(tmp_path, z, stamp):
    from review.features.home import collect as hc

    assert hc.z_rescale_notice(_home_ctx(tmp_path, z=z, stamp=stamp)) is None


def test_home_stamp_of_a_page0_save_reads_as_the_earlier_version(tmp_path):
    from review.features.home import collect as hc

    step = hc.z_rescale_notice(_home_ctx(tmp_path, z={"handling": "max", "planes_total": 6}, stamp=None))
    assert "measured on Plane 1 (earlier version);" in step["text"]


# ── the pre-flight, through the real Analyze tab ────────────────────────────

def _stack_plate(tab, qtbot, tmp_path, *, handling="max", depth=6) -> Path:
    root = _plate(tmp_path / "plate", {"A01": depth, "A02": depth})
    out = root / "out"
    out.mkdir()
    (out / "pipeline_info.json").write_text(json.dumps({
        "schema": "experiment:channel:well:fov:timepoint", "separator": "_", "nuclear_token": "DAPI",
        "fluor_tokens": ["GFP"], "z": {"handling": handling, "planes_total": depth}}))
    tab._input_edit.setText(str(root))
    qtbot.waitUntil(lambda: tab._form_state.z_stacks is not None, timeout=10000)
    tab._preflight_timer.stop()
    tab.settle_folder_banners()
    return root


def _choose(tab, value: str) -> None:
    combo = tab._z_handling_combo
    combo.setCurrentIndex(combo.findData(value))


def test_preflight_says_the_handling_changed(tab, qtbot, tmp_path):
    _stack_plate(tab, qtbot, tmp_path, handling="max")
    assert PREFLIGHT_MAX not in tab._preflight_label.text()                 # the form says Max projection too
    _choose(tab, "mean")                    # changed after the folder settled: the strip follows the form
    assert PREFLIGHT_MAX in tab._preflight_label.text()
    assert not tab._preflight_banner.isHidden()
    _choose(tab, "max")
    assert PREFLIGHT_MAX not in tab._preflight_label.text()


def test_preflight_says_nothing_when_it_did_not(tab, qtbot, tmp_path):
    _stack_plate(tab, qtbot, tmp_path, handling="max")
    assert "This output was measured on" not in tab._preflight_label.text()
    assert tab._z_option_values()["z_handling"] == "max"


def test_preflight_names_the_earlier_handlings_words(tab, qtbot, tmp_path):
    _stack_plate(tab, qtbot, tmp_path, handling="best_focus")
    assert tab._preflight_label.text().count("This output was measured on Best-focus plane. Thresholds you set") == 1
