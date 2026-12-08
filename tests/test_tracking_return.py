"""Rows L7 and L8, the pure half: what a Motile Tracker return changes, as ``roundtrip_compute`` states it.

Every case builds the two ``links.csv`` tables and the two label stacks by hand, small enough to read: a cell is a
two-pixel bar in a row of its own, so a deleted cell, a repainted cell and an added cell are each one visible edit.
The worked example is the tracker's (§9.9, *L7, L8*): field ``001``, base 1,000,000, timepoints ``T1`` to ``T5``.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from pipeline import track_tables as tt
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
#: Cuts T2 to T3 of b, deletes cell 5 at T4 (bridged T3 to T5), repaints cell 2 at T5, adds node 4,000,777 under cell 3.
EXAMPLE_RETURNED = (
    [(n(0, 1), None), (n(1, 1), n(0, 1)), (n(2, 1), n(1, 1))]
    + [(n(3, 2), n(2, 1)), (n(3, 3), n(2, 1)), (n(4, 2), n(3, 2)), (n(4, 3), n(3, 3))]
    + [(n(0, 5), None), (n(1, 5), n(0, 5)), (n(2, 5), None), (n(4, 5), n(2, 5))]
    + [(4_000_777, n(3, 3))]
)


def example():
    return compare(EXAMPLE_SENT, EXAMPLE_RETURNED, TP5, repaint=[n(4, 2)], extra=[(4_000_777, 9)])


def test_the_worked_example_is_exactly_this_comparison():
    assert example() == rc.Comparison(
        deletes=((FOV, "T4", 5),),
        cuts=((FOV, "T3", 5),),
        links=(((FOV, "T3", 5), (FOV, "T5", 5)),),
        mask_changed=((FOV, "T5", 2),),
        mask_tracks=(((FOV, "T4", 2), (FOV, "T5", 2)),),
        added_nodes=(4_000_777,),
        links_not_importable=1,
    )


def test_the_worked_example_is_exactly_these_five_operations():
    ids = iter(f"{i:032x}" for i in range(1, 99))
    frames = {t: f"{t}:00000000:1" for t in TP5}
    ops = rc.to_ops(example(), frames, batch="b" * 32, written_at="2026-01-02T03:04:05Z", new_id=lambda: next(ids))
    common = {"source": "motile", "batch": "b" * 32, "written_at": "2026-01-02T03:04:05Z"}
    assert ops == [
        {"id": f"{1:032x}", "op": "delete", "cell": [FOV, "T4", 5], "frames": {"T4": frames["T4"]}, **common},
        {"id": f"{2:032x}", "op": "cut", "cell": [FOV, "T3", 5], "frames": {"T3": frames["T3"]}, **common},
        {"id": f"{3:032x}", "op": "link", "parent": [FOV, "T3", 5], "child": [FOV, "T5", 5],
         "frames": {"T3": frames["T3"], "T5": frames["T5"]}, **common},
        {"id": f"{4:032x}", "op": "delete", "cell": [FOV, "T4", 2], "why": "mask_changed",
         "frames": {"T4": frames["T4"]}, **common},
        {"id": f"{5:032x}", "op": "delete", "cell": [FOV, "T5", 2], "why": "mask_changed",
         "frames": {"T5": frames["T5"]}, **common},
    ]


def test_the_worked_example_summary_is_the_trackers_text():
    assert rc.summary(example(), WELL, FOV) == (
        "Corrections came back from Motile Tracker.",
        "A01 · field 001: 1 link removed, 1 link added, 1 cell deleted. 1 track (2 cells) will be deleted because a "
        "mask was changed. 1 cell added in Motile Tracker is not imported.",
    )


# --- one case per rule -----------------------------------------------------------------------------------------------


def test_a_returned_graph_identical_to_the_sent_one_is_an_empty_comparison_even_with_unlinked_cells():
    # cells 4 and 5 are rows with no parent: unlinked cells are rows of links.csv, not deletions
    rows = [(n(0, 1), None), (n(1, 1), n(0, 1)), (n(0, 4), None), (n(1, 4), None), (n(0, 5), None)]
    c = compare(rows, rows, TP5)
    assert c == rc.Comparison((), (), (), (), (), (), 0)
    assert rc.is_empty(c)


def test_a_cell_whose_label_is_gone_but_whose_row_remains_is_a_changed_mask_not_a_deletion():
    rows = [(n(0, 1), None), (n(1, 1), n(0, 1))]
    c = compare(rows, rows, TP5, erase=[n(1, 1)])
    assert c.deletes == () and c.mask_changed == ((FOV, "T2", 1),)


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


def test_a_child_whose_parent_was_deleted_and_not_bridged_is_only_the_delete():
    sent = [(n(0, 1), None), (n(1, 1), n(0, 1)), (n(2, 1), n(1, 1))]
    returned = [(n(0, 1), None), (n(2, 1), None)]
    c = compare(sent, returned, TP5)
    assert (c.deletes, c.cuts, c.links) == (((FOV, "T2", 1),), (), ())


def test_a_link_the_user_set_between_unlinked_cells_is_a_link_and_a_removed_one_is_a_cut():
    sent = [(n(0, 1), None), (n(1, 1), None), (n(1, 2), n(0, 1))]
    returned = [(n(0, 1), None), (n(1, 1), n(0, 1)), (n(1, 2), None)]
    c = compare(sent, returned, TP5)
    assert (c.cuts, c.links) == (((FOV, "T2", 2),), (((FOV, "T1", 1), (FOV, "T2", 1)),))


def test_a_link_to_an_added_node_is_not_importable_and_removes_the_old_link_of_a_sent_child():
    sent = [(n(0, 1), None), (n(1, 1), n(0, 1))]
    returned = [(n(0, 1), None), (n(1, 1), 7_000_009), (7_000_009, None)]
    c = compare(sent, returned, TP5 + ["T6", "T7", "T8"])
    assert c.added_nodes == (7_000_009,)
    assert c.links_not_importable == 1
    assert c.cuts == ((FOV, "T2", 1),) and c.links == ()


def test_two_rows_for_one_node_reject_the_return_with_the_sentence():
    rows = [(n(0, 1), None), (n(1, 1), n(0, 1)), (n(1, 1), None)]
    with pytest.raises(ReturnRejected) as err:
        compare([(n(0, 1), None), (n(1, 1), n(0, 1))], rows, TP5)
    assert str(err.value) == ("The returned tracks give A01 · field 001, T2, cell 1 two parents, which All-Well "
                              "cannot hold. Nothing was imported.")


def test_an_added_node_whose_remainder_equals_a_sent_nucleus_id_changes_no_mask():
    rows = [(n(0, 1), None), (n(1, 1), n(0, 1)), (n(1, 3), None)]
    # node 9,000,003 is the editor's own number; its remainder is 3, the id of a sent cell in this very frame
    returned = rows + [(9_000_003, None)]
    tokens = [f"T{i}" for i in range(1, 11)]
    sent_labels, returned_labels = stacks(rows, rows, 10)
    returned_labels[1, 8, 0:2] = 9_000_003               # pixels elsewhere in the frame that holds cell 3
    c = rc.compare(sent_table(rows), returned_table(returned), sent_labels, returned_labels,
                   well=WELL, fov=FOV, timepoints=tokens, node_id_base=BASE)
    assert c.mask_changed == () and c.added_nodes == (9_000_003,)


def test_an_added_cell_painted_over_a_sent_cell_changes_that_cells_mask():
    rows = [(n(0, 1), None), (n(1, 1), n(0, 1))]
    returned = rows + [(8_000_001, None)]
    tokens = [f"T{i}" for i in range(1, 11)]
    sent_labels, returned_labels = stacks(rows, rows, 10)
    returned_labels[1, 1, 1] = 8_000_001                 # one pixel of cell 1 at T2 now belongs to the new cell
    c = rc.compare(sent_table(rows), returned_table(returned), sent_labels, returned_labels,
                   well=WELL, fov=FOV, timepoints=tokens, node_id_base=BASE)
    assert c.mask_changed == ((FOV, "T2", 1),)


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


# --- decision 8a --------------------------------------------------------------------------------------------------

TP7 = [f"T{i}" for i in range(1, 8)]


def lineage_rows():
    """P (id 1) T1-T2 divides at T3 into M (id 2, T3-T5) and N (id 3, T3-T7); M divides at T6 into M1 (4) and M2 (5)."""
    rows = [(n(0, 1), None), (n(1, 1), n(0, 1))]
    rows += [(n(2, 2), n(1, 1)), (n(3, 2), n(2, 2)), (n(4, 2), n(3, 2))]
    rows += [(n(2, 3), n(1, 1))] + [(n(t, 3), n(t - 1, 3)) for t in range(3, 7)]
    rows += [(n(5, 4), n(4, 2)), (n(6, 4), n(5, 4)), (n(5, 5), n(4, 2)), (n(6, 5), n(5, 5))]
    return rows


M_CELLS = tuple((FOV, TP7[t], 2) for t in (2, 3, 4))


def test_one_removed_pixel_in_the_middle_of_a_track_selects_exactly_that_track():
    rows = lineage_rows()
    c = compare(rows, rows, TP7, repaint=[n(3, 2)])
    assert c.mask_changed == ((FOV, "T4", 2),)
    assert c.mask_tracks == (M_CELLS,)
    assert (c.deletes, c.cuts, c.links) == ((), (), ())


def test_after_the_operations_the_track_is_out_of_tracking_and_its_relatives_are_recomputed():
    rows = lineage_rows()
    c = compare(rows, rows, TP7, repaint=[n(3, 2)])
    frames = {t: f"{t}:00000000:1" for t in TP7}
    ids = iter(f"{i:032x}" for i in range(1, 99))
    ops = rc.to_ops(c, frames, batch="b" * 32, written_at="2026-01-02T03:04:05Z", new_id=lambda: next(ids))
    assert [op["cell"] for op in ops] == [list(cell) for cell in M_CELLS]
    assert {op["why"] for op in ops} == {"mask_changed"}

    links = pd.DataFrame({
        "fov": [FOV] * len(rows),
        "timepoint": [TP7[r[0] // BASE] for r in rows],
        "nucleus_id": [r[0] % BASE for r in rows],
        "prev_timepoint": [None if r[1] is None else TP7[r[1] // BASE] for r in rows],
        "prev_nucleus_id": pd.array([None if r[1] is None else r[1] % BASE for r in rows], dtype="Int64"),
        "corrected_row_px": 1.0,
        "corrected_col_px": 1.0,
    })
    before = tt.derive_track_columns(links, TP7)
    p_track = int(before[(before["timepoint"] == "T1") & (before["nucleus_id"] == 1)]["track_id"].iloc[0])
    out, report = apply_edits(links, ops, None)
    assert report.deleted == frozenset(M_CELLS)
    after = tt.derive_track_columns(out, TP7)
    assert not ((after["nucleus_id"] == 2).any())
    n_cells = after[after["nucleus_id"] == 3]
    assert set(n_cells["track_id"]) == {p_track}                              # N now continues P
    for nucleus in (4, 5):
        mine = after[after["nucleus_id"] == nucleus]
        assert len(mine) == 2 and mine["track_id"].notna().all()
        assert mine["parent_track_id"].isna().all()
    fields = {FOV: {"timepoints": TP7, "gaps": [], "drift": {t: [0.0, 0.0] for t in TP7}, "shape_px": [10, 4]}}
    per_track = tt.track_table(after, well_timepoints=TP7, fields=fields).set_index("track_id")
    for nucleus in (4, 5):
        track = int(after[after["nucleus_id"] == nucleus]["track_id"].iloc[0])
        assert per_track.loc[track, "start"] == "appeared"


def test_the_changed_tracks_are_listed_by_their_first_cell_in_time_then_id():
    """Two unrelated tracks with changed masks. By first cell P (T1, id 7) comes before Q (T2, id 1); by id, or by last
    cell, Q would come first."""
    rows = [(n(0, 7), None), (n(1, 7), n(0, 7)), (n(2, 7), n(1, 7)), (n(3, 7), n(2, 7)),
            (n(1, 1), None), (n(2, 1), n(1, 1))]
    c = compare(rows, rows, TP5, repaint=[n(1, 7), n(1, 1)])
    assert c.mask_tracks == (
        ((FOV, "T1", 7), (FOV, "T2", 7), (FOV, "T3", 7), (FOV, "T4", 7)),
        ((FOV, "T2", 1), (FOV, "T3", 1)),
    )


# --- summary ------------------------------------------------------------------------------------------------------


def comparison(cuts=0, links=0, deletes=0, tracks=(), added=0) -> rc.Comparison:
    cells = lambda k: tuple((FOV, "T1", i + 1) for i in range(k))   # noqa: E731
    return rc.Comparison(
        deletes=cells(deletes), cuts=cells(cuts), links=tuple((c, c) for c in cells(links)), mask_changed=(),
        mask_tracks=tuple(cells(k) for k in tracks), added_nodes=tuple(range(added)), links_not_importable=0)


@pytest.mark.parametrize("c, text", [
    (comparison(), "A01 · field 001: nothing was changed."),
    (comparison(cuts=1), "A01 · field 001: 1 link removed."),
    (comparison(cuts=2), "A01 · field 001: 2 links removed."),
    (comparison(links=1), "A01 · field 001: 1 link added."),
    (comparison(links=2), "A01 · field 001: 2 links added."),
    (comparison(deletes=1), "A01 · field 001: 1 cell deleted."),
    (comparison(deletes=2), "A01 · field 001: 2 cells deleted."),
    (comparison(tracks=(1,)), "A01 · field 001: 1 track (1 cell) will be deleted because a mask was changed."),
    (comparison(tracks=(2, 3)), "A01 · field 001: 2 tracks (5 cells) will be deleted because a mask was changed."),
    (comparison(added=1), "A01 · field 001: 1 cell added in Motile Tracker is not imported."),
    (comparison(added=2), "A01 · field 001: 2 cells added in Motile Tracker are not imported."),
    (comparison(cuts=2, deletes=1), "A01 · field 001: 2 links removed, 1 cell deleted."),
    (comparison(links=1, deletes=2), "A01 · field 001: 1 link added, 2 cells deleted."),
])
def test_summary_counts_are_digits_nouns_follow_the_count_and_zero_clauses_are_left_out(c, text):
    assert rc.summary(c, WELL, FOV) == ("Corrections came back from Motile Tracker.", text)
