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
from types import SimpleNamespace

import pytest

from tests._analyze_tab import tab  # noqa: F401
from tests._pipeline_plate import stubbed_segmenter  # noqa: F401 (fixture)
from tests.test_zstack_input_probe import _plate

pytest.importorskip("PySide6")

from pipeline.auto_threshold_pass import _apply_thresholds_to_pipeline_info  # noqa: E402
from pipeline.zstack_record import (  # noqa: E402
    AUTO_THRESHOLD_KEY, FOCUS_CUT_STAMP_KEY, Z_SETTING_STAMP_KEY, handling_changed, merge_z_block, rescale_sentence,
    z_setting)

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


def _setting(handling, **kw):
    return z_setting(block={"handling": handling, **kw})


def _auto(value, handling):
    return {"value": value, "z_setting": _setting(handling)}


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


def test_the_pass_records_the_setting_the_run_measured_on(tmp_path):
    """Through ``run_auto_threshold_pass`` itself: the setting comes from the run's own args, range included."""
    from types import SimpleNamespace

    from pipeline.auto_threshold_pass import run_auto_threshold_pass

    (tmp_path / "measurements_B02.csv").write_text("gfp_mean_intensity\n" + "400.0\n" * 50)
    (tmp_path / "measurements_B11.csv").write_text("gfp_mean_intensity\n" + "100.0\n" * 50)
    path = _sidecar(tmp_path)
    args = SimpleNamespace(no_auto_threshold=False, nuclear_token="NIR", cytoplasm_token="",
                           segmentation_method="stardist_nuclei", csv_prefix="measurements",
                           filename_schema="experiment:channel:well:fov:timepoint", filename_sep="_",
                           pos_control_well="B02", neg_control_well="B11", z_handling="max", z_range_index="2:8")
    first = run_auto_threshold_pass(args, tmp_path, ["NIR", "GFP"], LOG)["gfp"]
    record = _gating(path)[AUTO_THRESHOLD_KEY]["gfp"]
    assert record == {"value": first, "z_setting": _setting("max", range_index=[2, 8])}
    # the same setting again: the value is kept (nothing is written)
    assert run_auto_threshold_pass(args, tmp_path, ["NIR", "GFP"], LOG) == {}
    # another range, same handling: the automatic value is estimated again and the record follows
    (tmp_path / "measurements_B02.csv").write_text("gfp_mean_intensity\n" + "900.0\n" * 50)
    args.z_range_index = "3:5"
    second = run_auto_threshold_pass(args, tmp_path, ["NIR", "GFP"], LOG)["gfp"]
    assert second != first
    assert _gating(path)["thresh_frac_on"]["gfp"] == second
    assert _gating(path)[AUTO_THRESHOLD_KEY]["gfp"] == {"value": second, "z_setting": _setting("max", range_index=[3, 5])}


def test_a_new_channel_is_written_and_recorded_with_its_handling(tmp_path):
    path = _sidecar(tmp_path)
    assert _apply_thresholds_to_pipeline_info(tmp_path, {"gfp": 120.0}, LOG, z_handling="mean") == {"gfp": 120.0}
    assert _gating(path)[AUTO_THRESHOLD_KEY] == {"gfp": _auto(120.0, "mean")}


def test_a_value_with_no_record_is_the_users_on_the_first_run_after_this_lands(tmp_path):
    """Every sidecar written before the record existed: its thresholds do not change."""
    path = _sidecar(tmp_path, cell_gating={"thresh_frac_on": {"gfp": 100.0}})
    assert _apply_thresholds_to_pipeline_info(tmp_path, {"gfp": 250.0}, LOG, z_handling="max") == {}
    assert _gating(path) == {"thresh_frac_on": {"gfp": 100.0}}


def test_a_change_of_plane_range_or_stride_re_estimates_too(tmp_path):
    path = _sidecar(tmp_path, cell_gating={"thresh_frac_on": {"gfp": 100.0},
                                           AUTO_THRESHOLD_KEY: {"gfp": {"value": 100.0, "z_setting": _setting("plane", plane_index=1)}}})
    opts = {"z_handling": "plane", "z_plane_index": 1}
    assert _apply_thresholds_to_pipeline_info(tmp_path, {"gfp": 250.0}, LOG, z_handling="plane", z_options=opts) == {}
    opts = {"z_handling": "plane", "z_plane_index": 4}
    assert _apply_thresholds_to_pipeline_info(tmp_path, {"gfp": 250.0}, LOG, z_handling="plane",
                                              z_options=opts) == {"gfp": 250.0}
    assert _gating(path)[AUTO_THRESHOLD_KEY]["gfp"]["z_setting"] == _setting("plane", plane_index=4)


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


