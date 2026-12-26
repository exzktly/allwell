"""The Validate tool told to an agent (``datasets/validate/agent_validate.py``): its verdict, its findings, what was checked.

Every dataset is a real one on disk with one thing wrong, as in ``test_validate_compute.py``.
"""

from __future__ import annotations

import ast
import json
import zipfile

import pytest

from agent import protocol as P
from datasets.validate import agent_validate as V
from datasets.validate.validate_compute import DatasetReport, Finding, build_report
from pipeline.done_groups import DONE_FORMAT, done_record_path
from tests._repo_scan import REPO_ROOT, parse_source
from tests.fixtures.dataset_builder import build_dataset

WELLS = ("A01", "A02", "B02")


def _ask(folder) -> dict:
    return V.validate(P.ValidateDataset(path=str(folder)))


@pytest.fixture
def plate(tmp_path):
    build_dataset(tmp_path, wells=list(WELLS), timepoints=["0h", "24h", "48h"])
    return tmp_path


def _kinds(got) -> dict:
    return {f["kind"]: f for f in got["findings"]}


def _keep_first_timepoint(root, well) -> None:
    """What a run that stopped early leaves: images and rows of 0h only."""
    out = root / "out" / f"{well}_out.zip"
    with zipfile.ZipFile(out) as zf:
        kept = [name for name in zf.namelist() if name.rsplit("_", 1)[-1].startswith("0h.")]
    with zipfile.ZipFile(out, "w") as zf:
        for name in kept:
            zf.writestr(name, b"x")
    table = root / "out" / f"measurements_{well}.csv"
    head, *rows = table.read_text().splitlines()
    at = head.split(",").index("timepoint")
    table.write_text("\n".join([head, *(row for row in rows if row.split(",")[at] == "0h")]) + "\n")


def _only_table(root, well) -> None:
    (root / "in" / f"{well}.zip").unlink()


# ── the verdict ─────────────────────────────────────────────────────────────

def test_a_whole_plate_is_complete_and_nothing_is_written(plate):
    before = {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in plate.rglob("*") if p.is_file()}
    got = _ask(plate)
    assert {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in plate.rglob("*") if p.is_file()} == before
    assert (got["verdict"], got["expected"], got["measured"]) == ("complete", 9, 9)
    assert got["wells"] == {"count": 3, "whole": 3, "others": [], "left_out": 0}
    assert got["findings_by_severity"]["error"] == got["findings_by_severity"]["warning"] == 0
    assert got["dataset"] == str(plate)


def test_a_well_measured_in_part_makes_it_incomplete(plate):
    _keep_first_timepoint(plate, "A02")
    got = _ask(plate)
    assert (got["verdict"], got["expected"], got["measured"]) == ("incomplete", 9, 7)
    assert got["says"] == "1 of 3 well(s) were not measured whole."
    (well,) = got["wells"]["others"]
    assert (well["well"], well["state"], well["expected"], well["measured"]) == ("A02", "partial", 3, 1)
    assert well["missing_examples"] == [{"field": "F001", "timepoint": "24h"}, {"field": "F001", "timepoint": "48h"}]
    finding = _kinds(got)["missing_fov_tp"]
    assert finding["wells"] == {"count": 1, "names": ["A02"]} and "Complete this run" in finding["what_to_do"]


@pytest.mark.parametrize("table", [None, b"\xff\xfe\0\1", b"filename,well,fov,timepoint,timepoint_hours\n"])
def test_images_of_a_result_without_its_numbers_are_not_a_measurement(plate, table):
    """Gone, damaged, or with no row and no record that the well held no cells: the archive alone would read as done."""
    path = plate / "out" / "measurements_A01.csv"
    path.unlink() if table is None else path.write_bytes(table)
    got = _ask(plate)
    assert (got["verdict"], got["measured"]) == ("incomplete", 6)
    assert [(w["well"], w["measured"]) for w in got["wells"]["others"]] == [("A01", 0)]


def test_a_well_the_run_found_empty_is_measured(plate):
    (plate / "out" / "measurements_A01.csv").unlink()
    path = plate / "out" / "pipeline_info.json"
    info = json.loads(path.read_text())
    info["run_report"] = {"wells": {"A01": {"groups_total": 3, "groups_covered": 3, "groups_no_cells": 3, "failed": []}}}
    path.write_text(json.dumps(info))
    got = _ask(plate)
    assert (got["verdict"], got["measured"]) == ("complete", 9)
    assert got["wells"]["others"][0]["no_cells_anywhere"] is True and "no_csv_zero_cells" in _kinds(got)


