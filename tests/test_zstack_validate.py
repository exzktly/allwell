"""Validate measures Z depth on disk: short stacks, the record against the archives, a bounded probe, no Z repair.

Every dataset is a real folder: ``in/<well>.zip`` members written with ``zstack.write_stack`` (stored, as every
converter writes them), a sidecar and CSVs from ``build_dataset``, and the acquisition record written beside them.
The record says 11 planes were kept for GFP and one for BF, so a check that compared every member with the one
dataset depth would call every brightfield image short.
"""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

import numpy as np
import pytest
import tifffile

from datasets.validate import apply as vapply
from datasets.validate import validate_compute as vc
from pipeline import zstack
from pipeline.converter_record import TileSource, build_record
from tests.fixtures.dataset_builder import build_dataset
from util.acquisition_record import write_record

NOT_REPAIRED = "Re-convert or re-zip the source; Validate does not invent planes."
FOVS = ("F001", "F002")
TPS = ("0h", "4h")


def _stack(depth: int) -> bytes:
    out = io.BytesIO()
    zstack.write_stack(out, np.stack([np.full((6, 5), 10 + k, np.uint16) for k in range(depth)]), z_step_um=0.5)
    return out.getvalue()


def _plane() -> bytes:
    out = io.BytesIO()
    tifffile.imwrite(out, np.full((6, 5), 7, np.uint16))
    return out.getvalue()


def _members(well: str, *, short: dict | None = None, depth: int = 11):
    """``{member name: bytes}`` for one well: GFP stacks of *depth* planes (``short`` overrides by name), BF 2-D."""
    short = short or {}
    out = {}
    for fov in FOVS:
        for tp in TPS:
            gfp = f"exp_GFP_{well}_{fov}_{tp}.tif"
            out[gfp] = _stack(short.get(gfp, depth))
            out[f"exp_BF_{well}_{fov}_{tp}.tif"] = _plane()
    return out


def _write_zip(path: Path, members: dict, compression=zipfile.ZIP_STORED) -> None:
    with zipfile.ZipFile(path, "w", compression) as archive:
        for name, data in members.items():
            archive.writestr(name, data)


def _dataset(root: Path, *, wells=("A02", "A03"), short=None, depth=11, record="kept", compression=zipfile.ZIP_STORED,
             extra_info=None):
    build_dataset(root, wells=list(wells), timepoints=list(TPS), fovs=FOVS, info_extra=extra_info)
    for well in wells:
        _write_zip(root / "in" / f"{well}.zip", _members(well, short=short, depth=depth), compression)
    if record:
        tiles = {(w, f, t): TileSource((1.0, 2.0), (0.5, 0.5), (6, 5), 0.5, 11, "kept")
                 for w in wells for f in FOVS for t in TPS}
        rec = build_record("plate.czi", tiles)
        for meta in rec["timepoints"].values():          # what the CZI converter writes when channels differ
            meta["z_planes_by_channel"] = {"GFP": 11, "BF": 1}
        write_record(root, rec)
    return root


def _codes(report, code):
    return [f for f in report.findings if f.code == code]


def test_a_short_stack_is_found_with_its_coordinates(tmp_path):
    _dataset(tmp_path, short={"exp_GFP_A03_F002_4h.tif": 9})
    report = vc.build_report(tmp_path)
    found = _codes(report, "short_stack")
    # Exactly one: every BF member is 2-D and the record says BF is 2-D, so none of them is short.
    assert len(found) == 1, f"expected 1 short_stack finding, got {len(found)}: {[f.message for f in found]}"
    assert found[0].message == f"A03 FOV 2, 4 h, GFP: 9 of 11 Z-planes. {NOT_REPAIRED}"
    assert found[0].well == "A03" and found[0].severity == "warning"
    assert {w.well: w.short_stacks for w in report.wells} == {"A02": 0, "A03": 1}


