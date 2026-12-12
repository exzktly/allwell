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


# ══ H9d: one acquisition-index-to-page mapping, one frame resolver, one bar sync, one bar construction ══════════════════
# A file a converter cut holds five planes of an eleven-plane acquisition: its pages are acquisition planes 3, 5, 7, 9, 11
# (indices 2, 4, 6, 8, 10). The run records the acquisition's index, and every viewer's bar steps the file's pages.
_CUT_FILE_DEPTH = 5
_PLANE_RUN = {"handling": "plane", "plane_index": 4, "planes_total": 5}           # acquisition plane 5: page 1 of the file
_NOT_HELD_RUN = {"handling": "plane", "plane_index": 5, "planes_total": 5}        # acquisition plane 6: no page holds it


def _frame_ctx(qtbot, tmp_path: Path, z_block: dict, *, timepoints=(CUT,)):
    """A production ctx (the minimal shell) a viewer can resolve a frame from: the dataset's sidecar, and the record in
    ``in/`` beside its folder."""
    from tests._minimal_shell import minimal_shell

    ctx, _window = minimal_shell(qtbot)
    ctx.state.dataset.data_dir = _dataset(tmp_path, timepoints)
    ctx.state.dataset.pipeline_info = {"z": z_block}
    ctx.state.review_image.has_stacks = True
    return ctx


@pytest.mark.parametrize("z_block, timepoints, page, numbers, total", [
    (_PLANE_RUN, (CUT,), 1, (3, 5, 7, 9, 11), 11),            # held: acquisition plane 5 is the file's second page
    (_NOT_HELD_RUN, (CUT,), None, (3, 5, 7, 9, 11), 11),      # not held: the old inline mapping kept index 5, past the file
    ({**_PLANE_RUN, "plane_index": 10}, (CUT,), 4, (3, 5, 7, 9, 11), 11),
    ({**_PLANE_RUN, "plane_index": 7}, (UNCUT,), None, None, None),   # an uncut file of 5 pages has no page 7
    (_PLANE_RUN, (UNCUT,), 4, None, None),                    # an uncut file's pages are the acquisition's own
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
    (_PLANE_RUN, (CUT,), (1, (3, 5, 7, 9, 11), 11)),
    (_NOT_HELD_RUN, (CUT,), (None, (3, 5, 7, 9, 11), 11)),
    ({**_PLANE_RUN, "plane_index": 7}, (UNCUT,), (None, None, None)),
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
    ctx = _page(qtbot, tmp_path, _PLANE_RUN)
    bar = ctx.widgets.get("_smfish_z_bar")
    assert not bar.isHidden() and bar.scrubber.readout.text() == "5 / 11"


def test_the_smfish_bar_opens_on_the_first_page_when_the_file_does_not_hold_the_measured_plane(qtbot, tmp_path):
    """Acquisition plane 6 is in no page of the cut file. The inline mapping kept index 5 as the page, past the five pages, so
    the bar opened on its last (``11 / 11``) and read as measured on a plane the run did not measure there."""
    from tests.test_zstack_smfish import _page

    write_record_file(tmp_path / "in" / "acquisition.json", _record(CUT))
    ctx = _page(qtbot, tmp_path, _NOT_HELD_RUN)
    assert ctx.widgets.get("_smfish_z_bar").scrubber.readout.text() == "3 / 11"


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
    ctx = _frame_ctx(qtbot, tmp_path, _PLANE_RUN)
    read = read_for_field(ctx, ZView.MEASURED, "A01", "gfp", "24h", "1")
    assert (read.kind, read.plane_index, read.acquisition, read.kept) == expected
    data = SimpleNamespace(z_block=_PLANE_RUN, z_kept=(2, 4, 6, 8, 10), grids={})
    read = tile_read(data, "A01", "24h", "1", "gfp")
    assert (read.kind, read.plane_index, read.acquisition, read.kept) == expected


# ── the guard ────────────────────────────────────────────────────────────────────────────────────────────────────────────
# Four rules, each held by the module that owns it: the page of an acquisition plane is ``dataset_dims.measured_page``'s;
# a bar's planes are ``ZBar.sync``'s to set; a bar is built by ``build_bar``; a measured read is marked by
# ``frame_load.measured_read``. A fifth copy of any of them is how Segmentation and smFISH came to disagree with the
# Playground. The exemptions are whole modules because each owner is one module.
_PAGE_OWNER = "review/data/dataset_dims.py"
_BAR_OWNER = "review/core/z_bar_view.py"
_READ_OWNER = "review/data/frame_load.py"


def _name_of(node: ast.AST) -> str:
    return node.id if isinstance(node, ast.Name) else node.attr if isinstance(node, ast.Attribute) else ""


def z_viewer_offenders_in(source, path: str) -> list[str]:
    """Every place *source* (a module's text or tree) does what only one module may: map an acquisition plane to a page
    (``numbers.index(...)``, ``<x> + 1 in numbers``), call ``set_planes`` on a bar, construct a ``ZBar``, or build a read with
    ``acquisition=True``. *path* decides which of the four are the module's own (:data:`_PAGE_OWNER` and the rest)."""
    tree = source if isinstance(source, ast.Module) else ast.parse(source, path)
    out: list[str] = []
    for n in ast.walk(tree):
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute):
            if n.func.attr == "index" and _name_of(n.func.value) == "numbers" and path != _PAGE_OWNER:
                out.append(f"{path}:{n.lineno} maps an acquisition plane to a page with numbers.index(); "
                           "use review.data.dataset_dims.measured_page (through frame_load.resolve_frame)")
            if n.func.attr == "set_planes" and path != _BAR_OWNER:
                out.append(f"{path}:{n.lineno} sets a bar's planes by hand; use ZBar.sync")
        if (isinstance(n, ast.Compare) and any(isinstance(op, ast.In) for op in n.ops)
                and isinstance(n.left, ast.BinOp) and isinstance(n.left.op, ast.Add)
                and any(_name_of(c) == "numbers" for c in n.comparators) and path != _PAGE_OWNER):
            out.append(f"{path}:{n.lineno} asks `<index> + 1 in numbers` (is the plane held?); use "
                       "review.data.dataset_dims.measured_page")
        if isinstance(n, ast.Call) and _name_of(n.func) == "ZBar" and path != _BAR_OWNER:
            out.append(f"{path}:{n.lineno} constructs a ZBar; use review.core.z_bar_view.build_bar")
        if (isinstance(n, ast.Call) and _name_of(n.func) == "replace" and path != _READ_OWNER
                and any(k.arg == "acquisition" and isinstance(k.value, ast.Constant) and k.value.value is True
                        for k in n.keywords)):
            out.append(f"{path}:{n.lineno} marks a read acquisition=True by hand; use review.data.frame_load.measured_read")
    return out


def test_one_module_owns_each_of_the_viewers_z_steps():
    found: list[str] = []
    for path in python_sources():
        found.extend(z_viewer_offenders_in(parse_source(path), rel(path)))
    assert not found, "\n".join(found)
