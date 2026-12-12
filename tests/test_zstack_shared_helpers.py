"""The Z-stack work's shared helpers: one reading of the kept planes and the kept depth, and the guard that holds it.

H9a's half. ``util.acquisition_record.dataset_z`` reads a record's ``z_plane_indices_kept`` once and returns ``kept`` (a
tuple of acquisition indices, or ``None``), ``kept_differs`` (some timepoint is cut and no one list describes the
dataset) and ``kept_depth`` (the depth the files hold); every reader of the key goes through them, and no module
outside ``util/acquisition_record.py`` indexes the raw key of a ``dataset_z`` result (the guard below).

Later H9 rows add their helpers' tests to this file, one section per row (H9b's follows H9a's, H9f's follows H9b's).
"""
from __future__ import annotations

import ast
import io
import zipfile
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import tifffile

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
    "empty kept list": (({**UNCUT, KEY: []},), None, False, 11),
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
    if len(timepoints) == 1 and timepoints[0].get("z_import") == "kept":
        from datasets.validate.validate_compute import _expected_depth

        assert _expected_depth(_record(*timepoints), "GFP", "t0") == depth     # an empty list is no cut: the acquired depth


def test_source_planes_does_not_refuse_timepoints_that_keep_the_same_planes_but_state_different_depths(tmp_path):
    """The measured divergence (audit A1): a Concatenate of two cut datasets states ``z_planes`` 11 and 12 and the same
    kept planes. Review refused the record (``(None, None)``) and numbered pages from 1 while the run read the kept list.
    The planes are known; the acquired total is not (``dataset_z``: timepoints that disagree give ``None``), so the
    numbers are the acquisition's and every surface prints the plane number alone, never a total made of the held page
    count (tracker §8a Q88); ``test_a_cut_dataset_of_unknown_acquired_depth_prints_no_total`` holds each surface."""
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
    ``dataset_z(r).get(KEY)`` or the same through a name bound from ``dataset_z(...)``.

    A hit is attributed to the function that holds it (the innermost one), and a name counts as a ``dataset_z`` result only
    inside the function that bound it (and the functions nested in that one, which close over it): ``z[KEY]`` on some other
    dict in another function is not a read of the reading."""
    tree = source if isinstance(source, ast.Module) else ast.parse(source, path)
    functions = (ast.FunctionDef, ast.AsyncFunctionDef)
    out: list[str] = []

    def own(scope: ast.AST):
        """The nodes of *scope* that are not inside a function nested in it."""
        stack = list(ast.iter_child_nodes(scope))
        while stack:
            n = stack.pop()
            yield n
            if not isinstance(n, functions):
                stack.extend(ast.iter_child_nodes(n))

    def visit(scope: ast.AST, owner: str, inherited: frozenset[str]) -> None:
        nodes = list(own(scope))
        bound = inherited | {t.id for n in nodes if isinstance(n, ast.Assign) and _reads_dataset_z(n.value)
                             for t in n.targets if isinstance(t, ast.Name)}

        def of_result(value: ast.AST) -> bool:
            return _is_dataset_z_call(value) or (isinstance(value, ast.Name) and value.id in bound)

        for n in nodes:
            hit = ((isinstance(n, ast.Subscript) and of_result(n.value)
                    and isinstance(n.slice, ast.Constant) and n.slice.value == KEY)
                   or (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "get"
                       and of_result(n.func.value) and n.args
                       and isinstance(n.args[0], ast.Constant) and n.args[0].value == KEY))
            if hit:
                out.append(f"{path}:{n.lineno} reads {KEY!r} of a dataset_z result in {owner}; use its `kept` "
                           "(or `kept_differs`, `kept_depth`)")
            if isinstance(n, functions):
                visit(n, n.name, bound)

    visit(tree, "<module>", frozenset())
    return out


def test_no_module_reads_the_raw_kept_list_of_a_dataset_z_result():
    found: list[str] = []
    for path in python_sources():
        if rel(path) == "util/acquisition_record.py":
            continue
        found.extend(offenders_in(parse_source(path), rel(path)))
    assert not found, "\n".join(found)



# ── a cut dataset whose acquired depth is not known prints no total (tracker §8a Q88) ───────────────────────────────
#: The two records that give ``source_planes`` ``(kept, None)``: timepoints that keep the same planes of stacks of different
#: depths, and one cut timepoint with no ``z_planes`` and a depth per channel (what ``filter_record_to_planes`` writes for
#: channels of different depths).
UNKNOWN_TOTAL_RECORDS = {
    "timepoints state different depths": SAME_CUT_DIFFERENT_DEPTH,
    "one timepoint, depth per channel": ({"z_import": "kept", "z_planes": None, KEY: [2, 4, 6],
                                          "z_planes_by_channel": {"GFP": 11, "BF": 12}},),
}


@pytest.fixture(params=sorted(UNKNOWN_TOTAL_RECORDS))
def _unknown_total(request, tmp_path):
    """``(numbers, total)`` of a 3-page file of the dataset, read the way every Review surface reads them."""
    from review.data.dataset_dims import source_numbering, source_planes

    ctx = _ctx(_dataset(tmp_path, UNKNOWN_TOTAL_RECORDS[request.param]))
    assert source_planes(ctx) == ((2, 4, 6), None)
    numbers, total = source_numbering(ctx, 3)
    assert (numbers, total) == ((3, 5, 7), None)
    return numbers, total


_PAGE3 = ("plane", 2)                                                  # the file's third page: acquisition plane 7
_MAX_RUN = {"handling": "max", "planes_total": 3}
_PLANE_RUN = {"handling": "plane", "plane_index": 4, "planes_total": 3}


def test_the_chip_of_a_plane_view_prints_no_total_when_the_acquired_depth_is_unknown(_unknown_total):
    """Page 3 of the file is acquisition plane 7; the held count (3) is not a total, so no surface says ``7 of 3``."""
    from review.domain.z_view import ZView, chip_text

    numbers, total = _unknown_total
    for extra in ({}, {"depth": 3}):
        assert chip_text(ZView(*_PAGE3), z_block=_MAX_RUN, field_record=None, numbers=numbers, source_total=total,
                         **extra) == "Plane 7 \u00b7 measured on max projection"


def test_the_chip_of_a_plane_run_prints_no_total_when_the_acquired_depth_is_unknown(_unknown_total):
    from review.domain.z_view import ZView, chip_text

    numbers, total = _unknown_total
    assert (chip_text(ZView(*_PAGE3), z_block=_PLANE_RUN, field_record=None, numbers=numbers, source_total=total)
            == "Plane 7 \u00b7 not measured (measured on plane 5)")


def test_the_tuning_sentence_prints_no_total_when_the_acquired_depth_is_unknown(_unknown_total):
    from review.domain.z_view import ZView, tuning_text

    numbers, total = _unknown_total
    assert (tuning_text(ZView(*_PAGE3), z_block=_MAX_RUN, field_record=None, numbers=numbers, source_total=total)
            == "Tuning on plane 7; the run measured on max projection.")


def test_the_image_table_label_prints_no_total_when_the_acquired_depth_is_unknown(_unknown_total):
    from review.domain.z_view import ZView, label_token

    numbers, total = _unknown_total
    assert label_token(ZView(*_PAGE3), z_block=_MAX_RUN, field_record=None, numbers=numbers, source_total=total) == "Z:7"


def test_a_cut_dataset_of_known_acquired_depth_still_prints_it():
    """The other side of the same rule: with the total known (or no numbering at all) the total is printed as before."""
    from review.domain.z_view import ZView, chip_text, label_token

    page3, block = ZView("plane", 2), {"handling": "max", "planes_total": 3}
    assert chip_text(page3, z_block=block, field_record=None, numbers=(3, 5, 7), source_total=11) \
        == "Plane 7 of 11 · measured on max projection"
    assert chip_text(page3, z_block=block, field_record=None) == "Plane 3 of 3 · measured on max projection"
    assert label_token(page3, z_block=block, field_record=None, numbers=(3, 5, 7), source_total=11) == "Z:7/11"


def test_the_bar_readout_of_a_cut_dataset_of_unknown_acquired_depth_is_the_plane_number(qtbot, _unknown_total):
    from review.core.app_state import AppState
    from review.core.z_bar_view import ZBar
    from review.domain.z_view import ZView

    numbers, total = _unknown_total
    bar = ZBar(SimpleNamespace(state=AppState()), shared=False)
    qtbot.addWidget(bar)
    bar.set_planes(3, numbers=numbers, total=total)
    bar.set_view(ZView("plane", 2))
    assert bar.scrubber.readout.text() == "7"
    bar.set_planes(3, numbers=numbers, total=11)
    assert bar.scrubber.readout.text() == "7 / 11"


def test_the_triage_end_plane_row_of_a_cut_dataset_of_unknown_acquired_depth_names_the_number_alone(_unknown_total):
    from review.features.home.triage.collect import _focus_edge_detail

    numbers, total = _unknown_total
    kept = (2, 4, 6)
    z = {"handling": "best_focus"}
    last = _focus_edge_detail({"best_focus_plane_index": 6, "z_planes": 3}, z, kept, total)
    assert last == "Best focus on the last plane (7). The stack may have missed focus."
    ranged = _focus_edge_detail({"best_focus_plane_index": 4, "z_planes": 3}, {"handling": "best_focus", "range_index": [2, 4]},
                                kept, total)
    assert ranged.startswith("Best focus on the last plane measured (5). ")
    assert _focus_edge_detail({"best_focus_plane_index": 6, "z_planes": 3}, z, kept, 11).startswith(
        "Best focus on the last plane (7 of 11).")


# The surfaces that are given the kept planes and the acquired count rather than page numbers (tracker §8a Q88).
_ALL_THREE = {"handling": "max", "planes_total": 3, "plane_indices": [2, 4, 6]}
_TWO_OF_THREE = {"handling": "max", "planes_total": 3, "plane_indices": [2, 4]}
_ONE_PLANE = {"handling": "plane", "plane_index": 4, "planes_total": 3}


@pytest.fixture(params=sorted(UNKNOWN_TOTAL_RECORDS))
def _unknown_record(request):
    return _record(*UNKNOWN_TOTAL_RECORDS[request.param])


def test_pipeline_info_planes_used_prints_no_total_when_the_acquired_depth_is_unknown(_unknown_record):
    from review.domain.z_view import pipeline_info_z_rows

    assert dict(pipeline_info_z_rows(_ALL_THREE, _unknown_record))["Planes used"] == "3, 5, 7"
    known = dict(pipeline_info_z_rows({"handling": "max", "planes_total": 5, "plane_indices": [2, 4]}, _record(CUT)))
    assert known["Planes used"] == "3, 5 of 11"


def test_the_tiles_note_prints_no_total_when_the_acquired_depth_is_unknown(_unknown_total):
    from review.domain.z_view import tiles_note

    kept, total = (2, 4, 6), _unknown_total[1]          # ``source_planes`` of the record, which the fixture asserts
    assert tiles_note(_ONE_PLANE, kept, total) == "Tiles show the measured image (plane 5)."
    assert tiles_note(_TWO_OF_THREE, kept, total) == "Tiles show the measured image (max of 2 planes)."
    one_of_five = {"handling": "plane", "plane_index": 4, "planes_total": 5}
    assert tiles_note(one_of_five, (2, 4, 6, 8, 10), 11) == "Tiles show the measured image (plane 5 of 11)."


def test_the_nanowell_sentence_prints_no_total_when_the_acquired_depth_is_unknown(_unknown_record):
    from review.domain.z_view import nanowell_z_sentence

    head = "Wells located on each tile's best-focus phase plane; GFP measured on "
    assert nanowell_z_sentence(_ONE_PLANE, "GFP", _unknown_record) == head + "plane 5."
    assert nanowell_z_sentence(_TWO_OF_THREE, "GFP", _unknown_record) == head + "max projection (planes 3, 5)."
    assert nanowell_z_sentence(_ALL_THREE, "GFP", _unknown_record) == head + "max projection (planes 3, 5, 7)."
    cut = nanowell_z_sentence({"handling": "plane", "plane_index": 4, "planes_total": 5}, "GFP", _record(CUT))
    assert cut == head + "plane 5 of 11."


# ═════════════════════════════════════════════════════════════════════════════════════════════════════════════════════
# H9b -- one TIFF header, one page-0 read, one exact cast back (audit A4, A8, A9)
# ═════════════════════════════════════════════════════════════════════════════════════════════════════════════════════

ROWS, COLUMNS = 16, 20


def _tif(array: np.ndarray, **kw) -> bytes:
    buf = io.BytesIO()
    tifffile.imwrite(buf, array, **kw)
    return buf.getvalue()


def _grey() -> bytes:
    return _tif(np.arange(ROWS * COLUMNS, dtype=np.uint16).reshape(ROWS, COLUMNS))


def _multipage() -> bytes:
    planes = np.stack([np.full((ROWS, COLUMNS), 10 * (i + 1), dtype=np.uint8) for i in range(4)])
    return _tif(planes, photometric="minisblack")


def _planar_colour(equal: bool = True) -> bytes:
    """A planar RGB page: its ``page.shape`` is ``(3, ROWS, COLUMNS)``, which a 3-page stack's would be too."""
    rgb = np.stack([np.full((ROWS, COLUMNS), 7 + (0 if equal else 5 * c), dtype=np.uint8) for c in range(3)])
    return _tif(rgb, photometric="rgb", planarconfig="separate")


