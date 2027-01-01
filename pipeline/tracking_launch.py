"""Start the tracking step for one finished well, and say what became of it.

``process_microscopy.process_well_zip_task`` calls :func:`track_finished_well` once a well's CSV and
``<well>_out.zip`` are written and before the well is sealed. The step itself is ``python -m pipeline.tracking``
(:mod:`pipeline.tracking`), run in **its own process** under the interpreter ``options["python"]`` names, because the
environment that segmented the plate need not be one that can import Trackastra (a StarDist run's TensorFlow pins
``typing-extensions`` below what Trackastra needs). So this module is only a launcher: it imports neither Torch,
Trackastra, pandas nor :mod:`pipeline.track_tables`, and it imports ``subprocess`` (which on POSIX imports ``fcntl``,
and which :mod:`util.foreign_python` imports too) only once a well is actually to be tracked, so a run without tracking
pays for none of it.

The step is started one of two ways. In an *app run* (:data:`pipeline.suspend.PARENT_ENV` is set: the app on this
computer started the pipeline) it gets an environment with nothing in it that points at the app's own Python
(:func:`step_environ`), and what the log says names the Analyze form. Any other run, a remote host's or the command
line's, gets this process's environment and is told to run Bootstrap.

What it returns is a status the caller acts on, never an exception: tracking is an add-on to a measurement that is
already complete, so nothing that goes wrong here may stop the well being sealed.

``"off"``
    No options: tracking was not asked for. Nothing was touched.
``"tracked"``
    The step exited 0 and left a record that parses as a JSON object. Per-field statuses inside it may still be
    ``skipped`` or ``failed``; Review reports those, and so does the run log, one :data:`UNTRACKED_FIELD_LINE` for each
    (the well is not partial: its measurements are whole, so nothing here is a ``PARTIAL`` marker).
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
import ntpath
import os
import posixpath
import re
import sys
import threading
from collections import deque
from collections.abc import Callable, Collection, Iterable
from pathlib import Path

from pipeline import suspend
from pipeline.file_lock import exclusive_file_lock
# PARENT_PID_ENV, set for the step to the pid that launched it, is defined where it is read: launcher_watch imports
# nothing beyond the standard library, so it cannot take it from here (it is re-exported for the callers here).
from pipeline.launcher_watch import PARENT_PID_ENV
from util.aw_safe import swallow, swallowed
from util.track_models import model_for_volume
from util.well_token import canonical_well_label

__all__ = ["CODE_DIR", "remove_well_files", "tracking_lock_path", "TRACKING_BLOCK", "TRACKING_BLOCK_FORMAT_VERSION", "carry_tracking_block",
           "carry_tracking_block_into", "read_tracking_block", "set_tracking_block", "track_file_names",
           "track_finished_well", "tracking_block", "tracking_block_from_options", "untracked_field_lines", "untracked_fields",
           "UNTRACKED_FIELD_LINE", "environment_hider", "not_ready_reason", "step_code_dir", "step_environ", "wells_without_tracks", "write_not_tracked_record"]

#: The key of ``pipeline_info.json`` that says what a tracked run asked for (row C11). It is the run's block and not
#: the user's, so it is not in ``pipeline.sidecar.USER_SIDE_BLOCKS``.
TRACKING_BLOCK = "tracking"
TRACKING_BLOCK_FORMAT_VERSION = 1

#: The folder that holds ``process_microscopy.py`` and the ``pipeline`` package. :func:`step_code_dir` gives the step this
#: folder as its working directory and the head of ``PYTHONPATH``, which is what makes ``-m pipeline.tracking`` importable
#: on a host where the pipeline itself was started by path; a frozen app has a folder of its own for that.
CODE_DIR = Path(__file__).resolve().parent.parent

#: How much of the step's output a failure carries into the record's reason, and how long each line may be.
TAIL_LINES = 20
LINE_CHARS = 300

#: The exit code the step uses for "Trackastra or its weights are not available here" (row B8).
EXIT_UNAVAILABLE = 3

#: ``record_path`` of :mod:`pipeline.track_tables` writes its record in this format; the launcher's own record
#: carries the same number. ``tests/test_track_launch.py`` holds the two equal, because importing the constant would
#: import pandas.
RECORD_FORMAT_VERSION = 2

#: Whether the conda folders a Windows Python loads its libraries from must be put on the step's ``PATH``.
_IS_WINDOWS = os.name == "nt"

#: How ``python -m pipeline.tracking --self_test``'s last line starts when every case may have passed but the result
#: could not be recorded in the environment's folder; ``services.tracking_env`` reads it as its own problem, not a failed case.
SELFTEST_UNSAVED = "self-test result not saved"

#: The lock file that makes the step run for one well at a time on a node (row D3). It sits on the node's own disk
#: (:func:`tracking_lock_path`), because what it protects is the node's one GPU, and because the shared output
#: folder is the filesystem most likely to be unable to lock at all.
TRACKING_LOCK_NAME = ".allwell_tracking.lock"

#: The run log's line for one field of a tracked well that was not tracked (record status ``skipped`` or ``failed``), with
#: the reason the record holds. It is worded so that neither ``services.remote_batch_ledger`` nor
#: ``services.pipeline_runner._PARTIAL_MARKERS`` reads it as a well that lost FOV-groups: the well's CSV and out.zip are
#: whole, and a run that re-ran it with ``--incremental`` would track nothing more.
UNTRACKED_FIELD_LINE = "Well %s: field %s not tracked (%s)."

_warned_unavailable = False


def track_file_names(well: str) -> tuple[str, str, str, str]:
    """The names of a well's links, tracks, exchange and record files, in that order (the record last).

    Spelled out rather than taken from :mod:`pipeline.track_tables`, which imports pandas;
    ``tests/test_track_launch.py`` holds each equal to that module's own path function.
    """
    return (f"{well}_links.csv.gz", f"{well}_tracks.csv.gz", f"{well}_exchange.zip", f"{well}_record.json")


def remove_well_files(tracks_dir: Path, well: str) -> None:
    """Remove the well's four tracking files, by exact name, and every staging file or folder of each.

    A staging name cannot be computed here, because it carries the pid of the process that wrote it, which was the
    step: `util.zip_write.staging_path` gives `__aw_tmp_<name>.pid<N>`, `util.json_write` gives
    `__aw_tmp_<name>.<random>.tmp`, and the exchange writer's scratch folder is `__aw_tmp_<name>.geff-<random>`.
    The whole file name is in the pattern, so A1's cannot match A10's; never glob on the well label alone.

    The user's corrections file is deliberately *not* removed: it holds corrections that are theirs and not the
    step's, it is written only by the tracking controller, and the staleness check already declines edits recorded
    against frames that have since changed.
    """
    # heavy: would load fcntl, which importing the tracking launcher must not
    from util.safe_delete import safe_rmtree

    tracks_dir = Path(tracks_dir)
    for name in track_file_names(well):
        (tracks_dir / name).unlink(missing_ok=True)
        for staging in tracks_dir.glob("__aw_tmp_" + glob.escape(name) + ".*"):
            if staging.is_dir():
                # Best effort, like the unlinks beside it, but logged as a warning: a folder that cannot be removed (or
                # that `safe_rmtree` refuses) is left behind, and that must be visible in the log, not only at DEBUG.
                with swallow(f"removing the staging folder {staging}", level=logging.WARNING):
                    safe_rmtree(staging, inside=tracks_dir)
            else:
                staging.unlink(missing_ok=True)


def write_not_tracked_record(tracks_dir: Path, well: str, *, status: str, reason: str) -> None:
    """Remove the well's four tracking files, then write a record that says the well was not tracked and why.

    The launcher cannot write the step's own record: it never opens the archives, so it knows no field and no
    timepoint, and it may not import the record builder. ``not_tracked`` is an optional top-level key that only
    this function writes; every reader treats a record that has it as a well with no tracks and that reason.
    """
    # heavy: would load fcntl, which importing the tracking launcher must not
    from util.json_write import write_json_atomic

    tracks_dir = Path(tracks_dir)
    tracks_dir.mkdir(parents=True, exist_ok=True)
    remove_well_files(tracks_dir, well)
    record = {"format_version": RECORD_FORMAT_VERSION, "well": well, "timepoints": [], "provenance": {},
              "parameters": {}, "columns": {}, "fields": {}, "not_tracked": {"status": status, "reason": reason}}
    write_json_atomic(tracks_dir / track_file_names(well)[3], record)


def _record_has_tracks(path: Path) -> bool:
    """Whether the record at *path* says at least one field was tracked (an unreadable record says nothing)."""
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if not isinstance(record, dict) or "not_tracked" in record:
        return False
    fields = record.get("fields")
    return isinstance(fields, dict) and any(
        isinstance(entry, dict) and entry.get("status") == "tracked" for entry in fields.values())


def wells_without_tracks(output_dir: Path, wells: Iterable[str]) -> list[str]:
    """The *wells*, in the order given, that have no usable tracks in ``<output_dir>/tracks/``.

    A well has tracks when a record of it parses as a JSON object, has no ``not_tracked`` key (the launcher's own
    record of a well it did not track) and has at least one field whose status is ``tracked``. Records are matched by
    canonical label, so one written under ``A1`` answers for ``A01``.

    Known limit: a well whose every field was skipped because it was too large, or that has no cells and so was never
    tracked, is listed too, although redoing it would not give it tracks.
    """
    tracked: set[str] = set()
    for record in (Path(output_dir) / "tracks").glob("*_record.json"):
        if _record_has_tracks(record):
            stem = record.name.removesuffix("_record.json")
            tracked.add(canonical_well_label(stem) or stem)
    return [w for w in wells if (canonical_well_label(w) or w) not in tracked]


def _node_local_folder() -> Path | None:
    """The node's own disk (``pipeline.nanowell_tiles.local_temp_dir``), or ``None`` when it has none."""
    # heavy: would load fcntl, which importing the tracking launcher must not
    from pipeline.nanowell_tiles import local_temp_dir

    return local_temp_dir()


