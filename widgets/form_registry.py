"""Which widgets have an alternate form, and of what kind.

A reusable widget that can take a different *form* in another layout — a stepper
with − and + beside its field, a toolbar that is hidden, a row that stacks its
label above its field — says so here, once, where it is constructed::

    form_registry.declare(self, "stepper")

and whoever is listening (the application shell) is told. This module knows
**kinds, not layouts**: it has no idea which layout will ask for the other form, and
imports nothing from the application, so ``widgets/`` can use it without breaking its rule that it
carries no All-Well knowledge. What a kind *becomes* is decided by the listener.

The declaration is made inside the widget's constructor, so a listener must not
touch the widget when it is called beyond remembering it: the widget is not
finished, and a subclass's own ``__init__`` has not run. Adapt it when it is
first shown.

A view that has a form of its own to give a widget no shared kind covers
registers an ``apply`` callable instead::

    form_registry.register(panel, panel_apply)     # kind "custom"

A widget whose own drag means something — a plate's drag selects wells — says
that here too, and keeps it current::

    form_registry.declare_drag_owner(self, not report_only)

so a container that scrolls by a drag leaves a drag starting on it to the
widget, without knowing the widget's class. It is a Qt property, not a kind:
owning a drag is not an alternate form, and nothing listens for it.

A widget that lays itself out as a form of its own — a ``setForm(on, …)`` and a ``form()`` — says so with
:func:`declare_sheet_form`, so a container that shows its controls somewhere else asks it rather than its class::

    form_registry.declare_sheet_form(self)

Everything is held weakly. A widget that is deleted drops out of
:func:`declared` — the live check is ``shiboken6.isValid``, because a wrapper can
outlive the C++ widget it wraps.
"""

from __future__ import annotations

import weakref
from collections.abc import Callable

import shiboken6
from PySide6.QtCore import QObject
from PySide6.QtWidgets import QWidget

from util import aw_safe

#: The kind of a widget registered with an ``apply`` callable.
CUSTOM = "custom"

#: The Qt property the kind is stored in. A property, not a Python attribute, so
#: it is there for whoever holds another wrapper of the same C++ widget.
KIND_PROPERTY = "formKind"

#: The Qt property :func:`declare_drag_owner` sets: whether a drag that starts on
#: the widget is the widget's own. Absent on a widget that never said.
OWNS_DRAG_PROPERTY = "ownsDrag"

#: The Qt property :func:`declare_sheet_form` sets. Absent on a widget that never said.
SHEET_FORM_PROPERTY = "hasSheetForm"

#: Every widget declared, in order. Weak: a registry that kept widgets alive
#: would keep every page ever built.
_declared: list[weakref.ReferenceType] = []

#: ``register``'s callables, by widget. Weak-keyed for the same reason.
_custom: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()

_listeners: list[Callable[[QWidget, str], None]] = []


def declare(widget: QWidget, kind: str) -> None:
    """Say that *widget* has an alternate form of *kind*, and tell the listeners.

    Call it once, at the end of the widget's constructor. Declaring a widget
    again with the same kind is a no-op; with another kind, the new kind wins and
    the listeners are told again."""
    if not kind:
        raise ValueError("a form kind must be a non-empty word")
    if kind_of(widget) == kind:
        return
    widget.setProperty(KIND_PROPERTY, kind)
    _declared.append(weakref.ref(widget))
    for listener in list(_listeners):
        try:
            listener(widget, kind)
        except Exception:                      # a listener must not break a constructor
            aw_safe.swallowed("a form-registry listener failed")


#: The Qt property :func:`register` sets for a widget that asked to be handed the current mode at once.
ADAPT_ON_REGISTER_PROPERTY = "adaptOnRegister"


class _WeakQtMethod:
    """A Qt method bound to a QObject, held without holding the QObject: called, it gives the bound method back,
    or ``None`` once the object is gone (the same contract as :class:`weakref.WeakMethod`)."""

    __slots__ = ("_ref", "_name")

    def __init__(self, method: Callable) -> None:
        self._ref = weakref.ref(method.__self__)
        self._name = method.__name__

    def __call__(self) -> Callable | None:
        owner = self._ref()
        if owner is None or not shiboken6.isValid(owner):
            return None
        return getattr(owner, self._name)


