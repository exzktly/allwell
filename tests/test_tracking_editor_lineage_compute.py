"""Row U37: the lineage band's numbers, worked out with no widget (``editor_lineage_compute``).

The field below is built by hand, so every expected value is worked out here and not read back from the code. Field ``1``
has six frames ``t0`` to ``t5``. Track 10 (cell 1) is at positions 0 to 2 and divides into 11 (cell 2, positions 3 to 5)
and 12 (cell 3, positions 3 and 4). Track 20 (cell 5) starts at position 1 with no parent and ends at 2. So:

* lineage 10 starts first and is on top: its leaves 11 and 12 on rows 0 and 1, the mother 10 at their mean, 0.5; lineage
  20 is row 2; three rows in all;
* the mother's branch ends at 2.5, where her daughters' start, so the only connector is the vertical one at 2.5 from row
  0 to row 1;
* from the links alone, 10 divided, 11 is present at the end (position 5 is the field's last), 12 and 20 were lost;
* the loose cells are 12 at 4 (no daughter), 20 at 1 (no parent: not the field's first frame) and 20 at 2 (no daughter);
  10 at 0 and 11 at 5 are at the field's ends and are exempt.
"""

from __future__ import annotations

import pandas as pd
import pytest

from review.features.tracking import editor_lineage_compute as lc
from review.features.tracking import link_state_compute as states

TPS = [f"t{i}" for i in range(6)]
BOUNDS = {"1": ("t0", "t5")}


def _cell(track, position, label, prev=None, parent=None, root=None, generation=0, edited=False):
    return {"fov": "1", "timepoint": TPS[position], "nucleus_id": label,
            "prev_timepoint": None if prev is None else TPS[prev[0]], "prev_nucleus_id": None if prev is None else prev[1],
            "track_id": track, "parent_track_id": parent, "root_track_id": root or track, "generation": generation,
            "track_edited": edited}


def _links(edited_12=False, extra=()) -> pd.DataFrame:
    rows = [
        _cell(10, 0, 1), _cell(10, 1, 1, (0, 1)), _cell(10, 2, 1, (1, 1)),
        _cell(11, 3, 2, (2, 1), parent=10, root=10, generation=1), _cell(11, 4, 2, (3, 2), parent=10, root=10, generation=1),
        _cell(11, 5, 2, (4, 2), parent=10, root=10, generation=1),
        _cell(12, 3, 3, (2, 1), parent=10, root=10, generation=1, edited=edited_12),
        _cell(12, 4, 3, (3, 3), parent=10, root=10, generation=1, edited=edited_12),
        _cell(20, 1, 5), _cell(20, 2, 5, (1, 5)), *extra,
    ]
    frame = pd.DataFrame(rows)
    for column in ("parent_track_id", "prev_nucleus_id"):
        frame[column] = frame[column].astype("Int64")
    return frame


@pytest.fixture
def layout():
    return lc.band_layout(_links(), TPS, BOUNDS)


def test_every_lineage_is_stacked_the_one_that_starts_first_on_top_with_the_lineage_view_s_rows(layout):
    assert layout.lineages == ((10, 0, 2), (20, 2, 1)) and layout.rows == 3
    rows = {t: (b.first, b.last, b.row, b.root, b.leaf) for t, b in layout.branches.items()}
    assert rows == {10: (0, 2, 0.5, 10, False), 11: (3, 5, 0.0, 10, True), 12: (3, 4, 1.0, 10, True),
                    20: (1, 2, 2.0, 20, True)}


def test_a_daughter_starts_where_her_mother_ends_so_the_only_connector_is_the_fork(layout):
    assert layout.connectors == ((2.5, 0.0, 2.5, 1.0),)


