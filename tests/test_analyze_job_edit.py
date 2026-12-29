"""``AnalyzeTab.hydrate_job`` is a true inverse of ``collect_spec``.

The Job Queue's edit flow is collect → store → hydrate → collect: a queued
Analyze job's spec is written into the form, the user changes what they came
to change, and the form is collected straight back over the stored spec. Any
option the hydrator cannot restore is therefore not merely "not shown" — it is
silently replaced by whatever the live form happened to hold, in a spec the
user believes they only edited one field of.

The round trip below is the guard for that. It is deliberately built from a
spec whose every value differs from the form's default, because a round trip
over defaults passes without restoring anything at all.
"""

from __future__ import annotations

from tests._remotes import add_remote

import copy
from pathlib import Path
import json

import pytest


# A fully-populated, entirely non-default run. Every value here differs from
# what a freshly-built AnalyzeTab collects — `test_the_fixture_is_all_non_default`
# proves it, so this file cannot rot into a vacuous pass.
_OPTS = {
    "raw": "/data/plate7",
    "scratch_dir": "/scratch/allwell",
    "nuclear_token": "DAPI",
    "fluor_tokens": ["GFP", "RFP", "BF"],
    "csv_prefix": "quantified",
    "tophat_radius_nir": "77",
    "tophat_radius_fluor": "88",
    "fft_small_nir": "5",
    "fft_small_fluor": "6",
    "mesh_ratio": "4.5",
    "mesh_sigma": "2.5",
    "no_tophat_nir": True,
    "no_tophat_fluor": True,
    # Always-on constants in _collect_run_options — carried so the comparison
    # is over the whole dict, not a subset of it.
    "compress_input_well_folders": True,
    "compress_output_well_folders": True,
    "remote_batch_size": "12",
    "remote_upload_ahead": "well",
    # One choice of three on the form ("If a well already has output"): Redo
    # it is force with incremental off. The pipeline always ignored
    # --incremental under --force, so force+incremental was never a state of
    # its own; the Fill-in-what's-missing round trip is its own test below.
    "force": True,
    "incremental": False,
    "force_wells": ["A1", "B2"],
    "only_wells": ["A1", "B2", "C3"],
    "skip_wells": ["D4"],
    "cpu_only": True,
    "allow_low_disk": True,
    # The two image-storage options, both off (their defaults are on), in the
    # pipeline's own spelling — analyze/storage_options.py.
    "phase_output": "copy",
    "tophat_dtype": "float32",
    "tf_threads": "4",
    "workers": "3",
    "stardist_tile_px": "512",
    "stardist_prob_thresh": "0.45",
    "stardist_nms_thresh": "0.3",
    "filename_schema": "channel:well:fov:timepoint:experiment",
    "filename_sep": "-",
    "smfish_tokens": ["RFP"],
    "shape_features": ["area", "solidity"],
    # A nanowell run applies no Image correction, so its spec always carries
    # none (``qc_section._correction_options``); the standard-plate round trip
    # below, with ``_STANDARD_CORRECTIONS``, is the one that restores real values.
    "flatfield": "none",
    "background": "none",
    "background_well": "",
    "background_well_map": "",
    "auto_threshold": False,
    "run_check": False,
    "auto_threshold_method": "controls",
    "pos_control_well": "A1",
    "neg_control_well": "A2",
    "qc_remove_debris": True,
    "qc_min_area": "10.0",
    "qc_max_area": "900.0",
    "qc_min_solidity": "0.5",
    # Both non-default, so a hydration that drops either shows: the checkbox
    # ships on, and the cut ships blank.
    "measure_focus": False,
    "focus_min": "0.083",
    "phase_token": "BF",
    "segmentation_method": "cellpose_labelfree",   # nanowell mode pins the label-free method, so a saved spec states it
    "cytoplasm_token": "",
    "min_nucleus_area_px": "75",
    "cellpose_model": "nuclei",
    "cellpose_diameter": "30.0",
    "cellpose_flow_threshold": "0.6",
    "cellpose_cellprob_threshold": "0.1",
    "cellpose_nuclei_channel": "1",
    "classical_foreground": "otsu",              # not the default (li_otsu_switch), so the round trip proves it is restored
    "classical_seeds": "spacing",                # not the default (blank: the depth of the dip), the same
    "expected_nucleus_um": "7.5",                # not the form's 10, the same
    # Nanowell mode on, with every field away from the form's blank, so the round trip proves each is restored.
    "nanowell_format": "custom",
    "nanowell_diameter_um": "60",
    "nanowell_pitch_um": "90",
    "nanowell_grid": "3x4",
    "nanowell_scan": "bottom-right-column-serpentine",
    "nanowell_overlap_percent": "12",
    "nanowell_pixel_size_um": "0.8",
    "nanowell_cell_diameter_um": "22",
    "nanowell_flow_threshold": "0.9",
    "nanowell_cellprob_threshold": "-1.5",
    "nanowell_margin_um": "6",
    "nanowell_square_edge_deg": "5",
    "nanowell_occluded_below": "0.6",
    "nanowell_clipped_below": "0.7",
    "nanowell_geometry": "infer",
    "nanowell_cellpose_model": "livecell_cp3",
    "nanowell_resize": "none",                  # not the default, so the round trip proves it is restored
    "nanowell_segment_on": "raw",              # not the default, so the round trip proves it is restored
    "nanowell_segment_scope": "tile",          # the same
    "nanowell_empty_well": "H12",              # the same
    "nanowell_fluor_background": "empty_well",  # the same
    "nanowell_registration_from": "/data/plate6/out",
    # Tracking, with each value away from the form's default. ``track`` is blank because this spec is a nanowell run
    # (which is never tracked); a tracked spec is held in tests/test_tracking_analyze_form.py.
    "track": "",
    "track_model": "ctc",
    "track_no_drift": True,
    "track_no_division_filter": True,
    "track_interval_min": "20",
    # The Z stack card, with every row it shows away from the form's default. ``z_plane_index`` is blank because the
    # plane belongs to *One plane*, which hides Planes and Use every nth plane; tests/test_zstack_card.py round-trips a
    # plane job. The range and the stride are in plane indices ("1:9" is planes 2 to 10 on the card).
    "z_handling": "mean",
    "z_plane_index": None,
    "z_range_index": "1:9",
    "z_step_every": 2,
    # The Z setting the focus cut above was typed for. Derived from the card (``run_options.focus_cut_setting_json``):
    # the box shows a cut only while the card reads its setting, so this is always the card's own, and a restore that
    # agrees with the card keeps both.
    "focus_min_z_setting": json.dumps({"handling": "mean", "plane_index": None, "range_index": [1, 9],
                                       "step_every": 2}),
}

