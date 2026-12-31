"""A batched run's launch is a script in the run directory and a short command that sources it (tracker row D8).

The composed command (conda guard, ``srun`` retry wrapper, driver loop) no longer rides the ssh command line, where it
outgrew the transport's cap once enough attempts were journaled and the tracking guard was in. These tests drive the
real ``_BatchedRemoteProcess._launch_driver`` with the transport's one seam (``remote_transport.run_bounded``, the
function every ``ssh_control`` call ends in) and ``subprocess.Popen`` recorded in the order they are called; nothing
reaches ssh. The old composition is the oracle for the script's bytes. Nothing here has run against a cluster.
"""

from __future__ import annotations

import dataclasses
import os
import shutil
import subprocess
import types

import pytest

import services.remote_transport as rt
from services import remote_commands as rc
from services.remote_launch_script import (
    LAUNCH_SCRIPT_MISSING_EXIT, LAUNCH_SCRIPT_STALE_MESSAGE, LaunchScriptError, cksum, launch_command,
    launch_script_path, write_command, write_launch_script,
)
from services.remote_transport import CommandTooLong, pack_for_login_shell, unpack_login_shell_command
from tests.test_batch_driver import _batched, _FakeProc, _stub_runner
from tests.test_the_launch_command_survives_the_command_line import (
    _MOST_ALIASES, _the_reported_batched_launch, _run_dir,
)

PIDFILE = f"{_run_dir(0)}/run.pid"


def _launching(tmp_path, monkeypatch, *, write_fails=False):
    """A batched process whose host is stubbed, with the ssh write and the driver's spawn recorded in call order."""
    proc = _FakeProc()
    p = _batched(tmp_path, ["A01"])
    _stub_runner(p, proc, [])
    p._runner.host = dataclasses.replace(p._runner.host, ssh_alias="h")
    events: list[tuple] = []

    def run_bounded(cmd, **kw):
        events.append(("write", list(cmd), kw.get("input")))
        if write_fails:
            raise subprocess.CalledProcessError(255, cmd, b"", b"Permission denied")
        return subprocess.CompletedProcess(cmd, 0, b"", b"")

    monkeypatch.setattr(rt, "run_bounded", run_bounded)
    monkeypatch.setattr("subprocess.Popen", lambda argv, **kw: events.append(("spawn", list(argv))) or proc)
    return p, events


def _launch(p, *, driver="echo driver", total=1):
    run = types.SimpleNamespace(remote_pidfile=PIDFILE)
    return p._launch(p._runner.host, run, driver, total, "")


def _old_composition(p, driver, total):
    """What the old code put on the line: the composed command, as the same function composes it."""
    from services.remote_process import queue_wait_seconds, scale_launcher_time

    launcher, _note = scale_launcher_time(p._runner.launcher(), total)
    return rc._compose_driver_cmd(launcher, PIDFILE, driver, env_selector=p._runner.env_selector,
                                  scratch_dir=p._runner.host.remote_scratch_dir,
                                  queue_wait_s=queue_wait_seconds(p._runner.host))


def test_the_script_is_exactly_what_used_to_be_on_the_line(tmp_path, monkeypatch):
    p, events = _launching(tmp_path, monkeypatch)
    assert _launch(p, driver="echo driver") is True
    write = next(e for e in events if e[0] == "write")
    old = unpack_login_shell_command(pack_for_login_shell(_old_composition(p, "echo driver", 1)))
    assert write[2] == old.encode("utf-8"), "the written script is not byte-identical to the old command"
    # the write is one ssh whose command is the short fixed one that stores stdin at <run dir>/launch.sh
    stored = unpack_login_shell_command(write[1][-1])
    assert f"mkdir -p {_run_dir(0)}" in stored and f"{_run_dir(0)}/launch.sh" in stored


def test_the_script_is_written_before_the_driver_is_launched(tmp_path, monkeypatch):
    p, events = _launching(tmp_path, monkeypatch)
    _launch(p)
    assert [e[0] for e in events] == ["write", "spawn"]
    sourced = unpack_login_shell_command(events[1][1][-1])
    assert f"{_run_dir(0)}/launch.sh" in sourced and ". " in sourced
    assert events[1][1][-1] == launch_command(launch_script_path(PIDFILE), events[0][2].decode("utf-8")), (
        "the line is not the fixed launch command for the script that was written")


