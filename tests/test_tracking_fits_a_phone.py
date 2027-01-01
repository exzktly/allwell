"""Row J12: the Tracking page at a phone's size, through the page's real builder in a minimal shell.

The page writes no phone code of its own (``DESIGN.md`` section 7): its ``ControlBand`` declares itself ``controls``, its
``PlotCard`` builds its canvas with ``make_canvas``, and the shell does the rest. So what is measured here is what the page
hands the shell, at the sizes a phone gives it, and every one of those surfaces appears only after something is pressed or
chosen (CLAUDE.md section 7.10 #1), which the every-page render test measures as the page opens and never again:

* the Controls sheet's form, for each of the five views (the band's controls moved into a page of the sheet and read
  downward);
* the track viewer in the inspector's Detail tab, once a track is focused;
* the notice that names the wells a figure leaves out;
* the Traces figure with two groups, in both ``Panels`` settings, and the figures of the other views;
* the viewer's sentence for missing images, the return notice and the Correct menu.

The phone is the minimal shell's: a window of the phone's size, the touch sizes of ``tests/_touch_sizes.py`` applied to
every widget (a width a builder fixed is multiplied there, and a width that fits at the desk's sizes does not fit at the
phone's), and a ``_Sheet`` registered as the phone's host for the inspector, as ``PhoneShell`` registers one. The page is
built upright (``432 x 900`` in a ``432 x 936`` screen, its sheet ``432 x 818``) and sideways (``900 x 432`` in
``936 x 432``, its sheet the right-hand panel).

The surfaces rows K4, L7 and L10 added are measured too, through the same page: the sentence the viewer shows when the
images are not there (a folder's path has no space in it), the notice that offers a Motile Tracker return (its sentence
and its Apply and Discard buttons, on a return made as ``tests/test_tracking_return_notice.py`` makes it), and the
Correct menu with its *Discard corrections of <well> · field <fov>* entry, whose width is held to the screen's.
"""

from __future__ import annotations

from contextlib import contextmanager
from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")
pytest.importorskip("tifffile")

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QAbstractScrollArea, QWidget  # noqa: E402

from tests import _layout_checks as lc  # noqa: E402
from tests._minimal_shell import build_page  # noqa: E402
from tests._screens import DUO_UPRIGHT, PHONE_SIDEWAYS, PHONE_UPRIGHT, FakeScreen, pump  # noqa: E402
from tests.fixtures.tracked_dataset import build_tracked_dataset  # noqa: E402
from tests.test_a_spec_page_fits_once_its_row_is_pressed import _sideways_sheet  # noqa: E402
from tests.test_nanowell_subset_fits_a_phone import _Sheet  # noqa: E402

VIEWS = ("traces", "lineage", "divisions", "motility", "table")
HELD = ("upright", "sideways")
#: The touch floor of a step or play button and a thumbnail, in logical pixels (DESIGN.md section 7).
TOUCH_PX = 44


@pytest.fixture(autouse=True)
def clean_memo():
    from review.data import track_store

    track_store.clear_memo()
    yield
    track_store.clear_memo()


@pytest.fixture
def phone_layout_on():
    """Phone layout on for the test, through ``phone_layout`` as the shell turns it on, so a widget that follows it (the
    viewer) is arranged for a phone; off again afterwards."""
    from core import phone_layout

    phone_layout.set_on(True)
    yield
    phone_layout.set_on(False)


@contextmanager
def _phone(qtbot, qapp, tmp_path, held: str, **kwargs):
    """:func:`_phone_page` with the figures laid out against the rc values the app pins (``startup.mpl_rc``).

    The app pins ``figure.dpi`` to 100 before its first figure; this test process does not, and a machine whose site
    ``matplotlibrc`` says 200 (this container's does) draws every figure at twice the app's type size in half its
    inches. The first version of these tests ran there, and passed figures that the page-render run, which does pin,
    found overlapping on the same screens."""
    import matplotlib

    from startup import mpl_rc

    with matplotlib.rc_context(mpl_rc.APP_RC):
        with _phone_page(qtbot, qapp, tmp_path, held, **kwargs) as phone:
            yield phone