def test_a_cut_dataset_expects_its_kept_count(tmp_path):
    _dataset(tmp_path, depth=3)
    rec = vc.read_record(tmp_path)
    for meta in rec["timepoints"].values():
        meta["z_plane_indices_kept"] = [0, 2, 4]
    write_record(tmp_path, rec)
    report = vc.build_report(tmp_path)
    assert _codes(report, "short_stack") == []
    assert _codes(report, "z_record_mismatch") == []


def test_without_a_record_the_depth_is_inferred_and_said(tmp_path):
    _dataset(tmp_path, record=None, short={"exp_GFP_A03_F002_4h.tif": 9})
    found = _codes(vc.build_report(tmp_path), "short_stack")
    assert [f.message for f in found] == [
        "A03 FOV 2, 4 h, GFP: 9 of 11 Z-planes (expected 11, the most common depth for GFP; no Z record). "
        + NOT_REPAIRED]


def test_a_kept_record_over_two_d_archives_is_a_mismatch(tmp_path):
    _dataset(tmp_path, depth=1)
    found = _codes(vc.build_report(tmp_path), "z_record_mismatch")
    assert [(f.severity, f.message) for f in found] == [(
        "error", "The record says 11 Z-planes were kept; the archives hold one plane per image. "
                 "Re-convert or re-zip the source; Validate does not invent planes.")]


def test_a_stack_deeper_than_the_record_is_a_mismatch(tmp_path):
    _dataset(tmp_path, short={"exp_GFP_A02_F001_0h.tif": 13})
    found = _codes(vc.build_report(tmp_path), "z_record_mismatch")
    assert len(found) == 1 and found[0].severity == "error"
    assert "11 Z-planes; 1 image(s) hold more" in found[0].message and "holds 13" in found[0].message


def test_the_deflated_probe_is_bounded_and_stated(tmp_path, monkeypatch):
    members = {f"exp_GFP_A01_F{n:03d}_0h.tif": _stack(3) for n in range(1, 101)}
    build_dataset(tmp_path, wells=["A01"], timepoints=["0h"], fovs=tuple(f"F{n:03d}" for n in range(1, 101)))
    _write_zip(tmp_path / "in" / "A01.zip", members, zipfile.ZIP_DEFLATED)
    monkeypatch.setattr(vc, "SHORT_STACK_DEFLATED_PROBES", 10)
    calls = []
    real = zstack.page_count
    monkeypatch.setattr(zstack, "page_count", lambda source: calls.append(1) or real(source))
    report = vc.build_report(tmp_path)
    assert len(calls) == 10
    coverage = _codes(report, "z_probe_coverage")
    assert [(f.severity, f.message) for f in coverage] == [(
        "info", "Checked the depth of 10 of 100 images; the rest are compressed and were not opened.")]


def test_the_probe_bound_is_shared_by_every_well(tmp_path, monkeypatch):
    wells = ["A01", "A02", "A03", "A04"]
    build_dataset(tmp_path, wells=wells, timepoints=["0h"], fovs=("F001", "F002", "F003"))
    for well in wells:
        _write_zip(tmp_path / "in" / f"{well}.zip",
                   {f"exp_GFP_{well}_F00{n}_0h.tif": _stack(3) for n in (1, 2, 3)}, zipfile.ZIP_DEFLATED)
    monkeypatch.setattr(vc, "SHORT_STACK_DEFLATED_PROBES", 5)
    calls = []
    real = zstack.page_count
    monkeypatch.setattr(zstack, "page_count", lambda source: calls.append(1) or real(source))
    report = vc.build_report(tmp_path, workers=4)
    assert len(calls) == 5          # a per-well allowance would have read 12
    assert [f.message for f in _codes(report, "z_probe_coverage")] == [
        "Checked the depth of 5 of 12 images; the rest are compressed and were not opened."]


