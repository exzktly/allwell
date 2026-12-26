"""The Python that links cells on this computer: whether it can, what to say when it cannot, and how to set it up.

Qt-free. The environment is one the person installs by hand (:func:`install_commands`) because it cannot share the
app's own: StarDist's TensorFlow and Trackastra require incompatible ``typing-extensions``. Its interpreter's path is a
setting of this computer, and nothing here writes it anywhere.

:func:`check_local_tracking` asks the chosen Python, by running it, and returns a :class:`LocalTracking` whose
``problem`` is ``None`` when tracking can run. Its *base* problems stop all tracking; :meth:`LocalTracking.problem_for`
adds the *choice* problems of one linking and model, which another choice fixes. :func:`fact` is the one place a problem
code becomes a sentence, and :func:`refusal` the sentence a run is refused with. :func:`download_and_test` fetches the
linking models and runs the step's self-test.

Every child is started as the tracking step is (:func:`pipeline.tracking_launch.step_code_dir` and
:func:`pipeline.tracking_launch.step_environ`), so what is checked is what a run does.
"""

from __future__ import annotations

import json
import os
import queue
import shlex
import subprocess
import sys
import threading
import time
from collections import deque
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

from pipeline.launcher_watch import ORPHAN_EXIT_CODE
from pipeline.tracking_check import PACKAGES
from pipeline.tracking_launch import CODE_DIR, SELFTEST_UNSAVED, environment_hider, step_code_dir, step_environ
from services.remote_bootstrap import TRACKING_VERSION_PINS
from services.subprocess_kill import child_kwargs, kill_tree
from services.subprocess_text import TEXT_UTF8
from util.aw_safe import swallowed
from util.bounded_run import run_bounded
from util.foreign_python import without_app_dll_folder
from util.track_models import MODEL_LABELS, model_for_volume

__all__ = ["LocalTracking", "PINS", "Problem", "SetupResult", "check_local_tracking", "download_and_test", "fact",
           "install_commands", "normalise_python", "refusal", "static_problem", "supported"]

#: The versions tracking was tested with. ``trackastra`` and ``motile`` are what Bootstrap installs on a host;
#: ``tests/test_track_local_env.py`` holds all three to ``requirements-remote-tracking.txt``.
PINS: dict[str, str] = {"torch": "2.4.1", **TRACKING_VERSION_PINS}
#: The Python the environment is built with, and the oldest the tracking software runs on.
TESTED_PYTHON = "3.10"

#: The packages every linking needs, in the order their problems are reported. ``motile`` is for ILP linking alone.
_BASE_PACKAGES = tuple(name for name, _module in PACKAGES if name != "motile")

#: One substituted value: one line of at most this many characters.
_VALUE_CHARS = 200

#: How often a running child is looked at, how long its output is still read once it has ended, and how long the
#: thread that reads it is waited for.
_POLL_S = 0.1
_DRAIN_S = 2.0
_JOIN_S = 2.0
_TAIL_LINES = 20

_IS_MACOS = sys.platform == "darwin"
_IS_WINDOWS = os.name == "nt"

#: What ``sysctl`` said about this Mac's processor, once asked (``None``: not asked, or it could not be).
_arm64: bool | None = None

_FACTS = {
    "unsupported": "Tracking cannot run on an Intel Mac.",
    "unset": "Local tracking has not been set up on this computer.",
    "missing_file": "There is no file at {path}.",
    "no_python_in_folder": "There is no Python in the folder {path}.",
    "could_not_start": "{path} could not be started: {reason}.",
    "timeout": "{path} did not answer within {seconds} seconds.",
    "not_python": "{path} is not a Python program.",
    "wrong_arch": "This Python was built for Intel Macs, so tracking cannot run in it.",
    "wrong_version": "This is Python {found}, and the tracking software needs Python 3.10 or later.",
    "check_failed": "{path} stopped before it answered: {reason}.",
    "package_missing": "{package} is not installed in the Python chosen for local tracking.",
    "import_failed": "{package} is installed but could not be loaded: {reason}.",
    "package_version": "{package} {found} is installed, and tracking was tested with {wanted}.",
    "weights_missing": "The linking models have not been downloaded.",
    "ilp_missing": "Optimised (ILP) linking is not installed in the Python chosen for local tracking.",
    "ilp_failed": "Optimised (ILP) linking is installed but could not be loaded: {reason}.",
    "ilp_version": "Optimised (ILP) linking uses motile {found}, and tracking was tested with {wanted}.",
    "volume_model_missing": "A whole volume is linked with the Cell Tracking Challenge model, which has not been "
                            "downloaded.",
    "model_missing": "The {model} model has not been downloaded.",
    "download_failed": "The models could not be downloaded: {reason}.",
    "selftest_failed": "The test did not pass ({mode}: {reason}).",
    "selftest_unsaved": "The test's result could not be saved: {reason}.",
    "test_timeout": "The test did not finish within {minutes} minutes.",
    "cancelled": "Cancelled.",
}

