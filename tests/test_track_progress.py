"""Tracking progress (tracker row D4): the two lines the step prints, the parser's events, the dashboard's Tracking
row and a well's hover text, and the form handing the run's ``track`` option to the dashboard.

These assert what reached state (a parsed event, the rail's keys and counts, the hover text, the dashboard the real
form reset), so they are behaviour and are not in ``UI_LANE_FILES``.
"""

from __future__ import annotations

import dataclasses
import logging
import sys

import pytest

pytest.importorskip("PySide6")

from pipeline.tracking import PROGRESS_DONE, PROGRESS_FIELD  # noqa: E402
from services.pipeline_runner import ProgressTracker, classify_log_line  # noqa: E402
from tests._analyze_tab import tab  # noqa: E402, F401

#: The pipeline's own line format (``process_microscopy.py``'s ``logging.basicConfig``).
_PIPELINE_FORMAT = "%(asctime)s  %(levelname)-8s  %(message)s"


def _as_the_pipeline_logs(message: str, level: int = logging.INFO) -> str:
    record = logging.LogRecord("pipeline.tracking_launch", level, __file__, 1, "%s", (message,), None)
    return logging.Formatter(_PIPELINE_FORMAT).format(record)


# ── the parser ──────────────────────────────────────────────────────────────

def test_a_field_line_is_the_track_stage_and_the_field_in_progress():
    assert ProgressTracker().parse(PROGRESS_FIELD.format(well="B03", i=2, n=5)) == [
        ("stage", "track"), ("well_track", ("B03", 2, 5))]


def test_a_well_line_with_tracked_fields_settles_the_well_under_tracking():
    assert ProgressTracker().parse(PROGRESS_DONE.format(well="B03", k=5, n=5)) == [("well_stage", ("B03", "track"))]
    assert ProgressTracker().parse(PROGRESS_DONE.format(well="B03", k=1, n=5)) == [("well_stage", ("B03", "track"))]


def test_a_well_line_with_no_tracked_field_never_counts_the_well_and_says_none_were_tracked():
    events = ProgressTracker().parse(PROGRESS_DONE.format(well="B03", k=0, n=5))
    assert events == [("well_untracked", ("B03", 5))]
    assert not any(kind == "well_stage" for kind, _payload in events)


def test_the_lines_survive_the_pipeline_s_prefix_and_classify_as_info():
    field = _as_the_pipeline_logs(PROGRESS_FIELD.format(well="B03", i=1, n=5) + " (errors/failed/x.tif)")
    assert "INFO" in field and "errors/failed/x.tif" in field
    assert classify_log_line(field) == "INFO"
    assert ProgressTracker().parse(field) == [("stage", "track"), ("well_track", ("B03", 1, 5))]
    done = _as_the_pipeline_logs(PROGRESS_DONE.format(well="B03", k=4, n=5))
    assert classify_log_line(done) == "INFO"
    assert ProgressTracker().parse(done) == [("well_stage", ("B03", "track"))]


def test_an_unpadded_well_label_is_named_as_printed():
    assert ProgressTracker().parse(PROGRESS_FIELD.format(well="A1", i=1, n=1))[1] == ("well_track", ("A1", 1, 1))
    assert ProgressTracker().parse(PROGRESS_DONE.format(well="A1", k=1, n=1)) == [("well_stage", ("A1", "track"))]


def test_the_well_line_is_a_state_a_full_queue_never_drops():
    from services.pipeline_runner import _STATE_PATTERNS

    done = PROGRESS_DONE.format(well="B03", k=4, n=5)
    field = PROGRESS_FIELD.format(well="B03", i=1, n=5)
    assert any(p.search(done) for p in _STATE_PATTERNS)
    assert not any(p.search(field) for p in _STATE_PATTERNS)


# ── the dashboard ───────────────────────────────────────────────────────────

def _dashboard():
    from widgets.run_dashboard import RunDashboard

    return RunDashboard()


def test_a_tracking_run_has_a_tracking_row_after_process_and_one_without_has_none(qapp):
    d = _dashboard()
    d.reset(remote=True, total=4, tracking=True)
    assert list(d._rail) == ["group", "upload", "process", "track", "threshold", "download"]
    assert d._rail["track"].name.text() == "Tracking"
    d.reset(remote=True, total=4)
    assert list(d._rail) == ["group", "upload", "process", "threshold", "download"]
    d.reset(remote=False, total=4, tracking=True)
    assert list(d._rail) == ["group", "process", "track", "threshold"]


def test_a_well_reaching_track_counts_under_tracking_and_leaves_its_dial_alone(qapp):
    d = _dashboard()
    d.reset(remote=True, total=4, tracking=True)
    d.set_well_stage("A01", "active")
    d.set_well_fov("A01", 3, 12)
    before = d._plate._grid._fractions[(0, 0)]
    assert before == pytest.approx(0.25)
    d.set_well_stage("A01", "track")
    assert d.stage_progress("track") == (1, 4)
    assert d.stage_progress("process") == (0, 4)
    assert d._plate._grid._fractions[(0, 0)] == pytest.approx(before)
    assert d._rail["track"].count.text() == "1/4"


