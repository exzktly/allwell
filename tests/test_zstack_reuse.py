"""A well measured before Z handling existed is kept, and an incremental run never mixes handlings (tracker row P1).

``main`` runs for real over a small plate (the harness of ``tests/_pipeline_plate``: the well pool replaced by a serial
loop, the segmenter stubbed). The plate has a well whose DAPI images are all three-page stacks (``C01``) and a well of
single-page images (``C02``): on a single-page input the page-0 rule and a wrong "always reuse" rule agree, so the
stack well is what tells them apart.

A run whose wells are all skipped, or are about to be, goes through ``_skipping_pool``: a stand-in for the real worker
pool that applies the pool's own skip loop (the real ``output_exists`` predicate ``process_well_zips`` builds, so the
real ``finished_output`` and the real page-0 key) and records which wells it would have submitted, without starting a
process that would not carry this file's stubs.
"""
from __future__ import annotations

import json
import zipfile
from pathlib import Path

import numpy as np
import pytest
from tifffile import imwrite

import process_microscopy as pm
from pipeline.well_skip import _canonical_force_wells, finished_output
from pipeline.zstack_record import Page0Reuse, merge_z_block, page0_settings_key
from services.remote_finished_wells import finished_here
from tests._pipeline_plate import SCHEMA, run_main, stubbed_segmenter  # noqa: F401 (fixture)
from util.settings_digest import settings_key_for

pytest.importorskip("PySide6")


def _frame(seed: int) -> np.ndarray:
    return np.clip(np.random.default_rng(seed).normal(400, 30, (48, 48)), 0, 65535).astype(np.uint16)


def _plate(tmp_path, *, stack_wells=("C01",), wells=("C01", "C02")):
    """Every well holds three fields; a well in *stack_wells* has a three-page DAPI image in each."""
    plate = tmp_path / "plate"
    (plate / "in").mkdir(parents=True)
    tif = tmp_path / "frame.tif"
    for well in wells:
        with zipfile.ZipFile(plate / "in" / f"{well}.zip", "w") as zf:
            for fov in ("F001", "F002", "F003"):
                for i, channel in enumerate(("DAPI", "GFP")):
                    if channel == "DAPI" and well in stack_wells:
                        imwrite(str(tif), np.stack([_frame(10 + k) for k in range(3)]), photometric="minisblack")
                    else:
                        imwrite(str(tif), _frame(i))
                    zf.write(tif, f"exp_{channel}_{well}_{fov}_0h.tif")
    return plate


@pytest.fixture
def _skipping_pool(monkeypatch):
    """Replace the worker pool by its own skip loop; the list it returns is the wells it would have submitted."""
    submitted: list[str] = []

    def _pool(*, items, output_dir, force, incremental, force_wells=None, output_exists, **_ignored):
        forced = _canonical_force_wells(force_wells)
        for label, _path in items:
            if force or incremental or label in forced or not output_exists(label):
                submitted.append(label)
        return []

    monkeypatch.setattr(pm, "_run_well_worker_pool", _pool)
    return submitted


def _info(plate) -> dict:
    return json.loads((plate / "out" / "pipeline_info.json").read_text())


def _csvs(plate) -> dict[str, tuple[bytes, int]]:
    return {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in sorted((plate / "out").glob("measurements_*"))}


def _digest(plate, well) -> str:
    return json.loads((plate / "out" / ".aw_settings" / f"{well}.json").read_text())["digest"]


def _first_run(monkeypatch, plate, *extra):
    assert run_main(monkeypatch, plate, extra=extra) == 0
    assert len(_csvs(plate)) == 2


# ── the page-0 key ──────────────────────────────────────────────────────────

def test_the_page0_key_ignores_the_z_keys_and_nothing_else():
    opts = {"nuclear_token": "DAPI", "min_nucleus_area_px": 50}
    z = {"z_handling": "plane", "z_plane_index": 2, "z_range_index": "1:5", "z_step_every": 2}
    assert page0_settings_key({**opts, **z}) == settings_key_for(opts)
    assert page0_settings_key({**opts, **z}) != settings_key_for({**opts, "min_nucleus_area_px": 51})
    assert settings_key_for({**opts, **z}) != settings_key_for(opts)


