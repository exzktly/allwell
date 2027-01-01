"""How bytes and commands actually reach a remote host.

The transport layer under ``services/remote_runner.py``: what this rsync build
can be asked to do, how a path is quoted so a remote shell expands ``~`` rather
than making a directory called it, how a transfer is retried when the network
blinks, and how rsync's progress chatter is turned back into lines.

Extracted because it is a self-contained cluster — sixteen names depending on
nothing else in that module — and because that module carries a line budget
whose point is that a cohesive cluster leaves rather than the file growing
again.

Knows nothing about a *run*: no run id, no journal, no well, no plate. It moves
bytes between two paths, one of which may be on another machine.
Callers import these names from here, never through ``remote_runner``.
"""

from __future__ import annotations

import base64
import gzip
import logging
import os
import re
import shlex
import signal
import subprocess
import threading
import time
from collections.abc import Callable, Iterable
from functools import lru_cache
from pathlib import Path

from services.remote_config import (
    keepalive_options,
    known_hosts_options,
    RemoteHost,
    require_alias,
    resolve_rsync_binary,
    resolve_ssh_for_rsync,
    to_rsync_path,
    unattended_options,
)
from util.aw_safe import swallow, swallowed
from util.bounded_run import run_bounded
from services.subprocess_kill import own_process_group_kwargs
from services.subprocess_text import TEXT_UTF8

#: The real ``Popen`` class, captured at import. :func:`spawn_transfer` signals
#: a process *group* only for an object of this type.
_REAL_POPEN = subprocess.Popen

def _fmt_bytes(n: float) -> str:
    """Bytes at a unit a human reads without counting zeros.

    A fixed MB format renders every archive under a megabyte as "0 MB", which
    reads as a broken measurement rather than a small one — and the planner
    reports sizes for archives that legitimately span kilobytes to gigabytes.
    """
    for unit, scale in (("GB", 1024**3), ("MB", 1024**2), ("KB", 1024)):
        if n >= scale:
            return f"{n / scale:.1f} {unit}"
    return f"{int(n)} B"

def _fmt_secs(s: float) -> str:
    if s < 60:
        return f"{s:.0f}s"
    return f"{int(s // 60)}m{int(s % 60):02d}s"

#: The one argument :func:`_remote_quote` passes through unquoted: the env prefix the remote's env guard resolved
#: (``services.remote_conda._conda_env_guard``) for a run that prefers the Cellpose env, which only the remote shell
#: can know, so ``conda run -p`` must read it from the shell rather than from the argv.
AW_PREFIX_ARG = '"$AW_PREFIX"'

#: The other: the whole ``--track_python`` argument, with the interpreter the launch guard resolved for the tracking step
#: (``AW_TRACK_PY``, empty when the host's tracking environment is not ready). One word, flag and value together: as two
#: words an empty value is an empty argument, which older conda's ``conda run`` joins unquoted and so loses, leaving
#: ``--track_python`` with the next flag as its value. Single-quoted it would reach the host as the literal
#: ``$AW_TRACK_PY``, and the host would look for an interpreter of that name.
AW_TRACK_PY_ARG = '--track_python="$AW_TRACK_PY"'


def _remote_quote(s: str) -> str:
    """Shell-quote ``s`` for embedding in a remote bash command line,
    preserving leading-``~/`` expansion.

    Stock ``shlex.quote`` wraps everything in single quotes, which the
    remote bash treats as literal — so ``shlex.quote("~/foo")`` →
    ``'~/foo'``, and the remote ``mkdir -p '~/foo'`` creates a folder
    literally named ``~`` containing ``foo``. (This bit a user in
    v5.2.10 with a `[remote.j]` config whose ``remote_staging_dir`` was
    the default ``~/.allwell-staging``.)

    Fix: a leading ``~/`` is rewritten to ``"$HOME"`` followed by the
    single-quoted remainder. The remote bash expands ``$HOME`` inside
    the double-quoted half and keeps the rest literal:

        _remote_quote("~/foo bar")  →  '"$HOME"'\\''/foo bar'\\'
                                       ^^^^^^^^   ^^^^^^^^^^^^^
                                       expanded   literal (quoted)

    A bare ``~`` becomes ``"$HOME"`` directly. Everything else falls
    through to ``shlex.quote`` so spaces / metacharacters in regular
    paths stay safe.
    """
    if s == "~":
        return '"$HOME"'
    if s in (AW_PREFIX_ARG, AW_TRACK_PY_ARG):
        return s
    if s.startswith("~/"):
        return '"$HOME"' + shlex.quote(s[1:])
    return shlex.quote(s)

def _remote_join(remote_argv: list[str]) -> str:
    """Like ``shlex.join`` but tilde-aware. Use everywhere we build a
    remote command line for execution by the remote bash."""
    return " ".join(_remote_quote(a) for a in remote_argv)

@lru_cache(maxsize=1)
def _rsync_version() -> tuple[int, int, int]:
    """Parsed ``(major, minor, patch)`` of the local rsync, or ``(0, 0, 0)`` if it
    answered without one (macOS's openrsync). An answer is cached for the process
    lifetime; when rsync could not be asked this raises ``OSError`` or
    ``subprocess.SubprocessError``, which nothing caches, so the next call asks again.
    Shared by ``_rsync_supports_info_flag`` (≥ 3.1),
    ``_rsync_supports_append_verify`` (≥ 3.0) and :func:`rsync_remote`
    (≥ 3.2.4) so we don't fork+exec ``rsync --version`` for each."""
    result = run_bounded(
        [resolve_rsync_binary(), "--version"],
        capture_output=True, timeout=5, **TEXT_UTF8,
    )
    if result.returncode != 0:
        raise subprocess.CalledProcessError(result.returncode, "rsync --version")
    first_line = (result.stdout or "").splitlines()[0] if result.stdout else ""
    match = re.search(r"version\s+v?(\d+)\.(\d+)(?:\.(\d+))?", first_line)
    if not match:
        return (0, 0, 0)
    return int(match.group(1)), int(match.group(2)), int(match.group(3) or 0)

