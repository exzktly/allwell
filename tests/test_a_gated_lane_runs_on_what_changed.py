"""A gated lane runs when a change can reach one of its tests, and not otherwise.

``scripts/lane_needed.py`` follows a changed definition through every module that imports it, by the names each
importer actually takes from it, until it reaches a roster file, a file a roster file names by path, or nothing.
These tests pin each part of that on small synthetic trees, plus the facts about the real rosters the rule relies
on. Each was written against a defect the rule it replaced had:

* a test helper (``tests/_fake_remote.py``, nine remote test files) or another test module borrowed by a roster
  file could change without starting the lane, because every ``tests.`` import was skipped;
* a module two imports away from a lane test could change without starting it;
* unanchored words matched unrelated files (``startup/mpl_bootstrap.py`` started the remote lane on ``bootstrap``);
* a path pattern won before the narrowing, so any edit under ``pipeline/`` started the nanowell lanes;
* the scripts that decide which lanes run started every lane, though no lane runs them.
"""
from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def lane():
    spec = importlib.util.spec_from_file_location("lane_needed_under_test", ROOT / "scripts" / "lane_needed.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# ── what changed inside one module ───────────────────────────────────────────

BEFORE = '''"""A module."""
import os

LIMIT = 3


class Colors:
    """Tokens."""
    run_done = "#4ADE80"
    run_pending = "#5F6B7C"
    accent = "#3B6FE8"


def over(n):
    """Whether n is over the limit."""
    return n > LIMIT


def unrelated():
    return os.sep


if __name__ == "__main__":
    print(over(1))
'''


def test_a_changed_class_member_names_only_that_member(lane):
    after = BEFORE.replace('run_done = "#4ADE80"', 'run_done = "#10B981"')
    assert lane.affected_names(BEFORE, after) == {"run_done"}


def test_a_definition_that_uses_a_changed_one_is_affected_too(lane):
    """``over`` reads ``LIMIT``, and the script block calls ``over``: both see the new limit."""
    after = BEFORE.replace("LIMIT = 3", "LIMIT = 4")
    assert lane.affected_names(BEFORE, after) == {"LIMIT", "over", "<main>"}


def test_docstrings_and_comments_change_nothing(lane):
    after = BEFORE.replace('"""Tokens."""', '"""The tokens."""').replace(
        '    return os.sep', '    # the separator\n    return os.sep')
    assert lane.affected_names(BEFORE, after) == set()


def test_an_added_import_names_only_what_it_binds(lane):
    """An import is a definition of the name it binds: adding one changes nothing that does not use the name, so
    a module gaining an import is not, on that account, a change to everything in it."""
    after = BEFORE.replace("import os", "import os\nimport sys")
    assert lane.affected_names(BEFORE, after) == {"sys"}


def test_a_script_block_is_its_own_definition(lane):
    after = BEFORE.replace("print(over(1))", "print(over(2))")
    assert lane.affected_names(BEFORE, after) == {"<main>"}


@pytest.mark.parametrize("after", [
    BEFORE.replace("LIMIT = 3", "LIMIT = 3\nif os.sep:\n    LIMIT = 5"),  # a module statement that defines nothing
    BEFORE.replace("class Colors:", "class Colors:\n    if True:\n        x = 1\n"),  # a non-definition in a class
    BEFORE + "\ndef broken(:\n",                                        # does not parse
    None,                                                               # deleted
], ids=["module-statement", "class-statement", "unparseable", "deleted"])
def test_what_cannot_be_narrowed_is_undecidable(lane, after):
    assert lane.affected_names(BEFORE, after) is None


def test_a_new_file_is_undecidable(lane):
    assert lane.affected_names(None, BEFORE) is None


# ── following a change through the tree ──────────────────────────────────────

def _tree(lane, monkeypatch, tmp_path: Path, files: dict[str, str], roster=("test_lane.py",)):
    for rel, text in files.items():
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(text), encoding="utf-8")
    monkeypatch.setattr(lane, "GATES", {"g": (({name: "a lane test" for name in roster},), ())})
    return lane.Tree(tmp_path, sorted(files))


APP = {
    "pkg/__init__.py": "",
    "pkg/core.py": """
        def used():
            return 1

        def unused():
            return 2
        """,
    "pkg/middle.py": """
        from pkg import core

        def wraps():
            return core.used()

        def plain():
            return 0
        """,
}


def _reach(lane, tree, path, names, named=None):
    found = lane.code_reaches("g", {path: names}, tree, named)
    return found[1] if found else ""


def test_a_change_reaches_a_lane_test_only_through_a_name_it_takes(lane, monkeypatch, tmp_path):
    tree = _tree(lane, monkeypatch, tmp_path, {**APP, "tests/test_lane.py": """
        from pkg.core import used

        def test_it():
            assert used() == 1
        """})
    assert "uses used" in _reach(lane, tree, "pkg/core.py", {"used"})
    assert _reach(lane, tree, "pkg/core.py", {"unused"}) == ""


def test_a_change_two_imports_away_reaches_the_lane_test(lane, monkeypatch, tmp_path):
    """The defect the direct-import rule could not see: the test imports ``middle``, the change is in ``core``."""
    tree = _tree(lane, monkeypatch, tmp_path, {**APP, "tests/test_lane.py": """
        import pkg.middle as m

        def test_it():
            assert m.wraps() == 1
        """})
    why = _reach(lane, tree, "pkg/core.py", {"used"})
    assert "tests/test_lane.py uses wraps" in why and "pkg/core.py → pkg/middle.py" in why, why
    assert _reach(lane, tree, "pkg/core.py", {"unused"}) == ""


def test_a_shared_attribute_name_on_another_object_is_not_a_use(lane, monkeypatch, tmp_path):
    """Matching bare words would take ``other.used()`` for a use of ``pkg.core.used``. Only names reached through
    the module itself count."""
    tree = _tree(lane, monkeypatch, tmp_path, {**APP, "tests/test_lane.py": """
        from pkg.core import unused

        def test_it(other):
            assert other.used() and unused() == 2
        """})
    assert _reach(lane, tree, "pkg/core.py", {"used"}) == ""
    assert "uses unused" in _reach(lane, tree, "pkg/core.py", {"unused"})


