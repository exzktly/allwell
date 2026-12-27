"""The MCP server's halves that need no ``mcp``: its flags, the folders it allows, the manual, what it may import, and that
the package's docstring names its modules."""

from __future__ import annotations

import ast
import os
import subprocess
import sys

import pytest

from agent.mcp_server import installed, manual
from agent.mcp_server.__main__ import read_config
from agent.mcp_server.paths import Allowed
from agent.mcp_server.supervisor import worker_command
from agent.protocol import Refused
from tests._installed_app import installed_app
from tests._repo_scan import REPO_ROOT, parse_source

SERVER = REPO_ROOT / "agent" / "mcp_server"


# ── the allowed folders ─────────────────────────────────────────────────────

@pytest.fixture
def plates(tmp_path):
    """Two allowed folders, one that is not, and links between them."""
    for name in ("one/plate", "two/plate", "one-more/plate", "outside/plate"):
        (tmp_path / name).mkdir(parents=True)
    (tmp_path / "one" / "leaves").symlink_to(tmp_path / "outside" / "plate")
    (tmp_path / "one" / "crosses").symlink_to(tmp_path / "two" / "plate")
    (tmp_path / "outside" / "enters").symlink_to(tmp_path / "one" / "plate")
    (tmp_path / "one" / "loop").symlink_to(tmp_path / "one" / "loop")
    return tmp_path


def allowed_of(root) -> Allowed:
    return Allowed([str(root / "one"), str(root / "two")])


@pytest.mark.parametrize("given, means", [
    ("one", "one"), ("one/plate", "one/plate"), ("two/plate", "two/plate"), ("one/../two/plate", "two/plate"),
    ("one/crosses", "two/plate"), ("outside/enters", "one/plate"),
])
def test_a_path_inside_is_resolved_before_it_is_passed_on(plates, given, means):
    assert allowed_of(plates).check(f"{plates}/{given}") == str((plates / means).resolve())


@pytest.mark.parametrize("given", ["outside/plate", "one/leaves", "one/../outside/plate", "one-more/plate", "",
                                   "outside/never-existed"])
def test_a_path_outside_is_refused_naming_the_allowed_folders(plates, given):
    """``one-more`` starts with the name of an allowed folder and is not in it. What does not exist outside is refused
    in the same words as what does, so the answer tells nothing about the rest of the disk."""
    with pytest.raises(Refused) as caught:
        allowed_of(plates).check(f"{plates}/{given}")
    assert str(caught.value).startswith(
        f"{plates}/{given} is outside the folders this server may use: {plates.resolve()}/one, {plates.resolve()}/two.")


@pytest.mark.parametrize("given, said", [
    ("one/never-existed", "does not exist"), ("one/loop", "not a usable path"), ("one/a\0b", "not a usable path"),
])
def test_a_path_that_cannot_be_opened_is_refused(plates, given, said):
    with pytest.raises(Refused, match=said):
        allowed_of(plates).check(f"{plates}/{given}")


def test_a_relative_path_is_refused_even_from_inside(plates, monkeypatch):
    monkeypatch.chdir(plates / "one")
    with pytest.raises(Refused, match="'plate' is not an absolute path"):
        allowed_of(plates).check("plate")


# ── somewhere to write ──────────────────────────────────────────────────────

def test_a_folder_that_does_not_exist_yet_is_answered_where_it_would_be(plates):
    allowed = allowed_of(plates)
    root = plates.resolve()
    (plates / "two" / "real").mkdir()
    (plates / "one" / "into-two").symlink_to(plates / "two" / "real")
    assert allowed.check_new(f"{plates}/one/new/plate") == str(root / "one/new/plate")
    assert allowed.check_new(f"{plates}/one/into-two/plate") == str(root / "two/real/plate")
    with pytest.raises(Refused, match="does not exist"):
        allowed.check(f"{plates}/one/new/plate")


