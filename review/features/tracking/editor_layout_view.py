"""The editor's three-frame strip and the right-hand column, laid out so the pictures are the shape of the image (row U26).

A box layout cannot give a picture the shape of its image: a view stretches to the room it is given and the picture is
fitted inside it, which left a gutter of the canvas color either side of every frame. :class:`StripBox` places its four
children itself from :func:`strip_compute.strip_geometry`, which is worked out with no widget: the middle frame as large as the
height allows (else the width), the two neighbours beside it, all centred in the strip's height (rising only as far as the
legend needs), and the free column under the previous pane for the legend. The picture area of each pane is then the image's own shape, within the few pixels ``fitInView`` leaves free. The
header's layout control (key ``V``) switches the strip to three frames of one size and back; the choice is a preference,
``tracking/editor_equal_frames`` (``core.app_settings``), so the editor opens the way it was last left.

Captions come first: a long caption wraps, so the strip asks each pane how tall its caption is at the width the first pass gave
it, takes the tallest, and places the panes again so every picture starts on one line.

:class:`InspectorColumn` is the 280 px right-hand column the cell inspector is mounted in (:meth:`TrackEditor.inspector_slot`).
It is hidden while its slot is empty, so a window with no inspector shows no empty panel. The column draws nothing of its own:
the inspector in it takes the look of the app's right-hand dock (``editor_inspector_view``, row U35). It stays
``Metrics.cell_inspector_w`` wide rather than the docks' ``Metrics.dock_w``, because the wider column would take the middle frame
under the size the strip is held to on a 1440 x 900 screen (the numbers are beside the metric in ``ui.theme``).
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QSize, Qt, Signal
from PySide6.QtWidgets import QFrame, QLabel, QVBoxLayout, QWidget

from core import app_settings as settings
from review.features.tracking import strip_compute
from ui import metrics, theme

STRIP_NAME = "TrackEditorStrip"
LEGEND_PANEL_NAME = "TrackEditorLegendPanel"
INSPECTOR_COLUMN_NAME = "TrackEditorInspectorColumn"
INSPECTOR_SLOT_NAME = "TrackEditorInspectorSlot"
#: The preference that keeps the strip's layout: ``True`` for three frames of one size.
EQUAL_FRAMES_KEY = "tracking/editor_equal_frames"


def equal_frames_chosen() -> bool:
    """Whether the strip was last left with its three frames one size (the default is the middle frame large)."""
    return str(settings.app_settings().value(EQUAL_FRAMES_KEY, False)).lower() in ("true", "1")


def set_equal_frames_chosen(on: bool) -> None:
    settings.app_settings().setValue(EQUAL_FRAMES_KEY, bool(on))


class MiddleFrame(QWidget):
    """The frame being edited: its caption over the canvas."""

    def __init__(self, caption: QLabel, canvas: QWidget, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.caption, self.canvas = caption, canvas
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(theme.Spacing.xs)
        caption.setParent(self)
        canvas.setParent(self)
        caption.setWordWrap(True)
        lay.addWidget(caption)
        lay.addWidget(canvas, 1)

    def caption_height_for(self, width: int) -> int:
        return self.caption.heightForWidth(width)

    def set_caption_height(self, height: int) -> None:
        self.caption.setFixedHeight(height)


class LegendPanel(QWidget):
    """The legend and the line that reads the cell under the pointer, in the free column under the previous pane. Built so it
    can be taken out of the strip and mounted elsewhere (the inspector's summary), which is why it holds both."""

    def __init__(self, legend: QWidget, readout: QLabel, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName(LEGEND_PANEL_NAME)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(theme.Spacing.sm)
        legend.setParent(self)
        readout.setParent(self)
        lay.addWidget(legend)
        lay.addWidget(readout)
        lay.addStretch(1)


class StripBox(QWidget):
    """previous | current | next and the legend column, placed from ``strip_compute.strip_geometry`` (see the module docstring)."""

    laidOut = Signal()

    def __init__(self, previous, current, following, legend, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName(STRIP_NAME)
        self._parts = (previous, current, following)
        self._legend = legend
        for part in (*self._parts, legend):
            part.setParent(self)
        self._aspect = 1.0
        self._extra = 0
        self._equal = False
        self._placing = False

    def set_equal(self, on: bool) -> None:
        """Lay the three frames out one size (``True``) or the middle frame large (``False``)."""
        if bool(on) != self._equal:
            self._equal = bool(on)
            self._place()

    def is_equal(self) -> bool:
        return self._equal

    def set_aspect(self, aspect: float) -> None:
        """The image's width over its height (``1.0`` with no image): the pictures take this shape."""
        aspect = aspect if aspect > 0 else 1.0
        if abs(aspect - self._aspect) > 1e-6:
            self._aspect = aspect
            self._place()

    def aspect(self) -> float:
        return self._aspect

    def relayout(self) -> None:
        """A caption changed (its words may take another line): place the pictures again."""
        self._place()

    def caption_extra(self) -> int:
        """The height above each picture (caption and the space under it)."""
        return self._extra

    def sizeHint(self) -> QSize:  # noqa: N802 — Qt naming
        return QSize(metrics.chars_width(self, 90), metrics.chars_width(self, 40))

    def minimumSizeHint(self) -> QSize:  # noqa: N802 — Qt naming
        return QSize(metrics.chars_width(self, 40), metrics.chars_width(self, 20))

    def resizeEvent(self, event) -> None:  # noqa: N802 — Qt naming
        super().resizeEvent(event)
        self._place()

    def _place(self) -> None:
        if self._placing or self.width() <= 0 or self.height() <= 0:
            return
        self._placing = True
        try:
            gap, line = theme.Spacing.sm, self.fontMetrics().lineSpacing()
            layout = strip_compute.strip_geometry(self.width(), self.height(), self._aspect, line + theme.Spacing.xs, gap,
                                                  self._equal)
            rects = (layout.previous, layout.current, layout.following)
            tallest = max([line, *(part.caption_height_for(rect[2]) for part, rect in zip(self._parts, rects))])
            self._extra = tallest + theme.Spacing.xs
            legend_w = layout.previous[2]
            legend_h = (self._legend.heightForWidth(legend_w) if self._legend.hasHeightForWidth()
                        else self._legend.sizeHint().height())
            layout = strip_compute.strip_geometry(self.width(), self.height(), self._aspect, self._extra, gap, self._equal,
                                                  max(legend_h, 0))
            for part, rect in zip(self._parts, (layout.previous, layout.current, layout.following)):
                part.set_caption_height(tallest)
                part.setGeometry(*rect)
            self._legend.setGeometry(*layout.legend)
            self._legend.setVisible(layout.legend[3] > self.fontMetrics().height() and layout.legend[2] > 0)
        finally:
            self._placing = False
        self.laidOut.emit()


class _Slot(QWidget):
    """Where the inspector is added: its layout takes any widget. Tells the column when it gains or loses one."""

    changed = Signal()

    def childEvent(self, event) -> None:  # noqa: N802 — Qt naming
        super().childEvent(event)
        if event.type() in (QEvent.ChildAdded, QEvent.ChildRemoved):
            self.changed.emit()


class InspectorColumn(QFrame):
    """The right-hand column: a slot a cell inspector is added to, shown when it holds something and the header toggle is on."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName(INSPECTOR_COLUMN_NAME)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.slot = _Slot(self)
        self.slot.setObjectName(INSPECTOR_SLOT_NAME)
        slot_lay = QVBoxLayout(self.slot)
        slot_lay.setContentsMargins(0, 0, 0, 0)
        slot_lay.setSpacing(theme.Spacing.sm)
        lay.addWidget(self.slot)
        self._wanted = True
        self.slot.changed.connect(self.refresh)
        self.refresh()

    def has_content(self) -> bool:
        return bool(self.slot.findChildren(QWidget, options=Qt.FindDirectChildrenOnly))

    def wanted(self) -> bool:
        return self._wanted

    def set_wanted(self, wanted: bool) -> None:
        """The header toggle: show the column (when it holds something) or hide it."""
        self._wanted = bool(wanted)
        self.refresh()

    def refresh(self) -> None:
        self.setVisible(self._wanted and self.has_content())
