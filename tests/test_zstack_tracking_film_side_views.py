"""The Tracking film's side views: an XZ strip under the frame and a YZ strip beside it, through the tracked cell.

The dataset is ``tests/test_zstack_tracking_film.py``'s whole-volume fixture. Its raw stacks hold ``100 + 10 * page`` on the background
and ``1000 + 100 * i + 10 * page`` on the 5 x 5 x 3 box of a cell (``i`` the timepoint index), the box centred on the stack position
``tests.fixtures.tracked_dataset._zpos(n, i)``: so the number in a strip's pixel says which plane, which frame and whether the strip
passed through the cell. ``CUT`` is a strided cut (acquisition planes 1, 3, 5, 7, 9 of ten: two acquired planes between neighbours, so
the spacing is 2.0 micrometres, not 1.0), which is what lets a strip's stretch and plane numbers be told from the uncut ones.

Every test enters through the page's real builder and the tracking page's own ``set_focus``; what is asserted is what reached the
picture (the inputs the figure was drawn from, what it drew) and how many times the field's planes were read.
"""
from __future__ import annotations

import threading

import numpy as np
import pytest

pytest.importorskip("tifffile")
pytest.importorskip("review.features.tracking", reason="the Tracking feature is not in this build")

from review.data import frame_load  # noqa: E402
from review.domain import side_views as sv  # noqa: E402
from review.domain.z_view import ZView  # noqa: E402
from review.features.tracking import _film_side, _film_side_view  # noqa: E402
from tests.fixtures.tracked_dataset import Z_HALF, _zpos  # noqa: E402
from tests.test_tracking_viewer import _focus, _seen_top_to_bottom, _tab_stops  # noqa: E402
from tests.test_tracking_fits_a_phone import phone_layout_on  # noqa: E402, F401
from tests.test_zstack_tracking_phone import phone_shell  # noqa: E402, F401
from tests.test_zstack_tracking_film import CUT, UNEVEN, _open_volume, _until, clean_memo, desk  # noqa: E402, F401


def _on(qtbot, viewer, *, frames_wait: bool = True) -> None:
    """Tick Side views and wait for the figure of the frame on show."""
    viewer._sv.box.setChecked(True)
    _drawn(qtbot, viewer)


def _drawn(qtbot, viewer) -> None:
    _until(qtbot, lambda: viewer._sv.inputs is not None and viewer._sv.inputs.cuts is not None and viewer._frame.figure_width() > 0,
           "the figure was not drawn with strips")


def _expected_column(frame, depth: int) -> list[float]:
    """The raw pixel under the cell's centre on each page, by the fixture's script alone."""
    z = _zpos(frame.nucleus_id, frame.index)
    return [1000.0 + 100 * frame.index + 10 * p if abs(p - z) <= Z_HALF else 100.0 + 10 * p for p in range(depth)]


def _on_show(viewer):
    return viewer._frames[viewer._pos]


def test_the_strips_are_cut_through_the_tracked_cell_and_say_how_z_is_drawn(qtbot, tmp_path):
    ctx, _ds = _open_volume(qtbot, tmp_path, plane_indices=CUT)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    assert not viewer._sv.active() and viewer._sv.section.isVisibleTo(viewer)       # offered, off until ticked
    _on(qtbot, viewer)
    inp, centre = viewer._sv.inputs, viewer._side // 2
    assert inp.depth == len(CUT) and inp.plane_numbers == (2, 4, 6, 8, 10)         # the acquisition's own plane numbers
    assert inp.cuts.xz[:, centre].tolist() == _expected_column(_on_show(viewer), len(CUT))      # through the cell, on every page
    assert inp.cuts.yz[centre, :].tolist() == _expected_column(_on_show(viewer), len(CUT))
    assert (inp.cuts.x, inp.cuts.y) == (centre, centre)
    assert inp.um_per_plane == 2.0 and inp.aspect == sv.plane_aspect(0.75, 2.0)     # the strided cut: two acquired planes a page
    text = viewer._sv.drawn["text"]
    assert "true: 2.0 µm per plane" in text and any(line.startswith("Z stretched ×") for line in text), text
    assert viewer._frame.figure_width() == viewer._frame.width()                    # laid out for the width it is shown at
    assert not viewer._frame.message()


