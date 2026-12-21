"""The Motile Tracker launcher script (tracker row L4): its pure helpers, its exit codes and its imports.

The script is loaded by path, as Motile Tracker's Python runs it, because the app never imports it. The window
itself cannot run in any lane (no Motile Tracker, no display with OpenGL); its proof is the recorded
``--self-check`` run in the tracker's row L4 notes.
"""

from __future__ import annotations

import ast
import importlib.util
import json
import sys
from pathlib import Path

import pytest

from tests._repo_scan import PACKAGE_ROOTS, REPO_ROOT, parse_source

SCRIPT = REPO_ROOT / "review" / "features" / "tracking" / "_motile_launcher.py"
HEAVY = ("napari", "geff", "funtracks", "motile_tracker", "qtpy", "networkx", "numpy", "tifffile")
LIBRARIES_PRESENT = all(importlib.util.find_spec(n) is not None for n in ("napari", "geff", "funtracks"))

HEADER = "node_id,t,y,x,nucleus_id,parent_node_id"
# a division (node 11 splits into 21 and 22), a root (31), and a link that skips a timepoint (32 -> 34)
LINKS = (
    HEADER + "\n"
    "11,0,10.5,20.5,1,\n"
    "21,1,11.0,21.0,1,11\n"
    "22,1,30.0,40.0,2,11\n"
    "31,0,50.0,60.0,3,\n"
    "32,1,51.0,61.0,3,31\n"
    "34,3,53.0,63.0,3,32\n"
)


