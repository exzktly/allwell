"""Each sample's suggested settings (``datasets/demo_data/catalogue.py``) reach the run unchanged, key by key.

Driven through the app's own path (``tests/_demo_argv.py``): the hand-off onto a real form that first holds other
values for the same settings, then Run; the argv is read back with the pipeline's own parser and compared with the
preset.  The datasets are small stand-ins shaped like the real ones (field and channel names, depth, stamped record).
"""
from __future__ import annotations

import zipfile

import numpy as np
import pytest
import tifffile

from datasets.demo_data import demo_data_compute, synthetic_compute
from datasets.demo_data.catalogue import CATALOGUE, entry
from pipeline.cli_args import build_parser
from pipeline.zstack import write_stack
from tests._demo_argv import app_argv, handed_off_form

def _pick(combo, value) -> None:
    index = combo.findData(value)
    assert index >= 0, value
    combo.setCurrentIndex(index)


def _dirty(form) -> None:
    """Put another value in every control a preset has a say in.  Written to the controls themselves, never through the
    restore under test: a restore that stopped reading a key would otherwise leave the stale value unwritten too."""
    for name, value in (("_csv_prefix_edit", "stale"), ("_nuclear_token_edit", "old"),
                        ("_expected_nucleus_um_edit", "33"), ("_min_nucleus_area_edit", "999"),
                        ("_tophat_radius_nir_edit", "7"), ("_tophat_radius_fluor_edit", "8"),
                        ("_fft_small_nir_edit", "3"), ("_fft_small_fluor_edit", "4")):
        getattr(form, name).setText(value)
    for name in ("_no_tophat_nir_cb", "_no_tophat_fluor_cb", "_qc_remove_debris_cb"):
        getattr(form, name).setChecked(True)
    for name in ("_auto_threshold_cb", "_run_check_cb"):
        getattr(form, name).setChecked(False)
    _pick(form._classical_foreground_cb, "otsu")
    _pick(form._classical_seeds_cb, "spacing")
    if hasattr(form, "_track_on_cb"):       # a build without the Tracking feature has no such controls
        form._track_interval_edit.setText("77")
        form._track_on_cb.setChecked(True)
        form._track_drift_cb.setChecked(False)
        _pick(form._track_mode_combo, "greedy_nodiv")
    form._schema_picker.setSeparator("-")
    form._schema_picker.setSchema("well:channel:fov:timepoint")
    if form._nanowell_cb.isEnabled():
        form._nanowell_cb.setChecked(True)
        form._nanowell_format_cb.setCurrentIndex(max(form._nanowell_format_cb.count() - 1, 0))
    # Both run-time detection boxes ticked: either would replace the channels the preset names, or refuse the run.
    form._auto_detect_cb.setChecked(True)
    form._add_detected_channels_cb.setChecked(True)
    form._background_cb.setValue("robust_mesh")
    form._flatfield_cb.setValue("gaussian")
    form._set_fluor_rows(["x", "y"], smfish=["x"], phase="y")
    form._form_binder.write_many({"analyze.z_handling": "mean", "analyze.z_step_every": "3",
                                  "analyze.z_range": (1, 2), "analyze.z_step_um": "7",
                                  "analyze.pixel_size_um": "9"})
    _pick(form._seg_method_cb, "stardist_nuclei")
    # Not dirtied, because the argv never carries them under a preset, so nothing left on the form can reach the run:
    # ``z_plane_index`` (sent only when Measure on is one plane) and ``cytoplasm_token`` (sent only with StarDist's
    # seeded watershed to the cell, ``build_pipeline_args``).  Every sample's preset is classical, at max or volume.


#: Keys the argv spells by leaving the flag out when the value is the parser's default or blank.
_BLANK = (None, "", [], False)