def test_review_stamps_the_z_setting_its_values_were_saved_against(tmp_path):
    path = _sidecar(tmp_path, z={"handling": "best_focus", "planes_total": 9, "range_index": [2, 8], "step_every": 2})
    _save(tmp_path, {"gfp": 90.0})
    assert _gating(path)[Z_SETTING_STAMP_KEY] == {"handling": "best_focus", "plane_index": None,
                                                  "range_index": [2, 8], "step_every": 2}
    page0 = tmp_path / "page0"
    page0.mkdir()
    path0 = _sidecar(page0, z={"handling": None, "planes_total": 5})
    _save(page0, {"gfp": 90.0})
    assert _gating(path0)[Z_SETTING_STAMP_KEY] == _setting(None)
    flat = tmp_path / "flat"
    flat.mkdir()
    path1 = _sidecar(flat)                                     # no z block: nothing to stamp
    _save(flat, {"gfp": 90.0})
    assert Z_SETTING_STAMP_KEY not in _gating(path1)
    # ... and a stamp a run left is kept when there is no z block to read
    path2 = _sidecar(flat, cell_gating={"thresh_frac_on": {"gfp": 90.0}, Z_SETTING_STAMP_KEY: _setting("max")})
    _save(flat, {"gfp": 90.0})
    assert _gating(path2)[Z_SETTING_STAMP_KEY] == _setting("max")


def test_review_stamps_only_when_the_block_holds_something_the_user_set(tmp_path):
    path = _sidecar(tmp_path, z={"handling": "max", "planes_total": 9},
                    cell_gating={"thresh_frac_on": {"gfp": 100.0}, AUTO_THRESHOLD_KEY: {"gfp": _auto(100.0, "max")}})
    _save(tmp_path, {"gfp": 100.0})                         # only the automatic value, saved back unchanged
    assert Z_SETTING_STAMP_KEY not in _gating(path)
    _save(tmp_path, {"gfp": 101.0})                         # the user edits it: now it is theirs
    assert _gating(path)[Z_SETTING_STAMP_KEY] == _setting("max")


# ── the words ───────────────────────────────────────────────────────────────

MAX9 = {"handling": "max", "planes_total": 9}


def test_handling_changed_returns_the_earlier_settings_words():
    assert handling_changed(MAX9, {"z_handling": "mean"}) == "Max projection"
    assert handling_changed(MAX9, {"z_handling": "max"}) is None
    assert handling_changed({"handling": None, "planes_total": 11}, {"z_handling": "max"}) == "Plane 1 (earlier version)"
    assert handling_changed({"handling": "best_focus", "planes_total": 4}, {"z_handling": "plane", "z_plane_index": 1}) \
        == "Best-focus plane"


@pytest.mark.parametrize("prior,opts,words", [
    ({"handling": "plane", "plane_index": 1}, {"z_handling": "plane", "z_plane_index": 4}, "plane 2"),
    ({"handling": "plane", "plane_index": 1}, {"z_handling": "plane", "z_plane_index": 1}, None),
    ({"handling": "max", "range_index": [2, 8]}, {"z_handling": "max"}, "Max projection of planes 3 to 9"),
    ({"handling": "max", "range_index": [2, 8]}, {"z_handling": "max", "z_range_index": "2:8"}, None),
    ({"handling": "mean", "step_every": 2}, {"z_handling": "mean"}, "Mean projection, every 2nd plane"),
    ({"handling": "mean"}, {"z_handling": "mean", "z_step_every": 3}, "Mean projection"),
])
def test_a_change_of_plane_range_or_stride_counts_and_is_named(prior, opts, words):
    assert handling_changed({"planes_total": 9, **prior}, opts) == words


def test_handling_changed_says_nothing_for_an_output_with_no_stacks():
    assert handling_changed({"handling": "max", "planes_total": 1}, {"z_handling": "mean"}) is None
    assert handling_changed({"handling": None}, {"z_handling": "mean"}, input_depth=9) is None     # nothing known
    assert handling_changed(None, {"z_handling": "mean"}, input_depth=9) is None