def test_a_link_does_not_lead_a_new_folder_outside(plates, tmp_path):
    outside = tmp_path / "outside"
    (outside / "sub").mkdir(parents=True)
    (plates / "one" / "out").symlink_to(outside / "sub")
    (plates / "one" / "to-nothing").symlink_to(outside / "not-there-yet")
    for given in ("out/plate", "out", "to-nothing", "to-nothing/plate", "out/../plate", "../elsewhere", "new/../../x"):
        with pytest.raises(Refused, match="is outside the folders this server may use"):
            allowed_of(plates).check_new(f"{plates}/one/{given}")
    with pytest.raises(Refused, match="not an absolute path"):
        allowed_of(plates).check_new("plate")


# ── the flags ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize("allow, said", [
    ([], "--allow"), (["--allow", ""], "'' is not an absolute path"), (["--allow", "plates"], "not an absolute path"),
    (["--allow", "/no/such/folder"], "/no/such/folder is not a folder that exists"),
])
def test_without_a_usable_allowed_folder_the_server_does_not_start(allow, said, capsys):
    with pytest.raises(SystemExit) as caught:
        read_config(["--app-python", sys.executable, *allow])
    assert caught.value.code == 2
    out = capsys.readouterr()
    assert said in out.err and out.out == ""


def test_the_flags_are_read(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    # A virtual environment's python is a link; following it would leave the environment.
    python = tmp_path / "python"
    python.symlink_to(sys.executable)
    config = read_config(["--app-python", str(python), "--allow", str(tmp_path / "a"), "--allow", str(tmp_path / "b"),
                          "--log-dir", str(tmp_path / "new" / "logs")])
    assert config.allowed.folders == [(tmp_path / "a").resolve(), (tmp_path / "b").resolve()]
    assert config.log_path == (tmp_path / "new" / "logs").resolve() / "worker.log" and config.log_path.is_file()
    assert config.command == worker_command(str(python)) == [str(python), str(REPO_ROOT / "allwell_agent.py")]
    assert read_config(["--app-python", str(python), "--app", "${user_config.app}", "--allow", str(tmp_path / "a"),
                        str(tmp_path / "b")]).allowed.folders == config.allowed.folders, "one flag, several folders"


# ── the installed app ───────────────────────────────────────────────────────

def _refused(capsys, *flags) -> str:
    with pytest.raises(SystemExit) as caught:
        read_config([*flags])
    out = capsys.readouterr()
    assert caught.value.code == 2 and out.out == ""
    return " ".join(out.err.split("error: ", 1)[1].split())


def test_the_app_is_taken_as_a_person_would_point_at_it(tmp_path):
    windows = installed_app(tmp_path / "AllWell-1.2.3", "1.2.3", program="AllWell.exe")
    mac = installed_app(tmp_path / "AllWell.app", "1.2.4", contents="Contents/Resources", program="Contents/MacOS/AllWell")
    linked = tmp_path / "allwell"
    linked.symlink_to(mac)
    for given, program in ((windows, windows), (windows.parent, windows), (tmp_path / "AllWell.app", mac), (mac, mac),
                           (linked, mac)):
        config = read_config(["--app", str(given), "--app-python", "", "--allow", str(tmp_path)])
        assert config.command == [str(program), "--run-agent-worker"], given
        assert config.hello_limit_s == installed.HELLO_LIMIT_S


@pytest.mark.parametrize("given", ["nowhere", "folder", "folder/program"])
def test_what_is_no_all_well_is_not_started(tmp_path, capsys, given):
    (tmp_path / "folder").mkdir()
    (tmp_path / "folder" / "program").write_text("#!/bin/sh\n")
    (tmp_path / "folder" / "program").chmod(0o755)
    (tmp_path / "folder" / "version.py").write_text("version = 3\n")
    said = _refused(capsys, "--app", str(tmp_path / given), "--allow", str(tmp_path))
    assert said.startswith(f"{tmp_path / given} is not an installed All-Well. Choose AllWell.app on a Mac")


def test_an_app_that_may_not_be_run_is_not_started(tmp_path, capsys):
    installed_app(tmp_path / "AllWell-1.2.3").chmod(0o644)
    assert "is not an installed All-Well" in _refused(capsys, "--app", str(tmp_path / "AllWell-1.2.3"), "--allow",
                                                      str(tmp_path))


def test_an_app_from_before_the_worker_is_not_started_because_it_would_open_its_window(tmp_path, capsys):
    old = installed_app(tmp_path / "AllWell-1.0.0", "1.0.0", worker=False)
    said = _refused(capsys, "--app", str(old), "--allow", str(tmp_path))
    assert said.startswith(f"All-Well 1.0.0 at {old} is too old to work for an AI agent. Install the newest All-Well")


def test_the_app_and_a_python_are_not_both_given(tmp_path, capsys):
    assert "not both" in _refused(capsys, "--app", "/x", "--app-python", sys.executable, "--allow", str(tmp_path))


def test_the_best_of_the_apps_found_is_used_and_named(tmp_path, monkeypatch, capsys):
    """Every wrong rule picks another: the newest cannot work, the next is reduced, and 9 sorts after 10 as text."""
    places = [tmp_path / "missing", tmp_path / "one", tmp_path / "two"]
    installed_app(places[1] / "AllWell-12.0.0", "12.0.0", worker=False)
    installed_app(places[1] / "AllWell-11.0.0-thin", "11.0.0", profile="thin")
    installed_app(places[1] / "AllWell-9.0.0", "9.0.0")
    best = installed_app(places[2] / "AllWell-10.0.0" / "AllWell-10.0.0", "10.0.0")       # as Windows unpacks a zip
    installed_app(places[2] / "Other", "13.0.0")
    (places[2] / "allwell-notes.txt").write_text("")
    monkeypatch.setattr(installed, "usual_places", lambda: places)
    for flags in ([], ["--app", ""], ["--app", "${user_config.app}"]):
        assert read_config([*flags, "--allow", str(tmp_path)]).command[0] == str(best), flags
        out = capsys.readouterr()
        assert out.out == "" and f"found All-Well 10.0.0 at {best}. Also there: All-Well 9.0.0 at " in out.err
        assert "All-Well 11.0.0 (thin) at" in out.err and "13.0.0" not in out.err


def test_with_no_app_to_be_found_the_places_and_what_to_do_are_named(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(installed, "usual_places", lambda: [tmp_path / "Applications", tmp_path / "opt"])
    config = read_config(["--allow", str(tmp_path)])
    said = config.problem
    assert config.command == []
    assert f"no installed All-Well was found in {tmp_path}/Applications, {tmp_path}/opt." in said
    assert "name it with --app" in said and "install it first" in said


def test_the_usual_places_of_each_system(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    assert [str(p) for p in installed.usual_places("darwin", {})] == ["/Applications", f"{tmp_path}/Applications"]
    windows = {"LOCALAPPDATA": "/L", "ProgramFiles": "/P", "ProgramFiles(x86)": "/P86"}
    assert [str(p) for p in installed.usual_places("win32", windows)] == ["/L/Programs", "/P", "/P86", str(tmp_path)]
    assert installed.usual_places("win32", {}) == [tmp_path]
    assert str(installed.usual_places("linux", {})[0]) == "/opt"


def test_a_python_that_cannot_be_run_is_what_the_server_then_says(tmp_path):
    config = read_config(["--app-python", str(tmp_path / "python"), "--allow", str(tmp_path)])
    assert config.command == [] and "is not a program that can be run" in config.problem


def test_a_log_folder_that_cannot_be_made_is_refused(tmp_path, capsys):
    (tmp_path / "file").write_text("")
    with pytest.raises(SystemExit):
        read_config(["--app-python", sys.executable, "--allow", str(tmp_path), "--log-dir", str(tmp_path / "file" / "x")])
    assert "--log-dir" in capsys.readouterr().err


# ── the manual ──────────────────────────────────────────────────────────────

def test_the_manual_is_cut_at_its_headings():
    parts = manual.sections("before\n# All-Well\nintro\n## Bar Plots\nbars\n```\n# a comment\n```\nmore\n"
                            "### Bar Plots\nagain\n")
    assert [(p.slug, p.level, p.text) for p in parts] == [
        ("all-well", 1, "# All-Well\nintro\n"),
        ("bar-plots", 2, "## Bar Plots\nbars\n```\n# a comment\n```\nmore\n"),
        ("bar-plots-2", 3, "### Bar Plots\nagain\n")]
    assert "\n  - Bar Plots: allwell://manual/bar-plots\n    - Bar Plots: allwell://manual/bar-plots-2\n" in (
        manual.contents(parts))
    assert manual.section(parts, "bar-plots-2") == "### Bar Plots\nagain\n"
    with pytest.raises(Refused, match="no section 'nope'"):
        manual.section(parts, "nope")


def test_the_real_manual_is_offered_whole_and_in_pieces():
    text = manual.MANUAL.read_text(encoding="utf-8")
    parts = manual.sections(text)
    assert "".join("".join(p.text.split()) for p in parts) == "".join(text.split()), "text was lost in the cutting"
    assert len({p.slug for p in parts}) == len(parts) > 100
    assert len(manual.contents(parts)) < 30_000


# ── every module of the server is in the package's table ──

def modules_not_as_the_table_says(package) -> tuple[list[str], list[str]]:
    """*package*'s modules and subpackages that the table of its docstring leaves out, and the names it has that are none."""
    doc = ast.get_docstring(parse_source(package / "__init__.py")) or ""
    named, rules = set(), 0
    for line in doc.splitlines():
        if line.startswith("==="):
            rules += 1
        elif rules == 1 and line.startswith("``"):
            named.add(line.split("``")[1])
    there = {path.stem for path in package.glob("*.py")} - {"__init__"}
    there |= {path.parent.name for path in package.glob("*/__init__.py")}
    return sorted(there - named), sorted(named - there)


def test_the_package_names_every_module():
    """A module left out of the table of ``agent/mcp_server/__init__.py`` is one a reader does not know is there."""
    missing, unknown = modules_not_as_the_table_says(SERVER)
    assert not missing and not unknown, (
        f"the table in agent/mcp_server/__init__.py: add a line for {missing}; {unknown} is in it and does not exist")


# ── what the server may import ──────────────────────────────────────────────

def _imports(path) -> set[str]:
    out = set()
    for node in ast.walk(parse_source(path)):
        if isinstance(node, ast.Import):
            out |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            assert not node.level, f"{path.name}: write imports in full"
            out |= {f"{node.module}.{a.name}" for a in node.names}
    return out


def test_the_server_imports_only_what_its_environment_has():
    """Anything else of All-Well's needs packages that cannot be installed beside ``mcp``."""
    files = sorted(SERVER.rglob("*.py"))
    assert len(files) >= 6 and SERVER / "tools" / "reading.py" in files
    for path in files:
        third_party = ({"mcp", "pydantic"} if path == SERVER / "server.py" or path.parent == SERVER / "tools"
                       else {"pydantic"} if path == SERVER / "schemas.py" else set())
        # Of the source, and asked for only where there is one: its folder for the person's files, whose a process
        # id is, and a wait that ends on Windows too.
        source = {"util.state_dir", "util.process_identity", "util.bounded_run"} if path.name == "installing.py" else set()
        for name in _imports(path):
            if any(name.startswith(module) for module in source):
                continue
            top = name.split(".")[0]
            ours = name.startswith(("agent.protocol", "agent.mcp_server"))
            assert ours or top in sys.stdlib_module_names | third_party, (
                f"{path.relative_to(SERVER).as_posix()} imports {name}")


def test_the_flags_are_answered_in_an_environment_with_nothing_installed():
    """``-I -S`` hides every installed package, so an import added at the top of a module shows here."""
    code = (f"import sys; sys.path.insert(0, {str(REPO_ROOT)!r}); from agent.mcp_server.__main__ import main; "
            "main(['--help'])")
    ran = subprocess.run([sys.executable, "-I", "-S", "-c", code], capture_output=True, text=True, timeout=60,
                         env={**os.environ, "COLUMNS": "200"})
    assert ran.returncode == 0, ran.stderr
    assert "--app-python" in ran.stdout and "--allow" in ran.stdout
    assert "writes there only what you approve" in " ".join(ran.stdout.split())
    assert "changes none of their files" not in ran.stdout


def test_the_environment_the_server_needs_is_pinned():
    lines = [line for line in (REPO_ROOT / "requirements-agent.txt").read_text().splitlines()
             if line and not line.startswith("#")]
    assert lines[0].startswith("mcp==") and lines[1].startswith("pydantic")
