"""``util.foreign_python``: the one clean environment another Python is started with, and its window flags."""

from __future__ import annotations

import subprocess

import util.foreign_python as fp

_FROM = {"ALLWELL_TRACK_WEIGHTS": "/w", "QT_X": "1", "PYTHONHOME": "/p", "OMP_NUM_THREADS": "3"}


def test_allwell_names_are_kept_only_when_asked():
    kept = fp.child_environment(dict(_FROM), None, keep_allwell=True)
    assert kept == {"ALLWELL_TRACK_WEIGHTS": "/w", "OMP_NUM_THREADS": "3", "PYTHONUNBUFFERED": "1"}
    assert fp.child_environment(dict(_FROM), None) == {"OMP_NUM_THREADS": "3", "PYTHONUNBUFFERED": "1"}


def test_the_venv_launcher_name_is_dropped():
    for keep in (False, True):
        got = fp.child_environment({"__PYVENV_LAUNCHER__": "/venv/bin/python", "HOME": "/h"}, None, keep_allwell=keep)
        assert got == {"HOME": "/h", "PYTHONUNBUFFERED": "1"}


def test_only_windows_asks_for_no_window(monkeypatch):
    monkeypatch.setattr(subprocess, "CREATE_NO_WINDOW", 0x08000000, raising=False)
    monkeypatch.setattr(fp, "_IS_WINDOWS", True)
    assert fp.no_window_kwargs() == {"creationflags": 0x08000000}
    monkeypatch.setattr(fp, "_IS_WINDOWS", False)
    assert fp.no_window_kwargs() == {}