def _asked_rsync_version() -> tuple[int, int, int] | None:
    """:func:`_rsync_version`, or ``None`` when rsync could not be asked."""
    try:
        return _rsync_version()
    except (OSError, subprocess.SubprocessError):
        return None

def _rsync_supports_info_flag() -> bool:
    """Whether the local rsync accepts ``--info=...``.

    Added in rsync 3.1.0 (2013). macOS still ships the very old
    rsync 2.6.9 by default (Apple licensing — they froze before
    rsync went GPLv3); HPC clusters and minimal containers can
    have similar vintage. Those rsyncs reject ``--info=...`` with
    "rsync: --info=stats0: unknown option" → exit 1.

    Detected once at first call via ``rsync --version`` (which both
    old and new rsyncs support) and cached for the process lifetime.
    Returns False on any error so the caller defaults to the
    safer "omit --info" path.
    """
    return (_asked_rsync_version() or (0, 0, 0)) >= (3, 1)

def _rsync_progress_flags() -> list[str]:
    """Flags that make rsync narrate a transfer, for whatever rsync is here.

    ``--info=name1,stats2,progress2`` needs rsync ≥ 3.1.0. macOS ships 2.6.9 and
    that is the machine most runs are launched from, so on the common case the
    gate around ``--info`` fell through to **nothing at all** — rsync ran
    silently for the entire transfer. Everything downstream is driven off its
    output: ``_looks_like_rsync_filename`` turns per-file lines into
    ``[remote] ↑ <well>.zip`` (the Upload rail and the per-well "uploaded"
    colour), and the progress stream drives the transfer bar and the per-well
    pie slices. With no flags none of it fires, so a multi-hour upload showed
    ``Upload 0/N`` and an unchanged plate from the first second to the last,
    which is indistinguishable from a hang.

    ``-v`` and ``--progress`` both predate 3.0 and are what the old rsync
    understands: ``-v`` names each file as it goes, ``--progress`` emits the
    percentage stream. The parsers already accept both shapes.
    """
    if _rsync_supports_info_flag():
        return ["--info=name1,stats2,progress2"]
    return ["-v", "--progress"]

def _rsync_supports_append_verify() -> bool:
    """Whether the local rsync accepts ``--append-verify``.

    Added in rsync 3.0.0 (2008). macOS's bundled rsync 2.6.9 rejects
    it with "Unrecognized option --append-verify" → exit 1, which was
    the failure mode that motivated this probe (v5.2.14 user hit it
    on macOS). On legacy rsync we drop the flag entirely; ``--partial``
    alone is still enough to resume an interrupted transfer (just
    without the tail-checksum verification step)."""
    return (_asked_rsync_version() or (0, 0, 0)) >= (3, 0)

def _rsync_takes_several_sources() -> bool:
    """Whether one rsync command may name several remote sources. 2.6.9, which older macOS ships, prints its usage
    text for a second one and transfers nothing; 3.0 and later take them. An rsync of unknown version is given one."""
    return (_asked_rsync_version() or (0, 0, 0)) >= (3, 0)

def _rsync_ssh_transport(host: RemoteHost) -> list[str]:
    """Build the ``-e "ssh …"`` argument every rsync in this module
    should pass.

    rsync invokes ssh as a separate child process — it does NOT use
    the runner's ``host.ssh_argv()`` machinery. Without an explicit
    ``-e`` flag, rsync's ssh would:

    * **Skip the wizard-generated key.** v5.2.2 threaded ``ssh_key_path``
      through every direct ssh call, but the rsync calls in this module
      pass bare argv with no ``-i``, so rsync's underlying ssh falls
      through to ssh's default identity search and never tries
      ``~/.ssh/allwell_<alias>``. A keys-only remote then rejects the
      connection with "Permission denied".

    * **Refuse first-contact hosts.** No ``StrictHostKeyChecking=
      accept-new``, so a host that isn't in ``~/.ssh/known_hosts`` yet
      kills rsync with exit 255 "Host key verification failed", same
      class of failure the bootstrap's ``_ssh_run`` had before v5.2.3.

    v5.x.x: the ssh binary is pulled via :func:`resolve_ssh_for_rsync`
    (not :func:`resolve_ssh_binary`) so that on Windows we pick an
    ssh.exe from the SAME MSYS / Cygwin runtime as the resolved
    rsync.exe. Mismatched runtimes (MSYS2 rsync + Git for Windows
    ssh, the two ship different msys-2.0.dll versions) make
    Cygwin's fork-emulation fail with ``dup() in/out/err failed``
    before ssh runs, surfacing as rsync exit 12 / "connection
    unexpectedly closed".

    This helper centralises the policy so every call site (there are
    seven as of v5.2.5: cache upload, file sync, per-well fetch, glob
    pull, optional pull, two end-of-run retries) gets the same options.

    Raises ``AliasRefused`` for an alias ssh would read as an option, as
    ``RemoteHost.ssh_argv`` does: rsync passes the host to its ssh.
    """
    require_alias(host.ssh_alias)
    ssh_inner = [
        resolve_ssh_for_rsync(),
        *known_hosts_options(),      # the same known-hosts file as every other ssh, not rsync runtime's own
        *unattended_options(),       # BatchMode, accept-new, ConnectTimeout
        # A transfer whose connection died mid-file (a laptop that slept, a
        # network change) is noticed in about two minutes, then retried.
        *keepalive_options(),
    ]
    if host.ssh_key_path:
        key = str(Path(host.ssh_key_path).expanduser())
        ssh_inner += ["-i", key]
    # Join with shlex.quote so a path with spaces (rare on Linux, common
    # on macOS / Windows user dirs) survives the round-trip through the
    # shell rsync uses internally.
    return ["-e", " ".join(shlex.quote(a) for a in ssh_inner)]

#: What an rsync argument carries as it is. Anything else of ASCII is given a backslash; text beyond ASCII means
#: nothing to a shell and stays. A ``~`` is escaped too (bash expands one after ``=``), the leading home apart.
_RSYNC_ESCAPED = re.compile(r"[^A-Za-z0-9_./@%+=:,\x80-\U0010ffff-]")
#: ``~`` or ``~user`` at the start, which the remote shell has to go on expanding.
_RSYNC_HOME = re.compile(r"~[A-Za-z0-9_.-]*(?=/|$)")


