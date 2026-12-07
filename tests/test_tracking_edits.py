"""Row L1: applying track corrections to a link table (``review/domain/track_edits.py``).

The fixture is a hand-built link table over ``T1..T5``, in two fields that reuse the same nucleus ids on
purpose, so an implementation that forgets the field addresses the wrong field's cell and gives a different
table:

field ``"001"``                                          field ``"002"``
  nucleus 5: T1 -> T2 -> T3 -> T4 -> T5 (one track)        nucleus 5: T1 -> T2, then T3 -> T4 -> T5 (T3 has no link)
  nucleus 7: T1 -> T2 -> T3, dividing into 8 and 9         nucleus 7: the same division
             8: T4 -> T5, 9: T4 -> T5

Every assertion is on exact ``prev_*`` values of named cells (``_state``), or on a whole frame.
"""

from __future__ import annotations

import pandas as pd
import pytest

from review.domain import track_edits as te
from review.domain.track_edits import EditReport, apply_edits

TPS = ["T1", "T2", "T3", "T4", "T5"]
F1, F2 = "001", "002"


def _row(fov, tp, nid, prev=None):
    return {"fov": fov, "timepoint": tp, "nucleus_id": nid,
            "prev_timepoint": prev[0] if prev else None, "prev_nucleus_id": prev[1] if prev else None,
            "corrected_row_px": 10.0 + nid, "corrected_col_px": 20.0 + TPS.index(tp) if tp in TPS else 0.0,
            "note": f"{fov}{tp}{nid}"}


def _frame(rows):
    df = pd.DataFrame(rows)
    df["fov"] = df["fov"].astype("string")
    df["timepoint"] = df["timepoint"].astype("string")
    df["nucleus_id"] = df["nucleus_id"].astype("Int64")
    df["prev_timepoint"] = df["prev_timepoint"].astype("string")
    df["prev_nucleus_id"] = df["prev_nucleus_id"].astype("Int64")
    return df


def _links():
    rows = []
    for fov, break_at in ((F1, None), (F2, "T3")):
        for i, tp in enumerate(TPS):
            prev = (TPS[i - 1], 5) if i and tp != break_at else None
            rows.append(_row(fov, tp, 5, prev))
        for i, tp in enumerate(TPS[:3]):
            rows.append(_row(fov, tp, 7, (TPS[i - 1], 7) if i else None))
        for d in (8, 9):
            rows.append(_row(fov, "T4", d, ("T3", 7)))
            rows.append(_row(fov, "T5", d, ("T4", d)))
    return _frame(rows)


def _state(df):
    """{cell: (prev_timepoint, prev_nucleus_id) or None} for every row."""
    out = {}
    for fov, tp, nid, ptp, pid in zip(df["fov"], df["timepoint"], df["nucleus_id"],
                                      df["prev_timepoint"], df["prev_nucleus_id"]):
        out[(fov, tp, int(nid))] = None if pd.isna(ptp) or pd.isna(pid) else (ptp, int(pid))
    return out


def _with(df, **changes):
    """The state of *df* with the named cells' links replaced (None = unlinked); keys are 'F_T_N'."""
    state = _state(df)
    for text, prev in changes.items():
        fov, tp, nid = text.split("_")
        state[(fov, tp, int(nid))] = prev
    return state


def _fr(*cells):
    """Real frame digests for the timepoints of *cells* (the same text for every field)."""
    return {c[1]: f"{c[1]}:00000000:100" for c in cells}


def _cut(cell, **extra):
    return {"id": "c" * 32, "op": "cut", "cell": list(cell), "frames": _fr(cell), "source": "motile", **extra}


def _link(parent, child, **extra):
    return {"id": "e" * 32, "op": "link", "parent": list(parent), "child": list(child),
            "frames": _fr(parent, child), "source": "motile", **extra}


def _delete(cell, **extra):
    return {"id": "d" * 32, "op": "delete", "cell": list(cell), "frames": _fr(cell), "source": "motile", **extra}