def test_every_reached_lane_test_is_reported_and_no_other(lane, monkeypatch, tmp_path):
    """Selection runs exactly the files reached: one that uses the change, one that reaches it through another
    module, and not the one that takes only an unchanged name."""
    tree = _tree(lane, monkeypatch, tmp_path, {
        **APP,
        "tests/test_direct.py": "from pkg.core import used\n\ndef test_it():\n    assert used()\n",
        "tests/test_through.py": "from pkg import middle\n\ndef test_it():\n    assert middle.wraps()\n",
        "tests/test_other.py": "from pkg.core import unused\n\ndef test_it():\n    assert unused()\n",
    }, roster=("test_direct.py", "test_through.py", "test_other.py"))
    found = lane.reach_all("g", {"pkg/core.py": {"used"}}, tree)
    assert set(found) == {"tests/test_direct.py", "tests/test_through.py"}, found
    assert set(lane.reach_all("g", {"pkg/core.py": {"unused"}}, tree)) == {"tests/test_other.py"}


MIXIN_BEFORE = """
class _Holds:
    def fixup(self, text):
        return text.strip()

    def other(self):
        return 0


class Box(_Holds):
    pass


def make():
    return Box()
"""


def test_a_changed_method_reaches_the_subclasses_and_users_of_its_class_in_the_same_module(lane, monkeypatch,
                                                                                         tmp_path):
    """``widgets/spin_box.py`` is the shape: ``SpinBox(_HoldsItsNumber, QSpinBox)`` inherits ``fixup``, and the
    tests import ``SpinBox`` only. A method change seeded only the method's own name, so nothing in the module that
    names the class — a subclass's bases, a factory — was affected, and a broken ``fixup`` selected none of the five
    tests it failed. Across modules the class was already taken as reached (``_wanted``); inside its own module it
    was not. A data member stays narrow: ``Colors.run_done`` does not reach every user of ``Colors``."""
    after = MIXIN_BEFORE.replace("return text.strip()", "return text")
    names = lane.affected_names(MIXIN_BEFORE, after)
    assert names == {"fixup", "_Holds", "Box", "make"}, names
    tree = _tree(lane, monkeypatch, tmp_path, {
        "pkg/__init__.py": "",
        "pkg/box.py": after,
        "tests/test_sub.py": "from pkg.box import Box\n\ndef test_it():\n    assert Box().fixup(' a ')\n",
        "tests/test_factory.py": "from pkg import box\n\ndef test_it():\n    assert box.make()\n",
    }, roster=("test_sub.py", "test_factory.py"))
    found = lane.reach_all("g", {"pkg/box.py": names}, tree)
    assert set(found) == {"tests/test_sub.py", "tests/test_factory.py"}, found


def test_an_autouse_fixture_or_hook_runs_the_whole_lane(lane, monkeypatch, tmp_path):
    tree = _tree(lane, monkeypatch, tmp_path, {
        "tests/conftest.py": "import pytest\n\n@pytest.fixture(autouse=True)\ndef _guard():\n    yield\n\n"
                             "def pytest_collection_modifyitems(items):\n    pass\n",
        "tests/test_lane.py": "def test_it():\n    assert True\n",
    })
    assert set(lane.reach_all("g", {"tests/conftest.py": {"_guard"}}, tree)) == {lane.ALL}
    assert set(lane.reach_all("g", {"tests/conftest.py": {"pytest_collection_modifyitems"}}, tree)) == {lane.ALL}


@pytest.mark.parametrize("helper", ["tests/_fake.py", "tests/test_borrowed.py"])
def test_a_test_helper_or_a_borrowed_test_module_reaches_the_lane_test(lane, monkeypatch, tmp_path, helper):
    """The recall gap the rework was for: ``tests/_fake_remote.py`` is imported by nine remote test files and
    changing it started nothing, because every ``tests.`` import was skipped."""
    module = Path(helper).stem
    tree = _tree(lane, monkeypatch, tmp_path, {
        helper: "class Fake:\n    def run(self):\n        return 1\n",
        "tests/__init__.py": "",
        "tests/test_lane.py": f"from tests.{module} import Fake\n\ndef test_it():\n    assert Fake().run()\n",
    })
    assert "uses Fake" in _reach(lane, tree, helper, {"run"})


def test_an_import_kept_only_for_its_side_effects_is_reached_by_an_undecidable_change(lane, monkeypatch,
                                                                                       tmp_path):
    tree = _tree(lane, monkeypatch, tmp_path, {**APP, "tests/test_lane.py": """
        import pkg.core  # noqa: F401  registers something

        def test_it():
            assert True
        """})
    assert "imports it whole" in _reach(lane, tree, "pkg/core.py", None)
    assert _reach(lane, tree, "pkg/core.py", {"unused"}) == ""


def test_a_module_named_in_a_string_is_reached_through_the_name_it_asks_for(lane, monkeypatch, tmp_path):
    """The feature registry imports its features by a string, with the attribute as another string."""
    tree = _tree(lane, monkeypatch, tmp_path, {**APP, "pkg/registry.py": """
        import importlib

        def build():
            return getattr(importlib.import_module("pkg.core"), "used")()
        """, "tests/test_lane.py": """
        from pkg.registry import build

        def test_it():
            assert build() == 1
        """})
    assert "uses build" in _reach(lane, tree, "pkg/core.py", {"used"})
    assert _reach(lane, tree, "pkg/core.py", {"unused"}) == ""


def test_a_file_a_lane_test_names_by_path_runs_the_lane_when_anything_reaches_it(lane, monkeypatch, tmp_path):
    """The stand-in cluster executes ``process_microscopy.py``; no test imports the names that matter."""
    files = {**APP, "process_microscopy.py": """
        from pkg import middle

        def main():
            return middle.wraps()
        """, "tests/test_lane.py": """
        from pathlib import Path

        ROOT = Path(__file__).parents[1]

        def test_it(runner):
            runner.start(ROOT / "process_microscopy.py")
        """}
    tree = _tree(lane, monkeypatch, tmp_path, files)
    assert lane.named_files("g", sorted(files), tmp_path) == {"process_microscopy.py": ("tests/test_lane.py", True)}
    named = lane.namers("g", sorted(files), tmp_path)
    why = _reach(lane, tree, "pkg/core.py", {"used"}, named)
    assert "process_microscopy.py, which the lane test tests/test_lane.py runs" in why, why
    assert _reach(lane, tree, "pkg/core.py", {"unused"}, named) == ""


