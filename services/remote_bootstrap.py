"""Cross-platform bootstrap logic for AllWell remote-execution hosts.

The thin ``bootstrap_remote.sh`` (Linux / macOS / Git Bash) and
``bootstrap_remote.ps1`` (native Windows PowerShell) wrappers each
``exec`` this module. All the actual work — remote probes, miniforge
install, env create, file sync, bandwidth measurement, ``remotes.toml``
generation — lives here so the two wrappers stay three-liners and there
is exactly one source of truth.

The remote machine is still expected to be Linux: the probe / install
scripts this module ships over SSH are bash. What changed in v5.0.1 is
where the *orchestration* runs — Python, instead of bash on the local
machine.

Usage::

    python services/remote_bootstrap.py <ssh-alias> [--force]
"""

from __future__ import annotations

import argparse
import os
import shlex
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, replace
from pathlib import Path


# Repo root resolved from this file's location. Used to locate the
# required pipeline files to sync to the remote (and, when frozen, resolves
# to _MEIPASS since this module ships at _MEIPASS/services/remote_bootstrap.py).
REPO_ROOT = Path(__file__).resolve().parent.parent


def _required_files() -> tuple[str, ...]:
    """The files the remote needs, from the ONE source of truth:
    ``services.remote_runner._REQUIRED_REMOTE_FILES``.

    Previously this module carried its own ``REQUIRED_FILES`` tuple that was
    supposed to stay "in lockstep" with the runner's — it silently drifted to a
    stale 4-of-14 subset. The actual provisioning sync delegates to
    ``RemoteRunner.sync_required_files`` (which uses the runner's list), so this
    accessor makes the bootstrap's preflight check and log count read from that
    same list — they can no longer disagree. Imported lazily, with REPO_ROOT on
    ``sys.path`` (the bash/PowerShell wrappers add it; the frozen launcher adds
    _MEIPASS), matching :func:`sync_required_files`."""
    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
    # start-up: the environment or sys.path is set first
    from services.remote_runner import _REQUIRED_REMOTE_FILES
    return _REQUIRED_REMOTE_FILES

ENV_NAME = "allwell"
#: The second env, for Cellpose (``requirements-remote-cellpose.txt``): a Torch new enough to run Cellpose-SAM in
#: bfloat16, which ``allwell`` cannot hold beside TensorFlow 2.13. A Cellpose or nanowell run uses it when it is
#: installed (``services.remote_conda.cellpose_env_selector``) and ``allwell`` otherwise.
CELLPOSE_ENV_NAME = "allwell-cellpose"
CELLPOSE_REQUIREMENTS = "requirements-remote-cellpose.txt"
REMOTE_HOME_REPO = "~/allwell"
REMOTE_STAGING = "~/.allwell-staging"
REMOTE_MINIFORGE = "~/miniforge3"
REMOTE_PYTHON = "~/miniforge3/envs/allwell/bin/python"


def say(msg: str) -> None:
    # ``sys.stdout`` can be None. A frozen windowed (console=False) PyInstaller
    # build nulls it, and this module runs inside exactly that process: the
    # Remotes dialog spawns the bundle with the ``--run-bootstrap`` sentinel and
    # reads the pipe it attached to fd 1. The launcher repairs the streams
    # before loading this module, but reaching for ``.isatty()`` on the bare
    # attribute is what turns a missing repair into an AttributeError on the
    # first message, so check before writing rather than after.
    out = sys.stdout
    if out is None:
        return
    # ANSI cyan label, no colour on Windows cmd (which doesn't render
    # ANSI without `os.system("")` warming it up). Keep it simple.
    if os.name != "nt" and out.isatty():
        out.write(f"\033[1;36m[bootstrap]\033[0m {msg}\n")
    else:
        out.write(f"[bootstrap] {msg}\n")
    out.flush()


# ── v5.2.11: debug log file ────────────────────────────────────────────────


_LOG_FILE: object | None = None  # the open file or None


def _quietly(what: str, fn, *args) -> None:
    """Run *fn*, and on failure leave a breadcrumb instead of nothing.

    This is the local twin of ``util.aw_safe.swallowed``, and it is local on
    purpose. Everything this module imports at module scope is stdlib: it is
    loaded by file path out of the frozen bundle
    (``all_well_launcher._dispatch``, the ``--run-bootstrap`` sentinel), and it
    puts ``REPO_ROOT`` on ``sys.path`` lazily, inside the functions that need
    it. An ``import util.aw_safe`` up here would run before that ever happens.

    The failures it covers are the log tee's own writes and flushes, where the
    thing that failed *is* the reporting channel — so the note goes to the real
    stderr, which is the one stream this class has not wrapped.
    """
    try:
        fn(*args)
    except Exception as exc:  # noqa: BLE001 - the reporting channel is what failed
        try:
            sys.__stderr__.write(f"[bootstrap] {what} failed: {exc!r}\n")
        except Exception:  # noqa: BLE001 - nothing left to report to
            pass


class _TeeStream:
    """File-like that writes to both a primary stream (real stdout /
    stderr) and a secondary log file. Installed as ``sys.stdout`` and
    ``sys.stderr`` so every Python ``print`` / ``say`` ends up in the
    bootstrap log alongside what the user sees on screen.

    Subprocesses (``_ssh_run`` capture=True / capture=False) still
    write to the OS-level fd 1/2 — we tee their output explicitly
    after each call by writing ``result.stdout`` / ``result.stderr``
    to the log too. Capture=False (streaming) sites have been
    converted to capture=True so their output is also in the log.

    ``primary`` may be None — a frozen windowed build nulls the standard
    streams, and while the launcher repairs ``sys.stdout`` / ``sys.stderr``
    before this module loads, it cannot repair a stream that was never
    handed to us. A None primary degrades to log-file-only rather than
    raising out of every write, which would take the whole bootstrap down
    for the sake of output nobody can see anyway.
    """

    def __init__(self, primary, log_file) -> None:
        self._primary = primary
        self._log = log_file

    def write(self, data: str) -> int:
        if self._primary is not None:
            self._primary.write(data)
            _quietly("tee flush", self._primary.flush)
        _quietly("tee write", self._log.write, data)
        _quietly("tee flush", self._log.flush)
        return len(data)

    def flush(self) -> None:
        if self._primary is not None:
            _quietly("tee flush", self._primary.flush)
        _quietly("tee flush", self._log.flush)

    def fileno(self) -> int:
        if self._primary is None:
            raise OSError("bootstrap tee has no primary stream to report an fd for")
        return self._primary.fileno()

    def isatty(self) -> bool:
        return getattr(self._primary, "isatty", lambda: False)()


def _log_to_file(text: str) -> None:
    """Append free-form text to the bootstrap log, if open.

    Subprocess output (probe results, ssh stderr from check=False
    calls) goes here so the log contains everything the bootstrap
    saw on the remote — not just the local say() messages.
    """
    if _LOG_FILE is None:
        return

    def _append() -> None:
        _LOG_FILE.write(text if text.endswith("\n") else text + "\n")
        _LOG_FILE.flush()

    _quietly("log append", _append)


_BOOTSTRAP_LOG_RETENTION = 20


def _prune_bootstrap_logs(log_dir: Path, keep: int = _BOOTSTRAP_LOG_RETENTION) -> int:
    """Delete the oldest ``bootstrap-*.log`` files, keeping the newest *keep*.

    A fresh log is written on every bootstrap invocation and they were never
    reaped, so the log folder grew without bound (audit X15). Called
    before opening the new log, with ``keep`` counting the survivors *before*
    today's file is added (so the directory settles at ``keep + 1``). Pure /
    best-effort — a delete failure is ignored, never blocks bootstrap. Returns
    the number removed.
    """
    try:
        logs = sorted(log_dir.glob("bootstrap-*.log"))
    except OSError:
        return 0
    if len(logs) <= keep:
        return 0
    removed = 0
    for stale in logs[:len(logs) - keep]:   # oldest first (timestamped names sort)
        try:
            stale.unlink()
            removed += 1
        except OSError:
            pass
    return removed


def _boot_log_line() -> str:
    """Where the app that launched this bootstrap says its startup and crash log
    is, and whether that file exists right now.

    The app exports the path as ``ALLWELL_BOOT_LOG`` before it can start any
    child process. A user who finds bootstrap logs but no crash log beside them
    can open this file and read where the crash log actually went — or that the
    app never created one — instead of anyone guessing.
    """
    raw = os.environ.get("ALLWELL_BOOT_LOG", "")
    if not raw:
        return "app boot log: not reported (bootstrap not started by the app)"
    try:
        exists = Path(raw).exists()
    except OSError as exc:
        return f"app boot log: {raw} (could not check: {exc})"
    return f"app boot log: {raw} ({'exists' if exists else 'MISSING'})"


def _open_log_file() -> tuple[Path, object] | tuple[None, None]:
    """Open a per-invocation bootstrap log file,
    ``bootstrap-<timestamp>.log``, in :func:`util.state_dir.gui_state_dir`
    (``%LOCALAPPDATA%\\allwell`` / ``~/.allwell``) on the LOCAL machine. Returns ``(path, file_handle)`` or ``(None, None)`` on
    failure (logging should never block bootstrap).

    Local-only by design: the user asked for a debug log they can
    inspect on their own machine, not a remote-side artefact. Old logs
    are capped at :data:`_BOOTSTRAP_LOG_RETENTION` (audit X15) so the
    cache directory can't grow without bound.
    """
    try:
        # The same folder the app's startup and crash log uses, so the two are
        # always found together (``util/state_dir.py`` explains why they once
        # were not).
        if str(REPO_ROOT) not in sys.path:
            sys.path.insert(0, str(REPO_ROOT))
        # start-up: the environment or sys.path is set first
        from util.state_dir import gui_state_dir
        log_dir = gui_state_dir()
        log_dir.mkdir(parents=True, exist_ok=True)
        _prune_bootstrap_logs(log_dir)
        stamp = time.strftime("%Y%m%dT%H%M%S")
        path = log_dir / f"bootstrap-{stamp}.log"
        fh = open(path, "w", encoding="utf-8", buffering=1)
        return path, fh
    except OSError:
        return None, None


# ── data types ─────────────────────────────────────────────────────────────


