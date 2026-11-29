"""The two pieces every importer page shares to keep its form on a typed state.

The Convert pages (OME-TIFF, CZI, ND2) and Import loose files each have a form of text boxes, pop-ups and check boxes
whose values a page reads many times and sets from many places (a suggestion read off the file, a queued job being
shown, a button that fills the grid). Their controls are specs (``ui.controls``) rendered into the page's own layout and
bound to one :class:`ui.controls.binding.Binder`; this module is what is common to their stores and their wiring.

* :class:`FormStore` is the store: ``"<prefix>.<field>"`` paths over a state dataclass (a field may be a property of it,
  for a derived read), the intents a page's action specs raise by name, and an optional *on_write* told of every write
  the binder makes (a person's change: a page whose control raises a signal when it is used).
* :func:`follow` keeps the state equal to a rendered control on *every* change, typed or set from code, then calls the
  page's answer to it (its readout). A page's old signal wiring did exactly this on the widget's own signal, and the
  state is written first so the answer reads it.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from ui.controls import spec as k
from ui.controls.binding import Bound


class FormStore:
    """A page's state as ``"<prefix>.<field>"`` paths, and the named intents its actions raise."""

    def __init__(self, state, prefix: str, *, intents: dict[str, Callable[[], object]] | None = None,
                 on_write: Callable[[str, Any], None] | None = None) -> None:
        self.state = state
        self._prefix = prefix + "."
        self._intents = intents or {}
        self._on_write = on_write

    def _name(self, path: str) -> str:
        if not path.startswith(self._prefix):
            raise KeyError(path)
        return path[len(self._prefix):]

    def read(self, path: str) -> Any | None:
        return getattr(self.state, self._name(path))

    def write(self, path: str, value) -> None:
        setattr(self.state, self._name(path), value)
        if self._on_write is not None:
            self._on_write(path, value)

    def press(self, name: str) -> None:
        self._intents[name]()


def follow(bound: Bound, store, after: Callable[[], None] | None = None) -> None:
    """Keep *store*'s state equal to the rendered control *bound* on every change of it, then call *after*.

    A path field is not followed here: it reports a change of its own path through ``stateChanged``, which the page
    connects (``widgets.path_field.PathField`` owns what a path is: pending, refused).
    """
    spec, widget = bound.spec, bound.widget
    path = spec.bind

    def written(value) -> None:
        store.write(path, value)
        if after is not None:
            after()

    if spec.kind == k.TEXT:
        widget.textChanged.connect(lambda text: written(text))
    elif spec.kind == k.CHOICE:
        widget.currentIndexChanged.connect(lambda _i: written(widget.currentData()))
    elif spec.kind in (k.CHECKBOX, k.SWITCH):
        widget.toggled.connect(lambda on: written(bool(on)))
    else:
        raise ValueError(f"{spec.id}: a {spec.kind} is not followed here")
