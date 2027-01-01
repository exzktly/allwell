"""A greyed control says why on a tap, where nothing hovers.

The binder writes a greyed control's reason into its tooltip and into the ``disabledReason`` property
(:data:`ui.controls.binding.REASON_PROPERTY`). A tooltip needs a pointer resting on the control, which a touch screen
never has, so in phone layout the reason would never be read. :func:`watch` installs one shared filter on a control
the first time the binder greys it; while phone layout is on, a tap on that control while it is greyed shows the reason
in a tooltip beside it, for :data:`SHOW_MS`. At the desk the filter does nothing and hovering works as it always has.

Qt delivers a press on a disabled widget to the widget's own event filters before ``QWidget.event`` drops it, and a
press on a disabled child propagates to its parent the same way, so a composite control (a switch with its label, a
segmented row) answers a tap anywhere on it. The filter is installed per control, never on the application, for the
reason ``ui.phone_shell._PhoneFilter`` records: an application-wide filter hands Python every event of every object.
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject
from PySide6.QtWidgets import QApplication, QToolTip, QWidget

from core import phone_layout

#: How long a tapped reason stays up, in milliseconds.
SHOW_MS = 4000

_WATCHED = "reasonTapWatched"


class _ReasonTap(QObject):
    def eventFilter(self, obj, event) -> bool:  # Qt naming
        if event.type() != QEvent.Type.MouseButtonRelease or not phone_layout.is_on():
            return False
        if not isinstance(obj, QWidget) or obj.isEnabled():
            return False
        # cycle: reason_tap -> binding -> reason_tap
        from ui.controls.binding import REASON_PROPERTY

        reason = obj.property(REASON_PROPERTY)
        if not reason:
            return False
        QToolTip.showText(obj.mapToGlobal(obj.rect().bottomLeft()), str(reason), obj, obj.rect(), SHOW_MS)
        return True


_filter: list[_ReasonTap] = []


def _shared() -> _ReasonTap:
    app = QApplication.instance()
    if not _filter or _filter[0].parent() is not app:
        _filter[:] = [_ReasonTap(app)]
    return _filter[0]


def watch(widget: QWidget) -> None:
    """Make a tap on *widget* show its reason while it is greyed in phone layout. Idempotent."""
    if widget.property(_WATCHED):
        return
    widget.installEventFilter(_shared())
    widget.setProperty(_WATCHED, True)
