"""The editor's legend of the outline colors (row U24): :func:`editor_legend_compute.legend_entries` drawn as swatches and words.

One widget, built once and re-filled by :meth:`EditorLegend.set_mode` when the outlines change between link state and track or
the peek key goes down or up. It is a self-contained piece with no knowledge of where it sits, so the editor can mount it
beside the strip now and the inspector can take it over later (:meth:`TrackEditor.legend_panel`).
"""

from __future__ import annotations

from PySide6.QtGui import QColor, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QHBoxLayout, QLabel, QWidget

from review.features.tracking import editor_legend_compute as lc
from review.features.tracking.viewer_view import LEGEND_NAME, link_ink
from ui import theme
from widgets.flow_layout import FlowLayout


def _swatch(ink: str, side: int) -> QPixmap:
    """A square outlined in *ink*, as a cell is, with nothing inside."""
    pm = QPixmap(side, side)
    pm.fill(QColor(theme.Colors.canvas))
    painter = QPainter(pm)
    painter.setPen(QPen(QColor(ink), 2))
    painter.drawRect(1, 1, side - 3, side - 3)
    painter.end()
    return pm


class EditorLegend(QWidget):
    """The key to the picture's colors, for the mode it is in."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName(LEGEND_NAME)
        self._flow = FlowLayout(self, 0, theme.Spacing.sm, theme.Spacing.xs)
        self._entries: tuple[lc.Entry, ...] = ()
        self.set_mode(False, False)

    def entries(self) -> tuple[lc.Entry, ...]:
        """The entries on show."""
        return self._entries

    def set_mode(self, by_track: bool, peeking: bool) -> None:
        wanted = lc.legend_entries(by_track, peeking)
        if wanted == self._entries:
            return
        self._entries = wanted
        while self._flow.count():
            item = self._flow.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        side = self.fontMetrics().height()
        for entry in wanted:
            row = QWidget(self)
            lay = QHBoxLayout(row)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.setSpacing(theme.Spacing.xs)
            for ink in self._inks(entry):
                swatch = QLabel(row)
                swatch.setPixmap(_swatch(ink, side))
                lay.addWidget(swatch)
            word = QLabel(entry.word, row)
            word.setProperty("textRole", "help")
            lay.addWidget(word)
            row.setToolTip(entry.meaning)
            self._flow.addWidget(row)

    @staticmethod
    def _inks(entry: lc.Entry) -> tuple[str, ...]:
        if entry.kind == lc.STATE:
            return (link_ink(entry.key),)
        if entry.kind == lc.TRACK:
            return tuple(theme.Colors.trace[1:4])          # a few of the palette: the color is the track's own
        return (theme.Colors.peek_outline,)
