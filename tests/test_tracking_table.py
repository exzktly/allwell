"""Row J8: the Table view, its filters, and Share ▸ Save track table….

The pure tests run on ``collect.collect_wells``' own output for J13's tracked dataset (``wells=("A01",)``, field ``001``,
nine tracks, no gap unless stated). The page tests build through ``tests/_minimal_shell.py::build_page``, drive the
controls and the Share menu as a person does, and read back what reached the table widget and the file.

**A cycle is ``cycle_frames`` times the interval.** Row J8's own test line gives track 6's ``Cell cycle (h)`` as ``1.5``;
that is the last hour (3.5) minus the first (2.0), which row H4 says a duration is never made from ("a cell seen in N
consecutive frames counts as N intervals"). Track 6 is seen in four frames at 0.5 h, so the cell is ``2.0``, as
``tests/test_tracking_divisions.py`` already asserts for the same cycle.
"""

from __future__ import annotations

import csv
from dataclasses import replace

import pytest
from PySide6.QtCore import Qt

from tests._minimal_shell import build_page
from tests.fixtures.tracked_dataset import build_tracked_dataset

pytest.importorskip("tifffile")

COLUMN = "gfp_mean_intensity"
HEADER = ["Well", "Field", "Track", "Parent", "Lineage", "Gen.", "First (h)", "Last (h)", "Frames", "Start", "Fate",
          "Cell cycle (h)", "Speed (px/h)", "Net displacement (px)", "Path (px)", "Straightness"]
TRACK_6 = ["A01", "001", "6", "2", "2", "1", "2.0", "3.5", "4", "born", "divided", "2.0", "0.00", "0.0", "0.0", ""]
TRACK_5 = ["A01", "001", "5", "", "5", "0", "1.5", "1.5", "1", "appeared", "lost", "", "", "0.0", "0.0", ""]
STATUS = "9 tracks in 1 well · 1 is one frame long · Click a row to follow that cell"
BORN_STATUS = "4 of 9 tracks shown · 1 is one frame long · Click a row to follow that cell"


@pytest.fixture(autouse=False)
def clean_memo():
    from review.data import track_store

    track_store.clear_memo()
    yield track_store
    track_store.clear_memo()


def _page(qtbot, tmp_path, **kwargs):
    kwargs.setdefault("wells", ("A01",))
    kwargs.setdefault("fovs", ("001",))
    kwargs.setdefault("gap_fov", None)
    ds = build_tracked_dataset(tmp_path / "ds", **kwargs)
    return build_page(qtbot, "Tracking", ds.out_dir)[0]


def _collected(ctx, wells=("A01",)):
    from review.features.tracking import collect

    return collect.collect_wells(ctx, list(wells), COLUMN)


def _rows(data, **filters):
    from review.features.tracking import _units_page, table_compute

    return table_compute.table_rows(data, _units_page.page_units(data), **filters)


def _by_track(table, well="A01"):
    return {k[1]: row for k, row in zip(table.keys, table.rows) if k[0] == well}


# ── the rows ─────────────────────────────────────────────────────────────────────────────────────────────


def test_a_track_is_a_row_under_the_header_of_the_units_the_page_uses(qtbot, tmp_path, clean_memo):
    table = _rows(_collected(_page(qtbot, tmp_path)))
    assert table.header == HEADER
    assert len(table.rows) == 9 and table.keys == [("A01", t) for t in range(1, 10)]
    assert _by_track(table)[6] == TRACK_6
    assert (table.n_all, table.n_one_frame, table.n_wells, table.filtered) == (9, 1, 1, False)


def test_a_value_that_was_not_computed_is_an_empty_cell_and_never_a_zero(qtbot, tmp_path, clean_memo):
    row = _by_track(_rows(_collected(_page(qtbot, tmp_path))))[5]
    assert row == TRACK_5                      # the one-frame track: no parent, no cycle, no speed, no straightness
    assert row[3] == "" and row[11] == "" and row[12] == "" and row[15] == ""
    assert row[13:15] == ["0.0", "0.0"]        # a track that did not move has displacement and path 0: a measurement


