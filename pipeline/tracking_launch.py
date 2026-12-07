"""Start the tracking step for one finished well, and say what became of it.

``process_microscopy.process_well_zip_task`` calls :func:`track_finished_well` once a well's CSV and
``<well>_out.zip`` are written and before the well is sealed. The step itself is ``python -m pipeline.tracking``
(:mod:`pipeline.tracking`), run in **its own process** under the interpreter ``options["python"]`` names, because the
environment that segmented the plate need not be one that can import Trackastra (a StarDist run's TensorFlow pins
``typing-extensions`` below what Trackastra needs). So this module is only a launcher: it imports neither Torch,
Trackastra, pandas nor :mod:`pipeline.track_tables`, and it imports ``subprocess`` (which on POSIX imports ``fcntl``)
only once a well is actually to be tracked, so a run without tracking pays for none of it.

What it returns is a status the caller acts on, never an exception: tracking is an add-on to a measurement that is
already complete, so nothing that goes wrong here may stop the well being sealed.

``"off"``
    No options: tracking was not asked for. Nothing was touched.
``"tracked"``
    The step exited 0 and left a record that parses as a JSON object. Per-field statuses inside it may still be
    ``skipped`` or ``failed``; Review reports those.
``"skipped"``
    The step exited 3 (Trackastra or its weights are unavailable, and it has written a record whose every field is
    ``skipped``), or there is no interpreter to run it with (``options["python"]`` is empty or not a file), in which
    case nothing is spawned and the launcher writes the not-tracked record itself.
``"failed"``
    The step could not be started, exited with any other code, or left no record. The well's four tracking files are
    removed and replaced by a record of the launcher's own (:func:`write_not_tracked_record`) saying so, so a
    record that is there after a failure is never an earlier run's.
``"suspended"``
    The run was asked to suspend while the well waited for its turn or was being tracked (or the step ended while
    that request stood). The step is stopped, the well's tracking files are removed, and the caller must not seal
    the well: a resumed run then reports it as left part way and runs it again.
"""

from __future__ import annotations

import glob
import json
import logging
import os
import threading
from collections import deque
from pathlib import Path

from pipeline import suspend
from pipeline.file_lock import exclusive_file_lock
from util.aw_safe import swallowed

__all__ = ["CODE_DIR", "remove_well_files", "TRACKING_BLOCK", "TRACKING_BLOCK_FORMAT_VERSION", "carry_tracking_block",
           "carry_tracking_block_into", "read_tracking_block", "set_tracking_block", "track_file_names",
           "track_finished_well", "tracking_block", "tracking_block_from_options", "write_not_tracked_record"]

#: The key of ``pipeline_info.json`` that says what a tracked run asked for (row C11). It is the run's block and not
#: the user's, so it is not in ``pipeline.sidecar.USER_SIDE_BLOCKS``.
TRACKING_BLOCK = "tracking"
TRACKING_BLOCK_FORMAT_VERSION = 1

#: The folder that holds ``process_microscopy.py`` and the ``pipeline`` package. It is the working directory and the
#: head of ``PYTHONPATH`` for the step, which is what makes ``-m pipeline.tracking`` importable on a host where the
#: pipeline itself was started by path.
CODE_DIR = Path(__file__).resolve().parent.parent

#: How much of the step's output a failure carries into the record's reason, and how long each line may be.
TAIL_LINES = 20
LINE_CHARS = 300

#: The exit code the step uses for "Trackastra or its weights are not available here" (row B8).
EXIT_UNAVAILABLE = 3

#: ``record_path`` of :mod:`pipeline.track_tables` writes its record in this format; the launcher's own record
#: carries the same number. ``tests/test_track_launch.py`` holds the two equal, because importing the constant would
#: import pandas.
RECORD_FORMAT_VERSION = 1

#: Why a well is not tracked when the host has no tracking interpreter (row D2).
NOT_READY_REASON = "the tracking environment is not ready on this host (run Bootstrap)"

#: The lock file in the output folder that makes the step run for one well at a time (row D3).
TRACKING_LOCK_NAME = ".aw_tracking.lock"

_warned_unavailable = False


