"""Rows L7 and L8, the pure half: what a Motile Tracker return changes, as ``roundtrip_compute`` states it (rows L7, L8 and R2 to R4).

Every case builds the two ``links.csv`` tables and the two label stacks by hand, small enough to read: a cell is a
two-pixel bar in a row of its own, so a deleted cell, a repainted cell and an added cell are each one visible edit.
The worked example is the tracker's (§9.9, *L7, L8*): field ``001``, base 1,000,000, timepoints ``T1`` to ``T5``.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from review.domain.track_edits import apply_edits
from review.features.tracking import roundtrip_compute as rc
from review.features.tracking.bundle_compute import ReturnRejected

BASE = 1_000_000
FOV = "001"
WELL = "A01"
TP5 = ["T1", "T2", "T3", "T4", "T5"]


def n(t: int, nucleus: int) -> int:
    """The node id of the cell *nucleus* at timepoint index *t*."""
    return t * BASE + nucleus


def sent_table(rows: list[tuple[int, int | None]]) -> pd.DataFrame:
    """``links.csv`` as it is sent: ``(node, parent node | None)`` per row."""
    return pd.DataFrame({
        "node_id": [r[0] for r in rows],
        "t": [r[0] // BASE for r in rows],
        "y": 1.0,
        "x": 1.0,
        "nucleus_id": [r[0] % BASE for r in rows],
        "parent_node_id": pd.array([r[1] for r in rows], dtype="Int64"),
    })


def returned_table(rows: list[tuple[int, int | None]]) -> pd.DataFrame:
    """``returned/links.csv`` as ``read_returned`` hands it over: ``node_id``, ``t``, ``parent_node_id``."""
    return pd.DataFrame({
        "node_id": pd.array([r[0] for r in rows], dtype="Int64"),
        "t": pd.array([r[0] // BASE for r in rows], dtype="Int64"),
        "parent_node_id": pd.array([r[1] for r in rows], dtype="Int64"),
    })


def stacks(sent_rows, returned_rows, n_frames, *, repaint=(), erase=(), extra=()):
    """``(sent_labels, returned_labels)``: each cell a bar of two pixels in the row ``nucleus_id % 8`` of its frame.

    The sent stack holds ``nucleus_id``, the returned one node ids. *repaint* names nodes that lose a pixel in the
    returned stack, *erase* nodes that lose both; *extra* is ``(node, row)`` bars the returned stack adds.
    """
    sent = np.zeros((n_frames, 10, 4), dtype=np.int32)
    ret = np.zeros((n_frames, 10, 4), dtype=np.int32)
    for node, _parent in sent_rows:
        sent[node // BASE, node % 8, 0:2] = node % BASE
    for node, _parent in returned_rows:
        ret[node // BASE, node % 8, 0:2] = node
    for node in repaint:
        ret[node // BASE, node % 8, 1] = 0
    for node in erase:
        ret[node // BASE, node % 8, 0:2] = 0
    for node, row in extra:
        ret[node // BASE, row, 0:2] = node
    return sent, ret


def compare(sent_rows, returned_rows, timepoints, **kw):
    sent_labels, returned_labels = stacks(sent_rows, returned_rows, len(timepoints), **kw)
    return rc.compare(sent_table(sent_rows), returned_table(returned_rows), sent_labels, returned_labels,
                      well=WELL, fov=FOV, timepoints=timepoints, node_id_base=BASE)


def ops_of(c, tokens):
    ids = iter(f"{i:032x}" for i in range(1, 99))
    frames = {t: f"{t}:00000000:1" for t in tokens}
    return rc.to_ops(c, frames, batch="b" * 32, written_at="2026-01-02T03:04:05Z", new_id=lambda: next(ids))


def link_table(rows, tokens):
    return pd.DataFrame({
        "fov": [FOV] * len(rows),
        "timepoint": [tokens[r[0] // BASE] for r in rows],
        "nucleus_id": [r[0] % BASE for r in rows],
        "prev_timepoint": [None if r[1] is None else tokens[r[1] // BASE] for r in rows],
        "prev_nucleus_id": pd.array([None if r[1] is None else r[1] % BASE for r in rows], dtype="Int64"),
        "corrected_row_px": 1.0,
        "corrected_col_px": 1.0,
    })


def parents_after(table) -> dict:
    return {(r.timepoint, int(r.nucleus_id)): (None if pd.isna(r.prev_timepoint) else (r.prev_timepoint, int(r.prev_nucleus_id)))
            for r in table.itertuples()}


def cell(t: int, nucleus: int, tokens=TP5) -> rc.Cell:
    return (FOV, tokens[t], nucleus)


# --- the worked example -------------------------------------------------------------------------------------------

#: Track a: cell 1 at T1 to T3 dividing into cells 2 and 3 at T4, each on to T5. Track b: cell 5 at T1 to T5.
EXAMPLE_SENT = (
    [(n(0, 1), None), (n(1, 1), n(0, 1)), (n(2, 1), n(1, 1))]
    + [(n(3, 2), n(2, 1)), (n(3, 3), n(2, 1)), (n(4, 2), n(3, 2)), (n(4, 3), n(3, 3))]
    + [(n(0, 5), None)] + [(n(t, 5), n(t - 1, 5)) for t in range(1, 5)]
)
#: Cuts T2 to T3 of b, erases cell 5 at T4 (bridged T3 to T5), repaints cell 2 at T5, adds node 4,000,777 under cell 3.
EXAMPLE_RETURNED = (
    [(n(0, 1), None), (n(1, 1), n(0, 1)), (n(2, 1), n(1, 1))]
    + [(n(3, 2), n(2, 1)), (n(3, 3), n(2, 1)), (n(4, 2), n(3, 2)), (n(4, 3), n(3, 3))]
    + [(n(0, 5), None), (n(1, 5), n(0, 5)), (n(2, 5), None), (n(4, 5), n(2, 5))]
    + [(4_000_777, n(3, 3))]
)
#: Where the pixels are, worked out by hand: a bar is the two pixels ``[row, 0:2]`` of a (10, 4) frame with
#: ``row = node % 8``, so flat indices ``4 * row`` and ``4 * row + 1``. Cell 2 at T5 (node 4,000,002: row 2) keeps only
#: column 0, flat 8: the run ``(8, 1)``. The new cell, node 4,000,777, is in row 1 by the fixture's rule (flat 4 and 5)
#: and in the row the test adds, row 9 (flat 36 and 37): the runs ``(4, 2, 36, 2)``.
REPAINTED_RLE = (8, 1)
ADDED_RLE = (4, 2, 36, 2)


def example():
    return compare(EXAMPLE_SENT, EXAMPLE_RETURNED, TP5, repaint=[n(4, 2)], extra=[(4_000_777, 9)])


def test_the_worked_example_is_exactly_this_comparison():
    assert example() == rc.Comparison(
        deletes=(),                                    # cell 5 at T4 is gone from the graph and from the frame: erased
        cuts=((FOV, "T3", 5),),
        links=(((FOV, "T3", 5), (FOV, "T5", 5)), ((FOV, "T4", 3), (FOV, "T5", 777))),
        mask_erased=((FOV, "T4", 5),),
        mask_redrawn=(rc.MaskPaint((FOV, "T5", 2), REPAINTED_RLE, n(4, 2)),),
        mask_added=(rc.MaskPaint((FOV, "T5", 777), ADDED_RLE, 4_000_777),),
        links_not_importable=0,
    )


def test_the_worked_example_is_exactly_these_six_operations_masks_first():
    ids = iter(f"{i:032x}" for i in range(1, 99))
    frames = {t: f"{t}:00000000:1" for t in TP5}
    ops = rc.to_ops(example(), frames, batch="b" * 32, written_at="2026-01-02T03:04:05Z", new_id=lambda: next(ids))
    common = {"source": "motile-tracker", "batch": "b" * 32, "written_at": "2026-01-02T03:04:05Z"}
    assert ops == [
        {"id": f"{1:032x}", "op": "delete", "fov": FOV, "timepoint": "T4", "label": 5,
         "frames": {"T4": frames["T4"]}, **common},
        {"id": f"{2:032x}", "op": "paint", "fov": FOV, "timepoint": "T5", "label": 2, "rle": [8, 1],
         "frames": {"T5": frames["T5"]}, **common},
        {"id": f"{3:032x}", "op": "paint", "fov": FOV, "timepoint": "T5", "label": 777, "rle": [4, 2, 36, 2],
         "frames": {"T5": frames["T5"]}, **common},
        {"id": f"{4:032x}", "op": "cut", "cell": [FOV, "T3", 5], "frames": {"T3": frames["T3"]}, **common},
        {"id": f"{5:032x}", "op": "link", "parent": [FOV, "T3", 5], "child": [FOV, "T5", 5],
         "frames": {"T3": frames["T3"], "T5": frames["T5"]}, **common},
        {"id": f"{6:032x}", "op": "link", "parent": [FOV, "T4", 3], "child": [FOV, "T5", 777],
         "frames": {"T4": frames["T4"], "T5": frames["T5"]}, **common},
    ]
    mask_ops, track_ops = rc.split_ops(ops)
    assert [op["id"] for op in mask_ops] == [f"{i:032x}" for i in (1, 2, 3)]
    assert [op["id"] for op in track_ops] == [f"{i:032x}" for i in (4, 5, 6)]


def test_the_worked_example_summary_words_the_masks():
    assert rc.summary(example(), WELL, FOV) == (
        "Corrections came back from Motile Tracker.",
        "A01 · field 001: 1 link removed, 2 links added. Masks: 1 cell redrawn, 1 added, 1 erased.",
    )


def test_applying_the_mask_operations_to_the_sent_frames_gives_exactly_the_returned_frames():
    """The operations are the return: run through the domain's own applier, each frame ends as the editor left it."""
    from review.domain import mask_edits as domain

    c = example()
    sent_labels, returned_labels = stacks(EXAMPLE_SENT, EXAMPLE_RETURNED, 5, repaint=[n(4, 2)], extra=[(4_000_777, 9)])
    mask_ops, _track = rc.split_ops(ops_of(c, TP5))
    for t, token in enumerate(TP5):
        mine = [op for op in mask_ops if op["timepoint"] == token]
        after, report = domain.apply_mask_edits(sent_labels[t], mine, None)
        assert report.not_applicable == () and report.stale == ()
        expected = np.where(returned_labels[t] > 0, returned_labels[t] - t * BASE, 0)
        assert after.tolist() == expected.tolist(), token