def test_a_cycle_is_its_frames_times_the_interval_and_not_the_hours_between_its_first_and_last_cell(
        qtbot, tmp_path, clean_memo):
    row = _by_track(_rows(_collected(_page(qtbot, tmp_path))))[6]
    assert (row[6], row[7], row[11]) == ("2.0", "3.5", "2.0")           # 3.5 - 2.0 would be 1.5


def test_the_start_filter_keeps_the_born_tracks_and_the_fate_filter_the_divided_ones(qtbot, tmp_path, clean_memo):
    data = _collected(_page(qtbot, tmp_path))
    born = _rows(data, start="born")
    assert [k[1] for k in born.keys] == [6, 7, 8, 9] and born.filtered and born.n_all == 9
    assert [k[1] for k in _rows(data, fate="divided").keys] == [2, 6]
    assert [k[1] for k in _rows(data, start="born", fate="divided").keys] == [6]
    assert [k[1] for k in _rows(data, start="appeared", fate="divided").keys] == []
    assert [k[1] for k in _rows(data, fate="left_field").keys] == [3]


def test_the_search_matches_the_well_the_track_and_the_lineage_as_text_ignoring_case(qtbot, tmp_path, clean_memo):
    data = _collected(_page(qtbot, tmp_path))
    assert len(_rows(data, search="a01").rows) == 9
    assert len(_rows(data, search=" A01 ").rows) == 9                   # the spaces around the text are not part of it
    assert [k[1] for k in _rows(data, search="7").keys] == [7]
    assert [k[1] for k in _rows(data, search="2").keys] == [2, 6, 7, 8, 9]    # track 2, and lineage 2 of its cells
    assert _rows(data, search="zzz").rows == []


def test_a_track_with_an_excluded_cell_keeps_its_row_without_the_numbers_the_exclusion_spoils(
        qtbot, tmp_path, clean_memo):
    ctx = _page(qtbot, tmp_path)
    rows = ctx.state.dataset.cache["A01"]
    rows.loc[(rows["timepoint"] == "01h30m") & (rows["nucleus_id"] == 1), "Included"] = 0     # a cell of track 1
    rows.loc[(rows["timepoint"] == "01h30m") & (rows["nucleus_id"] == 9), "Included"] = 0     # all of track 5
    table = _rows(_collected(ctx))
    assert [k[1] for k in table.keys] == [1, 2, 3, 4, 6, 7, 8, 9]       # a track with no included cell is not listed
    assert (table.n_all, table.n_one_frame) == (8, 0)
    track_1 = _by_track(table)[1]
    assert track_1[8] == "12"                                           # still twelve frames long
    # 22.0 px of path are not shown, but the speed over the steps between included cells is Motility's: 2 px per
    # frame, 4.00 px/h
    assert (track_1[12], track_1[13], track_1[14], track_1[15]) == ("4.00", "", "", "")


def test_two_fields_and_a_gap_are_ordered_by_well_then_field_then_track_number(qtbot, tmp_path, clean_memo):
    ctx = _page(qtbot, tmp_path, wells=("A01", "B01"), fovs=("001", "002"), gap_fov="002")
    table = _rows(_collected(ctx, ("B01", "A01")))
    assert [(k[0], row[1], k[1]) for k, row in zip(table.keys, table.rows)] == (
        [("A01", "001", t) for t in range(1, 10)] + [("A01", "002", t) for t in range(10, 22)]
        + [("B01", "001", t) for t in range(1, 10)] + [("B01", "002", t) for t in range(10, 22)])
    assert (table.n_all, table.n_wells) == (42, 2)
    after_gap = _by_track(table)[17]
    assert (after_gap[1], after_gap[6], after_gap[9], after_gap[10]) == ("002", "3.5", "after gap", "present at end")
    assert _by_track(table)[10][10] == "before gap"
    assert len(_rows(_collected(ctx, ("A01", "B01")), start="after_gap").rows) == 6


