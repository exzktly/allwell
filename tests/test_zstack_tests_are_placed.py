"""The Z-stack work's test files are in the lane their imports put them in, and every guard among them has a bite case.

``tests/_lanes.py`` rosters decide which lane runs a file, and a file in no roster runs in the fast lane. The two
placement rules that exist elsewhere do not reach this work's files: ``test_a_nanowell_test_file_joins_a_nanowell_roster``
globs ``test_nanowell*.py`` only, so a nanowell test named ``test_zstack_x.py`` falls into the fast lane unseen, and nothing
asks that a test importing the remote test hosts sit in a gated roster, or that a test that downloads a public dataset sit
in ``PUBLIC_DATA_FILES``. This guard states each rule over the files this work names (``tests/test_zstack_*.py`` and
``tests/test_one_image_reader.py``), and decides each from what the file imports and calls, never from a list of files:
a hand list of this work's test files is one every new file escapes until someone edits it.

The widening of the nanowell glob to every ``test_*nanowell*.py`` is not done here. It would find fifteen fast-lane files
today (Scatter, Image Table and Multivariate tests that read nanowell observations); that is a separate decision.

This file counts as a whole-tree guard because its text names ``python_sources``, ``parsed_sources`` and ``root_modules``
(the pattern below): it runs on every push, is in no roster, and has its own cases in ``tests/test_guards_bite.py``, which
also hold each rule below.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

from tests._lanes import FULL_APP_OR_WHOLE_TREE, WHOLE_TREE_GUARD
from tests._repo_scan import parse_source

HERE = Path(__file__).resolve().parent

REMOTE_HOSTS = ("tests._fake_remote", "tests._standin_remote", "tests._hold_cluster")
NANOWELL_MODULES = ("tests._nanowell_synth", "review.features.nanowell", "pipeline.nanowell_")
PUBLIC_DATA_HELPER = "tests._public_data"

#: The full-app and whole-tree exemptions are the lane module's, shared with
#: ``test_the_fast_lane_stays_fast.py::test_a_nanowell_test_file_joins_a_nanowell_roster``. ``parse_source`` is deliberately
#: not in the whole-tree pattern: four files in this work's set (``test_zstack_fixtures``, ``_measure``, ``_reader``,
#: ``_tracking_reads``) call it on one named module for one AST check inside a behavioural file, which is no guard over
#: the tree and has nothing to bite.
_EXEMPT = FULL_APP_OR_WHOLE_TREE
_WHOLE_TREE = WHOLE_TREE_GUARD

#: Files that call ``tests._public_data.require`` and belong in no public-data lane, each with its reason. The helper's
#: own test calls it on a ``file://`` dataset served from a scratch directory, so it never reaches a network.
OFFLINE_REQUIRE_CALLERS = {
    "test_zstack_public_fetch.py": "tests the helper itself against a local file:// dataset named 'fake'; no download",
}


def zstack_test_files(directory: Path = HERE) -> list[Path]:
    """This work's test files: ``test_zstack_*.py`` and the one-image-reader file."""
    files = set(directory.glob("test_zstack_*.py"))
    files.update(directory.glob("test_one_image_reader.py"))
    return sorted(files)


def imported_modules(tree: ast.Module) -> set[str]:
    """Every module a file imports, as a dotted name; ``from tests import _fake_remote`` counts as ``tests._fake_remote``."""
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            found.add(node.module)
            found.update(f"{node.module}.{alias.name}" for alias in node.names)
    return found


def _reaches(imports: set[str], prefixes: tuple[str, ...]) -> bool:
    """A prefix ending in ``_`` (``pipeline.nanowell_``) names a family of modules; any other is one module or a package."""
    return any(name == prefix or name.startswith(prefix if prefix.endswith("_") else prefix + ".")
               for name in imports for prefix in prefixes)


def _dotted(node: ast.AST) -> str:
    """``a.b.c`` for a chain of attribute reads on a name, else an empty string."""
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    return ".".join([node.id, *reversed(parts)]) if isinstance(node, ast.Name) else ""


def calls_require(tree: ast.Module) -> bool:
    """Whether the file calls ``require`` of ``tests._public_data``, under whatever local name it bound it to.

    ``require(...)``, ``from tests._public_data import require as fetch`` then ``fetch(...)``, and ``<module>.require(...)``
    for the module bound by ``from tests import _public_data [as m]`` or ``import tests._public_data [as m]``.
    """
    functions: set[str] = set()
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and not node.level:
            for alias in node.names:
                if node.module == PUBLIC_DATA_HELPER and alias.name == "require":
                    functions.add(alias.asname or alias.name)
                elif f"{node.module}.{alias.name}" == PUBLIC_DATA_HELPER:
                    modules.add(alias.asname or alias.name)
        elif isinstance(node, ast.Import):
            modules.update(alias.asname or alias.name for alias in node.names if alias.name == PUBLIC_DATA_HELPER)
    return any(isinstance(node, ast.Call)
               and ((isinstance(node.func, ast.Name) and node.func.id in functions)
                    or (isinstance(node.func, ast.Attribute) and node.func.attr == "require"
                        and _dotted(node.func.value) in modules))
               for node in ast.walk(tree))


