"""Side views on the Segmentation page, through the real panel builder (CLAUDE.md §7.6, §7.8).

The page is built by ``build_review_image_panel`` on a one-field stack (plane *k* holds ``10 * (k + 1)`` inside a disc and *k*
outside it, so every plane, and every cell of the cut, reads a different number). A test presses the **Side views** button, clicks
the image the way a person does (a real mouse press on the canvas, mapped from image pixels through the axes' own transform), steps
the plane and reads what the figure drew: the strips' pixels, the plane line, the corner text and the status line. Nothing here reads
the compute module's answer back, so a page that computes the right cut and draws another is caught."""

from __future__ import annotations

import re

import numpy as np
import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QWidget

from review.domain.z_view import ZView
from tests.test_zstack_segmentation import DISC5, H5, PLANE_RUN, W5, _grey, _World

THIN = {"x": 0.65, "y": 0.65}



def _reader(w):
    return w.ctx.state.review_image.side_reader


def _held(w):
    """``(key, stack, labels, ids)`` the page's shared reader holds, or ``None``."""
    return _reader(w).data if _reader(w) is not None else None


def _loading(w):
    return _reader(w).loading if _reader(w) is not None else None


def _bridges(w):
    return _reader(w).bridges if _reader(w) is not None else []

def _record(z_step: float | None, pixel=THIN) -> dict:
    return {"format_version": 1, "source_files": [], "tiles": [], "timepoints": {"0": {
        "pixel_size_um": pixel, "z_step_um": z_step, "z_step_acquired_um": z_step, "z_planes": 5, "z_import": "kept",
        "z_plane_indices_kept": None, "z_step_reason": None if z_step else "not stated"}}}


@pytest.fixture
def world(qtbot, tmp_path):
    from review.data import image_discovery as D

    w = _World(qtbot, tmp_path, block=PLANE_RUN, depth=5)
    w.ctx.state.dataset.acquisition_record = _record(0.2)      # 0.2 µm planes under 0.65 µm pixels: thin, so stretched
    yield w
    _join_reads(w)
    D.invalidate_decode_cache()


def _join_reads(w):
    """A read still going when its test ends reads files that are gone: let it land (or give up) first."""
    from review.features.image_browser.review_image import _side_views_page as page

    page.wait_for_reads(w.ctx)


def _until(w, condition, what, timeout=10000):
    """Wait for *condition*, and fail on an assertion naming *what* when it never holds (a bare ``waitUntil`` fails with a timeout
    that names nothing, which is how a broken page and a slow machine look alike)."""
    from pytestqt.exceptions import TimeoutError as QtTimeout

    timed_out = False
    try:
        w.qtbot.waitUntil(condition, timeout=timeout)
    except QtTimeout:
        timed_out = True
    assert not timed_out and condition(), f"never happened: {what}"


def _button(w):
    return w.ctx.widgets.get("_review_image_side_btn")


def _canvas(w):
    return w.ctx.widgets.get("_review_image_side_canvas")


def _drawn(w):
    return _canvas(w)._side_drawn


def _turn_on(w):
    _button(w).click()
    _until(w, lambda: _held(w) is not None
           and getattr(_canvas(w), "_side_drawn", None) is not None and _canvas(w)._side_drawn["xz"] is not None,
           "the stack was read and the strips drawn")
    w.qtbot.wait(50)


def _click_image(w, x, y):
    """Press the mouse on the canvas where image pixel ``(x, y)`` is, found through the XY axes' own transform."""
    canvas = _canvas(w)
    px, py = _drawn(w)["xy"].transData.transform((x, y))
    QTest.mouseClick(canvas, Qt.LeftButton, Qt.NoModifier, QPoint(int(round(px)), int(round(canvas.height() - py))))
    w.qtbot.wait(30)


def _strip(ax):
    """The RGB the strip shows, as an array."""
    return np.asarray(ax.images[0].get_array())


def _text(w):
    return "\n".join(_drawn(w)["text"])


def _plane_line(ax, horizontal: bool):
    """The data coordinate of a strip's plane line (the one that spans the strip the other way from the crosshair's)."""
    for line in ax.lines:
        xs, ys = line.get_xdata(), line.get_ydata()
        if horizontal and len(set(ys)) == 1 and len(set(xs)) > 1:
            return float(ys[0])
        if not horizontal and len(set(xs)) == 1 and len(set(ys)) > 1:
            return float(xs[0])
    raise AssertionError("no plane line in the strip")


def test_the_button_swaps_the_image_for_the_figure_and_the_strips_are_the_cut_through_the_click(world):
    w = world
    assert not _canvas(w).isVisible() and w.ctx.runtime.review_image.canvas.isVisible()
    _turn_on(w)
    assert _canvas(w).isVisible() and not w.ctx.runtime.review_image.canvas.isVisible()
    _click_image(w, 25, 20)                                  # inside the disc (rows 15..24, columns 20..31)
    drawn = _drawn(w)
    xz = _strip(drawn["xz"])
    assert xz.shape[:2] == (5, W5)
    # Plane k reads 10 (k + 1) in the disc and k outside it. Rules out a strip cut at the wrong row (the disc is only at rows
    # 15..24, so a cut at row 0 reads k everywhere) and a transposed one.
    for k in range(5):
        assert xz[k, 25, 0] == _grey(10 * (k + 1)), f"plane {k}, x 25 is in the disc"
        assert xz[k, 5, 0] == _grey(k), f"plane {k}, x 5 is outside it"
    yz = _strip(drawn["yz"])
    assert yz.shape[:2] == (H5, 5)
    assert yz[20, 3, 0] == _grey(40) and yz[2, 3, 0] == _grey(3)
    assert w.status.startswith("Side views cut through x 26, y 21. Click the image to move the cut; , and . change the plane.")
    # A click elsewhere moves the cut: a page that ignored it would still show the disc at x = 25.
    _click_image(w, 25, 5)                                   # above the disc
    xz = _strip(_drawn(w)["xz"])
    assert [int(xz[k, 25, 0]) for k in range(5)] == [_grey(k) for k in range(5)]
    assert w.status.startswith("Side views cut through x 26, y 6.")


def test_max_mode_shows_the_brightest_value_over_the_region_whatever_the_crosshair_is_on(world):
    w = world
    _turn_on(w)
    _click_image(w, 25, 5)                                   # a cut here misses the disc
    mode = w.ctx.widgets.get("_review_image_side_mode")
    assert [mode.itemText(i) for i in range(mode.count())] == ["Cut through the crosshair", "Max over the shown region"]
    mode.setCurrentIndex(1)
    w.qtbot.wait(50)
    xz = _strip(_drawn(w)["xz"])
    # The maximum over every row: the disc is in it although the crosshair row is not. Rules out a cut taken at y = 5.
    assert [int(xz[k, 25, 0]) for k in range(5)] == [_grey(10 * (k + 1)) for k in range(5)]
    assert w.status.startswith(f"Side views show the brightest value over x 1–{W5}, y 1–{H5}.")
    assert "Click the image" not in w.status