def test_the_z_bar_and_side_views_fall_under_the_scrubber_for_the_eye_and_for_tab(qtbot, tmp_path):
    ctx, _ds = _open_volume(qtbot, tmp_path, plane_indices=CUT)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    _on(qtbot, viewer)                                                              # the mode's choice is on show once ticked
    viewer.layout().activate()
    assert _seen_top_to_bottom(viewer) == ["heading", "facts", "combos", "frame", "legend", "brightness", "scrub", "side",
                                           "frames", "relatives", "goto"]
    bar = viewer._z_bar
    assert bar.isVisibleTo(viewer) and bar.y() >= viewer._slider.parentWidget().geometry().bottom()   # under the scrubber
    expected = [viewer._brightness.auto_button, viewer._back_btn, viewer._play_btn, viewer._fwd_btn, viewer._slider,
                bar.show_combo, bar.scrubber.back_button, bar.scrubber.forward_button, bar.scrubber.slider,
                viewer._sv.box, viewer._sv.combo, viewer._sections["frames"].header(), viewer._thumbs[0]]
    stops = _tab_stops(viewer)
    first = stops.index(viewer._brightness.auto_button)
    assert stops[first:first + len(expected)] == expected


def test_the_crosshair_follows_the_cell_from_frame_to_frame(qtbot, tmp_path):
    """Each frame's window is centred on *that* frame's cell. Track 3 is nucleus 7, which climbs seven rows a frame and rises a plane at
    the fourth frame: a window kept from the first frame would be 21 rows off by the fourth and its strips would miss the cell."""
    ctx, _ds = _open_volume(qtbot, tmp_path, plane_indices=CUT)
    viewer = _focus(qtbot, ctx, "A01", 3, frames=6)
    _on(qtbot, viewer)
    seen = []
    for position in (1, 2, 3):
        viewer.set_position(position)
        _until(qtbot, lambda: viewer._sv.shown_frame is _on_show(viewer) and viewer._sv.inputs.cuts is not None,
               f"frame {position} was not drawn")
        frame = _on_show(viewer)
        centre = viewer._side // 2
        assert viewer._sv.inputs.cuts.xz[:, centre].tolist() == _expected_column(frame, len(CUT)), position
        assert viewer._sv.inputs.cuts.yz[centre, :].tolist() == _expected_column(frame, len(CUT)), position
        seen.append(tuple(frame.centre_rc))
    assert len(set(seen)) == 3, "the fixture's cell did not move, so this test cannot tell a following window from a fixed one"


def test_a_step_reads_the_fields_planes_once_and_stepping_back_reads_none(qtbot, tmp_path, monkeypatch):
    """A frame's read is the image's stack and the label volume's: two ``field_stack`` calls, once for each frame the strips are drawn for."""
    ctx, _ds = _open_volume(qtbot, tmp_path, plane_indices=CUT)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    reads = []
    real = frame_load.field_stack
    monkeypatch.setattr(frame_load, "field_stack", lambda ref, **kw: reads.append(getattr(ref, "full_path_str", ref)) or real(ref, **kw))
    _on(qtbot, viewer)
    assert len(reads) == 2                                                          # the frame on show: its planes and its label volume
    viewer.set_position(viewer._pos + 1)
    _until(qtbot, lambda: len(viewer._sv.reader.held) == 2 and viewer._sv.shown_frame is _on_show(viewer), "the next frame was not drawn")
    assert len(reads) == 4                                                          # one step: one more read of each
    viewer.set_position(viewer._pos - 1)
    _until(qtbot, lambda: viewer._sv.shown_frame is _on_show(viewer), "the first frame was not drawn again")
    ctx.state.feature_slice("tracking").film_side_mode = sv.MAX                     # a mode and a redraw are not reads
    viewer._show_frame()
    assert len(reads) == 4


