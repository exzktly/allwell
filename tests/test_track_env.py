"""Cell tracking's environment on a remote host: its requirements file, its roster and its own install step.

Everything Trackastra needs is kept apart from what Cellpose needs, so a host where tracking fails to install still runs
Cellpose in ``allwell-cellpose`` exactly as before. Held here: the file against the roster, the constraint that keeps
the Cellpose pins in force, that neither Cellpose roster names tracking, and that the file is sent to the host.
"""

from __future__ import annotations

import re
import types
from pathlib import Path

import pytest

from services import remote_bootstrap as rb
from services.remote_conda import CELLPOSE_IMPORTS
from services.remote_manifest import _REQUIRED_REMOTE_FILES

_ROOT = Path(__file__).resolve().parents[1]
_REQ = _ROOT / rb.TRACKING_REQUIREMENTS


def _requirements() -> tuple[set[str], dict[str, str]]:
    names, pins = set(), {}
    for raw in _REQ.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line or line.startswith("-"):
            continue
        name = re.split(r"[\s=<>!~;\[]", line, maxsplit=1)[0].lower()
        names.add(name)
        if "==" in line and ";" not in line:
            pins[name] = line.split("==", 1)[1].strip()
    return names, pins


def test_the_tracking_file_pins_exactly_what_the_roster_names():
    names, pins = _requirements()
    assert names == set(rb.TRACKING_REQUIRED_IMPORTS)
    assert pins == rb.TRACKING_VERSION_PINS
    assert pins == {"trackastra": "0.5.3", "motile": "0.4.0"}


def test_no_requirement_line_installs_gurobi():
    for name in (rb.CELLPOSE_REQUIREMENTS, rb.TRACKING_REQUIREMENTS):
        for raw in (_ROOT / name).read_text(encoding="utf-8").splitlines():
            line = raw.split("#", 1)[0]
            assert "gurobi" not in line.lower(), (name, raw)


def test_the_tracking_file_is_constrained_by_the_cellpose_file():
    lines = [raw.split("#", 1)[0].strip() for raw in _REQ.read_text(encoding="utf-8").splitlines()]
    first = next(line for line in lines if line)
    assert first == "-c requirements-remote-cellpose.txt"


def test_the_cellpose_rosters_do_not_name_trackastra():
    for roster in (rb.CELLPOSE_REQUIRED_IMPORTS, rb.CELLPOSE_VERSION_PINS, CELLPOSE_IMPORTS):
        assert "trackastra" not in roster and "motile" not in roster, roster


def test_the_tracking_file_is_sent_and_bundled():
    assert "requirements-remote-tracking.txt" in _REQUIRED_REMOTE_FILES
    spec = (_ROOT / "_Docs" / "_Installation" / "all_well.spec").read_text(encoding="utf-8")
    assert '(str(_parent / "requirements-remote-tracking.txt"), "."),' in spec


# ── the install step and the probe (A3) ──────────────────────────────────────


def _probe(**kw) -> rb.HostProbe:
    base = dict(has_conda=True, has_repo=True, has_env=True, tensorflow_version="2.13.0", stardist_ok=True,
                gpu_visible=True, python_version="3.10.14", cellpose_env=True)
    base.update(kw)
    return rb.HostProbe(**base)


def _install(monkeypatch, probe, returncode=0):
    calls, said = [], []
    monkeypatch.setattr(rb, "_ssh_run", lambda *a, **k: calls.append((a, k))
                        or types.SimpleNamespace(stdout="", returncode=returncode))
    monkeypatch.setattr(rb, "say", said.append)
    return rb.install_tracking_deps("h", probe), calls, said


def test_a_complete_tracking_install_is_left_alone(monkeypatch):
    result, calls, _said = _install(monkeypatch, _probe())
    assert result is True and calls == []


def test_a_missing_trackastra_is_installed_with_its_own_markers(monkeypatch):
    result, calls, _said = _install(monkeypatch, _probe(tracking_missing_modules=("trackastra",)))
    assert result is True
    (_args, kwargs), = calls
    script = kwargs["input"]
    assert "conda activate allwell-cellpose\n" in script
    assert "requirements-remote-tracking.txt" in script
    assert ".pip_tracking_running" in script and ".pip_tracking_failed" in script
    assert ".pip_cellpose_" not in script and ".pip_running" not in script


def test_a_failed_tracking_install_is_said_and_returns_false(monkeypatch):
    result, calls, said = _install(monkeypatch, _probe(tracking_missing_modules=("trackastra",)), returncode=1)
    assert result is False and len(calls) == 1
    (line,) = [s for s in said if "failed" in s]
    assert "Cellpose runs are unaffected" in line and ".pip_tracking_install.log" in line


