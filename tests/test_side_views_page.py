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

from review.domain.z_view import ZView
from tests.test_zstack_segmentation import DISC5, H5, PLANE_RUN, W5, _grey, _World

THIN = {"x": 0.65, "y": 0.65}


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


def _button(w):
    return w.ctx.widgets.get("_review_image_side_btn")


def _canvas(w):
    return w.ctx.widgets.get("_review_image_side_canvas")


def _drawn(w):
    return _canvas(w)._side_drawn


def _turn_on(w):
    _button(w).click()
    w.qtbot.waitUntil(lambda: w.ctx.state.review_image.side_data is not None
                      and getattr(_canvas(w), "_side_drawn", None) is not None and _canvas(w)._side_drawn["xz"] is not None,
                      timeout=10000)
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
    assert w.status.startswith("Side views cut through x 25, y 20. Click the image to move the cut; , and . change the plane.")
    # A click elsewhere moves the cut: a page that ignored it would still show the disc at x = 25.
    _click_image(w, 25, 5)                                   # above the disc
    xz = _strip(_drawn(w)["xz"])
    assert [int(xz[k, 25, 0]) for k in range(5)] == [_grey(k) for k in range(5)]
    assert w.status.startswith("Side views cut through x 25, y 5.")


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


def test_a_dataset_with_no_recorded_z_step_says_so_and_does_not_stretch(world):
    w = world
    w.ctx.state.dataset.acquisition_record = _record(None)
    _turn_on(w)
    match = re.search(r"Z spacing unknown: planes drawn ×(\d+)", _text(w))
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
    from review.features.image_browser.review_image.renderer import review_image_zoom_step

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


def test_a_phone_draws_the_xz_strip_only_and_the_sheet_says_why(world):
    """The phone's form is put on by the phone shell (``PhoneShell.set_on`` adapts every declared widget through the registry), not
    by calling the control's own handler."""
    from core import phone_layout
    from ui.phone_shell import PhoneHandles, PhoneShell

    w = world
    note = w.ctx.widgets.get("_review_image_side_note")
    shell = PhoneShell(w.window, PhoneHandles())
    shell._sweep_timer.stop()
    try:
        shell.set_on(True)
        _turn_on(w)
        drawn = _drawn(w)
        assert drawn["xz"] is not None and drawn["yz"] is None
        assert not note.isHidden()
        assert note.text() == "Side view: XZ under the image (YZ needs a wider screen)"
        assert any("Z stretched" in t.get_text() for t in drawn["xz"].texts), "the stretch is printed in the strip's corner"
        shell.set_on(False)
        w.qtbot.wait(50)
        assert _drawn(w)["yz"] is not None and note.isHidden()
    finally:
        phone_layout.set_on(False)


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


def test_a_cell_the_results_leave_out_is_not_outlined_in_a_strip(volume_world):
    """The fixture's CSV holds cell 1 only, so cell 2 is not an included cell: the image does not outline it and nor do the strips
    (a cell outlined in one view and not the other would read as two different segmentations)."""
    w = volume_world
    _turn_on(w)
    _click_image(w, 4, 4)                                     # through cell 2's block
    assert _outlines(_drawn(w)["xz"]) == {} and _outlines(_drawn(w)["yz"]) == {}


# ── what the strip area says when it has no strips (Q180) ────────────────────────────────────────────────────────

def _say_in_figure(w):
    return [t.get_text() for t in _canvas(w).figure.texts]


def _wait_sentence(w, sentence):
    w.qtbot.waitUntil(lambda: w.status.startswith(sentence), timeout=10000)
    w.qtbot.wait(30)


def test_a_stack_that_will_not_decode_says_so_once_and_is_not_read_again(world, monkeypatch):
    from review.data import frame_load

    calls = []
    monkeypatch.setattr(frame_load, "field_stack", lambda ref, **kw: calls.append(ref) or None)
    w = world
    _button(w).click()
    w.qtbot.waitUntil(lambda: len(calls) >= 1, timeout=10000)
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
    w.qtbot.waitUntil(lambda: w.ctx.state.review_image.side_data is not None, timeout=10000)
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
    assert calls == [] and w.ctx.state.review_image.side_loading is None, "no stack is read for a cut the strips cannot describe"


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
    w.qtbot.waitUntil(lambda: (w.ctx.state.review_image.side_data or (None,))[0] is not None
                      and "F002" in w.ctx.state.review_image.side_data[0], timeout=10000)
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
    w.qtbot.waitUntil(lambda: w.ctx.state.review_image.side_loading is not None, timeout=5000)
    menu.setCurrentIndex(1)                                  # F002 is shown; its own read is not gated
    w.qtbot.waitUntil(lambda: (w.ctx.state.review_image.side_data or (None,))[0] is not None, timeout=10000)
    w.qtbot.wait(60)
    gate.set()                                               # F001's read lands now, over a page that shows F002
    w.qtbot.waitUntil(lambda: not w.ctx.state.review_image.side_bridges, timeout=10000)
    w.qtbot.wait(60)
    assert "F002" in w.ctx.state.review_image.side_data[0]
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
    w.qtbot.waitUntil(lambda: w.ctx.state.review_image.side_data is not None, timeout=10000)
    w.qtbot.wait(60)
    assert [int(_strip(_drawn(w)["xz"])[k, 25, 0]) for k in range(5)] == [_grey(10 * (k + 1)) for k in range(5)]