@dataclass
class HostProbe:
    """Summary of what's already present on the remote.

    Populated by :func:`probe_host` from a single ssh round-trip. Drives
    the conditional install / sync / env-creation logic below.
    """

    has_conda: bool
    has_repo: bool
    has_env: bool
    tensorflow_version: str  # empty string if not importable
    stardist_ok: bool
    gpu_visible: bool
    python_version: str  # from the env's python, empty if env missing
    pip_in_progress: bool = False
    """True iff a detached pip install from a previous bootstrap
    invocation is still running on the remote. Drives the v5.1.1
    'resume tailing instead of restart' behavior in
    :func:`install_pip_deps`."""
    missing_modules: tuple[str, ...] = ()
    """Modules of :data:`REQUIRED_IMPORTS` the env cannot find. ``("?",)``
    when the env's python could not be run to answer."""
    off_pin: tuple[str, ...] = ()
    """Pins of :data:`VERSION_PINS` the env does not hold, as ``dist==pin``
    (installed at another version, or not at all). ``("?",)`` when the env's
    python could not be run to answer."""
    cellpose_env: bool = False
    """Whether the ``allwell-cellpose`` env (:data:`CELLPOSE_ENV_NAME`) exists."""
    cellpose_missing_modules: tuple[str, ...] = ()
    """Modules of :data:`CELLPOSE_REQUIRED_IMPORTS` that env cannot find (``("?",)``: could not ask)."""
    cellpose_off_pin: tuple[str, ...] = ()
    """Pins of :data:`CELLPOSE_VERSION_PINS` that env does not hold (``("?",)``: could not ask)."""
    cellpose_cuda: str = ""
    """``"True"`` / ``"False"``: whether that env's Torch sees a GPU; ``"?"`` when it could not be asked, ``""`` without
    the env."""
    cellpose_pip_in_progress: bool = False
    """A detached install into that env, from an earlier bootstrap, still running."""
    pip_failed: bool = False
    """The last pip install into ``allwell`` failed (its ``.pip_failed`` marker
    is present): the install runs again whatever the module probe says."""
    cellpose_pip_failed: bool = False
    """The same for the ``allwell-cellpose`` env (``.pip_cellpose_failed``)."""
    tracking_missing_modules: tuple[str, ...] = ()
    """Modules of :data:`TRACKING_REQUIRED_IMPORTS` the ``allwell-cellpose`` env cannot find (``("?",)``: could not
    ask, or the env is absent)."""
    tracking_off_pin: tuple[str, ...] = ()
    """Pins of :data:`TRACKING_VERSION_PINS` that env does not hold (``("?",)``: could not ask, or the env is absent)."""
    tracking_pip_in_progress: bool = False
    """A detached tracking install (tag ``pip_tracking``), from an earlier bootstrap, still running."""
    tracking_pip_failed: bool = False
    """The last tracking install failed (its ``.pip_tracking_failed`` marker is present)."""


# ── argv ───────────────────────────────────────────────────────────────────


def _argv_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="bootstrap_remote",
        description=(
            "One-time idempotent setup of an AllWell remote-execution host. "
            "Probes the remote, installs miniforge / the conda env if missing, "
            "syncs the four required pipeline files, measures bandwidth, and "
            "writes a [remote.<alias>] block to remotes.toml in the app's folder "
            "(~/.allwell, or %%LOCALAPPDATA%%\\allwell on Windows)."
        ),
    )
    p.add_argument("alias", help="The SSH alias of the remote host.")
    p.add_argument(
        "--force",
        action="store_true",
        help=(
            "Remove the existing miniforge install + conda env on the remote "
            "before reinstalling. Use when the remote env is suspected corrupt."
        ),
    )
    return p


# ── ssh helpers ────────────────────────────────────────────────────────────


def _ssh_binary() -> str:
    """Return the ssh executable to use.

    Defers to ``services.remote_config.resolve_ssh_binary``, which
    discovers Git for Windows' ssh.exe at whichever install root the
    user actually picked (system-wide, 32-bit, per-user under
    ``%LOCALAPPDATA%``, scoop, etc.) instead of hardcoding
    ``C:\\Program Files\\Git\\usr\\bin``. Keeps the bootstrap and the
    runner using identical binaries for ControlMaster (POSIX) and
    accept-new (everywhere) consistency.
    """
    sys.path.insert(0, str(REPO_ROOT))
    # replaced by tests: or by the app, at the module that defines the name
    from services.remote_config import resolve_ssh_binary
    return resolve_ssh_binary()


def _rsync_binary() -> str:
    """Return the rsync executable to use.

    Defers to ``services.remote_config.resolve_rsync_binary`` which
    probes multiple common Windows install locations (Git for Windows,
    cwRsync, MSYS2, Cygwin) and raises a clear ``FileNotFoundError``
    with installation guidance when rsync is missing — Git for Windows
    does NOT bundle rsync by default, which used to surface as a
    cryptic ``[WinError 2] The system cannot find the file specified``
    deep inside the bandwidth probe.
    """
    sys.path.insert(0, str(REPO_ROOT))
    # replaced by tests: or by the app, at the module that defines the name
    from services.remote_config import resolve_rsync_binary
    return resolve_rsync_binary()


def _to_rsync_path(p: Path | str) -> str:
    """Translate a local-OS path to the form rsync expects.

    POSIX: ``str(p)`` unchanged. Windows: drive letter rewritten as
    ``/c/Users/foo`` so the Cygwin-based rsync from Git for Windows
    accepts it.
    """
    if os.name != "nt":
        return str(p)
    abs_p = Path(p).resolve()
    drive, rest = os.path.splitdrive(str(abs_p))
    if drive:
        return "/" + drive[0].lower() + rest.replace("\\", "/")
    return str(abs_p).replace("\\", "/")


def _ssh_run(
    alias: str, remote_argv: list[str], *, check: bool = True,
    input: str | None = None, capture: bool = True,
    ssh_key_path: str = "",
) -> subprocess.CompletedProcess:
    """Run ``ssh <alias> <remote_argv>`` and return the result.

    v5.2.2: ``ssh_key_path`` is threaded through every bootstrap ssh
    call so a host whose only accepted credential is the wizard-
    generated ``~/.ssh/allwell_<alias>`` key can be re-bootstrapped
    after the wizard has set things up. When unset (typical first-
    bootstrap path), ssh falls back to its default identity search /
    ``~/.ssh/config`` exactly as before.

    v5.2.3: passes ``StrictHostKeyChecking=accept-new``. The bootstrap
    feeds the probe script in via ``input=...``, so ssh's stdin is a
    pipe — no place to prompt the user for "do you trust this host?".
    On a fresh ``known_hosts`` ssh would then exit 255 with the
    cryptic "Host key verification failed" message. ``accept-new``
    auto-trusts the host on first contact and enforces normal
    key-change detection on subsequent connects. ``ConnectTimeout``
    is set so a misconfigured / unreachable host fails fast instead
    of hanging on TCP-syn retries for the kernel default (~75s).

    v5.2.8: ``BatchMode=yes`` so an authentication failure produces a
    readable "Permission denied" exit code instead of dropping the
    user into an interactive password prompt that AllWell can't help
    them satisfy. Aligned with every other ssh invocation in the
    framework — the project's policy is "never store passwords; if
    keys don't work we want to see why, not endlessly retype". If
    the user genuinely needs password auth, ssh-copy-id (run by the
    user in their own terminal as the Setup SSH Key wizard's Step 2)
    handles that one-shot interaction.
    """
    sys.path.insert(0, str(REPO_ROOT))
    # start-up: the environment or sys.path is set first
    from services.remote_config import keepalive_options, known_hosts_options, require_alias
    from services.remote_transport import guard_script, pack_for_login_shell
    require_alias(alias)
    # A script on stdin is grouped, and a command line packed, so neither runs if it arrives cut or re-parsed
    # (``remote_transport.guard_script`` / ``pack_for_login_shell``): Git for Windows' ssh.exe re-parses long command
    # lines, and a remote shell runs whatever prefix of a script reaches it.
    if list(remote_argv) == ["bash", "-s"]:
        if input is not None:
            input = guard_script(input)
    elif remote_argv:
        remote_argv = [pack_for_login_shell(" ".join(str(a) for a in remote_argv))]
    cmd = [_ssh_binary(), *known_hosts_options()]
    if ssh_key_path:
        cmd += ["-i", str(Path(ssh_key_path).expanduser())]
    cmd += [
        "-o", "StrictHostKeyChecking=accept-new",
        "-o", "ConnectTimeout=15",
        "-o", "BatchMode=yes",
        *keepalive_options(),   # a dead link mid-install is noticed in ~2 min
        alias, *remote_argv,
    ]
    # v5.2.11: tee subprocess output into the bootstrap log. For
    # capture=True, we write stdout/stderr to the log after the call
    # completes. For capture=False (streaming installs), the child
    # writes directly to the terminal — _TeeStream-based capture
    # doesn't reach the child's fd 1/2. The log still records the
    # local say() narration that brackets each step.
    _log_to_file(f"$ {' '.join(shlex.quote(c) for c in cmd)}")
    # v5.x.x: pass input as bytes, not as a text-mode string. Python's
    # text=True writes translate ``\n`` → ``os.linesep`` when feeding
    # the subprocess stdin pipe, so on Windows the LF-only bash
    # heredocs (``_PROBE_SCRIPT`` et al.) arrive at the remote with
    # ``\r\n`` and bash bails with
    # ``bash: line 1: $'\r': command not found``. Run binary, then
    # decode stdout/stderr back to ``str`` (and any
    # ``CalledProcessError`` fields too) so the rest of the bootstrap
    # — which expects text-mode return values — keeps working.
    input_bytes = input.encode("utf-8") if input is not None else None
    result = subprocess.run(
        cmd,
        capture_output=capture,
        check=False,
        input=input_bytes,
    )
    stdout = (result.stdout.decode("utf-8", errors="replace")
              if isinstance(result.stdout, (bytes, bytearray)) else "")
    stderr = (result.stderr.decode("utf-8", errors="replace")
              if isinstance(result.stderr, (bytes, bytearray)) else "")
    if check and result.returncode != 0:
        raise subprocess.CalledProcessError(
            result.returncode, cmd, output=stdout, stderr=stderr,
        )
    if capture:
        if stdout:
            _log_to_file(f"--- stdout ---\n{stdout.rstrip()}")
        if stderr:
            _log_to_file(f"--- stderr ---\n{stderr.rstrip()}")
        _log_to_file(f"--- exit {result.returncode} ---")
        return subprocess.CompletedProcess(
            result.args, result.returncode, stdout, stderr,
        )
    return result