def test_rows_are_ordered_by_well_field_and_track_whatever_order_the_tracks_were_read_in(qtbot, tmp_path, clean_memo):
    ctx = _page(qtbot, tmp_path, fovs=("001", "002"), gap_fov="002")
    data = _collected(ctx)
    wd = data["A01"]
    data["A01"] = replace(wd, table=wd.table.sample(frac=1, random_state=4).reset_index(drop=True))
    assert [(k[0], row[1], k[1]) for k, row in zip(*(lambda t: (t.keys, t.rows))(_rows(data)))] == (
        [("A01", "001", t) for t in range(1, 10)] + [("A01", "002", t) for t in range(10, 22)])


def test_no_interval_is_a_table_in_frames_and_a_pixel_size_one_in_micrometres(qtbot, tmp_path, clean_memo, monkeypatch):
    from review.domain import track_time

    metres = _by_track(_rows(_collected(_page(qtbot, tmp_path / "um", pixel_size_um=0.65))))
    assert (metres[1][12], metres[1][13], metres[1][14]) == ("2.60", "14.3", "14.3")      # 4.0 px/h * 0.65; 22 px * 0.65
    um = _rows(_collected(_page(qtbot, tmp_path / "um2", pixel_size_um=0.65)))
    assert um.header[12:15] == ["Speed (µm/h)", "Net displacement (µm)", "Path (µm)"]
    monkeypatch.setattr(track_time, "frame_interval", lambda *a, **k: None)
    table = _rows(_collected(_page(qtbot, tmp_path / "frames")))
    assert table.header[6:8] + table.header[11:15] == ["First (frame)", "Last (frame)", "Cell cycle (frames)",
                                                       "Speed (px/frame)", "Net displacement (px)", "Path (px)"]
    row = _by_track(table)[6]
    assert (row[6], row[7], row[11], row[12]) == ("4", "7", "4", "0.00")                    # indices and frames: whole
    assert _by_track(table)[1][12] == "2.00"                                               # 2 px per frame


def test_one_well_without_an_interval_puts_the_whole_table_in_frames(qtbot, tmp_path, clean_memo):
    from review.features.tracking import _units_page, units_compute

    ctx = _page(qtbot, tmp_path, wells=("A01", "B01"))
    data = _collected(ctx, ("A01", "B01"))
    data["B01"] = replace(data["B01"], units=units_compute.make_units(None, "", None), hours=None, interval=None)
    units = _units_page.page_units(data)
    assert [(u.time, u.hours_per_frame) for u in units.values()] == [("frame", None)] * 2
    table = _rows(data)
    assert table.header[6:8] == ["First (frame)", "Last (frame)"]
    track_1 = {k[0]: row for k, row in zip(table.keys, table.rows) if k[1] == 1}
    assert (track_1["A01"][12], track_1["B01"][12]) == ("2.00", "2.00")      # px per frame in both; not 4.00 in A01
    assert _by_track(table)[6][6:8] == ["4", "7"]                             # A01's frames, not its hours (2.0, 3.5)


def test_the_corrected_column_appears_only_when_a_track_holds_a_corrected_cell(qtbot, tmp_path, clean_memo):
    data = _collected(_page(qtbot, tmp_path))
    plain = _rows(data)
    assert plain.header == HEADER and all(len(r) == 16 for r in plain.rows)
    cells = data["A01"].cells
    cells.loc[cells["track_id"].isin([6, 7]), "track_edited"] = True
    table = _rows(data, start="appeared")                                    # the filter does not decide the column
    assert table.header == [*HEADER, "Corrected"]
    assert [r[16] for r in table.rows] == [""]
    full = _by_track(_rows(data))
    assert {t: r[16] for t, r in full.items()} == {1: "", 2: "", 3: "", 4: "", 5: "", 6: "yes", 7: "yes", 8: "",
                                                   9: ""}


def test_the_status_line_counts_tracks_wells_and_one_frame_tracks(qtbot, tmp_path, clean_memo):
    from review.features.tracking import table_compute

    ctx = _page(qtbot, tmp_path, wells=("A01", "B01"), fovs=("001", "002"), gap_fov="002")
    data = _collected(ctx, ("A01", "B01"))
    assert table_compute.status_text(_rows(data)) == (
        "42 tracks in 2 wells · 6 are one frame long · Click a row to follow that cell")
    assert table_compute.status_text(_rows(data, search="b01")) == (
        "21 of 42 tracks shown · 6 are one frame long · Click a row to follow that cell")
    one = _rows({"A01": _collected(_page(qtbot, tmp_path / "one"))["A01"]}, start="appeared")
    assert table_compute.status_text(one) == "1 of 9 tracks shown · 1 is one frame long · Click a row to follow that cell"