def _z_and_c() -> bytes:
    """A member whose axes the reader will not guess at: a Z axis and a channel axis (CZYX)."""
    return _tif(np.zeros((2, 3, ROWS, COLUMNS), dtype=np.uint8), photometric="minisblack", metadata={"axes": "CZYX"})


def test_the_planar_colour_fixture_is_the_trap():
    """The member the helper exists for: the page's own shape leads with the colour planes."""
    with tifffile.TiffFile(io.BytesIO(_planar_colour())) as tif:
        assert tuple(tif.pages[0].shape) == (3, ROWS, COLUMNS)


@pytest.mark.parametrize("make, depth, dtype", [
    (_grey, 1, np.uint16),
    (_multipage, 4, np.uint8),
    (_planar_colour, 1, np.uint8),
])
def test_stack_header_of_grey_multipage_and_planar_colour(make, depth, dtype):
    from pipeline.zstack import stack_header

    assert stack_header(make()) == (ROWS, COLUMNS, np.dtype(dtype), depth)


def test_stack_header_takes_a_path_a_file_and_an_open_source(tmp_path):
    from pipeline.zstack import open_stack, stack_header

    path = tmp_path / "m.tif"
    path.write_bytes(_multipage())
    want = (ROWS, COLUMNS, np.dtype(np.uint8), 4)
    assert stack_header(path) == want
    assert stack_header(str(path)) == want
    with open(path, "rb") as fh:
        assert stack_header(fh) == want
    with open_stack(path) as st:
        assert stack_header(st) == want


