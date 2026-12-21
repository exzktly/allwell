"""The Z-stack work's shared helpers: one reading of the kept planes and the kept depth, and the guard that holds it.

``util.acquisition_record.dataset_z`` reads a record's ``z_plane_indices_kept`` once and returns ``kept`` (a
tuple of acquisition indices, or ``None``), ``kept_differs`` (some timepoint is cut and no one list describes the
dataset) and ``kept_depth`` (the depth the files hold); every reader of the key goes through them, and no module
outside ``util/acquisition_record.py`` indexes the raw key of a ``dataset_z`` result (the guard below).

Each later shared helper adds its tests to this file, one section per helper.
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

from tests._repo_scan import REPO_ROOT, parse_source, python_sources, rel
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


def _loaded_record(data_dir: Path):
    """The copy of the dataset's acquisition record that ``DatasetState.begin_load`` holds (what ``source_planes`` reads)."""
    from review.domain.acquisition_time import read_acquisition_record

    return read_acquisition_record(data_dir)[0]


def _ctx(data_dir: Path):
    return SimpleNamespace(state=SimpleNamespace(
        dataset=SimpleNamespace(data_dir=data_dir, acquisition_record=_loaded_record(data_dir)), review_image=None))


@pytest.mark.parametrize("name", sorted(n for n, case in CASES.items() if case[0]))  # a record needs a timepoint
def test_every_reader_agrees_with_dataset_z(tmp_path, name):
    from datasets.core.dataset_paths import DatasetPaths, dataset_depth
    from pipeline.zstack_record import recorded_plane_kept, recorded_planes_differ
    from review.data.dataset_dims import source_planes
    from review.features.nanowell.collect import _z_record_and_kept
    from services.input_resolution_service import _record_z

    timepoints, kept, differs, depth = CASES[name]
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
    """The measured divergence: a Concatenate of two cut datasets states ``z_planes`` 11 and 12 and the same
    kept planes. Review refused the record (``(None, None)``) and numbered pages from 1 while the run read the kept list.
    The planes are known; the acquired total is not (``dataset_z``: timepoints that disagree give ``None``), so the
    numbers are the acquisition's and every surface prints the plane number alone, never a total made of the held page
    count; ``test_a_cut_dataset_of_unknown_acquired_depth_prints_no_total`` holds each surface."""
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



# ── a cut dataset whose acquired depth is not known prints no total ───────────────────────────────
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


# The surfaces that are given the kept planes and the acquired count rather than page numbers.
_ALL_THREE = {"handling": "max", "planes_total": 3, "plane_indices": [2, 4, 6]}
_TWO_OF_THREE = {"handling": "max", "planes_total": 3, "plane_indices": [2, 4]}
_ONE_PLANE = {"handling": "plane", "plane_index": 4, "planes_total": 3}


@pytest.fixture(params=sorted(UNKNOWN_TOTAL_RECORDS))
def _unknown_record(request):
    return _record(*UNKNOWN_TOTAL_RECORDS[request.param])


def test_the_plot_note_prints_no_total_when_the_acquired_depth_is_unknown(_unknown_record):
    from review.domain.z_view import measured_on_sentence

    assert measured_on_sentence(_ALL_THREE, _unknown_record).endswith("(planes 3, 5, 7)")
    known = measured_on_sentence({"handling": "max", "planes_total": 5, "plane_indices": [2, 4]}, _record(CUT))
    assert known.endswith("(planes 3, 5 of 11)")


def test_the_tiles_note_prints_no_total_when_the_acquired_depth_is_unknown(_unknown_total):
    from review.domain.z_view import tiles_note

    kept, total = (2, 4, 6), _unknown_total[1]          # ``source_planes`` of the record, which the fixture asserts
    assert tiles_note(_ONE_PLANE, kept, total, wells=[]) == "Tiles show the measured image (plane 5)."
    assert tiles_note(_TWO_OF_THREE, kept, total, wells=[]) == "Tiles show the measured image (max of 2 planes)."
    one_of_five = {"handling": "plane", "plane_index": 4, "planes_total": 5}
    assert tiles_note(one_of_five, (2, 4, 6, 8, 10), 11, wells=[]) == "Tiles show the measured image (plane 5 of 11)."


def test_the_nanowell_sentence_prints_no_total_when_the_acquired_depth_is_unknown(_unknown_record):
    from review.domain.z_view import nanowell_z_sentence

    head = "Wells located on each tile's best-focus phase plane; GFP measured on "
    assert nanowell_z_sentence(_ONE_PLANE, "GFP", _unknown_record, wells=[]) == head + "plane 5."
    assert nanowell_z_sentence(_TWO_OF_THREE, "GFP", _unknown_record, wells=[]) == head + "max projection (planes 3, 5)."
    assert nanowell_z_sentence(_ALL_THREE, "GFP", _unknown_record, wells=[]) == head + "max projection (planes 3, 5, 7)."
    cut = nanowell_z_sentence({"handling": "plane", "plane_index": 4, "planes_total": 5}, "GFP", _record(CUT), wells=[])
    assert cut == head + "plane 5 of 11."


# ══ one acquisition-index-to-page mapping, one frame resolver, one bar sync, one bar construction ══════════════════
# A file a converter cut holds five planes of an eleven-plane acquisition: its pages are acquisition planes 3, 5, 7, 9, 11
# (indices 2, 4, 6, 8, 10). The run records the acquisition's index, and every viewer's bar steps the file's pages.
_CUT_FILE_DEPTH = 5
_CUT_PLANE_RUN = {"handling": "plane", "plane_index": 4, "planes_total": 5}           # acquisition plane 5: page 1 of the file
_NOT_HELD_RUN = {"handling": "plane", "plane_index": 5, "planes_total": 5}        # acquisition plane 6: no page holds it


def _frame_ctx(qtbot, tmp_path: Path, z_block: dict, *, timepoints=(CUT,)):
    """A production ctx (the minimal shell) a viewer can resolve a frame from: the dataset's sidecar, and the record in
    ``in/`` beside its folder."""
    from tests._minimal_shell import minimal_shell

    ctx, _window = minimal_shell(qtbot)
    ctx.state.dataset.data_dir = _dataset(tmp_path, timepoints)
    ctx.state.dataset.acquisition_record = _loaded_record(ctx.state.dataset.data_dir)
    ctx.state.dataset.pipeline_info = {"z": z_block}
    ctx.state.review_image.has_stacks = True
    return ctx


@pytest.mark.parametrize("z_block, timepoints, page, numbers, total", [
    (_CUT_PLANE_RUN, (CUT,), 1, (3, 5, 7, 9, 11), 11),            # held: acquisition plane 5 is the file's second page
    (_NOT_HELD_RUN, (CUT,), None, (3, 5, 7, 9, 11), 11),      # not held: the old inline mapping kept index 5, past the file
    ({**_CUT_PLANE_RUN, "plane_index": 10}, (CUT,), 4, (3, 5, 7, 9, 11), 11),
    ({**_CUT_PLANE_RUN, "plane_index": 7}, (UNCUT,), None, None, None),   # an uncut file of 5 pages has no page 7
    (_CUT_PLANE_RUN, (UNCUT,), 4, None, None),                    # an uncut file's pages are the acquisition's own
])
def test_resolve_frame_maps_the_recorded_plane_to_the_page_that_holds_it(qtbot, tmp_path, z_block, timepoints, page, numbers, total):
    from review.data.frame_load import resolve_frame

    ctx = _frame_ctx(qtbot, tmp_path, z_block, timepoints=timepoints)
    frame = resolve_frame(ctx, well="A01", fov="1", tp="24h", chan_lower="gfp", depth=_CUT_FILE_DEPTH)
    assert (frame.measured_index, frame.numbers, frame.total) == (page, numbers, total)
    assert frame.depth == _CUT_FILE_DEPTH and frame.phase is False and frame.record is None


def test_resolve_frame_of_a_projection_run_has_no_measured_page_and_of_no_handling_has_no_record(qtbot, tmp_path):
    from review.data.frame_load import resolve_frame

    ctx = _frame_ctx(qtbot, tmp_path, {"handling": "max", "planes_total": 5, "plane_indices": [2, 4, 6, 8, 10]})
    assert resolve_frame(ctx, well="A01", fov="1", tp="24h", chan_lower="gfp", depth=5).measured_index is None
    ctx = _frame_ctx(qtbot, tmp_path, {"handling": None})
    frame = resolve_frame(ctx, well="A01", fov="1", tp="24h", chan_lower="gfp", depth=5)
    assert (frame.measured_index, frame.record) == (None, None)
    assert frame.numbers == (3, 5, 7, 9, 11)             # the numbering is the file's, whatever the run did


def test_resolve_frame_asks_phase_of_the_channel_unless_told(qtbot, tmp_path):
    from review.data.frame_load import resolve_frame

    ctx = _frame_ctx(qtbot, tmp_path, {"handling": "max", "planes_total": 5, "plane_indices": [2, 4, 6, 8, 10]})
    ctx.state.dataset.pipeline_info["phase_token"] = "BF"
    assert resolve_frame(ctx, well="A01", fov="1", tp="24h", chan_lower="bf", depth=5).phase is True
    assert resolve_frame(ctx, well="A01", fov="1", tp="24h", chan_lower="gfp", depth=5).phase is False
    assert resolve_frame(ctx, well="A01", fov="1", tp="24h", chan_lower="bf", depth=5, phase=False).phase is False


@pytest.fixture
def _viewers(monkeypatch):
    """The three viewers' frame resolvers, each with only the lookup of the member stubbed (the member holds five pages):
    ``name -> callable(ctx) -> the page its bar opens at``. Everything between the member and the bar is the real code."""
    from review.data import frame_load
    from review.data.image_repository import ImageRepository
    from review.features.image_browser.playground import zbar_view as playground
    from review.features.image_browser.review_image import renderer
    from review.features.smfish import controller as smfish

    ref = object()
    monkeypatch.setattr(ImageRepository, "page_count", staticmethod(lambda _ref: _CUT_FILE_DEPTH))
    monkeypatch.setattr(renderer, "resolve_ref_by_fov_tp", lambda *_a, **_k: ref, raising=False)
    monkeypatch.setattr("review.data.image_resolver.resolve_ref_by_fov_tp", lambda *_a, **_k: ref)
    monkeypatch.setattr(frame_load, "load_well_channel", lambda *_a, **_k: {"member": ref})
    monkeypatch.setattr(frame_load, "match_image_ref", lambda *_a, **_k: (ref, ""))
    monkeypatch.setattr(smfish, "input_depth", lambda *_a, **_k: _CUT_FILE_DEPTH)

    def segmentation(ctx):
        ctx.state.channel.active_image_channel = "gfp"
        ctx.state.preview.fluor = {}
        zf = renderer.z_frame(ctx, well="A01", fov_raw="1", tp_raw="24h")
        return zf.measured_index, zf.numbers, zf.total

    def smfish_field(ctx):
        z = smfish.z_field(ctx, "A01", "mcherry", "24h", "1")
        return z.measured_index, z.numbers, z.total

    def playground_frame(ctx):
        z = playground.dataset_z(ctx, {}, "A01", "GFP", "24h", "1")
        return z.measured_index, z.numbers, z.total

    return {"Segmentation": segmentation, "smFISH": smfish_field, "Playground": playground_frame}


@pytest.mark.parametrize("viewer", ["Segmentation", "smFISH", "Playground"])
@pytest.mark.parametrize("z_block, timepoints, expected", [
    (_CUT_PLANE_RUN, (CUT,), (1, (3, 5, 7, 9, 11), 11)),
    (_NOT_HELD_RUN, (CUT,), (None, (3, 5, 7, 9, 11), 11)),
    ({**_CUT_PLANE_RUN, "plane_index": 7}, (UNCUT,), (None, None, None)),
])
def test_every_viewer_opens_its_bar_on_the_page_that_holds_the_recorded_plane(qtbot, tmp_path, _viewers, viewer, z_block,
                                                                              timepoints, expected):
    """Segmentation and smFISH kept the acquisition's index as the page when the file did not hold the plane (a page past the
    file, so the bar opened on its last page); the Playground already said ``None``. All three go through one mapping now."""
    assert _viewers[viewer](_frame_ctx(qtbot, tmp_path, z_block, timepoints=timepoints)) == expected