def _load_existing_key(alias: str) -> str:
    """Read ``ssh_key_path`` for ``alias`` from the user's remotes.toml.

    Returns "" when no entry exists yet (the typical first-time
    bootstrap case — the user hasn't run the wizard or hand-set a
    key). Best-effort: any TOML parse error is swallowed and we
    behave as "no key configured" so a broken config doesn't block
    bootstrap from making progress.
    """
    # Late import: this script is the bootstrap entry point and runs
    # from a wrapper that adds services/ to sys.path; at module-top
    # time the path may not include it yet.
    sys.path.insert(0, str(REPO_ROOT))
    try:
        # replaced by tests: or by the app, at the module that defines the name
        from services.remote_config import get_remote
        host = get_remote(alias)
    except Exception:  # best-effort
        return ""
    return host.ssh_key_path if host is not None else ""


def _refused_target(alias: str) -> str:
    """Why nothing can be bootstrapped under *alias*, or ``""``: its saved entry is left out of the servers, or there is no saved entry and *alias* itself is one ssh would read as an option."""
    sys.path.insert(0, str(REPO_ROOT))
    # start-up: the environment or sys.path is set first
    from services.remote_config import EntryRefused, alias_refusal, get_remote
    try:
        saved = get_remote(alias)
    except EntryRefused as exc:
        return str(exc)
    except (ValueError, OSError):  # an unreadable file is not this check's to report (``_load_existing_key``)
        saved = None
    return "" if saved is not None else alias_refusal(alias)


# ── probes ─────────────────────────────────────────────────────────────────


# Bash snippet that finds and sources the right conda.sh wherever conda
# actually lives on the remote. Prepended to every heredoc that needs
# ``conda activate``. Necessary because the probe accepts EITHER
# ``$HOME/miniforge3`` (the bootstrap's install target) OR a pre-
# existing system conda — but the install / activate scripts used to
# hard-code ``$HOME/miniforge3``, which broke on hosts whose conda
# lives elsewhere (HPC modules, ``/opt/conda`` admin installs, etc.).
#
# Discovery order:
#   1. ``$HOME/miniforge3/bin/conda`` — the bootstrap's preferred path.
#   2. ``conda`` on PATH (system / admin conda); use ``conda info --base``
#      to resolve its actual root.
#
# If neither works the host's ``has_conda=true`` probe was lying;
# exit 1 with a clear diagnostic instead of letting bash blow up on
# an "ambiguous redirect" or "command not found".
_LOCATE_CONDA_SH = r"""
_aw_locate_conda_sh() {
    if [ -f "$HOME/miniforge3/etc/profile.d/conda.sh" ]; then
        printf '%s\n' "$HOME/miniforge3/etc/profile.d/conda.sh"
        return 0
    fi
    if command -v conda >/dev/null 2>&1; then
        local base
        base=$(conda info --base 2>/dev/null) || base=""
        if [ -n "$base" ] && [ -f "$base/etc/profile.d/conda.sh" ]; then
            printf '%s\n' "$base/etc/profile.d/conda.sh"
            return 0
        fi
    fi
    return 1
}
_AW_CONDA_SH=$(_aw_locate_conda_sh) || {
    echo "[bootstrap-remote] could not locate conda.sh — has the probe lied?" >&2
    echo "[bootstrap-remote] checked: \$HOME/miniforge3/etc/profile.d/conda.sh and \$(conda info --base)" >&2
    exit 1
}
# shellcheck disable=SC1090
source "$_AW_CONDA_SH"
"""


#: Every distribution ``requirements-remote.txt`` installs on a Linux remote,
#: mapped to the module a run imports it as. The probe reports which of these
#: the env cannot find, and :func:`install_pip_deps` installs whenever any is
#: missing. It used to skip the whole install as soon as ``tensorflow``
#: imported, so an env built before Cellpose joined the requirements — or one
#: whose Torch half failed to install — reported ready on every later bootstrap
#: and the run then died on ``from cellpose import models`` on the compute node.
#: ``tests/test_bootstrap_probes_every_requirement.py`` holds this roster
#: against the requirements file, so a package added there without a row here
#: fails the suite instead of going unprobed.
REQUIRED_IMPORTS: dict[str, str] = {
    "tensorflow": "tensorflow",
    "keras": "keras",
    "protobuf": "google.protobuf",
    "csbdeep": "csbdeep",
    "stardist": "stardist",
    "numba": "numba",
    "llvmlite": "llvmlite",
    "tifffile": "tifffile",
    "imagecodecs": "imagecodecs",
    "pandas": "pandas",
    "typing-extensions": "typing_extensions",
    "torch": "torch",
    "torchvision": "torchvision",
    "cellpose": "cellpose",
    "exceptiongroup": "exceptiongroup",
}

#: Requirement lines the probe deliberately does not look for, each with why.
NOT_PROBED: dict[str, str] = {
    "tensorflow-macos": "installed only on macOS arm64; a remote host is Linux",
    "tensorflow-metal": "installed only on macOS arm64; a remote host is Linux",
    "tomli": "installed only on Python < 3.11, where tomllib is missing",
}

#: Distributions whose installed *version* the probe checks, not only that they import: a package whose
#: behaviour depends on its major version. Cellpose 4 ships different models from Cellpose 3, so an env still on
#: Cellpose 3 imports ``cellpose`` happily and then refuses Cellpose-SAM on the compute node; a version off its pin
#: makes the bootstrap install, which moves it to the pin. ``tests/test_bootstrap_probes_every_requirement.py``
#: holds each against ``requirements-remote.txt``.
VERSION_PINS: dict[str, str] = {
    "cellpose": "4.1.1",
}

#: What ``requirements-remote-cellpose.txt`` installs, by the module a run imports it as: the probe of the
#: ``allwell-cellpose`` env, as :data:`REQUIRED_IMPORTS` is of ``allwell``'s, and held against the file by the same test.
CELLPOSE_REQUIRED_IMPORTS: dict[str, str] = {
    "tifffile": "tifffile",
    "imagecodecs": "imagecodecs",
    "pandas": "pandas",
    "torch": "torch",
    "torchvision": "torchvision",
    "cellpose": "cellpose",
    "exceptiongroup": "exceptiongroup",
    "numpy": "numpy",
    "opencv-python-headless": "cv2",
}
CELLPOSE_NOT_PROBED: dict[str, str] = {
    "tomli": "installed only on Python < 3.11, where tomllib is missing",
}
#: Versions the ``allwell-cellpose`` probe checks: Torch, because bfloat16 is the reason the env exists and Torch
#: 2.0 cannot run Cellpose-SAM in it; Cellpose, so both envs run the same model and post-processing.
CELLPOSE_VERSION_PINS: dict[str, str] = {
    "torch": "2.4.1",
    "cellpose": "4.1.1",
}

#: Cell tracking's own requirements file, installed into the ``allwell-cellpose`` env by a step of its own with its own
#: ``pip_tracking`` markers, so that a failed install leaves the Cellpose env ready and only tracking unavailable.
TRACKING_REQUIREMENTS = "requirements-remote-tracking.txt"
#: What that file installs, by the module a run imports it as: the tracking step's probe, held against the file by
#: ``tests/test_track_env.py``. Deliberately not part of ``CELLPOSE_REQUIRED_IMPORTS``: that roster is what a Cellpose
#: run needs, and a host without Trackastra still runs Cellpose.
TRACKING_REQUIRED_IMPORTS: dict[str, str] = {
    "trackastra": "trackastra",
    "motile": "motile",
}
#: Versions the tracking probe checks: the two pins whose neighbouring releases break ``ilp`` or demand a commercial
#: solver (see the comments in the requirements file).
TRACKING_VERSION_PINS: dict[str, str] = {
    "trackastra": "0.5.3",
    "motile": "0.4.0",
}

#: Prints the comma-joined ``dist==pin`` arguments whose installed version is not the pin (or not installed). No
#: single quotes: it is embedded in one.
_OFF_PIN_PY = (
    "import sys, importlib.metadata as m\n"
    "def off(spec):\n"
    "    dist, pin = spec.split(\"==\")\n"
    "    try:\n"
    "        return m.version(dist) != pin\n"
    "    except m.PackageNotFoundError:\n"
    "        return True\n"
    "print(\",\".join(s for s in sys.argv[1:] if off(s)))\n"
)

#: Prints the comma-joined modules among its arguments that the interpreter
#: cannot **import**. Found is not importable: ``find_spec`` locates an
#: installed-but-broken module — a compiled extension built against another
#: numpy, the imagecodecs case that has happened — so a probe built on it
#: reported the env complete, the bootstrap skipped the install, and the run
#: died on its first import. Each module is imported in a process of its own,
#: so Torch and TensorFlow never have to share one and one failure cannot hide
#: the rest. No single quotes: it is embedded in one.
_MISSING_MODULES_PY = (
    "import subprocess, sys; "
    'print(",".join(m for m in sys.argv[1:] '
    'if subprocess.run([sys.executable, "-c", "import " + m], '
    'capture_output=True, timeout=600).returncode))'
)

