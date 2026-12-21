"""A tracked remote run gets its tracking interpreter from the launch guard (tracker row D2).

The pipeline tracks each finished well in a process of its own, under the interpreter ``--track_python`` names. On a
remote host that interpreter is the Cellpose environment's python, which only the host can find, so the run sends the
one word ``--track_python="$AW_TRACK_PY"`` and the launch guard (``services.remote_conda._conda_env_guard(sel, track=True)``) sets the
variable: the environment's python when it is ready for tracking, empty when it is not (the launcher then marks each
well not tracked, ``tests/test_track_launch.py``). An unready tracking environment never stops a run.

The guard is run in bash against a stub ``conda`` (``tests/test_remote_conda_env.py``'s); ``aw_track_env_ready`` itself
is held by ``tests/test_track_env_readiness.py``, so here the helper is swapped for one that answers as told.
"""

from __future__ import annotations

import shutil
import subprocess

import pytest

from services.remote_commands import (
    _compose_driver_cmd, _compose_remote_cmd, _handover_driver_body, _handover_job_body,
)
from services.remote_conda import (
    CELLPOSE_CONDA_ENV, DEFAULT_ENV_SELECTOR, TRACK_ENV_SHELL_HELPERS, _conda_env_guard, runs_tracking,
)
from services.remote_config import RemoteHost
from services.remote_runner import LocalInputMode, OutputFilter, RemoteRunner
from services.remote_transport import AW_TRACK_PY_ARG, _remote_join, pack_for_login_shell
from tests._pipeline_plate import stubbed_segmenter  # noqa: F401 — a fixture, used by name
from tests.test_remote_conda_env import _make_env, _stub_conda, remote_home  # noqa: F401

_NEEDS_BASH = pytest.mark.skipif(shutil.which("bash") is None, reason="needs a POSIX shell to run the guard")
_SELECTORS = [DEFAULT_ENV_SELECTOR, ("name", "allwell"), ("prefix", "{allwell}"),
              ("prefer", f"{CELLPOSE_CONDA_ENV} allwell")]
_BASE = ["python", "pm.py", "--input_dir", "/in", "--output_dir", "/out"]
_STUB_READY = ("aw_track_env_ready() { [ \"${AW_STUB_TRACK_RC:-0}\" = 0 ] && return 0; "
               "AW_NOT_READY=\"the stub says no\"; return 1; }\n")


def _guard_text(selector, tmp_path) -> str:
    kind, value = selector
    return _conda_env_guard((kind, value.replace("{allwell}", str(tmp_path / "envs" / "allwell"))), track=True)


def _hosts(tmp_path, remote_home, *, cellpose=True):  # noqa: F811
    """A stub conda that knows ``allwell`` and, by default, the Cellpose env; the Cellpose env's prefix."""
    _, binder = remote_home
    envs = {"base": "/opt/conda", "allwell": str(_make_env(tmp_path / "envs" / "allwell", valid=True))}
    cellpose_prefix = tmp_path / "envs" / CELLPOSE_CONDA_ENV
    if cellpose:
        envs[CELLPOSE_CONDA_ENV] = str(_make_env(cellpose_prefix, valid=True))
        (cellpose_prefix / "bin" / "python").write_text("#!/bin/sh\nexit 0\n")     # the module probe finds everything
    _stub_conda(binder, envs=envs)
    return cellpose_prefix


def _run(guard: str, then: str, *, rc: int) -> subprocess.CompletedProcess:
    text = guard.replace(TRACK_ENV_SHELL_HELPERS, _STUB_READY)
    assert _STUB_READY in text, "the guard no longer carries the tracking helpers it resolves with"
    return subprocess.run(["bash", "-c", text + "; " + then], capture_output=True, text=True,
                          env={**__import__("os").environ, "AW_STUB_TRACK_RC": str(rc)})


# ── the guard text ─────────────────────────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("selector", _SELECTORS)
def test_the_default_guard_says_nothing_of_tracking(selector, tmp_path):
    kind, value = selector
    guard = _conda_env_guard((kind, value.replace("{allwell}", "/e/allwell")))
    assert "AW_TRACK_PY" not in guard and "aw_track_env_ready" not in guard
    assert guard == _conda_env_guard((kind, value.replace("{allwell}", "/e/allwell")), track=False)