# ── ZBar.sync: the one state every viewer's bar is put in ────────────────────────────────────────────────────────────────
def _bar(qtbot, *, shared: bool = False):
    from review.core.app_state import AppState
    from review.core.z_bar_view import ZBar

    ctx = SimpleNamespace(state=AppState())
    bar = ZBar(ctx, shared=shared)
    qtbot.addWidget(bar)
    return ctx, bar


def test_sync_hides_the_bar_of_a_dataset_of_two_d_images(qtbot):
    _ctx_, bar = _bar(qtbot)
    bar.show()
    bar.sync(stacks=False, depth=5)
    assert bar.isHidden()
    bar.sync(stacks=True, depth=5)
    assert not bar.isHidden() and bar.unavailable_reason() == ""


def test_sync_says_why_a_bar_with_no_planes_is_unavailable(qtbot):
    from review.core.z_bar_view import NEEDS_IN_FOLDER, ONE_PLANE

    _ctx_, bar = _bar(qtbot)
    bar.sync(stacks=True, depth=0, no_input_reason="No raw input.")
    assert bar.unavailable_reason() == "No raw input."
    bar.sync(stacks=True, depth=0)
    assert bar.unavailable_reason() == NEEDS_IN_FOLDER
    bar.sync(stacks=True, depth=1, no_input_reason="No raw input.")
    assert bar.unavailable_reason() == ONE_PLANE


def test_sync_numbers_a_cut_file_by_the_acquisition(qtbot):
    """The smFISH bar passed no numbering, so a cut file's plane read ``2 / 5``."""
    _ctx_, bar = _bar(qtbot)
    bar.sync(stacks=True, depth=5, measured_index=1, numbers=(3, 5, 7, 9, 11), total=11)
    assert bar.scrubber.readout.text() == "5 / 11"
    bar.sync(stacks=True, depth=5, measured_index=None, numbers=(3, 5, 7, 9, 11), total=11)
    assert bar.scrubber.readout.text() == "3 / 11"                  # no measured page: the first page, never the last
    bar.sync(stacks=True, depth=5, measured_index=3)
    assert bar.scrubber.readout.text() == "4 / 5"                   # an uncut file's pages are numbered from 1


def test_sync_of_a_one_plane_field_hears_a_dataset_swaps_reset_of_the_shared_view(qtbot):
    """``set_unavailable`` does not look at the shared view; ``sync`` tells the bar the field has one plane first, so a swap
    that reset the view while the bar sat on a one-plane field is heard (the Playground did this; Segmentation and smFISH did
    not)."""
    from review.domain.z_view import ZView

    ctx, bar = _bar(qtbot, shared=True)
    bar.sync(stacks=True, depth=5)
    ctx.state.image_view.set_z_view(ZView("plane", 3))
    assert bar.view() == ZView("plane", 3)
    ctx.state.image_view.z_view = ZView.MEASURED                  # what a dataset swap does, without announcing it
    bar.sync(stacks=True, depth=1)
    assert bar.view() == ZView.MEASURED


# ── the construction ─────────────────────────────────────────────────────────────────────────────────────────────────────
def test_build_bar_registers_hides_places_and_offers_show(qtbot):
    from PySide6.QtWidgets import QVBoxLayout, QWidget

    from review.core.z_bar_view import ZBar, build_bar
    from tests._minimal_shell import minimal_shell
    from ui import theme
    from widgets.control_band import ControlBand

    ctx, window = minimal_shell(qtbot)
    page = QWidget(window)
    layout = QVBoxLayout(page)
    band = ControlBand(page)
    bar = build_bar(ctx, "_probe_z_bar", page, layout=layout, band=band, phone_key="_probe_phone_show")
    assert isinstance(bar, ZBar) and ctx.widgets.get("_probe_z_bar") is bar
    assert bar.isHidden() and layout.indexOf(bar) == 0
    assert bar.contentsMargins().left() == theme.Metrics.page_inset and bar.contentsMargins().top() == theme.Spacing.xs
    assert ctx.widgets.get_or_none("_probe_phone_show") is not None            # Show, offered in a phone's Controls sheet
    assert len(bar._shortcuts) == 2                                            # ``,`` and ``.``
    bare = build_bar(ctx, "_probe_bare_bar", page, margins=(0, 3, 0, 0))
    assert bare.contentsMargins().left() == 0 and bare.contentsMargins().top() == 3
    assert ctx.widgets.get_or_none("_probe_bare_phone") is None and layout.indexOf(bare) == -1


# ── the cut dataset's smFISH page, through the real builder ──────────────────────────────────────────────────────────────
def test_the_smfish_bar_of_a_cut_dataset_reads_the_acquisitions_numbers(qtbot, tmp_path):
    """The five-page input of a dataset cut to planes 3, 5, 7, 9, 11 of 11: the run measured acquisition plane 5, the file's
    second page, and the bar says ``5 / 11``. smFISH's bar was handed no numbering, so it read ``2 / 5``."""
    from tests.test_zstack_smfish import _page

    write_record_file(tmp_path / "in" / "acquisition.json", _record(CUT))
    ctx = _page(qtbot, tmp_path, _CUT_PLANE_RUN)
    bar = ctx.widgets.get("_smfish_z_bar")
    assert not bar.isHidden() and bar.scrubber.readout.text() == "5 / 11"


def test_the_smfish_bar_opens_on_the_first_page_when_the_file_does_not_hold_the_measured_plane(qtbot, tmp_path):
    """Acquisition plane 6 is in no page of the cut file. The inline mapping kept index 5 as the page, past the five pages, so
    the bar opened on its last (``11 / 11``) and read as measured on a plane the run did not measure there."""
    from tests.test_zstack_smfish import _page

    write_record_file(tmp_path / "in" / "acquisition.json", _record(CUT))
    ctx = _page(qtbot, tmp_path, _NOT_HELD_RUN)
    assert ctx.widgets.get("_smfish_z_bar").scrubber.readout.text() == "3 / 11"


def test_the_smfish_status_line_of_a_cut_dataset_names_the_acquisitions_planes(qtbot, tmp_path):
    """The file holds acquisition planes 3, 5, 7, 9, 11 of 11 and the run measured plane 7 (index 6, the file's fourth page).
    The status line said ``plane 4 of 5`` (the page, of the file) beside a bar that read ``7 / 11``; it names the
    acquisition's planes, as the bar does."""
    from review.domain.z_view import ZView
    from tests.test_zstack_smfish import _page

    write_record_file(tmp_path / "in" / "acquisition.json", _record(CUT))
    ctx = _page(qtbot, tmp_path, {"handling": "plane", "plane_index": 6, "planes_total": 5})
    status = ctx.widgets.get("_smfish_status_label")
    assert ctx.widgets.get("_smfish_z_bar").scrubber.readout.text() == "7 / 11"
    assert status.text().endswith("As measured \u00b7 plane 7 of 11")
    ctx.state.image_view.set_z_view(ZView("plane", 1))          # the file's second page: acquisition plane 5
    assert "Plane 5 of 11 \u00b7 " in status.text() and "of 5" not in status.text()


def test_build_bar_installs_the_step_keys_on_the_page_it_is_given(qtbot, monkeypatch):
    """``,`` and ``.`` step the bar while the focus is in *page*, which is not always the bar's parent."""
    from PySide6.QtWidgets import QWidget

    from review.core.z_bar_view import ZBar, build_bar
    from tests._minimal_shell import minimal_shell

    ctx, window = minimal_shell(qtbot)
    parent, page = QWidget(window), QWidget(window)
    installed: list[QWidget] = []
    monkeypatch.setattr(ZBar, "install_keys", lambda self, host: installed.append(host))
    build_bar(ctx, "_probe_page_bar", parent, page=page)
    build_bar(ctx, "_probe_default_bar", parent)
    assert installed == [page, parent]


# ── one measured read ────────────────────────────────────────────────────────────────────────────────────────────────────
def test_measured_read_marks_a_read_as_the_acquisitions_own():
    from review.data.frame_load import measured_read
    from review.domain.z_view import ZRead

    marked = measured_read(ZRead("plane", 4), (2, 4, 6, 8, 10))
    assert (marked.kind, marked.plane_index, marked.acquisition, marked.kept) == ("plane", 4, True, (2, 4, 6, 8, 10))
    assert measured_read(ZRead("max"), None).kept is None and measured_read(ZRead("max"), None).acquisition is True


def test_the_frame_load_and_the_nanowell_tiles_mark_their_measured_reads_the_same_way(qtbot, tmp_path):
    from review.data.frame_load import read_for_field
    from review.domain.z_view import ZView
    from review.features.nanowell.image_compute import tile_read

    expected = ("plane", 4, True, (2, 4, 6, 8, 10))
    ctx = _frame_ctx(qtbot, tmp_path, _CUT_PLANE_RUN)
    read = read_for_field(ctx, ZView.MEASURED, "A01", "gfp", "24h", "1")
    assert (read.kind, read.plane_index, read.acquisition, read.kept) == expected
    data = SimpleNamespace(z_block=_CUT_PLANE_RUN, z_kept=(2, 4, 6, 8, 10), grids={})
    read = tile_read(data, "A01", "24h", "1", "gfp")
    assert (read.kind, read.plane_index, read.acquisition, read.kept) == expected


# ── the guard ────────────────────────────────────────────────────────────────────────────────────────────────────────────
# Four rules, each held by the module that owns it: the page of an acquisition plane is ``dataset_dims.measured_page``'s;
# a bar's planes are ``ZBar.sync``'s to set; a bar is built by ``build_bar``; a measured read is marked by
# ``frame_load.measured_read``. A fifth copy of any of them is how Segmentation and smFISH came to disagree with the
# Playground. The exemptions are whole modules because each owner is one module.
_PAGE_OWNER = "review/data/dataset_dims.py"
_BAR_OWNER = "review/core/z_bar_view.py"
_READ_OWNER = "review/domain/z_view.py"  # measured_read lives beside ZRead; frame_load re-exports it


def _name_of(node: ast.AST) -> str:
    return node.id if isinstance(node, ast.Name) else node.attr if isinstance(node, ast.Attribute) else ""


def _mentions_handling(node: ast.AST) -> bool:
    """Whether *node* reads the run's Z ``handling`` (a name ``handling`` or the string ``"handling"``)."""
    return any((isinstance(n, ast.Name) and n.id == "handling") or (isinstance(n, ast.Constant) and n.value == "handling")
               for n in ast.walk(node))


def _mentions_z_block(node: ast.AST) -> bool:
    """Whether *node* reads the ``z`` block itself (``.get("z")``, ``["z"]``, a name ``z_block``)."""
    return any((isinstance(n, ast.Name) and n.id == "z_block") or (isinstance(n, ast.Constant) and n.value == "z")
               for n in ast.walk(node))


def _depth_above_one(node: ast.AST) -> bool:
    """Whether *node* is a comparison of a depth against one (``depth > 1``, ``z.depth >= 2``, ``1 < depth``)."""
    return (isinstance(node, ast.Compare) and any(_name_of(n) == "depth" for n in [node.left, *node.comparators])
            and any(isinstance(n, ast.Constant) and n.value in (1, 2) for n in [node.left, *node.comparators]))