def test_stack_header_refuses_what_every_other_read_refuses():
    from pipeline.zstack import stack_header

    with pytest.raises(ValueError, match="Z axis and a channel axis"):
        stack_header(_z_and_c())


def _archive(tmp_path, **members: bytes):
    path = tmp_path / "well.zip"
    with zipfile.ZipFile(path, "w") as zf:
        for name, data in members.items():
            zf.writestr(name, data)
    return path


def test_a_planar_colour_member_is_rows_by_columns_at_every_header_peek(tmp_path):
    """The sites disagreed (audit A4): ``tracking._header`` gave ``(3, 16, 20)``, ``_tile_shape`` ``(16, 20)``."""
    from pipeline import tracking
    from review.features.nanowell.full_montage_compute import _tile_shape

    path = _archive(tmp_path, **{"c.tif": _planar_colour(), "g.tif": _grey(), "s.tif": _multipage()})
    with zipfile.ZipFile(path) as zf:
        assert tracking._header(zf, "c.tif") == ((ROWS, COLUMNS), np.dtype(np.uint8))
        assert tracking._header(zf, "g.tif") == ((ROWS, COLUMNS), np.dtype(np.uint16))
        assert tracking._raw_header(zf, "c.tif") == ((ROWS, COLUMNS), np.dtype(np.uint8), 1)
        assert tracking._raw_header(zf, "s.tif") == ((ROWS, COLUMNS), np.dtype(np.uint8), 4)
    for member in ("c.tif", "g.tif", "s.tif"):
        assert _tile_shape(path, member) == (ROWS, COLUMNS)


