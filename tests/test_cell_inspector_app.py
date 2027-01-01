"""The Cell Inspector through the real builders and the real controls (CLAUDE.md §7.6, §7.8 rule 3).

A whole-volume dataset on the minimal shell (``tests._minimal_shell``): a 5-plane stack whose plane *k* holds ``10 * (k + 1)``
inside a disc, a label volume of two cells (cell 1 on pages 1, 2 and 4 with a different footprint on each, page 3 *empty*, so
it skips plane 4; cell 2 a corner block), and the run's CSV row for cell 1. Every test presses the real control (the Scatter
popup's *Inspect cell* button, the card's ⟳) and reads what the figure drew, not what the compute module returns."""

from __future__ import annotations

import numpy as np
import pytest

pytest.importorskip("PySide6")

from review.core.focus_state import FocusedCell
from tests.test_zstack_segmentation import DISC5, H5, LUT_0_100, W5, _World
from tests.test_side_views_page import VOLUME, _record
from widgets.outcome import Outcome

CELL = FocusedCell(well="A01", fov="F001", tp="0", nucleus_id=1)
#: voxels of cell 1 on each of the 5 pages: pages 1, 2 and 4 are occupied with different areas, page 3 is empty (a skipped plane)
COUNTS = [0, 120, 70, 0, 63]


def _labels():
    labels = np.zeros((5, H5, W5), np.uint16)
    labels[1][DISC5] = 1                                      # 10 x 12 = 120
    labels[2, 15:25, 20:27] = 1                               # 10 x 7 = 70
    labels[4, 16:23, 22:31] = 1                               # 7 x 9 = 63
    labels[0:2, 2:8, 2:8] = 2
    labels[1, 15:25, 32:36] = 3                               # touches cell 1's disc on page 1: its neighbour
    labels[0, 0:5, 40:48] = 4                                 # on the field's top edge
    return labels


@pytest.fixture
def world(qtbot, tmp_path, monkeypatch):
    import tifffile

    from review.data import frame_load
    from review.data import image_discovery as D

    w = _World(qtbot, tmp_path, block=VOLUME, depth=5)
    tifffile.imwrite(w.mask_path, _labels(), photometric="minisblack", metadata={"axes": "ZYX"})
    csv = w.mask_path.parent / "A01.csv"
    csv.write_text("well,fov,timepoint,timepoint_hours,channel,nucleus_id,area_px,gfp_mean_intensity,volume_um3,z_extent_planes\n"
                   "A01,F001,0,0.0,gfp,1,253,25.0,1234.4,3\nA01,F001,0,0.0,gfp,2,36,12.0,200.0,2\n")
    D.invalidate_decode_cache()
    ctx = w.ctx
    ctx.state.repo.load_well("A01", csv)
    ctx.state.dataset.acquisition_record = _record(2.0)
    ctx.state.channel.fluor_channels = ["gfp"]
    ctx.state.dataset.well_paths = {"A01": tmp_path}
    ctx.state.dataset.pipeline_info = {**ctx.state.dataset.pipeline_info, "nuclear_token": "dapi"}
    raw, tophat, mask = (D.ImgRef(disk_path=p) for p in (w.raw_path, w.tophat_path, w.mask_path))

    def scan(_ctx, cache, well, chan_lower, *, use_tophat=False, **_kw):
        cache.setdefault((well, "__mask__", "raw"), {("F001", "0"): mask})
        return {("F001", "0"): tophat if use_tophat else raw}

    monkeypatch.setattr(frame_load, "load_well_channel", scan)
    # the splitter the inspector's desk column docks into, as ``app_shell_view`` builds it (see tests/test_inspector_hosts.py)
    from PySide6.QtWidgets import QSplitter, QWidget

    from review.core import inspector_service as svc

    split = QSplitter(w.window)
    split.setGeometry(0, 0, 900, 700)
    split.addWidget(QWidget())
    split.show()
    w.window._h_pane = split
    monkeypatch.setattr(svc, "current_leaf", lambda _ctx: "Image Browser")
    w.refresh()
    yield w
    D.invalidate_decode_cache()


def _until(w, condition, what, timeout=15000):
    from pytestqt.exceptions import TimeoutError as QtTimeout

    timed_out = False
    try:
        w.qtbot.waitUntil(condition, timeout=timeout)
    except QtTimeout:
        timed_out = True
    assert not timed_out and condition(), f"never happened: {what}"


def _texts(card) -> list[str]:
    """Every string drawn on the card's figure."""
    from matplotlib.text import Text

    return [t.get_text() for t in card.figure.findobj(Text) if t.get_text()]


def _open(w, cell=CELL):
    """What the Scatter popup's and the tile's *Inspect cell* do: the service call."""
    assert w.ctx.features.query("cell_inspector.open", w.ctx, cell, default=False)
    card = w.ctx.widgets.get("_cell_inspector_card")
    _until(w, lambda: card._drawn is not None or card.message.text() not in ("", "Reading the cell…"), "the cell was read and drawn")
    return card


def test_inspect_cell_draws_the_cell_the_bars_the_cuts_and_the_run_s_numbers(world):
    from review.core import inspector_service as svc
    from review.core.cell_focus import focused_cell
    from review.core.frame_render import lut_to_u8, tint_rgb

    card = _open(world)
    assert card._drawn is not None, card.message.text()
    ctx = world.ctx
    assert focused_cell(ctx) == CELL                                         # the focus is the app's one
    assert svc.inspector(ctx).tabWidget("detail") is card and svc.inspector(ctx).currentTab() == "detail"
    out = card._drawn
    # the area bars: one per occupied plane, heights = the fixture's voxel counts x the pixel area; plane 4 (page 3) has no bar
    bars = {int(round(p.get_x() + p.get_width() / 2)): p.get_height() for p in out["areas"].patches}
    assert bars == {int(n): pytest.approx(c * 0.65 ** 2) for n, c in zip((2, 3, 5), (120, 70, 63))}
    assert out["areas_data"].skipped == (4,)
    # the XZ cut is the stack's row through the cell's centre, in the shared brightness window
    stack = np.stack([np.full((H5, W5), k, np.uint16) for k in range(5)])
    for k in range(5):
        stack[k][DISC5] = 10 * (k + 1)
    xz = out["triplet"]["xz"].images[0].get_array()
    expected = tint_rgb(lut_to_u8(stack[:, 20, 2:50], *LUT_0_100), (255, 255, 255))
    assert np.array_equal(np.asarray(xz), expected)
    # the run's numbers, under the run's heading
    texts = _texts(card)
    assert "Values from the run" in texts and "1,234 µm³" in texts and "Cell 1" in texts
    assert "This cell skips plane 4. Check the stitching." in texts


def _count(ax, kind="Poly3DCollection") -> int:
    return sum(1 for c in ax.collections if type(c).__name__ == kind)


def test_the_turn_buttons_move_the_surface_by_45_degrees_and_draw_again(world, monkeypatch):
    card = _open(world)
    ax = card._drawn["surface"]
    start = ax.azim
    draws = []
    monkeypatch.setattr(card.canvas, "draw_idle", lambda: draws.append(1))
    card.right_btn.click()
    card.right_btn.click()
    assert (ax.azim - start) % 360 == pytest.approx(90.0)              # rules out a button connected to nothing / turning by one step
    assert len(draws) == 2                                              # and each press drew again
    card.left_btn.click()
    assert (ax.azim - start) % 360 == pytest.approx(45.0)
    card.reset_btn.click()
    assert (ax.azim, ax.elev) == (-60.0, 20.0)


def test_dragging_the_surface_turns_it_on_the_desk_and_not_when_the_form_is_the_phone_s(world):
    from types import SimpleNamespace

    card = _open(world)
    ax = card._drawn["surface"]
    ev = lambda x, y: SimpleNamespace(inaxes=ax, button=1, x=x, y=y)    # noqa: E731
    start = ax.azim
    card._on_press(ev(100.0, 100.0))
    card._on_motion(ev(150.0, 100.0))
    card._on_release(ev(150.0, 100.0))
    assert ax.azim != start                                            # a drag turned it on the desk
    card._apply_phone(True)
    ax = card._drawn["surface"]
    start = ax.azim
    card._on_press(SimpleNamespace(inaxes=ax, button=1, x=100.0, y=100.0))
    card._on_motion(SimpleNamespace(inaxes=ax, button=1, x=150.0, y=100.0))
    assert ax.azim == start                                            # rules out a phone form that still drags (it scrolls the sheet)
    assert "Drawn from the measured mask. Turn it with the buttons." in _texts(card)


def test_a_second_cell_replaces_the_first_and_the_wrong_cell_is_never_drawn(world):
    card = _open(world)
    assert "Cell 1" in _texts(card)
    second = FocusedCell(well="A01", fov="F001", tp="0", nucleus_id=2)
    _open(world, second)
    _until(world, lambda: "Cell 2" in _texts(card), "the second cell was drawn")
    assert "Cell 1" not in _texts(card)
    # cell 2 is on pages 0 and 1 (planes 1 and 2) with 36 pixels each: its bars are its own
    heights = sorted(round(p.get_height() / 0.65 ** 2) for p in card._drawn["areas"].patches)
    assert heights == [36, 36]


def test_a_read_that_lands_after_another_cell_was_asked_for_is_dropped(world, monkeypatch):
    import threading

    from review.features.cell_inspector import worker

    card = _open(world)
    gate = threading.Event()
    real = worker.load

    def slow(ctx, cell, channel, **kw):
        if cell.nucleus_id == 4:
            gate.wait(10)                                               # cell 4's read is still going when cell 2 is asked for
        return real(ctx, cell, channel, **kw)

    monkeypatch.setattr(worker, "load", slow)
    card.show_cell(FocusedCell(well="A01", fov="F001", tp="0", nucleus_id=4))
    card.show_cell(FocusedCell(well="A01", fov="F001", tp="0", nucleus_id=2))
    _until(world, lambda: "Cell 2" in _texts(card), "cell 2 drawn")
    gate.set()
    world.qtbot.wait(300)
    assert "Cell 2" in _texts(card) and "Cell 4" not in _texts(card)    # rules out the slower, older read overwriting the figure


def test_a_cell_that_is_no_longer_in_the_segmentation_is_named_and_nothing_is_drawn(world):
    card = _open(world)                                                  # a picture is on screen first
    assert card.figure.axes
    card = _open(world, FocusedCell(well="A01", fov="F001", tp="0", nucleus_id=99))
    _until(world, lambda: not card.figure.axes, "the old picture was cleared")
    assert card.message.text() == "Cell 99 of A01, field F001, t 0 is no longer in the segmentation"   # rules out a stale picture


def test_the_read_runs_off_the_gui_thread(world, monkeypatch):
    import threading

    from review.features.cell_inspector import collect

    seen = []
    real = collect.read_cell

    def spy(*a, **k):
        seen.append(threading.current_thread() is threading.main_thread())
        return real(*a, **k)

    monkeypatch.setattr(collect, "read_cell", spy)
    _open(world)
    assert seen == [False]                                              # rules out a whole-field decode on the UI thread


