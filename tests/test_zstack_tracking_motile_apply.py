"""Row K9, the *Apply* press on a whole-volume return, through the real page and the Tracking controller's own writer.

A volume cell is several mask operations (one per plane) and goes whole or not at all: a cell moved up the stack with a gap
between its old planes and its new one has a paint that the 3-D edit refuses (it would split the cell) while its deletes
would apply, and applying what fits erased the cell. The dataset is K11's volume (five timepoints, five planes, 2.0 µm
between planes); field ``001`` of ``A01``, cell 1 on stack positions 0 to 2 at index 0.
"""

from __future__ import annotations

import json

import pytest

np = pytest.importorskip("numpy")
pd = pytest.importorskip("pandas")
tifffile = pytest.importorskip("tifffile")
# The page and the helpers below are the tracking feature's own tests: without the feature this whole file skips itself,
# before it imports them.
pytest.importorskip("review.features.tracking.roundtrip_compute", reason="the Tracking feature is not in this build")

from PySide6.QtCore import QProcess  # noqa: E402

from review.persistence.mask_edits import read_mask_edits  # noqa: E402
from tests.test_tracking_return_notice import _holder, _synchronous  # noqa: E402, F401  (_holder: the autouse fixture _synchronous needs)
from tests.test_tracking_roundtrip_session import GOOD, _bundle, _fake, _press_send  # noqa: E402
from tests.test_tracking_viewer import _open  # noqa: E402

BASE = 1_000_000
VOLUME = dict(n_timepoints=5, depth=5, z_step_um=2.0, pixel_size_um=0.65)


def _returned(qtbot, tmp_path, edit, links_edit=None):
    """The page open on a volume dataset, a session sent, and *edit* (called with the returned node-id labels) sent back."""
    ctx, _st, ds = _open(qtbot, tmp_path, **VOLUME)
    _synchronous()
    rt = ctx.widgets.get("_tr_roundtrip")
    rt.check = GOOD
    made = _fake(rt, ctx)
    _press_send(ctx)
    [proc] = made
    proc.started.emit()
    bundle = _bundle(ds, "A01_001")
    sent = json.loads((bundle / "bundle.json").read_text())
    labels = tifffile.imread(bundle / "labels.tif").astype(np.int64)
    offset = (np.arange(labels.shape[0]) * sent["node_id_base"]).reshape(-1, 1, 1, 1)
    returned = np.where(labels > 0, labels + offset, 0)
    edit(returned)
    links = pd.read_csv(bundle / "links.csv")[["node_id", "t", "parent_node_id"]].astype("Int64")
    if links_edit is not None:
        links_edit(links)
    folder = bundle / "returned"
    folder.mkdir()
    links.to_csv(folder / "links.csv", index=False)
    tifffile.imwrite(folder / "labels.tif", returned.astype(np.int32))
    (folder / "done.json").write_text(json.dumps({"session": sent["session"]}))
    proc.finished.emit(0, QProcess.NormalExit)
    assert rt.state == "returned"
    return ctx, rt, ds, ctx.widgets.get("_tr_return_notice")


def _moved_with_a_gap(returned):
    """Cell 1 at index 0 off positions 0 to 2 and onto position 4: position 3 is empty between them."""
    cell = returned[0] == 1
    footprint = cell.any(axis=0)
    returned[0][cell] = 0
    returned[0][4][footprint] = 1


def _moved_one_plane(returned):
    """Cell 1 at index 0 drawn one plane up: positions 1 to 3 in place of 0 to 2."""
    cell = returned[0] == 1
    returned[0][cell] = 0
    returned[0][1:4][cell[0:3]] = 1


def test_a_cell_moved_in_z_with_a_gap_is_refused_whole_and_the_notice_says_why(qtbot, tmp_path):
    """Rules out applying what fits: the paint onto the new plane is refused, the deletes of the old planes are not, and the
    cell used to be erased while the notice said ``1 cell redrawn``."""
    ctx, rt, ds, notice = _returned(qtbot, tmp_path, _moved_with_a_gap)
    notice.action_button().click()
    assert read_mask_edits(ds.out_dir, "A01") == []                   # nothing was written: the cell is untouched
    text = rt.status_text()
    assert text == ("None of the corrections for A01 · field 001 could be applied, so nothing was written: cell 1 at 00h00m would be "
                    "split apart (planes 1 to 3, 5); edit it one plane at a time in Motile Tracker. "
                    "Discard the return to dismiss it.")                # acquisition indices 0 to 2 and 4 are planes 1 to 3 and 5
    assert rt.state == "returned"                                     # the notice and folder stay: Discard is the way out