def z_viewer_offenders_in(source, path: str) -> list[str]:
    """Every place *source* (a module's text or tree) does what only one module may: map an acquisition plane to a page
    (``numbers.index(...)``, ``<x> + 1 in numbers``), call ``set_planes`` on a bar, construct a ``ZBar``, or build a read with
    ``acquisition=True`` (through ``replace(...)`` or a ``ZRead(...)`` built directly), or mark a bar unavailable with
    ``set_unavailable``, or decide by hand whether a dataset has stacks (a ``stacks=`` argument that reads the run's ``handling``,
    or, in ``review/``, a ``depth > 1`` joined to ``handling`` in one boolean (the pipeline's own read of a field is not a viewer's): the per-dataset rule is
    ``review.data.dataset_dims.dataset_offers_z_bar``, and a field's depth only chooses the bar's state). *path* decides which of these are the module's own (:data:`_PAGE_OWNER` and the rest).

    Known limit: this holds the four steps one module each, not A19's one frame resolver. A fourth viewer that rebuilds
    ``field_record`` + ``resolve`` + ``measured_page`` + ``source_numbering`` itself, without spelling any of the four
    patterns above, passes this guard; keeping viewers on ``frame_load.resolve_frame`` is held by review, not by this test."""
    tree = source if isinstance(source, ast.Module) else ast.parse(source, path)
    out: list[str] = []
    for n in ast.walk(tree):
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute):
            if n.func.attr == "index" and _name_of(n.func.value) == "numbers" and path != _PAGE_OWNER:
                out.append(f"{path}:{n.lineno} maps an acquisition plane to a page with numbers.index(); "
                           "use review.data.dataset_dims.measured_page (through frame_load.resolve_frame)")
            if n.func.attr == "set_planes" and path != _BAR_OWNER:
                out.append(f"{path}:{n.lineno} sets a bar's planes by hand; use ZBar.sync")
            if n.func.attr == "set_unavailable" and path != _BAR_OWNER:
                out.append(f"{path}:{n.lineno} marks a bar unavailable by hand; use ZBar.sync(no_input_reason=...)")
        if (isinstance(n, ast.Compare) and any(isinstance(op, ast.In) for op in n.ops)
                and isinstance(n.left, ast.BinOp) and isinstance(n.left.op, ast.Add)
                and any(_name_of(c) == "numbers" for c in n.comparators) and path != _PAGE_OWNER):
            out.append(f"{path}:{n.lineno} asks `<index> + 1 in numbers` (is the plane held?); use "
                       "review.data.dataset_dims.measured_page")
        if isinstance(n, ast.Call) and _name_of(n.func) == "ZBar" and path != _BAR_OWNER:
            out.append(f"{path}:{n.lineno} constructs a ZBar; use review.core.z_bar_view.build_bar")
        if (isinstance(n, ast.Call) and _name_of(n.func) in ("replace", "ZRead") and path != _READ_OWNER
                and any(k.arg == "acquisition" and isinstance(k.value, ast.Constant) and k.value.value is True
                        for k in n.keywords)):
            out.append(f"{path}:{n.lineno} marks a read acquisition=True by hand; use review.domain.z_view.measured_read (re-exported by review.data.frame_load)")
        if (isinstance(n, ast.BoolOp) and any(_depth_above_one(v) for v in n.values) and _mentions_handling(n)
                and path.startswith("review/")):
            out.append(f"{path}:{n.lineno} decides by hand whether the dataset has stacks from a field's depth and the run's "
                       "handling; use review.data.dataset_dims.dataset_offers_z_bar")
        if isinstance(n, ast.Call):
            for k in n.keywords:
                if k.arg == "stacks" and (_mentions_handling(k.value) or _mentions_z_block(k.value)):
                    out.append(f"{path}:{n.lineno} passes stacks= read from the run's handling or z block; use "
                               "review.data.dataset_dims.dataset_offers_z_bar")
    return out


def test_one_module_owns_each_of_the_viewers_z_steps():
    found: list[str] = []
    for path in python_sources():
        found.extend(z_viewer_offenders_in(parse_source(path), rel(path)))
    assert not found, "\n".join(found)


# ═════════════════════════════════════════════════════════════════════════════════════════════════════════════════════
# one TIFF header, one page-0 read, one exact cast back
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
    """The sites disagreed: ``tracking._header`` gave ``(3, 16, 20)``, ``_tile_shape`` ``(16, 20)``."""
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
    """The four copies agree with it on each kind of member, planar colour (the one that differs by shape) included."""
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
        "`shape` leads with its colour planes, and the sites that read it by hand disagreed."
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
# one set of Z words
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
    ([3, 4, 5, 7, 9], "planes 3 to 5, 7, 9"),            # runs as 'to', gaps as commas
    ([1, 2, 5, 6, 7, 10], "planes 1 to 2, 5 to 7, 10"),
    (list(range(1, 12)), "planes 1 to 11"),             # one run is never cut, however long
    ([1, 3, 5, 7, 9, 11], "planes 1, 3, 5, 7, 9, 11"),   # six items: whole
    ([1, 3, 5, 7, 9, 11, 13], "planes 1, 3, 5, 7, 9, 11, \u2026 (7 planes)"),   # seven: cut after six, with the count
])
def test_plane_list_words_a_run_as_a_range_and_the_rest_as_a_list(numbers, expected):
    assert plane_list(numbers) == expected


def test_plane_list_without_its_noun_is_the_same_list():
    assert plane_list([3, 4, 5, 7], words=False) == "3 to 5, 7"
    assert plane_list([4], words=False) == "4"
    assert plane_list(range(1, 16, 2), words=False) == "1, 3, 5, 7, 9, 11, \u2026 (8 planes)"


def test_plane_list_dedupes_and_says_nothing_for_no_planes():
    assert plane_list([3, 3, 4]) == "planes 3 to 4"
    assert plane_list([5, 5]) == "plane 5"
    assert plane_list([]) == "" == plane_list([], words=False)


def test_every_plane_list_site_words_a_run_the_same_way():
    """The converters' note, Analyze's readout and kept note, the cut Subset sentence and the zip reader's refusal all
    read the one rule."""
    from analyze.z_stack_section import kept_note, planes_readout
    from pipeline.explode_common import kept_planes_note
    from pipeline.zstack import plane_words
    from review.domain.z_view import _subset_text

    assert plane_words([2, 3, 4, 6, 8]) == "planes 3 to 5, 7, 9"
    assert kept_planes_note(11, 1, 5, [2, 3, 4, 6, 8]) == " (5 of 11 picked: planes 3 to 5, 7, 9)"
    assert kept_note((3, 4, 5, 7, 9), 11) == "This dataset keeps planes 3 to 5, 7, 9 of the 11 that were acquired. Plane numbers here are the acquisition's."
    assert _subset_text("max", [2, 3, 4, 5], 11) == "max of planes 3 to 6 of 11"
    assert planes_readout(15, 1, 15, 2) == "8 of 15 planes: 1, 3, 5, 7, 9, 11, \u2026 (8 planes)"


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
    assert offered == [*zc.HANDLINGS, ("volume", "Whole volume (3-D)")]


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
    assert tiles_note(block, wells=["A01", "B02"]).endswith("; 2 wells on plane 1 (earlier version).")
    assert nanowell_z_sentence(block, "", wells=["A01", "B02"]).endswith("; 2 wells on plane 1 (earlier version).")
    assert mixed_clause(block, ["A01", "B02", "C03"]) == "2 wells on plane 1 (earlier version)"
    one = {**block, "page0_wells": ["A01"]}
    assert tiles_note(one, wells=["A01"]).endswith("; 1 well on plane 1 (earlier version).")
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
    assert z_view.tiles_note(block, wells=["A01", "B02"]).endswith("; <2 old>.")
    assert z_view.nanowell_z_sentence(block, "", wells=["A01", "B02"]).endswith("; <2 old>.")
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
    assert z_description(layout, "kept") == ", 11 Z-planes kept"
    assert z_description(layout, "max_projection") == ", 11 Z-planes max-projected"


def test_every_converter_words_its_z_clause_through_z_log_note():
    from pipeline.czi_read import CziLayout, z_description
    from util.z_words import z_log_note

    assert z_log_note(11, 11, True) == ", 11 Z-planes kept"
    assert z_log_note(5, 3, False) == ", 3 to 5 Z-planes max-projected"
    assert z_log_note(1, 1, True) == ""
    assert z_log_note(11, 11, True, "GFP 11 Z-planes, BF 1") == ", GFP 11 Z-planes, BF 1 kept"
    layout = CziLayout(size_z=11, z_planes_by_channel={0: 11, 1: 1}, channel_names=["GFP", "BF"])
    assert z_description(layout, "kept") == z_log_note(11, 11, True, "GFP 11 Z-planes, BF 1")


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

    note = ("The timepoints of this dataset keep different planes of the 11 that were acquired, so a plane number, a narrowed "
            "range or a stride would mean a different plane in each.")
    assert planes_differ_note(11) == note
    assert planes_differ_note(None) == note.replace("the 11 that were", "those that were")
    # the refusal is the card's note and what to do, in the same words
    assert PLANES_DIFFER == planes_differ_note(None) + " Measure on a projection or the best-focus plane, over every plane."


# -- the guard: the Z words are written in one place ------------------------------------------------------------------
#: The module that words a handling, and the places that carry one of its labels as a literal anyway, each with why.
HANDLING_LABELS = frozenset({"Max projection", "Mean projection", "Best-focus plane", "One plane", "Whole volume (3-D)"})
#: The handling words as they read in the middle of a sentence (``handling_phrase`` lower-cases the first letter).
LOWER_HANDLING_WORDS = ("best focus", "max projection", "mean projection")
WORDS_HOME = {"pipeline/zstack_record.py", "util/z_words.py"}
WORD_EXEMPT: dict[str, str] = {
    "pipeline/run_report.py::page0_sentence": (
        "A per-well run-log marker. Its template, 'Z-planes' written out, is a roster entry of "
        "tests/test_every_well_marker_reaches_the_plate.py and the pattern services/pipeline_runner.py reads the run plate's row "
        "from, both of which read the template from this source line; the depth there is always above 1, so it never needs "
        "the singular."
    ),
    "analyze/z_stack_section.py::ZStackSection._build_z_stack_section": (
        "The Z card's help text, which names the choices in running prose ('its max or mean projection, its sharpest plane') "
        "so a person can tell what the card is for; the choices themselves are the card's options, built from HANDLING_WORDS."
    ),
    "pipeline/cli_args.py::build_parser": (
        "The --z_handling option's help text lists the choices in prose for a person at a terminal, beside each one's "
        "command-line value; it is documentation of the flag and not a handling label shown anywhere else."
    ),
    "pipeline/zstack.py::best_focus_index": (
        "An internal error message ('No planes to choose a best focus from'): 'a best focus' is the noun for the sharpest "
        "plane in a programmer's message, not the handling's label."
    ),
    "pipeline/zstack_measure.py::run_m6": (
        "A measurement experiment's own case title ('on the max projection (T, Y, X)') in the Z-stack measurement harness, "
        "naming the input given to a model, which is not a run's handling label."
    ),
    "pipeline/zstack_measure.py::run_m10": (
        "A measurement experiment's own case title ('the mean projection of each crop (2-D)') in the Z-stack measurement "
        "harness, naming the input given to a model, which is not a run's handling label."
    ),
    "review/core/z_bar_view.py::<module>": (
        "The Z bar's Show choices ('As measured', 'One plane', 'Max projection', 'Mean projection') are the bar's own "
        "controls, which the bar's sync owns and rewrites; they are not a run's handling words."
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


def _docstring_ids(tree: ast.AST) -> set[int]:
    """``id()`` of each string node that is a module, class or function docstring, which describes the words and is not one."""
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            first = node.body[0] if node.body else None
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
                out.add(id(first.value))
    return out


def _is_plane_number_text(node: ast.AST) -> bool:
    """``str(i + 1)`` or ``str(plane_number(i))``: a plane's number made from its 0-based index to be joined into a list."""
    if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "str" and len(node.args) == 1):
        return False
    arg = node.args[0]
    if isinstance(arg, ast.BinOp) and isinstance(arg.op, ast.Add) and isinstance(arg.right, ast.Constant) and arg.right.value == 1:
        return True
    return isinstance(arg, ast.Call) and getattr(arg.func, "id", getattr(arg.func, "attr", "")) == "plane_number"


def _is_z_plane_text(node: ast.AST) -> bool:
    return isinstance(node, ast.Constant) and isinstance(node.value, str) and "Z-plane" in node.value


def _word_violations(tree: ast.AST, *, handling_labels: bool = True) -> list[tuple[str, int, str]]:
    """``(scope, line, what)`` of each hand-written Z word: an ordinal suffix table, a literal ``Z-plane(s)``, a count built
    by hand in front of ``Z-plane`` (an f-string, ``str(n) + " Z-planes"``, ``"%d Z-planes" % n`` or ``.format``), a
    ``Z-plane``/``Z-planes`` chosen by a condition, and (when *handling_labels*) a handling's label as a whole string or
    its lower-case mid-sentence spelling (``best focus``, ``max projection``, ``mean projection``) in any string that is
    not a docstring."""
    found = []
    docstrings = _docstring_ids(tree)
    for scope, node in _scoped_nodes(tree):
        if handling_labels and isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings:
            for word in LOWER_HANDLING_WORDS:
                if word in node.value:
                    found.append((scope, node.lineno, f"the lower-case handling word {word!r}"))
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod) and _is_z_plane_text(node.left):
            found.append((scope, node.lineno, "a count built in front of 'Z-plane'"))
        if (isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add)
                and any(_is_z_plane_text(side) and side.value.startswith(" Z-plane") for side in (node.left, node.right))
                and not all(isinstance(side, ast.Constant) for side in (node.left, node.right))):
            found.append((scope, node.lineno, "a count built in front of 'Z-plane'"))
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "join"
                and isinstance(node.func.value, ast.Constant) and node.func.value.value == ", " and len(node.args) == 1
                and isinstance(node.args[0], (ast.GeneratorExp, ast.ListComp)) and _is_plane_number_text(node.args[0].elt)):
            found.append((scope, node.lineno, "a plane list joined by hand"))
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "format"
                and _is_z_plane_text(node.func.value)):
            found.append((scope, node.lineno, "a count built in front of 'Z-plane'"))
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
        "pipeline.zstack_record.handling_words / handling_phrase."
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