# ── the whole-well skip ─────────────────────────────────────────────────────

def test_a_page0_well_is_kept_and_listed(tmp_path, monkeypatch, stubbed_segmenter, _skipping_pool):
    plate = _plate(tmp_path)
    _first_run(monkeypatch, plate)
    before, digest = _csvs(plate), {w: _digest(plate, w) for w in ("C01", "C02")}
    groups: list[str] = []
    assert run_main(monkeypatch, plate, extra=("--z_handling", "max"), serial_pool=False, groups_run=groups) == 0
    assert _skipping_pool == [], (
        f"wells {_skipping_pool} were sent to be measured again; a well measured before Z handling existed "
        f"(C01 holds three-page stacks read at page 0) is kept until Redo it")
    assert groups == [] and _csvs(plate) == before
    assert {w: _digest(plate, w) for w in ("C01", "C02")} == digest        # still recorded as it was measured
    z = _info(plate)["z"]
    assert z["page0_wells"] == ["C01"]            # not C02, whose single-page images lost nothing
    assert (z["handling"], z["plane_index"], z["range_index"], z["step_every"]) == ("max", None, None, 1)


def test_a_single_page_well_is_kept_and_not_listed(tmp_path, monkeypatch, stubbed_segmenter, _skipping_pool):
    plate = _plate(tmp_path, stack_wells=())
    _first_run(monkeypatch, plate)
    assert run_main(monkeypatch, plate, extra=("--z_handling", "max", "--z_range_index", "0:2", "--z_step_every", "2"),
                    serial_pool=False) == 0
    assert _skipping_pool == []
    z = _info(plate)["z"]
    assert z["page0_wells"] == []
    assert (z["handling"], z["range_index"], z["step_every"]) == ("max", [0, 2], 2)


def test_redo_it_measures_the_kept_well(tmp_path, monkeypatch, stubbed_segmenter):
    plate = _plate(tmp_path)
    _first_run(monkeypatch, plate)
    old = _digest(plate, "C01")
    groups: list[str] = []
    assert run_main(monkeypatch, plate, extra=("--z_handling", "max", "--force"), groups_run=groups) == 0
    assert sorted(groups) == sorted(f"exp_DAPI_{w}_{f}_0h.tif" for w in ("C01", "C02") for f in ("F001", "F002", "F003"))
    assert _digest(plate, "C01") != old                  # recorded under the run's own key now, not the page-0 one
    # Still listed: this run's loader reads page 0 of C01's stacks even under a handling. It becomes [] once P2 makes
    # the loader read a reduced plane (then C01's own record no longer says it read page 0).
    assert _info(plate)["z"]["page0_wells"] == ["C01"]
    assert _info(plate)["z"]["handling"] == "max"


def test_changing_the_handling_between_two_set_handlings_recomputes(
        tmp_path, monkeypatch, stubbed_segmenter, _skipping_pool):
    plate = _plate(tmp_path)
    _first_run(monkeypatch, plate)
    assert run_main(monkeypatch, plate, extra=("--z_handling", "max", "--force")) == 0
    # The same handling again: reused, and not a page-0 keep (it was measured as max).
    assert run_main(monkeypatch, plate, extra=("--z_handling", "max"), serial_pool=False) == 0
    assert _skipping_pool == []
    # Another handling: not the recorded one, and not the page-0 key either.
    assert run_main(monkeypatch, plate, extra=("--z_handling", "mean"), serial_pool=False) == 0
    assert sorted(_skipping_pool) == ["C01", "C02"]


