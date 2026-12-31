"""Run-progress fixes (grouping progress when already grouped, well 'pending'
status) and the integer-rounding of the calculated auto-threshold.

Covers three reported issues:
  1) Grouping never showed progress when the inputs were already grouped/zipped
     — the zipper is skipped, so per-well group progress must be recovered from
     the resolved input dir (``iter_well_tokens``).
  2) Wells jumped straight from empty to processing — a grouped/queued well must
     render in a distinct 'pending' colour, separate from the 'processing' amber.
  3) The calculated auto-threshold must be rounded to the nearest integer before
     it is saved.
"""
from __future__ import annotations

import io
import zipfile
from pathlib import Path

import numpy as np
import pytest


# ── 1) iter_well_tokens: the wells a resolved input holds ────────────────────

def test_iter_well_tokens_from_zips(tmp_path):
    from services.input_resolution_service import iter_well_tokens

    # per-well zips; a well folder, a non-well zip and a directory named like
    # an archive are none of them a well the pipeline reads
    (tmp_path / "H12.zip").write_bytes(b"")
    (tmp_path / "A1.zip").write_bytes(b"")          # short form → canonicalises to A01
    (tmp_path / "B02").mkdir()                      # a folder — not read
    (tmp_path / "C03.zip").mkdir()                  # a directory — not an archive
    (tmp_path / "archive.zip").write_bytes(b"")     # not a well — skipped
    (tmp_path / "notes").mkdir()                    # not a well — skipped

    toks = iter_well_tokens(tmp_path)
    assert toks == ["A01", "H12"]                   # canonical + sorted + deduped
    assert iter_well_tokens(tmp_path / "does_not_exist") == []


# ── 2) RunDashboard: grouped == pending (distinct from processing) ────────────


def test_grouped_well_is_pending_not_processing(qapp):
    from analyze.run_dashboard import RunDashboard
    from ui.theme import Colors
    d = RunDashboard()
    d.reset(remote=False, total=3)

    # a grouped (queued) well shows the pending colour, NOT the processing amber
    d.set_well_stage("A01", "group")
    assert d._well_color("A01") == Colors.run_pending
    assert "pending" in d._well_tooltip("A01") or "grouped" in d._well_tooltip("A01")

    # once it starts processing it flips to amber, then blue when processed
    d.set_well_stage("A01", "active")
    assert d._well_color("A01") == Colors.run_processing
    d.set_well_stage("A01", "process")
    assert d._well_color("A01") == Colors.run_on_server

    # an untouched well stays uncoloured (truly empty, distinct from pending)
    assert d._well_color("H12") is None


def test_grouped_well_is_pending_remote(qapp):
    from analyze.run_dashboard import RunDashboard
    from ui.theme import Colors
    d = RunDashboard()
    d.reset(remote=True, total=2)
    d.set_well_stage("A01", "group")
    assert d._well_color("A01") == Colors.run_pending   # queued, not yet uploaded
    d.set_well_stage("A01", "upload")
    # On the remote, waiting its turn — its own colour. This used to be ``warn``,
    # shared with a well actually being computed, so a plate mid-run was one
    # block of amber that said nothing about which wells were being worked on.
    assert d._well_color("A01") == Colors.run_uploaded
    d.set_well_stage("A01", "active")
    assert d._well_color("A01") == Colors.run_processing          # now actually computing


# ── 3) Auto-threshold rounds to the nearest integer before saving ────────────

def _write_tif_bytes(arr: np.ndarray) -> bytes:
    import tifffile
    buf = io.BytesIO()
    tifffile.imwrite(buf, arr.astype(np.float32))
    return buf.getvalue()


