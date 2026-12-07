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
    (folder / "bundle.json").write_text(json.dumps({"format_version": format_version}), encoding="utf-8")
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
    folder = _bundle(tmp_path, format_version=2)
    assert launcher.main(["script.py", str(folder)]) == 2
    error = json.loads((folder / "launcher_error.json").read_text(encoding="utf-8"))
    assert error["stage"] == "bundle"
    assert "format 2" in error["message"]


@pytest.mark.skipif(LIBRARIES_PRESENT, reason="the libraries are installed here, so main would open a window")
def test_a_valid_bundle_without_the_libraries_returns_3_and_names_the_import_stage(launcher, tmp_path):
    folder = _bundle(tmp_path)
    assert launcher.main(["script.py", str(folder)]) == 3
    error = json.loads((folder / "launcher_error.json").read_text(encoding="utf-8"))
    assert error["stage"] == "import"
    assert error["message"]


def test_the_script_imports_no_first_party_package_and_no_library_at_module_level():
    tree = parse_source(SCRIPT)
    first_party = set(PACKAGE_ROOTS) | {p.stem for p in REPO_ROOT.glob("*.py")}
    module_level = []
    inside_functions = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""]
            heads = {n.split(".")[0] for n in names}
            assert not heads & first_party, f"line {node.lineno} imports first-party {heads & first_party}"
            if node in tree.body:
                module_level.append(heads)
            else:
                inside_functions.append(heads)
    top = set().union(*module_level)
    assert not top & set(HEAVY), f"module-level imports of {top & set(HEAVY)}"
    # the libraries really are imported, inside functions: this is a guard against a check that scans nothing
    assert {"geff", "napari", "funtracks", "motile_tracker", "qtpy"} <= set().union(*inside_functions)


def test_the_editor_import_is_given_no_positions():
    source = SCRIPT.read_text(encoding="utf-8")
    assert '"pos"' not in source and "'pos'" not in source
    assert 'node_name_map={"time": "t", "seg_id": "nucleus_id"}' in source