def tracking_lock_path(output_dir: Path) -> Path:
    """Where the lock that serialises the step sits: the node's own disk, named for the user, else *output_dir*.

    One model on one GPU is a per-node limit, so the lock is per node, not per output folder; the user's id is in the
    name because another user's lock file on a shared ``/tmp`` could not be opened. A node with no local disk falls
    back to the output folder, where :mod:`pipeline.file_lock` copes with a filesystem that cannot lock.
    """
    folder = _node_local_folder()
    if folder is None:
        Path(output_dir).mkdir(parents=True, exist_ok=True)
        return Path(output_dir) / TRACKING_LOCK_NAME
    return folder / f".allwell_tracking_{getattr(os, 'getuid', lambda: 0)()}.lock"


def _step_argv(*, well: str, in_zip: Path, out_zip: Path, tracks_dir: Path, options: dict) -> list[str]:
    """The step's argument list, in the order row B8 defines the flags.

    ``--device cpu`` is added when this worker's Cellpose is on a GPU: the linker then runs on the CPU and cannot
    collide with the segmenter's memory (the model and its cache stay on the GPU between wells, and Torch's own
    allocator does not give them back to a second process). A run whose segmentation is not on a GPU (StarDist on
    Linux, or no GPU) leaves ``--device`` at its default, ``auto``. Not measured on a real GPU host.
    """
    argv = [options["python"], "-m", "pipeline.tracking",
            "--in_zip", str(in_zip), "--out_zip", str(out_zip),
            "--tracks_dir", str(tracks_dir), "--well", well,
            "--filename_schema", options["schema"],
            "--filename_sep", options["sep"],
            "--nuclear_token", options["nuclear_token"],
            "--mode", options["mode"], "--model", options["model"]]
    if not options["drift"]:
        argv.append("--no_drift")
    if not options["division_filter"]:
        argv.append("--no_division_filter")
    # The run's Z request and phase channel, so the step reads the nuclear frame as the run measured it. An options
    # dict without "z" (a test's) adds nothing.
    z = options.get("z") or {}
    for key, flag in (("handling", "--z_handling"), ("plane_index", "--z_plane_index"),
                      ("range_index", "--z_range_index"), ("step_every", "--z_step_every")):
        if z.get(key) is not None:
            argv += [flag, str(z[key])]
    if options.get("z_step_um") is not None:
        argv += ["--z_step_um", repr(float(options["z_step_um"]))]
    if options.get("pixel_size_um") is not None:
        argv += ["--pixel_size_um", repr(float(options["pixel_size_um"]))]
    if options.get("phase_token"):
        argv += ["--phase_token", str(options["phase_token"])]
    if options["interval_min"] is not None:
        argv += ["--interval_min", repr(options["interval_min"])]
    # heavy: would load fcntl, which importing the tracking launcher must not
    from pipeline.nanowell_parallel import gpu_in_use

    if gpu_in_use():
        argv += ["--device", "cpu"]
    return argv