def _make_out_zip(path: Path) -> None:
    """A minimal ``*_out.zip`` with one FOV: a 2-label mask + its tophat fluor,
    so the standalone estimator pools a non-trivial cell+bg distribution."""
    schema_stem = "exp_GFP_A01_F001_T01"
    labels = np.zeros((16, 16), np.int32)
    labels[2:6, 2:6] = 1
    labels[10:14, 10:14] = 2
    fluor = np.zeros((16, 16), np.float32)
    fluor[2:6, 2:6] = 137.0        # bright cell
    fluor[10:14, 10:14] = 11.0     # dim cell
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr(f"{schema_stem}_labels.tif", _write_tif_bytes(labels))
        zf.writestr(f"{schema_stem}_tophat.tif", _write_tif_bytes(fluor))


# ── 4) ProgressTracker: incremental markers reach a terminal well state ───────

def test_incremental_progress_markers():
    """Skipped (up-to-date), merged, and new wells must all advance to a
    terminal dashboard state — and the per-well bar must reach total/total —
    on both local and remote runs."""
    from services.pipeline_runner import ProgressTracker

    pt = ProgressTracker()
    pt.parse("Zip mode: 4 well(s) to process, 2 worker(s).")  # well_total = 4

    def kinds(line):
        return pt.parse(line)

    # merged well: starting → FOV sub-progress → done.
    assert ("well_stage", ("A01", "active")) in kinds("Well A01 — starting (pid 9)")
    kinds("Well A01 — merging 2 new FOV(s).")
    assert ("well_fov", ("A01", 0, 2)) in kinds("Well A01 — 2 FOV-group(s)")
    ev = kinds("Well A01 — done.")
    assert ("well_done", (1, 4)) in ev
    assert ("well_stage", ("A01", "process", "analysed")) in ev

    # up-to-date well: no "done." line, but its own marker counts + advances it.
    ev = kinds("Well B02 — up to date (no new FOVs).")
    assert ("well_done", (2, 4)) in ev
    assert ("well_stage", ("B02", "process", "skipped")) in ev

    # new well: ordinary lifecycle.
    kinds("Well C03 — starting (pid 9)")
    assert ("well_done", (3, 4)) in kinds("Well C03 — done.")

    # remote up-to-date marker turns a never-fetched well green (download stage).
    assert ("well_stage", ("D04", "download")) in kinds("[remote] ✓ D04: up to date (local)")


def test_per_well_markers_tolerate_mangled_separator():
    """Remote (UTF-8) per-well markers decoded with a cp1252 Windows locale
    arrive with the em-dash mojibake'd. The Process stage must still track —
    previously it stuck at 0/N while ASCII-only threshold markers reached N/N."""
    from services.pipeline_runner import ProgressTracker

    for sep in ("—", "â€”", "�", "-"):  # em-dash, mojibake, replacement, hyphen
        pt = ProgressTracker()
        pt.parse("Zip mode: 20 well zip(s) detected.")
        ev = pt.parse(f"Well A01 {sep} starting (pid 1)")
        assert ("well_stage", ("A01", "active")) in ev, sep
        ev = pt.parse(f"Well A01 {sep} 3 FOV-group(s)")
        assert any(k == "well_fov" for k, _ in ev), sep
        ev = pt.parse(f"Well A01 {sep} done.")
        assert ("well_done", (1, 20)) in ev, sep
        assert ("well_stage", ("A01", "process", "analysed")) in ev, sep


def test_standalone_auto_threshold_is_rounded_to_integer(tmp_path):
    pytest.importorskip("skimage")
    import logging
    from pipeline.auto_threshold import estimate_thresholds_from_outputs

    _make_out_zip(tmp_path / "A01_out.zip")
    thr = estimate_thresholds_from_outputs(
        tmp_path,
        fluor_channels=["GFP"],
        filename_schema="experiment:channel:well:fov:timepoint",
        filename_sep="_",
        log=logging.getLogger("test"),
        rng_seed=0,
    )
    assert "gfp" in thr
    v = thr["gfp"]
    # the saved value is an integer-valued float (rounded, no fractional part)
    assert v == float(round(v))
    assert v == int(v)