# ═════════════════════════════════════════════════════════════════════════════════════════════════════════════════════
# the pipeline-side singles — one max/mean reduction, one ZSpec from a recorded block, one range parser
# ═════════════════════════════════════════════════════════════════════════════════════════════════════════════════════
#
# The planes differ from one another in every pixel, in an order a wrong "which planes" or "which arithmetic" would show:
# plane i holds the value 10 * i + (x % 3), so a max over {0, 2} is not a max over {0, 1}, and a mean is not an integer.


def _ramp_stack(depth: int = 5, base: int = 0) -> bytes:
    x = np.arange(COLUMNS, dtype=np.uint16) % 3
    planes = np.stack([np.tile(base + 10 * i + x, (ROWS, 1)) for i in range(depth)]).astype(np.uint16)
    return _tif(planes, photometric="minisblack")


def test_reduce_pages_is_the_one_arithmetic_max_keeps_the_dtype_and_mean_is_float32():
    from pipeline.zstack import open_stack, reduce_pages

    with open_stack(_ramp_stack()) as stack:
        mx = reduce_pages(stack, "max", [0, 2, 1])
        want = np.tile(np.arange(COLUMNS, dtype=np.uint16) % 3, (ROWS, 1))
    assert mx.dtype == np.uint16 and np.array_equal(mx, want + 20)
    # The same ramp lifted to 65000: planes 0, 1 and 3 hold 65000 + want, +10 and +30, so two of them already sum past
    # 65535. A mean accumulated in the planes' own uint16 wraps, and an integer (uint16) mean drops the fraction
    # (the mean is 65013.33 + want).
    with open_stack(_ramp_stack(base=65000)) as high:
        mean = reduce_pages(high, "mean", [0, 1, 3])
    expected = ((3 * want.astype(np.float64) + 3 * 65000 + 40.0) / 3).astype(np.float32)
    assert mean.dtype == np.float32 and np.array_equal(mean, expected)
    assert not np.array_equal(mean, np.floor(mean))


def test_reduce_stack_and_reviews_read_are_that_one_reduction():
    """reduce_stack's max/mean and Review's ZRead over a page set return what reduce_pages returns, byte for byte."""
    from pipeline.zstack import ZSpec, open_stack, reduce_pages, reduce_stack
    from review.data.zip_members import _read_requested
    from review.domain.z_view import ZRead

    with open_stack(_ramp_stack()) as stack:
        for kind in ("max", "mean"):
            spec = reduce_stack(stack, ZSpec(kind, range_index=(1, 3), step_every=2))
            assert np.array_equal(spec, reduce_pages(stack, kind, [1, 3]))
            read = _read_requested(stack, ZRead(kind, planes=(1, 3)))
            assert read.dtype == spec.dtype and np.array_equal(read, spec)
            # an order and a set reduce_stack's spec cannot express, which only the one arithmetic can answer
            odd = _read_requested(stack, ZRead(kind, planes=(4, 0)))
            assert np.array_equal(odd, reduce_pages(stack, kind, [4, 0]))


def test_no_second_reduction_loop_stays_in_review():
    import review.data.zip_members as zm

    assert not hasattr(zm, "_reduce_planes")


_FOCUS_RECORD = {"best_focus_plane_index": 6, "z_planes": 7}


def test_the_triage_end_plane_wording_reads_the_block_through_zspec_from_block():
    """A recorded range and stride, and a cut dataset's kept list, rebuild the set the field was chosen from."""
    from review.features.home.triage.collect import _focus_edge_detail

    z = {"handling": "best_focus", "range_index": [2, 6], "step_every": 2}      # considers 2, 4, 6 of a 7-page member
    assert _focus_edge_detail(_FOCUS_RECORD, z) == \
        "Best focus on the last plane (7 of 7). The stack may have missed focus."
    # a cut dataset keeping acquisition planes 10 to 16 of 30: the recorded indices are the acquisition's, so the
    # range 12:16 every 2nd considers 12, 14, 16 and the end plane is acquisition plane 17 of 30
    cut = {"handling": "best_focus", "range_index": [12, 16], "step_every": 2}
    assert _focus_edge_detail({"best_focus_plane_index": 16, "z_planes": 7}, cut, tuple(range(10, 17)), 30) == \
        "Best focus on the last plane (17 of 30). The stack may have missed focus."
    # a stride that skips the range's last plane: the end the field sat on is the stride's, and the advice says so
    skipped = _focus_edge_detail({"best_focus_plane_index": 5, "z_planes": 7},
                                 {"handling": "best_focus", "range_index": [2, 6], "step_every": 3})
    assert "try a smaller plane stride" in skipped


def test_a_block_that_cannot_be_rebuilt_says_an_end_plane_and_names_no_end():
    from review.features.home.triage.collect import _focus_edge_detail

    bad = {"handling": "best_focus", "range_index": [6, 2]}                      # first after last: ZSpec refuses it
    assert _focus_edge_detail(_FOCUS_RECORD, bad) == "Best focus on an end plane. The stack may have missed focus."


@pytest.mark.parametrize("given, want", [("2:5", [2, 5]), (" 2 : 5 ", [2, 5]), ((2, 5), [2, 5]), (None, None)])
def test_the_run_block_records_the_range_as_the_one_parser_reads_it(given, want):
    from pipeline.zstack_record import z_block_for_run

    opts = {"z_handling": "max", "z_range_index": given}
    block = z_block_for_run(opts, planes_total=8, z_step_um=None)
    assert block["range_index"] == want
    assert block["plane_indices"] == ([0, 1, 2, 3, 4, 5, 6, 7] if want is None else [2, 3, 4, 5])


def test_a_malformed_range_in_the_run_options_is_refused_with_the_one_sentence():
    from pipeline.zstack_record import z_block_for_run

    with pytest.raises(ValueError, match=r"A Z range is written A:B"):
        z_block_for_run({"z_handling": "max", "z_range_index": "2-5"}, planes_total=8, z_step_um=None)


@pytest.mark.parametrize("text, tail", [
    ("2:5", " · planes 3 to 6"), ("x:y", ""), ("1:2:3", ""), ("5", ""), ("2:", ""), ("-1:3", ""),
])
def test_the_receipt_reads_the_options_range_through_parse_range(text, tail):
    """Pins the receipt's *output* for each spelling of the options' range. It does not pin the routing: the earlier
    ``.split(":")`` code at ``review/features/home/collect.py`` gave the same text for all of these, so this test passes on
    either implementation. That ``parse_range`` is the one reader is held by the AST guard below
    (``test_no_module_reduces_planes_rebuilds_a_zspec_or_splits_a_range_by_hand``)."""
    from review.features.home.collect import _measured_on_row

    row = _measured_on_row({"z": {"handling": "max", "planes_total": 8}}, {"z_range_index": text})
    assert row["value"] == "Max projection" + tail


def test_the_triage_end_plane_row_survives_a_one_entry_range_in_the_record():
    """A hand-edited or damaged ``range_index`` of one entry makes ``ZSpec.from_block`` raise IndexError; the row falls back
    to the generic sentence rather than escaping into the triage build."""
    from review.features.home.triage.collect import _focus_edge_detail

    text = _focus_edge_detail({"best_focus_plane_index": 0, "z_planes": 5}, {"handling": "best_focus", "range_index": [2]}, None, None)
    assert text == "Best focus on an end plane. The stack may have missed focus."


# ── the shared-singles guard ─────────────────────────────────────────────────────────────────────────────────────────────────────
# Three things the audit found written twice, each decidable from the syntax tree:
#   A7  a max accumulated plane by plane (`np.maximum(acc, plane, out=acc)` in a loop) outside pipeline/zstack.py;
#   A10 a `ZSpec(...)` whose arguments are read out of a recorded block (`block.get("range_index")`) rather than built by
#       `ZSpec.from_block`;
#   A11 a Z range's text taken apart with `.split(":")` rather than read by `pipeline.zstack_record.parse_range`.
# No module is exempt: `ZSpec.from_args` and `ZSpec.from_block` live in pipeline/zstack.py, which the first two skip.

SINGLES_HOME = "pipeline/zstack.py"
_BLOCK_KEYS_OF_A_SPEC = {"handling", "plane_index", "range_index", "step_every"}
_RANGE_WORDS = ("range", "rng", "span")


