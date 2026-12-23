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
    out = tmp_path / "results"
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
    (sample / "results").rename(sample / "out")
    assert _check(sample).state == "not_run"
    assert _check(sample, output_dir=sample / "out").passed


def test_the_prefix_the_run_used_is_the_one_read(sample):
    out = sample / "results"
    for well in WELLS:
        (out / f"measurements_{well}.csv.gz").rename(out / f"cells_{well}.csv.gz")
    _info(out, options={"csv_prefix": "cells"})
    assert _check(sample).passed


def test_a_plain_csv_is_read(sample):
    out = sample / "results"
    gz = out / "measurements_A01.csv.gz"
    (out / "measurements_A01.csv").write_bytes(gzip.decompress(gz.read_bytes()))
    gz.unlink()
    assert _check(sample).passed


def test_misses_are_named_by_well_and_field(sample):
    out = sample / "results"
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
    _write_csv(sample / "results", "A01", rows)
    report = _check(sample)
    assert (report.state, report.found) == ("failed", TOTAL - 1)


def test_the_closest_pairs_are_matched_first(sample):
    cc.write_answer_key(sample, sample="hand", expected=_expected(match_radius_px=100))
    rows = _rows("A01")
    _write_csv(sample / "results", "A01", rows[::-1])          # order in the file must not decide
    assert _check(sample).passed


def test_both_fields_of_a_well_are_listed(sample):
    _write_csv(sample / "results", "A01", [_rows("A01")[0], _rows("A01")[2]])
    assert "Missed in A01 (fields 0, 1)." in _check(sample).message


def test_an_extra_detection_fails_even_when_every_nucleus_is_found(sample):
    _write_csv(sample / "results", "B02", _rows("B02") + [["f1", "t0", 80, 80, 5]])
    report = _check(sample)
    assert report.message == "Diagnostic failed: 8 of 8 nuclei found. 1 extra detection(s) in B02 (field 1)."


def test_a_timepoint_the_key_does_not_have_is_extra(sample):
    _write_csv(sample / "results", "B02", _rows("B02") + [["f0", "t9", 20, 20, 5]])
    assert "1 extra detection(s) in B02 (field 0)." in _check(sample).message


def test_a_wrong_mean_fails(sample):
    rows = _rows("B02")
    rows[3][4] += 1
    _write_csv(sample / "results", "B02", rows)
    report = _check(sample)
    assert report.message == "Diagnostic failed: 8 of 8 nuclei found. 1 GFP mean(s) differ from the answer, in B02 (field 1)."
    assert f"B02 f1 t0: mean {_mean('B02', 'f1', 1) + 1}, expected {_mean('B02', 'f1', 1)}" in report.details


def test_an_unmeasured_channel_is_not_a_pass(sample):
    rows = _rows("A01")
    rows[0][4] = ""
    _write_csv(sample / "results", "A01", rows)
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
    ({"skipped": True, "wells": {}}, "the run skipped its completeness check"),
    ({"wells": {"A01": {"health": "missing", "intent": 2, "no_cells": 1, "missing_count": 0},
                "B02": {"health": "complete"}}}, "A01 did not finish"),
    ({"wells": {"A01": {"health": "missing", "intent": 2, "no_cells": 2, "missing_count": 1},
                "B02": {"health": "complete"}}}, "A01 did not finish"),
])
def test_an_unfinished_run_never_passes(sample, info, reason):
    """Every expected nucleus is in the CSVs, so only the record says the run was not whole."""
    _info(sample / "results", **info)
    report = _check(sample)
    assert report.state == "partial" and not report.passed
    assert report.message == f"Diagnostic not passed: the run is incomplete ({reason}). 8 of 8 nuclei found."


def test_a_well_with_no_results_is_incomplete(sample):
    (sample / "results" / "measurements_B02.csv.gz").unlink()
    report = _check(sample)
    assert report.state == "partial"
    assert "no results for B02" in report.message and "4 of 8" in report.message


#: The pipeline's own ``run_check`` records, copied from a real run of the synthetic plate in which B02's DAPI was
#: blank (``tests/test_demo_synthetic.py`` makes that run): a whole well, and a well processed to its end that held
#: no cell, which has no CSV and so reads ``missing``.  Two groups per well here, where that plate has four.
WHOLE = {"intent": 2, "covered_csv": 2, "covered_any": 2, "missing_count": 0, "missing": [], "csv_state": "ok",
         "has_in": True, "has_out_zip": True, "has_out_folder": False, "failed": [], "no_cells": 0, "health": "complete",
         "not_addressed_count": 0, "not_addressed": []}