# ── the status line belongs to whoever is current ───────────────────────────

def _progress_host(qapp):
    """The AnalyzeProgressMixin over a real RunDashboard.

    ``AnalyzeProgressMixin`` is a mixin whose host supplies ``_dashboard`` and
    ``_log_line``; the real host is ``AnalyzeTab``. It must be a QObject —
    ``_update_eta`` parents a QTimer to it.
    """
    from PySide6.QtWidgets import QWidget

    from analyze.domain.run_progress import RunProgress
    from analyze.progress import AnalyzeProgressMixin
    from analyze.run_dashboard import RunDashboard

    class _Host(AnalyzeProgressMixin, QWidget):
        def __init__(self):
            super().__init__()
            self._dashboard = RunDashboard()
            self._dashboard.reset(remote=True, total=2)
            self._run_progress = RunProgress(well_total=2)

        def _log_line(self, *_a, **_k):
            return None

    return _Host()


@pytest.mark.parametrize("event,payload", [
    ("well_fov", ("A01", 1, 12)),
    ("well_total", 2),
    ("well_done", (1, 2)),
])
def test_a_compute_event_ends_the_transfer_label(qapp, event, payload):
    """The reported bug: after the upload finished and processing began, the
    status line kept reading ``Transferring… 92%`` for the rest of the run.

    Nothing in the compute phase touched the label — ``remote_xfer`` wrote it
    and only the end of the run cleared it, so it held whatever the last rsync
    tick happened to be. Keyed off the pipeline's own progress rather than off
    rsync reaching exactly 100%, which it need not do.
    """
    host = _progress_host(qapp)
    d = host._dashboard

    d.set_transfer(0.92)
    assert d._status.text() == "Uploading… 92%"

    host._apply_progress_event(event, payload)
    assert d._status.text() == ""
    assert d.transfer() is None


def test_finalizing_survives_the_transfer_clear(qapp):
    """``Finalizing…`` is set by the same branch that clears the transfer, and
    after it — the auto-threshold pass really is what is happening, so it must
    not be swallowed on the way past."""
    host = _progress_host(qapp)
    d = host._dashboard
    d.set_transfer(0.92)
    host._apply_progress_event("well_done", (2, 2))
    assert d._status.text() == "Finalizing…"


def test_a_reset_forgets_the_transfer(qapp):
    """A second run must not start wearing the first run's percentage."""
    from analyze.run_dashboard import RunDashboard

    d = RunDashboard()
    d.reset(remote=True, total=1)
    d.set_transfer(0.5)
    d.reset(remote=True, total=1)
    assert d.transfer() is None
    assert d._status.text() == ""


def test_clearing_an_absent_transfer_leaves_other_status_text_alone(qapp):
    """A compute event arrives on local runs too, where no transfer ever ran.
    Clearing must be a no-op there rather than wiping whatever the status is
    legitimately showing."""
    from analyze.run_dashboard import RunDashboard

    d = RunDashboard()
    d.reset(total=1)
    d.set_status("Running…")
    d.set_transfer(None)
    assert d._status.text() == "Running…"


# ── a scheduler wait counts up instead of reading "Transferring… 100%" ───────

def test_the_wait_replaces_the_stale_transfer_label(qapp):
    """The reported symptom. ``set_transfer(None)`` fires only on a *compute*
    event, and during a queue wait no compute event has happened — so the last
    thing written stayed on screen while the run sat in SLURM's queue."""
    host = _progress_host(qapp)
    host._dashboard.set_transfer(1.0)
    assert host._dashboard.transfer() == 1.0

    host._apply_progress_event("sched", ("waiting", "", "srun -p gpu"))
    assert host._dashboard.transfer() is None
    assert "Waiting for the scheduler" in host._dashboard._status.text()


