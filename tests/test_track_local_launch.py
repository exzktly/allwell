"""The tracking step's launcher on this computer: a clean environment, the frozen app's code folder, and the words.

An *app run* is one with ``ALLWELL_PARENT_PID`` set (``pipeline.suspend.PARENT_ENV``): the app started the pipeline here.
The step is the same stub ``tests/test_track_launch.py`` uses, which reports the environment it was given.
"""

from __future__ import annotations

import ast
import json
import logging
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import pipeline.tracking_launch as tl
from services.pipeline_runner import _tracking_events
from tests._repo_scan import PACKAGE_ROOTS, parse_source
from tests.test_track_launch import REPO, launch, make_stub

APP = "ALLWELL_PARENT_PID"


@pytest.fixture(autouse=True)
def _a_node_local_folder_of_its_own(tmp_path, monkeypatch):
    monkeypatch.setattr(tl, "_node_local_folder", lambda: tmp_path / "node-local")
    (tmp_path / "node-local").mkdir()


@pytest.fixture(autouse=True)
def _a_fresh_unavailable_warning(monkeypatch):
    monkeypatch.setattr(tl, "_warned_unavailable", False)


@pytest.fixture(autouse=True)
def _not_an_app_run_unless_a_test_says_so(monkeypatch):
    monkeypatch.delenv(APP, raising=False)


def _report_of_a_launch(tmp_path: Path) -> dict:
    report = tmp_path / "report.json"
    stub = make_stub(tmp_path, report=str(report))
    assert launch(tmp_path, stub) == "tracked"
    return json.loads(report.read_text())


def test_an_app_run_gives_the_step_a_clean_environment_and_keeps_its_threads(tmp_path, monkeypatch):
    for name, value in {APP: "4321", "QT_QPA_PLATFORM": "offscreen", "PYTHONPATH": "/x", "OMP_NUM_THREADS": "3",
                        "ALLWELL_TRACK_WEIGHTS": "/w"}.items():
        monkeypatch.setenv(name, value)
    env = _report_of_a_launch(tmp_path)["env"]
    assert [k for k in env if k.startswith("QT_")] == []
    assert env["PYTHONPATH"] == str(tl.CODE_DIR)
    assert env["OMP_NUM_THREADS"] == "3" and env["ALLWELL_TRACK_WEIGHTS"] == "/w"
    assert env["PYTHONDONTWRITEBYTECODE"] == "1" and env["PYTHONNOUSERSITE"] == "1"
    assert env["PYTHONUNBUFFERED"] == "1"
    assert env[APP] == "4321"                                  # kept, not replaced
    assert env[tl.PARENT_PID_ENV] == str(os.getpid())


def test_an_app_run_asked_for_by_name_names_this_process_as_the_app(tmp_path):
    env = tl.step_environ({"PATH": "/p"}, app_run=True)
    assert env[APP] == str(os.getpid()) and env["PYTHONPATH"] == str(tl.CODE_DIR)


def test_an_empty_environment_given_by_name_is_not_replaced_by_this_process_s(monkeypatch):
    monkeypatch.setenv(APP, "4321")
    env = tl.step_environ({})
    assert APP not in env and "PATH" not in env


def test_a_host_run_s_environment_is_untouched(tmp_path, monkeypatch):
    monkeypatch.setenv("LD_LIBRARY_PATH", "/cluster/lib")
    monkeypatch.setenv("PYTHONPATH", "/x")
    monkeypatch.delenv("PYTHONNOUSERSITE", raising=False)
    env = _report_of_a_launch(tmp_path)["env"]
    assert env["LD_LIBRARY_PATH"] == "/cluster/lib"
    assert env["PYTHONPATH"] == str(tl.CODE_DIR) + os.pathsep + "/x"
    assert "PYTHONNOUSERSITE" not in env and APP not in env


