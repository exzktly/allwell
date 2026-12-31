"""One builder that renders control specs into every home.

Each home builds its own widget from the spec — nothing is lent between homes or reparented once built:

* :func:`render_band` — a Review page's one-row :class:`widgets.control_band.ControlBand`, the label above each
  control (``ControlBand.add_scope``); controls that share a :attr:`Placement.group` are one flow item, each
  labelled above itself (``widgets.labelled_field.LabelledField``), so "A01 at 5 h" never wraps apart.
* :func:`render_rows` — the rows of an inspector page's section, or any host with ``add_row(caption, *widgets)``
  (``review.features.nanowell.sections_panel.PageSection``): the caption beside its controls, a group on one row. On
  an inspector page (:class:`ColumnRows`) a single on/off setting is a switch at the right of its caption, a group of
  check boxes is a list of check rows (:func:`render_check_list`), and a page row is a list row.
* :func:`render_form` — a form card's :class:`widgets.form_grid.FormGrid`: the label column and the field, the
  spec's help under it; a checkbox across both columns, since it labels itself.
* :func:`render_foot` — a dialog's or a form page's foot row (``ui.dialog_chrome.footer``): the primary action at
  the right and the **default** button, so Enter does it; the other actions to its left.

Every widget is made by :func:`build_control`, one function per kind, and attached to the page's
:class:`ui.controls.binding.Binder`, which fills it, keeps it on its state and writes the user's changes. The
widget classes are the ones the pages always used (``QComboBox``, ``SegmentedControl``, ``SpinBox``,
``ToggleSwitch``…), so code and tests that reach a widget by its registry name keep working while a page converts.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Sequence
from typing import Any

from PySide6.QtCore import QEvent, QObject, Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QHBoxLayout, QLineEdit, QPushButton, QSizePolicy, QToolButton,
    QWidget,
)

from ui import buttons, theme
from ui.controls import spec as k
from ui.controls.binding import Binder, Bound
from ui.controls.spec import ControlSpec, Option
from widgets.labeled_combo import LabeledComboBox
from widgets.summary_button import set_summary


# ── adapters: how the binder drives each kind ────────────────────────────────

def _refuse_separators(kind: str, options) -> None:
    if any(o.separator for o in options):
        raise ValueError(f"a separator is a rule between a choice's entries, not an entry of a {kind}")


def _refuse_headings(kind: str, options) -> None:
    if any(o.heading for o in options):
        raise ValueError(f"a heading captions the entries of a choice or a multi-select, not those of a {kind}")


class _ComboAdapter:
    def __init__(self, combo: QComboBox, *, clear_unmatched: bool = False) -> None:
        self.w = combo
        self._options: list[Option] | None = None
        #: A value no entry carries shows no selection, rather than leaving the entry shown before it: for a list whose
        #: honest answer to "what does this hold" can be nothing (``extra["clear_unmatched"]`` on the spec).
        self._clear_unmatched = clear_unmatched
        self._rules: frozenset[int] = frozenset()      # the rows that are separators: never a value, never shown

    def set_options(self, options: list[Option]) -> None:
        # Skipped only when the combo holds these very entries, values and all: a writer outside the binder that refills
        # it (texts only) leaves the same count and no values, and the control would show no choice until rebuilt.
        if options == self._options and self.w.count() == len(options) and all(
                self.w.itemData(i) == o.value and self.w.itemText(i) == o.label for i, o in enumerate(options)):
            return
        self._options = list(options)
        self._rules = frozenset(i for i, o in enumerate(options) if o.separator or o.heading)
        self.w.clear()
        for option in options:
            if option.separator:
                self.w.insertSeparator(self.w.count())
                continue
            self.w.addItem(option.label, option.value)
            row = self.w.count() - 1
            if option.heading:
                # A caption row: neither enabled nor selectable (no flags at all), through the combo's own item data.
                self.w.setItemData(row, 0, Qt.UserRole - 1)
                continue
            if option.tip:
                self.w.setItemData(row, option.tip, Qt.ToolTipRole)
            if not option.enabled:
                # Greyed through the combo's own item data (the flags a QStandardItemModel keeps at ``UserRole - 1``),
                # never through a ``model().item()`` wrapper: a QStandardItem is no QObject, so the binding is never
                # told Qt freed it on the next refill, and the stale wrapper comes back for whatever Qt puts at that
                # address next — CI saw ``QWidget.event(QStandardItem)`` raised from ``ControlBand.event`` (§7.10 #7).
                self.w.setItemData(row, int(Qt.ItemFlag.ItemIsSelectable.value), Qt.UserRole - 1)

    def value(self):
        return self.w.currentData()

    def set_value(self, value) -> None:
        for i in range(self.w.count()):
            if i not in self._rules and self.w.itemData(i) == value:
                if self.w.currentIndex() != i:
                    self.w.setCurrentIndex(i)
                return
        # No entry holds the value. Filling the combo made its first row current, and when that row is a heading or a
        # separator it would show as the choice: show none instead.
        if self.w.currentIndex() in self._rules:
            self.w.setCurrentIndex(-1)
        if self._clear_unmatched and self.w.currentIndex() != -1:
            self.w.setCurrentIndex(-1)

    def shown(self):
        return self.w.currentData() if self.w.currentIndex() >= 0 and self.w.currentIndex() not in self._rules else None

    def connect(self, on_user_change) -> None:
        # A separator is never a choice: were one ever made current, it is not written as a user's.
        self.w.currentIndexChanged.connect(
            lambda i: None if i in self._rules else on_user_change(self.w.currentData()))


class _SegmentedAdapter:
    def __init__(self, seg) -> None:
        self.w = seg
        self._values: list = []

    def set_options(self, options: list[Option]) -> None:
        _refuse_separators("segmented control", options)
        _refuse_headings("segmented control", options)
        values = [o.value for o in options]
        if values != self._values:
            if self._values:
                raise ValueError("a segmented control's choices are fixed when it is built")
            for option in options:
                self.w.addSegment(text=option.label, data=option.value)
            self._values = values
        for i, option in enumerate(options):
            if hasattr(self.w, "setSegmentText"):
                self.w.setSegmentText(i, option.label)       # a count in the label follows its state
            self.w.setSegmentEnabled(i, option.enabled)
            self.w.setSegmentToolTip(i, option.tip)

    def value(self):
        return self.w.currentData()

    def set_value(self, value) -> None:
        if value in self._values and self.w.currentData() != value:
            self.w.setCurrentByData(value)

    def shown(self):
        return self.w.currentData()

    def connect(self, on_user_change) -> None:
        self.w.currentChanged.connect(lambda _i: on_user_change(self.w.currentData()))


class _CheckAdapter:
    def __init__(self, box: QCheckBox) -> None:
        self.w = box

    def set_options(self, _options) -> None:
        return

    def value(self) -> bool:
        return self.w.isChecked()

    def set_value(self, value) -> None:
        if self.w.isChecked() != bool(value):
            self.w.setChecked(bool(value))

    def shown(self) -> bool:
        # A switch's knob, not its checked flag: the knob is what the screen shows (``ToggleSwitch.checkStateSet``).
        knob = getattr(self.w, "knobPosition", None)
        if isinstance(knob, (int, float)):
            return knob >= 0.5
        return self.w.isChecked()

    def connect(self, on_user_change) -> None:
        self.w.toggled.connect(lambda on: on_user_change(bool(on)))


class _NumberAdapter:
    """A spin box. *real* makes its value a float, rounded to the places in force: a decimal number's, and a number
    whose places follow the store (:meth:`set_bounds`), which holds a float even while it shows none."""

    def __init__(self, spin, decimals: int = 0, *, real: bool = False) -> None:
        self.w = spin
        self._decimals = decimals
        self._real = real or bool(decimals)

    def _cast(self, value):
        return round(float(value), self._decimals) if self._real else int(value)

    def set_options(self, _options) -> None:
        return

    def set_bounds(self, minimum: float, maximum: float, decimals: int) -> None:
        """Range and places read from the store: the places first (``setDecimals`` re-rounds the range), then the
        range, so the value set after them is clamped to the range it now has. Each is set only when it changes:
        ``setDecimals`` rewrites the box's text, which would drop a number being typed on any refresh."""
        if hasattr(self.w, "setDecimals") and self.w.decimals() != decimals:
            self.w.setDecimals(decimals)
        self._decimals = decimals
        if (self.w.minimum(), self.w.maximum()) != (minimum, maximum):
            self.w.setRange(minimum, maximum)

    def set_step(self, step) -> None:
        self.w.setSingleStep(step if isinstance(step, float) else max(1, int(step)))

    def value(self):
        return self._cast(self.w.value())

    def set_value(self, value) -> None:
        if value is not None and self.w.value() != value:
            self.w.setValue(value)

    def shown(self):
        return self._cast(self.w.value())

    def connect(self, on_user_change) -> None:
        self.w.valueChanged.connect(lambda value: on_user_change(self._cast(value)))