def test_only_the_fields_found_empty_count_when_the_table_is_gone(plate):
    (plate / "out" / "measurements_A01.csv").unlink()
    every = [["F001", t] for t in ("0h", "24h", "48h")]
    path = done_record_path(plate / "out", "A01")
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps({"well": "A01", "format": DONE_FORMAT, "digest": "", "groups": every, "no_cells": every[1:]}))
    got = _ask(plate)
    assert (got["verdict"], got["measured"]) == ("incomplete", 8)


def test_a_well_without_its_images_cannot_be_judged(plate):
    _only_table(plate, "B02")
    got = _ask(plate)
    assert (got["verdict"], got["expected"], got["measured"]) == ("not_known", 6, 6)
    assert got["wells"]["others"] == [{"well": "B02", "state": "not_judged", "expected": 0, "measured": None,
                                       "missing_examples": [], "no_cells_anywhere": False}]
    assert any(text.startswith("Whether 1 well(s) are whole") and "B02" in text for text in got["not_checked"])
    _keep_first_timepoint(plate, "A01")
    got = _ask(plate)
    assert got["verdict"] == "incomplete" and "1 more cannot be judged" in got["says"]


def test_where_nothing_was_expected_nothing_is_complete(plate):
    for well in WELLS:
        _only_table(plate, well)
    got = _ask(plate)
    assert got["verdict"] == "not_known" and "nothing can be called complete" in got["says"]
    for path in (plate / "out").glob("*"):
        if path.name != "pipeline_info.json":
            path.unlink()
    got = _ask(plate)
    assert got["verdict"] == "not_known" and "holds no well" in got["says"]


def test_an_archive_that_cannot_be_read_is_not_judged_by_its_results(plate):
    (plate / "in" / "A01.zip").write_bytes(b"half a file")
    got = _ask(plate)
    assert got["verdict"] == "not_known" and _kinds(got)["unreadable_in_container"]["severity"] == "error"


def test_a_plate_measured_whole_with_something_wrong_is_not_simply_complete(plate):
    table = plate / "out" / "measurements_A01.csv"
    head, first, *rest = table.read_text().splitlines()
    at = head.split(",").index("timepoint_hours")
    cells = first.split(",")
    cells[at] = "999"
    table.write_text("\n".join([head, ",".join(cells), *rest]) + "\n")
    got = _ask(plate)
    assert got["verdict"] == "complete_with_errors" and _kinds(got)["tp_hours_mismatch"]["wells"]["names"] == ["A01"]


# ── the findings ────────────────────────────────────────────────────────────

def test_a_finding_for_every_row_is_one_entry_with_its_wells(plate):
    """Images of another experiment under two wells: each row of their tables is a finding of the window's."""
    for well in ("A01", "B02"):
        with zipfile.ZipFile(plate / "in" / f"{well}.zip") as zf:
            names = zf.namelist()
        with zipfile.ZipFile(plate / "in" / f"{well}.zip", "w") as zf:
            for name in names:
                zf.writestr("other" + name, b"x")
    rows = [f for f in build_report(plate).findings if f.code == "filename_not_in_input"]
    got = _kinds(_ask(plate))["filename_not_in_input"]
    assert got["count"] == len(rows) > 3 and got["wells"] == {"count": 2, "names": ["A01", "B02"]}
    assert got["says"] == [f.message for f in rows[:V.MOST_EXAMPLES]] and got["severity"] == "error"


def test_errors_come_first_and_a_well_named_only_in_the_text_is_found():
    got = V._grouped([Finding("info", "tracks_ok", "a1: tracks present"), Finding("warning", "nanowell_scheme", "x"),
                      Finding("error", "nanowell_scheme", "B02: scheme"), Finding("error", "nanowell_scheme", "Z99: scheme"),
                      Finding("error", "acquisition_mismatch", "w\n" + "w" * 899),
                      Finding("info", "something_new", "Well: odd")])
    assert [(f["severity"], f["kind"], f["wells"]["names"]) for f in got] == [
        ("error", "nanowell_scheme", ["B02"]), ("error", "acquisition_mismatch", []), ("warning", "nanowell_scheme", []),
        ("info", "tracks_ok", ["A01"]), ("info", "something_new", [])]
    assert got[1]["says"][0] == "w " + "w" * (V.EXAMPLE_CHARS - 2) + " [... 401 more characters]"
    assert "no advice" in got[-1]["what_to_do"]


