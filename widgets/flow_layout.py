"""FlowLayout — a QLayout that reflows its children onto multiple lines.

A left-to-right layout that packs widgets like words in a paragraph: when the
next widget would overflow the available width it wraps to a new line instead
of clipping off the right edge. This is the standard Qt "Flow Layout" example
adapted to PySide6.

Use it for control rows (toolbars) that carry more widgets than fit at a narrow
width — e.g. the plotting / image-review "TabCtrl" rows, which are clipped when
Split View halves the pane width. Swapping a ``QHBoxLayout`` for a ``FlowLayout``
keeps every control reachable (the row grows taller instead of hiding widgets).

No All-Well coupling — a plain reusable widget (belongs in ``widgets/``).
"""

from __future__ import annotations

# Names used only in annotations. Under ``from __future__ import
# annotations`` these are never evaluated, so importing them for real would
# add startup cost and, for several of these, an import cycle.
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from PySide6.QtWidgets import QLayoutItem

from PySide6.QtCore import QEvent, QMargins, QObject, QPoint, QRect, QSize, Qt
from ui import theme
from PySide6.QtWidgets import (
    QHBoxLayout, QLabel, QLayout, QSizePolicy, QStyle, QWidget,
)


class _FlowHeightSync(QObject):
    """Keeps a FlowLayout host's ``minimumHeight`` equal to the height its rows
    actually need at the current width.

    A ``FlowLayout`` reports ``heightForWidth`` so a box layout can grow the row
    when it wraps — but that only works if the enclosing context *applies* it.
    Nested inside a ``QStackedWidget`` page (as every centre tab is), some
    platforms size the row from its one-line ``minimumSize`` instead, so a
    wrapped second line has no reserved height and is clipped behind the widget
    below (the reported "row of buttons hidden by the output panel"). Pinning the
    minimum height on every resize makes the row keep its wrapped content
    regardless of whether the parent honours ``heightForWidth``.
    """

    def eventFilter(self, obj, event) -> bool:  # Qt naming
        if isinstance(event, QEvent) and event.type() in (
            QEvent.Resize, QEvent.LayoutRequest,
        ):
            lay = obj.layout()
            if lay is not None and lay.hasHeightForWidth():
                need = lay.heightForWidth(obj.width())
                if need > 0 and obj.minimumHeight() != need:
                    obj.setMinimumHeight(need)
        return False


class _FlowItemVisibility(QObject):
    """Invalidates a :class:`FlowLayout` when one of its widgets is shown or hidden.

    ``FlowLayout._do_layout`` skips hidden widgets, so *which widgets are
    visible* is an input to the layout in a way it is not for a box layout —
    hiding an item does not merely blank a slot, it changes where every later
    item lands and whether the row wraps at all. Qt does not reliably deliver a
    layout request for that: a call site that hides one widget and shows another
    (a per-mode control row swapping its option group) leaves the layout holding
    positions computed for the previous visible set, and the newly-shown widget
    is placed on top of whatever was laid out without it.

    Watching Show / Hide on every managed widget and invalidating makes the
    layout recompute on the next pass, which is what a box layout gets for free.
    """

    def __init__(self, layout: QLayout) -> None:
        # The layout is the parent, and the parent is also how the layout is
        # found again in ``eventFilter`` — deliberately, rather than stashing it
        # on ``self``. The watcher outlives its Python wrapper: the C++ object
        # belongs to the layout, which belongs to the host widget, so once the
        # FlowLayout's own wrapper is collected PySide builds a *fresh* wrapper
        # for the watcher on the next event. That new instance never ran
        # ``__init__``, so any attribute set here would be gone and every
        # show/hide would raise inside the event loop.
        super().__init__(layout)

    def eventFilter(self, obj, event) -> bool:  # Qt naming
        if isinstance(event, QEvent) and event.type() in (
            QEvent.Show, QEvent.Hide, QEvent.ShowToParent, QEvent.HideToParent,
        ):
            layout = self.parent()
            if isinstance(layout, QLayout):
                layout.invalidate()
        return False


def sync_flow_height(widget: QWidget) -> None:
    """Make *widget* (a host of a :class:`FlowLayout`) always reserve the height
    its wrapped rows need. See :class:`_FlowHeightSync` for why the layout's own
    ``heightForWidth`` isn't enough inside a stacked page."""
    watcher = _FlowHeightSync(widget)
    widget.installEventFilter(watcher)
    widget._flow_height_sync = watcher  # keep a reference alive