# --- one case per rule -----------------------------------------------------------------------------------------------


def test_a_returned_graph_identical_to_the_sent_one_is_an_empty_comparison_even_with_unlinked_cells():
    # cells 4 and 5 are rows with no parent: unlinked cells are rows of links.csv, not deletions
    rows = [(n(0, 1), None), (n(1, 1), n(0, 1)), (n(0, 4), None), (n(1, 4), None), (n(0, 5), None)]
    c = compare(rows, rows, TP5)
    assert c == rc.Comparison((), (), (), (), (), (), 0)
    assert rc.is_empty(c)


def test_a_cell_whose_label_is_gone_but_whose_row_remains_is_an_erased_cell_not_a_track_deletion():
    rows = [(n(0, 1), None), (n(1, 1), n(0, 1))]
    c = compare(rows, rows, TP5, erase=[n(1, 1)])
    assert c.deletes == () and c.mask_erased == ((FOV, "T2", 1),) and c.mask_redrawn == ()
    assert c.links_not_importable == 1                       # the row names a cell that no longer exists
    assert (c.cuts, c.links) == ((), ())


def test_a_cell_the_graph_lost_but_whose_pixels_stayed_is_only_a_track_deletion():
    rows = [(n(0, 1), None), (n(1, 1), n(0, 1))]
    sent_labels, returned_labels = stacks(rows, rows, 5)     # the frames keep every bar
    c = rc.compare(sent_table(rows), returned_table(rows[:1]), sent_labels, returned_labels,
                   well=WELL, fov=FOV, timepoints=TP5, node_id_base=BASE)
    assert c.deletes == ((FOV, "T2", 1),)
    assert (c.mask_erased, c.mask_redrawn, c.mask_added) == ((), (), ())