def test_track_then_done_counts_the_well_once_under_each_and_not_active(qapp):
    d = _dashboard()
    d.reset(remote=True, total=4, tracking=True)
    d.set_well_stage("A01", "active")
    d.set_well_stage("A01", "track")
    assert "A01" not in d._active
    tracker = ProgressTracker()
    tracker.parse("Zip mode: 4 well(s) to process, 1 worker(s).")
    for kind, payload in tracker.parse("Well A01 — done."):
        if kind == "well_stage":
            d.set_well_stage(payload[0], payload[1])
    assert d.stage_progress("track") == (1, 4)
    assert d.stage_progress("process") == (1, 4)
    assert "A01" not in d._active


def test_the_hover_text_names_the_field_until_the_track_stage_arrives(qapp):
    d = _dashboard()
    d.reset(remote=True, total=2, tracking=True)
    d.set_well_stage("A01", "active")
    d.set_well_fov("A01", 12, 12)
    d.set_well_tracking("A01", 2, 5)
    assert "tracking field 2/5" in d._well_tooltip("A01")
    assert "tracking field" not in d._well_tooltip("B02")
    d.set_well_stage("A01", "track")
    assert "tracking field" not in d._well_tooltip("A01")


def test_reset_forgets_the_field_in_progress(qapp):
    d = _dashboard()
    d.reset(remote=True, total=2, tracking=True)
    d.set_well_tracking("A01", 2, 5)
    d.reset(remote=True, total=2, tracking=True)
    assert "tracking field" not in d._well_tooltip("A01")


# ── the form ────────────────────────────────────────────────────────────────

def _run_with(tab, monkeypatch, tmp_path, **opts):
    started: list[dict] = []
    monkeypatch.setattr(tab._runner, "start", lambda _pipeline, o, **_kw: started.append(dict(o)))
    # A tracked run on this computer is refused without a Python to link with; any file passes that first look.
    monkeypatch.setattr(tab, "_local_tracking_python", lambda: sys.executable)
    raw = tmp_path / "plate"
    raw.mkdir(exist_ok=True)
    (raw / "Exp1_DAPI_A01_f01_t01.tif").write_bytes(b"")
    tab._input_edit.setText(str(raw))
    tab._schema_picker.setSeparator("_")
    tab._schema_picker.setSchema("experiment:channel:well:fov:timepoint")
    tab._nuclear_token_edit.setText("DAPI")
    spec = tab._collect_run_spec()
    spec = dataclasses.replace(spec, opts={**spec.opts, **opts})
    assert tab.start_run(spec) is None
    assert started, "the run never reached the runner"
    return list(tab._dashboard._rail)


def test_a_run_spec_with_track_gives_the_dashboard_a_tracking_row(tab, monkeypatch, tmp_path):
    assert _run_with(tab, monkeypatch, tmp_path, track="greedy") == ["group", "process", "track", "threshold"]


def test_a_run_spec_without_track_or_with_a_blank_one_gives_it_none(tab, monkeypatch, tmp_path):
    assert _run_with(tab, monkeypatch, tmp_path) == ["group", "process", "threshold"]
    tab._runner._busy = False
    assert _run_with(tab, monkeypatch, tmp_path, track="  ") == ["group", "process", "threshold"]


def test_the_form_applies_a_well_track_event_to_the_dashboard(tab):
    tab._dashboard.reset(tracking=True, total=2)
    tab._apply_progress_event("well_track", ("A01", 3, 7))
    assert "tracking field 3/7" in tab._dashboard._well_tooltip("A01")


def test_a_tracking_tick_is_the_run_computing_so_it_retracts_the_transfer_label(tab):
    tab._dashboard.reset(tracking=True, total=2)
    tab._dashboard.set_transfer(0.92, "up")
    assert tab._dashboard.transfer() == pytest.approx(0.92)
    tab._apply_progress_event("well_track", ("A01", 1, 7))
    assert tab._dashboard.transfer() is None


# ── a well whose tracking found nothing, or whose step died, stops saying "tracking field" ──────────

def _hover_after(qapp, *events):
    d = _dashboard()
    d.reset(remote=True, total=2, tracking=True)
    d.set_well_stage("A01", "active")
    d.set_well_fov("A01", 12, 12)
    for kind, payload in events:
        if kind == "well_track":
            d.set_well_tracking(*payload)
        elif kind == "well_untracked":
            d.set_well_not_tracked(*payload)
        else:
            d.set_well_stage(*payload)
    return d._well_tooltip("A01")


def test_a_well_with_no_tracked_field_says_so_in_its_hover_text_and_not_that_it_is_tracking(qapp):
    last_field = ProgressTracker().parse(PROGRESS_FIELD.format(well="A01", i=5, n=5))[1]
    none = ProgressTracker().parse(PROGRESS_DONE.format(well="A01", k=0, n=5))[0]
    tip = _hover_after(qapp, last_field, none, ("well_stage", ("A01", "process")), ("well_stage", ("A01", "download")))
    assert tip == "A01: fetched locally — not tracked (0 of 5 fields)"


def test_a_step_that_dies_mid_well_leaves_no_tracking_field_once_the_well_is_over(qapp):
    assert _hover_after(qapp, ("well_track", ("A01", 3, 5)), ("well_stage", ("A01", "process"))) == "A01: processed"
    assert _hover_after(qapp, ("well_track", ("A01", 3, 5)), ("well_stage", ("A01", "error"))) == "A01: failed"


def test_the_form_applies_a_well_untracked_event_to_the_dashboard(tab):
    tab._dashboard.reset(tracking=True, total=2)
    tab._apply_progress_event("well_untracked", ("A01", 7))
    assert tab._dashboard._well_tooltip("A01").endswith("not tracked (0 of 7 fields)")
