"""``python -m pipeline.tracking_check``: what a Python chosen for tracking holds.

The lane has no Torch and no Trackastra, so the runs in a child Python stand in for them: a ``sitecustomize`` makes
named packages absent, and a stub package on the path makes one broken.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from pipeline import tracking as trk
from pipeline import tracking_check as check

REPO = Path(__file__).resolve().parents[1]

_BLOCK = """
import sys

_GONE = set(%r)


class _Block:
    def find_spec(self, name, path=None, target=None):
        if name.split(".")[0] in _GONE:
            raise ModuleNotFoundError("No module named %%r" %% name, name=name)
        return None


sys.meta_path.insert(0, _Block())
"""


def run_check(folder: Path, *, gone: tuple[str, ...], stubs: dict[str, str] | None = None) -> tuple[dict, str]:
    """The command in a child Python with *gone* absent and each of *stubs* (name to source) on its path."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "sitecustomize.py").write_text(_BLOCK % (list(gone),), encoding="utf-8")
    for name, source in (stubs or {}).items():
        target = folder.joinpath(*name.split("."))
        target.mkdir(parents=True, exist_ok=True)
        (target / "__init__.py").write_text(source, encoding="utf-8")
    env = dict(os.environ, PYTHONPATH=os.pathsep.join([str(folder), str(REPO)]),
               ALLWELL_TRACK_WEIGHTS=str(folder / "weights"))
    done = subprocess.run([sys.executable, "-m", "pipeline.tracking_check"], cwd=folder, env=env,
                          capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout.splitlines()[-1]), done.stdout


def test_a_python_without_numpy_still_answers(tmp_path):
    found, _out = run_check(tmp_path / "a folder", gone=("numpy", "pandas", "tifffile", "torch", "trackastra", "motile"))
    assert found["format"] == 1
    assert found["python"] == "%d.%d.%d" % sys.version_info[:3]
    assert found["missing"] == ["numpy", "pandas", "tifffile", "torch", "trackastra", "motile"]
    assert found["broken"] == {} and found["weights"] == {} and found["self_test"] == "missing"
    assert list(found["versions"]) == ["numpy", "pandas", "tifffile", "torch", "trackastra", "motile"]


def test_a_broken_package_is_not_called_missing(tmp_path):
    """A DLL that will not load raises ``OSError``; a package whose own dependency is gone is there and broken. What
    a package prints as it loads does not get onto the last line."""
    found, out = run_check(tmp_path, gone=("motile",), stubs={
        "torch": "print('torch says hello', end='')\nraise OSError('cannot load\\n  c10.dll')\n",
        "trackastra": "",
        "trackastra.model": "import a_dependency_that_is_not_there\n",
        "tifffile": "print('noise')\n",
    })
    assert found["broken"] == {
        "torch": "OSError: cannot load c10.dll",
        "trackastra": "ModuleNotFoundError: No module named 'a_dependency_that_is_not_there'",
    }
    assert found["missing"] == ["motile"]
    assert "hello" not in out and "noise" not in out


def test_installed_versions_are_read(monkeypatch):
    import importlib.metadata

    def version(name):
        if name == "torch":
            raise importlib.metadata.PackageNotFoundError(name)
        return f"{name}-1.0"

    monkeypatch.setattr(importlib.metadata, "version", version)
    monkeypatch.setattr(check, "_import_all", lambda: ([], {}))
    assert check.check()["versions"] == {
        "numpy": "numpy-1.0", "pandas": "pandas-1.0", "tifffile": "tifffile-1.0", "torch": "",
        "trackastra": "trackastra-1.0", "motile": "motile-1.0"}


@pytest.fixture
def here(tmp_path, monkeypatch):
    """The check in this process, with its weights root and its environment's prefix under *tmp_path*."""
    monkeypatch.setenv(trk.WEIGHTS_ENV, str(tmp_path / "weights"))
    monkeypatch.setattr(sys, "prefix", str(tmp_path))
    monkeypatch.setattr(check, "_import_all", lambda: ([], {}))
    return tmp_path


def test_weights_are_reported_per_model(here):
    assert check.check()["weights"] == {"general_2d": False, "ctc": False}
    folder = here / "weights" / "ctc"
    folder.mkdir(parents=True)
    for name in trk.REQUIRED_WEIGHT_FILES:
        (folder / name).write_bytes(b"w")
    assert check.check()["weights"] == {"general_2d": False, "ctc": True}
    assert not (here / "weights" / "general_2d").exists()  # looking makes nothing


VERSIONS = {"trackastra": "0.5.3", "motile": "0.4.0", "torch": "2.4.1"}


def marked(here, monkeypatch, *, recorded: dict, installed: dict = VERSIONS) -> str:
    assert trk.write_selftest_marker(here / trk.SELFTEST_MARKER_NAME, {"greedy": "ok"}, recorded)
    monkeypatch.setattr(trk, "linker_versions", lambda: dict(installed))
    return check.check()["self_test"]


def test_a_marker_for_these_versions_has_passed(here, monkeypatch):
    assert marked(here, monkeypatch, recorded=VERSIONS) == "passed"


def test_a_marker_for_other_versions_is_outdated(here, monkeypatch):
    assert marked(here, monkeypatch, recorded={**VERSIONS, "torch": "2.3.0"}) == "outdated"


@pytest.mark.parametrize("text", [None, "not json", "[]", '{"result": "failed", "versions": {}}', '{"result": "ok"}'])
def test_no_marker_or_an_unreadable_one_is_missing(here, monkeypatch, text):
    if text is not None:
        (here / trk.SELFTEST_MARKER_NAME).write_text(text, encoding="utf-8")
    monkeypatch.setattr(trk, "linker_versions", lambda: {})
    assert check.check()["self_test"] == "missing"