_PROBE_SCRIPT = r"""
set -u
MINIFORGE_DIR="$HOME/miniforge3"
REPO_DIR="$HOME/allwell"
ENV_NAME=allwell

has_conda() {
    if command -v conda >/dev/null 2>&1; then return 0; fi
    if [ -x "$MINIFORGE_DIR/bin/conda" ]; then return 0; fi
    return 1
}

# Output is a series of key=value lines that the local Python parses.
echo "has_conda=$(has_conda && echo true || echo false)"
echo "has_repo=$([ -d "$REPO_DIR" ] && echo true || echo false)"

ENV_PRESENT=false
TF_VERSION=
STARDIST_OK=false
GPU_VISIBLE=false
PY_VERSION=
MISSING_MODULES=
OFF_PIN=

if has_conda; then
    # v5.2.4: same discovery as the install scripts — prefer miniforge
    # in $HOME, fall back to a system conda's `conda info --base`. The
    # || true tolerates a host where the source itself fails (PATH
    # conda only), since `conda env list` works off PATH regardless.
    CONDA_SH=""
    if [ -f "$MINIFORGE_DIR/etc/profile.d/conda.sh" ]; then
        CONDA_SH="$MINIFORGE_DIR/etc/profile.d/conda.sh"
    elif command -v conda >/dev/null 2>&1; then
        _base=$(conda info --base 2>/dev/null || echo "")
        if [ -n "$_base" ] && [ -f "$_base/etc/profile.d/conda.sh" ]; then
            CONDA_SH="$_base/etc/profile.d/conda.sh"
        fi
    fi
    if [ -n "$CONDA_SH" ]; then
        # shellcheck disable=SC1090
        . "$CONDA_SH" 2>/dev/null || true
    fi
    if conda env list 2>/dev/null | awk '{print $1}' | grep -qx "$ENV_NAME"; then
        ENV_PRESENT=true
        conda activate "$ENV_NAME" 2>/dev/null || true
        PY_VERSION=$(python -c 'import sys; print(sys.version.split()[0])' 2>/dev/null || true)
        TF_VERSION=$(python -c 'import tensorflow as tf; print(tf.__version__)' 2>/dev/null || true)
        if [ -n "$TF_VERSION" ]; then
            GPU_VISIBLE=$(python -c 'import tensorflow as tf; print(bool(tf.config.list_physical_devices("GPU")))' 2>/dev/null || echo False)
        fi
        if python -c 'import stardist' 2>/dev/null; then
            STARDIST_OK=true
        fi
        # "?" when the env's python cannot run at all: unknown reads as missing.
        MISSING_MODULES=$(python -c '__MISSING_MODULES_PY__' __REQUIRED_MODULES__ 2>/dev/null || echo "?")
        OFF_PIN=$(python -c '__OFF_PIN_PY__' __VERSION_PINS__ 2>/dev/null || echo "?")
    fi
fi

# The Cellpose env, read the same way: present, what it cannot import, what is off its pins, and whether its Torch
# sees a GPU ("?" when its python cannot run). Read after allwell's, since activating it replaces that env.
CP_ENV_PRESENT=false
CP_ABSENT=
CP_OFF=
CP_CUDA=
TR_ABSENT="?"
TR_OFF="?"
if has_conda && conda env list 2>/dev/null | awk '{print $1}' | grep -qx "__CP_ENV__"; then
    CP_ENV_PRESENT=true
    conda activate "__CP_ENV__" 2>/dev/null || true
    CP_ABSENT=$(python -c '__MISSING_MODULES_PY__' __CP_REQUIRED_MODULES__ 2>/dev/null || echo "?")
    CP_OFF=$(python -c '__OFF_PIN_PY__' __CP_VERSION_PINS__ 2>/dev/null || echo "?")
    CP_CUDA=$(python -c 'import torch; print(torch.cuda.is_available())' 2>/dev/null || echo "?")
    # Cell tracking lives in that same env: what it cannot import, and what is off its pins ("?" on a host with no
    # Cellpose env, or whose python cannot run).
    TR_ABSENT=$(python -c '__MISSING_MODULES_PY__' __TR_REQUIRED_MODULES__ 2>/dev/null || echo "?")
    TR_OFF=$(python -c '__OFF_PIN_PY__' __TR_VERSION_PINS__ 2>/dev/null || echo "?")
fi
echo "cellpose_env=$CP_ENV_PRESENT"
echo "cellpose_missing_modules=$CP_ABSENT"
echo "cellpose_off_pin=$CP_OFF"
echo "cellpose_cuda=$CP_CUDA"
echo "tracking_missing_modules=$TR_ABSENT"
echo "tracking_off_pin=$TR_OFF"

echo "has_env=$ENV_PRESENT"
echo "tensorflow_version=$TF_VERSION"
echo "stardist_ok=$STARDIST_OK"
echo "gpu_visible=$GPU_VISIBLE"
echo "python_version=$PY_VERSION"
echo "missing_modules=$MISSING_MODULES"
echo "off_pin=$OFF_PIN"

# v5.1.1: detect a still-running detached pip install from a prior
# bootstrap. The marker is written by install_pip_deps; we only
# consider it "in progress" if the recorded PID is still alive.
PIP_RUNNING_MARKER="$HOME/.allwell-staging/.pip_running"
PIP_IN_PROGRESS=false
if [ -f "$PIP_RUNNING_MARKER" ]; then
    pid_val=$(cat "$PIP_RUNNING_MARKER" 2>/dev/null || true)
    if [ -n "$pid_val" ] && kill -0 "$pid_val" 2>/dev/null; then
        PIP_IN_PROGRESS=true
    fi
fi
echo "pip_in_progress=$PIP_IN_PROGRESS"
# A failed install leaves its marker until the next install starts, so a
# bootstrap that skipped pip would leave it for ever — and the run's env guard
# (services/remote_conda.aw_env_ready) refuses an env whose last install failed.
echo "pip_failed=$([ -f "$HOME/.allwell-staging/.pip_failed" ] && echo true || echo false)"
echo "cellpose_pip_failed=$([ -f "$HOME/.allwell-staging/.pip_cellpose_failed" ] && echo true || echo false)"
CP_PIP_MARKER="$HOME/.allwell-staging/.pip_cellpose_running"
CP_PIP_IN_PROGRESS=false
if [ -f "$CP_PIP_MARKER" ]; then
    pid_val=$(cat "$CP_PIP_MARKER" 2>/dev/null || true)
    if [ -n "$pid_val" ] && kill -0 "$pid_val" 2>/dev/null; then
        CP_PIP_IN_PROGRESS=true
    fi
fi
echo "cellpose_pip_in_progress=$CP_PIP_IN_PROGRESS"
# Cell tracking's own install markers (tag pip_tracking), read like the Cellpose ones.
echo "tracking_pip_failed=$([ -f "$HOME/.allwell-staging/.pip_tracking_failed" ] && echo true || echo false)"
TR_PIP_MARKER="$HOME/.allwell-staging/.pip_tracking_running"
TR_PIP_IN_PROGRESS=false
if [ -f "$TR_PIP_MARKER" ]; then
    pid_val=$(cat "$TR_PIP_MARKER" 2>/dev/null || true)
    if [ -n "$pid_val" ] && kill -0 "$pid_val" 2>/dev/null; then
        TR_PIP_IN_PROGRESS=true
    fi
fi
echo "tracking_pip_in_progress=$TR_PIP_IN_PROGRESS"
"""
_PROBE_SCRIPT = (_PROBE_SCRIPT
                 .replace("__MISSING_MODULES_PY__", _MISSING_MODULES_PY)
                 .replace("__REQUIRED_MODULES__", " ".join(REQUIRED_IMPORTS.values()))
                 .replace("__OFF_PIN_PY__", _OFF_PIN_PY)
                 .replace("__VERSION_PINS__", " ".join(f"{d}=={v}" for d, v in VERSION_PINS.items()))
                 .replace("__CP_ENV__", CELLPOSE_ENV_NAME)
                 .replace("__CP_REQUIRED_MODULES__", " ".join(CELLPOSE_REQUIRED_IMPORTS.values()))
                 .replace("__CP_VERSION_PINS__", " ".join(f"{d}=={v}" for d, v in CELLPOSE_VERSION_PINS.items()))
                 .replace("__TR_REQUIRED_MODULES__", " ".join(TRACKING_REQUIRED_IMPORTS.values()))
                 .replace("__TR_VERSION_PINS__", " ".join(f"{d}=={v}" for d, v in TRACKING_VERSION_PINS.items())))


def probe_host(alias: str, *, ssh_key_path: str = "") -> HostProbe:
    """Single-ssh-round-trip probe of the remote's current state."""
    say(f"Probing {alias} for existing setup…")
    result = _ssh_run(
        alias, ["bash", "-s"],
        input=_PROBE_SCRIPT, check=True,
        ssh_key_path=ssh_key_path,
    )
    fields: dict[str, str] = {}
    for line in result.stdout.splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            fields[k.strip()] = v.strip()

    def _bool(key: str) -> bool:
        return fields.get(key, "").lower() == "true"

    return HostProbe(
        has_conda=_bool("has_conda"),
        has_repo=_bool("has_repo"),
        has_env=_bool("has_env"),
        tensorflow_version=fields.get("tensorflow_version", ""),
        stardist_ok=_bool("stardist_ok"),
        gpu_visible=_bool("gpu_visible"),
        python_version=fields.get("python_version", ""),
        pip_in_progress=_bool("pip_in_progress"),
        missing_modules=tuple(
            m for m in fields.get("missing_modules", "").split(",") if m),
        off_pin=tuple(m for m in fields.get("off_pin", "").split(",") if m),
        cellpose_env=_bool("cellpose_env"),
        cellpose_missing_modules=tuple(m for m in fields.get("cellpose_missing_modules", "").split(",") if m),
        cellpose_off_pin=tuple(m for m in fields.get("cellpose_off_pin", "").split(",") if m),
        cellpose_cuda=fields.get("cellpose_cuda", ""),
        cellpose_pip_in_progress=_bool("cellpose_pip_in_progress"),
        pip_failed=_bool("pip_failed"),
        cellpose_pip_failed=_bool("cellpose_pip_failed"),
        tracking_missing_modules=tuple(m for m in fields.get("tracking_missing_modules", "").split(",") if m),
        tracking_off_pin=tuple(m for m in fields.get("tracking_off_pin", "").split(",") if m),
        tracking_pip_in_progress=_bool("tracking_pip_in_progress"),
        tracking_pip_failed=_bool("tracking_pip_failed"),
    )


# ── install steps ─────────────────────────────────────────────────────────


#: The file the bootstrap writes into the miniforge it installs. Only a ``~/miniforge3`` holding it is ever removed:
#: one without it is someone's own conda, with their own environments, whether or not this probe found it on the PATH.
MINIFORGE_MARKER = ".allwell-installed"

#: Shell: remove ``$MINIFORGE_DIR`` only when this app installed it; otherwise say so and exit 3 (*stop*) or carry on
#: (*keep*). Used by the install (a clean reinstall) and by ``--force``.
_MINIFORGE_REMOVAL = r"""
if [ -d "$MINIFORGE_DIR" ]; then
    if [ -f "$MINIFORGE_DIR/__MARKER__" ]; then
        echo "[bootstrap-remote] removing the miniforge All-Well installed at $MINIFORGE_DIR" >&2
        rm -rf --one-file-system -- "$MINIFORGE_DIR"
    else
        echo "[bootstrap-remote] NOT removing $MINIFORGE_DIR: All-Well did not install it (it has no __MARKER__)," \
             "so it may be your own conda and its environments. Remove or rename it yourself if you meant to." >&2
        __ON_FOREIGN__
    fi
fi
""".replace("__MARKER__", MINIFORGE_MARKER)


