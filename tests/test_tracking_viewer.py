"""Row K1: the track viewer, built and driven through the page's own calls (and, for the loading rules it shares with row
K4, through a stand-in for the worker thread).

Page tests build through ``tests/_minimal_shell.py::build_page`` on J13's tracked dataset with its images, set
``ctx.state.dataset.in_dir`` by hand (the minimal shell leaves it ``None``) and focus a track with the page's own
``controller.set_focus``, which builds the viewer, so the builder the app calls is the one under test. The numbers are the
fixture's script: track 6 is nucleus 3 at timepoint indices 4 to 7 (``02h00m`` to ``03h30m``), a 5 x 5 square at
``(20, 12)``; the raw image of index ``i`` holds a nucleus at ``1000 + 100 * i`` over a background of 100, so the pixel at
the centre of a frame names the timepoint it was cut from. Track 1 is nucleus 1, which moves two pixels a step.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QWidget

from tests._minimal_shell import build_page
from tests.fixtures.tracked_dataset import build_tracked_dataset

pytest.importorskip("tifffile")

from tests._brightness_typing import type_box, type_range  # noqa: E402


@pytest.fixture(autouse=True)
def clean_memo():
    from review.data import track_store

    track_store.clear_memo()
    yield
    track_store.clear_memo()


def _write_ops(ds, ops, well="A01"):
    """Append *ops* to the well's corrections file, each with the checksums of the frames it names (``frames_of``)."""
    from pipeline import track_tables as tt
    from review.persistence.track_edits import append_ops
    from tests.fixtures.tracked_dataset import SCHEMA, SEPARATOR

    sums = tt.frame_checksums(ds.out_dir / f"{well}_out.zip", schema=SCHEMA, sep=SEPARATOR)
    append_ops(ds.out_dir, well, [
        {**{k: v for k, v in op.items() if k != "frames_of"}, "frames": {tp: sums[(fov, tp)] for fov, tp in op["frames_of"]}}
        for op in ops])


def write_recoverable_settings(out_dir) -> None:
    """Record in ``pipeline_info.json`` how the run measured (nothing corrected: no top-hat, background ``none``, no focus
    metric), as the pipeline does, so that the re-measurer can recover the settings and the editor's mask tools are enabled
    (decision D11). The fixture's own sidecar has no ``execution_options``, which is the refused case."""
    from pipeline.cli_args import build_parser
    from pipeline.zstack_volume import resolve_background_radius

    args = build_parser().parse_args([
        "--input_dir", "x", "--output_dir", "y", "--nuclear_token", "DAPI", "--fluor_tokens", "GFP",
        "--no_tophat_nir", "--no_tophat_fluor", "--background", "none", "--no_focus_metric"])
    resolve_background_radius(args, args.input_dir)   # a real sidecar states the radii the run settled, never a blank
    path = Path(out_dir) / "pipeline_info.json"
    info = json.loads(path.read_text())
    info["fluor_tokens"] = ["GFP"]
    info["execution_options"] = json.loads(json.dumps(vars(args), default=str))
    path.write_text(json.dumps(info))


def _open(qtbot, tmp_path, *, wells=("A01",), shown=None, in_dir=True, ops=None, settings=True, **kwargs):
    """``(ctx, state, dataset)``: the page built on a dataset with images, GFP chosen, *shown* (else the first well) selected
    and collected."""
    from review.data.metric_labels import METRIC_KEY_TO_LABEL
    from review.features.tracking import controller

    kwargs.setdefault("fovs", ("001",))
    kwargs.setdefault("gap_fov", None)
    kwargs.setdefault("copies", {})
    ds = build_tracked_dataset(tmp_path / "ds", wells=wells, with_images=True, **kwargs)
    if ops:
        _write_ops(ds, ops)
    if settings:
        write_recoverable_settings(ds.out_dir)
    ctx = build_page(qtbot, "Tracking", ds.out_dir)[0]
    ctx.window.show()
    qtbot.waitExposed(ctx.window)
    if in_dir:
        ctx.state.dataset.in_dir = ds.in_dir
    st = ctx.state.feature_slice("tracking")
    st.channel, st.metric, st.min_steps = "GFP", METRIC_KEY_TO_LABEL["mean_intensity"], 0
    chosen = tuple(shown or wells[:1])
    ctx.state.selection.selected_wells = set(chosen)
    controller.tr_on_selection_changed(ctx)
    qtbot.waitUntil(lambda: st.bridge is None and st.data is not None and set(chosen) <= set(st.data), timeout=10000)
    return ctx, st, ds


def _focus(qtbot, ctx, well, track_id, *, frames, timepoint=None):
    """Focus a track and wait for the viewer to have read *frames* of its frames."""
    from review.features.tracking import controller

    controller.set_focus(ctx, well, track_id, timepoint=timepoint)
    viewer = ctx.widgets.get("_tr_viewer")
    qtbot.waitUntil(lambda: viewer.loaded_count() == frames, timeout=10000)
    return viewer


@pytest.fixture
def composed(monkeypatch):
    """Every call of ``viewer_view._paint``, the one place a frame (of the track on show or of a relative's card) becomes
    pixels, from now on, as ``(frame, crop, window, frames loaded then)``. ``composed.of(viewer)`` keeps the calls that
    drew a frame of that viewer's own track."""
    from review.features.tracking import viewer_view

    class Calls(list):
        viewer = None

        def watch(self, viewer) -> None:
            self.viewer = viewer

        def of(self, viewer) -> list:
            frames = [f for f in viewer._frames if f is not None]
            return [c for c in self if c[0] in frames]

    calls = Calls()
    real = viewer_view._paint

    def spy(frame, crop, mask_crop, window, *state):
        viewer = calls.viewer
        calls.append((frame, crop, window, None if viewer is None else viewer.loaded_count()))
        return real(frame, crop, mask_crop, window, *state)

    monkeypatch.setattr(viewer_view, "_paint", spy)
    return calls


# ── what is drawn ───────────────────────────────────────────────────────────────────────────────────────────


def test_the_frame_on_show_is_one_centred_window_and_stepping_moves_it_to_the_next_frame(qtbot, tmp_path, composed):
    ctx, _st, _ds = _open(qtbot, tmp_path)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    on_show = [c for c in composed.of(viewer) if c[0].timepoint == "02h00m"]
    assert on_show and all(c[1].shape == (49, 49) and c[1][24, 24] == 1400 for c in on_show)
    composed.clear()
    viewer.set_position(2)
    first = composed.of(viewer)[0]
    assert (first[0].timepoint, first[1].shape, first[1][24, 24]) == ("03h00m", (49, 49), 1600)


def test_every_frame_is_drawn_with_the_one_range_of_the_track_once_the_last_has_landed(qtbot, tmp_path, composed,
                                                                                       monkeypatch):
    from review.features.tracking import viewer_view

    monkeypatch.setattr(viewer_view, "LOAD_BATCH", 2)                       # two batches: a range so far, then the final
    ctx, _st, _ds = _open(qtbot, tmp_path)
    from review.features.tracking import controller

    viewer = viewer_view.TrackViewer(ctx.window, ctx)
    qtbot.addWidget(viewer)
    composed.watch(viewer)
    viewer.set_track("A01", 6)
    qtbot.waitUntil(lambda: viewer.loaded_count() == 4, timeout=10000)
    del controller
    final = viewer.display_range()
    last = [c for c in composed.of(viewer) if c[3] == 4]
    early = [c for c in composed.of(viewer) if c[3] is not None and c[3] < 4]
    assert last and all(c[2] == final for c in last)
    assert early and any(c[2] != final for c in early)                      # the range really did change as frames arrived
    # one display range for the whole track, whichever frame is on show
    composed.clear()
    for k in range(4):
        viewer.set_position(k)
    assert {c[2] for c in composed.of(viewer)} == {final}
    assert len(composed.of(viewer)) == 4                                    # the frame on show only: no thumbnail is redrawn
    lo, hi = final
    assert viewer._brightness.sentence() == (
        f"Brightness: one range for the whole track ({round(lo):,} to {round(hi):,}), so a brighter frame is a brighter "
        f"cell.")


def test_the_window_is_sized_from_the_largest_cell_of_the_track_not_the_first(qtbot, tmp_path, composed):
    from review.features.tracking import film_compute

    ctx, st, _ds = _open(qtbot, tmp_path)
    cells = st.data["A01"].cells
    cells.loc[(cells["track_id"] == 6) & (cells["index"] == 7), "area_px"] = 400.0   # the last of four frames is the largest
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    side = film_compute.window_side(400.0)
    assert side == 83 != film_compute.window_side(25.0)
    assert {c[1].shape for c in composed.of(viewer)} == {(side, side)}


def test_a_moving_cell_stays_at_the_centre_of_its_window(qtbot, tmp_path, composed):
    ctx, _st, _ds = _open(qtbot, tmp_path)
    viewer = _focus(qtbot, ctx, "A01", 1, frames=12)                       # nucleus 1 moves two pixels a step
    composed.clear()
    viewer.set_position(5)
    crop = composed.of(viewer)[0][1]
    assert crop[24, 24] == 1500                                             # its own centre, 100 would be the background
    assert (crop[22:27, 22:27] == 1500).all() and crop[21, 24] == 100


def test_the_cell_under_the_scrubber_and_the_track_on_show(qtbot, tmp_path):
    ctx, st, _ds = _open(qtbot, tmp_path)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    assert (viewer.current_cell(), viewer.current_timepoint()) == (("001", "02h00m", 3), "02h00m")
    viewer.set_position(2)
    assert viewer.current_cell() == ("001", "03h00m", 3)
    assert viewer.focused_track() == ("A01", 6) and st.focus == ("A01", 6)
    assert viewer.position() == 2


def test_the_edit_row_is_a_flow_in_go_to_after_the_relatives_holding_only_the_editors_entry(qtbot, tmp_path):
    from review.features.tracking.viewer_view import EDIT_ROW_NAME

    ctx, _st, _ds = _open(qtbot, tmp_path)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    row = ctx.widgets.get("_tr_viewer_edit_row")
    assert row is viewer.edit_row and row.objectName() == EDIT_ROW_NAME == "TrackViewerEditRow"
    entry = ctx.widgets.get("_tr_viewer_edit_btn")             # row U1 filled it: the editor's entry, and nothing else
    goto = viewer._sections["goto"]
    assert row.parent() is goto.body() and not row.isHidden() and row.findChildren(QWidget) == [entry]
    assert entry.text() == "Correct this track…"
    lay = viewer.layout()
    frames, relatives = viewer._sections["frames"], viewer._relatives_box
    assert lay.indexOf(relatives) == lay.indexOf(frames) + 1 and lay.indexOf(goto) == lay.indexOf(relatives) + 1
    assert goto.contentLayout().indexOf(row) == 0                  # above Open in Segmentation and Pop out
    from widgets.flow_layout import FlowLayout

    assert isinstance(row.layout(), FlowLayout)


def test_pressing_step_forward_emits_the_next_timepoint_and_the_slider_is_the_same_position(qtbot, tmp_path):
    ctx, _st, _ds = _open(qtbot, tmp_path)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    viewer.set_position(2)
    with qtbot.waitSignal(viewer.positionChanged, timeout=2000) as blocker:
        viewer._fwd_btn.click()
    assert blocker.args == ["03h30m"] and viewer._slider.value() == 3
    viewer._back_btn.click()
    assert viewer.current_timepoint() == "03h00m" and viewer._slider.value() == 2
    viewer._slider.setValue(0)                                              # the real slider is a way to move too
    assert viewer.current_timepoint() == "02h00m"


