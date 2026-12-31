"""Rows U30 to U32: what the cell inspector says, on hand-built rows and links (no window, no files).

The links are the small field of the editor tests' script, written out by hand: cell 1 lives frames 0 to 3; cell 2 lives 0 to 1
and divides at frame 2 into 3 and 4; track ids are the segments (1, 2, 3, 4). Every expectation is typed here, never read back
from the module under test.
"""

from __future__ import annotations

import math

import pandas as pd
import pytest

from review.features.tracking import editor_tools_compute as tc
from review.features.tracking import inspector_compute as ic
from review.features.tracking import link_state_compute as states
from review.features.tracking import problem_search_compute as psc

NAN = math.nan
TPS = ["t0", "t1", "t2", "t3"]
FOV = "001"


def _links() -> pd.DataFrame:
    rows = [
        # fov, timepoint, id, prev_timepoint, prev_id, track
        (FOV, "t0", 1, None, None, 1), (FOV, "t1", 1, "t0", 1, 1), (FOV, "t2", 1, "t1", 1, 1), (FOV, "t3", 1, "t2", 1, 1),
        (FOV, "t0", 2, None, None, 2), (FOV, "t1", 2, "t0", 2, 2),
        (FOV, "t2", 3, "t1", 2, 3), (FOV, "t3", 3, "t2", 3, 3),
        (FOV, "t2", 4, "t1", 2, 4), (FOV, "t3", 4, "t2", 4, 4),
    ]
    frame = pd.DataFrame(rows, columns=["fov", "timepoint", "nucleus_id", "prev_timepoint", "prev_nucleus_id", "track_id"])
    frame["track_edited"] = False
    return frame


def _entry(kind: str, words: str, *ops: dict) -> tc.Entry:
    return tc.Entry(kind, tuple(ops), words)


# ── numbers ─────────────────────────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("column, value, shown", [
    ("area_px", 212.0, "212"), ("area_px", 0.0, "0"), ("qc_region_area", 300.4, "300"), ("gfp_total_intensity", 8734.6, "8735"),
    ("gfp_smfish_count", 7.0, "7"), ("gfp_mean_intensity", 41.23, "41.2"), ("gfp_mean_intensity", 1504.0, "1504.0"),
    ("shape_centroid_row", 10.974729, "11.0"), ("shape_centroid_col", 430.046931, "430.0"), ("shape_perimeter", 7.0, "7.0"),
    ("shape_circularity", 0.9412, "0.941"), ("shape_solidity", 0.94, "0.940"), ("shape_orientation", -1.2, "-1.200"),
    ("qc_edge_focus", 1.8, "1.800"), ("gfp_std_intensity", 0.05, "0.1"),
])
def test_a_measurement_is_shown_to_the_decimals_of_its_column_whatever_the_number(column, value, shown):
    """Row U76: one format per value. The HeLa field's cell 1 read ``Shape centroid row 11`` beside ``col 430.0``: a whole
    number was shown whole and a fraction to a tenth, so the same kind of value took two formats."""
    assert ic.format_number(value, ic.decimals_for(column)) == shown


def test_the_two_centroids_of_a_real_cell_read_in_one_format():
    shown, _ = ic.measures_of({"shape_centroid_row": 10.974729, "shape_centroid_col": 430.046931})
    assert [(m.name, m.value) for m in shown] == [("Shape centroid row", "11.0"), ("Shape centroid col", "430.0")]


@pytest.mark.parametrize("value", [None, "", "  ", "abc", NAN, math.inf])
def test_a_value_with_no_number_is_not_a_number(value):
    assert ic.as_number(value) is None


# ── the measurement lines ───────────────────────────────────────────────────────────────────────────────────

ROW = {
    "filename": "a.tif", "well": "A01", "nucleus_id": 3, "area_px": 212.0,
    "gfp_mean_intensity": 41.2, "gfp_total_intensity": 8734.4, "gfp_max_intensity": 90.0, "gfp_min_intensity": 3.0,
    "gfp_std_intensity": NAN, "dapi_mean_intensity": 50.0, "dapi_total_intensity": 10600.0,
    "shape_solidity": 0.94, "shape_circularity": 0.8, "shape_centroid_row": 20.5,
    "qc_region_area": 300.0, "qc_touches_border": 1, "qc_edge_focus": 1.8, "rna_smfish_count": NAN,
    "gfp_smfish_count": 7.0,
}


