"""An incremental run never adds to a well measured with other settings (tracker row P12).

Measured before the refusal existed: run one with C01's F002 and F003 failing; run two ``--incremental
--min_nucleus_area_px 120``. The merge keeps an existing row on ``(well, fov, timepoint, nucleus_id)``, so C01's CSV
held F001 as run one measured it and F002 and F003 as run two did, and the well's settings record then named run two's
digest for all of it. ``process_microscopy.main`` now refuses before it writes anything, naming what differs.

The harness is ``tests/test_only_wells_run.py``'s: ``main`` runs for real with the well pool serial and the segmenter
stubbed (the stub's ``area`` is 100, and these tests change it to 200 for the second run).
"""
from __future__ import annotations

import hashlib
import sys
from pathlib import Path

import pytest

import process_microscopy as pm
from pipeline.cli_args import apply_labelfree_preset, build_parser, nanowell_options_from_args
from pipeline.settings_record import (
    MIXED_INCREMENTAL_REFUSAL, SETTINGS_DIRNAME, mixed_incremental_refusal, mixed_incremental_wells,
    record_well_settings)
from pipeline.zstack_volume import resolve_background_radius
from tests.test_only_wells_run import _first_run, _plate, _run_main, stubbed_segmenter  # noqa: F401
from tests.test_reuse_is_keyed_on_the_settings import BASE, OTHER
from util.settings_digest import KEYED_ON, settings_difference, settings_digest

FAILING = ("_C01_F002_", "_C01_F003_")


def _mutated(key):
    """BASE changed in *key* alone, with the mode the key describes switched on (as the digest test does)."""
    base = dict(BASE)
    if key.startswith("nanowell_") and key != "nanowell_format":
        base["nanowell_format"] = "100um"
    if key.startswith("cellpose_"):
        base["segmentation_method"] = "cellpose"
    return base, {**base, key: OTHER[key]}


@pytest.mark.parametrize("key", sorted(KEYED_ON))
def test_settings_difference_names_each_keyed_option_alone(key):
    base, other = _mutated(key)
    assert settings_difference(base, other) == [key]
    assert settings_difference(base, base) == []


def test_a_nanowell_key_outside_nanowell_mode_and_a_cellpose_key_outside_cellpose_name_nothing():
    assert settings_difference(BASE, {**BASE, "nanowell_pitch_um": 90.0, "nanowell_grid": "3x7"}) == []
    assert settings_difference(BASE, {**BASE, "cellpose_diameter": 30.0}) == []


def test_settings_difference_is_empty_exactly_when_the_digest_matches():
    variants = [dict(BASE)]
    for key in sorted(KEYED_ON):
        variants.append(_mutated(key)[1])
    # A key spelled two ways that the digest treats as one (a well, canonically), and an unrelated option.
    variants += [{**BASE, "nanowell_format": "100um", "nanowell_empty_well": "h12"},
                 {**BASE, "nanowell_format": "100um", "nanowell_empty_well": "H12"},
                 {**BASE, "incremental": True}]
    for a in variants:
        for b in variants:
            assert (settings_difference(a, b) == []) == (settings_digest(a) == settings_digest(b)), (a, b)


def _snapshot(root: Path) -> dict[str, str]:
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


def test_an_incremental_run_under_other_settings_is_refused_and_writes_nothing(
        tmp_path, monkeypatch, stubbed_segmenter, capsys):  # noqa: F811
    plate = _plate(tmp_path, wells=("B02", "C01"))
    _first_run(monkeypatch, plate)
    before = _snapshot(plate / "out")
    assert "pipeline_info.json" in before and f"{SETTINGS_DIRNAME}/C01.json" in before
    capsys.readouterr()
    ran: list[str] = []
    with pytest.raises(SystemExit) as exc:
        _run_main(monkeypatch, plate, "--incremental", "--min_nucleus_area_px", "120", ran=ran, check=False)
    assert exc.value.code == 2
    assert _snapshot(plate / "out") == before            # the sidecar included: a refusal after its write fails here
    assert ran == []
    err = " ".join(capsys.readouterr().err.split())
    assert "cannot add to C01, B02" in err or "cannot add to B02, C01" in err
    assert "What differs: --min_nucleus_area_px." in err
    assert "Force these wells (--force_wells)" in err and "Redo it" in err


