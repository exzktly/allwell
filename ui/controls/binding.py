"""The one binding layer between control specs and a page's state.

A :class:`Binder` holds every control a page rendered from its specs (:mod:`ui.controls.build`), in every home it
was rendered into, and does two things for all of them:

* **On a user's change** it writes the control's value to the spec's state path, through the page's
  :class:`Store` — the one object that knows how a path is read and written (and what writing it sets off: a
  save, a redraw).
* **On any state change** (:meth:`Binder.refresh`) it re-reads, for every control: its option list, its value, its
  visibility, its enabled state and the reason shown when it is greyed, its tooltip, and a page row's summary —
  and then runs the page's derived refreshes (:meth:`Binder.after_refresh`): captions, counts, whatever else reads
  the same state.

There are no hand-written sync functions and no ``blockSignals`` at a call site. The binder owns signal
suppression: while it writes a control it blocks the control's signals (so nothing else connected to it fires)
*and* ignores the control's change handler (so a value it is putting in is never written back as a user's
choice). A control whose paint follows a signal it would then not receive paints the true state anyway —
:class:`widgets.toggle_switch.ToggleSwitch` moves its knob in ``checkStateSet``, which Qt calls on every
``setChecked``, blocked or not — and the measured layout checks read the knob, not ``isChecked``
(``tests/_layout_checks.py::spec_values_wrong``).

Every rendered control carries its :class:`Bound` record on the widget (:data:`BOUND_ATTR`), so a measured check
can ask any widget on screen what it is bound to and what it should show.
"""

from __future__ import annotations

import logging
import weakref
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Protocol

import shiboken6
from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import QWidget

from core.safe import swallow
from ui.controls import reason_tap
from ui.controls.spec import ControlSpec, _always

#: The attribute a rendered control carries its :class:`Bound` in.
BOUND_ATTR = "_aw_bound_control"
#: The Qt property a greyed control's reason is kept in, beside its tooltip.
REASON_PROPERTY = "disabledReason"


class Store(Protocol):
    """How a page's state is read and written by path. A page writes one; the specs never see the state itself."""

    def read(self, path: str) -> Any: ...

    def write(self, path: str, value: Any) -> None: ...

    # A store may also define ``write_many(values: dict[str, Any])``: several paths written as one change (one save,
    # one redraw). :meth:`Binder.write_many` uses it where it exists and writes path by path where it does not.


class Adapter(Protocol):
    """How the binder drives one kind of rendered control (``ui.controls.build`` makes one per control)."""

    def value(self) -> Any: ...

    def set_value(self, value: Any) -> None: ...

    def set_options(self, options: list) -> None: ...

    def shown(self) -> Any:
        """What the control *shows* now — a switch's knob, a choice's text — for the measured checks."""
        ...

    def connect(self, on_user_change: Callable[[Any], None]) -> None: ...


class MappingStore:
    """A store over a plain dict of ``{path: value}``: for tests, and for a dialog whose state is its own."""

    def __init__(self, values: dict[str, Any] | None = None, *, on_write: Callable[[str, Any], None] | None = None):
        self.values: dict[str, Any] = dict(values or {})
        self.writes: list[tuple[str, Any]] = []
        self._on_write = on_write

    def read(self, path: str) -> Any:
        return self.values.get(path)

    def write(self, path: str, value: Any) -> None:
        self.values[path] = value
        self.writes.append((path, value))
        if self._on_write is not None:
            self._on_write(path, value)


@dataclass(eq=False)
class Bound:
    """One rendered control: its spec, its widget, the item its home shows and hides (the band's labelled item, a
    form row; the widget itself where the home adds nothing round it), and how the binder drives it."""

    spec: ControlSpec
    widget: QWidget
    adapter: Any
    item: QWidget | None = None
    label: QWidget | None = None
    home: str = ""
    binder_ref: Any = None
    base_tip: str = ""

    @property
    def binder(self) -> "Binder | None":
        return self.binder_ref() if self.binder_ref is not None else None

    def alive(self) -> bool:
        return shiboken6.isValid(self.widget)

    def label_text(self) -> str:
        """The label the control should carry now (a function of the store, or the spec's own)."""
        binder = self.binder
        return self.spec.label_for(binder.store if binder is not None else None)

    def expected(self) -> Any:
        """What the control should show for the state as it is now: the bound value, or a page row's summary."""
        binder = self.binder
        if binder is None:
            return None
        return binder.expected(self)


