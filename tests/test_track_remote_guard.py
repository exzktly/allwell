"""A tracked remote run gets its tracking interpreter from the launch guard (tracker row D2).

The pipeline tracks each finished well in a process of its own, under the interpreter ``--track_python`` names. On a
remote host that interpreter is the Cellpose environment's python, which only the host can find, so the run sends the
argument ``"$AW_TRACK_PY"`` and the launch guard (``services.remote_conda._conda_env_guard(sel, track=True)``) sets the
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
from services.remote_transport import _remote_join
from tests.test_remote_conda_env import _make_env, _stub_conda, remote_home  # noqa: F401

_NEEDS_BASH = pytest.mark.skipif(shutil.which("bash") is None, reason="needs a POSIX shell to run the guard")
_SELECTORS = [DEFAULT_ENV_SELECTOR, ("name", "allwell"), ("prefix", "{allwell}"),
              ("prefer", f"{CELLPOSE_CONDA_ENV} allwell")]
_BASE = ["python", "pm.py", "--input_dir", "/in", "--output_dir", "/out"]
_STUB_READY = "aw_track_env_ready() { return \"${AW_STUB_TRACK_RC:-0}\"; }\n"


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
            and "wells will be measured and not tracked. Run Analyze, Remotes, Bootstrap." in r.stdout)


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
    assert argv[argv.index("--track_python") + 1] == '"$AW_TRACK_PY"'
    joined = _remote_join(argv)
    assert ' --track_python "$AW_TRACK_PY"' in joined and "'\"$AW_TRACK_PY\"'" not in joined
    runner, argv = _remote_argv(_BASE)
    assert runner.track_requested is False
    assert "--track_python" not in argv and "AW_TRACK_PY" not in _remote_join(argv)
    # chosen per run, not kept from the last
    runner._build_remote_argv([*_BASE, "--track", "greedy"], "/r/in", "/r/out", OutputFilter.FULL, LocalInputMode.ZIP)
    assert runner.track_requested is True


def test_the_interpreter_is_never_in_the_local_argument_list_the_run_address_comes_from():
    local = [*_BASE, "--track", "greedy"]
    _remote_argv(local)
    assert "--track_python" not in local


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
    tail = _remote_join([str(show), *argv[argv.index("--track_python"):argv.index("--track_python") + 2]])
    ready = _run(guard, tail, rc=0)
    assert f"ARG[--track_python]\nARG[{prefix}/bin/python]\n" in ready.stdout
    unready = _run(guard, tail, rc=1)
    assert "ARG[--track_python]\nARG[]\n" in unready.stdout


# ── the four places a run is composed ──────────────────────────────────────────────────────────────────────────────
# `track=` is a keyword with a default, so a call site that forgets it composes a guard without the resolution and
# sends `--track_python "$AW_TRACK_PY"` into an empty variable: every tracked well is then marked not tracked with the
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
    assert ('--track_python "$AW_TRACK_PY"' in text) is tracked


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
    assert ('--track_python "$AW_TRACK_PY"' in body) is tracked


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