def miniforge_removal_shell(*, on_foreign: str) -> str:
    """:data:`_MINIFORGE_REMOVAL` with *on_foreign* (``"exit 3"`` or ``":"``) for a miniforge this app did not
    install."""
    return _MINIFORGE_REMOVAL.replace("__ON_FOREIGN__", on_foreign)


def install_miniforge_if_missing(
    alias: str, probe: HostProbe, force: bool, *, ssh_key_path: str = "",
) -> None:
    """Install miniforge under ``$HOME/miniforge3`` on the remote.

    Idempotent: skipped when the probe found an existing conda unless
    ``force`` is set, in which case the existing install is removed and
    a fresh one is laid down.
    """
    if probe.has_conda and not force:
        say("miniforge already present on remote — skipping install")
        return

    install_script = r"""
set -euo pipefail
MINIFORGE_DIR="$HOME/miniforge3"
""" + miniforge_removal_shell(on_foreign="exit 3") + r"""
UNAME="$(uname -s)-$(uname -m)"
INSTALLER="/tmp/miniforge-${UNAME}.sh"
URL="https://github.com/conda-forge/miniforge/releases/latest/download/Miniforge3-${UNAME}.sh"
if command -v curl >/dev/null 2>&1; then
    curl -fsSL "$URL" -o "$INSTALLER"
elif command -v wget >/dev/null 2>&1; then
    wget -q "$URL" -O "$INSTALLER"
else
    echo "Need curl or wget on remote to fetch miniforge" >&2
    exit 1
fi
bash "$INSTALLER" -b -p "$MINIFORGE_DIR"
touch "$MINIFORGE_DIR/__MARKER__"
rm -f "$INSTALLER"
""".replace("__MARKER__", MINIFORGE_MARKER)
    say("Installing miniforge on remote (this is the big one-time download)…")
    _ssh_run(
        alias, ["bash", "-s"],
        input=install_script, check=True, capture=False,
        ssh_key_path=ssh_key_path,
    )


def force_clean_script() -> str:
    """The bash ``--force`` runs to clear a suspect install off the remote.

    The env is NOT always under ``~/miniforge3``. On a host with a pre-existing
    system conda the bootstrap's ``conda create -n allwell`` lands in the first
    writable envs dir, which is typically ``~/.conda/envs/allwell`` — so
    removing ``~/miniforge3`` alone left the env in place, and ``--force`` did
    not do what its help text promises ("Use when the remote env is suspected
    corrupt"). The prefix is resolved through conda and removed too, and
    anything that is not the env's own directory is refused. Both envs, ``allwell`` and ``allwell-cellpose``.
    """
    # start-up: this file is run by path, where sys.path holds services/ and not the repository root
    from services.remote_conda import CONDA_ENV_SHELL_HELPERS

    envs = f"{ENV_NAME} {CELLPOSE_ENV_NAME}"
    return (
        CONDA_ENV_SHELL_HELPERS
        + r"""
for ENV_NAME in __ENVS__; do""".replace("__ENVS__", envs) + r"""
AW_PREFIX="$(aw_env_prefix "$ENV_NAME" 2>/dev/null || true)"
[ -n "$AW_PREFIX" ] || AW_PREFIX="$(aw_env_stale_dir "$ENV_NAME" || true)"
if [ -n "$AW_PREFIX" ]; then
    case "$AW_PREFIX" in
        */envs/"$ENV_NAME")
            echo "[bootstrap-remote] --force: removing env at $AW_PREFIX" >&2
            rm -rf --one-file-system -- "$AW_PREFIX"
            ;;
        *)
            echo "[bootstrap-remote] --force: refusing to remove unexpected" \
                 "path $AW_PREFIX — remove it by hand if you meant to" >&2
            ;;
    esac
fi
done
MINIFORGE_DIR="$HOME/miniforge3"
""" + miniforge_removal_shell(on_foreign=":") + r"""
# The app's own code versions, not ~/allwell as a whole: the project folder is where the app syncs its code, and
# anything else in it is not the app's to remove.
if [ -d "$HOME/allwell/code" ] && [ ! -L "$HOME/allwell/code" ]; then
    echo "[bootstrap-remote] --force: removing All-Well's code versions in ~/allwell/code" >&2
    rm -rf --one-file-system -- "$HOME/allwell/code"
fi
"""
    )


def env_setup_script(env_name: str = ENV_NAME) -> str:
    """The bash the remote runs to create the env + staging dirs.

    Split out from :func:`ensure_env_and_staging` so it can be run against a
    stub conda and a scratch HOME — the create-or-repair decision it encodes is
    the part that strands users when it is wrong, and it is not testable
    through an ssh call.
    """
    # v5.2.4: prepend conda.sh discovery so this works whether the host
    # has miniforge at $HOME or a pre-existing system conda elsewhere
    # (HPC modules, /opt/conda, etc.). Without it, install_miniforge_
    # if_missing is correctly skipped for the system-conda case but the
    # next step here used to fail with "source: no such file or
    # directory" on $HOME/miniforge3/etc/profile.d/conda.sh.

    # start-up: this file is run by path, where sys.path holds services/ and not the repository root
    from services.remote_conda import CONDA_ENV_SHELL_HELPERS

    return (
        f"set -euo pipefail\nENV_NAME={env_name}\n"
        + _LOCATE_CONDA_SH
        + CONDA_ENV_SHELL_HELPERS
        + r"""

# Staging dirs always exist after this.
mkdir -p "$HOME/.allwell-staging/datasets" "$HOME/.allwell-staging/runs"

# Placeholder repo dir so rsync has somewhere to land.
mkdir -p "$HOME/allwell"

# Whether the env exists is conda's own question — a prefix is an environment
# iff it holds conda-meta/history. The old check ("is the name in conda env
# list") answered a different one, and the gap between them stranded users: a
# creation that failed part-way leaves a directory that conda will neither run
# in nor create over, so every run failed on EnvironmentLocationNotFound and
# every re-bootstrap failed behind it on conda's own "prefix already exists" —
# a message that names the problem without saying what to do about it.
#
# The bootstrap does not delete the directory. Removing data on someone's
# cluster account is the user's call, not a side effect of pressing Bootstrap:
# whatever is in there is unreadable to us, and a wrong guess about which
# directory is disposable is unrecoverable. Stop instead, and print the one
# command that unblocks it.
AW_PREFIX="$(aw_env_prefix "$ENV_NAME")"
if aw_env_is_valid "$AW_PREFIX"; then
    echo "[bootstrap-remote] env '$ENV_NAME' already present at $AW_PREFIX" >&2
else
    AW_STALE="$(aw_env_stale_dir "$ENV_NAME" || true)"
    if [ -n "$AW_STALE" ]; then
        echo "[bootstrap-remote] ACTION REQUIRED: $AW_STALE exists but is not" \
             "a conda environment (it has no conda-meta/history)." >&2
        echo "[bootstrap-remote]   An env creation there failed part-way — on" \
             "a cluster a full home-directory quota is the usual cause." >&2
        echo "[bootstrap-remote]   conda will neither run in it nor create" \
             "over it, so bootstrap cannot continue." >&2
        echo "[bootstrap-remote]   Run this on $(hostname), then press" \
             "Bootstrap again:" >&2
        echo "[bootstrap-remote]     rm -rf $AW_STALE" >&2
        echo "[bootstrap-remote]   Check your quota first (quota -s, or du -sh" \
             "\$HOME) — if that is what stopped the install, it will stop the" \
             "next one too." >&2
        exit 1
    fi
    echo "[bootstrap-remote] creating conda env '$ENV_NAME' (python 3.10.14)…" >&2
    conda create -y -n "$ENV_NAME" python=3.10.14 setuptools=69.5.1 \
        "numpy>=1.24,<1.25" scipy scikit-image matplotlib pillow imageio h5py \
        tomli -c conda-forge >&2
fi
"""
    )


def ensure_env_and_staging(
    alias: str, probe: HostProbe, force: bool, *, ssh_key_path: str = "",
) -> None:
    """Make the conda env + staging directories if missing.

    The env's heavyweight pip dependencies (TensorFlow, StarDist, etc.)
    are installed by :func:`install_pip_deps` after the required files
    have been rsynced to the remote — that way pip can read
    ``requirements.txt`` from disk.
    """
    say("Ensuring conda envs + staging dirs on remote…")
    # The same create-or-repair script for both envs: the Cellpose env gets the same python and scientific stack,
    # so a count differs between them only by the model's precision.
    for env_name in (ENV_NAME, CELLPOSE_ENV_NAME):
        _ssh_run(
            alias, ["bash", "-s"],
            input=env_setup_script(env_name), check=True, capture=False,
            ssh_key_path=ssh_key_path,
        )


def sync_required_files(alias: str, *, ssh_key_path: str = "") -> None:
    """Rsync the required pipeline files to ``~/allwell/`` on the remote.

    Delegates to :class:`services.remote_runner.RemoteRunner` so the
    runner's per-run sync helper and this one-shot bootstrap call use
    exactly the same code path AND the same file list
    (``_REQUIRED_REMOTE_FILES``) — no duplicate rsync logic, no manifest
    drift, no Windows-path-translation bug that affects one but not the other.
    """
    # Import locally so the script works even if services/ isn't on
    # sys.path (the bash/PowerShell wrappers add it).
    sys.path.insert(0, str(REPO_ROOT))
    # start-up: the environment or sys.path is set first
    from services.remote_config import RemoteHost
    from services.remote_runner import RemoteRunner

    say(f"Syncing {len(_required_files())} required pipeline files → {alias}:~/allwell/")
    # v5.2.2: include ssh_key_path so rsync's underlying ssh transport
    # picks up the wizard-generated key. Without this, sync would
    # bare-ssh and fail with "Permission denied" on hosts that only
    # accept the new key.
    host = RemoteHost(
        name=alias, ssh_alias=alias, ssh_key_path=ssh_key_path,
    )
    # Into ``~/allwell`` itself, not a run's version directory: the env install
    # below reads ``requirements-remote.txt`` from there.
    RemoteRunner(host).sync_required_files(log_fn=lambda m: sys.stdout.write(m), versioned=False)


def pip_install_script(env_name: str = ENV_NAME, requirements: str = "requirements-remote.txt",
                       tag: str = "pip") -> str:
    """The bash that pip-installs *requirements* into conda env *env_name*, detached, with its markers named by
    *tag* in the staging dir (``.<tag>_running`` / ``_done`` / ``_failed`` / ``_install.log``). ``allwell`` keeps
    the names it always had (``pip``); the Cellpose env's are ``pip_cellpose``, so the two installs never read each
    other's markers and a bootstrap re-attaches to the one that is still running."""
    return ("set -euo pipefail\n" + _LOCATE_CONDA_SH + _PIP_INSTALL_BODY
            .replace("__ENV__", env_name).replace("__TAG__", tag).replace("__REQ__", requirements))