def _singles_reads(tree: ast.AST, *, home: bool = False) -> list[tuple[int, str]]:
    found: list[tuple[int, str]] = []

    def is_np_maximum_out(node: ast.AST) -> bool:
        return (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "maximum"
                and any(k.arg == "out" for k in node.keywords))

    def is_np_maximum_rebind(node: ast.AST) -> bool:
        """``acc = np.maximum(acc, plane)``: the running maximum written without ``out=``."""
        if not (isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)):
            return False
        call = node.value
        return (isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) and call.func.attr == "maximum"
                and any(isinstance(a, ast.Name) and a.id == node.targets[0].id for a in call.args))

    def hand_mean_loops(scope: ast.AST) -> list[int]:
        """Lines of a loop that sums into a name (``total += plane``) which the same function then divides (``total / n``)."""
        # ... divided by a count (``total / len(planes)``): a sum divided by a constant or a bandwidth is not a mean of planes.
        divided = {n.left.id for n in ast.walk(scope)
                   if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Div) and isinstance(n.left, ast.Name)
                   and any(isinstance(c, ast.Call) and isinstance(c.func, ast.Name) and c.func.id == "len"
                           for c in ast.walk(n.right))}
        # The accumulator is started the way the reduction's own first line starts it: from a plane read as floats
        # (``total = plane.astype(np.float64)``) or from zeros (``total = np.zeros(shape)``).
        def starts_an_accumulator(value: ast.AST) -> bool:
            return (isinstance(value, ast.Call) and isinstance(value.func, ast.Attribute)
                    and (value.func.attr == "astype" or value.func.attr in {"zeros", "zeros_like"}))

        divided &= {n.targets[0].id for n in ast.walk(scope)
                    if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name)
                    and starts_an_accumulator(n.value)}

        def adds_to(a: ast.AST) -> str | None:
            """The name a statement adds to: ``total += x`` or ``total = total + x``."""
            if isinstance(a, ast.AugAssign) and isinstance(a.op, ast.Add) and isinstance(a.target, ast.Name):
                return a.target.id
            if (isinstance(a, ast.Assign) and len(a.targets) == 1 and isinstance(a.targets[0], ast.Name)
                    and isinstance(a.value, ast.BinOp) and isinstance(a.value.op, ast.Add)
                    and isinstance(a.value.left, ast.Name) and a.value.left.id == a.targets[0].id):
                return a.targets[0].id
            return None

        lines = []
        for loop in (n for n in ast.walk(scope) if isinstance(n, (ast.For, ast.While))):
            lines += [a.lineno for a in ast.walk(loop) if adds_to(a) in divided]
        return lines

    if not home:
        for scope in (n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)):
            for line in hand_mean_loops(scope):
                found.append((line, "a mean accumulated plane by plane (use pipeline.zstack.reduce_pages)"))
    for node in ast.walk(tree):
        if not home and isinstance(node, (ast.For, ast.While)):
            for inner in ast.walk(node):
                if is_np_maximum_out(inner) or is_np_maximum_rebind(inner):
                    found.append((inner.lineno, "a max reduction loop (use pipeline.zstack.reduce_pages)"))
        if (not home and isinstance(node, ast.Call)
                and ((isinstance(node.func, ast.Name) and node.func.id == "ZSpec")
                     or (isinstance(node.func, ast.Attribute) and node.func.attr == "ZSpec"))):
            for part in [*node.args, *(k.value for k in node.keywords)]:
                for inner in ast.walk(part):
                    key = None
                    if (isinstance(inner, ast.Call) and isinstance(inner.func, ast.Attribute) and inner.func.attr == "get"
                            and inner.args and isinstance(inner.args[0], ast.Constant)):
                        key = inner.args[0].value
                    elif isinstance(inner, ast.Subscript) and isinstance(inner.slice, ast.Constant):
                        key = inner.slice.value
                    if key in _BLOCK_KEYS_OF_A_SPEC:
                        found.append((node.lineno, f"a ZSpec built from a block's {key!r} (use ZSpec.from_block)"))
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "split"
                and len(node.args) == 1 and isinstance(node.args[0], ast.Constant) and node.args[0].value == ":"):
            receiver = ast.unparse(node.func.value).lower()
            if any(word in receiver for word in _RANGE_WORDS):
                found.append((node.lineno, "a Z range split by hand (use pipeline.zstack_record.parse_range)"))
    return found


#: Sites that fold with ``np.maximum`` but are not a reduction over Z planes. Keyed by file, valued by the statement.
_NOT_A_Z_REDUCTION = {
    # Composites the channels' tinted images into one RGB crop (``tiles_compute.paint``, every Cell Browser tile's rule): the
    # loop is over channels, each already a normalised colour layer, so no plane set, page order or mean is involved and
    # reduce_pages cannot express it.
    "review/features/image_browser/cell_browser/tiles_compute.py": "rgb = np.maximum(rgb, normalise(layer.crop, layer.window)[..., None] * np.asarray(layer.tint, dtype=np.float32))",
    # Averages one image shifted by each lattice-neighbour vector (a pitch-based background estimate): the loop is over
    # vectors of a single image, so there is no plane set, and reduce_pages takes a stack's pages.
    "pipeline/nanowell_identity.py": "total += ndimage.shift(image, (float(vy), float(vx)), order=1, mode='nearest')",
}


def _exempt(path: str, tree: ast.AST, line: int) -> bool:
    statement = _NOT_A_Z_REDUCTION.get(path)
    return statement is not None and any(
        isinstance(n, ast.stmt) and n.lineno == line and ast.unparse(n) == statement for n in ast.walk(tree))


def test_every_exempt_site_is_still_one_the_guard_flags():
    """An exemption stays only while it describes a real flagged site (it is deleted with the code it covers)."""
    for path, statement in _NOT_A_Z_REDUCTION.items():
        tree = parse_source(REPO_ROOT / path)
        flagged = [line for line, _ in _singles_reads(tree)]
        assert any(_exempt(path, tree, line) for line in flagged), f"{path} no longer holds {statement!r}"


def test_no_module_reduces_planes_rebuilds_a_zspec_or_splits_a_range_by_hand():
    offenders = []
    for path in python_sources():
        tree = parse_source(path)
        for line, what in _singles_reads(tree, home=rel(path) == SINGLES_HOME):
            if not _exempt(rel(path), tree, line):
                offenders.append(f"{rel(path)}:{line} {what}")
    assert not offenders, (
        f"{len(offenders)} copy(ies) of a shared Z helper: " + "; ".join(offenders)
        + ". They are one reduction (reduce_pages), one ZSpec from a block (ZSpec.from_block) and one range parser "
        "(parse_range); the reduction and spec copies disagreed on bad input, and the range split was a third copy."
    )


def test_running_max_copies_the_first_plane_keeps_the_dtype_and_says_nothing_for_no_planes():
    from pipeline.zstack import running_max

    first = np.array([[1, 9], [3, 4]], dtype=np.uint16)
    second = np.array([[5, 2], [3, 7]], dtype=np.uint16)
    one = running_max(iter([first]))
    assert one is not first and not np.shares_memory(one, first)          # a view of a closed file would die with it
    both = running_max(p for p in (first, second))
    assert both.dtype == np.uint16 and both.tolist() == [[5, 9], [3, 7]]
    assert first.tolist() == [[1, 9], [3, 4]]                                # the inputs are not written into
    assert running_max([]) is None


def test_the_converters_projections_are_that_running_max():
    """ome_explode's per-position maximum and a plane-by-plane max of the same pages agree byte for byte.

    The pages are ordered so the brightest (4) is neither first nor last: a projection that returned the first page named
    (``_read_page(..., indices[0])``) or the last would differ from the maximum.
    """
    from pipeline.ome_explode import _series_plane
    from pipeline.zstack import reduce_pages, open_stack

    with tifffile.TiffFile(io.BytesIO(_ramp_stack())) as tif, open_stack(_ramp_stack()) as stack:
        got = _series_plane(tif.series[0], "ZYX", 0, 0, [1, 4, 3])
        assert np.array_equal(got, reduce_pages(stack, "max", [1, 4, 3]))
        assert not np.array_equal(got, reduce_pages(stack, "max", [1]))

# ── one first-image depth ─────────────────────────────────────────────────────────────────────────────────────
# Every probe of a dataset's or well's first image member goes through ``pipeline.zstack_record.probe_first_member`` /
# ``first_member_depth``: one image per channel (the first of each by sorted name), the deepest of them, and one failure
# value (1; ``unreadable`` for the caller that must tell a failure from a flat image).
GFP_FIRST_WRITTEN = "Exp1_GFP_A01_F001_0h.tif"          # 5 pages, kept planes [2, 4, 6, 8, 10]; written first
BF_SORTS_FIRST = "Exp1_BF_A01_F001_0h.tif"              # 1 page; written second, and first by name


def _paged_tif(pages: int, plane_indices=None) -> bytes:
    import io

    import numpy as np

    from pipeline.zstack import write_stack

    buf = io.BytesIO()
    stack = np.arange(pages * 16, dtype=np.uint16).reshape(pages, 4, 4)
    if pages == 1:
        import tifffile
        tifffile.imwrite(buf, stack[0])
    else:
        write_stack(buf, stack, z_step_um=None, plane_indices=plane_indices)
    return buf.getvalue()


def _gfp_then_bf_plate(root: Path) -> Path:
    """One well archive that stores the 5-page GFP image *before* the 1-page BF image, beside junk members the run does not
    read. ``BF`` sorts first, so a probe of the first image by name alone says 1; the plate is five planes deep."""
    (root / "in").mkdir(parents=True)
    with zipfile.ZipFile(root / "in" / "A01.zip", "w", zipfile.ZIP_STORED) as zf:
        zf.writestr("__MACOSX/._" + GFP_FIRST_WRITTEN, b"junk")
        zf.writestr(".DS_Store", b"junk")
        zf.writestr(GFP_FIRST_WRITTEN, _paged_tif(5, [2, 4, 6, 8, 10]))
        zf.writestr(BF_SORTS_FIRST, _paged_tif(1))
    return root / "in" / "A01.zip"


def test_a_one_page_bf_sorting_first_beside_five_page_gfp_probes_as_five(tmp_path):
    from pipeline.zstack_record import FirstMember, probe_first_member

    archive = _gfp_then_bf_plate(tmp_path)
    assert probe_first_member(archive) == FirstMember(GFP_FIRST_WRITTEN, 5, False)


def _unreadable_gfp(root: Path, first_kind: str) -> Path:
    """BF first by name (a 1-page TIFF, or a PNG) beside a GFP member that is not a readable TIFF."""
    (root / "in").mkdir(parents=True)
    with zipfile.ZipFile(root / "in" / "A01.zip", "w") as zf:
        if first_kind == "tif":
            zf.writestr(BF_SORTS_FIRST, _paged_tif(1))
        else:
            zf.writestr("Exp1_BF_A01_F001_0h.png", b"\x89PNG\r\n\x1a\n")
        zf.writestr(GFP_FIRST_WRITTEN, b"not a tiff at all")
    return root / "in" / "A01.zip"


@pytest.mark.parametrize("first_kind", ["tif", "png"])
def test_a_channel_that_cannot_be_read_beside_a_flat_one_is_said_not_read_as_flat(tmp_path, first_kind):
    """The deep channel may be the one that failed: the plate is not flat, the depth is a lower bound, and Analyze says so
    where it used to hide the card in silence."""
    from pipeline.settings_record import input_holds_no_stack
    from pipeline.zstack_record import probe_first_member
    from services.input_resolution_service import _archive_depth, probe_z_stacks, z_probe_sentence

    archive = _unreadable_gfp(tmp_path, first_kind)
    probed = probe_first_member(archive)
    assert (probed.depth, probed.unreadable, probed.unread) == (1, False, 1)
    assert _archive_depth(archive)[1] is True
    probe = probe_z_stacks(tmp_path)
    assert (probe.planes, probe.unreadable, probe.partly_unread) == (1 if first_kind == "tif" else None, 0, 1)
    assert z_probe_sentence(probe) == "1 sample well had an image that could not be read, so the depth may be more"
    assert input_holds_no_stack(tmp_path / "in") is False


def test_a_folder_is_probed_by_its_first_well_only(tmp_path):
    """A folder holding a whole plate's loose images answers for its first well (A01: one-page channels), not for a
    deeper well further along, and its schema is read from a bounded sample."""
    from pipeline.zstack_record import FirstMember, probe_first_member

    folder = tmp_path / "in"
    folder.mkdir()
    for well, channels, depth in (("A01", ("BF",), 1), ("B07", ("BF", "GFP"), 6)):
        for ch in channels:
            (folder / f"Exp1_{ch}_{well}_F001_0h.tif").write_bytes(_paged_tif(depth))
    assert probe_first_member(folder) == FirstMember("Exp1_BF_A01_F001_0h.tif", 1, False)


