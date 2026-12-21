"""The parts of the editor's one toolbar row and its two fold handles (rows U43, U44, U50, U51, U65).

:class:`ToolCluster` is one joined group of tools, built like the app's segmented switches (``widgets.segmented_control``): a
track in the card ink with a hairline edge at ``Radii.sm``, the tools inside it as :class:`ToolSegment` s side by side. The
editor has two, *Mask* (Draw, Redraw, Erase cell, Merge) and *Links* (Link, Cut, Remove from tracks, Swap parents). Unlike a
segmented switch a cluster may have no segment on (no tool armed), so its segments are plain checkable buttons and the
tools module (``editor_tools_view``) keeps one armed at a time, as it did with separate buttons.

:class:`ToolSegment` draws itself: its name in the label size, and its key letter inside its own right padding in the
number role's font and the disabled ink (U44), so the key reads as part of the button and not as a second, disabled
button beside it; on a disabled segment (the mask tools without the raw images) the letter takes the quieter
``border_strong``, so it dims with its button (U58, :func:`key_ink`). The editor builds no ``KbdHint``. An armed segment takes the selected look the app's switches use, the ``selected`` fill with an
``accent`` edge (U43), never a solid accent fill: the armed tool is announced by the notice over the middle frame and the cursor too, and a
full accent fill was the brightest object on the screen, brighter than the cells.

:class:`FoldHandle` is a thin strip on a panel's own edge that folds the panel and opens it again (U65): the inspector's on
its left edge, the lineage band's on its top edge. It draws a chevron pointing the way the panel will go, and stays on show
while the panel is folded, so the panel comes back from where it went.

:func:`fit_control` holds a control at ``Metrics.control_h``, the one control height of the editor (U51).
"""

from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPen
from PySide6.QtWidgets import QAbstractButton, QFrame, QHBoxLayout, QSizePolicy, QToolButton, QWidget

from ui import theme
from widgets import icons
from widgets.segmented_control import segment_text_color

CLUSTER_PREFIX = "TrackEditorCluster_"
#: The Qt property a cluster's title (its eyebrow, *MASK* / *LINKS*) carries, so the toolbar can find the titles and leave them
#: out when the row is too narrow for them (``editor_header_view``).
CLUSTER_TITLE = "clusterTitle"
SEGMENT_NAME = "TrackEditorToolSegment"
INSPECTOR_HANDLE_NAME = "TrackEditorInspectorHandle"
BAND_HANDLE_NAME = "TrackEditorBandHandle"

#: The tooltips of the two handles, by whether the panel is open.
INSPECTOR_HANDLE_TIPS = {True: "Fold the Cell details panel to the right.", False: "Open the Cell details panel."}
BAND_HANDLE_TIPS = {True: "Fold the lineages down, giving their height to the frames.", False: "Open the lineages."}


def fit_control(widget: QWidget) -> QWidget:
    """Hold *widget* at the editor's one control height (``Metrics.control_h``) and return it. The ``editorControl``
    property lets the application sheet drop the vertical padding a button would otherwise ask for beyond that height."""
    widget.setProperty("editorControl", True)
    widget.setFixedHeight(theme.Metrics.control_h)
    return widget


def fit_square(widget: QWidget) -> QWidget:
    """Hold a glyph button at the editor's one control height and as wide as it is high (the ``editorSquare`` property
    lets the application sheet drop its padding on every side) and return it."""
    widget.setProperty("editorSquare", True)
    fit_control(widget).setFixedWidth(theme.Metrics.control_h)
    return widget


#: A cluster's two edges, top and bottom, each holding a :func:`_frame_pad`.
_EDGES = 2
#: The gap between the segments of one cluster: half the tightest gutter, so they read as one joined control.
_SEGMENT_GAP = theme.Spacing.xs // 2


def _frame_pad() -> int:
    """The room between a cluster's edge and its segments: its hairline and the track's own padding."""
    return theme.Metrics.hairline + theme.Spacing.xs // 2