def track_file_names(well: str) -> tuple[str, str, str, str]:
    """The names of a well's links, tracks, exchange and record files, in that order (the record last).

    Spelled out rather than taken from :mod:`pipeline.track_tables`, which imports pandas;
    ``tests/test_track_launch.py`` holds each equal to that module's own path function.
    """
    return (f"{well}_links.csv.gz", f"{well}_tracks.csv.gz", f"{well}_exchange.zip", f"{well}_record.json")


def remove_well_files(tracks_dir: Path, well: str) -> None:
    """Remove the well's four tracking files, by exact name, and every staging file of each.

    A staging name cannot be computed here, because it carries the pid of the process that wrote it, which was the
    step: `util.zip_write.staging_path` gives `__aw_tmp_<name>.pid<N>` and `util.json_write` gives
    `__aw_tmp_<name>.<random>.tmp`. The whole file name is in the pattern, so A1's cannot match A10's; never glob on
    the well label alone.
    """
    tracks_dir = Path(tracks_dir)
    for name in track_file_names(well):
        (tracks_dir / name).unlink(missing_ok=True)
        for staging in tracks_dir.glob("__aw_tmp_" + glob.escape(name) + ".*"):
            staging.unlink(missing_ok=True)


def write_not_tracked_record(tracks_dir: Path, well: str, *, status: str, reason: str) -> None:
    """Remove the well's four tracking files, then write a record that says the well was not tracked and why.

    The launcher cannot write the step's own record: it never opens the archives, so it knows no field and no
    timepoint, and it may not import the record builder. ``not_tracked`` is an optional top-level key that only
    this function writes; every reader treats a record that has it as a well with no tracks and that reason.
    """
    from util.json_write import write_json_atomic

    tracks_dir = Path(tracks_dir)
    tracks_dir.mkdir(parents=True, exist_ok=True)
    remove_well_files(tracks_dir, well)
    record = {"format_version": RECORD_FORMAT_VERSION, "well": well, "timepoints": [], "provenance": {},
              "parameters": {}, "columns": {}, "fields": {}, "not_tracked": {"status": status, "reason": reason}}
    write_json_atomic(tracks_dir / track_file_names(well)[3], record)


def _step_argv(*, well: str, in_zip: Path, out_zip: Path, tracks_dir: Path, options: dict) -> list[str]:
    """The step's argument list, in the order row B8 defines the flags; ``--device`` is left at its default."""
    argv = [options["python"], "-m", "pipeline.tracking",
            "--in_zip", str(in_zip), "--out_zip", str(out_zip),
            "--tracks_dir", str(tracks_dir), "--well", well,
            "--filename_schema", options["schema"],
            "--filename_sep", options["sep"],
            "--nuclear_token", options["nuclear_token"],
            "--mode", options["mode"], "--model", options["model"]]
    if not options["drift"]:
        argv.append("--no_drift")
    if options["interval_min"] is not None:
        argv += ["--interval_min", repr(options["interval_min"])]
    return argv


def _step_env() -> dict[str, str]:
    env = dict(os.environ)
    existing = env.get("PYTHONPATH")
    env["PYTHONPATH"] = str(CODE_DIR) + (os.pathsep + existing if existing else "")
    env["PYTHONUNBUFFERED"] = "1"
    return env


#: How often a running step is checked for a suspend request, and how long it is given to leave after SIGTERM.
POLL_S = 1.0
TERMINATE_GRACE_S = 10.0


def _stop(proc) -> None:
    """End the step: ``terminate``, a grace period, then ``kill``."""
    import subprocess

    proc.terminate()
    try:
        proc.wait(timeout=TERMINATE_GRACE_S)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()