@contextmanager
def _phone_page(qtbot, qapp, tmp_path, held: str, *, wells=("A01", "A02"), select=None, min_steps=0, **dataset):
    """The Tracking page built on a tracked dataset, in a phone held *held*: ``SimpleNamespace(ctx, window, sheet, unit,
    screen, state)`` with *select* (default *wells*) chosen and collected, GFP shown, the touch sizes applied to every
    widget that exists and the sheet registered as the inspector's host."""
    from core import phone_layout
    from review.core import inspector_service as svc
    from review.data.metric_labels import METRIC_KEY_TO_LABEL
    from review.features.tracking import controller
    from tests._touch_sizes import touch_sizes
    from ui import theme

    if held == "duo":
        # The unfolded Duo held upright (939 x 1335): the Controls sheet is a column at the left of the page, 374 px
        # wide (the page-render run's figure), and the page keeps the 514 that are left. The viewer needs more than
        # the sheet's 1,250 px at that width (its wrapped captions), so it scrolls down, as the real sheet does.
        screen, window_size, sheet_size = DUO_UPRIGHT, (514, 1250), (374, 1250)
    elif held == "upright":
        screen, window_size, sheet_size = PHONE_UPRIGHT, (432, 900), (432, 818)
    else:
        screen, window_size, sheet_size = PHONE_SIDEWAYS, (900, 432), _sideways_sheet()
    dataset.setdefault("fovs", ("001",))
    dataset.setdefault("gap_fov", None)
    dataset.setdefault("copies", {})
    dataset.setdefault("with_images", True)
    with FakeScreen(screen):
        ds = build_tracked_dataset(tmp_path / "ds", wells=wells, **dataset)
        ctx = build_page(qtbot, "Tracking", ds.out_dir, size=window_size)[0]
        ctx.state.dataset.in_dir = ds.in_dir
        # On a phone the rail is a drawer and the band is in the Controls sheet: the page is the window's whole width.
        ctx.window._h_pane.widget(0).hide()
        _band_of(ctx).hide()
        ctx.window.setStyleSheet(theme.qss())
        sheet = _Sheet(qtbot, ctx, sheet_size)
        sheet.holder.setStyleSheet(theme.qss())
        svc.set_phone_host(ctx, sheet)
        st = ctx.state.feature_slice("tracking")
        st.channel, st.metric, st.min_steps = "GFP", METRIC_KEY_TO_LABEL["mean_intensity"], min_steps
        chosen = tuple(select or wells)
        ctx.state.selection.selected_wells = set(chosen)
        controller.tr_on_selection_changed(ctx)
        qtbot.waitUntil(lambda: st.bridge is None and st.data is not None and set(chosen) <= set(st.data), timeout=10000)
        pump(qapp, 20, 100)
        tops = (ctx.window, sheet.holder, svc.inspector(ctx))
        with touch_sizes(qapp, screen, [w for top in tops for w in (top, *top.findChildren(QWidget))]) as unit:
            ctx.window.setStyleSheet(theme.qss())
            sheet.holder.setStyleSheet(theme.qss())
            ctx.window.resize(*window_size)
            pump(qapp, 20, 100)
            assert phone_layout.is_on() and ctx.window.width() == window_size[0], ctx.window.width()
            yield SimpleNamespace(ctx=ctx, window=ctx.window, sheet=sheet, unit=unit, screen=screen, state=st,
                                  dataset=ds, qtbot=qtbot, qapp=qapp)


def _show_view(phone, view: str) -> None:
    from review.features.tracking import controller

    controller.set_view(phone.ctx, view)
    phone.qtbot.wait(50)
    pump(phone.qapp, 20, 100)


def _say(findings) -> str:
    return "\n".join(f"{f.check}: {f.widget}: {f.detail}" for f in findings)


# ── the Controls sheet's form, for each view ────────────────────────────────────────────────────────────────


def _band_of(ctx):
    from widgets.control_band import ControlBand

    band = ctx.widgets.get("_tr_channel_cb")
    while band is not None and not isinstance(band, ControlBand):
        band = band.parentWidget()
    assert band is not None, "the Tracking page has no control band"
    return band


@contextmanager
def _form(phone):
    """The page's band laid out as the phone's Controls sheet lays it out (``PhoneShell.open_controls``): a form in a page
    of the sheet's own, the inspector's Data tab, and the sheet opened."""
    from core import phone_layout
    from review.core import inspector_service as svc
    from ui.controls.sheet import rebuild_for_sheet

    ctx, sheet = phone.ctx, phone.sheet
    band = _band_of(ctx)
    page = QWidget()
    unit = phone.unit
    band.setForm(True, label_width=phone_layout.touch_px(unit, phone_layout.SHEET_LABEL_PT),
                 row_height=phone_layout.touch_px(unit, phone_layout.TOUCH_ROW_PT),
                 gap=phone_layout.touch_px(unit, phone_layout.TOUCH_GAP_PT), rebuild=rebuild_for_sheet, host=page)
    insp = svc.inspector(ctx)
    insp.setTabWidget("data", page, owned=True)
    sheet.open_inspector()
    insp.showTab("data")
    pump(phone.qapp, 20, 150)
    try:
        yield page
    finally:
        band.setForm(False)
        sheet.close_inspector()
        pump(phone.qapp, 10, 50)


def _sideways_scroll(sheet) -> list[str]:
    """Every scroll area of the sheet that scrolls sideways, and by how much."""
    return [f"{type(a).__name__} scrolls {a.horizontalScrollBar().maximum()} px sideways"
            for a in sheet.holder.findChildren(QAbstractScrollArea)
            if a.isVisibleTo(sheet.holder) and a.horizontalScrollBar().maximum() > 0
            and not isinstance(a.parentWidget(), QAbstractScrollArea)]


def _too_wide(page, sheet) -> list[str]:
    """Each visible control of the form whose right edge is past the sheet's."""
    wide = []
    limit = sheet.holder.width()
    for w in lc.visible_widgets(page):
        if not lc._is_control(w):
            continue
        right = w.mapTo(sheet.holder, w.rect().topRight()).x()
        if right > limit:
            wide.append(f"{type(w).__name__} {getattr(w, 'text', lambda: '')() or w.objectName()!r}: "
                        f"{w.width()} px wide, right edge {right} of the sheet's {limit}")
    return wide


#: A control each view's form must hold, so that a form that built nothing (and so measured nothing) fails: the
#: ``specId`` of one control that is the view's own.
OWN_CONTROL = {"traces": "x_mode", "lineage": "colour_by", "divisions": "min_cycle_steps", "motility": "msd_min_steps",
               "table": "table_search"}