# A build without the Tracking feature has a form with no tracking options (row J14).
from tests._track_build import keep  # noqa: E402

_OPTS = keep(_OPTS, tracking=lambda key: key.startswith("track"))

# ``cleanup_remote`` / ``dry_run_cleanup`` are remote-only settings: nothing
# reads either on a local run, because ``PipelineRunner`` passes them only down
# the remote branch. This local spec therefore carries the form's own defaults,
# and the variants that matter are the ones naming a remote — ``_REMOTE_SPEC``
# below. (The form no longer rewrites the two boxes when "Run on:" returns to
# Local; it only hides them. Doing so silently dropped a dry-run tick and
# re-armed an auto-delete the user had turned off.)
_SPEC = {
    "opts": dict(_OPTS),
    "remote_name": None,
    "cleanup_remote": "all",
    "dry_run_cleanup": False,
    "output_filter": "full",
    "selective_channels": True,
    # Non-default, so the round trip proves the flag is restored rather than
    # merely left at the form's own default.
    "auto_detect": True,
    "add_detected_channels": True,
}

# Both remote variants below are combinations the form can actually reach.
# ``_refresh_remote_controls`` *enables* dry-run only while auto-delete is
# checked, so "auto-delete off, dry-run on" is a state the user cannot get to
# by clicking; only a hand-edited job_queue.json could hold one.
_REMOTE_SPEC = {
    **_SPEC,
    "remote_name": "bench-box",
    "cleanup_remote": "all",
    "dry_run_cleanup": True,
}

