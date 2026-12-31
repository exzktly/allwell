"""``allwell-remote`` hands every option it parses to the host as the same option, or says in a roster why it does not.

Its ``_args_to_opts`` once listed a dozen options by hand and silently dropped the rest, so ``--background robust_mesh`` was sent
as the builder's own older default and ``--flatfield``, ``--mesh_ratio``, ``--fft_small_*`` never left the client. Two guards
hold it: the partition (every ``build_parser()`` destination is carried, inverted into the positive statement the builder reads,
or in ``NOT_CARRIED`` with its reason) and the round trip (each carried option, given alone with the companions it needs, parses
to the same value from the argv the host is sent as from the command line the person typed).
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from pipeline.cli_args import build_parser
from scripts import allwell_remote as remote
from services.pipeline_service import build_pipeline_args

_DESTS = {a.dest for a in build_parser()._actions}
_ARGV = ["--remote", "bench", "--input_dir", "in", "--output_dir", "out"]


def _sent(flags):
    """The namespace the host's parser makes of the argv allwell-remote builds for *flags*."""
    args = remote._build_argv_parser().parse_args([*_ARGV, *flags])
    argv = build_pipeline_args(Path("p.py"), Path("in"), Path("out"), remote._args_to_opts(args))
    return build_parser().parse_args(argv[2:]), argv


def _typed(flags):
    return build_parser().parse_args(["--input_dir", "in", "--output_dir", "out", *flags])


_NANOWELL = ["--nanowell_format", "100um", "--phase_token", "PH"]
_CUSTOM = ["--nanowell_format", "custom", "--phase_token", "PH", "--nanowell_diameter_um", "40", "--nanowell_pitch_um", "60"]
_GRID = [*_NANOWELL, "--nanowell_grid", "3x4", "--nanowell_scan", "top-left-row", "--nanowell_overlap_percent", "10",
         "--nanowell_pixel_size_um", "0.5"]
_DEBRIS = ["--qc_remove_debris"]
_CONTROLS = ["--pos_control_well", "A01", "--neg_control_well", "B01"]

