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
import re
import textwrap
from pathlib import Path

import pytest
from tests import _autouse_seams, _lanes
from tests._repo_scan import parse_source, python_sources
from tests._repo_scan import rel as repo_rel

REPO = Path(__file__).resolve().parent.parent


def _resolve(name: str) -> str | None:
    """The application file of the module called *name*; ``None`` for a name inside one, a test helper or a library."""
    for candidate in (REPO.joinpath(*name.split(".")).with_suffix(".py"), REPO.joinpath(*name.split("."), "__init__.py")):
        if candidate.is_file():
            rel = candidate.relative_to(REPO).as_posix()
            return None if rel.startswith("tests/") else rel
    return None


def _classes(name: str, sources=None) -> list[str]:
    """The first-party files that define a class called *name*, wherever in the file. Only a file whose text holds
    ``class`` before the name is parsed: parsing the whole tree to find two classes takes 15 s."""
    if sources is None:
        text = re.compile(rf"\bclass\s+{re.escape(name)}\b")
        sources = ((path, parse_source(path)) for path in python_sources()
                   if text.search(path.read_text(encoding="utf-8")))
    return sorted(repo_rel(path) for path, tree in sources
                  if any(isinstance(node, ast.ClassDef) and node.name == name for node in ast.walk(tree)))


def _declared() -> dict[str, dict[str, str]]:
    return {module: {name: how for name, (how, *_) in names.items()} for module, names in _lanes.AUTOUSE_SEAMS.items()}


def _taken() -> dict[str, dict[str, str]]:
    return _autouse_seams.seams_taken((REPO / "tests" / "conftest.py").read_text(encoding="utf-8"), _resolve,
                                      _classes)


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
        for name, (how, why, *rest) in names.items():
            if how == _lanes.BY_NAME:
                _check_by_name_row(tree, module, name, *rest)
            else:
                assert name in defined, f"{module} defines no {name}: the selector would never see it change"
                assert how in (_lanes.REPLACED, _lanes.CALLED) and not rest, (module, name, how)
            assert len(why.split()) >= 5, f"AUTOUSE_SEAMS[{module!r}][{name!r}] gives no reason"


def _check_by_name_row(tree: ast.Module, module: str, name: str, lanes: tuple, definitions: tuple) -> None:
    """A ``Class.attribute`` row: the lanes exist, and the definitions it lists are the ones that make the attribute."""
    cls_name, attribute = name.split(".")
    cls = next((n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == cls_name), None)
    assert cls is not None, f"{module} defines no class {cls_name}: the selector would never see it change"
    assert lanes and set(lanes) <= set(_lanes.LANE_FLAGS), (module, name, lanes)
    methods = {n.name: n for n in cls.body if isinstance(n, ast.FunctionDef)}
    assert attribute in definitions, f"{module} {name}: a change under its own name must count, {definitions}"
    if attribute in methods:
        assert definitions == (attribute,), (module, name, definitions)
    else:
        assert "__init__" in definitions and any(
            isinstance(n, ast.Attribute) and isinstance(n.ctx, ast.Store) and n.attr == attribute
            for n in ast.walk(methods["__init__"])), f"{module} {name}: __init__ does not set it"


def test_the_roster_and_the_reader_use_the_same_three_words():
    assert (_lanes.REPLACED, _lanes.CALLED, _lanes.BY_NAME) \
        == (_autouse_seams.REPLACED, _autouse_seams.CALLED, _autouse_seams.BY_NAME)


@pytest.mark.parametrize("name, lanes, definitions, message", [
    ("Owner.gone", ("remote",), ("gone",), "__init__ does not set it"),
    ("Owner.cancel", ("remot",), ("cancel",), "remot"),
    ("Owner.cancel", (), ("cancel",), "cancel"),
    ("Owner.cancel", ("remote",), ("cancel", "__init__"), "__init__"),
    ("Owner._stop", ("remote",), ("_stop",), "__init__ does not set it"),
    ("Owner._stop", ("remote",), ("__init__",), "own name must count"),
    ("Other.cancel", ("remote",), ("cancel",), "no class Other"),
], ids=["no-such-attribute", "no-such-lane", "no-lane", "method-made-wider", "attribute-without-init",
        "definitions-without-itself", "no-such-class"])