class _TextAdapter:
    def __init__(self, edit: QLineEdit, spec: ControlSpec) -> None:
        self.w = edit
        self._to = spec.to_text or (lambda v: "" if v is None else str(v))
        self._from = spec.from_text or (lambda s: s)
        self._commit = spec.commit

    def set_options(self, _options) -> None:
        return

    def value(self):
        return self._from(self.w.text())

    def set_value(self, value) -> None:
        # Text a person is typing and has not committed yet wins over a refresh another control's change set off:
        # re-reading the state into the field would erase it mid-word (Qt sets ``isModified`` on typing only).
        if self.w.isModified() and self._commit not in ("change", "set"):
            return
        text = self._to(value)
        if self.w.text() != text:
            self.w.setText(text)

    def shown(self):
        return self._from(self.w.text())

    def differs(self, stored) -> bool:
        """Whether the field shows something other than *stored*, compared as the field's text: the text *stored* is
        drawn as against the text on screen. Compared as values, a blank field and a state with nothing in it differ
        whenever the two spell "nothing" differently (``nan`` read from a blank limit against ``None``, or ``nan``
        against itself), and every press then wrote the blank back into the state."""
        return self.w.text() != self._to(stored)

    def mark_committed(self) -> None:
        """What the field shows is the state's now (the binder flushed it before a press)."""
        self.w.setModified(False)

    def connect(self, on_user_change) -> None:
        def committed() -> None:
            self.w.setModified(False)           # what was typed is the state's now
            on_user_change(self.value())
        if self._commit == "change":
            self.w.textEdited.connect(lambda _t: on_user_change(self.value()))
        elif self._commit == "set":
            self.w.textChanged.connect(lambda _t: on_user_change(self.value()))
        elif self._commit == "enter":
            self.w.returnPressed.connect(committed)
        else:
            self.w.editingFinished.connect(committed)


