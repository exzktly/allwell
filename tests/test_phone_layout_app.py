"""Phone layout through the real window: the real button, the real panes.

Slow lane — this constructs the whole ``AllWellApp`` once for the file, and
each switch into or out of phone layout re-applies the application stylesheet
(about 6 s on a built app). ``tests/test_phone_layout.py`` pins the parts in
the fast lane; this file is the one that would notice the parts not being
wired together — a button connected to nothing, a pane whose sidebar comes
back on the next resize, a desktop that does not come back at all.

Qt's offscreen screen is 800×800, which is no screen a person has, so the window is built on a
phone's: ``tests/_screens.FakeScreen`` makes every ``QScreen`` report 432×936, the shape
``tests/test_phone_windows.py`` uses, for the whole file. The window must fit it in either
layout, and its unit is 432 / 390 px per phone point, which every touch size is checked against.
"""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QBoxLayout, QPushButton, QWidget
from PySide6.QtCore import Qt

pytestmark = pytest.mark.slow


def _pump(qapp, n: int = 15) -> None:
    for _ in range(n):
        qapp.processEvents()


@pytest.fixture(scope="module")
def phone_screen():
    from tests._screens import PHONE_UPRIGHT, FakeScreen
    with FakeScreen(PHONE_UPRIGHT) as screen:
        yield screen


#: One phone point, in pixels, on the screen the file runs on.
def _unit() -> float:
    from tests._screens import PHONE_UPRIGHT
    return PHONE_UPRIGHT.width() / 390


@pytest.fixture(scope="module")
def win(qapp, phone_screen):
    from allwell import AllWellApp
    from tests._screens import place
    w = AllWellApp(None)
    w.show()
    place(w, phone_screen.rect, qapp)
    yield w
    from core import phone_layout
    from ui import theme
    phone_layout.set_on(False)
    theme.apply_ui_scale(1.0)
    w.close()


def _visible(w) -> bool:
    return w is not None and w.isVisibleTo(w.window())


