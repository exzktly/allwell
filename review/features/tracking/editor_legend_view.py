"""The editor's key to its outline colors, drawn (rows U24 and U47): the swatches, and the one caption line shown while the cell
inspector is folded.

:func:`swatch` is what an entry looks like, a square outlined as the picture outlines what it keys (a cell in its state's
ink; the ghost of a lost cell dashed in the warning ink; the previous frame laid over this one in the peek ink); it is shared
with the inspector, whose *Cells by link state* rows carry one each, so the two keys draw an entry the same way. The inks are
read through the shared ``viewer_view.link_ink`` / ``LINK_INKS``, so a change to an ink reaches both keys and the picture at once.

:class:`EditorLegend` is the caption line: :func:`.editor_legend_compute.legend_entries` as swatches and words on one row in
the help role, the ink and size of the lineage band's key beside it. :meth:`EditorLegend.set_mode` re-fills it when the outline
colors, the peek or the ghosts change. It does not decide where it sits or when it shows: the editor shows it while the
inspector is folded, and places it beside the lineage band's key.
"""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSizePolicy, QWidget

from review.features.tracking import editor_legend_compute as lc
from review.features.tracking.viewer_view import LEGEND_NAME, link_ink
from ui import theme

#: The width of an entry's outline in a swatch, in device-independent pixels: the width the picture's outlines are drawn at.
SWATCH_PEN = 2


def entry_inks(entry: lc.Entry) -> tuple[str, ...]:
    """The inks an entry's swatch is drawn in: its state's ink, a few of the track palette for the track line (the color is the
    track's own), the peek ink, or the warning ink a ghost is dashed in."""
    if entry.kind == lc.STATE:
        return (link_ink(entry.key),)
    if entry.kind == lc.TRACK:
        return tuple(theme.Colors.trace[1:4])
    if entry.kind == lc.GHOST:
        return (theme.Colors.warn,)
    return (theme.Colors.peek_outline,)


def swatch(ink: str | None, side: int, *, dashed: bool = False, dpr: float = 1.0) -> QPixmap:
    """A *side* x *side* square outlined in *ink*, as a cell is, with nothing inside (dashed, as a ghost is, when *dashed*).
    With no *ink* it is empty: the room of a swatch where nothing is keyed, so the words beside it stay in line."""
    scale = max(dpr, 1.0)
    pm = QPixmap(round(side * scale), round(side * scale))
    pm.setDevicePixelRatio(scale)
    pm.fill(Qt.transparent)
    if ink is None:
        return pm
    painter = QPainter(pm)
    pen = QPen(QColor(ink), SWATCH_PEN)
    if dashed:
        pen.setStyle(Qt.DashLine)
    painter.setPen(pen)
    half = SWATCH_PEN / 2
    painter.drawRect(int(half), int(half), side - SWATCH_PEN, side - SWATCH_PEN)
    painter.end()
    return pm


def entry_swatches(entry: lc.Entry, side: int, dpr: float = 1.0) -> list[QPixmap]:
    """The swatches of one entry, left to right."""
    return [swatch(ink, side, dashed=entry.kind == lc.GHOST, dpr=dpr) for ink in entry_inks(entry)]


class EditorLegend(QWidget):
    """The key to the picture's colors as one caption line, for the mode it is in (see the module docstring)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName(LEGEND_NAME)
        # It takes the room its row has to spare (a stretch of its own), and gives it up before anything else in the row.
        policy = QSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        policy.setHorizontalStretch(1)
        self.setSizePolicy(policy)
        self._row = QHBoxLayout(self)
        self._row.setContentsMargins(0, 0, theme.Spacing.lg, 0)        # the gap to the band's key after it
        self._row.setSpacing(theme.Spacing.lg)
        self._row.addStretch(1)
        self._hosts: list[QWidget] = []
        self._entries: tuple[lc.Entry, ...] | None = None
        self.set_mode(False, False)

    def entries(self) -> tuple[lc.Entry, ...]:
        """The entries the line holds (an entry the width cannot take is left off the end: :meth:`shown_entries`)."""
        return self._entries or ()

    def shown_entries(self) -> tuple[lc.Entry, ...]:
        """The entries drawn at the width the line has now."""
        return tuple(e for e, host in zip(self.entries(), self._hosts) if not host.isHidden())

    def minimumSizeHint(self) -> QSize:  # noqa: N802 — Qt naming
        """Never wider than its first entry: the line gives way to the row it sits in, and drops entries from its end
        (:meth:`resizeEvent`) rather than making the window wider."""
        first = self._hosts[0].sizeHint().width() if self._hosts else 0
        return QSize(first + theme.Spacing.lg, super().minimumSizeHint().height())

    def resizeEvent(self, event) -> None:  # noqa: N802 — Qt naming
        super().resizeEvent(event)
        self._fit()

    def _fit(self) -> None:
        """Show the entries, in order, that fit the width; the ones that do not are named in the line's tooltip."""
        room = self.width() - theme.Spacing.lg
        left_off = []
        for entry, host in zip(self.entries(), self._hosts):
            need = host.sizeHint().width()
            fits = need <= room
            host.setHidden(not fits)
            if fits:
                room -= need + theme.Spacing.lg
            else:
                room = -1                                              # once one is left off, so is every later one
                left_off.append(f"{entry.word}: {entry.meaning}")
        self.setToolTip(" ".join(left_off))

    def set_mode(self, by_track: bool, peeking: bool, ghosts: bool = False) -> None:
        wanted = lc.legend_entries(by_track, peeking, ghosts)
        if wanted == self._entries:
            return
        self._entries = wanted
        for host in self._hosts:
            self._row.removeWidget(host)
            host.setParent(None)                                      # out of the line now; deleted once control returns
            host.deleteLater()
        self._hosts = []
        side = self.fontMetrics().height() * 3 // 4
        for entry in wanted:
            host = QWidget(self)
            lay = QHBoxLayout(host)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.setSpacing(theme.Spacing.xs)
            for pm in entry_swatches(entry, side, self.devicePixelRatioF()):
                mark = QLabel(host)
                mark.setPixmap(pm)
                lay.addWidget(mark)
            word = QLabel(entry.word, host)
            word.setProperty("textRole", "help")
            lay.addWidget(word)
            host.setToolTip(entry.meaning)
            self._row.insertWidget(len(self._hosts), host)
            self._hosts.append(host)
        self.updateGeometry()
        self._fit()