def test_a_dataset_that_is_not_a_whole_volume_offers_no_inspector(world):
    world.ctx.state.dataset.pipeline_info = {**world.ctx.state.dataset.pipeline_info, "z": {"handling": "plane", "planes_total": 5}}
    assert world.ctx.features.query("cell_inspector.can_inspect", world.ctx, default=None) is False
    assert world.ctx.features.query("cell_inspector.open", world.ctx, CELL, default=None) is False
    assert world.ctx.widgets.get_or_none("_cell_inspector_card") is None


def test_the_neighbours_that_touch_it_are_drawn_only_when_asked_for(world):
    card = _open(world)
    ax = card._drawn["surface"]
    assert _count(ax) == 1                                              # the cell alone
    assert card._loaded.neighbours == () and not card._loaded.with_neighbours     # and nobody meshed what is not drawn
    card.neighbours_box.setChecked(True)
    _until(world, lambda: card._drawn is not None and card._loaded is not None and card._loaded.with_neighbours,
           "the neighbours were read")
    ax = card._drawn["surface"]
    assert _count(ax) == 2                                              # cell 3 touches cell 1; cell 2 and 4 do not
    card.neighbours_box.setChecked(False)
    assert _count(card._drawn["surface"]) == 1
    loaded = card._loaded
    card.neighbours_box.setChecked(True)                                # meshed already: drawn again, not read again
    assert card._loaded is loaded and _count(card._drawn["surface"]) == 2


def test_a_cell_on_the_field_edge_says_so_and_one_inside_it_does_not(world):
    card = _open(world)
    assert "Cut at the field edge" not in _texts(card)
    _open(world, FocusedCell(well="A01", fov="F001", tp="0", nucleus_id=4))
    _until(world, lambda: "Cell 4" in _texts(card), "cell 4 drawn")
    assert "Cut at the field edge" in _texts(card)


def test_a_dataset_with_no_recorded_scale_draws_pixels_and_says_the_spacing_is_unknown(world):
    ctx = world.ctx
    ctx.state.dataset.acquisition_record = None
    ctx.state.dataset.pipeline_info = {**ctx.state.dataset.pipeline_info,
                                       "z": {k: v for k, v in VOLUME.items() if k not in ("pixel_size_um", "z_step_um")}}
    card = _open(world)
    assert card._drawn["areas_data"].unit == "px²"
    assert card._drawn["areas"].get_ylabel() == "px²"
    heights = sorted(round(p.get_height()) for p in card._drawn["areas"].patches)
    assert heights == [63, 70, 120]                                      # pixels, not micrometres
    assert any(t.startswith("Pixel size and Z spacing unknown") for t in _texts(card))     # neither size is recorded
    assert "Scale not recorded: the surface is drawn with one voxel as one unit." in _texts(card)


def test_an_unevenly_cut_volume_has_no_true_scale_and_says_so(world):
    ctx = world.ctx
    rec = _record(2.0)
    rec["timepoints"]["0"].update(z_plane_indices_kept=[0, 1, 2, 5, 6], z_planes=7)
    ctx.state.dataset.acquisition_record = rec
    card = _open(world)
    assert any(t.startswith("Z spacing unknown") for t in _texts(card))     # rules out a spacing made up for planes 3 and 6 apart


def test_a_strided_volume_names_its_planes_by_the_acquisitions_numbers(world):
    ctx = world.ctx
    rec = _record(1.0)
    rec["timepoints"]["0"].update(z_plane_indices_kept=[0, 2, 4, 6, 8], z_planes=9)
    ctx.state.dataset.acquisition_record = rec
    card = _open(world)
    assert card._drawn["areas_data"].skipped == (7,)                         # page 3 is acquisition plane 7, not "plane 4"
    assert "This cell skips plane 7. Check the stitching." in _texts(card)
    assert sorted(int(round(p.get_x() + p.get_width() / 2)) for p in card._drawn["areas"].patches) == [3, 5, 9]


def test_the_corrected_stage_without_a_corrected_stack_draws_raw_planes_and_says_so(world):
    from review.domain import side_views as sv

    world.ctx.state.review_image.image_source = "corrected"
    card = _open(world)
    assert any(sv.RAW_STRIPS in t for t in _texts(card))



def test_inspect_cell_replaces_the_scatter_popup_and_back_puts_it_back(world):
    from PySide6.QtWidgets import QLabel

    from review.core import inspector_service as svc

    popup = QLabel("scatter popup", world.window)
    svc.show_detail(world.ctx, popup, "Cell", fill=True)                    # a pick that fills its tab (the nanowell detail does)
    card = _open(world)
    insp = svc.inspector(world.ctx)
    assert insp.tabWidget("detail") is card
    assert card.replaced is popup
    card.back_btn.click()
    assert insp.tabWidget("detail") is popup                                # rules out stacking under it or losing it
    assert insp.tabFilled("detail")                                         # and it is lent back the way it was lent
    other = QLabel("the track viewer", world.window)
    svc.show_detail(world.ctx, other, "Track")                              # one that does not fill
    card = _open(world)
    card.back_btn.click()
    assert insp.tabWidget("detail") is other and not insp.tabFilled("detail")


FRAMES = (("F001", "0", 1), ("F001", "1", None), ("F001", "0", 2))      # cell 1, a timepoint with no cell, cell 2


def _tracked(world, monkeypatch, ends_early=True):
    """Cell 1's track is :data:`FRAMES`; returns the card and the list of the cells whose track was read from the well."""
    from review.features.cell_inspector import worker

    reads = []
    monkeypatch.setattr(worker, "track_of", lambda _ctx, cell: reads.append(cell.nucleus_id) or (FRAMES, ends_early))
    return _open(world), reads


def test_an_untracked_dataset_has_no_track_row(world):
    card = _open(world)
    assert not card._track_row.isVisibleTo(card)


def test_the_track_stepper_names_a_gap_and_steps_on_to_the_next_cell_and_says_where_the_track_ends(world, monkeypatch):
    from review.core.cell_focus import focused_cell

    card, reads = _tracked(world, monkeypatch)
    assert card._track_row.isVisibleTo(card)
    assert card.track_label.text() == "Frame 1 of 3" and not card.prev_btn.isEnabled() and card.next_btn.isEnabled()
    card.next_btn.click()
    assert "No cell at t 1." in _texts(card) and "Cell 1" in _texts(card)   # a named step: the picture stays, nothing is skipped
    assert card.track_label.text() == "Frame 2 of 3"
    assert focused_cell(world.ctx).nucleus_id == 1
    assert card.prev_btn.isEnabled()
    card.next_btn.click()
    _until(world, lambda: "Cell 2" in _texts(card), "the track's next cell was drawn")
    assert focused_cell(world.ctx).nucleus_id == 2                           # the focus is the app's: the step moved it
    assert "Track ends at t 0." in _texts(card) and "No cell at t 1." not in _texts(card)
    assert card.track_label.text() == "Frame 3 of 3" and not card.next_btn.isEnabled()
    assert reads == [1]                                                      # the track was read once, not again per step


def test_a_track_that_runs_to_the_movie_s_end_does_not_say_it_ends(world, monkeypatch):
    card, _reads = _tracked(world, monkeypatch, ends_early=False)
    card.next_btn.click()
    card.next_btn.click()
    _until(world, lambda: "Cell 2" in _texts(card), "the track's last cell was drawn")
    assert not any(t.startswith("Track ends") for t in _texts(card))


def test_a_step_onto_a_cell_that_is_gone_keeps_the_stepper_so_the_user_can_step_back(world, monkeypatch):
    card, _reads = _tracked(world, monkeypatch)
    import tifffile

    from review.data import image_discovery as D
    from review.data import mask_source, volume_mask

    labels = _labels()
    labels[labels == 2] = 0                                                  # the track's last cell is deleted
    tifffile.imwrite(world.mask_path, labels, photometric="minisblack", metadata={"axes": "ZYX"})
    D.invalidate_decode_cache()
    volume_mask.clear_edited()
    mask_source.clear_mask_source()
    card.next_btn.click()
    card.next_btn.click()
    _until(world, lambda: "no longer in the segmentation" in card.message.text(), "the gone cell was named")
    assert card._track_row.isVisibleTo(card) and card.prev_btn.isEnabled()
    card.prev_btn.click()
    card.prev_btn.click()
    _until(world, lambda: "Cell 1" in _texts(card), "the step back drew the track's first cell")


# ── Saved Plots, the headless report and the deck's repair ──────────────────────────────────────────────────────

def _save_through_the_button(world, monkeypatch):
    """Press the card's *Save to Saved Plots* and return what it filed (the service call's arguments), as a record."""
    from types import SimpleNamespace

    filed = {}
    real = world.ctx.features.query

    def spy(key, *a, **k):
        if key == "saved_plots.save_figure":
            filed.update(k)
            return Outcome(True, "Saved")
        return real(key, *a, **k)

    monkeypatch.setattr(world.ctx.features, "query", spy)
    card = _open(world)
    card.save_btn.click()
    monkeypatch.setattr(world.ctx.features, "query", real)
    assert filed, "the button filed nothing"
    return SimpleNamespace(id="insp1", title=filed["title"], tab=filed["tab"], params=filed["params"], summary="", copied_from=""), filed


def _delete_cell_1(world):
    import tifffile

    from review.data import image_discovery as D
    from review.data import mask_source, volume_mask

    labels = _labels()
    labels[labels == 1] = 0
    tifffile.imwrite(world.mask_path, labels, photometric="minisblack", metadata={"axes": "ZYX"})
    D.invalidate_decode_cache()
    volume_mask.clear_edited()
    mask_source.clear_mask_source()


def test_the_save_button_files_the_picture_with_the_parameters_that_name_the_cell(world, monkeypatch):
    rec, filed = _save_through_the_button(world, monkeypatch)
    assert filed["png"][:8] == b"\x89PNG\r\n\x1a\n" and filed["svg"].lstrip().startswith((b"<?xml", b"<svg"))
    assert filed["tab"] == "Cell Inspector" and filed["title"] == "Cell 1"
    assert {k: filed["params"][k] for k in ("well", "fov", "tp", "nucleus_id", "channel")} == {
        "well": "A01", "fov": "F001", "tp": "0", "nucleus_id": 1, "channel": "gfp"}


@pytest.mark.parametrize("case, said", [
    ("saved", "Saved “Cell 1” to Saved Plots"),
    ("unwritable", "Save failed: could not write image"),
    ("lookalike", "Save failed is only words here"),
])
def test_the_save_button_says_what_the_save_did(world, monkeypatch, case, said):
    from pathlib import Path

    from review.features.saved_plots import controller as saved_plots

    card = _open(world)
    if case == "unwritable":                       # tests run as root, so the write itself is made to fail
        real = Path.write_bytes

        def refuse(path, data):
            if path.parent.name == "saved_plots":
                raise OSError("read-only file system")
            return real(path, data)

        monkeypatch.setattr(Path, "write_bytes", refuse)
    if case == "lookalike":
        monkeypatch.setattr(saved_plots, "save_figure_to_gallery", lambda *a, **k: Outcome(True, said))
    statuses = []
    monkeypatch.setattr(world.ctx.window, "_set_status", statuses.append, raising=False)

    card.save_btn.click()

    assert statuses == [said]