def _is_app_run(environ=None) -> bool:
    return suspend.PARENT_ENV in (os.environ if environ is None else environ)


def step_code_dir() -> Path:
    """The folder the step is started in and imports ``pipeline`` and ``util`` from.

    A frozen app ships those two packages a second time, alone, under ``tracking_code`` (``all_well.spec``): its bundle
    also holds third-party packages, which would shadow the tracking environment's own if the step could see them.
    """
    bundle = getattr(sys, "_MEIPASS", None)
    if bundle:
        folder = Path(bundle) / "tracking_code"
        if folder.is_dir():
            return folder
    return CODE_DIR


def _add_conda_folders(env: dict[str, str], python: str) -> None:
    """Put a Windows conda environment's folders on ``PATH``: a conda Python that was not activated may otherwise fail
    to load its SSL library. The paths and separators are Windows' whatever this runs on."""
    folder = ntpath.dirname(python)
    if not folder or not os.path.isdir(os.path.join(folder, "conda-meta")):
        return
    added = [folder, ntpath.join(folder, "Library", "bin"), ntpath.join(folder, "Scripts")]
    existing = env.get("PATH")
    env["PATH"] = ";".join(added + ([existing] if existing else []))


def step_environ(environ=None, *, python: str = "", app_run: bool | None = None) -> dict[str, str]:
    """The environment the step, or any other Python run for tracking, is started with.

    *environ* is ``os.environ`` when not given, and *app_run* says whether :data:`pipeline.suspend.PARENT_ENV` is set in
    it. An app run's child sees All-Well's ``ALLWELL_*`` settings and nothing that points at the app's interpreter,
    Qt or bundled libraries, imports All-Well from :func:`step_code_dir` alone (and no package from the user's own
    site folder), and writes no bytecode into it. *python* is the interpreter to be started, used on Windows to find its
    conda folders. Any other run inherits this process's environment with :func:`step_code_dir` first on ``PYTHONPATH``.
    """
    environ = os.environ if environ is None else environ
    if app_run is None:
        app_run = _is_app_run(environ)
    if app_run:
        # heavy: would load fcntl, which importing the tracking launcher must not
        from util.foreign_python import child_environment

        env = child_environment(environ, keep_allwell=True)
        env["PYTHONPATH"] = str(step_code_dir())
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["PYTHONNOUSERSITE"] = "1"
        env.setdefault(suspend.PARENT_ENV, str(os.getpid()))
        if _IS_WINDOWS:
            _add_conda_folders(env, python)
    else:
        env = dict(environ)
        existing = env.get("PYTHONPATH")
        env["PYTHONPATH"] = str(step_code_dir()) + (os.pathsep + existing if existing else "")
    env["PYTHONUNBUFFERED"] = "1"
    env[PARENT_PID_ENV] = str(os.getpid())      # the step ends itself when this process is gone (`pipeline.tracking`)
    return env