def test_a_saved_plot_cannot_put_a_filter_on_the_page_that_its_control_cannot_show():
    from review.features.tracking.state import TrackingState

    held = TrackingState.from_config({"table_start": "born", "table_fate": "lost", "table_search": "a1"})
    assert (held.table_start, held.table_fate, held.table_search) == ("born", "lost", "a1")
    other = TrackingState.from_config({"table_start": "sideways", "table_fate": 3, "table_search": 7})
    assert (other.table_start, other.table_fate, other.table_search) == ("", "", "")


# ── the page ─────────────────────────────────────────────────────────────────────────────────────────────


def _open_table(qtbot, ctx, *wells, **settings):
    """Select *wells* and open the Table view the way a person does: the view bar's last tab."""
    from review.data.metric_labels import METRIC_KEY_TO_LABEL
    from review.features.tracking import controller
    from review.features.tracking.state import VIEWS

    ctx.window.show()
    qtbot.waitExposed(ctx.window)
    st = ctx.state.feature_slice("tracking")
    st.channel, st.metric = "GFP", METRIC_KEY_TO_LABEL["mean_intensity"]
    for name, value in settings.items():
        setattr(st, name, value)
    wells = wells or ("A01",)
    ctx.state.selection.selected_wells = set(wells)
    controller.tr_on_selection_changed(ctx)
    qtbot.waitUntil(lambda: st.bridge is None and st.data is not None and set(wells) <= set(st.data), timeout=10000)
    ctx.widgets.get("_tr_view_bar").setCurrentIndex(VIEWS.index("table"))
    return st


def _table(ctx):
    return ctx.widgets.get("_tr_table")


def _texts(table, row):
    return [table.item(row, c).text() for c in range(table.columnCount())]


def _shown(table):
    return [_texts(table, r) for r in range(table.rowCount())]


def _type(qtbot, field, text: str) -> None:
    """Replace what *field* holds with *text* the way a person does: select it all and type."""
    field.selectAll()
    if text:
        qtbot.keyClicks(field, text)
    else:
        qtbot.keyClick(field, Qt.Key_Backspace)


def _status(ctx) -> str:
    return ctx.widgets.get("_tr_status").text()


def test_the_table_view_lists_the_nine_tracks_of_the_well_and_says_so(qtbot, tmp_path, clean_memo):
    ctx = _page(qtbot, tmp_path)
    _open_table(qtbot, ctx)
    table = _table(ctx)
    assert [table.horizontalHeaderItem(c).text() for c in range(table.columnCount())] == HEADER
    assert table.isVisible() and table.rowCount() == 9
    assert _shown(table)[5] == TRACK_6 and _shown(table)[4] == TRACK_5
    assert _status(ctx) == STATUS


def test_the_filters_are_controls_of_the_table_view_only_and_each_one_changes_the_rows(qtbot, tmp_path, clean_memo):
    ctx = _page(qtbot, tmp_path)
    st = _open_table(qtbot, ctx)
    start, fate = ctx.widgets.get("_tr_table_start_cb"), ctx.widgets.get("_tr_table_fate_cb")
    search = ctx.widgets.get("_tr_table_search")
    assert start.isVisible() and fate.isVisible() and search.isVisible()
    assert [start.itemText(i) for i in range(start.count())] == [
        "Any start", "First frame", "Born", "After gap", "Appeared"]
    assert [fate.itemText(i) for i in range(fate.count())] == [
        "Any fate", "Divided", "Present at end", "Before gap", "Left the field", "Lost"]
    assert search.placeholderText() == "Well, track or lineage…"
    start.setCurrentIndex(start.findData("born"))
    assert st.table_start == "born" and [r[2] for r in _shown(_table(ctx))] == ["6", "7", "8", "9"]
    assert _status(ctx) == BORN_STATUS
    fate.setCurrentIndex(fate.findData("divided"))
    assert [r[2] for r in _shown(_table(ctx))] == ["6"]
    start.setCurrentIndex(0)
    fate.setCurrentIndex(0)
    _type(qtbot, search, "7")
    assert st.table_search == "7" and [r[2] for r in _shown(_table(ctx))] == ["7"]
    assert _status(ctx) == "1 of 9 tracks shown · 1 is one frame long · Click a row to follow that cell"
    _type(qtbot, search, "")
    assert _status(ctx) == STATUS and _table(ctx).rowCount() == 9
    ctx.widgets.get("_tr_view_bar").setCurrentIndex(0)                      # Traces: no Table control is shown
    assert not (start.isVisible() or fate.isVisible() or search.isVisible())