def _rsync_escape(path: str) -> str:
    """*path* as the remote shell has to be given it, so that it reads *path* back."""
    if path.startswith(("-", ":")):
        path = f"./{path}"    # or a relative folder reads as an option of the remote rsync, or as a daemon's ``::``
    home = _RSYNC_HOME.match(path)
    head = home.group() if home else ""
    rest = _RSYNC_ESCAPED.sub(lambda m: "'\n'" if m.group() == "\n" else "\\" + m.group(), path[len(head):])
    return head + rest


def rsync_remote(alias: str, *paths: str) -> list[str]:
    """The words of an rsync argument list that name *paths* on the host *alias*: ``<host>:<path>`` for each, after
    the option that goes with them. Every rsync transfer names its remote side through this.

    The remote shell reads a remote path, so a space splits it and ``;`` or ``$(...)`` runs. Each character a shell
    would act on is given a backslash, a leading ``~`` or ``~user`` excepted, which the shell must still expand. A
    newline is quoted instead, since a shell drops a backslash-newline. A glob character is escaped like the rest, so
    each path is a real name: a caller never passes a pattern (a glob is listed first and the matched names passed).

    From 3.2.4 rsync escapes remote arguments itself, but leaves backticks, newlines and glob characters for the
    shell, and what it does with a backslash already there differs between releases. ``--old-args`` turns that off,
    so every rsync sends the text written here. Below 3.2.4, ``--no-s`` (3.0 and later) keeps a
    ``RSYNC_PROTECT_ARGS`` in the environment from sending the backslashes, or a ``~``, as part of the name, so a path
    that starts with ``~`` takes the same option. An rsync that answers ``--version`` with no number (macOS's
    openrsync) gets the escaped path and no option: it may not know either one. An rsync that could not be asked gets
    ``--old-args`` with an escaped path: a new one needs it, and an old one refuses it, where leaving it out would have
    a new one write to a different folder and report success.

    ``--secluded-args`` (``-s``) is not used: with it ``~`` is not expanded and 2.6.9 does not have it. A path that
    needs no backslash and no home is passed as it is, with no option. An IPv6 address is put in brackets, which rsync
    needs to find the colon before the path.

    The options come first, then the targets. A caller with local sources puts the options before them
    (``*flags, target = rsync_remote(...)``): under ``POSIXLY_CORRECT`` an option after a source is read as a file.
    """
    escaped = [_rsync_escape(p) for p in paths]
    flags: list[str] = []
    changed = escaped != list(paths)
    if changed or any(p.startswith("~") for p in paths):
        version = _asked_rsync_version()
        if version is None:
            flags = ["--old-args"] if changed else []
        elif version >= (3, 2, 4):
            flags = ["--old-args"]
        elif version >= (3, 0):
            flags = ["--no-s"]
    user, at, host = alias.rpartition("@")
    if host.count(":") >= 2 and not host.startswith("[") and not alias.startswith("ssh://"):
        host = f"[{host}]"
    return flags + [f"{user}{at}{host}:{p}" for p in escaped]


_RSYNC_FILENAME_RE = re.compile(
    # Positive match: a single token (NO whitespace anywhere) that
    # either contains a path separator (e.g. ``subdir/foo.tif``) or
    # ends with a 1–8 character extension (e.g. ``A01.zip``,
    # ``process_microscopy.py``, ``requirements-remote.txt``).
    r"^\S+(?:[/\\]\S+|\.[A-Za-z0-9]{1,8})$"
)

def _looks_like_rsync_filename(line: str) -> bool:
    """Return True iff ``line`` looks like an rsync ``--info=name1``
    filename emission (vs progress, stats, warning, or error noise).

    Uses a POSITIVE match rather than elimination. The original
    negate-known-prefixes approach was leaky — rsync emits dozens of
    status lines (``total size is X``, ``Number of files: N``,
    ``sending incremental file list``, ``created directory /foo``,
    ``file has vanished: x.tmp``, ``deleting old.zip``, etc.) and
    every new one would silently get misclassified as a "filename"
    until the prefix list was extended.

    The positive form keys on two observations: (a) every transferred
    filename rsync emits with ``--info=name1`` is a single
    whitespace-free token, and (b) every status/diagnostic line
    contains whitespace (the prose part). So a no-whitespace line
    that also looks like a path is the filename; anything else is
    noise.
    """
    if not line:
        return False
    return bool(_RSYNC_FILENAME_RE.match(line))

def _iter_rsync_lines(stdout) -> Iterable[str]:
    """Yield rsync stdout 'lines' split on BOTH ``\\n`` and ``\\r``.

    Critical for surfacing ``--info=progress2`` updates in real time:
    rsync terminates its in-place updating progress bar with ``\\r``,
    not ``\\n``. The default ``for line in proc.stdout`` only splits
    on ``\\n``, so during a multi-GB transfer of a single well zip
    the progress updates accumulate in the pipe buffer for minutes
    until rsync moves on to the next file (or finishes). On Windows
    where non-TTY pipes are block-buffered at the OS level, this
    becomes ten-plus-minute silences in the GUI log — users
    reasonably assume the pipeline has hung.

    Reads small chunks (raw bytes), splits on ``[\\r\\n]+``, decodes
    each chunk on its own. Empty splits (consecutive terminators,
    typical of ``\\r\\n`` from Windows-built tools) are filtered.
    Returns a generator so the caller can interleave per-line work
    with reading.
    """
    buf = b""
    line_re = re.compile(rb"[\r\n]+")
    while True:
        chunk = stdout.read(64)
        if not chunk:
            if buf:
                yield buf.decode("utf-8", errors="replace")
            return
        buf += chunk
        parts = line_re.split(buf)
        # Last element may be a partial line (no terminator yet);
        # keep it for the next iteration.
        for part in parts[:-1]:
            if part:
                yield part.decode("utf-8", errors="replace")
        buf = parts[-1]