@_NEEDS_BASH
@pytest.mark.parametrize("selector", _SELECTORS)
def test_a_ready_tracking_env_is_the_interpreter_for_every_kind_of_selector(selector, remote_home, tmp_path):  # noqa: F811
    prefix = _hosts(tmp_path, remote_home)
    r = _run(_guard_text(selector, tmp_path), 'echo "PY=[$AW_TRACK_PY] RC=$?"', rc=0)
    assert r.returncode == 0, r.stderr
    assert f"PY=[{prefix}/bin/python] RC=0" in r.stdout
    assert "tracking is not available" not in r.stdout


@_NEEDS_BASH
@pytest.mark.parametrize("selector", _SELECTORS)
def test_an_unready_tracking_env_leaves_it_empty_says_so_and_does_not_stop_the_run(selector, remote_home, tmp_path):  # noqa: F811
    _hosts(tmp_path, remote_home)
    r = _run(_guard_text(selector, tmp_path), 'echo "PY=[$AW_TRACK_PY] ENV=[$(printenv AW_TRACK_PY)] REACHED"', rc=1)
    assert r.returncode == 0, r.stderr
    assert "PY=[] ENV=[] REACHED" in r.stdout
    assert ("[remote] note: tracking is not available on " in r.stdout
            and "wells will be measured and not tracked (the stub says no). Run Analyze, Remotes, Bootstrap." in r.stdout)


@_NEEDS_BASH
def test_tracking_changes_neither_the_guard_s_exit_status_nor_its_not_ready_text(remote_home, tmp_path):  # noqa: F811
    """A host with no usable env still stops the run with the guard's own message, whether or not it tracks."""
    _, binder = remote_home
    _stub_conda(binder, envs={"base": "/opt/conda"})
    plain = subprocess.run(["bash", "-c", _conda_env_guard(("name", "allwell")) + "; echo REACHED"],
                           capture_output=True, text=True)
    tracked = _run(_conda_env_guard(("name", "allwell"), track=True), "echo REACHED", rc=1)
    assert plain.returncode == tracked.returncode == 127
    assert "REACHED" not in plain.stdout + tracked.stdout
    assert plain.stderr == tracked.stderr


@_NEEDS_BASH
def test_the_guard_asks_about_the_cellpose_env_by_its_one_name(remote_home, tmp_path):  # noqa: F811
    """With the tracking helper stubbed to ask what it was given, the argument is the Cellpose env's prefix."""
    prefix = _hosts(tmp_path, remote_home)
    guard = _guard_text(("name", "allwell"), tmp_path).replace(
        TRACK_ENV_SHELL_HELPERS, 'aw_track_env_ready() { echo "ASKED $1"; return 0; }\n')
    r = subprocess.run(["bash", "-c", guard + "; echo done"], capture_output=True, text=True)
    assert f"ASKED {prefix}" in r.stdout


# ── the argument and the composed commands ─────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("argv, tracks", [
    ([*_BASE, "--track", "greedy"], True), ([*_BASE, "--track=greedy"], True), (_BASE, False),
    ([*_BASE, "--track_python", "/x"], False),
])
def test_which_runs_track(argv, tracks):
    assert runs_tracking(argv) is tracks


def _remote_argv(local):
    runner = RemoteRunner(RemoteHost(name="h", ssh_alias="h"))
    return runner, runner._build_remote_argv(local, "/r/in", "/r/out", OutputFilter.FULL, LocalInputMode.ZIP)


def test_a_tracked_run_sends_the_interpreter_as_the_shell_expansion_and_other_runs_send_nothing():
    runner, argv = _remote_argv([*_BASE, "--track", "greedy"])
    assert runner.track_requested is True
    # one word, flag and value together: an empty value must not become an empty argument, which older conda's
    # `conda run` joins unquoted and loses, leaving `--track_python` with the next flag as its value
    assert AW_TRACK_PY_ARG == '--track_python="$AW_TRACK_PY"'
    assert argv.count(AW_TRACK_PY_ARG) == 1 and "--track_python" not in argv
    joined = _remote_join(argv)
    assert ' --track_python="$AW_TRACK_PY"' in joined and "'--track_python" not in joined and "'\"$AW_TRACK_PY" not in joined
    runner, argv = _remote_argv(_BASE)
    assert runner.track_requested is False
    assert not any(a.startswith("--track_python") for a in argv) and "AW_TRACK_PY" not in _remote_join(argv)
    # chosen per run, not kept from the last
    runner._build_remote_argv([*_BASE, "--track", "greedy"], "/r/in", "/r/out", OutputFilter.FULL, LocalInputMode.ZIP)
    assert runner.track_requested is True