def test_a_file_a_lane_test_only_reads_is_reached_only_by_changing_it(lane, monkeypatch, tmp_path):
    """The bootstrap test reads the launcher's source to check its routing. A version bump reaches the launcher
    through ``allwell_report.py``, but the text the test read is the same, so the lane has nothing to run for."""
    files = {**APP, "launcher.py": """
        from pkg import middle

        def main():
            return middle.wraps()
        """, "tests/test_lane.py": """
        from pathlib import Path

        ROOT = Path(__file__).parents[1]

        def test_it():
            assert "main" in (ROOT / "launcher.py").read_text()
        """}
    tree = _tree(lane, monkeypatch, tmp_path, files)
    assert lane.named_files("g", sorted(files), tmp_path) == {"launcher.py": ("tests/test_lane.py", False)}
    named = lane.namers("g", sorted(files), tmp_path)
    assert _reach(lane, tree, "pkg/core.py", {"used"}, named) == ""


# A lane test that another lane test imports from: ``Plate`` starts ``process_microscopy.py`` as a subprocess, ``test_b``
# borrows it, ``test_c`` takes nothing from either, ``test_d`` takes only ``OTHER`` from ``test_a``, a constant that
# does not reach the runner.
BORROWED = {
    **APP,
    "process_microscopy.py": """
        from pkg import middle

        def main():
            return middle.wraps()
        """,
    "tests/__init__.py": "",
    "tests/test_a.py": """
        from pathlib import Path

        ROOT = Path(__file__).parents[1]
        LIMIT = 5
        OTHER = 7

        class Plate:
            def run(self):
                return [str(ROOT / "process_microscopy.py"), LIMIT]

        def test_a():
            assert Plate().run()
        """,
    "tests/test_b.py": """
        from tests.test_a import Plate

        def test_b():
            assert Plate().run()
        """,
    "tests/test_c.py": """
        from pkg.core import unused

        def test_c():
            assert unused()
        """,
    "tests/test_d.py": """
        from tests.test_a import OTHER

        def test_d():
            assert OTHER
        """,
}
BORROWING_ROSTER = ("test_a.py", "test_b.py", "test_c.py", "test_d.py")


def test_a_lane_test_is_reached_through_the_lane_test_it_borrows_from(lane, monkeypatch, tmp_path):
    """``test_b`` takes ``Plate`` from ``test_a``, and ``Plate.run`` starts ``process_microscopy.py``. Changing what
    that script imports reaches ``test_a`` by the path it names, and reached ``test_b`` not at all, because the walk
    stopped at the first roster file. A change to a name nobody there takes reaches neither, and ``test_d``, which
    takes only ``OTHER`` (not part of what runs the script), is not reached by it."""
    tree = _tree(lane, monkeypatch, tmp_path, BORROWED, roster=BORROWING_ROSTER)
    named = lane.namers("g", sorted(BORROWED), tmp_path)
    found = lane.reach_all("g", {"pkg/core.py": {"used"}}, tree, named)
    assert set(found) == {"tests/test_a.py", "tests/test_b.py"}, found
    assert "tests/test_d.py" not in found, found
    assert "uses Plate" in found["tests/test_b.py"][1], found
    assert "tests/test_a.py" in found["tests/test_b.py"][1], found
    assert set(lane.reach_all("g", {"pkg/core.py": {"unused"}}, tree, named)) == {"tests/test_c.py"}


def test_a_source_change_a_lane_test_takes_reaches_the_lane_tests_that_borrow_from_it(lane, monkeypatch, tmp_path):
    """The walk used to stop at the first roster file it reached. ``test_a`` imports ``used`` and ``Plate.run``
    calls it, ``test_b`` takes ``Plate``: changing ``pkg.core.used`` reaches both, and ``unused`` neither."""
    files = {**BORROWED, "tests/test_a.py": """
        from pkg.core import used

        class Plate:
            def run(self):
                return used()

        def test_a():
            assert Plate().run()
        """}
    tree = _tree(lane, monkeypatch, tmp_path, files, roster=BORROWING_ROSTER)
    found = lane.reach_all("g", {"pkg/core.py": {"used"}}, tree)
    assert set(found) == {"tests/test_a.py", "tests/test_b.py"}, found
    assert "uses used" in found["tests/test_a.py"][1] and "uses Plate" in found["tests/test_b.py"][1], found
    assert set(lane.reach_all("g", {"pkg/core.py": {"unused"}}, tree)) == {"tests/test_c.py"}


def test_a_changed_name_in_a_lane_test_reaches_the_lane_tests_that_take_it(lane, monkeypatch, tmp_path):
    """Only what ``test_a`` defines that ``test_b`` takes: ``Plate`` is used by it, ``LIMIT`` is used by ``Plate``,
    and a definition nobody imports reaches nobody."""
    tree = _tree(lane, monkeypatch, tmp_path, BORROWED, roster=BORROWING_ROSTER)
    found = lane.reach_all("g", {"tests/test_a.py": {"LIMIT"}}, tree)
    assert set(found) == {"tests/test_b.py"}, found
    assert set(lane.reach_all("g", {"tests/test_a.py": {"test_a"}}, tree)) == set()


def test_select_follows_a_changed_lane_test_into_the_tests_that_borrow_from_it(lane, monkeypatch, tmp_path):
    """The whole of ``select``: changing ``LIMIT`` in ``tests/test_a.py`` selects ``test_a`` (it changed) and
    ``test_b`` (it takes ``Plate``, which reads ``LIMIT``), and not ``test_c`` or ``test_d`` (which imports the
    unchanged ``OTHER`` from the changed file)."""
    _tree(lane, monkeypatch, tmp_path, BORROWED, roster=BORROWING_ROSTER)
    _git(tmp_path, "init", "-q", "-b", "main")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-q", "-m", "base")
    _git(tmp_path, "checkout", "-q", "-b", "work")
    path = tmp_path / "tests/test_a.py"
    path.write_text(path.read_text(encoding="utf-8").replace("LIMIT = 5", "LIMIT = 6"), encoding="utf-8")
    _git(tmp_path, "commit", "-qam", "change the limit")
    chosen = lane.select("g", "main", tmp_path)
    assert set(chosen) == {"tests/test_a.py", "tests/test_b.py"}, chosen
    assert "tests/test_d.py" not in chosen, chosen
    assert chosen["tests/test_a.py"] == "a test file in this lane that changed"