def test_measurements_are_listed_in_the_order_the_inspector_shows_them_with_exact_values():
    shown, folded = ic.measures_of(ROW)
    assert [(m.name, m.value) for m in shown] == [
        ("Area (px)", "212"), ("GFP mean intensity", "41.2"), ("GFP total intensity", "8734"),
        ("DAPI mean intensity", "50.0"), ("DAPI total intensity", "10600"), ("Solidity", "0.940"),
        ("Shape circularity", "0.800"), ("Shape centroid row", "20.5"), ("Region area (px)", "300"),
        ("Touches border", "yes"), ("Edge focus", "1.800"), ("RNA smFISH count", "not measured"), ("GFP smFISH count", "7"),
    ]
    assert [(m.name, m.value) for m in folded] == [
        ("GFP max intensity", "90.0"), ("GFP min intensity", "3.0"), ("GFP std intensity", "not measured")]


def test_a_value_with_no_number_reads_not_measured_never_zero_and_carries_the_projectors_reason():
    row = {"area_px": NAN, "gfp_mean_intensity": NAN, "qc_region_area": NAN, "qc_touches_border": NAN}
    shown, _ = ic.measures_of(row, {"*": "the raw archive is not on this machine", "qc_region_area": "the frame could not be re-measured"})
    assert [(m.name, m.value, m.reason) for m in shown] == [
        ("Area (px)", "not measured", "the raw archive is not on this machine"),
        ("GFP mean intensity", "not measured", "the raw archive is not on this machine"),
        ("Region area (px)", "not measured", "the frame could not be re-measured"),
        ("Touches border", "not measured", "the raw archive is not on this machine"),
    ]


def test_a_measured_zero_is_zero_and_a_flag_of_zero_is_no():
    shown, _ = ic.measures_of({"area_px": 0.0, "qc_touches_border": 0, "gfp_mean_intensity": 0.0})
    assert [(m.name, m.value) for m in shown] == [("Area (px)", "0"), ("GFP mean intensity", "0.0"), ("Touches border", "no")]


def test_a_column_the_row_does_not_have_is_not_listed_and_no_row_lists_nothing():
    shown, folded = ic.measures_of({"area_px": 25.0})
    assert [m.name for m in shown] == ["Area (px)"] and folded == ()
    assert ic.measures_of(None) == ((), ()) and ic.measures_of({}) == ((), ())


def test_a_plain_solidity_column_is_solidity_too_and_is_listed_once():
    shown, _ = ic.measures_of({"solidity": 0.88, "shape_solidity": 0.9})
    assert [(m.name, m.value) for m in shown] == [("Solidity", "0.900")]      # shape_solidity wins, the other is not listed twice


# ── which layers exclude a cell ─────────────────────────────────────────────────────────────────────────────


def test_each_verdict_column_that_is_zero_names_its_layer_and_a_missing_or_unreadable_one_keeps_the_cell():
    row = {"Included": 1, "QC_Pass": 0, "Crop_Pass": 1, "MaskEdit_Pass": 0, "NW_Focus_Pass": 0, "Gate_Pass": NAN, "Field_Pass": "x"}
    assert ic.excluded_by(row) == ("MaskEdit", "QC", "NW Focus")
    assert ic.excluded_by({"Included": 0}) == ("Cell gating",)
    assert ic.excluded_by({}) == () and ic.excluded_by(None) == ()


# ── the edits that touched a cell ───────────────────────────────────────────────────────────────────────────


def _mask_op(kind, tp, **keys):
    return {"id": f"m-{kind}-{tp}", "op": kind, "fov": "1", "timepoint": tp, **keys}


def _track_op(kind, **cells):
    return {"id": f"t-{kind}", "op": kind, **cells}