def _share_action(ctx):
    from PySide6.QtWidgets import QToolButton

    button = next(b for b in ctx.window.findChildren(QToolButton) if b.property("bandRole") == "share")
    return next(a for a in button.menu().actions() if a.text() == "Save track table…")


def _saved(tmp_path, monkeypatch, ctx):
    """Press *Save track table…* with the shared dialog answering a path in *tmp_path*; the file's rows as csv reads it."""
    import review.core.csv_export as csv_export

    asked = []
    out = tmp_path / "tracks.csv"
    monkeypatch.setattr(csv_export, "ask_save_csv", lambda _ctx, title, name: asked.append(name) or str(out))
    _share_action(ctx).trigger()
    assert asked == ["tracks.csv"]
    with open(out, newline="") as fh:
        return list(csv.reader(fh))


def test_share_saves_the_table_as_the_view_lists_it_and_with_its_filters(qtbot, tmp_path, clean_memo, monkeypatch):
    ctx = _page(qtbot, tmp_path)
    _open_table(qtbot, ctx)
    written = _saved(tmp_path, monkeypatch, ctx)
    assert written[0] == HEADER and len(written) == 10
    assert written[6] == TRACK_6 and written[5] == TRACK_5
    start = ctx.widgets.get("_tr_table_start_cb")
    start.setCurrentIndex(start.findData("born"))
    born = _saved(tmp_path, monkeypatch, ctx)
    assert born[0] == HEADER and [r[2] for r in born[1:]] == ["6", "7", "8", "9"] and born[1] == TRACK_6
    assert "nan" not in (tmp_path / "tracks.csv").read_text().lower()
    ctx.widgets.get("_tr_view_bar").setCurrentIndex(0)                      # the action is on every view
    assert [r[2] for r in _saved(tmp_path, monkeypatch, ctx)[1:]] == ["6", "7", "8", "9"]


def test_share_says_so_and_opens_no_dialog_when_there_is_nothing_to_save(qtbot, tmp_path, clean_memo, monkeypatch):
    import review.core.csv_export as csv_export

    ctx = _page(qtbot, tmp_path)
    _open_table(qtbot, ctx)
    asked, said = [], []
    monkeypatch.setattr(csv_export, "ask_save_csv", lambda *a: asked.append(a) or "")
    monkeypatch.setattr(ctx.notify, "set_status", lambda text, *a, **k: said.append(text))
    _type(qtbot, ctx.widgets.get("_tr_table_search"), "zzz")
    assert _table(ctx).rowCount() == 0
    _share_action(ctx).trigger()
    assert asked == [] and said[-1] == "No track matches the Table's filters, so there is no track table to save."


def test_a_row_the_user_selects_focuses_its_track_once_and_a_focus_elsewhere_selects_its_row(
        qtbot, tmp_path, clean_memo, monkeypatch):
    from review.features.tracking import controller, table_view

    ctx = _page(qtbot, tmp_path)
    st = _open_table(qtbot, ctx)
    table = _table(ctx)
    calls = []
    real = controller.set_focus
    monkeypatch.setattr(controller, "set_focus", lambda *a, **k: calls.append(a[1:]) or real(*a, **k))
    row = next(r for r in range(table.rowCount()) if table.item(r, 2).text() == "7")
    table.selectRow(row)
    assert st.focus == ("A01", 7) and st.frame == "02h00m" and calls == [("A01", 7)]
    assert table_view.selected_key(table) == ("A01", 7)
    real(ctx, "A01", 8)                                                     # the focus moves elsewhere
    assert table_view.selected_key(table) == ("A01", 8) and calls == [("A01", 7)]
    controller.clear_focus(ctx)
    assert st.focus is None and table_view.selected_key(table) is None