def _stacks(dataset, channels, fields, depth=5, wells=("A01",)):
    (dataset / "in").mkdir(parents=True)
    for well in wells:
        with zipfile.ZipFile(dataset / "in" / f"{well}.zip", "w") as archive:
            for channel in channels:
                for field in fields:
                    buffer = __import__("io").BytesIO()
                    if depth == 1:     # a single plane, as a 2-D sample's frames are
                        tifffile.imwrite(buffer, np.zeros((16, 16), np.uint16))
                    else:
                        write_stack(buffer, np.zeros((depth, 16, 16), np.uint16), z_step_um=None)
                    archive.writestr(f"E_{channel}_{well}_{field}_t000.tif", buffer.getvalue())


def _dataset(sample_id, root):
    if sample_id == "synthetic":
        synthetic_compute.render_synthetic_plate(root)
    elif sample_id in demo_data_compute.CTC_SEQUENCES:
        seq = demo_data_compute.CTC_SEQUENCES[sample_id]
        _stacks(root, ("nuc",), ("f0", "f1"), depth=5 if seq.um_per_plane else 1)
        demo_data_compute.stamp_scale(root, seq.um_per_px, seq.um_per_plane)
    else:
        _stacks(root, ("nuc",), ("f0",), wells=("A01", "A02", "A03", "A04"), depth=51)
        demo_data_compute.stamp_scale(root, demo_data_compute.BBBC050_UM_PER_PX, demo_data_compute.BBBC050_UM_PER_PLANE)
    return root


def _parsed(argv):
    assert argv[1].endswith("process_microscopy.py")
    return vars(build_parser().parse_args(argv[2:]))


def _same(got, want) -> bool:
    if want in _BLANK and got in (None, "", [], False, 0):
        return True
    if isinstance(want, list):
        return list(got or []) == want
    if isinstance(want, str) and isinstance(got, (int, float)):
        return got == float(want)
    return got == want


def _tracking():
    """The Analyze form's tracking section; a build without the Tracking feature has none, and CHO's preset asks for it."""
    return pytest.importorskip("analyze.tracking_section", reason="the Tracking feature is not in this build")


@pytest.mark.parametrize("box", ["_auto_detect_cb", "_add_detected_channels_cb"])
@pytest.mark.parametrize("sample_id", [sample.id for sample in CATALOGUE])
def test_a_ticked_detection_box_does_not_replace_the_preset_s_channels(qtbot, monkeypatch, tmp_path, sample_id, box):
    """A box left ticked from earlier work (choosing a queued job's output ticks *Detect schema & channels* by itself)
    is unticked by the hand-off.  Measured before the fix on the real archives: CHO refused under either box ("No well
    and channel pair was identified"; "No fluorescent channel was listed"), and a two-channel sample ran one channel alone, without
    its Phase role under full detection."""
    preset = entry(sample_id).preset
    if preset["execution_options"]["track"]:
        _tracking()
    form = handed_off_form(qtbot, monkeypatch, _dataset(sample_id, tmp_path / sample_id), preset,
                           before=lambda f: getattr(f, box).setChecked(True))
    assert not form._auto_detect_cb.isChecked() and not form._add_detected_channels_cb.isChecked()
    got = _parsed(app_argv(form, monkeypatch))
    want = preset["execution_options"]
    assert (got["filename_schema"], got["nuclear_token"], list(got["fluor_tokens"]), got["phase_token"] or "") == (
        want["filename_schema"], want["nuclear_token"], want["fluor_tokens"], want["phase_token"])


def test_every_sample_has_a_preset():
    assert [sample.id for sample in CATALOGUE if not sample.preset] == []