@pytest.mark.parametrize("held", (*HELD, "duo"))
def test_the_controls_sheet_of_each_view_reads_downward_and_never_scrolls_sideways(
        held, qtbot, qapp, tmp_path, phone_layout_on):
    with _phone(qtbot, qapp, tmp_path, held) as phone:
        # On the unfolded Duo only the Traces form: it is the one whose Time axis choice (the segmented control that
        # collapses into a combo) was clipped there. The other views' forms are measured on the Duo in the real app by
        # the every-page run (this fixture's sheet is a fixed 374 px column, which the Table's form does not follow).
        for view in (("traces",) if held == "duo" else VIEWS):
            _show_view(phone, view)
            with _form(phone) as page:
                spec_ids = {w.property("specId") for w in lc.visible_widgets(page)}
                assert OWN_CONTROL[view] in spec_ids, f"{view}: the sheet's form holds no {OWN_CONTROL[view]!r}: {spec_ids}"
                wide = _too_wide(page, phone.sheet)
                assert not wide, f"{view} held {held}: " + "; ".join(wide)
                sideways = _sideways_scroll(phone.sheet)
                assert not sideways, f"{view} held {held}: " + "; ".join(sideways)
                findings = [f for check in (lc.clipped_text, lc.clipped_fields, lc.cut_off_controls, lc.off_window,
                                            lc.spec_labels_clipped, lc.small_touch_targets)
                            for f in check(phone.sheet.holder)]
                assert not findings, f"{view} held {held}:\n" + _say(findings)


@pytest.mark.parametrize("held", HELD)
@pytest.mark.parametrize("show", ("one", "field"))
def test_the_row_that_chooses_a_lineage_stays_on_the_page_and_fits_it(held, show, qtbot, qapp, tmp_path, phone_layout_on):
    with _phone(qtbot, qapp, tmp_path, held) as phone:
        _show_view(phone, "lineage")
        phone.ctx.widgets.get("_tr_binder").write("lineage_show", show)
        pump(qapp, 20, 100)
        row = phone.ctx.widgets.get("_tr_lineage_row")
        assert row.isVisible() and row.width() <= phone.window.width()
        inside = [w for w in lc.visible_widgets(row) if lc._is_control(w)]
        assert {w.property("specId") for w in inside} >= (
            {"lineage_show", "lineage"} if show == "one" else {"lineage_show", "lineage_field", "lineage_dividing"})
        out = [f"{type(w).__name__} {w.toolTip()!r}" for w in inside
               if not row.rect().contains(w.mapTo(row, w.rect().topLeft()))
               or not row.rect().contains(w.mapTo(row, w.rect().bottomRight()))]
        assert not out, f"held {held}: outside the row: {out}"
        findings = [f for check in (lc.clipped_text, lc.clipped_fields, lc.cut_off_controls, lc.small_touch_targets,
                                    lc.spec_labels_clipped)
                    for f in check(row)]
        assert not findings, f"held {held}:\n" + _say(findings)


def test_the_page_is_held_to_the_least_height_of_the_view_on_show_and_not_of_the_tallest(qtbot, qapp, tmp_path, phone_layout_on):
    """Held sideways, the Lineage view's row and the hidden Cells view's least height together were taller than the phone."""
    with _phone(qtbot, qapp, tmp_path, "sideways") as phone:
        least = {}
        for view in ("cells", "lineage"):
            _show_view(phone, view)
            pump(qapp, 20, 100)
            stack = phone.ctx.widgets.get("_tr_card_scroll").parentWidget()
            least[view] = stack.minimumSizeHint().height()
        # Cells puts its pictures side by side on a sideways phone, so it needs far less height than it did stacked; it
        # still needs more than Lineage, which is what shows that the page follows the view on show.
        assert least["cells"] > 150 > least["lineage"], least