def test_phone_layout_round_trip_through_the_real_controls(qapp, win):
    from core import phone_layout
    from ui import theme

    review = win._review
    shell = win._phone
    avail = win.screen().availableGeometry()

    # At the desk, on a phone-shaped screen: the window fits it and the shape
    # is offered — never acted on.
    assert win.minimumWidth() <= avail.width()
    assert shell._banner is not None and _visible(shell._banner)
    assert not phone_layout.is_on()
    # The way in is one of the small icon buttons at the top right, on the
    # header row beside the wordmark, just before help, styled as they are,
    # in every mode.
    head_lay = win._header.layout()
    assert head_lay.indexOf(shell.desk_button) == head_lay.indexOf(win._help_btn) - 1
    assert head_lay.indexOf(win._help_btn) == head_lay.count() - 1
    assert shell.desk_button.objectName() == win._help_btn.objectName() == "IconButton"
    assert not shell.desk_button.text() and _visible(shell.desk_button)

    shell.desk_button.click()
    _pump(qapp)
    u = _unit()
    assert phone_layout.is_on()
    assert theme.ui_scale() == pytest.approx(15 * u / 13)    # body at 15 pt
    assert theme.touch_unit() == pytest.approx(u)
    assert not _visible(win._header)
    assert not _visible(shell._banner)
    for w in (win._present_btn, win._refresh_btn,
              win._help_btn, win._statusbar, shell.desk_button):
        assert not _visible(w), w
    assert _visible(win._mode_seg) and _visible(shell.options_button)
    # Thumb-sized: 48 pt square ☰ and ⋯, a 52 pt bar, 44 pt everything else.
    assert shell.menu_button.height() == round(48 * u)
    assert review._top_bar.height() == round(52 * u)
    assert shell.page_button.height() >= round(44 * u)
    assert shell.controls_button.height() >= round(44 * u)
    assert all(not _visible(s._icon_lbl) for s in win._mode_seg._segments)
    assert not _visible(review._page_tabs_host)
    assert (win.minimumWidth(), win.minimumHeight()) <= (320, 400)
    # A page change sweeps at once through Review's notebook, the stack the
    # window hands the shell (the sweep itself is driven in the fast lane:
    # test_phone_layout.py::test_a_page_change_watches_what_the_new_page_built_at_once).
    assert shell._h.pages is review._notebook
    drawer = review._ctx.widgets.get("_phone_drawer")
    # Content first: the plots, and the rail tucked away in the drawer.
    assert not drawer.isVisible()
    assert _visible(review._central_pane_stack)
    assert not shell.menu_button.isChecked()

    # ☰ slides the whole rail — sections and well plate — out over the page,
    # which stays where it is underneath.
    shell.menu_button.click()
    _pump(qapp)
    assert drawer.isOpen() and drawer.isVisible()
    assert shell.menu_button.toolTip() == "Close the menu" and not shell.menu_button.text()
    assert drawer.width() == win._review.width() - round(56 * u)
    assert review._sidebar_root.parentWidget() is drawer.contentWidget()
    assert _visible(review._section_nav) and _visible(review._sidebar_plate_slot)
    assert _visible(review._central_pane_stack)
    assert shell.menu_button.isChecked()
    # Right under the top bar, so ☰ and the mode bar stay in reach, and over
    # the strip, whose page menu and Controls belong to the page it hides.
    assert drawer.geometry().top() == review._top_bar.geometry().bottom() + 1
    # And no lower than the page area: with no hairline under the band (window style W1), the page begins
    # directly under it, where the drawer does.
    assert drawer.geometry().top() <= review._h_pane.geometry().top()

    # Code that used to put the desktop chrome back on its own: a resize
    # re-parks (and re-shows) the rail toggle, a mode switch re-shows Split.
    win.resize(win.width() - 10, win.height() - 10)
    _pump(qapp)
    assert not _visible(review._sidebar_toggle_btn)

    # The dimmed strip closes it, and the collapse flag and ☰ follow.
    drawer._backdrop.clicked.emit()
    _pump(qapp)
    assert not drawer.isOpen()
    assert review._sidebar_collapsed
    assert not shell.menu_button.isChecked()

    # A section tapped in the rail closes it too.
    shell.menu_button.click()
    _pump(qapp)
    key = next(k for k in review._section_nav.items() if k != review._section_nav.currentKey())
    review._section_nav._rows[key].clicked.emit(key)
    _pump(qapp)
    assert not drawer.isOpen()
    assert review._section_nav.currentKey() == key

    # ⚙ Controls: the page's band slides up in a sheet, laid out as a form,
    # and goes back to its page, a row again, when the sheet closes.
    shell.controls_button.click()
    _pump(qapp)
    band = shell._sheet_band
    # The band's form is laid out in a page of the sheet's own; the band itself stays, hidden, in its page.
    assert band is not None and band.form() is not None and _visible(band.form().host)
    assert shell._sheet.isAncestorOf(band.form().host) and not shell._sheet.isAncestorOf(band)
    assert shell._sheet.isOpen()
    shell.controls_button.click()
    _pump(qapp)
    assert shell._sheet_band is None and band.form() is None
    assert band.parentWidget() is not shell._sheet._aw_holder
    assert not _visible(band)                      # hidden in its page again

    # Analyze: the form is the page, under a compact run strip, with Run in
    # the bottom strip beside the page button, which switches to the run's progress
    # (analyze/phone_view.py). ☰ has no panel to slide out here.
    from analyze.phone_view import PROGRESS, SETTINGS
    win._mode_seg.setCurrentIndex(1)
    _pump(qapp)
    analyze = win._analyze
    dash = analyze._dashboard
    form = analyze._left_sidebar
    run_bar = analyze._run_btn.parentWidget()
    assert dash.isStacked() and dash.isCompact()
    assert not drawer.isOpen() and not _visible(shell.menu_button)
    assert _visible(shell.page_button) and shell.page_button.text() == f"{SETTINGS} ▾"
    assert form.parentWidget() is not drawer.contentWidget() and _visible(form)
    assert form.width() == analyze.width(), "the form is not the page's width"
    assert not _visible(analyze._log)
    assert run_bar.objectName() == "PhoneRunBar" and _visible(analyze._run_btn)
    # Run is in the bottom strip, beside the view button: one bar at the foot, not a run bar above the strip.
    assert run_bar.parentWidget() is shell._strip, "the run controls are a bar of their own above the strip"
    assert shell._strip.layout().indexOf(run_bar) > shell._strip.layout().indexOf(shell.page_button)
    assert dash.height() < form.height(), "the run strip is not a strip"
    shell._fill_page_menu()
    assert [a.text() for a in shell._page_menu.actions()] == [SETTINGS, PROGRESS]
    shell._page_menu.actions()[1].trigger()
    _pump(qapp)
    assert shell.page_button.text() == f"{PROGRESS} ▾"
    assert not _visible(form) and not dash.isCompact()
    # The log waits behind Show log until a run starts (design language, #1375), on a phone as at the desk.
    assert not _visible(analyze._log) and _visible(analyze._raw_log_cb)
    grid = dash._plate.findChild(QWidget)
    assert grid.height() == grid.heightForWidth(grid.width()), \
        "the plate kept the height it had while the strip was compact"
    win._analyze_phone.show_view(SETTINGS)
    _pump(qapp)
    split_btn = getattr(review._ctx.runtime.split, "toggle_btn", None)
    win._on_titlebar_mode_seg(0)
    _pump(qapp)
    assert split_btn is None or not _visible(split_btn)
    assert not _visible(review._sidebar_toggle_btn)

    # The ⋯ menu: text size as one row, reload, help, the log, and the way back.
    shell._fill_menu()
    texts = [a.text() for a in shell._menu.actions()]
    assert {"Reload dataset", "Help", "Desktop layout"} <= set(texts)
    assert any(t.startswith("App log") for t in texts)
    next(a for a in shell._menu.actions() if a.text() == "Desktop layout").trigger()
    # Not from inside the menu's handler: the restyle waits for the event loop's top level (a stack overflow under
    # rescale_widgets was reported from this action, on macOS), and the menu is closed first.
    assert phone_layout.is_on() and not shell._menu.isVisible()
    _pump(qapp)

    assert not phone_layout.is_on()
    assert theme.ui_scale() == 1.0
    assert _visible(win._header)
    for w in (win._present_btn, win._refresh_btn, review._section_nav,
              review._page_tabs_host, review._sidebar_root,
              review._central_pane_stack, review._sidebar_toggle_btn):
        assert _visible(w), w
    for w in (shell.menu_button, shell.page_button, shell.options_button,
              shell.controls_button, shell._strip):
        assert not _visible(w), w
    assert theme.touch_unit() is None
    for w in (win._refresh_btn, win._help_btn, win._statusbar, shell.desk_button):
        assert _visible(w), w
    # Outside Review's own cluster, so Analyze — watching a run, the commonest
    # reason to be on a phone — has it too.
    win._on_titlebar_mode_seg(1)
    _pump(qapp)
    assert _visible(shell.desk_button) and not _visible(win._present_btn)
    win._on_titlebar_mode_seg(0)
    _pump(qapp)
    # Every left panel is back in its own splitter, rail first.
    assert review._h_pane.indexOf(review._sidebar_root) == 0
    assert analyze._left_sidebar.parentWidget() is not drawer.contentWidget()
    split = analyze._left_sidebar.parentWidget()
    assert split.orientation() == Qt.Horizontal and split.indexOf(form) == 0
    # The desk's own width again: Analyze's form column (design language, #1375), wider than the rail.
    assert form.width() == theme.Metrics.form_column_w
    assert run_bar.objectName() != "PhoneRunBar" and form.isAncestorOf(run_bar)
    assert not dash.isCompact()
    assert not drawer.isVisible()
    assert (review._sidebar_root.minimumWidth(),
            review._sidebar_root.maximumWidth()) == (theme.Metrics.rail_w,) * 2
    assert all(_visible(s._icon_lbl) for s in win._mode_seg._segments)
    assert not analyze._dashboard.isStacked()
    assert split_btn is None or _visible(split_btn)
    # The desk minimum, as far as this screen allows it.
    assert (win.minimumWidth(), win.minimumHeight()) == (
        min(phone_layout.DESK_MIN_W, avail.width()),
        min(phone_layout.DESK_MIN_H, avail.height()))


