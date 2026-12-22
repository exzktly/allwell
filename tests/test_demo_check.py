"""Every outcome of the sample check (``datasets/demo_data/check_compute.py``), on CSVs and run records written by
hand.  Two wells of two fields, so that a miss in one is told from a miss in another; every mean is different.
"""
from __future__ import annotations

import gzip
import json

import pytest

from datasets.demo_data import check_compute as cc

WELLS, FIELDS = ("A01", "B02"), ("f0", "f1")
CENTRES = ((20, 20), (20, 60))
TOTAL = len(WELLS) * len(FIELDS) * len(CENTRES)
HEADER = "fov,timepoint,shape_centroid_row,shape_centroid_col,gfp_mean_intensity\n"


def _mean(well, field, n):
    return 1000 + 100 * WELLS.index(well) + 10 * FIELDS.index(field) + n


def _expected(**over):
    return {"csv_prefix": "measurements", "match_radius_px": 3, "mean_channel": "GFP", "mean_rtol": 1e-6,
            "fields": [{"well": w, "field": f, "timepoint": "t0",
                        "nuclei": [{"y": y, "x": x, "mean": _mean(w, f, n)} for n, (y, x) in enumerate(CENTRES)]}
                       for w in WELLS for f in FIELDS], **over}


def _rows(well):
    """One ``[fov, tp, row, col, mean]`` per nucleus of *well*, a pixel off its centre."""
    return [[f, "t0", y + 1, x - 1, _mean(well, f, n)] for f in FIELDS for n, (y, x) in enumerate(CENTRES)]


def _write_csv(out, well, rows, prefix="measurements"):
    out.mkdir(parents=True, exist_ok=True)
    text = HEADER + "".join(",".join(str(v) for v in row) + "\n" for row in rows)
    (out / f"{prefix}_{well}.csv.gz").write_bytes(gzip.compress(text.encode()))


def _info(out, *, wells=None, report=None, check=True, options=None, **block):
    info = {"execution_options": options or {}}
    if check:
        info["run_check"] = {"wells": wells if wells is not None else
                             {w: {"health": "complete"} for w in WELLS}, **block}
    if report:
        info["run_report"] = {"wells": report}
    out.mkdir(parents=True, exist_ok=True)
    (out / "pipeline_info.json").write_text(json.dumps(info))


@pytest.fixture
def sample(tmp_path):
    """A sample folder whose run found everything."""
    cc.write_answer_key(tmp_path, sample="hand", expected=_expected())
    out = tmp_path / "out"
    for well in WELLS:
        _write_csv(out, well, _rows(well))
    _info(out)
    return tmp_path


def _check(root, **kw):
    return cc.check_result(root, **kw)


def test_everything_found_passes(sample):
    report = _check(sample)
    assert (report.state, report.message, report.passed) == ("passed", "Diagnostic passed: 8 of 8 nuclei found.", True)
    assert (report.found, report.expected) == (TOTAL, TOTAL)
    assert report.details == ("A nucleus counts as found when one is detected within 3 px of where it was drawn.",)


def test_the_output_folder_may_be_elsewhere(sample, tmp_path):
    (sample / "out").rename(sample / "results")
    assert _check(sample).state == "not_run"
    assert _check(sample, output_dir=sample / "results").passed


def test_the_prefix_the_run_used_is_the_one_read(sample):
    out = sample / "out"
    for well in WELLS:
        (out / f"measurements_{well}.csv.gz").rename(out / f"cells_{well}.csv.gz")
    _info(out, options={"csv_prefix": "cells"})
    assert _check(sample).passed


def test_a_plain_csv_is_read(sample):
    out = sample / "out"
    gz = out / "measurements_A01.csv.gz"
    (out / "measurements_A01.csv").write_bytes(gzip.decompress(gz.read_bytes()))
    gz.unlink()
    assert _check(sample).passed