def test_a_daughter_that_starts_a_frame_late_is_joined_by_a_step_to_her_start():
    links = _links()
    links = links[~((links["track_id"] == 12) & (links["timepoint"] == "t3"))]      # 12 now starts at t4
    layout = lc.band_layout(links, TPS, BOUNDS)
    assert set(layout.connectors) == {(2.5, 0.0, 2.5, 1.0), (2.5, 1.0, 3.5, 1.0)}


def test_fates_from_the_links_alone_are_divided_present_at_end_and_lost(layout):
    assert {t: b.fate for t, b in layout.branches.items()} == {10: "divided", 11: "present_at_end", 12: "lost", 20: "lost"}


def test_a_fate_the_loaded_track_table_gives_wins_over_the_links_alone():
    table = pd.DataFrame({"fov": ["1", "1", "2"], "track_id": [20, 12, 20], "fate": ["left_field", "before_gap", "lost"]})
    fates = lc.fates_of(table, "1")
    assert fates == {20: "left_field", 12: "before_gap"}
    layout = lc.band_layout(_links(), TPS, BOUNDS, fates)
    assert (layout.branches[20].fate, layout.branches[12].fate, layout.branches[11].fate) == \
        ("left_field", "before_gap", "present_at_end")


def test_the_loose_cells_are_those_not_linked_both_ways_and_the_field_s_ends_are_exempt(layout):
    """And the division's cells, which are inked as the pictures ink them (row U78): mother 10 where she divides, at 2,
    and her daughters 11 and 12 where they appear, at 3."""
    assert layout.loose == {10: {2: states.DIVISION}, 11: {3: states.DIVISION},
                            12: {3: states.DIVISION, 4: states.NO_DAUGHTER}, 20: {1: states.NO_PARENT, 2: states.NO_DAUGHTER}}


def test_a_track_a_correction_touched_is_marked_edited():
    layout = lc.band_layout(_links(edited_12=True), TPS, BOUNDS)
    assert {t for t, b in layout.branches.items() if b.edited} == {12}


def test_a_point_names_the_branch_within_half_a_row_and_inside_its_span(layout):
    assert layout.hit(3.2, 0.1) == 11
    assert layout.hit(1.0, 0.5) == 10            # the mother, at her daughters' mean row
    assert layout.hit(1.0, 2.2) == 20
    assert layout.hit(5.6, 0.0) is None          # past the end of 11 (5.5)
    assert layout.hit(3.0, 1.6) is None          # 0.6 from 12, and 20 does not run to position 3


def test_a_click_names_the_track_s_cell_nearest_the_point(layout):
    assert layout.cell_near(11, 2.6) == (3, 2)
    assert layout.track_of[(4, 3)] == 12 and layout.cells[20] == {1: 5, 2: 5}
    links = _links(extra=(_cell(30, 0, 9), _cell(30, 2, 9, (0, 9))))
    skipping = lc.band_layout(links, TPS, BOUNDS)
    assert skipping.cell_near(30, 1.2) == (2, 9) and skipping.cell_near(30, 0.9) == (0, 9)


def test_the_head_ticks_the_previous_and_the_next_frame_on_show_clipped_to_the_field():
    assert lc.window_ticks(0, 6) == (1,)
    assert lc.window_ticks(3, 6) == (2, 4)
    assert lc.window_ticks(5, 6) == (4,)
    assert lc.window_ticks(-1, 6) == () and lc.window_ticks(0, 0) == () and lc.window_ticks(0, 1) == ()


def test_the_time_ticks_are_three_to_five_round_steps_from_where_the_key_ends():
    assert lc.time_ticks(12) == (0, 5, 10)                       # steps of 1 and 2 give 12 and 6
    assert lc.time_ticks(12, 3.2) == (4, 6, 8, 10)               # past the key: the first whole frame on, by 2
    assert lc.time_ticks(100) == (0, 20, 40, 60, 80)
    assert lc.time_ticks(100, 41) == (50, 60, 70, 80, 90)
    assert lc.time_ticks(3) == (0, 1, 2)
    assert lc.time_ticks(12, 11.5) == () and lc.time_ticks(0) == ()