def flow_group(parent: QWidget | None, *items, spacing: int = 4) -> QWidget:
    """Bundle a label and its control(s) into one un-splittable widget.

    A ``FlowLayout`` wraps per *item*, and a label added as its own item can wrap
    away from the widget it names ("Layout:" landing on a different line than its
    combo). Grouping the label + control(s) into a single container widget — added
    to the FlowLayout as ONE item — keeps them together: the whole group is placed
    or wrapped atomically.

    Each positional *item* is either a ``str`` (wrapped in a ``QLabel``) or an
    existing ``QWidget`` (used as-is; it is reparented into the group — safe for a
    widget already stored in a registry, which keeps its own reference). Build and
    register the control first, then pass it here.

    Note: the FlowLayout sees only the container, so its wrap/visibility logic keys
    off the group, not the inner widgets — hide the group container, not an inner
    control, if a call site needs to hide one.
    """
    box = QWidget(parent)
    hl = QHBoxLayout(box)
    hl.setContentsMargins(0, 0, 0, 0)
    hl.setSpacing(spacing)
    for it in items:
        hl.addWidget(QLabel(it, box) if isinstance(it, str) else it)
    return box


#: The property that marks a widget as a line break (:func:`flow_break`).
FLOW_BREAK = "flowBreak"


def flow_break(parent: QWidget | None) -> QWidget:
    """A line break for a :class:`FlowLayout`: while shown, the items after it start a new line, so a row of related
    controls can be kept apart from the next row whatever the width. It takes no room of its own, a break at the start
    of a line (or two in a row) adds no empty line, and hidden it is skipped like any hidden item — so a page can keep
    rows apart on one view and let the same controls flow together on another."""
    brk = QWidget(parent)
    brk.setProperty(FLOW_BREAK, True)
    brk.setFixedSize(0, 0)
    return brk


# Control-row spacing. Fixed values, deliberately not derived from the style.
#
# The default used to be -1, "derive from the style", as in the Qt example. That
# asks ``QStyle::pixelMetric(PM_LayoutHorizontalSpacing)``, which Qt documents as
# returning -1 on styles that implement the size-class-aware
# ``QStyle::layoutSpacing()`` instead. Measured, the two styles are exact
# opposites — QMacStyle answers ``layoutSpacing`` and returns -1 from
# ``pixelMetric``; Fusion does the reverse::
#
#     QMacStyle   pixelMetric = -1     layoutSpacing = 14
#     Fusion      pixelMetric =  6     layoutSpacing = -1
#
# ``_do_layout`` clamps with ``max(0, …)``, so on macOS every row that relied on
# the default packed its controls edge to edge, while Fusion (Linux, and
# therefore CI) answered 6 and looked fine.
#
# 14 is not on the ``theme.Spacing`` scale (4 / 8 / 12 / 16) and is not meant to
# be: it is the number QMacStyle reports for a button row, adopted for every
# platform because it is the one measured against a real control row rather than
# chosen. Don't "correct" it onto the token scale. The vertical default stays on
# the scale — wrapped rows want to sit closer than side-by-side controls, and 4
# is what every explicit call site used before this became the default.
_DEFAULT_H_SPACING = 14
_DEFAULT_V_SPACING = theme.Spacing.xs   # 4