def test_misses_are_named_by_well_and_field(sample):
    out = sample / "out"
    _write_csv(out, "A01", [r for r in _rows("A01") if r[0] != "f1"])
    moved = _rows("B02")
    moved[0][2] += 3                      # 4 px above its centre's row: past the radius
    moved[0][3] += 1
    _write_csv(out, "B02", moved)
    report = _check(sample)
    assert report.state == "failed" and not report.passed
    assert report.message == ("Diagnostic failed: 5 of 8 nuclei found. Missed in A01 (field 1) and B02 (field 0). "
                              "1 extra detection(s) in B02 (field 0).")
    assert "A01 f1 t0: 2 of 2 nuclei missed" in report.details
    assert "B02 f0 t0: 1 of 2 nuclei missed" in report.details


def test_one_detection_cannot_be_two_nuclei(sample):
    cc.write_answer_key(sample, sample="hand", expected=_expected(match_radius_px=100))
    rows = _rows("A01")
    del rows[1]
    _write_csv(sample / "out", "A01", rows)
    report = _check(sample)
    assert (report.state, report.found) == ("failed", TOTAL - 1)


def test_the_closest_pairs_are_matched_first(sample):
    cc.write_answer_key(sample, sample="hand", expected=_expected(match_radius_px=100))
    rows = _rows("A01")
    _write_csv(sample / "out", "A01", rows[::-1])          # order in the file must not decide
    assert _check(sample).passed


def test_both_fields_of_a_well_are_listed(sample):
    _write_csv(sample / "out", "A01", [_rows("A01")[0], _rows("A01")[2]])
    assert "Missed in A01 (fields 0, 1)." in _check(sample).message


def test_an_extra_detection_fails_even_when_every_nucleus_is_found(sample):
    _write_csv(sample / "out", "B02", _rows("B02") + [["f1", "t0", 80, 80, 5]])
    report = _check(sample)
    assert report.message == "Diagnostic failed: 8 of 8 nuclei found. 1 extra detection(s) in B02 (field 1)."


def test_a_timepoint_the_key_does_not_have_is_extra(sample):
    _write_csv(sample / "out", "B02", _rows("B02") + [["f0", "t9", 20, 20, 5]])
    assert "1 extra detection(s) in B02 (field 0)." in _check(sample).message


def test_a_wrong_mean_fails(sample):
    rows = _rows("B02")
    rows[3][4] += 1
    _write_csv(sample / "out", "B02", rows)
    report = _check(sample)
    assert report.message == "Diagnostic failed: 8 of 8 nuclei found. 1 GFP mean(s) differ from the answer, in B02 (field 1)."
    assert f"B02 f1 t0: mean {_mean('B02', 'f1', 1) + 1}, expected {_mean('B02', 'f1', 1)}" in report.details


def test_an_unmeasured_channel_is_not_a_pass(sample):
    rows = _rows("A01")
    rows[0][4] = ""
    _write_csv(sample / "out", "A01", rows)
    report = _check(sample)
    assert report.state == "not_checked" and not report.passed
    assert "GFP was not measured" in report.message


def test_nothing_run_is_not_run(tmp_path):
    cc.write_answer_key(tmp_path, sample="hand", expected=_expected())
    report = _check(tmp_path)
    assert (report.state, report.message) == ("not_run", "Not checked: this sample has not been run yet.")
    assert report.found is None and report.expected == TOTAL


@pytest.mark.parametrize("info, reason", [
    ({"check": False}, "the run did not reach its end"),
    ({"ended_early": True}, "the run stopped early"),
    ({"suspended": True}, "the run stopped early"),
    ({"report": {"B02": {"failed": ["x.tif"]}}}, "some fields failed in B02"),
    ({"wells": {"A01": {"health": "partial"}, "B02": {"health": "complete"}}}, "A01 did not finish"),
])
def test_an_unfinished_run_never_passes(sample, info, reason):
    """Every expected nucleus is in the CSVs, so only the record says the run was not whole."""
    _info(sample / "out", **info)
    report = _check(sample)
    assert report.state == "partial" and not report.passed
    assert report.message == f"Diagnostic not passed, the run is incomplete ({reason}): 8 of 8 nuclei found."


