"""A host is ready for cell tracking only when the Cellpose env is ready, the tracking install did not fail, its imports
work, and the self-test passed on the versions installed now.

Each test runs the real ``aw_track_env_ready`` helper under bash, against an env whose ``python`` is the real
interpreter with a folder of stand-in modules and ``*.dist-info`` metadata first on its path, so ``importlib.metadata``
answers with the versions the test chose and no real package is needed. The last test is decision 13 measured: the
tracking install failing leaves ``aw_cellpose_env_ready`` true, which is what keeps Cellpose runs working.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import types
from pathlib import Path

import pytest

from services.remote_conda import (
    CELLPOSE_IMPORTS,
    CONDA_ENV_SHELL_HELPERS,
    PIPELINE_IMPORTS,
    TRACK_ENV_SHELL_HELPERS,
    TRACK_SELFTEST_MARKER,
    TRACKING_IMPORTS,
)

pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="needs a POSIX shell to run the helper")

_BROKEN = 'raise ImportError("trackastra failed to import")\n'
_DISTS = {"trackastra": "0.5.3", "motile": "0.4.0", "torch": "2.4.1"}


@pytest.fixture
def remote(tmp_path, monkeypatch):
    """A scratch HOME and a factory for envs whose python sees stand-in modules and package metadata."""
    home = tmp_path / "home"
    (home / ".allwell-staging").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("PATH", "/usr/bin:/bin")

    def make_env(*, broken: tuple[str, ...] = (), dists: dict[str, str] | None = None,
                 modules: tuple[str, ...] = PIPELINE_IMPORTS + CELLPOSE_IMPORTS + TRACKING_IMPORTS) -> Path:
        prefix = tmp_path / "envs" / "allwell-cellpose"
        stubs = prefix / "stubs"
        stubs.mkdir(parents=True)
        for m in modules:
            (stubs / f"{m}.py").write_text(_BROKEN if m in broken else "")
        for name, version in (_DISTS if dists is None else dists).items():
            info = stubs / f"{name}-{version}.dist-info"
            info.mkdir()
            (info / "METADATA").write_text(f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n")
        (prefix / "conda-meta").mkdir()
        (prefix / "conda-meta" / "history").touch()
        (prefix / "bin").mkdir()
        py = prefix / "bin" / "python"
        py.write_text(f'#!/bin/sh\nPYTHONPATH="{stubs}" exec "{sys.executable}" "$@"\n')
        py.chmod(0o755)
        return prefix

    def marker(prefix: Path, versions: dict[str, str], modes: dict[str, str] | None = None) -> None:
        (prefix / TRACK_SELFTEST_MARKER).write_text(json.dumps({"format_version": 1, "result": "ok", "modes": modes or {},
                                                               "versions": versions}))

    return types.SimpleNamespace(home=home, staging=home / ".allwell-staging", make_env=make_env, marker=marker)


def _run(helper: str, prefix: Path, *extra: str) -> tuple[str, str]:
    """``(rc, why)`` of ``<helper> <prefix> [extra...]`` run under bash with the shared shell helpers."""
    words = " ".join(f'"{w}"' for w in (str(prefix), *extra))
    r = subprocess.run(
        ["bash", "-c", CONDA_ENV_SHELL_HELPERS + TRACK_ENV_SHELL_HELPERS + f'{helper} {words}; echo "rc=$? why=$AW_NOT_READY"'],
        capture_output=True, text=True, timeout=120)
    line = r.stdout.strip().splitlines()[-1]
    rc, why = line.split(" why=", 1)
    return rc, why


def test_an_env_with_a_passing_self_test_for_what_is_installed_is_ready(remote):
    env = remote.make_env()
    remote.marker(env, _DISTS)
    assert _run("aw_track_env_ready", env) == ("rc=0", "")


def test_a_whole_volume_run_needs_the_self_test_s_3d_case(remote):
    env = remote.make_env()
    remote.marker(env, _DISTS, {"greedy": "ok", "ilp": "ok"})                 # a host whose self-test predates the 3-D case
    assert _run("aw_track_env_ready", env) == ("rc=0", "")                    # a 2-D tracked run is ready
    assert _run("aw_track_env_ready", env, "volume") == ("rc=1", "the tracking self-test has no 3-D case; run Bootstrap")
    remote.marker(env, _DISTS, {"greedy": "ok", "ilp": "ok", "volume": "ok"})
    assert _run("aw_track_env_ready", env, "volume") == ("rc=0", "")


def test_a_volume_run_on_an_env_that_is_not_ready_says_why_it_is_not_ready(remote):
    env = remote.make_env()
    remote.marker(env, {**_DISTS, "trackastra": "0.5.2"}, {"volume": "ok"})
    rc, why = _run("aw_track_env_ready", env, "volume")
    assert rc == "rc=1" and why.startswith("the tracking self-test has not passed for what is installed (trackastra is 0.5.3")


def test_an_env_without_a_self_test_marker_is_not_ready(remote):
    env = remote.make_env()
    rc, why = _run("aw_track_env_ready", env)
    assert rc == "rc=1"
    assert why == "the tracking self-test has not passed for what is installed (no self-test marker)"


def test_a_marker_for_another_trackastra_is_not_ready(remote):
    env = remote.make_env()
    remote.marker(env, {**_DISTS, "trackastra": "0.5.2"})
    rc, why = _run("aw_track_env_ready", env)
    assert rc == "rc=1"
    assert why == ("the tracking self-test has not passed for what is installed "
                   "(trackastra is 0.5.3, the self-test passed on 0.5.2)")


def test_a_failed_tracking_install_is_not_ready_and_names_its_log(remote):
    env = remote.make_env()
    remote.marker(env, _DISTS)
    (remote.staging / ".pip_tracking_failed").touch()
    rc, why = _run("aw_track_env_ready", env)
    assert rc == "rc=1"
    assert why == "the last pip install into it failed (its log is ~/.allwell-staging/.pip_tracking_install.log)"


def test_a_failed_cellpose_install_is_not_ready_for_tracking(remote):
    env = remote.make_env()
    remote.marker(env, _DISTS)
    (remote.staging / ".pip_cellpose_failed").touch()
    rc, why = _run("aw_track_env_ready", env)
    assert rc == "rc=1"
    assert why == "the last pip install into it failed (its log is ~/.allwell-staging/.pip_cellpose_install.log)"


def test_a_trackastra_that_will_not_import_is_not_ready(remote):
    env = remote.make_env(broken=("trackastra",))
    remote.marker(env, _DISTS)
    rc, why = _run("aw_track_env_ready", env)
    assert rc == "rc=1"
    assert why == ("its python cannot import what the pipeline needs "
                   "(trackastra: ImportError: trackastra failed to import)")


def test_a_failed_tracking_install_leaves_the_cellpose_env_ready(remote):
    """Decision 13, measured: the state of the ``.pip_tracking_failed`` case above, asked of the Cellpose helper."""
    env = remote.make_env()
    remote.marker(env, _DISTS)
    (remote.staging / ".pip_tracking_failed").touch()
    assert _run("aw_track_env_ready", env)[0] == "rc=1"
    assert _run("aw_cellpose_env_ready", env) == ("rc=0", "")


def test_the_self_test_must_have_passed_on_the_torch_that_is_installed(remote):
    env = remote.make_env()
    remote.marker(env, {**_DISTS, "torch": "2.4.0"})
    rc, why = _run("aw_track_env_ready", env)
    assert rc == "rc=1"
    assert why == ("the tracking self-test has not passed for what is installed "
                   "(torch is 2.4.1, the self-test passed on 2.4.0)")


def test_a_geff_that_will_not_import_is_not_ready(remote):
    """``geff`` is in no requirements file, so only readiness names it; the roster is written out here."""
    env = remote.make_env(modules=PIPELINE_IMPORTS + CELLPOSE_IMPORTS + ("trackastra", "motile", "geff"),
                          broken=("geff",))
    remote.marker(env, _DISTS)
    rc, why = _run("aw_track_env_ready", env)
    assert rc == "rc=1"
    assert why == "its python cannot import what the pipeline needs (geff: ImportError: trackastra failed to import)"


def _probe_run(tmp_path, monkeypatch, *, with_cellpose_env: bool) -> dict[str, str]:
    """Run the real bootstrap probe under bash against a conda whose ``activate`` puts an env's python first."""
    from services import remote_bootstrap as rb

    home = tmp_path / "phome"
    (home / ".allwell-staging").mkdir(parents=True)
    mini = home / "miniforge3"
    (mini / "bin").mkdir(parents=True)
    (mini / "bin" / "conda").write_text("#!/bin/sh\n")
    (mini / "bin" / "conda").chmod(0o755)
    (mini / "etc" / "profile.d").mkdir(parents=True)
    envs = {"allwell": [], "allwell-cellpose": ["trackastra"]} if with_cellpose_env else {"allwell": []}
    for name, mods in envs.items():
        stubs = tmp_path / "penvs" / name / "stubs"
        stubs.mkdir(parents=True)
        for m in mods:
            (stubs / f"{m}.py").write_text("")
        if mods:
            info = stubs / "trackastra-0.5.3.dist-info"
            info.mkdir()
            (info / "METADATA").write_text("Metadata-Version: 2.1\nName: trackastra\nVersion: 0.5.3\n")
        b = tmp_path / "penvs" / name / "bin"
        b.mkdir()
        (b / "python").write_text(f'#!/bin/sh\nPYTHONPATH="{stubs}" exec "{sys.executable}" "$@"\n')
        (b / "python").chmod(0o755)
    rows = "; ".join(f"echo {n}" for n in envs)
    (mini / "etc" / "profile.d" / "conda.sh").write_text(
        'conda() {\n  case "$1 $2" in\n'
        f'    "env list") {rows} ;;\n'
        f'    "activate "*) PATH="{tmp_path}/penvs/$2/bin:$PATH" ;;\n'
        '  esac\n}\n')
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    r = subprocess.run(["bash", "-c", rb._PROBE_SCRIPT], capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr
    return dict(line.split("=", 1) for line in r.stdout.splitlines() if "=" in line)


def test_the_probe_reads_the_tracking_modules_in_the_cellpose_env_and_nowhere_else(tmp_path, monkeypatch):
    """Executed, not read: the answer is the Cellpose env's when it exists, and ``?`` when it does not — the
    ``allwell`` env, activated before it, has none of these modules and would answer ``trackastra,motile``."""
    fields = _probe_run(tmp_path / "a", monkeypatch, with_cellpose_env=True)
    assert fields["tracking_missing_modules"] == "motile"
    assert fields["tracking_off_pin"] == "motile==0.4.0"
    fields = _probe_run(tmp_path / "b", monkeypatch, with_cellpose_env=False)
    assert fields["cellpose_env"] == "false"
    assert fields["tracking_missing_modules"] == "?" and fields["tracking_off_pin"] == "?"


def test_the_pipeline_and_the_readiness_helper_agree_on_the_marker(remote):
    from pipeline import tracking as trk
    from services.remote_conda import TRACK_MARKER_DISTS

    assert TRACK_SELFTEST_MARKER == trk.SELFTEST_MARKER_NAME
    assert TRACK_MARKER_DISTS == trk.SELFTEST_DISTS
    env = remote.make_env()
    assert trk.write_selftest_marker(env / TRACK_SELFTEST_MARKER, {"greedy": "ok", "ilp": "ok"}, _DISTS) is True
    assert _run("aw_track_env_ready", env) == ("rc=0", "")