def test_a_thumbnail_click_the_keys_and_play_all_move_the_one_position(qtbot, tmp_path):
    ctx, _st, _ds = _open(qtbot, tmp_path)
    viewer = _focus(qtbot, ctx, "A01", 1, frames=12)
    assert len(viewer._thumbs) == 12
    viewer._thumbs[3].click()
    assert viewer.position() == 3 and [t.property("current") for t in viewer._thumbs].count(True) == 1
    QTest.keyClick(viewer, Qt.Key_Right)
    assert viewer.position() == 4
    QTest.keyClick(viewer, Qt.Key_Left)
    QTest.keyClick(viewer, Qt.Key_Left)
    assert viewer.position() == 2
    QTest.keyClick(viewer, Qt.Key_End)
    assert viewer.position() == 11
    QTest.keyClick(viewer, Qt.Key_Home)
    assert viewer.position() == 0
    QTest.keyClick(viewer, Qt.Key_PageDown)
    assert viewer.position() == min(viewer._per_row(), 11) and viewer._per_row() >= 1
    viewer.set_position(9)
    viewer._timer.setInterval(10)
    viewer._play_btn.click()
    assert viewer._timer.isActive()
    qtbot.waitUntil(lambda: viewer.position() == 11, timeout=3000)
    qtbot.waitUntil(lambda: not viewer._timer.isActive(), timeout=3000)       # play stops at the last frame
    QTest.keyClick(viewer, Qt.Key_Space)
    assert not viewer._timer.isActive()                                     # nothing to play from the last frame


def test_play_and_pause_glyphs_exist():
    from widgets import icons

    assert icons.has_glyph("play") and icons.has_glyph("pause")


def test_the_heading_numbers_the_track_and_the_marker_numbers_the_cell(qtbot, tmp_path):
    """Track 3 holds nucleus 7 of field 001, so the three numbers cannot stand in for one another."""
    from types import SimpleNamespace

    from PySide6.QtCore import QPoint, QRect

    from review.core.focus_view import build_focus_chip

    ctx, _st, _ds = _open(qtbot, tmp_path)
    chip = build_focus_chip(SimpleNamespace(_ctx=ctx, _widget_registry=ctx.widgets), ctx.window)
    viewer = _focus(qtbot, ctx, "A01", 3, frames=6)
    assert viewer._title.text() == "Track #3 · A01 · field 001"
    assert chip.text() == "A01 · 1 · 00h00m · cell 7"
    viewer.setParent(None)
    qtbot.addWidget(viewer)
    viewer.resize(280, 900)                                  # the narrowest inspector: the heading wraps, whole, beside Clear focus
    viewer.show()
    qtbot.waitUntil(lambda: viewer._title.width() < 280, timeout=2000)
    heading = viewer._title
    assert viewer.width() == 280 and heading.height() >= heading.heightForWidth(heading.width())
    for part in (heading, viewer._clear_btn):
        assert viewer.rect().contains(QRect(part.mapTo(viewer, QPoint(0, 0)), part.size())), part


def test_the_facts_line_the_heading_and_the_position_read_what_the_table_says(qtbot, tmp_path):
    ctx, _st, _ds = _open(qtbot, tmp_path, pixel_size_um=0.65)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    viewer.resize(500, 900)
    viewer.set_position(1)
    assert viewer._title.text() == "Track #6 · A01 · field 001"
    assert viewer._facts.text() == "Born 2 h from #2 · divided 3.5 h · 4 frames (2 h) · generation 1"
    assert viewer._position.text() == "2.5 h · 2 of 4"
    viewer.resize(300, 900)
    assert viewer._position.text() == "2 / 4"


def test_a_scale_bar_needs_a_pixel_size_and_is_drawn_when_there_is_one(qtbot, tmp_path):
    ctx, _st, _ds = _open(qtbot, tmp_path, pixel_size_um=0.65)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    assert viewer._frame._bar == (10, 10 / 0.65, 49)
    ctx2 = _open(qtbot, tmp_path / "other")
    other = _focus(qtbot, ctx2[0], "A01", 6, frames=4)
    assert other._frame._bar is None


# ── a gap ───────────────────────────────────────────────────────────────────────────────────────────────────


def test_a_track_with_a_gap_has_no_cell_there_and_draws_a_placeholder_not_a_frame(qtbot, tmp_path, composed):
    from review.features.tracking import controller

    link = {"id": "a" * 32, "op": "link", "parent": ["002", "02h30m", 1], "child": ["002", "03h30m", 1],
            "frames_of": [("002", "02h30m"), ("002", "03h30m")], "source": "app", "written_at": "2026-12-06T19:18:53Z"}
    ctx, st, _ds = _open(qtbot, tmp_path, fovs=("001", "002"), gap_fov="002", gap_index=6, ops=[link])
    cells = st.data["A01"].cells
    track = int(cells[(cells["fov"] == "2") & (cells["nucleus_id"] == 1) & (cells["timepoint"] == "00h00m")]
                ["track_id"].iloc[0])
    controller.set_focus(ctx, "A01", track)
    viewer = ctx.widgets.get("_tr_viewer")
    qtbot.waitUntil(lambda: viewer.loaded_count() == 11, timeout=10000)      # twelve timepoints, one of them a gap
    viewer.set_position(5)
    assert viewer.current_cell() == ("002", "02h30m", 1)
    composed.clear()
    viewer.set_position(6)
    assert viewer.current_cell() is None and viewer.current_timepoint() == "03h00m"
    assert composed == []                                                   # nothing is drawn for a timepoint with no image
    assert viewer.frame_text() == (
        "No image at 03h00m (3 h).\nThis field has no frame at this timepoint. The track continues after it.")
    assert viewer.note_text() == "Hatched: 03h00m has no image for this field."


def test_at_a_gap_the_entry_opens_the_editor_at_the_frame_on_show(qtbot, tmp_path):
    """A gap has no cell to name, but the viewer still shows a frame: the editor opens there, not at the field's first one. The
    track is cut to start two frames in, so the gap's place in the track differs from its place in the field."""
    link = {"id": "a" * 32, "op": "link", "parent": ["002", "02h30m", 1], "child": ["002", "03h30m", 1],
            "frames_of": [("002", "02h30m"), ("002", "03h30m")], "source": "app", "written_at": "2026-12-06T19:18:53Z"}
    cut = {"id": "b" * 32, "op": "cut", "cell": ["002", "01h00m", 1], "frames_of": [("002", "01h00m")],
           "source": "app", "written_at": "2026-12-06T19:18:54Z"}
    ctx, st, _ds = _open(qtbot, tmp_path, fovs=("001", "002"), gap_fov="002", gap_index=6, ops=[link, cut])
    cells = st.data["A01"].cells
    track = int(cells[(cells["fov"] == "2") & (cells["nucleus_id"] == 1) & (cells["timepoint"] == "01h00m")]
                ["track_id"].iloc[0])
    viewer = _focus(qtbot, ctx, "A01", track, frames=9)                     # ten timepoints from 01h00m, one of them a gap
    viewer.set_position(4)
    assert viewer.current_cell() is None and viewer.current_timepoint() == "03h00m"
    ctx.widgets.get("_tr_viewer_edit_btn").click()
    editor = ctx.widgets.get("_tr_editor")
    qtbot.waitUntil(lambda: editor.current_timepoint() == "03h00m", timeout=10000)
    assert (editor.well, editor.fov, editor.position(), editor.editing()) == ("A01", "002", 6, True)


# ── pressing Clear focus ────────────────────────────────────────────────────────────────────────────────────


def test_pressing_clear_focus_forgets_the_track_and_empties_the_detail_tab(qtbot, tmp_path):
    from review.core import inspector_service

    ctx, st, _ds = _open(qtbot, tmp_path)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    assert inspector_service.inspector(ctx).tabWidget("detail") is viewer
    viewer._clear_btn.click()
    assert st.focus is None and st.frame is None
    assert viewer.focused_track() is None and viewer.current_cell() is None
    assert inspector_service.inspector(ctx).tabWidget("detail") is None


def test_clearing_the_focus_leaves_another_pages_detail_tab_alone(qtbot, tmp_path):
    from review.core import inspector_service
    from review.features.tracking import controller

    ctx, st, _ds = _open(qtbot, tmp_path)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    other = QWidget()
    qtbot.addWidget(other)
    inspector_service.show_detail(ctx, other, "Cell", anchor=ctx.widgets.get_or_none("_tr_card"), reveal=False)
    assert inspector_service.inspector(ctx).tabWidget("detail") is other
    controller.clear_focus(ctx)
    assert viewer.focused_track() is None and inspector_service.inspector(ctx).tabWidget("detail") is other


def test_the_inspector_is_revealed_by_a_pick_or_a_changed_track_and_never_by_a_redraw(qtbot, tmp_path):
    from review.core import inspector_service
    from review.features.tracking import controller

    ctx, st, _ds = _open(qtbot, tmp_path)
    _focus(qtbot, ctx, "A01", 6, frames=4)
    assert inspector_service.is_open(ctx)
    inspector_service.close(ctx)
    assert not inspector_service.is_open(ctx)
    controller.show_viewer(ctx)                                              # a redraw
    assert not inspector_service.is_open(ctx)                               # an inspector the user closed stays closed
    controller.set_focus(ctx, "A01", 6, timepoint="03h00m")                  # the same track, picked again
    assert inspector_service.is_open(ctx)
    inspector_service.close(ctx)
    controller.set_focus(ctx, "A01", 1)
    assert inspector_service.is_open(ctx)


def test_selecting_wells_that_leave_the_focused_well_out_closes_the_viewer(qtbot, tmp_path):
    from review.core import inspector_service
    from review.features.tracking import controller

    ctx, st, _ds = _open(qtbot, tmp_path, wells=("A01", "B01"))
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    ctx.state.selection.selected_wells = {"B01"}
    controller.tr_on_selection_changed(ctx)
    assert st.focus is None and viewer.focused_track() is None
    assert inspector_service.inspector(ctx).tabWidget("detail") is None


# ── pop out ─────────────────────────────────────────────────────────────────────────────────────────────────


def test_pop_out_moves_the_viewer_into_a_non_modal_dialog_and_closing_it_puts_it_back(qtbot, tmp_path):
    from PySide6.QtWidgets import QDialog

    from review.core import inspector_service
    from review.features.tracking.viewer_view import TrackViewerWindow

    ctx, _st, _ds = _open(qtbot, tmp_path)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    viewer._pop_btn.click()
    window = viewer._popout
    assert isinstance(window, TrackViewerWindow) and isinstance(window, QDialog)
    assert not window.isModal() and window.parent() is ctx.window and window.isVisible()
    assert window.windowFlags() & Qt.WindowMinMaxButtonsHint and viewer.parent() is window
    assert inspector_service.inspector(ctx).tabWidget("detail") is None and viewer.popped_out()
    window.close()
    assert not viewer.popped_out()
    assert inspector_service.inspector(ctx).tabWidget("detail") is viewer and viewer.focused_track() == ("A01", 6)


# ── phone ───────────────────────────────────────────────────────────────────────────────────────────────────