def test_the_same_settings_fill_in_as_before(tmp_path, monkeypatch, stubbed_segmenter):  # noqa: F811
    plate = _plate(tmp_path)
    _first_run(monkeypatch, plate)
    b02 = (plate / "out" / "measurements_B02.csv.gz").read_bytes()
    info = _run_main(monkeypatch, plate, "--incremental")
    assert info["run_report"]["wells"]["C01"]["groups_covered"] == 3
    assert (plate / "out" / "measurements_B02.csv.gz").read_bytes() == b02


def test_toggling_auto_threshold_alone_is_not_refused(tmp_path, monkeypatch, stubbed_segmenter):  # noqa: F811
    """``--no_auto_threshold`` changes no well's own output (the key carries both spellings): run one has it, run
    two does not. A comparison on the primary digest alone refuses this."""
    plate = _plate(tmp_path)
    _first_run(monkeypatch, plate)
    real_main = pm.main

    def main_without_the_flag():
        sys.argv = [a for a in sys.argv if a != "--no_auto_threshold"]
        return real_main()

    monkeypatch.setattr(pm, "main", main_without_the_flag)
    info = _run_main(monkeypatch, plate, "--incremental")
    assert info["run_report"]["wells"]["C01"]["groups_covered"] == 3


def test_a_forced_well_is_measured_and_the_others_are_refused_only_if_they_differ(
        tmp_path, monkeypatch, stubbed_segmenter, capsys):  # noqa: F811
    plate = _plate(tmp_path)
    _first_run(monkeypatch, plate)
    capsys.readouterr()
    with pytest.raises(SystemExit) as exc:         # C01 alone forced: B02 is still measured the earlier way
        _run_main(monkeypatch, plate, "--incremental", "--min_nucleus_area_px", "120", "--force_wells", "C01",
                  check=False)
    assert exc.value.code == 2
    err = " ".join(capsys.readouterr().err.split())
    assert "cannot add to B02: it was measured" in err
    real_quantify = pm._quantify_image_group          # the stub of the first run: area 100

    def second_run(**kwargs):
        return [{**row, "area": 200.0} for row in real_quantify(**kwargs)]

    monkeypatch.setattr(pm, "_quantify_image_group", second_run)
    _run_main(monkeypatch, plate, "--incremental", "--min_nucleus_area_px", "120", "--force_wells", "C01", "B02")
    import pandas as pd

    for well in ("C01", "B02"):
        areas = pd.read_csv(plate / "out" / f"measurements_{well}.csv.gz")["area"].tolist()
        assert areas == [200.0, 200.0, 200.0]          # three fields, every row measured by this run


def test_a_well_outside_only_wells_is_not_refused(tmp_path, monkeypatch, stubbed_segmenter):  # noqa: F811
    plate = _plate(tmp_path)
    _first_run(monkeypatch, plate)
    b02 = _snapshot(plate / "out")["measurements_B02.csv.gz"]
    _run_main(monkeypatch, plate, "--incremental", "--only_wells", "C01", "--force_wells", "C01",
              "--min_nucleus_area_px", "120")
    assert _snapshot(plate / "out")["measurements_B02.csv.gz"] == b02


def test_a_well_with_no_record_is_grandfathered(tmp_path, monkeypatch, stubbed_segmenter):  # noqa: F811
    plate = _plate(tmp_path)
    _first_run(monkeypatch, plate)
    for well in ("C01", "B02"):
        (plate / "out" / SETTINGS_DIRNAME / f"{well}.json").unlink()
    ran: list[str] = []
    _run_main(monkeypatch, plate, "--incremental", "--min_nucleus_area_px", "120", ran=ran)
    assert sorted(ran) == ["B02", "C01"]