def test_the_wait_names_the_job_once_the_scheduler_does(qapp):
    host = _progress_host(qapp)
    host._apply_progress_event("sched", ("waiting", "", "srun -p gpu"))
    assert "job" not in host._dashboard._status.text(), "no id exists yet"

    host._apply_progress_event("sched", ("queued", "4812345", ""))
    assert "4812345" in host._dashboard._status.text()


def test_the_wait_counts_up(qapp):
    import time as _time

    host = _progress_host(qapp)
    host._apply_progress_event("sched", ("queued", "4812345", ""))
    host._run_progress.sched_since = _time.monotonic() - 245
    host._render_scheduler()
    assert "4m05s" in host._dashboard._status.text()


def test_a_long_wait_repeats_itself_in_the_log(qapp):
    """With the request in it: an unsatisfiable one is the usual reason a job
    queues indefinitely, and it is not otherwise visible from the app."""
    logged: list[str] = []
    host = _progress_host(qapp)
    host._log_line = lambda text, level="INFO": logged.append(text)

    host._apply_progress_event("sched", ("waiting", "", "srun -p nonesuch"))
    host._apply_progress_event("sched", ("queued", "4812345", ""))
    host._run_progress.sched_since -= 300
    host._run_progress.sched_breadcrumb_at -= 300
    host._render_scheduler()

    assert logged, "a long wait must leave a trace in the log"
    assert "still waiting for the scheduler" in logged[-1]
    assert "4812345" in logged[-1] and "srun -p nonesuch" in logged[-1]


def test_being_granted_stops_the_clock(qapp):
    host = _progress_host(qapp)
    host._apply_progress_event("sched", ("queued", "4812345", ""))
    host._apply_progress_event("sched", ("granted", "4812345", ""))
    assert host._run_progress.sched_since is None
    assert "Allocation granted" in host._dashboard._status.text()


def test_computing_stops_the_clock_and_retracts_the_message(qapp):
    """The backstop, for a launcher that announces nothing on the way out of
    the queue: the pipeline is demonstrably running, so the wait is over."""
    host = _progress_host(qapp)
    host._apply_progress_event("sched", ("queued", "4812345", ""))
    assert host._run_progress.sched_since is not None

    host._apply_progress_event("well_fov", ("A01", 1, 4))
    assert host._run_progress.sched_since is None
    assert host._dashboard._status.text() == ""


def test_the_status_line_is_only_retracted_when_it_is_ours(qapp):
    """Several writers share this line. A scheduler event must not clear one
    that somebody else put there."""
    host = _progress_host(qapp)
    host._dashboard.set_status("Finalizing…")
    host._apply_progress_event("well_done", (2, 2))
    assert host._dashboard._status.text() == "Finalizing…"


# ── a well this run did not compute is recorded as one it did not compute ────

def test_an_uncomputed_well_is_reported_as_such_without_changing_the_plate():
    """Three markers mean "complete"; only one means "this run computed it".

    ``— done.``, ``up to date`` and ``SKIP … output already exists`` all reach
    ``_count_well_done`` and all three must advance the plate, which is why they
    share a counter. Collapsing them for the *journal* too made an incremental
    run that touched 6 of 96 wells record 96 ``analysed``, and the readout then
    said "It recorded 96 finished" — a claim about work that did not happen.

    The plate still hears ``process`` for all three: it paints finished wells
    alike, and ``RunDashboard.set_well_stage`` ignores any stage outside its own
    roster, so a new value there would have stopped those wells being marked
    done — trading a wrong record for a wrong picture.
    """
    from services.pipeline_runner import ProgressTracker

    pt = ProgressTracker()
    pt.parse("Zip mode: 3 well(s) to process, 2 worker(s).")

    computed = pt.parse("Well A01 — done.")
    assert ("well_stage", ("A01", "process", "analysed")) in computed, (
        f"a well the pipeline actually processed was not recorded as "
        f"analysed: {computed}")

    for line, well in (("Well B02 — up to date (no new FOVs).", "B02"),
                       ("SKIP well C03 — output already exists", "C03")):
        ev = pt.parse(line)
        stages = [e for e in ev if e[0] == "well_stage"]
        assert stages == [("well_stage", (well, "process", "skipped"))], (
            f"{well} must advance the plate as \"process\" and carry "
            f"\"skipped\" for the record, in one event: {ev}")