@pytest.mark.parametrize("sample_id", [sample.id for sample in CATALOGUE])
def test_the_preset_reaches_the_run_key_by_key(qtbot, monkeypatch, tmp_path, sample_id):
    preset = entry(sample_id).preset
    if preset["execution_options"]["track"]:
        _tracking()
    dataset = _dataset(sample_id, tmp_path / sample_id)
    form = handed_off_form(qtbot, monkeypatch, dataset, preset, before=_dirty)
    argv = app_argv(form, monkeypatch)
    got = _parsed(argv)
    want = preset["execution_options"]
    parser_defaults = vars(build_parser().parse_args(["--input_dir", "i", "--output_dir", "o"]))
    wrong = {}
    for key, value in want.items():
        # Settings the run does not use are not sent: tracking's own when it is off, the volume's when it is not one.
        if key in ("track_model", "track_no_drift", "track_interval_min") and not want["track"]:
            value = parser_defaults[key]
        if key in ("tophat_radius_nir", "tophat_radius_fluor") and value == "":
            value = parser_defaults[key]
        if not _same(got[key], value):
            wrong[key] = (got[key], value)
    assert wrong == {}


def test_the_cho_run_tracks_a_whole_volume(qtbot, monkeypatch, tmp_path):
    """S3: always tracked, 3-D, with the model that links volumes and the challenge's 9.5 minute step."""
    _tracking()
    form = handed_off_form(qtbot, monkeypatch, _dataset("cho", tmp_path / "cho"), entry("cho").preset)
    got = _parsed(app_argv(form, monkeypatch))
    assert (got["z_handling"], got["z_volume_method"], got["expected_nucleus_um"]) == ("volume", "3d", 10.0)
    assert (got["track"], got["track_model"], got["track_interval_min"]) == ("greedy", "ctc", 9.5)


def test_the_cho_preset_is_refused_without_trackastra(qtbot, monkeypatch, tmp_path):
    """S3: tracking is on, so a computer with no tracking Python gets the form's own reason, not an untracked run."""
    tracking = _tracking()
    form = handed_off_form(qtbot, monkeypatch, _dataset("cho", tmp_path / "cho"), entry("cho").preset)
    form._form_state.track_local = "unset"
    assert form._tracking_validation_error(check_input=False) == tracking.UNSET_PROBLEM
    monkeypatch.setattr(form, "_local_tracking_python", lambda: "")
    monkeypatch.setattr(form._runner, "start", lambda *a, **k: pytest.fail("started"))
    assert form.start_run(form._collect_run_spec())


@pytest.mark.parametrize(("sample_id", "interval", "classical"), [
    ("hela", 30.0, {"classical_foreground": "li", "classical_seeds": None, "expected_nucleus_um": 9.0}),
    ("gowt1", 5.0, {"classical_foreground": "li_otsu_switch", "classical_seeds": "spacing", "expected_nucleus_um": 10.0})])
def test_a_2d_challenge_run_tracks_single_planes_with_its_time_step(qtbot, monkeypatch, tmp_path, sample_id, interval,
                                                                    classical):
    """HeLa and GOWT1: no Z handling (the frames are single planes), the 2-D model, the challenge's time step, and the
    segmentation measured against the challenge's truth (``tests/test_demo_public.py``)."""
    _tracking()
    form = handed_off_form(qtbot, monkeypatch, _dataset(sample_id, tmp_path / sample_id), entry(sample_id).preset,
                           before=_dirty)
    got = _parsed(app_argv(form, monkeypatch))
    assert got["z_handling"] is None
    assert {key: got[key] for key in classical} == classical
    assert (got["track"], got["track_model"], got["track_interval_min"]) == ("greedy", "general_2d", interval)


def test_the_embryo_run_is_a_whole_volume_seeded_by_spacing_and_not_tracked(qtbot, monkeypatch, tmp_path):
    form = handed_off_form(qtbot, monkeypatch, _dataset("bbbc050", tmp_path / "m"), entry("bbbc050").preset,
                           before=_dirty)
    argv = app_argv(form, monkeypatch)
    got = _parsed(argv)
    assert (got["z_handling"], got["z_volume_method"], got["classical_seeds"]) == ("volume", "3d", "spacing")
    assert "--track" not in argv