def _painter_fonts(base: QFont) -> tuple[QFont, QFont]:
    """A segment's two painter fonts, for text it paints itself in ``paintEvent`` (no label is built, so the text roles cannot
    reach it): its name in the label size at medium weight, and its key letter in the mono caption face."""
    name = QFont(base)
    name.setPixelSize(theme.Typography.small_size)
    name.setWeight(QFont.Medium)
    key = QFont(theme.Typography.family_mono)
    key.setStyleHint(QFont.Monospace)
    key.setPixelSize(theme.Typography.caption_size)
    return name, key


def key_ink(enabled: bool) -> str:
    """The ink a segment's key letter is drawn in: ``text_disabled`` beside an enabled name, and the quieter ``border_strong``
    on a disabled segment, so the letter dims with its button and never reads brighter than the disabled name beside it
    (row U58, which measured a key hint at 5.39 : 1 beside a 3.51 : 1 disabled label)."""
    return theme.Colors.text_disabled if enabled else theme.Colors.border_strong


class ToolSegment(QToolButton):
    """One tool of a :class:`ToolCluster`: checkable, its name and its key letter drawn inside it (module docstring)."""

    def __init__(self, text: str, key: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName(SEGMENT_NAME)
        self.setText(text)
        self.setAccessibleName(text)
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.TabFocus)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self._key = key
        self._key_shown = True
        self._font, self._key_font = _painter_fonts(self.font())
        self.setFixedHeight(theme.Metrics.control_h - _EDGES * _frame_pad())

    def key(self) -> str:
        return self._key

    def key_shown(self) -> bool:
        return self._key_shown

    def key_room(self) -> int:
        """The width the key letter adds to the segment: the letter and the padding before it."""
        return int(round(QFontMetricsF(self._key_font).horizontalAdvance(self._key))) + theme.Spacing.sm

    def key_saving(self) -> int:
        """How much narrower the segment is without its key letter: the letter's room, less what a style's minimum width
        (the app sheet's ``min-width`` on tool buttons) holds back anyway."""
        s = theme.Spacing
        bare = int(round(s.sm + QFontMetricsF(self._font).horizontalAdvance(self.text()) + s.sm)) + 1
        return max(0, bare + self.key_room() - max(bare, self.minimumWidth()))

    def set_key_shown(self, shown: bool) -> None:
        """Draw the key letter, or leave it to the tooltip on a window too narrow for it (the header's narrow steps)."""
        if shown != self._key_shown:
            self._key_shown = shown
            self.updateGeometry()
            self.update()

    def key_rect(self) -> QRectF:
        """Where the key letter is drawn: inside the segment's right padding."""
        width = QFontMetricsF(self._key_font).horizontalAdvance(self._key)
        right = self.width() - theme.Spacing.sm
        return QRectF(right - width, 0.0, width, float(self.height()))

    def text_rect(self) -> QRectF:
        width = QFontMetricsF(self._font).horizontalAdvance(self.text())
        return QRectF(float(theme.Spacing.sm), 0.0, width, float(self.height()))

    def sizeHint(self) -> QSize:  # noqa: N802 — Qt naming
        text = QFontMetricsF(self._font).horizontalAdvance(self.text())
        s = theme.Spacing
        key = self.key_room() if self._key_shown else 0
        return QSize(int(round(s.sm + text + s.sm)) + key + 1, theme.Metrics.control_h - 2 * _frame_pad())

    def minimumSizeHint(self) -> QSize:  # noqa: N802 — Qt naming
        return self.sizeHint()

    def paintEvent(self, _event) -> None:  # noqa: N802 — Qt naming
        c = theme.Colors
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        box = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        radius = float(theme.Radii.xs)
        enabled = self.isEnabled()
        fill = c.selected if self.isChecked() else (c.hover if enabled and self.underMouse() else None)
        edge = c.accent if (self.isChecked() or self.hasFocus()) else None
        if fill or edge:
            painter.setBrush(QColor(fill) if fill else Qt.NoBrush)
            painter.setPen(QPen(QColor(edge), 1.0) if edge else Qt.NoPen)
            painter.drawRoundedRect(box, radius, radius)
        painter.setFont(self._font)
        painter.setPen(QColor(segment_text_color(self)))
        painter.drawText(self.text_rect(), Qt.AlignVCenter | Qt.AlignLeft, self.text())
        if self._key_shown:
            painter.setFont(self._key_font)
            painter.setPen(QColor(key_ink(enabled)))
            painter.drawText(self.key_rect(), Qt.AlignVCenter | Qt.AlignRight, self._key)
        painter.end()


