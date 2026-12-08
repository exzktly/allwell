"""Row U7: the one write path of segmentation corrections, used the way the in-app editor uses it.

``controller.preview_mask_ops``, ``apply_mask_ops`` and ``withdraw_mask_ops`` on the page ``tests/_minimal_shell.py``
builds for J13's tracked dataset with its images. At 00h00m of field 001 the label image holds five-by-five squares:
label 1 at rows 6-10 and columns 6-10, label 2 at rows 22-26 and columns 10-14 (25 pixels each), and labels 7 and 8
elsewhere. Every number below is that script's.

What is read back is what a person reads: the saved file, the frame the editor would draw (``controller.frame_mask``),
and the order of the refresh (the store forgets the well, then the page refreshes it).
"""

from __future__ import annotations

import json
import re

import pytest

from tests.test_tracking_viewer import _open

pytest.importorskip("tifffile")

TP = "00h00m"
SQUARE = [[30, 30], [35, 30], [35, 35], [30, 35]]                 # 25 background pixels: rows 30-34, columns 30-34


@pytest.fixture(autouse=True)
def clean_memo():
    from review.data import track_store

    track_store.clear_memo()
    yield
    track_store.clear_memo()


def _op(ctx, kind, *, fov="001", timepoint=TP, stamp=True, **keys):
    from review.features.tracking import controller

    frames = controller.frame_stamp(ctx, "A01", fov, timepoint) if stamp else {}
    return {"op": kind, "fov": fov, "timepoint": timepoint, "frames": frames, "source": "all-well", **keys}


def _saved(ds) -> list[dict]:
    path = ds.out_dir / "tracks" / "A01_mask_corrections.json"
    return json.loads(path.read_text(encoding="utf-8"))["ops"] if path.exists() else []


def _pixels(ctx, label, *, fov="001", timepoint=TP) -> int:
    from review.features.tracking import controller

    return int((controller.frame_mask(ctx, "A01", fov, timepoint) == label).sum())


@pytest.fixture
def page(qtbot, tmp_path):
    return _open(qtbot, tmp_path)


def test_a_preview_reports_what_an_operation_would_do_and_writes_nothing(page):
    from review.features.tracking import controller

    ctx, _st, ds = page
    op = _op(ctx, "delete", id="a" * 32, label=1)
    report = controller.preview_mask_ops(ctx, "A01", [op])
    assert report.applied == ("a" * 32,)
    assert report.removed == frozenset({1}) and report.created == frozenset() and report.not_applicable == ()
    assert [(e.op_id, e.removed) for e in report.effects] == [("a" * 32, (1,))]
    assert _saved(ds) == []                                       # a preview is no write
    assert _pixels(ctx, 1) == 25                                  # nor does it change what the editor draws


def test_apply_saves_the_applied_operation_and_the_frame_then_reads_without_the_cell(page):
    from review.features.tracking import controller

    ctx, _st, ds = page
    op = _op(ctx, "delete", id="b" * 32, label=1, batch="x" * 32)
    report = controller.apply_mask_ops(ctx, "A01", [op])
    assert report.applied == ("b" * 32,)
    saved = _saved(ds)
    assert [(o["id"], o["op"], o["fov"], o["timepoint"], o["label"], o["source"], o["batch"]) for o in saved] == [
        ("b" * 32, "delete", "001", TP, 1, "all-well", "x" * 32)]
    assert saved[0]["frames"] == op["frames"] and saved[0]["written_at"].endswith("Z")
    assert _pixels(ctx, 1) == 0 and _pixels(ctx, 2) == 25         # the cell is gone from the frame, its neighbour is not


def test_an_operation_without_an_id_is_reported_by_index_and_saved_with_a_generated_one(page):
    from review.features.tracking import controller

    ctx, _st, ds = page
    report = controller.apply_mask_ops(ctx, "A01", [_op(ctx, "delete", label=1), _op(ctx, "delete", label=2)])
    assert report.applied == ("#0", "#1")
    assert all(re.fullmatch(r"[0-9a-f]{32}", o["id"]) for o in _saved(ds)) and [o["label"] for o in _saved(ds)] == [1, 2]


def test_a_stale_operation_is_refused_with_its_id_and_nothing_is_written(page):
    from review.features.tracking import controller

    ctx, _st, ds = page
    op = _op(ctx, "delete", id="c" * 32, label=1)
    op["frames"] = {TP: "00h00m:00000000:1"}                      # the frame it was made on is not the archive's
    report = controller.apply_mask_ops(ctx, "A01", [op])
    assert report.stale == ("c" * 32,) and report.applied == ()
    assert _saved(ds) == [] and _pixels(ctx, 1) == 25


def test_a_refusal_carries_its_reason_and_the_other_operations_are_still_saved(page):
    from review.domain import mask_edits as domain
    from review.features.tracking import controller

    ctx, _st, ds = page
    gone = _op(ctx, "delete", id="d" * 32, label=99)               # not a cell of this frame
    fine = _op(ctx, "delete", id="e" * 32, label=2)
    report = controller.apply_mask_ops(ctx, "A01", [gone, fine])
    assert report.not_applicable == (("d" * 32, domain.REASON_NO_LABEL),) and report.applied == ("e" * 32,)
    assert [o["id"] for o in _saved(ds)] == ["e" * 32]


def test_an_operation_the_writer_would_refuse_is_declined_by_the_preview_with_the_writers_sentence(page):
    from review.features.tracking import controller
    from review.persistence import mask_edits as mask_file

    ctx, _st, ds = page
    op = _op(ctx, "delete", id="f" * 32, label=1)
    del op["frames"]                                              # the writer needs the frame it was made on
    why = mask_file.op_problem(op)
    assert why
    report = controller.apply_mask_ops(ctx, "A01", [op])           # no ValueError: the preview declines it first
    assert report.not_applicable == (("f" * 32, why),) and _saved(ds) == []


