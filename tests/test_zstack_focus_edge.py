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


def test_the_run_marks_an_end_plane_field(tmp_path, monkeypatch, stubbed_segmenter):
    plate = tmp_path / "plate"
    (plate / "in").mkdir(parents=True)
    with zipfile.ZipFile(plate / "in" / "C01.zip", "w") as zf:
        for fov, sharp in (("F001", 0), ("F002", 2)):
            for channel in ("DAPI", "GFP"):
                buf = io.BytesIO()
                tifffile.imwrite(buf, _stack(sharp=sharp), photometric="minisblack")
                zf.writestr(f"exp_{channel}_C01_{fov}_0h.tif", buf.getvalue())
    assert run_main(monkeypatch, plate, extra=("--z_handling", "best_focus")) == 0
    fields = read_field_quality_block(plate / "out" / pm.PIPELINE_INFO_FILENAME)["wells"]["C01"]["fields"]
    by_fov = {f["fov"]: f for f in fields}
    assert {k: (v["best_focus_plane_index"], v.get("best_focus_edge")) for k, v in by_fov.items()} == {
        "F001": (0, True), "F002": (2, False)}
    assert DEPTH == 5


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


def _ctx(tmp_path, fields, *, z=None, untrusted=()):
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


def _edge_field(fov, index, planes=(0, 1, 2, 3, 4)):
    """A record as the run writes it: the flag comes from ``focus_on_end_plane``, as ``_load_image_group`` sets it."""
    return {"fov": fov, "timepoint": "0", "best_focus_plane_index": index,
            "best_focus_edge": focus_on_end_plane(index, list(planes))}


def test_triage_shows_an_end_plane_field(tmp_path):
    ctx = _ctx(tmp_path, [_edge_field("1", 0), _edge_field("2", 2)])
    rows = [r for r in tc.triage_rows(ctx) if r.kind == tc.KIND_FOCUS_EDGE]
    assert [(r.well, r.fov, r.severity, r.stage, r.can_exclude, r.key) for r in rows] == [
        ("A01", "1", "warn", tc.STAGE_ACQUISITION, True, "focus_end_plane|A01|1|0|")]
    assert rows[0].detail == "Best focus on the first plane (1 of 5). The stack may have missed focus."


def test_triage_names_the_last_plane(tmp_path):
    ctx = _ctx(tmp_path, [_edge_field("1", 4)])
    rows = [r for r in tc.triage_rows(ctx) if r.kind == tc.KIND_FOCUS_EDGE]
    assert [r.fov for r in rows] == ["1"], "a field focused on the last plane must get a row"
    row = rows[0]
    assert row.detail == "Best focus on the last plane (5 of 5). The stack may have missed focus."


def test_a_strided_set_names_plane_numbers_not_indices(tmp_path):
    z = {"handling": "best_focus", "planes_total": 11, "plane_indices": [2, 4, 6, 8]}
    rows = [r for r in tc.triage_rows(_ctx(tmp_path, [_edge_field("1", 8, planes=(2, 4, 6, 8))], z=z))
            if r.kind == tc.KIND_FOCUS_EDGE]
    assert [r.fov for r in rows] == ["1"]
    assert rows[0].detail == "Best focus on the last plane (9 of 11). The stack may have missed focus."


def test_excluding_it_marks_it_excluded(tmp_path):
    ctx = _ctx(tmp_path, [_edge_field("1", 0)])
    (row,) = [r for r in tc.triage_rows(ctx) if r.kind == tc.KIND_FOCUS_EDGE]
    assert tc.row_state(ctx, row) == tc.STATE_OPEN
    ctx.state.dataset.field_exclusions[("A01", "1", "0")] = {"reason": "x", "at": ""}
    rows = [r for r in tc.triage_rows(ctx) if r.kind != tc.KIND_RECORD]
    assert [r.kind for r in rows] == [tc.KIND_FOCUS_EDGE]      # one row, not an extra excluded-field row
    assert tc.row_state(ctx, rows[0]) == tc.STATE_EXCLUDED
