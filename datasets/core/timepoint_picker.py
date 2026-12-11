"""The converters' pickers: which of the source's timepoints, or Z-planes, to convert.

:class:`TokenPicker` is a :class:`~widgets.multi_select.MultiSelectButton` listing every
key the source holds, with the one piece of meaning the converter pages share on top of
it: **everything ticked is the default and is reported as no selection at all**, so a
page left alone converts the whole source and writes the same resume marker it always
did (``convert_marker.OMITTED_AT``). Nothing ticked is reported as ``None``, which the
page refuses.

:class:`TimepointPicker` is that picker over timepoint tokens (``t0``, ``24h``); the Z-plane
picker (``datasets/core/z_plane_picker.py``) is the same over 0-based plane indices, whose
visible label is the plane number.

The selection is held here as a value rather than read back from the ticks,
because the list is rebuilt whenever the source changes and the restored
settings of a queued job can arrive before the scan that lists the keys.
A restored key the source does not hold is **kept and listed**, marked as
missing, rather than silently dropped: ``plan_conversion`` then refuses the
run naming it, and the user can untick it — where dropping it would convert a
different set of items than the job asked for, with nothing saying so.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable

from PySide6.QtWidgets import QWidget

from widgets.multi_select import MultiSelectButton

_MISSING_SUFFIX = " (not in this source)"
#: What the page says while the source is being read and no timepoint is listed yet.
_READING_MENU = "Reading the timepoints… they are listed here once the source has been read"


class TokenPicker(MultiSelectButton):
    """Tick the items to convert; ``subset()`` is what the params carry.

    Keys are whatever the page's params hold (timepoint tokens, plane indices); ``label`` turns a key
    into its visible text, and each item's data is the key itself.
    """

    def __init__(self, parent: QWidget | None = None, *, noun: str, empty_text: str, reading_text: str,
                 missing_suffix: str = _MISSING_SUFFIX, partial_suffix: str = "",
                 label: Callable[[object], str] = str, reading_face: str = "",
                 tooltip: str = "", reading_tip: str = "", all_face: str = "") -> None:
        super().__init__(parent, noun=noun, empty_text=empty_text)
        self._reading_text = reading_text
        self._missing_suffix = missing_suffix
        self._partial_suffix = partial_suffix
        self._label = label
        self._reading_face = reading_face
        self._reading_tip = reading_tip
        self._all_face = all_face
        self._pick_tip = tooltip
        self._keys: list = []
        self._partial: frozenset = frozenset()
        #: ``()`` converts every item, ``None`` means nothing is ticked
        #: (refused by the page), anything else is the explicit selection.
        self._subset: tuple | None = ()
        self._settled = False
        #: The page is reading the source and has no items to list yet.
        self._reading = False
        self.changed.connect(self._on_ticks_changed)
        self._rebuild()

    # ── API ──────────────────────────────────────────────────────────────
    def source_keys(self) -> list:
        return list(self._keys)

    def subset(self) -> tuple | None:
        """``()`` for every item, ``None`` for none, else the keys ticked."""
        return self._subset

    def set_subset(self, keys) -> None:
        """Restore a saved selection; empty ticks every item."""
        self._subset = tuple(keys or ())
        self._rebuild()

    def set_source_keys(self, keys: Iterable, *, partial: Iterable = ()) -> None:
        """List *keys*, keeping the current selection. A no-op if unchanged.

        *partial* names the keys held by only part of the source; they are labelled so. Ends the
        reading state: what was being waited for has arrived.
        """
        keys = list(keys)
        partial = frozenset(partial)
        self._reading = False
        self.setEmptyPageText("")
        if keys == self._keys and partial == self._partial:
            self._refresh_summary()
            return
        self._keys = keys
        self._partial = partial
        self._rebuild()

    def set_reading(self, reading: bool) -> None:
        """Say the source is being read and its items are not listed yet.

        Without it an empty list read "No timepoints ticked", and the page offered only All and None —
        a picker that looks broken, beside a Convert button that is available during the read and
        then converts everything. A new source clears the old one's keys as it starts reading.
        """
        self._reading = bool(reading)
        if self._reading and self._keys:
            self._keys = []
            self._partial = frozenset()
            self._rebuild()
        self._refresh_summary()
        self.setEmptyPageText(self._reading_text if self._reading else "")

    def is_reading(self) -> bool:
        return self._reading

    def _refresh_summary(self) -> None:
        super()._refresh_summary()
        # Called by the base constructor before this class's fields exist.
        if getattr(self, "_keys", None) is None or self._keys or self.count():
            return
        if getattr(self, "_reading", False):
            self._set_face(self._reading_face)
            self._button.setToolTip(self._reading_tip)
        elif self._subset == ():
            self._set_face(self._all_face)

    # ── internals ────────────────────────────────────────────────────────
    def _set_all(self, value: bool) -> None:
        """The page's **All** / **None**. *All* means the whole source.

        Overridden because ticking every *listed* item also ticks a restored
        key the source does not hold — and when the plan refused on that
        key, the list has not been given the source's keys yet, so the
        missing ones are all it holds. All would then re-assert the very
        selection being refused, with no way out of it but None, which is
        refused too. Resetting to "everything" lets the plan resolve,
        which is what lists the real keys.
        """
        self._subset = () if value else None
        self._rebuild()
        # Emitted with the value already set: read back from the ticks, "everything"
        # over a list that is still empty would come out as none.
        self._settled = True
        try:
            self.changed.emit()
        finally:
            self._settled = False

    def _bulk_enabled(self) -> bool:
        # All means "everything the source holds" whatever is listed, and it
        # is the way out of a selection the plan refused before the source's
        # keys arrived — so it is offered over an empty list too.
        return True

    def _rebuild(self) -> None:
        subset = self._subset
        held = set(self._keys)
        missing = [k for k in (subset or ()) if k not in held]
        self.blockSignals(True)
        try:
            self.clear()
            for key in self._keys:
                text = self._label(key) + (self._partial_suffix if key in self._partial else "")
                self.addItem(text, key)
            for key in missing:
                # Labelled only once the source is known: before the scan
                # lands every key is "missing", and saying so would be false.
                self.addItem(self._label(key) + (self._missing_suffix if self._keys else ""), key)
            if subset is None:
                self.setCheckedData([])
            elif subset:
                self.setCheckedData(list(subset))
            else:
                self.setCheckedData(list(self._keys))
        finally:
            self.blockSignals(False)
        self.setToolTip(self._pick_tip)

    def _on_ticks_changed(self) -> None:
        if self._settled:
            return
        checked = list(self.checkedData())
        if not checked:
            self._subset = None
        elif (self._keys and len(checked) == len(self._keys)
              and set(checked) == set(self._keys)):
            self._subset = ()
        else:
            self._subset = tuple(checked)


class TimepointPicker(TokenPicker):
    """Tick the timepoints to convert; ``subset()`` is what the params carry."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(
            parent, noun="timepoints", empty_text="No timepoints ticked", reading_text=_READING_MENU,
            reading_face="Reading the timepoints…", all_face="Every timepoint",
            reading_tip=("The source is still being read. Its timepoints are listed here as soon as they are "
                         "known; a conversion started before then converts every timepoint."),
            tooltip=("Which timepoints to convert. Everything ticked converts the whole "
                     "timelapse; the stride beside this then keeps every nth of the "
                     "ticked ones. Each kept timepoint keeps its own name."))
        self.setObjectName("TimepointPicker")

    def source_tokens(self) -> list[str]:
        return list(self._keys)

    def set_subset(self, tokens) -> None:
        """Restore a saved selection; empty ticks every timepoint."""
        super().set_subset(str(t) for t in (tokens or ()))

    def set_source_tokens(self, tokens) -> None:
        """List *tokens*, keeping the current selection (the timepoint name of ``set_source_keys``)."""
        self.set_source_keys(str(t) for t in tokens)

    def _on_ticks_changed(self) -> None:
        # Tokens are strings whatever the item data came back as.
        if self._settled:
            return
        checked = [str(d) for d in self.checkedData()]
        keys = set(self._keys)
        if not checked:
            self._subset = None
        elif keys and len(checked) == len(keys) and set(checked) == keys:
            self._subset = ()
        else:
            self._subset = tuple(checked)