def test_a_cell_moved_up_one_plane_is_applied_whole(qtbot, tmp_path):
    """The same path with an edit that fits: both operations are written and the sentence counts one cell."""
    ctx, rt, ds, notice = _returned(qtbot, tmp_path, _moved_one_plane)
    notice.action_button().click()
    ops = read_mask_edits(ds.out_dir, "A01")
    assert [(op["op"], op["plane_index"]) for op in ops] == [("paint", 3), ("delete", 0)]
    assert rt.status_text() == "1 correction applied to A01 · field 001 (1 cell redrawn)."


def _sent_status(qtbot, tmp_path, **kwargs):
    ctx, _st, ds = _open(qtbot, tmp_path, **{**VOLUME, **kwargs})
    _synchronous()
    rt = ctx.widgets.get("_tr_roundtrip")
    rt.check = GOOD
    made = _fake(rt, ctx)
    _press_send(ctx)
    [proc] = made
    proc.started.emit()
    assert rt.state == "open"
    return rt.status_text(), json.loads((_bundle(ds, "A01_001") / "bundle.json").read_text())


def test_a_volume_sent_with_no_scale_says_so_in_the_send_confirmation(qtbot, tmp_path):
    """Q176. Rules out a send that opens the editor in voxels without telling the person (the confirmation is the one place it
    is said), and one that says it for a volume that does carry its scale."""
    text, manifest = _sent_status(qtbot, tmp_path, pixel_size_um=None)
    assert manifest["scale"] is None
    assert text == ("A01 · field 001 is open in Motile Tracker. Press Send back to All-Well there when you are done. "
                    "Sent in voxels: the acquisition record states no pixel size or Z step.")


def test_a_volume_sent_with_its_scale_does_not_say_voxels(qtbot, tmp_path):
    text, manifest = _sent_status(qtbot, tmp_path)
    assert manifest["scale"] == [1.0, 2.0, 0.65, 0.65]
    assert text == "A01 · field 001 is open in Motile Tracker. Press Send back to All-Well there when you are done."


def _gained_a_plane_and_kept_its_planes(returned):
    """Cell 1 at index 0 keeps positions 0 to 2 and gains position 4: nothing is erased, so the cell's own deletes are none."""
    cell = returned[0] == 1
    returned[0][4][cell.any(axis=0)] = 1


def _left_a_plane_and_gained_one_with_a_gap(returned):
    """Cell 1 at index 0 leaves position 0, keeps 1 and 2 and gains 4: it ends on positions 1, 2 and 4."""
    cell = returned[0] == 1
    footprint = cell.any(axis=0)
    returned[0][0][footprint] = 0
    returned[0][4][footprint] = 1


def _refused_text(qtbot, tmp_path, edit, **kwargs):
    ctx, rt, ds, notice = _returned(qtbot, tmp_path, edit, **kwargs)
    notice.action_button().click()
    return ctx, rt, ds, rt.status_text()


def test_a_cell_that_keeps_its_planes_and_gains_a_distant_one_names_both_pieces(qtbot, tmp_path):
    """Rules out naming the pieces from the operations alone: the cell only gains plane 5, so its one paint is the only plane
    an ops-based sentence has, and it said ``(planes 5)`` for a cell that keeps planes 1 to 3."""
    ctx, rt, ds, text = _refused_text(qtbot, tmp_path, _gained_a_plane_and_kept_its_planes)
    assert read_mask_edits(ds.out_dir, "A01") == []
    assert text == ("None of the corrections for A01 · field 001 could be applied, so nothing was written: cell 1 at 00h00m would be "
                    "split apart (planes 1 to 3, 5); edit it one plane at a time in Motile Tracker. "
                    "Discard the return to dismiss it.")


def test_the_pieces_of_a_split_cell_are_the_planes_it_would_end_on(qtbot, tmp_path):
    """Rules out naming the planes it has now plus the ones it gains (``1 to 3 and 5``): the cell leaves plane 1, so the
    pieces it would end in are planes 2 to 3 and 5."""
    ctx, rt, ds, text = _refused_text(qtbot, tmp_path, _left_a_plane_and_gained_one_with_a_gap)
    assert read_mask_edits(ds.out_dir, "A01") == []
    assert "cell 1 at 00h00m would be split apart (planes 2 to 3, 5);" in text


def _cell_two_loses_its_middle_plane(returned):
    """Cell 2 at index 0 is on positions 1 to 3; position 2 is erased, leaving planes 2 and 4 (positions 1 and 3)."""
    returned[0][2][returned[0][2] == 2] = 0


def test_a_return_with_one_cell_applied_and_one_refused_says_both(qtbot, tmp_path):
    """Rules out a sentence that counts only what was written (it must also say what was left, and why) and one that reports
    the refusal and drops the cell that was applied: cell 1 moves up one plane and is written whole; cell 2 would be split."""
    def both(returned):
        _moved_one_plane(returned)
        _cell_two_loses_its_middle_plane(returned)

    ctx, rt, ds, text = _refused_text(qtbot, tmp_path, both)
    assert {op["label"] for op in read_mask_edits(ds.out_dir, "A01")} == {1}
    assert text == ("1 correction applied to A01 · field 001 (1 cell redrawn). 1 could not be applied: cell 2 at 00h00m would be split "
                    "apart (planes 2, 4); edit it one plane at a time in Motile Tracker.")