def test_a_frame_with_no_label_image_declines_its_operations(page):
    from review.features.tracking import controller
    from review.features.tracking.mask_preview_compute import REASON_NO_FRAME

    ctx, _st, ds = page
    op = _op(ctx, "delete", id="1" * 32, label=1, fov="404", stamp=False)
    report = controller.apply_mask_ops(ctx, "A01", [op])
    assert report.not_applicable == (("1" * 32, REASON_NO_FRAME),) and _saved(ds) == []


def test_order_is_meaning_inside_one_call_and_against_what_is_already_saved(page):
    from review.domain import mask_edits as domain
    from review.features.tracking import controller

    ctx, _st, ds = page
    kill = _op(ctx, "delete", id="2" * 32, label=1)
    again = _op(ctx, "redraw", id="3" * 32, label=1, polygon=SQUARE)
    inside = controller.preview_mask_ops(ctx, "A01", [kill, again])
    assert inside.applied == ("2" * 32,) and inside.not_applicable == (("3" * 32, domain.REASON_NO_LABEL),)
    controller.apply_mask_ops(ctx, "A01", [kill])
    after = controller.preview_mask_ops(ctx, "A01", [again])       # judged against the frame the saved delete left
    assert after.applied == () and after.not_applicable == (("3" * 32, domain.REASON_NO_LABEL),)


def test_a_drawn_cell_takes_the_pixels_it_covers_and_the_report_says_which_labels_changed(page):
    from review.features.tracking import controller

    ctx, _st, _ds = page
    # rows 5-9, columns 5-9 of label 1's 6-10 square: it loses row 6-9 x column 6-9 = 16 pixels and keeps 9
    take = _op(ctx, "add", id="4" * 32, label=50, polygon=[[5, 5], [10, 5], [10, 10], [5, 10]])
    report = controller.preview_mask_ops(ctx, "A01", [take])
    assert report.created == frozenset({50}) and report.reshaped == frozenset({1}) and report.removed == frozenset()
    controller.apply_mask_ops(ctx, "A01", [take])
    assert _pixels(ctx, 50) == 25 and _pixels(ctx, 1) == 9


def test_several_frames_are_judged_each_against_its_own_and_reported_in_the_lists_order(page):
    from review.features.tracking import controller

    ctx, _st, _ds = page
    later = _op(ctx, "delete", id="5" * 32, label=1, timepoint="00h30m")
    first = _op(ctx, "delete", id="6" * 32, label=2)
    report = controller.preview_mask_ops(ctx, "A01", [later, first])
    assert report.applied == ("5" * 32, "6" * 32) and [e.op_id for e in report.effects] == ["5" * 32, "6" * 32]


def test_withdrawing_by_id_restores_the_cell_and_refreshes_as_a_write_does(page, monkeypatch):
    from review.data import track_store
    from review.features.tracking import controller

    ctx, _st, ds = page
    controller.apply_mask_ops(ctx, "A01", [_op(ctx, "delete", id="7" * 32, label=1), _op(ctx, "delete", id="8" * 32, label=2)])
    events: list[tuple] = []
    real_invalidate, real_refresh = track_store.invalidate, controller.tr_refresh_well
    monkeypatch.setattr(track_store, "invalidate", lambda *a, **k: (events.append(("invalidate", a[1])), real_invalidate(*a, **k))[1])
    monkeypatch.setattr(controller, "tr_refresh_well", lambda c, well: (events.append(("refresh", well)), real_refresh(c, well))[1])
    assert controller.withdraw_mask_ops(ctx, "A01", ["7" * 32, "nothing"]) == 1
    assert events == [("invalidate", "A01"), ("refresh", "A01")]    # the store forgets the well, then the page reads it again
    assert [o["id"] for o in _saved(ds)] == ["8" * 32]
    assert _pixels(ctx, 1) == 25 and _pixels(ctx, 2) == 0
    events.clear()
    assert controller.withdraw_mask_ops(ctx, "A01", ["nothing"]) == 0 and events == []     # nothing removed, nothing refreshed


def test_an_apply_refreshes_in_the_order_the_track_writer_does(page, monkeypatch):
    from review.data import track_store
    from review.features.tracking import controller

    ctx, _st, _ds = page
    events: list[str] = []
    real_invalidate, real_refresh = track_store.invalidate, controller.tr_refresh_well
    monkeypatch.setattr(track_store, "invalidate", lambda *a, **k: (events.append("invalidate"), real_invalidate(*a, **k))[1])
    monkeypatch.setattr(controller, "tr_refresh_well", lambda c, well: (events.append("refresh"), real_refresh(c, well))[1])
    controller.apply_mask_ops(ctx, "A01", [_op(ctx, "delete", label=1, stamp=False, frames={})])   # refused: no refresh
    assert events == []
    controller.apply_mask_ops(ctx, "A01", [_op(ctx, "delete", label=1)])
    assert events == ["invalidate", "refresh"]


def test_the_writers_are_the_only_callers_of_the_mask_files_writes():
    """Held by ``test_tracking_edit_path``'s roster; this pins that its rows name the two functions and no other."""
    from tests import test_tracking_edit_path as guard

    rows = {(n, f) for (n, p, f) in guard.ALLOWED_USES if p == guard.CONTROLLER}
    assert {("append_ops", "apply_mask_ops"), ("remove_ops", "withdraw_mask_ops")} <= rows
    assert sorted(function for _name, function in rows if "mask" in function) == ["apply_mask_ops", "withdraw_mask_ops"]