A, B = "a" * 32, "b" * 32
C, D, E = "c" * 32, "d" * 32, "e" * 32


def test_the_fixture_is_what_the_tests_below_describe():
    state = _state(_links())
    assert state[(F1, "T3", 5)] == ("T2", 5)
    assert state[(F2, "T3", 5)] is None and state[(F2, "T4", 5)] == ("T3", 5)
    assert state[(F1, "T4", 8)] == ("T3", 7) and state[(F1, "T4", 9)] == ("T3", 7)
    assert len(state) == 2 * (5 + 3 + 4)


# --- each operation alone ----------------------------------------------------------------------------------


def test_a_cut_unlinks_exactly_the_child_in_exactly_its_field():
    links = _links()
    out, report = apply_edits(links, [_cut((F1, "T3", 5))], None)
    assert _state(out) == _with(links, **{"001_T3_5": None})
    # the same nucleus id and timepoint in the other field keeps what it had, and so does the next frame
    assert _state(out)[(F1, "T4", 5)] == ("T3", 5)
    assert _state(out)[(F2, "T4", 5)] == ("T3", 5)
    assert report.applied == (C,)
    assert report.not_applicable == () and report.stale == () and report.unknown == ()


def test_a_link_replaces_the_link_the_child_had_and_may_skip_timepoints():
    links = _links()
    out, report = apply_edits(links, [_link((F1, "T2", 7), (F1, "T4", 5))], None)
    # 5@T4 was from 5@T3 and is now from 7@T2: two timepoints back, one link, no second parent
    assert _state(out) == _with(links, **{"001_T4_5": ("T2", 7)})
    assert report.applied == (E,)
    assert len(out) == len(links)


def test_a_delete_removes_the_row_and_unlinks_what_pointed_to_it():
    links = _links()
    out, report = apply_edits(links, [_delete((F1, "T3", 5))], None)
    expected = _with(links, **{"001_T4_5": None})
    del expected[(F1, "T3", 5)]
    assert _state(out) == expected
    assert len(out) == len(links) - 1
    assert report.applied == (D,)
    # the other columns of the surviving rows pass through untouched
    gone = (links["fov"] == F1) & (links["timepoint"] == "T3") & (links["nucleus_id"] == 5)
    kept = links[~gone]
    assert list(out["note"]) == list(kept["note"])
    assert list(out["corrected_row_px"]) == list(kept["corrected_row_px"])


def test_deleting_a_divisions_mother_leaves_both_daughters_as_new_tracks():
    links = _links()
    out, report = apply_edits(links, [_delete((F1, "T3", 7))], None)
    expected = _with(links, **{"001_T4_8": None, "001_T4_9": None})
    del expected[(F1, "T3", 7)]
    assert _state(out) == expected
    assert report.deleted == {(F1, "T3", 7)}
    # former parent and both daughters are touched; the deleted cell is not
    assert report.touched == {(F1, "T2", 7), (F1, "T4", 8), (F1, "T4", 9)}


def test_a_division_is_two_links_to_one_parent_and_a_third_is_refused():
    links = _links()
    # 5@T2 already has 5@T3; 5@T4 as a second daughter is a division
    out, report = apply_edits(links, [_link((F1, "T2", 5), (F1, "T4", 5))], None)
    assert _state(out)[(F1, "T4", 5)] == ("T2", 5) and _state(out)[(F1, "T3", 5)] == ("T2", 5)
    assert report.applied == (E,)
    out, report = apply_edits(links, [_link((F1, "T3", 7), (F1, "T4", 5))], None)
    assert _state(out) == _state(links)
    assert report.not_applicable == ((E, te.REASON_THIRD_DAUGHTER),)