def test_the_probe_of_a_large_folder_reads_a_bounded_sample_of_its_names(monkeypatch):
    """The schema is inferred from a bounded sample (a stride plus tile partners), not from every name; what the probe
    answers is the first well's first image of each channel."""
    import util.schema_infer as schema_infer
    from pipeline.zstack_record import _first_image_of_each_channel

    received: list[int] = []
    real = schema_infer.infer_schema
    monkeypatch.setattr(schema_infer, "infer_schema", lambda stems, **kw: received.append(len(list(stems))) or real(stems, **kw))
    wells = [f"{r}{c:02d}" for r in "ABCDEFGH" for c in range(1, 13)]
    names = [f"Exp1_{ch}_{w}_f{f:02d}_t{t:02d}.tif" for w in wells for ch in ("BF", "DAPI", "GFP", "RFP")
             for f in range(1, 26) for t in range(1, 6)]
    assert _first_image_of_each_channel(names) == [f"Exp1_{ch}_A01_f01_t01.tif" for ch in ("BF", "DAPI", "GFP", "RFP")]
    assert len(names) == 48_000
    assert received and max(received) <= schema_infer._SAMPLE_LIMIT + schema_infer._PARTNER_PICKS * 8


def _channel_last_names() -> list[tuple[str, int]]:
    """1,600 members of one well, the channel varying fastest (``A01_f001_t01_BF.tif``): BF one page, the others five."""
    return [(f"A01_f{f:03d}_t{t:02d}_{c}.tif", 1 if c == "BF" else 5)
            for f in range(1, 101) for t in range(1, 5) for c in ("BF", "DAPI", "GFP", "RFP")]


@pytest.mark.parametrize("where", ["a zip", "a folder"])
def test_a_plate_whose_channel_token_varies_fastest_still_reads_its_stack(tmp_path, where):
    """A stride over such names lands on one channel (BF, flat) and finds no channel slot; the tile partners in the sample
    supply the other channels, so the first image of each is probed and the deepest wins."""
    from pipeline.zstack_record import probe_first_member

    one, five = _paged_tif(1), _paged_tif(5)
    members = _channel_last_names()
    if where == "a zip":
        source = tmp_path / "A01.zip"
        with zipfile.ZipFile(source, "w") as zf:
            for name, pages in members:
                zf.writestr(name, one if pages == 1 else five)
    else:
        source = tmp_path / "in"
        source.mkdir()
        for name, pages in members:
            (source / name).write_bytes(one if pages == 1 else five)
    probed = probe_first_member(source)
    assert (probed.name, probed.depth, probed.unreadable) == ("A01_f001_t01_DAPI.tif", 5, False)


def test_every_schema_sample_of_a_long_listing_goes_through_one_sampler():
    """The folder scans, Analyze's run-time detection and the Z probe draw their schema sample from
    ``util.schema_infer.sample_names``; none strides on its own."""
    import util.schema_infer as schema_infer
    from services import run_detect

    names = [name[:-4] for name, _ in _channel_last_names()]
    sample = schema_infer.sample_names(names)
    guess = schema_infer.infer_schema(sample)
    assert guess is not None and guess.fields == ["well", "fov", "timepoint", "channel"]
    assert "_spread" not in vars(run_detect) and "with_tile_partners" not in vars(run_detect)


def test_a_plate_whose_channels_are_all_one_page_reads_as_flat(tmp_path):
    from pipeline.zstack_record import FirstMember, probe_first_member

    (tmp_path / "in").mkdir()
    with zipfile.ZipFile(tmp_path / "in" / "A01.zip", "w") as zf:
        zf.writestr(GFP_FIRST_WRITTEN, _paged_tif(1))
        zf.writestr(BF_SORTS_FIRST, _paged_tif(1))
    assert probe_first_member(tmp_path / "in" / "A01.zip") == FirstMember(BF_SORTS_FIRST, 1, False)


def test_the_deepest_channel_decides_wherever_it_sorts(tmp_path):
    """The deep channel is probed whether it sorts before or after the flat one, and a second image of a channel (another
    field) is not what stands for it."""
    from pipeline.zstack_record import FirstMember, probe_first_member

    (tmp_path / "in").mkdir()
    with zipfile.ZipFile(tmp_path / "in" / "A01.zip", "w") as zf:
        zf.writestr("Exp1_AA_A01_F001_0h.tif", _paged_tif(1))
        zf.writestr("Exp1_ZZ_A01_F001_0h.tif", _paged_tif(3))
        zf.writestr("Exp1_ZZ_A01_F002_0h.tif", _paged_tif(7))        # not ZZ's first image: never opened
    assert probe_first_member(tmp_path / "in" / "A01.zip") == FirstMember("Exp1_ZZ_A01_F001_0h.tif", 3, False)


@pytest.mark.parametrize("where", ["a folder", "a nested folder"])
def test_a_folder_of_loose_images_is_probed_per_channel_too(tmp_path, where):
    from pipeline.zstack_record import FirstMember, probe_first_member

    folder = tmp_path / "in" if where == "a folder" else tmp_path / "in" / "A01"
    folder.mkdir(parents=True)
    (folder / GFP_FIRST_WRITTEN).write_bytes(_paged_tif(5))
    (folder / BF_SORTS_FIRST).write_bytes(_paged_tif(1))
    (folder / ("._" + BF_SORTS_FIRST)).write_bytes(b"junk")
    assert probe_first_member(tmp_path / "in") == FirstMember(GFP_FIRST_WRITTEN, 5, False)
    (folder / GFP_FIRST_WRITTEN).unlink()
    assert probe_first_member(tmp_path / "in") == FirstMember(BF_SORTS_FIRST, 1, False)


def test_every_probe_of_the_first_image_names_the_same_member(tmp_path):
    """The run's block, Analyze's input probe, the Datasets pages and Review's fallback read one archive and say one depth."""
    from datasets.core.dataset_paths import DatasetPaths, dataset_depth
    from pipeline.zstack_record import first_member_depth, plate_depth
    from review.core.dataset_state import DatasetState
    from review.data import dataset_dims
    from services.input_resolution_service import probe_z_stacks

    archive = _gfp_then_bf_plate(tmp_path)
    assert first_member_depth(archive) == 5
    assert plate_depth([("A01", archive)]) == 5
    assert dataset_depth(DatasetPaths(tmp_path, tmp_path / "in", tmp_path / "out")) == (5, True)
    probe = probe_z_stacks(tmp_path)
    assert (probe.planes, probe.sampled) == (5, 1)
    ds = DatasetState()
    ds.in_dir, ds.well_paths = tmp_path / "in", {"A01": tmp_path / "out" / "A01_out.zip"}
    ctx = SimpleNamespace(state=SimpleNamespace(dataset=ds))
    assert dataset_dims._first_image_depth(ctx) == 5


def test_review_counts_the_first_image_of_a_dataset_with_no_input_archive_through_its_repository(tmp_path, monkeypatch):
    """Output-only and loose layouts have no run to agree with: the first image the repository offers is counted, as before."""
    from review.core.dataset_state import DatasetState
    from review.data import dataset_dims
    from review.data.image_repository import ImageRepository

    ds = DatasetState()
    ds.well_paths = {"A01": tmp_path / "A01_out.zip"}
    ctx = SimpleNamespace(state=SimpleNamespace(dataset=ds))
    monkeypatch.setattr(dataset_dims, "channel_options", lambda _ctx: ["GFP"])
    fluor = {("F001", "0h"): object()}
    monkeypatch.setattr(ImageRepository, "images_for_well", lambda self, well, chan: (fluor, {}, {}, {}))
    monkeypatch.setattr(ImageRepository, "page_count", staticmethod(lambda ref: 7))
    assert dataset_dims._first_image_depth(ctx) == 7
    monkeypatch.setattr(ImageRepository, "images_for_well", lambda self, well, chan: ({}, {}, {}, {}))
    assert dataset_dims._first_image_depth(ctx) == 1


def test_the_first_images_recorded_planes_are_those_of_the_same_member(tmp_path):
    """``first_member_kept`` reads the member that decided the depth: GFP's ``[2..10]``, not the flat BF's none; and among
    equally deep channels the first by name."""
    from pipeline.zstack_record import first_member_kept

    archive = _gfp_then_bf_plate(tmp_path)
    assert first_member_kept(archive) == (2, 4, 6, 8, 10)
    with zipfile.ZipFile(archive, "a") as zf:
        zf.writestr("Exp1_AF_A01_F001_0h.tif", _paged_tif(5, [1, 3, 5, 7, 9]))        # as deep as GFP, sorts before it
    assert first_member_kept(archive) == (1, 3, 5, 7, 9)


# The failure value is told apart where a caller must (Analyze's input probe) and is one value everywhere else.
def _unreadable_archive(root: Path) -> Path:
    (root / "in").mkdir(parents=True)
    (root / "in" / "A01.zip").write_bytes(b"not a zip at all")
    return root / "in" / "A01.zip"


def _png_first_archive(root: Path) -> Path:
    (root / "in").mkdir(parents=True)
    with zipfile.ZipFile(root / "in" / "A01.zip", "w") as zf:
        zf.writestr("Exp1_AA_A01_F001_0h.png", b"\x89PNG\r\n\x1a\n")
        zf.writestr("Exp1_GFP_A01_F001_0h.tif", _paged_tif(5))
    return root / "in" / "A01.zip"


def _junk_only_archive(root: Path) -> Path:
    (root / "in").mkdir(parents=True)
    with zipfile.ZipFile(root / "in" / "A01.zip", "w") as zf:
        zf.writestr("__MACOSX/._Exp1_GFP_A01_F001_0h.tif", b"junk")
        zf.writestr(".DS_Store", b"junk")
    return root / "in" / "A01.zip"


@pytest.mark.parametrize("build, member, depth, unreadable, analyze", [
    (_unreadable_archive, None, 1, True, 0),                                  # an unreadable archive is not a flat plate
    (_junk_only_archive, None, 1, False, None),                               # no image: no depth to report
    (_png_first_archive, "Exp1_GFP_A01_F001_0h.tif", 5, False, 5),            # the PNG holds no stack; GFP's does
    (_gfp_then_bf_plate, GFP_FIRST_WRITTEN, 5, False, 5),
])
def test_the_failure_value_is_one_and_the_callers_that_must_tell_a_failure_ask_for_it(
        tmp_path, build, member, depth, unreadable, analyze):
    from pipeline.zstack_record import first_member_depth, probe_first_member
    from services.input_resolution_service import _archive_depth

    archive = build(tmp_path)
    probed = probe_first_member(archive)
    assert (probed.name, probed.depth, probed.unreadable) == (member, depth, unreadable)
    assert first_member_depth(archive) == depth
    assert _archive_depth(archive) == (analyze, False)


# ── the guard ────────────────────────────────────────────────────────────────────────────────────────────────────────
#: A function that enumerates a container's members and counts pages is walking images to find a depth: that walk is
#: ``pipeline.zstack_record.probe_first_member`` for "the first image", and nothing else may spell it again.
_ENUMERATES = frozenset({"namelist", "infolist", "rglob", "iterdir", "glob", "is_run_input_member", "images_for_well"})
_COUNTS_PAGES = frozenset({"page_count", "imgref_page_count"})

#: Each function (``file::function``) that does both and is not a second answer to "how deep is the first image", with the
#: reason. A new entry needs a reason as good as these; the liveness test fails on an entry that no longer matches.
FIRST_IMAGE_WALK_EXEMPT = {
    "datasets/validate/validate_compute.py::_member_depths": (
        "counts every stack member of a container (not the first image) under Validate's probe budget, to judge each image "
        "against the record's depth"),
    "review/features/image_browser/review_image/_side_views_page.py::_fields_for_channel": (
        "counts the planes of the one member the shown frame resolves to in another channel (the 3-D view's Channel choice), "
        "the question the Z bar asks of the page's own channel in renderer's ZFrame; the first-image probe answers for a "
        "different member (the plate's first image) and would give the wrong depth for a ragged plate"),
    "review/data/dataset_dims.py::_first_image_depth": (
        "the fallback of the probe itself: a dataset with no input archive has no run to agree with, so the first image "
        "Review's repository offers for the first well is counted"),
}