# Exit codes rsync uses to signal a network-side failure (per rsync(1)
# manpage, "EXIT VALUES" section). Anything outside this set is treated
# as a configuration / permission / logic error and surfaces immediately
# without retry — re-running such an error wouldn't help and would mask
# the real problem.
#
#   10: error in socket I/O
#   11: error in file I/O
#   12: error in rsync protocol data stream
#   30: timeout in data send/receive
#   35: timeout waiting for daemon connection
#
# 11 is here because it is what a fault on the *local* end of a transfer looks
# like: rsync writing a fetched well onto a network-mounted output dir reports
# ``write failed on "…": Bad file descriptor (9)`` and exits 11 when the SMB
# session drops and reconnects mid-file. That is the same transient the
# pipeline's own writes retry through, and without it a single blip lost the
# well's CSVs for the rest of the run. Genuine, non-transient file errors
# (permission denied, no such file) exit 23 or 3 and still surface immediately.
_RSYNC_RETRY_CODES = {10, 11, 12, 30, 35}

#: rsync's exit code when the ssh under it failed. It is retried only when the
#: output says the *connection* failed (:data:`_TRANSPORT_FAILURE_RE`), never
#: when the login did (:data:`_LOGIN_FAILURE_RE`).
RSYNC_SSH_FAILED = 255

#: What ssh, or rsync quoting it, prints when the connection itself failed: a
#: session dropped mid-transfer ("Broken pipe", "connection unexpectedly
#: closed"), a login node throttling new connections (sshd's ``MaxStartups``
#: answers with "kex_exchange_identification: … Connection reset" or
#: "Connection closed by …"), a host briefly unreachable after a sleep or a
#: network change. Each is worth another attempt.
_TRANSPORT_FAILURE_RE = re.compile(
    r"broken pipe|connection (?:closed|reset|refused|timed out)"
    r"|connection unexpectedly closed|kex_exchange_identification"
    r"|not responding|network is unreachable|no route to host",
    re.IGNORECASE,
)

#: What ssh prints when the login was refused — a key that does not work, a
#: changed host key, a name that does not resolve. Another attempt fails the
#: same way and only delays the message the user needs, so these win over
#: :data:`_TRANSPORT_FAILURE_RE` when both appear.
_LOGIN_FAILURE_RE = re.compile(
    r"permission denied|host key verification failed"
    r"|remote host identification has changed|too many authentication failures"
    r"|could not resolve hostname",
    re.IGNORECASE,
)


def names_ssh_failure(line: str) -> bool:
    """Whether *line* is ssh saying why a connection or a login failed."""
    return bool(_TRANSPORT_FAILURE_RE.search(line) or _LOGIN_FAILURE_RE.search(line))


def rsync_failure_is_transient(returncode: int, output: str | None) -> bool:
    """Whether an rsync that exited *returncode*, printing *output*, is worth
    another attempt.

    The one retry rule both directions share: the upload's streaming loop
    (``remote_upload._stream_rsync_with_retry``) and every captured transfer
    (:func:`_rsync_with_retry`, which the Fetcher goes through). A code in
    :data:`_RSYNC_RETRY_CODES` always is. Exit 255 — ssh failed under rsync —
    is when the output names a connection failure and no login failure: a
    dropped session or a throttled login node used to end a whole batched run
    on its first attempt, while a refused key must still fail at once.
    """
    if returncode in _RSYNC_RETRY_CODES:
        return True
    if returncode != RSYNC_SSH_FAILED:
        return False
    text = output or ""
    if _LOGIN_FAILURE_RE.search(text):
        return False
    return bool(_TRANSPORT_FAILURE_RE.search(text))


# Backoff schedule for rsync retries — mirrors the git push/pull policy
# documented at the top of the runner's invocation env. Total wait
# across the three retries is 14 s, an upper bound the user can sit
# through without thinking the run is hung.
_RSYNC_RETRY_DELAYS = (2.0, 4.0, 8.0)


def sleep_unless_stopped(delay: float, stop_event: threading.Event | None) -> bool:
    """Sleep *delay* seconds in quarter-second steps; ``False`` as soon as
    *stop_event* is set, ``True`` once the whole delay has passed.

    A retry backoff a Stop cannot interrupt holds the run for the rest of it.
    The steps go through ``time.sleep`` so a test that patches it skips the
    wait rather than paying it.
    """
    slept = 0.0
    while slept < delay:
        if stop_event is not None and stop_event.is_set():
            return False
        step = min(0.25, delay - slept)
        time.sleep(step)
        slept += step
    return not (stop_event is not None and stop_event.is_set())


def spawn_transfer(cmd: list[str], **popen_kw) -> subprocess.Popen:
    """Start an rsync in a process group of its own, so :func:`end_transfer`
    can end the ssh it starts as well as rsync itself.

    That ssh inherits rsync's stdout and stderr. Terminating only rsync left
    the ssh — blocked on a frozen remote — holding the pipe open, so the
    reader waiting for end-of-file waited until ssh's keepalive gave up.
    """
    # The shared spelling: a new session on POSIX, and on Windows a process
    # group of its own, so a Stop's CTRL_BREAK_EVENT reaches this transfer and
    # not every process on the app's console.
    for key, value in own_process_group_kwargs().items():
        popen_kw.setdefault(key, value)
    proc = subprocess.Popen(cmd, **popen_kw)
    # Marked only when the group is provably the one just made: a stand-in
    # Popen's pid names nobody's group, and must never be signalled as one.
    if os.name != "nt" and isinstance(proc, _REAL_POPEN):
        try:
            proc._aw_own_group = os.getpgid(proc.pid) == proc.pid  # type: ignore[attr-defined]
        except (ProcessLookupError, PermissionError):
            proc._aw_own_group = False  # type: ignore[attr-defined]
    return proc


