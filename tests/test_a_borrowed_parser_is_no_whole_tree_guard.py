"""A test that only borrows the parser or the root path from ``tests/_repo_scan`` is selected like any other, when
every file it reads is spelled out where it is read (``scripts/lane_needed.py::_reads_whole_tree``).

The rule keeps a file always-run on any doubt, because a file wrongly left out goes quiet. So each case here is one
way of reading a file that the import graph and the path strings cannot follow, and each must stay always-run."""

from __future__ import annotations

import importlib.util
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

WHOLE = "reads the whole source tree"
BORROW = "from tests._repo_scan import REPO_ROOT, parse_source\n"


@pytest.fixture
def lane():
    spec = importlib.util.spec_from_file_location("lane_needed_under_test", ROOT / "scripts" / "lane_needed.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _always(lane, root: Path, source: str, helpers: dict[str, str] | None = None) -> dict[str, str]:
    files = {"app/mod.py": "X = 1\n", "conf.py": "Y = 1\n", "app/data.bin": "0", "tests/_repo_scan.py": "",
             "tests/__init__.py": "", "tests/test_other.py": "", "tests/test_x.py": source, **(helpers or {})}
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text, encoding="utf-8")
    return lane.always_run({"tests/test_x.py"}, root)


NAMED = {
    "root-chain": BORROW + "def test_x():\n    assert parse_source(REPO_ROOT / 'app' / 'mod.py')\n",
    "one-string": BORROW + "def test_x():\n    assert (REPO_ROOT / 'app/mod.py').read_text()\n",
    "root-file": BORROW + "def test_x():\n    assert open(REPO_ROOT / 'conf.py')\n",
    "only-named-in-a-string": "SOURCE = 'from tests._repo_scan import python_sources'\ndef test_x():\n    assert SOURCE\n",
    "relative": "from _repo_scan import parse_source\ndef test_x():\n    assert parse_source('app/mod.py')\n",
    "relative-path": "from pathlib import Path\nfrom tests._repo_scan import parse_source\n"
                     "def test_x():\n    assert parse_source(Path('app/mod.py'))\n",
    "scratch": BORROW + "def test_x(tmp_path):\n    assert (tmp_path / 'out.csv').read_text()\n",
    "scratch-factory": BORROW + "def test_x(tmp_path_factory):\n"
                                "    assert parse_source(tmp_path_factory.mktemp('a') / 'b.py')\n",
    "syntax-walk": BORROW + "import ast\ndef test_x():\n"
                            "    assert list(ast.walk(parse_source('app/mod.py')))\n",
    "literal-import": BORROW + "import importlib\ndef test_x():\n    assert importlib.import_module('app.mod')\n",
    "relative-import": BORROW + "from . import test_other\ndef test_x():\n    assert test_other\n",
    "long-and-multiline": BORROW + f"def test_x():\n    assert 'app\\n' and '{'a' * 300}' and '' and '/'\n",
}


@pytest.mark.parametrize("source", NAMED.values(), ids=NAMED)
def test_a_test_that_spells_out_what_it_reads_is_selected_like_any_other(lane, tmp_path, source):
    assert _always(lane, tmp_path, source) == {}


def _body(line: str, head: str = BORROW) -> str:
    return head + f"def test_x(name, mod, tmp_path):\n    {line}\n"


DOUBTS = {
    # what is taken from tests/_repo_scan
    "another-name": "from tests._repo_scan import PACKAGE_ROOTS\n",
    "renamed": "from tests._repo_scan import REPO_ROOT as R\n",
    "a-renamed-reader": "from tests._repo_scan import python_sources as src\n",
    "the-module": "from tests import _repo_scan\n",
    "the-module-dotted": "import tests._repo_scan\n",
    "a-reader-by-name": BORROW + "python_sources()\n",
    "a-reader-by-attribute": BORROW + "mod.parsed_sources()\n",
    # the root, used for anything but the start of one file's name
    "root-alone": _body("scan(REPO_ROOT)"),
    "root-aliased": _body("r = REPO_ROOT"),
    "root-and-a-variable": _body("parse_source(REPO_ROOT / name)"),
    "variable-then-literal": _body("str(REPO_ROOT / name / 'app/mod.py')"),
    "a-folder": _body("scan(REPO_ROOT / 'app')"),
    "a-missing-file": _body("assert not (REPO_ROOT / 'app' / 'gone.py').exists()"),
    "a-suffix-the-selector-does-not-read": _body("str(REPO_ROOT / 'app' / 'data.bin')"),
    "a-test-file": _body("str(REPO_ROOT / 'tests' / 'test_other.py')"),
    "itself": _body("str(REPO_ROOT / 'tests' / 'test_x.py')"),
    "added-not-joined": _body("scan(REPO_ROOT + 'conf.py')"),
    # a read of something not spelled out
    "read-of-a-variable": _body("name.read_text()"),
    "open-of-a-variable": _body("open(name)"),
    "open-of-nothing": _body("open()"),
    "parse-of-a-variable": _body("parse_source(name)"),
    "transient-parse-of-a-variable": _body("mod.parse_source_transient(name)"),
    "bytes-of-a-call": _body("mod.where().read_bytes()"),
    "read-through-two-strings": _body("parse_source(mod.Path('app', 'mod.py'))"),
    # folders
    "a-folder-string": _body("scan('app')"),
    "a-folder-with-a-slash": _body("scan(f'app/{name}.py')"),
    "the-working-folder": _body("scan('.')"),
    "an-empty-path": _body("scan(mod.Path())"),
    # listings, processes, sources and locations
    "a-listing": _body("tmp_path.glob('*')"),
    "a-walk": _body("mod.walk(name)"),
    "a-process": _body("pass", BORROW + "import subprocess\n"),
    "a-process-from": _body("pass", BORROW + "from multiprocessing import Pool\n"),
    "a-submodule-of-a-process": _body("pass", BORROW + "import multiprocessing.pool\n"),
    "its-own-location": _body("scan(__file__)"),
    "a-module's-location": _body("parse_source(tmp_path); scan(mod.__file__)"),
    "a-module's-source": _body("mod.getsource(mod)"),
    "loaded-modules": _body("mod.sys.modules[name]"),
    "a-parent-folder": _body("tmp_path.parent"),
    "a-computed-import": _body("mod.importlib.import_module(name)"),
    "a-computed-skip": _body("mod.importorskip(name)"),
    "an-import-of-nothing": _body("__import__()"),
    # a path an application module hands out
    "a-path-attribute": _body("scan(mod.MANUAL_PATH)"),
    "a-path-import": _body("pass", BORROW + "from app.mod import FONTS_DIR\n"),
    "a-star-import": _body("pass", BORROW + "from app.mod import *\n"),
}