def test_a_sidecar_with_no_z_block_is_taken_to_have_read_page_0_when_the_input_holds_stacks(tmp_path):
    from pipeline.zstack_record import read_prior_z_block

    old = _sidecar(tmp_path)                                              # written before Z handling was recorded
    block = read_prior_z_block(old)
    assert handling_changed(block, {"z_handling": "max"}, input_depth=9) == "Plane 1 (earlier version)"
    assert handling_changed(block, {"z_handling": "max"}, input_depth=1) is None       # a flat input
    assert read_prior_z_block(tmp_path / "missing.json") == {"handling": None}        # no sidecar: nothing known
    assert handling_changed(read_prior_z_block(tmp_path / "missing.json"), {"z_handling": "max"}, input_depth=9) is None


def test_the_approved_sentence_is_exact():
    assert rescale_sentence("Max projection") == PREFLIGHT_MAX


def test_a_clause_that_does_not_apply_is_left_out():
    head = ("This output was measured on Max projection. Thresholds you set and gates were set on those intensities; "
            "check them after this run.")
    assert rescale_sentence("Max projection", auto_thresholds=False) == head + " The focus cut is reset."
    assert rescale_sentence("Max projection", focus_cut=False) == head + " Automatic thresholds are estimated again."
    assert rescale_sentence("Max projection", auto_thresholds=False, focus_cut=False) == head


# ── the focus cut: Review's loader, the only writer of persistence.json ─────

def _review_ctx(tmp_path, z, z_previous=None):
    from types import SimpleNamespace

    dataset = SimpleNamespace(data_dir=str(tmp_path), pipeline_info={"z": z, "z_previous": z_previous},
                              persistence_doc=None, persistence_doc_degraded=False, persistence_doc_foreign=False)
    state = SimpleNamespace(dataset=dataset, qc=SimpleNamespace(params=None, focus_cut_reset_from=None))
    return SimpleNamespace(state=state, window=SimpleNamespace(_app_state=state))


def _doc_on_disk(tmp_path) -> dict:
    return json.loads((tmp_path / "persistence.json").read_text())


def test_review_stamps_the_focus_cut_and_drops_it_when_the_output_is_measured_on_another_setting(tmp_path):
    from review.domain.qc_params import QCParams
    from review.persistence import _doc, qc_params

    ctx = _review_ctx(tmp_path, {"handling": "max", "planes_total": 9})
    ctx.state.qc.params = QCParams(focus_min=0.4)
    qc_params.save_to_data_dir(ctx)
    assert _doc_on_disk(tmp_path)["qc_params"][FOCUS_CUT_STAMP_KEY] == _setting("max")
    # Review is reopened on the same output: the cut stays
    ctx = _review_ctx(tmp_path, {"handling": "max", "planes_total": 9})
    qc_params.load_from_data_dir(ctx)
    assert ctx.state.qc.params.focus_min == 0.4 and ctx.state.qc.focus_cut_reset_from is None
    # the output is measured again on mean; Review reopens it: the cut is gone, the default applies, and Home is told
    ctx = _review_ctx(tmp_path, {"handling": "mean", "planes_total": 9})
    qc_params.load_from_data_dir(ctx)
    assert ctx.state.qc.params.focus_min is None
    assert ctx.state.qc.focus_cut_reset_from == "Max projection"
    # the cut and its stamp left the file, and a later save of any other section does not bring them back
    assert "focus_min" not in _doc_on_disk(tmp_path)["qc_params"]
    assert FOCUS_CUT_STAMP_KEY not in _doc_on_disk(tmp_path)["qc_params"]
    doc = _doc.read(ctx.state)
    doc["heatmap_layouts"] = {"vmin": 3.0}
    _doc.write(ctx.state, doc)
    assert "focus_min" not in _doc_on_disk(tmp_path)["qc_params"]
    assert _doc_on_disk(tmp_path)["heatmap_layouts"] == {"vmin": 3.0}          # colour ranges are not touched
    # the next session has nothing to say: the flag is session only
    again = _review_ctx(tmp_path, {"handling": "mean", "planes_total": 9})
    qc_params.load_from_data_dir(again)
    assert again.state.qc.focus_cut_reset_from is None


