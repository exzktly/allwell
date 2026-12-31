"""A remote run carries the Z options and the larger members.

The argv digest, the batch argv and the upload estimate need no Z rule of their own; tests 1, 3 and 4 pin that.
The post-batch auto-threshold pass reads the run's own options from that argv, and the remote client's incremental refusal
accepts the page-0 key exactly where the local one does (``pipeline.settings_record``).
"""
from __future__ import annotations

import csv
import json
import logging
import sys
import zipfile
from pathlib import Path

import numpy as np
import pytest
from tifffile import imwrite

from tests._remote_run_fixtures import host  # noqa: F401
from tests.test_a_remote_rerun_skips_finished_wells import SCHEMA

Z_FLAGS = ["--z_handling", "plane", "--z_plane_index", "4", "--z_range_index", "1:9", "--z_step_every", "2"]
BASE = ["python", "process_microscopy.py", "--input_dir", "/in", "--output_dir", "/out",
        "--nuclear_token", "DAPI", "--fluor_tokens", "GFP"]

# ``pipeline_argv_digest(BASE)`` computed at HEAD 3ea9067, before the Z flags existed: an argv with none keeps the
# address an earlier build gave it, so a run in flight across an upgrade re-attaches.
DIGEST_AT_3EA9067 = "5d94cac89ed77df1"


def test_the_argv_digest_moves_with_each_z_flag():
    from services.remote_run_id import pipeline_argv_digest

    assert pipeline_argv_digest(BASE) == DIGEST_AT_3EA9067
    seen = {pipeline_argv_digest(BASE)}
    for flag, value in (("--z_handling", "max"), ("--z_plane_index", "4"), ("--z_range_index", "1:9"),
                        ("--z_step_every", "2")):
        digest = pipeline_argv_digest([*BASE, flag, value])
        assert digest not in seen, f"{flag} left the digest where another argv had it"
        seen.add(digest)
    assert pipeline_argv_digest([*BASE, "--z_handling", "max"]) != pipeline_argv_digest([*BASE, "--z_handling", "mean"])


def test_the_post_batch_threshold_args_carry_the_z_options():
    from services.remote_process import _auto_threshold_args_from_argv

    ns = _auto_threshold_args_from_argv([*BASE, *Z_FLAGS])
    assert (ns.z_handling, ns.z_plane_index, ns.z_range_index, ns.z_step_every) == ("plane", 4, "1:9", 2)
    none = _auto_threshold_args_from_argv(BASE)
    assert (none.z_handling, none.z_plane_index, none.z_range_index, none.z_step_every) == (None, None, None, None)


def test_a_batched_argv_keeps_the_z_flags():
    from services.remote_commands import batch_pipeline_argv

    argv = batch_pipeline_argv([*BASE, *Z_FLAGS])
    assert argv[:len(BASE) + len(Z_FLAGS)] == [*BASE, *Z_FLAGS]
    assert argv.count("--z_handling") == 1 and "--no_auto_threshold" in argv


def test_the_estimate_counts_every_plane(tmp_path, host):
    from services.acquisition_transport import ZippedInput
    from services.remote_run_state import LocalInputMode
    from services.remote_runner import RemoteRunner

    rng = np.random.default_rng(0)
    sizes = {}
    for well, planes in (("A01", 3), ("B01", 1)):
        path = tmp_path / f"{well}.zip"
        tif = tmp_path / "m.tif"
        pages = rng.integers(0, 65535, (planes, 64, 64), dtype=np.uint16)
        imwrite(str(tif), pages if planes > 1 else pages[0], photometric="minisblack")
        with zipfile.ZipFile(path, "w", zipfile.ZIP_STORED) as zf:
            zf.write(tif, f"e_DAPI_{well}_1_T01.tif")
        zipped = ZippedInput(zip_dir=tmp_path, mode=LocalInputMode.ZIP, well_zips=(path,))
        runner = RemoteRunner(host)
        sizes[well] = runner.estimate(zipped).bytes_to_transfer
    extra = 2 * 64 * 64 * 2                                     # two more pages of uncompressed uint16
    assert sizes["A01"] - sizes["B01"] >= extra


