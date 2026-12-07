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
    Reserved for the caller's contract: the run was asked to stop while the well was being tracked.
"""

from __future__ import annotations

import glob
import json
import logging
import os
import threading
from collections import deque
from pathlib import Path

from util.aw_safe import swallowed

__all__ = ["CODE_DIR", "track_file_names", "track_finished_well", "write_not_tracked_record"]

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

_warned_unavailable = False


def track_file_names(well: str) -> tuple[str, str, str, str]:
    """The names of a well's links, tracks, exchange and record files, in that order (the record last).

    Spelled out rather than taken from :mod:`pipeline.track_tables`, which imports pandas;
    ``tests/test_track_launch.py`` holds each equal to that module's own path function.
    """
    return (f"{well}_links.csv.gz", f"{well}_tracks.csv.gz", f"{well}_exchange.zip", f"{well}_record.json")


def write_not_tracked_record(tracks_dir: Path, well: str, *, status: str, reason: str) -> None:
    """Remove the well's four tracking files, then write a record that says the well was not tracked and why.

    The launcher cannot write the step's own record: it never opens the archives, so it knows no field and no
    timepoint, and it may not import the record builder. ``not_tracked`` is an optional top-level key that only
    this function writes; every reader treats a record that has it as a well with no tracks and that reason.
    """
    from util.json_write import write_json_atomic

    tracks_dir = Path(tracks_dir)
    tracks_dir.mkdir(parents=True, exist_ok=True)
    for name in track_file_names(well):
        (tracks_dir / name).unlink(missing_ok=True)
        # A step that crashed leaves its staging files: `util.zip_write.staging_path` gives `__aw_tmp_<name>.pid<N>`
        # and `util.json_write` gives `__aw_tmp_<name>.<random>.tmp`. The whole name is in the pattern, so A1's
        # cannot match A10's.
        for staging in tracks_dir.glob("__aw_tmp_" + glob.escape(name) + ".*"):
            staging.unlink(missing_ok=True)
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


def _run_step(argv: list[str], log: logging.Logger) -> tuple[int, list[str]]:
    """Run the step to its end, passing each output line to *log* and keeping the last few; ``(exit code, tail)``.

    Raises ``OSError`` when the process cannot be started.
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
    code = proc.wait()
    reader.join()
    return code, list(tail)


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
        try:
            code, tail = _run_step(argv, log)
        except OSError as exc:
            return _fail(well, tracks_dir, str(exc), str(exc), log)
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