def test_the_journal_records_an_uncomputed_well_as_skipped(tmp_path, monkeypatch):
    """At the boundary: what reaches ``record_well``, not what the tracker returns."""
    import analyze.progress
    from services import run_journal as J
    from services.pipeline_runner import ProgressTracker

    monkeypatch.setattr(J, "index_path", lambda: tmp_path / "idx.json")
    out = tmp_path / "out"
    out.mkdir()
    token = J.open_run(out, input_dir="/in", mode="local", spec={})

    class _Runner:
        last_output_dir = out
        journal_token = token

    class _Dash:
        """Absorbs every dashboard call and remembers the one under test."""

        def __init__(self):
            self.stages: list[tuple[str, str]] = []

        def set_well_stage(self, well, stage):
            self.stages.append((well, stage))

        def __getattr__(self, name):
            return lambda *a, **k: None

    from analyze.domain.run_progress import RunProgress

    class _Mixin(analyze.progress.AnalyzeProgressMixin):
        def __init__(self):
            self._runner = _Runner()
            self._dashboard = _Dash()
            self._run_progress = RunProgress()

    # Driven through the handler the run actually calls, with the events the
    # tracker actually produces (CLAUDE.md §7.6): calling ``_journal_well``
    # directly enters one step past every decision under test.
    m = _Mixin()
    pt = ProgressTracker()
    pt.parse("Zip mode: 2 well(s) to process, 1 worker(s).")
    for line in ("Well A01 — done.",
                 "Well B02 — up to date (no new FOVs)."):
        for kind, payload in pt.parse(line):
            # ``well_done`` drives the ETA, which builds a QTimer parented to
            # its host; that needs a real QObject and says nothing about the
            # record. Everything the record is made of goes through.
            if kind != "well_done":
                m._apply_progress_event(kind, payload)

    assert m._dashboard.stages == [("A01", "process"), ("B02", "process")], (
        f"the plate must paint both wells finished: {m._dashboard.stages}")

    rec = J.read_journal(out)
    assert rec.wells["A01"].state == "analysed"
    assert rec.wells["B02"].state == "skipped"
    assert "up to date" in rec.wells["B02"].reason
    tally = rec.tally()
    assert "1 finished" in tally and "1 skipped" in tally, tally


def test_a_completion_is_one_event_so_nothing_downstream_can_split_it(
        tmp_path, monkeypatch):
    """The plate's word and the record's word arrive together or not at all.

    This replaces a test that measured something the app cannot do. It built
    the tracker's events and pushed them through ``PipelineRunner._enqueue``
    one at a time, on the premise that two events outside ``_CONTROL_KINDS``
    are dropped independently on a full queue — so losing only the second
    journals ``analysed`` for a well nothing computed. Measured, no such path
    exists: ``ProgressTracker.parse`` is called in exactly one place
    (``AnalyzeTab._poll_log``), on the GUI thread, and every event it returns
    except ``line`` and ``workers`` is applied inline rather than re-queued.
    Nothing enqueues a ``well_stage``. The queue's drop unit is the whole
    ``("line", …)`` the events are derived from, which loses both facts
    together — so the old two-event shape was already atomic, and the guard
    written for it failed on the base branch only because it drove a sequence
    the app never performs (CLAUDE.md §7.1 #3, §7.7 #1).

    What is worth guarding is the property the one-event shape actually has:
    a completion is a single message, so no consumer — present or future —
    can act on half of it. Two facts in one tuple cannot be separated by any
    transport, which is the durable version of what the old test was reaching
    for.
    """
    from services.pipeline_runner import ProgressTracker

    pt = ProgressTracker()
    pt.parse("Zip mode: 3 well(s) to process, 1 worker(s).")

    for line, expected in (
            ("Well A01 — done.", "analysed"),
            ("Well B02 — up to date (no new FOVs).", "skipped"),
            ("SKIP well C03 — output already exists", "skipped")):
        events = pt.parse(line)
        bearing = [p for k, p in events
                   if k == "well_stage" and len(p) > 2]
        assert len(bearing) == 1, (
            f"{line!r} produced {len(bearing)} record-bearing events; a "
            f"completion split across more than one can be half-delivered: "
            f"{events}")
        assert bearing[0][2] == expected, bearing