def test_the_stretch_is_printed_and_is_what_the_strip_is_drawn_with(world):
    w = world
    _turn_on(w)
    text = _text(w)
    match = re.search(r"Z stretched ×(\d+)", text)
    assert match, text
    factor = int(match.group(1))
    assert "true: 0.2 µm per plane" in text
    # What is on the screen: the XZ axes' pixel height is the stretched strip, so at true scale it is 1 / factor of it. The printed
    # factor must be the smallest whole one that reaches 96 px, read from the picture and not from the rule's own code.
    thick = _drawn(w)["xz"].get_window_extent().height
    true = thick / factor
    assert factor > 1, "0.2 µm planes are far too thin at true scale"
    assert true * factor >= 96 - 1, f"the strip is {thick:.0f} px, under the 96 px floor"
    assert true * (factor - 1) < 96, f"×{factor - 1} would already have reached 96 px (true scale is {true:.1f} px)"
    # The ticks name the planes by number, from 1.
    assert [t.get_text() for t in _drawn(w)["xz"].get_yticklabels()] == ["1", "3", "5"]


def test_a_dataset_with_neither_size_recorded_names_both(world):
    """The strips and the 3-D view name what is missing by one rule (``side_views.unknown_scale_head``). Wrong implementation: the
    page leaves the pixel size out of what it hands the figure, which then says only the Z spacing is unknown, or says both are
    when the pixel size is recorded (the test above)."""
    w = world
    w.ctx.state.dataset.acquisition_record = _record(None, pixel=None)
    w.ctx.state.dataset.pipeline_info.get("z", {}).pop("pixel_size_um", None)
    _turn_on(w)
    assert re.search(r"^Pixel size and Z spacing unknown: planes drawn ×\d+$", _text(w), re.M), _text(w)


def test_a_dataset_with_no_recorded_z_step_says_so_and_does_not_stretch(world):
    w = world
    w.ctx.state.dataset.acquisition_record = _record(None)
    _turn_on(w)
    match = re.search(r"^Z spacing unknown: planes drawn ×(\d+)", _text(w), re.M)        # the pixel size is recorded
    assert match, _text(w)
    assert "stretched" not in _text(w) and "true scale" not in _text(w) and "µm" not in _text(w)
    # One plane is one image pixel tall, stretched by the same 96 px rule: the printed factor is the picture's.
    factor = int(match.group(1))
    thick = _drawn(w)["xz"].get_window_extent().height
    assert factor > 1 and thick / factor * factor >= 96 - 1 and thick / factor * (factor - 1) < 96


def test_the_plane_line_follows_the_z_bar(world):
    w = world
    _turn_on(w)
    top = _drawn(w)["xz"].get_ylim()[0]
    w.ctx.state.image_view.set_z_view(ZView("plane", 3))
    w.wait_for_frame()
    w.qtbot.wait(50)
    # Plane index 3 is the fourth of five: its line is at 3.5 planes' height. A line left at the measured plane (index 1) or at
    # the strip's edge reads another number.
    assert _plane_line(_drawn(w)["xz"], horizontal=True) == pytest.approx(3.5 / 5 * top)
    assert _plane_line(_drawn(w)["yz"], horizontal=False) == pytest.approx(3.5 / 5 * top)
    assert "plane 4" in _text(w)


def test_zoom_narrows_the_region_the_strips_cover(world):
    from review.features.image_browser.review_image.display_view import review_image_zoom_step

    w = world
    _turn_on(w)
    _click_image(w, 25, 20)
    for _ in range(3):
        review_image_zoom_step(w.ctx, +1)
    w.qtbot.wait(50)
    drawn = _drawn(w)
    lo, hi = drawn["xz"].get_xlim()
    assert hi - lo < W5 and lo <= 25 <= hi                   # fewer columns, still around the crosshair
    assert _strip(drawn["xz"]).shape[1] == round(hi - lo)    # and the strip holds exactly those columns
    assert drawn["xy"].get_xlim() == drawn["xz"].get_xlim()  # the strip shares the image's x scale


def test_the_button_is_absent_for_2d_data(qtbot, tmp_path):
    flat = _World(qtbot, tmp_path, block=None, depth=1)
    assert flat.ctx.widgets.get("_review_image_side_btn").isHidden(), "a dataset of 2-D images has no Side views button"


def test_a_field_of_one_plane_has_the_button_disabled_with_the_bars_sentence(qtbot, tmp_path):
    from review.core.z_bar_view import ONE_PLANE

    one = _World(qtbot, tmp_path, block=PLANE_RUN, depth=1)
    btn = one.ctx.widgets.get("_review_image_side_btn")
    assert not btn.isHidden() and not btn.isEnabled() and btn.toolTip() == ONE_PLANE


def test_a_phone_draws_the_xz_strip_only_and_the_controls_sheet_says_why(world):
    """The phone's form is put on by the phone shell (``PhoneShell.set_on`` adapts every declared widget through the registry), and
    the sentence is read where a person reads it: in the ⚙ Controls sheet the shell opens, not on the page."""
    from core import phone_layout
    from ui.phone_shell import PhoneHandles, PhoneShell

    w = world
    note = w.ctx.widgets.get("_review_image_side_note")
    from PySide6.QtWidgets import QHBoxLayout

    frame = w.window.centralWidget()
    top = QWidget(frame)                              # the title bar's band the shell mounts its strip beside, as ``allwell`` does
    QHBoxLayout(top)
    frame.layout().insertWidget(0, top)
    shell = PhoneShell(w.window, PhoneHandles(band=top, band_roots=lambda: [frame]))
    shell._sweep_timer.stop()
    try:
        shell.set_on(True)
        _turn_on(w)
        drawn = _drawn(w)
        assert drawn["xz"] is not None and drawn["yz"] is None
        assert any("Z stretched" in t.get_text() for t in drawn["xz"].texts), "the stretch is printed in the strip's corner"
        assert shell.open_controls(), "the page has a control band the sheet can take"
        w.qtbot.wait(300)
        sentence = "Side view: XZ under the image (YZ needs a wider screen)"
        from PySide6.QtWidgets import QLabel

        shown = [lbl for lbl in shell._sheet.findChildren(QLabel) if lbl.text() == sentence]
        assert len(shown) == 1 and shown[0].isVisibleTo(shell._sheet), "the sentence is in the Controls sheet, shown"
        shell.close_controls(now=True)
        shell.set_on(False)
        w.qtbot.wait(50)
        assert _drawn(w)["yz"] is not None and note.isHidden()
    finally:
        shell.set_on(False)                            # the shell's own exit restyles the application back to the desk's sheet,
        phone_layout.set_on(False)                     # which the bare flag below leaves in its phone form for the next file