class _FitPlaceholder(QObject):
    """Keeps a text field as wide as its placeholder (``extra["size_to_placeholder"]``): the field's width is the band's to give
    and a band narrower than the placeholder cut it ("Well, track or lineage…" in 119 px of 140). The width is measured
    again whenever the field's font or style changes, because a phone's type scale is applied after the field is built."""

    _EVENTS = (QEvent.Show, QEvent.FontChange, QEvent.StyleChange, QEvent.Polish)

    def __init__(self, edit) -> None:
        super().__init__(edit)
        self._edit = edit
        edit.installEventFilter(self)
        self._fit()

    def _fit(self) -> None:
        from ui.metrics import text_width

        # The width the style gives a line edit for that text: its frame, padding and text margins included. In a
        # band's form the row gives the width (``control_band_form.IN_FORM_PROPERTY``).
        from widgets.control_band_form import IN_FORM_PROPERTY

        need = 0 if self._edit.property(IN_FORM_PROPERTY) else text_width(self._edit, self._edit.placeholderText())
        if self._edit.minimumWidth() != need:
            self._edit.setMinimumWidth(need)

    def eventFilter(self, obj, event) -> bool:  # noqa: N802 — Qt naming
        if event.type() in self._EVENTS:
            self._fit()
        return False


class _PageRowAdapter:
    """A row that opens a page: its label and its summary kept apart (``widgets.summary_button``); its value is its
    summary, and pressing it is its command."""

    def __init__(self, btn: QToolButton, label: str) -> None:
        self.w = btn
        self._label = label
        self._summary = ""

    def set_options(self, _options) -> None:
        return

    def value(self) -> str:
        return self._summary

    def set_value(self, summary) -> None:
        self._summary = str(summary or "")
        # Kept as a caption and a value (``widgets.summary_button``): the band draws the caption above the button, an
        # inspector page or the phone's sheet in a column of its own (design tracker P12).
        set_summary(self.w, self._label, self._summary)

    def shown(self) -> str:
        return self._summary

    def connect(self, on_user_change) -> None:
        self.w.clicked.connect(lambda _=False: on_user_change(None))


class _ActionAdapter:
    def __init__(self, btn: QPushButton) -> None:
        self.w = btn

    def set_options(self, _options) -> None:
        return

    def value(self):
        return None

    def set_value(self, _value) -> None:
        return

    def shown(self):
        return None

    def connect(self, on_user_change) -> None:
        self.w.clicked.connect(lambda _=False: on_user_change(None))


class _PathAdapter:
    """A ``widgets.path_field.PathField``: its value is its path, its change signal ``changed``."""

    def __init__(self, field) -> None:
        self.w = field

    def set_options(self, _options) -> None:
        return

    def value(self) -> str:
        return self.w.path()

    def set_value(self, value) -> None:
        path = str(value or "")
        if self.w.path() != path:
            self.w.set_path(path)

    def shown(self) -> str:
        return self.w.path()

    def connect(self, on_user_change) -> None:
        self.w.changed.connect(lambda: on_user_change(self.w.path()))


class _RangeWidget(QWidget):
    """A low and a high bound: two number boxes."""

    def __init__(self, spec: ControlSpec, parent: QWidget | None) -> None:
        from widgets.spin_box import SpinBox

        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(theme.Spacing.xs)
        self.low, self.high = SpinBox(self), SpinBox(self)
        for box in (self.low, self.high):
            box.setRange(spec.minimum, spec.maximum)
            lay.addWidget(box)


class _RangeAdapter:
    def __init__(self, widget: _RangeWidget) -> None:
        self.w = widget

    def set_options(self, _options) -> None:
        return

    def value(self) -> tuple[int, int]:
        return int(self.w.low.value()), int(self.w.high.value())

    def set_value(self, value) -> None:
        if value is None:
            return
        low, high = value
        for box, v in ((self.w.low, low), (self.w.high, high)):
            if box.value() != v:
                box.blockSignals(True)      # the binder already blocks the range's own signals; these are its parts
                box.setValue(v)
                box.blockSignals(False)

    def shown(self) -> tuple[int, int]:
        return self.value()

    def connect(self, on_user_change) -> None:
        for box in (self.w.low, self.w.high):
            box.valueChanged.connect(lambda _v: on_user_change(self.value()))


class _MultiAdapter:
    """Any subset of a list: a ``widgets.multi_select.MultiSelect`` — check rows under All / None. A setting is never a
    checkable action in a menu (``tests/test_a_menu_holds_commands_only.py``)."""

    def __init__(self, widget) -> None:
        self.w = widget
        self._options: list[Option] = []

    def set_options(self, options: list[Option]) -> None:
        _refuse_separators("multi-select", options)
        if options == self._options:
            return
        from widgets.multi_select import Heading

        chosen = set(self.w.checked())
        self._options = list(options)
        entries = [o for o in options if not o.heading]
        self.w.setItems([Heading(o.label) if o.heading else (o.value, o.label) for o in options],
                        [o.value for o in entries if o.value in chosen])
        for box, option in zip(self.w.boxes(), entries):
            box.setEnabled(option.enabled)
            box.setToolTip(option.tip)

    def value(self) -> frozenset:
        return frozenset(self.w.checked())

    def set_value(self, value) -> None:
        chosen = frozenset(value or ())
        if frozenset(self.w.checked()) != chosen:
            self.w.setChecked(list(chosen))

    def shown(self) -> frozenset:
        return frozenset(self.w.checked())

    def connect(self, on_user_change) -> None:
        self.w.changed.connect(lambda keys: on_user_change(frozenset(keys)))