def _signal_transfer(proc, sig: int) -> None:
    """Send *sig* to *proc*'s whole group when :func:`spawn_transfer` made one,
    else to *proc* alone. Never signals a group this module did not create, so
    a stand-in process object is only ever asked to terminate itself."""
    if getattr(proc, "_aw_own_group", False) is True:
        try:
            os.killpg(proc.pid, sig)
        except (ProcessLookupError, PermissionError):
            return  # the group is already gone
        return
    if proc.poll() is None:
        if sig == getattr(signal, "SIGKILL", None):
            proc.kill()
        else:
            proc.terminate()


def end_transfer(proc, *, grace_s: float = 5.0) -> None:
    """Terminate a transfer and everything it started, and reap it."""
    _signal_transfer(proc, signal.SIGTERM)
    try:
        proc.wait(timeout=grace_s)
    except subprocess.TimeoutExpired:
        _signal_transfer(proc, getattr(signal, "SIGKILL", signal.SIGTERM))
        with swallow("reaping a transfer that ignored SIGKILL"):
            proc.wait(timeout=grace_s)
    # Whatever of the group outlived rsync (its ssh) is not wanted either.
    _signal_transfer(proc, getattr(signal, "SIGKILL", signal.SIGTERM))


class StopWatcher:
    """Ends a running transfer the moment Stop is set, whether or not the
    transfer is printing anything.

    A reader that checks Stop between lines cannot hear it while rsync is
    silent — a frozen remote, a stalled link — so the upload ran on, holding
    a Slurm node through the heartbeat, until rsync's own timeout or the
    keepalive ended it. This watches from its own thread instead.
    """

    def __init__(self, proc, stop_event: threading.Event | None) -> None:
        self.fired = False
        self._done = threading.Event()
        self._thread: threading.Thread | None = None
        if stop_event is not None:
            self._thread = threading.Thread(
                target=self._watch, args=(proc, stop_event),
                name="transfer-stop-watch", daemon=True)
            self._thread.start()

    def _watch(self, proc, stop_event: threading.Event) -> None:
        while not self._done.is_set():
            if stop_event.wait(0.1) and not self._done.is_set():
                self.fired = True
                end_transfer(proc)
                return

    def close(self) -> None:
        """Stop watching; returns once the watching thread has ended."""
        self._done.set()
        if self._thread is not None:
            self._thread.join(timeout=15)

def _rsync_with_retry(
    cmd: list[str],
    *,
    log_fn: Callable[[str], None] | None = None,
    timeout: int | None = 300,
    capture_output: bool = True,
    cwd: str | None = None,
    stop_event: threading.Event | None = None,
) -> subprocess.CompletedProcess:
    """Run an rsync command, retrying on transient network failures.

    Returns the final ``CompletedProcess``. A success on the first try
    is the common path; transient failures (rsync exit codes 10/12/30/35
    or an OSError from the subprocess machinery itself) trigger up to
    three retries with exponential backoff. Non-transient failures
    (any other non-zero exit code) return immediately so logic /
    configuration errors don't get masked behind a retry storm.

    This is the v5.1.1 patch to the v5.0.0 runner — every rsync call
    site in the framework funnels through here.

    v5.2.12: ``cwd`` is passed through to ``subprocess.run`` so callers
    can use bare relative source paths (the only portable way to make
    ``rsync -aR`` recreate the right directory layout on the remote;
    the absolute-path-with-``/./``-pivot trick is fragile on older
    rsync versions, which mirror the full local path instead).

    v5.2.28: ``stop_event`` makes the rsync cancellable. When set, the
    in-flight rsync subprocess is terminated and the retry loop
    short-circuits with synthetic ``rc=130`` (SIGINT-style). The
    Fetcher passes its own stop event through here so the Stop
    button actually interrupts per-well downloads instead of
    waiting for each rsync to finish on its own.
    """
    log = log_fn or (lambda _m: None)
    delays = (0.0,) + _RSYNC_RETRY_DELAYS  # delay before each attempt
    last_result: subprocess.CompletedProcess | None = None
    last_exc: BaseException | None = None

    for attempt, delay in enumerate(delays):
        if stop_event is not None and stop_event.is_set():
            log("[remote] rsync cancelled by Stop request.\n")
            return subprocess.CompletedProcess(
                cmd, returncode=130, stdout="", stderr="cancelled",
            )
        if delay > 0:
            log(
                f"[remote] rsync retry {attempt}/{len(_RSYNC_RETRY_DELAYS)} "
                f"in {delay:.0f}s (last exit code "
                f"{last_result.returncode if last_result else '?'})\n"
            )
            # Cooperatively interruptible, so a long backoff doesn't deafen Stop.
            if not sleep_unless_stopped(delay, stop_event):
                log("[remote] rsync cancelled during retry backoff.\n")
                return subprocess.CompletedProcess(
                    cmd, returncode=130, stdout="", stderr="cancelled",
                )
        try:
            result = _rsync_run_cancellable(
                cmd,
                timeout=timeout,
                capture_output=capture_output,
                cwd=cwd,
                stop_event=stop_event,
            )
        except (subprocess.TimeoutExpired, OSError) as exc:
            last_exc = exc
            log(f"[remote] rsync attempt {attempt + 1} raised: {exc}\n")
            continue
        last_result = result
        last_exc = None
        if result.returncode == 0:
            return result
        if result.returncode == 130:
            # Stop fired mid-rsync — don't retry, return immediately.
            return result
        if not rsync_failure_is_transient(
                result.returncode, f"{result.stdout or ''}\n{result.stderr or ''}"):
            # Non-transient — return immediately so the caller sees the
            # real error.
            return result

    if last_result is not None:
        return last_result
    # Every attempt raised — synthesise a CompletedProcess so callers
    # have a uniform return type.
    return subprocess.CompletedProcess(
        cmd, returncode=255, stdout="", stderr=str(last_exc),
    )