#: destination -> the flags that set it (with what the builder needs to send it). One case per carried destination.
CASES = {
    "allow_low_disk": ["--allow_low_disk"], "background": ["--background", "sliding_disk"],
    "background_well": ["--flatfield", "empty_well", "--background_well", "H12"],
    "background_well_map": ["--flatfield", "empty_well", "--background_well", "H12", "--background_well_map", "A1=H12"],
    "cellpose_cellprob_threshold": ["--segmentation_method", "cellpose", "--cellpose_cellprob_threshold", "0.5"],
    "cellpose_diameter": ["--segmentation_method", "cellpose", "--cellpose_diameter", "30"],
    "cellpose_flow_threshold": ["--segmentation_method", "cellpose", "--cellpose_flow_threshold", "0.6"],
    "cellpose_model": ["--segmentation_method", "cellpose", "--cellpose_model", "cyto3"],
    "cellpose_nuclei_channel": ["--segmentation_method", "cellpose", "--cellpose_nuclei_channel", "DAPI"],
    "classical_foreground": ["--segmentation_method", "classical_threshold", "--classical_foreground", "otsu"],
    "classical_seeds": ["--segmentation_method", "classical_threshold", "--classical_seeds", "spacing"],
    "expected_nucleus_um": ["--segmentation_method", "classical_threshold", "--expected_nucleus_um", "14"],
    "cpu_only": ["--cpu_only"], "csv_prefix": ["--csv_prefix", "cells"],
    "cytoplasm_token": ["--segmentation_method", "stardist_seeded_watershed_cell", "--cytoplasm_token", "CYT"],
    "fft_small_fluor": ["--fft_small_fluor", "9"], "fft_small_nir": ["--fft_small_nir", "7"],
    "filename_schema": ["--filename_schema", "experiment:well:channel:fov:timepoint"], "filename_sep": ["--filename_sep", "-"],
    "flatfield": ["--flatfield", "gaussian"], "fluor_tokens": ["--fluor_tokens", "GFP", "RFP"],
    "focus_min": ["--focus_min", "2.5"], "focus_min_z_setting": ["--focus_min", "2.5", "--focus_min_z_setting", "max"],
    "force": ["--force"], "force_wells": ["--force_wells", "A01", "B02"], "incremental": ["--incremental"],
    "mesh_ratio": ["--mesh_ratio", "4"], "mesh_sigma": ["--mesh_sigma", "2.5"], "min_nucleus_area_px": ["--min_nucleus_area_px", "80"],
    "nanowell_cell_diameter_um": [*_NANOWELL, "--nanowell_cell_diameter_um", "20"],
    "nanowell_cellpose_model": [*_NANOWELL, "--nanowell_cellpose_model", "cyto3"],
    "nanowell_cellprob_threshold": [*_NANOWELL, "--nanowell_cellprob_threshold", "0.5"],
    "nanowell_clipped_below": [*_NANOWELL, "--nanowell_clipped_below", "0.3"],
    "nanowell_diameter_um": _CUSTOM, "nanowell_pitch_um": _CUSTOM,
    "nanowell_empty_well": [*_NANOWELL, "--nanowell_empty_well", "H12"],
    "nanowell_flow_threshold": [*_NANOWELL, "--nanowell_flow_threshold", "0.6"],
    "nanowell_fluor_background": [*_NANOWELL, "--nanowell_fluor_background", "empty_well"],
    "nanowell_format": _NANOWELL, "nanowell_geometry": [*_NANOWELL, "--nanowell_geometry", "infer"],
    "nanowell_grid": _GRID, "nanowell_margin_um": [*_NANOWELL, "--nanowell_margin_um", "5"],
    "nanowell_occluded_below": [*_NANOWELL, "--nanowell_occluded_below", "0.3"],
    "nanowell_overlap_percent": _GRID, "nanowell_pixel_size_um": _GRID, "nanowell_scan": _GRID,
    "nanowell_registration_from": [*_NANOWELL, "--nanowell_registration_from", "/earlier/run"],
    "nanowell_resize": [*_NANOWELL, "--nanowell_resize", "none"],
    "nanowell_segment_on": [*_NANOWELL, "--nanowell_segment_on", "raw"],
    "nanowell_segment_scale": [*_NANOWELL, "--nanowell_segment_scale", "tile"],
    "nanowell_segment_scope": [*_NANOWELL, "--nanowell_segment_scope", "tile"],
    "nanowell_square_edge_deg": [*_NANOWELL, "--nanowell_square_edge_deg", "10"],
    "neg_control_well": _CONTROLS, "pos_control_well": _CONTROLS, "no_save_tophat": ["--no_save_tophat"],
    "no_tophat_fluor": ["--no_tophat_fluor"], "no_tophat_nir": ["--no_tophat_nir"], "nuclear_token": ["--nuclear_token", "DAPI"],
    "only_wells": ["--only_wells", "A01", "B02"], "phase_output": ["--phase_output", "copy"], "phase_token": ["--phase_token", "PH"],
    "pixel_size_um": ["--pixel_size_um", "0.5"], "qc_max_area": [*_DEBRIS, "--qc_max_area", "900"],
    "qc_min_area": [*_DEBRIS, "--qc_min_area", "30"], "qc_min_solidity": [*_DEBRIS, "--qc_min_solidity", "0.8"],
    "qc_remove_debris": _DEBRIS, "segmentation_method": ["--segmentation_method", "classical_threshold"],
    "shape_features": ["--shape_features", "area", "solidity"], "smfish_filter_z": [
        "--z_handling", "volume", "--smfish_tokens", "SM", "--smfish_filter_z", "per_plane"],
    "smfish_tokens": ["--smfish_tokens", "SM"], "stardist_nms_thresh": ["--stardist_nms_thresh", "0.3"],
    "stardist_prob_thresh": ["--stardist_prob_thresh", "0.4"], "stardist_tile_px": ["--stardist_tile_px", "512"],
    "tf_threads": ["--tf_threads", "3"], "tophat_dtype": ["--tophat_dtype", "float32"],
    "tophat_radius_fluor": ["--tophat_radius_fluor", "60"], "tophat_radius_nir": ["--tophat_radius_nir", "80"],
    "track": ["--track", "greedy"], "track_interval_min": ["--track", "greedy", "--track_interval_min", "7.5"],
    "track_model": ["--track", "greedy", "--track_model", "ctc"], "track_no_drift": ["--track", "greedy", "--track_no_drift"],
    "track_no_division_filter": ["--track", "greedy", "--track_no_division_filter"],
    "workers": ["--workers", "2"], "z_handling": ["--z_handling", "max"],
    "z_plane_index": ["--z_handling", "plane", "--z_plane_index", "1"],
    "z_range_index": ["--z_handling", "max", "--z_range_index", "1:3"], "z_step_every": ["--z_handling", "max", "--z_step_every", "2"],
    "z_step_um": ["--z_handling", "volume", "--z_step_um", "0.4"],
    "z_volume_method": ["--z_handling", "volume", "--z_volume_method", "linked"],
}
#: The negative flags, which the builder reads as their positive statements.
CASES.update({flag: [f"--{flag}"] for flag in remote.INVERTED_OPTS.values()})