def test_a_run_never_writes_persistence_json(tmp_path):
    """The stale-cache case: Review holds the cut in its cache while a run finishes into the folder."""
    from review.domain.qc_params import QCParams
    from review.persistence import _doc, qc_params

    ctx = _review_ctx(tmp_path, {"handling": "max", "planes_total": 9})
    ctx.state.qc.params = QCParams(focus_min=0.4)
    qc_params.save_to_data_dir(ctx)
    _doc.read(ctx.state)                                                    # Review has the document cached
    before = (tmp_path / "persistence.json").read_bytes()
    info = _sidecar(tmp_path)
    merge_z_block(info, {"z_handling": "mean"}, planes_total=9, prior_block=MAX9)
    assert (tmp_path / "persistence.json").read_bytes() == before           # only Review writes it


def _legacy_cut(tmp_path):
    from review.persistence import _doc

    (tmp_path / "persistence.json").write_text(json.dumps({"schema_version": _doc.SCHEMA_VERSION,
                                                           "qc_params": {"focus_min": 0.4}}))   # saved before stamps


def test_an_unstamped_cut_is_dropped_when_a_run_changed_the_setting_and_kept_when_it_did_not(tmp_path, monkeypatch,
                                                                                          stubbed_segmenter):
    """End to end: ``main`` records ``z_previous`` in the sidecar, Review's loader reads it through
    ``read_pipeline_info``."""
    from review.domain.viewer_state import read_pipeline_info
    from review.persistence import qc_params
    from tests._pipeline_plate import run_main
    from tests.test_zstack_reuse import _plate as _stack_plate_dir

    plate = _stack_plate_dir(tmp_path)
    out = plate / "out"

    def reload():
        _legacy_cut(out)
        ctx = _review_ctx(out, {})
        ctx.state.dataset.pipeline_info = read_pipeline_info(out)[3]
        qc_params.load_from_data_dir(ctx)
        return ctx.state.qc.params.focus_min if ctx.state.qc.params else None, ctx.state.qc.focus_cut_reset_from

    assert run_main(monkeypatch, plate, extra=("--z_handling", "max")) == 0
    assert reload() == (0.4, None)                                           # no change yet: the cut stays
    assert run_main(monkeypatch, plate, extra=("--z_handling", "max", "--force")) == 0
    assert reload() == (0.4, None)                                           # the same setting again: it stays
    assert run_main(monkeypatch, plate, extra=("--z_handling", "mean", "--force")) == 0
    assert reload() == (None, "Max projection")                              # another setting: it is gone
    assert run_main(monkeypatch, plate, extra=("--z_handling", "mean", "--force")) == 0
    assert reload() == (None, "Max projection")        # and a cut still unstamped after a run on the same setting goes


def test_the_focus_cut_stays_when_the_setting_did_not_change_or_there_is_no_record(tmp_path):
    from review.persistence import qc_params

    ctx = _review_ctx(tmp_path, {"handling": "mean", "planes_total": 9})
    _legacy_cut(tmp_path)                                                    # no stamp, and no z_previous in the sidecar
    qc_params.load_from_data_dir(ctx)
    assert ctx.state.qc.params.focus_min == 0.4
    ctx = _review_ctx(tmp_path, {"handling": "mean", "planes_total": 9}, z_previous=_setting("mean"))
    qc_params.load_from_data_dir(ctx)
    assert ctx.state.qc.params.focus_min == 0.4


# ── the pipeline's own call order ───────────────────────────────────────────

def test_a_run_that_changes_the_setting_stamps_the_earlier_one_beside_the_gates_it_found(tmp_path, monkeypatch,
                                                                                         stubbed_segmenter):
    """``main`` reads the earlier ``z`` block before it rewrites the sidecar, then ``merge_z_block`` compares."""
    from tests._pipeline_plate import run_main
    from tests.test_zstack_reuse import _info, _plate as _stack_plate_dir

    plate = _stack_plate_dir(tmp_path)
    assert run_main(monkeypatch, plate, extra=("--z_handling", "max")) == 0
    info_path = plate / "out" / "pipeline_info.json"
    info = json.loads(info_path.read_text())
    info["cell_gating"] = {"fluor_gates": {"gfp": 40.0}}                  # a gate the user drew: no stamp yet
    info_path.write_text(json.dumps(info))
    assert run_main(monkeypatch, plate, extra=("--z_handling", "mean", "--force")) == 0
    after = _info(plate)
    assert after["z"]["handling"] == "mean"
    assert after["cell_gating"][Z_SETTING_STAMP_KEY] == _setting("max")