#: How often a running step is checked for a suspend request, and how long it is given to leave after SIGTERM.
POLL_S = 1.0
TERMINATE_GRACE_S = 10.0
#: How long the reader of the step's output is waited for once the step has ended.
READER_JOIN_S = 10.0


def _stop(proc) -> None:
    """End the step: ``terminate``, a grace period, then ``kill``."""
    import subprocess

    proc.terminate()
    try:
        proc.wait(timeout=TERMINATE_GRACE_S)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()


#: What an app run's record and log say in place of the tracking environment's folder, which is this computer's.
ENVIRONMENT_STANDIN = "<tracking environment>"

#: Folders an interpreter can sit under that hold far more than a tracking environment, so are never replaced.
_SHARED_PREFIXES = ("/usr", "/usr/local", "/opt", "/opt/homebrew", "/opt/local", "/Library", "/System",
                    r"C:\Windows", r"C:\Program Files", r"C:\Program Files (x86)")


def environment_hider(python: str, *prefixes: str, app_run: bool | None = None) -> Callable[[str], str]:
    """What to run over text about the step before it is logged or recorded: in an app run, the folders of *python*'s
    environment become :data:`ENVIRONMENT_STANDIN`; any other run's text is returned as it is. *app_run* overrides
    the question for a caller that is the app itself, which is no child of it.

    The interpreter's path is a setting of this computer and stays out of the dataset, and a traceback names files
    under it. The folder is taken from the path as given (symbolic links are not resolved, because a virtual
    environment's files are named under its own folder): the parent of ``bin`` or ``Scripts`` when the interpreter sits
    in one, else its own folder. *prefixes* are further folders, each taken whole: the step gives its own
    ``sys.prefix`` and ``sys.base_prefix``, because a virtual environment's traceback names the standard library under
    the installation it was made from, which the launcher cannot know from the interpreter's path. A filesystem root,
    the home folder, a shared prefix or a relative path is left alone.
    """
    def unchanged(text: str) -> str:
        return text

    if not (_is_app_run() if app_run is None else app_run):
        return unchanged
    paths = ntpath if _IS_WINDOWS else posixpath
    separators = "/\\" if _IS_WINDOWS else "/"
    folders = list(prefixes)
    if python:
        folder = paths.dirname(python)
        if paths.basename(folder).lower() in ("bin", "scripts"):
            folder = paths.dirname(folder)
        folders.append(folder)

    def same(path: str) -> str:
        return paths.normcase(paths.normpath(path))

    shared = {same(p) for p in (*_SHARED_PREFIXES, os.path.expanduser("~"))}
    bodies = []
    # Longest first: of a folder and one inside it, the inner one is replaced whole rather than left with its tail.
    for folder in sorted({f.rstrip(separators) for f in folders}, key=len, reverse=True):
        if not paths.isabs(folder) or paths.dirname(folder) == folder or same(folder) in shared:
            continue
        if _IS_WINDOWS:        # either slash, or the doubled backslash of a quoted path, in any letter case
            bodies.append(r"[\\/]+".join(re.escape(part) for part in re.split(r"[\\/]", folder)))
        else:
            bodies.append(re.escape(folder))
    if not bodies:
        return unchanged
    # Whole names only: an environment beside this one whose name merely starts the same is not this one.
    pattern = re.compile(r"(?<![\w.-])(?:" + "|".join(bodies) + r")(?![\w-]|\.\w)", re.IGNORECASE if _IS_WINDOWS else 0)
    return lambda text: pattern.sub(ENVIRONMENT_STANDIN, text)


