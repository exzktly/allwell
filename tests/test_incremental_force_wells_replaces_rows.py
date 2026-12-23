"""A well forced under ``--incremental`` is measured again in full, and its rows are the new ones (tracker row P23).

The report (found by the P21 review): ``--incremental --force_wells C01`` recomputed C01 and the log read "+0 row(s),
merged", the old rows standing under a record that described the new settings. The local pool never did that (it hands a
forced well to the task as a non-incremental one, ``well_skip.incremental_for_well``); the remote fetch did. A forced well
is uploaded in full and measured whole on the host, but an incremental fetch merged its download into the local CSV by
``(well, fov, timepoint, nucleus_id)`` and kept the old row wherever the keys met. Both paths are driven here as the app
drives them, with a fixture whose old and new rows differ at every key, so a merge that keeps the old rows reads wrong.
"""
from __future__ import annotations

import io
import json
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd
import tifffile

import process_microscopy as pm
from pipeline.field_quality_record import merge_fetched_field_quality
from tests._pipeline_plate import run_main
from tests.test_a_failed_remote_listing_keeps_the_data import (
    _fetch, _gz, _local_marker, _local_old_well, _remote_well, _run, _verify, _zip, standin)  # noqa: F401 — the fixture
from tests.test_classical_seeding_follows_pixel_size import _RUN, _nuclei, _record
from util.acquisition_record import write_record

PIXEL = 0.202


def _well_zip(path: Path, well: str) -> None:
    with zipfile.ZipFile(path, "w") as zf:
        for token in ("DAPI", "GFP"):
            buf = io.BytesIO()
            tifffile.imwrite(buf, _nuclei(), photometric="minisblack")
            zf.writestr(f"exp_{token}_{well}_F001_0h.tif", buf.getvalue())


def _two_well_plate(tmp_path: Path) -> Path:
    plate = tmp_path / "plate"
    (plate / "in").mkdir(parents=True)
    for well in ("C01", "C02"):
        _well_zip(plate / "in" / f"{well}.zip", well)
    return plate


def _micrometre_record(*wells: str) -> dict:
    """The acquisition record (0.202 um pixels) naming each of *wells*: the record the P21 seeding reads."""
    record = _record(step=1.0, pixel=PIXEL, planes=1)
    record["tiles"] = [{**record["tiles"][0], "well": well} for well in wells]
    return record


def _rows(plate: Path, well: str) -> pd.DataFrame:
    return pd.read_csv(plate / "out" / f"measurements_{well}.csv.gz")


# ── the local run, as the app makes it ───────────────────────────────────────────────────────────────────────────────