_REMOTE_NO_CLEANUP_SPEC = {
    **_SPEC,
    "remote_name": "bench-box",
    "cleanup_remote": "none",
    "dry_run_cleanup": False,
}


# Otsu *with* both control wells filled. Reachable and dormant — the wells are
# ignored by an Otsu run (see ``_auto_threshold_validation_error``: "Otsu needs
# no wells; any text is dormant") — and it is the one shape that catches a
# hydrator inferring the method from the wells instead of reading it. A spec
# whose method and wells agree round-trips even when the method is never
# restored at all.
_OTSU_WITH_WELLS_SPEC = {
    **_SPEC,
    "opts": {**_OPTS, "auto_threshold": True, "auto_threshold_method": "otsu"},
}

# Blank means "use the model's own default" for both StarDist thresholds. The
# spec has to be hydrated *over* a form already holding real values for this to
# prove anything — which is exactly the edit-a-queued-job situation.
#: A standard plate's Image correction, set to values a fresh form does not hold. Its run applies them, unlike a
#: nanowell run's, so a standard spec is the one that proves they are restored. The map is the written form the
#: editor produces — an explicit well list, never a range, so what is stored round-trips to itself.
_STANDARD_CORRECTIONS = {"flatfield": "gaussian", "background": "top_hat", "background_well": "H12",
                         "background_well_map": "H12=A01,A02"}

_BLANK_THRESHOLDS_SPEC = {
    **_SPEC,
    "opts": {**_OPTS, "stardist_prob_thresh": "", "stardist_nms_thresh": ""},
}


@pytest.fixture
def tab(qtbot):
    from analyze.tab import AnalyzeTab

    t = AnalyzeTab()
    qtbot.addWidget(t)
    # A remote the form can select without a remotes.toml on disk, added the
    # same way AnalyzeTab._refresh_remotes adds the real ones.
    add_remote(t, "bench-box")
    return t


def test_the_fixture_is_all_non_default(tab):
    """Guards the guard: a round trip over default values proves nothing.

    Every key in ``_OPTS`` that a hydrator could plausibly get wrong must
    differ from what a fresh form collects. The two always-on constants are
    exempt — they have no widget to restore them into and cannot vary.
    """
    constants = {"compress_input_well_folders", "compress_output_well_folders",
                 # nanowell mode pins label-free segmentation, which has no cytoplasm channel, so a saved
                 # nanowell spec always carries it blank.
                 "cytoplasm_token",
                 # and applies no Image correction, so it always carries none of it; the standard-plate round
                 # trip (_STANDARD_CORRECTIONS) restores real values.
                 "flatfield", "background", "background_well", "background_well_map",
                 # Off whenever force is on: one choice of three (see _OPTS), so it cannot differ from the
                 # default in the same fixture as force; test_fill_in_what_is_missing_round_trips covers it.
                 "incremental",
                 # A nanowell run is never tracked, so this spec's mode is blank; tests/test_tracking_analyze_form.py
                 # round-trips a tracked remote spec.
                 "track",
                 # The plane is only for One plane, which hides the range and the stride this spec carries.
                 "z_plane_index"}
    default = tab.collect_spec()["opts"]
    same = [k for k, v in _OPTS.items() if k not in constants and default.get(k) == v]
    assert not same, f"these fixture values match the form default, so they test nothing: {same}"


def test_hydrate_then_collect_reproduces_the_spec(tab):
    """The round trip. A key that survives here is a key the edit flow keeps."""
    tab.hydrate_job(_SPEC)
    assert tab.collect_spec() == _SPEC


def test_a_standard_plate_s_image_correction_round_trips(tab):
    spec = copy.deepcopy(tab.collect_spec())                 # a standard plate, as the form collects one
    assert all(spec["opts"][k] != v for k, v in _STANDARD_CORRECTIONS.items())
    spec["opts"].update(_STANDARD_CORRECTIONS)
    tab.hydrate_job(_SPEC)                                   # over a nanowell job, which sends none of them
    tab.hydrate_job(spec)
    assert tab.collect_spec() == spec


