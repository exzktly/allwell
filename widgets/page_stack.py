"""`NamedPageStack` — a `QStackedWidget` addressed by page name rather than index.

Every pane of this application is a stack of named pages: Review's centre area,
the Datasets tool pages, Analyze's own panels. Addressing them by index means
every insertion renumbers every caller, so this stack keeps a name per page and
exposes `addPage` / `setCurrentByName` / `currentName` / `pageNames` / `nameOf`,
plus detach and reattach for the split view.

It lives in `widgets/` because it knows nothing about All-Well: it takes widgets
and strings and returns widgets and strings. It sat inside the Review pane's
`centre_view` — a 846-line module that imports fifteen of Review's own modules —
while Datasets imported it across a package boundary, which made a general
widget look like one pane's internal and dragged a reader through that module to
find it.
"""
from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QEvent, QSize, Signal
from PySide6.QtWidgets import QSizePolicy, QStackedWidget, QTabWidget, QWidget


def least_size(page: QWidget) -> QSize:
    """The least size a layout gives *page*: its explicit minimum where set, else its minimum size hint (none along
    an axis whose policy is ``Ignored``), capped by its maximum — what Qt's own layouts use."""
    hint, floor, cap = page.minimumSizeHint(), page.minimumSize(), page.maximumSize()
    pol = page.sizePolicy()
    w = floor.width() or (0 if pol.horizontalPolicy() == QSizePolicy.Ignored else hint.width())
    h = floor.height() or (0 if pol.verticalPolicy() == QSizePolicy.Ignored else hint.height())
    return QSize(max(0, min(w, cap.width())), max(0, min(h, cap.height())))


class LeastOfCurrentPageStack(QStackedWidget):
    """A ``QStackedWidget`` whose least size is its current page's, not its largest page's.

    A plain stack asks for the largest minimum among all its pages, shown or not, so one page with a tall floor —
    Spatial's plot card, pinned to two plot rows — held every other page, and the window above them, to that
    height. On a screen shorter than it (a 1280 × 720 tablet) every page was then laid out under its least size,
    its rows drawn over one another, until the app was restarted. The preferred
    size stays the plain stack's, so a page change does not resize anything that has room."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        super().currentChanged.connect(lambda _i: self.updateGeometry())

    def minimumSizeHint(self) -> QSize:  # Qt naming
        page = self.currentWidget()
        if page is None:
            return QSize(0, 0)
        m = self.contentsMargins()
        least = least_size(page)
        return QSize(least.width() + m.left() + m.right(), least.height() + m.top() + m.bottom())


class LeastOfCurrentPageTabs(QTabWidget):
    """A ``QTabWidget`` whose least size is its current page's, not its largest page's.

    A tab widget lays its pages in a stack of its own, which asks for the largest minimum among them, shown or not, as
    :class:`LeastOfCurrentPageStack` does not. Once the Image Browser's Segmentation page was built (533 px of least
    width), the Image Table page, which needs 107, held a 432 px phone held upright to 537 px, and the window was laid
    out under it. The tab widget's own share — its bar, its frame — is kept: the
    stack's least size is taken out of Qt's answer and the current page's put in its place."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.currentChanged.connect(lambda _i: self.updateGeometry())

    def minimumSizeHint(self) -> QSize:  # Qt naming
        whole = super().minimumSizeHint()
        stack = self.findChild(QStackedWidget, "qt_tabwidget_stackedwidget")
        page = self.currentWidget()
        if stack is None:
            return whole
        held = stack.minimumSizeHint()
        own = least_size(page) if page is not None else QSize(0, 0)
        return QSize(max(0, whole.width() - max(0, held.width()) + own.width()),
                     max(0, whole.height() - max(0, held.height()) + own.height()))