def test_the_interpreter_is_never_in_the_local_argument_list_the_run_address_comes_from():
    local = [*_BASE, "--track", "greedy"]
    _remote_argv(local)
    assert not any(a.startswith("--track_python") for a in local)


@pytest.mark.parametrize("compose", [
    lambda track: _compose_remote_cmd("srun --x", "/r/run.pid", ["python"], cache_hit=False, track=track),
    lambda track: _compose_remote_cmd("", "/r/run.pid", ["python"], cache_hit=False, track=track),
    lambda track: _compose_driver_cmd("srun --x", "/r/run.pid", "true", track=track),
    lambda track: _compose_driver_cmd("", "/r/run.pid", "true", track=track),
    lambda track: _handover_job_body(["python"], track=track),
    lambda track: _handover_driver_body("true", track=track),
], ids=["single-scheduled", "single-login", "driver-scheduled", "driver-login", "handover-job", "handover-driver"])
def test_every_composition_carries_the_resolution_when_asked_and_not_otherwise(compose):
    assert "AW_TRACK_PY" not in compose(False)
    tracked = compose(True)
    assert "aw_track_env_ready" in tracked and "export AW_TRACK_PY" in tracked
    assert tracked.index("export AW_TRACK_PY") > tracked.index("aw_env_is_valid")     # after the guard's own checks


@_NEEDS_BASH
def test_the_argument_reaches_the_pipeline_as_the_interpreter_the_guard_found(remote_home, tmp_path):  # noqa: F811
    """The guard, then the argument list as the runner quotes it, then a program that prints what it was given."""
    prefix = _hosts(tmp_path, remote_home)
    _runner, argv = _remote_argv([*_BASE, "--track", "greedy"])
    show = tmp_path / "show.sh"
    show.write_text('#!/bin/sh\nfor a in "$@"; do echo "ARG[$a]"; done\n')
    show.chmod(0o755)
    guard = _guard_text(("name", "allwell"), tmp_path)
    tail = _remote_join([str(show), AW_TRACK_PY_ARG, "--suspend_file", "/r/.s"])
    ready = _run(guard, tail, rc=0)
    assert ready.stdout.endswith(f"ARG[--track_python={prefix}/bin/python]\nARG[--suspend_file]\nARG[/r/.s]\n")
    unready = _run(guard, tail, rc=1)
    assert unready.stdout.endswith("ARG[--track_python=]\nARG[--suspend_file]\nARG[/r/.s]\n")


# ── the four places a run is composed ──────────────────────────────────────────────────────────────────────────────
# `track=` is a keyword with a default, so a call site that forgets it composes a guard without the resolution and
# sends `--track_python="$AW_TRACK_PY"` into an empty variable: every tracked well is then marked not tracked with the
# environment sitting ready. Each site is driven through its own method, for a run that tracks and one that does not.


def _prepared():
    import types

    paths = types.SimpleNamespace(pidfile="/r/run.pid", sentinel="/r/.s", heartbeat="/r/.h", suspend_request="/r/.sr")
    prep = types.SimpleNamespace(run_id="id", key="k" * 16, remote_input="/r/in", remote_output="/r/out", paths=paths)
    return prep, types.SimpleNamespace(mode=LocalInputMode.ZIP)


def _scheduled_runner():
    return RemoteRunner(RemoteHost(name="h", ssh_alias="h", compute_launcher="srun --time=1:00:00"))


@pytest.mark.parametrize("tracked", [True, False])
def test_the_single_launch_composes_the_guard_for_a_run_that_tracks(tracked):
    from services.remote_transport import unpack_login_shell_command

    runner = _scheduled_runner()
    prep, zipped = _prepared()
    argv = [*_BASE, "--track", "greedy"] if tracked else _BASE
    _overlap, ssh = runner._compose_launch(prep, zipped, argv, OutputFilter.FULL, False, lambda _t: None)
    text = unpack_login_shell_command(ssh[-1])
    assert ("export AW_TRACK_PY" in text) is tracked
    assert ('--track_python="$AW_TRACK_PY"' in text) is tracked


