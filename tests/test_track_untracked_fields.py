"""A field of a tracked well that was not tracked is said once, in words that are not a partial well's (row K15).

The step's record holds each field's status. The launcher reads it after the step and logs one line for each field that
is ``skipped`` or ``failed`` (``tracking_launch.UNTRACKED_FIELD_LINE``); the run's summary lists them in a block of its own,
beside the PARTIAL block and not in it. A well that lost a field to tracking is not a partial well: its CSV and out.zip are
whole, ``--incremental`` would track nothing more, and the exit code is not the one of a run that lost data.
"""

from __future__ import annotations

import logging
from pathlib import Path

import pytest

import pipeline.tracking_launch as tl
import process_microscopy as pm
from pipeline import track_tables as tt
from services import pipeline_runner as pr
from services.remote_batch_ledger import _RE_PARTIAL, BatchLedger
from tests.test_track_launch import launch, make_stub
from tests.test_track_tables import _FILE_CELLS, _FILE_FIELDS, written

REASON = "too large to track: the field needs 9 MB"
LINE = f"Well A1: field 002 not tracked ({REASON})."
FAILED_LINE = "Well A1: field 003 not tracked (RuntimeError: linker blew up)."


@pytest.fixture(autouse=True)
def _a_node_local_folder_of_its_own(tmp_path, monkeypatch):
    monkeypatch.setattr(tl, "_node_local_folder", lambda: tmp_path / "node-local")
    (tmp_path / "node-local").mkdir()


def _mixed_record(tmp_path, well="A01"):
    fields = {
        "001": _FILE_FIELDS["001"],
        "002": tt.untracked_field("skipped", REASON),
        "003": tt.untracked_field("failed", "RuntimeError: linker blew up\nTraceback (most recent call last):\n  boom"),
    }
    written(tmp_path / "out", well=well, rows=[c for c in _FILE_CELLS if c[0] == "001"], fields=fields)
    return tmp_path / "out"


def test_the_launcher_says_each_field_that_was_not_tracked_in_one_line(tmp_path, caplog):
    stub = make_stub(tmp_path, write="mixed")
    with caplog.at_level(logging.INFO):
        assert launch(tmp_path, stub) == "tracked"
    said = [r.getMessage() for r in caplog.records if "not tracked" in r.getMessage()]
    assert said == [LINE, FAILED_LINE]           # the traceback of the failed field is not in the line
    assert all(r.levelno == logging.WARNING for r in caplog.records if "not tracked" in r.getMessage())


def test_a_well_whose_fields_were_all_tracked_says_nothing_of_fields(tmp_path, caplog):
    with caplog.at_level(logging.INFO):
        assert launch(tmp_path, make_stub(tmp_path)) == "tracked"
    assert not [r for r in caplog.records if "field" in r.getMessage() and "not tracked" in r.getMessage()]


def test_the_line_is_not_a_partial_well_to_the_batch_ledger_or_the_runner(tmp_path):
    """``Well A01 — PARTIAL`` once named the well as one that lost FOV-groups, so a remote batch that failed listed it, and
    the run plate painted it partial. Neither reading may match the line, whatever the reason says."""
    for reason in (REASON, "the PARTIAL tile — PARTIAL: 1 of 2 FOV-group(s)"):
        line = tl.UNTRACKED_FIELD_LINE % ("A01", "1", reason)
        assert not _RE_PARTIAL.search(line), line
        ledger = BatchLedger()
        ledger.observe(line)
        assert ledger.partial(["A01"]) == []
        assert not any(pattern.search(line) for pattern, _why in pr._PARTIAL_MARKERS), line
    # and the ledger does see a real partial line, so the checks above could have failed
    real = BatchLedger()
    real.observe("Well A01 — PARTIAL: 1 of 2 FOV-group(s) FAILED (f1).")
    assert real.partial(["A01"]) == ["A01"]


def test_the_runner_reads_the_line_as_no_event_and_keeps_it_under_a_full_queue():
    assert pr.ProgressTracker().parse("2026-05-27 10:30:45  WARNING   " + LINE) == []
    assert pr.carries_state(LINE)


def test_the_summary_lists_the_fields_not_tracked_beside_the_partial_block_and_does_not_change_the_exit(
        tmp_path, monkeypatch, caplog):
    from tests.test_well_worker_pool import _FakeFuture, _patch

    out = _mixed_record(tmp_path)
    _patch(monkeypatch)
    monkeypatch.setattr(pm, "_report_worker_failure", lambda well, out_dir, exc: None)

    def submit_task(executor, well, path):
        return _FakeFuture(([{"nuc": 1}], []))        # the well's measurements are whole: no failed FOV-group

    def run(shared):
        with caplog.at_level(logging.INFO):
            return pm._run_well_worker_pool(
                items=[("A01", Path("a01")), ("A02", Path("a02"))], output_dir=out, workers=1, force=False,
                incremental=False, force_cpu=False, threads_per_worker=0, shared_kwargs_template=shared,
                mode_label="Test", stale_sweep=lambda o: None, output_exists=lambda w: False, submit_task=submit_task)

    caplog.clear()
    assert run({"_track": {"mode": "greedy"}}) == []          # not affected: the run does not exit non-zero for it
    texts = [r.getMessage() for r in caplog.records]
    block = texts.index("Wells with fields not tracked (their measurements are complete; each field's reason is in brackets):")
    assert texts[block + 1:block + 3] == [f"  Well A01: field 002 not tracked ({REASON}).",
                                          "  Well A01: field 003 not tracked (RuntimeError: linker blew up)."]
    assert not any("PARTIAL" in t for t in texts)
    # a run that does not track says nothing of tracking, whatever earlier records lie in the folder
    caplog.clear()
    assert run({}) == []
    assert not any("not tracked" in r.getMessage() for r in caplog.records)


def test_the_summary_also_lists_a_field_an_earlier_run_left_untracked(tmp_path, monkeypatch, caplog):
    """An ``--incremental`` run that processes only A02 still lists A01's untracked fields: they are untracked in the
    dataset the user holds, and a summary of only this run's wells would read as though the dataset were fully tracked."""
    from tests.test_well_worker_pool import _FakeFuture, _patch

    out = _mixed_record(tmp_path, well="A01")                     # a record written by an earlier run; A01 is not run now
    _patch(monkeypatch)
    monkeypatch.setattr(pm, "_report_worker_failure", lambda well, out_dir, exc: None)
    with caplog.at_level(logging.INFO):
        pm._run_well_worker_pool(
            items=[("A02", Path("a02"))], output_dir=out, workers=1, force=False,
            incremental=True, force_cpu=False, threads_per_worker=0, shared_kwargs_template={"_track": {"mode": "greedy"}},
            mode_label="Test", stale_sweep=lambda o: None, output_exists=lambda w: False,
            submit_task=lambda executor, well, path: _FakeFuture(([{"nuc": 1}], [])))
    texts = [r.getMessage() for r in caplog.records]
    assert f"  Well A01: field 002 not tracked ({REASON})." in texts
    assert "  Well A01: field 003 not tracked (RuntimeError: linker blew up)." in texts


def test_the_lines_are_read_from_the_records_for_the_wells_asked(tmp_path):
    out = _mixed_record(tmp_path, well="A01")
    assert tl.untracked_field_lines(out) == [LINE.replace("A1", "A01"), FAILED_LINE.replace("A1", "A01")]
    assert tl.untracked_field_lines(out, {"B02"}) == []
    assert tl.untracked_field_lines(tmp_path / "nowhere") == []
    (out / "tracks" / "A01_record.json").write_text("not json")
    assert tl.untracked_field_lines(out) == []