@dataclass(eq=False)
class _Group:
    item: QWidget
    members: list[Bound]
    visible: Callable[[Any], bool] | None = None


@dataclass(eq=False)
class Binder:
    """Every control a page rendered from its specs, kept on the page's :class:`Store`."""

    store: Any
    _bound: list[Bound] = field(default_factory=list)
    _groups: list[_Group] = field(default_factory=list)
    _after: list[Callable[[], None]] = field(default_factory=list)
    _quiet: int = 0
    _refreshes: int = 0
    #: The writes a :meth:`batch` is holding back, by path; ``None`` outside one.
    _held: dict[str, Any] | None = None

    # ── registration (the builder's half) ─────────────────────────────────

    def attach(self, spec: ControlSpec, widget: QWidget, adapter, *, item: QWidget | None = None,
               label: QWidget | None = None, home: str = "") -> Bound:
        bound = Bound(spec, widget, adapter, item=item, label=label, home=home or spec.place.home,
                      binder_ref=weakref.ref(self), base_tip=spec.tooltip if isinstance(spec.tooltip, str) else "")
        setattr(widget, BOUND_ATTR, bound)
        adapter.connect(lambda value, b=bound: self._user_changed(b, value))
        if spec.refresh_on_open and hasattr(widget, "popupAboutToShow"):
            widget.popupAboutToShow.connect(lambda b=bound: self._relist(b))
        self._bound.append(bound)
        return bound

    def attach_group(self, item: QWidget, members: list[Bound], visible: Callable[[Any], bool] | None = None) -> None:
        """*item* holds *members* as one row or flow item: shown while one of them is (and *visible*, when given)."""
        self._groups.append(_Group(item, list(members), visible))

    def after_refresh(self, fn: Callable[[], None]) -> None:
        """Run *fn* after every refresh: a caption, a count, anything else derived from the same state."""
        self._after.append(fn)

    # ── reading ────────────────────────────────────────────────────────────

    def controls(self, *, home: str | None = None) -> list[Bound]:
        return [b for b in self._bound if b.alive() and (home is None or b.home == home)]

    def bound(self, spec_id: str, *, home: str | None = None) -> Bound:
        for b in self.controls(home=home):
            if b.spec.id == spec_id:
                return b
        raise KeyError(spec_id)

    def widget(self, spec_id: str, *, home: str | None = None) -> QWidget:
        return self.bound(spec_id, home=home).widget

    @property
    def refreshing(self) -> bool:
        return self._quiet > 0

    def expected(self, bound: Bound) -> Any:
        spec = bound.spec
        if spec.kind == "page_row":
            return spec.summary(self.store) if spec.summary is not None else None
        if not spec.valued:
            return None
        return self.store.read(spec.bind)

    # ── the two directions ─────────────────────────────────────────────────

    def write(self, path: str, value) -> None:
        """Write *path* through the store as the page's own code would (a restore, another page, a test), then make
        sure every control shows it: a store whose write starts no refresh gets one here."""
        before = self._refreshes
        self.store.write(path, value)
        if self._refreshes == before:
            self.refresh()

    def write_many(self, values: dict[str, Any]) -> None:
        """Write several paths as one change: through the store's ``write_many`` where it has one (one save, one
        redraw), path by path where it has not; then, as :meth:`write`, a refresh if the store started none."""
        if not values:
            return
        before = self._refreshes
        many = getattr(self.store, "write_many", None)
        if callable(many):
            many(dict(values))
        else:
            for path, value in values.items():
                self.store.write(path, value)
        if self._refreshes == before:
            self.refresh()

    @contextmanager
    def batch(self) -> Iterator[None]:
        """Hold back every user's change to a valued control made inside the block and write them, when it ends, as
        one :meth:`write_many`. *All* / *None* on a list of check rows ticks each row through its own ``toggled``;
        written one by one, each tick redrew the page (one Array redraw per Nanowells layer). A nested block joins
        the outermost."""
        if self._held is not None:
            yield
            return
        self._held = {}
        try:
            yield
        finally:
            held, self._held = self._held, None
            self.write_many(held)

    def _user_changed(self, bound: Bound, value) -> None:
        if self._quiet:
            return                  # a value the binder is putting in, not a user's choice
        spec = bound.spec
        if self._held is not None and spec.valued and spec.kind not in ("action", "page_row"):
            self._held[spec.bind] = value       # written with the rest of the batch when it ends
            return
        if spec.kind == "action" or spec.kind == "page_row":
            # A press runs on the state, so what a text field shows and has not committed goes in first: a field commits
            # on Enter or on losing focus, and a clicked macOS button takes no focus.
            self.flush_text()
            if spec.on_press is not None:
                spec.on_press(self.store)
        elif spec.valued:
            self.write(spec.bind, value)    # a store whose write starts no refresh still gets one
            return
        self.refresh()

    def flush_text(self) -> bool:
        """Write what every text control shows into the store where it differs from the stored value, then refresh.

        A text spec commits on Enter or on leaving the field (``commit="finish"``), and a button press does not always
        take the focus off the field — a clicked push button takes no focus on macOS — so a command that reads the state
        would otherwise run on the value from before the typing while the field shows the typed one. The binder runs
        this before every ACTION and page-row press; a page's hand-built command button that reads the same state
        calls it itself. Returns whether anything was written."""
        if self._quiet:
            return False
        # Every field's text is taken before any is written: a write refreshes the controls, which would put the state's
        # older value back into a field not yet flushed.
        pending = []
        for bound in self.controls():
            spec = bound.spec
            if spec.kind != "text" or not spec.bind:
                continue
            with swallow(f"read text control {spec.id} before a press", level=logging.WARNING):
                stored = self.store.read(spec.bind)
                differs = getattr(bound.adapter, "differs", None)
                if differs(stored) if differs is not None else stored != bound.adapter.value():
                    pending.append((bound, bound.adapter.value()))
        for bound, value in pending:
            with swallow(f"flush text control {bound.spec.id} before a press", level=logging.WARNING):
                if hasattr(bound.adapter, "mark_committed"):
                    bound.adapter.mark_committed()
                self.store.write(bound.spec.bind, value)
        if pending:
            self.refresh()
        return bool(pending)

    def _relist(self, bound: Bound) -> None:
        """A ``refresh_on_open`` choice's popup is about to open: re-list its entries and re-read its value, as its
        entries follow data that fires no event. Left alone while the popup is already showing, so the list is not
        replaced under the user."""
        widget = bound.widget
        view = widget.view() if hasattr(widget, "view") else None
        if view is not None and view.isVisible():
            return
        store, spec = self.store, bound.spec
        self._quiet += 1
        blocker = QSignalBlocker(widget)
        try:
            with swallow(f"re-list control {spec.id} on open", level=logging.WARNING):
                bound.adapter.set_options(spec.options_for(store))
                bound.adapter.set_value(store.read(spec.bind))
        finally:
            blocker.unblock()
            self._quiet -= 1

    def refresh(self) -> None:
        """Re-read every control from the state, then run the derived refreshes."""
        # A page that adds and removes controls (a channel row, a dialog page) leaves records of widgets Qt has deleted;
        # dropped here, so the binder holds the controls that exist, not every one that ever did.
        self._bound = [b for b in self._bound if b.alive()]
        self._groups = [g for g in self._groups if shiboken6.isValid(g.item)]
        self._refreshes += 1
        self._quiet += 1
        try:
            for bound in self.controls():
                with swallow(f"control {bound.spec.id}", level=logging.WARNING):
                    self._refresh_one(bound)
            for group in self._groups:
                if not shiboken6.isValid(group.item):
                    continue
                shown = any(_wanted(m) for m in group.members if m.alive())
                if group.visible is not None:
                    shown = shown and bool(group.visible(self.store))
                if group.item.isHidden() == shown:
                    group.item.setVisible(shown)
                    group.item.adjustSize()
                    group.item.updateGeometry()
        finally:
            self._quiet -= 1
        for fn in list(self._after):
            fn()

    def _refresh_one(self, bound: Bound) -> None:
        spec, widget, adapter = bound.spec, bound.widget, bound.adapter
        store = self.store
        blocker = QSignalBlocker(widget)
        try:
            if spec.options is not None:
                adapter.set_options(spec.options_for(store))
            # A number's range and places read from the store go in before its value, which the range clamps.
            if spec.bounds_follow_store and hasattr(adapter, "set_bounds"):
                adapter.set_bounds(spec.minimum_for(store), spec.maximum, spec.decimals_for(store))
            if spec.valued:
                adapter.set_value(store.read(spec.bind))
            elif spec.kind == "page_row":
                adapter.set_value(spec.summary(store) if spec.summary is not None else "")
            if hasattr(adapter, "set_step") and callable(spec.step):
                adapter.set_step(spec.step_for(store))
        finally:
            blocker.unblock()
        visible = bool(spec.visible(store))
        widget.setProperty("specWanted", visible)
        target = bound.item if bound.item is not None else widget
        # A control not yet placed in its home is left as it is: shown with no parent, a widget becomes a window of
        # its own (sized as one), which is how a picker refreshed before its row took it came out too wide. And a spec
        # with no ``visible`` rule leaves its widget's visibility to its home: the shared Plotting band shows only
        # the page on screen's slot by hiding the others' items, and re-showing them on every refresh put Bar's and
        # Scatter's Timepoints pickers on the Heat Map page.
        # Hiding also reaches a widget hidden only implicitly — an item an ``OverflowRow`` moved to its ⋯ menu, which
        # the row hides without Qt's explicit mark — so the row hears that the page withdrew it.
        hidden_on_purpose = target.isHidden() and target.testAttribute(Qt.WA_WState_ExplicitShowHide)
        if (spec.visible is not _always and target.parentWidget() is not None
                and (target.isHidden() == visible or (not visible and not hidden_on_purpose))):
            target.setVisible(visible)
        reason = spec.disabled(store) if visible else None
        if not spec.extra.get("owns_enabled"):
            widget.setEnabled(reason is None)
        widget.setProperty(REASON_PROPERTY, reason or "")
        if reason:
            reason_tap.watch(widget)            # a phone has no hover: a tap on the greyed control shows the reason
        if not spec.extra.get("owns_tooltip"):
            tip = spec.tooltip_for(store)
            widget.setToolTip(tip if not reason else (f"{tip}\n\n{reason}" if tip else reason))
        if callable(spec.label):
            self._relabel(bound, spec.label_for(store))

    @staticmethod
    def _relabel(bound: Bound, text: str) -> None:
        """A label read from the store, written wherever the control's home drew it."""
        label, widget = bound.label, bound.widget
        if label is not None and hasattr(label, "setText") and label.text() != text:
            label.setText(text)
        if bound.spec.kind in ("checkbox", "switch", "action") and widget.text() != text:
            widget.setText(text)
        elif bound.spec.kind == "page_row" and hasattr(bound.adapter, "_label"):
            bound.adapter._label = text
            bound.adapter.set_value(bound.adapter.value())
        if hasattr(widget, "setLabel"):
            widget.setLabel(text)                    # a LabeledComboBox keeps its name
        widget.setAccessibleName(text)


def _wanted(bound: Bound) -> bool:
    return bool(bound.widget.property("specWanted"))


def bound_of(widget: QWidget) -> Bound | None:
    """The :class:`Bound` record of a spec-rendered *widget*, or ``None`` for a hand-built one."""
    return getattr(widget, BOUND_ATTR, None)