def test_follow_selected_cell_puts_the_crosshair_on_the_cell_and_a_click_is_not_undone(world):
    from review.core import cell_focus

    w = world
    ri = w.ctx.state.review_image
    _turn_on(w)
    _click_image(w, 3, 3)
    cell_focus.focus_cell(w.ctx, "A01", "F001", "0", 1)
    w.refresh()
    w.qtbot.wait(50)
    # The mask's one cell (id 1) is the disc; its centroid is the disc's centre. Rules out a crosshair left where the click put it.
    rows = (DISC5[0].start + DISC5[0].stop - 1) / 2
    cols = (DISC5[1].start + DISC5[1].stop - 1) / 2
    assert abs(ri.side_x - cols) <= 1 and abs(ri.side_y - rows) <= 1
    _click_image(w, 3, 3)
    w.refresh()
    assert (ri.side_x, ri.side_y) == (3, 3), "a redraw with the same cell focused must not move the crosshair back"
    w.ctx.widgets.get("_review_image_side_follow").setChecked(False)
    cell_focus.focus_cell(w.ctx, "A01", "F001", "0", 1)
    w.refresh()
    assert (ri.side_x, ri.side_y) == (3, 3), "with Follow off the crosshair stays where it is"


# ── a whole-volume run: the label volume is outlined in the strips ───────────────────────────────────────────────

VOLUME = {"handling": "volume", "planes_total": 5, "plane_indices": [0, 1, 2, 3, 4], "page0_wells": [], "z_step_um": 0.2,
          "pixel_size_um": 0.65}


@pytest.fixture
def volume_world(qtbot, tmp_path):
    import tifffile

    from review.data import image_discovery as D

    w = _World(qtbot, tmp_path, block=VOLUME, depth=5)
    labels = np.zeros((5, H5, W5), np.uint16)
    labels[1:4][:, DISC5[0], DISC5[1]] = 1                    # cell 1: the disc, planes 2 to 4
    labels[0:2, 2:8, 2:8] = 2                                 # cell 2: a corner block, planes 1 and 2
    tifffile.imwrite(w.mask_path, labels, photometric="minisblack", metadata={"axes": "ZYX"})
    D.invalidate_decode_cache()
    w.ctx.state.dataset.acquisition_record = _record(0.2)
    w.refresh()
    yield w
    _join_reads(w)
    D.invalidate_decode_cache()


def _outlines(ax):
    """``{ink: count}`` of the contour outlines drawn in a strip, the ink as a hex string."""
    from matplotlib.colors import to_hex

    inks: dict = {}
    for coll in ax.collections:
        for colour in coll.get_edgecolor()[:1]:
            inks[to_hex(colour)] = inks.get(to_hex(colour), 0) + 1
    return inks


def test_the_cell_the_cut_passes_through_is_outlined_in_the_strips_in_the_app_s_ink(volume_world):
    from ui import theme

    w = volume_world
    _turn_on(w)
    _click_image(w, 25, 20)                                   # through the disc (cell 1)
    ink = theme.Colors.cell_outline.lower()
    assert _outlines(_drawn(w)["xz"]) == {ink: 1}, "one outline: cell 1's cut, in the outline ink"
    assert _outlines(_drawn(w)["yz"]) == {ink: 1}
    _click_image(w, 40, 35)                                   # through no cell at all
    assert _outlines(_drawn(w)["xz"]) == {} and _outlines(_drawn(w)["yz"]) == {}
    _click_image(w, 25, 20)
    # Max mode outlines nothing: the brightest values of many cells make one picture that is no cell's cut.
    w.ctx.widgets.get("_review_image_side_mode").setCurrentIndex(1)
    w.qtbot.wait(50)
    assert _outlines(_drawn(w)["xz"]) == {}


def test_the_focused_cell_is_outlined_in_the_accent(volume_world):
    from ui import theme

    from review.core import cell_focus

    w = volume_world
    _turn_on(w)
    cell_focus.focus_cell(w.ctx, "A01", "F001", "0", 1)
    w.refresh()
    w.qtbot.wait(50)
    # Follow centred the crosshair on cell 1, so its cut is in the strip, in the accent and not the plain outline ink.
    assert _outlines(_drawn(w)["xz"]) == {theme.Colors.accent.lower(): 1}


def _two_cells_on_one_row(w, second_included=True):
    """Cell 1 (the disc, planes 2 to 4, columns 20-31) and cell 2 (rows 17-22, columns 36-43, planes 1 and 2): one cut at y = 20 passes
    through both, and the results hold both (cell 2 deleted by hand, as the Delete cell tool does, when *second_included* is false)."""
    import tifffile

    from review.data import image_discovery as D

    labels = np.zeros((5, H5, W5), np.uint16)
    labels[1:4][:, DISC5[0], DISC5[1]] = 1
    labels[0:2, 17:23, 36:44] = 2
    tifffile.imwrite(w.mask_path, labels, photometric="minisblack", metadata={"axes": "ZYX"})
    csv = w.mask_path.parent / "A01.csv"
    csv.write_text("well,fov,timepoint,timepoint_hours,channel,nucleus_id,area_px,gfp_mean_intensity\n"
                   "A01,F001,0,0.0,gfp,1,120,25.0\nA01,F001,0,0.0,gfp,2,48,25.0\n")
    D.invalidate_decode_cache()
    w.ctx.state.repo.load_well("A01", csv)
    ri = w.ctx.state.review_image
    ri.clear_caches()
    if not second_included:
        w.ctx.runtime.review.included_overrides = {("A01", "F001", "0", "2"): 0}
        ri.override_version += 1
    w.refresh()


def test_two_included_cells_on_one_cut_are_both_outlined_and_the_focused_one_is_the_accent(volume_world):
    from ui import theme

    from review.core import cell_focus

    w = volume_world
    _two_cells_on_one_row(w)
    _turn_on(w)
    _click_image(w, 25, 20)
    ink = theme.Colors.cell_outline.lower()
    assert _outlines(_drawn(w)["xz"]) == {ink: 2}, "cell 1's cut and cell 2's, each in the outline ink"
    assert _outlines(_drawn(w)["yz"]) == {ink: 1}, "the YZ cut at x = 25 passes through cell 1 only"
    cell_focus.focus_cell(w.ctx, "A01", "F001", "0", 2)
    w.refresh()
    w.qtbot.wait(60)
    # Follow moved the crosshair to cell 2, which the focus makes the accent; cell 1 stays in the ink, so a strip that outlined only
    # the focused cell, or only the first, or both in one ink, is not this.
    assert _outlines(_drawn(w)["xz"]) == {ink: 1, theme.Colors.accent.lower(): 1}


def test_a_cell_the_results_leave_out_is_not_outlined_in_a_strip(volume_world):
    """Cell 2 is on the cut but was deleted by hand (an override of 0): the image does not outline it and nor do the strips (a cell outlined in one
    view and not the other would read as two different segmentations). It is on planes 1 and 2, the shown plane being another, so a
    strip that took the shown plane's verdicts would not know it at all."""
    from ui import theme

    w = volume_world
    _two_cells_on_one_row(w, second_included=False)
    _turn_on(w)
    _click_image(w, 25, 20)
    assert _outlines(_drawn(w)["xz"]) == {theme.Colors.cell_outline.lower(): 1}, "cell 1 only"