def test_the_choice_of_what_the_strips_show_is_the_pictures(qtbot, tmp_path):
    ctx, _ds = _open_volume(qtbot, tmp_path, plane_indices=CUT)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    _on(qtbot, viewer)
    window = next(iter(viewer._sv.reader.held.values()))[0]
    cut_xz = viewer._sv.inputs.cuts.xz.copy()
    assert viewer._sv.inputs.cuts.mode == sv.CUT
    viewer._sv.combo.setCurrentIndex(1)                                             # Max over the shown region, by the combo
    _until(qtbot, lambda: viewer._sv.inputs.cuts.mode == sv.MAX, "the choice did not reach the figure")
    assert np.array_equal(viewer._sv.inputs.cuts.xz, window.stack.max(axis=1))
    assert np.array_equal(viewer._sv.inputs.cuts.yz, window.stack.max(axis=2).T)
    assert not np.array_equal(viewer._sv.inputs.cuts.xz, cut_xz), "the fixture's window holds one cell: max and cut cannot be told apart"


def test_the_cell_is_outlined_in_the_strips_where_it_lies_in_z(qtbot, tmp_path):
    ctx, _ds = _open_volume(qtbot, tmp_path, plane_indices=CUT)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    _on(qtbot, viewer)
    frame, inp, centre = _on_show(viewer), viewer._sv.inputs, viewer._side // 2
    assert inp.focused == frame.nucleus_id
    column = inp.cuts.xz_labels[:, centre]
    z = _zpos(frame.nucleus_id, frame.index)
    assert [int(v) for v in column] == [frame.nucleus_id if abs(p - z) <= Z_HALF else 0 for p in range(len(CUT))]


def test_a_strided_run_s_labels_are_placed_on_the_planes_it_measured(qtbot, tmp_path, monkeypatch):
    """A whole-volume run with a stride of 2 measured pages 0, 2 and 4 of the five-page member (acquisition planes 1, 5 and 9): its
    label stack is three pages. ``read_window`` places them on the window's pages 0, 2 and 4 and leaves 1 and 3 empty. Wrong
    implementations: labels dropped because three pages are not five (what the film did), or laid on pages 0, 1 and 2. Labels
    naming a plane the member does not hold are not placed, and the window says so."""
    from review.data import volume_mask

    ctx, _ds = _open_volume(qtbot, tmp_path, plane_indices=CUT)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    _on(qtbot, viewer)
    frame = _on_show(viewer)
    channel, side = viewer._channel_name(), viewer._side
    whole = _film_side.read_window(ctx, {}, "A01", frame, channel, "Raw", side)
    assert whole.labels is not None and whole.labels[[1, 3]].any(), "the cell must lie on an unmeasured page for the test to see it"
    real = volume_mask.label_stack
    measured = [0, 2, 4]
    claimed = {"planes": tuple(CUT[k] for k in measured)}

    def strided(*args):
        labels, _planes = real(*args)
        return labels[measured], claimed["planes"]

    monkeypatch.setattr(volume_mask, "label_stack", strided)
    window = _film_side.read_window(ctx, {}, "A01", frame, channel, "Raw", side)
    assert window.stack.shape == whole.stack.shape and window.labels.shape == whole.labels.shape
    assert np.array_equal(window.labels[measured], whole.labels[measured])
    assert not window.labels[[1, 3]].any(), "a plane the run did not measure carries no cell"
    assert window.labels_note == "" and window.note == ""
    claimed["planes"] = (CUT[0], CUT[2], CUT[4] + 2)                                  # a plane the member does not hold
    refused = _film_side.read_window(ctx, {}, "A01", frame, channel, "Raw", side)
    assert refused.labels is None and refused.labels_note == sv.LABELS_UNPLACED and sv.LABELS_UNPLACED in refused.note


