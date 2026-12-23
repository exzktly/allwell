"""The Z-stack work's shared helpers: one reading of the kept planes and the kept depth, and the guard that holds it.

H9a's half. ``util.acquisition_record.dataset_z`` reads a record's ``z_plane_indices_kept`` once and returns ``kept`` (a
tuple of acquisition indices, or ``None``), ``kept_differs`` (some timepoint is cut and no one list describes the
dataset) and ``kept_depth`` (the depth the files hold); every reader of the key goes through them, and no module
outside ``util/acquisition_record.py`` indexes the raw key of a ``dataset_z`` result (the guard below).

Later H9 rows add their helpers' tests to this file.
"""
from __future__ import annotations

import ast
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests._repo_scan import parse_source, python_sources, rel
from util.acquisition_record import (
    dataset_z, held_planes, new_record, new_timepoint, normalised_kept, timepoint_depth, write_record_file,
)

KEY = "z_plane_indices_kept"


def _record(*timepoints: dict) -> dict:
    """A valid record with one tile per timepoint ``t0``, ``t1``, ...; each dict holds that timepoint's Z keys."""
    record = new_record(source_files=["a.czi"])
    for n, z in enumerate(timepoints):
        meta = new_timepoint()
        meta.update(z)
        record["timepoints"][f"t{n}"] = meta
        record["tiles"].append({"well": "A01", "field": "f0", "timepoint": f"t{n}", "mosaic_xy_px": None,
                                "stage_xy_um": None, "source_file": "a.czi"})
    return record


CUT = {"z_import": "kept", "z_planes": 11, KEY: [2, 4, 6, 8, 10]}
UNCUT = {"z_import": "kept", "z_planes": 11, KEY: None}
#: A Concatenate of two cut datasets: the same planes kept, from stacks of 11 and of 12.
SAME_CUT_DIFFERENT_DEPTH = ({"z_import": "kept", "z_planes": 11, KEY: [2, 4, 6]},
                            {"z_import": "kept", "z_planes": 12, KEY: [2, 4, 6]})

#: name -> (timepoints, kept, kept_differs, kept_depth). The right answer differs from what a reader that returns the raw
#: list, ignores a disagreement, or counts ``z_planes`` instead would say, case by case.
CASES = {
    "cut": ((CUT,), (2, 4, 6, 8, 10), False, 5),
    "uncut": ((UNCUT,), None, False, 11),
    "mixed timepoints (cut and uncut)": ((CUT, UNCUT), None, True, 11),
    "timepoints keep different planes": ((CUT, {**CUT, KEY: [1, 3, 5, 7, 9]}), None, True, 11),
    "kept agrees, z_planes differs": (SAME_CUT_DIFFERENT_DEPTH, (2, 4, 6), False, 3),
    "no Z keys at all": (({},), None, False, None),
    "no timepoints": ((), None, False, None),
}


@pytest.mark.parametrize("name", sorted(CASES))
def test_dataset_z_reads_the_kept_planes_once(name):
    timepoints, kept, differs, depth = CASES[name]
    z = dataset_z(_record(*timepoints))
    assert z["kept"] == kept and (z["kept"] is None or isinstance(z["kept"], tuple))
    assert z["kept_differs"] is differs
    assert z["kept_depth"] == depth


def test_a_record_less_dataset_has_no_kept_planes():
    for nothing in (None, {}):
        z = dataset_z(nothing)
        assert (z["kept"], z["kept_differs"], z["kept_depth"], z["agreed"]) == (None, False, None, True)


def test_the_raw_list_is_not_a_key_of_the_reading():
    """A consumer that wants the kept planes has ``kept``; a second spelling is how a second normalisation starts."""
    assert KEY not in dataset_z(_record(CUT))


@pytest.mark.parametrize("value, expected", [
    ([2, 4], (2, 4)), ((2, 4), (2, 4)), ([], None), (None, None), ([2, "4"], None), ([2, True], None),
    ([-1, 2], None), ("24", None), (3, None),
])
def test_normalised_kept(value, expected):
    assert normalised_kept(value) == expected