def test_an_operation_names_the_cells_it_changes_in_the_fields_normalised_spelling():
    assert ic.op_cells(_mask_op("redraw", "t1", label=3, polygon=[])) == {("1", "t1", 3)}
    assert ic.op_cells(_mask_op("merge", "t1", labels=[3, 4], into=3)) == {("1", "t1", 3), ("1", "t1", 4)}
    assert ic.op_cells(_track_op("link", parent=["001", "t0", 2], child=["001", "t1", 3])) == {("1", "t0", 2), ("1", "t1", 3)}
    assert ic.op_cells(_track_op("cut", cell=["1", "t2", 4])) == {("1", "t2", 4)}
    assert ic.op_cells(_track_op("delete", cell=["001", "t2", 4])) == {("1", "t2", 4)}


def test_the_edits_to_a_cell_are_the_saved_entries_with_an_operation_that_names_it_keyed_by_their_first_operation():
    redraw = _entry("mask", "Redrew cell 3.", _mask_op("redraw", "t2", label=3, polygon=[]))
    override = _entry("track", "Linked cell 1 to its daughter 3.", _track_op("cut", cell=["001", "t2", 3]),
                      _track_op("link", parent=["001", "t1", 1], child=["001", "t2", 3]))
    other = _entry("mask", "Erased cell 4.", _mask_op("delete", "t2", label=4))
    elsewhere = _entry("mask", "Redrew cell 3 at t3.", _mask_op("redraw", "t3", label=3, polygon=[]))
    got = ic.edits_to([redraw, override, other, elsewhere], "001", "t2", 3)
    assert got == (ic.EditLine("m-redraw-t2", "Redrew cell 3."), ic.EditLine("t-cut", "Linked cell 1 to its daughter 3."))
    assert ic.edits_to([redraw, override, other, elsewhere], "001", "t1", 1) == (ic.EditLine("t-cut", "Linked cell 1 to its daughter 3."),)
    assert ic.edits_to([], "001", "t2", 3) == ()


def test_history_finds_an_entry_by_its_key_and_withdraws_it_wherever_it_is():
    a, b, c = (_entry("mask", w, _mask_op("delete", t, label=n)) for w, t, n in (("a", "t0", 1), ("b", "t1", 2), ("c", "t2", 3)))
    history = tc.History()
    for entry in (a, b, c):
        history.saved(entry)
    assert history.entry("m-delete-t1") is b and history.entry("nothing") is None
    assert history.withdraw(b) and history.done == [a, c] and history.undone == [b]
    assert not history.withdraw(b)                                           # no longer among the saved
    assert history.redo() is b and history.done == [a, c, b]                 # Redo writes it again, last


# ── the lineage ─────────────────────────────────────────────────────────────────────────────────────────────


def test_the_first_and_last_cell_of_a_track_are_chips_that_name_those_cells():
    start, end = ic.track_ends(_links(), FOV, 3, TPS)
    assert (start, end) == (ic.Chip("Starts t2", "t2", 3), ic.Chip("Ends t3", "t3", 3))
    start, end = ic.track_ends(_links(), FOV, 1, TPS)
    assert (start.timepoint, start.label, end.timepoint, end.label) == ("t0", 1, "t3", 1)
    assert ic.track_ends(_links(), FOV, None, TPS) == (None, None) and ic.track_ends(None, FOV, 1, TPS) == (None, None)


def _cell(label, tp, rows=None, entries=(), **kw):
    links = _links()
    from review.features.tracking import overlay_compute

    tracks = overlay_compute.track_ids(links, FOV)
    table = states.states_by_cell(links, {FOV: ("t0", "t3")})
    return ic.build_cell(label, tp, TPS, FOV, links, table[(FOV, tp, label)], tracks, rows, entries, **kw)