def test_a_cell_deleted_while_side_views_are_on_loses_its_strip_outline(volume_world):
    """The included verdicts are kept per field and edit (``override_version``). Wrong implementation: verdicts kept per field only,
    so a cell deleted elsewhere stays outlined in the strips."""
    w = volume_world
    _two_cells_on_one_row(w)
    _turn_on(w)
    _click_image(w, 25, 20)
    assert sum(_outlines(_drawn(w)["xz"]).values()) == 2
    ri = w.ctx.state.review_image
    w.ctx.runtime.review.included_overrides = {("A01", "F001", "0", "2"): 0}
    ri.override_version += 1
    w.refresh()
    w.qtbot.wait(60)
    assert sum(_outlines(_drawn(w)["xz"]).values()) == 1, "cell 2 was deleted: only cell 1 is outlined"


def test_the_ui_thread_never_walks_the_label_volume(volume_world, monkeypatch):
    """The distinct ids of the label volume are found on the worker and kept with the stack; a pass over every voxel on the UI thread
    froze the page for a second and more on a real volume. Wrong implementation: ``np.unique`` of the volume in the redraw."""
    import threading

    w = volume_world
    _two_cells_on_one_row(w)
    seen = []
    real = np.unique

    def unique(arr, *a, **k):
        if threading.current_thread() is threading.main_thread() and np.ndim(arr) >= 3:
            seen.append(np.shape(arr))
        return real(arr, *a, **k)

    monkeypatch.setattr(np, "unique", unique)
    _turn_on(w)
    _click_image(w, 25, 20)
    w.ctx.state.review_image.override_version += 1
    w.refresh()
    w.qtbot.wait(60)
    assert seen == [], f"np.unique over a volume on the UI thread: {seen}"
    assert list(_held(w)[3]) == [0, 1, 2], "the ids came with the stack"
    assert sum(_outlines(_drawn(w)["xz"]).values()) == 2


# ── what the strip area says when it has no strips (Q180) ────────────────────────────────────────────────────────

def _say_in_figure(w):
    return [t.get_text() for t in _canvas(w).figure.texts]


def _wait_sentence(w, sentence):
    _until(w, lambda: w.status.startswith(sentence), f"the status line says {sentence!r}")
    w.qtbot.wait(30)


def test_a_stack_that_will_not_decode_says_so_once_and_is_not_read_again(world, monkeypatch):
    from review.data import frame_load

    calls = []
    monkeypatch.setattr(frame_load, "field_stack", lambda ref, **kw: calls.append(ref) or None)
    w = world
    _button(w).click()
    _until(w, lambda: len(calls) >= 1, "the stack was read")
    w.qtbot.wait(400)                                        # long enough for a loop of re-reads to show itself
    assert w.status.startswith("This field's stack could not be read.")
    assert "This field's stack could not be read." in _say_in_figure(w)
    assert _drawn(w)["xz"] is None
    first = len(calls)
    assert first == 1, f"the stack was read {first} times"
    for _ in range(3):                                       # every redraw of the page, the way a click or a plane step makes one
        w.refresh()
        w.qtbot.wait(60)
    assert len(calls) == first, "a field whose stack failed is not read again on every redraw"
    assert w.status.startswith("This field's stack could not be read.")


def test_while_the_stack_is_read_the_figure_and_the_status_line_say_so(world, monkeypatch):
    import threading

    from review.data import frame_load

    gate = threading.Event()
    real = frame_load.field_stack
    monkeypatch.setattr(frame_load, "field_stack", lambda ref, **kw: (gate.wait(10), real(ref, **kw))[1])
    w = world
    _button(w).click()
    _wait_sentence(w, "Reading the stack…")
    assert "Reading the stack…" in _say_in_figure(w) and _drawn(w)["xz"] is None
    gate.set()
    _until(w, lambda: _held(w) is not None, "the stack was read")
    w.qtbot.wait(50)
    assert _drawn(w)["xz"] is not None and "Reading the stack…" not in _say_in_figure(w)
    assert w.status.startswith("Side views cut through")


def test_a_stack_the_image_does_not_match_is_not_cut(world, monkeypatch):
    from review.data import frame_load

    monkeypatch.setattr(frame_load, "field_stack", lambda ref, **kw: np.zeros((5, H5 + 3, W5 + 3), np.uint16))
    w = world
    _button(w).click()
    _wait_sentence(w, "The stack does not match the image shown.")
    assert "The stack does not match the image shown." in _say_in_figure(w) and _drawn(w)["xz"] is None


def test_an_unevenly_cut_dataset_shows_no_strips_and_reads_nothing(world, monkeypatch):
    from review.data import frame_load

    calls = []
    real = frame_load.field_stack
    monkeypatch.setattr(frame_load, "field_stack", lambda ref, **kw: calls.append(ref) or real(ref, **kw))
    w = world
    record = _record(0.2)
    record["timepoints"]["0"].update(z_plane_indices_kept=[2, 4, 7], z_planes=8)
    w.ctx.state.dataset.acquisition_record = record
    _button(w).click()
    sentence = "Side views need evenly spaced planes; this dataset keeps planes 3, 5, 8."
    _wait_sentence(w, sentence)
    assert sentence in _say_in_figure(w) and _drawn(w)["xz"] is None
    assert calls == [] and _loading(w) is None, "no stack is read for a cut the strips cannot describe"


# ── a second field: the strips are the shown field's, whenever a read lands ──────────────────────────────────────

def _second_field(w, tmp_path):
    """Field F002, whose disc reads ``10 * (k + 1) + 3`` on plane *k* (F001's reads ``10 * (k + 1)``), offered in the field menu."""
    import tifffile

    from review.core.ui_helpers import set_combo_values
    from review.data import image_discovery as D

    arr = np.zeros((5, H5, W5), np.uint16)
    for k in range(5):
        arr[k] = k
        arr[k][DISC5] = 10 * (k + 1) + 3
    path = tmp_path / "A01_GFP_F002_0.tif"
    tifffile.imwrite(path, arr, photometric="minisblack", metadata={"axes": "ZYX"})
    pv = w.ctx.state.preview
    pv.fluor[("F002", "0")] = D.ImgRef(disk_path=path)
    pv.mask[("F002", "0")] = pv.mask[("F001", "0")]
    menu = w.ctx.widgets.get("_review_image_fov_menu")
    w.R._offer(menu, ["F001", "F002"], set_combo_values)
    return menu


def _disc_values(w):
    xz = _strip(_drawn(w)["xz"])
    return [int(xz[k, 25, 0]) for k in range(5)]