def test_fill_in_what_is_missing_round_trips(tab):
    """The third value of the existing-output choice, which _SPEC (Redo it)
    cannot carry: incremental on, force off."""
    spec = copy.deepcopy(_SPEC)
    spec["opts"]["force"] = False
    spec["opts"]["incremental"] = True
    tab.hydrate_job(spec)
    assert tab._existing_output_cb.value() == "incremental"
    assert tab.collect_spec() == spec


@pytest.mark.parametrize("spec", [_REMOTE_SPEC, _REMOTE_NO_CLEANUP_SPEC],
                         ids=["dry-run", "no-cleanup"])
def test_hydrate_then_collect_reproduces_a_remote_spec(tab, spec):
    """The remote-only settings round-trip too.

    Separate from the local round trip because ``cleanup_remote`` and
    ``dry_run_cleanup`` are inert for a local run — the form resets them —
    so only a spec naming a remote can show they are carried at all. Both
    variants are needed: between them they vary each flag away from what the
    local spec pins it to.
    """
    tab.hydrate_job(spec)
    assert tab.collect_spec() == spec


@pytest.mark.parametrize("mode", ["batch", "well", "none"])
def test_every_upload_ahead_mode_round_trips(tab, mode):
    """Review tracker H4 reported "all" coming back as "batch". There is no such mode: these three are the whole
    set (``services.remote_batch_step.UPLOAD_AHEAD_CHOICES``), and each is restored as stored."""
    from services.remote_batch_step import UPLOAD_AHEAD_CHOICES

    assert sorted(m for m, _label in UPLOAD_AHEAD_CHOICES) == ["batch", "none", "well"]
    spec, before = copy.deepcopy(_REMOTE_SPEC), copy.deepcopy(_REMOTE_SPEC)
    spec["opts"]["remote_upload_ahead"] = mode
    before["opts"]["remote_upload_ahead"] = "batch" if mode == "none" else "none"
    tab.hydrate_job(before)                                  # over a job holding another mode
    tab.hydrate_job(spec)
    assert tab.collect_spec()["opts"]["remote_upload_ahead"] == mode


def test_an_upload_ahead_value_that_is_no_mode_is_edited_as_what_the_run_would_do(tab):
    """A stored value that is not a mode (a hand-edited job) is run as the default by the runner
    (``upload_ahead_mode``), so the editor shows that mode instead of a blank choice saving something else."""
    from services.remote_batch_step import upload_ahead_mode

    spec = copy.deepcopy(_REMOTE_SPEC)
    spec["opts"]["remote_upload_ahead"] = "all"
    tab.hydrate_job(spec)
    assert tab.collect_spec()["opts"]["remote_upload_ahead"] == upload_ahead_mode("all") == "batch"


def test_the_auto_threshold_method_is_read_not_inferred(tab):
    """Otsu stays Otsu even when both control wells happen to be filled.

    ``_apply_pipeline_info`` infers the method from whether both wells are
    named, which is right for the sidecar it was written for and wrong for a
    job spec that states the method outright.
    """
    tab.hydrate_job(_OTSU_WITH_WELLS_SPEC)
    assert tab.collect_spec() == _OTSU_WITH_WELLS_SPEC


def test_blank_stardist_thresholds_overwrite_populated_fields(tab):
    """A blank threshold is a value, and must replace one already on the form.

    ``_restore_stardist_thresholds`` skips anything it cannot read as a float,
    so a blank would otherwise leave the previous job's number in place — the
    next run then gets a threshold nobody asked for.
    """
    tab.hydrate_job(_SPEC)                      # real numbers in both fields
    assert tab.collect_spec()["opts"]["stardist_prob_thresh"] == "0.45"
    tab.hydrate_job(_BLANK_THRESHOLDS_SPEC)     # now blank them
    assert tab.collect_spec() == _BLANK_THRESHOLDS_SPEC