# ── the viewer, in the Detail tab ───────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("held", (*HELD, "duo"))
def test_the_viewer_is_the_detail_tab_of_the_sheet_and_every_part_fits_it(held, qtbot, qapp, tmp_path, phone_layout_on):
    from review.core import inspector_service as svc
    from review.features.tracking import _viewer_phone, controller

    with _phone(qtbot, qapp, tmp_path, held) as phone:
        ctx = phone.ctx
        controller.set_focus(ctx, "A01", 1)                       # the track that lives the whole movie: twelve frames
        viewer = ctx.widgets.get("_tr_viewer")
        qtbot.waitUntil(lambda: viewer.loaded_count() == 12, timeout=10000)
        pump(qapp, 20, 150)
        insp = svc.inspector(ctx)
        assert insp.tabWidget("detail") is viewer and phone.sheet.holder.isAncestorOf(viewer)
        assert insp.currentTab() == "detail" and phone.sheet.inspector_is_open()
        # Never a panel below the figure: the viewer is under the inspector and nowhere in the page.
        assert not ctx.widgets.get("_tr_status").parentWidget().isAncestorOf(viewer)
        placed = {n: viewer.layout().indexOf(w) for n, w in viewer._sections.items()}
        expected = list(_viewer_phone.PHONE_ORDER)
        if held == "sideways":          # the frame and the brightness stand side by side, together where the frame was
            expected = [n for n in expected if n not in ("frame", "brightness")]
            pair = viewer._frame.parentWidget()
            assert viewer._brightness.parentWidget() is pair and viewer.layout().indexOf(pair) == 1
        assert sorted((n for n, i in placed.items() if i >= 0), key=placed.get) == expected
        limit = phone.sheet.holder.width()
        assert viewer.width() <= limit and viewer.minimumSizeHint().width() <= limit
        # Nothing squeezed: the viewer is as tall as its wrapped captions need at its width (the Detail tab scrolls down
        # when that is more than the sheet, and a viewer lent with ``fill`` was given the sheet's height instead).
        assert viewer.height() >= viewer.heightForWidth(viewer.width()), (viewer.height(), viewer.heightForWidth(viewer.width()))
        assert not _sideways_scroll_outside_strip(phone.sheet, viewer), "the Detail tab scrolls sideways"
        # No part wider than the tab; the filmstrip is the one thing that scrolls sideways, inside its own area.
        cut = []
        for w in lc.visible_widgets(viewer):
            if viewer._scroll.isAncestorOf(w):
                continue
            right = w.mapTo(phone.sheet.holder, w.rect().topRight()).x()
            if right > limit:
                cut.append(f"{type(w).__name__} {getattr(w, 'text', lambda: '')() or w.objectName()!r}: right edge {right}")
        assert not cut, f"held {held}: parts of the viewer past the sheet's {limit} px:\n" + "\n".join(cut)
        assert viewer._row_host.isVisibleTo(viewer) and viewer._flow_host.isHidden()
        assert all(t.parent() is viewer._row_host for t in viewer._thumbs)
        assert viewer._scroll.horizontalScrollBar().maximum() > 0, "twelve thumbnails are not one sideways row"
        assert viewer._scroll.verticalScrollBar().maximum() == 0, "the filmstrip scrolls down: it is a contact sheet"
        # The touch floor: the step and play buttons and every thumbnail.
        small = [f"{name}: {b.width()} x {b.height()}" for name, b in
                 (("back", viewer._back_btn), ("play", viewer._play_btn), ("forward", viewer._fwd_btn))
                 if min(b.width(), b.height()) < TOUCH_PX]
        small += [f"thumbnail {t.index}: {t.width()} x {t.height()}" for t in viewer._thumbs
                  if min(t.width(), t.height()) < TOUCH_PX]
        assert len(viewer._thumbs) == 12 and not small, f"held {held}: under {TOUCH_PX} px: {small}"
        headers = [viewer._sections[n].header() for n in ("frames", "goto")]        # this track has no relatives
        assert all(h.isVisibleTo(viewer) and h.height() >= TOUCH_PX for h in headers), [h.height() for h in headers]
        findings = [f for check in (lc.clipped_text, lc.cut_off_controls, lc.off_window, lc.small_touch_targets, lc.wrapped_buttons)
                    for f in check(phone.sheet.holder)]
        assert not findings, f"held {held}:\n" + _say(findings)


def _sideways_scroll_outside_strip(sheet, viewer) -> list[str]:
    return [s for a in sheet.holder.findChildren(QAbstractScrollArea)
            if a is not viewer._scroll and a.isVisibleTo(sheet.holder) and a.horizontalScrollBar().maximum() > 0
            for s in [type(a).__name__]]


# ── the notice that names the wells a figure leaves out ─────────────────────────────────────────────────────


@pytest.mark.parametrize("held", HELD)
def test_the_notice_naming_five_wells_wraps_inside_the_page_and_is_whole(held, qtbot, qapp, tmp_path, phone_layout_on):
    wells = tuple(f"{row}01" for row in "ABCDEFGH")
    with _phone(qtbot, qapp, tmp_path, held, wells=wells, failed=wells[1:], with_images=False) as phone:
        notice = phone.ctx.widgets.get("_tr_notice")
        assert not notice.isHidden()
        assert notice.lead() == "7 of 8 selected wells have no tracks."
        text = notice.text()
        assert text.startswith("B01: ") and "F01: " in text and "G01: " not in text and "And 2 more." in text
        window = phone.window
        right = notice.mapTo(window, notice.rect().topRight()).x()
        assert notice.isVisibleTo(window) and right <= window.width(), f"the notice ends at {right} of {window.width()}"
        # The sentence wraps: it is taller than one line, and nothing of it is cut.
        label = notice._label
        assert label.height() >= 2 * label.fontMetrics().height(), (label.height(), label.fontMetrics().height())
        assert label.height() >= label.heightForWidth(label.width()) - 2
        findings = [f for check in (lc.clipped_text, lc.off_window) for f in check(window)]
        findings = [f for f in findings if "notice" in f.widget.lower() or "QLabel" in f.widget]
        assert not findings, _say(findings)


# ── the figures ─────────────────────────────────────────────────────────────────────────────────────────────


def _redraw(phone) -> None:
    from review.features.tracking import controller

    controller.tr_redraw(phone.ctx)
    pump(phone.qapp, 20, 150)
    phone.ctx.widgets.get("_tr_canvas").draw()


def _axes_rect(ax, fig):
    """The axes' place in pixels, in the figure's own coordinates (y up)."""
    return ax.get_position().transformed(fig.transFigure)


def _panels(fig):
    """The figure's drawn panels (an axes with a line, not a legend or colour-bar frame)."""
    return [ax for ax in fig.axes if ax.get_visible() and ax.get_position().width > 0]