def test_the_longest_launch_is_a_short_fixed_command_and_the_script_goes_whole(tmp_path, monkeypatch):
    """21 earlier attempts, every tracking flag, row D2's guard text: the old composition cannot be packed, the new
    launch command is a few hundred characters (bound 1,000 on the whole Windows line) and the script is written whole."""
    composed = _the_reported_batched_launch(_MOST_ALIASES, True)
    with pytest.raises(CommandTooLong):
        pack_for_login_shell(composed)
    p, events = _launching(tmp_path, monkeypatch)
    # the stub host composes its own launcher text; hand the driver in through the real composition's pieces
    assert _launch(p, driver=composed) is True
    write, spawn = events
    assert write[2] == _old_composition(p, composed, 1).encode("utf-8")
    assert len(write[2]) > 24_000
    assert spawn[1][-1] == launch_command(launch_script_path(PIDFILE), write[2].decode("utf-8"))
    assert len(spawn[1][-1]) < 600
    assert len(write[1][-1]) < 1_000, "the write's own command line is short too"


def test_a_failed_write_launches_nothing_and_says_so(tmp_path, monkeypatch):
    p, events = _launching(tmp_path, monkeypatch, write_fails=True)
    assert _launch(p) is False
    assert [e[0] for e in events] == ["write"], "a launch was attempted after the script could not be written"
    assert p._returncode == 1
    text = "".join(p._logged)
    assert "[remote] ERROR could not write the launch script" in text and f"{_run_dir(0)}/launch.sh" in text
    assert "nothing was launched" in text and "Permission denied" in text


def test_write_launch_script_names_the_path_and_the_host_on_failure(monkeypatch):
    monkeypatch.setattr(rt, "run_bounded", lambda cmd, **kw: (_ for _ in ()).throw(
        subprocess.CalledProcessError(1, cmd, b"", b"No space left on device")))
    host = types.SimpleNamespace(ssh_alias="hpc", ssh_argv=lambda **kw: ["ssh", "hpc"])
    with pytest.raises(LaunchScriptError) as err:
        write_launch_script(host, PIDFILE, "echo hi")
    assert f"{_run_dir(0)}/launch.sh" in str(err.value) and "hpc" in str(err.value)
    assert "No space left on device" in str(err.value)


# ── what the short command does, in a real shell ───────────────────────────────────────────────────────────────────


def _launch_in_bash(run, text, *, written=None):
    """Write *text* as the run's launch.sh and run ``launch_command`` for *written* (default: the same text)."""
    pidfile = run / "run.pid"
    path = launch_script_path(str(pidfile))
    (run / "launch.sh").write_text(text)
    return pidfile, subprocess.run(["bash", "-c", launch_command(path, text if written is None else written)],
                                   capture_output=True, text=True, timeout=20)


def test_the_login_shell_sources_the_script_as_itself(tmp_path):
    """The old command ran in the login shell by ``eval``; sourcing keeps ``$$`` that shell's PID, ``exit`` its
    status, and the script's output its output."""
    run = tmp_path / "run"
    run.mkdir()
    pidfile = run / "run.pid"
    text = f'echo $$ > "{pidfile}"; echo "line two"; exit 7'
    path = launch_script_path(str(pidfile))
    (run / "launch.sh").write_text(text)
    proc = subprocess.Popen(["bash", "-c", launch_command(path, text)], stdout=subprocess.PIPE, text=True)
    out, _ = proc.communicate(timeout=20)
    assert proc.returncode == 7
    assert out == "line two\n"
    assert pidfile.read_text().strip() == str(proc.pid)