def test_a_sidecar_from_before_the_z_block_is_stamped_as_page_0(tmp_path, monkeypatch, stubbed_segmenter):
    from tests._pipeline_plate import run_main
    from tests.test_zstack_reuse import _info, _plate as _stack_plate_dir

    plate = _stack_plate_dir(tmp_path)
    assert run_main(monkeypatch, plate) == 0
    info_path = plate / "out" / "pipeline_info.json"
    info = json.loads(info_path.read_text())
    info.pop("z", None)                                                     # as a build before the block wrote it
    info["cell_gating"] = {"fluor_gates": {"gfp": 40.0}}
    info_path.write_text(json.dumps(info))
    assert run_main(monkeypatch, plate, extra=("--z_handling", "max", "--force")) == 0
    assert _info(plate)["cell_gating"][Z_SETTING_STAMP_KEY] == _setting(None)


def test_nothing_is_stamped_when_only_automatic_values_were_there(tmp_path):
    info = _sidecar(tmp_path, cell_gating={"thresh_frac_on": {"gfp": 100.0},
                                           AUTO_THRESHOLD_KEY: {"gfp": _auto(100.0, "max")}})
    merge_z_block(info, {"z_handling": "mean"}, planes_total=9, prior_block=MAX9)
    assert Z_SETTING_STAMP_KEY not in _gating(info)


def test_a_stamp_a_review_save_left_is_not_overwritten_by_a_run(tmp_path):
    info = _sidecar(tmp_path, cell_gating={"fluor_gates": {"gfp": 40.0}, Z_SETTING_STAMP_KEY: _setting("plane", plane_index=1)})
    merge_z_block(info, {"z_handling": "mean"}, planes_total=9, prior_block=MAX9)
    assert _gating(info)[Z_SETTING_STAMP_KEY] == _setting("plane", plane_index=1)


# ── Home ────────────────────────────────────────────────────────────────────

def _home_ctx(tmp_path, *, z, stamp=None, cut_was=None):
    from tests.test_home_collect import _block, _ctx

    block = {"thresh_frac_on": {"gfp": 90.0}, "fluor_gates": {"gfp": 40.0}}
    if stamp is not None:
        block[Z_SETTING_STAMP_KEY] = stamp
    _sidecar(tmp_path, cell_gating=block)
    ctx = _ctx(_block(), info={"z": z}, data_dir=str(tmp_path))
    ctx.state.qc = SimpleNamespace(focus_cut_reset_from=cut_was)
    return ctx


def test_home_next_step_says_the_gates_were_set_on_another_setting(tmp_path):
    from review.features.home import collect as hc

    step = hc.next_step(_home_ctx(tmp_path, z={"handling": "mean", "planes_total": 6}, stamp=_setting("max")))
    assert step["lead"] == "Z setting changed."
    assert step["text"] == ("Thresholds you set and gates were set when this output was measured on Max projection; "
                            "it is now measured on Mean projection. Check them.")
    assert (step["action"], step["severity"], step["label"]) == ("gating", "warn", "Check them")


def test_home_names_a_changed_plane_and_a_reset_focus_cut(tmp_path):
    from review.features.home import collect as hc

    z = {"handling": "plane", "plane_index": 4, "planes_total": 6}
    step = hc.next_step(_home_ctx(tmp_path, z=z, stamp=_setting("plane", plane_index=1), cut_was="plane 2"))
    assert step["text"] == ("Thresholds you set and gates were set when this output was measured on plane 2; it is now "
                            "measured on plane 5. Check them. The focus cut you set was reset, so the default applies.")
    assert (step["action"], step["label"]) == ("gating", "Check them")


def test_a_focus_cut_only_change_offers_the_qc_controls(tmp_path):
    from review.features.home import collect as hc

    z = {"handling": "plane", "plane_index": 4, "planes_total": 6}
    step = hc.next_step(_home_ctx(tmp_path, z=z, cut_was="Max projection"))
    assert step["text"] == ("This output is now measured on plane 5, not Max projection. The focus cut you set was "
                            "reset, so the default applies.")
    assert (step["action"], step["label"]) == ("qc", "Open QC")