def test_moving_to_another_field_draws_that_fields_strips_not_the_last_ones(world, tmp_path):
    w = world
    menu = _second_field(w, tmp_path)
    _turn_on(w)
    _click_image(w, 25, 20)
    assert _disc_values(w) == [_grey(10 * (k + 1)) for k in range(5)]
    menu.setCurrentIndex(1)                                  # F002
    _until(w, lambda: (_held(w) or (None,))[0] is not None
           and "F002" in _held(w)[0], "F002's stack was read")
    w.qtbot.wait(60)
    _click_image(w, 25, 20)
    assert _disc_values(w) == [_grey(10 * (k + 1) + 3) for k in range(5)], "the strips are F002's, not F001's left over"


def test_a_read_that_lands_after_the_field_changed_is_not_drawn(world, tmp_path, monkeypatch):
    import threading

    from review.data import frame_load

    w = world
    menu = _second_field(w, tmp_path)
    gate = threading.Event()
    real = frame_load.field_stack
    reads = []

    def read(ref, **kw):
        reads.append(str(ref.full_path_str))
        if "F001" in reads[-1]:
            gate.wait(10)
        return real(ref, **kw)

    monkeypatch.setattr(frame_load, "field_stack", read)
    _button(w).click()                                       # F001's read starts and waits at the gate
    _until(w, lambda: _loading(w) is not None, "F001's read started", 5000)
    menu.setCurrentIndex(1)                                  # F002 is shown; its own read is not gated
    _until(w, lambda: (_held(w) or (None,))[0] is not None, "F002's stack was read")
    w.qtbot.wait(60)
    gate.set()                                               # F001's read lands now, over a page that shows F002
    _until(w, lambda: not _bridges(w), "F001's late read landed")
    w.qtbot.wait(60)
    assert "F002" in _held(w)[0]
    # F001's late result was dropped, so nothing had to put F002 back: a result stored over the shown field would have had F002
    # read a second time.
    assert [("F002" in r) for r in reads].count(True) == 1 and [("F001" in r) for r in reads].count(True) == 1
    _click_image(w, 25, 20)
    assert _disc_values(w) == [_grey(10 * (k + 1) + 3) for k in range(5)]


# ── the tools that act on the image ──────────────────────────────────────────────────────────────────────────────

def test_delete_and_crop_and_their_scopes_are_greyed_with_the_reason_while_side_views_show(volume_world):
    w = volume_world
    names = ("_review_image_delete_btn", "_review_image_crop_btn", "_review_delete_scope_btn", "_review_crop_scope_btn")
    reason = "Not available while side views are shown."
    widgets = [w.ctx.widgets.get(n) for n in names]
    before = [(b.isEnabled(), b.toolTip()) for b in widgets]
    assert before[0][0] and before[1][0], "the volume's tools are on before side views"
    _turn_on(w)
    for _ in range(2):                                       # a refresh (a click, a plane step) must not hand them back
        _click_image(w, 25, 20)
        w.refresh()
        w.qtbot.wait(40)
        for name, b in zip(names, widgets, strict=True):
            assert not b.isEnabled() and b.toolTip() == reason, name
    QTest.mouseClick(widgets[0], Qt.LeftButton)              # pressing a greyed tool does nothing
    assert not widgets[0].isChecked()
    _button(w).click()                                       # side views off: the tools are what they were
    w.qtbot.wait(60)
    assert [(b.isEnabled(), b.toolTip()) for b in widgets] == before


# ── the strips follow the Stage ──────────────────────────────────────────────────────────────────────────────────

def test_the_strips_are_cut_from_the_stage_the_image_shows_not_always_the_raw_stack(volume_world):
    """A whole-volume run writes a corrected stack beside the raw one. The XY image shows the Stage (Corrected by default), so the
    strip row at the plane line must hold the very pixel the XY image holds there."""
    import tifffile

    from review.data import image_discovery as D

    w = volume_world
    corrected = np.zeros((5, H5, W5), np.uint16)
    for k in range(5):
        corrected[k] = k
        corrected[k][DISC5] = 10 * (k + 1) + 7                # the raw stack reads 10 (k + 1) there
    tifffile.imwrite(w.tophat_path, corrected, photometric="minisblack", metadata={"axes": "ZYX"})
    D.invalidate_decode_cache()
    w.ctx.state.review_image.clear_caches()
    w.ctx.state.image_view.set_z_view(ZView("plane", 2))
    w.refresh()
    w.wait_for_frame()
    _turn_on(w)
    _click_image(w, 25, 20)
    xz = _strip(_drawn(w)["xz"])
    image_pixel = w.ctx.runtime.review_image.base_rgb[20, 25]
    assert int(image_pixel[0]) == _grey(37), "the XY image shows the corrected plane"
    assert int(xz[2, 25, 0]) == _grey(37) and tuple(xz[2, 25]) == tuple(image_pixel), "and so does the strip, at the plane line"
    assert [int(xz[k, 25, 0]) for k in range(5)] == [_grey(10 * (k + 1) + 7) for k in range(5)]
    # Raw is a Stage too: with it chosen, the strip is the raw stack.
    w.ctx.state.review_image.image_source = "raw"
    w.ctx.state.review_image.clear_caches()
    w.refresh()
    _until(w, lambda: _held(w) is not None, "the stack was read")
    w.qtbot.wait(60)
    assert [int(_strip(_drawn(w)["xz"])[k, 25, 0]) for k in range(5)] == [_grey(10 * (k + 1)) for k in range(5)]


# ── where the strips cannot be the Stage's, they are the raw planes and say so (Q183) ────────────────────────────

RAW = "Strips show the raw planes: this run kept no corrected stack."


def _in_figure(w):
    return RAW in "\n".join(_drawn(w)["text"]) or any(RAW in t.get_text() for t in _drawn(w)["xz"].texts)


def test_a_run_with_no_corrected_stack_draws_the_raw_planes_and_says_so_on_the_figure_and_the_status_line(world):
    """A plane run saves one corrected plane, not a stack, so the Corrected Stage has no planes to cut. Wrong implementation: strips
    of raw planes that say nothing, which is what the page did."""
    w = world
    _turn_on(w)
    assert [int(_strip(_drawn(w)["xz"])[k, 25, 0]) for k in range(5)] == [_grey(10 * (k + 1)) for k in range(5)]
    assert RAW in _drawn(w)["text"], "on the figure"
    assert RAW in w.status and w.status.startswith("Side views cut through x"), w.status
    # The Raw Stage is what the strips are: nothing to say. Wrong implementation: a note that is always there.
    w.ctx.state.review_image.image_source = "raw"
    w.ctx.state.review_image.clear_caches()
    w.refresh()
    _until(w, lambda: _held(w) is not None, "the stack was read")
    w.qtbot.wait(60)
    assert RAW not in _drawn(w)["text"] and RAW not in w.status


def test_a_projection_draws_the_raw_planes_and_says_so(world):
    w = world
    _turn_on(w)
    w.ctx.state.image_view.set_z_view(ZView("max"))          # a projection reads the raw member; Stage is put to Raw for it
    w.wait_for_frame()
    w.qtbot.wait(80)
    assert w.ctx.state.review_image.image_source == "raw"
    assert RAW in _drawn(w)["text"] and RAW in w.status