def test_a_reparented_child_is_one_link_and_no_cut():
    sent = [(n(0, 1), None), (n(0, 2), None), (n(1, 3), n(0, 1))]
    returned = [(n(0, 1), None), (n(0, 2), None), (n(1, 3), n(0, 2))]
    c = compare(sent, returned, TP5)
    assert (c.cuts, c.links, c.deletes) == ((), (((FOV, "T1", 2), (FOV, "T2", 3)),), ())
    assert c.reparented == ((FOV, "T2", 3),)
    assert rc.summary(c, WELL, FOV)[1] == "A01 · field 001: 1 link added."          # the user made one link
    ops = ops_of(c, TP5)
    assert [(op["op"], op.get("cell"), op.get("child")) for op in ops] == [
        ("cut", [FOV, "T2", 3], None), ("link", None, [FOV, "T2", 3])]


def test_a_child_whose_parent_was_erased_and_not_bridged_is_only_the_erasure():
    sent = [(n(0, 1), None), (n(1, 1), n(0, 1)), (n(2, 1), n(1, 1))]
    returned = [(n(0, 1), None), (n(2, 1), None)]
    c = compare(sent, returned, TP5)
    assert (c.mask_erased, c.deletes, c.cuts, c.links) == (((FOV, "T2", 1),), (), (), ())