def _load():
    spec = importlib.util.spec_from_file_location("_motile_launcher_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def launcher():
    heavy_before = {n for n in HEAVY if n in sys.modules}
    module = _load()
    # importing the script brought in none of the libraries it keeps inside `main`
    assert {n for n in HEAVY if n in sys.modules} == heavy_before
    return module


def _bundle(tmp_path, *, format_version=1, links=LINKS):
    folder = tmp_path / "bundle"
    folder.mkdir()
    for name in ("nuclear.tif", "labels.tif"):
        (folder / name).write_bytes(b"")
    (folder / "links.csv").write_text(links, encoding="utf-8")
    (folder / "bundle.json").write_text(
        json.dumps({"format_version": format_version, "session": "a" * 32}), encoding="utf-8")
    return folder


def test_importing_the_script_imports_none_of_the_libraries_it_keeps_inside_main():
    if any(n in sys.modules for n in ("napari", "geff", "funtracks", "motile_tracker", "qtpy")):
        pytest.skip("another test in this process imported a library; the check needs them absent")
    _load()
    assert [n for n in ("napari", "geff", "funtracks", "motile_tracker", "qtpy") if n in sys.modules] == []


def test_graph_rows_adds_the_division_and_the_link_that_skips_a_timepoint(launcher, tmp_path):
    folder = _bundle(tmp_path)
    nodes, edges = launcher.graph_rows(launcher.read_links_csv(folder / "links.csv"))
    assert nodes == [(11, 0, 1), (21, 1, 1), (22, 1, 2), (31, 0, 3), (32, 1, 3), (34, 3, 3)]
    assert edges == [(11, 21), (11, 22), (31, 32), (32, 34)]


def test_read_links_csv_keeps_positions_and_an_empty_parent_as_none(launcher, tmp_path):
    rows = launcher.read_links_csv(_bundle(tmp_path) / "links.csv")
    assert rows[0] == {"node_id": 11, "t": 0, "y": 10.5, "x": 20.5, "nucleus_id": 1, "parent_node_id": None}
    assert rows[5]["parent_node_id"] == 32


def test_returned_rows_gives_a_root_an_empty_parent_and_a_two_parent_node_two_rows(launcher):
    rows = launcher.returned_rows([(5, 0), (6, 0), (7, 1), (9, 1)], [(5, 7), (6, 7), (5, 9)])
    assert rows == [(5, 0, None), (6, 0, None), (7, 1, 5), (7, 1, 6), (9, 1, 5)]


def test_the_returned_text_has_the_header_and_an_empty_field_for_a_root(launcher):
    text = launcher.format_returned_links([(5, 0, None), (7, 1, 5)])
    assert text == "node_id,t,parent_node_id\n5,0,\n7,1,5\n"
    assert launcher.parse_returned_links(text) == [(5, 0, None), (7, 1, 5)]


def test_parse_args_reads_the_folder_and_the_flag(launcher):
    assert launcher.parse_args(["script.py", "/some/bundle", "--self-check"]) == (Path("/some/bundle"), True)
    assert launcher.parse_args(["script.py", "/some/bundle"]) == (Path("/some/bundle"), False)
    with pytest.raises(launcher.UsageError):
        launcher.parse_args(["script.py"])


def test_decode_labels_takes_a_node_id_back_to_its_nucleus_id(launcher):
    np = pytest.importorskip("numpy")
    frame = np.array([[0, 10_000_007, 20_000_003]], dtype=np.int32)
    assert launcher.decode_labels(frame, 10_000_000).tolist() == [[0, 7, 3]]


def test_a_folder_with_no_bundle_returns_2_and_names_the_bundle_stage(launcher, tmp_path):
    folder = tmp_path / "empty"
    folder.mkdir()
    assert launcher.main(["script.py", str(folder)]) == 2
    error = json.loads((folder / "launcher_error.json").read_text(encoding="utf-8"))
    assert error["stage"] == "bundle"
    assert "bundle.json" in error["message"] or "nuclear.tif" in error["message"]
    assert error["traceback"]


def test_a_newer_format_returns_2_and_names_the_bundle_stage(launcher, tmp_path):
    folder = _bundle(tmp_path, format_version=3)
    assert launcher.main(["script.py", str(folder)]) == 2
    error = json.loads((folder / "launcher_error.json").read_text(encoding="utf-8"))
    assert error["stage"] == "bundle"
    assert "format 3" in error["message"] and "(2)" in error["message"]


@pytest.mark.parametrize("version", [1, 2])
def test_formats_1_and_2_are_read(launcher, tmp_path, version):
    """Row K9: a 2-D bundle is format 1 and a whole-volume one format 2; rules out a launcher that still stops at 1."""
    manifest, rows = launcher.load_bundle(_bundle(tmp_path, format_version=version))
    assert manifest["format_version"] == version and len(rows) == 6
    assert launcher.SUPPORTED_BUNDLE_FORMAT == {1, 2}


def test_a_volume_bundles_scale_is_one_positive_number_per_axis(launcher):
    assert launcher._scale_of({"format_version": 2, "scale": [1.0, 2.0, 0.65, 0.65]}, 4) == [1.0, 2.0, 0.65, 0.65]
    assert launcher._scale_of({"format_version": 2, "scale": None}, 4) is None
    assert launcher._scale_of({"format_version": 1}, 3) is None
    assert launcher._scale_of({"format_version": 1, "scale": [1.0, 2.0, 3.0]}, 3) is None     # a format 1 manifest has none to read
    for wrong in ([1.0, 2.0, 0.65], [1.0, 0.0, 0.65, 0.65], [1.0, -2.0, 0.65, 0.65], [1.0, "2", 0.65, 0.65], "2.0"):
        with pytest.raises(launcher.BundleError, match="scale"):
            launcher._scale_of({"format_version": 2, "scale": wrong}, 4)


@pytest.mark.skipif(LIBRARIES_PRESENT, reason="the libraries are installed here, so main would open a window")
def test_a_valid_bundle_without_the_libraries_returns_3_and_names_the_import_stage(launcher, tmp_path):
    folder = _bundle(tmp_path)
    assert launcher.main(["script.py", str(folder)]) == 3
    error = json.loads((folder / "launcher_error.json").read_text(encoding="utf-8"))
    assert error["stage"] == "import"
    assert error["message"]


def _imports(tree):
    """``(heads, lineno, level, in_function)`` of every import; one inside a module-level ``try`` or ``if`` is not
    in a function."""
    found = []

    def walk(node, in_function):
        for child in ast.iter_child_nodes(node):
            inside = in_function or isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef))
            if isinstance(child, ast.Import):
                found.append(({a.name.split(".")[0] for a in child.names}, child.lineno, 0, inside))
            elif isinstance(child, ast.ImportFrom):
                found.append(({(child.module or "").split(".")[0]}, child.lineno, child.level, inside))
            walk(child, inside)

    walk(tree, False)
    return found


