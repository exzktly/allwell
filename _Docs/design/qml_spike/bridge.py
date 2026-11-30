"""The QML spike's bridge (CONTROL_SPEC_TRACKER.md §5, row Q1): one page's control specs rendered by QML on the page's
own binder, so the widget renderer and the QML renderer read and write the same state.

Spike code, not application code: it lives under ``_Docs/design`` so no guard, lane or build sees it, and it is
deleted or promoted on the user's decision. ``measure.py`` beside it drives it and prints the measurements.

``SpecBridge`` is the whole Python side. It reads each spec through the same ``*_for(store)`` calls the binder uses
(value, options, label, reason, bounds) into a list of plain dicts QML can bind to, writes a user's change through
``Binder.write`` (which writes the store and refreshes every widget control the binder holds), and re-reads itself on
every binder refresh, so a change made anywhere else reaches the QML panel the same way it reaches a widget.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Property, QObject, Signal, Slot

from ui.controls import spec as k

#: The kinds the spike's QML renders. Anything else is shown as its label with "(not rendered)", so a gap is visible.
RENDERED = (k.SWITCH, k.CHECKBOX, k.CHOICE, k.NUMBER, k.TEXT, k.PATH, k.ACTION)


class SpecBridge(QObject):
    changed = Signal()
    defaultActivated = Signal(str)
    browseRequested = Signal(str)

    def __init__(self, specs, binder, parent=None) -> None:
        super().__init__(parent)
        self._specs = {s.id: s for s in specs}
        self._order = [s.id for s in specs]
        self._binder = binder
        self._model: list[dict] = []
        self.reads = 0                  # how many times the model was rebuilt, for the latency measurement
        binder.after_refresh(self.reload)
        self.reload()

    # ── reading ────────────────────────────────────────────────────────────

    def _entry(self, spec) -> dict:
        store = self._binder.store
        value = store.read(spec.bind) if spec.bind else None
        entry: dict[str, Any] = {
            "id": spec.id, "kind": spec.kind if spec.kind in RENDERED else "unrendered",
            "label": spec.label_for(store), "tooltip": spec.tooltip_for(store) or "",
            "visible": bool(spec.visible(store)), "reason": spec.disabled(store) or "",
            "isDefault": getattr(spec, "button", "") == k.DEFAULT,
            "placeholder": getattr(spec, "placeholder", "") or "",
        }
        entry["enabled"] = not entry["reason"]
        if spec.kind == k.CHOICE:
            opts = [o for o in spec.options_for(store) if not getattr(o, "separator", False)]
            entry["options"] = [o.label for o in opts]
            entry["index"] = next((i for i, o in enumerate(opts) if o.value == value), -1)
        elif spec.kind == k.NUMBER:
            entry["minimum"] = float(spec.minimum_for(store))
            entry["maximum"] = float(spec.maximum)
            entry["decimals"] = int(spec.decimals_for(store))
            entry["value"] = float(value) if value is not None else 0.0
        elif spec.kind in (k.SWITCH, k.CHECKBOX):
            entry["value"] = bool(value)
        elif spec.kind in (k.TEXT, k.PATH):
            entry["value"] = "" if value is None else str(value)
        return entry

    @Slot()
    def reload(self) -> None:
        self.reads += 1
        self._model = [self._entry(self._specs[i]) for i in self._order]
        self.changed.emit()

    def _get_model(self):
        return self._model

    model = Property("QVariantList", _get_model, notify=changed)

    # ── writing ────────────────────────────────────────────────────────────

    @Slot(str, "QVariant")
    def write(self, spec_id: str, value) -> None:
        spec = self._specs[spec_id]
        store = self._binder.store
        if spec.kind == k.CHOICE:
            opts = [o for o in spec.options_for(store) if not getattr(o, "separator", False)]
            value = opts[int(value)].value
        elif spec.kind == k.NUMBER:
            value = round(float(value), spec.decimals_for(store)) if spec.decimals_for(store) else int(value)
        self._binder.write(spec.bind, value)

    @Slot(str)
    def press(self, spec_id: str) -> None:
        """An action spec's press: its ``action`` on the store, as the widget renderer's button runs it."""
        spec = self._specs[spec_id]
        if callable(spec.on_press):
            spec.on_press(self._binder.store)

    @Slot()
    def activateDefault(self) -> None:
        """Enter in the panel: press the panel's one default action, as a dialog's default button takes Enter."""
        for spec_id in self._order:
            entry = next(e for e in self._model if e["id"] == spec_id)
            if entry["isDefault"] and entry["enabled"] and entry["visible"]:
                self.defaultActivated.emit(spec_id)
                self.press(spec_id)
                return

    popupShown = Signal(str, float, float, float, float)

    @Slot(str, float, float, float, float)
    def reportPopup(self, spec_id: str, x: float, y: float, w: float, h: float) -> None:
        """A QML popup's scene rectangle, sent from QML (PySide cannot hand a ``QQuickPopup`` to Python)."""
        self.popupShown.emit(spec_id, x, y, w, h)

    @Slot(str)
    def browse(self, spec_id: str) -> None:
        """A path's Browse…: the app opens its own native folder dialog, parented to the QML widget's window."""
        self.browseRequested.emit(spec_id)