def test_a_link_the_user_set_between_unlinked_cells_is_a_link_and_a_removed_one_is_a_cut():
    sent = [(n(0, 1), None), (n(1, 1), None), (n(1, 2), n(0, 1))]
    returned = [(n(0, 1), None), (n(1, 1), n(0, 1)), (n(1, 2), None)]
    c = compare(sent, returned, TP5)
    assert (c.cuts, c.links) == (((FOV, "T2", 2),), (((FOV, "T1", 1), (FOV, "T2", 1)),))


def test_a_link_to_a_new_cell_is_a_link_to_the_label_it_was_given():
    sent = [(n(0, 1), None), (n(1, 1), n(0, 1))]
    returned = sent + [(n(2, 9), n(1, 1))]                   # a cell the editor added at T3 under cell 1
    c = compare(sent, returned, TP5)
    assert c.links == (((FOV, "T2", 1), (FOV, "T3", 9)),)
    assert [p.cell for p in c.mask_added] == [(FOV, "T3", 9)] and c.links_not_importable == 0


def test_a_link_from_a_sent_child_to_a_new_cell_replaces_the_old_parent():
    sent = [(n(0, 1), None), (n(1, 1), n(0, 1))]
    returned = [(n(0, 1), None), (n(1, 1), n(0, 12)), (n(0, 12), None)]
    c = compare(sent, returned, TP5)
    assert [p.cell for p in c.mask_added] == [(FOV, "T1", 12)]
    assert c.links == (((FOV, "T1", 12), (FOV, "T2", 1)),)
    assert c.reparented == ((FOV, "T2", 1),)                  # cut from cell 1 at T1 first, then linked to the new one


def test_two_rows_for_one_node_reject_the_return_with_the_sentence():
    rows = [(n(0, 1), None), (n(1, 1), n(0, 1)), (n(1, 1), None)]
    with pytest.raises(ReturnRejected) as err:
        compare([(n(0, 1), None), (n(1, 1), n(0, 1))], rows, TP5)
    assert str(err.value) == ("The returned tracks give A01 · field 001, T2, cell 1 two parents, which All-Well "
                              "cannot hold. Nothing was imported.")


# --- the label of a new cell ------------------------------------------------------------------------------------------


def added_in_one_frame(values, *, mask_ops=()):
    """Frame T2 (index 1) holds sent cells 1 and 3; the editor adds a cell for each of *values* (node ids), each a
    two-pixel bar of its own row (rows 4, 5, ...), and the sent cells are untouched."""
    rows = [(n(0, 1), None), (n(1, 1), n(0, 1)), (n(1, 3), None)]
    sent_labels, returned_labels = stacks(rows, rows, 10)
    for k, value in enumerate(values):
        returned_labels[1, 4 + k, 0:2] = value
    returned = rows + [(value, None) for value in values]
    tokens = [f"T{i}" for i in range(1, 11)]
    return rc.compare(sent_table(rows), returned_table(returned), sent_labels, returned_labels,
                      well=WELL, fov=FOV, timepoints=tokens, node_id_base=BASE, mask_ops=mask_ops)


def test_a_new_cell_keeps_the_label_the_editor_gave_it_when_that_label_is_free():
    c = added_in_one_frame([n(1, 12)])
    assert [(p.cell, p.renumbered) for p in c.mask_added] == [(((FOV, "T2", 12)), False)]


def test_a_new_cell_whose_returned_label_is_taken_by_a_saved_mask_operation_is_given_the_next_free_one():
    taken = [{"op": "add", "fov": FOV, "timepoint": "T2", "label": 12, "polygon": [[0, 0], [1, 0], [1, 1]]}]
    c = added_in_one_frame([n(1, 12)], mask_ops=taken)
    # one more than the largest of the sent frame's labels (3) and the operation's (12), and the cell says it was renumbered
    assert [(p.cell, p.renumbered, p.returned) for p in c.mask_added] == [((FOV, "T2", 13), True, n(1, 12))]
    assert "T2 number 13" in rc.summary(c, WELL, FOV)[1]


def test_a_new_cell_numbered_outside_a_nucleus_id_is_given_the_next_free_label_and_not_the_remainder():
    # 9,000,003 less this frame's 1,000,000 is 8,000,003, not a nucleus id; its remainder 3 is a sent cell's
    c = added_in_one_frame([9_000_003])
    assert [(p.cell, p.renumbered) for p in c.mask_added] == [((FOV, "T2", 4), True)]
    assert c.mask_redrawn == ()                             # and no sent cell's mask changed because of it