def test_on_a_phone_the_frame_and_scrubber_come_first_and_the_filmstrip_is_one_sideways_row(qtbot, tmp_path):
    from review.features.tracking import _viewer_phone

    ctx, _st, _ds = _open(qtbot, tmp_path)
    viewer = _focus(qtbot, ctx, "A01", 1, frames=12)

    def order():
        lay = viewer.layout()                                   # asked by membership, never by itemAt (section 7.10 #7)
        placed = {name: lay.indexOf(w) for name, w in viewer._sections.items()}
        return sorted((n for n, k in placed.items() if k >= 0), key=placed.get)

    assert order() == list(_viewer_phone.DESK_ORDER)
    assert viewer._thumbs[0].parent() is viewer._flow_host and viewer._thumbs[0].width() == 38
    viewer._on_phone(True)
    assert order() == list(_viewer_phone.PHONE_ORDER)
    assert order().index("frame") < order().index("facts") and order().index("legend") == order().index("frame") + 1
    assert order().index("scrub") == order().index("legend") + 1
    assert all(t.parent() is viewer._row_host and t.width() == 56 for t in viewer._thumbs)
    assert viewer._row_host.isHidden() is False and viewer._flow_host.isHidden()
    viewer._on_phone(False)
    assert order() == list(_viewer_phone.DESK_ORDER) and viewer._thumbs[5].parent() is viewer._flow_host


# ── loading (the rules row K4 states, which the viewer cannot do without) ──────────────────────────────────────


@pytest.fixture
def worker(monkeypatch):
    """``viewer_view.run_off_thread`` replaced by a stand-in that records ``(fn, on_done, on_failed)`` and runs nothing.

    The jobs are told apart by what they load: each is run once, as it is recorded, with ``_film_load.load_frames`` patched
    to capture its frames and return none, and a job whose frames are all frames of the track the viewer is showing is a job
    of the track's own and goes in the fixture's list; any other (the relatives' cards, whose frames belong to other tracks)
    goes in ``worker.cards``.
    """
    from review.features.tracking import _film_load, viewer_view

    class Jobs(list):
        viewer = None
        cards: list

    jobs = Jobs()
    jobs.cards = []
    real_set_track = viewer_view.TrackViewer.set_track

    def set_track(self, *a, **kw):
        jobs.viewer = self
        return real_set_track(self, *a, **kw)

    monkeypatch.setattr(viewer_view.TrackViewer, "set_track", set_track)

    def frames_of(fn) -> list:
        seen: list = []
        with pytest.MonkeyPatch.context() as m:
            m.setattr(_film_load, "load_frames", lambda ctx, cache, well, frames, *a, **k: seen.extend(frames) or [])
            fn()
        return seen

    def stand_in(fn, *, on_done, on_failed=None, **_kw):
        frames = frames_of(fn)
        own = {f for f in jobs.viewer._frames if f is not None}
        (jobs if frames and set(frames) <= own else jobs.cards).append((fn, on_done, on_failed))

    monkeypatch.setattr(viewer_view, "run_off_thread", stand_in)
    return jobs


def _deliver(recorded, k):
    fn, on_done, *_ = recorded[k]
    on_done(fn())


def test_an_abandoned_load_never_paints_and_its_track_keeps_the_loading_text(qtbot, tmp_path, worker, composed):
    from review.features.tracking.viewer_view import TrackViewer

    ctx, _st, _ds = _open(qtbot, tmp_path)
    viewer = TrackViewer(ctx.window, ctx)
    qtbot.addWidget(viewer)
    viewer.set_track("A01", 6)
    viewer.set_track("A01", 7)
    assert len(worker) == 2 and viewer._brightness.sentence() == "Brightness: reading the track…"
    _deliver(worker, 0)                                                      # track 6's frames, after track 7 was asked for
    assert composed == [] and viewer.frame_text() == "Loading…" and viewer.loaded_count() == 0
    _deliver(worker, 1)
    assert composed and {c[0].nucleus_id for c in composed} == {4}           # track 7 is nucleus 4
    assert viewer.loaded_count() == 8 and viewer.frame_text() == ""


def test_a_track_whose_frames_were_loaded_starts_no_load_and_reload_starts_one(qtbot, tmp_path, worker):
    from review.features.tracking.viewer_view import TrackViewer

    ctx, _st, _ds = _open(qtbot, tmp_path)
    viewer = TrackViewer(ctx.window, ctx)
    qtbot.addWidget(viewer)
    viewer.set_track("A01", 6)
    _deliver(worker, 0)
    viewer.set_track("A01", 7)
    assert len(worker) == 2
    viewer.set_track("A01", 6)                                              # its frames are in the cache
    assert len(worker) == 2 and viewer.loaded_count() == 4 and viewer.frame_text() == ""
    request = viewer._request
    viewer.set_track("A01", 6, timepoint="03h00m")                          # the track on show: only the position moves
    assert viewer._request == request and viewer.current_timepoint() == "03h00m" and len(worker) == 2
    viewer.set_track("A01", 6, reload=True)
    assert viewer._request == request + 1 and len(worker) == 3
    assert viewer.current_timepoint() == "03h00m"                           # the reload keeps the position


def test_a_change_of_channel_or_source_abandons_the_load_and_reads_again(qtbot, tmp_path, worker):
    from review.features.tracking.viewer_view import TrackViewer

    ctx, _st, _ds = _open(qtbot, tmp_path)
    viewer = TrackViewer(ctx.window, ctx)
    qtbot.addWidget(viewer)
    viewer.set_track("A01", 6)
    request = viewer._request
    assert viewer._channel.currentData() == "gfp"                           # the page's own channel (the dataset's spelling)
    viewer._source.setCurrentIndex(1)
    assert viewer._request == request + 1 and len(worker) == 2
    _deliver(worker, 0)                                                      # the abandoned read lands: dropped
    assert viewer.loaded_count() == 0
    _deliver(worker, 1)
    assert viewer.loaded_count() == 4


def test_the_mask_is_read_with_the_dictionary_the_frame_loader_was_given(qtbot, tmp_path, worker, monkeypatch):
    from review.data import frame_load
    from review.features.tracking import viewer_view
    from review.features.tracking.viewer_view import TrackViewer

    seen: list[tuple] = []
    real_frame, real_mask = frame_load.load_frame_array, frame_load.load_mask_array

    def frame(ctx, cache, *a, **kw):
        seen.append(("frame", cache))
        return real_frame(ctx, cache, *a, **kw)

    def mask(ctx, cache, *a, **kw):
        seen.append(("mask", cache))
        return real_mask(ctx, cache, *a, **kw)

    monkeypatch.setattr(frame_load, "load_frame_array", frame)
    monkeypatch.setattr(frame_load, "load_mask_array", mask)
    monkeypatch.setattr(viewer_view, "LOAD_BATCH", 2)                       # the track's four frames are two batches
    ctx, _st, _ds = _open(qtbot, tmp_path)
    viewer = TrackViewer(ctx.window, ctx)
    qtbot.addWidget(viewer)
    viewer.set_track("A01", 6)

    def run(jobs, k) -> tuple[list, list]:
        seen.clear()
        _deliver(jobs, k)
        return [c for kind, c in seen if kind == "frame"], [c for kind, c in seen if kind == "mask"]

    first_frames, first_masks = run(worker, 0)
    second_frames, second_masks = run(worker, 1)
    card_frames, card_masks = run(worker.cards, 0)
    for frames, masks, n in ((first_frames, first_masks, 2), (second_frames, second_masks, 2), (card_frames, card_masks, 3)):
        assert len(frames) == len(masks) == n and all(m is frames[0] for m in masks + frames)   # one dict in a job
    assert first_frames[0] is second_frames[0]                              # and one for the track's batches
    assert card_frames[0] is not first_frames[0]                            # the cards' job has its own
    assert any(isinstance(k, tuple) and k[1] == "__mask__" for k in first_frames[0])  # the frame loader left the masks there


def test_the_outline_is_drawn_from_the_mask_in_the_linked_colour(qtbot, tmp_path):
    from review.features.tracking import viewer_view
    from ui import theme

    ctx, _st, _ds = _open(qtbot, tmp_path)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    loaded = viewer._loaded[0]
    assert loaded.mask_crop is not None and loaded.mask_crop[24, 24] == 3
    image = viewer_view._compose(loaded.frame, loaded.crop, loaded.mask_crop, viewer.display_range())
    ink = theme.Colors.track_linked.lstrip("#")
    expected = tuple(int(ink[i:i + 2], 16) for i in (0, 2, 4))
    pixel = image.pixelColor(22, 22)                                         # the corner of the 5 x 5 square
    assert (pixel.red(), pixel.green(), pixel.blue()) == expected
    centre = image.pixelColor(24, 24)
    assert (centre.red(), centre.green(), centre.blue()) != expected         # inside the outline, not on it


def test_without_images_the_frame_says_where_they_were_looked_for_and_the_buttons_are_off(qtbot, tmp_path):
    from review.features.tracking import controller

    ctx, _st, _ds = _open(qtbot, tmp_path, in_dir=False)
    controller.set_focus(ctx, "A01", 6)
    viewer = ctx.widgets.get("_tr_viewer")
    assert viewer.frame_text() == ("The images for A01 were not found: this dataset was opened without its images.\n"
                                   "The figures still work; they need only the tables.")
    assert not viewer._pop_btn.isEnabled() and viewer.loaded_count() == 0
    assert viewer._brightness.sentence() == "Brightness: no frames to read."


def test_with_the_archive_missing_the_sentence_names_the_file_and_the_folder(qtbot, tmp_path):
    from review.features.tracking import controller

    ctx, _st, ds = _open(qtbot, tmp_path)
    (ds.in_dir / "A01.zip").unlink()
    controller.set_focus(ctx, "A01", 6)
    viewer = ctx.widgets.get("_tr_viewer")
    assert viewer.frame_text().splitlines()[0] == f"The images for A01 were not found: A01.zip is not in {ds.in_dir}."
    assert not viewer._pop_btn.isEnabled()


def test_a_typed_range_replaces_the_track_s_and_auto_returns_to_it(qtbot, tmp_path, composed):
    ctx, _st, _ds = _open(qtbot, tmp_path)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    auto = viewer.display_range()
    type_box(viewer._brightness.low, "500", None)
    type_box(viewer._brightness.high, "1800", None)
    composed.clear()
    QTest.keyClick(viewer._brightness.high, Qt.Key_Return)
    drawn = composed.of(viewer)
    assert viewer.display_range() == (500.0, 1800.0) and drawn and all(c[2] == (500.0, 1800.0) for c in drawn)
    viewer._brightness.auto_button.click()
    assert viewer.display_range() == auto and viewer._brightness.low.text() == f"{auto[0]:.0f}"


