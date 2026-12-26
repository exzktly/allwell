"""``services.tracking_env``: whether the chosen Python can track on this computer, and what is said when it cannot.

The interpreters here are the stand-ins of ``tests/_track_env_stub.py``; nothing of Torch or Trackastra is run.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import threading
from pathlib import Path

import pytest

import pipeline.tracking_launch as tl
import services.tracking_env as te
from services.tracking_env import LocalTracking, Problem
from tests._repo_scan import REPO_ROOT
from tests._track_env_stub import CHECK, WHO, answer, calls, checked, end_all, make_python

pytestmark = pytest.mark.skipif(os.name == "nt", reason="the stand-in interpreter is a shell script")


@pytest.fixture(autouse=True)
def _leaves_nothing_running(tmp_path):
    yield
    end_all(tmp_path)
    assert [t for t in threading.enumerate() if t.name == "tracking-env-output"] == []


@pytest.fixture(autouse=True)
def _not_a_mac_unless_a_test_says_so(monkeypatch):
    monkeypatch.setattr(te, "_IS_MACOS", False)
    monkeypatch.setattr(te, "_arm64", None)


def _mac(monkeypatch, *, stdout="1\n", returncode=0, error=None) -> list:
    asked: list = []

    def _run(cmd, **kw):
        asked.append(cmd)
        if error is not None:
            raise error
        return subprocess.CompletedProcess(cmd, returncode, stdout, "")

    monkeypatch.setattr(te, "_IS_MACOS", True)
    monkeypatch.setattr(te, "run_bounded", _run)
    return asked


# ── The sentences ────────────────────────────────────────────────────────────

_SENTENCES = [
    (Problem("unsupported"), "Tracking cannot run on an Intel Mac."),
    (Problem("unset"), "Local tracking has not been set up on this computer."),
    (Problem("missing_file", {"path": "/a b/py"}), "There is no file at /a b/py."),
    (Problem("no_python_in_folder", {"path": "/env"}), "There is no Python in the folder /env."),
    (Problem("could_not_start", {"path": "/p", "reason": "Permission denied"}),
     "/p could not be started: Permission denied."),
    (Problem("timeout", {"path": "/p", "seconds": "120"}), "/p did not answer within 120 seconds."),
    (Problem("not_python", {"path": "/p"}), "/p is not a Python program."),
    (Problem("wrong_arch"), "This Python was built for Intel Macs, so tracking cannot run in it."),
    (Problem("wrong_version", {"found": "3.9.1"}),
     "This is Python 3.9.1, and the tracking software needs Python 3.10 or later."),
    (Problem("check_failed", {"path": "/p", "reason": "boom"}), "/p stopped before it answered: boom."),
    (Problem("package_missing", {"package": "torch"}),
     "torch is not installed in the Python chosen for local tracking."),
    (Problem("import_failed", {"package": "torch", "reason": "OSError: no dll"}),
     "torch is installed but could not be loaded: OSError: no dll."),
    (Problem("package_version", {"package": "torch", "found": "2.5.0", "wanted": "2.4.1"}),
     "torch 2.5.0 is installed, and tracking was tested with 2.4.1."),
    (Problem("weights_missing"), "The linking models have not been downloaded."),
    (Problem("ilp_missing"), "Optimised (ILP) linking is not installed in the Python chosen for local tracking."),
    (Problem("ilp_failed", {"reason": "no scip"}),
     "Optimised (ILP) linking is installed but could not be loaded: no scip."),
    (Problem("ilp_version", {"found": "0.3.0", "wanted": "0.4.0"}),
     "Optimised (ILP) linking uses motile 0.3.0, and tracking was tested with 0.4.0."),
    (Problem("volume_model_missing"),
     "A whole volume is linked with the Cell Tracking Challenge model, which has not been downloaded."),
    (Problem("model_missing", {"model": "General 2-D"}), "The General 2-D model has not been downloaded."),
    (Problem("download_failed", {"reason": "no network"}), "The models could not be downloaded: no network."),
    (Problem("selftest_failed", {"mode": "Greedy", "reason": "wrong pairing"}),
     "The test did not pass (Greedy: wrong pairing)."),
    (Problem("selftest_unsaved", {"reason": "/opt/env cannot be written (Permission denied)"}),
     "The test's result could not be saved: /opt/env cannot be written (Permission denied)."),
    (Problem("test_timeout", {"minutes": "10"}), "The test did not finish within 10 minutes."),
    (Problem("cancelled"), "Cancelled."),
]


def test_every_code_has_its_exact_fact():
    for problem, sentence in _SENTENCES:
        assert te.fact(problem) == sentence
    assert sorted(te._FACTS) == sorted(p.code for p, _ in _SENTENCES)


def test_a_value_is_one_line_of_200_characters_with_no_full_stop_of_its_own():
    assert te.fact(Problem("download_failed", {"reason": "first\nsecond.\n"})) == \
        "The models could not be downloaded: first second."
    assert te.fact(Problem("download_failed", {"reason": "x" * 300})) == \
        "The models could not be downloaded: " + "x" * 200 + "."
    assert te.fact(Problem("download_failed", {"reason": "y" * 199 + ".zzz"})) == \
        "The models could not be downloaded: " + "y" * 199 + "."
    assert te.fact(Problem("missing_file", {"path": "/two  spaces"})) == "There is no file at /two  spaces."


def test_the_refusal_leads_with_the_fact():
    assert te.refusal(Problem("unset")) == (
        "Cell tracking cannot start: Local tracking has not been set up on this computer. Open Track cells on the "
        "Analyze form to fix it, choose a remote host, or untick Track cells.")
    assert te.refusal(Problem("unsupported")) == (
        "Cell tracking cannot start: Tracking cannot run on an Intel Mac. Choose a remote host, or untick Track cells.")


# ── Choice problems ──────────────────────────────────────────────────────────

def _ready(**changes) -> LocalTracking:
    return LocalTracking(**{"path": "/p", "python": "3.10.14", "versions": dict(CHECK["versions"]),
                            "weights": {"general_2d": True, "ctc": True}, **changes})


def test_ilp_alone_needs_motile():
    absent = _ready(missing=("motile",))
    assert absent.ok
    assert absent.problem_for("greedy", "general_2d") is None
    assert absent.problem_for("greedy_nodiv", "general_2d") is None
    assert absent.problem_for("ilp", "general_2d") == Problem("ilp_missing")
    assert _ready(broken={"motile": "OSError: scip"}).problem_for("ilp", "ctc") == \
        Problem("ilp_failed", {"reason": "OSError: scip"})
    old = {**CHECK["versions"], "motile": "0.3.0"}
    assert _ready(versions=old).problem_for("ilp", "ctc") == \
        Problem("ilp_version", {"found": "0.3.0", "wanted": "0.4.0"})
    assert _ready(versions=old).problem_for("greedy", "ctc") is None
    assert _ready(versions=old, self_test="passed").problem_for("ilp", "ctc") is None
    assert _ready(versions={**old, "motile": ""}).problem_for("ilp", "ctc").values["found"] == "(unknown version)"


def test_the_base_problem_comes_before_the_choice():
    broken = _ready(problem=Problem("weights_missing"), missing=("motile",), weights={})
    assert not broken.ok
    assert broken.problem_for("ilp", "general_2d") == Problem("weights_missing")


def test_the_chosen_model_is_named_as_the_form_names_it():
    from util.track_models import MODEL_LABELS

    status = _ready(weights={"general_2d": False, "ctc": True})
    assert status.problem_for("greedy", "general_2d") == \
        Problem("model_missing", {"model": MODEL_LABELS["general_2d"]})
    assert status.problem_for("greedy", "ctc") is None


def test_a_volume_asks_for_the_model_that_links_it():
    only_2d = _ready(weights={"general_2d": True, "ctc": False})
    assert only_2d.problem_for("greedy", "general_2d", volume=True) == Problem("volume_model_missing")
    assert only_2d.problem_for("greedy", "general_2d") is None
    only_ctc = _ready(weights={"general_2d": False, "ctc": True})
    assert only_ctc.problem_for("greedy", "general_2d", volume=True) is None


# ── What a check finds ───────────────────────────────────────────────────────

def _found(folder: Path, **changes) -> Problem | None:
    return te.check_local_tracking(checked(folder, **changes)).problem


def test_a_healthy_python_is_ready_and_says_what_it_holds(tmp_path):
    path = checked(tmp_path / "an env", self_test="outdated")
    assert te.check_local_tracking(path) == LocalTracking(
        path=path, python="3.10.14", versions=CHECK["versions"], weights={"general_2d": True, "ctc": True},
        self_test="outdated")


def test_each_failure_gets_its_own_code(tmp_path, monkeypatch):
    assert te.check_local_tracking("  ").problem == Problem("unset")
    missing = str(tmp_path / "nowhere" / "python")
    assert te.check_local_tracking(missing).problem == Problem("missing_file", {"path": missing})
    assert te.check_local_tracking(str(tmp_path)).problem == Problem("missing_file", {"path": str(tmp_path)})

    plain = tmp_path / "notes.txt"
    plain.write_text("not a program")
    assert te.check_local_tracking(str(plain)).problem == \
        Problem("could_not_start", {"path": str(plain), "reason": "Permission denied"})

    slow = make_python(tmp_path / "slow", who={"sleep": 30})
    assert te.check_local_tracking(slow, timeout_s=1.0).problem == Problem("timeout", {"path": slow, "seconds": "1"})

    for name, plan in (("exits", {"print": [answer(WHO)], "code": 1}), ("chatty", {"print": ["hello", "[1]"]}),
                       ("odd", {"print": [answer(WHO, python="three")]})):
        path = make_python(tmp_path / name, who=plan)
        assert te.check_local_tracking(path).problem == Problem("not_python", {"path": path})

    old = make_python(tmp_path / "old", who={"print": [answer(WHO, python="3.9.18")]})
    assert te.check_local_tracking(old).problem == Problem("wrong_version", {"found": "3.9.18"})
    assert [c["step"] for c in calls(tmp_path / "old")] == ["who"]

    died = make_python(tmp_path / "died", check={"print": ["ImportError: bad", "   ^^^^"], "code": 1})
    assert te.check_local_tracking(died).problem == \
        Problem("check_failed", {"path": died, "reason": "ImportError: bad"})
    mute = make_python(tmp_path / "mute", check={})
    assert te.check_local_tracking(mute).problem == Problem("check_failed", {"path": mute, "reason": "exit code 0"})
    late = make_python(tmp_path / "late", check={"print": [answer(CHECK)], "code": 3})
    assert te.check_local_tracking(late).problem.code == "check_failed"
    hung = make_python(tmp_path / "hung", check={"sleep": 30})
    assert te.check_local_tracking(hung, timeout_s=1.5).problem == \
        Problem("timeout", {"path": hung, "seconds": "1.5"})

    assert _found(tmp_path / "m", missing=["torch"], broken={"numpy": "x"}) == \
        Problem("package_missing", {"package": "torch"})
    assert _found(tmp_path / "b", broken={"trackastra": "y", "pandas": "OSError: z"}) == \
        Problem("import_failed", {"package": "pandas", "reason": "OSError: z"})
    assert _found(tmp_path / "w", weights={"general_2d": False, "ctc": False}) == Problem("weights_missing")
    assert _found(tmp_path / "w0", weights={}) == Problem("weights_missing")
    assert _found(tmp_path / "w1", weights={"general_2d": False, "ctc": True}) is None
    assert _found(tmp_path / "mo", missing=["motile"]) is None


def test_a_wrapper_that_starts_python_as_its_child_is_named_as_such(tmp_path):
    """The check ends itself with ``launcher_watch.ORPHAN_EXIT_CODE`` when its parent is not the app, which is what a
    wrapper that starts Python as a child (rather than ``exec``-ing it) makes happen at once. The problem says so.
    Wrong implementations: "exit code 4", which tells the person nothing; or naming a wrapper for any other exit
    code, here 3 (WEEKLY_REVIEW_DEC26_TRACKER.md I5)."""
    from pipeline.launcher_watch import ORPHAN_EXIT_CODE

    wrapper = make_python(tmp_path / "wrapper", check={"code": ORPHAN_EXIT_CODE})
    assert te.check_local_tracking(wrapper).problem == \
        Problem("check_failed", {"path": wrapper, "reason": te.WRAPPER_REASON})
    assert te.fact(te.check_local_tracking(wrapper).problem).endswith("choose the Python program itself.")
    other = make_python(tmp_path / "other", check={"code": 3})
    assert te.check_local_tracking(other).problem == Problem("check_failed", {"path": other, "reason": "exit code 3"})


def test_an_interpreter_that_vanishes_between_the_two_questions_could_not_start(tmp_path, monkeypatch):
    path = make_python(tmp_path / "env")
    real = te._stream

    def _stream(argv, **kw):
        if argv[1] == "-m":
            os.remove(path)
        return real(argv, **kw)

    monkeypatch.setattr(te, "_stream", _stream)
    assert te.check_local_tracking(path).problem == \
        Problem("could_not_start", {"path": path, "reason": "No such file or directory"})


def test_one_deadline_covers_both_questions(tmp_path):
    path = make_python(tmp_path / "env", who={"print": [answer(WHO)], "sleep": 1.2},
                       check={"print": [answer(CHECK)], "sleep": 1.2})
    assert te.check_local_tracking(path, timeout_s=2.0).problem == \
        Problem("timeout", {"path": path, "seconds": "2"})


def test_a_cancelled_check_says_cancelled_and_starts_nothing_more(tmp_path):
    path = make_python(tmp_path / "env")
    cancel = threading.Event()
    cancel.set()
    assert te.check_local_tracking(path, cancel=cancel).problem == Problem("cancelled")
    assert calls(tmp_path / "env") == []


def test_untested_versions_are_refused_until_the_self_test_passes(tmp_path):
    def _versions(**changes):
        return {**CHECK["versions"], **changes}

    untested = {"self_test": "missing"}
    assert _found(tmp_path / "a", versions=_versions(torch="2.5.0"), **untested) == \
        Problem("package_version", {"package": "torch", "found": "2.5.0", "wanted": "2.4.1"})
    assert _found(tmp_path / "b", versions=_versions(torch="2.5.0"), self_test="passed") is None
    assert _found(tmp_path / "c", versions=_versions(torch="2.4.1+cu121"), **untested) is None
    assert _found(tmp_path / "d", versions=_versions(trackastra="0.6.0"), self_test="outdated") == \
        Problem("package_version", {"package": "trackastra", "found": "0.6.0", "wanted": "0.5.3"})
    assert _found(tmp_path / "e", python="3.11.4", **untested) == \
        Problem("package_version", {"package": "Python", "found": "3.11.4", "wanted": "3.10"})
    assert _found(tmp_path / "f", python="3.11.4") is None
    assert _found(tmp_path / "g", versions=_versions(torch=""), **untested) == \
        Problem("package_version", {"package": "torch", "found": "(unknown version)", "wanted": "2.4.1"})
    assert _found(tmp_path / "h", versions=_versions(motile="0.3.0"), **untested) is None


def test_the_pins_are_the_requirements_files_pins():
    text = "".join((REPO_ROOT / name).read_text(encoding="utf-8")
                   for name in ("requirements-remote-tracking.txt", "requirements-remote-cellpose.txt"))
    for distribution, version in te.PINS.items():
        assert re.findall(rf"^{distribution}(?:\[\w+\])?==([\w.]+)", text, re.MULTILINE) == [version], distribution
    assert sorted(te.PINS) == ["motile", "torch", "trackastra"]
    assert re.findall(r"Python (\d\.\d+)", text)[0] == te.TESTED_PYTHON


def test_noise_before_the_answer_is_ignored(tmp_path):
    path = make_python(
        tmp_path / "env",
        who={"print": ["sitecustomize says hello", '{"other": 1}', answer(WHO)], "stderr": "a late warning"},
        check={"print": ["Loading…", '{"python": "9"}', answer(CHECK)] + ["UserWarning: late"] * 30})
    status = te.check_local_tracking(path)
    assert status.problem is None and status.python == "3.10.14"


def test_the_check_runs_where_and_as_the_run_does(tmp_path, monkeypatch):
    elsewhere = tmp_path / "somewhere else"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    for name, value in {"QT_QPA_PLATFORM": "offscreen", "PYTHONPATH": "/x", "ALLWELL_TRACK_WEIGHTS": "/w"}.items():
        monkeypatch.setenv(name, value)
    path = make_python(tmp_path / "env")
    read_end, write_end = os.pipe()                  # this process's stdin is a pipe: the child's must not be it
    saved = os.dup(0)
    os.dup2(read_end, 0)
    try:
        assert te.check_local_tracking(path).problem is None
    finally:
        os.dup2(saved, 0)
        for fd in (saved, read_end, write_end):
            os.close(fd)
    seen = calls(tmp_path / "env")
    assert [c["step"] for c in seen] == ["who", "check"]
    assert seen[1]["args"] == ["-m", "pipeline.tracking_check"]
    for call in seen:
        assert call["cwd"] == str(tl.step_code_dir())
        env = call["env"]
        assert env["PYTHONPATH"] == str(tl.step_code_dir())
        assert env["ALLWELL_TRACK_WEIGHTS"] == "/w" and "QT_QPA_PLATFORM" not in env
        assert env["ALLWELL_PARENT_PID"] and env[tl.PARENT_PID_ENV] == str(os.getpid())
        assert "TQDM_MININTERVAL" not in env
        assert call["stdin_is_null"] is True


# ── The path, the commands, the computer ─────────────────────────────────────

def _file(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("")
    return path


def test_a_pasted_folder_finds_its_python_and_keeps_the_symlink(tmp_path, monkeypatch):
    target = _file(tmp_path / "base" / "python3.10")
    env = tmp_path / "an env"
    (env / "bin").mkdir(parents=True)
    (env / "bin" / "python").symlink_to(target)
    _file(env / "python.exe")
    link = str(env / "bin" / "python")
    assert te.normalise_python(f'  "{env}"  ') == (link, None)
    assert te.normalise_python(f"'{link}'") == (link, None)
    windows = tmp_path / "windows"
    exe = _file(windows / "python.exe")
    _file(windows / "Scripts" / "python.exe")
    assert te.normalise_python(str(windows)) == (str(exe), None)
    venv = _file(tmp_path / "venv" / "Scripts" / "python.exe")
    assert te.normalise_python(str(tmp_path / "venv")) == (str(venv), None)
    empty = tmp_path / "empty"
    empty.mkdir()
    assert te.normalise_python(str(empty)) == (str(empty), Problem("no_python_in_folder", {"path": str(empty)}))
    monkeypatch.setenv("HOME", str(tmp_path))
    assert te.normalise_python("~/an env") == (link, None)
    monkeypatch.chdir(tmp_path)
    assert te.normalise_python("an env") == (link, None)
    assert te.normalise_python(' "" ') == ("", None)
    assert te.normalise_python('"odd') == (str(tmp_path / '"odd'), None)      # one quote is part of the name


def test_the_install_commands_are_exact(monkeypatch):
    monkeypatch.setattr(te, "CODE_DIR", Path("/opt/All Well"))
    monkeypatch.setattr(te, "_IS_WINDOWS", False)
    monkeypatch.delattr(sys, "_MEIPASS", raising=False)
    assert te.install_commands() == (
        "conda create -n allwell-tracking python=3.10.14 -c conda-forge -y",
        "conda run -n allwell-tracking --no-capture-output python -s -m pip install -r "
        "'/opt/All Well/requirements-remote-tracking.txt'",
        'conda run -n allwell-tracking python -c "import sys; print(sys.executable)"',
    )
    monkeypatch.setattr(te, "_IS_WINDOWS", True)
    assert te.install_commands()[1].endswith(f'-r "{Path("/opt/All Well/requirements-remote-tracking.txt")}"')
    monkeypatch.setattr(te, "_IS_WINDOWS", False)
    monkeypatch.setattr(sys, "_MEIPASS", "/bundle", raising=False)
    assert te.install_commands()[1].endswith("-r /bundle/requirements-remote-tracking.txt")


def test_the_requirements_file_the_commands_name_is_there():
    path = te.install_commands()[1].split(" -r ", 1)[1].strip("'\"")
    assert Path(path).is_file()


def test_an_intel_mac_is_unsupported_and_rosetta_is_not(tmp_path, monkeypatch):
    import platform

    monkeypatch.setattr(platform, "machine", lambda: "x86_64")      # an Intel build under Rosetta says this
    asked = _mac(monkeypatch, stdout="1\n")
    assert te.supported() is True and te.supported() is True
    assert asked == [["sysctl", "-n", "hw.optional.arm64"]]          # once
    path = checked(tmp_path / "env")
    assert te.static_problem(path) is None

    for answer_ in ({"stdout": "", "returncode": 1}, {"stdout": "0\n"}):
        monkeypatch.setattr(te, "_arm64", None)
        _mac(monkeypatch, **answer_)
        assert te.supported() is False
        assert te.static_problem(path) == Problem("unsupported")
        assert te.static_problem("") == Problem("unsupported")       # it comes before every other code
        assert te.check_local_tracking(path).problem == Problem("unsupported")


def test_a_mac_that_cannot_be_asked_is_not_refused_and_is_asked_again(monkeypatch):
    asked = _mac(monkeypatch, error=subprocess.TimeoutExpired("sysctl", 5))
    assert te.supported() is True and te.supported() is True
    assert len(asked) == 2


def test_off_macos_nothing_is_asked(monkeypatch):
    monkeypatch.setattr(te, "run_bounded", lambda *a, **k: pytest.fail("asked"))
    assert te.supported() is True


def test_an_intel_python_on_apple_silicon_is_the_wrong_one(tmp_path, monkeypatch):
    path = make_python(tmp_path / "env", who={"print": [answer(WHO, machine="x86_64", platform="darwin")]})
    _mac(monkeypatch, stdout="1\n")
    assert te.check_local_tracking(path).problem == Problem("wrong_arch")
    monkeypatch.setattr(te, "_arm64", None)
    _mac(monkeypatch, error=OSError("no sysctl"))
    assert te.check_local_tracking(path).problem is None
    monkeypatch.setattr(te, "_IS_MACOS", False)
    assert te.check_local_tracking(path).problem is None