def test_two_new_cells_in_one_frame_never_share_a_label_even_when_one_was_chosen_here():
    # 1,000,004 keeps label 4; 9,000,003 needs one chosen, and 4 (just given out) is not free
    c = added_in_one_frame([n(1, 4), 9_000_003])
    assert [p.cell for p in c.mask_added] == [(FOV, "T2", 4), (FOV, "T2", 5)]


def test_an_added_cell_painted_over_a_sent_cell_redraws_that_cell_and_is_a_new_one():
    rows = [(n(0, 1), None), (n(1, 1), n(0, 1))]
    returned = rows + [(8_000_001, None)]
    tokens = [f"T{i}" for i in range(1, 11)]
    sent_labels, returned_labels = stacks(rows, rows, 10)
    returned_labels[1, 1, 1] = 8_000_001                 # one pixel of cell 1 at T2 now belongs to the new cell
    c = rc.compare(sent_table(rows), returned_table(returned), sent_labels, returned_labels,
                   well=WELL, fov=FOV, timepoints=tokens, node_id_base=BASE)
    # cell 1 at T2 keeps flat pixel 4 (row 1, column 0); the new cell, numbered 2 (next after the frame's 1), has flat 5
    assert [(p.cell, p.rle) for p in c.mask_redrawn] == [((FOV, "T2", 1), (4, 1))]
    assert [(p.cell, p.rle) for p in c.mask_added] == [((FOV, "T2", 2), (5, 1))]


# --- the masks, cell by cell --------------------------------------------------------------------------------------------


def test_every_changed_cell_is_a_paint_of_its_returned_pixels_and_nothing_else_changes():
    rows = lineage_rows()
    c = compare(rows, rows, TP7, repaint=[n(3, 2)])
    assert [(p.cell, p.rle) for p in c.mask_redrawn] == [((FOV, "T4", 2), (8, 1))]    # 3,000,002: row 2, column 0
    assert (c.mask_erased, c.mask_added, c.deletes, c.cuts, c.links) == ((), (), (), (), ())
    ops = ops_of(c, TP7)
    assert [(op["op"], op["timepoint"], op["label"], op["rle"]) for op in ops] == [("paint", "T4", 2, [8, 1])]


def test_a_cell_the_editor_erased_is_a_mask_delete_with_no_track_operation_of_its_own():
    rows = lineage_rows()
    c = compare(rows, rows[:3] + rows[4:], TP7, erase=[n(3, 2)])
    assert c.mask_erased == ((FOV, "T4", 2),)
    ops = ops_of(c, TP7)
    assert [(op["op"], op["timepoint"], op["label"]) for op in ops if "label" in op] == [("delete", "T4", 2)]
    assert not [op for op in ops if op["op"] == "delete" and "cell" in op]


def test_a_cell_the_sent_stack_never_held_is_not_erased_and_one_it_did_hold_that_comes_back_is_unchanged():
    """The sent stack is the bundle's, which may hold fewer cells than the archive (a cell erased here before sending)."""
    rows = [(n(0, 1), None), (n(1, 1), n(0, 1)), (n(1, 2), None)]
    sent_labels, returned_labels = stacks(rows, rows, 5)
    sent_labels[1][sent_labels[1] == 2] = 0                          # the sent frame has no cell 2 at T2
    returned_labels[1][returned_labels[1] == n(1, 2)] = 0            # and the editor did not bring it back
    c = rc.compare(sent_table(rows[:2]), returned_table(rows[:2]), sent_labels, returned_labels,
                   well=WELL, fov=FOV, timepoints=TP5, node_id_base=BASE)
    assert c == rc.Comparison((), (), (), (), (), (), 0)


def test_the_run_length_encoding_of_a_cell_with_two_runs_is_hand_counted():
    rows = [(n(0, 1), None)]
    sent_labels, returned_labels = stacks(rows, rows, 5)
    returned_labels[0, 5, 3] = n(0, 1)                                # row 5, column 3: flat 23
    returned_labels[0, 6, 0:2] = n(0, 1)                              # row 6, columns 0 and 1: flat 24, 25
    c = rc.compare(sent_table(rows), returned_table(rows), sent_labels, returned_labels,
                   well=WELL, fov=FOV, timepoints=TP5, node_id_base=BASE)
    # node 1 sits in row 1 (1 % 8): flat 4, 5 are still its own; the cell is now flat 4,5 + 23 + 24,25
    assert [p.rle for p in c.mask_redrawn] == [(4, 2, 23, 3)]


# --- the bundle's own labels are what is diffed -----------------------------------------------------------------------