class NamedPageStack(LeastOfCurrentPageStack):
    """``QStackedWidget`` with name-keyed page lookup.

    Phase 15 replacement for the legacy ``_notebook`` / ``_plotting_notebook``
    ``QTabWidget``s. Exposes the v2 name-based API
    (``addPage`` / ``setCurrentByName`` / ``currentName`` / ``pageNames`` /
    ``nameOf``).
    """

    currentNameChanged = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        # ``_names`` is rebuilt to track the live stack order; ``_by_name`` holds
        # only currently-attached pages; ``_page_order`` is the canonical add
        # order (kept across detach/reattach so Split View can restore it).
        self._names: list[str] = []
        self._by_name: dict[str, QWidget] = {}
        self._page_order: list[str] = []
        #: Asked first by :meth:`setCurrentByName` when set: ``fn(name) -> bool``, ``True`` when it has shown the page
        #: itself. Split View answers for a page it has taken out of the stack.
        self.show_page_hook: Callable[[str], bool] | None = None
        super().currentChanged.connect(self._emit_name)

    def _rebuild_names(self) -> None:
        """Resync ``_names`` to the live stack order (after add/detach/reattach)."""
        names = []
        for i in range(self.count()):
            w = self.widget(i)
            names.append(next((n for n, wid in self._by_name.items() if wid is w), ""))
        self._names = names

    def addPage(self, name: str, widget: QWidget) -> int:
        idx = self.addWidget(widget)
        self._by_name[name] = widget
        if name not in self._page_order:
            self._page_order.append(name)
        self._rebuild_names()
        return idx

    def detachPage(self, name: str) -> QWidget | None:
        """Remove a page from the stack and return its widget (kept alive).

        Used by Split View to move a page into the side-by-side splitter. The
        canonical add order is preserved in ``_page_order`` so ``reattachPage``
        can restore the original position.
        """
        w = self._by_name.pop(name, None)
        if w is None:
            return None
        self.removeWidget(w)
        w.setParent(None)
        self._rebuild_names()
        return w

    def reattachPage(self, name: str, widget: QWidget) -> None:
        """Re-insert a previously detached page at its original relative slot."""
        insert_at = 0
        for nm in self._page_order:
            if nm == name:
                break
            if nm in self._by_name:
                insert_at += 1
        self.insertWidget(insert_at, widget)
        self._by_name[name] = widget
        if name not in self._page_order:
            self._page_order.append(name)
        self._rebuild_names()

    def setCurrentByName(self, name: str) -> bool:
        hook = self.show_page_hook
        if hook is not None and hook(name):
            return True
        w = self._by_name.get(name)
        if w is None:
            return False
        self.setCurrentWidget(w)
        return True

    def currentName(self) -> str:
        idx = self.currentIndex()
        if 0 <= idx < len(self._names):
            return self._names[idx]
        return ""

    def pageNames(self) -> list[str]:
        return list(self._names)

    def nameOf(self, w: QWidget) -> str | None:
        idx = self.indexOf(w)
        if 0 <= idx < len(self._names):
            return self._names[idx]
        return None

    def _emit_name(self, idx: int) -> None:
        if 0 <= idx < len(self._names):
            self.currentNameChanged.emit(self._names[idx])


class CurrentPageStack(NamedPageStack):
    """A :class:`NamedPageStack` that is exactly as tall as its current page.

    A ``QStackedWidget`` is as tall as its tallest page, which is right for tab
    bodies and wrong for a block of form rows that changes with a choice above
    it: the short pages sit in the tall page's height with the spare space
    spread between their rows. Setting the hidden pages' size policy to Ignored
    is not enough, because ``QStackedLayout``'s height-for-width answer is the
    maximum over every page whatever its policy — so a page holding a
    word-wrapped label still reserved the tallest page's height. Every size
    question is answered by the current page alone instead, and the maximum
    height is held to the current page's: a parent layout asks the stack's
    *layout* for its height-for-width, not the stack, so the overrides below
    alone do not reach it, while the maximum bounds whatever it is told.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.currentChanged.connect(lambda _i: self._fit_to_current())

    def event(self, event) -> bool:  # Qt naming
        # A page whose own rows appear or disappear changes height without the
        # current page changing; its size change re-lays this stack, which
        # arrives here as a LayoutRequest. Overriding the stack's own event
        # rather than filtering each page's: a Python filter on a child is
        # called while the tree is being destroyed, and crashed the process.
        if event.type() == QEvent.LayoutRequest:
            self._fit_to_current()
        return super().event(event)

    def _fit_to_current(self) -> None:
        page = self.currentWidget()
        if page is None:
            self.setMaximumHeight(0)
        elif page.hasHeightForWidth() and self.width() > 0:
            self.setMaximumHeight(page.heightForWidth(self.width()))
        else:
            self.setMaximumHeight(page.sizeHint().height())
        self.updateGeometry()

    def resizeEvent(self, event) -> None:  # Qt naming
        super().resizeEvent(event)
        if event.size().width() != event.oldSize().width():
            self._fit_to_current()

    def sizeHint(self) -> QSize:  # Qt naming
        page = self.currentWidget()
        return page.sizeHint() if page is not None else QSize(0, 0)

    def minimumSizeHint(self) -> QSize:  # Qt naming
        page = self.currentWidget()
        return page.minimumSizeHint() if page is not None else QSize(0, 0)

    def hasHeightForWidth(self) -> bool:  # Qt naming
        page = self.currentWidget()
        return page is not None and page.hasHeightForWidth()

    def heightForWidth(self, width: int) -> int:  # Qt naming
        page = self.currentWidget()
        return page.heightForWidth(width) if page is not None else 0
