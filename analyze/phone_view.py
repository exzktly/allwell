"""Analyze in phone layout: the form is the page, the run is a strip above it.

At the desk the Analyze pane is a splitter: the form on the left, the run
dashboard and the log on the right. Phone layout used to lend the form to the
☰ drawer, so Analyze opened on an idle dashboard and an empty log with nothing
on screen saying where its settings were, and the Run button sat at the foot of
a ~3,500 px column inside the drawer.

In phone layout :class:`AnalyzePhoneView` rearranges the same widgets — nothing
is rebuilt — into two views, picked from the page button (``PhoneShell``):

* **Settings** — the run dashboard reduced to its headline and overall bar
  (``PlateProgress.setCompact``), then the form, filling the page. Sideways
  the strip goes too: the pane is ~430 px tall there, and the strip, the
  pinned footer and the run bar left the form's scroll area 108 px — a
  sliver. Progress, one tap away, is where a run is watched, and a run
  starting shows it;
* **Progress** — the full dashboard (stacked) and the log, fitted to the page
  with no scrolling of the page itself. At full phone width the plate alone
  is ~540 px tall, more than a short screen has to spare once the dashboard's
  headline, the stage rail, the log and the run bar are counted, so the plate
  gives way: :meth:`AnalyzePhoneView._fit_progress` caps its width and height
  together, so its wells stay round, at whatever leaves the log at least
  :data:`LOG_MIN_LINES` lines. The log scrolls inside its own box; nothing
  else on the page does. Sideways the shell lays the log beside the dashboard
  and the stage rail beside the plate (``PhoneShell._apply_analyze_columns``,
  ``PlateProgress.setRailBeside``), and the same fit holds the plate inside
  the left column's height.

  Not a scroll area: a page that scrolls as a whole puts its scroll bar beside
  the log's own, where it reads as part of the log box, and the log's foot is
  then hidden under the run bar until the page is scrolled to its end.

The run controls (Run, Suspend, + Queue, Stop) leave the foot of the form for
a bar along the bottom of the pane, in reach in both views. A run starting
shows Progress. Leaving phone layout puts every widget back where it was.

``AnalyzeTab`` builds the view (``tab._phone_view``) and the view listens for
phone layout itself (``core.phone_layout`` listeners), so the shell — which
imports no pane — only needs the view names and a way to show one
(``PhoneHandles.page_views`` and friends, which ``allwell.py`` reads off the
pane).
"""

from __future__ import annotations

from PySide6.QtCore import QCoreApplication, QEvent, QObject, QSize, Qt, QTimer
from PySide6.QtWidgets import QFrame, QScrollArea, QSizePolicy, QSplitter, QWidget

from core import phone_layout
from core.panes import PANEL_IS_PAGE
from core.safe import swallowed

SETTINGS = "Settings"
PROGRESS = "Progress"
VIEWS = (SETTINGS, PROGRESS)

_QWIDGETSIZE_MAX = 16_777_215

#: The fewest log lines Progress keeps on screen when the plate has to shrink
#: to fit the page: enough to read the last few lines of a run's output.
LOG_MIN_LINES = 3

#: The smallest well the fit shrinks the plate to, as a fraction of the
#: plate's label line height: still a tappable, readable dot.
PLATE_MIN_CELL_LINES = 0.4


class _RefitOnLayout(QObject):
    """Refits Progress whenever the run column is resized or re-laid out."""

    def __init__(self, column: QWidget, view: AnalyzePhoneView) -> None:
        super().__init__(column)
        self._view = view

    def eventFilter(self, obj, ev) -> bool:  # Qt naming
        if isinstance(ev, QEvent) and ev.type() in (QEvent.Resize, QEvent.LayoutRequest):
            self._view.schedule_fit()
        return False


class _RefitOnPaneShape(QObject):
    """Re-applies the Settings view when the pane turns between upright and
    sideways: whether the run strip fits above the form depends on it, and the
    shell (which imports no pane) does not tell the view."""

    def __init__(self, tab: QWidget, view: AnalyzePhoneView) -> None:
        super().__init__(tab)
        self._view = view

    def eventFilter(self, obj, ev) -> bool:  # Qt naming
        if isinstance(ev, QEvent) and ev.type() == QEvent.Resize:
            self._view.pane_resized()
        return False


