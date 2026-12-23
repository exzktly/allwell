"""Top-level window assembly for :class:`ReviewApp`.

``build_ui`` lays out the application shell — topbar, the sidebar│centre
splitter, and the status bar — delegating each region to its own builder
(``_build_sidebar`` / ``_build_centre`` / ``_build_bottom``). Relocated
from ``runtime_app.py`` (teardown Phase 8).
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QPoint, Qt
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QSplitter,
    QVBoxLayout,
    QWidget,
)
from ui import theme
from review.core.sidebar_view import build_sidebar
from review.core.status_view import build_bottom
from review.domain.dataset_name import dataset_display_name
from widgets.owned_action import owned_action
from ui import buttons


#: The left panel's width, shared by all three modes — Review's own rail,
#: Datasets' sidebar, and Analyze's form panel (``analyze/tab.py``) all pin to
#: this one value, so switching modes never visibly resizes the window. The
#: app header's mode bar spans exactly this too, so it and the rail beneath it
#: share a left column.
#:
#: 329, not the 438 an earlier pass unified on: that value was set by
#: Analyze's own content (the per-channel rows and several label+field rows
#: needed it to avoid clipping, widened there twice historically,
#: 280→350→438), which made Review's plate and Datasets' nav list — neither of
#: which needs anywhere near that much room — pinned exactly as wide, reading
#: as an oversized sidebar with no content to justify it. Rather than let
#: Analyze's widest row set the width for all three panes, its form itself was
#: narrowed to fit: ``analyze/form.py``'s row label column shrank
#: (150→``_ROW_LABEL_W`` == 108) with word-wrap enabled instead of a hard
#: clip, its widest fixed-width combos (segmentation method, auto-threshold
#: method) shrank to 165 and rely on Qt's built-in text eliding plus a
#: tooltip, and the two inline "(…)" hints on the Compute Options page moved
#: to their own wrapped line below the row instead of squeezing in beside a
#: narrow field. 329 is 438 reduced by 25%, and every row was re-verified
#: (word-wrap included) to fit inside it — see
#: ``tests/test_analyze_narrow_sidebar_fit.py``.


def _dataset_button(win, parent):
    """The rail head: the loaded dataset's name, and the actions on it.

    Full rail width, so it reads as the rail's own heading rather than a control
    dropped into it. ``Open`` lives here rather than at the far end of the
    topbar, next to the name of the folder it would replace.

    Long folder names elide in the *middle*: dataset folders differ in their
    tail as often as their head (``plate3_run2_2024-06-11`` against
    ``plate3_run2_2024-06-12``), so a right-elided name can leave two datasets
    indistinguishable. The full path is on the tooltip either way.

    The menu carries the recently opened datasets under ``Open``, rebuilt each
    time it is about to be shown. This is the control a user reaches for to
    change plate, and offering only a folder picker there meant the way back to
    the plate opened ten minutes ago was to remember where it lived — while
    Home had known the answer the whole time.
    """
    from PySide6.QtWidgets import QMenu, QToolButton
    btn = buttons.tool_button(parent)
    btn.setObjectName("DatasetButton")
    btn.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
    btn.setPopupMode(QToolButton.InstantPopup)
    btn.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
    from widgets.icons import make_icon
    btn.setIcon(make_icon("folder-open", 14))
    menu = QMenu(btn)
    # Rebuilt on every show rather than filled once: the history changes as the
    # session runs — every load adds to it and Home's × takes rows off it — and
    # a menu built at window construction would show the list as it stood at
    # launch for the rest of the session.
    menu.aboutToShow.connect(lambda: _fill_dataset_menu(win, menu))
    _fill_dataset_menu(win, menu)
    btn.setMenu(menu)
    win._dataset_menu = menu
    # The second line (window style W1, ARCHITECTURE.md §8, *The window*): how many wells and timepoints the dataset holds,
    # in the help role under the name. A label on the button, placed by ``_DatasetDetailPlacement``; the button's
    # ``detail`` property gives the line its room.
    from ui import text_roles
    detail = text_roles.help_text("", btn)
    detail.setAttribute(Qt.WA_TransparentForMouseEvents, True)
    detail.hide()
    win._dataset_detail = detail
    btn.installEventFilter(_DatasetDetailPlacement(btn, detail))
    # Assign before refreshing: ``refresh_dataset_button`` reads the button off
    # ``win``, so refreshing here would silently no-op and leave it text-less
    # until the first dataset load.
    win._dataset_btn = btn
    refresh_dataset_button(win)
    return btn


#: How many remembered datasets the rail head's menu offers. Fewer than the
#: store keeps: this menu is a shortcut back to the plate you were just on, and
#: a ten-item list under a folder button is a file manager with a caret.
RECENTS_IN_MENU = 6


def _fill_dataset_menu(win, menu) -> None:
    """``Open…``, the datasets this user opened recently, the ``Palette`` choice, then the dataset tools.

    Rows come from ``core.recent_view.entry_rows``, the same function Home's
    card and its placeholder draw from, so a folder that has gone missing reads
    the same way in all three places — offered, disabled, with the reason on its
    tooltip — rather than being silently absent from one of them.

    No remove here. ``entry_rows`` is asked for none (it takes no *on_removed*),
    because a ``QMenu`` row is a line of text with nothing to reveal a second
    control over; forgetting a dataset is Home's ×.
    """
    menu.clear()
    # Qt hides action tooltips by default, and the tooltip is where a row says
    # its full path and when it was last opened — the two facts that tell
    # ``plate3_run2`` from ``plate3_run2`` on another drive.
    menu.setToolTipsVisible(True)
    owned_action(menu, "Open…").triggered.connect(lambda _=False: win._browse())
    _add_sample_datasets(win, menu)
    _add_recent_datasets(win, menu)
    _add_palette(menu)
    _add_dataset_tools(win, menu)


def _add_palette(menu) -> None:
    """The ``Palette`` choice: the application's setting, not the dataset's, set apart by a separator, and before the
    dataset tools so the menu still ends in them. The one place the window offers settings."""
    from ui.palette_setting import add_palette_entries

    menu.addSeparator()
    add_palette_entries(menu)


#: The widget-registry key of the callable that shows Datasets ▸ Sample Data. The window that has that pane
#: registers it; a Review without one offers no such row.
SAMPLE_DATASETS_KEY = "_sample_datasets"


def _add_sample_datasets(win, menu) -> None:
    """``Sample datasets…``, under ``Open…``: the sample data the app can download or make (ruling S4)."""
    registry = getattr(getattr(win, "_ctx", None), "widgets", None)
    show = registry.get_or_none(SAMPLE_DATASETS_KEY) if registry is not None else None
    if callable(show):
        owned_action(menu, "Sample datasets…").triggered.connect(lambda _checked=False: show())


#: The widget-registry key of the callable that lists the window's dataset
#: tools (``ui.dataset_tools.Tool``). The window that owns the commands
#: registers it there under this key; Review only shows them.
DATASET_TOOLS_KEY = "_dataset_tools"


def _add_dataset_tools(win, menu) -> None:
    """The commands about the open dataset — copy analysis, reveal folder, storage and the two resets — under a
    caption. They were five unlabelled icons in the title bar."""
    registry = getattr(getattr(win, "_ctx", None), "widgets", None)
    provider = registry.get_or_none(DATASET_TOOLS_KEY) if registry is not None else None
    tools = list(provider()) if callable(provider) else []
    if not tools:
        return
    from ui.dataset_tools import TITLE
    menu.addSeparator()
    heading = menu.addAction(TITLE)
    heading.setEnabled(False)
    for tool in tools:
        action = owned_action(menu, tool.label)
        action.setToolTip(tool.about)
        action.triggered.connect(lambda _checked=False, _fn=tool.run: _fn())


def _add_recent_datasets(win, menu) -> None:
    """The datasets this user opened recently, under a ``Recent`` heading; nothing when there are none."""
    from review.core.recent_view import entry_rows

    ctx = getattr(win, "_ctx", None)
    if ctx is None:
        return
    state = getattr(win, "_app_state", None)
    dataset = getattr(state, "dataset", None) if state is not None else None
    rows = entry_rows(ctx, RECENTS_IN_MENU,
                      exclude=str(getattr(dataset, "data_dir", "") or ""))
    if not rows:
        return
    menu.addSeparator()
    heading = menu.addAction("Recent")
    heading.setEnabled(False)
    for label, sublabel, on_click, enabled, tooltip, _on_remove in rows:
        action = owned_action(menu, label)
        action.setToolTip(tooltip)
        action.setEnabled(bool(enabled))
        if callable(on_click):
            action.triggered.connect(
                lambda _checked=False, _fn=on_click: _fn())


def refresh_dataset_button(win) -> None:
    """Point the rail head at whatever dataset is currently loaded."""
    btn = getattr(win, "_dataset_btn", None)
    if btn is None:
        return
    state = getattr(win, "_app_state", None)
    dataset = getattr(state, "dataset", None) if state is not None else None
    path = str(getattr(dataset, "data_dir", "") or "")
    detail = getattr(win, "_dataset_detail", None)
    if not path:
        btn.setText("No dataset — open one")
        btn.setToolTip("No dataset loaded. Choose a folder to review.")
        _show_dataset_detail(btn, detail, "")
        return
    # ``dataset_display_name`` holds the rule: the standard Analyze-pipeline
    # layout loads ``<dataset_root>/out`` as ``data_dir``, so the folder's own
    # name is the literal "out" on every such dataset and is useless for telling
    # them apart.
    name = dataset_display_name(path) or path
    metrics = btn.fontMetrics()
    # Reserve the icon, the caret and the button's own padding before eliding.
    room = max(btn.width() - 64, 80)
    btn.setText(metrics.elidedText(name, Qt.ElideMiddle, room))
    btn.setToolTip(path)
    _show_dataset_detail(btn, detail, dataset_detail_text(dataset))


def dataset_detail_text(dataset) -> str:
    """"4 wells · 3 timepoints" for the loaded *dataset*; "" when it holds no wells yet."""
    wells = len(getattr(dataset, "well_paths", None) or {})
    if not wells:
        return ""
    points = len(set(getattr(dataset, "all_timepoints_cache", None) or ()))
    parts = [f"{wells} well{'s' if wells != 1 else ''}"]
    if points:
        parts.append(f"{points} timepoint{'s' if points != 1 else ''}")
    return " \u00b7 ".join(parts)


def _show_dataset_detail(btn, detail, text: str) -> None:
    if detail is None:
        return
    detail.setText(text)
    detail.setVisible(bool(text))
    if bool(btn.property("detail")) != bool(text):
        btn.setProperty("detail", bool(text))
        btn.style().unpolish(btn)
        btn.style().polish(btn)
        btn.updateGeometry()


class _DatasetDetailPlacement(QObject):
    """Keeps the dataset button's second line under its name as the button resizes."""

    def __init__(self, btn, detail) -> None:
        super().__init__(btn)
        self._btn, self._detail = btn, detail

    def eventFilter(self, obj, event) -> bool:  # Qt naming
        if event.type() in (QEvent.Resize, QEvent.Show, QEvent.StyleChange):
            b, d = self._btn, self._detail
            d.adjustSize()
            x = theme.Spacing.sm + theme.Spacing.md + b.iconSize().width() + theme.Spacing.xs
            y = b.height() - theme.Spacing.sm - theme.Spacing.sm - d.height()
            d.move(x, max(0, y))
        return False