def test_touch_details_in_the_real_window(qapp, win, monkeypatch):
    """The UX review's second round, each checked on the widget a thumb meets."""
    from PySide6.QtWidgets import QComboBox, QPushButton, QTextEdit, QToolButton
    from core import phone_layout

    shell = win._phone
    review = win._review
    u = _unit()
    desk_hidden = {k for k, r in review._section_nav._rows.items() if r.isHidden()}
    shell.set_on(True)
    _pump(qapp)
    try:
        # Mode switch: every label shows whole, at one shared width.
        segs = win._mode_seg._segments
        assert len({s.minimumWidth() for s in segs}) == 1
        assert all(s.minimumWidth() >= s._text_lbl.sizeHint().width() for s in segs)
        # The strip: 52 pt, its two buttons 44 pt.
        assert shell._strip.height() == round(52 * u)
        assert shell.page_button.height() == round(44 * u)
        # Review CSV and Batch Export are desk work; the rest is a two-wide grid.
        nav = review._section_nav
        for key in shell._h.phone_hidden_sections:
            assert nav._rows[key].isHidden(), key
        shown = [r for k, r in nav._rows.items() if not r.isHidden()]
        assert shown and all(r.minimumHeight() >= round(48 * u) - 1 for r in shown)
        # The analysis log wraps rather than scrolling sideways.
        logs = [win._analyze._log]
        assert logs and all(l.lineWrapMode() == QTextEdit.WidgetWidth for l in logs)
        # The status bar is hidden, so its log "!" is mirrored onto ⋯ — inset,
        # clear of the button's edge.
        log_badge = shell._h.log_badge
        log_badge.notify("warn")
        _pump(qapp)
        assert shell._options_badge.tone() == "warn"
        assert not shell._options_badge.isHidden()
        btn = shell.options_button
        assert shell._options_badge.geometry().right() <= btn.width() - round(2 * u)
        assert shell._options_badge.geometry().top() == round(2 * u)
        log_badge.clear()
        _pump(qapp)
        assert shell._options_badge.isHidden()
        # The rail carries the status bar's counts, live while it is open.
        win._status_lbl_app.setText("4 well(s) | 72 nuclei")
        shell.menu_button.click()
        _pump(qapp)
        assert shell._rail_status.text() == "4 well(s) | 72 nuclei"
        assert _visible(shell._rail_status)
        shell.menu_button.click()
        _pump(qapp)
        # The Controls sheet: 48 pt controls, and a Close at its top right —
        # on Plotting, whose band has controls with no dataset loaded (Home's
        # holds nothing tappable until one is).
        nav._rows["Plotting"].clicked.emit("Plotting")
        _pump(qapp)
        shell.controls_button.click()
        _pump(qapp)
        assert shell.controls_button.accessibleName() == "Controls" and shell.controls_button.isChecked()
        assert shell._inspector().close_button.accessibleName() == "Close"
        # At most 60 % of the window (Plotting's controls fill that on this
        # small screen), and no scrim: the plot above it is what the controls
        # are judged by.
        sheet = shell._sheet
        assert 0 < sheet.height() <= int(win.height() * 0.6)
        assert sheet._backdrop._alpha == 0
        # A drag scrolls the sheet and the log, as a thumb expects.
        from PySide6.QtWidgets import QScroller
        assert QScroller.hasScroller(logs[0].viewport())
        form = shell._sheet_band.form().host        # the sheet's form page: the band stays on its page
        ctrls = [w for t in (QPushButton, QToolButton, QComboBox)
                 for w in form.findChildren(t) if _visible(w)]
        assert ctrls and all(w.height() >= round(48 * u) - 1 for w in ctrls), [
            (type(w).__name__, w.height()) for w in ctrls if w.height() < round(48 * u) - 1]
        shell.controls_button.click()
        _pump(qapp)
        assert not shell.controls_button.isChecked()
        # The run view drops what repeats the headline.
        dash = win._analyze._dashboard
        assert dash.isStacked() and dash._status.isHidden()
        # Sideways (this offscreen screen is square, so the shape is forced):
        # the page menu, Wells, Controls and Share stay in the strip at the
        # window's foot, as upright — in the top bar they squeezed the mode bar
        # below its labels' width (#1392) — and Controls and Share are worded
        # there, where the strip is long. Analyze becomes two columns, the stage
        # rail beside the plate so the plate keeps height (its size is fitted by
        # analyze/phone_view, pinned in tests/test_analyze_phone_view.py).
        monkeypatch.setattr(shell, "is_landscape", lambda: True)
        shell._apply_sizes()
        _pump(qapp)
        from PySide6.QtWidgets import QBoxLayout
        from ui.phone_shell import CONTROLS_TEXT, SHARE_TEXT
        assert all(b.parentWidget() is shell._strip for b in shell.strip_buttons())
        assert shell._strip.layout().indexOf(shell.page_button) == 0
        assert review._top_bar.layout().indexOf(shell.page_button) < 0
        assert shell.controls_button.text() == CONTROLS_TEXT
        assert shell.share_button.text() == SHARE_TEXT
        assert shell._h.analyze_body.direction() == QBoxLayout.LeftToRight
        assert dash.maximumWidth() == round(440 * u)
        assert dash.isRailBeside()
        assert shell._h.analyze_body.stretch(shell._h.analyze_body.indexOf(dash)) == 1
        # The well-colour key moves above the plate, inside the dashboard, so
        # the log beside it keeps its whole width.
        chips = dash.legendChips()
        body = shell._h.analyze_body
        assert body.indexOf(chips) < 0
        assert dash.layout().indexOf(chips) == dash.layout().indexOf(dash._body) - 1
        monkeypatch.setattr(shell, "is_landscape", lambda: False)
        shell._apply_sizes()
        _pump(qapp)
        assert shell.page_button.parentWidget() is shell._strip
        assert shell._h.analyze_body.direction() == QBoxLayout.TopToBottom
        assert not dash.isRailBeside()
        assert shell._h.analyze_body.stretch(shell._h.analyze_body.indexOf(dash)) == 0
        # Upright the key is back under the plate.
        assert dash.layout().indexOf(chips) == dash.layout().indexOf(dash._body) + 1
    finally:
        shell.set_on(False)
        _pump(qapp)
    assert not phone_layout.is_on()
    assert win._analyze._log.lineWrapMode() == QTextEdit.NoWrap
    assert {k for k, r in review._section_nav._rows.items()
            if r.isHidden()} == desk_hidden
    assert shell._options_badge.isHidden()