# ── one builder per kind ─────────────────────────────────────────────────────

class _OpeningCombo(QComboBox):
    """A choice that says when its popup is about to open (``popupAboutToShow``), for ``refresh_on_open``: the binder
    re-lists it then. A subclass, because Qt calls ``showPopup`` itself from a click and a patched instance would not
    be reached."""

    popupAboutToShow = Signal()

    def showPopup(self) -> None:                        # type: ignore[override]
        self.popupAboutToShow.emit()
        super().showPopup()


class _OpeningLabeledCombo(LabeledComboBox):
    """:class:`_OpeningCombo` for a choice that sizes to its current entry (``compact``)."""

    popupAboutToShow = Signal()

    def showPopup(self) -> None:                        # type: ignore[override]
        self.popupAboutToShow.emit()
        super().showPopup()


def _opening_combo(spec: ControlSpec, label: str, parent: QWidget | None) -> QComboBox:
    if spec.compact:
        box = _OpeningLabeledCombo(label, parent)
        box.setLabelShown(False)
        return box
    return _OpeningCombo(parent)


def build_control(spec: ControlSpec, parent: QWidget | None, *, in_inspector: bool = False, store=None,
                  inspector_row: bool = False):
    """``(widget, adapter)`` for *spec*: a widget of its kind, its constant attributes set; its values, options and
    state are the binder's to fill. A segmented control's segments are made here, from *store*, because they are
    fixed once built and a home sizes the control as it is added (a band makes it compact).

    *inspector_row* is a row of an inspector page or of the phone's Controls sheet (the design's inspector row):
    there a single on/off setting — a check box or a switch — is a switch with its caption on the left and the track
    at the right edge (``ToggleSwitch(trailing=True)``; the binding is the same, only the widget differs), and a row
    that opens a page is drawn as a list row (``widgets.list_row``). Elsewhere — a form card, a dialog, a band — a
    check box stays a check box ("checkbox in a form, switch in an inspector row")."""
    kind = spec.kind
    label = spec.label_for(store)
    if kind == k.CHOICE:
        if spec.refresh_on_open:
            w = _opening_combo(spec, label, parent)
        elif spec.compact:
            from widgets.labeled_combo import unlabelled
            w = unlabelled(label, parent)
        else:
            w = QComboBox(parent)
        # A choice held narrower than its entry writes it shortened with an ellipsis rather than clipped mid-word.
        from widgets.elided_combo import elide_text
        elide_text(w)
        adapter = _ComboAdapter(w, clear_unmatched=bool(spec.extra.get("clear_unmatched")))
    elif kind == k.SEGMENTED:
        from widgets.segmented_control import SegmentedControl
        w = SegmentedControl(parent)
        if inspector_row:
            w.setCollapsible(True)       # a row narrower than its segments shows one pop-up of them (#1388 phone-sheet tracker row P10)
        adapter = _SegmentedAdapter(w)
        if store is not None:
            adapter.set_options(spec.options_for(store))
    elif kind == k.TABS:
        from widgets.view_tabs import ViewTabs
        w = ViewTabs(parent)
        adapter = _WidgetAdapter(w)
        if store is not None:
            adapter.set_options(spec.options_for(store))
    elif kind == k.CHECKBOX and not inspector_row:
        w = QCheckBox(label, parent)
        adapter = _CheckAdapter(w)
    elif kind in (k.SWITCH, k.CHECKBOX):
        from widgets.toggle_switch import ToggleSwitch
        w = ToggleSwitch(label, parent, trailing=inspector_row)
        adapter = _CheckAdapter(w)
    elif kind == k.NUMBER:
        from widgets.spin_box import DoubleSpinBox, SpinBox
        # Places and a minimum read from the store are read now when there is a store, else left to the binder's first
        # refresh (``Binder._refresh_one`` sets them on every refresh, before the value).
        places = spec.decimals_for(store) if store is not None or not callable(spec.decimals) else 0
        real = callable(spec.decimals) or bool(spec.decimals)
        if real:
            w = DoubleSpinBox(parent)
            w.setDecimals(places)
        else:
            w = SpinBox(parent)
        if store is not None or not callable(spec.minimum):
            w.setRange(spec.minimum_for(store), spec.maximum)
        else:
            w.setMaximum(spec.maximum)
        if not callable(spec.step):
            w.setSingleStep(spec.step)
        adapter = _NumberAdapter(w, places, real=real)
    elif kind == k.TEXT:
        w = QLineEdit(parent)
        w.setPlaceholderText(spec.placeholder)
        if spec.extra.get("size_to_placeholder"):
            _FitPlaceholder(w)
        adapter = _TextAdapter(w, spec)
    elif kind == k.PATH:
        from widgets.path_field import PathField, folder_picker
        w = PathField(label, pick=spec.extra.get("pick") or folder_picker(label),
                      validator=spec.extra.get("validator"), parent=parent)
        adapter = _PathAdapter(w)
    elif kind == k.RANGE:
        w = _RangeWidget(spec, parent)
        adapter = _RangeAdapter(w)
    elif kind == k.MULTI:
        from widgets.multi_select import MultiSelect
        w = MultiSelect(parent, empty_text=spec.extra.get("empty_text", "Nothing to choose from."))
        adapter = _MultiAdapter(w)
    elif kind == k.PAGE_ROW:
        from widgets.control_band_form import PANEL_PROPERTY, PANEL_ROW
        w = buttons.tool_button(parent)
        w.setToolButtonStyle(Qt.ToolButtonTextOnly)
        # A row that opens a page, wherever it is: the phone sheet's form lays it out as one (caption in the label
        # column, its value and › in the row).
        w.setProperty(PANEL_PROPERTY, PANEL_ROW)
        if in_inspector:
            w.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            w.setProperty("inspectorRow", True)
        if inspector_row:
            from widgets.list_row import make_list_row
            make_list_row(w, hairline=False)                # the inspector row under it draws the hairline
        adapter = _PageRowAdapter(w, label)
        adapter.set_value("")
    elif kind == k.ACTION:
        # On an inspector page a command may sit on a captioned row (``extra["row_caption"]``: *Order*, then a
        # *Reset* button at the row's right, ``extra["row_button"]``); its accessible name stays its whole label.
        text = spec.extra.get("row_button", label) if inspector_row and spec.extra.get("row_caption") else label
        w = buttons.button(text, spec.button, parent)
        if text != label:
            w.setAccessibleName(label)
        adapter = _ActionAdapter(w)
    else:  # spec validation makes this unreachable
        raise ValueError(f"no builder for {kind!r}")
    # A property, never the object name: the theme styles some of these widgets by theirs (``#ToggleSwitch``), and a
    # renamed one loses its look.
    w.setProperty("specId", spec.id)
    if kind not in (k.CHECKBOX, k.SWITCH, k.ACTION, k.PAGE_ROW, k.PATH):
        w.setAccessibleName(label)
    if spec.extra.get("fixed_width"):
        w.setFixedWidth(int(spec.extra["fixed_width"]))
    if spec.max_width:
        theme.hold_desk_ceiling(w, spec.max_width)      # scaled with the type, never under the touch floor
    tip = spec.tooltip if isinstance(spec.tooltip, str) else ""
    if tip:
        w.setToolTip(tip)
    return w, adapter


