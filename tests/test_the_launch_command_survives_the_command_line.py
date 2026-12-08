"""The launch command reaches the remote intact from a Windows client.

The command a run sends is one argument on the local ``ssh`` command line. On
Windows that line is built by ``list2cmdline`` and parsed again by Git for
Windows' ``ssh.exe`` before it is sent. A batched launch on the reporting
cluster had grown to about 8,700 characters — the conda guard, the ``srun``
retry wrapper and the driver loop — across seventeen lines, and failed with
``bash: -c: line 17: syntax error: unexpected end of file``: the seventeenth
line is the one that holds nearly all of it, and it arrived with its quoting
unbalanced. It was first reported the release the wrapper pushed the command
past 8,191 characters.

What the remote runs is now packed (gzip + base64) into a short command of
plain characters that the login shell unpacks and ``eval``s. These run the
packed command under real shells.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from services import remote_commands as rc
from services.remote_conda import TRACK_ENV_SHELL_HELPERS
from services.remote_transport import CommandTooLong
from services.remote_commands import (
    UNPACK_FAILED_EXIT,
    pack_for_login_shell,
    unpack_login_shell_command,
)


_STAGING = "/home/zakary.singer/allwell_staging/runs"


def _run_dir(i: int) -> str:
    """A run directory named as ``remote_run_id`` names them: two 16-hex-digit halves, which gzip cannot shrink."""
    import hashlib

    digest = hashlib.sha256(str(i).encode()).hexdigest()
    return f"{_STAGING}/{digest[:16]}-{digest[16:32]}"


#: What a tracked run adds to the pipeline's own argument list on the host: ``--track`` and its companions, and the
#: host's interpreter as the unquoted shell expansion ``_remote_quote`` lets through (row D2).
_TRACK_ARGS = ["--track", "greedy_nodiv", "--track_model", "general_2d", "--track_no_drift",
               "--track_interval_min", "30", "--track_python", '"$AW_TRACK_PY"']


#: What row D2's launch guard adds to a tracked run's composed command (its spec's text, as one line, for the
#: environment named ``allwell-cellpose``): the guard itself is not built yet, so a tracked run's script gets this
#: prefix, which is what it will weigh.
_D2_GUARD = (
    'AW_TRACK_PY=""\n_aw_tp="$(aw_env_prefix allwell-cellpose)"\n'
    'if aw_track_env_ready "$_aw_tp"; then AW_TRACK_PY="$_aw_tp/bin/python"\n'
    'else echo "[remote] note: tracking is not available on $(hostname): wells will be measured and not tracked. '
    'Run Analyze, Remotes, Bootstrap."\nfi\nexport AW_TRACK_PY\n'
    + TRACK_ENV_SHELL_HELPERS)


def _the_reported_batched_launch(aliases: int = 0, track: bool = False) -> str:
    """The composed batched launch for the reporting cluster's L4 profile, with a
    pipeline argv the length of a real Analyze run's (47 arguments) and what
    ``_BatchedRemoteProcess._start_driver`` appends to it: the auto-threshold
    switch, the suspend request, and — for every run with an empty-well blank —
    ``--background_dir`` plus one ``--background_dir_alias`` per earlier
    attempt the journal recorded. With *track*, the run also carries every tracking flag, and row D2's guard text
    (:data:`_D2_GUARD`) is in front of the command. This is the text the run writes to ``launch.sh``."""
    run = _run_dir(0)
    argv = (["/home/zakary.singer/miniforge3/envs/allwell/bin/python"]
            + [f"--option_{i:02d}_with_a_realistic_length" for i in range(46)]
            + [f"--background_dir={run}/bg", "--no_auto_threshold", "--suspend_file", f"{run}/.aw_suspend"]
            + [f"--background_dir_alias={_run_dir(i)}/bg" for i in range(1, aliases + 1)]
            + (_TRACK_ARGS if track else []))
    driver = rc._batch_driver_snippet(
        run, 4, argv, heartbeat=f"{run}/.aw_heartbeat",
        suspend_request=f"{run}/.aw_suspend")
    composed = rc._compose_driver_cmd(
        "srun --partition=gpu-large-queue --mem=60G --gres=gpu:l4:1 "
        "--constraint=g6.4xlarge --cpus-per-task=16",
        f"{run}/run.pid", driver)
    return _D2_GUARD + composed if track else composed


#: The most earlier attempts a launch can name: the journal keeps ``REMOTE_HISTORY_MAX`` addresses, and the
#: re-attached output directory names one more.
_MOST_ALIASES = 21


def test_the_reported_launch_packs_into_a_short_single_line():
    script = _the_reported_batched_launch()
    assert len(script) > 8191 and script.count("\n") >= 16, (
        "the fixture no longer has the size and shape that failed")
    packed = pack_for_login_shell(script)
    assert "\n" not in packed and "'" not in packed
    assert len(packed) < len(script) / 2, (len(packed), len(script))
    assert unpack_login_shell_command(packed) == script


#: What the ssh line of a batched launch must stay under. The command is a fixed few hundred characters whatever the
#: run carries; this is a bound with room, and the measured figures are in the test's docstring.
_LAUNCH_BOUND = 1_000


@pytest.mark.parametrize("aliases, track", [
    (0, False), (1, False), (_MOST_ALIASES, False),
    (0, True), (1, True), (_MOST_ALIASES, True),
])
def test_the_whole_windows_command_line_stays_under_the_limit(aliases, track):
    """What the limit is about: the ssh command line Windows builds (``list2cmdline``) and Git for Windows'
    ssh.exe parses again, which cut a launch past 8,191 characters. A batched launch is now a script written to the
    run directory (``services.remote_launch_script``) and a short command that sources it after checking its
    ``cksum``, so the line does not grow with the run. Each case builds the script it would write, for a run with a
    blank, 0 / 1 / 21 earlier attempts (the most the journal can name), with and without every tracking flag and row
    D2's guard text, and measures the whole line: ssh, its options, the host and the command. Measured: 834
    characters, 588 of them the command, in all six cases (the script is 20,906 to 24,553 bytes; the command holds
    its path and its checksum, so it differs between cases by the digits' count at most). The old line was 7,294 /
    7,350 / 8,110 untracked at 0 / 1 / 21 aliases, 7,386 / 7,438 / 8,202 with the tracking flags, and about 8,500
    packed with the guard, past the transport's own cap of 8,000, where the launch raised ``CommandTooLong``. The
    script goes on stdin and has no limit."""
    from services.remote_launch_script import launch_command, launch_script_path
    from services.run_journal import REMOTE_HISTORY_MAX

    assert _MOST_ALIASES == REMOTE_HISTORY_MAX + 1
    ssh = [r"C:\Program Files\Git\usr\bin\ssh.exe", "-tt", "-i", r"C:\Users\zakary.singer\.ssh\allwell_ed25519",
           "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=accept-new", "-o", "ConnectTimeout=20",
           "-o", "ServerAliveInterval=30", "-o", "ServerAliveCountMax=20", "hpc-login.example.org"]
    path = launch_script_path(f"{_run_dir(0)}/run.pid")
    script = _the_reported_batched_launch(aliases, track)
    command = launch_command(path, script)
    line = subprocess.list2cmdline(ssh + [command])
    assert len(line) < _LAUNCH_BOUND, len(line)
    # It does not grow with what the script holds: the same command for a script with nothing in it, give or take
    # the checksum's digits. A launch that put the script, or a list of the attempts, back on the line fails this.
    bare = launch_command(path, "true")
    assert abs(len(command) - len(bare)) <= 12, (len(command), len(bare))
    assert len(script) > 20_000
    # The reason for the change, kept visible: the old composition does not fit at the top of the range.
    if track and aliases == _MOST_ALIASES:
        with pytest.raises(CommandTooLong):
            pack_for_login_shell(script)


def test_the_single_shot_launch_with_tracking_still_packs_under_the_cap():
    """The single-shot launch is still one packed command on the line (``RemoteRunner``), so it has to fit
    ``MAX_COMMAND_LINE`` with every tracking flag and row D2's guard text in front. Measured here: 6,532 packed with the
    flags and 7,112 with the emulated guard, against 8,000, for a pipeline argv of a real run's length (47 options)
    and the upload-overlap sentinel, which is the longest shape."""
    from services.remote_transport import MAX_COMMAND_LINE

    run = _run_dir(0)
    argv = (["/home/zakary.singer/miniforge3/envs/allwell/bin/python"]
            + [f"--option_{i:02d}_with_a_realistic_length" for i in range(46)] + _TRACK_ARGS)
    cmd = rc._compose_remote_cmd(
        "srun --partition=gpu-large-queue --mem=60G --gres=gpu:l4:1 --constraint=g6.4xlarge --cpus-per-task=16",
        f"{run}/run.pid", argv, cache_hit=False, upload_sentinel=f"{run}/.aw_upload_done",
        upload_heartbeat=f"{run}/.aw_upload_heartbeat")
    bare = len(pack_for_login_shell(cmd))
    tracked = len(pack_for_login_shell(_D2_GUARD + cmd))
    assert bare < tracked < MAX_COMMAND_LINE, (bare, tracked)
    assert MAX_COMMAND_LINE - tracked > 500, "the single-shot launch has no room left for the guard to grow"


@pytest.mark.parametrize("shell", ["sh", "bash"])
def test_the_login_shell_runs_it_as_itself(shell, tmp_path):
    """``eval`` in the login shell keeps ``$$`` the shell's own PID and lets
    ``exec`` replace it — what the pidfile and the cancel channel rely on."""
    pidfile = tmp_path / "run.pid"
    script = (f'echo $$ > "{pidfile}"\n'
              'line_two="a \'quoted\' \\"value\\" — with an em-dash"\n'
              'exec printf "%s|%s\\n" "$line_two" "$$"')
    proc = subprocess.Popen([shell, "-c", pack_for_login_shell(script)],
                            stdout=subprocess.PIPE, text=True, encoding="utf-8")
    out, _ = proc.communicate(timeout=20)
    assert proc.returncode == 0
    assert pidfile.read_text().strip() == str(proc.pid)
    assert out == f'a \'quoted\' "value" — with an em-dash|{proc.pid}\n'


def test_a_remote_that_cannot_unpack_says_so_instead_of_succeeding(tmp_path):
    """No gzip: evaluating an empty script would exit 0 and read as a run that
    finished. It has to fail, and say why."""
    bindir = tmp_path / "bin"
    bindir.mkdir()
    base64_bin = next(Path(d) / "base64" for d in os.environ["PATH"].split(os.pathsep)
                      if (Path(d) / "base64").exists())
    (bindir / "base64").symlink_to(base64_bin)
    out = subprocess.run(
        ["/bin/sh", "-c", pack_for_login_shell("echo should not run")],
        capture_output=True, text=True, env={"PATH": str(bindir)}, timeout=20)
    assert out.returncode == UNPACK_FAILED_EXIT
    assert "could not unpack the launch command" in out.stdout
    assert "should not run" not in out.stdout