def test_the_well_record_decides_not_the_sidecar(tmp_path, monkeypatch, stubbed_segmenter, capsys):  # noqa: F811
    import json

    plate = _plate(tmp_path)
    _first_run(monkeypatch, plate)
    sidecar = plate / "out" / pm.PIPELINE_INFO_FILENAME
    info = json.loads(sidecar.read_text())
    claim = dict(info["execution_options"], min_nucleus_area_px=120)
    sidecar.write_text(json.dumps({**info, "execution_options": claim}))
    capsys.readouterr()
    with pytest.raises(SystemExit):                  # the records still say run one: refused, and no guess at why
        _run_main(monkeypatch, plate, "--incremental", "--min_nucleus_area_px", "120", check=False)
    err = " ".join(capsys.readouterr().err.split())
    assert "This folder does not record what they were measured with." in err and "What differs" not in err
    # (ii) the records say run two's settings, the sidecar claims others: not refused
    sidecar.write_text(json.dumps({**info, "execution_options": dict(info["execution_options"], segmentation_method="x")}))
    for well in ("C01", "B02"):
        record_well_settings(plate / "out", well, _key_of(monkeypatch, "--min_nucleus_area_px", "120"))
    _run_main(monkeypatch, plate, "--incremental", "--min_nucleus_area_px", "120")


def _argv(plate, *extra):
    return ["process_microscopy.py", "--input_dir", str(plate / "in"), "--output_dir", str(plate / "out"),
            "--nuclear_token", "DAPI", "--fluor_tokens", "GFP", "--filename_schema",
            "experiment:channel:well:fov:timepoint", "--workers", "1", "--background", "none",
            "--flatfield", "none", "--no_auto_threshold", *extra]


def _key_of(monkeypatch, *extra):
    """The settings key ``main`` computes for the harness's argv plus *extra*."""
    from util.settings_digest import settings_key_for

    args = build_parser().parse_args(_argv(Path("/p"), *extra)[1:])
    apply_labelfree_preset(args)
    nanowell_options_from_args(args, lambda m: pytest.fail(m))
    resolve_background_radius(args, "/p")               # blank radii are settled before the key is taken
    return settings_key_for(vars(args))


@pytest.mark.parametrize("extra", [
    [],
    ["--segmentation_method", "cellpose_labelfree", "--phase_token", "BF"],
    ["--nanowell_format", "100um", "--phase_token", "BF", "--segmentation_method", "cellpose_labelfree"],
    ["--nanowell_format", "100um", "--phase_token", "BF", "--nanowell_empty_well", "h12",
     "--segmentation_method", "cellpose_labelfree"],
], ids=["default", "labelfree", "nanowell", "empty-well"])
def test_the_refusal_key_is_the_run_key(tmp_path, monkeypatch, stubbed_segmenter, extra):  # noqa: F811
    """What ``refuse_mixed_incremental`` compares with is the ``settings_key`` ``main`` hands the wells."""
    plate = _plate(tmp_path)
    seen: dict = {}
    from pipeline.settings_record import refuse_mixed_incremental as real_refuse

    def spy(args, input_dir, output_dir, error):
        from util.settings_digest import settings_key_for

        seen["refusal"] = settings_key_for(vars(args))
        return real_refuse(args, input_dir, output_dir, error)

    def stop(**kwargs):
        seen["wells"] = kwargs["settings_key"]
        return []

    monkeypatch.setattr(pm, "refuse_mixed_incremental", spy)
    monkeypatch.setattr(pm, "process_well_zips", stop)
    monkeypatch.setattr(sys, "argv", _argv(plate, "--incremental", *extra))
    try:
        pm.main()
    except SystemExit:
        pass
    assert seen.get("refusal") and seen["refusal"] == seen.get("wells")


def test_the_tooltip_says_a_well_under_other_settings_is_refused():
    from analyze.advanced_controls import EXISTING_OUTPUT_TIP

    assert ("A well measured with other settings is refused; name it under Force these wells to measure it again."
            in EXISTING_OUTPUT_TIP)