def test_closing_in_phone_layout_mid_run_asks_first(qapp, win, monkeypatch):
    import allwell
    from PySide6.QtGui import QCloseEvent
    from PySide6.QtWidgets import QMessageBox

    asked = []
    monkeypatch.setattr(allwell, "_analyze_run_busy", lambda _a: True)
    monkeypatch.setattr(QMessageBox, "question",
                        lambda *a, **k: asked.append(a) or QMessageBox.Cancel)
    win._phone.set_on(True, restyle=False)
    try:
        ev = QCloseEvent()
        win.closeEvent(ev)
        assert asked and not ev.isAccepted()
    finally:
        # Through the shell and with its restyle: ``restyle=False`` turns the touch unit on and, on the way out, leaves it on.
        win._phone.set_on(False)


def test_a_close_question_that_could_not_be_asked_keeps_the_real_window_open(
        qapp, win, monkeypatch):
    """The real window, with the autouse ``_no_modal_dialogs`` making the
    question raise: the close is refused, nothing escapes ``closeEvent``, and
    the run is not stopped (ARCHITECTURE §15)."""
    import allwell
    from PySide6.QtGui import QCloseEvent

    stopped = []
    monkeypatch.setattr(allwell, "_analyze_run_busy", lambda _a: True)
    monkeypatch.setattr(allwell, "_stop_analyze_runner",
                        lambda a: stopped.append(a))
    win._phone.set_on(True, restyle=False)
    try:
        ev = QCloseEvent()
        win.closeEvent(ev)
        assert not ev.isAccepted() and stopped == []
        assert win.isVisible()
    finally:
        # Through the shell and with its restyle: ``restyle=False`` turns the touch unit on and, on the way out, leaves it on.
        win._phone.set_on(False)