def test_track_corrections_that_all_fail_after_every_cell_was_refused_still_give_the_refusals(qtbot, tmp_path, monkeypatch):
    """Rules out a notice that gives only the track problem: the person would then fix the links and press Apply again,
    never learning the cell was refused too."""
    from types import SimpleNamespace

    from review.features.tracking import controller

    def cut_a_link(links):
        row = links.index[links["parent_node_id"].notna()][0]
        links.loc[row, "parent_node_id"] = pd.NA

    monkeypatch.setattr(controller, "apply_track_ops",
                        lambda ctx, well, ops: SimpleNamespace(applied=(), problem="The tracks could not be written."))
    ctx, rt, ds, notice = _returned(qtbot, tmp_path, _moved_with_a_gap, links_edit=cut_a_link)
    notice.action_button().click()
    assert read_mask_edits(ds.out_dir, "A01") == []
    assert rt.status_text() == ("The tracks could not be written. Also not applied: cell 1 at 00h00m would be split "
                                "apart (planes 1 to 3, 5); edit it one plane at a time in Motile Tracker.")


def _three_pieces(returned):
    """Cell 1 at index 0 on positions 0 to 2; position 1 is erased and position 4 painted: it ends on positions 0, 2 and 4."""
    cell = returned[0] == 1
    footprint = cell.any(axis=0)
    returned[0][1][footprint] = 0
    returned[0][4][footprint] = 1


def test_a_cell_that_would_be_in_three_pieces_is_refused_without_a_count(qtbot, tmp_path):
    """Rules out the sentence saying ``in two`` (or any count) for a cell the edit leaves on planes 1, 3 and 5."""
    ctx, rt, ds, text = _refused_text(qtbot, tmp_path, _three_pieces)
    assert read_mask_edits(ds.out_dir, "A01") == []
    assert "cell 1 at 00h00m would be split apart (planes 1, 3, 5); edit it one plane at a time in Motile Tracker." in text
    assert "in two" not in text


def test_a_split_is_counted_over_the_stacks_pages_on_a_strided_volume(monkeypatch):
    """Rules out testing for one run on original plane numbers: on a stride-2 volume (planes 1, 3, 5, 7) a cell on page 0
    that paints planes 5 and 7 and deletes plane 1 is refused (pages 2 and 3 are one object, page 0 another), and the
    sentence must give 1, 5 and 7; plane numbers 5 and 7 alone look like two pieces' worth of nothing and were said as 5, 7."""
    from review.domain.mask_edits import apply_mask_edits, encode_rle
    from review.domain.z_view import split_refusal
    from review.features.tracking import _frame_masks
    from review.features.tracking._return_controller import ReturnOffer

    idx = (0, 2, 4, 6)
    stack = np.zeros((4, 8, 8), np.int32)
    stack[0, 2:5, 2:5] = 1
    footprint = np.zeros((8, 8), bool)
    footprint[2:5, 2:5] = True
    base = {"timepoint": "00h00m", "label": 1, "fov": "001", "frames": {}, "cell": 1, "well": "A01"}
    ops = [{"id": "p5", "op": "paint", "rle": encode_rle(footprint), "plane_index": 4, **base},
           {"id": "p7", "op": "paint", "rle": encode_rle(footprint), "plane_index": 6, **base},
           {"id": "d1", "op": "delete", "plane_index": 0, **base}]
    _out, report = apply_mask_edits(stack, ops, None, plane_indices=idx)
    reason = dict(report.not_applicable)["p5"]
    assert reason == split_refusal(1)                                  # the editor really refuses it, as a split
    monkeypatch.setattr(_frame_masks, "edited_stack", lambda *a, **k: (stack, idx))
    assert ReturnOffer._why(None, "A01", ops, "00h00m", 1, reason, {}) == (
        "cell 1 at 00h00m would be split apart (planes 1, 5, 7); edit it one plane at a time in Motile Tracker")