def first_image_walks(source, path: str) -> list[str]:
    """``file::function`` for every function in *source* that both enumerates members and counts pages (the innermost
    function holding both calls)."""
    tree = source if isinstance(source, ast.Module) else ast.parse(source, path)
    out: list[str] = []
    functions = (ast.FunctionDef, ast.AsyncFunctionDef)

    def names(scope: ast.AST) -> set[str]:
        found: set[str] = set()
        stack = list(ast.iter_child_nodes(scope))
        while stack:
            n = stack.pop()
            if isinstance(n, ast.Attribute):
                found.add(n.attr)
            elif isinstance(n, ast.Name):
                found.add(n.id)
            if not isinstance(n, functions):
                stack.extend(ast.iter_child_nodes(n))
        return found

    for node in ast.walk(tree):
        if isinstance(node, functions):
            seen = names(node)
            if seen & _ENUMERATES and seen & _COUNTS_PAGES:
                out.append(f"{path}::{node.name}")
    return out


def test_no_module_walks_a_datasets_images_to_count_the_first_ones_planes_but_the_shared_probe():
    found: set[str] = set()
    for path in python_sources():
        if rel(path) == "pipeline/zstack_record.py":
            continue
        found.update(first_image_walks(parse_source(path), rel(path)))
    new = sorted(found - FIRST_IMAGE_WALK_EXEMPT.keys())
    assert not new, ("these functions enumerate members and count pages: use "
                     "pipeline.zstack_record.probe_first_member / first_member_depth, or (for a different question) "
                     "add a reasoned entry to FIRST_IMAGE_WALK_EXEMPT:\n" + "\n".join(new))


def test_every_exemption_of_the_first_image_walk_still_describes_one():
    found: set[str] = set()
    for path in python_sources():
        found.update(first_image_walks(parse_source(path), rel(path)))
    stale = sorted(set(FIRST_IMAGE_WALK_EXEMPT) - found)
    assert not stale, f"exemptions that no longer match a walk (delete them): {stale}"


# ══ one chip and note assembly and one field-record lookup ═══════════════════════════════════════
# Every chip, label and note of a field is ``frame_load.field_chip`` / ``field_label``. A file a converter cut holds acquisition
# planes 3, 5, 7, 9, 11 of 11; the run measured acquisition plane 7. Each caller reads ``As measured · plane 7 of 11`` (the
# acquisition's number of the acquisition's total) and never ``plane 4 of 5`` (the page of the file). When the acquired depth is
# not known (the record's timepoints state different depths) the number is printed with no total, never ``7 of 3``.
_H9E_KNOWN = ((CUT,), 5, "As measured · plane 7 of 11")
_H9E_UNKNOWN = (SAME_CUT_DIFFERENT_DEPTH, 3, "As measured · plane 7")


@pytest.fixture(params=[_H9E_KNOWN, _H9E_UNKNOWN], ids=["acquired depth known", "acquired depth unknown"])
def _cut(request, qtbot, tmp_path, monkeypatch):
    """``(ctx, chip words)``: a ctx on a cut dataset whose run measured acquisition plane 7, the shown member holding
    ``depth`` pages (its lookup stubbed; everything between the member and the words is the real code)."""
    from review.data import frame_load
    from review.data.image_repository import ImageRepository

    timepoints, depth, expected = request.param
    ctx = _frame_ctx(qtbot, tmp_path, {"handling": "plane", "plane_index": 6, "planes_total": depth}, timepoints=timepoints)
    ref = object()
    monkeypatch.setattr(ImageRepository, "page_count", staticmethod(lambda _ref: depth))
    monkeypatch.setattr("review.data.image_resolver.resolve_ref_by_fov_tp", lambda *_a, **_k: ref)
    monkeypatch.setattr(frame_load, "load_well_channel", lambda *_a, **_k: {"member": ref})
    monkeypatch.setattr(frame_load, "match_image_ref", lambda *_a, **_k: (ref, ""))
    monkeypatch.setattr("review.features.smfish.controller.input_depth", lambda *_a, **_k: depth)
    ctx.state.channel.active_image_channel = "gfp"
    ctx.state.preview.fluor = {}
    return ctx, expected


def test_field_chip_of_a_cut_file_names_the_acquisitions_plane(_cut):
    from review.data.frame_load import field_chip
    from review.domain.z_view import ZView

    ctx, expected = _cut
    depth = ctx.state.dataset.pipeline_info["z"]["planes_total"]
    assert field_chip(ctx, ZView.MEASURED, well="A01", fov="1", tp="24h", channel="GFP", depth=depth) == expected


def test_the_segmentation_chip_of_a_cut_file_names_the_acquisitions_plane(_cut):
    from review.features.image_browser.review_image import renderer
    from widgets.status_chip import StatusChip

    ctx, expected = _cut
    chip = ctx.widgets.register("_review_image_z_chip", StatusChip(""))
    renderer.update_z_chip(ctx, renderer.z_frame(ctx, well="A01", fov_raw="1", tp_raw="24h"), well="A01", fov_raw="1",
                           tp_raw="24h")
    assert chip.text() == expected


def test_the_smfish_status_line_of_a_cut_file_names_the_acquisitions_plane(_cut):
    from review.features.smfish import controller
    from review.features.smfish.tab_view import _smfish_loaded_text

    ctx, expected = _cut
    z = controller.z_field(ctx, "A01", "mcherry", "24h", "1")
    assert _smfish_loaded_text(ctx, "A01", "1", "24h", ctx.state.image_view.z_view, z).endswith(" " + expected)


def test_the_playground_chip_of_a_cut_file_names_the_acquisitions_plane(_cut):
    from review.features.image_browser.playground import zbar_view
    from widgets.status_chip import StatusChip

    ctx, expected = _cut
    chip = ctx.widgets.register(zbar_view.CHIP_KEY, StatusChip(""))
    zbar_view._sync_chip(ctx, zbar_view.dataset_z(ctx, {}, "A01", "GFP", "24h", "1"))
    assert chip.text() == expected


def test_the_scatter_popup_chip_of_a_cut_file_names_the_acquisitions_plane(_cut):
    from review.features.scatter.cell_viewer_view import measured_chips

    ctx, expected = _cut
    address = SimpleNamespace(well="A01", fov="1", tp="24h")
    assert measured_chips(ctx, address, ["GFP"]) == {"GFP": expected}


def test_the_tracking_note_of_a_cut_file_names_the_acquisitions_plane(_cut):
    pytest.importorskip("review.features.tracking", reason="the Tracking feature is not in this build")
    from review.features.tracking.z_note_compute import measured_z_note

    ctx, expected = _cut
    assert measured_z_note(ctx, "A01", "1", "24h", "GFP") == expected


def test_the_image_table_label_of_a_cut_file_names_the_acquisitions_plane(_cut):
    from review.domain.z_view import ZView
    from review.features.image_browser.image_table.image_compose import cell_z_token

    ctx, expected = _cut
    cell = {"chan": "gfp", "well": "A01", "fov": "1", "tp": "24h"}
    assert cell_z_token(ctx, cell, ZView.MEASURED) == "Z:" + expected.rsplit("plane ", 1)[1].replace(" of ", "/")


def test_the_cell_browser_tiles_note_of_a_cut_file_names_the_acquisitions_plane(_cut):
    from review.features.image_browser.cell_browser.controller import _tiles_note_line

    ctx, expected = _cut
    assert _tiles_note_line(ctx) == f"\nTiles show the measured image ({expected.removeprefix('As measured · ')})."


def test_the_nanowells_chip_of_a_cut_file_names_the_acquisitions_plane(_cut):
    from review.data.dataset_dims import source_planes
    from review.domain.z_view import ZView, nanowell_chip_text
    from review.features.nanowell.z_bar_compute import plan

    ctx, expected = _cut
    block = ctx.state.dataset.pipeline_info["z"]
    kept, total = source_planes(ctx)
    shown = plan(SimpleNamespace(z_block=block, z_kept=kept, z_record=None), block["planes_total"])
    chip = nanowell_chip_text(ZView.MEASURED, block, "GFP", numbers=shown.numbers, source_total=total, depth=shown.depth)
    assert chip.endswith("(" + expected.removeprefix("As measured · ") + ")")


def test_a_whole_volume_run_draws_no_chip_instead_of_raising(_cut):
    """``chip_text`` raises ``NotImplementedError`` for a volume run; ``update_chip`` and the Scatter popup caught only
    ``ValueError``, so both would have raised the day a volume run was written."""
    from review.features.image_browser.review_image import renderer
    from review.features.scatter.cell_viewer_view import measured_chips
    from widgets.status_chip import StatusChip

    ctx, _expected = _cut
    ctx.state.dataset.pipeline_info["z"] = {"handling": "volume", "planes_total": 5}
    chip = ctx.widgets.register("_review_image_z_chip", StatusChip("stale"))
    renderer.update_z_chip(ctx, SimpleNamespace(record=None, phase=False, numbers=None, total=None, depth=5),
                           well="A01", fov_raw="1", tp_raw="24h")
    assert chip.text() == ""
    assert measured_chips(ctx, SimpleNamespace(well="A01", fov="1", tp="24h", nucleus_id=1), ["GFP"]) == {"GFP": ""}


@pytest.fixture
def _legacy_stack(qtbot, tmp_path, monkeypatch):
    """A dataset from before the ``z`` block whose first image holds 11 planes."""
    from review.data import dataset_dims, frame_load

    ctx = _frame_ctx(qtbot, tmp_path, {"handling": None}, timepoints=(UNCUT,))
    monkeypatch.setattr(frame_load, "_depth_memo", None)
    monkeypatch.setattr(dataset_dims, "plane_options", lambda _ctx: [(str(n), n - 1) for n in range(1, 12)])
    return ctx


def test_the_image_table_labels_a_stack_from_before_the_z_block_as_the_segmentation_chip_words_it(_legacy_stack):
    """Segmentation says ``As measured · plane 1 of 11`` for it; ``cell_z_token`` returned ``""`` on the grounds that an
    unmarked image means no stack, so the Image Table showed no Z token where Segmentation showed one."""
    from review.data.frame_load import field_chip
    from review.domain.z_view import ZView
    from review.features.image_browser.image_table.image_compose import cell_z_token

    ctx = _legacy_stack
    cell = {"chan": "gfp", "well": "A01", "fov": "1", "tp": "24h"}
    assert field_chip(ctx, ZView.MEASURED, well="A01", fov="1", tp="24h", channel="gfp") == "As measured · plane 1 of 11"
    assert cell_z_token(ctx, cell, ZView.MEASURED) == "Z:1/11"
    assert cell_z_token(ctx, cell, ZView("plane", 5)) == "Z:6/11"
    assert cell_z_token(ctx, cell, ZView("max")) == "Z:max"


def test_the_image_table_labels_nothing_for_a_dataset_of_two_d_images(qtbot, tmp_path, monkeypatch):
    from review.data import dataset_dims, frame_load
    from review.domain.z_view import ZView
    from review.features.image_browser.image_table.image_compose import cell_z_token

    ctx = _frame_ctx(qtbot, tmp_path, {"handling": None}, timepoints=(UNCUT,))
    monkeypatch.setattr(frame_load, "_depth_memo", None)
    monkeypatch.setattr(dataset_dims, "plane_options", lambda _ctx: [])
    assert cell_z_token(ctx, {"chan": "gfp", "well": "A01", "fov": "1", "tp": "24h"}, ZView.MEASURED) == ""


# ── one lookup of a field's record ─────────────────────────────────────────────────────────────────────────────────
_FIELD_BLOCK = {"wells": {"A01": {"fields": [{"fov": "F001", "timepoint": "0h", "best_focus_plane_index": 3},
                                            {"fov": "F002", "timepoint": "0h", "best_focus_plane_index": 7}]}}}