def test_a_full_queue_waits_for_a_well_s_terminal_line_rather_than_dropping_it(tmp_path, monkeypatch):
    """The real drop unit, driven the way ``_poll_log`` drives it.

    This test used to assert the defect: with no slot free, the well's
    "up to date" line was dropped, and the record said nothing about the well
    — the plate never heard it finished either, and it stayed "processing"
    for the rest of the run (tracker C11). A line the run's state is derived
    from now waits for room instead, so with the queue full the writer blocks
    until the reader drains, and the record says ``skipped`` either way. The
    assertion is on the record on disk (§7.4 #1).
    """
    import threading
    import analyze.progress
    from services import run_journal as J
    from services.pipeline_runner import (PipelineRunner, ProgressTracker,
                                          RunEventQueue)

    monkeypatch.setattr(J, "index_path", lambda: tmp_path / "idx.json")

    class _Dash:
        def __getattr__(self, name):
            return lambda *a, **k: None

    def _drain_and_apply(out, token, survivors):
        """What ``AnalyzeTab._poll_log`` does, minus the widgets."""
        class _Runner:
            last_output_dir = out
            journal_token = token

        from analyze.domain.run_progress import RunProgress

        class _Mixin(analyze.progress.AnalyzeProgressMixin):
            def __init__(self):
                self._runner = _Runner()
                self._dashboard = _Dash()
                self._run_progress = RunProgress()

        m = _Mixin()
        tracker = ProgressTracker()
        tracker.parse("Zip mode: 1 well(s) to process, 1 worker(s).")
        for kind, payload in survivors:
            if kind != "line":
                continue
            for ev_kind, ev_payload in tracker.parse(payload):
                # ``well_done`` drives the ETA, which parents a QTimer to its
                # host and needs a real QObject; it says nothing about the
                # record.
                if ev_kind != "well_done":
                    m._apply_progress_event(ev_kind, ev_payload)

    line = ("line", "Well B02 — up to date (no new FOVs).\n")
    for free, expected in ((0, "skipped"), (1, "skipped")):
        out = tmp_path / f"out{free}"
        out.mkdir()
        token = J.open_run(out, input_dir="/in", mode="local", spec={})

        runner = PipelineRunner()
        runner.log_q = RunEventQueue(maxsize=2)
        for i in range(runner.log_q.maxsize - free):
            runner.log_q.put_nowait(("line", f"filler {i}\n"))
        writer = threading.Thread(target=runner._enqueue, args=(line,), daemon=True)
        writer.start()
        writer.join(0.3)
        assert writer.is_alive() == (free == 0), "a full queue must make the writer wait, not drop the line"

        survivors = []
        while writer.is_alive() or not runner.log_q.empty():
            try:
                survivors.append(runner.log_q.get(timeout=1.0))
            except Exception:
                break
        writer.join(1.0)
        _drain_and_apply(out, token, survivors)

        state = J.read_journal(out).wells.get("B02")
        state = None if state is None else state.state
        assert state == expected, (
            f"with {free} free slot(s) the record says {state!r}, expected "
            f"{expected!r}; survivors were {survivors}")