def test_held_planes_and_timepoint_depth_are_one_rule():
    assert held_planes((2, 4, 6, 8, 10), 5) == [2, 4]
    assert held_planes(None, 3) == [0, 1, 2]
    meta = {"z_planes": 11, KEY: [2, 4, 6, 8, 10], "z_planes_by_channel": {"GFP": 11, "BF": 1, " Cy5 ": 5}}
    assert timepoint_depth(meta) == 5                          # no channel: the dataset's depth, cut
    assert timepoint_depth(meta, "gfp") == 5
    assert timepoint_depth(meta, "BF") == 1                    # one plane: nothing to cut
    assert timepoint_depth(meta, "cy5") == 2                   # kept indices below this channel's own depth (2, 4)
    assert timepoint_depth(meta, "DAPI") == 5                  # an unnamed channel has z_planes
    assert timepoint_depth({"z_planes": 11}, "GFP") == 11
    assert timepoint_depth({}) is None and timepoint_depth(None) is None and timepoint_depth({"z_planes": 0}) is None


# ── every reader of the key, on one record, answers from the same reading ────────────────────────────────────────────
def _dataset(tmp_path: Path, timepoints) -> Path:
    write_record_file(tmp_path / "in" / "acquisition.json", _record(*timepoints))
    return tmp_path


def _ctx(data_dir: Path):
    return SimpleNamespace(state=SimpleNamespace(dataset=SimpleNamespace(data_dir=data_dir), review_image=None))


@pytest.mark.parametrize("name", sorted(CASES))
def test_every_reader_agrees_with_dataset_z(tmp_path, name):
    from datasets.core.dataset_paths import DatasetPaths, dataset_depth
    from pipeline.zstack_record import recorded_plane_kept, recorded_planes_differ
    from review.data.dataset_dims import source_planes
    from review.features.nanowell.collect import _z_record_and_kept
    from services.input_resolution_service import _record_z

    timepoints, kept, differs, depth = CASES[name]
    if not timepoints:
        pytest.skip("a record with no timepoints cannot be written")
    root = _dataset(tmp_path, timepoints)
    assert recorded_plane_kept(root / "in") == kept
    assert recorded_planes_differ(root / "in") is differs
    assert _z_record_and_kept(root)[1] == kept
    planes_kept, planes_subset = _record_z(root / "in")[4:]
    assert planes_kept == kept and planes_subset is (kept is not None or differs)
    assert source_planes(_ctx(root))[0] == kept
    if timepoints != ({},):
        assert dataset_depth(DatasetPaths(root, root / "in", root / "out"), read_images=False)[0] == depth


def test_source_planes_does_not_refuse_timepoints_that_keep_the_same_planes_but_state_different_depths(tmp_path):
    """The measured divergence (audit A1): a Concatenate of two cut datasets states ``z_planes`` 11 and 12 and the same
    kept planes. Review refused the record (``(None, None)``) and numbered pages from 1 while the run read the kept list.
    The planes are known; the acquired total is not (``dataset_z``: timepoints that disagree give ``None``), so the
    numbers are the acquisition's and the chip states no total rather than one of the two."""
    from review.data.dataset_dims import original_numbers, source_numbering, source_planes

    root = _dataset(tmp_path, SAME_CUT_DIFFERENT_DEPTH)
    assert source_planes(_ctx(root)) == ((2, 4, 6), None)
    assert source_numbering(_ctx(root), 3) == ((3, 5, 7), None)
    assert original_numbers((2, 4, 6), 3) == (3, 5, 7)


@pytest.mark.parametrize("name, expected", [
    ("cut", ((2, 4, 6, 8, 10), 11)),
    ("uncut", (None, None)),
    ("mixed timepoints (cut and uncut)", (None, None)),
    ("timepoints keep different planes", (None, None)),
    ("no Z keys at all", (None, None)),
])
def test_source_planes_by_case(tmp_path, name, expected):
    from review.data.dataset_dims import source_planes

    assert source_planes(_ctx(_dataset(tmp_path, CASES[name][0]))) == expected