# ── the incremental refusal and the page-0 key ──────────────────────────────

def _plate(tmp_path: Path, *, stacks: bool) -> tuple[Path, Path]:
    inp, out = tmp_path / "in", tmp_path / "out"
    inp.mkdir()
    out.mkdir()
    tif = tmp_path / "m.tif"
    for well in ("A01", "B02"):
        with zipfile.ZipFile(inp / f"{well}.zip", "w") as zf:
            for ch in ("DAPI", "GFP"):
                frames = np.zeros((3, 16, 16) if stacks else (16, 16), np.uint16)
                imwrite(str(tif), frames, photometric="minisblack")
                zf.write(tif, f"e_{ch}_{well}_1_T01.tif")
        with open(out / f"measurements_{well}.csv", "w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=["well", "fov", "timepoint"])
            w.writeheader()
            w.writerow({"well": well, "fov": "1", "timepoint": "T01"})
    return inp, out


def _argv(inp: Path, out: Path, *extra: str) -> list[str]:
    return ["python", "process_microscopy.py", "--input_dir", str(inp), "--output_dir", str(out),
            "--filename_schema", SCHEMA, "--filename_sep", "_", "--fluor_tokens", "GFP", "--nuclear_token", "DAPI",
            "--csv_prefix", "measurements", *extra]


def _record_as(out: Path, argv: list[str]) -> None:
    from pipeline.cli_args import settings_key_from_argv
    from pipeline.settings_record import record_well_settings

    for well in ("A01", "B02"):
        record_well_settings(out, well, settings_key_from_argv(argv[2:]))


def _refused_locally(argv: list[str], inp: Path, out: Path) -> bool:
    from pipeline.cli_args import apply_labelfree_preset, build_parser
    from pipeline.settings_record import refuse_mixed_incremental
    from pipeline.zstack_volume import resolve_background_radius

    args = build_parser().parse_args(argv[2:])
    apply_labelfree_preset(args)
    resolve_background_radius(args, inp)                # the radii a run settles before its key is taken

    def error(message: str) -> None:
        raise ValueError(message)

    try:
        refuse_mixed_incremental(args, inp, out, error)
    except ValueError as exc:
        assert "cannot add to A01, B02" in str(exc)
        return True
    return False


def _refused_remotely(argv: list[str], inp: Path, out: Path) -> bool:
    from services.remote_run_state import refuse_remote_mixed_incremental

    try:
        refuse_remote_mixed_incremental(argv, inp, out)
    except ValueError as exc:
        assert "cannot add to A01, B02" in str(exc)
        return True
    return False


@pytest.mark.parametrize("stacks, expected", [(False, False), (True, True)])
def test_a_remote_incremental_run_from_page0_is_refused_exactly_where_a_local_one_is(tmp_path, stacks, expected):
    """Wells measured before Z handling existed (the page-0 key), then an incremental run with a handling set: on
    single-page input every handling reads the same pixels and it proceeds; on stacks it would add projections
    beside plane-0 rows and is refused. The remote client must answer as the local run does."""
    inp, out = _plate(tmp_path, stacks=stacks)
    _record_as(out, _argv(inp, out))
    argv = _argv(inp, out, "--incremental", "--z_handling", "max")
    assert _refused_locally(argv, inp, out) is expected
    assert _refused_remotely(argv, inp, out) is expected


def test_both_refuse_a_changed_handling_and_neither_a_same_one(tmp_path):
    inp, out = _plate(tmp_path, stacks=False)
    _record_as(out, _argv(inp, out, "--z_handling", "max"))
    other = _argv(inp, out, "--incremental", "--z_handling", "mean")
    same = _argv(inp, out, "--incremental", "--z_handling", "max")
    assert _refused_locally(other, inp, out) is True and _refused_remotely(other, inp, out) is True
    assert _refused_locally(same, inp, out) is False and _refused_remotely(same, inp, out) is False


def test_the_page0_key_is_not_offered_without_a_handling(tmp_path):
    """A run with no Z handling and wells recorded under another setting is refused as before on both sides."""
    inp, out = _plate(tmp_path, stacks=False)
    _record_as(out, _argv(inp, out, "--min_nucleus_area_px", "120"))
    argv = _argv(inp, out, "--incremental")
    assert _refused_locally(argv, inp, out) is True and _refused_remotely(argv, inp, out) is True


def test_the_page0_key_carries_the_host_s_extra_flags(tmp_path):
    """Wells measured before Z handling on a host whose override (``extras``) was part of their key: an incremental
    run that adds a handling on single-page input must still match them, so the page-0 key has to carry the same
    extras. A page-0 key built from the argv alone would differ from every recorded well and refuse the run."""
    from services.remote_run_state import refuse_remote_mixed_incremental

    inp, out = _plate(tmp_path, stacks=False)
    extras = ["--min_nucleus_area_px", "77"]
    _record_as(out, _argv(inp, out, *extras))
    argv = _argv(inp, out, "--incremental", "--z_handling", "max")
    refuse_remote_mixed_incremental(argv, inp, out, extras=extras)


# ── the threshold pass after the last batch: the same answer as a single-shot run ────────────────

def _local_pass(out, argv):
    """``run_local_auto_threshold`` over *out*: ``(thresholds written, the pass's own lines, the whole log)``."""
    from services.remote_process import run_local_auto_threshold

    said = []
    run_local_auto_threshold(out, argv, said.append)
    info = json.loads((out / "pipeline_info.json").read_text())
    written = info.get("cell_gating", {}).get("thresh_frac_on")
    return written, [line.rstrip("\n") for line in said if line.startswith("Auto-threshold")], "".join(said)


@pytest.mark.parametrize("nuclear", ["DAPI", "GFP"])
def test_a_batched_nanowell_run_estimates_what_a_single_shot_run_does(tmp_path, nuclear):
    """The pass after the last batch once ran without ``--nanowell_format``: it warned that no archive gave a
    threshold and wrote 0 for the form's nuclear channel, which for a GFP that is read for fluorescence too makes
    Review count every cell above zero as ON."""
    from services.pipeline_service import build_pipeline_args
    from services.remote_commands import batch_pipeline_argv

    argv = build_pipeline_args(Path("process_microscopy.py"), tmp_path / "in", tmp_path / "out", {
        "nuclear_token": nuclear, "phase_token": "PHASE", "fluor_tokens": ["PHASE", "GFP"], "csv_prefix": "m",
        "filename_schema": "experiment:channel:well:fov:timepoint", "filename_sep": "_",
        "segmentation_method": "cellpose_labelfree", "nanowell_format": "100um", "nanowell_cell_diameter_um": 19.5})
    out = tmp_path / "out"
    out.mkdir()
    (out / "pipeline_info.json").write_text("{}")
    with zipfile.ZipFile(out / "A01_out.zip", "w") as zf:
        zf.writestr("exp_GFP_A01_F0_0h_tophat.tif", b"")          # a nanowell run keeps no _labels member
    written, lines, log = _local_pass(out, batch_pipeline_argv(argv))
    assert written == {"phase": 0.0}
    assert lines == [
        "Auto-threshold: no cutoff is estimated for GFP, because a nanowell run keeps no segmentation image of each "
        "cell to estimate it from. The nanowells' own measurements do not use one.",
        "Auto-threshold defaults written for 1 channel(s): PHASE=0"], log


def test_a_batched_well_plate_run_estimates_what_a_single_shot_run_does(tmp_path, monkeypatch, caplog):
    import pipeline.suspend as suspend
    import process_microscopy as pm
    from services.pipeline_service import build_pipeline_args
    from services.remote_commands import batch_pipeline_argv

    labels = np.zeros((96, 96), np.int32)
    for i in range(16):
        y, x = 4 + 23 * (i // 4), 4 + 23 * (i % 4)
        labels[y:y + 12, x:x + 12] = i + 1
    rng = np.random.default_rng(1)
    plate = tmp_path / "plate"
    (plate / "in").mkdir(parents=True)
    with zipfile.ZipFile(plate / "in" / "B02.zip", "w") as zf:
        for channel in ("DAPI", "GFP"):
            image = rng.normal(100, 5, labels.shape)
            for i in range(16):
                image[labels == i + 1] += 4000 if channel == "DAPI" or i % 2 else 200
            imwrite(str(tmp_path / "f.tif"), image.astype(np.uint16))
            zf.write(tmp_path / "f.tif", f"exp_{channel}_B02_F001_0h.tif")

    def _serial(*, well_zips, output_dir, shared_kwargs_template, nuclear_token, fluor_tokens, csv_prefix, schema, sep,
                incremental, incremental_prior_dir, settings_key, force, **_ignored):
        for label, zip_path in well_zips:
            pm.process_well_zip_task(label, zip_path, output_dir, shared_kwargs_template, nuclear_token, fluor_tokens,
                                     csv_prefix, schema, sep, incremental, incremental_prior_dir, settings_key, force)
        return []

    monkeypatch.setattr(pm, "process_well_zips", _serial)
    monkeypatch.setattr(pm, "_segment_image_group", lambda **k: (labels, None, None, None, None))
    monkeypatch.setattr(suspend, "install_handlers", lambda **k: None)
    monkeypatch.setattr(suspend, "watch_parent", lambda *a, **k: None)
    argv = build_pipeline_args(Path("process_microscopy.py"), plate / "in", plate / "out", {
        "nuclear_token": "DAPI", "fluor_tokens": ["GFP", "DAPI"], "csv_prefix": "m",
        "filename_schema": "experiment:channel:well:fov:timepoint", "filename_sep": "_"})
    monkeypatch.setattr(sys, "argv", [*argv[1:], "--workers", "1"])
    caplog.set_level(logging.INFO, logger=pm.log.name)
    pm.main()

    out = plate / "out"
    info = json.loads((out / "pipeline_info.json").read_text())
    single = info.pop("cell_gating")["thresh_frac_on"]
    single_lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith("Auto-threshold")]
    assert single["gfp"] > 0 and single_lines, "the single-shot run estimated nothing to compare with"
    (out / "pipeline_info.json").write_text(json.dumps(info))
    written, lines, log = _local_pass(out, batch_pipeline_argv(argv))
    assert written == single
    assert lines == single_lines, log


@pytest.mark.parametrize("method", ["stardist_nuclei", "classical_threshold"])
def test_the_pass_does_not_need_the_input_folder(tmp_path, method):
    """A whole-volume run derives its scale from its images, which the pass does not use: with the input drive gone by
    the end of the run, refusing the options for it left the dataset without cutoffs."""
    from pipeline.cli_args import run_options_from_argv
    from services.remote_process import _auto_threshold_args_from_argv

    argv = ["python", "process_microscopy.py", "--input_dir", str(tmp_path / "gone"), *BASE[4:],
            "--segmentation_method", method, "--z_handling", "volume", "--z_volume_method", "linked"]
    assert run_options_from_argv(argv) is None, "the settings key does need the folder"
    args = _auto_threshold_args_from_argv(argv)
    assert (args.z_handling, args.segmentation_method, args.no_auto_threshold) == ("volume", method, False)


def test_settings_that_cannot_be_read_are_said_and_nothing_is_written(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    (out / "pipeline_info.json").write_text("{}")
    written, _lines, log = _local_pass(out, [*BASE, "--z_handling", "plane"])          # refused: no plane is named
    assert written is None
    assert log.splitlines()[1:] == [
        "[remote] warn: local auto-threshold pass failed: this run's settings could not be read from its arguments"]