def test_dragging_the_brightness_slider_redraws_the_track_with_the_dragged_range(qtbot, tmp_path, composed):
    """Design tracker P3: the range is two handles along the track's own pixels, and a drag redraws every frame with
    it as the handle moves, filling the fields below."""
    from PySide6.QtCore import QPoint, Qt

    from review.features.tracking import film_compute

    ctx, _st, _ds = _open(qtbot, tmp_path)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    loaded = [v for v in viewer._loaded.values() if v.crop is not None]
    extent = film_compute.track_extent([v.crop for v in loaded], [v.valid for v in loaded])
    slider = viewer._brightness.slider
    assert slider.isEnabled() and slider.extent() == extent and slider.values() == viewer.display_range()

    left, right = slider._track()
    composed.clear()
    qtbot.mousePress(slider, Qt.LeftButton, pos=QPoint(round(right), slider.height() // 2))
    qtbot.mouseMove(slider, QPoint(round((left + right) / 2), slider.height() // 2))
    window = viewer.display_range()
    assert window[1] == slider.values()[1] < extent[1]                  # the high limit moved to the middle
    drawn = composed.of(viewer)
    last = drawn[-len(loaded):]                                         # the press redrew once, the move again
    assert len(drawn) >= 2 * len(loaded) and all(c[2] == window for c in last)   # every frame redrawn with it, live
    assert viewer._brightness.high.text() == f"{window[1]:.0f}"
    qtbot.mouseRelease(slider, Qt.LeftButton, pos=QPoint(round((left + right) / 2), slider.height() // 2))


# ── the refresh after an edit ───────────────────────────────────────────────────────────────────────────────


def _edit(ds, ctx, ops, well="A01"):
    """Write *ops* the way the app does after an edit and project the well's new track columns."""
    from review.data import track_join, track_store

    _write_ops(ds, ops, well)
    track_store.invalidate(ds.out_dir, well)
    assert track_join.apply_tracks_to_cache(ctx, well) == []


def _spy_set_track(monkeypatch):
    from review.features.tracking.viewer_view import TrackViewer

    calls: list[tuple] = []
    real = TrackViewer.set_track

    def spy(self, *args, **kwargs):
        calls.append((args, kwargs))
        return real(self, *args, **kwargs)

    monkeypatch.setattr(TrackViewer, "set_track", spy)
    return calls


def test_refreshing_a_well_keeps_the_focus_on_the_track_that_holds_the_anchor_cell(qtbot, tmp_path, monkeypatch):
    from review.features.tracking import controller

    ctx, st, ds = _open(qtbot, tmp_path)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    viewer.set_position(1)
    anchor = viewer.current_cell()
    assert anchor == ("001", "02h30m", 3)
    # a cut of nucleus 8's track adds a track before nucleus 3's, so nucleus 3 is track 7 afterwards, not 6
    _edit(ds, ctx, [{"op": "cut", "cell": ["001", "01h30m", 8], "frames_of": [("001", "01h30m")]}])
    calls = _spy_set_track(monkeypatch)
    controller.tr_refresh_well(ctx, "A01")
    qtbot.waitUntil(lambda: st.refocus is None and st.focus == ("A01", 7), timeout=10000)
    assert [(a, k) for a, k in calls] == [(("A01", 7), {"timepoint": "02h30m", "reload": True})]
    assert st.frame == "02h30m" and viewer.focused_track() == ("A01", 7)
    qtbot.waitUntil(lambda: viewer.loaded_count() == 4, timeout=10000)
    assert viewer.current_cell() == anchor and viewer._title.text().startswith("Track #7 · ")


def test_refreshing_a_well_clears_the_focus_when_the_anchor_cell_is_gone(qtbot, tmp_path, monkeypatch):
    from review.core import inspector_service
    from review.features.tracking import controller

    ctx, st, ds = _open(qtbot, tmp_path)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    viewer.set_position(1)
    _edit(ds, ctx, [{"op": "delete", "cell": ["001", "02h30m", 3], "frames_of": [("001", "02h30m")]}])
    calls = _spy_set_track(monkeypatch)
    controller.tr_refresh_well(ctx, "A01")
    qtbot.waitUntil(lambda: st.refocus is None and st.focus is None, timeout=10000)
    assert calls == [] and st.frame is None
    assert viewer.focused_track() is None
    assert inspector_service.inspector(ctx).tabWidget("detail") is None


def test_refreshing_another_well_leaves_the_focus_alone(qtbot, tmp_path, monkeypatch):
    from review.features.tracking import controller

    ctx, st, _ds = _open(qtbot, tmp_path, wells=("A01", "B01"), shown=("A01", "B01"))
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    before = st.data["B01"]
    calls = _spy_set_track(monkeypatch)
    controller.tr_refresh_well(ctx, "B01")
    qtbot.waitUntil(lambda: st.data is not None and "B01" in st.data and st.data["B01"] is not before, timeout=10000)
    assert st.focus == ("A01", 6) and calls == [] and viewer.focused_track() == ("A01", 6)
    assert viewer.loaded_count() == 4                                        # the viewer was never rebuilt


# ── the refresh, hardened ─────────────────────────────────────────────────────────────────────────────────────


def test_a_refresh_whose_renumber_removes_the_focused_id_follows_the_cell_down(qtbot, tmp_path, monkeypatch):
    from review.features.tracking import controller

    ctx, st, ds = _open(qtbot, tmp_path)
    viewer = _focus(qtbot, ctx, "A01", 9, frames=4)                              # nucleus 6, born 04h00m
    anchor = viewer.current_cell()
    assert anchor == ("001", "04h00m", 6)
    # nucleus 9 at 01h30m is track 5 and nothing else: deleting it removes track 5, so nucleus 6 is track 8 afterwards
    _edit(ds, ctx, [{"op": "delete", "cell": ["001", "01h30m", 9], "frames_of": [("001", "01h30m")]}])
    calls = _spy_set_track(monkeypatch)
    statuses: list[str] = []
    monkeypatch.setattr(ctx.notify, "set_status", lambda text, *a, **k: statuses.append(text))
    controller.tr_refresh_well(ctx, "A01")
    qtbot.waitUntil(lambda: st.refocus is None and st.focus == ("A01", 8), timeout=10000)
    assert [(a, k) for a, k in calls] == [(("A01", 8), {"timepoint": "04h00m", "reload": True})]
    assert viewer.focused_track() == ("A01", 8)
    assert not [t for t in statuses if "no longer" in t]                         # the id moved; the cell did not go


def test_two_refreshes_before_the_first_lands_keep_the_first_anchor(qtbot, tmp_path):
    from review.features.tracking import controller

    ctx, st, ds = _open(qtbot, tmp_path)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    viewer.set_position(1)
    _edit(ds, ctx, [{"op": "cut", "cell": ["001", "01h30m", 8], "frames_of": [("001", "01h30m")]}])
    controller.tr_refresh_well(ctx, "A01")
    controller.tr_refresh_well(ctx, "A01")                                       # the page's data is gone: no anchor to take
    qtbot.waitUntil(lambda: st.refocus is None and st.focus == ("A01", 7), timeout=10000)
    assert st.frame == "02h30m" and viewer.focused_track() == ("A01", 7)


def test_loading_a_dataset_empties_the_image_cache_so_the_same_key_reads_again(qtbot, tmp_path, worker):
    from review.features.tracking import controller

    ctx, st, _ds = _open(qtbot, tmp_path)
    controller.set_focus(ctx, "A01", 6)
    viewer = ctx.widgets.get("_tr_viewer")
    _deliver(worker, 0)
    assert viewer.loaded_count() == 4 and len(worker) == 1
    controller.tr_on_dataset_loaded(ctx)
    qtbot.waitUntil(lambda: st.bridge is None and st.data is not None and "A01" in st.data, timeout=10000)
    controller.set_focus(ctx, "A01", 6)                                          # the same key, the next dataset
    assert len(worker) == 2 and viewer.loaded_count() == 0                       # read again, not served from the old cache



# ── row K4: the loading rules, checked against the row's text ────────────────────────────────────────────────


def _focus_viewer(ctx, track_id, **kw):
    """Focus a track through the page's own ``set_focus`` and return the viewer it built."""
    from review.features.tracking import controller

    controller.set_focus(ctx, "A01", track_id, **kw)
    return ctx.widgets.get("_tr_viewer")


def _deliver_last(worker):
    _deliver(worker, len(worker) - 1)


def test_load_frames_reads_each_field_whole_with_the_channel_upper_cased_and_the_mask_through_the_same_dictionary(
        qtbot, tmp_path, worker, monkeypatch):
    from review.data import cell_crop, frame_load
    from review.features.tracking import _film_load

    ctx, _st, _ds = _open(qtbot, tmp_path)
    viewer = _focus_viewer(ctx, 6)
    frames = [f for f in viewer._frames if f is not None]
    side = viewer._side
    calls: list[tuple] = []
    real_frame, real_mask = frame_load.load_frame_array, frame_load.load_mask_array

    def frame(ctx_, cache, well, chan, tp, fov, **kw):
        calls.append(("frame", chan, tp, fov, kw.get("use_tophat")))
        return None if tp == frames[1].timepoint else real_frame(ctx_, cache, well, chan, tp, fov, **kw)

    def mask(ctx_, cache, well, tp, fov, **kw):
        calls.append(("mask", tp, fov))
        return None if tp == frames[2].timepoint else real_mask(ctx_, cache, well, tp, fov, **kw)

    def forbidden(*_a, **_k):
        raise AssertionError("load_cell crops a box around the mask whose shape changes from frame to frame")

    monkeypatch.setattr(frame_load, "load_frame_array", frame)
    monkeypatch.setattr(frame_load, "load_mask_array", mask)
    monkeypatch.setattr(cell_crop, "load_cell", forbidden)
    out = _film_load.load_frames(ctx, {}, "A01", frames, "gfp", "Corrected", side)
    assert [c for c in calls if c[0] == "frame"] == [("frame", "GFP", f.timepoint, f.fov, True) for f in frames]
    assert [c[1] for c in calls if c[0] == "mask"] == [f.timepoint for f in frames if f is not frames[1]]   # none for a missing image
    assert out[1].crop is None and out[1].mask_crop is None and out[1].valid is None
    assert out[1].problem == f"No image was found for A01, field {frames[1].fov}, {frames[1].timepoint} (gfp)."
    assert out[2].crop is not None and out[2].mask_crop is None and out[2].problem == ""   # an image with no mask: no outline
    assert {o.crop.shape for o in out if o.crop is not None} == {(side, side)}
    assert out[0].mask_crop is not None and out[0].mask_crop.shape == (side, side)
    calls.clear()
    _film_load.load_frames(ctx, {}, "A01", frames[:1], "gfp", "Raw", side)
    assert calls[0] == ("frame", "GFP", frames[0].timepoint, frames[0].fov, False)


def test_the_first_batch_is_the_frame_on_show_and_the_batches_go_outward_from_it(qtbot, tmp_path, worker, monkeypatch):
    from review.features.tracking import _film_load, viewer_view

    seen: list[list[str]] = []
    real = _film_load.load_frames

    def spy(ctx, cache, well, frames, *a, **k):
        seen.append([f.timepoint for f in frames])
        return real(ctx, cache, well, frames, *a, **k)

    monkeypatch.setattr(_film_load, "load_frames", spy)
    monkeypatch.setattr(viewer_view, "LOAD_BATCH", 2)
    ctx, _st, _ds = _open(qtbot, tmp_path)
    viewer = _focus_viewer(ctx, 1)                                               # 12 frames
    tps = list(viewer._timepoints)
    viewer._clear_btn.click()
    seen.clear()
    _focus_viewer(ctx, 1, timepoint=tps[5])                                      # the sixth frame is on show
    _deliver_last(worker)
    _deliver_last(worker)
    assert seen == [[tps[5], tps[6]], [tps[4], tps[7]]]


def test_the_note_under_the_filmstrip_counts_the_frames_and_goes_when_the_last_has_landed(qtbot, tmp_path, worker):
    ctx, _st, _ds = _open(qtbot, tmp_path)
    viewer = _focus_viewer(ctx, 6)
    assert viewer.note_text() == "Loading frames: 0 of 4. The frame on show loads first, then its neighbours."
    _deliver_last(worker)
    assert viewer.note_text() == ""
    viewer = _focus_viewer(ctx, 1)
    _deliver_last(worker)                                                        # eight of twelve
    assert viewer.note_text() == "Loading frames: 8 of 12. The frame on show loads first, then its neighbours."


def test_stepping_is_never_blocked_by_a_load_that_has_not_landed(qtbot, tmp_path, worker):
    ctx, _st, _ds = _open(qtbot, tmp_path)
    viewer = _focus_viewer(ctx, 6)
    seen: list[str] = []
    viewer.positionChanged.connect(seen.append)
    viewer.set_position(3)
    assert viewer.position() == 3 and seen == [viewer._timepoints[3]] and viewer.frame_text() == "Loading…"
    assert len(worker) == 1                                                      # and nothing was started by stepping


def test_a_cache_hit_is_the_most_recently_used_so_the_oldest_untouched_frames_leave_first(qtbot, tmp_path, worker,
                                                                                         monkeypatch):
    from review.features.tracking import viewer_view

    monkeypatch.setattr(viewer_view, "LOAD_BATCH", 2)
    monkeypatch.setattr(viewer_view, "FRAME_CACHE_MAX", 6)
    ctx, _st, _ds = _open(qtbot, tmp_path)
    viewer = _focus_viewer(ctx, 6)
    for _ in range(2):
        _deliver_last(worker)                                                    # track 6: four entries
    _focus_viewer(ctx, 7)
    _deliver_last(worker)                                                        # two of track 7: the cache is full
    mine = {k for k in viewer._lru if k[3] == 3}                                 # track 6 is nucleus 3
    assert len(viewer._lru) == 6 and len(mine) == 4
    jobs = len(worker)
    _focus_viewer(ctx, 6)                                                        # all four come from the cache: they are read again
    assert len(worker) == jobs
    _focus_viewer(ctx, 1)
    _deliver_last(worker)                                                        # two new entries push two out
    assert len(viewer._lru) == 6 and mine <= set(viewer._lru)                    # track 7's untouched pair went, not track 6's


def test_the_cache_is_keyed_on_the_source_so_neither_answers_for_the_other(qtbot, tmp_path, worker):
    ctx, _st, _ds = _open(qtbot, tmp_path)
    viewer = _focus_viewer(ctx, 6)
    _deliver_last(worker)
    viewer._source.setCurrentIndex(1)                                            # Corrected: nothing of it was read
    assert len(worker) == 2 and viewer.loaded_count() == 0
    _deliver_last(worker)
    viewer._source.setCurrentIndex(0)                                            # Raw again: all four are still in the cache
    assert len(worker) == 2 and viewer.loaded_count() == 4


def test_each_request_reads_with_a_dictionary_of_its_own(qtbot, tmp_path, worker, monkeypatch):
    from review.features.tracking import _film_load

    caches: list[dict] = []
    real = _film_load.load_frames

    def spy(ctx, cache, well, frames, *a, **k):
        caches.append(cache)
        return real(ctx, cache, well, frames, *a, **k)

    monkeypatch.setattr(_film_load, "load_frames", spy)
    ctx, _st, _ds = _open(qtbot, tmp_path)
    viewer = _focus_viewer(ctx, 6)
    _deliver_last(worker)
    first = caches[-1]
    _focus_viewer(ctx, 7)
    _deliver_last(worker)
    second = caches[-1]
    viewer._source.setCurrentIndex(1)
    _deliver_last(worker)
    third = caches[-1]
    assert len({id(first), id(second), id(third)}) == 3 and first and second and third


def test_a_batch_that_failed_says_so_for_its_frames_and_is_read_again_on_the_next_visit(qtbot, tmp_path, worker):
    from review.features.tracking import controller

    ctx, _st, _ds = _open(qtbot, tmp_path)
    viewer = _focus_viewer(ctx, 6)
    worker[0][2]("disk on fire")
    assert viewer.loaded_count() == 4 and viewer.frame_text() == "The frame could not be read (disk on fire)."
    assert len(viewer._lru) == 0                                                 # a failure is not kept as an answer
    viewer._clear_btn.click()
    assert ctx.state.feature_slice("tracking").focus is None
    controller.set_focus(ctx, "A01", 6)
    assert len(worker) == 2 and viewer.loaded_count() == 0                       # read again, not served the failure


def test_with_the_images_missing_nothing_is_read_every_thumbnail_is_a_plain_tile_and_the_two_buttons_are_off(
        qtbot, tmp_path, worker):
    from review.features.tracking import viewer_view

    ctx, _st, _ds = _open(qtbot, tmp_path, in_dir=False)
    viewer = _focus_viewer(ctx, 6)
    assert len(worker) == 0 and worker.cards == []                               # no track read and no card read
    from PySide6.QtGui import QIcon

    t0 = viewer._thumbs[0]
    plain = QIcon(viewer_view._tile(t0.width())).pixmap(t0.iconSize()).toImage()
    assert len(viewer._thumbs) == 4
    assert all(t.icon().pixmap(t.iconSize()).toImage() == plain for t in viewer._thumbs)
    assert not viewer._open_btn.isEnabled() and not viewer._pop_btn.isEnabled()
    assert viewer.note_text() == ""                                              # nothing is loading, so nothing is counted


# ── loading rules the first tests left open ───────────────────────────────────────────────────────────────────


def test_the_last_frame_to_land_redraws_every_thumbnail_with_the_final_range(qtbot, tmp_path, worker, composed,
                                                                           monkeypatch):
    from review.features.tracking import viewer_view
    from review.features.tracking.viewer_view import TrackViewer

    monkeypatch.setattr(viewer_view, "LOAD_BATCH", 4)
    ctx, _st, _ds = _open(qtbot, tmp_path)
    viewer = TrackViewer(ctx.window, ctx)
    qtbot.addWidget(viewer)
    viewer.set_track("A01", 1)                                                   # 12 frames, brighter by 100 each
    for k in range(3):
        _deliver(worker, k)
    final = viewer.display_range()
    assert [c for c in composed.of(viewer) if c[2] != final], "the range grew while frames landed, or nothing tells a redraw from none"
    last_window = {}
    for frame, _crop, window, _n in composed.of(viewer):
        last_window[frame.timepoint] = window
    assert len(last_window) == 12 and set(last_window.values()) == {final}


def test_a_frame_stepped_to_while_loading_is_read_next(qtbot, tmp_path, worker, monkeypatch):
    from review.features.tracking import viewer_view
    from review.features.tracking.viewer_view import TrackViewer

    monkeypatch.setattr(viewer_view, "LOAD_BATCH", 2)
    ctx, _st, _ds = _open(qtbot, tmp_path)
    viewer = TrackViewer(ctx.window, ctx)
    qtbot.addWidget(viewer)
    viewer.set_track("A01", 1)
    _deliver(worker, 0)                                                          # frames 0 and 1; 2 and 3 are in flight
    viewer.set_position(9)
    _deliver(worker, 1)
    _deliver(worker, 2)                                                          # the next batch: 9 first, then 4
    assert 9 in viewer._loaded and 4 in viewer._loaded and 5 not in viewer._loaded


def test_the_frame_cache_keeps_at_most_its_bound(qtbot, tmp_path, worker, monkeypatch):
    from review.features.tracking import viewer_view
    from review.features.tracking.viewer_view import TrackViewer

    monkeypatch.setattr(viewer_view, "FRAME_CACHE_MAX", 3)
    ctx, _st, _ds = _open(qtbot, tmp_path)
    viewer = TrackViewer(ctx.window, ctx)
    qtbot.addWidget(viewer)
    viewer.set_track("A01", 1)
    _deliver(worker, 0)
    _deliver(worker, 1)
    assert len(viewer._lru) == 3
    assert {k[2] for k in viewer._lru} == {viewer._timepoints[i] for i in (9, 10, 11)}     # the last three, not the first


def test_a_batch_is_eight_frames(qtbot, tmp_path, worker):
    from review.features.tracking import viewer_view
    from review.features.tracking.viewer_view import TrackViewer

    assert viewer_view.LOAD_BATCH == 8
    ctx, _st, _ds = _open(qtbot, tmp_path)
    viewer = TrackViewer(ctx.window, ctx)
    qtbot.addWidget(viewer)
    viewer.set_track("A01", 1)
    _deliver(worker, 0)
    assert viewer.loaded_count() == 8 and len(worker) == 2


def test_a_batch_arriving_after_clear_focus_paints_nothing(qtbot, tmp_path, worker, composed):
    from review.features.tracking import controller

    ctx, st, _ds = _open(qtbot, tmp_path)
    controller.set_focus(ctx, "A01", 6)
    viewer = ctx.widgets.get("_tr_viewer")
    viewer._clear_btn.click()
    _deliver(worker, 0)                                                          # the load that was in flight
    assert composed == [] and viewer.loaded_count() == 0 and viewer.focused_track() is None


def test_clearing_the_focus_closes_the_pop_out(qtbot, tmp_path):
    from review.features.tracking import controller

    ctx, st, _ds = _open(qtbot, tmp_path)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    viewer.pop_out()
    assert viewer.popped_out() and viewer._popout.isVisible()
    window = viewer._popout
    controller.clear_focus(ctx)
    assert not viewer.popped_out() and not window.isVisible()


# ── the brightness line and the typed range ───────────────────────────────────────────────────────────────────


def test_the_brightness_line_says_when_there_are_no_frames_to_read(qtbot, tmp_path):
    from review.features.tracking import controller

    ctx, _st, _ds = _open(qtbot, tmp_path, in_dir=False)
    controller.set_focus(ctx, "A01", 6)
    viewer = ctx.widgets.get("_tr_viewer")
    assert viewer._brightness.sentence() == "Brightness: no frames to read."


def test_a_typed_range_is_dropped_on_a_change_of_track_or_source(qtbot, tmp_path):
    ctx, _st, _ds = _open(qtbot, tmp_path)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    for change in (lambda: viewer.set_track("A01", 7),
                   lambda: viewer._source.setCurrentIndex(1 - viewer._source.currentIndex())):
        type_range(viewer._brightness, "500", "1800")
        assert viewer.display_range() == (500.0, 1800.0)
        change()
        assert viewer.display_range() != (500.0, 1800.0)


def test_text_that_is_no_range_puts_the_current_range_back_in_the_fields(qtbot, tmp_path):
    ctx, _st, _ds = _open(qtbot, tmp_path)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    shown = viewer.display_range()
    for edit in (viewer._brightness.low, viewer._brightness.high):
        edit.hasFocus = lambda: True              # Enter was pressed in a field that keeps the focus: a refresh leaves it be
    type_box(viewer._brightness.low, "abc")
    assert (viewer._brightness.low.text(), viewer._brightness.high.text()) == (f"{shown[0]:.0f}", f"{shown[1]:.0f}")
    type_range(viewer._brightness, "900", "100")                                   # a minimum above the maximum
    assert (viewer._brightness.low.text(), viewer._brightness.high.text()) == (f"{shown[0]:.0f}", f"{shown[1]:.0f}")


def test_letting_go_of_a_handle_draws_nothing_the_drag_has_not(qtbot, tmp_path, composed):
    ctx, _st, _ds = _open(qtbot, tmp_path)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    viewer._brightness.slider.rangeChanged.emit(500.0, 1800.0)
    composed.clear()
    viewer._brightness.slider.rangeCommitted.emit(500.0, 1800.0)
    assert not composed and viewer.display_range() == (500.0, 1800.0)


def test_a_redraw_leaves_the_box_being_typed_in_alone(qtbot, tmp_path):
    ctx, _st, _ds = _open(qtbot, tmp_path)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    low = viewer._brightness.low
    low.hasFocus = lambda: True
    low.setText("12")
    viewer._brightness_text()                          # as each batch of frames does while a track is read
    assert low.text() == "12"


def test_tabbing_through_the_boxes_leaves_the_track_its_own_range(qtbot, qapp, tmp_path):
    ctx, _st, _ds = _open(qtbot, tmp_path)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    row, own = viewer._brightness, viewer.display_range()
    viewer.window().activateWindow()
    row.low.setFocus()
    for _ in range(2):
        QTest.keyClick(qapp.focusWidget(), Qt.Key_Tab)
    qtbot.wait(30)
    assert viewer._override is None and viewer.display_range() == own and "you set" not in row.sentence()
    type_box(row.high, "1800")
    assert viewer.display_range() == (own[0], 1800.0) and "the range you set" in row.sentence()


def test_a_range_typed_while_the_new_source_is_read_waits_for_every_frame(qtbot, tmp_path, worker):
    from review.features.tracking import film_compute

    ctx, _st, _ds = _open(qtbot, tmp_path)
    viewer = _focus_viewer(ctx, 1)                         # twelve frames, read in two batches
    _deliver(worker, 0)
    _deliver(worker, 1)
    viewer._source.setCurrentIndex(1 - viewer._source.currentIndex())
    _deliver(worker, 2)                                    # the first batch of the new source
    type_box(viewer._brightness.low, "7")
    qtbot.wait(30)
    assert viewer._override is None and viewer._brightness.low.text() == "7"
    _deliver(worker, 3)
    qtbot.waitUntil(lambda: viewer._override is not None)
    own = film_compute.track_window([v.crop for v in viewer._loaded.values()], [v.valid for v in viewer._loaded.values()])
    assert viewer.display_range() == (7.0, own[1])


def test_a_range_spelled_another_way_is_written_as_the_track_writes_it(qtbot, tmp_path):
    ctx, _st, _ds = _open(qtbot, tmp_path)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    row = viewer._brightness
    type_range(row, "100", "1000")
    row.high.hasFocus = lambda: True                    # as after Enter: the box keeps the keyboard
    type_box(row.high, "1e3")
    assert row.high.text() == "1000"


def test_a_cleared_track_leaves_no_sentence(qtbot, tmp_path):
    ctx, _st, _ds = _open(qtbot, tmp_path)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    assert viewer._brightness.sentence()
    viewer.clear()
    assert viewer._brightness.sentence() == ""


# ── a phone ───────────────────────────────────────────────────────────────────────────────────────────────────


@pytest.fixture
def phone():
    from core import phone_layout

    phone_layout.set_on(False)
    yield phone_layout
    phone_layout.set_on(False)


def test_on_a_432_px_phone_the_viewer_set_focus_opened_fits_and_follows_phone_layout(qtbot, tmp_path, phone):
    from PySide6.QtWidgets import QAbstractSpinBox, QComboBox, QLabel, QLineEdit, QPushButton, QVBoxLayout

    from review.features.tracking import _viewer_phone

    ctx, _st, _ds = _open(qtbot, tmp_path)
    viewer = _focus(qtbot, ctx, "A01", 1, frames=12)
    holder = QWidget()
    qtbot.addWidget(holder)
    lay = QVBoxLayout(holder)
    lay.setContentsMargins(0, 0, 0, 0)
    holder.resize(432, 818)
    lay.addWidget(viewer)
    holder.show()
    viewer.show()

    def order():
        placed = {n: viewer.layout().indexOf(w) for n, w in viewer._sections.items()}
        return sorted((n for n, i in placed.items() if i >= 0), key=placed.get)

    assert order() == list(_viewer_phone.DESK_ORDER)
    phone.set_on(True)                                                           # through phone_layout, as the shell does
    qtbot.wait(50)
    assert order() == list(_viewer_phone.PHONE_ORDER)
    assert all(t.parent() is viewer._row_host for t in viewer._thumbs) and viewer._flow_host.isHidden()
    assert viewer.minimumSizeHint().width() <= 432 and viewer.width() <= 432
    cut = []
    for kind in (QComboBox, QLineEdit, QPushButton, QLabel, QAbstractSpinBox):
        for w in viewer.findChildren(kind):
            if not w.isVisibleTo(viewer) or viewer._scroll.isAncestorOf(w) or isinstance(w.parentWidget(), QComboBox):
                continue
            right = w.mapTo(viewer, w.rect().topRight()).x()
            if right > viewer.width() or w.width() < w.minimumSizeHint().width():
                cut.append(f"{type(w).__name__} {getattr(w, 'text', lambda: '')()!r}: {w.width()} px, right edge {right}")
    assert not cut, "cut at phone width:\n" + "\n".join(cut)
    assert viewer._scroll.viewport().width() <= 432                              # the strip scrolls sideways, inside the width
    phone.set_on(False)
    assert order() == list(_viewer_phone.DESK_ORDER)


# ── Row K2: relatives ───────────────────────────────────────────────────────────────────────────────────────
#
# Track 6 (nucleus 3, indices 4 to 7) was born from track 2 (whose last frame is ``01h30m``) and divides into tracks 8 and
# 9 (whose first frames are ``04h00m``); track 7 (nucleus 4) is a second daughter of track 2 and divides no further;
# track 1 has neither a parent nor daughters. The ``worker`` fixture holds the jobs that read the track's own frames in
# the list itself and the jobs that read the relatives' cards in ``worker.cards``.


def _lit(viewer):
    return {c.text(): bool(c.property("lit")) for c in viewer.relative_cards()}


def _picture(card):
    return card.icon().pixmap(card.iconSize()).toImage()


def test_track_6_shows_its_parent_and_daughters_as_cards_lit_at_the_ends_with_the_sentence_under_them(qtbot, tmp_path):
    ctx, _st, _ds = _open(qtbot, tmp_path)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    assert [c.text() for c in viewer.relative_cards()] == ["Parent #2", "Daughter #8", "Daughter #9"]
    assert {c.objectName() for c in viewer.relative_cards()} == {"TrackRelativeCard"}
    assert viewer._relatives_box.isVisibleTo(viewer)
    assert viewer.position() == 0
    assert _lit(viewer) == {"Parent #2": True, "Daughter #8": False, "Daughter #9": False}
    assert viewer.relatives_text() == "The track starts here, at the division of #2."
    assert viewer._relatives_note.isVisibleTo(viewer)
    viewer.set_position(1)
    assert _lit(viewer) == {"Parent #2": False, "Daughter #8": False, "Daughter #9": False}
    assert viewer.relatives_text() == ""
    assert not viewer._relatives_note.isVisibleTo(viewer)                      # an empty sentence takes no room
    viewer.set_position(3)
    assert _lit(viewer) == {"Parent #2": False, "Daughter #8": True, "Daughter #9": True}
    assert viewer.relatives_text() == "The cell divides after this frame. Open a daughter to follow it."


def test_a_track_that_divides_no_further_says_nothing_at_its_last_frame(qtbot, tmp_path):
    ctx, _st, _ds = _open(qtbot, tmp_path)
    viewer = _focus(qtbot, ctx, "A01", 7, frames=8)
    assert [c.text() for c in viewer.relative_cards()] == ["Parent #2"]
    assert viewer.relatives_text() == "The track starts here, at the division of #2."
    viewer.set_position(len(viewer._frames) - 1)
    assert _lit(viewer) == {"Parent #2": False}
    assert viewer.relatives_text() == ""                                       # it has a parent, not daughters


def test_a_lit_card_has_the_accent_edge_an_unlit_one_the_button_edge_and_the_pointer_changes_it(qtbot, tmp_path):
    from PySide6.QtCore import QEvent
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QApplication

    from ui import theme

    ctx, _st, _ds = _open(qtbot, tmp_path)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    parent, daughter = viewer.relative_cards()[:2]
    for card in (parent, daughter):
        card.setIcon(QIcon())                            # no picture: the border is the only thing at the left edge
    viewer.setStyleSheet(theme.qss())                    # the minimal shell applies none; the card's border is a theme rule
    viewer.show()

    def edge(card):
        image = card.grab().toImage()
        return image.pixelColor(0, image.height() // 2).name()

    accent, resting = theme.Colors.accent.lower(), theme.Colors.button_edge.lower()
    assert edge(parent) == accent and edge(daughter) == resting                 # first frame: only the parent's is lit
    width = (parent.sizeHint(), daughter.sizeHint())
    viewer.set_position(3)                                                       # the border follows the property
    assert edge(parent) == resting and edge(daughter) == accent
    assert (parent.sizeHint(), daughter.sizeHint()) == width                     # the same width lit and unlit: nothing moves
    daughter.setAttribute(Qt.WA_UnderMouse, True)                                # the pointer over an unlit card
    parent.setAttribute(Qt.WA_UnderMouse, True)
    QApplication.sendEvent(parent, QEvent(QEvent.Enter))
    assert edge(parent) == theme.Colors.field_edge.lower() and edge(daughter) == accent


def test_pressing_a_daughter_card_focuses_that_track_at_its_first_frame_and_the_parent_at_its_last(qtbot, tmp_path):
    ctx, st, _ds = _open(qtbot, tmp_path)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    daughter = next(c for c in viewer.relative_cards() if c.text() == "Daughter #8")
    daughter.click()
    assert st.focus == ("A01", 8) and st.frame == "04h00m"
    assert viewer.focused_track() == ("A01", 8) and viewer.current_timepoint() == "04h00m"
    assert [c.text() for c in viewer.relative_cards()] == ["Parent #6"]            # the new track's own relatives
    ctx2, st2, _ds2 = _open(qtbot, tmp_path / "again")
    viewer2 = _focus(qtbot, ctx2, "A01", 6, frames=4)
    next(c for c in viewer2.relative_cards() if c.text() == "Parent #2").click()
    assert st2.focus == ("A01", 2) and st2.frame == "01h30m"
    assert viewer2.focused_track() == ("A01", 2) and viewer2.current_timepoint() == "01h30m"


def test_a_track_with_neither_parent_nor_daughters_has_no_relatives_row(qtbot, tmp_path):
    ctx, _st, _ds = _open(qtbot, tmp_path)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    assert viewer._relatives_box.isVisibleTo(viewer)
    viewer = _focus(qtbot, ctx, "A01", 1, frames=12)                              # the row of track 6 goes with track 6
    assert viewer.relative_cards() == [] and not viewer._relatives_box.isVisibleTo(viewer)
    assert viewer.relatives_text() == ""
    again = _focus(qtbot, ctx, "A01", 6, frames=4)                                # and comes back for it
    assert again._relatives_box.isVisibleTo(again)


def test_clear_focus_takes_the_cards_and_their_sentence_away(qtbot, tmp_path):
    ctx, _st, _ds = _open(qtbot, tmp_path)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    assert viewer.relative_cards() and viewer.relatives_text()
    viewer._clear_btn.click()
    assert viewer.relative_cards() == [] and viewer.relatives_text() == ""
    assert not viewer._relatives_box.isVisibleTo(viewer)


def _seen_top_to_bottom(viewer) -> list[str]:
    """The names of the parts on show, in the order of where they are drawn."""
    shown = {name: w for name, w in viewer._sections.items() if w.isVisibleTo(viewer)}
    return sorted(shown, key=lambda name: shown[name].y())


def _tab_stops(viewer) -> list:
    """What Tab goes through in the viewer, in turn, from *Clear focus*; a control that is not on show is passed over."""
    stops, w = [viewer._clear_btn], viewer._clear_btn.nextInFocusChain()
    while w is not viewer._clear_btn:
        if viewer.isAncestorOf(w) and w.isVisibleTo(viewer) and w.focusPolicy() & Qt.TabFocus and w.focusProxy() is None:
            stops.append(w)
        w = w.nextInFocusChain()
    return stops


def test_the_brightness_is_under_the_legend_at_a_desk_and_under_the_scrubber_on_a_phone(qtbot, tmp_path, phone):
    ctx, _st, _ds = _open(qtbot, tmp_path)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    desk = ["heading", "facts", "combos", "frame", "legend", "brightness", "scrub", "frames", "relatives", "goto"]
    held = ["heading", "frame", "legend", "scrub", "brightness", "frames", "relatives", "facts", "combos", "goto"]
    for on, expected in ((False, desk), (True, held), (False, desk)):
        phone.set_on(on)
        qtbot.wait(50)
        viewer.layout().activate()
        assert _seen_top_to_bottom(viewer) == expected


def _actions_on_show(viewer) -> list:
    return [b for b in (viewer._open_btn, viewer._open_3d_btn, viewer._pop_btn, viewer._actions.more)
            if b is not None and b.isVisibleTo(viewer)]


def _expected_stops(ctx, viewer, *, on_a_phone: bool) -> list:
    """The stops of a two-dimensional track, written out in the order the parts are seen."""
    cards, thumbs = viewer.relative_cards(), list(viewer._thumbs)
    entry = ctx.widgets.get("_tr_viewer_edit_btn")
    frames, relatives, goto = [viewer._sections[n].header() for n in ("frames", "relatives", "goto")]
    choices = [viewer._channel, viewer._match, viewer._source]
    picture = [viewer._back_btn, viewer._play_btn, viewer._fwd_btn, viewer._slider]
    bright = [viewer._brightness.slider, viewer._brightness.low, viewer._brightness.high, viewer._brightness.auto_button]
    actions = _actions_on_show(viewer)
    assert actions
    if on_a_phone:
        return [viewer._clear_btn, *picture, *bright, frames, *thumbs, relatives, *cards, *choices, goto, entry, *actions]
    return [viewer._clear_btn, *choices, *bright, *picture, frames, *thumbs, relatives, *cards, goto, entry, *actions]


def _next_stop(widget):
    """Where one Tab from *widget* lands."""
    w = widget.nextInFocusChain()
    while not (w.focusPolicy() & Qt.TabFocus and w.isVisible() and w.isEnabled() and w.focusProxy() is None):
        w = w.nextInFocusChain()
    return w


def test_tab_order_follows_what_is_seen_at_a_desk_and_on_a_phone(qtbot, tmp_path, phone):
    ctx, _st, _ds = _open(qtbot, tmp_path)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    for on in (False, True, False):                           # the phone makes the thumbnails again, after the cards
        phone.set_on(on)
        qtbot.wait(50)
        assert len(viewer.relative_cards()) == 3 and len(viewer._thumbs) == 4
        expected = _expected_stops(ctx, viewer, on_a_phone=on)
        assert _tab_stops(viewer)[:len(expected)] == expected
        assert not viewer.isAncestorOf(_next_stop(expected[-1]))              # after the last action, Tab leaves the viewer
        assert viewer._pop_btn.nextInFocusChain() is viewer._actions.more     # the ⋯ is last, shown or not


def test_tab_order_is_made_again_for_the_next_track_followed(qtbot, tmp_path):
    ctx, _st, _ds = _open(qtbot, tmp_path)
    viewer = _focus(qtbot, ctx, "A01", 1, frames=12)
    assert _focus(qtbot, ctx, "A01", 6, frames=4) is viewer and len(viewer.relative_cards()) == 3
    expected = _expected_stops(ctx, viewer, on_a_phone=False)
    assert _tab_stops(viewer)[:len(expected)] == expected


def test_the_filmstrip_scrolls_to_the_current_thumbnail_and_by_the_wheel(qtbot, tmp_path, monkeypatch):
    from PySide6.QtCore import QPoint, QPointF
    from PySide6.QtGui import QWheelEvent
    from PySide6.QtWidgets import QApplication

    from review.features.tracking import viewer_view

    monkeypatch.setattr(viewer_view, "STRIP_ROWS", 1)           # one row of thumbnails, so the strip has somewhere to go
    ctx, _st, _ds = _open(qtbot, tmp_path)
    viewer = _focus(qtbot, ctx, "A01", 1, frames=12)
    viewport, bar = viewer._scroll.viewport(), viewer._scroll.verticalScrollBar()
    qtbot.wait(50)
    viewer.set_position(0)
    bar.setValue(0)
    viewer.set_position(11)
    last = viewer._thumbs[11]
    assert bar.value() > 0 and viewport.rect().contains(last.rect().translated(last.mapTo(viewport, QPoint(0, 0))))
    before = bar.value()
    at = QPointF(5, 5)
    QApplication.sendEvent(viewport, QWheelEvent(at, viewport.mapToGlobal(at), QPoint(0, 0), QPoint(0, 120), Qt.NoButton,
                                                 Qt.NoModifier, Qt.NoScrollPhase, False))
    assert bar.value() < before


def test_a_track_without_cards_goes_from_the_filmstrip_to_the_actions(qtbot, tmp_path):
    ctx, _st, _ds = _open(qtbot, tmp_path)
    viewer = _focus(qtbot, ctx, "A01", 1, frames=12)
    entry = ctx.widgets.get("_tr_viewer_edit_btn")
    stops = _tab_stops(viewer)
    after = stops.index(viewer._thumbs[-1])
    goto = viewer._sections["goto"].header()                                  # no Relatives header: there is no section
    assert stops[after + 1:after + 4] == [goto, entry, viewer._open_btn]


def test_tab_order_holds_in_a_build_with_neither_way_out_to_the_field(qtbot, tmp_path, monkeypatch):
    ctx, _st, _ds = _open(qtbot, tmp_path)
    service = ctx.features.service
    absent = {"image_browser.show_cell", "view_3d.open"}
    monkeypatch.setattr(type(ctx.features), "service", lambda _self, name: None if name in absent else service(name))
    viewer = _focus(qtbot, ctx, "A01", 1, frames=12)
    assert viewer._open_btn is None and viewer._open_3d_btn is None
    stops = _tab_stops(viewer)
    after = stops.index(viewer._thumbs[-1])
    assert stops[after + 1:after + 4] == [viewer._sections["goto"].header(), ctx.widgets.get("_tr_viewer_edit_btn"), viewer._pop_btn]


def test_the_cards_are_resized_when_phone_layout_comes_and_goes(qtbot, tmp_path, phone):
    from PySide6.QtCore import QSize

    from review.features.tracking import _viewer_phone

    ctx, _st, _ds = _open(qtbot, tmp_path)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    for on in (True, False):
        phone.set_on(on)
        qtbot.wait(50)
        px = _viewer_phone.thumb_px(on)
        assert [c.iconSize() for c in viewer.relative_cards()] == [QSize(px, px)] * 3
    assert _viewer_phone.thumb_px(True) != _viewer_phone.thumb_px(False)


# ── what the cards read ─────────────────────────────────────────────────────────────────────────────────────


def test_a_request_starts_one_card_read_and_a_change_of_channel_or_source_starts_another(qtbot, tmp_path, worker):
    from review.features.tracking.viewer_view import TrackViewer

    ctx, _st, _ds = _open(qtbot, tmp_path)
    viewer = TrackViewer(ctx.window, ctx)
    qtbot.addWidget(viewer)
    viewer.set_track("A01", 6)
    assert len(worker) == 1 and len(worker.cards) == 1
    viewer.set_position(2)                                                       # moving is not a new request
    assert len(worker.cards) == 1
    viewer._source.setCurrentIndex(1)
    assert len(worker) == 2 and len(worker.cards) == 2
    viewer._channel.setCurrentIndex(0)
    assert len(worker.cards) == 3


def test_a_card_is_cut_at_its_relative_s_own_window_and_drawn_in_a_range_of_the_cards_own_frames(qtbot, tmp_path, worker,
                                                                                               composed):
    from review.features.tracking import film_compute
    from review.features.tracking.viewer_view import TrackViewer

    ctx, st, _ds = _open(qtbot, tmp_path)
    cells = st.data["A01"].cells
    cells.loc[cells["track_id"] == 2, "area_px"] = 400.0                         # the parent's cells are the big ones
    viewer = TrackViewer(ctx.window, ctx)
    qtbot.addWidget(viewer)
    composed.watch(viewer)
    viewer.set_track("A01", 6)
    _deliver(worker, 0)                                                          # the track's own frames: range and window
    own_side, parent_side = film_compute.window_side(25.0), film_compute.window_side(400.0)
    assert (own_side, parent_side) == (49, 83)
    composed.clear()
    fn, on_done, *_ = worker.cards[0]
    results = fn()
    on_done(results)
    cards = [c for c in composed if c[0] not in viewer._frames]
    assert [c[1].shape for c in sorted(cards, key=lambda c: c[0].timepoint)] == [(83, 83), (49, 49), (49, 49)]
    window = film_compute.track_window([r.crop for r in results], [r.valid for r in results])
    assert {c[2] for c in cards} == {window} and window != viewer.display_range()


def test_a_return_to_a_track_whose_cards_were_read_starts_no_card_read(qtbot, tmp_path, worker):
    from review.features.tracking.viewer_view import TrackViewer

    ctx, _st, _ds = _open(qtbot, tmp_path)
    viewer = TrackViewer(ctx.window, ctx)
    qtbot.addWidget(viewer)
    viewer.set_track("A01", 6)
    _deliver(worker, 0)
    _deliver(worker.cards, 0)
    assert len(worker.cards) == 1
    painted = [_picture(c) for c in viewer.relative_cards()]
    viewer.set_track("A01", 7)                                                   # its one card is track 2's last frame again
    viewer.set_track("A01", 6)
    assert len(worker.cards) == 1                                                # all three were read, none is read twice
    assert [_picture(c) for c in viewer.relative_cards()] == painted             # and they are drawn from the cache


def test_a_card_read_that_lands_after_the_track_changed_or_the_focus_was_cleared_paints_nothing(qtbot, tmp_path, worker,
                                                                                               composed):
    from review.features.tracking.viewer_view import TrackViewer, _tile

    ctx, _st, _ds = _open(qtbot, tmp_path)
    viewer = TrackViewer(ctx.window, ctx)
    qtbot.addWidget(viewer)
    blank = _tile(38).toImage()
    viewer.set_track("A01", 6)
    viewer.set_track("A01", 7)                                                   # its parent card is track 6's parent card
    assert len(worker.cards) == 2
    _deliver(worker.cards, 0)                                                    # the read of track 6, abandoned
    assert composed == [] and _picture(viewer.relative_cards()[0]) == blank
    _deliver(worker.cards, 1)
    assert len(composed) == 1 and _picture(viewer.relative_cards()[0]) != blank
    viewer.set_track("A01", 6)
    viewer.clear()
    composed.clear()
    _deliver(worker.cards, 1)
    assert composed == [] and viewer.relative_cards() == []


def test_a_card_shows_the_frame_it_opens_a_parents_last_and_a_daughters_first(qtbot, tmp_path, worker):
    from review.features.tracking.viewer_view import TrackViewer, _tile

    ctx, _st, _ds = _open(qtbot, tmp_path)
    viewer = TrackViewer(ctx.window, ctx)
    qtbot.addWidget(viewer)
    viewer.set_track("A01", 6)
    blank = _tile(38).toImage()
    assert all(_picture(c) == blank for c in viewer.relative_cards())            # still loading: the plain tile
    _deliver(worker.cards, 0)
    parent, first, second = viewer.relative_cards()
    centre = lambda c: _picture(c).pixelColor(_picture(c).width() // 2, _picture(c).height() // 2).red()  # noqa: E731
    assert all(_picture(c) != blank for c in (parent, first, second))
    assert centre(parent) < centre(first)                                        # frame 3 of the script is dimmer than frame 8
    from review.features.tracking import link_state_compute as ls

    assert viewer.relative_cards()[0].toolTip() == f"Open track #2 at 01h30m\n{ls.WORDS[ls.DIVISION]}. {ls.MEANINGS[ls.DIVISION]}"   # 2 divides there


def test_a_card_whose_frame_has_no_image_says_so_in_its_tile_and_tooltip(qtbot, tmp_path, worker, monkeypatch):
    from review.data import frame_load
    from review.features.tracking.viewer_view import TrackViewer, _tile

    real = frame_load.load_frame_array
    monkeypatch.setattr(frame_load, "load_frame_array",
                        lambda ctx, cache, well, ch, tp, fov, **kw: None if tp == "04h00m" else real(ctx, cache, well, ch, tp, fov, **kw))
    ctx, _st, _ds = _open(qtbot, tmp_path)
    viewer = TrackViewer(ctx.window, ctx)
    qtbot.addWidget(viewer)
    viewer.set_track("A01", 6)
    _deliver(worker.cards, 0)
    parent, first, second = viewer.relative_cards()
    hatched = _tile(38, hatched=True).toImage()
    assert _picture(first) == hatched and _picture(second) == hatched and _picture(parent) != hatched
    assert first.toolTip().splitlines() == ["Open track #8 at 04h00m",
                                            "No image was found for A01, field 001, 04h00m (gfp)."]
    assert parent.toolTip().splitlines()[:2] == ["Open track #2 at 01h30m", "Division. " + __import__(
        "review.features.tracking.link_state_compute", fromlist=["x"]).MEANINGS["division"]]


def test_a_card_whose_read_failed_says_so_and_does_not_look_like_loading(qtbot, tmp_path, worker):
    from review.features.tracking.viewer_view import TrackViewer, _tile

    ctx, _st, _ds = _open(qtbot, tmp_path)
    viewer = TrackViewer(ctx.window, ctx)
    qtbot.addWidget(viewer)
    viewer.set_track("A01", 6)
    worker.cards[0][2]("disk on fire")
    for card in viewer.relative_cards():
        assert _picture(card) == _tile(38, hatched=True).toImage()
        assert card.toolTip().splitlines()[1] == "The frame could not be read (disk on fire)."
        assert card.isEnabled()                                                  # the track can still be opened


def test_without_images_the_cards_say_where_the_images_were_looked_for(qtbot, tmp_path):
    from review.features.tracking import controller
    from review.features.tracking.viewer_view import _tile

    ctx, _st, _ds = _open(qtbot, tmp_path, in_dir=False)
    controller.set_focus(ctx, "A01", 6)
    viewer = ctx.widgets.get("_tr_viewer")
    for card in viewer.relative_cards():
        assert _picture(card) == _tile(38, hatched=True).toImage()
        assert card.toolTip().splitlines()[1] == "The images for A01 were not found: this dataset was opened without its images."


# ── row K4, second round: what may be kept, and one bad frame ─────────────────────────────────────────────────

_JUST_NOW = "The images for A01 could not be read just now; they are read again on the next visit."


def _like_the_bridge(recorded, k):
    """Run job *k* as ``run_off_thread`` does: its result to ``on_done``, an exception to ``on_failed``."""
    fn, on_done, on_failed = recorded[k]
    try:
        result = fn()
    except Exception as exc:
        on_failed(str(exc))
    else:
        on_done(result)


def _revisit(ctx, viewer, track_id):
    viewer._clear_btn.click()
    return _focus_viewer(ctx, track_id)


def test_a_scan_that_failed_is_not_kept_as_no_image_and_the_next_visit_reads_again(qtbot, tmp_path, worker, monkeypatch):
    from review.data import image_discovery

    real = image_discovery.find_well_images_and_masks

    def down(*a, **k):
        raise OSError("the share dropped")

    monkeypatch.setattr(image_discovery, "find_well_images_and_masks", down)
    ctx, _st, _ds = _open(qtbot, tmp_path)
    viewer = _focus_viewer(ctx, 6)
    _deliver_last(worker)
    assert viewer.loaded_count() == 4 and viewer.frame_text() == _JUST_NOW      # not "No image was found"
    assert len(viewer._lru) == 0
    _deliver(worker.cards, 0)
    assert all(c.toolTip().splitlines()[1] == _JUST_NOW for c in viewer.relative_cards())
    assert len(viewer._lru) == 0                                                 # the cards keep nothing either
    monkeypatch.setattr(image_discovery, "find_well_images_and_masks", real)    # the share is back
    jobs = len(worker)
    viewer = _revisit(ctx, viewer, 6)
    assert len(worker) == jobs + 1
    _deliver_last(worker)
    assert viewer.frame_text() == "" and viewer._loaded[0].crop is not None and len(viewer._lru) == 4


def test_a_frame_that_would_not_decode_is_not_kept_as_no_image(qtbot, tmp_path, worker, monkeypatch):
    from review.data import image_discovery

    real = image_discovery.open_imgref_as_array

    def corrupt(*a, **k):
        raise ValueError("truncated tiff")

    monkeypatch.setattr(image_discovery, "open_imgref_as_array", corrupt)
    ctx, _st, _ds = _open(qtbot, tmp_path)
    viewer = _focus_viewer(ctx, 6)
    _deliver_last(worker)
    assert viewer.frame_text() == _JUST_NOW and len(viewer._lru) == 0
    monkeypatch.setattr(image_discovery, "open_imgref_as_array", real)
    viewer = _revisit(ctx, viewer, 6)
    _deliver_last(worker)
    assert viewer._loaded[0].crop is not None and len(viewer._lru) == 4


def test_a_frame_the_folders_positively_lack_is_kept_and_a_revisit_starts_no_read(qtbot, tmp_path, worker, monkeypatch):
    from review.data import frame_load

    real = frame_load.load_frame_array
    monkeypatch.setattr(frame_load, "load_frame_array",
                        lambda ctx, cache, well, ch, tp, fov, **kw: None if tp == "03h00m" else real(ctx, cache, well, ch, tp, fov, **kw))
    ctx, _st, _ds = _open(qtbot, tmp_path)
    viewer = _focus_viewer(ctx, 6)
    _deliver_last(worker)
    viewer.set_position(viewer._timepoints.index("03h00m"))
    assert viewer.frame_text() == "No image was found for A01, field 001, 03h00m (gfp)."
    assert len(viewer._lru) == 4
    jobs = len(worker)
    viewer = _revisit(ctx, viewer, 6)
    assert len(worker) == jobs and viewer.loaded_count() == 4                    # served from the cache, absence included


def test_one_frame_that_raises_fails_only_itself_and_the_rest_of_its_batch_paints_and_is_kept(qtbot, tmp_path, worker,
                                                                                            monkeypatch):
    from review.data import frame_load

    ctx, _st, _ds = _open(qtbot, tmp_path)
    viewer = _focus_viewer(ctx, 1)
    bad = viewer._timepoints[2]
    real = frame_load.load_frame_array

    def flaky(ctx_, cache, well, ch, tp, fov, **kw):
        if tp == bad:
            raise RuntimeError("bad disk")
        return real(ctx_, cache, well, ch, tp, fov, **kw)

    monkeypatch.setattr(frame_load, "load_frame_array", flaky)
    _like_the_bridge(worker, 0)
    assert viewer.loaded_count() == 8
    assert viewer._loaded[2].crop is None and viewer._loaded[2].problem == "The frame could not be read (bad disk)."
    assert all(viewer._loaded[i].crop is not None for i in (0, 1, 3, 4, 5, 6, 7))
    assert len(viewer._lru) == 7 and all(k[2] != bad for k in viewer._lru)


def test_a_failed_batch_does_not_stop_the_later_ones_or_empty_the_cache_and_a_revisit_reads_only_what_is_missing(
        qtbot, tmp_path, worker, monkeypatch):
    from review.features.tracking import _film_load

    seen: list[list[str]] = []
    real = _film_load.load_frames

    def spy(ctx, cache, well, frames, *a, **k):
        seen.append([f.timepoint for f in frames])
        return real(ctx, cache, well, frames, *a, **k)

    monkeypatch.setattr(_film_load, "load_frames", spy)
    ctx, _st, _ds = _open(qtbot, tmp_path)
    viewer = _focus_viewer(ctx, 1)                                               # 12 frames: batches of 8 and 4
    tps = list(viewer._timepoints)
    worker[0][2]("disk on fire")                                                 # the first batch fails as a whole
    assert len(worker) == 2 and len(viewer._lru) == 0                            # the second batch was started
    _deliver(worker, 1)
    assert {k[2] for k in viewer._lru} == set(tps[8:])                           # and its frames are kept
    seen.clear()
    viewer = _revisit(ctx, viewer, 1)
    _deliver_last(worker)
    assert seen == [tps[:8]]                                                     # only what was not cached is read


def test_the_cache_is_keyed_on_the_channel_so_neither_answers_for_the_other(qtbot, tmp_path, worker):
    ctx, _st, _ds = _open(qtbot, tmp_path)
    viewer = _focus_viewer(ctx, 6)
    _deliver_last(worker)
    assert viewer._channel.count() > 1
    first = viewer._channel.currentIndex()
    viewer._channel.setCurrentIndex(1 - first if first in (0, 1) else 0)
    assert len(worker) == 2 and viewer.loaded_count() == 0
    _deliver_last(worker)
    viewer._channel.setCurrentIndex(first)
    assert len(worker) == 2 and viewer.loaded_count() == 4


def test_with_no_images_folder_the_corrected_source_still_reads(qtbot, tmp_path, worker):
    ctx, _st, _ds = _open(qtbot, tmp_path, in_dir=False)
    viewer = _focus_viewer(ctx, 6)
    assert len(worker) == 0                                                      # Raw: the sentence, no read
    viewer._source.setCurrentIndex(1)
    assert len(worker) == 1                                                      # Corrected is not what the sentence is about
    _deliver_last(worker)
    assert viewer.loaded_count() == 4


def test_a_batch_that_fails_leaves_what_earlier_batches_cached_alone(qtbot, tmp_path, worker):
    ctx, _st, _ds = _open(qtbot, tmp_path)
    viewer = _focus_viewer(ctx, 1)
    _deliver(worker, 0)                                                          # eight frames read and kept
    assert len(viewer._lru) == 8
    worker[1][2]("disk on fire")                                                 # the last four fail
    assert viewer.loaded_count() == 12 and len(viewer._lru) == 8


def test_a_mask_that_would_not_decode_keeps_the_image_says_so_and_is_not_cached_while_an_absent_mask_is(
        qtbot, tmp_path, worker, monkeypatch):
    from review.data import frame_load, image_discovery

    sentence = "The cell's outline could not be read just now."
    real = image_discovery.open_imgref_as_array
    calls = {"n": 0}

    def mask_corrupt(*a, **k):
        calls["n"] += 1
        if calls["n"] % 2 == 0:                                                  # a frame's image, then its mask
            raise ValueError("truncated mask")
        return real(*a, **k)

    monkeypatch.setattr(image_discovery, "open_imgref_as_array", mask_corrupt)
    ctx, _st, _ds = _open(qtbot, tmp_path)
    viewer = _focus_viewer(ctx, 6)
    _deliver_last(worker)
    assert viewer._loaded[0].crop is not None and viewer._loaded[0].mask_crop is None     # the picture is still drawn
    assert viewer.note_text() == sentence and len(viewer._lru) == 0
    monkeypatch.setattr(image_discovery, "open_imgref_as_array", real)
    viewer = _revisit(ctx, viewer, 6)
    _deliver_last(worker)
    assert viewer._loaded[0].mask_crop is not None and viewer.note_text() == "" and len(viewer._lru) == 4

    monkeypatch.setattr(frame_load, "load_mask_array", lambda *a, **k: None)     # a mask the folders do not hold at all
    viewer = _revisit(ctx, viewer, 6)
    viewer._lru.clear()
    viewer = _revisit(ctx, viewer, 6)
    _deliver_last(worker)
    assert viewer._loaded[0].mask_crop is None and viewer.note_text() == "" and len(viewer._lru) == 4
    jobs = len(worker)
    viewer = _revisit(ctx, viewer, 6)
    assert len(worker) == jobs and viewer.loaded_count() == 4