class _RailTogglePlacement(QObject):
    """Re-park the floating rail toggle whenever the window changes size."""

    def __init__(self, win) -> None:
        super().__init__(win)
        self._win = win

    def eventFilter(self, obj, event) -> bool:  # Qt naming
        if event.type() in (QEvent.Resize, QEvent.Show):
            position_rail_toggle(self._win)
        return False


def _build_rail_toggle(win) -> None:
    """The rail's collapse toggle, floating on the rail's right margin.

    Parented to the **window**, not to the rail, and positioned by hand. That is
    the whole trick: a toggle inside the rail would be hidden along with it, so
    the control that collapses the rail would be the one control the collapse
    takes away. Floating it over the boundary keeps it reachable in both states
    — it simply slides to the window's left edge once the rail is gone.

    It straddles the divider rather than sitting inside the rail's content, so
    it never collides with the dataset head or the plate picker, and it reads as
    belonging to the edge it moves.
    """
    from widgets.icon_button import IconButton
    btn = IconButton("panel-right-close", win, tooltip="Hide sidebar",
                     checkable=True)
    btn.setObjectName("RailToggle")
    btn.setCursor(Qt.PointingHandCursor)
    btn.clicked.connect(win._toggle_sidebar)
    win._sidebar_toggle_btn = btn
    btn.raise_()
    return btn