def test_a_raw_member_the_reader_would_not_guess_at_is_a_skipped_field(tmp_path):
    from pipeline.tracking import FieldSkipped, _raw_header

    path = _archive(tmp_path, **{"x.tif": _z_and_c()})
    with zipfile.ZipFile(path) as zf, pytest.raises(FieldSkipped, match="x.tif"):
        _raw_header(zf, "x.tif")


@pytest.mark.parametrize("make, want", [
    (_grey, np.arange(ROWS * COLUMNS, dtype=np.uint16).reshape(ROWS, COLUMNS)),
    (_multipage, np.full((ROWS, COLUMNS), 10, dtype=np.uint8)),
    (_planar_colour, np.full((ROWS, COLUMNS), 7, dtype=np.uint8)),
])
def test_read_page0_2d_is_page_zero_in_its_own_dtype(make, want):
    from pipeline.zstack import read_page0_2d

    got = read_page0_2d(make(), "member.tif")
    assert got.dtype == want.dtype and got.shape == (ROWS, COLUMNS)
    assert np.array_equal(got, want)


def test_read_page0_2d_refuses_a_colour_image_whose_planes_differ_naming_it():
    from pipeline.zstack import ColourImageError, read_page0_2d

    with pytest.raises(ColourImageError, match="member.tif"):
        read_page0_2d(_planar_colour(equal=False), "member.tif")


def test_every_page0_reader_is_that_one_read(tmp_path):
    """The four copies (A8) agree with it on each kind of member, planar colour (the one that differs by shape) included."""
    from pipeline.auto_threshold import _read_one_plane
    from pipeline.io import load_2d_gray_with_ceiling
    from pipeline.nanowell_tiles import read_native
    from pipeline.tracking import _read_raw_plane
    from pipeline.zstack import read_page0_2d

    for make in (_grey, _multipage, _planar_colour):
        data = make()
        want = read_page0_2d(data, "m.tif")
        assert np.array_equal(read_native(data), want) and read_native(data).dtype == want.dtype
        assert np.array_equal(_read_one_plane(data, "m.tif"), want)
        image, ceiling = load_2d_gray_with_ceiling(io.BytesIO(data))
        assert np.array_equal(image, want.astype(np.float32)) and ceiling == float(np.iinfo(want.dtype).max)
        path = _archive(tmp_path, **{"m.tif": data})
        with zipfile.ZipFile(path) as zf:
            plane, _index = _read_raw_plane(zf, "m.tif", (ROWS, COLUMNS), None)
        assert np.array_equal(plane, want) and plane.dtype == want.dtype


def test_native_dtype_casts_back_only_when_exact():
    from pipeline.zstack import native_dtype

    whole = np.array([[0, 5], [65535, 300]], dtype=np.float32)
    back = native_dtype(whole, np.uint16)
    assert back.dtype == np.uint16 and np.array_equal(back, whole)

    mean = np.array([[0.5, 5.0]], dtype=np.float32)          # the mean of two planes: not an integer
    kept = native_dtype(mean, np.uint16)
    assert kept.dtype == np.float32 and kept is mean

    over = np.array([[70000.0]], dtype=np.float32)           # does not fit the member's dtype
    assert native_dtype(over, np.uint16).dtype == np.float32


def test_a_reduced_member_comes_back_in_its_dtype_through_the_one_cast(tmp_path):
    from pipeline.tracking import _read_raw_plane
    from pipeline.zstack import ZSpec

    path = _archive(tmp_path, **{"s.tif": _multipage()})
    with zipfile.ZipFile(path) as zf:
        plane, _ = _read_raw_plane(zf, "s.tif", (ROWS, COLUMNS), ZSpec("max"))
        assert plane.dtype == np.uint8 and int(plane[0, 0]) == 40
        mean, _ = _read_raw_plane(zf, "s.tif", (ROWS, COLUMNS), ZSpec("mean"))
        assert mean.dtype == np.float32 and float(mean[0, 0]) == 25.0


# -- the guard: nothing outside pipeline/zstack.py reads a TIFF header for a shape ------------------------------------

#: The module that owns the header read, and the functions elsewhere that read one for a shape anyway, each with why.
HEADER_HOME = "pipeline/zstack.py"
HEADER_EXEMPT: dict[str, str] = {
    "pipeline/ome_explode.py::read_ome_layout": (
        "The OME converter reads the whole-file series layout (axes and the plate's ordered shape) of a single "
        "multi-series OME-TIFF it is exploding into per-well files; that is a file's series shape, not the size "
        "of one page of a member the pipeline reads, so it has no page-0 shape for stack_header to answer."
    ),
}


def _is_attr(node: ast.AST, name: str) -> bool:
    return isinstance(node, ast.Attribute) and node.attr == name


def _pages_or_series(node: ast.AST, bound: dict[str, str] | None = None) -> str | None:
    """``"pages"`` / ``"series"`` when *node* is ``<x>.pages`` / ``<x>.series`` (optionally indexed or wrapped in
    ``iter`` / ``list`` / ``enumerate``) or a name *bound* to one, else ``None``."""
    if isinstance(node, ast.Call) and node.args and isinstance(node.func, ast.Name) \
            and node.func.id in ("iter", "list", "enumerate"):
        return _pages_or_series(node.args[0], bound)
    if isinstance(node, ast.Subscript):
        return _pages_or_series(node.value, bound)
    if isinstance(node, ast.Name) and bound and node.id in bound:
        return bound[node.id]
    for name in ("pages", "series"):
        if _is_attr(node, name):
            return name
    return None