def test_a_test_naming_a_file_by_its_tail_is_narrowed_to_the_definition_that_names_it(lane, monkeypatch, tmp_path):
    """``x/run_me.py`` names the tracked ``tools/x/run_me.py`` the same way for :func:`namers` and for
    :func:`_definitions_naming`: the follow-up through a lane test that runs the file narrows to ``Plate.run`` (which
    names it) and what uses it, not to the whole of ``test_a`` (``LIMIT`` and ``unrelated`` do not)."""
    files = {
        "tools/x/run_me.py": "def main():\n    return 1\n",
        "tests/__init__.py": "",
        "tests/test_a.py": """
            LIMIT = 5

            def unrelated():
                return LIMIT

            class Plate:
                def run(self):
                    return ["python", "x/run_me.py"]

            def test_a():
                assert Plate().run()
            """,
    }
    tree = _tree(lane, monkeypatch, tmp_path, files, roster=("test_a.py",))
    assert lane.named_files("g", sorted(files), tmp_path) == {"tools/x/run_me.py": ("tests/test_a.py", True)}
    ran = lane._definitions_naming(tree, "tests/test_a.py", "tools/x/run_me.py")
    assert ran == {"run", "test_a"}, ran


def test_a_conftest_fixture_reaches_only_the_tests_that_ask_for_it(lane, monkeypatch, tmp_path):
    tree = _tree(lane, monkeypatch, tmp_path, {
        "tests/conftest.py": """
            import pytest

            @pytest.fixture()
            def transport():
                return 1

            @pytest.fixture()
            def other():
                return 2

            @pytest.fixture(autouse=True)
            def _guard():
                yield
            """,
        "tests/test_lane.py": "def test_it(transport):\n    assert transport\n",
    })
    assert "asks for the conftest fixture transport" in _reach(lane, tree, "tests/conftest.py", {"transport"})
    assert _reach(lane, tree, "tests/conftest.py", {"other"}) == ""
    assert "which every test receives" in _reach(lane, tree, "tests/conftest.py", {"_guard"})
    assert "cannot be narrowed" in _reach(lane, tree, "tests/conftest.py", None)


# ── what is matched by name ──────────────────────────────────────────────────

def test_no_gate_pattern_is_an_unanchored_word(lane):
    """``bootstrap`` matched ``startup/mpl_bootstrap.py`` (matplotlib's fonts) and started the remote lane."""
    for gate, (_, patterns) in lane.GATES.items():
        loose = [p for p in patterns if not (p.startswith("^") and p.endswith("$"))]
        assert not loose, f"{gate}: {loose}"
        assert not any(p and __import__("re").search(p, "startup/mpl_bootstrap.py") for p in patterns)


def test_the_real_rosters_name_the_files_they_run_or_read(lane):
    """What ``named_files`` must find in the real roster files, or a change to these files would reach no lane."""
    tracked = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True,
                             check=True).stdout.split()
    nanowell = {**lane.named_files("nanowell-e2e", tracked), **lane.named_files("nanowell-features", tracked)}
    remote = lane.named_files("remote", tracked)
    assert {"process_microscopy.py", "all_well_launcher.py"} <= nanowell.keys(), nanowell
    assert {"process_microscopy.py", "all_well_launcher.py", "requirements-remote.txt",
            "requirements-remote-cellpose.txt", "services/remote_bootstrap.py"} <= remote.keys(), remote
    # The pipeline is run; the launcher's source is only read.
    assert nanowell["process_microscopy.py"][1] and remote["process_microscopy.py"][1]
    assert not nanowell["all_well_launcher.py"][1] and not remote["all_well_launcher.py"][1]


def test_the_rosters_import_their_test_helpers(lane):
    assert "tests/_fake_remote.py" in lane.roster_imports("remote")
    assert "tests/_hold_cluster.py" in lane.roster_imports("remote")
    assert "tests/_nanowell_synth.py" in lane.roster_imports("nanowell-e2e")


def test_a_lane_test_borrowing_another_test_module_keeps_it_in_the_tree(lane):
    """``_relevant_files`` drops test files nothing gated imports; one a roster file borrows must stay."""
    paths = ["tests/test_nanowell_final_pass.py", "tests/test_batch_driver.py", "tests/test_bar_geometry.py",
             "pkg/core.py"]
    kept = lane._relevant_files("nanowell-features", paths, ROOT)
    assert "tests/test_batch_driver.py" in kept and "pkg/core.py" in kept
    assert "tests/test_bar_geometry.py" not in kept


# ── the harness files ────────────────────────────────────────────────────────

def _lanes_source() -> str:
    return (ROOT / "tests" / "_lanes.py").read_text(encoding="utf-8")


def test_a_ui_roster_row_reaches_neither_gate(lane):
    src = _lanes_source()
    after = src.replace("UI_LANE_FILES: dict[str, str] = {",
                        'UI_LANE_FILES: dict[str, str] = {\n    "test_zz_new_ui.py": "a new UI test",', 1)
    assert after != src
    for gate in ("nanowell-e2e", "nanowell-features", "remote"):
        assert lane.lanes_change_reaches(gate, src, after) == "", gate
        assert lane.lanes_change_selects(gate, src, after) == {}, gate


def test_a_remote_roster_row_reaches_the_remote_gate_only(lane):
    src = _lanes_source()
    after = src.replace("REMOTE_FILES: dict[str, str] = {",
                        'REMOTE_FILES: dict[str, str] = {\n    "test_zz_new_remote.py": "a new remote test",', 1)
    assert after != src
    assert "changes this lane's rosters" in lane.lanes_change_reaches("remote", src, after)
    assert lane.lanes_change_selects("remote", src, after) == {
        "tests/test_zz_new_remote.py": "tests/_lanes.py adds it to this lane"}
    for gate in ("nanowell-e2e", "nanowell-features"):
        assert lane.lanes_change_reaches(gate, src, after) == ""
        assert lane.lanes_change_selects(gate, src, after) == {}