def _rsync_run_cancellable(
    cmd: list[str],
    *,
    timeout: int | None,
    capture_output: bool,
    cwd: str | None,
    stop_event: threading.Event | None,
) -> subprocess.CompletedProcess:
    """``subprocess.run`` work-alike that polls ``stop_event`` while
    the child runs and terminates it on cancellation. v5.2.28.

    When ``stop_event`` is None this is equivalent to ``subprocess.run``
    — the only path that runs without cancellation is the bootstrap
    ``sync_required_files`` call, which is small and short-lived.

    ``timeout=None`` disables the wall-clock deadline entirely: the caller
    is relying on rsync's own ``--timeout`` (I/O-idle) + ssh ``ConnectTimeout``
    to bound stalls, so a large but steadily-progressing transfer is never
    killed mid-flight (the bug that made the final per-well fetch retry-loop
    and fail on big zips / slow links)."""
    if stop_event is None:
        return run_bounded(
            cmd, capture_output=capture_output,
            timeout=timeout, cwd=cwd, **TEXT_UTF8,
        )
    pipe = subprocess.PIPE if capture_output else None
    proc = spawn_transfer(cmd, stdout=pipe, stderr=pipe, cwd=cwd, **TEXT_UTF8)
    deadline = None if timeout is None else time.monotonic() + timeout
    out, err = "", ""
    try:
        while True:
            try:
                # ``communicate`` rather than ``wait``: it drains the pipes as
                # it waits, so a chatty transfer cannot fill one and block, and
                # a retried call after a timeout loses no output.
                o, e = proc.communicate(timeout=0.25)
                out, err = o or "", e or ""
                break
            except subprocess.TimeoutExpired:
                if stop_event.is_set():
                    end_transfer(proc)
                    return subprocess.CompletedProcess(
                        cmd, returncode=130, stdout="", stderr="cancelled",
                    )
                if deadline is not None and time.monotonic() > deadline:
                    end_transfer(proc)
                    raise subprocess.TimeoutExpired(cmd, timeout) from None
    finally:
        if proc.poll() is None:
            end_transfer(proc)
    return subprocess.CompletedProcess(cmd, proc.returncode, out, err)


def pull_small_file(host: "RemoteHost", remote_path: str, dest: Path, *,
                    stop_event=None, timeout: float = 60,
                    what: str = "a file") -> bool:
    """Pull one small file to *dest*, atomically, or leave *dest* as it was.

    For the bookkeeping files a run brings back beside its real output: they
    are a few hundred bytes, they are read by a *later* run rather than by this
    one, and a missing one has to be indistinguishable from one that was never
    written — so every failure here is quiet and answers ``False``.

    Staged under a dot-prefixed sibling and renamed, so a transfer cut halfway
    cannot leave a truncated file that parses as an empty record.
    """
    ok = False
    with swallow(f"preparing the destination for {what}"):
        dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(f".{dest.name}.tmp")
    result = _rsync_with_retry(
        [resolve_rsync_binary(), *_rsync_ssh_transport(host),
         "-a", *rsync_remote(host.ssh_alias, remote_path), to_rsync_path(tmp)],
        log_fn=None, timeout=timeout, stop_event=stop_event,
    )
    if result.returncode == 0 and tmp.exists():
        with swallow(f"installing {what}"):
            os.replace(tmp, dest)
            ok = True
    if not ok:
        with swallow(f"cleaning up the staged copy of {what}"):
            tmp.unlink()
    return ok


def delete_remote_paths(host: "RemoteHost", paths: Iterable[str], *,
                        what: str, log_fn: Callable[[str], None]) -> bool:
    """Remove *paths* (a ``*`` pattern allowed in the last component) on *host*, through the delete layer; *what*
    names them in the log.
    Whether the ``rm`` succeeded.

    Non-fatal: a failure is logged and returns False, because every caller has a
    backstop (the end-of-run ``verify_and_cleanup``).

    The script is piped to ``bash -s`` on stdin rather than passed as
    ``bash -c "..."`` arguments. ssh joins multi-arg remote commands with
    spaces, so a ``["bash", "-c", "rm -f a b c"]`` argv arrived at the remote
    bash as ``bash -c rm -f a b c`` — bash took ``rm`` as the ``-c`` script and
    ``-f a b c`` as positional args to it, and the bare ``rm`` failed with
    ``missing operand`` every time. The stdin pipe avoids the shell-quoting
    round-trip entirely.
    """
    # Through the delete layer: each path's directory quoted, its last component a plain name or ``*`` pattern, every
    # target strictly inside the staging directory -- checked here and again on the host (``remote_delete``). The
    # paths used to be joined unquoted, so a space or a ``*`` in a directory name changed what was removed.
    # cycle: remote_transport -> remote_delete -> remote_transport
    from services.remote_delete import command

    try:
        script = command(host.remote_staging_dir, list(paths))
    except ValueError as exc:
        log_fn(f"[remote] warn: did not remove {what}: {exc}\n")
        return False
    try:
        result = ssh_control(host, ["bash", "-s"], stdin=script.encode("utf-8"),
                             check=False, timeout_s=30, what=f"rm -f ({what})")
        if result.returncode != 0:
            log_fn(f"[remote] warn: cleanup of {what} on remote "
                   f"returned {result.returncode}: {(result.stderr or '').strip()}\n")
            return False
    except OSError as exc:
        log_fn(f"[remote] warn: cleanup of {what} on remote failed: {exc}\n")
        return False
    return True


# ── Control commands: one short ssh, bounded, failing in its own words ──────

#: Return code a control command reports when it did not finish in time —
#: ``timeout(1)``'s own convention, so a ``check=False`` caller reading
#: ``returncode`` sees a failure rather than a success it never had.
SSH_TIMED_OUT = 124
#: Ceiling on a script piped to the remote bash: listings, ``find``, ``du``
#: over a dataset cache on a slow shared filesystem. Longer than a one-line
#: control command's, and far short of the half hour a dead link used to hold
#: a pre-launch resume listing for.
SSH_SCRIPT_TIMEOUT_S = 300.0
#: How long each probe :func:`recover_dead_master` makes may take.
_MASTER_PROBE_TIMEOUT_S = 20.0
_log = logging.getLogger(__name__)