def test_every_parser_destination_is_carried_inverted_or_rostered_with_a_reason():
    carried = set(remote.CARRIED_OPTS)
    named = [carried, set(remote.INVERTED_OPTS.values()), set(remote.NOT_CARRIED)]
    unclassified = sorted(_DESTS - set().union(*named))
    assert not unclassified, f"{unclassified} reach neither the opts dict nor NOT_CARRIED (with a reason)"
    overlaps = sorted(d for i, a in enumerate(named) for b in named[i + 1:] for d in a & b)
    assert not overlaps, f"{overlaps} are both carried and rostered"
    assert not sorted((carried | set(remote.NOT_CARRIED) | set(remote.INVERTED_OPTS.values())) - _DESTS), "a name that is no option"
    assert all(reason.strip() for reason in remote.NOT_CARRIED.values())


def test_every_carried_destination_has_a_round_trip_case():
    missing = sorted((set(remote.CARRIED_OPTS) | set(remote.INVERTED_OPTS.values())) - set(CASES))
    assert not missing, f"no round-trip case for {missing}: add one to CASES"


@pytest.mark.parametrize("dest", sorted(CASES))
def test_an_option_parses_to_the_same_value_from_the_argv_the_host_is_sent(dest):
    flags = CASES[dest]
    typed, (sent, argv) = _typed(flags), _sent(flags)
    default = build_parser().parse_args(["--input_dir", "in", "--output_dir", "out"])
    assert getattr(typed, dest) != getattr(default, dest) or dest == "background", f"{flags} do not set {dest}"
    assert getattr(sent, dest) == getattr(typed, dest), f"{dest}: typed {getattr(typed, dest)!r}, the host is sent {argv}"


def test_a_run_given_no_background_is_sent_the_default_and_one_given_a_method_that_method():
    assert _sent([])[0].background == "robust_mesh" == _typed([]).background
    assert _sent(["--background", "sliding_disk"])[0].background == "sliding_disk"


def test_the_pixel_size_reaches_the_host_without_a_z_handling():
    """It scales robust_mesh's default radius (resolve_background_radius), so it is not only a volume's."""
    sent, argv = _sent(["--pixel_size_um", "0.202"])
    assert "--z_handling" not in argv and sent.pixel_size_um == 0.202


@pytest.mark.parametrize("flags, message", [
    (["--background_dir", "/blank"], "--background_dir is not available with allwell-remote: it stages the blank well from "
                                     "--background_well itself."),
    ([*_NANOWELL, "--nanowell_pixel_size_um", "0.5"],
     "--nanowell_scan, --nanowell_overlap_percent and --nanowell_pixel_size_um describe the tile grid for a dataset without an "
     "acquisition record, and go with --nanowell_grid."),
    (["--z_step_um", "0.4"], "--z_volume_method and --z_step_um need --z_handling volume."),
    (["--pixel_size_um", "0"], "--pixel_size_um must be a number of micrometres greater than zero."),
])
def test_what_only_the_remote_command_line_cannot_carry_it_refuses_with_its_own_words(flags, message):
    refusals: list[str] = []

    def error(text):
        refusals.append(text)
        raise SystemExit(2)

    args = remote._build_argv_parser().parse_args([*_ARGV, *flags])
    with pytest.raises(SystemExit):
        remote._refuse_like_the_local_cli(args, error)
    assert refusals == [message]


def test_main_refuses_before_it_looks_for_a_host_or_stages_anything(capsys):
    with pytest.raises(SystemExit) as raised:
        remote.main([*_ARGV, "--min_nucleus_area_px", "0"])
    assert raised.value.code == 2
    assert "--min_nucleus_area_px must be a positive integer." in capsys.readouterr().err