def test_a_cell_says_its_identity_its_parent_and_daughters_as_chips_and_its_track():
    cell = _cell(2, "t1")
    assert (cell.title, cell.subtitle, cell.state_word) == ("Cell 2", "track 2 · t1 (frame 2 of 4)", "Division")
    assert cell.parent == ic.Chip("2 @ t0", "t0", 2)
    assert cell.daughters == (ic.Chip("3 @ t2", "t2", 3), ic.Chip("4 @ t2", "t2", 4))
    assert (cell.track_start, cell.track_end) == (ic.Chip("Starts t0", "t0", 2), ic.Chip("Ends t1", "t1", 2))


def test_a_cell_with_no_parent_has_no_parent_chip_and_a_cell_in_no_track_says_so():
    cell = _cell(1, "t0")
    assert cell.parent is None and cell.daughters == (ic.Chip("1 @ t1", "t1", 1),)
    links = _links()
    lone = ic.build_cell(9, "t1", TPS, FOV, links, states.BOTH, {}, None, ())
    assert (lone.track_id, lone.parent, lone.daughters, lone.track_start, lone.track_end) == (None, None, (), None, None)
    assert lone.subtitle == "no track · t1 (frame 2 of 4)"


@pytest.mark.parametrize("label, tp, before, after", [
    (1, "t1", "Previous frame", "Next frame"),     # mid-track
    (2, "t1", "Previous frame", "Daughters"),      # the frame before the division
    (3, "t2", "Parent", "Next frame"),             # the first frame after it
    (9, "t1", "Previous frame", "Next frame"),     # linked to nothing
])
def test_a_link_is_named_for_what_it_is_a_frame_of_the_same_track_or_a_division(label, tp, before, after):
    cell = ic.build_cell(label, tp, TPS, FOV, _links(), states.BOTH, {}, None, ())
    assert (cell.parent_name, cell.daughters_name) == (before, after)


def test_a_link_across_a_gap_does_not_call_the_linked_frame_the_next_or_the_previous_one():
    links = _links()
    links = links[~((links["timepoint"] == "t2") & (links["nucleus_id"] == 1))].copy()      # track 1 skips t2
    links.loc[(links["timepoint"] == "t3") & (links["nucleus_id"] == 1), "prev_timepoint"] = "t1"
    before = ic.build_cell(1, "t1", TPS, FOV, links, states.BOTH, {}, None, ())
    after = ic.build_cell(1, "t3", TPS, FOV, links, states.BOTH, {}, None, ())
    assert (before.daughters_name, before.daughters) == ("Later frame", (ic.Chip("1 @ t3", "t3", 1),))
    assert (after.parent_name, after.parent) == ("Earlier frame", ic.Chip("1 @ t1", "t1", 1))


def test_one_frame_on_is_the_next_in_acquisition_order_whatever_the_times_are_apart_or_sort_like():
    times = ["1h", "5h", "24h"]                                   # unevenly spaced, and as text "24h" sorts before "5h"
    links = pd.DataFrame([(FOV, "1h", 1, None, None, 1), (FOV, "5h", 1, "1h", 1, 1), (FOV, "24h", 1, "5h", 1, 1)],
                         columns=["fov", "timepoint", "nucleus_id", "prev_timepoint", "prev_nucleus_id", "track_id"])
    links["track_edited"] = False
    cell = ic.build_cell(1, "5h", times, FOV, links, states.NEITHER, {}, None, ())
    assert (cell.parent_name, cell.daughters_name) == ("Previous frame", "Next frame")
    assert ic.track_ends(links, FOV, 1, times) == (ic.Chip("Starts 1h", "1h", 1), ic.Chip("Ends 24h", "24h", 1))


def test_a_cell_whose_rows_are_still_being_read_says_so_and_shows_what_it_already_knows():
    cell = _cell(3, "t2", rows=None)
    assert cell.reading and cell.measures == () and cell.notes == (ic.READING,) and cell.parent == ic.Chip("2 @ t1", "t1", 2)


def test_a_cell_with_no_row_says_the_table_has_none_and_one_whose_read_failed_says_why():
    assert _cell(3, "t2", rows=ic.FrameRows(FOV, "t2")).notes == (ic.NO_ROW,)
    failed = ic.FrameRows(FOV, "t2", error="disk gone")
    assert _cell(3, "t2", rows=failed).notes == ("The measurements could not be read: disk gone",)