#: What a refusal says in place of the interpreter's path, and the fact whose sentence would not read with it.
_CHOSEN_PYTHON = "the chosen Python"
_NO_PYTHON_IN_CHOSEN_FOLDER = "There is no Python in the chosen folder."

#: The self-test's names for its cases, as a person reads them.
_SELFTEST_MODE_NAMES = {"greedy": "Greedy", "ilp": "Optimised (ILP)", "volume": "whole volume"}
_UNKNOWN_VERSION = "(unknown version)"


@dataclass(frozen=True)
class Problem:
    """One thing that is wrong: a *code* of :func:`fact`'s table and the values its sentence holds."""

    code: str
    values: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class LocalTracking:
    """What a check of one interpreter found. ``problem`` is the base problem; ``None`` means ready."""

    path: str = ""
    problem: Problem | None = None
    python: str = ""
    versions: dict[str, str] = field(default_factory=dict)
    broken: dict[str, str] = field(default_factory=dict)      # package -> import error, one line
    missing: tuple[str, ...] = ()                             # packages not installed
    weights: dict[str, bool] = field(default_factory=dict)    # model -> present
    self_test: str = "missing"                                # "passed" | "missing" | "outdated"

    @property
    def ok(self) -> bool:
        return self.problem is None

    def problem_for(self, mode: str, model: str, *, volume: bool = False) -> Problem | None:
        """The base problem, else the first thing wrong with linking by *mode* and *model*, else ``None``.

        A whole volume (*volume*) is linked with :func:`util.track_models.model_for_volume`'s model and not
        necessarily the chosen one, so only that one is asked about.
        """
        if self.problem is not None:
            return self.problem
        if mode == "ilp":
            if "motile" in self.missing:
                return Problem("ilp_missing")
            if "motile" in self.broken:
                return Problem("ilp_failed", {"reason": self.broken["motile"]})
            found = self.versions.get("motile", "")
            if self.self_test != "passed" and found != PINS["motile"]:
                return Problem("ilp_version", {"found": found or _UNKNOWN_VERSION, "wanted": PINS["motile"]})
        if volume:
            return None if self.weights.get(model_for_volume(model)) else Problem("volume_model_missing")
        if self.weights.get(model):
            return None
        return Problem("model_missing", {"model": MODEL_LABELS.get(model, model)})


@dataclass(frozen=True)
class SetupResult:
    """How :func:`download_and_test` ended: its own *problem*, else the *status* of the check that followed."""

    problem: Problem | None = None        # download_failed | selftest_failed | selftest_unsaved | test_timeout | cancelled
    status: LocalTracking | None = None


def _one_line(value: str) -> str:
    text = " ".join(str(value).splitlines()).strip()
    return text[:_VALUE_CHARS].rstrip(". ")


def fact(problem: Problem) -> str:
    """The sentence that says what *problem* is."""
    return _FACTS[problem.code].format(**{name: _one_line(value) for name, value in problem.values.items()})


def refusal(problem: Problem, python: str = "") -> str:
    """The sentence a tracked run is refused with. The fact comes first: a headline shows only the first sentence.

    A refusal is kept in the job queue's file, and the interpreter's path is a setting of this computer, so it says
    *the chosen Python* where :func:`fact` names the path, and takes it (*python*, or the problem's own path) out of
    what the child said, with the folder of its environment.
    """
    if problem.code == "unsupported":
        return f"Cell tracking cannot start: {fact(problem)} Choose a remote host, or untick Track cells."
    return (f"Cell tracking cannot start: {_fact_without_path(problem, python)} Open Track cells on the Analyze form "
            "to fix it, choose a remote host, or untick Track cells.")


def _fact_without_path(problem: Problem, python: str) -> str:
    """:func:`fact`, with the interpreter's path nowhere in it."""
    if problem.code == "no_python_in_folder":
        return _NO_PYTHON_IN_CHOSEN_FOLDER
    python = python or problem.values.get("path", "")
    hide = environment_hider(python, app_run=True)

    def said(value: str) -> str:
        # Before :func:`fact` cuts the value to length, which could leave half a path.
        return hide(value.replace(python, _CHOSEN_PYTHON) if python else value)

    values = {name: _CHOSEN_PYTHON if name == "path" else said(value) for name, value in problem.values.items()}
    sentence = fact(Problem(problem.code, values))
    # Only the stand-in may open the sentence and need a capital: a package's name keeps its own letters.
    return "The" + sentence[3:] if sentence.startswith(_CHOSEN_PYTHON) else sentence