@pytest.mark.parametrize("well, fov, tp, plane", [
    ("A01", "F001", "0h", 3),
    ("A1", "F001", "0h", 3),                  # the run keyed A01; a caller that says A1 is the same well
    ("a01", "F002", "0h", 7),
    ("A02", "F001", "0h", None),
    ("A1", "F009", "0h", None),
])
def test_one_lookup_finds_a_field_whichever_way_its_well_is_spelled(well, fov, tp, plane):
    pytest.importorskip("review.features.tracking", reason="the Tracking feature is not in this build")
    from review.data.frame_load import find_field_record
    from review.features.tracking._remeasure_reads import _recorded_focus_plane

    record = find_field_record(_FIELD_BLOCK, well, fov, tp)
    assert (record or {}).get("best_focus_plane_index") == plane
    assert _recorded_focus_plane({"field_quality": _FIELD_BLOCK}, well, fov, tp) == plane


def test_the_chip_of_a_best_focus_field_finds_its_record_by_either_spelling_of_the_well(qtbot, tmp_path):
    from review.data.frame_load import field_chip
    from review.domain.z_view import ZView

    ctx = _frame_ctx(qtbot, tmp_path, {"handling": "best_focus", "planes_total": 11}, timepoints=(UNCUT,))
    ctx.state.dataset.pipeline_info["field_quality"] = _FIELD_BLOCK
    for well in ("A01", "A1"):
        assert field_chip(ctx, ZView.MEASURED, well=well, fov="F002", tp="0h", channel="gfp", depth=11) == \
            "As measured · best-focus plane 8 of 11"


# ── the guard: one assembly of the words ─────────────────────────────────────────────────────────────────────────────────
# ``chip_text`` and ``label_token`` take the numbering of a cut file, the field's record, the phase flag and the depth from
# their caller, and a caller that forgot one printed ``plane 7 of 5``. ``frame_load.field_chip`` / ``field_label`` resolve
# all of it, so no module but the words' own (``z_view``) and the assembly's owner calls either.
_WORDS = ("chip_text", "label_token")
_WORDS_OWNERS = ("review/domain/z_view.py", "review/data/frame_load.py")


def z_words_offenders_in(source, path: str) -> list[str]:
    """Every call, in a module that is not :data:`_WORDS_OWNERS`, of ``chip_text`` / ``label_token``, however spelled (a name, an
    attribute of a module, or an alias of either through ``from ... import chip_text as ...``)."""
    if path in _WORDS_OWNERS:
        return []
    tree = source if isinstance(source, ast.Module) else ast.parse(source, path)
    names = set(_WORDS)
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom):
            names.update(a.asname for a in n.names if a.asname and a.name in _WORDS)
    return [f"{path}:{n.lineno} calls {_name_of(n.func)}() directly; use review.data.frame_load.field_chip / field_label"
            for n in ast.walk(tree) if isinstance(n, ast.Call) and _name_of(n.func) in names]


def test_no_module_outside_the_owners_calls_the_words_of_a_chip_or_a_label_directly():
    found: list[str] = []
    for path in python_sources():
        found.extend(z_words_offenders_in(parse_source(path), rel(path)))
    assert not found, "\n".join(found)


# ── a plane picked on a cut file is named by the acquisition (so the known-depth case separates numbering from none) ─────
# The fourth page of a file holding acquisition planes 3, 5, 7, 9, 11 is plane 9; read from the file's own numbering it is 4.
@pytest.mark.parametrize("known", [True, False], ids=["acquired depth known", "acquired depth unknown"])
def test_a_plane_picked_on_a_cut_file_is_named_by_the_acquisition(qtbot, tmp_path, monkeypatch, known):
    from review.data import frame_load
    from review.data.frame_load import field_chip
    from review.domain.z_view import ZView
    from review.features.image_browser.image_table.image_compose import cell_z_token

    timepoints, depth, page, number, of = ((CUT,), 5, 3, 9, " of 11") if known else (SAME_CUT_DIFFERENT_DEPTH, 3, 1, 5, "")
    ctx = _frame_ctx(qtbot, tmp_path, {"handling": "plane", "plane_index": 6, "planes_total": depth}, timepoints=timepoints)
    view = ZView("plane", page)
    assert field_chip(ctx, view, well="A01", fov="1", tp="24h", channel="gfp", depth=depth) == \
        f"Plane {number}{of} · not measured (measured on plane 7)"
    monkeypatch.setattr(frame_load, "member_depth", lambda *_a, **_k: depth)
    cell = {"chan": "gfp", "well": "A01", "fov": "1", "tp": "24h"}
    assert cell_z_token(ctx, cell, view) == f"Z:{number}{of.replace(' of ', '/')}"


def test_the_image_table_numbers_a_channel_by_its_own_members_cut(qtbot, tmp_path, monkeypatch):
    """The run block's ``planes_total`` (5) is the first channel's; this channel's member holds 3 pages (kept 2, 4, 6 of 11). The
    label asked with the dataset's depth cannot find the cut (``Z:2/5``); asked with the member's own it is acquisition plane
    5 of 11."""
    from review.data import frame_load
    from review.data.image_repository import ImageRepository
    from review.domain.z_view import ZView
    from review.features.image_browser.image_table.image_compose import cell_z_token

    record = ({"z_import": "kept", "z_planes": 11, KEY: [2, 4, 6]},)
    ctx = _frame_ctx(qtbot, tmp_path, {"handling": "max", "planes_total": 5, "plane_indices": [2, 4, 6]}, timepoints=record)
    ref = object()
    monkeypatch.setattr(ImageRepository, "page_count", staticmethod(lambda _ref: 3))
    monkeypatch.setattr(frame_load, "load_well_channel", lambda *_a, **_k: {"member": ref})
    monkeypatch.setattr(frame_load, "match_image_ref", lambda *_a, **_k: (ref, ""))
    cell = {"chan": "gfp", "well": "A01", "fov": "1", "tp": "24h"}
    assert cell_z_token(ctx, cell, ZView("plane", 1)) == "Z:5/11"


# ── a refused block is said once per dataset, not once per process ───────────────────────────────────────────────────────
def test_a_refused_block_is_logged_once_for_each_dataset(qtbot, tmp_path, caplog):
    from review.data import frame_load
    from review.domain.z_view import ZView

    frame_load._said.clear()
    bad = {"handling": "plane", "planes_total": 5}                      # a plane run that records no plane
    first = _frame_ctx(qtbot, tmp_path / "a", bad)
    second = _frame_ctx(qtbot, tmp_path / "b", bad)
    with caplog.at_level("WARNING", logger=frame_load.logger.name):
        for ctx in (first, first, second, second):
            assert frame_load.field_chip(ctx, ZView.MEASURED, well="A01", fov="1", tp="0", channel="gfp", depth=5) == ""
    assert len([r for r in caplog.records if r.name == frame_load.logger.name]) == 2


# ── a dataset of 2-D images costs its labels and tooltips no image read ──────────────────────────────────────────────────
def test_the_labels_of_a_dataset_of_two_d_images_count_no_pages(qtbot, tmp_path, monkeypatch):
    """``cell_z_token`` ran on every burned-in label and every cell tooltip and counted a member's pages first; a zipped 2-D
    member was re-read for each. The gate is the dataset's (``frame_load.dataset_has_z``), so nothing is opened."""
    from review.data import frame_load
    from review.data.image_repository import ImageRepository
    from review.domain.z_view import ZView
    from review.features.image_browser.image_table.image_compose import cell_identity_label, cell_z_token

    ctx = _frame_ctx(qtbot, tmp_path, {"handling": None}, timepoints=(UNCUT,))
    ctx.state.review_image.has_stacks = False
    calls: list[str] = []
    monkeypatch.setattr(ImageRepository, "page_count", staticmethod(lambda _ref: calls.append("page_count") or 1))
    monkeypatch.setattr(frame_load, "load_well_channel", lambda *_a, **_k: calls.append("scan") or {})
    ctx.state.image_table.image_cache = {}
    cell = {"chan": "gfp", "well": "A01", "fov": "1", "tp": "24h"}
    for _ in range(5):
        assert cell_z_token(ctx, cell, ZView.MEASURED) == ""
        cell_identity_label(ctx, cell)
    assert calls == []


def test_the_image_table_asks_for_a_members_pages_with_its_own_cache_channel_and_well(qtbot, tmp_path, monkeypatch):
    """Only the page count and the match are stubbed; the scan the count rests on is spied, so a ``member_depth`` that ignored
    the caller's cache (even an empty one), the channel or the well would show."""
    from review.data import frame_load
    from review.data.image_repository import ImageRepository
    from review.domain.z_view import ZView
    from review.features.image_browser.image_table.image_compose import cell_z_token

    ctx = _frame_ctx(qtbot, tmp_path, {"handling": "max", "planes_total": 5, "plane_indices": [0]}, timepoints=(CUT,))
    shared: dict = {}
    ctx.state.image_table.image_cache = shared
    seen: list[tuple] = []

    def scan(_ctx, cache, well, chan_lower, **_kw):
        seen.append((cache, well, chan_lower))
        return {"member": object()}

    monkeypatch.setattr(frame_load, "load_well_channel", scan)
    monkeypatch.setattr(frame_load, "match_image_ref", lambda fluor, *_a: (next(iter(fluor.values())), ""))
    monkeypatch.setattr(ImageRepository, "page_count", staticmethod(lambda _ref: 5))
    cell_z_token(ctx, {"chan": "GFP", "well": "A01", "fov": "1", "tp": "24h"}, ZView.MEASURED)
    assert len(seen) == 1 and seen[0][0] is shared and seen[0][1:] == ("A01", "gfp")


# ── one reading of the recorded focus plane ──────────────────────────────────────────────────────────────────────────────
def test_a_boolean_focus_plane_is_no_plane_to_any_reader():
    """``True`` is an ``int``: ``int(True) + 1`` read as plane 2 in the chip, the label and the frame's resolver, each of which
    had its own ``int(index)``. Every reader is ``recorded_focus_plane`` now, so a record holding a boolean holds no plane."""
    from pipeline.field_quality import note_end_plane
    from pipeline.field_quality_record import FOCUS_PLANE_KEY
    from pipeline.zstack import ZSpec
    from review.domain.z_view import ZView, chip_text, label_token, resolve

    record = {FOCUS_PLANE_KEY: True, "z_planes": 5}
    block = {"handling": "best_focus", "planes_total": 5}
    assert chip_text(ZView.MEASURED, z_block=block, field_record=record) == "As measured · best-focus plane not recorded"
    assert label_token(ZView.MEASURED, z_block=block, field_record=record) == "Z:focus"
    assert resolve(ZView.MEASURED, z_block=block, field_record=record, phase=False, well="A01") is None
    acquisition = dict(record)
    note_end_plane(acquisition, ZSpec("best_focus"))
    assert "best_focus_edge" not in acquisition


# ── the Z step clause ───────────────────────────────────────────────────

def test_the_step_clause_is_worded_once():
    from util.z_words import step_clause

    assert step_clause(0.5) == ", 0.5 µm apart"
    assert step_clause(0.5, sep=" · ", unset="Z step not set") == " · 0.5 µm apart"
    assert step_clause(None, sep=" · ", unset="Z step not set") == " · Z step not set"
    assert step_clause(None, unset="Z step not recorded") == ", Z step not recorded"
    for unstated in (None, 0, -1.0, True, "0.5"):
        assert step_clause(unstated) == "", unstated


def step_wording_offenders_in(source, path: str) -> list[str]:
    """Every string constant, in a module other than ``util/z_words.py``, that words a stated Z step (``µm apart``) in code
    (a docstring that quotes the wording, marked by double backticks, is not code)."""
    if path == "util/z_words.py":
        return []
    tree = source if isinstance(source, ast.Module) else ast.parse(source, path)
    return [f"{path}:{n.lineno} words a stated Z step itself; call util.z_words.step_clause"
            for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and "µm apart" in n.value and "``" not in n.value]


def test_no_module_words_a_stated_step_but_the_shared_helper():
    """The wording ``µm apart`` is written in ``util/z_words.py`` alone; a readout that needs it calls ``step_clause``."""
    offenders: list[str] = []
    for path in python_sources():
        offenders.extend(step_wording_offenders_in(parse_source(path), rel(path)))
    assert not offenders, offenders
