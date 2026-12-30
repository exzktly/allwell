"""The roster of what the conftest's autouse fixtures touch in the application is the truth about the conftest.

``scripts/lane_needed.py`` runs every lane whole when a change reaches something every test receives. For the hooks
and autouse fixtures of ``tests/conftest.py`` it reads ``tests/_lanes.py::AUTOUSE_SEAMS`` to say when that is: a
change to a name a fixture *calls* runs the lanes whole, a change anywhere else in the module is followed through
its importers as usual, and a name a fixture only *replaces* with a stand-in never runs them whole. A roster that
is wrong in the generous direction (a name a fixture calls, missing or marked replaced) would skip lanes that a
change to the fixture's own machinery can reach, so each row is held against the conftest's syntax tree
(``tests/_autouse_seams.py``), in both directions, and against the modules it names.
"""
from __future__ import annotations

import ast
import importlib.util
import textwrap
from pathlib import Path

import pytest
from tests import _autouse_seams, _lanes
from tests._repo_scan import parse_source

REPO = Path(__file__).resolve().parent.parent


def _resolve(name: str) -> str | None:
    """The application file of the module called *name*; ``None`` for a name inside one, a test helper or a library."""
    for candidate in (REPO.joinpath(*name.split(".")).with_suffix(".py"), REPO.joinpath(*name.split("."), "__init__.py")):
        if candidate.is_file():
            rel = candidate.relative_to(REPO).as_posix()
            return None if rel.startswith("tests/") else rel
    return None


def _declared() -> dict[str, dict[str, str]]:
    return {module: {name: how for name, (how, _) in names.items()} for module, names in _lanes.AUTOUSE_SEAMS.items()}


def _taken() -> dict[str, dict[str, str]]:
    return _autouse_seams.seams_taken((REPO / "tests" / "conftest.py").read_text(encoding="utf-8"), _resolve)


def test_every_name_the_autouse_fixtures_touch_is_declared_as_it_is_used():
    taken, declared = _taken(), _declared()
    undeclared = sorted((module, name, how) for module, names in taken.items() for name, how in names.items()
                        if name not in declared.get(module, {}))
    assert not undeclared, (
        "tests/conftest.py's hooks or autouse fixtures touch application names that tests/_lanes.py::AUTOUSE_SEAMS "
        f"does not list: {undeclared}. Add a row saying how each is used and why, or (for "
        f"{_autouse_seams.UNKNOWN!r}) write the fixture so the name it takes is spelled: module.name, or "
        "monkeypatch.setattr(module, \"name\", ...).")
    wrong = sorted((module, name, declared[module][name], how) for module, names in taken.items()
                   for name, how in names.items() if declared[module][name] != how)
    assert not wrong, (
        f"AUTOUSE_SEAMS says how these are used otherwise than the conftest uses them (module, name, declared, "
        f"used): {wrong}. A name a fixture calls and the roster calls replaced would stop a change to it from "
        "running the lanes.")


def test_no_row_outlives_the_fixture_it_describes():
    taken, declared = _taken(), _declared()
    stale = sorted((module, name) for module, names in declared.items() for name in names
                   if name not in taken.get(module, {}))
    assert not stale, (f"AUTOUSE_SEAMS lists names no hook or autouse fixture of tests/conftest.py touches any "
                       f"more: {stale}. Remove the rows.")


def test_every_row_names_something_its_module_defines_and_says_why():
    for module, names in _lanes.AUTOUSE_SEAMS.items():
        tree = parse_source(REPO / module)
        defined = {stmt.name for stmt in tree.body if isinstance(stmt, (ast.FunctionDef, ast.ClassDef))} | {
            target.id for stmt in tree.body if isinstance(stmt, (ast.Assign, ast.AnnAssign))
            for target in (stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target])
            if isinstance(target, ast.Name)}
        for name, (how, why) in names.items():
            assert name in defined, f"{module} defines no {name}: the selector would never see it change"
            assert how in (_lanes.REPLACED, _lanes.CALLED), (module, name, how)
            assert len(why.split()) >= 5, f"AUTOUSE_SEAMS[{module!r}][{name!r}] gives no reason"


def test_the_roster_and_the_reader_use_the_same_two_words():
    assert (_lanes.REPLACED, _lanes.CALLED) == (_autouse_seams.REPLACED, _autouse_seams.CALLED)


# ── the reader itself, on small conftests ────────────────────────────────────

def _read(source: str) -> dict[str, dict[str, str]]:
    known = {"app.theme": "app/theme.py", "app.settings": "app/settings.py", "app": "app/__init__.py"}
    return _autouse_seams.seams_taken(textwrap.dedent(source), known.get)