# ── This computer ────────────────────────────────────────────────────────────

def _hardware_is_arm64() -> bool | None:
    """Whether this Mac's processor is Apple's, asked of the hardware; ``None`` when it cannot be asked.

    ``platform.machine()`` will not do: an Intel build of the app running under Rosetta reports ``x86_64`` on Apple
    Silicon. An Intel Mac has no such setting, so ``sysctl`` fails there.
    """
    global _arm64
    if _arm64 is None:
        try:
            done = run_bounded(["sysctl", "-n", "hw.optional.arm64"], capture_output=True, timeout=5.0, **TEXT_UTF8)
        except (OSError, subprocess.SubprocessError):
            swallowed("sysctl could not be asked about this Mac's processor")
            return None
        _arm64 = done.returncode == 0 and done.stdout.strip() == "1"
    return _arm64


def supported() -> bool:
    """``False`` on an Intel Mac, for which Torch is not built. A question that cannot be asked refuses nothing."""
    return not _IS_MACOS or _hardware_is_arm64() is not False


def static_problem(path: str) -> Problem | None:
    """What a ``stat`` can say about the interpreter *path*: cheap enough for the UI thread."""
    if not supported():
        return Problem("unsupported")
    if not path.strip():
        return Problem("unset")
    if not os.path.isfile(path):
        return Problem("missing_file", {"path": path})
    return None


def normalise_python(text: str) -> tuple[str, Problem | None]:
    """The interpreter a person pasted or chose, as an absolute path: a file as given, or the Python in a folder.

    Symbolic links are never resolved, because a virtual environment's ``python`` is one and its target knows nothing
    of the environment.
    """
    path = text.strip()
    if len(path) >= 2 and path[0] == path[-1] and path[0] in "\"'":
        path = path[1:-1]
    if not path:
        return "", None
    path = os.path.expanduser(path)
    if not os.path.isabs(path):      # the children are started in another folder
        path = os.path.join(os.getcwd(), path)
    if not os.path.isdir(path):
        return path, None
    for parts in (("bin", "python"), ("python.exe",), ("Scripts", "python.exe")):
        candidate = os.path.join(path, *parts)
        if os.path.isfile(candidate):
            return candidate, None
    return path, Problem("no_python_in_folder", {"path": path})


def install_commands() -> tuple[str, ...]:
    """The three commands that build the tracking environment and print its interpreter's path."""
    folder = Path(getattr(sys, "_MEIPASS", None) or CODE_DIR)
    requirements = str(folder / "requirements-remote-tracking.txt")
    quoted = f'"{requirements}"' if _IS_WINDOWS else shlex.quote(requirements)
    run = "conda run -n allwell-tracking"
    return (
        "conda create -n allwell-tracking python=3.10.14 -c conda-forge -y",
        # -s: pip would otherwise count packages in the person's own site folder as installed, and the step never
        # sees that folder.
        f"{run} --no-capture-output python -s -m pip install -r {quoted}",
        f'{run} python -c "import sys; print(sys.executable)"',
    )


# ── Running the chosen Python ────────────────────────────────────────────────

def _stream(argv: list[str], *, python: str, on_line: Callable[[str], None], cancel: threading.Event | None,
            timeout_s: float, extra_env: Mapping[str, str] | None = None) -> tuple[int | None, str, list[str]]:
    """Run *argv*, handing each output line to *on_line* on this thread.

    Returns ``(exit code, why, last lines)``: *why* is ``""`` when the child ended by itself, else ``"cancelled"`` or
    ``"timeout"`` (and the exit code is ``None``; the child and everything it started are ended). Raises ``OSError``
    when the child cannot be started.
    """
    if cancel is not None and cancel.is_set():
        return None, "cancelled", []
    env = step_environ(python=python, app_run=True)
    env.update(extra_env or {})
    with without_app_dll_folder():
        proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, encoding="utf-8", errors="replace", cwd=step_code_dir(), env=env,
                                **child_kwargs())
    lines: queue.SimpleQueue[str | None] = queue.SimpleQueue()

    def _read() -> None:
        try:
            for raw in proc.stdout:
                lines.put(raw.rstrip("\r\n"))
        finally:
            lines.put(None)

    reader = threading.Thread(target=_read, name="tracking-env-output", daemon=True)
    reader.start()
    tail: deque[str] = deque(maxlen=_TAIL_LINES)
    deadline = time.monotonic() + timeout_s
    ended_at, read_all, why = None, False, ""
    try:
        while True:
            if cancel is not None and cancel.is_set():
                why = "cancelled"
                break
            now = time.monotonic()
            if now >= deadline:
                why = "timeout"
                break
            if proc.poll() is not None:
                ended_at = now if ended_at is None else ended_at
                # A grandchild can hold the output open after the child has gone, so it is not waited for for ever.
                if read_all or now - ended_at >= _DRAIN_S:
                    break
            try:
                line = lines.get(timeout=_POLL_S)
            except queue.Empty:
                continue
            if line is None:
                read_all = True
                continue
            tail.append(line)
            on_line(line)
    finally:
        reader.join(timeout=_POLL_S)
        if proc.poll() is None or reader.is_alive():
            kill_tree(proc)
            reader.join(timeout=_JOIN_S)
        if not reader.is_alive():      # closing a pipe a thread is still reading blocks
            proc.stdout.close()
    return (None if why else proc.returncode), why, list(tail)