def test_the_focus_set_in_another_view_is_selected_in_the_table_when_it_is_opened(qtbot, tmp_path, clean_memo):
    from review.features.tracking import controller, table_view
    from review.features.tracking.state import VIEWS

    ctx = _page(qtbot, tmp_path)
    _open_table(qtbot, ctx)
    ctx.widgets.get("_tr_view_bar").setCurrentIndex(0)
    controller.set_focus(ctx, "A01", 6, timepoint="03h00m")                 # a click on the track's third cell
    ctx.widgets.get("_tr_view_bar").setCurrentIndex(VIEWS.index("table"))
    assert table_view.selected_key(_table(ctx)) == ("A01", 6)
    assert ctx.state.feature_slice("tracking").frame == "03h00m"            # selecting its row did not move the frame


def test_a_number_column_sorts_as_numbers_with_the_empty_cells_last_and_the_sort_survives_a_filter(
        qtbot, tmp_path, clean_memo):
    from review.features.tracking import table_view

    ctx = _page(qtbot, tmp_path, copies={"A01": 2})                          # eighteen tracks: 9 and 10 sort apart
    st = _open_table(qtbot, ctx)
    table = _table(ctx)
    assert [r[2] for r in _shown(table)] == [str(t) for t in range(1, 19)]  # the order the rows are made in
    table.sortItems(2, Qt.DescendingOrder)
    assert [r[2] for r in _shown(table)] == [str(t) for t in range(18, 0, -1)]      # not 9, 8, ... 2, 18, 17, ...
    row = table.rowCount() - 1
    table.selectRow(row)                                                    # the visual row of track 1
    assert st.focus == ("A01", 1) and table_view.selected_key(table) == ("A01", 1)
    table.sortItems(11, Qt.AscendingOrder)                                  # Cell cycle (h): two cycles, the rest empty
    cycles = [r[11] for r in _shown(table)]
    assert cycles[:2] == ["2.0", "2.0"] and set(cycles[2:]) == {""}
    table.sortItems(2, Qt.DescendingOrder)
    _type(qtbot, ctx.widgets.get("_tr_table_search"), "2")                  # a filter that drops rows: the sort is kept
    kept = [int(r[2]) for r in _shown(table)]
    assert 1 < len(kept) < 18 and kept == sorted(kept, reverse=True)


def test_the_status_line_and_the_table_are_emptied_when_the_empty_state_takes_the_page(qtbot, tmp_path, clean_memo,
                                                                                       monkeypatch):
    import review.core.csv_export as csv_export
    from review.features.tracking import controller

    ctx = _page(qtbot, tmp_path, wells=("A01", "A02"), untracked=("A02",))
    _open_table(qtbot, ctx, "A01")
    assert _table(ctx).rowCount() == 9 and _status(ctx) == STATUS
    ctx.state.selection.selected_wells = {"A02"}
    controller.tr_on_selection_changed(ctx)
    qtbot.waitUntil(lambda: _status(ctx) == "" and _table(ctx).rowCount() == 0, timeout=10000)
    said = []
    monkeypatch.setattr(csv_export, "ask_save_csv", lambda *a: pytest.fail("a dialog was opened with nothing to save"))
    monkeypatch.setattr(ctx.notify, "set_status", lambda text, *a, **k: said.append(text))
    _share_action(ctx).trigger()
    assert said == ["There are no tracks to save: none of the selected wells has tracks that are read."]


def test_the_table_keeps_its_own_width_on_a_phone_and_scrolls_sideways_inside_itself(qtbot, tmp_path, clean_memo):
    from PySide6.QtWidgets import QWidget

    from review.features.tracking import table_view

    table = _table(_open_page_with_rows(qtbot, tmp_path))
    holder = QWidget()
    qtbot.addWidget(holder)
    table.setParent(holder)
    holder.resize(432, 600)
    table.resize(432, 600)
    holder.show()
    table.show()                                # a reparented widget is hidden until it is shown again
    qtbot.waitExposed(holder)
    assert table.minimumSizeHint().width() <= 432 and table_view.selected_key(table) is None
    assert sum(table.columnWidth(c) for c in range(table.columnCount())) > 432
    assert table.horizontalScrollBar().maximum() > 0 and table.width() == 432