def _import_problems(tree, first_party):
    problems = []
    for heads, lineno, level, in_function in _imports(tree):
        if level > 0:
            problems.append(f"line {lineno}: a relative import")
        if heads & first_party:
            problems.append(f"line {lineno}: first-party {sorted(heads & first_party)}")
        if not in_function and heads & set(HEAVY):
            problems.append(f"line {lineno}: module-level {sorted(heads & set(HEAVY))}")
    return problems


def test_the_script_imports_no_first_party_package_and_no_library_at_module_level():
    tree = parse_source(SCRIPT)
    first_party = set(PACKAGE_ROOTS) | {p.stem for p in REPO_ROOT.glob("*.py")}
    assert _import_problems(tree, first_party) == []
    # the libraries really are imported, inside functions: this is a guard against a check that scans nothing
    inside = set().union(*(h for h, _l, _v, f in _imports(tree) if f))
    assert {"geff", "napari", "funtracks", "motile_tracker", "qtpy"} <= inside


def test_the_import_guard_sees_a_relative_import_and_a_library_inside_a_module_level_try():
    tree = ast.parse("try:\n    import numpy\nexcept ImportError:\n    pass\nfrom . import x\n"
                     "def f():\n    import napari\n")
    assert _import_problems(tree, {"review"}) == [
        "line 2: module-level ['numpy']", "line 5: a relative import"]


def test_a_folder_with_every_file_but_bundle_json_returns_2(launcher, tmp_path):
    folder = _bundle(tmp_path)
    (folder / "bundle.json").unlink()
    assert launcher.main(["script.py", str(folder)]) == 2
    error = json.loads((folder / "launcher_error.json").read_text(encoding="utf-8"))
    assert error["stage"] == "bundle"
    assert error["message"].endswith("the bundle has no bundle.json")


def test_a_short_links_row_returns_2_not_a_traceback(launcher, tmp_path):
    folder = _bundle(tmp_path, links=HEADER + "\n11,0,10.5\n")
    assert launcher.main(["script.py", str(folder)]) == 2
    error = json.loads((folder / "launcher_error.json").read_text(encoding="utf-8"))
    assert error["stage"] == "bundle"
    assert error["message"].startswith("BundleError: links.csv cannot be read")


def test_a_bundle_with_no_session_returns_2(launcher, tmp_path):
    folder = _bundle(tmp_path)
    (folder / "bundle.json").write_text(json.dumps({"format_version": 1}), encoding="utf-8")
    assert launcher.main(["script.py", str(folder)]) == 2
    error = json.loads((folder / "launcher_error.json").read_text(encoding="utf-8"))
    assert error["message"].endswith("bundle.json has no session")


def test_an_unknown_option_with_a_valid_folder_writes_an_error_file(launcher, tmp_path):
    folder = _bundle(tmp_path)
    assert launcher.main(["script.py", str(folder), "--selfcheck"]) == 2
    error = json.loads((folder / "launcher_error.json").read_text(encoding="utf-8"))
    assert error["stage"] == "bundle"
    assert error["message"] == "UsageError: unknown option --selfcheck"


def test_the_script_folder_is_not_on_sys_path_when_it_imports(tmp_path):
    """A decoy ``csv.py`` beside the script would shadow the standard library if the folder stayed on sys.path[0]."""
    import shutil
    import subprocess

    folder = tmp_path / "scripts"
    folder.mkdir()
    shutil.copy(SCRIPT, folder / "_motile_launcher.py")
    (folder / "csv.py").write_text("raise ImportError('the script folder is on sys.path')\n", encoding="utf-8")
    result = subprocess.run(
        [sys.executable, str(folder / "_motile_launcher.py"), str(tmp_path / "no_such_bundle")],
        capture_output=True, text=True, timeout=60)
    assert result.returncode == 2, result.stderr
    assert "the script folder is on sys.path" not in result.stderr


def test_the_editor_import_is_given_no_positions():
    source = SCRIPT.read_text(encoding="utf-8")
    assert '"pos"' not in source and "'pos'" not in source
    assert 'node_name_map={"time": "t", "seg_id": "nucleus_id"}' in source