def _last_useful(lines: list[str], code: int | None) -> str:
    """The last line that says something, else the exit code."""
    for line in reversed(lines):
        if any(c.isalnum() for c in line):
            return line.strip()
    return f"exit code {code}"


def _json_object(lines: list[str], key: str) -> dict | None:
    """The last line that is a JSON object holding *key*: imports and warnings print around the answer."""
    for line in reversed(lines):
        try:
            found = json.loads(line)
        except ValueError:
            continue
        if isinstance(found, dict) and key in found:
            return found
    return None


_WHO_AM_I = ("import json, platform, sys; print(json.dumps({'python': platform.python_version(), "
             "'machine': platform.machine(), 'platform': sys.platform}))")


def _interpreter_problem(path: str, answer: dict) -> Problem | None:
    """What the first answer of a Python rules out before any package is imported."""
    if _IS_MACOS and _hardware_is_arm64() and answer.get("machine") == "x86_64":
        return Problem("wrong_arch")
    found = str(answer["python"])
    try:
        version = tuple(int(part) for part in found.split(".")[:2])
    except ValueError:
        swallowed(f"{found!r} is not a Python version")
        return Problem("not_python", {"path": path})
    if version < tuple(int(part) for part in TESTED_PYTHON.split(".")):
        return Problem("wrong_version", {"found": found})
    return None


def _package_problem(status: LocalTracking) -> Problem | None:
    """The base problem the check's answer holds, in the order the codes are tested."""
    for name in _BASE_PACKAGES:
        if name in status.missing:
            return Problem("package_missing", {"package": name})
    for name in _BASE_PACKAGES:
        if name in status.broken:
            return Problem("import_failed", {"package": name, "reason": status.broken[name]})
    if status.self_test != "passed":     # a self-test that passed with these versions vouches for them
        if ".".join(status.python.split(".")[:2]) != TESTED_PYTHON:
            return Problem("package_version", {"package": "Python", "found": status.python, "wanted": TESTED_PYTHON})
        for name in ("torch", "trackastra"):
            found = status.versions.get(name, "")
            if found.split("+")[0] != PINS[name]:
                return Problem("package_version",
                               {"package": name, "found": found or _UNKNOWN_VERSION, "wanted": PINS[name]})
    if not any(status.weights.values()):
        return Problem("weights_missing")
    return None