RAW_MEASURED = "Strips show the raw planes: this run's corrected stack holds only the planes it measured."
UNPLACED = "No cell outlines: the label stack's planes could not be matched to this stack's."


def _strided_world(qtbot, tmp_path, *, label_planes=(0, 2, 4), tagged=True):
    """A whole-volume run with a stride of 2 over five planes: the raw member holds every plane, the corrected stack and the labels
    only the measured planes 1, 3 and 5 (indices 0, 2, 4), each member recording them as the pipeline writes them."""
    import tifffile

    from pipeline.zstack import write_stack
    from review.data import image_discovery as D

    block = dict(VOLUME, plane_indices=[0, 2, 4])
    tmp_path.mkdir(parents=True, exist_ok=True)
    w = _World(qtbot, tmp_path, block=block, depth=5)
    corrected = np.zeros((3, H5, W5), np.uint16)
    corrected[:, DISC5[0], DISC5[1]] = 99
    write_stack(w.tophat_path, corrected, z_step_um=0.4, plane_indices=[0, 2, 4])
    labels = np.zeros((len(label_planes), H5, W5), np.uint16)
    labels[:, DISC5[0], DISC5[1]] = 1
    if tagged:
        write_stack(w.mask_path, labels, z_step_um=0.4, plane_indices=list(label_planes))
    else:
        tifffile.imwrite(w.mask_path, labels, photometric="minisblack", metadata={"axes": "ZYX"})
    D.invalidate_decode_cache()
    w.ctx.state.dataset.acquisition_record = _record(0.2)
    w.refresh()
    return w


def _outlined_planes(ax) -> set[int]:
    """The strip rows (planes, 0-based) the outlines drawn in an XZ strip pass through: every contour vertex's row, rounded."""
    rows: set[int] = set()
    for coll in ax.collections:
        for path in coll.get_paths():
            rows |= {int(round(float(y))) for y in path.vertices[:, 1]}
    return rows


def test_a_strided_volume_whose_corrected_stack_holds_fewer_planes_draws_the_raw_planes_and_says_so(qtbot, tmp_path):
    """The run kept a corrected stack, of the three planes it measured: the strips are the five raw planes, and the note says the
    corrected stack holds the measured planes only (not that there is none). The labels of the three measured planes are placed on
    the raw stack's pages 0, 2 and 4 and the cell is outlined there and only there. Wrong implementations: outlines dropped because
    the label stack is three pages against five (what the page did), or the three label pages laid on raw pages 0, 1 and 2."""
    from ui import theme

    from review.data import image_discovery as D

    w = _strided_world(qtbot, tmp_path)
    try:
        _turn_on(w)
        _click_image(w, 25, 20)
        assert [int(_strip(_drawn(w)["xz"])[k, 25, 0]) for k in range(5)] == [_grey(10 * (k + 1)) for k in range(5)]
        assert RAW_MEASURED in _text(w) and RAW_MEASURED in w.status and RAW not in w.status
        labels = _held(w)[2]
        assert labels.shape == (5, H5, W5)
        assert [bool(labels[k][DISC5[0], DISC5[1]].all()) for k in range(5)] == [True, False, True, False, True]
        assert not labels[[1, 3]].any(), "a plane the run did not measure carries no cell"
        xz = _drawn(w)["xz"]
        assert _outlines(xz) == {theme.Colors.cell_outline.lower(): 1}
        # Each measured plane's outline is a box around its row, so its vertices reach the row above or below by half a pixel: the
        # rows reached are 0 to 4, but the islands are three, one per measured plane, and plane 1 and 3 hold no vertex at their centre.
        paths = [p for coll in xz.collections for p in coll.get_paths()]
        islands = sum(len(p.to_polygons()) for p in paths)
        assert islands == 3, islands
        assert UNPLACED not in w.status
    finally:
        _join_reads(w)
        D.invalidate_decode_cache()


def test_a_label_stack_whose_planes_are_not_the_stack_s_says_so_and_outlines_nothing(qtbot, tmp_path):
    """Labels recording planes 0, 2 and 6 (a plane the five-plane stack does not hold), and labels of three pages that record no
    planes at all: neither can be placed, so no outline is drawn and the figure and the status line say why."""
    from review.data import image_discovery as D

    for kwargs in ({"label_planes": (0, 2, 6)}, {"tagged": False}):
        w = _strided_world(qtbot, tmp_path / str(len(kwargs)) / ("t" if kwargs.get("tagged", True) else "u"), **kwargs)
        try:
            _turn_on(w)
            _click_image(w, 25, 20)
            assert _held(w)[2] is None and _outlines(_drawn(w)["xz"]) == {}
            assert UNPLACED in _text(w) and UNPLACED in w.status, kwargs
        finally:
            _join_reads(w)
            D.invalidate_decode_cache()


def test_a_corrected_stack_that_holds_the_planes_needs_no_note(volume_world):
    import tifffile

    from review.data import image_discovery as D

    w = volume_world
    tifffile.imwrite(w.tophat_path, np.full((5, H5, W5), 5, np.uint16), photometric="minisblack", metadata={"axes": "ZYX"})
    D.invalidate_decode_cache()
    w.ctx.state.review_image.clear_caches()
    w.refresh()
    _turn_on(w)
    assert RAW not in _drawn(w)["text"] and RAW not in w.status


def test_the_phone_draws_the_note_in_the_xz_strip(world):
    from core import phone_layout
    from ui.phone_shell import PhoneHandles, PhoneShell

    w = world
    shell = PhoneShell(w.window, PhoneHandles())
    shell._sweep_timer.stop()
    try:
        shell.set_on(True)
        _turn_on(w)
        ax = _drawn(w)["xz"]
        notes = [t for t in ax.texts if RAW in " ".join(t.get_text().split())]   # the corner block wraps to the strip: the same words
        assert notes, [t.get_text() for t in ax.texts]
        renderer = ax.figure.canvas.get_renderer()
        box, room = notes[0].get_window_extent(renderer), ax.get_window_extent(renderer)
        assert room.x0 - 1 <= box.x0 and box.x1 <= room.x1 + 1, "the wrapped note runs out of the XZ strip"
    finally:
        shell.set_on(False)                            # the shell's own exit restyles the application back to the desk's sheet,
        phone_layout.set_on(False)                     # which the bare flag below leaves in its phone form for the next file


# ── the flat-field Stage: the strips divide it out of every plane ────────────────────────────────────────────────

def _flatfield_world(volume_world, mode):
    w = volume_world
    w.ctx.state.dataset.pipeline_info["qc_options"] = {"flatfield": mode}
    w.ctx.state.review_image.image_source = "flatfield"
    w.ctx.state.review_image.clear_caches()
    w.ctx.state.image_view.set_z_view(ZView("plane", 2))
    w.refresh()
    w.wait_for_frame()
    return w