def test_stored_members_are_all_probed(tmp_path, monkeypatch):
    members = {f"exp_GFP_A01_F{n:03d}_0h.tif": _stack(3) for n in range(1, 101)}
    build_dataset(tmp_path, wells=["A01"], timepoints=["0h"], fovs=tuple(f"F{n:03d}" for n in range(1, 101)))
    _write_zip(tmp_path / "in" / "A01.zip", members)
    calls = []
    real = zstack.page_count
    monkeypatch.setattr(zstack, "page_count", lambda source: calls.append(1) or real(source))
    report = vc.build_report(tmp_path)
    assert len(calls) == 100
    assert _codes(report, "z_probe_coverage") == []


def test_repairs_never_touch_z(tmp_path):
    # A stale availability list gives the repair something to do, so it really writes the sidecar.
    _dataset(tmp_path, depth=1, extra_info={"z": {"handling": "max", "planes_total": 11, "page0_wells": []}})
    info_path = tmp_path / "out" / "pipeline_info.json"
    info = json.loads(info_path.read_text())
    info["available_timepoints"] = ["0h", "4h", "99h"]
    info_path.write_text(json.dumps(info))
    record_path = next(tmp_path.rglob("acquisition*.json"))
    record_before, z_before = record_path.read_bytes(), json.dumps(info["z"])
    report = vc.build_report(tmp_path)
    assert report.repairable and _codes(report, "z_record_mismatch")
    result = vapply.apply_repairs(tmp_path, report)
    assert result.rebuilt_availability
    assert record_path.read_bytes() == record_before
    assert json.dumps(json.loads(info_path.read_text())["z"]) == z_before


def test_the_dashboard_marks_a_short_well(qapp, tmp_path):
    from datasets.validate.controller import ValidateController

    _dataset(tmp_path, short={"exp_GFP_A03_F002_4h.tif": 9, "exp_GFP_A03_F001_4h.tif": 8})
    # A02 is complete and healthy; A03 is complete with two short stacks.
    ctrl = ValidateController(on_open_in_analyze=lambda _p: None)
    dash = ctrl.page.dashboard
    markers = {}
    real = dash._plate.setWellMarker
    dash._plate.setWellMarker = lambda w, glyph, *a, **k: (markers.__setitem__(w, glyph), real(w, glyph, *a, **k))[0]
    report = vc.build_report(tmp_path)
    ctrl._on_succeeded(report, None)
    assert dash._well_state == {"A02": "complete", "A03": "short_stack"}
    assert dash._well_tooltip("A03") == "A03: complete · 2 short Z-stacks"
    assert dash._well_tooltip("A02") == "A02: complete"
    assert markers["A03"] == "!" and markers["A02"] == "✓"
    ctrl.shutdown()


def test_a_partial_well_stays_partial_with_short_stacks(qapp, tmp_path):
    from datasets.validate.controller import ValidateController

    _dataset(tmp_path, short={"exp_GFP_A03_F002_4h.tif": 9})
    (tmp_path / "out" / "measurements_A03.csv").unlink()
    zip_path = tmp_path / "out" / "A03_out.zip"
    zip_path.unlink()
    ctrl = ValidateController(on_open_in_analyze=lambda _p: None)
    report = vc.build_report(tmp_path)
    ctrl._on_succeeded(report, None)
    assert ctrl.page.dashboard._well_state["A03"] != "short_stack"
    ctrl.shutdown()


@pytest.mark.parametrize("name", ["exp_GFP_A02_F001_0h.tif"])
def test_an_unreadable_member_is_counted_not_hidden(tmp_path, name):
    _dataset(tmp_path)
    members = _members("A02")
    members[name] = b"not a tiff"
    _write_zip(tmp_path / "in" / "A02.zip", members)
    report = vc.build_report(tmp_path)
    assert [f.message for f in _codes(report, "z_probe_coverage")] == [
        "Checked the depth of 15 of 16 images; the rest could not be read as images."]