def _frozen(tmp_path: Path, monkeypatch) -> Path:
    """A bundle whose ``tracking_code`` holds the packages the step imports (links, as the spec ships copies)."""
    folder = tmp_path / "a bundle" / "tracking_code"
    folder.mkdir(parents=True)
    for package in ("pipeline", "util", "tests"):              # tests: the stub builds its record with them
        (folder / package).symlink_to(REPO / package, target_is_directory=True)
    monkeypatch.setattr(sys, "_MEIPASS", str(folder.parent), raising=False)
    return folder


def test_a_frozen_app_runs_the_step_from_tracking_code(tmp_path, monkeypatch):
    folder = _frozen(tmp_path, monkeypatch)
    assert tl.step_code_dir() == folder
    monkeypatch.setenv(APP, "4321")
    report = _report_of_a_launch(tmp_path)
    assert report["cwd"] == str(folder) and report["pythonpath"] == str(folder)


def test_a_frozen_command_line_run_starts_its_pythonpath_with_tracking_code(tmp_path, monkeypatch):
    folder = _frozen(tmp_path, monkeypatch)
    assert tl.step_environ({"PYTHONPATH": "/x"})["PYTHONPATH"] == str(folder) + os.pathsep + "/x"


def test_a_bundle_without_the_folder_and_a_source_tree_use_the_code_folder(tmp_path, monkeypatch):
    assert tl.step_code_dir() == tl.CODE_DIR
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    assert tl.step_code_dir() == tl.CODE_DIR


def test_the_spec_ships_the_step_s_two_packages_under_tracking_code():
    tree = parse_source(REPO / "_Docs" / "_Installation" / "all_well.spec")
    loops = [n for n in ast.walk(tree) if isinstance(n, ast.For) and isinstance(n.target, ast.Name)
             and n.target.id == "_step_pkg"]
    assert len(loops) == 1
    assert [e.value for e in loops[0].iter.elts] == ["pipeline", "util"]
    (added,) = [n for n in loops[0].body if isinstance(n, ast.AugAssign)]
    assert added.target.id == "sibling_scripts" and added.value.func.id == "_pkg_datas"
    assert ast.unparse(added.value) == ("_pkg_datas(_parent / _step_pkg, f'tracking_code/{_step_pkg}', "
                                        "_excluded_repo_dirs, repo_dir=_step_pkg)")


def test_the_profile_filter_judges_the_second_copy_by_its_path_in_the_repository(tmp_path):
    """The spec's own ``_pkg_datas``: an excluded file stays out of the copy, whatever folder the copy goes to."""
    from scripts.profile_build import path_is_excluded

    tree = parse_source(REPO / "_Docs" / "_Installation" / "all_well.spec")
    (function,) = [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "_pkg_datas"]
    namespace = {"Path": Path, "path_is_excluded": path_is_excluded}
    exec(compile(ast.Module(body=[function], type_ignores=[]), "spec", "exec"), namespace)
    package = tmp_path / "pipeline"
    (package / "__pycache__").mkdir(parents=True)
    for name in ("kept.py", "left_out.py", "__pycache__/kept.pyc"):
        (package / name).write_text("")
    got = namespace["_pkg_datas"](package, "tracking_code/pipeline", ["pipeline/left_out.py"], repo_dir="pipeline")
    assert got == [(str(package / "kept.py"), str(Path("tracking_code/pipeline")))]


@pytest.mark.parametrize("app", [True, False])
def test_each_kind_of_run_names_its_own_setup(tmp_path, monkeypatch, caplog, app):
    if app:
        monkeypatch.setenv(APP, "4321")
        warning = ("Tracking is not available on this computer: wells are measured and not tracked. "
                   "Set it up under Track cells on the Analyze form.")
        reason = "cell tracking is not ready on this computer"
        line = f"Well A1: not tracked ({reason})."
    else:
        warning = ("Tracking is not available on this host: wells are measured and not tracked. "
                   "Run Bootstrap from Analyze, Remotes.")
        reason = "the tracking environment is not ready on this host (run Bootstrap)"
        line = "Well A1: not tracked (the tracking environment is not ready)."
    with caplog.at_level(logging.INFO):
        assert launch(tmp_path, "") == "skipped"
    assert [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING] == [warning]
    assert line in [r.getMessage() for r in caplog.records]
    record = json.loads((tmp_path / "out" / "tracks" / "A1_record.json").read_text())
    assert record["not_tracked"] == {"status": "skipped", "reason": reason}