def test_a_changed_lane_trigger_runs_the_whole_lane(lane):
    src = _lanes_source()
    after = src.replace('r"^scripts/test\\.sh$",', 'r"^scripts/test\\.sh$",\n    r"^scripts/other\\.sh$",', 1)
    assert after != src
    for gate in ("nanowell-e2e", "nanowell-features", "remote"):
        assert set(lane.lanes_change_selects(gate, src, after)) == {lane.ALL}, gate


def test_a_lanes_file_that_does_not_load_runs_the_lane(lane):
    src = _lanes_source()
    assert "cannot be compared" in lane.lanes_change_reaches("remote", src, "GATES = {")
    assert "cannot be compared" in lane.lanes_change_reaches("remote", None, src)
    assert set(lane.lanes_change_selects("remote", src, "GATES = {")) == {lane.ALL}


def test_only_the_pytest_table_of_pyproject_reaches_a_gate(lane):
    src = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    ruff_only = src.replace("[tool.ruff]", "[tool.ruff]\n# a lint-only note\nfix = false", 1)
    assert ruff_only != src
    assert lane.pytest_config_change(src, ruff_only) == ""
    pytest_change = src.replace("[tool.pytest.ini_options]", "[tool.pytest.ini_options]\nxfail_strict = true", 1)
    assert pytest_change != src
    assert "pytest configuration" in lane.pytest_config_change(src, pytest_change)


def _git(root: Path, *args: str) -> None:
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@t"}
    subprocess.run(["git", *args], cwd=root, env=env, capture_output=True, text=True, check=True)


@pytest.mark.parametrize("script", ["scripts/lane_needed.py", "scripts/change_scope.py"])
def test_the_scripts_that_choose_the_lanes_start_none_of_them(tmp_path, script):
    """Driven through the real command in a scratch repository: they decide which lanes run, and no lane runs
    them, so editing one is a fast-lane change (its own tests are there)."""
    root = tmp_path / "repo"
    for rel in ("scripts/lane_needed.py", "scripts/change_scope.py", "tests/_lanes.py"):
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / rel, root / rel)
    _git(root, "init", "-q", "-b", "main")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "base")
    with (root / script).open("a", encoding="utf-8") as fh:
        fh.write("\n# a change\nCHANGED = True\n")
    for gate in ("nanowell-e2e", "nanowell-features", "remote"):
        done = subprocess.run(["python", "scripts/lane_needed.py", gate, "--base", "main"], cwd=root,
                              capture_output=True, text=True)
        assert done.returncode == 3, (gate, done.stdout, done.stderr)
        assert "not needed" in done.stdout


# ── a change of displayed wording ────────────────────────────────────────────

WORDED = {
    "pkg/__init__.py": "",
    "pkg/button.py": """
        def build(k):
            k.setText("Go")
            k.setToolTip("Start it")
            return k
        """,
    "pkg/page.py": "from pkg.button import build\n\n\ndef page(k):\n    return build(k)\n",
    "tests/_builds.py": "from pkg.button import build\n\n\ndef built(k):\n    return build(k)\n",
    "tests/test_direct.py": "from pkg.button import build\n\n\ndef test_a():\n    build(None)\n",
    "tests/test_helped.py": "from _builds import built\n\n\ndef test_a():\n    built(None)\n",
    "tests/test_far.py": "from pkg.page import page\n\n\ndef test_a():\n    page(None)\n",
    "tests/test_far_text.py": "from pkg.page import page\n\n\ndef test_a():\n    assert page(None) == 'Start it'\n",
    "tests/test_far_layout.py": "from pkg.page import page\n\n\ndef test_a():\n    page(None)\n",
    "tests/test_elsewhere.py": "def test_a():\n    assert 'Start it'\n",
}
EVERY_USER = {"tests/test_direct.py", "tests/test_helped.py", "tests/test_far.py", "tests/test_far_text.py",
              "tests/test_far_layout.py"}
NEAR = {"tests/test_direct.py", "tests/test_helped.py"}


def _selected(lane, monkeypatch, tmp_path, old: str, new: str, extra: str = "") -> set[str]:
    """What ``select`` chooses when *old* becomes *new* in ``pkg/button.py``, *extra* being one more module."""
    files = {**WORDED, "pkg/other.py": extra}
    _tree(lane, monkeypatch, tmp_path, files, roster=[Path(f).name for f in files if f.startswith("tests/test_")])
    monkeypatch.setattr(lane._lanes, "UI_LANE_FILES", {"test_far_layout.py": "layout"})
    _git(tmp_path, "init", "-q", "-b", "main")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-q", "-m", "base")
    path = tmp_path / "pkg/button.py"
    text = path.read_text(encoding="utf-8")
    assert text.count(old) == 1
    path.write_text(text.replace(old, new), encoding="utf-8")
    return set(lane.select("g", "main", tmp_path))


@pytest.mark.parametrize("old, new, chosen", [
    pytest.param('"Go"', '"No"', NEAR, id="a label, no longer than it was"),
    pytest.param('"Go"', '"Go and do it now"', NEAR | {"tests/test_far_layout.py"}, id="a longer label"),
    pytest.param('"Start it"', '"Start the run, then wait"', NEAR | {"tests/test_far_text.py"},
                 id="a longer tooltip a far test reads"),
    pytest.param('k.setText("Go")', 'k.setText("No"); k.hide()', EVERY_USER, id="a label and something else"),
    pytest.param('k.setText("Go")', 'k.setKey("Go")', EVERY_USER, id="a call that does not show its text"),
])
def test_a_change_of_wording_runs_the_tests_that_can_read_it(lane, monkeypatch, tmp_path, old, new, chosen):
    """``test_elsewhere`` holds the text but nothing leads to it from the file that shows it."""
    assert _selected(lane, monkeypatch, tmp_path, old, new) == chosen