class FlowLayout(QLayout):
    """Left-to-right layout that wraps to the next line on overflow.

    ``h_spacing`` / ``v_spacing`` default to the app's control-row spacing. Pass
    explicit pixel values for a tighter or looser grid, or ``-1`` to derive them
    from the style (see :meth:`_smart_spacing` — only do that if a platform-native
    metric is genuinely what you want).
    """

    def __init__(self, parent: QWidget | None = None,
                 margin: int = 0,
                 h_spacing: int = _DEFAULT_H_SPACING,
                 v_spacing: int = _DEFAULT_V_SPACING) -> None:
        super().__init__(parent)
        self._items: list = []
        self._h_space = h_spacing
        self._v_space = v_spacing
        # Watches every managed widget for show/hide; see _FlowItemVisibility
        # for why the visible set has to invalidate this layout explicitly.
        self._vis_watcher = _FlowItemVisibility(self)
        #: Items share a line's bottom edge instead of its centre (:meth:`setAlignBottom`).
        self._align_bottom = False
        self.setContentsMargins(QMargins(margin, margin, margin, margin))

    def setAlignBottom(self, bottom: bool) -> None:  # noqa: N802 — Qt naming
        """Put every item of a line on the line's bottom edge rather than its centre: for a row whose items carry
        a label *above* their control (a control band), so the controls share one baseline whether or not an item
        has a label."""
        self._align_bottom = bool(bottom)
        self.invalidate()

    # ── item bookkeeping ────────────────────────────────────────────────────
    def __del__(self) -> None:  # pragma: no cover - defensive cleanup
        while self._items:
            self._items.pop()

    def addItem(self, item) -> None:  # Qt override
        self._items.append(item)
        # Every path in — addWidget, insertWidget, addLayout, addSpacing —
        # funnels through here, so this is the one place to hook the watcher.
        widget = item.widget()
        if widget is not None:
            widget.installEventFilter(self._vis_watcher)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int) -> QLayoutItem | None:
        if 0 <= index < len(self._items):
            return self._items[index]
        return None

    def move_to_end(self, widget: QWidget) -> bool:
        """Move *widget*'s item to the end of the flow, keeping the item alive.

        The ``removeWidget`` + ``addWidget`` round trip a caller would reach for
        first does not work here: ``takeAt`` hands the item back and Qt then
        deletes the ``QWidgetItem``, so the re-add operates on a dead object.
        Reordering the internal list moves the item without ever detaching it.

        Used for scope controls a band pins to the end of the row (see
        ``ControlBand.add_scope(..., trailing=True)``) so their position does
        not depend on the order a tab happens to build its controls in.
        """
        for i, item in enumerate(self._items):
            if item.widget() is widget:
                if i == len(self._items) - 1:
                    return True                          # already last: no relayout
                self._items.append(self._items.pop(i))
                self.invalidate()
                return True
        return False

    def move_before(self, widget: QWidget, before: QWidget) -> bool:
        """Move *widget*'s item to just before *before*'s, keeping it alive (as :meth:`move_to_end`); ``False``
        when either is not in the flow."""
        items = [item.widget() for item in self._items]
        if widget not in items or before not in items or widget is before:
            return False
        if items.index(widget) == items.index(before) - 1:
            return True                                  # already there: no relayout
        moved = self._items.pop(items.index(widget))
        index = [item.widget() for item in self._items].index(before)
        self._items.insert(index, moved)
        self.invalidate()
        return True

    def takeAt(self, index: int) -> QLayoutItem | None:
        if 0 <= index < len(self._items):
            item = self._items.pop(index)
            widget = item.widget()
            if widget is not None:
                widget.removeEventFilter(self._vis_watcher)
            return item
        return None

    # ── QBoxLayout drop-in convenience ───────────────────────────────────────
    # These let a toolbar row swap ``QHBoxLayout`` → ``FlowLayout`` without
    # rewriting its call sites. A flow layout left-packs and wraps, so a stretch
    # spacer is meaningless (no-op); fixed spacing and nested layouts flow as
    # ordinary items.
    def addStretch(self, stretch: int = 0) -> None:
        return None

    def addSpacing(self, size: int) -> None:
        from PySide6.QtWidgets import QSizePolicy, QSpacerItem
        self.addItem(QSpacerItem(int(size), 0,
                                 QSizePolicy.Fixed, QSizePolicy.Minimum))

    def addLayout(self, layout, stretch: int = 0) -> None:
        self.addItem(layout)

    def addWidget(self, widget, *args) -> None:
        # Tolerate the QBoxLayout ``addWidget(w, stretch, alignment)`` signature —
        # flow layouts ignore stretch/alignment, but accepting the extra args lets
        # a toolbar swap in without editing every call site.
        super().addWidget(widget)

    def insertWidget(self, index: int, widget, *args) -> None:
        super().addWidget(widget)  # appended; move it to *index*
        if 0 <= index < len(self._items) - 1:
            self._items.insert(index, self._items.pop())

    def setSpacing(self, spacing: int) -> None:
        self._h_space = int(spacing)
        self._v_space = int(spacing)

    # ── spacing ─────────────────────────────────────────────────────────────
    def horizontalSpacing(self) -> int:
        if self._h_space >= 0:
            return self._h_space
        return self._smart_spacing(QSizePolicy.PushButton, horizontal=True)

    def verticalSpacing(self) -> int:
        if self._v_space >= 0:
            return self._v_space
        return self._smart_spacing(QSizePolicy.PushButton, horizontal=False)

    def _smart_spacing(self, ctrl_type, *, horizontal: bool) -> int:
        """Spacing derived from the platform style. Only reached when a caller
        passed ``-1`` explicitly.

        Two style APIs answer this and no style implements both: Fusion answers
        ``pixelMetric(PM_Layout*Spacing)`` and returns -1 from ``layoutSpacing``;
        QMacStyle does the reverse, because its spacing depends on the control's
        size class. Ask each in turn rather than trusting either, or a whole
        platform ends up with no spacing at all.
        """
        parent = self.parent()
        if parent is None:
            return -1
        if not parent.isWidgetType():
            return parent.spacing()
        style = parent.style()
        # PySide6 exposes PixelMetric as a scoped enum on the QStyle class,
        # not as attributes on the style *instance* — ``style.PM_*`` raises
        # AttributeError.
        metric = (QStyle.PixelMetric.PM_LayoutHorizontalSpacing if horizontal
                  else QStyle.PixelMetric.PM_LayoutVerticalSpacing)
        space = style.pixelMetric(metric, None, parent)
        if space >= 0:
            return space
        orientation = Qt.Horizontal if horizontal else Qt.Vertical
        space = style.layoutSpacing(ctrl_type, ctrl_type, orientation, None, parent)
        if space >= 0:
            return space
        return _DEFAULT_H_SPACING if horizontal else _DEFAULT_V_SPACING

    # ── geometry ────────────────────────────────────────────────────────────
    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._do_layout(QRect(0, 0, width, 0), test_only=True)

    def setGeometry(self, rect: QRect) -> None:
        super().setGeometry(rect)
        self._do_layout(rect, test_only=False)

    def sizeHint(self) -> QSize:
        return self.minimumSize()

    def minimumSize(self) -> QSize:
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        margins = self.contentsMargins()
        size += QSize(margins.left() + margins.right(),
                      margins.top() + margins.bottom())
        return size

    def _do_layout(self, rect: QRect, *, test_only: bool) -> int:
        margins = self.contentsMargins()
        effective = rect.adjusted(margins.left(), margins.top(),
                                  -margins.right(), -margins.bottom())
        space_x = max(0, self.horizontalSpacing())
        space_y = max(0, self.verticalSpacing())

        x = effective.x()
        y = effective.y()
        line_height = 0
        # Buffer the current line's placements as (item, QRect) so the whole line
        # can be flushed *vertically centred* once its final height is known —
        # otherwise short controls (labels/checkboxes) top-align against tall
        # buttons and the row reads ragged.
        line: list = []
        broken = False                                   # a shown flow_break ended the line before the next item

        def _flush() -> None:
            if test_only:
                return
            for it, r in line:
                # Centre each item within the line's height, or sit it on the line's bottom edge.
                slack = line_height - r.height()
                cy = r.y() + (slack if self._align_bottom else slack // 2)
                it.setGeometry(QRect(QPoint(r.x(), cy), r.size()))

        for item in self._items:
            widget = item.widget()
            if widget is not None and not widget.isVisible():
                continue
            if widget is not None and widget.property(FLOW_BREAK):
                # The next item placed starts a new line. Deferred to that item, so a break with nothing shown
                # after it (the last item, or all after it hidden) adds no gap, and one on an empty line adds none.
                broken = broken or bool(line)
                continue
            # Never pack a widget into less than it needs (defends against a
            # widget whose sizeHint under-reports its painted width — the cause
            # of the Composite/Crop overlap).
            size = item.sizeHint().expandedTo(item.minimumSize())
            # An item that asks for more than a whole line is given the line, never less than its minimum: placed at its
            # preferred width it would run past the row's edge and be cut off there (a caption beside a pop-up that can
            # each give way, as the Tracking film's *Side views show* pair, in a phone's Controls sheet).
            if size.width() > effective.width():
                size.setWidth(max(item.minimumSize().width(), effective.width()))
                # A narrower item whose height depends on its width (word-wrapped text) needs that width's height, or
                # its last lines are cut off at the bottom of a line placed at its one-line height.
                if item.hasHeightForWidth():
                    size.setHeight(max(size.height(), item.heightForWidth(size.width())))
            next_x = x + size.width() + space_x
            if (broken or next_x - space_x > effective.right()) and line_height > 0:
                # Wrap: flush the finished line centred, then start a new one.
                _flush()
                line = []
                x = effective.x()
                y = y + line_height + space_y
                next_x = x + size.width() + space_x
                line_height = 0
            broken = False
            line.append((item, QRect(QPoint(x, y), size)))
            x = next_x
            line_height = max(line_height, size.height())
        _flush()
        return y + line_height - rect.y() + margins.bottom()