@pytest.mark.parametrize("min_steps", (0, 4), ids=("every-track", "short-tracks-left-out"))
@pytest.mark.parametrize("held", HELD)
def test_a_traces_figure_with_two_groups_stacks_its_panels_and_keeps_every_text_inside(
        held, min_steps, qtbot, qapp, tmp_path, phone_layout_on):
    """With ``min_steps`` 4 the caption carries the warning line about the tracks left out as well (the every-page run's
    figure), which is a second block of caption lines to keep apart from the first."""
    with _phone(qtbot, qapp, tmp_path, held, min_steps=min_steps) as phone:
        ctx = phone.ctx
        _show_view(phone, "traces")
        fig, canvas = ctx.widgets.get("_tr_fig"), ctx.widgets.get("_tr_canvas")
        for panels, count in (("per_group", 2), ("together", 1)):
            phone.state.panels = panels
            _redraw(phone)
            assert canvas.width() <= phone.window.width()
            axes = [ax for ax in fig.axes]
            assert len(axes) == count, (panels, len(axes))
            rects = [_axes_rect(ax, fig) for ax in axes]
            for ax, r in zip(axes, rects):
                assert r.x0 >= -0.5 and r.x1 <= fig.bbox.width + 0.5 and r.y0 >= -0.5 and r.y1 <= fig.bbox.height + 0.5, (
                    panels, ax.get_title(loc="left"), r.extents)
            if count == 2:
                # One group above the other: the same left edge and width, the second wholly below the first.
                assert abs(rects[0].x0 - rects[1].x0) < 1 and abs(rects[0].width - rects[1].width) < 1, [r.extents for r in rects]
                assert rects[1].y1 <= rects[0].y0, [r.extents for r in rects]
            captions = [t for t in fig.texts if (t.get_gid() or "").startswith("caption:")]
            assert captions, "the figure carries no caption"
            renderer = canvas.get_renderer()
            for text in captions:
                extent = text.get_window_extent(renderer)
                assert extent.x0 >= -0.5 and extent.x1 <= fig.bbox.width + 0.5, (panels, text.get_text(), extent.extents)
            for legend in fig.legends:
                extent = legend.get_window_extent(renderer)
                assert extent.x0 >= -0.5 and extent.x1 <= fig.bbox.width + 0.5, (panels, "legend", extent.extents)
                # The legend is clear of every panel and every text the figure carries.
                for ax in axes:
                    assert not extent.overlaps(ax.get_tightbbox(renderer)), (panels, "legend over", ax.get_title(loc="left"))
                for text in captions:
                    assert not extent.overlaps(text.get_window_extent(renderer)), (panels, "legend over a caption")
            findings = [f for check in (lc.figure_text_outside, lc.figure_text_overlap, lc.figure_axes_squeezed)
                        for f in check(phone.window)]
            assert not findings, f"Panels {panels}:\n" + _say(findings)


def _figure_cases():
    for view in ("lineage", "divisions", "motility"):
        for held in HELD:
            yield pytest.param(view, held, id=f"{view}-{held}")


@pytest.mark.parametrize("view, held", list(_figure_cases()))
def test_the_other_figures_keep_every_text_inside_at_a_phone_width(view, held, qtbot, qapp, tmp_path, phone_layout_on):
    with _phone(qtbot, qapp, tmp_path, held) as phone:
        _show_view(phone, view)
        _redraw(phone)
        fig = phone.ctx.widgets.get("_tr_fig")
        assert fig.axes, f"{view}: nothing was drawn"
        findings = [f for check in (lc.figure_text_outside, lc.figure_text_overlap, lc.figure_axes_squeezed)
                    for f in check(phone.window)]
        assert not findings, f"{view} held {held}:\n" + _say(findings)


@pytest.mark.parametrize("view", ("divisions", "motility"))
@pytest.mark.parametrize("held", HELD)
def test_phone_layouts_sizing_of_the_canvas_keeps_the_height_the_figure_was_drawn_for(
        view, held, qtbot, qapp, tmp_path, phone_layout_on):
    """The page-render run found stacked Divisions and Motility figures squeezed into a quarter of their height with
    their panels over one another, which this file's own figure tests did not: they never ran ``PhoneShell.size_canvas``,
    which every resize and every draw that finds the rows changed runs, and which replaced the page's pin (15 and 23
    inches) with the first look's minimum or the rows' share (990 px). The figure is drawn in inches, so a canvas
    shorter than the inches it was drawn for is the defect."""
    from types import SimpleNamespace

    from ui.phone_shell import PhoneShell

    with _phone(qtbot, qapp, tmp_path, held) as phone:
        canvas = phone.ctx.widgets.get("_tr_canvas")
        shell = SimpleNamespace(pt=lambda p: round(p * phone.unit), _swipe_plot_area=lambda _c, _on: None)
        PhoneShell.size_canvas(shell, canvas, True)          # the first look, when the page has pinned nothing yet
        _show_view(phone, view)
        _redraw(phone)
        pinned = canvas.minimumHeight()
        assert pinned > 0, f"{view}: the page did not pin its canvas"
        for _ in range(2):                                   # a resize, then a draw that found the rows changed
            PhoneShell.size_canvas(shell, canvas, True)
            assert canvas.minimumHeight() >= pinned, (view, held, canvas.minimumHeight(), pinned)
        _redraw(phone)
        assert canvas.height() >= pinned
        findings = [f for check in (lc.figure_text_outside, lc.figure_text_overlap, lc.figure_axes_squeezed)
                    for f in check(phone.window)]
        assert not findings, f"{view} held {held} after the canvas was sized:\n" + _say(findings)