def _run_step(argv: list[str], log: logging.Logger) -> tuple[int, list[str], bool]:
    """Run the step to its end, passing each output line to *log* and keeping the last few.

    Returns ``(exit code, tail, suspended)``. *suspended* is true when the run was asked to suspend while the step
    was running (the step is then stopped) or when the step ended while that request stood, whatever its exit code:
    a well whose tracking was cut off, or may have been, is never sealed (row D3). Raises ``OSError`` when the
    process cannot be started.
    """
    import subprocess

    # heavy: would load fcntl, which importing the tracking launcher must not
    from util.foreign_python import no_window_kwargs, without_app_dll_folder

    tail: deque[str] = deque(maxlen=TAIL_LINES)
    hide = environment_hider(argv[0])
    with without_app_dll_folder():
        proc = subprocess.Popen(argv, cwd=step_code_dir(), env=step_environ(python=argv[0]), stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
                                **no_window_kwargs())

    def _read() -> None:
        for raw in proc.stdout:
            line = hide(raw.rstrip("\r\n"))      # before the cut below, which could leave half a path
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
    # Suspension is decided before anything that can raise: a step that kept its output pipe open (a grandchild
    # holding stdout) leaves the reader running past the join, and a tail read while it is appended to can fail.
    suspended = cut_off or suspend.is_suspended()
    reader.join(timeout=READER_JOIN_S)
    lines = _snapshot(tail)
    return code, lines, suspended