def test_a_third_daughter_is_judged_against_the_daughters_the_earlier_ops_left():
    links = _links()
    ops = [_cut((F1, "T4", 9), id=A), _link((F1, "T3", 7), (F1, "T4", 5), id=B)]
    out, report = apply_edits(links, ops, None)
    # cutting 9 frees a place under 7@T3, so 5@T4 becomes its second daughter
    assert report.applied == (A, B)
    assert _state(out)[(F1, "T4", 5)] == ("T3", 7) and _state(out)[(F1, "T4", 9)] is None
    out, report = apply_edits(links, list(reversed(ops)), None)
    assert report.not_applicable == ((B, te.REASON_THIRD_DAUGHTER),)
    assert _state(out)[(F1, "T4", 5)] == ("T3", 5)


# --- the order ops apply in --------------------------------------------------------------------------------


def test_cut_then_link_ends_linked_and_the_reverse_ends_unlinked():
    links = _links()
    cut = _cut((F1, "T4", 5), id=A)
    link = _link((F1, "T2", 7), (F1, "T4", 5), id=B)
    forward, rf = apply_edits(links, [cut, link], None)
    reverse, rr = apply_edits(links, [link, cut], None)
    assert _state(forward)[(F1, "T4", 5)] == ("T2", 7)
    assert _state(reverse)[(F1, "T4", 5)] is None
    assert rf.applied == (A, B) and rr.applied == (B, A)


def test_each_op_is_judged_against_the_table_the_ops_before_it_left():
    links = _links()
    delete = _delete((F1, "T3", 5), id=A)
    link = _link((F1, "T3", 5), (F1, "T4", 5), id=B)
    # the delete removes 5@T3, so the later link to it has no cell
    out, report = apply_edits(links, [delete, link], None)
    assert report.applied == (A,)
    assert report.not_applicable == ((B, te.REASON_NO_CELL),)
    assert _state(out)[(F1, "T4", 5)] is None
    # the link is already there, so applied first it is declined, and the delete then does its own work
    out, report = apply_edits(links, [link, delete], None)
    assert report.applied == (A,)
    assert report.not_applicable == ((B, te.REASON_ALREADY),)
    assert _state(out)[(F1, "T4", 5)] is None


def test_two_ops_on_two_fields_with_the_same_nucleus_id_touch_only_their_own_field():
    links = _links()
    ops = [_cut((F1, "T3", 5), id=A), _link((F2, "T2", 5), (F2, "T3", 5), id=B)]
    out, report = apply_edits(links, ops, None)
    assert _state(out) == _with(links, **{"001_T3_5": None, "002_T3_5": ("T2", 5)})
    assert report.touched == {(F1, "T3", 5), (F1, "T2", 5), (F2, "T3", 5), (F2, "T2", 5)}


# --- every reason, with the table unchanged ----------------------------------------------------------------


@pytest.mark.parametrize("op, reason", [
    (_cut((F1, "T3", 99)), te.REASON_NO_CELL),
    (_cut(("003", "T3", 5)), te.REASON_NO_CELL),
    (_cut((F1, "T9", 5)), te.REASON_NO_CELL),
    (_cut((F1, "T1", 5)), te.REASON_NO_LINK),
    (_cut((F2, "T3", 5)), te.REASON_NO_LINK),                       # 001's T3 is linked; 002's is not
    (_link((F1, "T1", 5), (F1, "T3", 99)), te.REASON_NO_CELL),
    (_link((F1, "T1", 99), (F1, "T3", 5)), te.REASON_NO_CELL),
    (_link((F1, "T1", 5), (F2, "T3", 5)), te.REASON_OTHER_FIELD),
    (_link((F1, "T3", 7), (F1, "T3", 5)), te.REASON_NOT_EARLIER),   # same timepoint
    (_link((F1, "T4", 5), (F1, "T3", 5)), te.REASON_NOT_EARLIER),   # later parent
    (_link((F1, "T3", 5), (F1, "T3", 5)), te.REASON_NOT_EARLIER),   # a cell as its own parent
    (_link((F1, "T3", 5), (F1, "T4", 5)), te.REASON_ALREADY),
    (_link((F1, "T3", 7), (F1, "T4", 8)), te.REASON_ALREADY),       # a daughter re-linked to its own mother
    (_link((F1, "T3", 7), (F1, "T4", 5)), te.REASON_THIRD_DAUGHTER),
    (_delete((F1, "T3", 99)), te.REASON_NO_CELL),
    (_delete((F2, "T9", 5)), te.REASON_NO_CELL),
])
def test_every_reason_leaves_the_table_exactly_as_it_was(op, reason):
    links = _links()
    before = links.copy(deep=True)
    out, report = apply_edits(links, [op], None)
    pd.testing.assert_frame_equal(out, before, check_dtype=True)
    assert report.not_applicable == ((op["id"], reason),)
    assert report.applied == () and report.stale == () and report.unknown == ()
    assert report.touched == frozenset() and report.deleted == frozenset()


