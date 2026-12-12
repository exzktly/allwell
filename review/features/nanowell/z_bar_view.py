"""The Nanowells page's Z bar and the chip over its image (tracker N9).

The bar is the app's (:class:`review.core.z_bar_view.ZBar`), built with ``shared=False``: the page holds its own view
(``NanowellState.z_view``) as it holds its own timepoint, so stepping the bar here leaves the Segmentation, Playground and
smFISH viewers' shared view alone, and the other way round. It sits under the figure, is offered only while the Array
view draws its raw tiles on a dataset whose run recorded a Z handling (:func:`z_bar_compute.offered`), and *Show* is in the
phone's Controls sheet. What it changes is the plane each raw tile is read at (``controller.set_z_view``); no count, metric
or table on the page is touched.

The chip names what the wells were located on beside what the figure shows. It is a child of the figure's canvas, at its
top-right corner (the title and the subset stamp are at the top left), and holds its words as its tooltip too, since the
longest of them is wider than a phone.
"""

from __future__ import annotations

from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import QWidget

from review.core.z_bar_view import ONE_PLANE, ZBar, add_phone_show, sync_phone_show
from review.features.nanowell import z_bar_compute as zbc
from ui import theme
from widgets.status_chip import StatusChip

BAR_KEY = "_nw_z_bar"
CHIP_KEY = "_nw_z_chip"
PHONE_SHOW_KEY = "_nw_phone_show"
REFRESH_KEY = "_nw_z_refresh"
SCRUB_KEY = "_nw_z_scrub"

#: One wheel notch, in the eighths of a degree Qt reports it in.
_NOTCH = 120


def build_z_bar(ctx, *, band, layout, page: QWidget, canvas, on_view, channel_of) -> ZBar:
    """The bar in *layout* under the figure, hidden until the page offers it, with the chip over *canvas*.

    *on_view* hears each choice (``controller.set_z_view``), *channel_of(state)* names the channel the page's pictures are
    of, and ``,`` and ``.`` step the bar while the keyboard focus is in *page*. Registers ``_nw_z_refresh``, which the
    page calls whenever what it offers may have changed."""
    reg = ctx.widgets
    bar = reg.register(BAR_KEY, ZBar(ctx, layout.parentWidget(), shared=False, on_view=on_view))
    bar.setContentsMargins(theme.Metrics.page_inset, theme.Spacing.xs, theme.Metrics.page_inset, 0)
    bar.hide()
    bar.install_keys(page)
    layout.addWidget(bar)
    add_phone_show(ctx, band, bar, key=PHONE_SHOW_KEY, shared=False)
    chip = reg.register(CHIP_KEY, StatusChip("", canvas))
    chip.setAttribute(Qt.WA_TransparentForMouseEvents)
    chip.hide()
    canvas.mpl_connect("resize_event", lambda _event: place_chip(chip, canvas))

    def refresh() -> None:
        st = ctx.state.feature_slice("nanowell")
        if st is None:
            return
        sync_z_bar(ctx, st, bar, chip, canvas, channel_of(st))

    reg.register(REFRESH_KEY, refresh)
    reg.register(SCRUB_KEY, lambda event: scrub_from_scroll(ctx, event))
    return bar


def sync_z_bar(ctx, st, bar: ZBar, chip: StatusChip, canvas, channel: str) -> None:
    """Put the bar and the chip in the state the page's data and view allow: both gone unless the raw tiles of a dataset with
    a Z handling are drawn; the bar disabled with its reason where the tiles hold one plane; and otherwise holding the
    tiles' depth and the page's own view."""
    offered = zbc.offered(st)
    bar.setVisible(offered)
    if offered:
        shown = zbc.plan(st.data)
        if shown.depth <= 1:
            bar.set_unavailable(ONE_PLANE)
        else:
            bar.set_planes(shown.depth, measured_index=shown.measured_index, numbers=shown.numbers, total=shown.total)
        if bar.view() != st.z_view:
            bar.set_view(st.z_view)                      # the page's view was put back (a new dataset), or chosen elsewhere
    sync_phone_show(ctx.widgets.get_or_none(PHONE_SHOW_KEY), bar)
    text = zbc.chip(st, channel)
    chip.setText(text)
    chip.setToolTip(text)
    chip.setVisible(bool(text))
    place_chip(chip, canvas)


def place_chip(chip: StatusChip, canvas) -> None:
    """The chip over the figure's top-right corner, no wider than the figure."""
    if not chip.text():
        return
    chip.setMaximumWidth(max(canvas.width() - 2 * theme.Spacing.sm, 0))
    chip.adjustSize()
    chip.move(max(canvas.width() - chip.width() - theme.Spacing.sm, 0), theme.Spacing.sm)
    chip.raise_()


def scrub_from_scroll(ctx, event) -> bool:
    """Shift + wheel over the figure: one plane a notch through the bar, which clamps at the ends and ignores the wheel while
    it is unavailable. Uses the Qt wheel event behind matplotlib's *event*, or one made from its step when the event has none.
    ``True`` when the bar took the event."""
    bar = ctx.widgets.get_or_none(BAR_KEY)
    if bar is None or not bar.isVisible():
        return False
    gui = getattr(event, "guiEvent", None)
    if not (gui is not None and hasattr(gui, "angleDelta") and hasattr(gui, "modifiers")):
        if str(getattr(event, "key", None) or "").lower() != "shift":
            return False
        up = getattr(event, "button", "") == "up" or float(getattr(event, "step", 0) or 0) > 0
        gui = QWheelEvent(QPointF(0, 0), QPointF(0, 0), QPoint(0, 0), QPoint(0, _NOTCH if up else -_NOTCH),
                          Qt.NoButton, Qt.ShiftModifier, Qt.NoScrollPhase, False)
    return bar.scrub_from_wheel(gui)