def _run_step(argv: list[str], log: logging.Logger) -> tuple[int, list[str], bool]:
    """Run the step to its end, passing each output line to *log* and keeping the last few.

    Returns ``(exit code, tail, suspended)``. *suspended* is true when the run was asked to suspend while the step
    was running (the step is then stopped) or when the step ended while that request stood, whatever its exit code:
    a well whose tracking was cut off, or may have been, is never sealed (row D3). Raises ``OSError`` when the
    process cannot be started.
    """
    import subprocess

    tail: deque[str] = deque(maxlen=TAIL_LINES)
    proc = subprocess.Popen(argv, cwd=CODE_DIR, env=_step_env(), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, encoding="utf-8", errors="replace")

    def _read() -> None:
        for raw in proc.stdout:
            line = raw.rstrip("\r\n")
            log.info("%s", line)
            tail.append(line[:LINE_CHARS])

    reader = threading.Thread(target=_read, name="tracking-output", daemon=True)
    reader.start()
    cut_off = False
    while True:
        try:
            code = proc.wait(timeout=POLL_S)
            break
        except subprocess.TimeoutExpired:
            if suspend.is_suspended():
                cut_off = True
                _stop(proc)
                code = proc.returncode
                break
    reader.join(timeout=TERMINATE_GRACE_S)      # a grandchild that kept the pipe open must not hold the worker
    return code, list(tail), cut_off or suspend.is_suspended()


def _record_is_an_object(path: Path) -> bool:
    try:
        return isinstance(json.loads(path.read_text(encoding="utf-8")), dict)
    except (OSError, ValueError):
        return False


def _fail(well: str, tracks_dir: Path, reason: str, last_line: str, log: logging.Logger) -> str:
    try:
        write_not_tracked_record(tracks_dir, well, status="failed", reason=reason)
    except Exception:
        swallowed(f"writing the not-tracked record of well {well}", level=logging.WARNING, logger=log)
    log.warning("Well %s: tracking failed (%s). Measurements are complete.", well, last_line)
    return "failed"


def _skip(well: str, tracks_dir: Path, last_line: str, log: logging.Logger) -> str:
    global _warned_unavailable
    if not _warned_unavailable:
        _warned_unavailable = True
        log.warning("Tracking is not available on this host: wells are measured and not tracked. "
                    "Run Bootstrap from Analyze, Remotes.")
    log.info("Well %s: not tracked (%s).", well, last_line or "the tracking environment is not ready")
    return "skipped"


def track_finished_well(*, well: str, in_zip: Path, out_zip: Path, output_dir: Path, options: dict | None,
                        log: logging.Logger) -> str:
    """Track one finished well in a subprocess and return its status (see the module docstring). Never raises."""
    if options is None:
        return "off"
    tracks_dir = Path(output_dir) / "tracks"
    last_line = ""
    try:
        python = str(options.get("python") or "")
        if not python or not Path(python).is_file():
            # The host's tracking environment is not ready (row D2's rule): nothing is spawned, the well is measured
            # and marked not tracked.
            write_not_tracked_record(tracks_dir, well, status="skipped", reason=NOT_READY_REASON)
            return _skip(well, tracks_dir, "", log)
        argv = _step_argv(well=well, in_zip=in_zip, out_zip=out_zip, tracks_dir=tracks_dir, options=options)
        # The caller's own GPU release runs in a `finally` after tracking, so this worker's Torch cache would
        # otherwise sit on the GPU beside the linker.
        from pipeline.nanowell_parallel import release_cellpose_gpu_cache

        release_cellpose_gpu_cache()
        Path(output_dir).mkdir(parents=True, exist_ok=True)      # the lock file lives in it
        lock = exclusive_file_lock(Path(output_dir) / TRACKING_LOCK_NAME, give_up=lambda: suspend.is_suspended())
        with lock:
            if not lock.held:
                return "suspended"          # the run was asked to stop while this well waited for its turn
            try:
                code, tail, suspended = _run_step(argv, log)
            except OSError as exc:
                return _fail(well, tracks_dir, str(exc), str(exc), log)
        if suspended:
            # Suspension is decided before failure. The step's files may be half written, and a record that is not
            # there cannot be mistaken for a finished well's, so none is kept; the caller leaves the well unsealed.
            remove_well_files(tracks_dir, well)
            log.info("Well %s: tracking stopped by a suspend; the well will be processed again on resume.", well)
            return "suspended"
        last_line = tail[-1] if tail else ""
        record = tracks_dir / track_file_names(well)[3]
        if code in (0, EXIT_UNAVAILABLE) and _record_is_an_object(record):
            return "tracked" if code == 0 else _skip(well, tracks_dir, last_line, log)
        if code in (0, EXIT_UNAVAILABLE):
            reason = f"exit code {code}: the step left no record (<well>_record.json) that reads as a JSON object"
        else:
            reason = f"exit code {code}: " + " | ".join(tail)
        return _fail(well, tracks_dir, reason, last_line, log)
    except Exception as exc:        # the launcher must never stop a measured well being sealed
        text = f"{type(exc).__name__}: {exc}"
        return _fail(well, tracks_dir, text, text, log)


