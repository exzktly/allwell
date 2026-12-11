"""Best focus on an end plane is flagged per field, counted in the run summary and shown in QC Triage (row P8).

Fixtures are built so the right and wrong answers differ: one field is sharpest at plane 0 and another in the middle
(so "always true" and "never true" both fail), a strided set whose last measured plane is not the stack's last plane
(so comparing with ``0`` and ``planes_total - 1`` fails), and a block with one record lacking the key (so counting over
every measured field fails).
"""
from __future__ import annotations

import io
import json
import zipfile
from types import SimpleNamespace

import tifffile

import process_microscopy as pm
from pipeline.field_quality import FIELD_QUALITY_BLOCK, focus_on_end_plane, read_field_quality_block
from pipeline.field_quality_record import summarize
from pipeline.zstack import ZSpec
from review.core.dataset_state import DatasetState
from review.features.home.triage import collect as tc
from tests._pipeline_plate import run_main, stubbed_segmenter  # noqa: F401 (fixture)
from tests.test_zstack_reduce_run import DEPTH, _stack


def test_the_edge_is_the_measured_set_s_ends():
    assert focus_on_end_plane(0, list(range(11))) is True
    assert focus_on_end_plane(10, list(range(11))) is True
    assert focus_on_end_plane(5, list(range(11))) is False
    assert focus_on_end_plane(8, [2, 4, 6, 8]) is True        # the strided set's last plane, not the range's 10
    assert focus_on_end_plane(10, [2, 4, 6, 8]) is False      # not a plane that was measured at all
    assert focus_on_end_plane(None, list(range(11))) is None
    assert focus_on_end_plane(3, None) is None
    assert focus_on_end_plane(0, [0]) is None                 # a single plane has no end to land on


def _run(tmp_path, monkeypatch, sharp_by_fov, depth, extra=()):
    plate = tmp_path / "plate"
    (plate / "in").mkdir(parents=True)
    with zipfile.ZipFile(plate / "in" / "C01.zip", "w") as zf:
        for fov, sharp in sharp_by_fov.items():
            for channel in ("DAPI", "GFP"):
                buf = io.BytesIO()
                tifffile.imwrite(buf, _stack(sharp=sharp, depth=depth), photometric="minisblack")
                zf.writestr(f"exp_{channel}_C01_{fov}_0h.tif", buf.getvalue())
    assert run_main(monkeypatch, plate, extra=("--z_handling", "best_focus", *extra)) == 0
    fields = read_field_quality_block(plate / "out" / pm.PIPELINE_INFO_FILENAME)["wells"]["C01"]["fields"]
    return {f["fov"]: (f["best_focus_plane_index"], f.get("best_focus_edge")) for f in fields}


def test_the_run_marks_an_end_plane_field(tmp_path, monkeypatch, stubbed_segmenter):
    assert _run(tmp_path, monkeypatch, {"F001": 0, "F002": 2}, DEPTH) == {"F001": (0, True), "F002": (2, False)}


def test_the_run_judges_the_edge_against_the_range_and_stride_it_considered(tmp_path, monkeypatch, stubbed_segmenter):
    # Planes 1, 3 and 5 of 7 are considered: plane 5 is an end of that set though not of the stack, plane 3 is its middle.
    got = _run(tmp_path, monkeypatch, {"F001": 5, "F002": 3}, 7, extra=("--z_range_index", "1:6", "--z_step_every", "2"))
    assert got == {"F001": (5, True), "F002": (3, False)}


def test_a_range_alone_moves_the_edge_inward(tmp_path, monkeypatch, stubbed_segmenter):
    got = _run(tmp_path, monkeypatch, {"F001": 2, "F002": 4}, 7, extra=("--z_range_index", "2:5"))
    assert got == {"F001": (2, True), "F002": (4, False)}


def _fields(*edges):
    return [{"fov": str(i + 1), "timepoint": "0", **({} if e is None else {"best_focus_edge": e})}
            for i, e in enumerate(edges)]