def test_a_corrected_stack_of_the_measured_planes_only_is_said_as_such(qtbot, tmp_path, monkeypatch):
    """The run kept a corrected stack of three planes beside a five-page raw member (a stride): the strips are the raw planes, and
    the note says the corrected stack holds the measured planes only, not that the run kept none."""
    from review.data.image_repository import ImageRepository

    ctx, _ds = _open_volume(qtbot, tmp_path, plane_indices=CUT)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    _on(qtbot, viewer)
    frame = _on_show(viewer)
    corrected = object()
    real_ref, real_count = _film_side._ref, ImageRepository.page_count
    monkeypatch.setattr(_film_side, "_ref", lambda *a, tophat, **kw: corrected if tophat else real_ref(*a, tophat=tophat, **kw))
    monkeypatch.setattr(ImageRepository, "page_count", staticmethod(lambda ref: 3 if ref is corrected else real_count(ref)))
    window = _film_side.read_window(ctx, {}, "A01", frame, viewer._channel_name(), "Corrected", viewer._side)
    assert window.raw_note and window.partial and window.stack.shape[0] == len(CUT)
    assert window.note == sv.RAW_STRIPS_MEASURED


def test_an_uneven_cut_draws_no_strips_and_says_why_without_reading(qtbot, tmp_path, monkeypatch):
    ctx, _ds = _open_volume(qtbot, tmp_path, plane_indices=UNEVEN)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    reads = []
    monkeypatch.setattr(frame_load, "field_stack", lambda ref, **kw: reads.append(ref))
    viewer._sv.box.setChecked(True)
    _until(qtbot, lambda: viewer._sv.inputs is not None and viewer._frame.figure_width() > 0, "nothing was drawn")
    assert viewer._sv.inputs.cuts is None and viewer._sv.inputs.message.startswith("Side views need evenly spaced planes")
    assert reads == []
    assert viewer._sv.drawn["xz"] is None and viewer._sv.drawn["xy"] is not None   # the frame stays, the strips are not made up


def test_a_run_without_a_stated_scale_says_so_and_does_not_draw_true_scale(qtbot, tmp_path, monkeypatch):
    from review.data import dataset_dims

    ctx, _ds = _open_volume(qtbot, tmp_path, plane_indices=CUT)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    monkeypatch.setattr(dataset_dims, "dataset_scale", lambda _ctx: (None, None))
    _on(qtbot, viewer)
    assert viewer._sv.inputs.aspect is None and viewer._sv.inputs.um_per_plane is None and viewer._sv.inputs.um_per_px is None
    assert any(line.startswith(sv.BOTH_UNKNOWN) for line in viewer._sv.drawn["text"]), viewer._sv.drawn["text"]


def test_a_run_with_a_pixel_size_and_no_z_step_says_only_the_spacing_is_unknown(qtbot, tmp_path, monkeypatch):
    """Wrong implementation: the film leaves the pixel size out of what it hands the figure, which then says both are unknown."""
    from review.data import dataset_dims

    ctx, _ds = _open_volume(qtbot, tmp_path, plane_indices=CUT)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    monkeypatch.setattr(dataset_dims, "dataset_scale", lambda _ctx: (0.75, None))
    _on(qtbot, viewer)
    assert viewer._sv.inputs.um_per_px == 0.75
    assert any(line.startswith(sv.SPACING_UNKNOWN) for line in viewer._sv.drawn["text"]), viewer._sv.drawn["text"]


