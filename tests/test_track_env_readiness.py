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

    def marker(prefix: Path, versions: dict[str, str]) -> None:
        (prefix / TRACK_SELFTEST_MARKER).write_text(json.dumps({"format_version": 1, "result": "ok",
                                                               "versions": versions}))

    return types.SimpleNamespace(home=home, staging=home / ".allwell-staging", make_env=make_env, marker=marker)


def _run(helper: str, prefix: Path) -> tuple[str, str]:
    """``(rc, why)`` of ``<helper> <prefix>`` run under bash with the shared shell helpers."""
    r = subprocess.run(
        ["bash", "-c", CONDA_ENV_SHELL_HELPERS + f'{helper} "{prefix}"; echo "rc=$? why=$AW_NOT_READY"'],
        capture_output=True, text=True, timeout=120)
    line = r.stdout.strip().splitlines()[-1]
    rc, why = line.split(" why=", 1)
    return rc, why


def test_an_env_with_a_passing_self_test_for_what_is_installed_is_ready(remote):
    env = remote.make_env()
    remote.marker(env, _DISTS)
    assert _run("aw_track_env_ready", env) == ("rc=0", "")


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