@pytest.mark.parametrize("app", [True, False])
def test_an_unavailable_step_that_says_nothing_gets_the_fallback_reason(tmp_path, monkeypatch, caplog, app):
    """The step ended with 3 and left its record, but printed nothing."""
    if app:
        monkeypatch.setenv(APP, "4321")
    log = logging.getLogger("test.quiet")
    with caplog.at_level(logging.INFO):
        tl._skip("A1", tmp_path, "", log)
    want = "cell tracking is not ready on this computer" if app else "the tracking environment is not ready"
    assert f"Well A1: not tracked ({want})." in [r.getMessage() for r in caplog.records]


def test_a_silent_failure_still_says_why(tmp_path, caplog):
    with caplog.at_level(logging.INFO):
        assert launch(tmp_path, make_stub(tmp_path, quiet=True, exit=4)) == "failed"
    assert "Well A1: tracking failed (exit code 4). Measurements are complete." in \
        [r.getMessage() for r in caplog.records]
    record = json.loads((tmp_path / "out" / "tracks" / "A1_record.json").read_text())
    assert record["not_tracked"]["reason"] == "exit code 4"


def test_a_failure_with_several_lines_in_its_reason_logs_the_first(tmp_path, caplog):
    log = logging.getLogger("test.first")
    with caplog.at_level(logging.WARNING):
        tl._fail("A1", tmp_path, "boom\nTraceback", "", log)
    assert caplog.records[-1].getMessage() == "Well A1: tracking failed (boom). Measurements are complete."


def test_the_local_lines_still_parse(tmp_path, monkeypatch, caplog):
    monkeypatch.setenv(APP, "4321")
    with caplog.at_level(logging.INFO):
        assert launch(tmp_path, "", well="A1") == "skipped"
        assert launch(tmp_path, make_stub(tmp_path, quiet=True, exit=4), well="B2") == "failed"
    events = [e for r in caplog.records for e in _tracking_events(r.getMessage())]
    assert events == [("well_not_tracked", ("A1", "cell tracking is not ready on this computer")),
                      ("well_not_tracked", ("B2", "exit code 4"))]


def test_a_conda_python_on_windows_gets_its_library_folders(tmp_path, monkeypatch):
    monkeypatch.setattr(tl, "_IS_WINDOWS", True)
    env_dir = tmp_path / "an env"
    (env_dir / "conda-meta").mkdir(parents=True)
    python, folder = str(env_dir / "python.exe"), str(env_dir)
    got = tl.step_environ({"PATH": r"C:\Windows"}, python=python, app_run=True)["PATH"]
    assert got == ";".join([folder, folder + "\\Library\\bin", folder + "\\Scripts", r"C:\Windows"])
    assert tl.step_environ({}, python=python, app_run=True)["PATH"].split(";") == [
        folder, folder + "\\Library\\bin", folder + "\\Scripts"]
    # Not an app run, no interpreter named, and an environment that is not conda's: PATH is left alone.
    assert tl.step_environ({"PATH": "p"}, python=python, app_run=False)["PATH"] == "p"
    assert tl.step_environ({"PATH": "p"}, app_run=True)["PATH"] == "p"
    assert tl.step_environ({"PATH": "p"}, python=str(tmp_path / "python.exe"), app_run=True)["PATH"] == "p"
    monkeypatch.setattr(tl, "_IS_WINDOWS", False)
    assert tl.step_environ({"PATH": "p"}, python=python, app_run=True)["PATH"] == "p"


def test_the_step_is_started_with_no_window_of_its_own(tmp_path, monkeypatch):
    """``no_window_kwargs()`` reaches ``Popen`` (a flag of 0 is what POSIX accepts)."""
    import util.foreign_python as foreign

    monkeypatch.setattr(foreign, "no_window_kwargs", lambda: {"creationflags": 0})
    seen = []
    real = subprocess.Popen

    def spy(argv, **kwargs):
        seen.append(kwargs)
        return real(argv, **kwargs)

    monkeypatch.setattr(subprocess, "Popen", spy)
    assert launch(tmp_path, make_stub(tmp_path)) == "tracked"
    assert [k.get("creationflags") for k in seen] == [0]