def _register(ctx_widgets, spec: ControlSpec, widget: QWidget) -> None:
    if ctx_widgets is not None and spec.registry:
        ctx_widgets.register(spec.registry, widget)


def _groups(specs: Sequence[ControlSpec], loose: Collection[str] = ()) -> list[list[ControlSpec]]:
    """*specs* in page order, those sharing a group gathered at the place of the first. A group named in *loose* is
    not gathered: each of its specs stands alone, where it is."""
    out: list[list[ControlSpec]] = []
    index: dict[str, list[ControlSpec]] = {}
    for spec in specs:
        name = "" if spec.place.group in loose else spec.place.group
        if name and name in index:
            index[name].append(spec)
            continue
        run = [spec]
        out.append(run)
        if name:
            index[name] = run
    return out


# ── the homes ────────────────────────────────────────────────────────────────

#: The fewest characters a pop-up in an inspector row is sized for: it gives way to its row rather than holding the
#: row as wide as its longest entry (the full entries are in its list when it opens).
ROW_COMBO_CHARS = 8


def fit_to_row(widget: QWidget) -> None:
    """Let *widget* (or each pop-up inside it) take the width its row gives it rather than its longest entry's: a
    pop-up sized to its entries held a phone's Controls sheet several hundred pixels wider than the screen (Scatter's
    channel and property pop-ups, 838 px in a 432 px sheet)."""
    from widgets.elided_combo import elide_text

    combos = [widget] if isinstance(widget, QComboBox) else widget.findChildren(QComboBox)
    for combo in combos:
        elide_text(combo)          # narrower than its entries now, so it writes them shortened with an ellipsis
        combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        combo.setMinimumContentsLength(ROW_COMBO_CHARS)
        combo.setSizePolicy(QSizePolicy.Expanding, combo.sizePolicy().verticalPolicy())


def _stretches(widget: QWidget) -> bool:
    """Whether *widget* takes whatever width its row gives it."""
    return widget.sizePolicy().horizontalPolicy() in (
        QSizePolicy.Expanding, QSizePolicy.MinimumExpanding, QSizePolicy.Ignored)