# ---------------------------------------------------------------------------
# The ``tracking`` block of pipeline_info.json (row C11)
# ---------------------------------------------------------------------------
# Here and not in ``pipeline.track_tables``, because ``process_microscopy`` imports these and must not import pandas.


def tracking_block(*, mode: str, model: str, drift_correction: bool, frame_interval_min: float | None) -> dict:
    """What a run asked of tracking, under the key names of a record's ``provenance``.

    It states the request. What became of each well is that well's record, which can differ (a well can be skipped
    or failed).
    """
    return {"format_version": TRACKING_BLOCK_FORMAT_VERSION, "mode": mode, "model": model,
            "drift_correction": drift_correction, "frame_interval_min": frame_interval_min}


def tracking_block_from_options(options: dict | None) -> dict | None:
    """The block for the options ``pipeline.cli_args.tracking_options_from_args`` returned; ``None`` when off."""
    if options is None:
        return None
    return tracking_block(mode=options["mode"], model=options["model"], drift_correction=bool(options["drift"]),
                          frame_interval_min=options["interval_min"])


def _holds_a_record(tracks_dir: Path) -> bool:
    try:
        return next(Path(tracks_dir).glob("*_record.json"), None) is not None
    except OSError:
        return False


def read_tracking_block(info_path: Path) -> dict | None:
    """The ``tracking`` block of the sidecar at *info_path*; ``None`` when it is missing, unreadable or has none."""
    try:
        info = json.loads(Path(info_path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    block = info.get(TRACKING_BLOCK) if isinstance(info, dict) else None
    return block if isinstance(block, dict) else None


def carry_tracking_block(info: dict, info_path: Path, tracks_dir: Path) -> None:
    """Keep an earlier run's ``tracking`` block through a rewrite by a run that does not track (decision 16).

    The block says how the plate's tracks were made. A run without ``--track`` that rewrites the sidecar leaves
    those tracks on disk, so while any ``*_record.json`` is in *tracks_dir* the block is copied from the file about
    to be replaced into *info*; with none, the tracks are gone and so is the block. Does nothing when *info*
    already has the key, and raises nothing for an unreadable existing file.
    """
    if TRACKING_BLOCK in info:
        return
    prior = read_tracking_block(info_path)
    if prior is not None and _holds_a_record(tracks_dir):
        info[TRACKING_BLOCK] = prior


def set_tracking_block(info: dict, info_path: Path, tracks_dir: Path, tracking: dict | None) -> None:
    """The one call ``write_pipeline_info`` makes: put *tracking* in *info*, or carry the earlier run's block."""
    if tracking is not None:
        info[TRACKING_BLOCK] = tracking
    else:
        carry_tracking_block(info, info_path, tracks_dir)


def carry_tracking_block_into(info_path: Path, prior: dict | None, tracks_dir: Path) -> bool:
    """Decision 16 for a fetched sidecar: write *prior* into the file at *info_path* when it has no block.

    A remote run's host wrote its sidecar in a folder that held only this run's wells, so it had nothing to carry.
    Returns whether the file was changed; it is left alone when *prior* is ``None``, when it already has the key, when
    *tracks_dir* holds no record, or when it cannot be read as a JSON object.
    """
    if prior is None or not _holds_a_record(tracks_dir):
        return False
    path = Path(info_path)
    try:
        info = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if not isinstance(info, dict) or TRACKING_BLOCK in info:
        return False
    info[TRACKING_BLOCK] = prior
    from util.json_write import write_json_atomic

    try:
        write_json_atomic(path, info)
    except OSError:
        return False
    return True