@pytest.mark.parametrize("held", HELD)
def test_the_table_keeps_its_own_width_and_the_status_line_wraps(held, qtbot, qapp, tmp_path, phone_layout_on):
    with _phone(qtbot, qapp, tmp_path, held) as phone:
        _show_view(phone, "table")
        table = phone.ctx.widgets.get("_tr_table")
        qtbot.waitUntil(lambda: table.rowCount() > 0, timeout=10000)
        limit = phone.window.width()
        assert table.isVisibleTo(phone.window) and table.width() <= limit
        assert sum(table.columnWidth(c) for c in range(table.columnCount())) > table.width()
        assert table.horizontalScrollBar().maximum() > 0
        status = phone.ctx.widgets.get("_tr_status")
        assert status.wordWrap() and status.text() and status.width() <= limit
        findings = [f for check in (lc.clipped_text, lc.clipped_fields, lc.wide_tables, lc.off_window)
                    for f in check(phone.window)]
        assert not findings, _say(findings)


def test_every_column_of_the_table_is_as_wide_as_its_header(qtbot, qapp, tmp_path, phone_layout_on):
    """``resizeColumnsToContents`` sizes a column for its cells, so a short cell under 'Net displacement (px)' cut the
    heading ("header 183px wide in 161px"); a column is now at least its header's own size hint."""
    with _phone(qtbot, qapp, tmp_path, "upright") as phone:
        _show_view(phone, "table")
        table = phone.ctx.widgets.get("_tr_table")
        qtbot.waitUntil(lambda: table.rowCount() > 0, timeout=10000)
        header = table.horizontalHeader()
        short = [(table.model().headerData(c, Qt.Horizontal), header.sectionSize(c), header.sectionSizeHint(c))
                 for c in range(table.columnCount()) if header.sectionSize(c) < header.sectionSizeHint(c)]
        assert not short, short


def test_the_search_field_is_wide_enough_for_its_placeholder(qtbot, qapp, tmp_path, phone_layout_on):
    """'Well, track or lineage…' was cut at 119 px of 140 on the desk and at 168 of 237 on a Duo; the field is as wide as
    its placeholder (the sheet's form builds the field again, so the sheet's is measured too)."""
    from PySide6.QtGui import QFontMetrics

    from ui.metrics import text_width

    with _phone(qtbot, qapp, tmp_path, "upright") as phone:
        _show_view(phone, "table")
        with _form(phone) as page:
            edits = [w for w in lc.visible_widgets(page) if w.property("specId") == "table_search"]
            assert edits, "the sheet's form holds no Search field"
            for edit in edits:
                # The width the style gives a line edit for its placeholder, the page's own measure: the field is no
                # narrower than it, and the minimum the page holds is that and nothing more.
                need = text_width(edit, edit.placeholderText())
                assert edit.minimumWidth() == need, (edit.minimumWidth(), need)
                assert edit.width() >= need, (edit.width(), need)
                assert need > QFontMetrics(edit.font()).horizontalAdvance(edit.placeholderText())
            findings = lc.clipped_fields(phone.sheet.holder)
            assert not findings, _say(findings)


def test_the_status_line_starts_at_the_pages_inset(qtbot, qapp, tmp_path, phone_layout_on):
    from ui import theme

    with _phone(qtbot, qapp, tmp_path, "upright") as phone:
        status = phone.ctx.widgets.get("_tr_status")
        assert status.isVisibleTo(phone.window) and status.text()
        # Where its first letter is drawn, in the page's own coordinates: the label's place in the page plus the room
        # Qt leaves inside it, read from the laid-out widget and not from the margin the page set.
        starts = status.geometry().left() + status.contentsRect().left()
        assert starts == theme.Metrics.page_inset, (starts, status.geometry().left(), status.contentsRect().left())


def test_the_search_field_of_the_band_is_as_wide_as_its_placeholder_at_the_desk(qtbot, tmp_path):
    """The band gave the field 119 px for a 140 px placeholder at the desk; the field now asks for the placeholder's width."""
    from PySide6.QtGui import QFontMetrics

    from review.features.tracking import controller

    ds = build_tracked_dataset(tmp_path / "ds", wells=("A01",), fovs=("001",), gap_fov=None, copies={}, with_images=False)
    ctx, window, _frame, _bands = build_page(qtbot, "Tracking", ds.out_dir)
    controller.set_view(ctx, "table")
    qtbot.wait(100)
    edit = ctx.widgets.get("_tr_table_search")
    from ui.metrics import text_width

    advance = QFontMetrics(edit.font()).horizontalAdvance(edit.placeholderText())
    need = text_width(edit, edit.placeholderText())
    # The text plus the style's frame and padding, which is what 119 px of a 140 px placeholder was short of.
    assert need > advance and edit.minimumWidth() == need, (edit.minimumWidth(), need, advance)
    assert edit.width() >= need, (edit.width(), need)
    assert not [f for f in lc.clipped_fields(window) if "placeholder" in f.detail]


# ── what the viewer says when the images are not there, and the return of a Motile Tracker session ──────────────