def test_the_reason_texts_are_the_documented_ones():
    assert te.REASON_MALFORMED == "the operation is missing a key or has a value of the wrong type"
    assert te.REASON_NO_CELL == "the cell is not in the tracks"
    assert te.REASON_NO_LINK == "the cell has no link to cut"
    assert te.REASON_OTHER_FIELD == "the two cells are in different fields"
    assert te.REASON_NOT_EARLIER == "the parent is not at an earlier timepoint than the child"
    assert te.REASON_ALREADY == "the link is already there"
    assert te.REASON_THIRD_DAUGHTER == "the parent already has two daughters"


@pytest.mark.parametrize("op", [
    {"id": "m" * 32, "op": "cut", "frames": {"T3": "T3:00000000:100"}},                       # no cell
    {"id": "m" * 32, "op": "delete", "cell": [F1, "T3", 5]},                                  # no frames
    {"id": "m" * 32, "op": "link", "parent": [F1, "T1", 5], "frames": {"T1": "T1:00000000:100"}},  # no child
    {"id": "m" * 32, "op": "link", "parent": [F1, "T1", 5], "child": [F1, "T3", 5],
     "frames": {"T1": "T1:00000000:100"}},                                                    # T3 not covered
    {"id": "m" * 32, "op": "cut", "cell": [F1, "T3", 5], "frames": {}},                       # nothing covered
    {"id": "m" * 32, "op": "delete", "cell": [F1, "T3", 5], "frames": {"T4": "T4:00000000:100"}},  # wrong frame
    {"id": "m" * 32, "op": "cut", "cell": [1, "T3", 5], "frames": {"T3": "T3:00000000:100"}},                        # fov not a str
    {"id": "m" * 32, "op": "cut", "cell": [F1, 3, 5], "frames": {"T3": "T3:00000000:100"}},                          # timepoint not a str
    {"id": "m" * 32, "op": "cut", "cell": [F1, "T3", "5"], "frames": {"T3": "T3:00000000:100"}},                     # id not an int
    {"id": "m" * 32, "op": "cut", "cell": [F1, "T3", True], "frames": {"T3": "T3:00000000:100"}},                    # bool is no id
    {"id": "m" * 32, "op": "cut", "cell": [F1, "T3"], "frames": {"T3": "T3:00000000:100"}},                          # two elements
    {"id": "m" * 32, "op": "cut", "cell": "001:T3:5", "frames": {"T3": "T3:00000000:100"}},                          # not a list
    {"id": "m" * 32, "op": "cut", "cell": [F1, "T3", 5], "frames": ["T3"]},                   # frames not a map
    {"id": "m" * 32, "op": "cut", "cell": [F1, "T3", 5], "frames": {"T3": 7}},                # checksum not a str
])
def test_a_malformed_operation_is_reported_and_changes_nothing(op):
    links = _links()
    before = links.copy(deep=True)
    out, report = apply_edits(links, [op], {})
    pd.testing.assert_frame_equal(out, before)
    assert report.not_applicable == (("m" * 32, te.REASON_MALFORMED),)
    assert report.applied == () and report.stale == ()