def test_an_interpreter_that_cannot_start_is_not_named_in_the_record(tmp_path, caplog):
    python = tmp_path / "private folder" / "python"
    python.parent.mkdir()
    python.write_text("not executable")
    python.chmod(0o644)
    with caplog.at_level(logging.INFO):
        assert launch(tmp_path, python) == "failed"
    record = (tmp_path / "out" / "tracks" / "A1_record.json").read_text()
    assert "private folder" not in record
    assert json.loads(record)["not_tracked"]["reason"] == "Permission denied"
    assert "Well A1: tracking failed (Permission denied). Measurements are complete." in \
        [r.getMessage() for r in caplog.records]


def test_an_interpreter_that_cannot_be_looked_at_is_not_named_in_the_record(tmp_path, monkeypatch):
    """The other way an ``OSError`` can name it: ``is_file`` itself fails."""
    python = str(tmp_path / "private folder" / "python")

    def refuse(self):
        raise PermissionError(13, "Permission denied", str(self))

    monkeypatch.setattr(Path, "is_file", refuse)
    assert tl.track_finished_well(well="A1", in_zip=tmp_path / "i", out_zip=tmp_path / "o", output_dir=tmp_path / "out",
                                  options={"python": python}, log=logging.getLogger("test.look")) == "failed"
    monkeypatch.undo()
    record = json.loads((tmp_path / "out" / "tracks" / "A1_record.json").read_text())
    assert record["not_tracked"]["reason"] == "PermissionError: Permission denied"


def test_an_error_that_names_something_else_keeps_its_text():
    exc = FileNotFoundError(2, "No such file or directory", "/elsewhere")
    assert tl._exception_text(exc, "/env/python") == str(exc)
    assert tl._exception_text(ValueError("bad"), "/env/python") == "bad"