_PIP_INSTALL_BODY = r"""
conda activate __ENV__
STAGING="$HOME/.allwell-staging"
mkdir -p "$STAGING"
PIPLOG="$STAGING/.__TAG___install.log"
RUNNING="$STAGING/.__TAG___running"
DONE="$STAGING/.__TAG___done"
FAILED="$STAGING/.__TAG___failed"

REQ_FILE="$HOME/allwell/__REQ__"
if [ -f "$REQ_FILE" ]; then
    # If a previous bootstrap left pip running in the background, just
    # tail its log — don't start a second pip in parallel.
    if [ -f "$RUNNING" ] && kill -0 "$(cat "$RUNNING")" 2>/dev/null; then
        echo "[bootstrap-remote] pip install already running (pid $(cat "$RUNNING")); tailing log…" >&2
        tail -n +1 --pid="$(cat "$RUNNING")" -f "$PIPLOG"
        if [ -f "$DONE" ]; then exit 0; fi
        if [ -f "$FAILED" ]; then exit 1; fi
        # Process exited but no marker — treat as failure.
        echo "[bootstrap-remote] pip process gone but no done/failed marker — investigate $PIPLOG" >&2
        exit 1
    fi
    rm -f "$DONE" "$FAILED"
    : > "$PIPLOG"
    # Launch pip detached. Use a subshell so the PID we capture is the
    # one whose stdout/stderr lands in PIPLOG.
    (
        ( pip install --no-build-isolation -r "$REQ_FILE" \
            > "$PIPLOG" 2>&1 && touch "$DONE" ) \
        || touch "$FAILED"
        rm -f "$RUNNING"
    ) </dev/null > /dev/null 2>&1 &
    PIP_PID=$!
    echo "$PIP_PID" > "$RUNNING"
    echo "[bootstrap-remote] pip running detached as pid $PIP_PID; tailing log…" >&2
    tail -n +1 --pid="$PIP_PID" -f "$PIPLOG"
    wait "$PIP_PID" || true
    if [ -f "$DONE" ]; then exit 0; fi
    exit 1
else
    echo "ERROR: $REQ_FILE not found on remote." >&2
    echo "(v5.2.1 split the GUI superset off into requirements.txt;" >&2
    echo " the headless deps live in requirements-remote.txt — make" >&2
    echo " sure your local working copy has that file and re-run bootstrap.)" >&2
    exit 1
fi
"""


def install_pip_deps(
    alias: str, probe: HostProbe, *, ssh_key_path: str = "",
) -> None:
    """Pip-install ``requirements.txt`` in the conda env.

    Skipped when the probe found tensorflow *and* every other module in
    :data:`REQUIRED_IMPORTS` — the install is the most expensive part of
    bootstrap, and re-doing it on every invocation would make
    ``--force``-less re-runs unbearably slow. Anything missing runs it:
    pip leaves the packages already at their pins alone and adds the rest.

    v5.1.1: the pip install is wrapped in ``nohup`` and redirected to a
    log file, with a ``.pip_running`` marker on the remote. If the SSH
    session drops mid-install, pip keeps going. The local side tails
    the log file (or detects the marker on the next bootstrap and
    resumes tailing) so the user sees progress restore without losing
    the 10–30 minute install. The local ssh waits for the pip process
    to exit so the synchronous code path stays as it was on a stable
    connection.
    """
    if probe.tensorflow_version and not probe.missing_modules and not probe.off_pin and not probe.pip_failed:
        say(
            f"Remote already has tensorflow {probe.tensorflow_version} and "
            "every other pipeline package at its pin — skipping pip install."
        )
        return
    if probe.pip_failed:
        say("The last pip install on the remote failed (~/.allwell-staging/.pip_failed) — running it again.")
    elif probe.tensorflow_version:
        wrong = ([f"is missing {', '.join(probe.missing_modules)}"] if probe.missing_modules else []) + (
            [f"is not at {', '.join(probe.off_pin)}"] if probe.off_pin else [])
        say(
            f"Remote has tensorflow {probe.tensorflow_version} but "
            f"{' and '.join(wrong)} — installing "
            "requirements-remote.txt (packages already at their pinned "
            "versions are left as they are)."
        )
    if probe.pip_in_progress:
        say(
            "A previous bootstrap left pip running detached on the remote. "
            "Re-attaching to its log instead of starting a second install."
        )

    # The wrapper: nohup keeps pip alive past SSH hangup; .pip_running
    # tells the next bootstrap to tail rather than restart; .pip_done /
    # .pip_failed are the terminal markers. We `wait` on pip in the
    # foreground so the local user sees real-time output, but if ssh
    # drops the wait dies and pip continues to completion.
    # v5.2.4: same conda.sh discovery treatment as ensure_env_and_staging
    # so a host using a system / non-miniforge conda doesn't fail here
    # after install_miniforge_if_missing was correctly skipped.
    pip_script = pip_install_script()
    say(
        "Installing pip dependencies on remote (detached; tails log to local). "
        "If the SSH connection drops, pip keeps running and the next bootstrap "
        "resumes tailing."
    )
    _ssh_run(
        alias, ["bash", "-s"],
        input=pip_script, check=True, capture=False,
        ssh_key_path=ssh_key_path,
    )


def install_cellpose_deps(
    alias: str, probe: HostProbe, *, ssh_key_path: str = "",
) -> None:
    """Pip-install ``requirements-remote-cellpose.txt`` into the ``allwell-cellpose`` env, as :func:`install_pip_deps`
    does ``allwell``'s: skipped when the probe found the env with every module and pin, detached and re-attachable
    otherwise. A failure here is not the bootstrap's: Cellpose and nanowell runs fall back to ``allwell`` (float32) on
    a host without a usable Cellpose env, so it is said and the bootstrap goes on."""
    if probe.cellpose_env and not probe.cellpose_missing_modules and not probe.cellpose_off_pin \
            and not probe.cellpose_pip_failed:
        say(f"Remote {CELLPOSE_ENV_NAME} env already has every package at its pin — skipping its pip install.")
        return
    if probe.cellpose_pip_in_progress:
        say(f"A previous bootstrap left the {CELLPOSE_ENV_NAME} pip install running; re-attaching to its log.")
    say(f"Installing {CELLPOSE_REQUIREMENTS} into the {CELLPOSE_ENV_NAME} env (Torch with bfloat16 for Cellpose; "
        "detached, as above).")
    result = _ssh_run(
        alias, ["bash", "-s"],
        input=pip_install_script(CELLPOSE_ENV_NAME, CELLPOSE_REQUIREMENTS, "pip_cellpose"),
        check=False, capture=False, ssh_key_path=ssh_key_path,
    )
    if result.returncode != 0:
        say(f"WARNING: installing {CELLPOSE_REQUIREMENTS} failed (exit {result.returncode}); the log is "
            f"~/.allwell-staging/.pip_cellpose_install.log on the remote. Cellpose and nanowell runs will use the "
            f"{ENV_NAME} env (float32) until a bootstrap installs it.")


def install_tracking_deps(alias: str, probe: HostProbe, *, ssh_key_path: str = "") -> bool:
    """Pip-install ``requirements-remote-tracking.txt`` into the ``allwell-cellpose`` env, with markers of its own
    (``pip_tracking``). Returns whether cell tracking is installed there. Never raises for a failed install and never
    touches a ``pip_cellpose`` marker, so a failure leaves the Cellpose env ready and tracking unavailable. Not
    attempted into a Cellpose env that is itself absent, incomplete or failed, since the install would build on it."""
    if (not probe.cellpose_env or probe.cellpose_missing_modules or probe.cellpose_off_pin
            or probe.cellpose_pip_failed):
        say("the Cellpose environment is not complete, so cell tracking was not installed")
        return False
    if not probe.tracking_missing_modules and not probe.tracking_off_pin and not probe.tracking_pip_failed:
        say(f"Remote {CELLPOSE_ENV_NAME} env already has the cell tracking packages at their pins — skipping.")
        return True
    if probe.tracking_pip_in_progress:
        say("A previous bootstrap left the cell tracking pip install running; re-attaching to its log.")
    say(f"Installing {TRACKING_REQUIREMENTS} into the {CELLPOSE_ENV_NAME} env (cell tracking; detached, as above).")
    result = _ssh_run(
        alias, ["bash", "-s"],
        input=pip_install_script(CELLPOSE_ENV_NAME, TRACKING_REQUIREMENTS, "pip_tracking"),
        check=False, capture=False, ssh_key_path=ssh_key_path,
    )
    if result.returncode != 0:
        say(f"WARNING: installing {TRACKING_REQUIREMENTS} failed (exit {result.returncode}); the log is "
            f"~/.allwell-staging/.pip_tracking_install.log on the remote. Cellpose runs are unaffected; cell tracking "
            f"is unavailable on this host until a bootstrap installs it.")
        return False
    return True


def tracking_prepare_script() -> str:
    """The bash that makes a host ready to track: in the ``allwell-cellpose`` env and the synced ``~/allwell``
    folder, fetch Trackastra's weights, then run the self-test. ``set -e`` ends it at the first failing line."""
    return ("set -euo pipefail\n" + _LOCATE_CONDA_SH
            + f"conda activate {CELLPOSE_ENV_NAME}\n"
            + 'cd "$HOME/allwell"\n'
            + "python -m pipeline.tracking --fetch_weights\n"
            + "python -m pipeline.tracking --self_test\n")


def prepare_tracking(alias: str, *, ssh_key_path: str = "") -> bool:
    """Fetch the tracking weights and self-test the install, on the login node; returns whether both succeeded.

    Output goes to the bootstrap log (``capture=False``). A failure is said and is not the bootstrap's, and it
    cannot touch the Cellpose env: nothing here writes a Cellpose marker."""
    result = _ssh_run(
        alias, ["bash", "-s"], input=tracking_prepare_script(),
        check=False, capture=False, ssh_key_path=ssh_key_path,
    )
    if result.returncode != 0:
        say(f"WARNING: cell tracking is not ready on this host (exit {result.returncode}): the weights could not "
            "be fetched or the self-test failed; see the lines above. Cellpose runs are unaffected.")
        return False
    return True