def test_finished_output_keeps_a_page0_well_only_for_the_page0_key(tmp_path, monkeypatch, stubbed_segmenter):
    plate = _plate(tmp_path)
    _first_run(monkeypatch, plate)
    out = plate / "out"
    opts = {"nuclear_token": "DAPI"}
    now = {**opts, "z_handling": "max"}
    recorded = _digest(plate, "C01")
    # Fabricate the situation the digest alone cannot: this well's record is the page-0 key of `now`.
    (out / ".aw_settings" / "C01.json").write_text(json.dumps({"well": "C01", "digest": page0_settings_key(now)}))
    key = settings_key_for(now)
    assert not finished_output(out, "C01", "measurements", key)
    kept = Page0Reuse.for_run(now)
    assert finished_output(out, "C01", "measurements", key, page0=kept)
    assert kept.kept == {"C01"}
    # A well recorded under another option's value is not page 0 of this run.
    (out / ".aw_settings" / "C01.json").write_text(json.dumps({"well": "C01", "digest": recorded}))
    other = Page0Reuse.for_run({**now, "min_nucleus_area_px": 99})
    assert not finished_output(out, "C01", "measurements", settings_key_for({**now, "min_nucleus_area_px": 99}),
                               page0=other)
    assert other.kept == set()
    # A run with no handling offers no page-0 key.
    assert Page0Reuse.for_run(opts).key == ""


# ── an incremental run ──────────────────────────────────────────────────────

def _snapshot(plate) -> dict[str, bytes]:
    return {str(p.relative_to(plate / "out")): p.read_bytes() for p in sorted((plate / "out").rglob("*"))
            if p.is_file()}


def test_an_incremental_run_with_another_handling_refuses(tmp_path, monkeypatch, stubbed_segmenter, capsys):
    plate = _plate(tmp_path)
    assert run_main(monkeypatch, plate, extra=("--z_handling", "max")) == 0
    before = _snapshot(plate)
    capsys.readouterr()
    assert run_main(monkeypatch, plate, extra=("--incremental", "--z_handling", "mean")) == 2
    err = capsys.readouterr().err
    assert "What differs: --z_handling." in err
    assert _snapshot(plate) == before


def test_an_incremental_run_from_page0_on_a_stack_refuses(tmp_path, monkeypatch, stubbed_segmenter, capsys):
    plate = _plate(tmp_path)
    _first_run(monkeypatch, plate)
    before = _snapshot(plate)
    capsys.readouterr()
    assert run_main(monkeypatch, plate, extra=("--incremental", "--z_handling", "max")) == 2
    assert "Fill in what's missing cannot add to C01" in capsys.readouterr().err
    assert _snapshot(plate) == before


def test_an_incremental_run_from_page0_on_single_pages_runs(tmp_path, monkeypatch, stubbed_segmenter, capsys):
    plate = _plate(tmp_path, stack_wells=())
    _first_run(monkeypatch, plate)
    capsys.readouterr()
    assert run_main(monkeypatch, plate, extra=("--incremental", "--z_handling", "max")) == 0
    assert "cannot add to" not in capsys.readouterr().err
    assert _info(plate)["z"]["handling"] == "max"


def test_a_plain_rerun_that_skips_every_well_keeps_the_page0_list(
        tmp_path, monkeypatch, stubbed_segmenter, _skipping_pool):
    plate = _plate(tmp_path)
    _first_run(monkeypatch, plate)
    assert _info(plate)["z"]["page0_wells"] == ["C01"]
    assert run_main(monkeypatch, plate, serial_pool=False) == 0     # no handling: every well stands as it is
    assert _skipping_pool == []
    info = _info(plate)
    assert "z" in info and info["z"].get("page0_wells") == ["C01"], (
        "C01's output is still page-0 data; a skip does not measure it", info.get("z"))


def test_only_wells_keeps_the_other_wells_page0_entry(tmp_path, monkeypatch, stubbed_segmenter, _skipping_pool):
    plate = _plate(tmp_path, stack_wells=("C01", "D01"), wells=("C01", "D01"))
    _first_run(monkeypatch, plate)
    assert _info(plate)["z"]["page0_wells"] == ["C01", "D01"]
    # Drop the run report, so the only record of C01 left is the z list itself and the carry is what is under test.
    info = _info(plate)
    del info["run_report"]
    (plate / "out" / "pipeline_info.json").write_text(json.dumps(info))
    assert run_main(monkeypatch, plate, extra=("--only_wells", "D01", "--z_handling", "max"), serial_pool=False) == 0
    assert _skipping_pool == []
    assert _info(plate)["z"]["page0_wells"] == ["C01", "D01"]        # C01 was outside the run, D01 kept as page 0


# ── the sidecar block ───────────────────────────────────────────────────────