def test_a_malformed_op_does_not_stop_the_ones_after_it():
    links = _links()
    ops = [{"op": "cut", "frames": _fr((F1, "T3", 5))}, _cut((F1, "T3", 5), id=A)]
    out, report = apply_edits(links, ops, None)
    assert report.not_applicable == (("#0", te.REASON_MALFORMED),)
    assert report.applied == (A,)
    assert _state(out)[(F1, "T3", 5)] is None


def test_an_op_without_an_id_is_named_by_its_index():
    ops = [_cut((F1, "T3", 5), id=A), {"op": "cut", "cell": [F1, "T1", 5], "frames": _fr((F1, "T1", 5))},
           {"op": "annotate"}]
    _, report = apply_edits(_links(), ops, None)
    assert report.applied == (A,)
    assert report.not_applicable == (("#1", te.REASON_NO_LINK),)
    assert report.unknown == ("#2",)


def test_the_same_op_applied_twice_applies_once_and_is_reported_the_second_time():
    links = _links()
    for op, reason in ((_cut((F1, "T3", 5)), te.REASON_NO_LINK),
                       (_link((F1, "T2", 7), (F1, "T4", 5)), te.REASON_ALREADY),
                       (_delete((F1, "T3", 5)), te.REASON_NO_CELL)):
        once, _ = apply_edits(links, [op], None)
        twice, report = apply_edits(links, [dict(op, id="1" * 32), dict(op, id="2" * 32)], None)
        pd.testing.assert_frame_equal(twice, once)
        assert report.applied == ("1" * 32,)
        assert report.not_applicable == (("2" * 32, reason),)


def test_the_parent_order_uses_the_timepoint_sort_key_and_not_the_string_order():
    links = _frame([_row(F1, "T2", 1), _row(F1, "T10", 1)])
    # as strings "T10" < "T2"; as timepoints T2 is the earlier one
    out, report = apply_edits(links, [_link((F1, "T2", 1), (F1, "T10", 1))], None)
    assert report.applied == (E,)
    assert _state(out)[(F1, "T10", 1)] == ("T2", 1)
    out, report = apply_edits(links, [_link((F1, "T10", 1), (F1, "T2", 1))], None)
    assert report.not_applicable == ((E, te.REASON_NOT_EARLIER),)


def test_a_link_never_leaves_a_cell_with_two_parents_or_in_a_cycle():
    links = _links()
    # relinking a child that has a parent replaces it: still exactly one parent
    out, _ = apply_edits(links, [_link((F1, "T1", 7), (F1, "T3", 5))], None)
    assert _state(out)[(F1, "T3", 5)] == ("T1", 7)
    # a cycle needs a parent that is not earlier, which is declined whichever way it is written
    for parent, child in (((F1, "T5", 5), (F1, "T1", 5)), ((F1, "T4", 5), (F1, "T3", 5))):
        out, report = apply_edits(links, [_link(parent, child)], None)
        assert _state(out) == _state(links)
        assert report.not_applicable == ((E, te.REASON_NOT_EARLIER),)


# --- touched, deleted ---------------------------------------------------------------------------------------


def test_touched_after_a_cut_is_exactly_the_child_and_its_former_parent():
    _, report = apply_edits(_links(), [_cut((F1, "T3", 5))], None)
    assert report.touched == {(F1, "T3", 5), (F1, "T2", 5)}
    assert report.deleted == frozenset()


def test_touched_after_a_link_is_the_child_the_parent_and_the_former_parent():
    _, report = apply_edits(_links(), [_link((F1, "T2", 7), (F1, "T4", 5))], None)
    assert report.touched == {(F1, "T4", 5), (F1, "T2", 7), (F1, "T3", 5)}
    # a child with no former parent has nothing to add
    _, report = apply_edits(_links(), [_link((F2, "T2", 5), (F2, "T3", 5))], None)
    assert report.touched == {(F2, "T3", 5), (F2, "T2", 5)}


