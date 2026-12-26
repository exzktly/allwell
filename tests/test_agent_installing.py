"""``agent.mcp_server.installing``: what is missing, and what an install runs, keeps and says. No package is downloaded here."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys

import pytest

from agent.mcp_server import installing as I
from agent.mcp_server import plain_question
from tests._repo_scan import REPO_ROOT


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(I, "home", lambda: tmp_path)
    return tmp_path


@pytest.fixture
def ran(home, monkeypatch):
    """Every command of an install, none of them run. Making the environment leaves a Python in it."""
    commands = []

    def run(command, settings, log):
        commands.append((command, settings))
        if command[-1].endswith("allwell-env"):
            I.python_in(home / "allwell-env").parent.mkdir(parents=True)
            I.python_in(home / "allwell-env").write_text("")

    monkeypatch.setattr(I, "_run", run)
    monkeypatch.setattr(I, "how_to_make", lambda env, python: (["make", str(env)], "a stand-in"))
    monkeypatch.setattr(I, "look", lambda python: {"python": "3.10.1", "missing": [], "parts": []})
    return commands


def test_what_is_missing_is_named_by_package(monkeypatch):
    find = I.importlib.util.find_spec
    monkeypatch.setattr(I.importlib.util, "find_spec", lambda name: None if name in ("skimage", "umap") else find(name))
    assert I.missing() == ["scikit-image"] and "umap-learn" in I.missing(I.PARTS)
    assert I.needed_for("umap-learn") == "UMAP plots" and I.needed_for("pandas") == "starting All-Well"


def test_another_python_is_looked_at_without_importing_anything():
    found = I.look(sys.executable)
    assert found["missing"] == [] and found["python"] == "%d.%d.%d" % sys.version_info[:3]
    assert I.look(str(REPO_ROOT / "no-such-python")) is None


def test_every_package_it_names_is_one_the_app_s_lists_install():
    lists = (REPO_ROOT / "requirements.txt").read_text() + (REPO_ROOT / "requirements-remote.txt").read_text() + "\n".join(I.BASE)
    names = {line.split(";")[0].split("=")[0].split("<")[0].split(">")[0].strip().lower() for line in lists.splitlines()}
    assert {*(p.lower() for p in I.NEEDED.values()), *(p.lower() for p, _part in I.PARTS.values())} <= names


def test_the_worker_says_what_it_lacks_instead_of_dying(tmp_path):
    """A Python that has nothing installed: ``-S`` leaves its site-packages out."""
    ran = subprocess.run([sys.executable, "-S", "allwell_agent.py"], cwd=REPO_ROOT, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                         timeout=60, env={**os.environ, "ALLWELL_STATE_DIR": str(tmp_path)})
    assert ran.returncode == 0 and {"numpy", "PySide6"} <= set(json.loads(ran.stdout)["hello"]["missing"])


def test_an_install_runs_the_apps_own_lists_and_is_then_found(home, ran):
    said = []
    python = I.install("/their/python", tell=said.append)
    commands = [command for command, _settings in ran]
    assert commands[0] == ["make", str(home / "allwell-env")]
    assert commands[1][-len(I.BASE):] == list(I.BASE) and commands[2][-2:] == ["-r", str(REPO_ROOT / "requirements.txt")]
    assert len(commands) == 3 and "--no-build-isolation" in commands[2]
    assert all("PIP_TRUSTED_HOST" not in settings or "PIP_TRUSTED_HOST" in os.environ for _command, settings in ran)
    assert I.installed_python() == str(python) and I.state()["state"] == I.DONE and len(said) == 4
    python.unlink()
    assert I.installed_python() is None


def test_certificates_go_unchecked_only_when_a_person_says_so(ran):
    I.install(None, unchecked=True, tell=str)
    assert all(settings["PIP_TRUSTED_HOST"] for _command, settings in ran)


def test_a_failure_is_kept_and_the_next_try_goes_on_in_the_same_environment(home, ran, monkeypatch):
    fine = I._run

    def fails(command, settings, log):
        if "-r" in command:
            log.write(b"Collecting torch\nERROR: SSL: CERTIFICATE_VERIFY_FAILED\n")
            log.flush()
            raise I.CannotInstall(I._why(I.log_file()))
        fine(command, settings, log)

    monkeypatch.setattr(I, "_run", fails)
    with pytest.raises(I.CannotInstall, match="--skip-certificate-check"):
        I.install(None, tell=str)
    assert I.state()["state"] == I.FAILED and "CERTIFICATE_VERIFY_FAILED" in I.state()["error"] and I.installed_python() is None
    monkeypatch.setattr(I, "_run", fine)
    ran.clear()
    I.install(None, tell=str)
    assert [command[0] == "make" for command, _settings in ran] == [False, False], "the environment is there already"


def test_one_that_still_lacks_something_is_no_success(ran, monkeypatch):
    monkeypatch.setattr(I, "look", lambda python: {"missing": ["PySide6"], "parts": []})
    with pytest.raises(I.CannotInstall, match="PySide6"):
        I.install(None, tell=str)
    assert I.state()["state"] == I.FAILED


def test_a_folder_that_is_something_else_is_left_alone(home):
    (home / "allwell-env").mkdir()
    assert I.the_environment() == home / "allwell-env", "an empty one is used"
    (home / "allwell-env" / "notes.txt").write_text("mine")
    assert I.the_environment() == home / "allwell-env-2" and (home / "allwell-env" / "notes.txt").exists()


def test_an_install_whose_process_has_gone_is_no_longer_running(home):
    I._keep(state=I.RUNNING, pid=2**22 + 1, began="then", since=0)
    assert I.state()["state"] == I.FAILED and "stopped before it was done" in I.state()["error"]


def test_only_one_at_a_time_and_only_with_room(home, monkeypatch):
    from util.process_identity import process_started

    monkeypatch.setattr(I.subprocess, "Popen", lambda *a, **k: pytest.fail("started"))
    I._keep(state=I.RUNNING, pid=os.getpid(), began=process_started(os.getpid()), since=0)
    with pytest.raises(I.CannotInstall, match="already"):
        I.start(None)
    I._keep(state=I.FAILED)
    monkeypatch.setattr(I.shutil, "disk_usage", lambda place: type("Usage", (), {"free": 5e9}))
    with pytest.raises(I.CannotInstall, match="5 GB free"):
        I.start(None)


def test_the_conda_of_their_own_environment_makes_it(tmp_path, monkeypatch):
    theirs = tmp_path / "envs" / "allwell"
    (theirs / "conda-meta").mkdir(parents=True)
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin" / "mamba").write_text("")
    monkeypatch.delenv("MAMBA_EXE", raising=False)
    monkeypatch.delenv("CONDA_EXE", raising=False)
    command, by = I.how_to_make(tmp_path / "new", str(theirs / "bin" / "python"))
    assert command[0] == str(tmp_path / "bin" / "mamba") and "python=3.10" in command and str(tmp_path / "new") in command and by == "mamba"


@pytest.mark.parametrize("system, result, answer", [
    ("win32", 6, "yes"), ("win32", 7, "no"), ("win32", 0, None),
    ("darwin", (0, ""), "yes"), ("darwin", (1, "execution error: User canceled. (-128)"), "no"), ("darwin", (1, "no window server"), None),
    ("linux", None, None)])
def test_the_systems_own_box_asks_when_there_is_no_qt(monkeypatch, system, result, answer):
    """The boxes themselves are stood in for: neither system is here."""
    import ctypes

    shown = []
    monkeypatch.setattr(plain_question.sys, "platform", system)
    if system == "win32":
        user32 = type("User32", (), {"MessageBoxW": staticmethod(lambda *given: shown.append(given) or result)})
        monkeypatch.setattr(ctypes, "windll", type("Dll", (), {"user32": user32}), raising=False)
    elif system == "darwin":
        monkeypatch.setattr(plain_question.subprocess, "run", lambda command, **_how: shown.append(command) or type(
            "Done", (), {"returncode": result[0], "stderr": result[1]}))
    said = plain_question.ask("Install it?", "Yes, install")
    assert {True: "yes", False: "no", None: None}[said] == answer
    assert all("Install it?" in " ".join(map(str, given)) for given in shown) and bool(shown) is (system != "linux")
    if system == "win32":
        assert shown[0][3] & 0x100, "Enter alone must not approve"


def test_the_question_speaks_as_the_approval_window_does(monkeypatch, capsys):
    monkeypatch.setattr(plain_question.sys, "stdin", io.StringIO(json.dumps({"text": "t", "yes": "y"}) + "\n"))
    monkeypatch.setattr(plain_question, "ask", lambda text, yes: (text, yes) == ("t", "y"))
    monkeypatch.setattr(plain_question.threading, "Thread", lambda **_how: type("T", (), {"start": lambda self: None})())
    monkeypatch.setattr(plain_question.os, "_exit", lambda code: None)
    plain_question.main()
    assert capsys.readouterr().out == "yes\n"


@pytest.mark.parametrize("there, versions, starts, by", [
    ({"/their/python": "/their/python"}, {"/their/python": "3.10"}, ["/their/python", "-m", "venv"], "the Python 3.10 on this computer"),
    ({"/their/python": "/their/python", "python3.10": "/b/python3.10"}, {"/their/python": "3.12", "/b/python3.10": "3.10"},
     ["/b/python3.10", "-m", "venv"], "the Python 3.10 on this computer"),
    ({"/their/python": "/their/python", "uv": "/b/uv"}, {"/their/python": "3.12"}, ["/b/uv", "venv", "--seed", "--python", "3.10"], "uv"),
    ({"/their/python": "/their/python"}, {"/their/python": None}, None, None),
])
def test_without_conda_a_python_3_10_is_looked_for_and_then_uv(tmp_path, monkeypatch, there, versions, starts, by):
    from util import bounded_run

    def answers(command, **_how):
        version = versions[command[0]]
        if version is None:
            raise OSError("gone")
        return subprocess.CompletedProcess(command, 0, version + "\n", "")

    monkeypatch.setattr(I.shutil, "which", there.get)
    monkeypatch.setattr(bounded_run, "run_bounded", answers)
    made = I.how_to_make(tmp_path / "new", "/their/python")
    if starts is None:
        assert made is None
    else:
        assert made[0] == [*starts, str(tmp_path / "new")] and made[1] == by


def test_with_nothing_that_can_make_it_uv_is_fetched_into_a_folder_beside_it(home, ran, monkeypatch):
    monkeypatch.setattr(I, "how_to_make", lambda env, python: None)
    I.install(None, tell=str)
    first, second, third = [command for command, _settings in ran][:3]
    assert first == [sys.executable, "-m", "venv", str(home / "allwell-env-uv")]
    assert second[-1] == "uv" and second[0] == str(I.python_in(home / "allwell-env-uv"))
    assert third[0].endswith(("uv", "uv.exe")) and third[1:] == ["venv", "--seed", "--python", "3.10", str(home / "allwell-env")]


def test_a_command_s_words_go_to_the_log_and_its_failure_is_told(home):
    with open(I.log_file(), "wb") as log:
        I._run([sys.executable, "-c", "print('all fine')"], dict(os.environ), log)
        with pytest.raises(I.CannotInstall, match="ERROR: no such package"):
            I._run([sys.executable, "-c", "print('ERROR: no such package'); raise SystemExit(1)"], dict(os.environ), log)
        with pytest.raises(I.CannotInstall, match="could not be started"):
            I._run([str(home / "nothing")], dict(os.environ), log)
    said = I.log_file().read_text()
    assert "all fine" in said and said.startswith("\n$ ") and said.index("$ ") < said.index("all fine")


@pytest.mark.parametrize("held", ["", "[]", "{"])
def test_a_state_that_cannot_be_read_is_none_at_all(home, held):
    (home / "allwell-install.json").write_text(held)
    assert I.state() == {} and I.installed_python() is None


def _child(home, monkeypatch, state=None, code=None):
    """What :func:`start` starts, stood in for by this process: it says *state* of itself, or ends with *code*."""
    from util.process_identity import process_started

    began = []

    def popen(command, **kwargs):
        began.append((command, kwargs))
        if state:
            I._keep(state=state, pid=os.getpid(), began=process_started(os.getpid()), since=0)
        return type("Child", (), {"pid": os.getpid(), "poll": lambda self: code})()

    monkeypatch.setattr(I.subprocess, "Popen", popen)
    monkeypatch.setattr(I.shutil, "disk_usage", lambda place: type("Usage", (), {"free": 90e9}))
    return began


def test_it_is_started_in_a_process_of_its_own_and_waited_for_until_it_says_so(home, monkeypatch):
    began = _child(home, monkeypatch, state=I.RUNNING)
    I.start("/their/python")
    (command, kwargs), = began
    assert command[1:] == ["-m", "agent.mcp_server.installing", "--app-python", "/their/python"]
    assert kwargs["start_new_session"] is True, "it outlives the server"
    assert I.state()["state"] == I.RUNNING


def test_one_that_ends_before_it_says_anything_is_no_start(home, monkeypatch):
    _child(home, monkeypatch, code=3)
    with pytest.raises(I.CannotInstall, match="code 3"):
        I.start(None)


def test_by_hand_it_says_where_the_python_is_or_why_there_is_none(home, monkeypatch, capsys):
    given = []

    def install(app_python, *, unchecked):
        given.append((app_python, unchecked))
        if unchecked:
            raise I.CannotInstall("no room")
        return home / "python"

    monkeypatch.setattr(I, "install", install)
    assert I.main(["--app-python", "/their/python"]) == 0
    out = capsys.readouterr().out
    assert str(home / "python") in out and str(I.log_file()) in out
    assert I.main(["--app-python", "/their/python", "--skip-certificate-check"]) == 1
    assert "Not installed. no room" in capsys.readouterr().err
    assert given == [("/their/python", False), ("/their/python", True)]
    _child(home, monkeypatch, state=I.RUNNING)
    I.start(None)
    assert I.main([]) == 1 and "already" in capsys.readouterr().err and len(given) == 2


def test_the_question_goes_when_whoever_asked_has_gone():
    """On a Mac or Windows its box would otherwise stay on the screen with nobody to hear the answer."""
    slow = ("import sys, time; sys.path.insert(0, '.'); from agent.mcp_server import plain_question as p; "
            "p.ask = lambda text, yes: time.sleep(60); p.main()")
    child = subprocess.Popen([sys.executable, "-c", slow], cwd=REPO_ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    child.stdin.write(b'{"text": "t", "yes": "y"}\n')
    child.stdin.close()
    assert child.wait(timeout=20) == 0 and child.stdout.read() == b""
    child.stdout.close()