@pytest.mark.parametrize("body, taken", [
    ("from app import settings\n    monkeypatch.setattr(settings, 'store', lambda: 1)",
     {"app/settings.py": {"store": "replaced"}}),
    ("from app import settings\n    settings.store()", {"app/settings.py": {"store": "called"}}),
    ("from app import settings\n    monkeypatch.setattr(settings, 'store', 1)\n    settings.store()",
     {"app/settings.py": {"store": "called"}}),
    ("from app import settings\n    kept = settings.store\n    if kept:\n        monkeypatch.setattr(settings, 'store', 1)",
     {"app/settings.py": {"store": "called"}}),
    ("from app.settings import store\n    store()", {"app/settings.py": {"store": "called"}}),
    ("import sys\n    theme = sys.modules.get('app.theme')\n    if theme is not None:\n        theme.reset(None)",
     {"app/theme.py": {"reset": "called"}}),
    ("import sys\n    setattr(sys.modules['app.theme'].Colors, 'x', 1)", {"app/theme.py": {"<cannot tell>": "called"}}),
    ("import importlib\n    theme = importlib.import_module('app.theme')\n    setattr(theme, 'unit', 1)",
     {"app/theme.py": {"unit": "called"}}),
    ("from app import theme\n    vars(theme)", {"app/theme.py": {"<cannot tell>": "called"}}),
    ("from app import theme\n    getattr(theme, name)", {"app/theme.py": {"<cannot tell>": "called"}}),
    ("import os\n    os.environ['X'] = '1'", {}),
], ids=["replaced", "called", "replaced-and-called", "read-and-then-replaced", "imported-name", "sys-modules", "unbound-lookup", "import-module",
        "handed-on-whole", "computed-name", "no-application-module"])
def test_how_an_autouse_fixture_uses_a_module_is_read_from_what_it_does_with_it(body, taken):
    source = f"import pytest\n\n@pytest.fixture(autouse=True)\ndef _guard(monkeypatch, name='n'):\n    {body}\n    yield\n"
    assert _autouse_seams.seams_taken(source, {"app.theme": "app/theme.py", "app.settings": "app/settings.py",
                                               "app": "app/__init__.py"}.get) == taken


def test_only_what_every_test_receives_is_read():
    """A fixture a test must ask for is not a seam; a helper an autouse fixture calls and a hook are."""
    found = _read("""
        import pytest
        from app import theme, settings

        @pytest.fixture()
        def asked_for():
            theme.apply()

        def _helper():
            return theme.unit()

        @pytest.fixture(autouse=True)
        def _guard():
            yield _helper()

        def pytest_collection_modifyitems(items):
            settings.order(items)
        """)
    assert found == {"app/theme.py": {"unit": "called"}, "app/settings.py": {"order": "called"}}


@pytest.mark.parametrize("use, how", [("monkeypatch.setattr(target, method, None)", "replaced"),
                                      ("target()", "called")])
def test_a_module_read_from_a_table_takes_the_names_its_row_gives(use, how):
    found = _read(f"""
        import importlib
        import pytest

        _TABLE = (("PySide6.QtWidgets", "QDialog", ("exec",)), ("app.theme", None, ("open_menu",)))

        @pytest.fixture(autouse=True)
        def _guard(monkeypatch):
            for mod_name, cls_name, methods in _TABLE:
                mod = importlib.import_module(mod_name)
                target = mod if cls_name is None else getattr(mod, cls_name)
                for method in methods:
                    {use}
        """)
    assert found == {"app/theme.py": {"open_menu": how}}


# ── the selector reads the roster ────────────────────────────────────────────