EMPTY = {**WHOLE, "covered_csv": 0, "csv_state": "missing", "no_cells": 2, "health": "missing"}


def test_a_well_the_run_says_held_no_cells_is_a_miss(sample):
    (sample / "results" / "measurements_B02.csv.gz").unlink()
    _info(sample / "results", wells={"A01": WHOLE, "B02": EMPTY},
          report={"B02": {"well": "B02", "groups_total": 2, "groups_covered": 2, "failed": [], "groups_no_cells": 2}})
    report = _check(sample)
    assert (report.state, report.message) == ("failed", "Diagnostic failed: 4 of 8 nuclei found. "
                                                        "Missed in B02 (fields 0, 1).")


def test_a_run_record_with_no_measurements_at_all_is_incomplete_not_unrun(sample):
    for well in WELLS:
        (sample / "results" / f"measurements_{well}.csv.gz").unlink()
    report = _check(sample)
    assert (report.state, report.message) == (
        "partial", "Diagnostic not passed: the run is incomplete (no results for A01 and B02). 0 of 8 nuclei found.")


def test_a_well_the_run_did_not_finish_is_named_once(sample):
    """An only-wells run leaves the others ``partial`` and without a CSV: one clause, not two."""
    (sample / "results" / "measurements_B02.csv.gz").unlink()
    _info(sample / "results", wells={"A01": WHOLE, "B02": {**WHOLE, "health": "partial", "missing_count": 2}})
    assert _check(sample).message == ("Diagnostic not passed: the run is incomplete (B02 did not finish). "
                                      "4 of 8 nuclei found.")


@pytest.mark.parametrize("record, reason", [
    ({"run_check": {"wells": ["A01"]}}, "the run's completeness record cannot be read"),
    ({"run_check": {"wells": {"A01": {"health": "complete"}, "B02": "garbled"}}, "run_report": {"wells": {"A01": "x"}}},
     "B02 did not finish"),
    ({"run_check": {"wells": {"A01": {"health": "complete"},
                              "B02": {"health": "missing", "intent": "x", "no_cells": 2}}}}, "B02 did not finish"),
])
def test_a_damaged_run_record_never_raises_or_passes(sample, record, reason):
    (sample / "results" / "pipeline_info.json").write_text(json.dumps({"execution_options": {}, **record}))
    report = _check(sample)
    assert (report.state, report.message) == (
        "partial", f"Diagnostic not passed: the run is incomplete ({reason}). 8 of 8 nuclei found.")


def test_options_that_are_not_a_mapping_read_as_none(sample):
    """The prefix falls back to the key's, so the CSVs are still found; nothing else depends on the options here."""
    (sample / "results" / "pipeline_info.json").write_text(json.dumps(
        {"execution_options": ["x"], "run_check": {"wells": {w: {"health": "complete"} for w in WELLS}}}))
    assert _check(sample).passed


# ── the settings the answers hold for ───────────────────────────────────────

REQUIRES = [{"option": "z_handling", "value": "max", "label": "Measure on"},
            {"option": "z_range_index", "value": None, "label": "Planes"},
            {"option": "flatfield", "value": "none", "label": "Flat-field correction"}]


@pytest.fixture
def required(sample):
    cc.write_answer_key(sample, sample="hand", expected=_expected(requires=REQUIRES))
    return sample


def _with_options(root, **options):
    _info(root / "results", options=options)


def test_a_run_with_the_required_settings_passes(required):
    _with_options(required, z_handling="max", flatfield="none", z_range_index=None)
    assert _check(required).passed


@pytest.mark.parametrize("options, named", [
    ({"z_handling": "mean", "flatfield": "none"}, "Measure on"),
    ({"z_handling": "max", "flatfield": "none", "z_range_index": "0:1"}, "Planes"),
    ({"z_handling": "max", "flatfield": "gaussian"}, "Flat-field correction"),
    ({"flatfield": "none"}, "Measure on"),                              # not recorded is not "max"
    ({"z_handling": "best_focus", "flatfield": "basic"}, "Measure on, Flat-field correction"),
])
def test_a_run_with_other_settings_is_not_checked(required, options, named):
    _with_options(required, **options)
    report = _check(required)
    assert (report.state, report.passed) == ("not_checked", False)
    assert report.message == f"Ran, but not checked: the run's settings differ from the sample's ({named})."


def test_an_incomplete_run_is_said_before_its_settings(required):
    _info(required / "results", options={"z_handling": "mean"}, ended_early=True)
    assert _check(required).state == "partial"