def test_the_reset_notice_is_session_only(tmp_path):
    """The loader sets the flag, and the next load clears it: nothing is stamped that would bring the notice back."""
    from review.features.home import collect as hc
    from review.persistence import qc_params

    z = {"handling": "mean", "planes_total": 9}
    ctx = _review_ctx(tmp_path, z, z_previous=_setting("max"))
    _legacy_cut(tmp_path)
    qc_params.load_from_data_dir(ctx)
    ctx.state.dataset.pipeline_info["z"] = z
    ctx.state.dataset.data_dir = str(tmp_path)
    assert "focus cut you set was reset" in hc.z_rescale_notice(ctx)["text"]
    qc_params.load_from_data_dir(ctx)                       # the next load: the cut is already gone from the file
    assert hc.z_rescale_notice(ctx) is None


@pytest.mark.parametrize("z,stamp", [
    ({"handling": "max", "planes_total": 6}, _setting("max")),             # the same setting
    ({"handling": "mean", "planes_total": 6}, None),                       # gates saved before the stamp existed
    ({"handling": "mean", "planes_total": 1}, _setting("max")),            # no stacks: every handling reads the same pixels
])
def test_home_says_nothing_when_the_scale_did_not_move(tmp_path, z, stamp):
    from review.features.home import collect as hc

    assert hc.z_rescale_notice(_home_ctx(tmp_path, z=z, stamp=stamp)) is None


@pytest.mark.parametrize("action", ["gating", "qc"])
def test_the_notice_buttons_open_cell_gating_where_the_qc_controls_are(qtbot, action):
    from PySide6.QtWidgets import QTabWidget, QWidget
    from review.features.home.controller import run_home_action

    tabs = QTabWidget()
    qtbot.addWidget(tabs)
    for name in ("Overview", "Sample Map", "Cell Gating"):
        tabs.addTab(QWidget(), name)
    ctx = SimpleNamespace(runtime=SimpleNamespace(home=SimpleNamespace(subtabs=tabs)))
    run_home_action(ctx, action)
    assert tabs.tabText(tabs.currentIndex()) == "Cell Gating"


# ── the pre-flight, through the real Analyze tab ────────────────────────────

def _stack_plate(tab, qtbot, tmp_path, *, handling="max", depth=6, plane_index=None) -> Path:
    root = _plate(tmp_path / "plate", {"A01": depth, "A02": depth})
    out = root / "out"
    out.mkdir()
    (out / "pipeline_info.json").write_text(json.dumps({
        "schema": "experiment:channel:well:fov:timepoint", "separator": "_", "nuclear_token": "DAPI",
        "fluor_tokens": ["GFP"],
        "z": {"handling": handling, "planes_total": depth, "plane_index": plane_index}}))
    (out / "persistence.json").write_text(json.dumps({"qc_params": {"focus_min": 0.4}}))     # a focus cut is set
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


def test_preflight_leaves_out_the_clauses_that_do_not_apply(tab, qtbot, tmp_path):
    root = _stack_plate(tab, qtbot, tmp_path, handling="max")
    _choose(tab, "mean")
    assert PREFLIGHT_MAX in tab._preflight_label.text()                    # a cut is set and auto-threshold is on
    (root / "out" / "persistence.json").write_text(json.dumps({"qc_params": {}}))      # no focus cut is set
    tab._preflight_timer.stop()
    tab.settle_folder_banners()
    assert tab._preflight_label.text().endswith("check them after this run. Automatic thresholds are estimated again.")
    (root / "out" / "persistence.json").write_text(json.dumps({"qc_params": {"focus_min": 0.4}}))
    tab._preflight_timer.stop()
    tab.settle_folder_banners()
    tab._form_binder.write("analyze.auto_threshold", False)                # the run's auto-threshold is off
    assert tab._preflight_label.text().endswith("check them after this run. The focus cut is reset.")


def test_preflight_names_an_earlier_plane_and_range(tab, qtbot, tmp_path):
    _stack_plate(tab, qtbot, tmp_path, handling="plane", plane_index=1)
    _choose(tab, "max")
    assert "This output was measured on plane 2. Thresholds you set" in tab._preflight_label.text()


def test_preflight_takes_a_sidecar_with_no_z_block_as_page_0_on_a_stack_input(tab, qtbot, tmp_path):
    root = _stack_plate(tab, qtbot, tmp_path, handling="max")
    info = json.loads((root / "out" / "pipeline_info.json").read_text())
    del info["z"]
    (root / "out" / "pipeline_info.json").write_text(json.dumps(info))
    tab._preflight_timer.stop()
    tab.settle_folder_banners()
    assert "This output was measured on Plane 1 (earlier version)." in tab._preflight_label.text()