class _RunStartWatcher(QObject):
    """Shows Progress when a run starts: the Stop button turning enabled is
    the one signal every way of starting a run shares (Run, the queue, a
    resumed job)."""

    def __init__(self, button: QWidget, view: AnalyzePhoneView) -> None:
        super().__init__(button)
        self._view = view

    def eventFilter(self, obj, ev) -> bool:  # Qt naming
        if isinstance(ev, QEvent) and ev.type() == QEvent.EnabledChange \
                and obj.isEnabled():
            self._view.run_started()
        return False


class _ColumnBox(QWidget):
    """Holds the run column in its scroll area at the viewport's size, or the column's least size when that is more.

    Set straight into a resizing scroll area the column is not laid out at the viewport's height: its layout has a
    height for its width (the colour key wraps), and a scroll area gives such a widget its *preferred* height for
    the width — 595 px in a 457 px viewport, measured — so the page scrolled though it fitted. The box has no layout
    and asks only for the column's least size, as ``widgets.inspector._FillBox`` does for a lent page."""

    def __init__(self, column: QWidget, on_change, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._column = column
        self._on_change = on_change
        self._told = QSize()
        column.setParent(self)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def _need(self) -> QSize:
        c = self._column
        if c.parentWidget() is not self or c.isHidden():
            return QSize(0, 0)
        least = c.minimumSizeHint()
        return QSize(max(least.width(), c.minimumWidth()), max(least.height(), c.minimumHeight()))

    def sizeHint(self) -> QSize:  # Qt naming
        return self._need()

    def minimumSizeHint(self) -> QSize:  # Qt naming
        return self._need()

    def event(self, ev) -> bool:  # Qt naming
        # The column is a child, not a layout item: a change of its least size reaches the box and goes no further
        # unless passed up — to the scroll area, which may now need to scroll, and to the fit, which in the splitter
        # heard of it as the column's resize and re-laid the column; here the column's size need not change, and the
        # card stayed at the height it had before the plate's floor moved.
        # Only a real change: the fit's own re-layout posts a request too, and answering every one refitted the page
        # on every event-loop pass (``tests/test_analyze_phone_progress_settles.py``).
        if ev.type() == QEvent.LayoutRequest:
            need = self._need()
            if need != self._told:
                self._told = need
                self.updateGeometry()
                self._on_change()
        return super().event(ev)

    def resizeEvent(self, ev) -> None:  # Qt naming
        super().resizeEvent(ev)
        if self._column.parentWidget() is self:
            self._column.setGeometry(self.rect())

    def release(self) -> QWidget:
        """Hand the column back, parentless."""
        column = self._column
        column.setParent(None)
        return column


class AnalyzePhoneView:
    """Analyze's phone form; see the module docstring."""

    def __init__(self, tab) -> None:
        self._tab = tab
        self._on = False
        self._view = SETTINGS
        self._home: dict | None = None
        self._fit_pending = False
        self._fitting = False
        self._watched: QWidget | None = None
        self._log_min: int | None = None
        self._strip_hidden = False
        #: The run column's scroll area while phone layout is on (:meth:`_wrap_column`), and the column it holds.
        self._scroll: QScrollArea | None = None
        self._right: QWidget | None = None
        tab.installEventFilter(_RefitOnPaneShape(tab, self))
        log_toggle = getattr(tab, "_raw_log_cb", None)
        if log_toggle is not None:
            # Opening or closing the log changes what the dashboard's width is for (:meth:`_fit_dashboard_width`).
            log_toggle.toggled.connect(lambda _on: self.schedule_fit())
        stop = getattr(tab, "_stop_btn", None)
        if stop is not None:
            stop.installEventFilter(_RunStartWatcher(stop, self))
        phone_layout.add_listener(self._on_layout)
        tab.destroyed.connect(lambda *_: phone_layout.remove_listener(self._on_layout))

    # ── what the shell asks ─────────────────────────────────────────────────
    def views(self) -> list[str]:
        return list(VIEWS)

    def current(self) -> str:
        return self._view

    def show_view(self, name: str) -> None:
        if name not in VIEWS:
            return
        self._view = name
        if self._on:
            self._apply_view()

    def sideways(self) -> bool:
        """The pane is wider than it is tall: a phone held sideways."""
        tab = self._tab
        return tab.width() > tab.height()

    def pane_resized(self) -> None:
        if (self._on and self._view == SETTINGS
                and self.sideways() != self._strip_hidden):
            self._apply_view()

    def run_started(self) -> None:
        if self._on:
            self.show_view(PROGRESS)

    # ── the parts ──────────────────────────────────────────────────────────
    def _parts(self) -> tuple[QWidget, QSplitter, QWidget | None, QWidget] | None:
        """The form, the splitter, the run column and the run row."""
        tab = self._tab
        form = tab._left_sidebar
        splitter = form.parentWidget()
        if not isinstance(splitter, QSplitter):
            return None
        if self._scroll is not None and self._right is not None:
            right = self._right
        else:
            right = next((splitter.widget(i) for i in range(splitter.count())
                          if splitter.widget(i) is not form), None)
        run_row = tab._run_btn.parentWidget()
        return form, splitter, right, run_row

    def _on_layout(self, on: bool) -> None:
        try:
            self._wrap_log(on)
            self.set_on(on)
        except RuntimeError:
            swallowed()  # the pane went before phone layout did

    def _wrap_log(self, on: bool) -> None:
        """The run log wraps on a phone. Wrapped, a log trimmed at its block cap
        re-anchors a scrolled-up reader slightly off (the trim fix-up counts a
        block as one line; ARCHITECTURE §6.1); reading the end of an error line
        on a phone is worth that."""
        from PySide6.QtWidgets import QTextEdit
        log = getattr(self._tab, "_log", None)
        if log is not None:
            log.setLineWrapMode(QTextEdit.WidgetWidth if on else QTextEdit.NoWrap)

    def set_on(self, on: bool) -> None:
        on = bool(on)
        if on == self._on:
            return
        parts = self._parts()
        if parts is None or parts[2] is None:
            return
        form, splitter, right, run_row = parts
        if on:
            row_lay = run_row.parentWidget().layout()
            self._home = {
                "form_w": (form.minimumWidth(), form.maximumWidth()),
                "orientation": splitter.orientation(),
                "sizes": splitter.sizes(),
                "handle": splitter.handleWidth(),
                "row_parent": run_row.parentWidget(),
                "row_index": row_lay.indexOf(run_row) if row_lay is not None else -1,
                "row_policy": run_row.sizePolicy(),
            }
            form.setProperty(PANEL_IS_PAGE, True)
            form.setMinimumWidth(0)
            form.setMaximumWidth(_QWIDGETSIZE_MAX)
            splitter.setOrientation(Qt.Vertical)
            self._wrap_column(splitter, right)
            splitter.setHandleWidth(0)
            splitter.setChildrenCollapsible(False)
            run_row.setObjectName("PhoneRunBar")
            run_row.setAttribute(Qt.WA_StyledBackground, True)
            run_row.setSizePolicy(run_row.sizePolicy().horizontalPolicy(),
                                  QSizePolicy.Maximum)
            self._tab.layout().addWidget(run_row)
            self._on = True
            self._apply_view()
            return
        home, self._home = self._home, None
        self._on = False
        self._unwrap_column(splitter, right)
        right.setMaximumHeight(_QWIDGETSIZE_MAX)
        right.setVisible(True)
        self._strip_hidden = False
        self._release_fit()
        self._tab._dashboard.setCompact(False)
        form.setProperty(PANEL_IS_PAGE, None)
        form.setVisible(True)
        self._tab._on_toggle_raw_log(self._tab._raw_log_cb.isChecked())
        self._tab._refresh_last_run_summary()
        if home is None:
            return
        splitter.setOrientation(home["orientation"])
        splitter.insertWidget(0, form)
        splitter.setHandleWidth(home["handle"])
        form.setMinimumWidth(home["form_w"][0])
        form.setMaximumWidth(home["form_w"][1])
        splitter.setSizes(home["sizes"])
        run_row.setObjectName("")
        run_row.setSizePolicy(home["row_policy"])
        lay = home["row_parent"].layout()
        if lay is not None:
            index = home["row_index"]
            lay.insertWidget(index if index >= 0 else lay.count(), run_row)

    def _apply_view(self) -> None:
        parts = self._parts()
        if parts is None:
            return
        form, splitter, right, _run_row = parts
        tab = self._tab
        settings = self._view == SETTINGS
        if self._watched is None:
            self._watched = right
            right.installEventFilter(_RefitOnLayout(right, self))
        form.setVisible(settings)
        tab._dashboard.setCompact(settings)
        if settings:
            for name in ("_log", "_log_sep", "_last_run_card"):
                w = getattr(tab, name, None)
                if w is not None:
                    w.setVisible(False)
            if right.layout() is not None:
                right.layout().activate()
            self._strip_hidden = self.sideways()
            strip = right.sizeHint().height()
            for w in self._column_and_holder(right):
                w.setVisible(not self._strip_hidden)
                w.setMaximumHeight(strip)
            self._hold_strip()
            splitter.setSizes([strip, _QWIDGETSIZE_MAX])
        else:
            self._strip_hidden = False
            for w in self._column_and_holder(right):
                w.setVisible(True)
                w.setMaximumHeight(_QWIDGETSIZE_MAX)
            if self._scroll is not None:
                self._scroll.setMinimumHeight(0)
            tab._on_toggle_raw_log(tab._raw_log_cb.isChecked())
            if not getattr(tab, "_running", False):
                tab._refresh_last_run_summary()
            self._fit_progress()

    # ── the run column's scroll area ───────────────────────────────────────
    def _wrap_column(self, splitter: QSplitter, right: QWidget) -> None:
        """Put the run column first in the splitter, inside a scroll area.

        :meth:`_fit_progress` shrinks the plate until the column fits, down to the plate's floor. A page shorter than
        the column at that floor — a phone held sideways, 432 px — has no further room to give, and the column's
        layout then laid the stage rail and the plate out under their least heights, over the colour key
        (``SMALL_SCREEN_FIT_TRACKER.md`` F5). In a scroll area the column keeps its least height and scrolls instead.
        The fit measures the area's viewport, so wherever the column can fit it does, and the bar never shows. The
        column sits in a :class:`_ColumnBox`, which lays it out at the viewport's height."""
        scroll = QScrollArea()
        scroll.setObjectName("PhoneRunColumn")
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        splitter.insertWidget(0, scroll)
        scroll.setWidget(_ColumnBox(right, self._column_changed))
        right.show()
        self._scroll, self._right = scroll, right

    def _column_changed(self) -> None:
        """The run column's least size moved: hold the Settings strip at it, or refit Progress."""
        if self._view == SETTINGS:
            self._hold_strip()
        else:
            self.schedule_fit()

    def _hold_strip(self) -> None:
        """In Settings, pin the run strip's scroll area to the strip's own least height.

        The strip is a summary that is never meant to scroll. A scroll area's least height is a few pixels, so with
        only a cap the splitter gave the strip a 54 px viewport over its 151 px of content — a sliver, with the
        status line scrolled out of sight — and the cap itself was measured before the dashboard went compact, at
        529 px. Pinned to the column's least height, measured again whenever it changes, the strip is its own height.
        """
        if self._scroll is None or self._view != SETTINGS or self._strip_hidden:
            return
        box = self._scroll.widget()
        need = box.minimumSizeHint().height() if box is not None else 0
        if need > 0:
            self._scroll.setFixedHeight(need)
            self._right.setMaximumHeight(need)

    def _unwrap_column(self, splitter: QSplitter, right: QWidget) -> None:
        """Take the run column back out of its scroll area, into the scroll area's place in the splitter."""
        scroll, self._scroll, self._right = self._scroll, None, None
        if scroll is None:
            return
        index = splitter.indexOf(scroll)
        box = scroll.takeWidget()
        if isinstance(box, _ColumnBox):
            box.release()
            box.deleteLater()
        splitter.insertWidget(max(0, index), right)
        right.show()
        scroll.hide()
        scroll.setParent(None)
        scroll.deleteLater()

    def _column_and_holder(self, right: QWidget) -> tuple[QWidget, ...]:
        """The run column, and the scroll area holding it while phone layout is on."""
        return (right,) if self._scroll is None else (right, self._scroll)

    def _column_room(self, right: QWidget) -> int:
        """The height the page gives the run column: its scroll area's viewport, since the column itself is never
        laid out shorter than its least height there."""
        return self._scroll.viewport().height() if self._scroll is not None else right.height()

    # ── fitting Progress to the page ───────────────────────────────────────
    def _fitting_progress(self) -> bool:
        return self._on and self._view == PROGRESS

    def schedule_fit(self) -> None:
        """Refit on the next event-loop pass: a resize or re-layout arrives in
        bursts, and the fit itself re-lays the column."""
        if self._fit_pending or self._fitting or not self._fitting_progress():
            return
        self._fit_pending = True
        QTimer.singleShot(0, self._run_scheduled_fit)

    def _run_scheduled_fit(self) -> None:
        self._fit_pending = False
        try:
            self._fit_progress()
        except RuntimeError:
            swallowed()  # the pane went while the fit was queued

    def _log_reserve(self) -> int:
        """The log's minimum height in Progress: :data:`LOG_MIN_LINES` lines
        plus its frame, measured in its own font."""
        log = self._tab._log
        frame = 2 * log.frameWidth()
        margins = log.contentsMargins()
        return (log.fontMetrics().lineSpacing() * LOG_MIN_LINES + frame
                + margins.top() + margins.bottom()
                + round(2 * log.document().documentMargin()))

    def _fit_progress(self) -> None:
        """Cap the plate so the whole Progress page fits without scrolling.

        The plate's height follows its width (``heightForWidth``), and it holds
        that height as a floor (``WellPlateSelector.resizeEvent``), so a column
        shorter than the plate needs is not shared out: the plate keeps its
        height and everything under it is pushed off the page. So the plate is
        capped instead, by width *and* height at the same aspect — a height cap
        alone at full width squeezes the wells and runs the row and column
        labels into one another.

        The budget is read from the column's own minimum height, which counts
        every visible part at its floor: the log at :meth:`_log_reserve` (when
        it is under the plate; beside it, sideways, it does not add up), the
        headline, the stage rail, the plate at its present floor. What the
        column has beyond that minimum is what the plate may grow by; what it
        lacks, the plate gives up, down to :data:`PLATE_MIN_CELL_LINES` of the
        plate's own label height per well.
        """
        if not self._fitting_progress() or self._fitting:
            return
        parts = self._parts()
        plate = getattr(self._tab._dashboard, "_plate", None)
        if parts is None or plate is None or not plate.isVisible():
            return
        right = parts[2]
        log = self._tab._log
        self._fitting = True
        try:
            self._fit_dashboard_width()
            if self._log_min is None:
                self._log_min = log.minimumHeight()
            log.setMinimumHeight(self._log_reserve())
            full_w = self._tab._dashboard.plate_room_width()
            natural = plate.heightForWidth(full_w)
            floor = plate.heightForWidth(self._narrowest(plate))
            for _ in range(3):
                self._relayout(plate, right)
                spare = self._column_room(right) - right.minimumSizeHint().height()
                # Sideways the stage rail sits beside the plate, and when it is
                # the taller of the two it sets the row's minimum height: the
                # plate can grow to the rail's height without the column
                # needing a pixel more, which the column's minimum does not
                # show. A remote run's five stages beside the colour key's two
                # lines left the plate at its floor without this.
                spare += self._tab._dashboard.rail_height_beside_plate(plate)
                budget = max(floor, min(natural, plate.minimumHeight() + spare))
                width = self._width_for_height(plate, budget, full_w)
                height = plate.heightForWidth(width)
                if (plate.maximumWidth(), plate.maximumHeight()) == (width, height):
                    break
                plate.setMaximumSize(width, height)
                plate.setMinimumHeight(min(plate.minimumHeight(), height))
            self._relayout(plate, right)
            # The plate's row may give it less width than the cap (it shares the row with the counts, centred at
            # its preferred width), and a height capped for a wider plate then stretched it past its aspect: with
            # the run controls in the bottom strip the page had the height for a 503 px plate in a 458 px place, and
            # the wells were drawn 30 px taller than wide. The height is for the width the plate was given.
            given = plate.width()
            if 0 < given < plate.maximumWidth():
                plate.setMaximumSize(given, plate.heightForWidth(given))
                self._relayout(plate, right)
            # `_relayout` invalidates the column's layout, which posts the column a LayoutRequest that is delivered
            # after `_fitting` is down. The layout has just been activated, so the request asks for nothing, but
            # `_RefitOnLayout` read it as a re-layout and scheduled the next fit, which posted the next request: the
            # page re-fitted on every event-loop pass, at the same size, for as long as Progress was on screen.
            QCoreApplication.removePostedEvents(right, QEvent.LayoutRequest)
        finally:
            self._fitting = False

    def _fit_dashboard_width(self) -> None:
        """Hold the dashboard to the shell's sideways cap only while the log is open beside it.

        Sideways the shell caps the dashboard so the log has the rest of the row
        (``phone_layout.SIDEWAYS_SUMMARY_CAP``). With the log closed nothing is
        beside it, and the capped dashboard sat in a third of a 1280 px card
        with its colour key wrapped onto a second line, a line a short page
        could not spare (``SMALL_SCREEN_FIT_TRACKER.md`` F6)."""
        dash = self._tab._dashboard
        cap = dash.property(phone_layout.SIDEWAYS_SUMMARY_CAP)
        if cap is None:
            return
        log_open = bool(self._tab._raw_log_cb.isChecked())
        dash.setMaximumWidth(int(cap) if log_open else _QWIDGETSIZE_MAX)

    @staticmethod
    def _relayout(plate: QWidget, column: QWidget) -> None:
        """Lay out every widget from the column down to the plate now, outermost
        first, so the next measurement reads the caps just set rather than the
        geometry of the pass before."""
        chain = []
        w = plate.parentWidget()
        while w is not None:
            chain.append(w)
            if w is column:
                break
            w = w.parentWidget()
        # Every layout in the chain invalidated before any is activated: a layout reads its children's least sizes
        # from their layouts' caches, so the column activated while the card's cache still held the plate's old
        # floor laid the card out under its new least height.
        layouts = [w.layout() for w in reversed(chain) if w.layout() is not None]
        for lay in layouts:
            lay.invalidate()
        for lay in layouts:
            lay.activate()

    @staticmethod
    def _narrowest(plate: QWidget) -> int:
        """The narrowest the fit makes the plate: its 12 columns at
        :data:`PLATE_MIN_CELL_LINES` of a label line each, plus the row labels,
        and never narrower than the plate's own least width — its grid's 12 px
        wells and labels (``WellPlateSelector``). Fitted narrower, the grid was
        laid out under its least size, its wells specks and its column numbers
        run together ("123456789101112"); a page with no room for the plate at
        that size scrolls instead (:meth:`_wrap_column`)."""
        line = plate.fontMetrics().height()
        return max(round(line * (1 + 12 * PLATE_MIN_CELL_LINES)), plate.minimumSizeHint().width())

    @staticmethod
    def _width_for_height(plate: QWidget, height: int, full_w: int) -> int:
        """The widest plate, up to *full_w*, whose height fits *height*."""
        lo, hi = 1, max(1, full_w)
        if plate.heightForWidth(hi) <= height:
            return hi
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if plate.heightForWidth(mid) <= height:
                lo = mid
            else:
                hi = mid - 1
        return lo

    def _release_fit(self) -> None:
        """Hand the plate and the log back their desk sizes."""
        tab = self._tab
        if self._log_min is not None:
            tab._log.setMinimumHeight(self._log_min)
            self._log_min = None
        dash = tab._dashboard
        plate = getattr(dash, "_plate", None)
        if plate is None:
            return
        if dash.isStacked():
            plate.setMaximumSize(_QWIDGETSIZE_MAX, _QWIDGETSIZE_MAX)
        else:
            from widgets.plate_geometry import apply_plate_geometry
            apply_plate_geometry(plate, role="status")