def register(widget: QWidget, apply: Callable[[bool], None], *, adapt_on_register: bool = False) -> None:
    """Give *widget* a form of its own: ``apply(True)`` puts it in the alternate
    form, ``apply(False)`` back in the default one. Kind :data:`CUSTOM`.

    A listener adapts a declared widget on its first Show, which a widget that starts hidden never has. One that is
    registered fully built, and may be built after the alternate layout is already on, passes ``adapt_on_register=True``:
    the listener then hands it the current mode as it is registered, so the widget's own code never reads the layout."""
    # A bound method of *widget* itself (``FormGrid._arrange``) is held weakly too: stored as it is, the value
    # would hold its own key and the weak dictionary would keep every such widget alive for the process.
    import inspect
    if inspect.ismethod(apply) and apply.__self__ is widget:
        apply = weakref.WeakMethod(apply)
    elif inspect.isbuiltin(apply) and isinstance(getattr(apply, "__self__", None), QObject):
        # A Qt method, of the widget itself (``btn.setVisible``, as the inspector's band buttons register) or of
        # another widget whose Python attributes reach this one: held strongly, either closes the cycle.
        apply = _WeakQtMethod(apply)
    _custom[widget] = apply
    widget.setProperty(ADAPT_ON_REGISTER_PROPERTY, bool(adapt_on_register))
    declare(widget, CUSTOM)


def kind_of(widget: QWidget) -> str | None:
    """The kind *widget* was declared with, or ``None``."""
    try:
        kind = widget.property(KIND_PROPERTY)
    except RuntimeError:                      # the C++ widget is gone
        return None
    return kind if isinstance(kind, str) and kind else None


def custom_apply(widget: QWidget) -> Callable[[bool], None] | None:
    """The callable :func:`register` stored for *widget*, or ``None``."""
    apply = _custom.get(widget)
    if isinstance(apply, (weakref.WeakMethod, _WeakQtMethod)):
        apply = apply()
    return apply


def adapts_on_register(widget: QWidget) -> bool:
    """Whether :func:`register` was told to have *widget* adapted as it is registered."""
    try:
        return widget.property(ADAPT_ON_REGISTER_PROPERTY) is True
    except RuntimeError:                      # the C++ widget is gone
        return False


def declared(kind: str | None = None) -> list[QWidget]:
    """The live declared widgets, of *kind* when given, in declaration order.

    Dead references are dropped as they are met, so the list does not grow."""
    live: list[weakref.ReferenceType] = []
    out: list[QWidget] = []
    for ref in _declared:
        widget = ref()
        if widget is None or not shiboken6.isValid(widget):
            continue
        live.append(ref)
        if kind is None or kind_of(widget) == kind:
            out.append(widget)
    _declared[:] = live
    return out


def add_listener(fn: Callable[[QWidget, str], None]) -> None:
    """Call ``fn(widget, kind)`` on every later declaration. Widgets declared
    before *fn* was added are not replayed: ask :func:`declared` for them."""
    if fn not in _listeners:
        _listeners.append(fn)


def remove_listener(fn: Callable[[QWidget, str], None]) -> None:
    if fn in _listeners:
        _listeners.remove(fn)


def declare_sheet_form(widget: QWidget) -> None:
    """Say that *widget* builds its controls as a form of its own: ``setForm(on, …)`` puts them in it and back, and
    ``form()`` is that form or ``None``. Call it in the constructor."""
    widget.setProperty(SHEET_FORM_PROPERTY, True)


def has_sheet_form(widget: QWidget) -> bool:
    """Whether *widget* said :func:`declare_sheet_form` (``False`` once the C++ widget is gone)."""
    try:
        return widget.property(SHEET_FORM_PROPERTY) is True
    except RuntimeError:                      # the C++ widget is gone
        return False


def declare_drag_owner(widget: QWidget, owns: bool = True) -> None:
    """Say whether a drag that starts on *widget* is its own (a plate's drag
    selects wells). Call it in the constructor, and again whenever the answer
    changes — a plate made a read-out selects nothing and owns no drag."""
    widget.setProperty(OWNS_DRAG_PROPERTY, bool(owns))


def owns_drag(widget: QWidget) -> bool | None:
    """What *widget* said with :func:`declare_drag_owner`, or ``None`` when it
    never said (or the C++ widget is gone)."""
    try:
        value = widget.property(OWNS_DRAG_PROPERTY)
    except RuntimeError:                      # the C++ widget is gone
        return None
    return value if isinstance(value, bool) else None