@pytest.mark.parametrize("held", (*HELD, "duo"))
def test_the_sentence_for_missing_images_wraps_inside_the_viewer_and_names_the_folder_whole(
        held, qtbot, qapp, tmp_path, phone_layout_on):
    """"The images for A01 were not found: A01.zip is not in <folder>." has no space inside the folder's path, so a label
    broke it nowhere and drew 765 px of it in a 334 px frame on the Duo; the frame's text may break after each ``/`` and
    its tooltip holds the sentence whole."""
    from review.features.tracking import controller

    with _phone(qtbot, qapp, tmp_path, held, wells=("A01",), with_images=False) as phone:
        ctx = phone.ctx
        ctx.state.dataset.in_dir = phone.dataset.in_dir / "a_folder_with_a_long_name" / "and_another_one_inside_it"
        controller.set_focus(ctx, "A01", 1)
        viewer = ctx.widgets.get("_tr_viewer")
        pump(phone.qapp, 20, 150)
        want = f"The images for A01 were not found: A01.zip is not in {ctx.state.dataset.in_dir}."
        assert viewer.frame_text().splitlines()[0] == want, viewer.frame_text()
        frame = viewer._frame
        assert frame.toolTip().splitlines()[0] == want
        assert frame.contentsRect().width() <= phone.sheet.holder.width()
        findings = [f for check in (lc.clipped_text, lc.cut_off_controls, lc.off_window, lc.wrapped_buttons)
                    for f in check(phone.sheet.holder)]
        assert not findings, f"held {held}:\n" + _say(findings)


# Row L7's surfaces: the notice that offers a return, and the Correct menu with L10's Discard entry. Both appear only
# after something is pressed, so no page-render tour measures them (CLAUDE.md section 7.10 #1).

@pytest.fixture
def _return_patches(monkeypatch):
    """What ``tests/test_tracking_return_notice.py`` holds for its sessions: the monkeypatch ``_synchronous`` patches with,
    and the memo cleared around the test."""
    from tests import test_tracking_return_notice as rn

    rn._PATCH["mp"] = monkeypatch
    yield rn
    rn._PATCH.clear()


def _returned_on_a_phone(phone, rn):
    """The page of *phone* with one Motile Tracker session sent and its return found, as ``rn._returned`` does for the
    desk: the notice of ``_tr_return_notice``. Sending needs the desk layout (row U84), so the field is sent with phone
    layout off and the layout turns to phone while Motile Tracker is open, as when a window sent at a desk is narrowed."""
    from PySide6.QtCore import QProcess

    from core import phone_layout
    from tests.test_tracking_roundtrip_session import GOOD, _bundle, _fake, _press_send

    ctx = phone.ctx
    rn._synchronous()
    rt = ctx.widgets.get("_tr_roundtrip")
    rt.check = GOOD
    made = _fake(rt, ctx)
    phone_layout.set_on(False)
    pump(phone.qapp, 5, 50)
    _press_send(ctx)
    phone_layout.set_on(True)
    pump(phone.qapp, 5, 50)
    [proc] = made
    proc.started.emit()
    rn.write_return(_bundle(phone.dataset, "A01_001"), rn._scripted)
    proc.finished.emit(0, QProcess.NormalExit)
    assert rt.state == "returned"
    pump(phone.qapp, 20, 100)
    return ctx.widgets.get("_tr_return_notice")


@pytest.mark.parametrize("held", HELD)
def test_the_notice_that_offers_a_return_fits_the_page_and_its_buttons_are_whole(
        held, qtbot, qapp, tmp_path, phone_layout_on, _return_patches):
    with _phone(qtbot, qapp, tmp_path, held, wells=("A01",)) as phone:
        width = phone.window.width()
        notice = _returned_on_a_phone(phone, _return_patches)
        assert notice is not None and notice.isVisibleTo(phone.window)
        assert notice.text() == _return_patches.SCRIPTED_TEXT, notice.text()
        # The notice never widens the page: a notice that asked for more than the page has would push the window's
        # minimum width past the phone's.
        assert phone.window.width() == width and phone.window.minimumSizeHint().width() <= width, (
            phone.window.width(), width, phone.window.minimumSizeHint().width())
        assert notice.width() <= width and notice.height() >= notice.heightForWidth(notice.width())
        findings = [f for check in (lc.clipped_text, lc.off_window, lc.cut_off_controls, lc.wrapped_buttons,
                                    lc.small_touch_targets)
                    for f in check(phone.window)]
        assert not findings, f"held {held}:\n" + _say(findings)


@pytest.mark.parametrize("held", HELD)
def test_the_correct_menu_with_its_discard_entry_is_no_wider_than_the_screen(
        held, qtbot, qapp, tmp_path, phone_layout_on):
    from review.features.tracking import controller
    from tests.test_tracking_edit_path import CUT_AT, DISCARD, _cut, _wait

    with _phone(qtbot, qapp, tmp_path, held, wells=("A01",)) as phone:
        ctx = phone.ctx
        controller.apply_track_ops(ctx, "A01", [_cut(phone.dataset, ("001", CUT_AT, 1), source="app")])
        _wait(qtbot, phone.state)
        menu = ctx.widgets.get("_tr_correct_btn").menu()
        menu.aboutToShow.emit()
        actions = {a.text(): a for a in menu.actions()}
        assert DISCARD in actions, list(actions)
        qapp.processEvents()
        menu.ensurePolished()
        width = menu.sizeHint().width()
        assert width <= phone.screen.width(), f"held {held}: the menu is {width} px, the screen {phone.screen.width()}"
        longest = max(menu.fontMetrics().horizontalAdvance(t) for t in actions)
        assert longest <= phone.screen.width(), (longest, list(actions))