def _image_plate(root):
    """Two wells × DAPI/GFP, one field, real TIFFs in the pipeline's in/out
    layout — enough for the Image Table to draw a grid."""
    import csv
    import io
    import json
    import zipfile

    import numpy as np
    tifffile = pytest.importorskip("tifffile")

    def tif(a):
        b = io.BytesIO()
        tifffile.imwrite(b, a)
        return b.getvalue()

    (root / "in").mkdir(parents=True)
    (root / "out").mkdir()
    info = {"schema": "experiment:channel:well:fov:timepoint", "separator": "_",
            "schema_fields": ["experiment", "channel", "well", "fov", "timepoint"],
            "well_index": 2, "channel_index": 1, "fov_index": 3, "tp_index": 4,
            "nuclear_token": "dapi", "fluor_tokens": ["dapi", "gfp"],
            "available_timepoints": ["0h"], "available_fovs": ["F001"]}
    (root / "out" / "pipeline_info.json").write_text(json.dumps(info))
    lab = np.zeros((64, 64), np.int32)
    lab[10:24, 10:24] = 1
    lab[36:54, 30:50] = 2
    for well in ("A01", "A02"):
        rows = []
        with zipfile.ZipFile(root / "in" / f"{well}.zip", "w") as zin, \
                zipfile.ZipFile(root / "out" / f"{well}_out.zip", "w") as zout:
            for ch, peak in (("DAPI", 3000), ("GFP", 900)):
                img = np.where(lab > 0, peak, 100).astype(np.uint16)
                stem = f"exp_{ch}_{well}_F001_0h"
                zin.writestr(stem + ".tif", tif(img))
                zout.writestr(stem + "_tophat.tif", tif(img))
            zout.writestr(f"exp_DAPI_{well}_F001_0h_labels.tif", tif(lab))
        for i in (1, 2):
            rows.append({"filename": f"exp_DAPI_{well}_F001_0h.tif", "experiment": "exp",
                         "channel": "dapi", "well": well, "fov": "F001",
                         "timepoint": "0h", "timepoint_hours": 0.0, "nucleus_id": i,
                         "area_px": int((lab == i).sum()), "gfp_mean_intensity": 900.0,
                         "dapi_mean_intensity": 3000.0})
        with (root / "out" / f"measurements_{well}.csv").open("w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)
    return root


def _image_cell_widths(grid) -> list[int]:
    from PySide6.QtWidgets import QLabel
    host = grid.parentWidget()
    return sorted({lbl.pixmap().width() for lbl in host.findChildren(QLabel)
                   if lbl.pixmap() is not None and not lbl.pixmap().isNull()})


def test_the_image_table_opens_on_its_grid_in_phone_layout(qapp, win, tmp_path):
    """The Image Table's builder and action strip go behind ⚙ Controls, and its
    grid is fitted to the screen and drawn again when the layout changes.

    Reached the way a user reaches it: phone layout on first, then Image Browser
    picked from the side rail. The page builds lazily on that first visit, after
    the page change the strip refreshes on — which left ⚙ Controls hidden, and
    with it every control for building a table (a reported bug)."""
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QScrollArea

    from core import phone_layout
    from review.features.image_browser.image_table import controller as C

    review, shell = win._review, win._phone
    if win._mode_seg.currentIndex() != 0:
        win._on_titlebar_mode_seg(0)
    review._load_path(_image_plate(tmp_path / "plate"))
    _pump(qapp)
    review._set_selected_wells({"A01", "A02"}, commit=True)
    ctx = review._ctx
    assert ctx.runtime.image_table.render_grid is None    # not built yet

    shell.set_on(True)
    _pump(qapp)
    try:
        shell.menu_button.click()
        _pump(qapp)
        review._section_nav._rows["Image Browser"].clicked.emit("Image Browser")
        QTest.qWait(50)
        _pump(qapp)
        # The page opens on the images; the builder is behind ⚙ Controls, and
        # the button to reach it is there on this first, lazily built visit.
        controls = review.findChild(QWidget, "ImageTableControls")
        assert controls is not None and not _visible(controls)
        assert _visible(shell.controls_button)
        empty = ctx.runtime.image_table.empty_state
        assert "Controls" in empty._hint.text()       # not "above"
        C.image_table_repopulate_dropdowns(ctx)
        review._app_state.image_table.active_channels = {"DAPI", "GFP"}
        C.image_table_apply_dims_preset(ctx, ["well"], ["channel"])
        C.image_table_generate(ctx)
        _pump(qapp)
        grid = ctx.runtime.image_table.render_grid
        # Two columns share the width: wider than the desk's cells, and the grid
        # inside the page's width — no sideways scroll.
        scroll = grid.parentWidget()
        while not isinstance(scroll, QScrollArea):
            scroll = scroll.parentWidget()
        phone = _image_cell_widths(grid)
        assert phone and min(phone) > 240                 # the desk's rule, exceeded
        assert grid.parentWidget().sizeHint().width() <= scroll.viewport().width()
        assert scroll.horizontalScrollBar().maximum() == 0
        # ⚙ Controls lends the builder and the action strip to the sheet,
        # action strip first, in one column.
        shell.controls_button.click()
        _pump(qapp)
        assert shell._sheet_band is controls and controls.isStacked()
        first = controls.layout().itemAt(0).widget()
        assert any(b.text() == "Generate" for b in first.findChildren(QPushButton))
        assert ctx.runtime.image_table.axes_row_layout.direction() == QBoxLayout.TopToBottom
        # No control squeezed below its own minimum: the touch floor made the
        # channel rows' ⚙ buttons 48 pt, and an evenly shared, floored zone
        # once laid those rows out at a third of that, with blank buttons.
        from PySide6.QtWidgets import QFrame
        pills = [p for p in controls.findChildren(QFrame, "ITBChan") if _visible(p)]
        assert pills and all(p.height() >= p.minimumSizeHint().height() for p in pills), [
            (p.height(), p.minimumSizeHint().height()) for p in pills]
        shell.controls_button.click()
        _pump(qapp)
        assert shell._sheet_band is None and not controls.isStacked()
        assert not _visible(controls)
    finally:
        shell.set_on(False)
        QTest.qWait(600)
        _pump(qapp)
    assert not phone_layout.is_on()
    assert _visible(controls)
    assert controls.layout().itemAt(0).widget().objectName() == "ITBShelf"
    desk = _image_cell_widths(grid)                       # redrawn at the desk's size
    assert desk and max(desk) <= 240 < min(phone)
    assert "above" in empty._hint.text()


def test_style_is_the_tab_beside_data_in_the_controls_sheet(qapp, win, mini_dataset):
    """Bar Plots → ⚙ Controls → Appearance: the figure's style panel is a tab
    of the same sheet — not a second sheet opened over the first, and not the
    plot's side dock under it — its sections are rows, a row opens a page of
    the sheet, and closing the sheet gives every piece back. The style is the
    Appearance tab, with the page's display options at its top
    (``review/core/appearance_tab``): there is no separate Style tab."""
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QToolButton

    from review.features.export.properties_view import ExportStyleSidebar
    from tests import _surface_checks as surf
    from widgets.collapsible_section import CollapsibleSection

    review, shell = win._review, win._phone
    if win._mode_seg.currentIndex() != 0:
        win._on_titlebar_mode_seg(0)
    review._load_path(mini_dataset)
    _pump(qapp)
    review._notebook.setCurrentByName("Plotting")
    review._plotting_notebook.setCurrentByName("Bar Plots")
    review._drain_pending_centre_builders()
    _pump(qapp)
    shell.set_on(True)
    QTest.qWait(600)
    _pump(qapp)
    try:
        win.resize(390, 780)
        _pump(qapp)
        shell.controls_button.click()
        QTest.qWait(400)
        _pump(qapp)
        insp = shell._inspector()
        assert not [b for b in shell._sheet_band.form().host.findChildren(QToolButton)
                    if b.property("bandRole") == "style" and b.isVisible()], \
            "a Style button is shown inside the sheet whose Style tab is one tap away"
        assert insp.isTabEnabled("appearance"), "the sheet's Appearance tab has nothing in it"
        insp.showTab("appearance")
        QTest.qWait(300)
        _pump(qapp)
        panel = insp.tabWidget("appearance")
        assert isinstance(panel, ExportStyleSidebar) and panel.isVisibleTo(win)
        assert shell._sheet.isOpen() and surf.depth(win) == 1, \
            "Style opened a second surface: " + surf.describe(surf.open_transients(win))
        assert panel.width() <= win.width(), "the Appearance tab is wider than the phone"
        grid = next(sec for sec in panel.findChildren(CollapsibleSection) if sec.titleText() == "Grid")
        # The header's own signal: a synthetic mouse click on a drag-scrolled
        # viewport is held by the scroller as the start of a drag. The click
        # itself is pressed for real at the desk
        # (``test_band_panels_open_in_the_inspector``).
        grid._header.clicked.emit()
        QTest.qWait(300)
        _pump(qapp)
        assert insp.currentWidget() is grid.body() and insp.back_button.isVisibleTo(win)
        assert surf.depth(win) == 1
        insp.close_button.click()
        QTest.qWait(400)
        _pump(qapp)
        assert not shell._sheet.isOpen()
        assert not insp.holds(panel) and not insp.holds(grid.body())
        assert grid.body().parentWidget() is grid
    finally:
        shell.set_on(False)
        QTest.qWait(600)
        _pump(qapp)


def test_phone_layout_never_filters_every_event_in_the_application(qapp, win, monkeypatch):
    """Reported: a Windows access violation on ``_PhoneEventFilter.eventFilter``'s
    first line, called straight from ``app.exec()``. The filter was installed on
    the application, so every event of every object went through Python. It is
    now installed only on the widgets phone layout adapts, found by a sweep —
    including ones built after the switch, which must still be found."""
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QDialog

    from ui.phone_shell import _P_WATCHED

    shell = win._phone
    on_app = []
    real = QApplication.installEventFilter

    def _spy(self, obj):
        if self is QApplication.instance():
            on_app.append(obj)
        return real(self, obj)

    monkeypatch.setattr(QApplication, "installEventFilter", _spy)
    shell.set_on(True)
    QTest.qWait(600)
    _pump(qapp)
    try:
        assert shell._filter not in on_app, "phone layout filtered the whole application"
        late = QDialog(win)
        late.show()
        QTest.qWait(500)                                  # past one sweep
        _pump(qapp)
        assert late.property(_P_WATCHED), "a dialog opened in phone layout was never adapted"
        late.close()
        late.deleteLater()
    finally:
        shell.set_on(False)
        QTest.qWait(600)
        _pump(qapp)
    assert not any(w.property(_P_WATCHED) for w in QApplication.allWidgets())


def test_wells_at_the_foot_opens_the_rail_s_plate_over_the_live_plot(qapp, win, mini_dataset):
    """Through the real window: the strip is at the foot of the window, Wells
    lends the rail's own plate slot and All / None to a sheet above it with the
    plot still showing, a well picked there draws, and the plate goes back into
    the rail when the sheet closes. Home — 1,600 px of page — scrolls by a drag."""
    from PySide6.QtTest import QTest

    review, shell = win._review, win._phone
    if win._mode_seg.currentIndex() != 0:
        win._on_titlebar_mode_seg(0)
    review._load_path(mini_dataset)
    _pump(qapp)
    review._notebook.setCurrentByName("Plotting")
    review._plotting_notebook.setCurrentByName("Bar Plots")
    review._drain_pending_centre_builders()
    review._set_selected_wells(set(), commit=True)
    _pump(qapp)
    shell.set_on(True)
    QTest.qWait(600)
    _pump(qapp)
    try:
        win.resize(390, 780)
        _pump(qapp)
        strip = shell._strip
        assert _visible(strip)
        assert strip.mapTo(win, strip.rect().bottomLeft()).y() >= win.height() - 2, \
            "the page menu, Wells and Controls are not at the foot of the window"
        assert _visible(shell.wells_button) and shell.wells_button.text() == "Wells"

        slot = review._sidebar_plate_slot
        rail_home = slot.parentWidget()
        index = rail_home.layout().indexOf(slot)
        shell.wells_button.click()
        QTest.qWait(400)
        _pump(qapp)
        sheet = shell._wells_sheet
        assert sheet.isOpen() and slot.parentWidget() is sheet._aw_holder
        footer = review._ctx.widgets.get("_sel_count_lbl")
        assert footer.parentWidget() is sheet._aw_holder
        assert _visible(review._sidebar_plate)
        assert not review._ctx.widgets.get("_phone_drawer").isOpen()
        assert sheet.geometry().bottom() < strip.mapTo(win, strip.rect().topLeft()).y()
        review._set_selected_wells({"A01", "B02"}, commit=True)
        QTest.qWait(500)
        _pump(qapp)
        assert shell.wells_button.isChecked() and shell._wells_sheet._aw_close.accessibleName() == "Close"
        shell.wells_button.click()
        QTest.qWait(400)
        _pump(qapp)
        assert not sheet.isOpen()
        assert slot.parentWidget() is rail_home and rail_home.layout().indexOf(slot) == index
        assert shell.wells_button.text() == "Wells · 2"

        review._notebook.setCurrentByName("Home")
        shell.page_changed()
        QTest.qWait(400)
        _pump(qapp)
        home = review.findChild(QWidget, "HomeScroll")
        assert home is not None and home.verticalScrollBar().maximum() > 0
        assert home.viewport().property("_awDragScroll"), "Home does not scroll by a drag"
    finally:
        review._notebook.setCurrentByName("Plotting")
        shell.set_on(False)
        QTest.qWait(600)
        _pump(qapp)


def test_the_controls_sheet_reads_as_one_column_of_labelled_rows(qapp, win, mini_dataset):
    """Reported: the Controls sheet was "a mess" — controls at their own
    widths flowing in ragged rows, labels inside some controls and beside
    others, a hint between two of them, data choices and commands mixed.
    Through the real sheet on Bar Plots: every data control starts and ends at
    the same x with its label in a column to its left ("Timepoints" a label,
    not part of the button), a panel that opens a page is a row with its title
    in that column too, the page's Display options are the tab beside Data and
    not a button in it, nothing scrolls sideways — and closing the sheet gives
    the page its row back. Stated without the form's own API, so it fails on
    the old sheet with an AssertionError."""
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QComboBox, QLabel, QToolButton

    from widgets.labeled_combo import LabeledComboBox
    from widgets.stepper import Stepper

    review, shell = win._review, win._phone
    if win._mode_seg.currentIndex() != 0:
        win._on_titlebar_mode_seg(0)
    review._load_path(mini_dataset)
    _pump(qapp)
    review._notebook.setCurrentByName("Plotting")
    review._plotting_notebook.setCurrentByName("Bar Plots")
    review._drain_pending_centre_builders()
    _pump(qapp)
    shell.set_on(True)
    QTest.qWait(600)
    _pump(qapp)
    try:
        # The window phone layout gives it: the screen's width, which is
        # 390 phone points on any phone (a 390 px window here would be 190).
        shell.controls_button.click()
        QTest.qWait(500)
        _pump(qapp)
        band = shell._sheet_band
        insp = shell._inspector()
        sheet_scroll = insp.tabSlot("data")
        # The sheet's form is laid out in a page of its own (the band stays on its page): it is what is measured.
        form = band.form().host

        def shown(t):
            return [w for w in form.findChildren(t) if w.isVisible()]

        controls = [w for w in shown(QComboBox) + shown(Stepper)
                    if not isinstance(w.parentWidget(), Stepper)]
        tp = review._ctx.widgets.get("_bar_tp_button")
        controls.append(tp)
        lefts = {w.mapTo(form, w.rect().topLeft()).x() for w in controls}
        rights = {w.mapTo(form, w.rect().topRight()).x() for w in controls}
        assert len(lefts) == 1 and len(rights) == 1, (
            "the sheet's controls do not share one column", sorted(lefts), sorted(rights))
        labels = {lb.text(): lb for lb in shown(QLabel)}
        assert "Timepoints" in labels, "Timepoints is not a label of its own"
        tp_label = labels["Timepoints"]
        assert tp_label.mapTo(form, tp_label.rect().topRight()).x() < min(lefts)
        for combo in shown(LabeledComboBox):
            assert ": " not in combo._painted_text(), combo._painted_text()
        # Fold change opens a page: it is a row, its title in the label column.
        assert "Fold change" in labels, "Fold change is not a labelled row"
        fold = labels["Fold change"]
        assert fold.mapTo(form, fold.rect().topRight()).x() < min(lefts)
        # The sheet is the inspector: Data is the tab on show, the page's
        # display options are the Appearance tab beside it (with the figure's
        # style, ``review/core/appearance_tab``), and no button in the form
        # leads to a tab that is one tap away already.
        assert insp.currentTab() == "data" and insp.isTabEnabled("appearance")
        assert "DISPLAY" not in labels and "DATA" not in labels
        assert not [b for b in shown(QToolButton) if b.text() == "Display"], \
            "the Appearance tab's own button is shown inside the Data tab"
        insp.showTab("appearance")
        _pump(qapp)
        grouping = review._ctx.widgets.get("_bar_group_mode_btn")
        assert grouping.isVisibleTo(win), "the Appearance tab does not show the page's display options"
        insp.showTab("data")
        _pump(qapp)
        assert sheet_scroll.widget().width() <= sheet_scroll.viewport().width(), \
            "the sheet scrolls sideways"

        shell.controls_button.click()
        QTest.qWait(400)
        _pump(qapp)
        assert not insp.holds(band) and not shell._sheet.isAncestorOf(band)
        assert not insp.holds(grouping), "the display options were not given back with the sheet"
        # The band labels its Channel with a caption above the combo (the spec band, ``ui.controls.build.render_band``),
        # which the form moved into its label column: it is back in the band, shown with the combo.
        from ui.controls.binding import bound_of

        channel = review._plotting_channel_cb
        caption = bound_of(channel).label
        assert caption is not None and caption.text() == "Channel"
        # Phone layout is still on, which keeps the desk band off screen: the caption is back in its row, not hidden there.
        assert not shell._sheet.isAncestorOf(caption) and not caption.isHidden(), "the band's caption did not come back"
        assert caption.parentWidget() is channel.parentWidget()
    finally:
        shell.set_on(False)
        QTest.qWait(600)
        _pump(qapp)


def test_back_and_forward_through_pages_page_tabs_and_modes(qapp, win, mini_dataset):
    """Back after two moves lands on the first; a page tab and a mode switch
    are places of their own; Back and Forward are disabled at the ends; and a
    new move after Back forgets the way forward. Driven through the shortcut
    the window has always had (Ctrl+Left), so it fails on the history that
    recorded Review's sections only, and then through the buttons."""
    from PySide6.QtTest import QTest

    review = win._review
    if win._mode_seg.currentIndex() != 0:
        win._on_titlebar_mode_seg(0)
    review._load_path(mini_dataset)
    _pump(qapp)
    nav = review._section_nav
    nav.setCurrentKey("Plotting")
    review._plotting_notebook.setCurrentByName("Bar Plots")
    _pump(qapp)
    bar = review._page_tabs_bar_by_name["Plotting"]
    names = [bar.tabText(i) for i in range(bar.count())]
    nav.setCurrentKey("Statistics")                 # a section tile
    _pump(qapp)
    nav.setCurrentKey("Plotting")
    bar.setCurrentIndex(names.index("Line Graphs"))  # a page tab
    _pump(qapp)
    win._on_titlebar_mode_seg(1)                     # Analyze
    _pump(qapp)

    win._tab_history_back()
    _pump(qapp)
    assert review.currentMode() == "review", "Back did not undo the mode switch"
    assert review._plotting_notebook.currentName() == "Line Graphs"
    win._tab_history_back()
    _pump(qapp)
    assert review._notebook.currentName() == "Plotting"
    assert review._plotting_notebook.currentName() == "Bar Plots", \
        "Back skipped the page-tab change"
    win._tab_history_back()
    _pump(qapp)
    assert review._notebook.currentName() == "Statistics"

    back, fwd = win._history_back_btn, win._history_forward_btn
    assert fwd.isEnabled()
    fwd.click()
    _pump(qapp)
    assert review._plotting_notebook.currentName() == "Bar Plots"
    while back.isEnabled():
        back.click()
        _pump(qapp)
    assert not win._history.can_back()
    fwd.click()
    _pump(qapp)
    nav.setCurrentKey("Spatial")                     # a new move after Back
    _pump(qapp)
    assert not fwd.isEnabled() and not win._history.can_forward(), \
        "a move after Back kept the old way forward"
    assert back.isEnabled()
    back.click()
    _pump(qapp)
    assert fwd.isEnabled()
    QTest.qWait(10)


def test_phone_layout_has_back_beside_the_menu_and_forward_in_options(qapp, win):
    from PySide6.QtTest import QTest

    review, shell = win._review, win._phone
    shell.set_on(True)
    QTest.qWait(600)
    _pump(qapp)
    try:
        lay = review._top_bar.layout()
        assert lay.indexOf(shell.back_button) == lay.indexOf(shell.menu_button) + 1
        assert _visible(shell.back_button) and not _visible(win._history_back_btn)
        assert shell.back_button.isEnabled() == win._history.can_back()
        u = win.screen().geometry().width() / 390
        assert shell.back_button.width() >= round(44 * u) - 1
        # Upright everything in the bar fits on the screen.
        assert shell.options_button.geometry().right() <= review._top_bar.width()
        assert shell.back_button.geometry().right() < win._mode_seg.geometry().left()
        shell._fill_menu()
        fwd = [a for a in shell._menu.actions() if a.text().startswith("Forward")]
        assert fwd and fwd[0].isEnabled() == win._history.can_forward()
    finally:
        shell.set_on(False)
        QTest.qWait(600)
        _pump(qapp)
