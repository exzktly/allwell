"""The smFISH page's Z bar: which plane of the smFISH channel's *input* the page shows, against the measured LoG image.

The page has two sources (ARCHITECTURE.md, *smFISH*). Under *As measured* it draws the run's LoG-filtered output with its
spot threshold and counts. The run reduces the channel to one plane before the filter, so no LoG image of another plane
exists: under a plane or a projection the page draws the raw input at that view, outlines dashed, and turns the spot tools
off. The bar is the app's (:class:`review.core.z_bar_view.ZBar`, the one view the three single-frame viewers share); this
module only builds it into the page, offers *Show* in a phone's Controls sheet, and hands a matplotlib wheel event to the
bar's own Shift + wheel scrub.
"""

from __future__ import annotations

from PySide6.QtWidgets import QWidget

from review.core.z_bar_view import ZBar, add_phone_show, sync_phone_show
from review.core.z_bar_view import scrub_from_scroll as scrub_bar
from ui import theme

BAR_KEY = "_smfish_z_bar"
PHONE_SHOW_KEY = "_smfish_phone_show"

def build_z_bar(ctx, band, layout, parent: QWidget) -> ZBar:
    """The bar, in *layout* under the image and its toolbar: hidden until a field shows the dataset holds stacks, with
    ``,`` and ``.`` stepping it while the keyboard focus is in *parent*, and *Show* in the phone's Controls sheet."""
    bar = ctx.widgets.register(BAR_KEY, ZBar(ctx, parent))
    bar.setContentsMargins(theme.Metrics.page_inset, theme.Spacing.xs, theme.Metrics.page_inset, 0)
    bar.hide()
    bar.install_keys(parent)
    layout.addWidget(bar)
    add_phone_show(ctx, band, bar, key=PHONE_SHOW_KEY)
    return bar


def sync_z_bar(ctx, *, stacks: bool, depth: int, measured_index: int | None, no_input_reason: str) -> None:
    """Put the bar in the state the shown field allows: gone for a dataset of 2-D images, disabled with the reason where the
    field's input has one plane or is not there, and otherwise holding the field's depth."""
    from review.core.z_bar_view import ONE_PLANE

    bar = ctx.widgets.get_or_none(BAR_KEY)
    if bar is None:
        return
    bar.setVisible(stacks)
    if stacks:
        if depth == 0:
            bar.set_unavailable(no_input_reason)
        elif depth == 1:
            bar.set_unavailable(ONE_PLANE)
        else:
            bar.set_planes(depth, measured_index=measured_index)
    sync_phone_show(ctx.widgets.get_or_none(PHONE_SHOW_KEY), bar)


def scrub_from_scroll(ctx, event) -> None:
    """Shift + wheel over the image: one plane a notch through the bar (``review.core.z_bar_view.scrub_from_scroll``)."""
    bar = ctx.widgets.get_or_none(BAR_KEY)
    if bar is not None:
        scrub_bar(bar, event)