class ColumnRows:
    """The rows of an inspector page, over a plain column (a ``QVBoxLayout`` an inspector panel fills) — on the desk
    inspector and in the phone's Controls sheet alike, which show the same pages.

    Each row (``add_row``) is the design's inspector row: the caption on the left, on one line and cut short with an
    ellipsis rather than wrapped when the row is narrow (its whole text then its tooltip), the captions of the rows
    one column as wide as the widest while there is room (``widgets.elided_label.CaptionColumn``), and the control on
    the right, taking the rest of the width — a pop-up never asks for more than its row has (:func:`fit_to_row`). A
    control that does not stretch sits at the row's right edge. A hairline divides each row from the next (the
    ``InspectorRow`` rule of ``ui.component_qss``). A row with no caption is its control alone: a switch, which
    carries its caption on its own left (``ToggleSwitch(trailing=True)``), a row that opens a page, a list of
    check rows, a button.

    *inspector* (``True``) is what :func:`render_rows` reads to draw a single on/off setting as a switch and a group
    of them as a list of check rows; a window that is no inspector page (Analyze's background map) passes ``False``
    and keeps its check boxes.
    """

    def __init__(self, parent: QWidget, layout, *, inspector: bool = True) -> None:
        from widgets.elided_label import CaptionColumn

        self._parent = parent
        self._layout = layout
        self.inspector = inspector
        self._captions = CaptionColumn()

    def add_row(self, caption: str, *widgets: QWidget) -> QWidget:
        from ui import text_roles
        from widgets.elided_label import ElidedLabel

        row = QWidget(self._parent)
        row.setObjectName("InspectorRow")
        row.setAttribute(Qt.WA_StyledBackground, True)          # its hairline is a style-sheet border
        lay = QHBoxLayout(row)
        lay.setContentsMargins(0, theme.Spacing.xs, 0, theme.Spacing.xs)
        lay.setSpacing(theme.Spacing.md)
        for w in widgets:
            w.setParent(row)
            fit_to_row(w)
        if not caption:
            # The control alone: a switch, a page row or a check list fills the row; a button reads from the left.
            for w in widgets:
                lay.addWidget(w, 1 if _stretches(w) else 0)
            if not any(_stretches(w) for w in widgets):
                lay.addStretch(1)
            self._layout.addWidget(row)
            return row
        label = ElidedLabel(caption, row)
        label.setProperty("textRole", text_roles.LABEL)
        label.setBuddy(widgets[0])
        # The page's captions are one column, as wide as the widest while the row has room, so the controls start at
        # one edge; a row short of room cuts its caption short rather than its control. A control that does not
        # stretch sits at the row's right edge.
        self._captions.add(label)
        lay.addWidget(label, 0, Qt.AlignVCenter)
        controls = QHBoxLayout()
        controls.setContentsMargins(0, 0, 0, 0)
        controls.setSpacing(theme.Spacing.sm)
        if not any(_stretches(w) for w in widgets):
            controls.addStretch(1)
        for w in widgets:
            controls.addWidget(w, 1 if _stretches(w) else 0)
        lay.addLayout(controls, 1)
        self._layout.addWidget(row)
        return row


def render_band(band, specs: Sequence[ControlSpec], binder: Binder, *, registry=None,
                group_visible: dict[str, Callable[[Any], bool]] | None = None,
                group_titles: dict[str, str] | None = None) -> dict[str, Bound]:
    """Render *specs* into *band* (a ``ControlBand``, or a slot of one), each with its label above it. Returns the
    bound controls by spec id; the band item each sits in is what the binder shows and hides.

    *group_titles* names, by group, a heading the band's form stands above that group's shown rows
    (``widgets.control_band_form``). A titled group is no flow item: its controls are added one by one, in page order,
    so the row looks as it would with no group."""
    from widgets.control_band_form import HEADING_PROPERTY
    from widgets.labelled_field import LabelledField

    out: dict[str, Bound] = {}
    titles = group_titles or {}
    for run in _groups(specs, loose=titles):
        if len(run) == 1:
            spec = run[0]
            widget, adapter = build_control(spec, None, store=binder.store)
            _register(registry, spec, widget)
            if spec.kind == k.ACTION:                        # a command goes in the band's action zone
                band.add_action(widget)
                out[spec.id] = binder.attach(spec, widget, adapter, home=k.BAND)
                continue
            label = ("" if spec.label_hidden or spec.kind in (k.CHECKBOX, k.PAGE_ROW)
                     else spec.label_for(binder.store))
            item = (band.add_scope(label, widget, trailing=True) if spec.trailing    # a band slot takes no pin
                    else band.add_scope(label, widget))
            if spec.place.group in titles:
                item.setProperty(HEADING_PROPERTY, titles[spec.place.group])
            caption = None
            if item is not widget:
                from PySide6.QtWidgets import QLabel
                caption = next((c for c in item.findChildren(QLabel) if c.text() == label), None) if label else None
            out[spec.id] = binder.attach(spec, widget, adapter, item=item if item is not widget else None,
                                         label=caption, home=k.BAND)
            continue
        parts, members = [], []
        for spec in run:
            widget, adapter = build_control(spec, None, store=binder.store)
            _register(registry, spec, widget)
            part = LabelledField(spec.label_for(binder.store), widget)
            parts.append(part)
            bound = binder.attach(spec, widget, adapter, item=part, label=part.label(), home=k.BAND)
            members.append(bound)
            out[spec.id] = bound
        item = band.add_scope("", *parts)
        binder.attach_group(item, members, (group_visible or {}).get(run[0].place.group))
    return out


def render_rows(host, specs: Sequence[ControlSpec], binder: Binder, *, registry=None, home: str = "") -> dict:
    """Render *specs* as rows of *host* (anything with ``add_row(caption, *widgets) -> QWidget``): an inspector
    page's section. A group is one row, captioned by its first member's label unless that is hidden.

    A host that is an inspector page (its ``inspector`` attribute is true: :class:`ColumnRows`) gets the design's
    inspector rows (``build_control(inspector_row=True)``): a single on/off setting is a switch on the right of its
    caption, and a group made only of check boxes is a list of check rows under All / None
    (:func:`render_check_list`). Any other host — a form card, a dialog's body — keeps check boxes."""
    inspector = bool(getattr(host, "inspector", False))
    out: dict[str, Bound] = {}
    runs = _groups(specs)
    if inspector:
        runs = [part for run in runs for part in _split_trailing_switches(run)]
    for run in runs:
        if inspector and len(run) > 1 and all(spec.kind == k.CHECKBOX for spec in run):
            rows, bound = render_check_list(None, run, binder, registry=registry, home=home)
            row = host.add_row("", rows)
            binder.attach_group(row, list(bound.values()))
            out.update(bound)
            continue
        built = []
        for spec in run:
            widget, adapter = build_control(spec, None, in_inspector=True, store=binder.store,
                                            inspector_row=inspector)
            _register(registry, spec, widget)
            built.append((spec, widget, adapter))
        first = run[0]
        caption = ("" if first.label_hidden or first.kind in (k.CHECKBOX, k.SWITCH, k.ACTION, k.PAGE_ROW)
                   else first.label_for(binder.store))
        if inspector and first.kind == k.ACTION and first.extra.get("row_caption"):
            caption = first.extra["row_caption"]
        row = host.add_row(caption, *[w for _s, w, _a in built])
        # The row's caption, kept on the first member's record: the measured checks read it, and a label read from the
        # store re-captions the row.
        caption_label = _caption_of(row, caption) if caption else None
        members = []
        for spec, widget, adapter in built:
            label = caption_label if spec is first else None
            bound = binder.attach(spec, widget, adapter, label=label, home=home or spec.place.home)
            members.append(bound)
            out[spec.id] = bound
        binder.attach_group(row, members)
    return out


