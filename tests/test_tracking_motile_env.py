"""Row L5, the pure half: checking Motile Tracker's Python, and the environment a foreign Python is started with.

No test starts an interpreter other than a stub script made executable in a scratch folder, which answers as the
interpreter would and ignores its arguments.
"""

from __future__ import annotations

import json
import os
import stat
import sys

import pytest

from review.features.tracking._motile_env import (
    CHECK_SNIPPET, VERIFIED_MOTILE_TRACKER, MotileCheck, check_motile_python, child_environment,
)

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the stubs are shell scripts")

ALL_FOUND = {"motile_tracker": True, "funtracks": True, "geff": True, "napari": True}


def _stub(tmp_path, body: str, name: str = "python"):
    path = tmp_path / name
    path.write_text("#!/bin/sh\n" + body + "\n")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return str(path)


def _printing(tmp_path, payload) -> str:
    text = payload if isinstance(payload, str) else json.dumps(payload)
    (tmp_path / "out.json").write_text(text)
    return _stub(tmp_path, f"cat '{tmp_path / 'out.json'}'")


def _versions(motile: str) -> dict:
    return {"versions": {"motile-tracker": motile, "funtracks": "2.2.1", "geff": "1.0", "napari": "0.6"},
            "found": ALL_FOUND}


def test_the_verified_version_is_ok_with_its_exact_message(tmp_path):
    got = check_motile_python(_printing(tmp_path, _versions(VERIFIED_MOTILE_TRACKER)))
    assert got == MotileCheck(True, f"Motile Tracker {VERIFIED_MOTILE_TRACKER} found.",
                              _versions(VERIFIED_MOTILE_TRACKER)["versions"])


def test_another_version_is_ok_and_names_the_verified_one(tmp_path):
    got = check_motile_python(_printing(tmp_path, _versions("6.1.0")))
    assert got.ok is True
    assert got.message == (f"Motile Tracker 6.1.0 found. The round trip was checked with "
                           f"{VERIFIED_MOTILE_TRACKER}; if a session fails, install that version.")


def test_an_empty_path_and_a_missing_file(tmp_path):
    assert check_motile_python("") == MotileCheck(
        False, "Motile Tracker is not set up. Choose its Python with Set Motile Tracker location…")
    gone = str(tmp_path / "nowhere")
    assert check_motile_python(gone) == MotileCheck(False, f"There is no file at {gone}.")


@pytest.mark.parametrize("how", ["exit", "nothing", "not json", "package missing", "no motile version"])
def test_every_way_of_not_being_installed_has_the_install_message(tmp_path, how):
    if how == "exit":
        path = _stub(tmp_path, "echo '" + json.dumps(_versions("5.0.1")) + "'; exit 1")
    elif how == "nothing":
        path = _stub(tmp_path, "exit 0")
    elif how == "not json":
        path = _printing(tmp_path, "Traceback (most recent call last)")
    elif how == "package missing":
        path = _printing(tmp_path, {**_versions("5.0.1"), "found": {**ALL_FOUND, "napari": False}})
    else:
        payload = _versions("5.0.1")
        del payload["versions"]["motile-tracker"]
        path = _printing(tmp_path, payload)
    got = check_motile_python(path)
    assert got == MotileCheck(False, f"Motile Tracker is not installed in {path}. "
                                     f"Install it there with: {path} -m pip install motile-tracker")


def test_a_timeout_is_not_ok(tmp_path):
    path = _stub(tmp_path, "exec sleep 20")
    got = check_motile_python(path, timeout_s=0.5)
    assert got == MotileCheck(False, f"{path} did not answer within 0.5 s.")


def test_the_default_timeout_is_sixty_seconds_in_the_message(tmp_path, monkeypatch):
    from review.features.tracking import _motile_env

    def slow(*_a, **_k):
        import subprocess

        raise subprocess.TimeoutExpired("x", 60.0)

    monkeypatch.setattr(_motile_env, "run_bounded", slow)
    path = _stub(tmp_path, "exit 0")
    assert check_motile_python(path).message == f"{path} did not answer within 60 s."