def _short_a03(tmp_path, a03_depths):
    """No record. A02's four GFP stacks hold 11 planes; A03's hold *a03_depths* (in member order)."""
    _dataset(tmp_path, record=None)
    members = _members("A03")
    gfp = sorted(n for n in members if "_GFP_" in n)
    for name, depth in zip(gfp, a03_depths):
        members[name] = _stack(depth)
    _write_zip(tmp_path / "in" / "A03.zip", members)
    return gfp


def test_without_a_record_the_depth_is_the_datasets_mode_not_the_wells(tmp_path):
    # Every GFP stack of A03 is 9 planes. Judged by its own well they would all agree and nothing would be found;
    # against the dataset's 11 they are all short.
    gfp = _short_a03(tmp_path, [9, 9, 9, 9])
    report = vc.build_report(tmp_path)
    found = _codes(report, "short_stack")
    assert sorted(f.message.split(":")[0] for f in found) == sorted(
        f"A03 FOV {n}, {t} h, GFP" for n in (1, 2) for t in (0, 4))
    assert len(found) == len(gfp) == 4 and all(f.well == "A03" for f in found)
    assert {w.well: w.short_stacks for w in report.wells} == {"A02": 0, "A03": 4}


def test_three_short_of_four_are_the_three_that_are_flagged(tmp_path):
    _short_a03(tmp_path, [9, 9, 11, 9])
    found = _codes(vc.build_report(tmp_path), "short_stack")
    assert [f.message.split(":")[0] for f in found] == [
        "A03 FOV 1, 0 h, GFP", "A03 FOV 1, 4 h, GFP", "A03 FOV 2, 4 h, GFP"]


def test_a_well_changed_by_the_datasets_mode_is_reported_again_to_the_live_plate(tmp_path):
    _short_a03(tmp_path, [9, 9, 9, 9])
    seen = []
    report = vc.build_report(tmp_path, progress=vc.ScanProgress(on_well_done=seen.append))
    last = {}
    for w in seen:
        last[w.well] = w
    assert last == {w.well: w for w in report.wells}
    assert last["A03"].short_stacks == 4


def test_every_member_unreadable_is_still_stated(tmp_path):
    build_dataset(tmp_path, wells=["A01"], timepoints=["0h"], fovs=("F001", "F002", "F003"))   # members are b"img"
    found = _codes(vc.build_report(tmp_path), "z_probe_coverage")
    assert [f.message for f in found] == [
        "Checked the depth of 0 of 3 images; the rest could not be read as images."]


def test_a_schema_with_no_timepoint_leaves_it_out_of_the_label(tmp_path):
    info = {"schema": "experiment:channel:well:fov", "schema_fields": ["experiment", "channel", "well", "fov"],
            "tp_index": None, "available_timepoints": []}
    build_dataset(tmp_path, wells=["A03"], timepoints=["0h"], fovs=("F001",), info_extra=info)
    members = {f"exp_GFP_A03_F00{n}.tif": _stack(11) for n in (1, 2, 3)}
    members["exp_GFP_A03_F003.tif"] = _stack(9)
    _write_zip(tmp_path / "in" / "A03.zip", members)
    found = _codes(vc.build_report(tmp_path), "short_stack")
    assert [f.message for f in found] == [
        "A03 FOV 3, GFP: 9 of 11 Z-planes (expected 11, the most common depth for GFP; no Z record). " + NOT_REPAIRED]


def test_a_record_of_one_plane_says_one_z_plane_not_one_z_planes(tmp_path):
    _dataset(tmp_path, depth=1, short={"exp_GFP_A02_F001_0h.tif": 3})
    rec = vc.read_record(tmp_path)
    for meta in rec["timepoints"].values():
        meta["z_planes"], meta["z_planes_by_channel"] = 1, {"GFP": 1, "BF": 1}
    write_record(tmp_path, rec)
    found = _codes(vc.build_report(tmp_path), "z_record_mismatch")
    assert [f.message for f in found] == [
        "The record says 1 Z-plane; 1 image(s) hold more, e.g. exp_GFP_A02_F001_0h.tif holds 3. " + NOT_REPAIRED]
