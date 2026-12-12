"""The Z-stack work's shared helpers: one reading of the kept planes and the kept depth, and the guard that holds it.

H9a's half. ``util.acquisition_record.dataset_z`` reads a record's ``z_plane_indices_kept`` once and returns ``kept`` (a
tuple of acquisition indices, or ``None``), ``kept_differs`` (some timepoint is cut and no one list describes the
dataset) and ``kept_depth`` (the depth the files hold); every reader of the key goes through them, and no module
outside ``util/acquisition_record.py`` indexes the raw key of a ``dataset_z`` result (the guard below).

Later H9 rows add their helpers' tests to this file.
"""
from __future__ import annotations

import ast
import zipfile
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


# ── H9c: one first-image depth ─────────────────────────────────────────────────────────────────────────────────────
# Every probe of a dataset's or well's first image member goes through ``pipeline.zstack_record.probe_first_member`` /
# ``first_member_depth``: the first image of the archive by sorted name, and one failure value (1; ``unreadable`` for the
# caller that must tell a failure from a flat image). Tracker §10.18 A5.
GFP_FIRST_WRITTEN = "Exp1_GFP_A01_F001_0h.tif"          # 5 pages, kept planes [2, 4, 6, 8, 10]; written first
BF_SORTS_FIRST = "Exp1_BF_A01_F001_0h.tif"              # 1 page; written second, and first by name


def _tif(pages: int, plane_indices=None) -> bytes:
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
    read. The run's ``plate_depth`` says 1 (``BF`` sorts first); a probe taking the archive's own order says 5."""
    (root / "in").mkdir(parents=True)
    with zipfile.ZipFile(root / "in" / "A01.zip", "w", zipfile.ZIP_STORED) as zf:
        zf.writestr("__MACOSX/._" + GFP_FIRST_WRITTEN, b"junk")
        zf.writestr(".DS_Store", b"junk")
        zf.writestr(GFP_FIRST_WRITTEN, _tif(5, [2, 4, 6, 8, 10]))
        zf.writestr(BF_SORTS_FIRST, _tif(1))
    return root / "in" / "A01.zip"


def test_the_first_image_is_the_first_by_name_not_the_first_written(tmp_path):
    from pipeline.zstack_record import FirstMember, probe_first_member

    archive = _gfp_then_bf_plate(tmp_path)
    assert probe_first_member(archive) == FirstMember(BF_SORTS_FIRST, 1, False)


@pytest.mark.parametrize("where", ["a folder", "a nested folder"])
def test_a_folder_of_loose_images_is_probed_by_name_too(tmp_path, where):
    from pipeline.zstack_record import FirstMember, probe_first_member

    folder = tmp_path / "in" if where == "a folder" else tmp_path / "in" / "A01"
    folder.mkdir(parents=True)
    (folder / GFP_FIRST_WRITTEN).write_bytes(_tif(5))
    (folder / BF_SORTS_FIRST).write_bytes(_tif(1))
    (folder / ("._" + BF_SORTS_FIRST)).write_bytes(b"junk")
    assert probe_first_member(tmp_path / "in") == FirstMember(BF_SORTS_FIRST, 1, False)
    (folder / BF_SORTS_FIRST).unlink()
    assert probe_first_member(tmp_path / "in") == FirstMember(GFP_FIRST_WRITTEN, 5, False)


def test_every_probe_of_the_first_image_names_the_same_member(tmp_path):
    """The run's block, Analyze's input probe, the Datasets pages and Review's fallback read one archive and say one depth."""
    from datasets.core.dataset_paths import DatasetPaths, dataset_depth
    from pipeline.zstack_record import first_member_depth, plate_depth
    from review.core.dataset_state import DatasetState
    from review.data import dataset_dims
    from services.input_resolution_service import probe_z_stacks

    archive = _gfp_then_bf_plate(tmp_path)
    assert first_member_depth(archive) == 1
    assert plate_depth([("A01", archive)]) == 1
    assert dataset_depth(DatasetPaths(tmp_path, tmp_path / "in", tmp_path / "out")) == (1, True)
    probe = probe_z_stacks(tmp_path)
    assert (probe.planes, probe.sampled) == (1, 1)                       # the old walk said (5, 1)
    ds = DatasetState()
    ds.in_dir, ds.well_paths = tmp_path / "in", {"A01": tmp_path / "out" / "A01_out.zip"}
    ctx = SimpleNamespace(state=SimpleNamespace(dataset=ds))
    assert dataset_dims._first_image_depth(ctx) == 1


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
    """``first_member_kept`` walks the archive by the same rule: BF (which records none) is first, not GFP's ``[2..10]``."""
    from pipeline.zstack_record import first_member_kept

    archive = _gfp_then_bf_plate(tmp_path)
    assert first_member_kept(archive) is None
    with zipfile.ZipFile(archive, "a") as zf:
        zf.writestr("Exp1_AF_A01_F001_0h.tif", _tif(5, [2, 4, 6, 8, 10]))       # sorts before BF
    assert first_member_kept(archive) == (2, 4, 6, 8, 10)


# The failure value is told apart where a caller must (Analyze's input probe) and is one value everywhere else.
def _unreadable_archive(root: Path) -> Path:
    (root / "in").mkdir(parents=True)
    (root / "in" / "A01.zip").write_bytes(b"not a zip at all")
    return root / "in" / "A01.zip"


def _png_first_archive(root: Path) -> Path:
    (root / "in").mkdir(parents=True)
    with zipfile.ZipFile(root / "in" / "A01.zip", "w") as zf:
        zf.writestr("Exp1_AA_A01_F001_0h.png", b"\x89PNG\r\n\x1a\n")
        zf.writestr("Exp1_GFP_A01_F001_0h.tif", _tif(5))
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
    (_png_first_archive, "Exp1_AA_A01_F001_0h.png", 1, False, None),          # the first image holds no stack
    (_gfp_then_bf_plate, BF_SORTS_FIRST, 1, False, 1),
])
def test_the_failure_value_is_one_and_the_callers_that_must_tell_a_failure_ask_for_it(
        tmp_path, build, member, depth, unreadable, analyze):
    from pipeline.zstack_record import first_member_depth, probe_first_member
    from services.input_resolution_service import _archive_depth

    archive = build(tmp_path)
    probed = probe_first_member(archive)
    assert (probed.name, probed.depth, probed.unreadable) == (member, depth, unreadable)
    assert first_member_depth(archive) == depth
    assert _archive_depth(archive) == analyze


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