def cellpose_cuda_note(probe: HostProbe) -> str:
    """What to say about the Cellpose env's GPU, read by a probe after its install: ``""`` when it sees one or the
    host has none to see. Its Torch's CUDA 12 wheels need a recent NVIDIA driver, and on an older one Torch runs on
    the CPU — Cellpose would then be slower in its own env than in ``allwell``."""
    if not probe.cellpose_env or probe.cellpose_cuda == "True" or not probe.gpu_visible:
        return ""
    return (f"WARNING: the {CELLPOSE_ENV_NAME} env's Torch cannot see the GPU (torch.cuda.is_available() is "
            f"{probe.cellpose_cuda or '?'}) though {ENV_NAME}'s TensorFlow can — most often an NVIDIA driver older than "
            f"its CUDA 12 build needs (525 or later). Cellpose would run on the CPU there. Update the driver, or remove "
            f"the env (conda env remove -n {CELLPOSE_ENV_NAME}) so Cellpose runs in {ENV_NAME} on the GPU.")


# ── bandwidth probe ────────────────────────────────────────────────────────


#: Longest the 50 MB bandwidth probe may take before it is called failed.
BANDWIDTH_PROBE_TIMEOUT_S = 600


def measure_bandwidth(alias: str, *, ssh_key_path: str = "") -> float:
    """50 MB throwaway-file upload; return Mbps as a float.

    Uses a random-bytes payload so deflate / dedup heuristics in the SSH
    cipher or filesystem don't make the result optimistic.

    v5.2.2: when ssh_key_path is set, rsync gets ``-e "ssh -i <key>"``
    so the underlying ssh transport uses the wizard-generated key
    instead of falling back to ssh's default identity search. The
    cleanup ssh call gets the same -i treatment.
    """
    say("Measuring upload bandwidth (50 MB throwaway)…")
    with tempfile.NamedTemporaryFile(prefix="allwell-bw-", suffix=".bin", delete=False) as fh:
        # 50 MB of os.urandom in 1 MB chunks — cheap on modern CPUs, no
        # disk allocation surprises.
        for _ in range(50):
            fh.write(os.urandom(1024 * 1024))
        local_probe = Path(fh.name)
    # v5.2.3: pass StrictHostKeyChecking=accept-new + ConnectTimeout
    # through rsync's underlying ssh too, matching the policy in
    # _ssh_run. Without these, a first-contact bootstrap survives
    # probe_host (because that ssh now has accept-new) only to fail
    # again here at the bandwidth probe, where rsync uses its own ssh.
    # v5.x.x: use ``resolve_ssh_for_rsync`` (NOT a literal "ssh") so
    # the ssh binary comes from the same MSYS / Cygwin runtime as the
    # rsync we're about to invoke. Otherwise on Windows the runner's
    # earlier sync_required_files succeeds (it uses the paired
    # resolver) but the bandwidth probe falls back to PATH's ssh
    # (usually Git for Windows', a different MSYS instance than
    # MSYS2's rsync) and ``dup() in/out/err failed`` kills the fork
    # → rsync exit 12 / ``connection unexpectedly closed``.
    sys.path.insert(0, str(REPO_ROOT))
    # start-up: the environment or sys.path is set first
    from services.remote_config import keepalive_options, known_hosts_options, resolve_ssh_for_rsync
    from services.remote_transport import rsync_remote
    # replaced by tests: or by the app, at the module that defines the name
    from util.bounded_run import run_bounded
    rsync_argv = [_rsync_binary(), "-a"]
    ssh_inner = [
        resolve_ssh_for_rsync(),
        # Quoted here, as the key path is below: the -e string is split by rsync, and a profile path with a space
        # would otherwise reach ssh as two files.
        *(shlex.quote(a) for a in known_hosts_options()),
        "-o", "StrictHostKeyChecking=accept-new",
        "-o", "ConnectTimeout=15",
        # v5.2.8: BatchMode=yes so rsync's transport ssh fails fast
        # with "Permission denied" instead of dropping the user into
        # an unsatisfiable password prompt mid-bandwidth-probe.
        "-o", "BatchMode=yes",
        *keepalive_options(),
    ]
    if ssh_key_path:
        # rsync uses an external ssh command set via -e. Shell-quote
        # the key path so a path with spaces survives the round-trip
        # through whatever shell rsync invokes underneath.
        expanded_key = str(Path(ssh_key_path).expanduser())
        ssh_inner += ["-i", shlex.quote(expanded_key)]
    # Quote the ssh binary path too — on Windows it can contain
    # spaces (``C:\Program Files\Git\usr\bin\ssh.exe``) and pacman /
    # cygwin paths can contain other shell metacharacters.
    rsync_argv += ["-e", " ".join(
        shlex.quote(a) if i == 0 else a
        for i, a in enumerate(ssh_inner)
    )]
    rsync_argv += [
        _to_rsync_path(local_probe),
        *rsync_remote(alias, "/tmp/allwell-bw-probe"),
    ]
    try:
        start = time.monotonic()
        run_bounded(
            rsync_argv,
            check=True,
            capture_output=True,
            # 50 MB at a slow 1 Mbit/s is under seven minutes; past ten the
            # link is not slow but stuck (review P3).
            timeout=BANDWIDTH_PROBE_TIMEOUT_S,
            # rsync's messages carry the remote path, which is UTF-8; a
            # bare ``text=True`` decodes it with the client's locale, so on
            # a cp1252 Windows box a CalledProcessError's stderr either
            # mojibakes or raises. This module stays stdlib-only (it is
            # loaded by file path out of the frozen bundle), so it spells
            # out what ``services.subprocess_text.TEXT_UTF8`` holds for the
            # rest of the app rather than importing it.
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        elapsed = max(time.monotonic() - start, 1e-6)
    finally:
        try:
            local_probe.unlink()
        except OSError:
            pass
        _ssh_run(
            alias, ["rm", "-f", "/tmp/allwell-bw-probe"],
            check=False, capture=True,
            ssh_key_path=ssh_key_path,
        )

    mbps = (50 * 8) / elapsed
    say(f"Upload bandwidth: {mbps:.1f} Mbps (50 MB in {elapsed:.2f}s)")
    return mbps


# ── remotes.toml generation ────────────────────────────────────────────────


def default_config_path() -> Path:
    """Where to write ``remotes.toml``: the file the app reads.

    :func:`services.remote_config.default_config_path` — ``remotes.toml`` in the
    app's folder, honouring ``$ALLWELL_REMOTES``. This used to resolve the path
    itself, by a rule that ignored ``$ALLWELL_REMOTES`` and could pick a
    different file from the one the app reads on Windows.
    """
    sys.path.insert(0, str(REPO_ROOT))
    # start-up: the environment or sys.path is set first
    from services.remote_config import default_config_path as app_config_path

    return app_config_path()


def write_or_update_remotes_toml(
    alias: str, probe: HostProbe, mbps: float, cfg_path: Path | None = None,
) -> tuple[Path, str, bool]:
    """Write a ``[remote.<alias>]`` block to the user's remotes.toml.

    Idempotent: re-runs with the same alias preserve any prior tuning
    the user did to the block (e.g. ``extra_args``) and only refresh
    ``measured_bandwidth_mbps`` + ``cpu_only`` from the latest probe.
    Returns ``(path, block_string, wrote_changes)``.

    Since v5.1.0 this delegates to
    :func:`services.remote_config.write_remote` so the bootstrap path
    and the GUI's "Manage Remotes" dialog produce byte-identical
    blocks.
    """
    # Late import so this module stays usable when services/ isn't on
    # sys.path yet (early in the wrapper script).
    sys.path.insert(0, str(REPO_ROOT))
    # start-up: the environment or sys.path is set first
    from services.remote_config import (
        RemoteHost, _format_block, get_remote, write_remote,
    )

    path = cfg_path or default_config_path()
    path.parent.mkdir(parents=True, exist_ok=True)

    # Start from any prior values for this alias (preserves the user's
    # extra_args / cache_budget_gb / remote_project_dir / compute_launcher /
    # ssh_key_path customisations across re-bootstraps — anything not
    # explicitly overridden below); fall back to defaults otherwise.
    prior = get_remote(alias, path=path)
    base = prior or RemoteHost(name=alias, ssh_alias=alias)
    # v5.2.9: do NOT overwrite ssh_alias with the section name. A user
    # may have set up `[remote.j]` with `ssh_alias = "jupyterhub"` so
    # the section is short to type but the ssh target matches their
    # ~/.ssh/config entry. Pre-v5.2.9 this `replace(base, ssh_alias=
    # alias)` clobbered the user's mapping and broke every subsequent
    # ssh attempt. The `base.ssh_alias or alias` fallback covers the
    # fresh-entry case (prior is None → base.ssh_alias == alias
    # already, so the `or` is a no-op).
    host = replace(
        base,
        name=alias,
        ssh_alias=base.ssh_alias or alias,
        remote_project_dir=base.remote_project_dir or REMOTE_HOME_REPO,
        remote_staging_dir=base.remote_staging_dir or REMOTE_STAGING,
        remote_python=base.remote_python or REMOTE_PYTHON,
        cpu_only=not probe.gpu_visible,
        measured_bandwidth_mbps=mbps,
    )
    block = _format_block(host)
    changed = write_remote(host, path=path)
    if changed:
        say(f"Wrote block for {alias} to {path}")
    else:
        say(f"Config block for {alias} already up to date in {path}")
    return path, block, changed


# ── orchestration ──────────────────────────────────────────────────────────


def main(argv: list[str] | None = None) -> int:
    args = _argv_parser().parse_args(argv)

    # v5.x.x: reconfigure stdout/stderr to UTF-8 with errors='replace'
    # BEFORE any output. On Windows, the default console codec is
    # cp1252 (or whichever ANSI codepage the user's locale picked),
    # which cannot encode the ``→`` / ``…`` / ``✓`` glyphs used in
    # the bootstrap's progress messages. Without this, the very first
    # say() that mentions a remote path crashes with
    # ``UnicodeEncodeError: 'charmap' codec can't encode character
    # '→'``. ``errors='replace'`` is a graceful-degradation
    # fallback for older Windows consoles that still can't render
    # UTF-8 even after reconfigure — the script keeps going and the
    # user sees a ``?`` instead of a crashed bootstrap.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
        except (AttributeError, OSError):  # Python <3.7, or already-wrapped stream
            pass

    # v5.2.11: open a per-invocation debug log on the LOCAL machine.
    # Tee Python stdout/stderr into it so every say(), every probe
    # result, and every ssh stderr ends up in the log alongside what
    # the user sees on screen. Logs are never auto-deleted — the user
    # asked for a debug log they can read after the fact, and they're
    # on a shared remote where they explicitly don't want automatic
    # deletions. The log directory (util.state_dir.gui_state_dir) is on the
    # user's LOCAL machine, so cleanup is their decision — the title bar's
    # storage button offers it.
    global _LOG_FILE
    log_path, _LOG_FILE = _open_log_file()
    if _LOG_FILE is not None:
        # Tee the *live* streams, not ``sys.__stdout__`` / ``sys.__stderr__``.
        # A frozen windowed build nulls the dunder pair and never restores it,
        # so teeing those wrapped None and every subsequent write — say(), the
        # probe results, the ssh stderr — raised AttributeError instead of
        # reaching the parent's pipe. util.frozen_io.ensure_std_streams (called
        # by the launcher's --run-bootstrap dispatch) repairs sys.stdout /
        # sys.stderr only, which is the pair that matters here.
        sys.stdout = _TeeStream(sys.stdout, _LOG_FILE)
        sys.stderr = _TeeStream(sys.stderr, _LOG_FILE)
        say(f"Debug log: {log_path}")
        _log_to_file(_boot_log_line())
        _log_to_file(
            f"=== bootstrap started at {time.strftime('%Y-%m-%d %H:%M:%S')} "
            f"alias={args.alias!r} force={args.force} ==="
        )

    # Sanity: make sure the required files actually exist locally before we go
    # through the trouble of probing the remote.
    missing = [f for f in _required_files() if not (REPO_ROOT / f).is_file()]
    if missing:
        print(
            f"ERROR: required pipeline files missing locally: {missing}",
            file=sys.stderr,
        )
        return 1

    if refused := _refused_target(args.alias):
        print(f"\nERROR: {refused}\n", file=sys.stderr)
        return 1

    # 0. v5.2.2: pick up any ssh_key_path the user already configured for
    # this alias (via the wizard, or by hand). When present every ssh /
    # rsync call in this bootstrap will pass -i <key>, so a host that
    # only accepts the wizard key still bootstraps successfully on a
    # second run. When absent (typical first bootstrap), behavior is
    # unchanged — ssh uses its default identity search / ~/.ssh/config.
    key_path = _load_existing_key(args.alias)
    if key_path:
        say(f"Using SSH key from remotes.toml: {key_path}")
    else:
        # v5.2.8: helpful guidance instead of a cryptic Permission
        # denied later. We don't refuse to proceed — ssh-agent /
        # default keys / SSH config IdentityFile entries are valid
        # paths a user might rely on — but we warn loudly so the
        # "wizard never finished saving" failure mode is obvious.
        say(
            f"No ssh_key_path configured for '{args.alias}' in remotes.toml. "
            "Bootstrap will attempt ssh-agent / default identities. "
            "If that fails with Permission denied, run the Setup SSH Key "
            "wizard from the AllWell GUI and OK the form to save the key."
        )

    # v5.2.9: the CLI argv (`args.alias`) is the [remote.<X>] SECTION
    # name in remotes.toml. The actual ssh-config target (what we pass
    # to `ssh`) is the `ssh_alias` field, which can differ — a user
    # named the section "j" but wired ssh_alias="jupyterhub.example.edu"
    # via their ~/.ssh/config. Resolve the ssh_alias so every ssh call
    # below targets the right host.
    ssh_target = args.alias
    sys.path.insert(0, str(REPO_ROOT))
    try:
        # replaced by tests: or by the app, at the module that defines the name
        from services.remote_config import get_remote
        host_entry = get_remote(args.alias)
    except Exception:  # best-effort
        host_entry = None
    if host_entry is not None and host_entry.ssh_alias:
        ssh_target = host_entry.ssh_alias
        if ssh_target != args.alias:
            say(
                f"[remote.{args.alias}] ssh_alias = {ssh_target!r}; "
                "using as ssh target."
            )

    # 1. Probe.
    # v5.2.8: the probe is the very first ssh call we make. If it fails
    # we surface a helpful diagnostic and exit 2 instead of letting the
    # bare CalledProcessError bubble up — the traceback dump is
    # confusing for non-Python users and obscures the real next step.
    # v5.2.9: target ssh_target (host.ssh_alias when known, else
    # args.alias), so a `[remote.j]` section with ssh_alias="jupyterhub"
    # actually ssh's to "jupyterhub", not "j".
    try:
        probe = probe_host(ssh_target, ssh_key_path=key_path)
    except subprocess.CalledProcessError as exc:
        stderr = (exc.stderr or "").strip()
        print(
            f"\nERROR: ssh to '{ssh_target}' failed (exit {exc.returncode}).\n",
            file=sys.stderr,
        )
        if stderr:
            print(f"  ssh said:\n    {stderr.replace(chr(10), chr(10) + '    ')}\n",
                  file=sys.stderr)
        print(
            "Most likely causes (in order):\n"
            f"  • No SSH key configured for '{args.alias}' in remotes.toml.\n"
            "    → Open AllWell → Manage Remotes → Edit → Setup SSH Key…\n"
            "      then OK the form to persist ssh_key_path.\n"
            "  • The wizard's key exists but isn't installed on the remote.\n"
            "    → Re-run the wizard's Step 2 (copy command in your terminal).\n"
            "  • Stale host key in ~/.ssh/known_hosts after host re-creation.\n"
            f"    → ssh-keygen -R {ssh_target}\n"
            "  • Network / DNS / firewall — verify with `ssh -v "
            f"{ssh_target} echo ok` in your terminal.",
            file=sys.stderr,
        )
        return 2
    say(
        f"Probe result: conda={probe.has_conda} env={probe.has_env} "
        f"repo={probe.has_repo} tf={probe.tensorflow_version or '-'} "
        f"gpu={probe.gpu_visible}"
    )

    # 2. Optional force-clean. We do this by re-probing as 'absent' so the
    #    install steps below behave as if it's a fresh host.
    if args.force:
        say("--force: removing existing miniforge + env on remote")
        # The env is NOT always under ~/miniforge3. On a host with a
        # pre-existing system conda the bootstrap's ``conda create -n allwell``
        # lands in the first writable envs dir, which is typically
        # ``~/.conda/envs/allwell`` — so removing ~/miniforge3 alone left the
        # env in place and --force did not do what its help text promises
        # ("Use when the remote env is suspected corrupt"). Resolve the prefix
        # through conda and remove that too, refusing anything that isn't the
        # env's own directory.
        cleaned = _ssh_run(
            ssh_target, ["bash", "-s"],
            input=force_clean_script(), check=False, capture=False,
            ssh_key_path=key_path,
        )
        if cleaned.returncode != 0:
            # Installing "fresh" over an env that is still there is how a
            # corrupt env survives --force; stop and say so (review P2).
            print(f"\nERROR: --force could not remove the existing env on {ssh_target} "
                  f"(exit {cleaned.returncode}); nothing was reinstalled. Fix the error above and run "
                  f"the bootstrap again.\n", file=sys.stderr)
            return 1
        probe = HostProbe(False, False, False, "", False, False, "")

    # 3. Install miniforge if missing.
    install_miniforge_if_missing(
        ssh_target, probe, args.force, ssh_key_path=key_path,
    )

    # 4. Ensure env + staging.
    ensure_env_and_staging(
        ssh_target, probe, args.force, ssh_key_path=key_path,
    )

    # 5. Sync required files. The most common Windows-specific
    # failure here is a missing rsync.exe — Git for Windows installs
    # ssh.exe but not rsync. ``resolve_rsync_binary`` raises
    # ``FileNotFoundError`` with installation guidance when that
    # happens; catch it so the user sees the actionable message
    # instead of a Python traceback.
    try:
        sync_required_files(ssh_target, ssh_key_path=key_path)
    except FileNotFoundError as exc:
        print(f"\nERROR: {exc}\n", file=sys.stderr)
        return 3

    # 6. Install pip deps (skipped only if nothing in REQUIRED_IMPORTS is missing), then the Cellpose env's, and say
    #    whether its Torch can see the GPU (asked again: the first probe ran before the install).
    install_pip_deps(ssh_target, probe, ssh_key_path=key_path)
    install_cellpose_deps(ssh_target, probe, ssh_key_path=key_path)
    try:
        after: HostProbe | None = probe_host(ssh_target, ssh_key_path=key_path)
    except subprocess.CalledProcessError:
        after = None
    note = cellpose_cuda_note(after) if after is not None else ""
    if note:
        say(note)
    # Cell tracking goes into the Cellpose env by a step of its own, judged by the probe taken after that env's install.
    if after is not None:
        if install_tracking_deps(ssh_target, after, ssh_key_path=key_path):
            prepare_tracking(ssh_target, ssh_key_path=key_path)
    else:
        say("cell tracking was not installed: the host could not be probed after the Cellpose install")

    # 7. Bandwidth probe. Also rsync-bound; same FileNotFoundError
    # catch as the sync step (covers the path where rsync was
    # installed between step 5 and step 7, which is mostly
    # theoretical but cheap to defend).
    try:
        mbps = measure_bandwidth(ssh_target, ssh_key_path=key_path)
    except FileNotFoundError as exc:
        print(f"\nERROR: {exc}\n", file=sys.stderr)
        return 3
    except (subprocess.TimeoutExpired, subprocess.CalledProcessError) as exc:
        # The host is set up by now; an unmeasured bandwidth only leaves the
        # upload estimate without a figure (0.0 is "not measured").
        say(f"WARNING: the bandwidth probe failed ({type(exc).__name__}); recording it as not measured.")
        mbps = 0.0

    # 8. Write remotes.toml. Uses the SECTION name (args.alias) so a
    # user who set up [remote.j] keeps that section, but
    # write_or_update_remotes_toml preserves any pre-existing
    # ssh_alias so the user's custom mapping survives.
    path, block, wrote = write_or_update_remotes_toml(args.alias, probe, mbps)

    # 9. Final report.
    print()
    print("──────────────────────────────────────────────────────────────────────────")
    print(f"Bootstrap complete for {args.alias}.")
    print()
    print("Try it:")
    print(f"    python scripts/allwell_remote.py --remote {args.alias} \\")
    print("        --input_dir <your-plate-dir> --output_dir ./results")
    print()
    print(f"Config file: {path}")
    print("Block:")
    print(block)
    print("──────────────────────────────────────────────────────────────────────────")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