def test_a_cell_carries_its_effective_row_status_exclusions_edits_and_the_reasons_for_missing_values():
    row = {"area_px": 36.0, "gfp_mean_intensity": NAN, "gfp_total_intensity": 900.0, "QC_Pass": 0}
    rows = ic.FrameRows(FOV, "t2", rows={3: row}, reshaped=frozenset({3}), untracked=frozenset({3}),
                        reasons={3: {"gfp_mean_intensity": "no raw frame for this timepoint"}})
    edit = _entry("mask", "Redrew cell 3.", _mask_op("redraw", "t2", label=3, polygon=[]))
    cell = _cell(3, "t2", rows=rows, entries=[edit])
    assert [(m.name, m.value, m.reason) for m in cell.measures] == [
        ("Area (px)", "36", ""), ("GFP mean intensity", "not measured", "no raw frame for this timepoint"),
        ("GFP total intensity", "900", "")]
    assert cell.status == (ic.RESHAPED, "Removed from the tracks") and cell.excluded_by == ("QC",)
    assert cell.edits == (ic.EditLine("m-redraw-t2", "Redrew cell 3."),)
    assert cell.notes == ("no raw frame for this timepoint",) and not cell.reading


def test_a_created_cell_is_created_not_reshaped_and_a_track_edit_marks_its_track():
    rows = ic.FrameRows(FOV, "t2", rows={3: {"area_px": 25.0}}, created=frozenset({3}), reshaped=frozenset({3}))
    links = _links()
    links.loc[links["track_id"] == 3, "track_edited"] = True
    from review.features.tracking import overlay_compute

    cell = ic.build_cell(3, "t2", TPS, FOV, links, states.NEITHER, overlay_compute.track_ids(links, FOV), rows, ())
    assert cell.status == (ic.CREATED, ic.TRACK_EDITED)


def test_the_copy_text_is_the_header_then_one_line_per_measurement_including_the_folded_ones():
    rows = ic.FrameRows(FOV, "t2", rows={3: {"area_px": 36.0, "gfp_mean_intensity": 41.2, "gfp_max_intensity": 90.0}})
    assert _cell(3, "t2", rows=rows).copy_text() == (
        "Cell 3 · track 3 · t2 (frame 3 of 4) · Division\nArea (px)\t36\nGFP mean intensity\t41.2\nGFP max intensity\t90.0")


# ── the frame ───────────────────────────────────────────────────────────────────────────────────────────────


def test_the_summary_counts_the_cells_by_link_state_in_the_legends_order_with_the_cells_each_count_cycles_through():
    cell_states = {1: states.NEITHER, 2: states.NO_DAUGHTER, 3: states.NO_PARENT, 4: states.NEITHER, 5: states.NO_DAUGHTER}
    summary = ic.build_summary("t1", TPS, cell_states, [7, 6], {}, 0)
    assert [(c.word, c.count, c.labels) for c in summary.counts] == [
        ("Linked", 2, (1, 4)), ("No parent", 1, (3,)), ("No daughter", 2, (2, 5)), ("No parent, no daughter", 0, ()), ("In a division", 0, ())]
    assert (summary.frame, summary.frames, summary.cells, summary.lost) == (2, 4, 5, (6, 7))
    assert sum(c.count for c in summary.counts) == summary.cells


def test_the_summarys_problems_are_those_at_or_after_the_frame_shown_and_edits_and_save_state_are_worded():
    problems = {psc.NO_PARENT: [(0, 1), (2, 5), (3, 6)], psc.NO_DAUGHTER: [(1, 2)], psc.DIVISION: []}
    summary = ic.build_summary("t2", TPS, {1: states.NEITHER}, [], problems, 2)
    assert [(p.kind, p.word, p.count) for p in summary.problems] == [
        (psc.NO_PARENT, "Cells with no parent", 2), (psc.NO_DAUGHTER, "Cells with no daughter", 0), (psc.DIVISION, "Divisions ahead", 0)]
    assert summary.saved == "2 edits this session, all saved."
    assert ic.saved_words(1, True) == "1 edit this session, all saved. Measuring the edited cells…"
    assert ic.saved_words(0, True) == ic.NO_EDITS