def test_a_forced_well_of_an_incremental_run_keeps_only_its_new_rows(tmp_path, monkeypatch):
    """Run 1 measures both wells with no pixel size (five-pixel seeding, 27 rows each). The acquisition record then
    appears (0.202 um, seeding in micrometres: 2 rows) and C01 alone is run again with --incremental --force_wells C01.
    Its rows must be exactly what a forced, non-incremental run of the same well gives; C02's files stay as they were."""
    plate = _two_well_plate(tmp_path)
    assert run_main(monkeypatch, plate, extra=_RUN, stand_in_overlay=False) == 0
    out = plate / "out"
    assert len(_rows(plate, "C01")) == 27 and len(_rows(plate, "C02")) == 27
    c02_before = {p.name: p.read_bytes() for p in out.iterdir() if "C02" in p.name and p.is_file()}
    c02_marker = (out / ".aw_settings" / "C02.json").read_bytes()
    c01_marker = (out / ".aw_settings" / "C01.json").read_bytes()
    assert c02_before, "C02's files are the control"

    write_record(plate, _micrometre_record("C01", "C02"))
    # The pool that really sends a forced well to the task as a non-incremental one (`process_well_zips._submit`), run in
    # threads so this file's stand-in segmenter-free run can be read; the harness's own serial pool ignores --force_wells.
    monkeypatch.setattr(pm, "_well_pool", lambda *a, **k: ThreadPoolExecutor(max_workers=1))
    assert run_main(monkeypatch, plate, serial_pool=False, stand_in_overlay=False,
                    extra=(*_RUN, "--incremental", "--only_wells", "C01", "--force_wells", "C01")) == 0

    new = _rows(plate, "C01")
    assert len(new) == 2, f"C01 holds {len(new)} row(s); the 27 old ones were kept and the 2 new ones dropped"

    reference = tmp_path / "reference"                  # the same well, measured in micrometres in one whole run
    (reference / "in").mkdir(parents=True)
    _well_zip(reference / "in" / "C01.zip", "C01")
    write_record(reference, _micrometre_record("C01"))
    assert run_main(monkeypatch, reference, extra=_RUN, stand_in_overlay=False) == 0
    pd.testing.assert_frame_equal(new, _rows(reference, "C01"))

    assert {p.name: p.read_bytes() for p in out.iterdir() if "C02" in p.name and p.is_file()} == c02_before
    assert (out / ".aw_settings" / "C02.json").read_bytes() == c02_marker
    assert (out / ".aw_settings" / "C01.json").read_bytes() == (reference / "out" / ".aw_settings" / "C01.json").read_bytes()
    assert (out / ".aw_settings" / "C01.json").read_bytes() != c01_marker, "C01's record still names the old settings"
    info = json.loads((out / "pipeline_info.json").read_text())
    assert info["classical_seeding"]["basis"] == "micrometres"


def test_a_forced_well_s_field_quality_record_is_replaced_not_added_to(tmp_path, monkeypatch):
    """C01 first holds two fields, then its archive is re-exported with one and the well is forced under --incremental.
    The CSV, and the field-quality block of pipeline_info.json beside it, describe the one field: an earlier record
    merged by (fov, timepoint) kept F002, a field no row measures any more."""
    plate = tmp_path / "plate"
    (plate / "in").mkdir(parents=True)
    with zipfile.ZipFile(plate / "in" / "C01.zip", "w") as zf:
        for fov in ("F001", "F002"):
            for token in ("DAPI", "GFP"):
                buf = io.BytesIO()
                tifffile.imwrite(buf, _nuclei(), photometric="minisblack")
                zf.writestr(f"exp_{token}_C01_{fov}_0h.tif", buf.getvalue())
    assert run_main(monkeypatch, plate, extra=_RUN, stand_in_overlay=False) == 0
    info_path = plate / "out" / "pipeline_info.json"
    fields = lambda: sorted(f["fov"] for f in json.loads(info_path.read_text())["field_quality"]["wells"]["C01"]["fields"])
    assert fields() == ["F001", "F002"] and len(_rows(plate, "C01")) == 54

    _well_zip(plate / "in" / "C01.zip", "C01")                          # re-exported with its one field
    monkeypatch.setattr(pm, "_well_pool", lambda *a, **k: ThreadPoolExecutor(max_workers=1))
    assert run_main(monkeypatch, plate, serial_pool=False, stand_in_overlay=False,
                    extra=(*_RUN, "--incremental", "--force_wells", "C01")) == 0
    assert len(_rows(plate, "C01")) == 27
    assert fields() == ["F001"], "the field-quality block still lists the field the forced run no longer measured"


# ── the remote fetch ─────────────────────────────────────────────────────────────────────────────────────────────────


def _local_two_row_well(out: Path, well: str = "A01") -> None:
    """Yesterday's output: two cells in field f1, area 100 and 111, and an archive holding f1's old image."""
    _zip(out / f"{well}_out.zip", {f"exp_DAPI_{well}_f1_t0.tif": b"old image"})
    _gz(out / f"measurements_{well}.csv.gz",
        f"well,fov,timepoint,nucleus_id,area\n{well},f1,t0,1,100\n{well},f1,t0,2,111\n")