def test_the_headless_report_draws_a_saved_inspector_and_names_a_cell_that_is_gone(world, monkeypatch, tmp_path):
    import allwell_report

    rec, _filed = _save_through_the_button(world, monkeypatch)
    real = world.ctx.features.query
    monkeypatch.setattr(world.ctx.features, "query",
                        lambda key, *a, **k: [rec] if key == "saved_plots.gallery" else real(key, *a, **k))
    out = tmp_path / "report"
    manifest = allwell_report.Manifest(dataset=str(tmp_path), output=str(out), generated_at="", app_version="")
    allwell_report._draw_all(world.ctx, manifest, out)
    entry = manifest.plots[0]
    assert entry.status == "drawn", entry.reason
    png = out / entry.png
    assert png.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n" and png.stat().st_size > 5000     # a drawn figure, not an empty file
    assert (out / entry.svg).stat().st_size > 1000

    _delete_cell_1(world)
    again = allwell_report.Manifest(dataset=str(tmp_path), output=str(out), generated_at="", app_version="")
    allwell_report._draw_all(world.ctx, again, out)
    gone = again.plots[0]
    assert gone.status == "not_drawn" and not gone.png                        # rules out the stored picture reported as drawn
    assert gone.reason == "cell 1 of A01, field F001, t 0 is no longer in the segmentation"