def _header_reads(tree: ast.AST) -> list[tuple[str, int, str]]:
    """``(function, line, what)`` of each ``.imagelength`` / ``.imagewidth``, each ``<x>.pages[0]``, and each
    ``.shape`` of a TIFF page or series: ``<x>.series[i].shape``, ``<x>.pages[i].shape``, and ``.shape`` of a name
    (or an item of one) bound by ``for page in <x>.pages`` or ``name = list(<x>.series)`` in the same function."""
    found: list[tuple[str, int, str]] = []

    def visit(node: ast.AST, scope: str, bound: dict[str, str]) -> None:
        for child in ast.iter_child_nodes(node):
            inner, inner_bound = scope, bound
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                inner = f"{scope}.{child.name}" if scope else child.name
                inner_bound = {}
            if isinstance(child, (ast.For, ast.AsyncFor)) and isinstance(child.target, ast.Name) \
                    and _pages_or_series(child.iter, bound):
                bound[child.target.id] = _pages_or_series(child.iter, bound)
            if isinstance(child, ast.Assign) and len(child.targets) == 1 and isinstance(child.targets[0], ast.Name) \
                    and _pages_or_series(child.value, bound):
                bound[child.targets[0].id] = _pages_or_series(child.value, bound)
            if isinstance(child, ast.Attribute) and child.attr in ("imagelength", "imagewidth"):
                found.append((scope, child.lineno, child.attr))
            if (isinstance(child, ast.Subscript) and isinstance(child.value, ast.Attribute)
                    and child.value.attr == "pages" and isinstance(child.slice, ast.Constant)
                    and child.slice.value == 0):
                found.append((scope, child.lineno, "pages[0]"))
            if _is_attr(child, "shape"):
                kind = _pages_or_series(child.value, bound)
                if kind and (isinstance(child.value, ast.Subscript) or isinstance(child.value, ast.Name)):
                    found.append((scope, child.lineno, f"{kind} .shape"))
            visit(child, inner, inner_bound)

    visit(tree, "", {})
    return found


def _offenders() -> list[str]:
    out = []
    for path in python_sources():
        if rel(path) == HEADER_HOME:
            continue
        for scope, line, what in _header_reads(parse_source(path)):
            if f"{rel(path)}::{scope}" not in HEADER_EXEMPT:
                out.append(f"{rel(path)}:{line} {scope or '<module>'} reads {what}")
    return out


def test_no_module_outside_zstack_reads_a_header_for_a_shape():
    offenders = _offenders()
    assert not offenders, (
        f"{len(offenders)} read(s) of a TIFF page's size outside {HEADER_HOME}: " + "; ".join(offenders)
        + ". Call pipeline.zstack.stack_header(data) -> (rows, columns, dtype, depth); a planar colour page's "
        "`shape` leads with its colour planes, and the sites that read it by hand disagreed (audit A4)."
    )


def test_the_header_exemptions_are_live():
    seen = {f"{rel(p)}::{scope}" for p in python_sources() if rel(p) != HEADER_HOME
            for scope, _line, _what in _header_reads(parse_source(p))}
    dead = sorted(set(HEADER_EXEMPT) - seen)
    assert not dead, f"exemption(s) naming no header read: {dead}"
    assert all(len(reason) > 20 for reason in HEADER_EXEMPT.values())


def test_the_header_guard_sees_each_spelling():
    src = (
        "def a(tif):\n    return tif.pages[0].imagelength\n"
        "def b(page):\n    return page.imagewidth\n"
        "def c(tif):\n    return tif.pages[0].shape\n"
        "def d(pages):\n    return pages[0]\n"
    )
    got = [(scope, what) for scope, _line, what in _header_reads(ast.parse(src))]
    assert got == [("a", "imagelength"), ("a", "pages[0]"), ("b", "imagewidth"), ("c", "pages .shape"), ("c", "pages[0]")]


# ═════════════════════════════════════════════════════════════════════════════════════════════════════════════════════
# H9f: one set of Z words (audit A12 to A17 and A24)
# ═════════════════════════════════════════════════════════════════════════════════════════════════════════════════════
from util.z_words import depth_range, lower_first, ordinal, plane_list, planes_phrase, planes_range  # noqa: E402


@pytest.mark.parametrize("n, expected", [
    (1, "1st"), (2, "2nd"), (3, "3rd"), (4, "4th"), (10, "10th"), (11, "11th"), (12, "12th"), (13, "13th"), (14, "14th"),
    (20, "20th"), (21, "21st"), (22, "22nd"), (23, "23rd"), (101, "101st"), (111, "111th"), (112, "112th"), (113, "113th"),
])
def test_ordinal_takes_th_in_the_teens_and_only_there(n, expected):
    assert ordinal(n) == expected


@pytest.mark.parametrize("count, shallowest, expected", [
    (11, None, "11 Z-planes"), (1, None, "1 Z-plane"), (5, 5, "5 Z-planes"), (5, 3, "3 to 5 Z-planes"),
    (5, 0, "5 Z-planes"),
])
def test_planes_phrase_is_the_one_count(count, shallowest, expected):
    assert planes_phrase(count, shallowest) == expected


def test_depth_range_and_planes_range_and_lower_first():
    assert depth_range(5, 3) == "3 to 5" and depth_range(5) == "5" and depth_range(5, 5) == "5"
    assert planes_range(3, 9) == "planes 3 to 9"
    assert lower_first("Whole volume (3-D)") == "whole volume (3-D)"          # only the first letter moves
    assert lower_first("") == ""