def test_the_gutter_names_the_leaf_on_every_whole_row_and_never_a_track_between_rows(layout):
    # track 10 divided and sits at row 0.5, between its daughters 11 (row 0) and 12 (row 1)
    assert lc.row_ids(layout) == {0: 11, 1: 12, 2: 20}


def test_the_picked_lineage_is_scrolled_into_view_and_a_shown_one_is_left_where_it_is(layout):
    assert lc.scroll_to_show(layout, 20, 0.0, 2) == 1.0          # lineage 20 is row 2: the band shows rows 1 and 2
    assert lc.scroll_to_show(layout, 11, 1.0, 2) == 0.0          # lineage 10 is rows 0 and 1
    assert lc.scroll_to_show(layout, 11, 0.0, 2) == 0.0          # already in view
    assert lc.scroll_to_show(layout, 99, 0.7, 2) == 0.7          # no such track


def test_a_lineage_taller_than_the_band_puts_the_picked_branch_in_the_middle(layout):
    assert lc.scroll_to_show(layout, 12, 2.0, 1) == 1.0          # rows 0 and 1 in a band of one: row 1 centred
    assert lc.scroll_to_show(layout, 12, 1.0, 1) == 1.0          # already showing it


def test_the_hover_text_names_the_cell_the_track_and_the_time_and_how_the_track_ends_at_its_last_cell():
    layout = lc.band_layout(_links(edited_12=True), TPS, BOUNDS)
    assert lc.hover_words(layout, 11, 3.9, TPS) == "Cell 2 · track 11 · t4"
    assert lc.hover_words(layout, 12, 4.1, TPS) == "Cell 3 · track 12 · t4 · lost · track edited"
    assert lc.hover_words(layout, 10, 2.0, TPS) == "Cell 1 · track 10 · t2 · divided"
    marked = lc.band_layout(_links(edited_12=True), TPS, BOUNDS, edited=[("t3", 3)])
    assert lc.hover_words(marked, 12, 2.9, TPS) == "Cell 3 · track 12 · t3 · edited here"
    assert lc.hover_words(marked, 12, 4.0, TPS) == "Cell 3 · track 12 · t4 · lost · track edited"


def _entry(*ops):
    from review.features.tracking import editor_tools_compute as tc

    return tc.Entry("track", tuple({"id": f"{i:032x}", **op} for i, op in enumerate(ops)), "words")


def test_the_edited_cells_are_the_cells_this_window_s_edits_name_in_this_field_by_the_inspector_s_rule():
    entries = [
        _entry({"op": "cut", "cell": ["1", "t3", 3]}),                              # a track op names its cell
        _entry({"op": "link", "parent": ["1", "t2", 1], "child": ["1", "t3", 2]}),  # a link names both ends
        _entry({"op": "merge", "fov": "1", "timepoint": "t1", "labels": [5, 9], "into": 5}),   # a mask op its labels
        _entry({"op": "cut", "cell": ["2", "t3", 3]}),                              # another field: not this one's
    ]
    assert lc.edited_cells(entries, "1") == {("t3", 3), ("t2", 1), ("t3", 2), ("t1", 5), ("t1", 9)}
    assert lc.edited_cells(entries, "001") == lc.edited_cells(entries, "1")         # the field token is normalised
    assert lc.edited_cells([], "1") == set()


def test_an_edited_cell_is_marked_at_its_own_position_on_the_track_that_holds_it_and_a_removed_one_nowhere():
    # cell 3 at t3 is track 12 at position 3; cell 1 at t2 is track 10 at 2; cell 9 at t1 is in no track (merged away)
    layout = lc.band_layout(_links(), TPS, BOUNDS, edited=[("t3", 3), ("t2", 1), ("t1", 9), ("t5", 2)])
    assert layout.edits == {12: (3,), 10: (2,), 11: (5,)}
    assert lc.band_layout(_links(), TPS, BOUNDS).edits == {}