def test_tracking_is_not_installed_into_an_incomplete_cellpose_env(monkeypatch):
    result, calls, said = _install(
        monkeypatch, _probe(cellpose_off_pin=("torch==2.4.1",), tracking_missing_modules=("trackastra",)))
    assert result is False and calls == []
    assert said == ["the Cellpose environment is not complete, so cell tracking was not installed"]


def test_the_probe_parses_the_tracking_lines(monkeypatch):
    stdout = ("has_conda=true\nhas_env=true\ntensorflow_version=2.13.0\ngpu_visible=true\nmissing_modules=\n"
              "off_pin=\ncellpose_env=true\ncellpose_missing_modules=\ncellpose_off_pin=\ncellpose_cuda=True\n"
              "cellpose_pip_in_progress=false\ntracking_missing_modules=trackastra,motile\n"
              "tracking_off_pin=motile==0.4.0\ntracking_pip_failed=true\ntracking_pip_in_progress=true\n")
    monkeypatch.setattr(rb, "_ssh_run", lambda *a, **k: types.SimpleNamespace(stdout=stdout))
    probe = rb.probe_host("h")
    assert probe.tracking_missing_modules == ("trackastra", "motile")
    assert probe.tracking_off_pin == ("motile==0.4.0",)
    assert probe.tracking_pip_failed is True and probe.tracking_pip_in_progress is True
    monkeypatch.setattr(rb, "_ssh_run", lambda *a, **k: types.SimpleNamespace(stdout="has_conda=true\n"))
    bare = rb.probe_host("h")
    assert bare.tracking_missing_modules == () and bare.tracking_pip_failed is False


def test_the_probe_script_carries_the_tracking_roster():
    script = rb._PROBE_SCRIPT
    assert not re.search(r"__[A-Z][A-Z_]*__", script)
    assert " ".join(rb.TRACKING_REQUIRED_IMPORTS.values()) in script
    assert "trackastra==0.5.3 motile==0.4.0" in script


def test_a_decline_does_not_depend_on_which_cellpose_fault_there_is(monkeypatch):
    """Each fault alone, with tracking itself missing so that anything but a decline would install."""
    for fault in ({"cellpose_pip_failed": True}, {"cellpose_env": False}, {"cellpose_missing_modules": ("torch",)},
                  {"cellpose_off_pin": ("torch==2.4.1",)}):
        result, calls, said = _install(monkeypatch, _probe(tracking_missing_modules=("trackastra",), **fault))
        assert result is False and calls == [], fault
        assert said == ["the Cellpose environment is not complete, so cell tracking was not installed"], fault


def test_a_failed_tracking_install_marker_alone_triggers_the_install(monkeypatch):
    """Every module imports and every pin holds, yet the last install failed: it runs again."""
    result, calls, _said = _install(monkeypatch, _probe(tracking_pip_failed=True))
    assert result is True and len(calls) == 1


def test_the_tracking_helper_is_not_in_the_helpers_every_run_carries():
    from services.remote_conda import CONDA_ENV_SHELL_HELPERS, TRACK_ENV_SHELL_HELPERS, _conda_env_guard

    assert "aw_track_env_ready" not in CONDA_ENV_SHELL_HELPERS
    assert "aw_track_env_ready() {" in TRACK_ENV_SHELL_HELPERS
    for selector in (("name", "allwell"), ("prefer", "allwell-cellpose allwell")):
        assert "aw_track_env_ready" not in _conda_env_guard(selector)


# ── main's use of the step (A3) ──────────────────────────────────────────────


def _run_main(monkeypatch, probes, *, installed=True, prepared=True):
    """``rb.main(["h"])`` with every remote step stubbed; returns ``(steps, tracking_probe_args)``. *installed* is
    what the tracking install step answers."""
    steps, given = [], []
    queue = iter(probes)

    def probe(*a, **k):
        steps.append("probe")
        item = next(queue)
        if isinstance(item, Exception):
            raise item
        return item

    def step(name, result=None):
        return lambda *a, **k: steps.append(name) or result

    monkeypatch.setattr(rb, "_open_log_file", lambda: (None, None))
    monkeypatch.setattr(rb, "_load_existing_key", lambda alias: "")
    monkeypatch.setattr(rb, "probe_host", probe)
    for name in ("install_miniforge_if_missing", "ensure_env_and_staging", "sync_required_files",
                 "install_pip_deps", "install_cellpose_deps"):
        monkeypatch.setattr(rb, name, step(name))
    monkeypatch.setattr(rb, "install_tracking_deps",
                        lambda alias, p, **k: steps.append("install_tracking_deps") or given.append(p) or installed)
    monkeypatch.setattr(rb, "prepare_tracking", step("prepare_tracking", prepared))
    monkeypatch.setattr(rb, "measure_bandwidth", step("measure_bandwidth", 100.0))
    monkeypatch.setattr(rb, "write_or_update_remotes_toml", step("write", ("/x/remotes.toml", "[remote.h]", True)))
    import services.remote_config as rc
    monkeypatch.setattr(rc, "get_remote", lambda alias: None, raising=False)
    assert rb.main(["h"]) == 0
    return steps, given