def _snapshot(tail: deque[str]) -> list[str]:
    """The kept lines as a list, whatever the reader thread is doing to *tail* meanwhile."""
    for _ in range(5):
        try:
            return list(tail)
        except RuntimeError:         # "deque mutated during iteration": the reader is still appending
            continue
    return []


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
    log.warning("Well %s: tracking failed (%s). Measurements are complete.", well, last_line or _first_line(reason))
    return "failed"


def _exception_text(exc: BaseException, python: str) -> str:
    """``str(exc)``, but without the interpreter's path: an ``OSError`` that names it says only what went wrong.

    The result goes into the well's record, which is part of the dataset, and the interpreter is this computer's.
    """
    if isinstance(exc, OSError) and exc.strerror and python:
        named = {os.path.normpath(str(n)) for n in (exc.filename, exc.filename2) if n}
        if os.path.normpath(python) in named:
            return exc.strerror
    return str(exc)


def not_ready_reason() -> str:
    """Why a well is not tracked when there is no usable tracking interpreter (row D2), for this kind of run."""
    if _is_app_run():
        return "cell tracking is not ready on this computer"
    return "the tracking environment is not ready on this host (run Bootstrap)"


def _skip(well: str, tracks_dir: Path, last_line: str, log: logging.Logger) -> str:
    global _warned_unavailable
    if not _warned_unavailable:
        _warned_unavailable = True
        if _is_app_run():
            log.warning("Tracking is not available on this computer: wells are measured and not tracked. "
                        "Set it up under Track cells on the Analyze form.")
        else:
            log.warning("Tracking is not available on this host: wells are measured and not tracked. "
                        "Run Bootstrap from Analyze, Remotes.")
    fallback = not_ready_reason() if _is_app_run() else "the tracking environment is not ready"
    log.info("Well %s: not tracked (%s).", well, last_line or fallback)
    return "skipped"


def untracked_fields(record: object) -> list[tuple[str, str, str]]:
    """``(field, status, reason)`` for each field of a well record that was not tracked, in field order.

    A field is not tracked when its entry's status is ``skipped`` or ``failed``; ``reason`` is the entry's, whole (a
    caller that wants one line takes the first). Anything that is not a record with a ``fields`` object gives ``[]``.
    The one reading of a record for this: the launcher's log lines, the run summary and the Tracking page all go
    through it.
    """
    fields = record.get("fields") if isinstance(record, dict) else None
    if not isinstance(fields, dict):
        return []
    found = []
    for fov in sorted(fields):
        entry = fields[fov]
        if isinstance(entry, dict) and entry.get("status") in ("skipped", "failed"):
            found.append((str(fov), str(entry["status"]), str(entry.get("reason") or "")))
    return found


def _first_line(reason: str) -> str:
    """The reason's first line, so that a log line stays one line (a failure's reason carries its whole traceback)."""
    return reason.strip().splitlines()[0].strip() if reason.strip() else "no reason recorded"


def untracked_field_lines(output_dir: Path, wells: Collection[str] | None = None) -> list[str]:
    """One :data:`UNTRACKED_FIELD_LINE` for each field ``<output_dir>/tracks/*_record.json`` says was not tracked.

    Read from the records on disk, so a well tracked by an earlier run counts as well as one tracked now; *wells*
    limits it to the wells named. A record that cannot be read is left out (the well's own status says so); wells in
    sorted order.
    """
    lines: list[str] = []
    for path in sorted((Path(output_dir) / "tracks").glob("*_record.json")):
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        well = record.get("well") if isinstance(record, dict) else None
        if not isinstance(well, str) or (wells is not None and well not in wells):
            continue
        lines.extend(UNTRACKED_FIELD_LINE % (well, fov, _first_line(reason)) for fov, _status, reason in untracked_fields(record))
    return lines


def _say_untracked_fields(well: str, record_path: Path, log: logging.Logger) -> None:
    """Log each field of the well that came out not tracked; never raises (the well is tracked as far as it goes)."""
    with swallow(f"reading {record_path} for the fields not tracked", level=logging.WARNING):
        for fov, _status, reason in untracked_fields(json.loads(record_path.read_text(encoding="utf-8"))):
            log.warning(UNTRACKED_FIELD_LINE, well, fov, _first_line(reason))