def _split_trailing_switches(run: list[ControlSpec]) -> list[list[ControlSpec]]:
    """On an inspector page, a switch or check box that follows another control in its group gets a row of its own:
    a switch carries its caption in itself and fills its row (the design's inspector row), so squeezed beside a
    segmented control its caption was cut short (*Spread across FOVs* beside *SEM | SD*, 153 of the 171 px it needs on
    a phone). One that leads its group keeps the row with what follows it (*Rim focus* and its percentage)."""
    if len(run) < 2 or all(spec.kind == k.CHECKBOX for spec in run):
        return [run]
    parts: list[list[ControlSpec]] = [[run[0]]]
    for spec in run[1:]:
        if spec.kind in (k.SWITCH, k.CHECKBOX):
            parts.append([spec])
            parts.append([])
        else:
            parts[-1].append(spec)
    return [part for part in parts if part]


def render_check_list(parent: QWidget | None, specs: Sequence[ControlSpec], binder: Binder, *, registry=None,
                      home: str = "") -> tuple[QWidget, dict[str, Bound]]:
    """A list of on/off items from check-box *specs* (the user's decision for Layers and the like): an *All* / *None*
    pair, then one row per spec, its label on the left and a small check box on the right
    (``widgets.check_row.CheckList``). Each row is bound like a check box — the same adapter, the same state — and
    All / None tick every row that can be ticked, each written as the user's change. Returns ``(list, {id: Bound})``;
    the caller adds the list to its page (a hand-built page calls this and adds the widget to its layout)."""
    from widgets.check_row import CheckList

    rows = CheckList(parent)
    # All / None tick every row through its own ``toggled`` inside one batch of the binder, written as one change when
    # it ends: written row by row, a page whose writes redraw drew itself once per row.
    rows.setBatch(binder.batch)
    out: dict[str, Bound] = {}
    for spec in specs:
        if spec.kind != k.CHECKBOX:
            raise ValueError(f"a check list holds check boxes, not a {spec.kind}: {spec.id}")
        box = rows.add_row(spec.label_for(binder.store))
        box.setProperty("specId", spec.id)
        tip = spec.tooltip if isinstance(spec.tooltip, str) else ""
        if tip:
            box.setToolTip(tip)
        _register(registry, spec, box)
        out[spec.id] = binder.attach(spec, box, _CheckAdapter(box), home=home or spec.place.home)
    return rows, out


def _caption_of(row, caption: str) -> QWidget | None:
    """The label a rows host drew *caption* in: the row itself when it is that label, else its child of that text."""
    from PySide6.QtWidgets import QLabel

    if isinstance(row, QLabel) and row.text() == caption:
        return row
    if not isinstance(row, QWidget):
        return None
    return next((lab for lab in row.findChildren(QLabel) if lab.text() == caption), None)


def render_form(grid, specs: Sequence[ControlSpec], binder: Binder, *, registry=None) -> dict[str, Bound]:
    """Render *specs* into a ``FormGrid``: the label in the label column, the field beside it, the help under it."""
    out: dict[str, Bound] = {}
    for run in _groups(specs):
        built = []
        for spec in run:
            widget, adapter = build_control(spec, None, store=binder.store)
            _register(registry, spec, widget)
            built.append((spec, widget, adapter))
        first = run[0]
        if len(run) == 1 and first.kind in (k.CHECKBOX, k.ACTION, k.PAGE_ROW, k.PATH):   # each labels itself
            grid.add_wide(built[0][1])
            out[first.id] = binder.attach(first, built[0][1], built[0][2], home=k.CARD)
            continue
        label = grid.add_row(first.label_for(binder.store), *[w for _s, w, _a in built], help=first.help)
        members = []
        for spec, widget, adapter in built:
            bound = binder.attach(spec, widget, adapter, label=label, home=first.place.home)
            members.append(bound)
            out[spec.id] = bound
        # A form row's label is the grid's own widget beside the fields: hidden with them.
        binder.attach_group(label, members)
    return out


