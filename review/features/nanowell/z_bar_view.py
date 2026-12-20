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

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QWidget

from review.core.z_bar_view import NO_MEASURED_IMAGE, ONE_PLANE, ZBar, build_bar, sync_measured_entry, sync_phone_show
from review.core.z_bar_view import scrub_from_scroll as scrub_bar
from review.features.nanowell import z_bar_compute as zbc
from ui import theme
from widgets.status_chip import StatusChip

BAR_KEY = "_nw_z_bar"
CHIP_KEY = "_nw_z_chip"
PHONE_SHOW_KEY = "_nw_phone_show"
REFRESH_KEY = "_nw_z_refresh"
SCRUB_KEY = "_nw_z_scrub"

def build_z_bar(ctx, *, band, layout, page: QWidget, canvas, on_view, channel_of) -> ZBar:
    """The bar in *layout* under the figure, hidden until the page offers it, with the chip over *canvas*.

    *on_view* hears each choice (``controller.set_z_view``), *channel_of(state)* names the channel the page's pictures are
    of, and ``,`` and ``.`` step the bar while the keyboard focus is in *page*. Registers ``_nw_z_refresh``, which the
    page calls whenever what it offers may have changed."""
    reg = ctx.widgets
    bar = build_bar(ctx, BAR_KEY, layout.parentWidget(), page=page, layout=layout, band=band, phone_key=PHONE_SHOW_KEY,
                    shared=False, on_view=on_view)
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
    tiles' depth and the page's own view.

    The state of the bar is ``ZBar.sync``'s, as it is in each viewer; the page's own view is put back after it."""
    offered = zbc.offered(st)
    shown = zbc.plan(st.data, zbc.tile_depth(st)) if offered else zbc.ZBarPlan()
    bar.sync(stacks=offered, depth=shown.depth, measured_index=shown.measured_index, numbers=shown.numbers,
             total=shown.total, no_input_reason=ONE_PLANE)       # a page with no tile to count says what a one-plane page says
    if offered and bar.view() != st.z_view:
        bar.set_view(st.z_view)                      # the page's view was put back (a new dataset), or chosen elsewhere
    phone_show = ctx.widgets.get_or_none(PHONE_SHOW_KEY)
    sync_measured_entry(bar, phone_show, reason=NO_MEASURED_IMAGE if zbc.is_volume(st.data) else "", hidden=True)
    sync_phone_show(phone_show, bar)
    text = zbc.chip(st, channel)
    chip.setText(text)
    chip.setToolTip(text)
    chip.setVisible(bool(text))
    place_chip(chip, canvas)


#: The chip keeps one ``Spacing.sm`` clear of the figure's edge on each side.
_CHIP_INSET = 2


def place_chip(chip: StatusChip, canvas) -> None:
    """The chip over the figure's top-right corner, no wider than the figure."""
    if not chip.text():
        return
    chip.setMaximumWidth(max(canvas.width() - _CHIP_INSET * theme.Spacing.sm, 0))
    chip.adjustSize()
    chip.move(max(canvas.width() - chip.width() - theme.Spacing.sm, 0), theme.Spacing.sm)
    chip.raise_()


def scrub_from_scroll(ctx, event) -> bool:
    """Shift + wheel over the figure while the bar is shown (``review.core.z_bar_view.scrub_from_scroll``); ``True`` when the
    bar took the event, so the plain wheel (and any wheel while the bar is hidden) zooms."""
    bar = ctx.widgets.get_or_none(BAR_KEY)
    return bar is not None and bar.isVisible() and scrub_bar(bar, event)