class ToolCluster(QFrame):
    """A joined group of :class:`ToolSegment` s on one track (module docstring), named ``TrackEditorCluster_<group>``."""

    def __init__(self, group: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName(CLUSTER_PREFIX + group)
        self.setAccessibleName(group)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self._lay = QHBoxLayout(self)
        pad = _frame_pad()
        self._lay.setContentsMargins(pad, pad, pad, pad)
        self._lay.setSpacing(_SEGMENT_GAP)
        self.setFixedHeight(theme.Metrics.control_h)
        self._segments: list[ToolSegment] = []

    def add(self, text: str, key: str) -> ToolSegment:
        segment = ToolSegment(text, key, self)
        self._lay.addWidget(segment)
        self._segments.append(segment)
        return segment

    def segments(self) -> list[ToolSegment]:
        return list(self._segments)

    def paintEvent(self, _event) -> None:  # noqa: N802 — Qt naming
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setBrush(QColor(theme.Colors.card))
        painter.setPen(QPen(QColor(theme.Colors.border_subtle), float(theme.Metrics.hairline)))
        radius = float(theme.Radii.sm)
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), radius, radius)
        painter.end()


class FoldHandle(QAbstractButton):
    """A thin strip on a panel's edge that folds it and opens it (module docstring). *edge* is ``"left"`` (a strip as tall
    as the panel, on its left edge, folding it to the right) or ``"top"`` (a strip as wide as the panel, on its top edge,
    folding it down). Checked means the panel is open; a click toggles, and :attr:`toggled` carries the new state."""

    def __init__(self, edge: str, tips: dict[bool, str], name: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        if edge not in ("left", "top"):
            raise ValueError(f"{edge!r} is not an edge; a handle is on a panel's left or top edge")
        self.setObjectName(name)
        self._edge = edge
        self._tips = dict(tips)
        self.setCheckable(True)
        self.setChecked(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.TabFocus)
        if edge == "left":
            self.setFixedWidth(theme.Spacing.sm)
            self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Expanding)
        else:
            self.setFixedHeight(theme.Spacing.sm)
            self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.toggled.connect(lambda _on: self._sync())
        self._sync()

    def edge(self) -> str:
        return self._edge

    def set_open(self, on: bool) -> None:
        """Show the panel's state (without emitting)."""
        blocked = self.blockSignals(True)
        self.setChecked(bool(on))
        self.blockSignals(blocked)
        self._sync()

    def is_open(self) -> bool:
        return self.isChecked()

    def glyph(self) -> str:
        """The chevron drawn: the way a press moves the panel."""
        if self._edge == "left":
            return "chevron-right" if self.isChecked() else "chevron-left"
        return "chevron-down" if self.isChecked() else "chevron-up"

    def glyph_rect(self) -> QRectF:
        side = float(theme.Spacing.sm)
        return QRectF((self.width() - side) / 2.0, (self.height() - side) / 2.0, side, side)

    def _sync(self) -> None:
        tip = self._tips[self.isChecked()]
        self.setToolTip(tip)
        self.setAccessibleName(tip)
        self.update()

    def sizeHint(self) -> QSize:  # noqa: N802 — Qt naming
        side = theme.Spacing.sm
        return QSize(side, side)

    def enterEvent(self, event) -> None:  # noqa: N802 — Qt naming
        super().enterEvent(event)
        self.update()

    def leaveEvent(self, event) -> None:  # noqa: N802 — Qt naming
        super().leaveEvent(event)
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802 — Qt naming
        c = theme.Colors
        painter = QPainter(self)
        hot = self.underMouse()
        if hot:
            painter.fillRect(self.rect(), QColor(c.hover))
        if self.hasFocus():
            painter.setPen(QPen(QColor(c.accent), 1.0))
            painter.drawRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5))
        rect = self.glyph_rect()
        dpr = self.devicePixelRatioF() or 1.0
        pixmap = icons.make_pixmap(self.glyph(), c.text_primary if hot else c.text_secondary, int(rect.width()), dpr)
        painter.drawPixmap(rect.topLeft(), pixmap)
        painter.end()
