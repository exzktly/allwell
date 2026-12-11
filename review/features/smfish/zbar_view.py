"""The smFISH page's Z bar: which plane of the smFISH channel's *input* the page shows, against the measured LoG image.

The page has two sources (ARCHITECTURE.md, *smFISH*). Under *As measured* it draws the run's LoG-filtered output with its
spot threshold and counts. The run reduces the channel to one plane before the filter, so no LoG image of another plane
exists: under a plane or a projection the page draws the raw input at that view, outlines dashed, and turns the spot tools
off. The bar is the app's (:class:`review.core.z_bar_view.ZBar`, the one view the three single-frame viewers share); this
module only builds it into the page, offers *Show* in a phone's Controls sheet, and turns a matplotlib wheel event into the
bar's own Shift + wheel scrub.
"""

from __future__ import annotations

import weakref

import shiboken6
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import QWidget

from review.core.z_bar_view import SHOW_OPTIONS, ZBar
from ui import theme
from widgets import form_registry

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
    _add_phone_show(ctx, band, bar)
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
    _sync_phone_show(ctx)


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


def _add_phone_show(ctx, band, z_bar) -> None:
    """The Show choice in this page's Controls sheet, for a phone, where the bar has no room for it (§6.7): hidden at the
    desk, where the bar holds Show, shown when the shell asks for the phone's form. It drives the bar's own Show, so every rule
    of the bar applies once, and follows the shared view, whoever changed it."""
    from widgets.labeled_combo import unlabelled

    box = unlabelled("Show")
    for text, _kind in SHOW_OPTIONS:
        box.addItem(text)
    item = band.add_scope("Show", box)
    item.hide()
    kinds = [kind for _text, kind in SHOW_OPTIONS]
    bar_ref, box_ref = weakref.ref(z_bar), weakref.ref(box)

    def chosen(index: int) -> None:
        bar = bar_ref()
        if bar is not None and shiboken6.isValid(bar):
            bar.show_combo.setCurrentIndex(index)

    box.currentIndexChanged.connect(chosen)

    def follow(view) -> None:
        shown = box_ref()
        index = kinds.index(view.kind)
        if shown is not None and shiboken6.isValid(shown) and shown.currentIndex() != index:
            blocked = shown.blockSignals(True)
            shown.setCurrentIndex(index)
            shown.blockSignals(blocked)

    item_ref = weakref.ref(item)

    def apply(phone: bool) -> None:
        shown = item_ref()
        if shown is not None and shiboken6.isValid(shown):
            shown.setProperty("phoneForm", bool(phone))
            _sync_phone_show(ctx)

    ctx.widgets.register(PHONE_SHOW_KEY, item)
    form_registry.register(item, apply)
    follow(ctx.state.image_view.z_view)
    ctx.state.image_view.add_z_view_listener(follow)


def _sync_phone_show(ctx) -> None:
    """The phone's *Show* item is offered only on a phone and only for a dataset that holds stacks (the bar is shown), and is
    disabled with the bar's own reason where the bar is unavailable."""
    item = ctx.widgets.get_or_none(PHONE_SHOW_KEY)
    bar = ctx.widgets.get_or_none(BAR_KEY)
    if item is None or bar is None:
        return
    item.setVisible(bool(item.property("phoneForm")) and not bar.isHidden())
    reason = bar.unavailable_reason()
    item.setEnabled(not reason)
    item.setToolTip(reason)