def test_the_shipped_copy_runs_on_its_own(tmp_path):
    """``pipeline`` and ``util`` alone are all the step needs: nothing else is beside them in the frozen app."""
    for package in ("pipeline", "util"):
        shutil.copytree(REPO / package, tmp_path / package, ignore=shutil.ignore_patterns("__pycache__"))
    env = {**os.environ, "PYTHONPATH": str(tmp_path), "PYTHONDONTWRITEBYTECODE": "1"}
    done = subprocess.run([sys.executable, "-m", "pipeline.tracking_check"], cwd=tmp_path, env=env,
                          capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    # `weights` is empty when `pipeline.tracking` could not be imported from the copy.
    assert sorted(json.loads(done.stdout.splitlines()[-1])["weights"]) == ["ctc", "general_2d"]


def test_the_step_imports_nothing_that_is_not_shipped_beside_it():
    """Every import the step or the check can reach, lazy ones too, is in ``pipeline`` or ``util``.

    ``version`` is the one exception: ``pipeline.run_report.current_build`` answers ``""`` where it cannot import it.
    """
    first_party = {*PACKAGE_ROOTS, *(p.stem for p in REPO.glob("*.py"))}
    seen, todo, outside = set(), ["pipeline.tracking", "pipeline.tracking_check"], set()
    while todo:
        module = todo.pop()
        if module in seen:
            continue
        seen.add(module)
        path = REPO.joinpath(*module.split("."))
        path = path.with_suffix(".py") if path.with_suffix(".py").is_file() else path / "__init__.py"
        if not path.is_file():
            continue                                    # a name imported from a module, not a module
        for node in ast.walk(parse_source(path)):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
                names = [node.module] + [f"{node.module}.{a.name}" for a in node.names]
            for name in names:
                top = name.split(".")[0]
                if top in ("pipeline", "util"):
                    todo.append(name)
                elif top in first_party:
                    outside.add(top)
    assert "pipeline.io" in seen                        # the walk follows the step's lazy imports
    assert outside == {"version"}


# ── the environment's folder stays out of an app run's record and log ────────

def _traceback_stub(env: Path, lines: list[str]) -> Path:
    """``<env>/bin/python``: a step that prints *lines* and dies."""
    python = env / "bin" / "python"
    python.parent.mkdir(parents=True)
    python.write_text(f"#!{sys.executable}\nimport sys\nfor line in {lines!r}:\n    print(line, flush=True)\n"
                      "sys.exit(1)\n")
    python.chmod(0o755)
    return python


def _traceback_lines(env: Path) -> list[str]:
    return ["Well A1: tracking field 1 of 2",
            "Traceback (most recent call last):",
            f'  File "{env}/lib/python3.10/site-packages/torch/nn.py", line 7, in forward',
            "x" * (tl.LINE_CHARS - 10) + f" {env}/lib/a.so",                    # the cut falls inside the folder
            f"beside it: {env}-old/lib/b.py and /mnt{env}/c.py",
            f"OSError: nothing to load in {env}."]


def _hidden_lines(env: Path) -> list[str]:
    return ["Well A1: tracking field 1 of 2",
            "Traceback (most recent call last):",
            '  File "<tracking environment>/lib/python3.10/site-packages/torch/nn.py", line 7, in forward',
            "x" * (tl.LINE_CHARS - 10) + " <tracking environment>/lib/a.so",
            f"beside it: {env}-old/lib/b.py and /mnt{env}/c.py",
            "OSError: nothing to load in <tracking environment>."]


def _failed(tmp_path: Path, python, caplog) -> tuple[str, list[str]]:
    with caplog.at_level(logging.INFO, logger="test.launch"):
        assert launch(tmp_path, python) == "failed"
    record = json.loads((tmp_path / "out" / "tracks" / "A1_record.json").read_text())
    return record["not_tracked"]["reason"], [r.getMessage() for r in caplog.records if r.name == "test.launch"]


def test_an_app_run_s_record_and_log_name_no_folder_of_the_tracking_environment(tmp_path, monkeypatch, caplog):
    monkeypatch.setenv(APP, "4321")
    env = tmp_path / "my env (1)"
    reason, logged = _failed(tmp_path, _traceback_stub(env, _traceback_lines(env)), caplog)

    hidden = _hidden_lines(env)
    cut = [line[:tl.LINE_CHARS] for line in hidden]
    assert reason == "exit code 1: " + " | ".join(cut)
    assert logged == [*hidden, f"Well A1: tracking failed ({cut[-1]}). Measurements are complete."]
    assert _tracking_events(logged[0]) == [("stage", "track"), ("well_track", ("A1", 1, 2))]


def test_a_host_run_s_record_and_log_keep_the_paths(tmp_path, caplog):
    env = tmp_path / "my env (1)"
    lines = _traceback_lines(env)
    reason, logged = _failed(tmp_path, _traceback_stub(env, lines), caplog)

    cut = [line[:tl.LINE_CHARS] for line in lines]
    assert reason == "exit code 1: " + " | ".join(cut)
    assert logged == [*lines, f"Well A1: tracking failed ({cut[-1]}). Measurements are complete."]


@pytest.mark.parametrize("where", ["_run_step", "_step_argv"])
def test_an_exception_s_text_names_no_folder_of_the_tracking_environment(tmp_path, monkeypatch, caplog, where):
    """The two other ways text reaches the record: the step not starting, and anything else the launcher raises."""
    monkeypatch.setenv(APP, "4321")
    env = tmp_path / "env"
    python = _traceback_stub(env, [])
    error = OSError(2, "No such file", str(env / "lib" / "x.so")) if where == "_run_step" else \
        RuntimeError(f"cannot read {env}/lib/x.so")

    def _raise(*_a, **_k):
        raise error

    monkeypatch.setattr(tl, where, _raise)
    reason, logged = _failed(tmp_path, python, caplog)

    assert str(env) not in reason and "<tracking environment>/lib/x.so" in reason
    assert not [line for line in logged if str(env) in line]


@pytest.mark.parametrize("python, text, hidden", [
    ("/e/track/bin/python", "/e/track/lib/a.py", "<tracking environment>/lib/a.py"),
    ("/e/track/python", "/e/track/lib/a.py", "<tracking environment>/lib/a.py"),          # not in bin
    ("/usr/bin/python3", "/usr/lib/a.py", "/usr/lib/a.py"),
    ("/usr/local/bin/python", "/usr/local/lib/a.py", "/usr/local/lib/a.py"),
    ("/bin/python", "/lib/a.py", "/lib/a.py"),                                            # the root
    ("/python", "/lib/a.py", "/lib/a.py"),
    ("/home/someone/bin/python", "/home/someone/data/a.py", "/home/someone/data/a.py"),   # the home folder
    ("env/bin/python", "env/lib/a.py", "env/lib/a.py"),                                   # relative
    ("python", "python/a.py", "python/a.py"),
    ("", "/e/a.py", "/e/a.py"),
])
def test_only_the_environment_s_own_folder_is_replaced(monkeypatch, python, text, hidden):
    monkeypatch.setenv(APP, "4321")
    monkeypatch.setenv("HOME", "/home/someone")
    monkeypatch.setattr(tl, "_IS_WINDOWS", False)
    assert tl.environment_hider(python)(text) == hidden


@pytest.mark.parametrize("python, text, hidden", [
    (r"C:\Users\A B\envs\track\python.exe", r"C:\Users\A B\envs\track\Lib\a.py",
     r"<tracking environment>\Lib\a.py"),
    (r"C:\Users\A B\envs\track\python.exe", "c:/users/a b/envs/track/lib/a.py", "<tracking environment>/lib/a.py"),
    ("C:/envs/track/Scripts/python.exe", r"C:\envs\track\Lib\a.py", r"<tracking environment>\Lib\a.py"),
    (r"C:\envs\track\python.exe", r"'C:\\envs\\track\\x.dll'", r"'<tracking environment>\\x.dll'"),
    (r"C:\python.exe", r"C:\Lib\a.py", r"C:\Lib\a.py"),                                   # the drive's root
    (r"C:\Users\someone\python.exe", r"C:\Users\someone\a.py", r"C:\Users\someone\a.py"),   # the home folder
    (r"\\server\share\python.exe", r"\\server\share\Lib\a.py", r"\\server\share\Lib\a.py"),      # a share's root
])
def test_a_windows_folder_is_matched_with_either_slash(monkeypatch, python, text, hidden):
    monkeypatch.setenv(APP, "4321")
    monkeypatch.setenv("HOME", r"C:\Users\someone")
    monkeypatch.setattr(tl, "_IS_WINDOWS", True)
    assert tl.environment_hider(python)(text) == hidden


def test_a_folder_given_beside_the_interpreter_is_replaced_whole_and_shared_ones_are_not(monkeypatch):
    """The step's ``sys.prefix`` and ``sys.base_prefix``: a folder inside another is not left with its tail."""
    monkeypatch.setenv(APP, "4321")
    monkeypatch.setattr(tl, "_IS_WINDOWS", False)
    hide = tl.environment_hider("/e/base/envs/track/bin/python", "/e/base", "/usr", "", "rel/env", "/")
    assert hide("/e/base/envs/track/lib/a.py /e/base/lib/os.py /usr/lib/b.py rel/env/c.py") == \
        "<tracking environment>/lib/a.py <tracking environment>/lib/os.py /usr/lib/b.py rel/env/c.py"


def test_a_linked_interpreter_is_not_followed_to_its_target(tmp_path, monkeypatch):
    """A virtual environment's ``python`` is a link to another installation; its own files are what a traceback names."""
    monkeypatch.setenv(APP, "4321")
    (tmp_path / "base" / "bin").mkdir(parents=True)
    (tmp_path / "base" / "bin" / "python").write_text("")
    (tmp_path / "venv" / "bin").mkdir(parents=True)
    link = tmp_path / "venv" / "bin" / "python"
    link.symlink_to(tmp_path / "base" / "bin" / "python")
    assert tl.environment_hider(str(link))(f"{tmp_path}/venv/lib/a.py") == "<tracking environment>/lib/a.py"