class RemoteCommandError(subprocess.CalledProcessError):
    """A control command that failed, carrying what ssh or the remote said.

    A ``CalledProcessError`` still (every caller catching that keeps working),
    but its message is the reason — "Permission denied (publickey)", "Host
    key verification failed", "Disk quota exceeded" — where the stock one was
    "Command '[…]' returned non-zero exit status 255." and the user had
    nothing to act on.
    """

    def __init__(self, returncode, cmd, output=None, stderr=None, *,
                 alias: str = "", what: str = "") -> None:
        super().__init__(returncode, cmd, output, stderr)
        self.alias = alias
        self.what = what

    def __str__(self) -> str:
        said = " / ".join(
            line.strip() for line in (_as_text(self.stderr) or "").splitlines()
            if line.strip())[-400:]
        where = f" on {self.alias}" if self.alias else ""
        return (f"the remote command `{self.what}`{where} failed with exit "
                f"code {self.returncode}: {said or 'it printed no reason'}")


def _as_text(value) -> str:
    if isinstance(value, (bytes, bytearray)):
        return value.decode("utf-8", errors="replace")
    return value or ""


def _without_connection_sharing(argv: list[str]) -> list[str]:
    """*argv* (an ``ssh_argv``) as one fresh connection that shares nothing."""
    out: list[str] = []
    skip = False
    for i, a in enumerate(argv):
        if skip:
            skip = False
            continue
        if a == "-o" and i + 1 < len(argv) and argv[i + 1].startswith("Control"):
            skip = True
            continue
        out.append(a)
    return [*out[:-1], "-o", "ControlMaster=no", "-o", "ControlPath=none", out[-1]]