def test_a_by_name_row_that_describes_nothing_is_refused(name, lanes, definitions, message):
    tree = ast.parse("class Owner:\n    def __init__(self):\n        self._stop = 1\n    def cancel(self):\n        pass\n")
    with pytest.raises(AssertionError, match=message):
        _check_by_name_row(tree, "m.py", name, lanes, definitions)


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


# ── classes the conftest finds by name on a live thread ──────────────────────

def test_the_real_thread_owners_are_declared_name_for_name():
    taken = {(module, name) for module, names in _taken().items() for name, how in names.items()
             if how == _lanes.BY_NAME}
    assert taken == {("services/remote_fetch.py", "Fetcher.cancel"), ("services/remote_fetch.py", "Fetcher._stop"),
                     ("services/remote_fetch.py", "Fetcher._sidecar_done"),
                     ("services/remote_heartbeat.py", "_UploadHeartbeat.stop"),
                     ("services/remote_heartbeat.py", "_UploadHeartbeat._stop")}


def _read_table(rows: str, classes=lambda name: ["app/owners.py"] if name == "Owner" else []):
    source = ("import pytest\n\n_TABLE = {" + rows + "}\n\n@pytest.fixture(autouse=True)\ndef _guard():\n"
              "    yield _TABLE\n")
    return _autouse_seams.seams_taken(source, lambda _name: None, classes)


@pytest.mark.parametrize("rows, taken", [
    ("'Owner': (lambda o: o._stop.is_set() and o._done.is_set(), lambda o: o.cancel())",
     {"app/owners.py": {"Owner._stop": "found by name", "Owner._done": "found by name",
                        "Owner.cancel": "found by name"}}),
    ("'Owner': lambda o: o.cancel()", {"app/owners.py": {"Owner.cancel": "found by name"}}),
    ("'Owner': (lambda o: stop(o),)", {"app/owners.py": {"Owner.<cannot tell>": "found by name"}}),
    ("'Owner': (lambda o: o.cancel(), stop_it)",
     {"app/owners.py": {"Owner.cancel": "found by name", "Owner.<cannot tell>": "found by name"}}),
    ("'Nobody': lambda o: o.cancel()", {"<cannot tell>": {"Nobody.cancel": "found by name"}}),
    ("'Owner': ('a', 'b')", {}),
], ids=["each-lambda", "one-lambda", "owner-handed-on", "a-function-for-a-lambda", "no-such-class", "no-lambda"])
def test_a_class_name_table_is_read_lambda_by_lambda(rows, taken):
    assert _read_table(rows) == taken


def test_a_class_name_that_two_modules_define_is_not_resolved():
    found = _read_table("'Owner': lambda o: o.cancel()", classes=lambda _name: ["app/a.py", "app/b.py"])
    assert found == {"<cannot tell>": {"Owner.cancel": "found by name"}}


def test_the_class_search_reads_every_module_and_every_depth():
    sources = [(REPO / "app" / "a.py", ast.parse("class Owner:\n    pass\n")),
               (REPO / "app" / "b.py", ast.parse("def f():\n    class Owner:\n        pass\n")),
               (REPO / "app" / "c.py", ast.parse("class Other:\n    pass\n"))]
    assert _classes("Owner", sources) == ["app/a.py", "app/b.py"]


_OWNERS = """
    class Owner:
        def __init__(self):
            self._stop = False
            self._loop()

        def cancel(self):
            self._halt()

        def _halt(self):
            return 1

        def _loop(self):
            return 2

        def observe(self):
            return 3
    """
_NAMED = {"app/owners.py": {"Owner.cancel": (_lanes.BY_NAME, "stopped after a leak", ("g",), ("cancel",)),
                            "Owner._stop": (_lanes.BY_NAME, "read to see a leak", ("h",), ("_stop", "__init__"))}}