def test_wording_that_every_test_receives_runs_every_test_that_can_read_it(lane, monkeypatch, tmp_path):
    """An autouse fixture that builds the page leads to every test, ``test_elsewhere`` included, which holds the text."""
    monkeypatch.setitem(WORDED, "tests/conftest.py",
                        "import pytest\nfrom pkg.page import page\n\n\n@pytest.fixture(autouse=True)\n"
                        "def _built():\n    page(None)\n")
    assert _selected(lane, monkeypatch, tmp_path, '"Start it"', '"Start the run"') == NEAR | {
        "tests/test_far_text.py", "tests/test_elsewhere.py"}


@pytest.mark.parametrize("reader", [
    'def f(k):\n    return k.text() == "Go"\n',
    'def f(k):\n    return k.text().startswith("Go")\n',
    'KINDS = {"Go": 1}\n',
    'def f(d):\n    return d["Go"]\n',
    'ORDER = ["Stop", "Go"]\n',
    'def f(x):\n    match x:\n        case "Go":\n            return 1\n',
])
def test_text_the_application_reads_back_is_followed_like_any_change(lane, monkeypatch, tmp_path, reader):
    assert _selected(lane, monkeypatch, tmp_path, '"Go"', '"No"', extra=reader) == EVERY_USER


@pytest.mark.parametrize("reader, elsewhere, read", [
    ('def f(t):\n    return "Start" in t\n', False, True),
    ('def f(t):\n    return "Start" in t\n', True, False),
    ('def f(t):\n    return "Start the" in t\n', True, True),
])
def test_a_part_of_a_text_counts_where_the_text_is_shown_or_as_a_phrase(lane, tmp_path, reader, elsewhere, read):
    (tmp_path / "reads.py").write_text(reader, encoding="utf-8")
    shower = "shows.py" if elsewhere else "reads.py"
    assert lane._text_is_read(shower, ["Start the run"], ["Go"], ["reads.py"], tmp_path) is read


def test_what_counts_as_wording(lane):
    """The texts gone, those new, and whether one with a place on the page got longer; ``None`` for anything else."""
    def change(old, new):
        return lane.wording_change(f"def f(k, n):\n    {old}\n", f"def f(k, n):\n    {new}\n")

    assert change('k(label="A")', 'k(label="Bc")') == (["A"], ["Bc"], True)
    assert change('k(label="A", tooltip="B")', 'k(tooltip="B")') == (["A"], [], False)
    assert change('k(tooltip="A")', 'k(tooltip="Bc")') == (["A"], ["Bc"], False)
    assert change('raise ValueError("A")', 'raise ValueError("Bc")') == (["A"], ["Bc"], False)
    assert change('k.setText(f"A {n}")', 'k.setText(f"B {n}")') == (["A "], ["B "], False)
    assert change('k.setText(f"A {n}")', 'k.setText(f"A {k}")') is None
    assert change('k(label=f"A {n}")', 'k(label=f"A {k}")') is None
    assert change('k(label=f"A {n}")', 'k(label=f"B {n}")') == (["A "], ["B "], False)
    assert change('k(label="A", key="x")', 'k(label="B", key="y")') is None
    assert change('raise ValueError("A")', 'raise KeyError("B")') is None
    assert change('raise ValueError(k(label="A"))', 'raise ValueError(k(label="B"))') == (["A"], ["B"], False)
    assert change('k.setText("A")', 'k.setText(n)') is None
    assert change('dict(label="A")', 'dict(label="B")') is None
    assert change('k(key="A")', 'k(key="B")') is None
    assert change('return "A"', 'return "B"') is None
    assert change('k(label="A")', 'k(label="A")') is None


@pytest.mark.parametrize("body, read", [
    ("assert 'Start' in tip()", True),
    ("assert re.search('Start', tip())", True),
    ("with pytest.raises(ValueError, match='Start'):\n        tip()", True),
    ("assert tip() == 'Start the run'", True),
    ("assert look('Start the') == tip()", True),
    ("look(key='Start')", False),
])
def test_a_test_reads_a_text_by_a_word_only_where_it_looks_for_the_word(lane, monkeypatch, tmp_path, body, read):
    _tree(lane, monkeypatch, tmp_path, {"tests/test_lane.py": f"def test_a():\n    {body}\n"})
    found = lane.wording_readers("g", "pkg/button.py", ["Start the run"], ["Go"], tmp_path)
    assert bool(found) is read, found


@pytest.mark.parametrize("source, found", [
    ("import pkg.button\n", "imports pkg/button.py"),
    ("from ..pkg import button\n", "imports pkg/button.py"),
    ("NAME = 'pkg.button'\n", "imports pkg/button.py"),
    ("NAME = 'pkg'\n", ""),
    ("def broken(:\n", "cannot be read"),
])
def test_how_a_test_file_leads_to_the_file_that_shows_the_text(lane, monkeypatch, tmp_path, source, found):
    _tree(lane, monkeypatch, tmp_path, {"pkg/__init__.py": "", "pkg/button.py": "", "tests/test_lane.py": source})
    reached = lane.wording_readers("g", "pkg/button.py", ["Start the run"], ["Go"], tmp_path)
    assert reached.get("tests/test_lane.py", "").startswith(found) and bool(reached) is bool(found), reached


def test_a_test_that_matches_the_text_as_a_pattern_reads_it(lane):
    assert lane._tells_apart(r"^Start .* run$", ["Start the run"], ["Begin the run"])
    assert not lane._tells_apart(r"^Start .* run$", ["Start the run"], ["Start a run"])
    assert lane._tells_apart("Start", ["Start it"], ["Go"])
    assert not lane._tells_apart("it", ["Start it"], ["Go"]), "two letters are in too many texts to say anything"


# ── selection through the real commands ──────────────────────────────────────

_SCRATCH_LANES = """
REMOTE_FILES = {"test_a.py": "uses app.a", "test_b.py": "uses app.b"}
GATES = {"remote": ((REMOTE_FILES,), (r"^scripts/test\\.sh$",))}
"""

_SCRATCH_CONFTEST = """
import pytest
from tests._lanes import REMOTE_FILES


def pytest_collection_modifyitems(config, items):
    for item in items:
        if item.fspath.basename in REMOTE_FILES:
            item.add_marker(pytest.mark.remote_lane)
"""