def _sidecar(tmp_path, block) -> Path:
    path = tmp_path / "pipeline_info.json"
    path.write_text(json.dumps({"input_dir": "x", **({"z": block} if block is not None else {})}))
    return path


def test_page0_wells_outside_the_run_are_carried_and_measured_ones_are_not(tmp_path):
    path = _sidecar(tmp_path, None)
    merge_z_block(path, {"z_handling": "max"}, prior_page0=["A01", "B02", "C03"], measured=["B02", "D04"])
    z = json.loads(path.read_text())["z"]
    assert z["page0_wells"] == ["A01", "C03"]           # B02 was measured by the run and not kept
    assert z["handling"] == "max"


def test_only_a_kept_well_that_holds_a_stack_is_listed(tmp_path):
    plate = _plate(tmp_path)
    path = _sidecar(tmp_path, None)
    merge_z_block(path, {"z_handling": "max"}, kept={"C01": plate / "in" / "C01.zip", "C02": plate / "in" / "C02.zip"})
    assert json.loads(path.read_text())["z"]["page0_wells"] == ["C01"]


def test_a_run_with_no_handling_and_nothing_to_carry_leaves_the_sidecar_alone(tmp_path):
    path = _sidecar(tmp_path, None)
    before = path.read_bytes()
    merge_z_block(path, {"z_handling": None}, prior_page0=[], measured=["A01"])
    assert path.read_bytes() == before


def test_the_cli_and_pipeline_zstack_parse_a_range_the_same_way():
    from pipeline.cli_args import build_parser, z_options_from_args
    from pipeline.zstack import _parse_range
    from pipeline.zstack_record import parse_range

    for text in ("2:8", " 2 : 8", "0:0", "8:2", "-1:3", "a:b", "2", "1:2:3", ""):
        try:
            want = parse_range(text)
        except ValueError as exc:
            want = str(exc)
        try:
            got = _parse_range(text)
        except ValueError as exc:
            got = str(exc)
        assert got == want, text
    assert parse_range(" 2 : 8") == (2, 8)
    args = build_parser().parse_args(["--input_dir", "a", "--output_dir", "b", "--z_handling", "max",
                                      "--z_range_index", " 2 : 8"])
    z_options_from_args(args, _fail)
    assert args.z_range_index == "2:8"


def test_validating_a_range_imports_no_imaging_stack():
    import subprocess
    import sys
    code = ("import sys; from pipeline.cli_args import build_parser, z_options_from_args\n"
            "a = build_parser().parse_args(['--input_dir','a','--output_dir','b','--z_handling','max',"
            "'--z_range_index','2:8']); z_options_from_args(a, print)\n"
            "assert a.z_range_index == '2:8'; assert 'pipeline.zstack' not in sys.modules and 'tifffile' not in sys.modules")
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                          cwd=Path(__file__).resolve().parent.parent)
    assert done.returncode == 0, done.stderr


def _fail(message):
    raise AssertionError(message)


# ── the remote client ───────────────────────────────────────────────────────

def test_the_remote_client_does_not_send_a_page0_well(tmp_path, monkeypatch, stubbed_segmenter):
    plate = _plate(tmp_path)
    _first_run(monkeypatch, plate)
    flags = ["--input_dir", str(plate / "in"), "--output_dir", str(plate / "out"), "--nuclear_token", "DAPI",
             "--fluor_tokens", "GFP", "--filename_schema", ":".join(SCHEMA), "--workers", "1", "--background", "none",
             "--flatfield", "none", "--no_auto_threshold", "--no_run_check"]
    wells = ["C01", "C02"]
    assert finished_here(plate / "out", flags, wells) == wells                       # the earlier run, as it ran
    assert finished_here(plate / "out", [*flags, "--z_handling", "max"], wells) == wells
    assert finished_here(plate / "out", [*flags, "--z_handling", "max", "--force"], wells) == []
    # Once the wells were measured under max, another handling is not their key and not page 0.
    assert run_main(monkeypatch, plate, extra=("--z_handling", "max", "--force")) == 0
    assert finished_here(plate / "out", [*flags, "--z_handling", "max"], wells) == wells
    assert finished_here(plate / "out", [*flags, "--z_handling", "mean"], wells) == []