def test_hydrate_covers_every_option_collect_produces(tab):
    """No option may be added to the form without a hydration counterpart.

    ``_OPTS`` is compared key-for-key against a live collection rather than
    spot-checked, so a new entry in ``_collect_run_options`` fails this test
    until it is given a value here — at which point the round trip above is
    what proves it actually restores.
    """
    assert set(tab.collect_spec()["opts"]) == set(_OPTS)


def test_hydrate_leaves_the_preview_path_alone(tab):
    """``show_job`` stays the shallow preview it is documented to be.

    Hydration is the edit path; preview deliberately touches only the input
    field, so that clicking a queued row never rewrites the form under a user
    who was only looking.
    """
    tab.show_job({"opts": {"raw": "/data/other"}})
    collected = tab.collect_spec()["opts"]
    assert collected["raw"] == "/data/other"
    # Everything else is still the form's own state, not the preview spec's.
    assert collected["nuclear_token"] != _OPTS["nuclear_token"]


# ── hydrating one job over another ───────────────────────────────────────────
#
# The round trip above always hydrates a *fresh* form, which is the one case a
# set-only restore cannot fail. The real edit flow hydrates over whatever the
# last job left behind, and that is where a falsy value has to overwrite.

@pytest.mark.parametrize("key,attr,populated", [
    ("scratch_dir", "_scratch_edit", "/scratch/allwell"),
    ("raw", "_input_edit", "/data/plate7"),
])
def test_a_blank_value_overwrites_the_previous_job_s(tab, key, attr, populated):
    """Regression: `_apply_pipeline_info` is set-only for both of these
    (`if scratch and ...`, `if in_dir:`), so hydrating a job that has no
    scratch directory over a form that does left the previous job's path in
    the field — and collecting it back wrote that path into this job."""
    tab.hydrate_job(_SPEC)
    assert getattr(tab, attr).text() == populated

    tab.hydrate_job({**_SPEC, "opts": {**_OPTS, key: None}})
    assert getattr(tab, attr).text() == ""
    assert tab.collect_spec()["opts"][key] in (None, "", ".")


def test_a_missing_remote_is_reported_rather_than_silently_swapped(tab):
    """A job naming a remote this install no longer has cannot be restored.

    Saving the edit anyway would rewrite the job to run on whichever machine
    happened to be selected — a different computer, silently. hydrate_job
    returns the problem so the caller can say so.
    """
    problems = tab.hydrate_job({**_SPEC, "remote_name": "gone-box"})
    assert problems, "a vanished remote must be reported"
    assert "gone-box" in problems[0]


def test_a_remote_that_still_exists_reports_nothing(tab):
    assert tab.hydrate_job(_REMOTE_SPEC) == []
    assert tab.collect_spec()["remote_name"] == "bench-box"


def test_a_saved_job_that_names_no_background_method_is_edited_as_the_one_it_ran_as(tab):
    """Before the default moved to ``robust_mesh`` a job written with no background method ran as ``sliding_disk``
    (``services.pipeline_service``), and still does. Editing it must show that, not the form's own default: a key the
    options do not carry leaves the field as it is, and saving would then change what the job runs."""
    from services.pipeline_service import build_pipeline_args

    spec = copy.deepcopy(tab.collect_spec())
    del spec["opts"]["background"]
    tab.hydrate_job(spec)
    assert tab._background_cb.value() == "sliding_disk"
    saved = tab.collect_spec()["opts"]
    assert saved["background"] == "sliding_disk"
    argv = build_pipeline_args(Path("/x/process_microscopy.py"), Path("/in"), Path("/out"), spec["opts"])
    assert argv[argv.index("--background") + 1] == "sliding_disk"


def test_a_saved_job_that_names_a_background_method_keeps_it(tab):
    spec = copy.deepcopy(tab.collect_spec())
    spec["opts"]["background"] = "top_hat"
    tab.hydrate_job(spec)
    assert tab.collect_spec()["opts"]["background"] == "top_hat"