def _open_page_with_rows(qtbot, tmp_path):
    ctx = _page(qtbot, tmp_path)
    _open_table(qtbot, ctx)
    return ctx


# ── what the first review round found no test for ───────────────────────────────────────────────────────


def test_each_well_is_converted_with_its_own_pixel_size_and_one_without_one_puts_every_well_in_pixels(
        qtbot, tmp_path, clean_memo):
    from review.features.tracking import units_compute

    ctx = _page(qtbot, tmp_path, wells=("A01", "B01"), pixel_size_um=0.65)
    data = _collected(ctx, ("A01", "B01"))
    data["B01"] = replace(data["B01"], units=replace(data["B01"].units, um_per_px=0.5))
    table = _rows(data)
    assert table.header[12:15] == ["Speed (µm/h)", "Net displacement (µm)", "Path (µm)"]
    track_1 = {k[0]: row for k, row in zip(table.keys, table.rows) if k[1] == 1}
    assert track_1["A01"][12:15] == ["2.60", "14.3", "14.3"]                 # 22 px at 0.65
    assert track_1["B01"][12:15] == ["2.00", "11.0", "11.0"]                 # 22 px at 0.5, not at A01's 0.65
    data["B01"] = replace(data["B01"], units=units_compute.make_units(None, "no size", data["B01"].interval))
    table = _rows(data)
    assert table.header[12:15] == ["Speed (px/h)", "Net displacement (px)", "Path (px)"]
    track_1 = {k[0]: row for k, row in zip(table.keys, table.rows) if k[1] == 1}
    assert (track_1["A01"][12:15], track_1["B01"][12:15]) == (["4.00", "22.0", "22.0"],) * 2


def test_a_cycle_is_counted_as_the_divisions_view_counts_it_whatever_cell_of_the_track_is_excluded(
        qtbot, tmp_path, clean_memo):
    ctx = _page(qtbot, tmp_path)
    rows = ctx.state.dataset.cache["A01"]
    rows.loc[(rows["timepoint"] == "03h00m") & (rows["nucleus_id"] == 3), "Included"] = 0     # a cell of track 6
    row = _by_track(_rows(_collected(ctx)))[6]
    assert (row[8], row[11]) == ("4", "2.0")                                 # still four frames, still a 2.0 h cycle
    assert row[12:16] == ["0.00", "", "", ""]                                # one counted step, of 0 px; the rest is spoiled


def test_a_time_is_the_wells_own_hour_when_the_recorded_times_are_uneven(qtbot, tmp_path, clean_memo):
    data = _collected(_page(qtbot, tmp_path))
    wd = data["A01"]
    data["A01"] = replace(wd, hours=tuple(i * 0.5 + (0.3 if i >= 4 else 0.0) for i in range(12)))
    row = _by_track(_rows(data))[6]
    assert (row[6], row[7], row[11]) == ("2.3", "3.8", "2.0")                # not 4 * 0.5 and 7 * 0.5; the cycle is frames


def test_a_corrected_track_shows_the_corrected_column_with_yes_in_the_table(qtbot, tmp_path, clean_memo):
    ctx = _page(qtbot, tmp_path)
    rows = ctx.state.dataset.cache["A01"]
    rows.loc[rows["track_id"] == 6, "track_edited"] = True
    _open_table(qtbot, ctx)
    table = _table(ctx)
    assert [table.horizontalHeaderItem(c).text() for c in range(table.columnCount())] == [*HEADER, "Corrected"]
    assert {r[2]: r[16] for r in _shown(table)} == {str(t): ("yes" if t == 6 else "") for t in range(1, 10)}