def _scratch_lane_repo(tmp_path: Path) -> Path:
    """A repository with two remote-lane tests, each importing its own module; ``test_b`` fails if it runs, so a
    run that should have left it out says so."""
    root = tmp_path / "repo"
    for rel in ("scripts/test.sh", "scripts/lane_needed.py", "scripts/change_scope.py", "tests/_lane_files.py"):
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / rel, root / rel)
    files = {
        "tests/__init__.py": "",
        "tests/_lanes.py": _SCRATCH_LANES,
        "tests/conftest.py": _SCRATCH_CONFTEST,
        "app/__init__.py": "",
        "app/a.py": "def value():\n    return 1\n",
        "app/b.py": "def value():\n    return 2\n",
        "tests/test_a.py": "from app.a import value\n\ndef test_a():\n    assert value() == 1\n",
        "tests/test_b.py": "from app.b import value\n\ndef test_b():\n    assert False, 'test_b ran'\n",
        "pyproject.toml": "[tool.pytest.ini_options]\nmarkers = ['remote_lane: x', 'slow: x']\n",
        ".gitignore": "__pycache__/\n",
    }
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text, encoding="utf-8")
    _git(root, "init", "-q", "-b", "main")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "base")
    _git(root, "checkout", "-q", "-b", "work")
    return root


def _run_lane(root: Path, **env: str) -> subprocess.CompletedProcess:
    full = {**os.environ, "ALLWELL_SCOPE_BASE": "main", "ALLWELL_TEST_WORKERS": "0", **env}
    full.pop("ALLWELL_FULL_LANE", None) if "ALLWELL_FULL_LANE" not in env else None
    return subprocess.run(["bash", "scripts/test.sh", "--remote", "-p", "no:cacheprovider"], cwd=root,
                          capture_output=True, text=True, env=full)


def test_the_remote_lane_runs_only_the_test_a_change_reaches(tmp_path):
    root = _scratch_lane_repo(tmp_path)
    (root / "app/a.py").write_text("def value():\n    return 2 - 1\n", encoding="utf-8")
    _git(root, "commit", "-qam", "change a")
    done = _run_lane(root)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "1 passed" in done.stdout and "test_b ran" not in done.stdout, done.stdout
    assert "running the 1 remote test files this change can reach" in done.stderr


def test_a_change_no_lane_test_reaches_runs_nothing(tmp_path):
    root = _scratch_lane_repo(tmp_path)
    (root / "app/c.py").write_text("X = 1\n", encoding="utf-8")
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", "unrelated")
    done = _run_lane(root)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "no tests to run" in done.stderr and "passed" not in done.stdout


@pytest.mark.parametrize("how", ["full-lane", "harness"])
def test_the_whole_lane_runs_when_asked_or_when_the_harness_changes(tmp_path, how):
    root = _scratch_lane_repo(tmp_path)
    (root / "app/c.py").write_text("X = 1\n", encoding="utf-8")
    if how == "harness":
        with (root / "scripts/test.sh").open("a", encoding="utf-8") as fh:
            fh.write("\n# a harness change\n")
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", "change")
    done = _run_lane(root, **({"ALLWELL_FULL_LANE": "1"} if how == "full-lane" else {}))
    assert "test_b ran" in done.stdout, done.stdout + done.stderr


def test_a_whole_gated_lane_never_imports_a_test_file_outside_its_roster(tmp_path):
    """Every xdist worker collects for itself, so importing all of ``tests/`` for a roster of a few dozen files cost
    each gated CI job over a minute. The stray file writes a mark when it is imported."""
    root = _scratch_lane_repo(tmp_path)
    (root / "tests/test_stray.py").write_text(
        "from pathlib import Path\n\nPath('imported').write_text('x')\n\ndef test_stray():\n    pass\n",
        encoding="utf-8")
    done = _run_lane(root, ALLWELL_FULL_LANE="1")
    assert "1 failed, 1 passed" in done.stdout, done.stdout + done.stderr       # test_a and test_b, the whole roster
    assert not (root / "imported").exists()


@pytest.mark.parametrize("given, seen", [(None, "1"), ("3", "3")])
def test_a_run_gives_each_process_one_blas_thread_unless_told_otherwise(tmp_path, given, seen):
    root = _scratch_lane_repo(tmp_path)
    (root / "tests/test_a.py").write_text(
        "import os\n\ndef test_a():\n    print('BLAS', os.environ.get('OPENBLAS_NUM_THREADS'))\n    assert False\n",
        encoding="utf-8")
    env = dict(os.environ, ALLWELL_TEST_WORKERS="0", ALLWELL_FULL_LANE="1")
    env.pop("OPENBLAS_NUM_THREADS", None)
    if given:
        env["OPENBLAS_NUM_THREADS"] = given
    done = subprocess.run(["bash", "scripts/test.sh", "--remote", "-p", "no:cacheprovider"], cwd=root,
                          capture_output=True, text=True, env=env)
    assert f"BLAS {seen}\n" in done.stdout, done.stdout + done.stderr


@pytest.mark.parametrize("lane_args", [["--remote"], []], ids=["remote", "fast"])
def test_a_selector_that_fails_to_load_runs_the_lane_rather_than_skipping_it(tmp_path, lane_args):
    """``lane_needed.py`` exits ``SKIP`` (3) for "nothing reached"; Python exits 1 on an exception raised while the
    script loads — ``tests/_lanes.py`` with an undefined name in it, say. When 1 meant "skip", that crash printed a
    traceback and then ``no tests to run``, exit 0, for the gated lanes and the fast lane alike."""
    root = _scratch_lane_repo(tmp_path)
    with (root / "tests" / "_lanes.py").open("a", encoding="utf-8") as fh:
        fh.write("\nBROKEN = UNDEFINED_NAME\n")
    full = {**os.environ, "ALLWELL_SCOPE_BASE": "main", "ALLWELL_TEST_WORKERS": "0"}
    full.pop("ALLWELL_FULL_LANE", None)
    done = subprocess.run(["bash", "scripts/test.sh", *lane_args, "-p", "no:cacheprovider"], cwd=root,
                          capture_output=True, text=True, env=full)
    assert "no tests to run" not in done.stderr, done.stderr
    assert "running the whole" in done.stderr, done.stderr