def test_a_well_with_no_results_is_incomplete(sample):
    (sample / "out" / "measurements_B02.csv.gz").unlink()
    report = _check(sample)
    assert report.state == "partial"
    assert "no results for B02" in report.message and "4 of 8" in report.message


def test_a_well_the_run_says_held_no_cells_is_a_miss(sample):
    (sample / "out" / "measurements_B02.csv.gz").unlink()
    _info(sample / "out", wells={"A01": {"health": "complete"},
                                 "B02": {"health": "complete", "no_cells": 2, "missing_count": 0}})
    report = _check(sample)
    assert report.state == "failed"
    assert "Missed in B02 (fields 0, 1)." in report.message


@pytest.mark.parametrize("damage", [b"not gzip", gzip.compress(HEADER.encode() * 50)[:-12]])
def test_an_unreadable_csv_is_incomplete(sample, damage):
    (sample / "out" / "measurements_B02.csv.gz").write_bytes(damage)
    report = _check(sample)
    assert report.state == "partial"
    assert "the results for B02 cannot be read" in report.message


def test_csvs_with_no_run_record_are_incomplete(sample):
    (sample / "out" / "pipeline_info.json").unlink()
    report = _check(sample)
    assert report.state == "partial" and "no run record was written" in report.message


def test_a_damaged_run_record_is_incomplete(sample):
    (sample / "out" / "pipeline_info.json").write_text("{")
    assert _check(sample).state == "partial"


# ── a sample with no known answer ───────────────────────────────────────────

@pytest.fixture
def unkeyed(sample):
    cc.write_answer_key(sample, sample="tubhiswt", expected=None, note="It shows that a 4-D OME file converts and runs.")
    return sample


def test_no_answer_key_says_not_checked(unkeyed):
    report = _check(unkeyed)
    assert report.state == "not_checked" and not report.passed
    assert report.message == ("Ran, but not checked: this sample has no answer key. "
                              "It shows that a 4-D OME file converts and runs.")


def test_a_folder_without_demo_json_says_not_checked(sample):
    (sample / "demo.json").unlink()
    report = _check(sample)
    assert (report.state, report.message) == ("not_checked", "Ran, but not checked: this sample has no answer key.")


def test_no_answer_key_and_not_run_is_not_run(unkeyed, tmp_path):
    assert _check(unkeyed, output_dir=tmp_path / "nowhere").state == "not_run"


def test_no_answer_key_and_unfinished_is_not_reported_as_ran(unkeyed):
    _info(unkeyed / "out", check=False)
    report = _check(unkeyed)
    assert (report.state, report.message) == ("partial", "Ran, but not finished: the run did not reach its end.")


def test_no_answer_key_and_no_measurements_is_not_reported_as_ran(unkeyed):
    for well in WELLS:
        (unkeyed / "out" / f"measurements_{well}.csv.gz").unlink()
    report = _check(unkeyed)
    assert (report.state, report.message) == ("partial", "Ran, but not finished: the run wrote no measurements.")


@pytest.mark.parametrize("text", ["{", json.dumps({"format_version": 99, "expected": None}),
                                  json.dumps({"format_version": 1}),
                                  json.dumps({"format_version": 1, "expected": _expected(fields=[])}),
                                  *(json.dumps({"format_version": 1,
                                                "expected": {k: v for k, v in _expected().items() if k != missing}})
                                    for missing in ("match_radius_px", "mean_rtol", "mean_channel"))])
def test_an_answer_key_that_cannot_be_read_never_passes(sample, text):
    (sample / "demo.json").write_text(text)
    report = _check(sample)
    assert report.state == "not_checked"
    assert report.message.startswith("Ran, but not checked: the answer key could not be read (")