def test_the_pixel_size_help_says_it_also_scales_the_default_radius():
    help_text = " ".join(next(a for a in build_parser()._actions if a.dest == "pixel_size_um").help.split())
    assert help_text == ("The XY pixel size in micrometres. Absent: the acquisition record's. It sets the scale of a whole-volume run "
                         "(--z_handling volume), robust_mesh's default background radius, the classical segmenter's seed spacing, and the micrometre "
                         "lengths of the tracking step.")


def _refusal(entry, argv, capsys) -> str:
    capsys.readouterr()
    with pytest.raises(SystemExit) as raised:
        entry(argv)
    assert raised.value.code == 2
    return capsys.readouterr().err.strip().splitlines()[-1].split("error: ", 1)[1]


@pytest.mark.parametrize("flags", [["--min_nucleus_area_px", "0"], ["--pos_control_well", "A01"], ["--neg_control_well", "B01"]])
def test_the_local_and_the_remote_command_line_refuse_the_same_options_in_the_same_words(tmp_path, capsys, monkeypatch, flags):
    """The local refusal is read from ``process_microscopy.main`` itself, and the remote one must say exactly that."""
    import process_microscopy as pm

    (tmp_path / "in").mkdir()
    def local_main(argv):
        monkeypatch.setattr("sys.argv", ["process_microscopy.py", *argv])
        return pm.main()

    local = _refusal(local_main, ["--input_dir", str(tmp_path / "in"), "--output_dir", str(tmp_path / "out"), *flags], capsys)
    here = _refusal(remote.main, ["--remote", "bench", "--input_dir", str(tmp_path / "in"), "--output_dir", str(tmp_path / "out"),
                                  *flags], capsys)
    assert local == here and local.startswith("--")


def test_the_form_never_sends_a_lone_control_well(qtbot):
    """Through the real form: a well in one box only builds an argv without either well, so the refusal above is never the form's."""
    from analyze.tab import AnalyzeTab

    tab = AnalyzeTab()
    qtbot.addWidget(tab)
    tab._pos_control_well_edit.setText("A01")
    opts = tab.collect_spec()["opts"]
    assert (opts["pos_control_well"], opts["neg_control_well"]) == ("A01", "")
    argv = build_pipeline_args(Path("p.py"), Path("in"), Path("out"), opts)
    assert "--pos_control_well" not in argv and "--neg_control_well" not in argv
    tab._neg_control_well_edit.setText("B01")
    opts = tab.collect_spec()["opts"]
    argv = build_pipeline_args(Path("p.py"), Path("in"), Path("out"), {**opts, "auto_threshold_method": "controls"})
    assert argv[argv.index("--pos_control_well") + 1] == "A01" and argv[argv.index("--neg_control_well") + 1] == "B01"


_BAD = '[remote.bad]\nssh_alias = "-oX"\n'
_GOOD = '[remote.good]\nssh_alias = "box"\n'


@pytest.mark.parametrize("text", [_BAD + _GOOD, _GOOD + _BAD])
def test_a_server_left_out_of_the_file_ends_the_command_with_the_reason(tmp_path, text):
    """The real script in a process of its own, with an ``ssh`` and an ``rsync`` that would leave a mark if started."""
    config, bin_dir, mark = tmp_path / "remotes.toml", tmp_path / "bin", tmp_path / "started"
    config.write_text(text, encoding="utf-8")
    bin_dir.mkdir()
    (tmp_path / "in").mkdir()
    for name in ("ssh", "rsync"):
        (bin_dir / name).write_text(f'#!/bin/sh\necho "$0 $*" >> "{mark}"\nexit 255\n')
        (bin_dir / name).chmod(0o755)
    done = subprocess.run(
        [sys.executable, str(Path(remote.__file__)), "--remote", "bad", "--input_dir", str(tmp_path / "in"),
         "--output_dir", str(tmp_path / "out")],
        capture_output=True, text=True, timeout=60,
        env={**os.environ, "ALLWELL_REMOTES": str(config), "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"})
    why = "'ssh_alias' must not start with '-' (ssh would read it as an option)."
    assert done.returncode == 2
    assert done.stderr == (f"{config}: 'remote.bad' is left out: {why}\n"
                           f"'remote.bad' is in {config} but is left out: {why} Correct or delete that entry there.\n")
    assert done.stdout == "" and not mark.exists() and not (tmp_path / "out").exists()