def _flat_row_matches_the_image(w, y=20, turn_on=True):
    """The strip row at the plane line (plane index 2) against the XY image's row *y*: whole, for a row the cell's outline is not
    drawn over (*y* outside the disc's rows), else without the columns the outline is on."""
    if turn_on:
        _turn_on(w)
    _click_image(w, 25, y)
    strip_row = _strip(_drawn(w)["xz"])[2]
    keep = list(range(W5)) if not 15 <= y <= 24 else [x for x in range(W5) if not 18 <= x <= 33]
    image_row = w.ctx.runtime.review_image.base_rgb[y]
    assert strip_row.shape == image_row.shape
    assert np.array_equal(strip_row[keep], image_row[keep]), "the strip row at the plane line is the XY image's row"
    return strip_row


def _run_gaussian_field(path, block):
    """The run's own Gaussian field of the stack at *path* under the z *block*: ``load_volume``'s considered planes, reduced and
    estimated by ``pipeline.zstack_volume._gaussian_fields`` (the oracle, Q209)."""
    from pipeline.zstack import ZSpec
    from pipeline.zstack_volume import _gaussian_fields, load_volume

    nir, _stacks, _acq, _ceilings = load_volume(path, [], [], None, ZSpec.from_block(block))
    return _gaussian_fields("n", [], nir, [])["n"]


@pytest.mark.parametrize("range_index", [None, [1, 3]], ids=["every plane", "planes 2 to 4"])
def test_on_the_flat_field_stage_every_plane_is_divided_by_the_run_s_one_gaussian_field(volume_world, range_index):
    """Each plane's background is a gradient of its own strength, so a field from one plane, or each plane's own, is not the
    field from the mean of the considered planes, which is what the run divides every plane by (Q209). Wrong implementations: each
    plane's own estimate (the rule this replaced), the shown plane's, the mean of every page when the run considered a range."""
    import tifffile

    import pipeline.flatfield as ffc
    from review.data import image_discovery as D

    w = volume_world
    ramp = np.linspace(-1.0, 1.0, W5, dtype=np.float32)
    raw = np.stack([np.tile(300 + 50 * (k + 1) ** 2 * ramp, (H5, 1)) for k in range(5)]).astype(np.uint16)
    tifffile.imwrite(w.raw_path, raw, photometric="minisblack", metadata={"axes": "ZYX"})
    block = w.ctx.state.dataset.pipeline_info["z"]
    if range_index is not None:
        block["range_index"] = range_index
    D.invalidate_decode_cache()
    w = _flatfield_world(w, "gaussian")
    _until(w, lambda: not w.ctx.state.review_image.flatfield_building, "the stack's field was built")
    w.refresh()
    w.wait_for_frame()
    _flat_row_matches_the_image(w, y=5)                       # a row off the cell: the whole row, no column skipped
    stack = _held(w)[1]
    field = _run_gaussian_field(w.raw_path, block)
    every_page = ffc.estimate_gaussian_flatfield(raw.astype(np.float32).mean(axis=0))
    if range_index is not None:
        assert not np.allclose(field, every_page, rtol=1e-4), "the fixture tells the range's mean from every page's"
    for k in range(5):
        plane = raw[k].astype(np.float32)
        expected = ffc.apply_flatfield(plane, field)
        own = ffc.apply_flatfield(plane, ffc.estimate_gaussian_flatfield(plane))
        assert not np.allclose(own, expected, rtol=1e-4), f"the fixture tells plane {k}'s own field from the run's"
        assert np.array_equal(stack[k], expected), f"plane {k} is divided by the run's one field, to the byte"
    assert RAW not in _drawn(w)["text"]


def test_a_stack_is_not_read_again_for_the_flat_field_but_is_when_the_stage_becomes_it(volume_world, monkeypatch):
    """Side views on at Raw, then the Stage becomes the flat-field: the strips are the flat-fielded planes, not the raw stack still
    held for the field. Wrong implementation: a stack key that does not name the flat-field."""
    from review.features.image_browser.review_image import collect, display_view

    field = np.tile(np.linspace(0.5, 1.5, W5, dtype=np.float32), (H5, 1))
    for module in (collect, display_view):
        monkeypatch.setattr(module, "flatfield_field_async", lambda *a, **k: (field, False))
    w = volume_world
    w.ctx.state.dataset.pipeline_info["qc_options"] = {"flatfield": "basic"}
    w.ctx.state.review_image.image_source = "raw"
    w.ctx.state.review_image.clear_caches()
    w.ctx.state.image_view.set_z_view(ZView("plane", 2))
    w.refresh()
    w.wait_for_frame()
    _turn_on(w)
    _click_image(w, 25, 5)
    raw_row = _strip(_drawn(w)["xz"])[2].copy()
    display_view.set_review_image_source(w.ctx, "flatfield")
    w.wait_for_frame()
    _until(w, lambda: not _bridges(w), "the read for the new Stage landed")
    w.qtbot.wait(60)
    row = _flat_row_matches_the_image(w, y=5, turn_on=False)
    assert not np.array_equal(row, raw_row), "the strip changed with the Stage"


def test_on_the_flat_field_stage_the_strip_row_at_the_plane_line_is_the_image_row_built_field(volume_world, monkeypatch):
    from review.features.image_browser.review_image import collect, display_view

    field = np.tile(np.linspace(0.5, 1.5, W5, dtype=np.float32), (H5, 1))
    for module in (collect, display_view):
        monkeypatch.setattr(module, "flatfield_field_async", lambda *a, **k: (field, False))
    w = _flatfield_world(volume_world, "basic")
    row = _flat_row_matches_the_image(w)
    assert int(row[2, 0]) > _grey(2) and int(row[W5 - 3, 0]) < _grey(2), "dividing by the ramp raises the left, lowers the right"


def test_while_the_flat_field_is_built_the_strips_say_they_are_being_read_and_draw_when_it_lands(volume_world, monkeypatch):
    from review.features.image_browser.review_image import collect, display_view

    field = np.ones((H5, W5), np.float32)
    state = {"ready": False, "on_ready": None, "owners": set()}

    def build(ctx, channel, arr, tp, well, on_ready, owner=None, stack_ref=None, measured=None):
        state["owners"].add(owner)
        if owner == "page.strips":          # the strips' own waiter: the XY image's repaint does not redraw them
            state["on_ready"] = on_ready
        return (field, False) if state["ready"] else (None, True)

    monkeypatch.setattr(collect, "flatfield_field_async", build)
    monkeypatch.setattr(display_view, "flatfield_field_async", build)
    w = _flatfield_world(volume_world, "basic")
    _button(w).click()
    _until(w, lambda: getattr(_canvas(w), "_side_drawn", None) is not None, "the figure was drawn")
    assert _drawn(w)["xz"] is None and "Reading the stack…" in _say_in_figure(w)
    assert state["owners"] == {"page.xy", "page.strips"}
    state["ready"] = True
    state["on_ready"]()
    _until(w, lambda: getattr(_canvas(w), "_side_drawn", None) is not None and _canvas(w)._side_drawn["xz"] is not None, "the strips were drawn")