@pytest.fixture(scope="module")
def lane():
    spec = importlib.util.spec_from_file_location("lane_needed_seams", REPO / "scripts" / "lane_needed.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_CONFTEST = """
    import sys
    import pytest

    @pytest.fixture(autouse=True)
    def _leaves_the_desk():
        theme = sys.modules.get("app.theme")
        yield
        if theme is not None:
            theme.set_unit(None)
            vars(theme.Colors)

    @pytest.fixture(autouse=True)
    def _scratch_settings(monkeypatch):
        from app import settings
        monkeypatch.setattr(settings, "store", lambda: None)

    @pytest.fixture()
    def page():
        from app import theme
        return theme.sheet()
    """
_THEME = """
    _UNIT = [None]

    class Colors:
        ink = "#000"

    def set_unit(unit):
        _UNIT[0] = unit

    def _touch(unit):
        return "touch"

    def sheet():
        return "desk" + (_touch(_UNIT[0]) if _UNIT[0] else "")
    """
_FILES = {
    "tests/conftest.py": _CONFTEST,
    "app/__init__.py": "",
    "app/theme.py": _THEME,
    "app/settings.py": "from app import paths\n\ndef store():\n    return paths.home()\n",
    "app/paths.py": "def home():\n    return '~'\n",
    "app/other.py": "def helper():\n    return 1\n",
    "tests/test_sheet.py": "from app import theme\n\ndef test_it():\n    assert theme.sheet()\n",
    "tests/test_page.py": "def test_it(page):\n    assert page\n",
    "tests/test_plain.py": "def test_it():\n    assert True\n",
}
_SEAMS = {
    "app/theme.py": {"set_unit": (_lanes.CALLED, "put back after a leak"), "Colors": (_lanes.CALLED, "copied")},
    "app/settings.py": {"store": (_lanes.REPLACED, "pointed at a scratch file")},
}


def _reach(lane, monkeypatch, tmp_path, changes, seams=_SEAMS):
    for rel, text in _FILES.items():
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(text), encoding="utf-8")
    roster = {name: "a lane test" for name in ("test_sheet.py", "test_page.py", "test_plain.py")}
    monkeypatch.setattr(lane, "GATES", {"g": ((roster,), ())})
    monkeypatch.setattr(lane._lanes, "AUTOUSE_SEAMS", seams)
    return lane.reach_all("g", changes, lane.Tree(tmp_path, sorted(_FILES)))


def test_a_change_beside_what_a_fixture_calls_is_followed_like_any_other(lane, monkeypatch, tmp_path):
    """The reported case: the touch sheet's builder changes, the fixture calls ``set_unit``. The lane does not run
    whole: the test that draws the sheet runs, and the one that asks for the conftest fixture that draws it."""
    found = _reach(lane, monkeypatch, tmp_path, {"app/theme.py": {"_touch", "sheet"}})
    assert set(found) == {"tests/test_sheet.py", "tests/test_page.py"}, found
    assert "asks for the conftest fixture page" in found["tests/test_page.py"][1]


@pytest.mark.parametrize("names", [{"set_unit"}, {"Colors"}, {"_UNIT", "set_unit", "sheet"}],
                         ids=["the-call", "the-class", "what-the-call-reads"])
def test_a_change_to_what_a_fixture_calls_runs_the_lane_whole(lane, monkeypatch, tmp_path, names):
    found = _reach(lane, monkeypatch, tmp_path, {"app/theme.py": names})
    assert set(found) == {lane.ALL}, found
    assert "which the conftest's autouse fixtures call for every test" in found[lane.ALL][1]


@pytest.mark.parametrize("module", ["app/theme.py", "app/settings.py"], ids=["called", "replaced"])
def test_a_change_that_cannot_be_narrowed_runs_the_lane_whole_whatever_the_fixtures_do(lane, monkeypatch, tmp_path,
                                                                                         module):
    """A new statement at the top of the module runs when the fixture imports it, which it does for every test,
    even where all the fixture then does is put a stand-in over one function."""
    found = _reach(lane, monkeypatch, tmp_path, {module: None})
    assert set(found) == {lane.ALL}, found
    assert "cannot be narrowed, and the conftest's autouse fixtures import it for every test" in found[lane.ALL][1]


def test_a_token_of_a_class_a_fixture_copies_does_not_name_the_class(lane, monkeypatch, tmp_path):
    found = _reach(lane, monkeypatch, tmp_path, {"app/theme.py": {"ink"}})
    assert lane.ALL not in found, found


@pytest.mark.parametrize("changes", [{"app/settings.py": {"store"}}, {"app/paths.py": {"home"}}],
                         ids=["the-replaced-name", "what-it-calls"])
def test_a_change_to_what_a_fixture_replaces_never_runs_the_lane_whole(lane, monkeypatch, tmp_path, changes):
    """The fixture puts a stand-in where ``store`` was, so nothing ``store`` does, or calls, reaches a test through
    it. Before the roster, ``util/state_dir.py`` ran every lane whole through ``core.app_settings.app_settings``."""
    assert _reach(lane, monkeypatch, tmp_path, changes) == {}


def test_a_module_with_no_row_still_runs_the_lane_whole(lane, monkeypatch, tmp_path):
    """Deleting a module's rows is not a way to skip the lanes: an autouse fixture reached from a module the roster
    does not describe runs them whole, as before there was a roster."""
    found = _reach(lane, monkeypatch, tmp_path, {"app/theme.py": {"_touch", "sheet"}}, seams={})
    assert set(found) == {lane.ALL} and "which every test receives" in found[lane.ALL][1], found
    found = _reach(lane, monkeypatch, tmp_path, {"app/settings.py": {"store"}}, seams={})
    assert set(found) == {lane.ALL}, found


def test_a_changed_autouse_fixture_runs_the_lane_whole_whatever_the_roster_says(lane, monkeypatch, tmp_path):
    found = _reach(lane, monkeypatch, tmp_path, {"tests/conftest.py": {"_leaves_the_desk"}})
    assert set(found) == {lane.ALL} and "which every test receives" in found[lane.ALL][1], found