# ── the fast lane ────────────────────────────────────────────────────────────

@pytest.mark.parametrize(("source", "why"), [
    ("from tests._repo_scan import python_sources\n\ndef test_x():\n    assert python_sources()\n",
     "reads the whole source tree"),
    ("from pathlib import Path\n\nROOT = Path(__file__).parents[1]\n\ndef test_x():\n"
     "    assert list(ROOT.rglob('*.py'))\n", "walks the repository"),
    ("import importlib\n\ndef test_x(name):\n    importlib.import_module(name)\n",
     "imports a module by a computed name"),
], ids=["whole-tree", "walks-repo", "computed-import"])
def test_a_test_no_import_graph_can_narrow_always_runs(lane, tmp_path, source, why):
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_x.py").write_text(source, encoding="utf-8")
    assert lane.always_run({"tests/test_x.py"}, tmp_path) == {"tests/test_x.py": why}


def test_a_test_that_lists_its_own_temporary_directory_is_narrowed_as_usual(lane, tmp_path):
    """A glob over ``tmp_path`` reads what the test wrote, not the repository: it is selected like any other."""
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_x.py").write_text(
        "def test_x(tmp_path):\n    assert not list(tmp_path.glob('*.csv'))\n", encoding="utf-8")
    assert lane.always_run({"tests/test_x.py"}, tmp_path) == {}


def test_the_fast_lane_is_every_test_file_in_no_gated_roster(lane):
    fast = {f"tests/{name}" for name in lane._fast_roster(ROOT)}
    gated = set().union(*(lane.roster_files(g) for g in ("nanowell-e2e", "nanowell-features", "remote", "public-data", "gl")))
    assert fast and not fast & gated
    assert fast | gated == {p.relative_to(ROOT).as_posix() for p in (ROOT / "tests").glob("test_*.py")}


def test_a_file_leaving_a_gated_roster_joins_the_fast_lane_selection(lane):
    src = _lanes_source()
    name = sorted(lane._lanes.REMOTE_FILES)[0]
    after = src.replace(f'    "{name}":', f'    "zz_removed_{name}":', 1)
    assert after != src
    assert lane._fast_lanes_change(src, after) == {f"tests/{name}": "tests/_lanes.py moves it into the fast lane"}
    assert lane._fast_lanes_change(src, src) == {}
    assert set(lane._fast_lanes_change(src, "GATES = {")) == {lane.ALL}


def test_an_error_while_deciding_runs_the_whole_lane_rather_than_skipping_it(lane, monkeypatch, capsys):
    """Python exits 1 on an uncaught exception, and 1 is also "nothing reached": a crash would have skipped the
    lane in CI and in scripts/test.sh. Any error now answers ALL, exit 0."""
    def broken(*_args, **_kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(lane, "select", broken)
    assert lane.main(["remote", "--files"]) == 0
    out = capsys.readouterr()
    assert out.out.strip() == "ALL" and "could not decide (RuntimeError: boom)" in out.err
    assert lane.main(["remote"]) == 0


def test_a_test_that_only_names_the_tree_reader_in_a_string_is_narrowed_as_usual(lane, tmp_path):
    """A test that builds synthetic sources mentioning ``tests._repo_scan`` does not read the tree itself."""
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_x.py").write_text(
        'SOURCE = "from tests._repo_scan import python_sources"\n\ndef test_x():\n    assert SOURCE\n',
        encoding="utf-8")
    assert lane.always_run({"tests/test_x.py"}, tmp_path) == {}


@pytest.mark.parametrize("scan_up_to", [0, 10_000], ids=["indexed", "scanned"])
def test_importers_are_the_same_looked_up_in_the_index_as_scanned_for(lane, monkeypatch, tmp_path, scan_up_to):
    """Past ``_SCAN_UP_TO`` modules the tree's identifiers are indexed once and a module's importers are found by
    looking its name up, instead of by scanning every file's text for it. Both find the files that import the
    module or name it in a dotted string, and neither takes a longer word that holds the name for an import."""
    monkeypatch.setattr(lane, "_SCAN_UP_TO", scan_up_to)
    tree = _tree(lane, monkeypatch, tmp_path, {
        "pkg/__init__.py": "",
        "pkg/io.py": "def read():\n    return 1\n",
        "pkg/direct.py": "from pkg import io\n\ndef f():\n    return io.read()\n",
        "pkg/relative.py": "from . import io\n\ndef f():\n    return io.read()\n",
        "pkg/by_string.py": "import importlib\n\ndef f():\n    return importlib.import_module('pkg.io').read()\n",
        "pkg/longer_word.py": "def position(radio):\n    return radio\n",
        "tests/test_lane.py": "from pkg.io import read\n\ndef test_it():\n    assert read()\n",
    })
    assert tree.importers_of("pkg/io.py") == {"pkg/direct.py", "pkg/relative.py", "pkg/by_string.py",
                                              "tests/test_lane.py"}
    assert (tree._words is not None) == (scan_up_to == 0)


def test_a_string_names_a_tracked_file_by_its_path_or_its_tail_and_one_file_only(lane, monkeypatch, tmp_path):
    """``namers`` looks a string up among the tracked paths that end in its file name. A full path, a tail with a
    folder and a root file's bare name are found; a tail two files share names neither, and a bare name names no
    file in a folder."""
    _tree(lane, monkeypatch, tmp_path, {
        "tests/test_lane.py": """
            import subprocess

            def test_it():
                subprocess.run(["python", "tools/x/run_me.py"])
                subprocess.run(["python", "x/tail.py"])
                subprocess.run(["python", "root_script.py"])
                subprocess.run(["python", "y/shared.py"])
                subprocess.run(["python", "nested.py"])
            """,
    })
    tracked = ["tools/x/run_me.py", "deep/x/tail.py", "root_script.py", "a/y/shared.py", "b/y/shared.py",
               "folder/nested.py", "tests/test_lane.py"]
    assert set(lane.namers("g", tracked, tmp_path)) == {"tools/x/run_me.py", "deep/x/tail.py", "root_script.py"}