@pytest.mark.parametrize("old, new, whole", [
    ("return 1", "return 10", {"g"}),        # what cancel calls
    ("self._halt()", "self._halt(), 0", {"g"}),
    ("self._stop = False", "self._stop = None", {"h"}),
    ("return 2", "return 20", {"h"}),        # __init__ calls it
    ("return 3", "return 30", set()),        # an undeclared method of the same class
], ids=["called-by-cancel", "cancel", "init", "called-by-init", "undeclared"])
def test_a_change_to_a_declared_member_runs_whole_only_the_lanes_the_row_names(lane, monkeypatch, tmp_path, old, new,
                                                                                whole):
    """From the two sources to the answer, so that the names are the ones the selector really reports."""
    source = textwrap.dedent(_OWNERS)
    assert source.count(old) == 1
    path = tmp_path / "app" / "owners.py"
    path.parent.mkdir()
    path.write_text(source.replace(old, new), encoding="utf-8")
    roster = {"test_one.py": "a lane test"}
    monkeypatch.setattr(lane, "GATES", {"g": ((roster,), ()), "h": ((roster,), ())})
    monkeypatch.setattr(lane._lanes, "AUTOUSE_SEAMS", _NAMED)
    tree = lane.Tree(tmp_path, ["app/owners.py"])
    changes = {"app/owners.py": lane.affected_names(source, source.replace(old, new))}
    assert {gate for gate in ("g", "h") if lane.ALL in lane.reach_all(gate, changes, tree)} == whole


_BY_NAME_ONLY = {"app/owners.py": {"Owner.cancel": _NAMED["app/owners.py"]["Owner.cancel"]}}
_WITH_CALLED = {"app/owners.py": {**_BY_NAME_ONLY["app/owners.py"], "helper": (_lanes.CALLED, "called for every test")}}


@pytest.mark.parametrize("seams, whole", [(_BY_NAME_ONLY, False), (_NAMED, False), (_WITH_CALLED, True), ({}, False)],
                         ids=["one-by-name-row", "two-by-name-rows", "with-a-called-row", "no-row"])
def test_only_an_import_row_makes_a_change_that_cannot_be_narrowed_run_whole(lane, seams, whole):
    for gate in ("g", "h", "i"):
        assert (lane._seam_runs_whole("app/owners.py", None, seams, gate) is not None) == whole


@pytest.mark.parametrize("names", [{"helper"}, None], ids=["a-name", "not-narrowed"])
def test_a_module_with_only_by_name_rows_reached_by_an_autouse_fixture_still_runs_whole(lane, monkeypatch, tmp_path,
                                                                                        names):
    """The by-name rows say nothing about what a fixture takes by import, so the module is as unlisted there."""
    files = {"tests/conftest.py": "import pytest\nfrom app import owners\n\n@pytest.fixture(autouse=True)\n"
                                  "def _guard():\n    owners.helper()\n    yield\n",
             "app/__init__.py": "", "app/owners.py": "class Owner:\n    def cancel(self):\n        pass\n\n"
                                                     "def helper():\n    return 1\n",
             "tests/test_one.py": "def test_it():\n    pass\n"}
    for rel, text in files.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(text, encoding="utf-8")
    monkeypatch.setattr(lane, "GATES", {"i": (({"test_one.py": "a lane test"},), ())})
    monkeypatch.setattr(lane._lanes, "AUTOUSE_SEAMS", _BY_NAME_ONLY)
    found = lane.reach_all("i", {"app/owners.py": names}, lane.Tree(tmp_path, sorted(files)))
    assert set(found) == {lane.ALL}, found


@pytest.mark.parametrize("gate", ["gl", "nanowell-e2e"])
def test_a_body_edit_in_a_module_the_heartbeat_names_for_typing_stays_per_file(lane, gate):
    """``services/remote_heartbeat.py`` imports ``DatasetCache`` under ``TYPE_CHECKING``, which the graph cannot
    narrow. Its rows are all by name, so that must not run a lane whole. The graph holds the files that decide it: the
    whole repository's takes half a minute to build."""
    path = "services/remote_upload.py"
    source = (REPO / path).read_text(encoding="utf-8")
    old = "        \"\"\"Run one short control command over ssh."
    assert source.count(old) == 1
    head = source.index(old)
    body = source.index('\"\"\"', head + len(old)) + 4
    new = source[:body] + "        probe_zz = 1\n" + source[body:]
    names = lane.affected_names(source, new)
    assert "_ssh_run" in names
    tree = lane.Tree(REPO, [path, "services/remote_heartbeat.py", "services/remote_fetch.py", lane.CONFTEST])
    assert tree.reaction("services/remote_heartbeat.py", path, names) is None, "the case this test is about is gone"
    assert lane.ALL not in lane.reach_all(gate, {path: names}, tree)