def test_on_a_phone_the_card_declares_its_form_and_the_sheet_scrolls_it_with_touch_sized_buttons(world, monkeypatch):
    """The phone form (``_card_phone``): buttons-only turning, no scroll inside the card (the sheet's is the one scroll: an
    inner one was a 107 px sliver of the sheet), and the one-glyph buttons at least the touch floor wide. The real shell is
    measured by ``tests/test_cell_inspector_phone.py``."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication

    from core import phone_layout
    from ui import theme
    from widgets import form_registry

    card = _open(world)
    apply = form_registry.custom_apply(card)
    assert apply is not None and form_registry.adapts_on_register(card)      # the card declares a phone form where it is built
    assert not card._buttons_only
    monkeypatch.setattr(theme, "_TOUCH_UNIT", [1.1])                         # the phone shell's unit on a 432 px phone
    floor = round(phone_layout.TOUCH_MIN_PT * 1.1)
    apply(True)                                                             # what the phone shell does with it
    assert card._buttons_only
    assert any(t == "Drawn from the measured mask. Turn it with the buttons." for t in _texts(card))
    assert card.scroll.verticalScrollBarPolicy() == Qt.ScrollBarAlwaysOff
    assert card.scroll.minimumHeight() == card.canvas.minimumHeight() > 0     # as tall as the figure: the sheet scrolls it
    for b in (card.left_btn, card.right_btn, card.prev_btn, card.next_btn):
        assert b.minimumWidth() == floor, b.toolTip()
    card.setParent(None)
    card.resize(390, 700)                                                   # a phone's width in points, upright
    card.show()
    QApplication.processEvents()
    assert card.minimumSizeHint().width() <= 390                            # rules out a fixed width that cannot give way (§7.10 #3)
    assert card.minimumSizeHint().height() >= card.canvas.minimumHeight()   # the card asks the sheet for the whole figure
    assert not card.scroll.horizontalScrollBar().isVisible()
    apply(False)
    assert not card._buttons_only
    assert card.scroll.verticalScrollBarPolicy() == Qt.ScrollBarAsNeeded and card.scroll.minimumHeight() == 0
    assert all(b.minimumWidth() == 0 for b in card.glyph_buttons())


# ── the three ways in ───────────────────────────────────────────────────────────────────────────────────────────

def test_the_scatter_popups_inspect_button_opens_the_inspector_on_that_cell_and_is_absent_for_a_2d_dataset(world):
    from PySide6.QtWidgets import QApplication

    from review.core import inspector_service as svc
    from review.core.cell_focus import focused_cell
    from review.features.scatter.cell_viewer_view import new_viewer, show_point

    ctx = world.ctx
    viewer = new_viewer(world.window, ctx)
    viewer.resize(420, 700)
    viewer.show()
    show_point(viewer, "A01", 1, "2")                                      # the second row of the well: nucleus 2
    QApplication.processEvents()
    assert viewer._inspect_btn is not None and viewer._inspect_btn.text() == "Inspect cell"
    assert viewer._inspect_btn.isVisibleTo(viewer)
    viewer._inspect_btn.click()                                          # the real control
    card = ctx.widgets.get("_cell_inspector_card")
    _until(world, lambda: card._drawn is not None, "the inspector drew")
    assert focused_cell(ctx).nucleus_id == 2 and "Cell 2" in _texts(card)       # rules out a button that opens another cell
    assert svc.inspector(ctx).tabWidget("detail") is card
    ctx.state.dataset.pipeline_info = {**ctx.state.dataset.pipeline_info, "z": {"handling": "plane", "planes_total": 5}}
    show_point(viewer, "A01", 0, "1")
    QApplication.processEvents()
    assert not viewer._inspect_btn.isVisibleTo(viewer)                   # a 2-D dataset offers no action


def test_a_cell_browser_tile_offers_inspect_cell_on_a_right_click(world, monkeypatch):
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QContextMenuEvent

    from review.core.cell_focus import focused_cell
    from review.features.image_browser.cell_browser import controller as cb
    from review.features.image_browser.cell_browser.collect import CellDescriptor

    ctx = world.ctx
    desc = CellDescriptor(well="A01", fov="F001", tp_token="0", timepoint_h=0.0, filename="f", nucleus_id="2", row_idx=1,
                          centroid_row=5.0, centroid_col=5.0)
    tile = cb._CellThumb(ctx, desc, world.window)
    chosen = []

    def pick(menu, _pos):
        chosen.append([a.text() for a in menu.actions()])
        return menu.actions()[0]

    import widgets.menu_exec as me
    monkeypatch.setattr(me, "exec_transient_menu", pick)
    tile.contextMenuEvent(QContextMenuEvent(QContextMenuEvent.Mouse, QPoint(3, 3), QPoint(3, 3)))
    assert chosen == [["Inspect cell"]]
    card = ctx.widgets.get("_cell_inspector_card")
    _until(world, lambda: card._drawn is not None, "the inspector drew")
    assert focused_cell(ctx).nucleus_id == 2
    # a 2-D dataset: no menu at all
    ctx.state.dataset.pipeline_info = {**ctx.state.dataset.pipeline_info, "z": {"handling": "plane", "planes_total": 5}}
    tile.contextMenuEvent(QContextMenuEvent(QContextMenuEvent.Mouse, QPoint(3, 3), QPoint(3, 3)))
    assert chosen == [["Inspect cell"]]                                  # not asked again


def test_a_right_click_on_a_nucleus_in_segmentation_opens_the_inspector_and_a_left_click_does_not(world):
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent

    from review.features.image_browser.review_image import controller as ri

    ctx = world.ctx
    label = ctx.runtime.review_image.label
    scale = float(ctx.runtime.review_image.scale or 1.0)
    pm = label.pixmap()
    off_x, off_y = max(0, (label.width() - pm.width()) // 2), max(0, (label.height() - pm.height()) // 2)
    mask = label._mask_arr
    ys, xs = np.nonzero(mask == 1)
    assert len(ys), "cell 1 is on the plane the page shows"
    pos = QPointF((xs[0] + 0.5) * scale + off_x, (ys[0] + 0.5) * scale + off_y)

    def press(button):
        return QMouseEvent(QEvent.MouseButtonRelease, pos, pos, button, button, Qt.NoModifier)

    ri.on_review_image_click(ctx, press(Qt.LeftButton), ri._logger)
    assert ctx.widgets.get_or_none("_cell_inspector_card") is None       # the left click keeps what it did: focus, not the inspector
    ri.on_review_image_click(ctx, press(Qt.RightButton), ri._logger)
    card = ctx.widgets.get("_cell_inspector_card")
    _until(world, lambda: card._drawn is not None, "the inspector drew")
    assert "Cell 1" in _texts(card)


def test_a_right_click_in_edit_mode_on_a_volume_excludes_the_nucleus_and_opens_no_inspector(world, monkeypatch):
    """Edit mode keeps what any click on a nucleus did there: it excludes it, right-click included, on a whole-volume dataset
    too. The inspector is reached outside Edit mode, or from the Cell Browser's *Inspect cell*."""
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent

    from review.features.image_browser.review_image import controller as ri

    ctx = world.ctx
    assert ctx.features.query("cell_inspector.can_inspect", ctx, default=False), "the dataset is one the inspector draws"
    label = ctx.runtime.review_image.label
    scale = float(ctx.runtime.review_image.scale or 1.0)
    pm = label.pixmap()
    off_x, off_y = max(0, (label.width() - pm.width()) // 2), max(0, (label.height() - pm.height()) // 2)
    ys, xs = np.nonzero(label._mask_arr == 1)
    pos = QPointF((xs[0] + 0.5) * scale + off_x, (ys[0] + 0.5) * scale + off_y)
    excluded = []
    monkeypatch.setattr(ri, "set_review_cell_included",
                        lambda c, fov, tp, nid, value: excluded.append((fov, tp, nid, value)))
    ctx.state.review_image.include_edit_mode = True
    ri.on_review_image_click(ctx, QMouseEvent(QEvent.MouseButtonRelease, pos, pos, Qt.RightButton, Qt.RightButton,
                                              Qt.NoModifier), ri._logger)
    # the nucleus of the field and timepoint the page shows, as its menus read
    shown = (ctx.runtime.review_image.fov_menu or ctx.widgets.get("_preview_fov_cb")).currentText().strip(), \
        ctx.runtime.review_image.tp_cb.currentText().strip()
    assert all(shown), shown
    assert excluded == [(*shown, "1", "0")]
    assert ctx.widgets.get_or_none("_cell_inspector_card") is None


def _flat_world(world, monkeypatch, pending_first=False, build_fails=False):
    """The flat-field Stage with a field that differs from pixel to pixel; ``flatfield_for_strips`` is the page's one source."""
    from review.features.image_browser.review_image import collect as ri_collect

    field = np.linspace(0.5, 2.0, H5 * W5, dtype=np.float32).reshape(H5, W5)
    calls = []

    def fake(ctx, channel, tp, well, on_ready, owner=None, stack_ref=None, *, wait=False):
        assert not wait, "the card waited for the field on the GUI thread"
        assert owner == "cell_inspector", owner                              # one waiter for the card, however often it asks
        # the field is the cell's raw stack's (Q209): the card names that stack, so the page's one build of it is shared
        assert str(getattr(stack_ref, "disk_path", "")) == str(world.raw_path), stack_ref
        calls.append(on_ready)
        wait = pending_first and len(calls) == 1
        return ("field", 1, 1), (None if wait or build_fails else field), False, wait

    monkeypatch.setattr(ri_collect, "flatfield_for_strips", fake)
    world.ctx.state.review_image.image_source = "flatfield"
    return field, calls


def test_the_flat_field_stage_divides_the_field_out_of_each_plane_as_side_views_do(world, monkeypatch):
    import pipeline.flatfield as ffc
    from review.core.frame_render import lut_to_u8, tint_rgb

    field, _calls = _flat_world(world, monkeypatch)
    card = _open(world)
    assert card._drawn is not None, card.message.text()
    raw = np.stack([np.full((H5, W5), k, np.uint16) for k in range(5)])
    for k in range(5):
        raw[k][DISC5] = 10 * (k + 1)
    flat = np.stack([ffc.apply_flatfield(raw[k].astype(np.float32), field) for k in range(5)])
    from review.domain import side_views as sv

    row = sv.cell_centre(_labels(), 1)[1]                                   # the cut's row: the field varies by row, so it must be the cell's
    assert not np.allclose(flat[:, row, 2:50], raw[:, row, 2:50])             # the planes differ, so a raw read is the wrong answer
    xz = np.asarray(card._drawn["triplet"]["xz"].images[0].get_array())
    want = tint_rgb(lut_to_u8(flat[:, row, 2:50], *LUT_0_100), (255, 255, 255))
    assert np.array_equal(xz, want), (xz.shape, want.shape, int(np.abs(xz.astype(int) - want).max()) if xz.shape == want.shape else None)
    assert not any("flat-field image is not drawn" in t for t in _texts(card))


def test_the_flat_field_stage_waits_for_the_field_and_draws_when_it_lands(world, monkeypatch):
    field, calls = _flat_world(world, monkeypatch, pending_first=True)
    assert world.ctx.features.query("cell_inspector.open", world.ctx, CELL, default=False)
    card = world.ctx.widgets.get("_cell_inspector_card")
    assert card._drawn is None and card.message.text()                      # nothing drawn from an unbuilt field
    world.qtbot.wait(400)                                                   # long enough for a read that did not wait to land
    assert card._drawn is None and card.message.text() == "Reading the cell…"
    calls[0]()                                                              # the page's build landed
    _until(world, lambda: card._drawn is not None, "the flat-fielded cell")
    assert len(calls) == 2


def test_a_saved_flat_field_figure_is_drawn_with_the_field_by_the_report(world, monkeypatch):
    """The report builds the page's field on its own thread through the real ``flatfield_for_strips`` and starts no worker
    build beside it (the build the card would wait for): one build, not two."""
    from review.features.cell_inspector import controller, renderer
    from review.features.image_browser.review_image import collect as ri_collect
    from types import SimpleNamespace

    field = np.linspace(0.5, 2.0, H5 * W5, dtype=np.float32).reshape(H5, W5)
    built, started = [], []
    monkeypatch.setattr(ri_collect, "_flatfield_setup", lambda *a, **k: (None, "key", "basic", "gfp", []))
    monkeypatch.setattr(ri_collect, "flatfield_field_for", lambda *a, **k: built.append(k) or field)
    monkeypatch.setattr(ri_collect, "flatfield_field_async", lambda *a, **k: started.append(a) or (None, True))
    drawn = []
    real = renderer.export
    monkeypatch.setattr(renderer, "export", lambda inp: drawn.append(inp) or real(inp))
    rec = SimpleNamespace(params={"well": CELL.well, "fov": CELL.fov, "tp": CELL.tp, "nucleus_id": CELL.nucleus_id,
                                  "channel": "gfp", "stage": "flatfield"})
    png, svg, reason = controller.render_saved(world.ctx, rec)
    assert reason == "" and png and len(built) == 1 and started == []       # built in place, nothing started on a worker
    assert str(getattr(built[0].get("stack_ref"), "disk_path", "")) == str(world.raw_path)     # of the cell's raw stack (Q209)
    # page 0 of the raw crop holds two values (0 outside the disc, 10 in it); divided by a field that varies it holds many
    assert len(np.unique(drawn[0].data.intensity[0])) > 2


def _scatter(world, monkeypatch, cells_drawn):
    """The Scatter page's real focus path (``scatter.show_cell`` -> ``paint_focus_ring``) over axes that drew *cells_drawn*, a list of
    ``(well, fov, tp, nucleus_id)``; only the page's data redraw is replaced (it needs a whole plate), by one that files the points."""
    import matplotlib.figure
    from PySide6.QtWidgets import QWidget

    from review.core.cell_picking import PlottedCells
    from review.features.scatter import controller as tab_view
    from widgets.page_stack import NamedPageStack as PageStack

    outer, plotting = PageStack(world.window), PageStack(world.window)
    for stack, names in ((outer, ("Image Browser", "Plotting")), (plotting, ("Distribution", "Scatter Plot"))):
        for n in names:
            stack.addPage(n, QWidget())
    world.window._notebook, world.window._plotting_notebook = outer, plotting
    ax = matplotlib.figure.Figure().add_subplot(111)
    n = len(cells_drawn)
    cells = PlottedCells(xs=np.arange(n, dtype=float), ys=np.arange(n, dtype=float) * 2,
                         wells=np.array([c[0] for c in cells_drawn], dtype=object), fovs=np.array([c[1] for c in cells_drawn], dtype=object),
                         tps=np.array([c[2] for c in cells_drawn], dtype=object), nids=np.array([c[3] for c in cells_drawn], dtype=np.int64))
    drawn = []
    monkeypatch.setattr(tab_view, "redraw_scatter_orchestrate", lambda ctx: (drawn.append(1), setattr(
        ctx.runtime.scatter, "interaction_cache", {"cells": [(ax, cells)]})))
    return ax, outer, plotting, drawn


def _rings(ax):
    from review.core.cell_picking import RING_GID

    return [a for a in ax.lines if a.get_gid() == RING_GID]


def test_show_in_scatter_rings_the_cell_on_the_plot_the_page_drew(world, monkeypatch):
    # the cell's point is the third of four, and cell 2 of the same field is drawn too: only cell 1 is ringed
    ax, outer, plotting, drawn = _scatter(world, monkeypatch, [("A01", "F001", "1", 1), ("A01", "F001", "0", 2), ("A01", "F001", "0", 1), ("B02", "F001", "0", 1)])
    card = _open(world)
    card.scatter_btn.click()
    rings = _rings(ax)
    assert len(rings) == 1 and (rings[0].get_xdata()[0], rings[0].get_ydata()[0]) == (2.0, 4.0)
    assert outer.currentName() == "Plotting" and plotting.currentName() == "Scatter Plot" and drawn
    assert card.message.isHidden() and "not plotted" not in card.message.text()


def test_show_in_scatter_says_so_when_the_plot_did_not_draw_the_cell(world, monkeypatch):
    from review.features.scatter.controller import NOT_PLOTTED

    ax, _outer, _plotting, _drawn = _scatter(world, monkeypatch, [("A01", "F001", "0", 2), ("B02", "F001", "0", 1)])
    card = _open(world)
    card.scatter_btn.click()
    assert _rings(ax) == []
    assert card.message.text() == NOT_PLOTTED and not card.message.isHidden()
    assert world.ctx.features.query("scatter.show_cell", world.ctx, "A01", "F001", "0", 1, default=None) == NOT_PLOTTED


def test_the_scatter_service_focuses_the_cell_it_is_asked_for(world, monkeypatch):
    from review.core.cell_focus import focused_cell, set_focused_cell

    ax, *_ = _scatter(world, monkeypatch, [("A01", "F001", "0", 2), ("A01", "F001", "0", 1)])
    set_focused_cell(world.ctx, FocusedCell(well="A01", fov="F001", tp="0", nucleus_id=2))       # another cell is focused
    assert world.ctx.features.query("scatter.show_cell", world.ctx, "A01", "F001", "0", 1, default=None) == ""
    assert focused_cell(world.ctx) == CELL
    assert [(r.get_xdata()[0]) for r in _rings(ax)] == [1.0]                # cell 1's point, not cell 2's


def test_a_flat_field_that_could_not_be_built_is_said_on_the_card_the_status_line_and_the_strips(world, monkeypatch):
    from review.features.cell_inspector.collect import FLATFIELD_FAILED

    assert FLATFIELD_FAILED == "Shown without the flat field: it could not be built."
    _flat_world(world, monkeypatch, build_fails=True)
    said = []
    monkeypatch.setattr(world.ctx.notify, "set_status", lambda text, *a, **k: said.append(text))
    card = _open(world)
    assert card._drawn is not None
    assert card.message.text() == FLATFIELD_FAILED and not card.message.isHidden()
    assert FLATFIELD_FAILED in said
    assert any(FLATFIELD_FAILED in t for t in _texts(card))                 # the strips' corner, so a saved figure carries it too


def test_a_flat_field_that_was_built_says_nothing_of_the_kind(world, monkeypatch):
    _flat_world(world, monkeypatch)
    card = _open(world)
    assert card._drawn is not None and card.message.isHidden()
    assert not any("could not be built" in t for t in _texts(card))


@pytest.mark.parametrize(("range_index", "refused"), [(None, False), ([1, 3], False), ([3, 9], True)],
                         ids=["every plane", "planes 2 to 4", "a range the member does not hold"])
def test_a_field_the_service_leaves_to_the_card_is_the_stack_s_one_field_by_the_run_s_rule(world, range_index, refused):
    """When the page's service has no stack of its own to build from it answers *estimate*, and the card makes the field from the
    stack it read with the shared helper (``side_views.stack_gaussian_field``, Q209): from the mean of the planes the run
    considered, never every page's mean or each plane's own. A range naming a plane the member does not hold has no field of
    the run's: the planes are drawn undivided and the card says the field could not be built."""
    import tifffile

    import pipeline.flatfield as ffc
    from review.data import image_discovery as D
    from review.data.cell_crop import padded_box
    from review.features.cell_inspector import collect
    from scipy import ndimage as ndi
    from tests.test_side_views_page import _run_gaussian_field

    w = world
    ramp = np.linspace(-1.0, 1.0, W5, dtype=np.float32)
    raw = np.stack([np.tile(300 + 50 * (k + 1) ** 2 * ramp, (H5, 1)) for k in range(5)]).astype(np.uint16)
    tifffile.imwrite(w.raw_path, raw, photometric="minisblack", metadata={"axes": "ZYX"})
    # a copy: the world's z block is the module constant VOLUME, which a range written into it would carry into later tests
    block = dict(w.ctx.state.dataset.pipeline_info["z"])
    if range_index is not None:
        block["range_index"] = range_index
    w.ctx.state.dataset.pipeline_info = {**w.ctx.state.dataset.pipeline_info, "z": block}
    D.invalidate_decode_cache()
    _sz, sy, sx = ndi.find_objects((_labels() == 1).astype(np.uint8))[0]
    r0, c0, r1, c1 = padded_box(sy, sx, (H5, W5))
    got = collect.read_cell(w.ctx, CELL, "gfp", stage="flatfield", flat=(None, True, False))
    assert not isinstance(got, str), got
    if refused:
        assert got.note == collect.FLATFIELD_FAILED
        assert np.array_equal(got.intensity, raw[:, r0:r1, c0:c1].astype(np.float32))
        return
    field = _run_gaussian_field(w.raw_path, block)
    every_page = ffc.estimate_gaussian_flatfield(raw.astype(np.float32).mean(axis=0))
    if range_index is not None:
        assert not np.allclose(field, every_page, rtol=1e-4), "the fixture tells the range's mean from every page's"
    want = np.stack([ffc.apply_flatfield(raw[k].astype(np.float32), field) for k in range(5)])[:, r0:r1, c0:c1]
    assert np.array_equal(got.intensity, want), "every plane is divided by the run's one field, to the byte"
    assert got.note != collect.FLATFIELD_FAILED


@pytest.mark.parametrize("range_index", [None, [1, 3]], ids=["every plane", "planes 2 to 4"])
def test_the_flat_field_stage_divides_by_the_runs_one_gaussian_field_of_the_stack_shared_with_the_page(world, range_index, monkeypatch):
    """Q209 through the real ``flatfield_for_strips``: every plane is divided by the one Gaussian field the run built from the mean
    of the planes it considered, the field the page builds and caches for that stack (one build for the page and the card), and
    the headless report draws with the same field. Each plane's background is a gradient of its own strength, so each plane's
    own estimate, the shown plane's and the mean of every page (when the run considered a range) all give other numbers."""
    import tifffile

    import pipeline.flatfield as ffc
    from review.data import image_discovery as D
    from review.data.cell_crop import padded_box
    from review.features.cell_inspector import controller, renderer
    from review.features.image_browser.review_image import collect as ri_collect
    from scipy import ndimage as ndi
    from tests.test_side_views_page import _run_gaussian_field

    w = world
    ramp = np.linspace(-1.0, 1.0, W5, dtype=np.float32)
    raw = np.stack([np.tile(300 + 50 * (k + 1) ** 2 * ramp, (H5, 1)) for k in range(5)]).astype(np.uint16)
    tifffile.imwrite(w.raw_path, raw, photometric="minisblack", metadata={"axes": "ZYX"})
    # a copy: the world's z block is the module constant VOLUME, which a range written into it would carry into later tests
    block = dict(w.ctx.state.dataset.pipeline_info["z"])
    if range_index is not None:
        block["range_index"] = range_index
    w.ctx.state.dataset.pipeline_info = {**w.ctx.state.dataset.pipeline_info, "z": block}
    w.ctx.state.dataset.pipeline_info["qc_options"] = {"flatfield": "gaussian"}
    w.ctx.state.review_image.image_source = "flatfield"
    D.invalidate_decode_cache()
    field = _run_gaussian_field(w.raw_path, block)
    every_page = ffc.estimate_gaussian_flatfield(raw.astype(np.float32).mean(axis=0))
    if range_index is not None:
        assert not np.allclose(field, every_page, rtol=1e-4), "the fixture tells the range's mean from every page's"
    _sz, sy, sx = ndi.find_objects((_labels() == 1).astype(np.uint8))[0]
    r0, c0, r1, c1 = padded_box(sy, sx, (H5, W5))
    want = np.stack([ffc.apply_flatfield(raw[k].astype(np.float32), field) for k in range(5)])[:, r0:r1, c0:c1]
    for k in range(5):
        own = ffc.apply_flatfield(raw[k].astype(np.float32), ffc.estimate_gaussian_flatfield(raw[k].astype(np.float32)))
        assert not np.allclose(own[r0:r1, c0:c1], want[k], rtol=1e-4), f"the fixture tells plane {k}'s own field from the run's"

    card = _open(w)
    assert card._drawn is not None, card.message.text()
    assert np.array_equal(card._loaded.data.intensity, want), "every plane is divided by the run's one field, to the byte"
    ri = w.ctx.state.review_image
    keys = [k for k in ri.flatfield_field_cache if "gaussian" in k]
    assert len(keys) == 1, keys                                             # the stack's field, built once and cached
    ref = card._raw[1]
    token, shared, _estimate, pending = ri_collect.flatfield_for_strips(w.ctx, "gfp", "0", "A01", lambda: None, "page.strips",
                                                                        stack_ref=ref)
    assert not pending and shared is ri.flatfield_field_cache[keys[0]][0]   # the page's strips get the card's build

    ri.flatfield_field_cache.clear()                                        # the report builds it again, on its own thread
    drawn = []
    real = renderer.export
    monkeypatch.setattr(renderer, "export", lambda inp: drawn.append(inp) or real(inp))
    _png, _svg, reason = controller.render_saved(w.ctx, type("Rec", (), {"params": card.params(), "title": "Cell 1"})())
    assert reason == "" and np.array_equal(drawn[0].data.intensity, want) and not ri.flatfield_building


# ── the review's fix round: restore, focus, the reads behind the picture, the ways in ───────────────────────────

def _stored(world, monkeypatch, rec):
    """Saved Plots' store holding *rec* alone, as ``restore_saved_plot`` reads it."""
    from review.features.saved_plots import controller as sp

    monkeypatch.setattr(sp, "get_store", lambda _ctx: type("Store", (), {"get": lambda self, i: rec if i == rec.id else None})())


def _gate(world):
    cg = world.ctx.state.cell_gating
    cg.fluor_gates["gfp"] = 150.0
    cg.use_scatter_thresh = True
    return cg


def test_restoring_a_saved_inspector_opens_it_at_the_saved_view_and_keeps_the_users_gates(world, monkeypatch):
    from types import SimpleNamespace

    from review.core import inspector_service as svc
    from review.features.saved_plots.controller import restore_saved_plot

    params = {"well": "A01", "fov": "F001", "tp": "0", "nucleus_id": 2, "channel": "gfp", "stage": "raw", "azim": 30.0,
              "elev": 55.0, "show_neighbours": True}
    rec = SimpleNamespace(id="i1", title="Cell 2", tab="Cell Inspector", params=params, thresholds={}, summary="", copied_from="")
    _stored(world, monkeypatch, rec)
    cg = _gate(world)
    restore_saved_plot(world.ctx, "i1")
    assert cg.fluor_gates == {"gfp": 150.0} and cg.use_scatter_thresh is True     # the generic restore cleared both
    card = world.ctx.widgets.get("_cell_inspector_card")
    _until(world, lambda: card._drawn is not None, "the restored cell was drawn")
    assert card.cell.nucleus_id == 2 and "Cell 2" in _texts(card)
    assert (card.st.azim, card.st.elev) == (30.0, 55.0) and card.neighbours_box.isChecked()
    ax = card._drawn["surface"]
    assert (ax.azim, ax.elev) == (30.0, 55.0)                                # drawn at the saved angle, not the default
    assert svc.inspector(world.ctx).tabWidget("detail") is card


def test_a_plot_of_a_tab_still_restores_its_gating_the_fixture_tells_the_two_apart(world, monkeypatch):
    """The control for the test above: a tab's plot restores its (empty) gating block, so the same fixture's gates go."""
    from types import SimpleNamespace

    from review.features.saved_plots.controller import restore_saved_plot

    rec = SimpleNamespace(id="b1", title="Bars", tab="Bar Plot", params={}, thresholds={}, summary="", copied_from="")
    _stored(world, monkeypatch, rec)
    cg = _gate(world)
    restore_saved_plot(world.ctx, "b1")
    assert cg.fluor_gates == {} and cg.use_scatter_thresh is False


def test_a_restore_that_cannot_be_shown_says_why_on_the_status_line(world, monkeypatch):
    from types import SimpleNamespace

    from review.features.saved_plots.controller import restore_saved_plot

    said = []
    monkeypatch.setattr(world.ctx.notify, "set_status", lambda text, *a, **k: said.append(text))
    rec = SimpleNamespace(id="i2", title="Cell 1", tab="Cell Inspector", params={"well": "A01"}, thresholds={}, summary="",
                          copied_from="")
    _stored(world, monkeypatch, rec)
    restore_saved_plot(world.ctx, "i2")
    assert said[-1] == "Could not restore “Cell 1”: the saved record does not name a cell."
    rec.params = dict(_PARAMS_OF_CELL_1)
    world.ctx.state.dataset.pipeline_info = {**world.ctx.state.dataset.pipeline_info, "z": {"handling": "plane", "planes_total": 5}}
    restore_saved_plot(world.ctx, "i2")
    assert said[-1] == "Could not restore “Cell 1”: the inspector needs a whole-volume dataset."


_PARAMS_OF_CELL_1 = {"well": "A01", "fov": "F001", "tp": "0", "nucleus_id": 1, "channel": "gfp", "stage": "raw"}


def test_the_card_follows_the_apps_focus_with_the_stage_and_channels_as_they_are_then(world):
    from review.core.cell_focus import set_focused_cell
    from review.domain import side_views as sv

    card = _open(world)
    assert [card.channel_box.itemText(i) for i in range(card.channel_box.count())] == ["gfp", "dapi"]
    world.ctx.state.channel.fluor_channels = ["gfp", "rfp"]                  # the list changed since the card was filled
    world.ctx.state.review_image.image_source = "corrected"                  # and so did the Stage
    set_focused_cell(world.ctx, FocusedCell(well="A01", fov="F001", tp="0", nucleus_id=2))     # focused elsewhere
    _until(world, lambda: "Cell 2" in _texts(card), "the newly focused cell was drawn")
    assert [card.channel_box.itemText(i) for i in range(card.channel_box.count())] == ["gfp", "rfp", "dapi"]
    assert card.channel_box.currentText() == "gfp"                           # the chosen channel is kept while offered
    assert any(sv.RAW_STRIPS in t for t in _texts(card))                     # read at the Stage as it is now


def test_a_focus_while_the_card_is_not_on_the_detail_tab_reads_nothing(world):
    from PySide6.QtWidgets import QLabel

    from review.core import inspector_service as svc
    from review.core.cell_focus import set_focused_cell

    card = _open(world)
    svc.show_detail(world.ctx, QLabel("another page's pick", world.window), "Cell")
    request = card.st.request
    set_focused_cell(world.ctx, FocusedCell(well="A01", fov="F001", tp="0", nucleus_id=2))
    assert card.st.request == request and card.cell == CELL


def test_the_card_given_back_to_its_page_shows_the_cell_focused_meanwhile(world, monkeypatch):
    from review.core import inspector_service as svc
    from review.core.cell_focus import set_focused_cell

    ctx, leaf = world.ctx, {"name": "Scatter Plot"}
    monkeypatch.setattr(svc, "current_leaf", lambda _ctx: leaf["name"])

    def visit(name):
        leaf["name"] = name
        svc.sync(ctx)

    visit("Scatter Plot")
    card, insp = _open(world), svc.inspector(ctx)
    other = FocusedCell(well="A01", fov="F001", tp="0", nucleus_id=2)
    visit("Segmentation")
    set_focused_cell(ctx, other)
    world.qtbot.wait(50)
    assert card.cell == CELL                                                 # off the tab: nothing is read
    visit("Scatter Plot")
    assert insp.tabWidget("detail") is card and svc.open_tab(ctx, "detail")
    _until(world, lambda: "Cell 2" in _texts(card), "the cell focused elsewhere was drawn")
    assert card.cell == other
    visit("Segmentation")
    set_focused_cell(ctx, None)
    visit("Scatter Plot")
    assert insp.tabWidget("detail") is None                                  # no cell is focused, so none is shown


def test_a_new_dataset_clears_the_card_takes_it_off_detail_and_refills_its_channels(world):
    card = _open(world)
    card.message.setText("the last dataset's words")
    card.message.setVisible(True)
    world.ctx.state.channel.fluor_channels = ["mcherry"]
    world.ctx.state.dataset.pipeline_info = {**world.ctx.state.dataset.pipeline_info, "nuclear_token": "",
                                             "z": {"handling": "plane", "planes_total": 5}}
    world.ctx.bus.dataset_loaded.emit(world.ctx.state.dataset)
    assert card.cell is None and card._loaded is None and not card._track_row.isVisibleTo(card)
    assert [card.channel_box.itemText(i) for i in range(card.channel_box.count())] == ["mcherry"]
    # The last dataset's pick leaves the Detail tab, so the card is off show and says nothing (opening the inspector on a
    # cell of a dataset that is not a whole volume is refused by ``open_inspector``).
    from review.core import inspector_service

    assert inspector_service.inspector(world.ctx).tabWidget("detail") is None
    assert card.message.text() == "" and card.message.isHidden()


def test_the_run_s_numbers_are_the_row_at_the_cell_s_own_timepoint(world):
    csv = world.mask_path.parent / "A01.csv"
    csv.write_text("well,fov,timepoint,timepoint_hours,channel,nucleus_id,area_px,gfp_mean_intensity,volume_um3,z_extent_planes\n"
                   "A01,F001,1,1.0,gfp,1,253,99.0,9999.0,3\n"                # cell 1 at the NEXT timepoint, listed first
                   "A01,F001,0,0.0,gfp,1,253,25.0,1234.4,3\n")
    world.ctx.state.repo.load_well("A01", csv)
    card = _open(world)
    texts = _texts(card)
    assert "1,234 µm³" in texts and "9,999 µm³" not in texts


def test_cell_row_mask_compares_the_field_and_the_timepoint_normalised():
    import pandas as pd

    from domain.image_identity import cell_row_mask

    rows = pd.DataFrame({"fov": ["001", "1", "2"], "timepoint": ["0", "1", "0"], "nucleus_id": [5, 5, 5]})
    assert list(cell_row_mask(rows, "1", "0", 5)) == [True, False, False]
    # A table that writes its timepoints as floats or with a unit is the same timepoint as the address's bare number, both
    # ways round: compared as text, "24.0" is not "24" and the cell would have no row.
    floats = pd.DataFrame({"fov": ["1", "1", "1"], "timepoint": ["24.0", "48.0", "24h"], "nucleus_id": [5, 5, 6]})
    assert list(cell_row_mask(floats, "1", "24", 5)) == [True, False, False]
    assert list(cell_row_mask(floats, "1", "24", 6)) == [False, False, True]
    assert list(cell_row_mask(rows, "1", "1.0", 5)) == [False, True, False]
    assert cell_row_mask(rows.drop(columns="nucleus_id"), "1", "0", 5) is None
    no_tp = rows.drop(columns="timepoint")
    assert list(cell_row_mask(no_tp, "1", "7", 5)) == [True, True, False]   # no timepoint column: not narrowed by it
    no_fov = rows.drop(columns="fov")
    assert list(cell_row_mask(no_fov, "1", "0", 5)) == [True, False, True]   # no field column: the one field "1"


def _corrected_stack():
    """A 5-plane corrected stack unlike the raw one: plane k is 3k, the disc 15 (k + 1)."""
    stack = np.stack([np.full((H5, W5), 3 * k, np.uint16) for k in range(5)])
    for k in range(5):
        stack[k][DISC5] = 15 * (k + 1)
    return stack


def test_the_corrected_stage_reads_the_corrected_stack_where_it_holds_the_planes(world):
    import tifffile

    from review.core.frame_render import lut_to_u8, tint_rgb
    from review.data import image_discovery as D
    from review.domain import side_views as sv

    stack = _corrected_stack()
    tifffile.imwrite(world.tophat_path, stack, photometric="minisblack", metadata={"axes": "ZYX"})
    D.invalidate_decode_cache()
    world.ctx.state.review_image.image_source = "corrected"
    card = _open(world)
    xz = np.asarray(card._drawn["triplet"]["xz"].images[0].get_array())
    assert np.array_equal(xz, tint_rgb(lut_to_u8(stack[:, 20, 2:50], *LUT_0_100), (255, 255, 255)))
    assert not any(sv.RAW_STRIPS in t for t in _texts(card))


def test_the_channel_box_reads_the_cell_again_in_the_channel_chosen(world, monkeypatch):
    import tifffile

    from review.core.frame_render import lut_to_u8, tint_rgb
    from review.data import frame_load
    from review.data import image_discovery as D

    dapi = world.mask_path.parent / "A01_DAPI_F001_0.tif"
    stack = _corrected_stack()
    tifffile.imwrite(dapi, stack, photometric="minisblack", metadata={"axes": "ZYX"})
    real = frame_load.load_well_channel

    def scan(ctx, cache, well, chan_lower, **kw):
        got = real(ctx, cache, well, chan_lower, **kw)
        return {("F001", "0"): D.ImgRef(disk_path=dapi)} if chan_lower == "dapi" else got

    monkeypatch.setattr(frame_load, "load_well_channel", scan)
    world.ctx.state.image_view.set_lut("dapi", *LUT_0_100)
    card = _open(world)
    first = card._loaded
    card.channel_box.setCurrentText("dapi")                                  # the user's pick, through the real combo
    _until(world, lambda: card._loaded is not None and card._loaded is not first, "the cell was read again")
    assert card._loaded.data.channel == "dapi"
    xz = np.asarray(card._drawn["triplet"]["xz"].images[0].get_array())
    assert np.array_equal(xz, tint_rgb(lut_to_u8(stack[:, 20, 2:50], *LUT_0_100), (255, 255, 255)))
    assert card.params()["channel"] == "dapi"


def test_the_saved_parameters_carry_the_view_and_the_report_draws_the_saved_angle(world, monkeypatch):
    from review.features.cell_inspector import controller, renderer

    world.ctx.state.review_image.image_source = "raw"
    card = _open(world)
    card.right_btn.click()
    card.neighbours_box.setChecked(True)
    _until(world, lambda: card._loaded is not None and card._loaded.with_neighbours, "the neighbours were read")
    rec, filed = _save_through_the_button(world, monkeypatch)
    p = filed["params"]
    assert (p["azim"], p["elev"], p["show_neighbours"], p["stage"]) == (-15.0, 20.0, True, "raw")
    drawn = []
    real = renderer.export
    monkeypatch.setattr(renderer, "export", lambda inp: drawn.append(inp) or real(inp))
    png, _svg, reason = controller.render_saved(world.ctx, rec)
    assert reason == "" and png
    assert (drawn[0].azim, drawn[0].elev, drawn[0].show_neighbours) == (-15.0, 20.0, True) and len(drawn[0].neighbours) == 1


def test_the_saved_picture_is_the_one_the_report_draws_from_the_same_parameters(world, monkeypatch):
    from review.features.cell_inspector import controller

    rec, filed = _save_through_the_button(world, monkeypatch)
    png, _svg, reason = controller.render_saved(world.ctx, rec)
    assert reason == "" and png == filed["png"]                              # one drawing: no hint, no card-only line


def test_the_deck_places_a_saved_inspector_as_saved_and_never_redraws_it(world, monkeypatch):
    """Q204: an inspector record with no vector is placed as its picture. The deck's repair phase does not read the cell, does
    not ask the inspector to draw it and does not snapshot the user's state for it; a tab's record beside it still is
    repaired (the control: the filter is the inspector's, not every record's)."""
    from types import SimpleNamespace

    from review.features.cell_inspector import controller as insp
    from review.features.saved_plots import controller as sp

    rec, _filed = _save_through_the_button(world, monkeypatch)
    rec = SimpleNamespace(**{**vars(rec), "svg_filename": "", "frames_filename": ""})
    asked, snapshots = [], []
    monkeypatch.setattr(insp, "render_saved", lambda *a, **k: asked.append(a) or (b"", b"", "asked"))
    monkeypatch.setattr(sp, "_LiveState", lambda ctx: snapshots.append(1) or SimpleNamespace(restore=lambda _ctx: None))
    store = type("Store", (), {"persist": lambda self, ctx: None})()
    assert sp.regenerate_missing_vectors(world.ctx, store, [rec]) == set()
    assert asked == [] and snapshots == []
    bars = SimpleNamespace(id="b1", tab="Bar Plots", title="Bars", svg_filename="", frames_filename="", params={})
    monkeypatch.setattr(sp, "_card_for_tab", lambda *a: None)
    assert sp.regenerate_missing_vectors(world.ctx, store, [rec, bars]) == set()
    assert asked == [] and snapshots == [1]                                 # the tab's record entered the repair, the inspector's did not


def test_dragging_hides_the_neighbours_wireframes_until_the_drag_ends(world):
    from types import SimpleNamespace

    card = _open(world)
    card.neighbours_box.setChecked(True)
    _until(world, lambda: card._loaded is not None and card._loaded.with_neighbours, "the neighbours were read")
    ax = card._drawn["surface"]
    wires = [c for c in ax.collections if getattr(c, "_aw_neighbour", False)]
    assert len(wires) == 1 and wires[0].get_visible()
    card._on_press(SimpleNamespace(inaxes=ax, button=1, x=100.0, y=100.0))
    card._on_motion(SimpleNamespace(x=120.0, y=100.0))
    assert not wires[0].get_visible() and card.st.azim == pytest.approx(-60.0 - 20 * 0.8)
    card._on_release(SimpleNamespace())
    assert wires[0].get_visible()


def test_a_right_click_on_a_2d_dataset_focuses_the_nucleus_as_before(world):
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent

    from review.core.cell_focus import focused_cell
    from review.features.image_browser.review_image import controller as ri

    ctx = world.ctx
    label = ctx.runtime.review_image.label
    scale = float(ctx.runtime.review_image.scale or 1.0)
    pm = label.pixmap()
    off_x, off_y = max(0, (label.width() - pm.width()) // 2), max(0, (label.height() - pm.height()) // 2)
    ys, xs = np.nonzero(label._mask_arr == 1)
    pos = QPointF((xs[0] + 0.5) * scale + off_x, (ys[0] + 0.5) * scale + off_y)
    ctx.state.dataset.pipeline_info = {**ctx.state.dataset.pipeline_info, "z": {"handling": "plane", "planes_total": 5}}
    ri.on_review_image_click(ctx, QMouseEvent(QEvent.MouseButtonRelease, pos, pos, Qt.RightButton, Qt.RightButton,
                                              Qt.NoModifier), ri._logger)
    assert ctx.widgets.get_or_none("_cell_inspector_card") is None
    assert focused_cell(ctx) is not None and focused_cell(ctx).nucleus_id == 1      # the click was not swallowed


def test_a_right_press_on_a_cell_browser_tile_does_not_visit_the_cell_and_a_left_press_does(world, monkeypatch):
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    from types import SimpleNamespace

    from review.features.image_browser.cell_browser import controller as cb

    visits = []
    monkeypatch.setattr(cb, "on_cell_clicked", lambda ctx, desc: visits.append(desc))
    desc = SimpleNamespace(well="A01", fov="F001", tp_token="0", nucleus_id=1.0, timepoint_h=0.0, spot_count=None)
    tile = cb._CellThumb(world.ctx, desc)

    def press(button):
        return QMouseEvent(QEvent.MouseButtonPress, QPointF(3, 3), QPointF(3, 3), button, button, Qt.NoModifier)

    tile.mousePressEvent(press(Qt.RightButton))
    assert visits == []
    tile.mousePressEvent(press(Qt.LeftButton))
    assert visits == [desc]


def test_after_show_in_scatter_the_card_is_on_the_new_pages_detail_tab_with_no_back(world, monkeypatch):
    from PySide6.QtWidgets import QLabel

    from review.core import inspector_service as svc
    from review.features.scatter import controller as sc

    ax, *_ = _scatter(world, monkeypatch, [("A01", "F001", "0", 1)])
    popup = QLabel("the Cell Browser's pick", world.window)
    svc.show_detail(world.ctx, popup, "Cell")
    card = _open(world)
    assert card.back_btn.isVisibleTo(card) or card.replaced is popup
    real = sc.show_cell

    def page_change_then_show(ctx, *a):
        svc.clear_detail(ctx)                                              # what a page change does to the Detail tab
        return real(ctx, *a)

    monkeypatch.setattr(sc, "show_cell", page_change_then_show)
    card.scatter_btn.click()
    assert svc.inspector(world.ctx).tabWidget("detail") is card
    assert card.replaced is None and not card.back_btn.isVisibleTo(card)   # the last page's pick is not this page's to go back to
    assert len(_rings(ax)) == 1


def test_show_in_scatter_says_when_it_switched_the_plot_to_one_point_per_cell(world, monkeypatch):
    from review.features.scatter.controller import SWITCHED_TO_CELLS

    ax, *_ = _scatter(world, monkeypatch, [("A01", "F001", "0", 1)])
    world.ctx.state.scatter.mode = "aggregate"
    modes = []
    monkeypatch.setattr(world.ctx.runtime.scatter, "set_mode", lambda m: modes.append(m) or setattr(world.ctx.state.scatter, "mode", m))
    said = []
    monkeypatch.setattr(world.ctx.notify, "set_status", lambda text, *a, **k: said.append(text))
    assert world.ctx.features.query("scatter.show_cell", world.ctx, "A01", "F001", "0", 1, default=None) == ""
    assert modes == ["cells"] and said == [SWITCHED_TO_CELLS]


def test_the_canvas_is_pinned_to_the_drawings_height_and_grows_with_a_line(world, monkeypatch):
    import math

    card, _reads = _tracked(world, monkeypatch)
    ratio = float(getattr(card.canvas, "device_pixel_ratio", 1.0) or 1.0)

    def pinned(height_in):
        return math.ceil(height_in * float(card.figure.dpi) / ratio)

    first = card._drawn["height_in"]
    assert card.canvas.minimumHeight() == pinned(first)
    card.next_btn.click()                                                   # the gap's sentence is one more line
    assert card._drawn["height_in"] > first and card.canvas.minimumHeight() == pinned(card._drawn["height_in"])


# ── round 3: the card follows the page; what is filed is what was read ──────────────────────────────────────────

def _dapi(world, monkeypatch):
    """A DAPI stack unlike the GFP one (the corrected-stack numbers), served for ``dapi``; returns it."""
    import tifffile

    from review.data import frame_load
    from review.data import image_discovery as D

    dapi = world.mask_path.parent / "A01_DAPI_F001_0.tif"
    stack = _corrected_stack()
    tifffile.imwrite(dapi, stack, photometric="minisblack", metadata={"axes": "ZYX"})
    real = frame_load.load_well_channel

    def scan(ctx, cache, well, chan_lower, **kw):
        got = real(ctx, cache, well, chan_lower, **kw)
        return {("F001", "0"): D.ImgRef(disk_path=dapi)} if chan_lower == "dapi" else got

    monkeypatch.setattr(frame_load, "load_well_channel", scan)
    world.ctx.state.image_view.set_lut("dapi", *LUT_0_100)
    return stack


def _xz(card):
    return np.asarray(card._drawn["triplet"]["xz"].images[0].get_array())


def test_restoring_the_cell_already_on_show_draws_it_in_the_saved_channel_and_angle(world, monkeypatch):
    """The record names the cell on show, with DAPI (not the default GFP) and a turned angle: the picture must follow, not
    only the controls (the focus moves nowhere, so nothing else would read it again)."""
    from types import SimpleNamespace

    from review.core.frame_render import lut_to_u8, tint_rgb
    from review.features.saved_plots.controller import restore_saved_plot

    stack = _dapi(world, monkeypatch)
    card = _open(world)
    assert card._loaded.data.channel == "gfp" and (card.st.azim, card.st.elev) != (30.0, 55.0)
    params = {**_PARAMS_OF_CELL_1, "channel": "dapi", "azim": 30.0, "elev": 55.0}
    rec = SimpleNamespace(id="i3", title="Cell 1", tab="Cell Inspector", params=params, thresholds={}, summary="", copied_from="")
    _stored(world, monkeypatch, rec)
    restore_saved_plot(world.ctx, "i3")
    _until(world, lambda: card._loaded is not None and card._loaded.data.channel == "dapi", "the cell was read in DAPI")
    assert card.channel_box.currentText() == "dapi"
    assert np.array_equal(_xz(card), tint_rgb(lut_to_u8(stack[:, 20, 2:50], *LUT_0_100), (255, 255, 255)))
    ax = card._drawn["surface"]
    assert (ax.azim, ax.elev) == (30.0, 55.0)


def test_a_stage_change_while_the_card_is_shown_reads_the_cell_again_and_the_saved_stage_is_the_one_read(world):
    import tifffile

    from review.core.frame_render import lut_to_u8, tint_rgb
    from review.data import image_discovery as D

    stack = _corrected_stack()
    tifffile.imwrite(world.tophat_path, stack, photometric="minisblack", metadata={"axes": "ZYX"})
    D.invalidate_decode_cache()
    world.ctx.state.review_image.image_source = "raw"
    card = _open(world)
    world.ctx.state.review_image.image_source = "corrected"                 # the page's Stage moves; nothing announces it
    assert card.params()["stage"] == "raw"                                  # a Save now files the Stage the picture was read at
    _until(world, lambda: card._loaded is not None and card._loaded.stage == "corrected", "the cell was read at the new Stage")
    assert np.array_equal(_xz(card), tint_rgb(lut_to_u8(stack[:, 20, 2:50], *LUT_0_100), (255, 255, 255)))
    assert card.params()["stage"] == "corrected"


def test_a_brightness_change_draws_the_loaded_cell_again_without_reading_it(world, monkeypatch):
    from review.core.frame_render import lut_to_u8, tint_rgb
    from review.features.cell_inspector import worker

    card = _open(world)
    reads = []
    real = worker.load
    monkeypatch.setattr(worker, "load", lambda *a, **k: reads.append(1) or real(*a, **k))
    loaded = card._loaded
    # (0, 30): the crop's own automatic window is (0, 50), so a card that drew in its own window would differ
    world.ctx.state.image_view.set_lut("gfp", 0, 30)
    _until(world, lambda: card._loaded is not None and card._loaded.data.window == (0, 30), "the card took the page's new window")
    stack = np.stack([np.full((H5, W5), k, np.uint16) for k in range(5)])
    for k in range(5):
        stack[k][DISC5] = 10 * (k + 1)
    assert np.array_equal(_xz(card), tint_rgb(lut_to_u8(stack[:, 20, 2:50], 0, 30), (255, 255, 255)))
    assert reads == [] and card._loaded.data.intensity is loaded.data.intensity
    assert card.params()["window"] == [0.0, 30.0] and card.params()["window_rule"] == "shared"


def test_a_brightness_drag_while_the_cell_is_read_does_not_restart_the_read_and_it_lands_in_the_last_window(world, monkeypatch):
    """The page's window moving every 120 ms while a read takes 1.5 s: one read, never restarted, and the picture it lands is drawn
    in the window the page holds when it lands. Wrong implementation: a window change that reads the cell again (a read restarted
    on every step, landing only once the drag stops), or a read that lands in the window it was asked for."""
    import time

    from review.core.frame_render import lut_to_u8, tint_rgb
    from review.features.cell_inspector import worker

    card = _open(world)
    reads = []
    real = worker.load

    def slow(*a, **k):
        reads.append(k.get("lut"))
        time.sleep(1.5)                     # lands after the poll has seen the last window
        return real(*a, **k)

    monkeypatch.setattr(worker, "load", slow)
    card.reload()
    for hi in (40, 35, 30, 25, 20):
        world.ctx.state.image_view.set_lut("gfp", 0, hi)
        world.qtbot.wait(120)
    _until(world, lambda: card._loaded is not None, "the read landed")
    assert len(reads) == 1, reads
    assert card._loaded.data.window == (0, 20) and card._loaded.data.window_rule == "shared"
    stack = np.stack([np.full((H5, W5), k, np.uint16) for k in range(5)])
    for k in range(5):
        stack[k][DISC5] = 10 * (k + 1)
    assert np.array_equal(_xz(card), tint_rgb(lut_to_u8(stack[:, 20, 2:50], 0, 20), (255, 255, 255)))


def test_the_card_stops_comparing_with_the_page_while_it_is_hidden(world):
    from PySide6.QtWidgets import QLabel

    from review.core import inspector_service as svc
    from review.core import page_follow

    card = _open(world)
    assert card._follow.isActive()
    assert card._follow.interval() == page_follow.FOLLOW_MS          # the interval every view that follows the page shares
    svc.show_detail(world.ctx, QLabel("another page's pick", world.window), "Cell")
    assert not card.isVisible() and not card._follow.isActive()


def test_a_channel_added_to_the_dataset_appears_in_the_cards_channel_box(world):
    card = _open(world)
    world.ctx.state.channel.fluor_channels = ["gfp", "rfp"]
    _until(world, lambda: "rfp" in [card.channel_box.itemText(i) for i in range(card.channel_box.count())], "rfp was offered")
    assert card.channel_box.currentText() == "gfp"


def test_the_card_does_not_follow_the_page_while_another_pick_holds_the_detail_tab(world):
    from PySide6.QtWidgets import QLabel

    from review.core import inspector_service as svc

    world.ctx.state.review_image.image_source = "raw"
    card = _open(world)
    svc.show_detail(world.ctx, QLabel("another page's pick", world.window), "Cell")
    request = card.st.request
    world.ctx.state.review_image.image_source = "corrected"
    world.ctx.state.image_view.set_lut("gfp", 0, 50)
    world.qtbot.wait(3 * 400)
    assert card.st.request == request and card._loaded.stage == "raw" and card._loaded.data.window != (0, 50)


@pytest.mark.parametrize(("params", "want"), [
    ({"window_rule": "auto", "window": [3.0, 9.0]}, None),                  # automatic: worked out again from the crop
    ({"window_rule": "shared", "window": [3.0, 9.0]}, (3.0, 9.0)),          # the window the picture was drawn in
    ({"window_rule": "shared", "window": "junk"}, "page"),
    ({}, "page"),                                                           # saved before the window was recorded
])
def test_a_saved_inspector_is_drawn_again_in_the_window_it_was_saved_in(params, want):
    from review.features.cell_inspector import collect, controller

    got = controller.saved_window(params)
    assert got is collect.PAGE_WINDOW if want == "page" else got == want


def test_the_report_draws_a_saved_inspector_in_its_saved_window_not_the_pages(world, monkeypatch):
    from review.features.cell_inspector import controller, renderer

    world.ctx.state.image_view.set_lut("gfp", 0, 50)
    rec, filed = _save_through_the_button(world, monkeypatch)
    assert filed["params"]["window"] == [0.0, 50.0]
    world.ctx.state.image_view.set_lut("gfp", 0, 100)                       # the page moved on since
    drawn = []
    real = renderer.export
    monkeypatch.setattr(renderer, "export", lambda inp: drawn.append(inp) or real(inp))
    _png, _svg, reason = controller.render_saved(world.ctx, rec)
    assert reason == "" and drawn[0].data.window == (0, 50)


def test_show_in_scatter_says_when_a_cells_id_is_not_a_number(world, monkeypatch):
    from review.features.scatter import controller as sc

    _scatter(world, monkeypatch, [("A01", "F001", "0", 1)])
    assert world.ctx.features.query("scatter.show_cell", world.ctx, "A01", "F001", "0", "x7", default=None) == sc.NO_CELL_ID


# ── Round 5: what the card reads and when, what it offers, and what it says ────────────────────────────────────────────

CELL3 = FocusedCell(well="A01", fov="F001", tp="0", nucleus_id=3)          # in the labels, not in the run's table


def test_a_cell_the_run_s_table_has_no_row_for_says_so_on_the_figure_and_the_card(world):
    from review.features.cell_inspector import inspector_compute as ic

    card = _open(world, CELL3)
    assert card._drawn is not None, card.message.text()
    texts = _texts(card)
    assert ic.NO_RUN_ROW.startswith("The run's table has no row for this cell")
    assert " ".join(texts).count("The run's table has no row for this cell") == 1      # on the figure, under the heading
    assert ic.NO_RUN_ROW in card.message.text() and not card.message.isHidden()          # and on the card's line
    card.show_cell(CELL)                                                     # a cell the table has: neither says it
    _until(world, lambda: "Cell 1" in _texts(card), "cell 1 drawn")
    assert not any("has no row" in t for t in _texts(card)) and card.message.isHidden()


def test_the_renderer_says_a_missing_row_only_when_the_row_is_missing():
    from review.features.cell_inspector import inspector_compute as ic
    from review.features.cell_inspector import renderer
    from types import SimpleNamespace

    def said(row):
        data = SimpleNamespace(row=row, window_rule="", channel="gfp", at_edge=False, centre_page=-1, plane_numbers=())
        inp = SimpleNamespace(data=data, track_lines=(), extra=())
        return " ".join(renderer._sentences(inp))

    assert "has no row for this cell" in said({})
    assert "has no row for this cell" not in said({"volume_um3": 1.0})
    assert ic.NO_RUN_ROW.split()[0] == "The"


def test_a_new_dataset_during_a_read_drops_the_read(world, monkeypatch):
    import threading

    from review.features.cell_inspector import worker

    card = _open(world)
    gate = threading.Event()
    real = worker.load

    def slow(ctx, cell, channel, **kw):
        if cell.nucleus_id == 2:
            gate.wait(10)                                                   # cell 2's read is going when the dataset changes
        return real(ctx, cell, channel, **kw)

    monkeypatch.setattr(worker, "load", slow)
    card.show_cell(FocusedCell(well="A01", fov="F001", tp="0", nucleus_id=2))
    world.ctx.bus.dataset_loaded.emit(world.ctx.state.dataset)
    assert card.cell is None and card._drawn is None
    gate.set()
    world.qtbot.wait(600)
    assert card._loaded is None and card._drawn is None and "Cell 2" not in _texts(card)   # the old dataset's cell never lands


def test_a_scatter_pick_keeps_the_scatter_popup_on_the_detail_tab_and_reads_nothing(world, monkeypatch):
    from PySide6.QtWidgets import QApplication

    from review.core import inspector_service as svc
    from review.features.cell_inspector import worker
    from review.features.scatter.cell_viewer_view import open_scatter_cell_viewer

    card = _open(world)
    reads = []
    real = worker.load
    monkeypatch.setattr(worker, "load", lambda ctx, cell, channel, **kw: reads.append(cell.nucleus_id) or real(ctx, cell, channel, **kw))
    open_scatter_cell_viewer(world.ctx, "A01", "", "2", 1)                  # a pick on the Scatter: nucleus 2
    for _ in range(5):
        QApplication.processEvents()
    world.qtbot.wait(300)
    viewer = world.ctx.runtime.scatter.cell_viewer
    assert svc.inspector(world.ctx).tabWidget("detail") is viewer            # the popup, as before (Q203, Q208)
    assert reads == [] and card.cell == CELL                                 # and the hidden card read nothing
    viewer._inspect_btn.click()                                              # the popup's *Inspect cell* brings the card back
    _until(world, lambda: "Cell 2" in _texts(card), "the card on the picked cell")
    assert svc.inspector(world.ctx).tabWidget("detail") is card and reads == [2]


def test_a_focus_while_the_card_is_hidden_is_read_when_it_is_shown_again(world, monkeypatch):
    from review.core import inspector_service as svc
    from review.core.cell_focus import set_focused_cell

    card = _open(world)
    insp = svc.inspector(world.ctx)
    card.hide()                                                              # still the Detail tab's, not on screen
    assert card.on_show() and not card.isVisible()
    request = card.st.request
    set_focused_cell(world.ctx, FocusedCell(well="A01", fov="F001", tp="0", nucleus_id=2))
    world.qtbot.wait(300)
    assert card.st.request == request and card.cell == CELL                 # nothing read while hidden
    card.show()
    _until(world, lambda: "Cell 2" in _texts(card), "the focus that arrived while hidden")
    assert insp.tabWidget("detail") is card


def test_a_newer_focus_replaces_one_still_waiting_and_inspect_on_the_shown_cell_reads_no_other(world):
    from review.core.cell_focus import set_focused_cell

    card = _open(world)
    card.hide()
    set_focused_cell(world.ctx, FocusedCell(well="A01", fov="F001", tp="0", nucleus_id=2))
    set_focused_cell(world.ctx, CELL)                                        # back to the cell on show before it is shown
    request = card.st.request
    card.show()
    world.qtbot.wait(300)
    assert card.st.request == request and card.cell == CELL and "Cell 2" not in _texts(card)


def test_save_and_scatter_are_offered_only_with_something_to_act_on_and_say_why_not(world, monkeypatch):
    import threading

    from review.features.cell_inspector import inspector_view as iv
    from review.features.cell_inspector import worker

    from review.features.cell_inspector import controller
    card = controller._card(world.ctx)
    assert not card.save_btn.isEnabled() and card.save_btn.toolTip() == iv.NOTHING_TO_SAVE
    assert not card.scatter_btn.isEnabled() and card.scatter_btn.toolTip() == iv.NO_CELL_SHOWN
    card = _open(world)
    assert card.save_btn.isEnabled() and card.scatter_btn.isEnabled() and card.save_btn.toolTip() == ""
    gate = threading.Event()
    real = worker.load
    monkeypatch.setattr(worker, "load", lambda *a, **k: gate.wait(10) and real(*a, **k))
    card.show_cell(FocusedCell(well="A01", fov="F001", tp="0", nucleus_id=2))
    assert not card.save_btn.isEnabled() and card.save_btn.toolTip() == iv.NOTHING_TO_SAVE    # reading: nothing to save
    assert card.scatter_btn.isEnabled()                                                      # but there is a cell
    gate.set()
    _until(world, lambda: card.save_btn.isEnabled(), "save offered once drawn")
    card.show_cell(FocusedCell(well="A01", fov="F001", tp="0", nucleus_id=9))                # a cell that is gone
    _until(world, lambda: "no longer in the segmentation" in card.message.text(), "the gone cell named")
    assert not card.save_btn.isEnabled() and card.save_btn.toolTip() == iv.NOTHING_TO_SAVE
    world.ctx.bus.dataset_loaded.emit(world.ctx.state.dataset)
    assert not card.scatter_btn.isEnabled() and card.scatter_btn.toolTip() == iv.NO_CELL_SHOWN


def test_show_in_scatter_keeps_the_flat_field_shortfall_on_the_card(world, monkeypatch):
    from review.features.cell_inspector.collect import FLATFIELD_FAILED

    _flat_world(world, monkeypatch, build_fails=True)
    _scatter(world, monkeypatch, [("A01", "F001", "0", 1)])
    card = _open(world)
    assert FLATFIELD_FAILED in card.message.text()
    card.scatter_btn.click()                                                 # found and ringed: it says nothing new
    assert card.message.text() == FLATFIELD_FAILED and not card.message.isHidden()


def test_a_stage_reload_after_a_gap_step_clears_the_gap_line(world, monkeypatch):
    card, _reads = _tracked(world, monkeypatch)
    card.next_btn.click()
    assert "No cell at t 1." in _texts(card) and card.track_label.text() == "Frame 2 of 3"
    card.reload()                                                            # what a Stage change does
    _until(world, lambda: card._drawn is not None and card.message.isHidden(), "cell 1 read again")
    assert "No cell at t 1." not in _texts(card)
    assert card.track_label.text() == "Frame 1 of 3"                         # the stepper is back on the cell on show


def test_a_strided_run_s_cell_is_read_on_the_raw_planes_it_was_measured_on(world):
    """A run with a stride of 2 wrote labels for the planes it measured (acquisition indices 0, 2 and 4) beside a raw member of all
    five: the Raw Stage reads the raw member's pages at those planes, whose discs hold 10, 30 and 50. Wrong implementations: the
    figure refused as "does not match" because three pages are not five (what the inspector did), or the raw pages 0, 1 and 2."""
    from pipeline.zstack import write_stack
    from review.data import image_discovery as D
    from review.features.cell_inspector.collect import read_cell

    write_stack(world.mask_path, _labels()[[0, 2, 4]], z_step_um=4.0, plane_indices=[0, 2, 4])
    D.invalidate_decode_cache()
    data = read_cell(world.ctx, CELL, "gfp", stage="raw", lut=None)
    assert not isinstance(data, str), data
    assert data.plane_numbers == (1, 3, 5) and data.intensity.shape[0] == 3
    assert [float(data.intensity[k][data.mask[k]].max()) for k in (1, 2)] == [30.0, 50.0]


def test_a_z_range_run_counts_the_cell_s_planes_against_the_acquisition_not_the_measured_planes(world):
    """A run with a Z range of acquisition planes 3–5 (indices 2, 3 and 4) of five wrote three label pages; the cell sits on its
    measured pages 1 and 2, acquisition planes 4 and 5. The Planes row counts those numbers against the five planes acquired.
    Wrong implementation: against the three measured pages ("4–5 of 3", what the inspector printed: the label volume's depth)."""
    from pipeline.zstack import write_stack
    from review.data import image_discovery as D
    from review.features.cell_inspector.collect import read_cell

    write_stack(world.mask_path, _labels()[[2, 3, 4]], z_step_um=2.0, plane_indices=[2, 3, 4])
    D.invalidate_decode_cache()
    data = read_cell(world.ctx, CELL, "gfp", stage="raw", lut=None)
    assert not isinstance(data, str), data
    assert data.depth == 3 and data.total_planes == 5