def test_a_forced_well_s_download_replaces_the_local_rows_and_archive(standin, tmp_path):
    """The remote measured A01 again whole (it was uploaded in full) and found one cell of area 250; B02, not forced, is
    the control and still gains only its new field. A01's local CSV is the download, row for row, and its archive holds
    the new image alone."""
    out = tmp_path / "out"
    out.mkdir()
    _local_two_row_well(out, "A01")
    _local_two_row_well(out, "B02")
    _remote_well(standin, "A01")                           # one row: A01, f1, t0, nucleus 1, area 250
    _zip(standin.path(".allwell-staging/runs/r1/in/B02.zip"), {"exp_DAPI_B02_f2_t0.tif": b"raw"})
    _zip(standin.path(".allwell-staging/runs/r1/out/B02_out.zip"), {"exp_DAPI_B02_f2_t0.tif": b"new image"})
    _gz(standin.path(".allwell-staging/runs/r1/out/measurements_B02.csv.gz"),
        "well,fov,timepoint,nucleus_id,area\nB02,f2,t0,1,300\n")
    run = _run(out, incremental=True, force_wells=frozenset({"A01"}), expected_wells={"A01", "B02"})
    _fetch(standin, run, "A01", "B02")

    assert run.fetched_wells == {"A01", "B02"}
    a01 = pd.read_csv(out / "measurements_A01.csv.gz")
    assert a01.to_dict("records") == [{"well": "A01", "fov": "f1", "timepoint": "t0", "nucleus_id": 1, "area": 250}], (
        f"A01's rows are {a01.to_dict('records')}: the old rows were kept and the forced run's dropped")
    with zipfile.ZipFile(out / "A01_out.zip") as zf:
        assert zf.read("exp_DAPI_A01_f1_t0.tif") == b"new image"
    b02 = pd.read_csv(out / "measurements_B02.csv.gz")
    assert sorted(zip(b02["fov"], b02["nucleus_id"], b02["area"])) == [("f1", 1, 100), ("f1", 2, 111), ("f2", 1, 300)]
    verdict = _verify(standin, run)
    assert not any("A01" in m for m in verdict.missing), verdict.missing


def test_a_forced_well_s_fetch_is_the_one_a_non_incremental_run_makes(standin, tmp_path):
    """The same fetch with the run not incremental gives the same A01: the rule is that a forced well is placed whole."""
    out = tmp_path / "out"
    out.mkdir()
    _local_two_row_well(out, "A01")
    _remote_well(standin, "A01")
    run = _run(out, incremental=False, force_wells=frozenset({"A01"}), expected_wells={"A01"})
    _fetch(standin, run, "A01")
    assert pd.read_csv(out / "measurements_A01.csv.gz")["area"].tolist() == [250]


def test_the_merge_of_a_fetched_field_quality_block_drops_the_forced_wells_earlier_fields(tmp_path):
    def block(*fovs):
        return {"wells": {"A01": {"well": "A01", "measured": len(fovs), "measured_of": 2,
                                  "fields": [{"fov": f, "timepoint": "t0", "focus": 1.0} for f in fovs]}}}

    def merged(forced):
        info = tmp_path / f"info-{forced}.json"
        info.write_text(json.dumps({"field_quality": {"schema": 1, **block("f1")}}))        # what the host measured
        rewritten = merge_fetched_field_quality(info, {"schema": 1, **block("f1", "f2")}, incremental=True,
                                                replaced_wells=("A01",) if forced else ())
        if not rewritten:
            return None
        return sorted(f["fov"] for f in json.loads(info.read_text())["field_quality"]["wells"]["A01"]["fields"])

    assert merged(False) == ["f1", "f2"], "an unforced incremental well adds to its earlier record"
    assert merged(True) is None, "a forced well's record is the fetched one alone: the sidecar needs no rewrite"