def _rosters():
    from tests import _lanes

    return _lanes


def misplaced_remote(files, remote, nanowell_e2e, nanowell_feature) -> list[str]:
    """Files importing a remote test host that are in no gated roster that runs one."""
    allowed = set(remote) | set(nanowell_e2e) | set(nanowell_feature)
    return [path.name for path in files
            if path.name not in allowed and _reaches(imported_modules(parse_source(path)), REMOTE_HOSTS)]


def misplaced_nanowell(files, nanowell_e2e, nanowell_feature) -> list[str]:
    """Nanowell tests (by import) in neither nanowell roster, unless a full-app file or a whole-tree guard."""
    allowed = set(nanowell_e2e) | set(nanowell_feature)
    return [path.name for path in files
            if path.name not in allowed
            and _reaches(imported_modules(parse_source(path)), NANOWELL_MODULES)
            and not _EXEMPT.search(path.read_text(encoding="utf-8"))]


def public_data_mismatches(files, public_data) -> list[str]:
    """Files that call ``require`` and are not in ``PUBLIC_DATA_FILES``, and roster files that never call it."""
    problems = [f"{path.name} calls tests._public_data.require and is not in PUBLIC_DATA_FILES"
                for path in files if path.name not in public_data and path.name not in OFFLINE_REQUIRE_CALLERS
                and calls_require(parse_source(path))]
    for name in public_data:
        path = files[0].parent / name if files else HERE / name
        if not calls_require(parse_source(path)):
            problems.append(f"{name} is in PUBLIC_DATA_FILES and never calls tests._public_data.require")
    return problems


def guards_without_a_bite_case(files, bite_text: str) -> list[str]:
    """Files that read the whole tree and are not named, as a module string, in the bite file."""
    return [path.name for path in files
            if _WHOLE_TREE.search(path.read_text(encoding="utf-8"))
            and not re.search(rf"tests\.{re.escape(path.stem)}(?![A-Za-z0-9_])", bite_text)]


def test_the_set_is_found_and_read():
    files = zstack_test_files()
    assert len(files) > 10, "the glob found almost nothing: this guard would pass on an empty set"
    assert HERE / "test_one_image_reader.py" in files
    assert Path(__file__).resolve() in files


def test_a_zstack_test_that_reaches_a_remote_host_is_in_a_gated_roster():
    lanes = _rosters()
    loose = misplaced_remote(zstack_test_files(), lanes.REMOTE_FILES, lanes.NANOWELL_E2E_FILES,
                             lanes.NANOWELL_FEATURE_FILES)
    assert not loose, (f"Z-stack tests importing {REMOTE_HOSTS} in no gated roster (tests/_lanes.py): {loose}")


def test_a_zstack_nanowell_test_is_in_a_nanowell_roster():
    lanes = _rosters()
    loose = misplaced_nanowell(zstack_test_files(), lanes.NANOWELL_E2E_FILES, lanes.NANOWELL_FEATURE_FILES)
    assert not loose, (f"Z-stack tests that import {NANOWELL_MODULES} in neither nanowell roster "
                       f"(tests/_lanes.py): {loose}")


def test_a_public_data_test_is_in_its_lane():
    problems = public_data_mismatches(zstack_test_files(), _rosters().PUBLIC_DATA_FILES)
    assert not problems, "public-data placement: " + "; ".join(problems)


def test_every_zstack_guard_has_a_bite_case():
    bite = (HERE / "test_guards_bite.py").read_text(encoding="utf-8")
    missing = guards_without_a_bite_case(zstack_test_files(), bite)
    assert not missing, f"Z-stack guards with no module string in tests/test_guards_bite.py: {missing}"


def test_every_offline_require_caller_still_calls_require_and_is_in_no_public_data_roster():
    """An exemption that stopped describing a real file would exempt nothing and hide a rename."""
    lanes = _rosters()
    for name, reason in OFFLINE_REQUIRE_CALLERS.items():
        assert reason.strip()
        assert calls_require(parse_source(HERE / name)), f"{name} no longer calls tests._public_data.require"
        assert name not in lanes.PUBLIC_DATA_FILES, f"{name} is exempt as offline and also in PUBLIC_DATA_FILES"


def test_this_guard_is_in_no_roster():
    lanes = _rosters()
    name = Path(__file__).name
    for roster in (lanes.NANOWELL_E2E_FILES, lanes.NANOWELL_FEATURE_FILES, lanes.REMOTE_FILES,
                   lanes.PUBLIC_DATA_FILES, lanes.UI_LANE_FILES):
        assert name not in roster