# ── the Traces band at 916 px ───────────────────────────────────────────────────────────────────────────────────


def test_the_traces_time_axis_choice_is_short_and_its_tooltip_says_what_each_choice_is(qtbot, tmp_path):
    """The Traces band's five controls and its Correct tracks button asked for about 930 px and the desk's window gives it
    916, so the band wrapped to two rows (120 px where it reserves 64). The user's decision: a narrower control, nothing
    collapsed. The Time axis choice reads *Real time* and *Since birth*, 180 px wide where *Acquisition time* made it 219
    (measured in the app's own fonts), and its tooltip carries the full wording; the Tracks choice reads *Whole movie*
    and *Born in movie*, because a dataset with no frame interval labels its Shortest track box in frames, which is wider
    than in hours, and the band was 8 px short with the Time axis alone. That the band is one row at 916 px is
    measured on the built application, which this minimal shell is not (its fonts and its inspector's tabs are not the
    app's, and a phone moves the band into the Controls sheet): ``test_every_page_renders`` runs
    ``_layout_checks.band_is_one_row`` on ``Tracking/Traces`` and on its Display page at the desk, and
    ``DESIGN_PENDING`` no longer holds the band."""
    from review.features.tracking import controller

    ds = build_tracked_dataset(tmp_path / "ds", wells=("A01",), fovs=("001",), gap_fov=None, copies={}, with_images=False)
    ctx, window, _frame, _bands = build_page(qtbot, "Tracking", ds.out_dir, size=(1500, 800))
    controller.set_view(ctx, "traces")
    window.show()
    qtbot.waitExposed(window)
    for key in ("_tr_channel_cb", "_tr_metric_cb", "_tr_x_seg", "_tr_tracks_cb", "_tr_min_steps_spin", "_tr_correct_btn"):
        assert ctx.widgets.get(key).isVisibleTo(window), key
    tracks = ctx.widgets.get("_tr_tracks_cb")
    assert [tracks.itemText(i) for i in range(tracks.count())] == ["All tracks", "Whole movie", "Born in movie"]
    seg = ctx.widgets.get("_tr_x_seg")
    assert [seg.segmentText(i) for i in range(seg.count())] == ["Real time", "Since birth"]
    assert seg.toolTip().startswith("Real time: x is the acquisition time") and "Since birth: each track" in seg.toolTip()


@pytest.mark.parametrize("held", (*HELD, "duo"))
def test_the_viewers_three_sections_open_have_touch_headers_and_fit_the_sheet(held, qtbot, qapp, tmp_path, phone_layout_on):
    from review.features.tracking import controller

    with _phone(qtbot, qapp, tmp_path, held) as phone:
        ctx = phone.ctx
        controller.set_focus(ctx, "A01", 6)                       # a parent and two daughters: all three sections
        viewer = ctx.widgets.get("_tr_viewer")
        qtbot.waitUntil(lambda: viewer.loaded_count() == 4, timeout=10000)
        pump(qapp, 20, 150)
        sections = [viewer._sections[n] for n in ("frames", "relatives", "goto")]
        assert all(s.isVisibleTo(viewer) and s.isExpanded() for s in sections)
        heights = [s.header().height() for s in sections]
        assert min(heights) >= TOUCH_PX, f"held {held}: headers {heights}"
        limit = phone.sheet.holder.width()
        assert viewer.width() <= limit and viewer.minimumSizeHint().width() <= limit
        assert not _sideways_scroll_outside_strip(phone.sheet, viewer), "the Detail tab scrolls sideways"
        findings = [f for check in (lc.clipped_text, lc.cut_off_controls, lc.off_window, lc.small_touch_targets, lc.wrapped_buttons)
                    for f in check(phone.sheet.holder)]
        assert not findings, f"held {held}:\n" + _say(findings)


@pytest.mark.parametrize("held", (*HELD, "duo"))
def test_frames_opened_after_another_track_was_chosen_is_one_row_as_tall_as_its_thumbnails(held, qtbot, qapp, tmp_path,
                                                                                            phone_layout_on):
    from review.features.tracking import controller

    with _phone(qtbot, qapp, tmp_path, held) as phone:
        ctx = phone.ctx
        controller.set_focus(ctx, "A01", 6)
        viewer = ctx.widgets.get("_tr_viewer")
        qtbot.waitUntil(lambda: viewer.loaded_count() == 4, timeout=10000)
        pump(qapp, 20, 150)
        frames = viewer._sections["frames"]
        QTest.mouseClick(frames.header(), Qt.LeftButton)
        controller.set_focus(ctx, "A01", 1)
        qtbot.waitUntil(lambda: viewer.loaded_count() == 12, timeout=10000)
        viewer.set_position(11)
        pump(qapp, 20, 150)
        QTest.mouseClick(frames.header(), Qt.LeftButton)
        pump(qapp, 20, 150)
        assert viewer._scroll.verticalScrollBar().maximum() == 0, "the filmstrip scrolls down"
        last, viewport = viewer._thumbs[11], viewer._scroll.viewport()
        assert viewport.height() >= viewer._row_host.minimumSizeHint().height() >= last.height()
        left = last.mapTo(viewport, QPoint(0, 0)).x()                   # sideways only: the row is the one that scrolls
        assert 0 <= left and left + last.width() <= viewport.width(), (left, last.width(), viewport.width())