@pytest.mark.parametrize("path, member, old, new", [
    ("services/remote_fetch.py", "Fetcher.cancel", "        self._pending.put(None)\n\n    def flush_and_join",
     "        self._pending.put(0)\n\n    def flush_and_join"),
    ("services/remote_heartbeat.py", "_UploadHeartbeat.stop", "thread.join(timeout=wait_s)\n        watcher",
     "thread.join(timeout=1)\n        watcher"),
], ids=["fetcher-cancel", "heartbeat-stop"])
def test_a_change_to_a_real_thread_owner_s_stop_runs_only_the_remote_lane_whole(lane, path, member, old, new):
    source = (REPO / path).read_text(encoding="utf-8")
    assert source.count(old) == 1, member
    names = lane.affected_names(source, source.replace(old, new))
    whole = {gate for gate in _lanes.LANE_FLAGS
             if lane._seam_runs_whole(path, names, _lanes.AUTOUSE_SEAMS, gate) is not None}
    assert whole == {"remote"}


@pytest.mark.parametrize("rows, taken", [
    ("'Owner': lambda o: o.cancel() or os.path.sep", {"app/owners.py": {"Owner.cancel": "found by name"}}),
    ("'Owner': [lambda o: o.cancel()]", {"app/owners.py": {"Owner.cancel": "found by name"}}),
    ("'Owner': lambda: stop()", {"app/owners.py": {"Owner.<cannot tell>": "found by name"}}),
], ids=["another-object-s-attribute", "a-list-of-lambdas", "a-lambda-with-no-owner"])
def test_a_class_name_table_row_takes_only_what_its_owner_is_asked_for(rows, taken):
    assert _read_table(rows) == taken


_UNREADABLE = {"<cannot tell>": {"<cannot tell>.a table with a key that cannot be read": "found by name"}}


def _read_conftest(body: str):
    source = "import pytest\n" + body + "\n@pytest.fixture(autouse=True)\ndef _guard(x=None):\n    yield _TABLE\n"
    return _autouse_seams.seams_taken(source, lambda _name: None,
                                      lambda name: ["app/owners.py"] if name == "Owner" else [])


@pytest.mark.parametrize("body, taken", [
    ("_TABLE: dict = {'Owner': lambda o: o.cancel()}", {"app/owners.py": {"Owner.cancel": "found by name"}}),
    ("_TABLE = {Owner.__name__: lambda o: o.cancel()}", _UNREADABLE),
    ("_TABLE = {**_MORE, 'Owner': lambda o: o.cancel()}", _UNREADABLE),
    ("_TABLE = {}\n_OTHER = {'Owner': lambda o: o.cancel()}", {}),
    ("_TABLE = {'Owner': lambda o: o.cancel()}\n_TABLE['Other'] = None",
     {"app/owners.py": {"Owner.cancel": "found by name"},
      "<cannot tell>": {"an assignment into _TABLE": "found by name"}}),
    ("_TABLE = {}\n_TABLE['Other'] = None", {}),
    ("def _TABLE(o):\n    return type(o).__name__ == 'Owner'",
     {"<cannot tell>": {"a comparison with type(...).__name__": "found by name"}}),
    ("def _TABLE(o):\n    return 'Owner' == type(o).__name__",
     {"<cannot tell>": {"a comparison with type(...).__name__": "found by name"}}),
    ("def _TABLE(o):\n    return o.__name__ == 'Owner' or print(type(o).__name__)", {}),
    ("def _TABLE(o):\n    return other(o).__name__ == 'Owner'", {}),
    ("_LOOKUP = {'Owner': lambda o: o.cancel()}\ndef _TABLE():\n    return _LOOKUP['Owner']",
     {"app/owners.py": {"Owner.cancel": "found by name"}}),
], ids=["annotated", "computed-key", "spread", "a-table-no-test-receives", "assigned-into", "another-dict-assigned",
        "type-name-compared", "type-name-compared-from-the-right", "type-name-not-compared",
        "another-function-s-name-compared", "a-table-only-read"])
def test_what_looks_like_a_class_lookup_and_cannot_be_read_is_said(body, taken):
    assert _read_conftest(body) == taken
