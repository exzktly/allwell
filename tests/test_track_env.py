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
    assert said == ["The Cellpose environment is not complete, so cell tracking was not installed."]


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