def track_finished_well(*, well: str, in_zip: Path, out_zip: Path, output_dir: Path, options: dict | None,
                        log: logging.Logger) -> str:
    """Track one finished well in a subprocess and return its status (see the module docstring). Never raises."""
    if options is None:
        return "off"
    tracks_dir = Path(output_dir) / "tracks"
    last_line = ""
    python = ""
    try:
        python = str(options.get("python") or "")
        if not python or not Path(python).is_file():
            # The host's tracking environment is not ready (row D2's rule): nothing is spawned, the well is measured
            # and marked not tracked.
            write_not_tracked_record(tracks_dir, well, status="skipped", reason=not_ready_reason())
            return _skip(well, tracks_dir, "", log)
        argv = _step_argv(well=well, in_zip=in_zip, out_zip=out_zip, tracks_dir=tracks_dir, options=options)
        lock = exclusive_file_lock(tracking_lock_path(output_dir), give_up=lambda: suspend.is_suspended())
        with lock:
            if not lock.held:
                return "suspended"          # the run was asked to stop while this well waited for its turn
            try:
                code, tail, suspended = _run_step(argv, log)
            except OSError as exc:
                text = environment_hider(python)(_exception_text(exc, python))
                return _fail(well, tracks_dir, text, text, log)
        if suspended:
            # Suspension is decided before failure. The step's files may be half written, and a record that is not
            # there cannot be mistaken for a finished well's, so none is kept; the caller leaves the well unsealed.
            remove_well_files(tracks_dir, well)
            log.info("Well %s: tracking stopped by a suspend; the well will be tracked again on resume from its saved segmentation.", well)
            return "suspended"
        last_line = tail[-1] if tail else ""
        record = tracks_dir / track_file_names(well)[3]
        if code in (0, EXIT_UNAVAILABLE) and _record_is_an_object(record):
            if code != 0:
                return _skip(well, tracks_dir, last_line, log)
            _say_untracked_fields(well, record, log)
            return "tracked"
        if code in (0, EXIT_UNAVAILABLE):
            reason = f"exit code {code}: the step left no record (<well>_record.json) that reads as a JSON object"
        else:
            reason = f"exit code {code}: " + " | ".join(tail) if tail else f"exit code {code}"
        return _fail(well, tracks_dir, reason, last_line, log)
    except Exception as exc:        # the launcher must never stop a measured well being sealed
        text = environment_hider(python)(f"{type(exc).__name__}: {_exception_text(exc, python)}")
        return _fail(well, tracks_dir, text, text, log)


# ---------------------------------------------------------------------------
# The ``tracking`` block of pipeline_info.json (row C11)
# ---------------------------------------------------------------------------
# Here and not in ``pipeline.track_tables``, because ``process_microscopy`` imports these and must not import pandas.


def tracking_block(*, mode: str, model: str, drift_correction: bool, frame_interval_min: float | None,
                   division_filter: bool) -> dict:
    """What a run asked of tracking, under the key names of a record's ``provenance``.

    It states the request, with one exception the caller decides: a whole-volume run names the model that links it, not the
    one asked for (:func:`tracking_block_from_options`). What became of each well is that well's record, which can differ (a
    well can be skipped or failed).
    """
    return {"format_version": TRACKING_BLOCK_FORMAT_VERSION, "mode": mode, "model": model,
            "drift_correction": drift_correction, "division_filter": division_filter,
            "frame_interval_min": frame_interval_min}


def tracking_block_from_options(options: dict | None) -> dict | None:
    """The block for the options ``pipeline.cli_args.tracking_options_from_args`` returned; ``None`` when off."""
    if options is None:
        return None
    model = options["model"]
    if (options.get("z") or {}).get("handling") == "volume":
        model = model_for_volume(model)          # the step links a volume with this model, whatever was asked
    return tracking_block(mode=options["mode"], model=model, drift_correction=bool(options["drift"]),
                          division_filter=bool(options["division_filter"]),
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
    # heavy: would load fcntl, which importing the tracking launcher must not
    from util.json_write import write_json_atomic

    try:
        write_json_atomic(path, info)
    except OSError:
        return False
    return True