def test_touched_after_a_delete_is_the_former_parent_and_what_pointed_to_it():
    _, report = apply_edits(_links(), [_delete((F1, "T3", 5))], None)
    assert report.touched == {(F1, "T2", 5), (F1, "T4", 5)}
    assert report.deleted == {(F1, "T3", 5)}


def test_a_cell_touched_earlier_and_deleted_later_moves_from_touched_to_deleted():
    ops = [_cut((F1, "T3", 5), id=A), _delete((F1, "T3", 5), id=B)]
    _, report = apply_edits(_links(), ops, None)
    assert report.applied == (A, B)
    assert (F1, "T3", 5) not in report.touched
    assert report.deleted == {(F1, "T3", 5)}
    # the cut touched the cell's former parent, the delete touched what pointed to the cell
    assert report.touched == {(F1, "T2", 5), (F1, "T4", 5)}


# --- stale and unknown ---------------------------------------------------------------------------------------


def _sums():
    return {(F1, tp): f"{tp}:00000000:100" for tp in TPS}


def test_an_op_on_a_changed_frame_is_stale_and_one_on_an_unchanged_frame_applies():
    links = _links()
    sums = _sums()
    first = _cut((F1, "T3", 5), id=A, frames={"T3": "T3:deadbeef:100"})         # differs from sums
    second = _cut((F1, "T4", 5), id=B, frames={"T4": sums[(F1, "T4")]})          # unchanged
    out, report = apply_edits(links, [first, second], sums)
    assert report.stale == (A,)
    assert report.applied == (B,)
    assert _state(out) == _with(links, **{"001_T4_5": None})


def test_a_frame_that_is_gone_from_the_archive_makes_the_op_stale():
    sums = _sums()
    del sums[(F1, "T3")]
    op = _cut((F1, "T3", 5))
    out, report = apply_edits(_links(), [op], sums)
    assert report.stale == (C,)
    pd.testing.assert_frame_equal(out, _links())


def test_one_changed_frame_among_two_makes_a_link_stale():
    sums = _sums()
    frames = {"T2": sums[(F1, "T2")], "T4": "T4:ffffffff:1"}
    out, report = apply_edits(_links(), [_link((F1, "T2", 7), (F1, "T4", 5), frames=frames)], sums)
    assert report.stale == (E,)
    pd.testing.assert_frame_equal(out, _links())


def test_the_checksum_is_read_from_the_cells_own_field():
    sums = _sums()
    sums.update({(F2, tp): f"{tp}:00000000:100" for tp in TPS})
    sums[(F2, "T3")] = "T3:aaaaaaaa:7"
    other_fields = _link((F2, "T2", 5), (F2, "T3", 5), frames={"T2": sums[(F2, "T2")], "T3": sums[(F1, "T3")]})
    _, report = apply_edits(_links(), [other_fields], sums)
    assert report.stale == (E,)
    own = dict(other_fields, frames={"T2": sums[(F2, "T2")], "T3": sums[(F2, "T3")]})
    _, report = apply_edits(_links(), [own], sums)
    assert report.applied == (E,)


def test_without_checksums_nothing_is_stale_and_everything_applies():
    links = _links()
    first = _cut((F1, "T3", 5), id=A, frames={"T3": "T3:deadbeef:100"})
    second = _cut((F1, "T4", 5), id=B, frames={"T4": "T4:00000003:100"})
    out, report = apply_edits(links, [first, second], None)
    assert report.applied == (A, B) and report.stale == ()
    assert _state(out) == _with(links, **{"001_T3_5": None, "001_T4_5": None})


def test_a_kind_this_version_does_not_know_is_unknown_and_changes_nothing():
    links = _links()
    ops = [{"id": "u" * 32, "op": "annotate", "cell": [F1, "T3", 5], "note": "x", "frames": {}},
           {"id": "v" * 32, "cell": [F1, "T3", 5], "frames": _fr((F1, "T3", 5))}]
    out, report = apply_edits(links, ops, {})
    pd.testing.assert_frame_equal(out, links)
    assert report.unknown == ("u" * 32, "v" * 32)
    assert report.applied == () and report.not_applicable == () and report.stale == ()