def _bundle_folder(tmp_path, sent_labels, returned_labels, rows, *, ids=None):
    """A bundle folder as ``write_bundle`` and the launcher leave it, built by hand, for ``load_and_compare``."""
    import json

    import tifffile

    folder = tmp_path / "bundle"
    (folder / "returned").mkdir(parents=True)
    manifest = {"format_version": 1, "session": "a" * 32, "well": WELL, "fov": FOV, "timepoints": TP5,
                "frames": [f"{t}:00000000:1" for t in TP5], "node_id_base": BASE, "shape_px": [10, 4]}
    if ids is not None:
        manifest["track_op_ids"], manifest["mask_op_ids"] = ids
    (folder / "bundle.json").write_text(json.dumps(manifest))
    sent_table(rows).to_csv(folder / "links.csv", index=False)
    tifffile.imwrite(folder / "labels.tif", sent_labels.astype(np.int32))
    returned_table(rows).to_csv(folder / "returned" / "links.csv", index=False)
    tifffile.imwrite(folder / "returned" / "labels.tif", returned_labels.astype(np.int32))
    (folder / "returned" / "done.json").write_text(json.dumps({"session": "a" * 32}))
    return folder


def test_the_diff_is_against_the_labels_that_were_sent_not_against_the_archive(tmp_path):
    """A mask edit made here before sending is in the bundle's ``labels.tif`` and not in the archive. The editor leaves
    it as it was shown: that is no change. Against the archive's frame it would read as an erasure."""
    rows = [(n(0, 1), None), (n(1, 1), n(0, 1)), (n(1, 2), None)]
    archive_labels, _ = stacks(rows, rows, 5)                         # the archive: cell 2 at T2 is there
    sent_labels = archive_labels.copy()
    sent_labels[1][sent_labels[1] == 2] = 0                           # what was sent: it had been erased here
    _, returned_labels = stacks(rows, rows, 5)
    returned_labels[1][returned_labels[1] == n(1, 2)] = 0             # and the return keeps it erased
    folder = _bundle_folder(tmp_path, sent_labels, returned_labels, rows[:2])
    offer = rc.load_and_compare(folder, None, well=WELL)
    assert offer.comparison == rc.Comparison((), (), (), (), (), (), 0)


def test_a_cell_erased_before_sending_that_the_editor_draws_again_is_a_new_cell_not_a_redrawn_one(tmp_path):
    rows = [(n(0, 1), None), (n(1, 1), n(0, 1))]
    archive_labels, returned_labels = stacks(rows, rows, 5)
    sent_labels = archive_labels.copy()
    sent_labels[1][sent_labels[1] == 1] = 0                           # cell 1 at T2 had been erased before sending
    folder = _bundle_folder(tmp_path, sent_labels, returned_labels, rows)
    offer = rc.load_and_compare(folder, None, well=WELL)
    assert (offer.comparison.mask_redrawn, offer.comparison.mask_erased) == ((), ())
    assert [(p.cell, p.renumbered) for p in offer.comparison.mask_added] == [((FOV, "T2", 1), False)]


# --- a return after later local edits (decision D13) ------------------------------------------------------------------------

IDS = (["a" * 32, "b" * 32], ["c" * 32])          # the track and mask operation ids the bundle was sent with


def _changed_return(tmp_path, ids=IDS):
    rows = [(n(0, 1), None), (n(1, 1), n(0, 1))]
    sent_labels, returned_labels = stacks(rows, rows, 5)
    returned_labels[1, 1, 1] = 0                                      # a real change, so a comparison would not be empty
    return _bundle_folder(tmp_path, sent_labels, returned_labels, rows, ids=ids)


def test_a_return_of_a_field_edited_since_it_was_sent_is_refused_with_the_count_and_never_compared(tmp_path):
    folder = _changed_return(tmp_path)
    now = (frozenset(["a" * 32, "b" * 32, "d" * 32]), frozenset())     # one track operation added, the mask one withdrawn
    offer = rc.load_and_compare(folder, None, well=WELL, current_ids=now)
    assert offer.comparison is None and offer.stale is True
    assert offer.rejected == (
        "Edits were made to A01 · field 001 after it was sent to Motile Tracker (1 added, 1 withdrawn), so its "
        "corrections cannot be applied: two edit histories are never merged. Discard them, then send the field "
        "again to correct it as it stands now.")
    assert offer.sent_ids == (frozenset(IDS[0]), frozenset(IDS[1]))