def test_a_nanowell_incremental_run_through_main_is_refused_and_writes_nothing(
        tmp_path, monkeypatch, stubbed_segmenter, capsys):  # noqa: F811
    """Q68 through the real entry point: ``main`` in nanowell mode, prior output and a record that does not match."""
    plate = _plate(tmp_path, wells=("B02",))
    out = plate / "out"
    out.mkdir()
    (out / "measurements_B02.csv").write_text("well,fov,timepoint,nucleus_id\nB02,F001,0h,1\n")
    record_well_settings(out, "B02", "0123456789abcdef")
    before = _snapshot(out)
    ran: list[str] = []
    with pytest.raises(SystemExit) as exc:
        _run_main(monkeypatch, plate, "--incremental", "--nanowell_format", "100um", "--phase_token", "BF",
                  "--segmentation_method", "cellpose_labelfree", ran=ran, check=False)
    assert exc.value.code == 2
    assert _snapshot(out) == before and ran == []
    assert "Fill in what's missing cannot add to B02" in " ".join(capsys.readouterr().err.split())


def test_a_nanowell_incremental_run_under_other_settings_is_refused_too(tmp_path):
    """Nanowell mode is not exempt (decision: refused as every other run), whatever its path would have kept."""
    out = tmp_path / "out"
    out.mkdir()
    (out / "measurements_A01.csv").write_text("well\nA01\n")
    args = build_parser().parse_args(["--input_dir", str(tmp_path), "--output_dir", str(out), "--incremental",
                                      "--nanowell_format", "100um", "--phase_token", "BF",
                                      "--segmentation_method", "cellpose_labelfree"])
    apply_labelfree_preset(args)
    nanowell_options_from_args(args, lambda m: pytest.fail(m))
    record_well_settings(out, "A01", "0123456789abcdef")
    from util.settings_digest import settings_key_for

    assert mixed_incremental_wells(out, out, ["A01"], settings_key_for(vars(args)), csv_prefix="measurements") == ["A01"]


def test_the_sentence_lists_twelve_wells_and_counts_the_rest():
    wells = [f"A{n:02d}" for n in range(1, 15)]
    text = mixed_incremental_refusal(wells, prior_opts=None, current_opts={}, recorded=set())
    assert "A12 and 2 more" in text and "A13" not in text
    assert text.startswith(MIXED_INCREMENTAL_REFUSAL.split("{")[0])


def test_the_recovered_sentence_says_the_run_is_finishing_one_that_stopped():
    text = mixed_incremental_refusal(["A01", "B02"], prior_opts=None, current_opts={}, recorded=set(),
                                     recovered=True)
    assert text.startswith("This run is finishing one that stopped, and adds to the plate rather than replacing it; "
                           "A01, B02 here were measured with other settings")
    assert "Fill in what's missing cannot add" not in text


def test_an_incremental_run_over_rolling_disk_output_is_refused_under_the_robust_mesh_default(
        tmp_path, monkeypatch, stubbed_segmenter, capsys):  # noqa: F811
    """A plate run before the default moved to ``robust_mesh`` was measured with ``sliding_disk`` (the run's own record names
    the method that ran, so ``--background sliding_disk`` here is exactly that run). Filling in what it missed with no flag
    would put rows measured with the new default beside it: refused, naming ``--background``, and nothing written."""
    plate = _plate(tmp_path, wells=("B02", "C01"))
    _run_main(monkeypatch, plate, "--background", "sliding_disk", failing=FAILING)
    before = _snapshot(plate / "out")
    capsys.readouterr()
    ran: list[str] = []
    with pytest.raises(SystemExit) as exc:
        _run_main(monkeypatch, plate, "--incremental", ran=ran, check=False)
    assert exc.value.code == 2
    assert _snapshot(plate / "out") == before
    assert ran == []
    err = " ".join(capsys.readouterr().err.split())
    assert "What differs: --background." in err