def _touch_row(unit) -> int:
    from core.phone_layout import TOUCH_MIN_PT, touch_px

    return touch_px(unit, TOUCH_MIN_PT) if unit else 0


def tokens() -> dict:
    """The design tokens QML reads, taken from ``ui.theme`` at call time: the colours and sizes the widget QSS uses."""
    from ui import theme

    c, m, s = theme.Colors, theme.Metrics, theme.Spacing
    return {
        "canvas": c.canvas, "card": c.card, "control": c.control, "hover": c.hover, "active": c.active,
        "text": c.text_primary, "muted": c.text_secondary, "accent": c.accent, "edge": c.field_edge,
        "bodySize": theme.desk_body_size(), "padV": m.input_pad_v, "padH": m.input_pad_h,
        "gap": s.sm, "rowGap": s.xs, "stepperW": m.stepper_w,
        # A phone row's height (44 pt at the screen's px-per-point), or 0 at the desk.
        "touch": _touch_row(theme.touch_unit()),
    }


class TabOut(QObject):
    """Tab and Shift+Tab leave the QML panel at its ends instead of wrapping inside it.

    A ``QQuickWidget`` keeps Tab to its own focus chain and wraps at the end, so a page's Tab order never reaches the
    widgets after it. This filter, on the widget's QML window, sees a Tab that would wrap (the next item in QML's
    chain lies before the focused one in reading order) and hands focus to the next widget in the window's chain."""

    def __init__(self, view) -> None:
        super().__init__(view)
        self._view = view
        view.quickWindow().installEventFilter(self)
        view.installEventFilter(self)

    def _ends(self):
        """The first and last items of QML's focus chain, in reading order."""
        root = self._view.rootObject()
        items, item = [], root.nextItemInFocusChain(True)
        while item is not None and item not in items:
            items.append(item)
            item = item.nextItemInFocusChain(True)
        items = [i for i in items if i is not root]

        def key(i):
            p = i.mapToScene(i.boundingRect().topLeft())
            return (round(p.y()), round(p.x()))

        items.sort(key=key)
        return (items[0], items[-1]) if items else (None, None)

    def eventFilter(self, obj, event) -> bool:  # Qt naming
        from PySide6.QtCore import QEvent, Qt

        if obj is self._view and event.type() == QEvent.FocusIn and event.reason() in (
                Qt.TabFocusReason, Qt.BacktabFocusReason):
            first, last = self._ends()
            target = last if event.reason() == Qt.BacktabFocusReason else first
            if target is not None:
                target.forceActiveFocus(Qt.TabFocusReason)
            return False
        if obj is self._view or event.type() != QEvent.KeyPress or event.key() not in (Qt.Key_Tab, Qt.Key_Backtab):
            return False
        back = event.key() == Qt.Key_Backtab or bool(event.modifiers() & Qt.ShiftModifier)
        item = self._view.quickWindow().activeFocusItem()
        if item is None:
            return False
        nxt = item.nextItemInFocusChain(not back)
        if nxt is None:
            return False

        def key(i):
            p = i.mapToScene(i.boundingRect().topLeft())
            return (round(p.y()), round(p.x()))

        wraps = key(nxt) <= key(item) if not back else key(nxt) >= key(item)
        if not wraps:
            return False
        # Not QQuickWidget.focusNextPrevChild: the QQuickWidget overrides it to move within QML's own chain.
        target = self._next_widget(back)
        if target is None:
            return False
        target.setFocus(Qt.BacktabFocusReason if back else Qt.TabFocusReason)
        return True

    def _next_widget(self, back: bool):
        from PySide6.QtCore import Qt

        w = self._view
        for _ in range(1000):
            w = w.previousInFocusChain() if back else w.nextInFocusChain()
            if w is None or w is self._view:
                return None
            if (w.focusPolicy() & Qt.TabFocus) and w.isVisible() and w.isEnabled() and w.window() is self._view.window():
                return w
        return None