@pytest.mark.parametrize("tracked", [True, False])
def test_the_single_hand_over_composes_the_guard_for_a_run_that_tracks(tracked):
    import types

    runner = _scheduled_runner()
    prep, zipped = _prepared()
    bodies: list[str] = []
    reservation = types.SimpleNamespace(hand_over=lambda body, **kw: bodies.append(body))
    argv = [*_BASE, "--track", "greedy"] if tracked else _BASE
    runner._hand_over(reservation, prep, zipped, argv, OutputFilter.FULL)
    [body] = bodies
    assert ("export AW_TRACK_PY" in body) is tracked
    assert ('--track_python="$AW_TRACK_PY"' in body) is tracked


@pytest.mark.parametrize("tracked", [True, False])
def test_the_batched_launch_and_hand_over_compose_the_guard_for_a_run_that_tracks(tracked, tmp_path, monkeypatch):
    import types

    from tests.test_batch_driver import _batched, _FakeProc, _stub_runner

    proc = _FakeProc()
    p = _batched(tmp_path, ["A01"])
    _stub_runner(p, proc, [])
    p._runner.track_requested = tracked
    written: list[str] = []
    monkeypatch.setattr("services.remote_process.write_launch_script",
                        lambda host, pidfile, script: written.append(script) or "/r/run-test/launch.sh")
    monkeypatch.setattr("subprocess.Popen", lambda argv, **kw: proc)
    run = types.SimpleNamespace(remote_pidfile="/r/run-test/run.pid")
    assert p._launch(p._runner.host, run, "echo driver", 1, "") is True
    [script] = written
    assert ("export AW_TRACK_PY" in script) is tracked
    # the same run handed to a job queued before staging
    bodies: list[str] = []
    p._reservation = types.SimpleNamespace(hand_over=lambda body, **kw: bodies.append(body) or proc)
    assert p._launch(p._runner.host, run, "echo driver", 1, "") is True
    [body] = bodies
    assert ("export AW_TRACK_PY" in body) is tracked


# ── the one-word argument, and the composed command as the host's login shell runs it ──────────────────────────────


def test_an_empty_interpreter_parses_and_leads_to_a_well_that_is_measured_and_marked_skipped(
        tmp_path, monkeypatch, stubbed_segmenter):  # noqa: F811
    """`--track_python=` is what an unready host sends. It has to parse (as the empty string, which the launcher
    reads as no interpreter) and end in the skipped path, not in an argparse error that fails the run."""
    import json

    from pipeline.cli_args import build_parser
    from tests._pipeline_plate import _plate, run_main
    from tests.test_track_launch import _BASE as parse_base, _options

    args = build_parser().parse_args([*parse_base, "--track", "greedy", "--track_python="])
    assert args.track_python == ""
    assert _options("--track", "greedy", "--track_python=")["python"] == ""
    plate = _plate(tmp_path)
    assert run_main(monkeypatch, plate, extra=("--track", "greedy", "--track_python=")) == 0
    record = json.loads((plate / "out" / "tracks" / "C01_record.json").read_text())
    assert record["not_tracked"] == {"status": "skipped",
                                     "reason": "the tracking environment is not ready on this host (run Bootstrap)"}


@_NEEDS_BASH
def test_the_note_for_an_unready_environment_says_why(remote_home, tmp_path):  # noqa: F811
    """The real readiness helper, against a host whose Cellpose environment does not exist."""
    _hosts(tmp_path, remote_home, cellpose=False)
    guard = _guard_text(("name", "allwell"), tmp_path)
    r = subprocess.run(["bash", "-c", guard + '; echo "PY=[$AW_TRACK_PY]"'], capture_output=True, text=True)
    assert "PY=[]" in r.stdout
    [note] = [line for line in r.stdout.splitlines() if line.startswith("[remote] note:")]
    assert note.endswith("wells will be measured and not tracked (it is not a conda environment). "
                         "Run Analyze, Remotes, Bootstrap."), note


def _login_shell_host(tmp_path, remote_home, *, cellpose):  # noqa: F811
    """A scratch home whose login shell finds a stub conda.sh and a stub ``conda`` that, for ``conda run``, prints
    every argument it was given as ``ARG[...]`` (what the pipeline would have received)."""
    home, binder = remote_home
    prefix = _hosts(tmp_path, remote_home, cellpose=cellpose)
    (home / "miniforge3" / "etc" / "profile.d").mkdir(parents=True)
    (home / "miniforge3" / "etc" / "profile.d" / "conda.sh").write_text("")
    # /etc/profile resets PATH on some systems; a login shell then reads this
    (home / ".bash_profile").write_text(f'export PATH="{binder}:$PATH"\n')
    stub = binder / "conda"
    stub.write_text(stub.read_text().replace(
        "esac\n", '  "run --no-capture-output") shift; for a in "$@"; do echo "ARG[$a]"; done ;;\nesac\n'))
    return prefix