def recover_dead_master(host: "RemoteHost") -> bool:
    """After a control command timed out: when the connection-sharing master
    no longer answers but a fresh connection does, close the master
    (``ssh -O exit``) so the next command opens a new one. ``True`` when it
    did.

    A laptop that slept, or a network change, leaves the master process alive
    on a TCP connection that is gone. Every command multiplexed through it then
    hangs — reproduced: each returned 124 while a fresh ssh to the same host
    answered in 0.2 s — until the keepalive gives the master up. The master is
    closed only on that evidence: a master that answers its probe means the
    command was merely slow, and a fresh connection that fails too means the
    network is down and the master may yet recover; closing it then would end
    every control command multiplexed through it for nothing. A run's output
    stream is never among them — it has a connection of its own
    (``RemoteHost.ssh_argv(share_connection=False)``) — so closing the master
    never ends a running batch.
    """
    base = host.ssh_argv(allocate_tty=False)
    if not any(a.startswith("ControlMaster=") for a in base):
        return False
    try:
        if run_bounded(base + ["true"], capture_output=True,
                          timeout=_MASTER_PROBE_TIMEOUT_S).returncode == 0:
            return False
    except subprocess.TimeoutExpired:
        swallowed("the shared ssh connection's probe timed out")
    try:
        fresh = run_bounded(_without_connection_sharing(base) + ["true"],
                               capture_output=True, timeout=_MASTER_PROBE_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        return False
    if fresh.returncode != 0:
        return False
    try:
        run_bounded([*base[:-1], "-O", "exit", base[-1]], capture_output=True,
                       timeout=_MASTER_PROBE_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        swallowed("closing a shared ssh connection that stopped answering")
    _log.warning("the shared ssh connection to %s had stopped answering while a "
                 "fresh one worked; it was closed and the command retried", host.ssh_alias)
    return True


#: What the login shell prints, and the code it exits with, when the packed
#: launch command cannot be unpacked (no ``base64`` or ``gzip`` on the remote).
UNPACK_FAILED_EXIT = 97

_PACKED_RE = re.compile(r"printf %s ([A-Za-z0-9+/=]+) \| base64 -d \| gzip -dc")


#: The longest command the app sends after ``ssh_argv(...)``. Git for Windows' ssh.exe cuts a longer one: measured on an
#: affected machine (``scripts/ssh_command_line_probe.py``), a command of 8,168 characters arrived whole and one of
#: 8,208 arrived as its first 8,186 -- and the old handshake clear, cut there, ended in a bare ``"$HOME"``. The cap is
#: on the command itself, not on the whole Windows command line with ssh's options. A batched launch no longer rides
#: it: its composed command (24,553 bytes at the most) is written to ``<run dir>/launch.sh`` over stdin and the line
#: is a fixed 588-character command that checks its checksum and sources it (``services/remote_launch_script.py``; the old composition packed
#: to 7,864 untracked and past this cap with the tracking guard).
MAX_COMMAND_LINE = 8_000


class CommandTooLong(ValueError):
    """A packed command is longer than :data:`MAX_COMMAND_LINE`: sent, it would arrive cut."""


def pack_for_login_shell(script: str) -> str:
    """*script* as a short, quote-free command the login shell unpacks and runs.

    The launch command is passed to ``ssh`` as one argument on the local
    command line, and on Windows that line goes through ``list2cmdline`` and
    then Git for Windows' ``ssh.exe``, which parses it again by its own rules
    before sending it. The scripts grew past 8,000 characters — the conda guard,
    the ``srun`` retry wrapper and, for a batched run, the driver loop — with
    hundreds of quotes and seventeen lines, and a batched launch from Windows
    then failed with ``bash: -c: line 17: syntax error: unexpected end of
    file``: the last line, which holds most of the script, arrived with its
    quoting unbalanced. A command that is short and contains only base64
    characters cannot be truncated or re-quoted on the way.

    The script is gzipped (a 9,000-character launch packs to about 3,500) and
    run by ``eval`` in the login shell itself, so ``$$`` is still the login
    shell's PID and ``exec`` still replaces it — the pidfile and the
    ``kill -TERM`` cancel channel are unchanged. If ``base64`` or ``gzip`` is
    missing the shell says so and exits :data:`UNPACK_FAILED_EXIT` rather than
    evaluating nothing and exiting 0, which would read as a run that succeeded.
    """
    blob = base64.b64encode(
        gzip.compress(script.encode("utf-8"), mtime=0)).decode("ascii")
    packed = (
        f"if _aw_s=$(printf %s {blob} | base64 -d | gzip -dc) "
        '&& [ -n "$_aw_s" ]; then eval "$_aw_s"; else '
        'echo "[remote] ERROR could not unpack the launch command — the remote '
        'needs base64 and gzip"; '
        f"exit {UNPACK_FAILED_EXIT}; fi"
    )
    if len(packed) > MAX_COMMAND_LINE:
        raise CommandTooLong(f"a {len(packed):,}-character command line would reach the host cut (the longest sent is "
                             f"{MAX_COMMAND_LINE:,}); send it as a script on stdin instead")
    return packed


def unpack_login_shell_command(command: str) -> str:
    """The script :func:`pack_for_login_shell` packed into *command*.

    For tests and for diagnosis: the packed form is unreadable in a log or an
    argv, so anything that needs to see what the remote runs reads it here.
    """
    m = _PACKED_RE.search(command)
    if m is None:
        raise ValueError("not a packed launch command")
    return gzip.decompress(base64.b64decode(m.group(1))).decode("utf-8")


def guard_script(script: str) -> str:
    """*script* wrapped in one ``{ … }`` group, for a remote ``bash -s`` to read on its stdin.

    ``bash -s`` runs each command as soon as it has read it, so a script whose transfer was cut -- a connection dropped
    mid-send -- used to run its first half: the half that clears a folder without the half that checks it. A group is
    parsed whole before any of it runs, so a cut script is a syntax error ("unexpected end of file") and runs nothing.
    """
    return "{\n" + script.rstrip("\n") + "\n}\n"


#: The exit code a remote ``rm`` refused by :func:`rm_refusal` reports; ``ssh`` never sees it.
RM_REFUSED_EXIT = 126


def _norm_remote_path(path: str) -> str:
    """*path* with repeated and trailing slashes taken out (``~/a//b/`` -> ``~/a/b``)."""
    path = re.sub(r"/+", "/", str(path).strip())
    return path.rstrip("/") if path not in ("/", "") else path


def rm_refusal(host, remote_argv) -> str:
    """Why an ``rm`` the app is about to send must not run, or ``""``.

    Everything the app deletes on a host lives under that host's staging directory (runs, dataset caches, staged
    batches, their flags), so every operand of an ``rm`` must be a path **strictly inside** it, written the way the
    staging directory is (``~/.allwell-staging/...``), with no ``.`` or ``..`` component. The staging directory itself, a
    home folder, ``/``, ``~`` and anything elsewhere are refused before a byte is sent. A remote home folder was emptied
    by an ``rm -rf`` once; this is the check that would have refused it however the operand had been built.
    """
    argv = [str(a) for a in (remote_argv or [])]
    if not argv or argv[0].rsplit("/", 1)[-1] != "rm":
        return ""
    root = _norm_remote_path(getattr(host, "remote_staging_dir", "") or "")
    options_done = False
    for arg in argv[1:]:
        if not options_done and arg == "--":
            options_done = True
            continue
        if not options_done and arg.startswith("-"):
            continue
        path = _norm_remote_path(arg)
        parts = path.split("/")
        if not root or not path.startswith(root + "/") or "." in parts or ".." in parts:
            return (f"refused to remove {arg!r}: only paths inside this host's staging directory "
                    f"({root or 'not set'}) are ever removed")
    return ""


def ssh_control(host: "RemoteHost", remote: list[str], *, check: bool,
                timeout_s: float, stdin: bytes | None = None,
                what: str = "") -> subprocess.CompletedProcess[str]:
    """Run one control command (``ssh <host> <remote…>``), bounded by
    *timeout_s*, and answer with text output.

    *stdin*, when given, is piped as bytes — a script for ``bash -s``, which is
    how a multi-line script avoids the shell-quoting round trip; bytes because
    a Windows text-mode pipe would turn ``\\n`` into ``\\r\\n`` and the remote
    bash would then choke on every ``\\r``.

    A timeout is first taken as possible evidence of a dead connection-sharing
    master (:func:`recover_dead_master`); when that was it, the command is
    retried once on a fresh connection. Otherwise it reports
    :data:`SSH_TIMED_OUT` with a reason in ``stderr`` (``check=False``) or
    raises ``RuntimeError`` (``check=True``). A non-zero exit under
    ``check=True`` raises :class:`RemoteCommandError`, whose message is what
    ssh or the remote printed.
    """
    what = what or " ".join(str(a) for a in remote)[:80]
    if list(remote) == ["bash", "-s"]:
        if stdin is not None:
            stdin = guard_script(stdin.decode("utf-8")).encode("utf-8")
    elif remote:
        # Packed, so a command line re-parsed or cut on its way -- Git for Windows' ssh.exe cuts long ones -- fails
        # to decode and runs nothing, instead of running whatever prefix arrived. One too long to pack under the
        # limit goes as a grouped script on stdin, which has none.
        command = " ".join(str(a) for a in remote)
        try:
            remote = [pack_for_login_shell(command)]
        except CommandTooLong:
            remote, stdin = ["bash", "-s"], guard_script(command).encode("utf-8")
    cmd = host.ssh_argv(allocate_tty=False) + list(remote)
    kw: dict = {"input": stdin} if stdin is not None else dict(TEXT_UTF8)
    for attempt in (1, 2):
        try:
            raw = run_bounded(cmd, capture_output=True, check=check, timeout=timeout_s, **kw)
            break
        except subprocess.CalledProcessError as exc:
            raise RemoteCommandError(exc.returncode, exc.cmd, _as_text(exc.stdout),
                                     _as_text(exc.stderr), alias=host.ssh_alias,
                                     what=what) from None
        except subprocess.TimeoutExpired as exc:
            if attempt == 1 and recover_dead_master(host):
                continue
            reason = f"the remote did not answer within {timeout_s:g}s: {what}"
            if check:
                raise RuntimeError(reason) from exc
            return subprocess.CompletedProcess(cmd, SSH_TIMED_OUT, "", reason)
    return subprocess.CompletedProcess(getattr(raw, "args", cmd), raw.returncode,
                                       _as_text(getattr(raw, "stdout", "")),
                                       _as_text(getattr(raw, "stderr", "")))