def test_wrong_means_under_other_settings_are_not_a_failure(required):
    rows = _rows("B02")
    rows[0][4] += 50
    _write_csv(required / "results", "B02", rows)
    _with_options(required, z_handling="mean", flatfield="none")
    assert _check(required).state == "not_checked"


# ── results from another dataset ────────────────────────────────────────────

def test_results_from_another_dataset_on_this_computer_are_not_checked(sample, tmp_path_factory):
    elsewhere = tmp_path_factory.mktemp("other") / "in"
    elsewhere.mkdir()
    _with_options(sample, input_dir=str(elsewhere))
    report = _check(sample)
    assert (report.state, report.message) == (
        "not_checked", f"Ran, but not checked: these results are from another dataset ({elsewhere}).")


@pytest.mark.parametrize("recorded", ["{root}/in", "{root}/./in", "/remote/staging/plate/in", ""])
def test_the_samples_own_input_or_a_path_not_on_this_computer_is_checked(sample, recorded):
    (sample / "in").mkdir(exist_ok=True)
    _with_options(sample, input_dir=recorded.format(root=sample))
    assert _check(sample).passed


# gzip.compress stamps the current time into its header, so the second case needs an id of its own: an id taken from
# the bytes differs between xdist workers, which then refuse to run the lane.
@pytest.mark.parametrize("damage", [b"not gzip", gzip.compress(HEADER.encode() * 50, mtime=0)[:-12]],
                         ids=["not gzip", "truncated gzip"])
def test_an_unreadable_csv_is_incomplete(sample, damage):
    (sample / "results" / "measurements_B02.csv.gz").write_bytes(damage)
    report = _check(sample)
    assert report.state == "partial"
    assert "the results for B02 cannot be read" in report.message


def test_csvs_with_no_run_record_are_incomplete(sample):
    (sample / "results" / "pipeline_info.json").unlink()
    report = _check(sample)
    assert report.state == "partial" and "no run record was written" in report.message


def test_a_damaged_run_record_is_incomplete(sample):
    (sample / "results" / "pipeline_info.json").write_text("{")
    assert _check(sample).state == "partial"


# ── a sample with no known answer ───────────────────────────────────────────

@pytest.fixture
def unkeyed(sample):
    cc.write_answer_key(sample, sample="bbbc050", expected=None, note="It shows that a many-well Z-stack dataset converts and runs.")
    return sample


def test_no_answer_key_says_not_checked(unkeyed):
    report = _check(unkeyed)
    assert report.state == "not_checked" and not report.passed
    assert report.message == ("Ran, but not checked: this sample has no answer key. "
                              "It shows that a many-well Z-stack dataset converts and runs.")


def test_a_folder_without_demo_json_says_not_checked(sample):
    (sample / "demo.json").unlink()
    report = _check(sample)
    assert (report.state, report.message) == ("not_checked", "Ran, but not checked: this sample has no answer key.")


def test_no_answer_key_and_not_run_is_not_run(unkeyed, tmp_path):
    assert _check(unkeyed, output_dir=tmp_path / "nowhere").state == "not_run"


def test_no_answer_key_and_unfinished_is_not_reported_as_ran(unkeyed):
    _info(unkeyed / "results", check=False)
    report = _check(unkeyed)
    assert (report.state, report.message) == ("partial", "Ran, but not finished: the run did not reach its end.")


def test_no_answer_key_and_no_measurements_is_not_reported_as_ran(unkeyed):
    for well in WELLS:
        (unkeyed / "results" / f"measurements_{well}.csv.gz").unlink()
    report = _check(unkeyed)
    assert (report.state, report.message) == ("partial", "Ran, but not finished: the run wrote no measurements.")


@pytest.mark.parametrize("text", ["{", json.dumps({"format_version": 99, "expected": None}),
                                  json.dumps({"format_version": 1}),
                                  json.dumps({"format_version": 1, "expected": _expected(fields=[])}),
                                  *(json.dumps({"format_version": 1,
                                                "expected": {k: v for k, v in _expected().items() if k != missing}})
                                    for missing in ("match_radius_px", "mean_rtol", "mean_channel")),
                                  json.dumps({"format_version": 1, "expected": _expected(requires=[{"option": "x"}])}),
                                  json.dumps({"format_version": 1, "expected": _expected(requires={"a": 1})})])
def test_an_answer_key_that_cannot_be_read_never_passes(sample, text):
    (sample / "demo.json").write_text(text)
    report = _check(sample)
    assert report.state == "not_checked"
    assert report.message == "Ran, but not checked: the answer key could not be read."