def test_the_strips_of_a_projected_frame_have_no_plane_line(qtbot, tmp_path):
    ctx, _ds = _open_volume(qtbot, tmp_path, plane_indices=CUT)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    _on(qtbot, viewer)
    assert viewer._sv.inputs.plane is not None and "plane 6" in viewer._sv.drawn["text"]
    viewer.z_bar().set_view(ZView("max"))                                          # the Z bar's Max projection
    _until(qtbot, lambda: viewer.z_bar().view() == ZView("max") and viewer._sv.inputs.plane is None and viewer._sv.inputs.cuts is not None,
           "the strips of the projected frame were not drawn")
    assert not any(line.startswith("plane ") for line in viewer._sv.drawn["text"])
    assert viewer._sv.inputs.cuts.xz[:, viewer._side // 2].tolist() == _expected_column(_on_show(viewer), len(CUT))     # still the planes


def test_the_corrected_source_says_when_the_strips_are_the_raw_planes(qtbot, tmp_path, monkeypatch):
    ctx, _ds = _open_volume(qtbot, tmp_path, plane_indices=CUT)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    real = _film_side._ref
    monkeypatch.setattr(_film_side, "_ref", lambda *a, tophat, **kw: None if tophat else real(*a, tophat=tophat, **kw))
    viewer._source.setCurrentIndex(viewer._source.findData("Corrected"))
    qtbot.waitUntil(lambda: viewer.loaded_count() == 4, timeout=10000)
    _on(qtbot, viewer)
    assert viewer._sv.inputs.note == sv.RAW_STRIPS
    viewer._source.setCurrentIndex(viewer._source.findData("Raw"))
    qtbot.waitUntil(lambda: viewer.loaded_count() == 4, timeout=10000)
    _drawn(qtbot, viewer)
    assert viewer._sv.inputs.note == ""                                             # Raw was asked for and Raw is shown: nothing to say


def test_a_field_that_cannot_be_read_says_so_and_is_not_read_again(qtbot, tmp_path, monkeypatch):
    ctx, _ds = _open_volume(qtbot, tmp_path, plane_indices=CUT)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    gate, reads = threading.Event(), []

    def refuse(ref, **kw):
        reads.append(ref)
        gate.wait(10)
        return None

    monkeypatch.setattr(frame_load, "field_stack", refuse)
    viewer._sv.box.setChecked(True)
    _until(qtbot, lambda: viewer._sv.inputs is not None and viewer._sv.inputs.message == sv.READING, "no 'reading' sentence while it reads")
    gate.set()
    _until(qtbot, lambda: viewer._sv.inputs.message == sv.UNREADABLE, "the failure was not said")
    assert viewer._sv.inputs.cuts is None
    viewer._show_frame()
    viewer._show_frame()
    assert len(reads) == 1                                                          # a failure is remembered, not retried on every redraw


def test_the_yz_strip_is_left_out_where_the_frame_would_get_too_narrow(qtbot, tmp_path):
    ctx, _ds = _open_volume(qtbot, tmp_path, plane_indices=CUT)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    viewer._frame.setFixedWidth(260)
    _on(qtbot, viewer)
    assert viewer._sv.drawn["yz"] is None and viewer._sv.narrow
    assert _film_side_view.NARROW_TIP in viewer._sv.box.toolTip()
    assert viewer._frame.figure_width() == 260
    viewer._frame.setFixedWidth(640)
    _until(qtbot, lambda: viewer._frame.figure_width() == 640 and viewer._sv.drawn["yz"] is not None, "the wide figure has no YZ strip")
    assert not viewer._sv.narrow and _film_side_view.NARROW_TIP not in viewer._sv.box.toolTip()
    lay = viewer._sv.drawn["layout"]
    left, _top, width, _h = lay["yz"]
    assert left + width <= viewer._frame.figure_width() * viewer._frame.devicePixelRatioF()       # it fits the width it was drawn for
    assert viewer._frame.picture_box().width() <= viewer._frame.width()


def test_a_field_of_one_plane_greys_the_box_with_the_reason(qtbot, tmp_path):
    from review.core.z_bar_view import ONE_PLANE

    ctx, _ds = _open_volume(qtbot, tmp_path, plane_indices=CUT)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    assert viewer._sv.box.isEnabled() and viewer._sv.box.toolTip() == _film_side_view.TIP
    viewer._z = viewer._z.__class__(True, viewer._z.view, viewer._z.plane, 1, viewer._z.numbers, viewer._z.total)
    viewer._sv.sync()
    assert not viewer._sv.box.isEnabled() and viewer._sv.box.toolTip().endswith(ONE_PLANE)
    viewer._sv.box.setChecked(True)
    assert not viewer._sv.active()                                                  # ticked or not, a field of one plane has no strips


@pytest.mark.parametrize("held", ("upright", "sideways"))
def test_a_phone_gets_the_xz_strip_and_the_sheet_says_why_there_is_no_yz(held, qtbot, qapp, tmp_path, phone_layout_on, phone_shell):

    from review.features.tracking import controller
    from tests._screens import pump
    from tests.test_tracking_fits_a_phone import _form, _phone

    with _phone(qtbot, qapp, tmp_path, held, wells=("A01",), depth=len(CUT), plane_indices=CUT, z_step_um=1.0, pixel_size_um=0.75) as phone:
        ctx = phone.ctx
        info = {"handling": "volume", "planes_total": len(CUT), "plane_indices": list(CUT)}
        ctx.state.dataset.pipeline_info["z"] = info
        controller.set_focus(ctx, "A01", 3)
        viewer = ctx.widgets.get("_tr_viewer")
        qtbot.waitUntil(lambda: viewer.loaded_count() == 6, timeout=10000)
        with _form(phone) as page:
            pump(qapp, 20, 100)
            viewer._frame.setFixedWidth(640)             # wide enough for a YZ strip: only the phone form leaves it out
            viewer._sv.box.setChecked(True)
            _drawn(qtbot, viewer)
            assert viewer._phone and viewer._sv.inputs.phone and not viewer._sv.narrow
            assert viewer._sv.drawn["yz"] is None and viewer._sv.drawn["xz"] is not None
            assert viewer._sv.note.text() == sv.PHONE_NOTE and viewer._sv.note.isVisibleTo(viewer)
            assert viewer._sv.inputs.cuts.xz[:, viewer._side // 2].tolist() == _expected_column(_on_show(viewer), len(CUT))


def test_scrubbing_five_frames_starts_at_most_two_reads_and_draws_the_frame_it_stops_on(qtbot, tmp_path, monkeypatch):
    """Each read waits at a gate while the scrubber moves on: a viewer that read every frame it passed would start five; the shared
    reader runs one and keeps one waiting behind it, the newest asked for, and the frame the scrubber stops on is the one drawn."""
    ctx, _ds = _open_volume(qtbot, tmp_path, plane_indices=CUT)
    viewer = _focus(qtbot, ctx, "A01", 3, frames=6)
    _on(qtbot, viewer)
    gate = threading.Event()
    lock = threading.Lock()
    running, peak, images = [0], [0], []
    real = frame_load.field_stack

    def slow(ref, **kw):
        with lock:
            running[0] += 1
            peak[0] = max(peak[0], running[0])
            images.append(getattr(ref, "full_path_str", ref))
        gate.wait(10)
        try:
            return real(ref, **kw)
        finally:
            with lock:
                running[0] -= 1

    monkeypatch.setattr(frame_load, "field_stack", slow)
    before = viewer._sv.reader.started
    for position in (1, 2, 3, 4, 5):
        viewer.set_position(position)
        qtbot.wait(40)
    qtbot.wait(200)
    assert viewer._sv.reader.started - before == 1 and peak[0] == 1, "one read at a time while the scrubber moves"
    gate.set()
    _until(qtbot, lambda: viewer._sv.shown_frame is _on_show(viewer) and viewer._sv.inputs.cuts is not None, "the last frame was not drawn")
    assert viewer._sv.reader.started - before <= 2, f"{viewer._sv.reader.started - before} reads were started for one scrub"
    assert viewer._pos == 5 and viewer._sv.inputs.cuts.xz[:, viewer._side // 2].tolist() == _expected_column(_on_show(viewer), len(CUT))


def test_the_figure_keeps_the_films_scale_bar_over_the_frame(qtbot, tmp_path):
    from review.features.tracking import film_compute

    ctx, _ds = _open_volume(qtbot, tmp_path, plane_indices=CUT)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    _on(qtbot, viewer)
    bar = film_compute.scale_bar(viewer._um_per_px, viewer._side)
    assert bar is not None, "the fixture states a pixel size, so the film has a bar"
    assert viewer._frame._bar == (bar[0], bar[1], viewer._side)
    box = viewer._frame._xy_box
    left, top, width, height = viewer._sv.drawn["layout"]["xy"]
    dpr = viewer._frame.devicePixelRatioF()
    assert (box.left(), box.top(), box.width(), box.height()) == pytest.approx((left / dpr, top / dpr, width / dpr, height / dpr))
    assert box.right() <= viewer._frame.width() + 1 and box.width() < viewer._frame.width(), "the bar sits over the frame, not the strips"


def test_the_toggle_and_the_choice_are_the_pages_state(qtbot, tmp_path):
    ctx, _ds = _open_volume(qtbot, tmp_path, plane_indices=CUT)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    st = ctx.state.feature_slice("tracking")
    assert st.film_side_views is False and not viewer._sv.combo.isVisibleTo(viewer)
    _on(qtbot, viewer)
    assert st.film_side_views is True and viewer._sv.combo.isVisibleTo(viewer)       # the choice is offered once the views are on
    viewer._sv.combo.setCurrentIndex(viewer._sv.combo.findData(sv.MAX))
    assert st.film_side_mode == sv.MAX
    _until(qtbot, lambda: viewer._sv.inputs.cuts.mode == sv.MAX, "the choice did not reach the figure")
    viewer._sv.box.setChecked(False)
    assert st.film_side_views is False and not viewer._sv.reader.held, "the windows are dropped when nothing draws them"
    assert viewer._frame.figure_width() == 0, "the frame alone is drawn again"


def _pixels(image) -> np.ndarray:
    """The ``(h, w, 3)`` colours of *image* read one pixel at a time through Qt (no buffer arithmetic of ours)."""
    return np.array([[[c.red(), c.green(), c.blue()] for c in (image.pixelColor(x, y) for x in range(image.width()))]
                     for y in range(image.height())], dtype=np.uint8)


@pytest.mark.parametrize("side", [49, 50, 51, 52])
def test_the_frame_s_pixels_are_read_whatever_the_row_padding(side):
    from PySide6.QtGui import QImage

    rng = np.random.default_rng(side)
    rgb = np.ascontiguousarray(rng.integers(0, 256, (side, side, 3), dtype=np.uint8))
    image = QImage(rgb.data, side, side, 3 * side, QImage.Format_RGB888).copy()        # what the film's painter returns
    assert np.array_equal(_film_side_view.rgb_of(image), _pixels(image))
    assert np.array_equal(_film_side_view.rgb_of(image), rgb)


def test_the_figure_s_frame_is_the_film_s_own_frame_at_an_odd_window(qtbot, tmp_path, monkeypatch):
    from review.features.tracking import viewer_view

    composed = []
    real = viewer_view._compose

    def spy(*args, **kwargs):
        composed.append(real(*args, **kwargs))
        return composed[-1]

    monkeypatch.setattr(viewer_view, "_compose", spy)
    ctx, _ds = _open_volume(qtbot, tmp_path, plane_indices=CUT)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    _on(qtbot, viewer)
    side = viewer._side
    assert side % 2 == 1 and (3 * side) % 4 != 0, "the window must be one whose rows a QImage pads"
    native = next(im for im in reversed(composed) if im.width() == side)
    assert viewer._sv.inputs.rgb.shape == (side, side, 3)
    assert np.array_equal(viewer._sv.inputs.rgb, _pixels(native)), "the XY panel is not the film's frame, pixel for pixel"


def test_the_figure_is_laid_out_for_a_frame_held_smaller_than_the_film_s_least(qtbot, tmp_path):
    """Beside the brightness row on a sideways phone the frame is narrower than the film's 240 px: a figure drawn 240 px
    wide and squeezed into it would squeeze its labels."""
    ctx, _ds = _open_volume(qtbot, tmp_path, plane_indices=CUT)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    _on(qtbot, viewer)
    label = viewer._frame
    label.hold(146)
    label.resize(146, 146)
    viewer._show_frame()
    assert label._image.width() == round(146 * label._image.devicePixelRatio())