def test_a_fresh_host_gets_tracking_judged_by_the_probe_taken_after_the_cellpose_install(monkeypatch):
    """The first probe saw no Cellpose env, which would make the step decline; the second saw the env the install
    just made, with tracking missing. The step must be handed the second."""
    first = _probe(cellpose_env=False)
    after = _probe(cellpose_env=True, tracking_missing_modules=("trackastra", "motile"))
    steps, given = _run_main(monkeypatch, [first, after])
    assert len(given) == 1 and given[0] is after
    assert steps[-5:] == ["probe", "install_tracking_deps", "prepare_tracking", "measure_bandwidth", "write"]


def test_the_weights_are_not_prepared_when_the_tracking_install_declined_or_failed(monkeypatch):
    """``prepare_tracking`` builds on an installed Trackastra, so a ``False`` from the install step skips it and
    the bootstrap still measures bandwidth and writes the remote."""
    steps, given = _run_main(monkeypatch, [_probe(), _probe(tracking_missing_modules=("trackastra",))],
                             installed=False)
    assert len(given) == 1
    assert steps[-4:] == ["probe", "install_tracking_deps", "measure_bandwidth", "write"]
    assert "prepare_tracking" not in steps


def test_a_host_that_cannot_be_probed_after_the_install_is_said_and_the_bootstrap_goes_on(monkeypatch, capsys):
    import subprocess

    steps, given = _run_main(monkeypatch, [_probe(), subprocess.CalledProcessError(255, "ssh")])
    assert given == [] and "install_tracking_deps" not in steps and steps[-2:] == ["measure_bandwidth", "write"]
    assert ("cell tracking was not installed: the host could not be probed after the Cellpose install"
            in capsys.readouterr().out)


# ── the weights step (A4) ────────────────────────────────────────────────────


def _prepare(monkeypatch, returncode=0):
    calls, said = [], []
    monkeypatch.setattr(rb, "_ssh_run", lambda *a, **k: calls.append((a, k))
                        or types.SimpleNamespace(stdout="", returncode=returncode))
    monkeypatch.setattr(rb, "say", said.append)
    return rb.prepare_tracking("h", ssh_key_path="/k"), calls, said


def test_the_prepare_script_fetches_then_self_tests():
    script = rb.tracking_prepare_script()
    assert script.startswith("set -euo pipefail\n" + rb._LOCATE_CONDA_SH)
    lines = script.splitlines()
    activate = lines.index("conda activate allwell-cellpose")
    enter = lines.index('cd "$HOME/allwell"')
    fetch = lines.index("python -m pipeline.tracking --fetch_weights")
    selftest = lines.index("python -m pipeline.tracking --self_test")
    assert activate < enter < fetch < selftest
    assert lines[-1] == "python -m pipeline.tracking --self_test"


def _bash_host(tmp_path, *, fail: dict[str, int] | None = None):
    """A temp HOME with a stub ``conda.sh`` (``conda activate X`` sets ``CONDA_DEFAULT_ENV``) and a stub ``python``
    that appends ``<cwd> <env> <args>`` to ``ran.txt`` and exits with the status *fail* gives its first flag. Returns
    ``(env, ran_path, home)``."""
    import shutil

    if shutil.which("bash") is None:
        pytest.skip("needs bash")
    home = tmp_path / "home"
    (home / "miniforge3" / "etc" / "profile.d").mkdir(parents=True)
    (home / "allwell").mkdir()
    (home / "miniforge3" / "etc" / "profile.d" / "conda.sh").write_text(
        'conda() { if [ "$1" = activate ]; then export CONDA_DEFAULT_ENV="$2"; fi; }\n')
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    ran = tmp_path / "ran.txt"
    codes = " ".join(f'[ "$3" = {flag} ] && exit {code};' for flag, code in (fail or {}).items())
    py = bin_dir / "python"
    py.write_text(f'#!/bin/sh\necho "$PWD $CONDA_DEFAULT_ENV $*" >> "{ran}"\n{codes}\nexit 0\n')
    py.chmod(0o755)
    return {"HOME": str(home), "PATH": f"{bin_dir}:/usr/bin:/bin"}, ran, home