def visible_left_panel(win) -> QWidget | None:
    """The left panel currently on screen, whichever mode owns it.

    All three modes put a panel down the left edge and the one collapse toggle
    hides whichever is showing, so the toggle has to find the current one rather
    than assume Review's rail. Returns ``None`` when every panel is hidden.
    """
    candidates = [getattr(win, "_sidebar_root", None)]
    candidates += [getattr(getattr(win, attr, None), "_left_sidebar", None)
                   for attr in ("_analyze_pane", "_datasets_pane")]
    for panel in candidates:
        if panel is not None and panel.isVisible():
            return panel
    return None


def position_rail_toggle(win) -> None:
    """Park the collapse toggle on the left panel's right edge (or the window's,
    when every panel is hidden). Called on every resize and on every collapse."""
    btn = getattr(win, "_sidebar_toggle_btn", None)
    pane = getattr(win, "_h_pane", None)
    if btn is None or pane is None:
        return
    # Phone layout has its own way to the left panel (the band's Wells and ☰
    # buttons), and an overlay straddling a panel edge that is now the window's
    # own edge is a button half off the screen. Every other path into this
    # function ends by showing the toggle, which is why the check lives here.
    from core import phone_layout
    if phone_layout.is_on():
        btn.hide()
        return
    panel = visible_left_panel(win)
    # Watch whatever panel is current. A mode switch re-parks the toggle before
    # the incoming pane's splitter has laid out, so the width read here is the
    # outgoing one's; the panel's own resize is what corrects it. Re-installing
    # an already-installed filter only moves it to the front, so this is safe to
    # run on every reposition and saves tracking which panels exist yet.
    placement = getattr(win, "_rail_toggle_filter", None)
    if placement is not None and panel is not None:
        panel.installEventFilter(placement)
    # Mapped, not read off ``geometry()``: the button is an overlay on the
    # window while the panels sit at different depths of the tree, and Analyze's
    # and Datasets' are inside their own pane's splitter rather than the shell's.
    edge = (panel.mapTo(win, QPoint(panel.width(), 0)).x()
            if panel is not None else 0)
    # An overlay has no layout to size it, so it would otherwise keep Qt's
    # default 100x30 and paint its chrome around an off-centre glyph.
    btn.adjustSize()
    size = btn.size()
    # Vertically centred on whichever panel is showing — the toggle straddles
    # the panel's own right edge (see below), not any one row inside it, so a
    # user scanning down that edge finds it in the same predictable spot
    # regardless of mode or what the panel currently contains.
    if panel is not None:
        origin = panel.mapTo(win, QPoint(0, 0)).y()
        top = origin + max((panel.height() - size.height()) // 2, 0)
        # Review's sidebar carries an 8x12 well-picker plate near the top of
        # its content. True centre lands on it for common window heights,
        # turning a click-and-drag well selection into an accidental sidebar
        # collapse (reported: dragging across the plate's middle columns hit
        # the toggle instead). Nudge below the plate rather than covering it
        # whenever centring would otherwise land on it.
        plate = getattr(win, "_sidebar_plate", None)
        if plate is not None and plate.isVisible():
            plate_top = plate.mapTo(win, QPoint(0, 0)).y()
            plate_bottom = plate_top + plate.height()
            if top < plate_bottom and top + size.height() > plate_top:
                top = plate_bottom + theme.Spacing.sm
    else:
        top = pane.geometry().top() + max((pane.height() - size.height()) // 2, 0)
    # Straddle the rail's right boundary.
    btn.move(max(edge - size.width() // 2, 0), top)
    btn.raise_()
    btn.show()


def build_page_tabs_host(win, parent):
    """The band's right-hand slot: whichever page's tab bar is current.

    The page tab bars used to sit inside each tab's own body, one row below the
    mode band, so the top of the window was two stacked strips of chrome. They
    are the same *kind* of thing as the mode selector — one level down — so they
    belong beside it on one row, sharing its bottom edge.

    A ``QStackedWidget`` keyed by top-level page name. Page 0 is blank and is
    what the pages with no sub-tabs (Statistics, Multivariate, Spatial, smFISH,
    Review CSV, Saved Plots) show; the band keeps its height there rather
    than collapsing, so switching pages never shifts the content below it.
    """
    from PySide6.QtWidgets import QStackedWidget
    host = QStackedWidget(parent)
    host.setObjectName("PageTabsHost")
    host.addWidget(QWidget(host))          # index 0 — the blank page
    win._page_tabs_host = host
    win._page_tabs_by_name = {}
    # The bar itself, keyed the same way. The band holds it inside a page
    # wrapper; Split View borrows it out of that wrapper to mount above the pane
    # it belongs to, and hands it back on exit (``lend_page_tab_bar``).
    win._page_tabs_bar_by_name = {}
    return host


def register_page_tabs(win, name: str, bar) -> None:
    """Mount *bar* as the band's tab strip for the top-level page *name*.

    The bar is bottom-aligned inside its page rather than filling it. A
    ``QTabBar`` sizes its tabs from the font and its padding, and lays them from
    the top of whatever height it is given — so stretched to the band's height it
    drew its selected-tab underline part-way up, eight pixels clear of the band's
    bottom edge while the mode bar's fill ran all the way down to it. Pinning the
    bar to its own height and pushing it to the bottom puts the underline on the
    band's bottom edge, where it lines up with the active mode segment beside it,
    at any font size or band height.
    """
    host = getattr(win, "_page_tabs_host", None)
    if host is None or bar is None:
        return
    page = QWidget(host)
    page_layout = QVBoxLayout(page)
    page_layout.setContentsMargins(0, 0, 0, 0)
    page_layout.setSpacing(0)
    page_layout.addStretch(1)
    # The bar, then whatever the page puts at the row's right end (``register_page_tab_trailing``).
    row = QHBoxLayout()
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(theme.Spacing.sm)
    row.addWidget(bar, 0)
    row.addStretch(1)
    page_layout.addLayout(row)
    host.addWidget(page)
    win._page_tabs_by_name[name] = page
    win._page_tabs_bar_by_name[name] = bar
    # Pages build lazily, so a bar can register *after* its page is already
    # current — show it now rather than waiting for the next page change.
    nb = getattr(win, "_notebook", None)
    if nb is not None and nb.currentName() == name:
        show_page_tabs(win, name)


def show_page_tabs(win, name: str) -> None:
    """Swap the band to *name*'s tab bar, or to the blank page if it has none.

    The strip belongs to Review's pages, and the band is shared by all three
    modes — so Analyze and Datasets show the blank page. Left carrying whatever
    Review was on, the row offered Bar Plots / Line Graphs / Heat Map beside the
    Analyze form, naming views that mode cannot show.

    Split View shows two top-level pages at once, and each of them keeps its own
    strip: the bars are borrowed out of this band and mounted above the pane they
    belong to (``lend_page_tab_bar``). The band therefore goes blank while split
    — it has one slot and there are two pages on screen, and a single shared
    strip could only ever name one of them. It kept its height, so the panes'
    own headers line up with where the band's strip sits in single-page view.
    """
    host = getattr(win, "_page_tabs_host", None)
    if host is None:
        return
    if hasattr(win, "currentMode") and win.currentMode() != "review":
        host.setCurrentWidget(host.widget(0))
        place_page_tab_trailing(win)
        return
    split = getattr(getattr(win, "_ctx", None), "runtime", None)
    split = getattr(split, "split", None)
    if split is not None and getattr(split, "active", False):
        host.setCurrentWidget(host.widget(0))
        place_page_tab_trailing(win)
        return
    bar = (getattr(win, "_page_tabs_by_name", None) or {}).get(name)
    host.setCurrentWidget(bar if bar is not None else host.widget(0))
    place_page_tab_trailing(win)


def lend_page_tab_bar(win, name: str) -> QWidget | None:
    """Take *name*'s tab bar out of the band and hand it to the caller.

    Split View mounts each pane's own strip above that pane, so the two pages on
    screen both keep their sub-tabs reachable. The bar is a single widget shared
    with the band rather than a copy — a mirrored ``QTabBar`` is wired to the
    ``QTabWidget`` it drives, and the Plotting/Batch Export segmented bars carry
    their own signal connections — so it is moved, not duplicated, and
    :func:`return_page_tab_bar` puts it back.

    Returns the bar, or ``None`` when the page has no sub-tabs or has not built
    its body yet.
    """
    bar = (getattr(win, "_page_tabs_bar_by_name", None) or {}).get(name)
    if bar is None:
        return None
    page = (getattr(win, "_page_tabs_by_name", None) or {}).get(name)
    if page is not None and page.layout() is not None:
        _tabs_row(page).removeWidget(bar)
    bar.setParent(None)
    return bar


def return_page_tab_bar(win, name: str) -> None:
    """Put *name*'s borrowed tab bar back into its band page, bottom-aligned.

    The band page keeps its stretch-then-bar layout across the loan, so the bar
    goes back below the stretch and its selected-tab underline lands on the
    band's bottom edge again — the alignment ``register_page_tabs`` describes.
    """
    bar = (getattr(win, "_page_tabs_bar_by_name", None) or {}).get(name)
    page = (getattr(win, "_page_tabs_by_name", None) or {}).get(name)
    if bar is None or page is None or page.layout() is None:
        return
    bar.setParent(page)
    _tabs_row(page).insertWidget(0, bar, 0)
    bar.show()


def _tabs_row(page: QWidget):
    """The row in *page* (a band page of ``register_page_tabs``) that holds its bar and its trailing widget."""
    return page.layout().itemAt(1).layout()


def register_page_tab_trailing(win, name: str, widget: QWidget, slot: QWidget) -> None:
    """Show *widget* at the right end of page *name*'s tab row while that row is on screen, and in *slot* — its home
    in the page's band, a plain widget with a layout — when it is not: on a phone, whose tab row is hidden, in Split
    View, where the row is blank, and before the page's tabs are registered.

    For a control that changes what every sub-tab of a page draws, a mode rather than one sub-tab's choice: the
    Plotting pages' Observations row, which moved off their band so it fits one row (#1375)."""
    from core import phone_layout

    trailing = getattr(win, "_page_tab_trailing", None)
    if trailing is None:
        trailing = win._page_tab_trailing = {}
    trailing[name] = (widget, slot)
    phone_layout.follow(slot, lambda _on: place_page_tab_trailing(win))
    place_page_tab_trailing(win)


def place_page_tab_trailing(win) -> None:
    """Put each page's trailing widget in its tab row or back in its band slot (``register_page_tab_trailing``)."""
    from core import phone_layout

    host = getattr(win, "_page_tabs_host", None)
    pages = getattr(win, "_page_tabs_by_name", None) or {}
    for name, (widget, slot) in (getattr(win, "_page_tab_trailing", None) or {}).items():
        page = pages.get(name)
        on_row = (host is not None and page is not None and host.currentWidget() is page
                  and not phone_layout.is_on())
        target = _tabs_row(page) if on_row else slot.layout()
        if widget.parentWidget() is not (page if on_row else slot):
            hidden = widget.isHidden()                 # its own rule says whether it shows; moving keeps that
            widget.setParent(page if on_row else slot)
            target.addWidget(widget, 0)
            widget.setVisible(not hidden)
        slot.setVisible(not on_row and not widget.isHidden())


def mirror_tab_widget(win, name: str, tab_widget):
    """Drive a ``QTabWidget`` from a ``QTabBar`` in the band, two ways.

    The two nested ``QTabWidget``s (Image Browser, Home) are read
    through their own API by controllers, persistence and eight test modules —
    ``tabText`` / ``currentIndex`` / ``count`` / ``addTab`` / ``currentChanged``.
    Converting them to a bar plus a page stack would break every one of those.
    Hiding their own bar and mirroring it instead keeps the widget and its API
    exactly as they are, and costs one signal each way.

    Document mode goes with the hidden bar. ``QTabWidget::pane`` draws a border
    to close the frame the tabs sit on; with the bar gone that border is a
    hairline box around the page, and its top edge pushed every body nested in
    one of these widgets a pixel below where an un-nested page starts.
    """
    from PySide6.QtWidgets import QTabBar
    tab_widget.setDocumentMode(True)
    bar = QTabBar()
    # Carry the source widget's name so theme.qss's one nested-sub-tab rule
    # styles the mirror exactly as it styled the bar it replaces.
    bar.setObjectName(tab_widget.objectName() or "PlottingSubTabs")
    bar.setDrawBase(False)
    bar.setExpanding(False)
    bar.setElideMode(Qt.ElideNone)
    bar.setUsesScrollButtons(True)
    tab_widget.tabBar().hide()

    def _sync_bar_from_widget() -> None:
        """Rebuild the mirror when tabs are added, renamed or removed."""
        blocked = bar.blockSignals(True)
        try:
            while bar.count():
                bar.removeTab(0)
            for i in range(tab_widget.count()):
                bar.addTab(tab_widget.tabText(i))
            bar.setCurrentIndex(tab_widget.currentIndex())
        finally:
            bar.blockSignals(blocked)

    def _on_widget_changed(idx: int) -> None:
        if bar.currentIndex() != idx:
            blocked = bar.blockSignals(True)
            try:
                bar.setCurrentIndex(idx)
            finally:
                bar.blockSignals(blocked)

    bar.currentChanged.connect(tab_widget.setCurrentIndex)
    tab_widget.currentChanged.connect(_on_widget_changed)
    _sync_bar_from_widget()
    tab_widget._aw_sync_mirror = _sync_bar_from_widget  # type: ignore[attr-defined]
    register_page_tabs(win, name, bar)
    return bar


def build_ui(win) -> None:
    # The shell's controls — the title bar's, the rail's, the phone strip's — keep their values on one typed state behind
    # one binder (``ui/shell_controls.py``); whoever builds a control adopts it there. Made first, so the rail below can.
    from ui.shell_controls import ShellControls

    win._shell = ShellControls()
    outer = QVBoxLayout(win)
    outer.setContentsMargins(0, 0, 0, 0)
    outer.setSpacing(0)

    # The mode band. The app header's mode bar is inserted at index 0 and spans
    # the rail's width flush against the window edge, so it and the rail below
    # it read as one column rather than a chip row floating over one.
    #
    # It is pinned to the page tab bar's height and carries no vertical padding
    # of its own, because everything in this strip sits *above* the centre
    # pane's tab row and pushes it down. Padded to the collapse button's natural
    # height it cost 43px on every Review tab to show one icon; at the tab bar's
    # height the band lines up with the tab row beside it and costs 10px less.
    from widgets.mode_bar import tab_bar_height as _tab_bar_height
    # The shell's regions are named where they are built, so the theme's W1 rules (``ui/shell_frame``) reach them
    # at their first polish.
    top = QWidget()
    top.setObjectName("ShellBand")
    top.setFixedHeight(_tab_bar_height())
    top_layout = QHBoxLayout(top)
    top_layout.setContentsMargins(0, 0, theme.Spacing.md, 0)
    top_layout.setSpacing(theme.Spacing.sm)
    win._top_bar = top
    # The page tabs are the first row of the page panel (window style W1), not a strip of chrome beside the mode
    # switch: built here, placed at the head of Review's centre pane below.
    tabs_host = build_page_tabs_host(win, top)
    top_layout.addStretch(1)
    win._dir_label = QLabel("No data loaded")
    win._dir_label.setProperty("textRole", "help")
    win._dir_label.hide()
    top_layout.addWidget(win._dir_label)
    # The rail's collapse toggle is not in this band — it floats on the rail's
    # own right margin (see ``_build_rail_toggle``).
    #
    # "Open" is not here any more either. It moved into the rail's dataset control
    # (below), where the folder it opens is also *named* — the button and the
    # thing it acts on in one place, instead of a button at one end of the
    # window and a caption at the other.
    outer.addWidget(top)

    # No hairline under the band: the shell's regions sit on the window's ground with no dividing lines, and the
    # page below is a panel of its own (``ui/shell_frame``).

    # ── Horizontal splitter: sidebar | plots ───────────────────────────
    win._h_pane = QSplitter(Qt.Horizontal)
    win._h_pane.setObjectName("ShellSplit")
    outer.addWidget(win._h_pane, 1)

    sidebar = QWidget()
    sidebar.setObjectName("ShellRail")
    # The sidebar rail is a FIXED width — it must never change with the active
    # tab or its content (a wide row wraps/scales to fit instead of stretching
    # the rail). A single fixed value (min == max) keeps every tab's rail
    # identical.
    sidebar.setFixedWidth(theme.Metrics.rail_w)
    # A tab can stack more content than the rail is tall — the Cell Browser, for
    # instance, shows the well plate AND its filter frame together, which used to
    # overlap ("crushed sidebar"). Host the content in a VERTICAL scroll area so
    # the overflow scrolls instead of the widgets crushing into each other. The
    # horizontal axis never scrolls: at the fixed rail width, content must fit
    # (section headers word-wrap, the plate scales to the rail). ``sidebar_layout``
    # stays the content's layout, so every ``sidebar_layout.addWidget(...)`` below
    # is unchanged.
    # A settling scroll area, because the rail plate is height-for-width: a plain one re-sizes it each time its
    # scroll bar comes and goes, synchronously, and at some sizes never stops (``widgets/settling_scroll_area``).
    from widgets.settling_scroll_area import SettlingScrollArea
    _sidebar_scroll = SettlingScrollArea(sidebar)
    _sidebar_scroll.setWidgetResizable(True)
    _sidebar_scroll.setFrameShape(QFrame.NoFrame)
    _sidebar_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    _sidebar_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
    _sidebar_content = QWidget()
    sidebar_layout = QVBoxLayout(_sidebar_content)
    sidebar_layout.setContentsMargins(0, 0, 0, 0)
    sidebar_layout.setSpacing(0)
    _sidebar_scroll.setWidget(_sidebar_content)
    _sidebar_outer = QVBoxLayout(sidebar)
    _sidebar_outer.setContentsMargins(0, 0, 0, 0)
    _sidebar_outer.setSpacing(0)
    _sidebar_outer.addWidget(_sidebar_scroll)

    # Phase 10 (A1): vertical section nav above the per-section frames.
    # Replaces the horizontal QTabWidget tab bar in centre_view.py; the
    # QTabWidget itself stays as page host (tab bar hidden) so existing
    # callers using tabText / setCurrentIndex / currentChanged still work.
    from widgets.rail_nav import RailNav as _RailNav

    # Mode-seg moved to the titlebar (the dataset chip slot — redundant
    # with the OS window title). The sidebar no longer hosts a mode
    # toggle; section nav starts immediately below the rail's top edge.
    win._section_nav = _RailNav(sidebar)
    win._section_nav_keys = []
    # The rail head is the dataset control, not a "SECTION" caption. The rail's
    # items are self-evidently sections; what the window had nowhere was a
    # durable statement of *which dataset* is loaded — the folder name lived in
    # a hidden label and on the OS window title. This names it, and carries the
    # Open action that used to sit alone at the far end of the topbar.
    win._dataset_btn = _dataset_button(win, sidebar)
    sidebar_layout.addWidget(win._dataset_btn)
    sidebar_layout.addWidget(win._section_nav)

    # One place for the well picker, above every section that offers one. The
    # three pickers (main / Segmentation / Image Table) are mounted here rather
    # than into their own sections, so a picker's position on the rail no
    # longer depends on whose section it is — see
    # ``core/rail_plate.py`` for what that fixes. Stretch 0: the slot is sized
    # by the plate, and the sections below keep the rail's slack as before.
    from review.core.rail_plate import SLOT_KEY, build_rail_plate_slot
    win._sidebar_plate_slot = win._ctx.widgets.register(
        SLOT_KEY, build_rail_plate_slot(sidebar))
    sidebar_layout.addWidget(win._sidebar_plate_slot, 0)

    # The per-page frames, one per ``RailSection`` the present pages declare
    # (``FeatureRegistry.rail_sections``): the main frame first, then each
    # feature's own in declaration order. The tab switch hides them from the
    # same list and shows the ones the pages on screen declare, so a frame
    # exists only because a page declares it and a profile that drops the page
    # drops its frame. Each registers under its key, which also stamps
    # ``win.<key>`` for the readers that still reach it there. Statistics is
    # deliberately absent: its comparison-group editor is part of the page, so
    # the tab contributes no section and no well picker here.
    for _sec in win._ctx.features.rail_sections():
        _frame = win._ctx.widgets.register(_sec.key, QWidget())
        # Inset as the rail's rows are (window style W1): a frame's cards and lists sit inside the rail, not
        # against its edges.
        QVBoxLayout(_frame).setContentsMargins(theme.Spacing.sm, 0, theme.Spacing.sm, 0)
        sidebar_layout.addWidget(_frame, _sec.stretch)
        _frame.hide()
    win._ctx.widgets.get("_sidebar_main_frame").setVisible(True)
    # Somewhere for the surplus height to go when no per-page frame is showing.
    # The scroll area above is ``setWidgetResizable(True)``, so this column is
    # always stretched to the viewport; every frame in it is hidden on each page
    # change and the tab switch re-shows the active page's, but Home deliberately shows
    # none. Stretch **0**, not 1: a factor of 1 would compete with
    # ``_sidebar_main_frame``'s own stretch and halve the rail plate on every
    # other page. Measured — the main frame stays 527px on Plotting with and
    # without this line, and the nav stops spreading on Home.
    sidebar_layout.addStretch(0)

    win._h_pane.addWidget(sidebar)
    win._sidebar_root = sidebar  # so mode toggles can hide/show the whole rail
    win._sidebar_collapsed = False  # user-driven collapse state (Ctrl+B / rail btn)
    _build_rail_toggle(win)
    # The toggle is positioned by hand over the splitter, so it has to be
    # re-parked whenever the window resizes. A filter rather than a
    # ``resizeEvent`` override: ``win`` is the app's own QWidget subclass and
    # this module builds into it rather than subclassing it.
    win._rail_toggle_filter = _RailTogglePlacement(win)
    win.installEventFilter(win._rail_toggle_filter)
    build_sidebar(win, win._sidebar_main_frame)
    # An empty plot's hint names where the plate is, which phone layout moves.
    from review.core.empty_state_phone import follow_phone_layout
    follow_phone_layout(win)

    # Centre stack — wraps the existing plots widget so allwell can
    # mount the Analyze pane as a peer page. The mode-seg in the sidebar
    # (built below) drives the stack, keeping the sidebar visible in
    # both modes (mockup parity: mode-seg sits at the top of the left
    # rail and the user can always switch back from Analyze).
    # Its least size is the current pane's: a plain stack's is its largest pane's, so a tall Review page held
    # Analyze and Datasets to its height (``widgets.page_stack.LeastOfCurrentPageStack``).
    from widgets.page_stack import LeastOfCurrentPageStack
    win._central_pane_stack = LeastOfCurrentPageStack()
    win._central_pane_stack.setObjectName("ShellPage")
    centre = QWidget()
    centre_layout = QVBoxLayout(centre)
    centre_layout.setContentsMargins(0, 0, 0, 0)
    centre_layout.setSpacing(0)
    centre_layout.addWidget(tabs_host)
    win._central_pane_stack.addWidget(centre)
    win._central_pane_stack.currentChanged.connect(win._on_central_pane_changed)
    win._h_pane.addWidget(win._central_pane_stack)
    win._h_pane.setStretchFactor(0, 0)
    win._h_pane.setStretchFactor(1, 3)
    win._h_pane.setChildrenCollapsible(False)
    win._h_pane.setSizes([340, 1200])
    win._build_centre(centre)

    # ── Split View ────────────────────────────────────────────────────────
    # Self-contained feature: this single call wires up the side-by-side
    # double-pane view (toggle button + dropdown + reparenting). Comment it out
    # to remove the feature entirely — the win falls back to single-tab with no
    # other changes needed.
    from review.core.split_view import install_split_view
    install_split_view(win._ctx)

    # Phase 11 (A6 / B23): Properties rail as an OVERLAY on the centre
    # column. The rail floats over the right edge of the centre pane;
    # it does NOT push the canvas smaller (mockup parity) and it does
    # NOT extend across the sidebar (user reported it was spanning the
    # whole window). Mounted here — inside ReviewApp — so toggling
    # Properties rail retired — figure styling now lives in the
    # per-plot Export Style sidebar (opened from each plot card's
    # sliders IconButton). Nothing to install here.

    # Status + log — packed last so it sits below the splitter.
    build_bottom(win)
