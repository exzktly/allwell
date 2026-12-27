"""``scripts/connect_claude.py`` and what it runs, ``agent/connecting.py``: what it writes into Claude's settings, and what it leaves alone.

The environment and the trial start are stood in for, except in the last test, which starts the real server and All-Well
and is skipped without ``ALLWELL_AGENT_PYTHON``.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

from agent import connecting as C

OTHER = {"theme": "dark", "mcpServers": {"other": {"command": "x"}}}


_REAL_MAKE = C.make_environment


@pytest.fixture
def desk(tmp_path, monkeypatch):
    """A computer with one settings file, and a server that is said to work."""
    config = tmp_path / "Claude" / C.FILE
    monkeypatch.setattr(C, "settings_files", lambda: [config])
    monkeypatch.setattr(C, "make_environment", lambda env, tell, **_how: C.python_in(env))
    monkeypatch.setattr(C, "try_it", lambda python, entry: 30)
    monkeypatch.setattr(C, "desktop_is_open", lambda: False)
    (tmp_path / "plates").mkdir()
    return config


def _connect(tmp_path, *more):
    return C.main(["--allow", str(tmp_path / "plates"), "--env", str(tmp_path / "env"), "--app-python", sys.executable, *more])


def _write(config: Path, text: str) -> None:
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text(text, encoding="utf-8")


def test_the_entry_starts_the_server_from_this_source(desk, tmp_path):
    assert _connect(tmp_path) == 0
    assert json.loads(desk.read_text()) == {"mcpServers": {"allwell": {
        "command": str(C.python_in(tmp_path / "env")),
        "args": ["-m", "agent.mcp_server", "--app-python", sys.executable, "--allow", str(tmp_path / "plates")],
        "env": {"PYTHONPATH": str(C.REPO)}}}}


def test_everything_else_in_the_settings_stays_and_the_first_file_is_kept(desk, tmp_path):
    _write(desk, json.dumps(OTHER))
    assert _connect(tmp_path) == 0
    (tmp_path / "more").mkdir()
    assert _connect(tmp_path, "--allow", str(tmp_path / "more")) == 0
    new = json.loads(desk.read_text())
    assert new["theme"] == "dark" and new["mcpServers"]["other"] == {"command": "x"}
    assert new["mcpServers"]["allwell"]["args"][-1] == str(tmp_path / "more")
    assert json.loads(desk.with_name(C.FILE + C.BEFORE).read_text()) == OTHER


@pytest.mark.parametrize("remove", [False, True])
def test_the_name_it_had_before_is_replaced_and_taken_out(desk, tmp_path, remove):
    _write(desk, json.dumps({"mcpServers": {"all-well": {"command": "old"}, "other": {"command": "theirs"}}}))
    assert (C.main(["--remove"]) if remove else _connect(tmp_path)) == 0
    servers = json.loads(desk.read_text())["mcpServers"]
    assert set(servers) == ({"other"} if remove else {"other", "allwell"})


def test_the_check_reads_an_entry_of_the_name_before(desk, monkeypatch, capsys):
    _write(desk, json.dumps({"mcpServers": {"all-well": {"command": "x"}}}))
    _code, said = _checked(monkeypatch, capsys)
    assert "the earlier name, all-well" in said and "has no allwell" not in said


def test_removing_takes_out_that_entry_alone(desk, tmp_path, capsys):
    _write(desk, json.dumps(OTHER))
    _connect(tmp_path)
    assert C.main(["--remove"]) == 0
    assert json.loads(desk.read_text()) == OTHER
    assert C.main(["--remove"]) == 0 and "Nothing to change" in capsys.readouterr().out


@pytest.mark.parametrize("text", ["{\"mcpServers\": {", "[]", "{\"mcpServers\": []}"])
def test_settings_that_are_not_understood_are_left_alone(desk, tmp_path, text, monkeypatch, capsys):
    _write(desk, text)
    monkeypatch.setattr(C, "make_environment", lambda *_: pytest.fail("something was installed first"))
    assert _connect(tmp_path) == 1
    assert desk.read_text() == text and "left as it is" in capsys.readouterr().err.replace("was left as it is", "left as it is")


def test_a_file_with_a_byte_order_mark_is_read(desk, tmp_path):
    _write(desk, "\ufeff" + json.dumps(OTHER))
    assert _connect(tmp_path) == 0
    assert "other" in json.loads(desk.read_text())["mcpServers"]


def test_a_server_that_does_not_start_is_not_added(desk, tmp_path, monkeypatch, capsys):
    def fails(python, entry):
        raise C.CannotConnect("The server did not start. It said: no PySide6")

    monkeypatch.setattr(C, "try_it", fails)
    assert _connect(tmp_path) == 1
    assert not desk.exists() and "no PySide6" in capsys.readouterr().err


def test_a_dry_run_changes_nothing(desk, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(C, "make_environment", lambda *_: pytest.fail("it installed something"))
    assert _connect(tmp_path, "--dry-run") == 0
    assert not desk.exists() and str(desk) in capsys.readouterr().out


@pytest.mark.parametrize("argv, said", [([], "--allow"), (["--allow", "/no/such/folder"], "is not a folder")])
def test_without_a_folder_nothing_is_done(desk, argv, said, capsys):
    assert C.main(argv) == 1
    assert said in capsys.readouterr().err and not desk.exists()


@pytest.mark.parametrize("packaged, plain, found", [
    (True, True, ["packaged", "plain"]), (True, False, ["packaged"]), (False, True, ["plain"]), (False, False, ["plain"])])
def test_on_windows_every_file_claude_may_read_is_found(tmp_path, monkeypatch, packaged, plain, found):
    places = {"packaged": tmp_path / "Local/Packages/Claude_abc/LocalCache/Roaming/Claude", "plain": tmp_path / "Roaming/Claude"}
    if packaged:
        (tmp_path / "Local/Packages/Claude_abc").mkdir(parents=True)
    if plain:
        places["plain"].mkdir(parents=True)

    class Windows:
        name, environ = "nt", {"APPDATA": str(tmp_path / "Roaming"), "LOCALAPPDATA": str(tmp_path / "Local")}

    monkeypatch.setattr(C, "os", Windows)
    monkeypatch.setattr(C.sys, "platform", "win32")
    assert C.settings_files() == [places[name] / C.FILE for name in found]


def test_on_windows_a_settings_file_claude_keeps_elsewhere_is_found_too(tmp_path, monkeypatch):
    local, roaming = tmp_path / "Local", tmp_path / "Roaming"
    package = local / "Packages/AnthropicPBC.Claude_x1/LocalCache"
    kept = [local / "Claude", package / "Local/Claude", package / "Roaming/Claude-2"]
    for folder in [*kept, local / "Other"]:
        folder.mkdir(parents=True)
        (folder / C.FILE).write_text("{}")
    monkeypatch.setattr(C, "os", type("W", (), {"name": "nt", "environ": {"APPDATA": str(roaming), "LOCALAPPDATA": str(local)}}))
    monkeypatch.setattr(C.sys, "platform", "win32")
    found = [path.parent for path in C.settings_files()]
    assert set(found) == {package / "Roaming/Claude", *kept} and len(found) == len(set(found))


@pytest.mark.parametrize("at_a_terminal", [True, False])
def test_an_open_claude_is_quit_before_its_settings_are_written(desk, tmp_path, monkeypatch, at_a_terminal, capsys):
    _write(desk, "{}")
    asked = []
    monkeypatch.setattr(C, "desktop_is_open", lambda: True)
    monkeypatch.setattr(C.sys, "stdin", type("In", (), {"isatty": lambda _self: at_a_terminal})())
    monkeypatch.setattr("builtins.input", lambda text: asked.append((text, desk.read_text())) or "")
    monkeypatch.setattr(C.wait_until_closed, "__defaults__", (print, lambda text: input(text)))
    assert _connect(tmp_path) == 0
    assert asked == ([("Then press Enter here: ", "{}")] if at_a_terminal else [])
    assert "Quit it from its icon" in capsys.readouterr().out and "allwell" in desk.read_text()


@pytest.mark.parametrize("name, said, code, is_open", [
    ("nt", "claude.exe   1234 Console   1   90,000 K", 0, True), ("nt", "INFO: No tasks are running", 0, False),
    ("posix", "812", 0, True), ("posix", "", 1, False)])
def test_whether_claude_is_open_is_read_from_the_computer(monkeypatch, name, said, code, is_open):
    monkeypatch.setattr(C, "os", type("O", (), {"name": name}))
    monkeypatch.setattr(C, "run_bounded", lambda *a, **k: C.subprocess.CompletedProcess(a, code, said, ""))
    assert C.desktop_is_open() is is_open


def _checked(monkeypatch, capsys, logs=()):
    monkeypatch.setattr(C, "log_files", lambda: list(logs))
    code = C.main(["--check"])
    return code, capsys.readouterr().out


def test_the_check_says_what_the_settings_hold_and_that_it_starts(desk, tmp_path, monkeypatch, capsys):
    assert _connect(tmp_path) == 0
    python = C.python_in(tmp_path / "env")
    python.parent.mkdir(parents=True)
    python.write_text("")
    before = desk.read_bytes()
    log = tmp_path / "mcp-server-allwell.log"
    log.write_text("old\n" * 40 + "it stopped (exit code 3)")
    code, said = _checked(monkeypatch, capsys, [log])
    assert code == 0 and "OK: it starts, and offers 30 tools" in said and f"allwell may read: {tmp_path / 'plates'}" in said
    assert "it stopped (exit code 3)" in said and said.count("  old") == 24 and desk.read_bytes() == before


@pytest.mark.parametrize("held, says", [
    (None, "is not there"), ("{}", "has no allwell in it"), ('{"mcpServers": {"allwell": {"args": ["C:\\Users"]}}}', "not valid JSON"),
    ('{"mcpServers": {"allwell": {"command": "x"}}}', "not written as it should be"),
    ('{"mcpServers": {"allwell": {"command": "/none/python", "args": ["--app-python", "x", "--allow", "/none/plates"], "env": {}}}}',
     "there is no /none/plates")])
def test_the_check_names_what_is_wrong(desk, monkeypatch, capsys, held, says):
    if held is not None:
        _write(desk, held.replace("\\\\", "\\"))
    code, said = _checked(monkeypatch, capsys)
    assert code == 1 and says in said and "has not tried to start it" in said


def test_an_entry_that_is_lost_at_once_is_said(desk, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(C, "write_settings", lambda path, entry, tell: None)
    assert _connect(tmp_path) == 1
    assert "wrote over" in capsys.readouterr().err


def test_an_old_python_is_passed_over_for_a_new_one(tmp_path, monkeypatch):
    monkeypatch.setattr(C.shutil, "which", lambda name: name if name in (sys.executable, "python3.12", "uv") else None)
    versions = {sys.executable: (3, 10), "python3.12": (3, 12)}
    monkeypatch.setattr(C, "_version", lambda command: versions[command[0]])
    monkeypatch.setattr(C, "conda_command", lambda: None)
    assert C.how_to_make(tmp_path)[0] == "python3.12"
    versions["python3.12"] = (3, 10)
    assert C.how_to_make(tmp_path)[:2] == ["uv", "venv"]
    monkeypatch.setattr(C.shutil, "which", lambda name: None)
    assert C.how_to_make(tmp_path) is None


def _only_an_old_python(monkeypatch, says=lambda command: ""):
    ran = []
    monkeypatch.setattr(C.shutil, "which", lambda name: name if name == sys.executable else None)
    monkeypatch.setattr(C, "_version", lambda command: (3, 10))
    monkeypatch.setattr(C, "conda_command", lambda: None)
    monkeypatch.setattr(C, "_run", lambda command, otherwise, env=None: (ran.append((command, otherwise, env)), says(command))[1])
    return ran


def test_with_only_an_old_python_a_newer_one_is_fetched_beside_all_well_s_own(tmp_path, monkeypatch):
    ran, told, env = _only_an_old_python(monkeypatch), [], tmp_path / "agent-env"
    C.make_environment(env, told.append)
    place = tmp_path / "agent-env-uv"
    uv = str(C.python_in(place).with_name("uv.exe" if C.os.name == "nt" else "uv"))
    assert [command[:1] + command[1:4] for command, *_ in ran] == [
        [sys.executable, "-m", "venv", str(place)], [str(C.python_in(place)), "-m", "pip", "install"],
        [uv, "venv", "--seed", "--python"], [str(C.python_in(env)), "-m", "pip", "install"]]
    assert ran[1][0][-1] == "uv" and ran[2][0][-1] == str(env)
    assert "Fetching Python 3.12" in told[1]
    # uv alone trusts only its own certificates, and an office network's or a virus scanner's then stops the download.
    assert ran[2][2]["UV_SYSTEM_CERTS"] == "1"
    assert not any(name in (env or {}) for *_, env in ran for name in ("CONDA_SSL_VERIFY", "UV_INSECURE_HOST", "PIP_TRUSTED_HOST"))
    assert "python.org" in ran[2][1]


@pytest.mark.parametrize("told_by", ["CONDA_EXE", "its place", "nothing"])
def test_the_conda_that_made_all_well_s_environment_makes_this_one(tmp_path, monkeypatch, told_by):
    root, env = tmp_path / "miniforge3", tmp_path / "agent-env"
    own = root / "envs/allwell"
    conda = tmp_path / "elsewhere/conda" if told_by == "CONDA_EXE" else root / "bin/conda"
    (own / "conda-meta").mkdir(parents=True)
    if told_by != "nothing":
        conda.parent.mkdir(parents=True)
        conda.write_text("")
    for name in ("MAMBA_EXE", "CONDA_EXE"):
        monkeypatch.delenv(name, raising=False)
    if told_by == "CONDA_EXE":
        monkeypatch.setenv("CONDA_EXE", str(conda))
    find = C.conda_command
    ran, told = _only_an_old_python(monkeypatch), []
    monkeypatch.setattr(C, "conda_command", find)
    monkeypatch.setattr(C.sys, "prefix", str(own))
    if told_by == "nothing":
        assert find() is None
        return
    C.make_environment(env, told.append)
    assert ran[0][0] == [str(conda), "create", "--yes", "--quiet", "--prefix", str(env), "--channel", "conda-forge", "python=3.12", "pip"]
    assert ran[1][0][:4] == [str(C.python_in(env)), "-m", "pip", "install"] and len(ran) == 2
    assert "with conda" in told[1]


def test_certificates_go_unchecked_only_when_asked_and_only_for_the_downloads(desk, tmp_path, monkeypatch, capsys):
    ran = _only_an_old_python(monkeypatch, lambda command: "3")
    monkeypatch.setattr(C, "make_environment", _REAL_MAKE)
    before = dict(C.os.environ)
    plates = tmp_path / "plates-2"
    plates.mkdir()
    assert C.main(["--allow", str(plates), "--env", str(tmp_path / "e"), "--skip-certificate-check"]) == 0
    downloads = [env for command, _, env in ran if "pip" in command or "--seed" in command]
    assert len(downloads) == 3
    for env in downloads:
        assert env["CONDA_SSL_VERIFY"] == env["MAMBA_SSL_VERIFY"] == "false"
        assert "github.com" in env["UV_INSECURE_HOST"].split() and "pypi.org" in env["PIP_TRUSTED_HOST"].split()
    assert dict(C.os.environ) == before
    assert "without checking certificates, for this run only" in capsys.readouterr().out
    assert "SSL_VERIFY" not in "".join(f.read_text() for f in C.settings_files() if f.is_file())


def test_on_windows_what_conda_made_is_used_where_conda_put_it(tmp_path, monkeypatch):
    env = tmp_path / "agent-env"

    def makes(command):
        if "create" in command:
            env.mkdir()
            (env / "python.exe").write_text("")
        return ""

    ran = _only_an_old_python(monkeypatch, makes)
    monkeypatch.setattr(C, "conda_command", lambda: "mamba")
    windows = type("Windows", (), {"name": "nt", "environ": {}})
    monkeypatch.setattr(C, "os", windows)
    monkeypatch.setattr(C.installing, "os", windows)
    assert C.make_environment(env, lambda _text: None) == env / "python.exe"
    assert ran[-1][0][:3] == [str(env / "python.exe"), "-m", "pip"]


def test_claude_is_given_the_python_that_was_made_and_not_the_place_it_was_expected(desk, tmp_path, monkeypatch):
    tried = []
    monkeypatch.setattr(C, "make_environment", lambda env, tell, **_how: env / "python.exe")
    monkeypatch.setattr(C, "try_it", lambda python, entry: tried.append(entry["command"]) or 30)
    assert _connect(tmp_path) == 0
    made = str(tmp_path / "env" / "python.exe")
    assert tried == [made] and json.loads(desk.read_text())["mcpServers"]["allwell"]["command"] == made


def test_an_environment_that_is_not_conda_s_does_not_look_for_conda(tmp_path, monkeypatch):
    monkeypatch.setattr(C.sys, "prefix", str(tmp_path))
    monkeypatch.setenv("CONDA_EXE", sys.executable)
    assert C.conda_command() is None


def test_on_windows_the_python_of_an_environment_conda_made_is_found(tmp_path, monkeypatch):
    monkeypatch.setattr(C.installing, "os", type("Windows", (), {"name": "nt"}))
    assert C.python_in(tmp_path) == tmp_path / "Scripts/python.exe"
    (tmp_path / "python.exe").write_text("")
    assert C.python_in(tmp_path) == tmp_path / "python.exe"


def test_where_a_newer_python_cannot_be_fetched_it_says_what_to_install(tmp_path, monkeypatch):
    def fails(command):
        raise C.CannotConnect(ran[-1][1])

    ran = _only_an_old_python(monkeypatch, fails)
    with pytest.raises(C.CannotConnect, match="3.11 or newer.*python.org"):
        C.make_environment(tmp_path / "agent-env", lambda _text: None)


def test_a_folder_that_is_something_else_is_not_made_into_an_environment(tmp_path):
    (tmp_path / "notes.txt").write_text("mine")
    with pytest.raises(C.CannotConnect, match="Delete it, or give another place"):
        C.make_environment(tmp_path, lambda _text: None)
    assert [p.name for p in tmp_path.iterdir()] == ["notes.txt"]


def test_claude_code_is_given_the_same_entry(tmp_path, monkeypatch):
    ran = []
    monkeypatch.setattr(C.shutil, "which", lambda name: name)
    monkeypatch.setattr(C.subprocess, "run", lambda command, **_: ran.append(command) or C.subprocess.CompletedProcess(command, 1))
    monkeypatch.setattr(C, "_run", lambda command, _otherwise: ran.append(command) or "")
    C.write_claude_code({"command": "py", "args": ["-m"], "env": {}}, lambda _text: None)
    assert ran[-1][:6] == ["claude", "mcp", "add-json", "--scope", "user", "allwell"]
    assert json.loads(ran[-1][6]) == {"type": "stdio", "command": "py", "args": ["-m"], "env": {}}


@pytest.mark.timeout(300)
def test_the_real_server_starts_from_the_entry(tmp_path):
    python = os.environ.get("ALLWELL_AGENT_PYTHON")
    if not python:
        pytest.skip("needs ALLWELL_AGENT_PYTHON, a Python made from requirements-agent.txt")
    assert C.try_it(Path(python), C.entry_for(Path(python), sys.executable, [tmp_path])) > 10
    broken = C.entry_for(Path(python), "/no/such/python", [tmp_path])
    assert C.try_it(Path(python), broken) == 2, "what is missing, and installing it"


@pytest.mark.parametrize("opened, code", [(True, 0), (False, 1)])
def test_the_check_opens_a_dataset_as_claude_would_and_keeps_what_was_said(desk, tmp_path, monkeypatch, capsys, opened, code):
    assert _connect(tmp_path) == 0
    python = C.python_in(tmp_path / "env")
    python.parent.mkdir(parents=True)
    python.write_text("")
    asked = []
    said = "Windows fatal exception: access violation\nIt stopped (exit code 3221225477)"
    monkeypatch.setattr(C, "gui_state_dir", lambda: tmp_path)
    monkeypatch.setattr(C, "try_dataset", lambda python, entry, folder: asked.append(folder) or (opened, said))
    monkeypatch.setattr(C, "log_files", lambda: [])
    assert C.main(["--check", "--dataset", str(tmp_path / "plate")]) == code
    told = capsys.readouterr().out
    assert asked == [str(tmp_path / "plate")] and (tmp_path / "open-check.txt").read_text() == said
    assert ("OK: it opened" in told, "access violation" in told) == (opened, not opened)


def test_a_try_that_dies_is_a_failure_with_its_stack(monkeypatch):
    entry = {"args": ["--app-python", sys.executable, "--allow", "x"]}
    monkeypatch.setattr(C.subprocess, "run", lambda *a, **k: C.subprocess.CompletedProcess(a, 7, "", "Fatal Python error"))
    assert C.try_dataset(C.Path("python"), entry, "plate") == (False, "Fatal Python error\nThe try ended with code 7.")


@pytest.mark.parametrize("found, said, whole", [
    ({"python": "3.10.1", "missing": ["pandas"], "parts": ["openpyxl"]}, "cannot start without pandas", False),
    ({"python": "3.10.1", "missing": [], "parts": ["openpyxl"]}, "Not installed: openpyxl, for plate maps in Excel files", True),
    (None, "does not run", False),
])
def test_what_all_well_s_python_lacks_is_said_when_it_is_connected(desk, tmp_path, monkeypatch, capsys, found, said, whole):
    """The server starts without them, and the first person to try it learned of a missing one from a crash in Claude."""
    monkeypatch.setattr(C.installing, "look", lambda python: found)
    assert _connect(tmp_path) == 0
    out = capsys.readouterr().out
    assert said in out and ("It works: 30 tools" in out) is whole
    assert ("pip install -r" in out) is (found is not None)


def test_the_check_names_what_all_well_s_python_lacks(desk, tmp_path, monkeypatch, capsys):
    assert _connect(tmp_path) == 0
    entry = json.loads(desk.read_text())
    entry["mcpServers"]["allwell"]["command"] = sys.executable
    desk.write_text(json.dumps(entry))
    capsys.readouterr()
    monkeypatch.setattr(C, "log_files", lambda: [])
    monkeypatch.setattr(C.installing, "look", lambda python: {"python": "3.10.1", "missing": [], "parts": ["pyarrow"]})
    assert C.main(["--check"]) == 0
    assert "Not installed: pyarrow, for tracking" in capsys.readouterr().out


# ── what the app's MCP window shows and changes ─────────────────────────────

def test_the_standing_says_what_is_connected_and_what_keeps_it_from_working(desk, tmp_path):
    assert C.standing() == C.Standing()
    assert _connect(tmp_path) == 0
    found = C.standing()
    assert found.files == (desk,) and found.folders == (str(tmp_path / "plates"),)
    assert [p for p in found.problems if "plates" in p] == []
    (tmp_path / "plates").rmdir()
    held = json.loads(desk.read_text())
    held["mcpServers"]["allwell"]["env"]["PYTHONPATH"] = str(tmp_path / "another copy")
    _write(desk, json.dumps(held))
    said = "\n".join(C.standing().problems)
    assert f"{tmp_path / 'plates'} is not there any more" in said and f"in {tmp_path / 'another copy'}" in said


@pytest.mark.parametrize("text, says", [
    ("{", "is not valid JSON"),
    ('{"mcpServers": {"allwell": {"command": "x"}}}', "not written as it should be"),
    ('{"mcpServers": {"allwell": 3}}', "not written as it should be")])
def test_settings_that_make_no_sense_are_a_problem_and_no_crash(desk, tmp_path, text, says):
    _write(desk, text)
    assert says in C.standing().problems[0]
    (tmp_path / "plates").mkdir(exist_ok=True)
    with pytest.raises(C.CannotConnect, match=says):
        C.allow_only([str(tmp_path / "plates")])
    assert desk.read_text() == text


def test_the_folders_change_and_nothing_else_does(desk, tmp_path):
    with pytest.raises(C.CannotConnect, match="not connected"):
        C.allow_only([str(tmp_path / "plates")])
    assert _connect(tmp_path) == 0
    held = json.loads(desk.read_text())
    held["mcpServers"]["allwell"]["args"].insert(0, "-X")
    _write(desk, json.dumps(held))
    (tmp_path / "more").mkdir()
    C.allow_only([str(tmp_path / "more"), str(tmp_path / "plates")])
    held["mcpServers"]["allwell"]["args"].insert(-1, str(tmp_path / "more"))
    assert json.loads(desk.read_text()) == held
    for names, says in (([], "At least one"), ([str(tmp_path / "none")], "is not a folder")):
        with pytest.raises(C.CannotConnect, match=says):
            C.allow_only(names)
    assert json.loads(desk.read_text()) == held


def test_connecting_from_the_app_never_asks_in_a_terminal(desk, tmp_path, monkeypatch):
    monkeypatch.setattr(C, "wait_until_closed", lambda *_: pytest.fail("asked in a terminal"))
    waited = []
    args = C.arguments(["--allow", str(tmp_path / "plates"), "--env", str(tmp_path / "env")])
    C.connect(args, lambda _line: None, wait=lambda _tell: waited.append(desk.exists()))
    assert waited == [False] and C.standing().files == (desk,)


def test_two_settings_files_that_allow_different_folders_are_a_problem(desk, tmp_path, monkeypatch):
    other = tmp_path / "Packaged" / C.FILE
    monkeypatch.setattr(C, "settings_files", lambda: [desk, other])
    assert _connect(tmp_path) == 0
    assert not any("other folders" in problem for problem in C.standing().problems)
    held = json.loads(other.read_text())
    held["mcpServers"]["allwell"]["args"][-1] = str(tmp_path)
    _write(other, json.dumps(held))
    found = C.standing()
    assert found.folders == (str(tmp_path / "plates"),) and any(f"{other} allows other folders than {desk}" in p for p in found.problems)


def test_the_command_without_the_certificate_check_is_one_the_script_takes(tmp_path):
    import shlex

    python, script, *given = shlex.split(C.unchecked_command([str(tmp_path / "my plates"), "/b"]))
    assert python == "python" and Path(script).is_file()
    args = C.arguments(given)
    assert args.allow == [str(tmp_path / "my plates"), "/b"] and args.skip_certificate_check
    assert "your data folder" in C.unchecked_command([])