def _block(fields):
    return {"wells": {"A01": {"well": "A01", "fields": fields, "measured": len(fields), "measured_of": len(fields)}},
            "partial_wells": [], "measured": len(fields), "measured_of": len(fields)}


def test_the_summary_counts_end_plane_fields():
    assert summarize(_block(_fields(True, False, False))).endswith("1 of 3 fields focused on an end plane.")
    assert summarize(_block(_fields(False, False, False))).endswith("0 of 3 fields focused on an end plane.")
    assert "end plane" not in summarize(_block(_fields(None, None, None)))
    # the denominator is the fields that carry the key: the key-less record is not counted
    assert summarize(_block(_fields(True, None, False))).endswith("1 of 2 fields focused on an end plane.")
    partial = _block(_fields(True, False))
    partial["partial_wells"] = ["A01"]
    assert summarize(partial).endswith("1 of 2 fields focused on an end plane.")


def _ctx(tmp_path, fields, *, z=None):
    ds = DatasetState()
    ds.begin_load(tmp_path)
    ds.well_paths["A01"] = tmp_path / "measurements_A01.csv"
    info = {FIELD_QUALITY_BLOCK: _block(fields),
            "z": z or {"handling": "best_focus", "planes_total": 5, "plane_indices": [0, 1, 2, 3, 4]}}
    ds.pipeline_info = info
    (tmp_path / "pipeline_info.json").write_text(json.dumps(info))
    return SimpleNamespace(state=SimpleNamespace(dataset=ds, qc=SimpleNamespace(params=None)),
                           persistence=SimpleNamespace(save=lambda *_: None),
                           features=SimpleNamespace(call=lambda *a, **k: True))


def _z(depth, range_index=None, step=None):
    return {"handling": "best_focus", "planes_total": depth, "range_index": range_index, "step_every": step}


def _edge_field(fov, index, depth=5, range_index=None, step=None):
    """A record as the run writes it: the flag comes from ``focus_on_end_plane``, as ``_load_image_group`` sets it."""
    planes = ZSpec(handling="best_focus", range_index=range_index, step_every=step or 1).planes(depth)
    return {"fov": fov, "timepoint": "0", "best_focus_plane_index": index, "z_planes": depth,
            "best_focus_edge": focus_on_end_plane(index, planes)}


def _details(tmp_path, fields, z=None):
    return [(r.fov, r.detail) for r in tc.triage_rows(_ctx(tmp_path, fields, z=z)) if r.kind == tc.KIND_FOCUS_EDGE]


WHOLE = "The stack may have missed focus."


def test_triage_shows_an_end_plane_field(tmp_path):
    ctx = _ctx(tmp_path, [_edge_field("1", 0), _edge_field("2", 2)])
    rows = [r for r in tc.triage_rows(ctx) if r.kind == tc.KIND_FOCUS_EDGE]
    assert [(r.well, r.fov, r.severity, r.stage, r.can_exclude, r.key) for r in rows] == [
        ("A01", "1", "warn", tc.STAGE_ACQUISITION, True, "focus_end_plane|A01|1|0|")]
    assert rows[0].detail == f"Best focus on the first plane (1 of 5). {WHOLE}"


def test_triage_names_the_last_plane(tmp_path):
    assert _details(tmp_path, [_edge_field("1", 4)]) == [("1", f"Best focus on the last plane (5 of 5). {WHOLE}")]


def test_a_narrowed_range_names_the_first_plane_measured(tmp_path):
    # planes 3..9 of 11: index 2 is the first measured plane, which is not index 0
    got = _details(tmp_path, [_edge_field("1", 2, depth=11, range_index=(2, 8))], z=_z(11, [2, 8]))
    assert got == [("1", "Best focus on the first plane measured (3 of 11). "
                         "Focus may lie outside planes 3 to 9; try a wider range.")]