def test_the_focused_row_is_scrolled_to_when_the_table_has_more_rows_than_it_shows(qtbot, tmp_path, clean_memo):
    from review.features.tracking import controller, table_view

    ctx = _page(qtbot, tmp_path, copies={"A01": 10})                         # ninety tracks
    _open_table(qtbot, ctx)
    table = _table(ctx)
    qtbot.waitUntil(lambda: table.verticalScrollBar().maximum() > 0, timeout=5000)      # laid out, with rows to scroll
    assert table.rowCount() == 90
    assert table.verticalScrollBar().value() == 0
    controller.set_focus(ctx, "A01", 90)
    assert table_view.selected_key(table) == ("A01", 90) and table.verticalScrollBar().value() > 0


def test_the_speed_is_motilitys_for_every_track_including_those_with_an_excluded_cell(qtbot, tmp_path, clean_memo):
    from review.features.tracking import _units_page, motility_compute

    ctx = _page(qtbot, tmp_path)
    rows = ctx.state.dataset.cache["A01"]
    for token, nucleus in (("01h30m", 1), ("01h00m", 7), ("02h30m", 3)):              # a cell of tracks 1, 3 and 6
        rows.loc[(rows["timepoint"] == token) & (rows["nucleus_id"] == nucleus), "Included"] = 0
    data = _collected(ctx)
    table = _by_track(_rows(data))
    wd = data["A01"]
    speeds = motility_compute.display_speeds(motility_compute.track_speeds(wd, 0),
                                             _units_page.page_units(data)["A01"])[0]
    assert {t: row[12] for t, row in table.items()} == {t: (f"{speeds[t]:.2f}" if t in speeds.index else "")
                                                        for t in table}
    assert (table[1][12], table[3][12], table[5][12]) == ("4.00", "14.00", "")        # 2 and 7 px per frame, over 0.5 h
    spoiled = wd.table.set_index("track_id")["all_included"].astype(bool)
    assert [t for t in table if not spoiled[t]] == [1, 3, 6]


def test_the_table_motility_the_captions_and_the_boxes_agree_on_the_units_of_a_mixed_selection(
        qtbot, tmp_path, clean_memo):
    from review.features.tracking import _units_page, controller, controls, divisions_compute, motility_compute
    from review.features.tracking._table_page import plan_table
    from review.features.tracking import units_compute

    ctx = _page(qtbot, tmp_path, wells=("A01", "B01", "C01"), pixel_size_um=0.65)
    data = _collected(ctx, ("A01", "B01", "C01"))
    data["B01"] = replace(data["B01"], units=units_compute.make_units(0.65, "", None), hours=None, interval=None)
    data["C01"] = replace(data["C01"], units=units_compute.make_units(None, "no size", data["C01"].interval))
    st = ctx.state.feature_slice("tracking")

    def say(wells):
        """What the four say about *wells*: the table's speed header, Motility's, the captions' hours, the box's label."""
        chosen = {w: data[w] for w in wells}
        ctx.state.selection.selected_wells = set(wells)
        st.data = chosen
        header = plan_table(ctx, st).header[12]                              # the page's own plan, as the view draws it
        groups = [(w, [w]) for w in wells]
        hours = controller._hours_known(data, wells)
        motility = motility_compute.collect_motility(chosen, groups, min_steps=0, msd_min_steps=0, max_lag_steps=2,
                                                     in_hours=hours)
        return (header, motility.speed_label, divisions_compute.cycle_label(hours),
                controls._shortest_label(controls.TrackingStore(ctx)))

    # one well without an interval and one without a pixel size: frames and pixels everywhere
    assert say(["A01", "B01", "C01"]) == ("Speed (px/frame)", "Speed (px/frame)", "Cell cycle (frames)",
                                          "Shortest track (frames)")
    # a pixel size missing only: hours stay, lengths go to pixels
    assert say(["A01", "C01"]) == ("Speed (px/h)", "Speed (px/h)", "Cell cycle (h)", "Shortest track (h)")
    # an interval missing only: lengths stay in micrometres, times go to frames
    assert say(["A01", "B01"]) == ("Speed (µm/frame)", "Speed (µm/frame)", "Cell cycle (frames)",
                                   "Shortest track (frames)")
    assert say(["A01"]) == ("Speed (µm/h)", "Speed (µm/h)", "Cell cycle (h)", "Shortest track (h)")
    assert _units_page.hours_known([data["A01"], data["B01"]]) is False and _units_page.um_known([data["A01"]]) is True