def render_foot(parent: QWidget, specs: Sequence[ControlSpec], binder: Binder, *, registry=None):
    """A foot row from action specs: the one primary at the right, made the **default** so Enter does it, the
    others to its left in page order. Returns ``(row, {id: Bound})``; the row is ``ui.dialog_chrome.footer``'s."""
    from ui import dialog_chrome

    primaries = [s for s in specs if s.kind == k.ACTION and s.button == k.PRIMARY]
    if len(primaries) > 1:
        raise ValueError("a foot row has one primary action: " + ", ".join(s.id for s in primaries))
    out: dict[str, Bound] = {}
    primary_widget = None
    others = []
    for spec in specs:
        widget, adapter = build_control(spec, None, store=binder.store)
        _register(registry, spec, widget)
        out[spec.id] = binder.attach(spec, widget, adapter, home=k.DIALOG_FOOT)
        if spec in primaries:
            primary_widget = widget
        else:
            if isinstance(widget, QPushButton):
                widget.setAutoDefault(False)     # Enter is the primary's, never the first button in the chain
            others.append(widget)
    row = dialog_chrome.footer(parent, primary_widget, *others)
    return row, out


def render_actions(specs: Sequence[ControlSpec], binder: Binder, *, registry=None) -> list[QWidget]:
    """Build action specs as buttons for a foot row the page already owns (``datasets.core.tool_page.foot_row``'s
    ``before`` / ``after``), each attached to *binder*. A primary here is refused: the row's own primary is the
    default, and Enter does it."""
    out = []
    for spec in specs:
        if spec.kind != k.ACTION:
            raise ValueError(f"{spec.id} is a {spec.kind}, not an action")
        if spec.button == k.PRIMARY:
            raise ValueError(f"{spec.id}: the foot row owns the one primary; build it with render_foot")
        widget, adapter = build_control(spec, None, store=binder.store)
        if isinstance(widget, QPushButton):
            widget.setAutoDefault(False)
        _register(registry, spec, widget)
        binder.attach(spec, widget, adapter, home=k.DIALOG_FOOT)
        out.append(widget)
    return out


def render_action_row(specs: Sequence[ControlSpec], binder: Binder, *, parent: QWidget | None = None,
                      registry=None, right: bool = False, keep: Sequence[str] = (),
                      overflow_first: Sequence[str] = ()):
    """Action specs as **one row**: their buttons, built as :func:`render_actions` builds them, in an
    :class:`~widgets.overflow_row.OverflowRow` — on one line at any width, the ones that do not fit in a ⋯ menu at
    its end. Returns ``(row, buttons)``, the buttons in spec order.

    This is the row every page's buttons go in, so a rule about rows of buttons (one line, which leaves first, what a
    phone does with them) is a change to ``OverflowRow`` and reaches every row at once. A page that laid the list from
    :func:`render_actions` into a box layout of its own had to be converted by hand each time such a rule changed.
    *right*: the buttons sit at the row's right end. *keep*: spec ids that never leave the row. *overflow_first*:
    spec ids that are the first to leave it (a destructive command)."""
    from widgets.overflow_row import OverflowRow

    ids = {spec.id for spec in specs}
    unknown = sorted((set(keep) | set(overflow_first)) - ids)
    if unknown:
        # A renamed spec would otherwise drop out of keep / overflow_first in silence: Export… no longer kept.
        raise ValueError("render_action_row: no spec in this row has the id " + ", ".join(unknown))
    buttons = render_actions(specs, binder, registry=registry)
    row = OverflowRow(parent, right=right)
    for spec, button in zip(specs, buttons):
        row.add(button, keep=spec.id in keep, overflow_first=spec.id in overflow_first)
    return row, buttons


class _WidgetAdapter:
    """A hand-built widget that offers ``bindingAdapter() -> (getter, setter, change_signal)`` (``StyledSlider``,
    ``ChipGroup``, ``Stepper``, ``RailNav``, ``MultiSelectButton``…), driven by the binder like any spec-built control;
    when the spec has ``options`` and the widget offers ``bindingSetOptions``, the binder lists them too."""

    def __init__(self, widget) -> None:
        self.w = widget
        self._get, self._set, self._signal = widget.bindingAdapter()

    def set_options(self, options) -> None:
        """A widget that lists entries offers ``bindingSetOptions(options)``; one that does not has no options to
        manage (a slider), and the page keeps filling it."""
        setter = getattr(self.w, "bindingSetOptions", None)
        if callable(setter):
            setter(options)

    def value(self):
        return self._get()

    def set_value(self, value) -> None:
        if value is not None and self._get() != value:
            self._set(value)

    def shown(self):
        return self._get()

    def set_bounds(self, minimum: float, maximum: float, decimals: int) -> None:
        """A number whose range and places follow the store: forwarded to the widget's ``bindingSetBounds``
        (``Stepper``); a widget without one keeps the bounds it was built with."""
        setter = getattr(self.w, "bindingSetBounds", None)
        if callable(setter):
            setter(minimum, maximum, decimals)

    def connect(self, on_user_change) -> None:
        self._signal.connect(lambda *_a: on_user_change(self._get()))


def adopt(spec: ControlSpec, widget: QWidget, binder: Binder, *, item: QWidget | None = None, registry=None,
          label: QWidget | None = None) -> Bound:
    """Bind a widget the page built itself — a kind the builder has no widget for (a slider, a colour map picker) —
    to *spec* through its ``bindingAdapter()``, so the binder fills it, keeps it on its state and writes the user's
    changes exactly as it does a spec-built control. The spec still says what the control is; only the widget is
    the page's."""
    if not hasattr(widget, "bindingAdapter"):
        raise TypeError(f"{type(widget).__name__} offers no bindingAdapter(); give the spec a kind the builder renders")
    _register(registry, spec, widget)
    widget.setProperty("specId", spec.id)
    return binder.attach(spec, widget, _WidgetAdapter(widget), item=item, label=label)