@pytest.mark.parametrize("source", DOUBTS.values(), ids=DOUBTS)
def test_any_doubt_keeps_the_file_always_run(lane, tmp_path, source):
    assert _always(lane, tmp_path, source) == {"tests/test_x.py": WHOLE}


@pytest.mark.parametrize("helper", [
    "def walk_all(r):\n    return list(r.rglob('*'))\n",
    "from tests._repo_scan import REPO_ROOT\nNAMED = REPO_ROOT / 'conf.py'\n",
    "def broken(:\n",
], ids=["lists-files", "uses-the-root", "unparseable"])
@pytest.mark.parametrize("where", ["tests/_helper.py", "scripts/helper.py"])
def test_an_imported_helper_is_held_to_the_same(lane, tmp_path, helper, where):
    module = where.removesuffix(".py").replace("/", ".")
    source = BORROW + f"import {module}\n"
    assert _always(lane, tmp_path, source, {where: helper}) == {"tests/test_x.py": WHOLE}


def test_a_helper_with_nothing_to_doubt_costs_nothing(lane, tmp_path):
    helpers = {"tests/_helper.py": "from tests._helper import f\nfrom tests import _missing\ndef f():\n    return 1\n"}
    assert _always(lane, tmp_path, BORROW + "from tests._helper import f\n", helpers) == {}


def test_a_helper_behind_a_helper_is_read_too(lane, tmp_path):
    helpers = {"tests/_a.py": "import _b\n", "tests/_b.py": "import subprocess\n"}
    assert _always(lane, tmp_path, BORROW + "from tests import _a\n", helpers) == {"tests/test_x.py": WHOLE}


@pytest.mark.parametrize("changed", ["app/named.py", "app/mod.py"], ids=["the-file-it-names", "a-module-it-imports"])
def test_a_file_left_out_is_still_selected_by_what_it_reads(lane, tmp_path, changed):
    files = {
        "app/__init__.py": "", "app/named.py": "N = 1\n", "app/mod.py": "X = 1\n", "app/apart.py": "Z = 1\n",
        "tests/__init__.py": "", "tests/_repo_scan.py": "REPO_ROOT = None\n\n\ndef parse_source(p):\n    return p\n",
        "tests/test_x.py": BORROW + "from app.mod import X\n\ndef test_x():\n"
                                    "    assert X and parse_source(REPO_ROOT / 'app' / 'named.py')\n",
    }
    for rel, text in files.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(text, encoding="utf-8")

    def git(*args):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                        "-c", "commit.gpgsign=false", *args], cwd=tmp_path, check=True, capture_output=True)

    git("init", "-q", "-b", "main")
    git("add", "-A")
    git("commit", "-qm", "base")
    assert lane.always_run({"tests/test_x.py"}, tmp_path) == {}
    (tmp_path / "app" / "apart.py").write_text("Z = 2\n", encoding="utf-8")
    assert "tests/test_x.py" not in lane.select(lane.FAST, "main", tmp_path)
    (tmp_path / changed).write_text((tmp_path / changed).read_text().replace("1", "2"), encoding="utf-8")
    assert "tests/test_x.py" in lane.select(lane.FAST, "main", tmp_path)


def test_in_this_repository_a_guard_that_reads_a_named_file_is_left_out_and_a_whole_tree_guard_is_not(lane):
    got = lane.always_run({"tests/test_wheel_guard.py", "tests/test_architecture_contracts.py"}, ROOT)
    assert got == {"tests/test_architecture_contracts.py": WHOLE}
