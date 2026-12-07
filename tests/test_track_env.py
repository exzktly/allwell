"""Cell tracking's environment on a remote host: its requirements file, its roster and its own install step.

Everything Trackastra needs is kept apart from what Cellpose needs, so a host where tracking fails to install still runs
Cellpose in ``allwell-cellpose`` exactly as before. Held here: the file against the roster, the constraint that keeps
the Cellpose pins in force, that neither Cellpose roster names tracking, and that the file is sent to the host.
"""

from __future__ import annotations

import re
import types
from pathlib import Path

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


def _run_main(monkeypatch, probes):
    """``rb.main(["h"])`` with every remote step stubbed; returns ``(steps, tracking_probe_args)``."""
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
                        lambda alias, p, **k: steps.append("install_tracking_deps") or given.append(p) or True)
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
    assert steps[-4:] == ["probe", "install_tracking_deps", "measure_bandwidth", "write"]


def test_a_host_that_cannot_be_probed_after_the_install_is_said_and_the_bootstrap_goes_on(monkeypatch, capsys):
    import subprocess

    steps, given = _run_main(monkeypatch, [_probe(), subprocess.CalledProcessError(255, "ssh")])
    assert given == [] and "install_tracking_deps" not in steps and steps[-2:] == ["measure_bandwidth", "write"]
    assert ("cell tracking was not installed: the host could not be probed after the Cellpose install"
            in capsys.readouterr().out)