def test_the_summary_names_the_frame_its_lost_cells_are_in_and_the_keys_extra_entries():
    summary = ic.build_summary("t2", TPS, {1: states.NEITHER}, [7, 3], {}, 0, by_track=True, peeking=True)
    assert summary.lost == (3, 7) and summary.lost_timepoint == TPS[TPS.index("t2") - 1]
    assert [e.word for e in summary.extras] == ["Color is the track", "Previous frame (P held)", "Lost from the previous frame"]
    first = ic.build_summary(TPS[0], TPS, {}, [], {}, 0)
    assert first.lost_timepoint is None and first.extras == ()
    assert ic.section_summaries(summary) == {"Cells by link state": "1 cell", f"Lost after {summary.lost_timepoint}": "2 cells",
                                             "Problems ahead": "0", "Edits": "none"}


def test_a_summary_with_no_frame_on_show_has_no_position():
    summary = ic.build_summary(None, [], {}, [], {}, 0)
    assert (summary.timepoint, summary.frame, summary.frames, summary.cells) == (None, 0, 0, 0)


# ── two cells ───────────────────────────────────────────────────────────────────────────────────────────────


def _pair(mode, labels, rows=None, merged=0):
    links = _links()
    from review.features.tracking import overlay_compute

    table = states.states_by_cell(links, {FOV: ("t0", "t3")})
    return ic.build_pair(mode, "t2", FOV, labels, links, {n: table[(FOV, "t2", n)] for n in labels},
                         overlay_compute.track_ids(links, FOV), rows, merged)


def test_a_swap_shows_each_cells_parent_now_and_the_other_cells_parent_after():
    links = _links()
    links.loc[(links["timepoint"] == "t2") & (links["nucleus_id"] == 3), ["prev_timepoint", "prev_nucleus_id"]] = ["t1", 1]
    from review.features.tracking import overlay_compute

    rows = ic.FrameRows(FOV, "t2", rows={3: {"area_px": 25.0}, 4: {"area_px": NAN}})
    pair = ic.build_pair(tc.SWAP, "t2", FOV, [3, 4], links, {3: states.NEITHER, 4: states.NEITHER},
                         overlay_compute.track_ids(links, FOV), rows, 0)
    assert [(c.label, c.track_id, c.area, c.parent_now, c.parent_after) for c in pair.columns] == [
        (3, 3, "25", "1 @ t1", "2 @ t1"), (4, 4, "not measured", "2 @ t1", "1 @ t1")]
    assert pair.merged_area == "" and "Cell 3 would take cell 2 at t1 as its parent" in pair.sentence


def test_a_swap_of_two_cells_that_share_a_parent_is_refused_in_words_and_exchanges_nothing():
    pair = _pair(tc.SWAP, [3, 4])
    assert pair.sentence.startswith("Not swapped: cells 3 and 4 are both daughters of cell 2 at t1")
    assert [c.parent_after for c in pair.columns] == ["2 @ t1", "2 @ t1"]


def test_a_merge_shows_both_areas_and_the_merged_area_which_is_the_pixels_of_the_cells_together():
    rows = ic.FrameRows(FOV, "t2", rows={3: {"area_px": 25.0}, 4: {"area_px": 31.0}})
    pair = _pair(tc.MERGE, [3, 4], rows, merged=56)
    assert [(c.label, c.area, c.parent_after) for c in pair.columns] == [(3, "25", ""), (4, "31", "")]
    assert pair.merged_area == "56"
    assert pair.sentence == "Merging makes cells 3 and 4 one cell, 3, of 56\u00a0px, with no parent and no daughter."
    three = _pair(tc.MERGE, [3, 4, 1], rows, merged=90)
    assert three.sentence.startswith("Merging makes cells 3, 4 and 1 one cell, 3, of 90\u00a0px")
    assert [c.area for c in three.columns] == ["25", "31", "not measured"]