@pytest.mark.parametrize("numbers, expected", [
    ([4], "plane 4"), ([3, 4], "planes 3 to 4"), ([3, 4, 5], "planes 3 to 5"), ([3, 5, 7], "planes 3, 5, 7"),
    ([7, 3, 5], "planes 3, 5, 7"),                       # the words do not depend on the order given
])
def test_plane_list_words_a_run_as_a_range_and_the_rest_as_a_list(numbers, expected):
    assert plane_list(numbers) == expected


def test_plane_words_numbers_indices_and_agrees_with_plane_list():
    from pipeline.zstack import plane_words

    assert plane_words([3]) == "plane 4" and plane_words([2, 3, 4]) == "planes 3 to 5"
    assert plane_words([2, 4, 6]) == "planes 3, 5, 7"


# -- A12: every handling has one name, and every surface that names one reads it --------------------------------------
def test_every_handling_the_cli_takes_has_words():
    from pipeline.zstack import EVERY_PLANE, REDUCTIONS
    from pipeline.zstack_record import HANDLING_WORDS, handling_phrase, handling_words

    assert set(HANDLING_WORDS) == set(REDUCTIONS) | set(EVERY_PLANE)
    assert HANDLING_WORDS == {"max": "Max projection", "mean": "Mean projection", "best_focus": "Best-focus plane",
                              "plane": "One plane", "volume": "Whole volume (3-D)"}
    assert handling_words("volume") == "Whole volume (3-D)" and handling_phrase("volume") == "whole volume (3-D)"
    assert handling_phrase("best_focus") == "best-focus plane"


def test_the_analyze_card_offers_the_runs_own_words():
    from analyze import z_stack_controls as zc

    assert zc.HANDLINGS == (("max", "Max projection"), ("mean", "Mean projection"), ("best_focus", "Best-focus plane"),
                            ("plane", "One plane"))
    offered = [(o.value, o.label) for o in zc.MEASURE_ON.options if o.value is not None and not o.separator
               and not getattr(o, "heading", False)]
    assert offered == list(zc.HANDLINGS)


@pytest.fixture
def _renamed(monkeypatch):
    """Every handling's name changed to one that no literal in the tree spells, so a surface that kept its own copy shows."""
    from pipeline import zstack_record

    words = {"max": "Brightest", "mean": "Average", "best_focus": "Sharpest", "plane": "Single", "volume": "Solid"}
    monkeypatch.setattr(zstack_record, "HANDLING_WORDS", words)
    return words


def test_the_sentences_of_a_run_follow_the_one_table(_renamed):
    from pipeline.zstack_record import handling_phrase, setting_words, z_setting

    assert handling_phrase("best_focus") == "sharpest"
    assert setting_words(z_setting(opts={"z_handling": "max"})) == "Brightest"
    assert setting_words(z_setting(opts={"z_handling": "volume"})) == "Solid"


def test_the_dataset_tools_and_the_chip_follow_the_one_table(_renamed):
    from datasets.core import dataset_paths as dp
    from datasets.subset.subset_compute import analysed_plane_refusal
    from review.domain.z_view import ZView, chip_text, rest_handling_words

    block = {"handling": "best_focus", "planes_total": 11, "plane_indices": [2, 4, 6, 8], "range_index": [2, 8],
             "step_every": 2, "page0_wells": []}
    assert dp.z_measurement_phrase(("best_focus",)) == "sharpest" and dp.z_measurement_phrase(("max",)) == "brightest"
    assert dp.z_measurement_phrase(("volume", "3d")) == "solid"
    assert "the sharpest of planes 3 to 9, every 2nd" in analysed_plane_refusal({"z": block})
    assert "a brightest of planes 3 to 9" in analysed_plane_refusal({"z": {**block, "handling": "max"}})
    assert rest_handling_words({**block, "handling": "max"}) == "brightest of planes 3 to 9, every 2nd plane"
    record = {"best_focus_plane_index": 3}
    assert chip_text(ZView("max"), z_block=block, field_record=record) == "Max of 11 planes · measured on sharpest 4"
    assert chip_text(ZView("plane", 5), z_block=block, field_record=record) == (
        "Plane 6 of 11 · not measured (measured on sharpest 4)")
    assert chip_text(ZView("max"), z_block={**block, "handling": "mean"}, field_record=None) == (
        "Max of 11 planes · measured on average")


def test_the_image_table_offers_the_runs_words_for_a_projection(_renamed, monkeypatch):
    from review.data import dataset_dims
    from review.features.image_browser.image_table import builder_view

    monkeypatch.setattr(dataset_dims, "plane_options", lambda ctx: [])       # the planes below the projections: none
    assert [label for label, _token in builder_view._plane_choices(object())] == ["As measured", "Brightest", "Average"]


def test_the_wording_of_a_volume_run_has_no_second_literal(tmp_path):
    from review.domain.z_view import pipeline_info_z_rows

    rows = dict(pipeline_info_z_rows({"handling": "volume", "planes_total": 11, "page0_wells": []}, None))
    assert rows["Measured on"] == "Whole volume (3-D)"
    from review.domain.z_view import rest_handling_words

    assert rest_handling_words({"handling": "volume"}) == "whole volume (3-D)"      # `.lower()` made it "(3-d)"


