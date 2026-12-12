"""The smFISH page's Z bar: which plane of the smFISH channel's *input* the page shows, against the measured LoG image.

The page has two sources (ARCHITECTURE.md, *smFISH*). Under *As measured* it draws the run's LoG-filtered output with its
spot threshold and counts. The run reduces the channel to one plane before the filter, so no LoG image of another plane
exists: under a plane or a projection the page draws the raw input at that view, outlines dashed, and turns the spot tools
off. The bar is the app's (:class:`review.core.z_bar_view.ZBar`, the one view the three single-frame viewers share); this
module only builds it into the page, offers *Show* in a phone's Controls sheet, and turns a matplotlib wheel event into the
bar's own Shift + wheel scrub.
"""

from __future__ import annotations

from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import QWidget

from review.core.z_bar_view import ZBar, add_phone_show, sync_phone_show
from ui import theme

BAR_KEY = "_smfish_z_bar"
PHONE_SHOW_KEY = "_smfish_phone_show"

#: One wheel notch, in the eighths of a degree Qt reports it in.
_NOTCH = 120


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


def shift_held(event) -> bool:
    """Whether a matplotlib scroll *event* was made with Shift held (``event.key``, else the Qt event behind it)."""
    if str(getattr(event, "key", None) or "").lower() == "shift":
        return True
    gui = getattr(event, "guiEvent", None)
    return bool(gui is not None and hasattr(gui, "modifiers") and gui.modifiers() & Qt.ShiftModifier)


def scrub_from_scroll(ctx, event) -> None:
    """Shift + wheel over the image: one plane a notch through the bar (which clamps at the ends and ignores the wheel while it
    is unavailable). The wheel event the bar reads is the Qt one behind *event* when there is one, otherwise one made from
    the matplotlib step."""
    bar = ctx.widgets.get_or_none(BAR_KEY)
    if bar is None:
        return
    gui = getattr(event, "guiEvent", None)
    if not (gui is not None and hasattr(gui, "angleDelta") and hasattr(gui, "modifiers")):
        up = getattr(event, "button", "") == "up" or float(getattr(event, "step", 0) or 0) > 0
        gui = QWheelEvent(QPointF(0, 0), QPointF(0, 0), QPoint(0, 0), QPoint(0, _NOTCH if up else -_NOTCH),
                          Qt.NoButton, Qt.ShiftModifier, Qt.NoScrollPhase, False)
    bar.scrub_from_wheel(gui)