def test_source_planes_of_a_dataset_with_no_record(tmp_path):
    from review.data.dataset_dims import source_planes

    assert source_planes(_ctx(tmp_path)) == (None, None)


def test_a_cut_dataset_reads_of_its_acquired_depth_in_pipeline_info():
    """``pipeline_info_z_rows`` reads ``kept``: five kept of eleven acquired is ``5 of 11``, not ``5``."""
    from review.domain.z_view import pipeline_info_z_rows

    rows = dict(pipeline_info_z_rows({"planes_total": 5, "handling": None}, _record(CUT)))
    assert rows["Z planes"] == "5 of 11"


def test_the_expected_depth_of_a_channel_is_timepoint_depth():
    from datasets.validate.validate_compute import _expected_depth

    record = _record({**CUT, "z_planes_by_channel": {"GFP": 11, "BF": 1}})
    assert _expected_depth(record, "GFP", "t0") == 5
    assert _expected_depth(record, "bf", "t0") == 1
    assert _expected_depth(record, "DAPI", "t0") == 5


def test_a_merged_timepoint_of_unequal_depths_states_no_acquired_depth():
    from util.acquisition_record import merge_plate_records

    first, second = _record(CUT), _record({**UNCUT})
    merged = merge_plate_records(first, second, {"A01": "B01"})
    meta = merged["timepoints"]["t0"]
    assert meta["z_planes"] is None and meta[KEY] is None            # 5 held against 11: no depth for the whole plate


# ── the guard ────────────────────────────────────────────────────────────────────────────────────────────────────────
# No function is exempt: nothing outside util/acquisition_record.py has a reason to read the raw list.


def _is_dataset_z_call(node: ast.AST) -> bool:
    return (isinstance(node, ast.Call)
            and ((isinstance(node.func, ast.Name) and node.func.id == "dataset_z")
                 or (isinstance(node.func, ast.Attribute) and node.func.attr == "dataset_z")))


def _reads_dataset_z(node: ast.AST) -> bool:
    return any(_is_dataset_z_call(n) for n in ast.walk(node))


def offenders_in(source, path: str) -> list[str]:
    """Every place *source* indexes ``z_plane_indices_kept`` of a ``dataset_z`` result: ``dataset_z(r)[KEY]``,
    ``dataset_z(r).get(KEY)`` or the same through a name the function bound from ``dataset_z(...)``."""
    tree = source if isinstance(source, ast.Module) else ast.parse(source, path)
    out: list[str] = []
    scopes = [tree] + [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
    seen: set[int] = set()
    for scope in scopes:
        owner = getattr(scope, "name", "<module>")
        bound = {t.id for n in ast.walk(scope) if isinstance(n, ast.Assign) and _reads_dataset_z(n.value)
                 for t in n.targets if isinstance(t, ast.Name)}

        def of_result(value: ast.AST) -> bool:
            return _is_dataset_z_call(value) or (isinstance(value, ast.Name) and value.id in bound)

        for n in ast.walk(scope):
            hit = ((isinstance(n, ast.Subscript) and of_result(n.value)
                    and isinstance(n.slice, ast.Constant) and n.slice.value == KEY)
                   or (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "get"
                       and of_result(n.func.value) and n.args
                       and isinstance(n.args[0], ast.Constant) and n.args[0].value == KEY))
            if hit and id(n) not in seen:
                seen.add(id(n))
                out.append(f"{path}:{n.lineno} reads {KEY!r} of a dataset_z result in {owner}; use its `kept` "
                           "(or `kept_differs`, `kept_depth`)")
    return out


def test_no_module_reads_the_raw_kept_list_of_a_dataset_z_result():
    found: list[str] = []
    for path in python_sources():
        if rel(path) == "util/acquisition_record.py":
            continue
        found.extend(offenders_in(parse_source(path), rel(path)))
    assert not found, "\n".join(found)