def check_local_tracking(path: str, *, cancel: threading.Event | None = None,
                         timeout_s: float = 120.0) -> LocalTracking:
    """Ask the Python at *path* whether it can track: it imports the real packages. Blocks; *timeout_s* covers it all.

    A check that *cancel* ends returns the problem ``cancelled``.
    """
    problem = static_problem(path)
    if problem is not None:
        return LocalTracking(path, problem)
    deadline = time.monotonic() + timeout_s

    def _ask(*args: str) -> tuple[list[str], int | None, Problem | None]:
        output: deque[str] = deque(maxlen=2000)
        try:
            code, why, _tail = _stream([path, *args], python=path, on_line=output.append, cancel=cancel,
                                       timeout_s=deadline - time.monotonic())
        except OSError as err:
            swallowed("the chosen Python could not be started")
            return [], None, Problem("could_not_start", {"path": path, "reason": err.strerror or str(err)})
        if why == "cancelled":
            return [], None, Problem("cancelled")
        if why == "timeout":
            return [], None, Problem("timeout", {"path": path, "seconds": f"{timeout_s:g}"})
        return list(output), code, None

    lines, code, problem = _ask("-c", _WHO_AM_I)
    if problem is None:
        answer = _json_object(lines, "python")
        if code != 0 or answer is None:
            problem = Problem("not_python", {"path": path})
        else:
            problem = _interpreter_problem(path, answer)
    if problem is not None:
        return LocalTracking(path, problem)

    lines, code, problem = _ask("-m", "pipeline.tracking_check")
    if problem is not None:
        return LocalTracking(path, problem)
    found = _json_object(lines, "format")
    if code == ORPHAN_EXIT_CODE and found is None:
        # the check ended itself because its parent was not the app: the chosen program starts Python as a child of its
        # own instead of becoming it, and "exit code 4" told the person nothing (WEEKLY_REVIEW_DEC26_TRACKER.md I5)
        return LocalTracking(path, Problem("check_failed", {"path": path, "reason": WRAPPER_REASON}))
    if code != 0 or found is None:
        return LocalTracking(path, Problem("check_failed", {"path": path, "reason": _last_useful(lines, code)}))
    status = LocalTracking(
        path=path, python=found.get("python", ""), versions=dict(found.get("versions", {})),
        broken=dict(found.get("broken", {})), missing=tuple(found.get("missing", ())),
        weights=dict(found.get("weights", {})), self_test=found.get("self_test", "missing"))
    return LocalTracking(**{**vars(status), "problem": _package_problem(status)})


#: Why the check stopped when the chosen program is a wrapper that starts Python as its child (``ORPHAN_EXIT_CODE``).
WRAPPER_REASON = ("it starts Python as a child of its own rather than becoming Python, so the check could not see the app; "
                  "choose the Python program itself")


def _selftest_failure(lines: list[str], code: int | None) -> Problem:
    """The first case the self-test did not pass, else why it ended before naming one. A result that could not be
    recorded (the environment's folder is not writable) is its own problem: the cases may all have passed."""
    for line in lines:
        if line.startswith(f"{SELFTEST_UNSAVED}: "):
            return Problem("selftest_unsaved", {"reason": line.removeprefix(f"{SELFTEST_UNSAVED}: ").strip()})
    for line in lines:
        head, _sep, result = line.partition(": ")
        if head.startswith("self-test ") and result != "ok":
            mode = head.removeprefix("self-test ")
            return Problem("selftest_failed", {"mode": _SELFTEST_MODE_NAMES.get(mode, mode), "reason": result})
    return Problem("selftest_failed", {"mode": "the test itself", "reason": _last_useful(lines, code)})


def download_and_test(path: str, *, on_stage: Callable[[str], None], on_line: Callable[[str], None],
                      cancel: threading.Event, download_timeout_s: float = 3600.0,
                      test_timeout_s: float = 600.0) -> SetupResult:
    """Download the linking models with the Python at *path*, run the step's self-test, then check it again.

    *on_stage* is told ``download``, ``test`` and ``check`` as each begins and *on_line* gets every line the children
    print, both on the calling thread. The first failure ends it.
    """
    def _run(flag: str, timeout_s: float, extra_env=None) -> tuple[int | None, str, list[str]]:
        output: deque[str] = deque(maxlen=2000)

        def _line(line: str) -> None:
            output.append(line)
            on_line(line)

        try:
            code, why, _tail = _stream([path, "-m", "pipeline.tracking", flag], python=path, on_line=_line,
                                       cancel=cancel, timeout_s=timeout_s, extra_env=extra_env)
        except OSError as err:
            swallowed("the chosen Python could not be started")
            return None, "", [err.strerror or str(err)]
        return code, why, list(output)

    on_stage("download")
    # Without TQDM_MININTERVAL every refresh of the download's progress bar is a line of the log.
    code, why, lines = _run("--fetch_weights", download_timeout_s, {"TQDM_MININTERVAL": "1"})
    if why == "cancelled":
        return SetupResult(Problem("cancelled"))
    if why == "timeout":
        return SetupResult(Problem("download_failed", {"reason": "no answer in time"}))
    if code != 0:
        return SetupResult(Problem("download_failed", {"reason": _last_useful(lines, code)}))

    on_stage("test")
    code, why, lines = _run("--self_test", test_timeout_s)
    if why == "cancelled":
        return SetupResult(Problem("cancelled"))
    if why == "timeout":
        return SetupResult(Problem("test_timeout", {"minutes": f"{test_timeout_s / 60:g}"}))
    if code != 0:
        return SetupResult(_selftest_failure(lines, code))

    on_stage("check")
    status = check_local_tracking(path, cancel=cancel)
    if status.problem is not None and status.problem.code == "cancelled":
        return SetupResult(status.problem)
    return SetupResult(status=status)