def _run_script(env):
    import subprocess

    return subprocess.run(["bash", "-s"], input=_rb_script(), text=True, env=env, capture_output=True, timeout=60)


def _rb_script():
    return rb.tracking_prepare_script()


def test_the_prepare_script_stops_at_the_first_failing_line_and_runs_in_the_cellpose_env(tmp_path):
    env, ran, home = _bash_host(tmp_path, fail={"--fetch_weights": 7})
    done = _run_script(env)
    assert done.returncode == 7
    assert ran.read_text() == f"{home}/allwell allwell-cellpose -m pipeline.tracking --fetch_weights\n"
    # With the fetch succeeding, both lines run, in order, from ~/allwell, both in the Cellpose env (an extra
    # ``conda activate allwell`` after the right one would put the second line in the wrong env).
    ran.unlink()
    env, ran, home = _bash_host(tmp_path / "ok")
    done = _run_script(env)
    assert done.returncode == 0
    assert ran.read_text() == (
        f"{home}/allwell allwell-cellpose -m pipeline.tracking --fetch_weights\n"
        f"{home}/allwell allwell-cellpose -m pipeline.tracking --self_test\n")


@pytest.mark.parametrize("flag", ["--fetch_weights", "--self_test"])
@pytest.mark.parametrize("code", [1, 2, 3])
def test_prepare_reports_any_nonzero_exit_of_either_line(monkeypatch, tmp_path, flag, code):
    """``prepare_tracking`` is run against the real script under bash: exit 1 and 2 (the commands' own failure and
    argparse's) are as much a failure as any other status, and the self-test line is never reached after a failed
    fetch."""
    import subprocess

    env, ran, _home = _bash_host(tmp_path, fail={flag: code})
    said = []
    monkeypatch.setattr(rb, "say", said.append)
    monkeypatch.setattr(rb, "_ssh_run", lambda alias, argv, *, input, check, capture, ssh_key_path:
                        subprocess.run(argv, input=input, text=True, env=env, capture_output=True, timeout=60))
    assert rb.prepare_tracking("h") is False
    assert said == [f"WARNING: cell tracking is not ready on this host (exit {code}): the weights could not be "
                    "fetched or the self-test failed; see the lines above. Cellpose runs are unaffected."]
    lines = ran.read_text().splitlines()
    assert len(lines) == (1 if flag == "--fetch_weights" else 2)


def test_prepare_succeeds_when_both_lines_do(monkeypatch, tmp_path):
    import subprocess

    env, _ran, _home = _bash_host(tmp_path)
    said = []
    monkeypatch.setattr(rb, "say", said.append)
    monkeypatch.setattr(rb, "_ssh_run", lambda alias, argv, *, input, check, capture, ssh_key_path:
                        subprocess.run(argv, input=input, text=True, env=env, capture_output=True, timeout=60))
    assert rb.prepare_tracking("h") is True and said == []


def test_the_prepare_step_sends_its_script_to_bash_logged_not_captured(monkeypatch):
    result, calls, said = _prepare(monkeypatch)
    assert result is True and said == []
    (args, kwargs), = calls
    assert args == ("h", ["bash", "-s"])
    assert kwargs["input"] == rb.tracking_prepare_script()
    assert kwargs["check"] is False and kwargs["capture"] is False and kwargs["ssh_key_path"] == "/k"


def test_a_failed_prepare_is_said_and_does_not_stop_the_bootstrap(monkeypatch):
    result, _calls, said = _prepare(monkeypatch, returncode=3)
    assert result is False
    assert said == ["WARNING: cell tracking is not ready on this host (exit 3): the weights could not be fetched or "
                    "the self-test failed; see the lines above. Cellpose runs are unaffected."]
    # Through main: the step answering False leaves the rest of the bootstrap running.
    monkeypatch.undo()
    steps, _given = _run_main(monkeypatch, [_probe(), _probe()], prepared=False)
    assert steps[-3:] == ["prepare_tracking", "measure_bandwidth", "write"]


def test_the_prepare_script_touches_no_cellpose_marker_and_is_not_in_the_every_run_helpers():
    from services.remote_conda import CONDA_ENV_SHELL_HELPERS, _conda_env_guard

    script = rb.tracking_prepare_script()
    assert "pip_cellpose" not in script and ".pip_" not in script
    assert "pipeline.tracking" not in CONDA_ENV_SHELL_HELPERS
    assert "pipeline.tracking" not in _conda_env_guard(("name", "allwell"))