def test_no_links_lay_out_nothing():
    assert lc.band_layout(pd.DataFrame(), TPS, BOUNDS) == lc.EMPTY
    assert lc.count_words(1) == "1 lineage" and lc.count_words(5) == "5 lineages"


def test_the_end_glyphs_are_the_lineage_view_s_marks():
    from review.features.tracking.renderer import END_MARKS

    assert set(lc.FATE_ORDER) == set(END_MARKS) == set(lc.FATE_SHAPES)
    assert {fate: lc.SHAPE_MARKERS[lc.FATE_SHAPES[fate]] for fate in END_MARKS} == {f: m for f, (m, _w) in END_MARKS.items()}


def _deep_field():
    """Lineage 10 over eight frames: 10 divides into 11 and 12 at position 3, 11 into 13 and 14 at 5, and 12 into 15 and 16,
    16 starting at 6 and 15 a frame later, at 7 (and listed after 16 in the links); lineage 20 as before."""
    tps = [f"t{i}" for i in range(8)]

    def cell(track, position, label, parent=None, root=10, generation=0):
        return {"fov": "1", "timepoint": tps[position], "nucleus_id": label, "prev_timepoint": None, "prev_nucleus_id": None,
                "track_id": track, "parent_track_id": parent, "root_track_id": root, "generation": generation,
                "track_edited": False}

    rows = [cell(10, p, 1) for p in range(3)]
    rows += [cell(11, p, 2, 10, generation=1) for p in (3, 4)] + [cell(12, p, 3, 10, generation=1) for p in (3, 4, 5)]
    rows += [cell(16, p, 7, 12, generation=2) for p in (6, 7)] + [cell(15, 7, 6, 12, generation=2)]
    rows += [cell(13, p, 4, 11, generation=2) for p in (5, 6, 7)] + [cell(14, 5, 5, 11, generation=2)]
    rows += [cell(20, p, 9, root=20) for p in (1, 2)]
    frame = pd.DataFrame(rows)
    frame["parent_track_id"] = frame["parent_track_id"].astype("Int64")
    return frame, tps


def test_the_rows_and_connectors_are_the_lineage_view_s_layout_of_each_lineage():
    """The band places each lineage by ``lineage_compute.layout_lineage``'s rule on plain dicts: held to the function itself,
    as an oracle, on a lineage of three generations whose daughters start at different times."""
    from review.features.tracking import lineage_compute

    links, tps = _deep_field()
    band = lc.band_layout(links, tps, {"1": (tps[0], tps[-1])})
    table = lc.track_rows(links, tps)
    for root, top, rows in band.lineages:
        oracle = lineage_compute.layout_lineage(table, root, float)
        assert rows == len(oracle.leaf_order)
        assert {t: band.branches[t].row - top for t in oracle.branches} == {t: y for t, (_a, _b, y) in oracle.branches.items()}
        assert {t: (band.branches[t].first, band.branches[t].last) for t in oracle.branches} == \
            {t: (int(a), int(b)) for t, (a, b, _y) in oracle.branches.items()}
        # the oracle joins a mother's last cell to each daughter's first; the band joins the edges between them
        drawn = {(x0, y0 - top, x1, y1 - top) for x0, y0, x1, y1 in band.connectors if top <= y0 < top + rows}
        expected = {(ax + 0.5, ay, (bx - 0.5) if bx != ax else ax + 0.5, by) for (ax, ay), (bx, by) in oracle.connectors}
        assert drawn == {c for c in expected if (c[0], c[1]) != (c[2], c[3])}
    assert [b.track for b in sorted(band.branches.values(), key=lambda b: b.row) if b.leaf] == [13, 14, 15, 16, 20]
    assert (2.5, 0.5, 2.5, 2.5) in band.connectors and (5.5, 2.0, 6.5, 2.0) in band.connectors     # 15 starts a frame late