def test_exec_in_the_script_replaces_the_login_shell(tmp_path):
    """The driver ends in ``exec``: the process the pidfile names must become the driver. A launch that sourced the
    file in a subshell, ``( . file )``, keeps ``$$`` and the exit status and still fails this: the exec'd process
    would be the subshell's child, and the login shell would stay behind it."""
    run = tmp_path / "run"
    run.mkdir()
    pidfile = run / "run.pid"
    text = f"echo $$ > \"{pidfile}\"; exec sh -c 'echo $$'"
    path = launch_script_path(str(pidfile))
    (run / "launch.sh").write_text(text)
    popen = subprocess.Popen(["bash", "-c", launch_command(path, text)], stdout=subprocess.PIPE, text=True)
    out, _ = popen.communicate(timeout=20)
    assert popen.returncode == 0
    # the exec'd shell is the process the pidfile names, and it is the very process that was started
    assert out.strip() == pidfile.read_text().strip() == str(popen.pid)


def test_a_missing_script_exits_with_its_own_code_and_starts_nothing(tmp_path):
    proc = subprocess.run(["bash", "-c", launch_command(str(tmp_path / "gone" / "launch.sh"), "echo run")],
                          capture_output=True, text=True, timeout=20)
    assert proc.returncode == LAUNCH_SCRIPT_MISSING_EXIT == 98
    assert "[remote] ERROR the launch script is not in the run directory; nothing was started" in proc.stdout


def test_a_script_that_is_not_the_one_written_is_not_sourced(tmp_path):
    """A resume reuses the run directory, and a login node behind a round-robin alias can still show the previous
    launch's file: the command carries the checksum of what was written and sources nothing else."""
    run = tmp_path / "run"
    run.mkdir()
    marker = run / "ran"
    stale = f'echo old > "{marker}"; exit 5'
    fresh = f'echo new > "{marker}"; exit 6'
    _pid, proc = _launch_in_bash(run, stale, written=fresh)
    assert proc.returncode == 98
    assert LAUNCH_SCRIPT_STALE_MESSAGE in proc.stdout
    assert not marker.exists(), "the stale script ran"
    _pid, proc = _launch_in_bash(run, fresh)       # the matching file does run
    assert proc.returncode == 6 and marker.read_text().strip() == "new"
    # one byte short, as a cut copy would be
    marker.unlink()
    _pid, proc = _launch_in_bash(run, fresh[:-1], written=fresh)
    assert proc.returncode == 98 and not marker.exists()


@pytest.mark.skipif(shutil.which("cksum") is None, reason="needs the POSIX cksum utility")
@pytest.mark.parametrize("data", [b"", b"a", b"echo $$\n" * 3, "é — ünï".encode("utf-8"), bytes(range(256)) * 40])
def test_cksum_is_what_the_utility_prints(data):
    out = subprocess.run(["cksum"], input=data, capture_output=True, timeout=20).stdout.decode().strip()
    assert cksum(data) == out


def test_the_write_command_never_leaves_a_cut_file_in_place(tmp_path):
    """Through the packed form ssh sends, in a real shell, with a ``cat`` that writes half and fails: the command
    fails, the file is absent (or the previous launch's, unchanged) and nothing partial is renamed into place."""
    bindir = tmp_path / "bin"
    bindir.mkdir()
    (bindir / "cat").write_text("#!/bin/sh\nhead -c 5\nexit 1\n")
    (bindir / "cat").chmod(0o755)
    run = tmp_path / "run"
    path = launch_script_path(str(run / "run.pid"))
    env = {**os.environ, "PATH": f"{bindir}:{os.environ['PATH']}"}
    cmd = ["sh", "-c", pack_for_login_shell(write_command(path))]
    proc = subprocess.run(cmd, input=b"echo hello world; exit 3", capture_output=True, env=env, timeout=20)
    assert proc.returncode != 0
    assert not (run / "launch.sh").exists()
    # a previous launch's file is left as it was
    (run / "launch.sh").write_text("echo previous")
    proc = subprocess.run(cmd, input=b"echo hello world; exit 3", capture_output=True, env=env, timeout=20)
    assert proc.returncode != 0
    assert (run / "launch.sh").read_text() == "echo previous"
    # and the same command with the real cat stores it whole
    ok = subprocess.run(cmd, input=b"echo hello world; exit 3", capture_output=True, timeout=20)
    assert ok.returncode == 0 and (run / "launch.sh").read_bytes() == b"echo hello world; exit 3"