# ── a run other than a whole volume: the field its measured frame was divided by (Q211) ──────────────────────────────

_PROJECTION_RUNS = [
    ("plane", PLANE_RUN, 3),
    ("max", {"handling": "max", "planes_total": 5, "plane_indices": [0, 1, 2, 3, 4], "page0_wells": []}, None),
    ("best_focus", {"handling": "best_focus", "planes_total": 5, "plane_indices": [0, 1, 2, 3, 4], "page0_wells": []}, 3),
]


def _gradient_stack(w):
    """Five planes, each a gradient of its own strength and alternating direction, written as the field's raw member: no plane's
    Gaussian field is another's, the max projection's (a V, no plane's shape) or the mean's. The base keeps every value in range."""
    import tifffile

    from review.data import image_discovery as D

    ramp = np.linspace(-1.0, 1.0, W5, dtype=np.float32)
    raw = np.stack([np.tile(3000 + 50 * (k + 1) ** 2 * (-1) ** k * ramp, (H5, 1)) for k in range(5)]).astype(np.uint16)
    tifffile.imwrite(w.raw_path, raw, photometric="minisblack", metadata={"axes": "ZYX"})
    D.invalidate_decode_cache()
    return raw


def _flat_strips(w):
    """The side views' flat-fielded stack once the field is built and the strips drawn. A run that reduced its stack has a
    flat-field image only as measured (``display_view.couple_stage_to_z_view``), so the view is the measured one."""
    w = _flatfield_world(w, "gaussian")
    w.ctx.state.image_view.set_z_view(ZView.MEASURED)
    w.refresh()
    w.wait_for_frame()
    assert w.ctx.state.review_image.image_source == "flatfield", "the flat-field Stage is shown"
    _until(w, lambda: not w.ctx.state.review_image.flatfield_building, "the run's field was built")
    w.refresh()
    w.wait_for_frame()
    _turn_on(w)
    return _held(w)[1]


@pytest.mark.parametrize("label,block,focus", _PROJECTION_RUNS, ids=[r[0] for r in _PROJECTION_RUNS])
def test_a_projection_or_plane_runs_strips_are_divided_by_the_field_its_measured_frame_was(qtbot, tmp_path, monkeypatch,
                                                                                           label, block, focus):
    """A run other than a whole volume measured one 2-D frame of the field and divided it by that frame's own Gaussian estimate
    (``process_microscopy``: ``estimate_gaussian_flatfield(img)``), so every plane of the strips is divided by that field. The
    oracle is the run's own read of the member, ``pipeline.io.load_2d_reduced``. Wrong implementations: the mean of the planes
    (Q209's whole-volume rule, which refused a ``plane`` block outright), each plane's own field, the shown plane's (plane 3)."""
    import pipeline.flatfield as ffc
    from pipeline.io import load_2d_reduced
    from pipeline.zstack import ZSpec
    from review.data import frame_load

    w = _World(qtbot, tmp_path, block=dict(block), depth=5)
    w.ctx.state.dataset.acquisition_record = _record(0.2)
    if label == "plane":
        w.ctx.state.dataset.pipeline_info["z"] = {**block, "plane_index": focus, "plane_indices": [focus]}
    if label == "best_focus":
        monkeypatch.setattr(frame_load, "field_record", lambda *_a: {"best_focus_plane_index": focus})
    raw = _gradient_stack(w)
    stack = _flat_strips(w)
    spec = ZSpec.from_block(w.ctx.state.dataset.pipeline_info["z"])
    frame = load_2d_reduced(str(w.raw_path), spec, focus_index=focus if label == "best_focus" else None).image
    field = ffc.estimate_gaussian_flatfield(frame)
    mean_field = ffc.estimate_gaussian_flatfield(raw.astype(np.float32).mean(axis=0))
    assert not np.allclose(field, mean_field, rtol=1e-6), "the fixture tells the run's field from the mean of the planes'"
    for k in range(5):
        plane = raw[k].astype(np.float32)
        expected = ffc.apply_flatfield(plane, field)
        if k != (focus if focus is not None else -1):
            own = ffc.apply_flatfield(plane, ffc.estimate_gaussian_flatfield(plane))
            assert not np.allclose(own, expected, rtol=1e-6), f"the fixture tells plane {k}'s own field from the run's"
        assert np.array_equal(stack[k], expected), f"{label}: plane {k} is divided by the field the run divided its frame by"
    assert "could not" not in w.status and "no focus plane" not in w.status


def test_a_best_focus_field_with_no_recorded_plane_has_no_run_field_to_divide_by(tmp_path):
    """A best-focus field whose plane the run did not record names no measured frame (``read_for_field`` answers ``False``), so
    there is no field of the run's: the build fails with the reason rather than estimating another frame's field. In the app the
    measured view of such a field shows no image, so no strips are drawn to divide; this pins the build's own answer. Wrong
    implementations: page 0's estimate (``array(z=False)`` read as no z), the mean of the planes."""
    import tifffile

    from review.data.image_discovery import ImgRef
    from review.features.image_browser.review_image import collect

    path = tmp_path / "A01_f00_gfp.tif"
    ramp = np.linspace(-1.0, 1.0, 40, dtype=np.float32)
    tifffile.imwrite(path, np.stack([np.tile(3000 + 500 * k * ramp, (30, 1)) for k in range(5)]).astype(np.uint16),
                     photometric="minisblack", metadata={"axes": "ZYX"})
    block = {"handling": "best_focus", "planes_total": 5, "plane_indices": [0, 1, 2, 3, 4], "page0_wells": []}
    assert collect._stack_gaussian_field(ImgRef(disk_path=path), block, (0, 1, 2, 3, 4), False) == (
        None, "the run recorded no focus plane for this field")


def test_the_field_a_reduced_run_divided_by_is_cached_per_measured_read(tmp_path):
    """Two reads of one member (plane 1, plane 3) are two fields, so each has its own cache key: a key of the member alone would
    hand the second read the first one's field. A whole volume's key names the volume, whatever read is passed."""
    import types

    import tifffile

    from review.data.image_discovery import ImgRef
    from review.domain.z_view import ZRead
    from review.features.image_browser.review_image import collect

    path = tmp_path / "A01_f00_gfp.tif"
    tifffile.imwrite(path, np.zeros((5, 8, 8), np.uint16), photometric="minisblack", metadata={"axes": "ZYX"})
    ref = ImgRef(disk_path=path)

    def key(handling, read):
        ctx = types.SimpleNamespace(state=types.SimpleNamespace(dataset=types.SimpleNamespace(
            pipeline_info={"z": {"handling": handling, "planes_total": 5}})))
        return collect._stack_gaussian_key(ctx, "gfp", ref, read)

    one, three = ZRead("plane", 1), ZRead("plane", 3)
    assert key("plane", one) != key("plane", three)
    assert key("plane", one) == key("plane", ZRead("plane", 1))
    assert key("volume", one) == key("volume", three) and key("volume", one)[-1] == "volume"