def test_the_snippet_runs_and_prints_one_json_object_naming_the_four_packages():
    """The one test that runs the snippet itself, in this test run's own interpreter (which is not Motile Tracker's:
    nothing is installed, so every package is absent and the object says so)."""
    import subprocess

    done = subprocess.run([sys.executable, "-c", CHECK_SNIPPET], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    data = json.loads(done.stdout)
    assert set(data["found"]) == {"motile_tracker", "funtracks", "geff", "napari"}
    assert set(data["versions"]) <= {"motile-tracker", "funtracks", "geff", "napari"}


# --- The child's environment ----------------------------------------------------------------------------------


def test_the_child_environment_is_exactly_the_expected_mapping():
    meipass = os.path.join(os.sep, "frozen", "bundle")
    keep = os.path.join(os.sep, "usr", "bin")
    environ = {
        "HOME": "/home/me", "LANG": "C.UTF-8",
        "PATH": os.pathsep.join([os.path.join(meipass, "lib"), keep, os.path.join(os.sep, "opt", "bin")]),
        "PYTHONHOME": "x", "PYTHONPATH": "x", "PYTHONEXECUTABLE": "x", "PYTHONNOUSERSITE": "1",
        "QT_QPA_PLATFORM": "offscreen", "QT_PLUGIN_PATH": "x", "QML2_IMPORT_PATH": "x", "PYSIDE_DESIGNER_PLUGINS": "x",
        "_PYI_APPLICATION_HOME_DIR": "x", "_MEIPASS2": "x", "ALLWELL_PROFILE": "thin", "ALLWELL_STATE_DIR": "x",
        "MPLCONFIGDIR": "x", "MPLBACKEND": "agg",
        "DYLD_LIBRARY_PATH": "x", "DYLD_FRAMEWORK_PATH": "x", "DYLD_FALLBACK_LIBRARY_PATH": "x",
        "TCL_LIBRARY": "x", "TK_LIBRARY": "x",
        "LD_LIBRARY_PATH": "/frozen/bundle/lib", "LD_LIBRARY_PATH_ORIG": "/usr/lib/real",
    }
    got = child_environment(environ, meipass)
    assert got == {
        "HOME": "/home/me", "LANG": "C.UTF-8",
        "PATH": os.pathsep.join([keep, os.path.join(os.sep, "opt", "bin")]),
        "LD_LIBRARY_PATH": "/usr/lib/real", "LD_LIBRARY_PATH_ORIG": "/usr/lib/real",
        "PYTHONUNBUFFERED": "1",
    }


def test_without_a_bundle_the_path_and_library_path_are_left_alone():
    environ = {"PATH": "/a:/b", "LD_LIBRARY_PATH": "/mine", "QT_QPA_PLATFORM": "offscreen"}
    assert child_environment(environ, None) == {"PATH": "/a:/b", "LD_LIBRARY_PATH": "/mine",
                                                "PYTHONUNBUFFERED": "1"}


def test_with_a_bundle_and_no_saved_library_path_it_is_removed():
    assert child_environment({"LD_LIBRARY_PATH": "/frozen/lib", "PATH": "/a"}, "/frozen") == {
        "PATH": "/a", "PYTHONUNBUFFERED": "1"}


def test_a_path_entry_that_only_starts_like_the_bundle_is_kept():
    """``/frozen2`` is not under ``/frozen``."""
    got = child_environment({"PATH": "/frozen2/bin:/frozen/bin:/frozen"}, "/frozen")
    assert got["PATH"] == "/frozen2/bin"


def test_the_given_mapping_is_not_changed():
    environ = {"PYTHONHOME": "x", "HOME": "h"}
    child_environment(environ, None)
    assert environ == {"PYTHONHOME": "x", "HOME": "h"}


def test_the_running_process_s_own_offscreen_platform_never_reaches_the_child(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    assert "QT_QPA_PLATFORM" not in child_environment()