# -- A13/A17: the receipt's words come from the same table and the same ordinal ----------------------------------------
@pytest.mark.parametrize("block, expected", [
    ({"handling": "volume", "planes_total": 11}, "Whole volume (3-D)"),
    ({"handling": "max", "planes_total": 11, "range_index": [2, 8], "step_every": 2},
     "Max projection · planes 3 to 9, every 2nd"),
    ({"handling": "mean", "planes_total": 30, "step_every": 22}, "Mean projection · every 22nd plane"),
    ({"handling": None, "planes_total": 11}, "Plane 1 (earlier version)"),
])
def test_the_home_receipt_words_a_run_from_the_shared_helpers(block, expected):
    from review.features.home.collect import _measured_on_row

    assert _measured_on_row({"z": block}, {})["value"] == expected


# -- A14: the page-0 clause is worded once -----------------------------------------------------------------------------
def test_the_page0_clause_is_one_wording_for_every_surface():
    from review.domain.z_view import mixed_clause, nanowell_z_sentence, page0_clause, tiles_note

    assert page0_clause(1) == "1 well on plane 1 (earlier version)"
    assert page0_clause(12) == "12 wells on plane 1 (earlier version)"
    block = {"handling": "max", "planes_total": 11, "plane_indices": list(range(11)), "page0_wells": ["A01", "B02"]}
    assert tiles_note(block).endswith("; 2 wells on plane 1 (earlier version).")
    assert nanowell_z_sentence(block, "").endswith("; 2 wells on plane 1 (earlier version).")
    assert mixed_clause(block, ["A01", "B02", "C03"]) == "2 wells on plane 1 (earlier version)"
    one = {**block, "page0_wells": ["A01"]}
    assert tiles_note(one).endswith("; 1 well on plane 1 (earlier version).")
    assert mixed_clause(one, ["A01", "C03"]) == "1 well on plane 1 (earlier version)"


def test_the_named_page0_wells_are_one_clause_for_subset_and_the_dataset_tools():
    from datasets.core.dataset_paths import PAGE0_WELLS_NAMED, page0_wells_clause, z_measurement_description
    from datasets.subset.subset_compute import analysed_plane_refusal

    wells = [f"A{n:02d}" for n in range(1, 11)]
    clause = page0_wells_clause(wells)
    assert PAGE0_WELLS_NAMED == 8
    assert clause == ("with 10 wells (A01, A02, A03, A04, A05, A06, A07, A08 and 2 more) "
                      "still measured on the first plane of each stack")
    assert page0_wells_clause(["B02"]) == "with 1 well (B02) still measured on the first plane of each stack"
    block = {"handling": "max", "planes_total": 11, "range_index": [0, 10], "page0_wells": wells}
    assert z_measurement_description({"z": block}).endswith(f", {clause}")
    assert f", {clause}. Planes cannot be removed" in analysed_plane_refusal({"z": block})


def test_every_surface_of_the_page0_clause_calls_the_one_function(monkeypatch):
    from review.domain import z_view

    monkeypatch.setattr(z_view, "page0_clause", lambda n: f"<{n} old>")
    block = {"handling": "max", "planes_total": 11, "plane_indices": list(range(11)), "page0_wells": ["A01", "B02"]}
    assert z_view.tiles_note(block).endswith("; <2 old>.")
    assert z_view.nanowell_z_sentence(block, "").endswith("; <2 old>.")
    assert z_view.mixed_clause(block, ["A01", "B02", "C03"]) == "<2 old>"


def test_every_surface_of_the_named_page0_wells_calls_the_one_function(monkeypatch):
    from datasets.core import dataset_paths
    from datasets.subset.subset_compute import analysed_plane_refusal

    monkeypatch.setattr(dataset_paths, "PAGE0_WELLS_NAMED", 2)
    wells = ["A01", "A02", "A03", "A04"]
    block = {"handling": "max", "planes_total": 11, "range_index": [0, 10], "page0_wells": wells}
    assert "with 4 wells (A01, A02 and 2 more) still measured" in dataset_paths.z_measurement_description({"z": block})
    assert "with 4 wells (A01, A02 and 2 more) still measured" in analysed_plane_refusal({"z": block})


# -- A16: one count, in every converter's log ------------------------------------------------------------------------
def test_a_depth_in_a_converter_log_is_a_count_and_not_a_literal_s():
    from pipeline.czi_read import CziLayout, z_description

    layout = CziLayout(size_z=11)
    assert z_description(layout, "kept") == ", 11 Z-planes, kept"
    assert z_description(layout, "max_projection") == ", 11 Z-planes max-projected"


def test_a_converters_depth_clause_is_the_shared_phrase():
    from pipeline.ome_explode import _z_note

    assert _z_note(11, 11, True) == ", 11 Z-planes kept"
    assert _z_note(3, 5, False) == ", 3 to 5 Z-planes max-projected (positions differ in depth; each is read for its own)"


def test_validate_and_the_import_readouts_count_depth_the_same_way():
    from datasets.ome_import.ome_import_compute import z_planes_phrase

    class Layout:
        def __init__(self, depths):
            self._d = depths

        def z_depths(self):
            return self._d

    assert z_planes_phrase(Layout((5, 5))) == "5 Z-planes" and z_planes_phrase(Layout((3, 5))) == "3 to 5 Z-planes"
    assert z_planes_phrase(Layout((1, 1))) == ""


# -- A24: the card's note and the pipeline's refusal for timepoints that keep different planes live together -----------
def test_the_two_sentences_for_timepoints_that_keep_different_planes_are_the_one_pair():
    from pipeline.zstack_record import PLANES_DIFFER, planes_differ_note

    assert planes_differ_note(11) == ("The timepoints of this dataset keep different planes of the 11 that were acquired, "
                                      "so plane numbers cannot be used.")
    assert planes_differ_note(None) == ("The timepoints of this dataset keep different planes of those that were acquired, "
                                        "so plane numbers cannot be used.")
    assert PLANES_DIFFER.startswith("The timepoints of this dataset keep different planes, so a plane number")