@pytest.mark.parametrize("now", [
    (frozenset(IDS[0]), frozenset(IDS[1]) | {"e" * 32}),              # a mask operation added
    (frozenset(IDS[0][:1]), frozenset(IDS[1])),                       # a track operation withdrawn
    (frozenset(IDS[0]), frozenset()),                                 # a mask operation withdrawn
])
def test_any_added_or_withdrawn_operation_of_either_kind_refuses_the_return(tmp_path, now):
    offer = rc.load_and_compare(_changed_return(tmp_path), None, well=WELL, current_ids=now)
    assert offer.stale is True and offer.comparison is None


def test_a_field_whose_operations_are_the_ones_it_was_sent_with_is_compared_as_usual(tmp_path):
    now = (frozenset(IDS[0]), frozenset(IDS[1]))
    offer = rc.load_and_compare(_changed_return(tmp_path), None, well=WELL, current_ids=now)
    assert offer.stale is False and [p.cell for p in offer.comparison.mask_redrawn] == [(FOV, "T2", 1)]


def test_a_bundle_that_recorded_no_operation_ids_is_not_refused(tmp_path):
    offer = rc.load_and_compare(_changed_return(tmp_path, ids=None), None, well=WELL,
                                current_ids=(frozenset({"x" * 32}), frozenset()))
    assert offer.stale is False and offer.comparison is not None


def test_edit_ids_name_the_ids_of_one_field_only_and_leave_out_an_operation_with_no_id():
    track = [{"id": "a" * 32, "op": "cut", "cell": ["001", "T1", 1]}, {"id": "b" * 32, "op": "cut", "cell": ["002", "T1", 1]},
             {"op": "cut", "cell": ["001", "T1", 2]}]
    masks = [{"id": "c" * 32, "op": "delete", "fov": "001"}, {"id": "d" * 32, "op": "delete", "fov": "002"}]
    assert rc.edit_ids(track, masks, "001") == (frozenset({"a" * 32}), frozenset({"c" * 32}))


# --- the order of operations: any valid returned graph is accepted ------------------------------------------------


def daughters_rows(parents, daughters):
    """Parents at T1 (ids *parents*), each with two daughters at T2: ``{parent: (d1, d2)}``."""
    rows = [(n(0, p), None) for p in parents]
    return rows + [(n(1, d), n(0, p)) for p, ds in daughters.items() for d in ds]


def test_two_parents_swapping_a_daughter_are_both_applied_with_the_exact_resulting_links():
    sent = daughters_rows((10, 11), {10: (1, 2), 11: (5, 6)})
    returned = daughters_rows((10, 11), {10: (1, 5), 11: (2, 6)})
    c = compare(sent, returned, TP5)
    assert c.links == (((FOV, "T1", 11), (FOV, "T2", 2)), ((FOV, "T1", 10), (FOV, "T2", 5)))
    out, report = apply_edits(link_table(sent, TP5), ops_of(c, TP5), None)
    assert (len(report.applied), report.not_applicable) == (4, ())
    assert parents_after(out) == {(t, k): v for (t, k), v in parents_after(link_table(returned, TP5)).items()}


def test_without_the_cuts_the_engine_declines_both_links_of_a_swap():
    """The reason the cuts exist: the same two links alone are each declined for a third daughter."""
    sent = daughters_rows((10, 11), {10: (1, 2), 11: (5, 6)})
    returned = daughters_rows((10, 11), {10: (1, 5), 11: (2, 6)})
    only_links = [op for op in ops_of(compare(sent, returned, TP5), TP5) if op["op"] == "link"]
    _out, report = apply_edits(link_table(sent, TP5), only_links, None)
    assert report.applied == () and [r for _i, r in report.not_applicable] == ["the parent already has two daughters"] * 2


def test_a_rotation_of_daughters_among_three_parents_is_applied_whatever_the_order():
    sent = daughters_rows((10, 11, 12), {10: (1, 2), 11: (3, 4), 12: (5, 6)})
    returned = daughters_rows((10, 11, 12), {10: (1, 4), 11: (3, 6), 12: (5, 2)})     # 4 to 10, 6 to 11, 2 to 12
    c = compare(sent, returned, TP5)
    assert len(c.links) == 3 and len(c.reparented) == 3
    ops = ops_of(c, TP5)
    for order in (ops, ops[:3] + ops[3:][::-1]):                  # the links in either order
        out, report = apply_edits(link_table(sent, TP5), order, None)
        assert (len(report.applied), report.not_applicable) == (6, ())
        assert parents_after(out) == parents_after(link_table(returned, TP5))



# --- a redrawn cell keeps its track (decision D9; the earlier rule took the whole track out) --------------------------

TP7 = [f"T{i}" for i in range(1, 8)]