def test_a_narrowed_range_names_the_last_plane_measured(tmp_path):
    got = _details(tmp_path, [_edge_field("1", 8, depth=11, range_index=(2, 8))], z=_z(11, [2, 8]))
    assert got == [("1", "Best focus on the last plane measured (9 of 11). "
                         "Focus may lie outside planes 3 to 9; try a wider range.")]


def test_a_strided_set_names_its_first_and_last_measured_planes(tmp_path):
    got = _details(tmp_path, [_edge_field("1", 8, depth=11, range_index=(2, 8), step=2)], z=_z(11, [2, 8], 2))
    assert got == [("1", "Best focus on the last plane measured (9 of 11). "
                         "Focus may lie outside planes 3 to 9; try a wider range.")]


def test_a_stride_alone_names_the_stride(tmp_path):
    # planes 1, 4, 7 and 10 of 11 are measured; the stack's 11th plane was skipped
    got = _details(tmp_path, [_edge_field("1", 9, depth=11, step=3)], z=_z(11, None, 3))
    assert got == [("1", "Best focus on the last plane measured (10 of 11). "
                         "Focus may lie on planes skipped after it; try a smaller plane stride.")]


def test_a_range_and_a_stride_that_both_cut_the_end_name_both(tmp_path):
    # range 3 to 10 of 11, then every third plane: 3, 6 and 9 are measured, so plane 10 is skipped and 11 is out of range
    got = _details(tmp_path, [_edge_field("1", 8, depth=11, range_index=(2, 9), step=3)], z=_z(11, [2, 9], 3))
    assert got == [("1", "Best focus on the last plane measured (9 of 11). Focus may lie on planes skipped after it "
                         "or outside planes 3 to 10; try a wider range or a smaller plane stride.")]


def test_a_range_to_the_stack_end_with_a_stride_blames_the_stride_only(tmp_path):
    # range 3 to 11 reaches the stack's last plane; every third plane stops at 9
    got = _details(tmp_path, [_edge_field("1", 8, depth=11, range_index=(2, 10), step=3)], z=_z(11, [2, 10], 3))
    assert got == [("1", "Best focus on the last plane measured (9 of 11). "
                         "Focus may lie on planes skipped after it; try a smaller plane stride.")]


def test_a_stride_that_reaches_the_range_end_blames_the_range_only(tmp_path):
    got = _details(tmp_path, [_edge_field("1", 8, depth=11, range_index=(2, 8), step=3)], z=_z(11, [2, 8], 3))
    assert got == [("1", "Best focus on the last plane measured (9 of 11). "
                         "Focus may lie outside planes 3 to 9; try a wider range.")]


def test_a_shallower_field_is_worded_with_its_own_depth(tmp_path):
    # the plate's deepest field has 11 planes; this one has 5 and focused on its last
    got = _details(tmp_path, [_edge_field("1", 4, depth=5)], z=_z(11))
    assert got == [("1", f"Best focus on the last plane (5 of 5). {WHOLE}")]


def test_an_unrebuildable_set_is_worded_neutrally(tmp_path):
    rec = _edge_field("1", 4)
    del rec["z_planes"]
    assert _details(tmp_path, [rec]) == [("1", f"Best focus on an end plane. {WHOLE}")]


def test_excluding_it_marks_it_excluded(tmp_path):
    ctx = _ctx(tmp_path, [_edge_field("1", 0)])
    (row,) = [r for r in tc.triage_rows(ctx) if r.kind == tc.KIND_FOCUS_EDGE]
    assert tc.row_state(ctx, row) == tc.STATE_OPEN
    ctx.state.dataset.field_exclusions[("A01", "1", "0")] = {"reason": "x", "at": ""}
    rows = [r for r in tc.triage_rows(ctx) if r.kind != tc.KIND_RECORD]
    assert [r.kind for r in rows] == [tc.KIND_FOCUS_EDGE]      # one row, not an extra excluded-field row
    assert tc.row_state(ctx, rows[0]) == tc.STATE_EXCLUDED