# -- the guard: the Z words are written in one place ------------------------------------------------------------------
#: The module that words a handling, and the places that carry one of its labels as a literal anyway, each with why.
HANDLING_LABELS = frozenset({"Max projection", "Mean projection", "Best-focus plane", "One plane", "Whole volume (3-D)"})
WORDS_HOME = {"pipeline/zstack_record.py", "util/z_words.py"}
WORD_EXEMPT: dict[str, str] = {
    "pipeline/run_report.py::page0_sentence": (
        "A per-well run-log marker. Its template, 'Z-planes' written out, is a roster entry of "
        "tests/test_every_well_marker_reaches_the_plate.py and the pattern services/pipeline_runner.py reads the run plate's row "
        "from, both of which read the template from this source line; the depth there is always above 1, so it never needs "
        "the singular."
    ),
    "review/core/z_bar_view.py::<module>": (
        "The Z bar's Show choices ('As measured', 'One plane', 'Max projection', 'Mean projection') are the bar's own "
        "controls, which tracker row H9d owns and rewrites with the bar's sync; they are not a run's handling words."
    ),
}


def _scoped_nodes(tree: ast.AST):
    """``(scope, node)`` for every node, *scope* being the dotted name of its enclosing function or class (``<module>``)."""
    stack: list[tuple[str, ast.AST]] = [("<module>", tree)]
    while stack:
        scope, node = stack.pop()
        for child in ast.iter_child_nodes(node):
            inner = scope
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                inner = child.name if scope == "<module>" else f"{scope}.{child.name}"
            yield scope, child
            stack.append((inner, child))


def _word_violations(tree: ast.AST, *, handling_labels: bool = True) -> list[tuple[str, int, str]]:
    """``(scope, line, what)`` of each hand-written Z word: an ordinal suffix table, a literal ``Z-plane(s)``, a count built
    by hand in front of ``Z-plane``, a ``Z-plane``/``Z-planes`` chosen by a condition, and (when *handling_labels*) a
    handling's label as a whole string."""
    found = []
    for scope, node in _scoped_nodes(tree):
        if isinstance(node, ast.Dict):
            keys = [k.value for k in node.keys if isinstance(k, ast.Constant)]
            values = [v.value for v in node.values if isinstance(v, ast.Constant)]
            if {1, 2, 3} <= set(keys) and {"st", "nd", "rd"} <= set(values):
                found.append((scope, node.lineno, "an ordinal suffix table"))
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            if "Z-plane(s)" in node.value:
                found.append((scope, node.lineno, "a literal 'Z-plane(s)'"))
            if handling_labels and node.value in HANDLING_LABELS:
                found.append((scope, node.lineno, f"the handling label {node.value!r}"))
        if isinstance(node, ast.JoinedStr):
            for first, second in zip(node.values, node.values[1:]):
                if (isinstance(first, ast.FormattedValue) and isinstance(second, ast.Constant)
                        and isinstance(second.value, str) and second.value.startswith(" Z-plane")):
                    found.append((scope, node.lineno, "a count built in front of 'Z-plane'"))
        if isinstance(node, ast.IfExp):
            if any(isinstance(branch, ast.Constant) and branch.value in ("Z-plane", "Z-planes")
                   for branch in (node.body, node.orelse)):
                found.append((scope, node.lineno, "'Z-plane' or 'Z-planes' chosen by a condition"))
    return found


def _word_offenders() -> list[str]:
    out = []
    for path in python_sources():
        if rel(path) in WORDS_HOME:
            continue
        for scope, line, what in _word_violations(parse_source(path)):
            if f"{rel(path)}::{scope}" not in WORD_EXEMPT:
                out.append(f"{rel(path)}:{line} {scope} has {what}")
    return out


def test_the_z_words_are_written_in_one_place():
    offenders = _word_offenders()
    assert not offenders, (
        f"{len(offenders)} hand-written Z word(s): " + "; ".join(offenders)
        + ". Call util.z_words (ordinal, planes_phrase, plane_list, planes_range) and "
        "pipeline.zstack_record.handling_words / handling_phrase (audit A12, A15, A16, A17)."
    )


def test_the_word_exemptions_are_live():
    seen = {f"{rel(p)}::{scope}" for p in python_sources() if rel(p) not in WORDS_HOME
            for scope, _line, _what in _word_violations(parse_source(p))}
    dead = sorted(set(WORD_EXEMPT) - seen)
    assert not dead, f"exemption(s) naming no hand-written Z word: {dead}"
    assert all(len(reason) > 20 for reason in WORD_EXEMPT.values())


def test_the_word_guard_sees_each_spelling():
    src = (
        "def a(n):\n    return {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')\n"
        "def b(d):\n    return f'{d} Z-plane(s)'\n"
        "def c(d):\n    return f'{d} Z-planes'\n"
        "def d(n):\n    return 'Z-plane' if n == 1 else 'Z-planes'\n"
        "def e():\n    return 'Best-focus plane'\n"
        "def f(n):\n    return f'{n} planes'\n"
    )
    got = [(scope, what) for scope, _line, what in _word_violations(ast.parse(src))]
    assert sorted(got) == sorted([
        ("a", "an ordinal suffix table"), ("b", "a literal 'Z-plane(s)'"), ("b", "a count built in front of 'Z-plane'"),
        ("c", "a count built in front of 'Z-plane'"), ("d", "'Z-plane' or 'Z-planes' chosen by a condition"),
        ("e", "the handling label 'Best-focus plane'"),
    ])