def _as_sent(tmp_path, local_argv):
    """The command the runner sends for *local_argv*, packed as the ssh line carries it."""
    runner = RemoteRunner(RemoteHost(name="h", ssh_alias="h"))
    argv = runner._build_remote_argv(local_argv, "/r/in", "/r/out", OutputFilter.FULL, LocalInputMode.ZIP)
    return pack_for_login_shell(_compose_remote_cmd(
        "", str(tmp_path / "run.pid"), argv, cache_hit=False, env_selector=runner.env_selector,
        track=runner.track_requested))


@_NEEDS_BASH
def test_the_pipeline_receives_the_interpreter_the_guard_found_through_a_login_shell(remote_home, tmp_path):  # noqa: F811
    prefix = _login_shell_host(tmp_path, remote_home, cellpose=True)
    r = subprocess.run(["bash", "-lc", _as_sent(tmp_path, [*_BASE, "--track", "greedy"])],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    args = [line[4:-1] for line in r.stdout.splitlines() if line.startswith("ARG[")]
    assert f"--track_python={prefix}/bin/python" in args
    assert "--track" in args and args[args.index("--track") + 1] == "greedy"


@_NEEDS_BASH
def test_an_unready_environment_reaches_the_pipeline_as_an_empty_value_in_the_same_word_with_the_note(
        remote_home, tmp_path):  # noqa: F811
    _login_shell_host(tmp_path, remote_home, cellpose=False)
    r = subprocess.run(["bash", "-lc", _as_sent(tmp_path, [*_BASE, "--track", "greedy"])],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    args = [line[4:-1] for line in r.stdout.splitlines() if line.startswith("ARG[")]
    assert "--track_python=" in args and "--track_python" not in args
    assert "[remote] note: tracking is not available on" in r.stdout
    assert "(it is not a conda environment)" in r.stdout


@_NEEDS_BASH
def test_a_run_that_does_not_track_sends_no_interpreter_and_no_note(remote_home, tmp_path):  # noqa: F811
    _login_shell_host(tmp_path, remote_home, cellpose=True)
    r = subprocess.run(["bash", "-lc", _as_sent(tmp_path, _BASE)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert "track_python" not in r.stdout and "note: tracking" not in r.stdout


@pytest.mark.parametrize("tracked", [True, "volume", False])
def test_the_batched_driver_is_composed_for_a_tracked_run_by_the_real_runner(
        tracked, tmp_path, monkeypatch, stop_fetchers):
    """`_start_driver` with the real `RemoteRunner._build_remote_argv`: nothing here sets `track_requested`
    but the code that decides it."""
    from tests.test_batch_driver import _batched, _FakeProc, _stub_runner

    proc = _FakeProc()
    p = _batched(tmp_path, ["A01"])
    _stub_runner(p, proc, [])
    stub = p._runner
    runner = RemoteRunner(RemoteHost(name="h", ssh_alias="h", compute_launcher="srun --time=1:00:00"))
    runner._cache, runner._run = stub._cache, stub._run
    runner._claim_run_dirs = lambda *a, **k: ""
    p._runner = runner
    p._pipeline_argv = [*_BASE, *(["--z_handling", "volume"] if tracked == "volume" else []),
                        *(["--track", "greedy"] if tracked else [])]
    written: list[str] = []
    monkeypatch.setattr("services.remote_process.write_launch_script",
                        lambda host, pidfile, script: written.append(script) or "/r/run-test/launch.sh")
    monkeypatch.setattr("subprocess.Popen", lambda argv, **kw: proc)
    assert runner.track_requested is False
    p._start_driver(1)
    assert runner.track_requested == tracked and type(runner.track_requested) is type(tracked)
    [script] = written
    assert ("export AW_TRACK_PY" in script) is bool(tracked)
    assert (AW_TRACK_PY_ARG in script) is bool(tracked)
    assert ("track_python" in script) is bool(tracked)
    # a whole-volume run asks the host for the self-test's 3-D case; any other tracked run does not
    assert ('aw_track_env_ready "$_aw_tp" volume;' in script) is (tracked == "volume")
    assert ('aw_track_env_ready "$_aw_tp" "";' in script) is (tracked is True)