def lineage_rows():
    """P (id 1) T1-T2 divides at T3 into M (id 2, T3-T5) and N (id 3, T3-T7); M divides at T6 into M1 (4) and M2 (5)."""
    rows = [(n(0, 1), None), (n(1, 1), n(0, 1))]
    rows += [(n(2, 2), n(1, 1)), (n(3, 2), n(2, 2)), (n(4, 2), n(3, 2))]
    rows += [(n(2, 3), n(1, 1))] + [(n(t, 3), n(t - 1, 3)) for t in range(3, 7)]
    rows += [(n(5, 4), n(4, 2)), (n(6, 4), n(5, 4)), (n(5, 5), n(4, 2)), (n(6, 5), n(5, 5))]
    return rows


def test_a_redrawn_cell_leaves_the_tracks_exactly_as_they_were():
    rows = lineage_rows()
    c = compare(rows, rows, TP7, repaint=[n(3, 2)])
    mask_ops, track_ops = rc.split_ops(ops_of(c, TP7))
    assert [(op["op"], op["timepoint"], op["label"]) for op in mask_ops] == [("paint", "T4", 2)]
    assert track_ops == []
    out, report = apply_edits(link_table(rows, TP7), track_ops, None)
    assert report.deleted == frozenset()
    assert parents_after(out) == parents_after(link_table(rows, TP7))       # no track left, none cut, none re-rooted


def test_the_module_no_longer_has_the_whole_track_removal_of_decision_8a():
    assert not hasattr(rc, "WHY_MASK_CHANGED")
    assert not [f for f in rc.Comparison.__dataclass_fields__ if f.startswith("mask_track") or f == "mask_changed"]
    c = compare(lineage_rows(), lineage_rows(), TP7, repaint=[n(3, 2)])
    assert not [op for op in ops_of(c, TP7) if "why" in op]


# --- summary ------------------------------------------------------------------------------------------------------


def comparison(cuts=0, links=0, deletes=0, redrawn=0, added=0, erased=0, renumbered=False) -> rc.Comparison:
    cells = lambda k: tuple((FOV, "T1", i + 1) for i in range(k))   # noqa: E731
    paints = lambda k: tuple(rc.MaskPaint((FOV, "T2", i + 1), (0, 1), 0, renumbered) for i in range(k))   # noqa: E731
    return rc.Comparison(
        deletes=cells(deletes), cuts=cells(cuts), links=tuple((c, c) for c in cells(links)), mask_erased=cells(erased),
        mask_redrawn=paints(redrawn), mask_added=paints(added), links_not_importable=0)


@pytest.mark.parametrize("c, text", [
    (comparison(), "A01 · field 001: nothing was changed."),
    (comparison(cuts=1), "A01 · field 001: 1 link removed."),
    (comparison(cuts=2), "A01 · field 001: 2 links removed."),
    (comparison(links=1), "A01 · field 001: 1 link added."),
    (comparison(links=2), "A01 · field 001: 2 links added."),
    (comparison(deletes=1), "A01 · field 001: 1 cell deleted."),
    (comparison(deletes=2), "A01 · field 001: 2 cells deleted."),
    (comparison(redrawn=1), "A01 · field 001: Masks: 1 cell redrawn."),
    (comparison(redrawn=3, added=1, erased=2), "A01 · field 001: Masks: 3 cells redrawn, 1 added, 2 erased."),
    (comparison(added=1), "A01 · field 001: Masks: 1 cell added."),
    (comparison(added=2, erased=1), "A01 · field 001: Masks: 2 cells added, 1 erased."),
    (comparison(erased=1), "A01 · field 001: Masks: 1 cell erased."),
    (comparison(redrawn=2, erased=1), "A01 · field 001: Masks: 2 cells redrawn, 1 erased."),
    (comparison(cuts=2, deletes=1), "A01 · field 001: 2 links removed, 1 cell deleted."),
    (comparison(links=1, deletes=2, added=1), "A01 · field 001: 1 link added, 2 cells deleted. Masks: 1 cell added."),
    (comparison(added=1, renumbered=True),
     "A01 · field 001: Masks: 1 cell added. 1 added cell was given a new number because the one it came back with was "
     "taken or not usable (T2 number 1)."),
])
def test_summary_counts_are_digits_nouns_follow_the_count_and_zero_clauses_are_left_out(c, text):
    assert rc.summary(c, WELL, FOV) == ("Corrections came back from Motile Tracker.", text)


def test_a_comparison_with_only_mask_edits_is_not_empty_and_one_with_nothing_is():
    assert not rc.is_empty(comparison(redrawn=1)) and not rc.is_empty(comparison(added=1)) and not rc.is_empty(comparison(erased=1))
    assert rc.is_empty(comparison())