# --- the input, dtypes, the report -------------------------------------------------------------------------


def test_the_input_frame_is_not_mutated_and_the_dtypes_are_kept():
    links = _links()
    before = links.copy(deep=True)
    ops = [_cut((F1, "T3", 5), id=A), _link((F1, "T2", 7), (F1, "T4", 5), id=B),
           _delete((F1, "T3", 7), id=C)]
    out, _ = apply_edits(links, ops, None)
    pd.testing.assert_frame_equal(links, before, check_dtype=True)
    assert list(out.dtypes) == list(before.dtypes)
    assert out is not links


def test_an_empty_op_list_returns_an_equal_frame_and_an_empty_report():
    links = _links()
    out, report = apply_edits(links, [], None)
    pd.testing.assert_frame_equal(out, links)
    assert report == EditReport((), (), (), (), frozenset(), frozenset())
    assert report.problem is None
    with pytest.raises(Exception):
        report.problem = "x"  # type: ignore[misc]


def test_an_empty_table_reports_every_cell_missing():
    empty = _links().iloc[0:0]
    out, report = apply_edits(empty, [_cut((F1, "T3", 5))], None)
    assert len(out) == 0
    assert report.not_applicable == ((C, te.REASON_NO_CELL),)


# --- review fixes --------------------------------------------------------------------------------------------


def test_an_op_whose_frames_miss_one_of_its_two_timepoints_is_malformed_and_never_applied_unchecked():
    links = _links()
    sums = _sums()
    # the link names T2 and T4; the digest of T4 is missing, so its staleness cannot be judged
    half = _link((F1, "T2", 7), (F1, "T4", 5), frames={"T2": sums[(F1, "T2")]})
    for checksums in (sums, None):
        out, report = apply_edits(links, [half], checksums)
        pd.testing.assert_frame_equal(out, links)
        assert report.not_applicable == ((E, te.REASON_MALFORMED),)
        assert report.applied == () and report.stale == ()
    # an extra digest for a timepoint the op does not name is harmless
    extra = _link((F1, "T2", 7), (F1, "T4", 5), frames=dict(_fr((F1, "T2", 7), (F1, "T4", 5)), T1="T1:00000000:100"))
    _, report = apply_edits(links, [extra], sums)
    assert report.applied == (E,)


def test_two_cells_at_one_timepoint_need_one_digest():
    # both cells are at T3: one digest covers them, and the op is judged (declined for its order, not malformed)
    _, report = apply_edits(_links(), [_link((F1, "T3", 5), (F1, "T3", 7))], None)
    assert report.not_applicable == ((E, te.REASON_NOT_EARLIER),)


def test_a_numpy_integer_nucleus_id_is_accepted():
    import numpy as np
    links = _links()
    out, report = apply_edits(links, [_cut((F1, "T3", np.int64(5)))], None)
    assert report.applied == (C,)
    assert _state(out)[(F1, "T3", 5)] is None


def test_deleting_a_daughter_frees_its_place_under_the_mother():
    links = _frame([_row(F1, tp, n, prev) for tp, n, prev in (
        ("T1", 7, None), ("T2", 7, ("T1", 7)), ("T3", 7, ("T2", 7)), ("T4", 8, ("T3", 7)), ("T4", 9, ("T3", 7)),
        ("T5", 3, None))])
    delete = _delete((F1, "T4", 8), id=A)
    link = _link((F1, "T3", 7), (F1, "T5", 3), id=B)
    out, report = apply_edits(links, [link], None)
    assert report.not_applicable == ((B, te.REASON_THIRD_DAUGHTER),)    # with two daughters it is refused
    out, report = apply_edits(links, [delete, link], None)
    assert report.applied == (A, B)
    assert _state(out)[(F1, "T5", 3)] == ("T3", 7)
    assert (F1, "T4", 8) not in _state(out)