def test_no_findings_is_said_with_what_was_looked_at(plate, monkeypatch):
    real = build_report(plate)
    monkeypatch.setattr(V, "build_report", lambda _folder: DatasetReport(root=plate, wells=real.wells))
    got = _ask(plate)
    assert got["findings"] == [] and "found nothing to report in what it checked" in got["no_findings"]
    assert len(got["checked"]) >= 5 and got["not_checked"]


def test_a_big_answer_is_cut_and_says_by_how_much(plate, monkeypatch):
    from dataclasses import replace

    one = build_report(plate).wells[0]
    wells = tuple(replace(one, well=f"{row}{col:02d}", missing=one.missing or (("F001", "0h"),) * 3)
                  for row in "ABCDEFGH" for col in range(1, 13))
    findings = tuple(Finding("error", f"kind_{n}", "m" * 900, "A01") for n in range(80))
    monkeypatch.setattr(V, "build_report", lambda _folder: DatasetReport(root=plate, wells=wells, findings=findings))
    got = _ask(plate)
    assert (len(got["wells"]["others"]), got["wells"]["left_out"]) == (V.MOST_WELLS, 96 - V.MOST_WELLS)
    assert (len(got["findings"]), got["kinds_left_out"]) == (V.MOST_KINDS, 20) and len(json.dumps(got)) < 100_000


def test_every_kind_the_scan_can_report_has_something_to_do_about_it():
    """Read from the scan's own source, so that a kind added there is noticed here, and one taken away too."""
    made = set()
    for module in ("datasets/validate/validate_compute.py", "datasets/validate/nanowell_relabel.py",
                   "datasets/core/nanowell_tables.py", "datasets/core/track_files.py"):
        for node in ast.walk(parse_source(REPO_ROOT / module)):
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "Finding":
                made |= {k.value.value for k in node.keywords if k.arg == "code"}
                parts = node.args
            elif isinstance(node, ast.Tuple) and len(node.elts) == 3:
                parts = node.elts
            else:
                continue
            if len(parts) > 1 and all(isinstance(p, ast.Constant) for p in parts[:2]) and parts[0].value in V._SEVERITIES:
                made.add(parts[1].value)
    assert len(made) > 40 and made == set(V.WHAT_TO_DO)


# ── what was checked ────────────────────────────────────────────────────────

def test_what_was_not_there_to_check_is_said_as_not_checked(plate):
    got = _ask(plate)
    assert any("there is none" in text for text in got["not_checked"])
    assert not any("nanowell" in text or "tracks" in text for text in got["checked"])
    (plate / "in" / "acquisition.json").write_text("{")
    got = _ask(plate)
    assert any("cannot be used" in text for text in got["not_checked"]) and got["verdict"] == "complete_with_errors"


def test_the_checks_named_follow_what_the_scan_reported(plate):
    def told(*codes):
        return V._looked_at(DatasetReport(root=plate, wells=build_report(plate).wells,
                                          findings=tuple(Finding("info", code, "") for code in codes)))

    checked, not_checked = told()
    assert "The number of Z planes in every TIFF image." in checked and len(not_checked) == 2
    checked, not_checked = told("acquisition_present", "nanowell_present", "tracks_ok", "z_probe_coverage")
    assert [text for text in checked if "acquisition" in text or "nanowell" in text or "tracks" in text][0].startswith("The acq")
    assert len([text for text in checked if "nanowell" in text or "tracks" in text]) == 2
    assert not any("Z planes" in text for text in checked) and "z_probe_coverage" in not_checked[-1]


def test_what_is_no_dataset_is_refused_in_the_apps_words(tmp_path):
    for make, says in ((lambda: None, "not a dataset"),
                       (lambda: [(tmp_path / n).mkdir() for n in ("in", "out")], "No pipeline_info.json")):
        make()
        with pytest.raises(P.Refused, match=says):
            _ask(tmp_path)
    results = tmp_path / "in" / "results"
    results.mkdir()
    (results / "pipeline_info.json").write_text("{}")
    with pytest.raises(P.Refused, match="holds results without their images .* can still be read with open_dataset"):
        _ask(results)
    with pytest.raises(P.Refused, match="not an absolute path"):
        _ask("plate")