def test_a_stop_pressed_during_the_write_spawns_nothing(tmp_path, monkeypatch):
    p, events = _launching(tmp_path, monkeypatch)
    inner = rt.run_bounded

    def stopping_write(cmd, **kw):
        out = inner(cmd, **kw)
        p._stop.set()
        return out

    monkeypatch.setattr(rt, "run_bounded", stopping_write)
    assert _launch(p) is False
    assert [e[0] for e in events] == ["write"], "a launch was spawned after Stop"
    assert p._returncode == 130
    assert "stopped before the first batch" in "".join(p._logged)


# ── the early-reservation hand-over already writes a file, whatever its length ────────────────────────────────────


def test_the_hand_over_writes_the_longest_driver_to_the_command_file(monkeypatch):
    """``hand_over`` sends its command file through ``DatasetCache._ssh_run`` -> ``ssh_control``, which sends a script
    too long to pack as a grouped script on stdin: so the file is written, whole, before the job is told to source
    it (the job waits for it to appear). Nothing in the hand-over needed changing for the longest driver."""
    import base64
    import gzip
    import re

    from services.remote_config import RemoteHost
    from services.remote_reservation import _write_command_script, reservation_paths
    from services.remote_upload import DatasetCache

    host = RemoteHost(name="h", ssh_alias="h", remote_staging_dir="/stage")
    body = rc._handover_driver_body(_the_reported_batched_launch(_MOST_ALIASES, True))
    script = _write_command_script(reservation_paths(host, "tok"), body, PIDFILE, f"{_run_dir(0)}/hb")
    sent: list[tuple] = []
    monkeypatch.setattr(rt, "run_bounded", lambda cmd, **kw: sent.append((list(cmd), kw.get("input"))) or
                        subprocess.CompletedProcess(cmd, 0, "", ""))
    DatasetCache._ssh_run(types.SimpleNamespace(host=host), ["sh", "-c", script], check=True)
    [(cmd, stdin)] = sent
    assert cmd[-2:] == ["bash", "-s"], "a script too long to pack must go on stdin"
    payload = re.search(r"printf %s ([A-Za-z0-9+/=]+) \| base64 -d", stdin.decode("utf-8")).group(1)
    assert gzip.decompress(base64.b64decode(payload)).decode("utf-8") == body
    assert "mv -f" in stdin.decode("utf-8"), "the command file is renamed into place after it is written"


def test_hand_over_writes_the_command_file_before_it_returns_the_run(monkeypatch):
    """The early job waits for its command file: ``hand_over`` has to have sent it, whole, by the time it returns the
    ``Popen`` the run reads. A hand-over that returned without writing would leave the job waiting for ever."""
    import base64
    import gzip
    import queue
    import re
    import threading

    from services.remote_config import RemoteHost
    from services.remote_reservation import Reservation, ReservedPopen, reservation_paths

    host = RemoteHost(name="h", ssh_alias="h", remote_staging_dir="/stage")
    sent: list[tuple] = []
    monkeypatch.setattr(rt, "run_bounded", lambda cmd, **kw: sent.append((list(cmd), kw.get("input"))) or
                        subprocess.CompletedProcess(cmd, 0, "", ""))
    cache = types.SimpleNamespace(host=host)
    cache._ssh_run = lambda cmd, **kw: __import__("services.remote_upload", fromlist=["DatasetCache"]) \
        .DatasetCache._ssh_run(cache, cmd, **kw)
    res = Reservation(cache, host, reservation_paths(host, "tok"), "srun", log_fn=lambda _t: None)
    res._popen = types.SimpleNamespace(poll=lambda: None, pid=1, args=["ssh"])
    res._pump = threading.Thread(target=lambda: None)
    res._lines = queue.Queue()
    body = rc._handover_driver_body(_the_reported_batched_launch(_MOST_ALIASES, True))
    popen = res.hand_over(body, run_pidfile=PIDFILE, run_heartbeat=f"{_run_dir(0)}/hb")
    assert isinstance(popen, ReservedPopen)
    assert len(sent) == 1, "hand_over returned the run without writing its command file"
    [(cmd, stdin)] = sent
    assert cmd[-2:] == ["bash", "-s"]
    payload = re.search(r"printf %s ([A-Za-z0-9+/=]+) \| base64 -d", stdin.decode("utf-8")).group(1)
    assert gzip.decompress(base64.b64decode(payload)).decode("utf-8") == body