def test_a_split_is_counted_over_the_stacks_pages_on_an_uneven_cut(monkeypatch):
    """Rules out rescaling plane gaps by a stride: an uneven cut (planes 1, 2, 3, 7, 8) has no single step. A cell on page 0
    that paints planes 3 and 7 and deletes plane 1 ends on pages 2 and 3, one object, so the editor refuses it as a split of
    the whole move and the sentence gives 1, 3 and 7."""
    from review.domain.mask_edits import apply_mask_edits, encode_rle
    from review.domain.z_view import split_refusal
    from review.features.tracking import _frame_masks
    from review.features.tracking._return_controller import ReturnOffer

    idx = (0, 1, 2, 6, 7)
    stack = np.zeros((5, 8, 8), np.int32)
    stack[0, 2:5, 2:5] = 1
    footprint = np.zeros((8, 8), bool)
    footprint[2:5, 2:5] = True
    base = {"timepoint": "00h00m", "label": 1, "fov": "001", "frames": {}, "cell": 1, "well": "A01"}
    ops = [{"id": "p3", "op": "paint", "rle": encode_rle(footprint), "plane_index": 2, **base},
           {"id": "p7", "op": "paint", "rle": encode_rle(footprint), "plane_index": 6, **base},
           {"id": "d1", "op": "delete", "plane_index": 0, **base}]
    _out, report = apply_mask_edits(stack, ops, None, plane_indices=idx)
    reason = dict(report.not_applicable)["p3"]
    assert reason == split_refusal(1)                                  # the editor really refuses it, as a split
    monkeypatch.setattr(_frame_masks, "edited_stack", lambda *a, **k: (stack, idx))
    assert ReturnOffer._why(None, "A01", ops, "00h00m", 1, reason, {}) == (
        "cell 1 at 00h00m would be split apart (planes 1, 3, 7); edit it one plane at a time in Motile Tracker")

def test_track_corrections_that_raise_after_every_cell_was_refused_still_give_the_refusals(qtbot, tmp_path, monkeypatch):
    """The exception path of the same notice: the write raises (rather than reporting a problem), nothing was saved, and
    the refused cell is still named after the error."""
    from review.features.tracking import controller

    def cut_a_link(links):
        row = links.index[links["parent_node_id"].notna()][0]
        links.loc[row, "parent_node_id"] = pd.NA

    def boom(ctx, well, ops):
        raise ValueError("the edits file is locked.")

    monkeypatch.setattr(controller, "apply_track_ops", boom)
    ctx, rt, ds, notice = _returned(qtbot, tmp_path, _moved_with_a_gap, links_edit=cut_a_link)
    notice.action_button().click()
    assert read_mask_edits(ds.out_dir, "A01") == []
    assert rt.status_text() == ("The corrections of A01 · field 001 could not be applied: the edits file is locked. "
                                "Also not applied: cell 1 at 00h00m would be split apart (planes 1 to 3, 5); "
                                "edit it one plane at a time in Motile Tracker.")


def test_a_cell_refused_for_two_reasons_names_the_first(monkeypatch):
    """Rules out the last reason winning: the first of a cell's operations is refused for one reason and a later one for
    another; the sentence gives the first."""
    from types import SimpleNamespace

    from review.features.tracking import controller
    from review.features.tracking._return_controller import ReturnOffer

    ops = [{"id": f"op{i}", "op": "delete", "timepoint": "T1", "label": 1, "plane_index": i} for i in (1, 2)]
    monkeypatch.setattr(controller, "preview_mask_ops", lambda ctx, well, kept: SimpleNamespace(
        not_applicable=[("op1", "First reason."), ("op2", "Second reason.")], stale=(), unknown=()))
    kept, sentences = ReturnOffer._whole_cells_only(None, "A01", ops)
    assert kept == []
    assert sentences == ["cell 1 at T1, first reason"]


def test_dropping_a_cell_that_makes_another_inapplicable_is_followed_to_the_end(monkeypatch):
    """The repeat loop of ``_whole_cells_only``. Rules out one pass: the first preview refuses cell 1 only; with its operations
    gone the next preview refuses cell 2 as well (an operation judged after another's effect), and a single pass would hand
    the writer cell 2's operations to be half applied. No real return was found where one cell's operations change the
    verdict on another's, so the previewer is stood in for by one that does."""
    from types import SimpleNamespace

    from review.features.tracking import controller
    from review.features.tracking._return_controller import ReturnOffer

    def op(i, label):
        return {"id": f"op{i}", "op": "delete", "timepoint": "T1", "label": label, "plane_index": 0}

    ops = [op(1, 1), op(2, 2), op(3, 3)]

    def preview(ctx, well, kept):
        labels = {o["label"] for o in kept}
        bad = {1: "Cell 1 is not there."} if 1 in labels else {2: "Cell 2 is not there."} if 2 in labels else {}
        return SimpleNamespace(not_applicable=[(o["id"], bad[o["label"]]) for o in kept if o["label"] in bad],
                               stale=(), unknown=())

    monkeypatch.setattr(controller, "preview_mask_ops", preview)
    kept, sentences = ReturnOffer._whole_cells_only(None, "A01", ops)
    assert [o["label"] for o in kept] == [3]
    assert sentences == ["cell 1 at T1, cell 1 is not there", "cell 2 at T1, cell 2 is not there"]
