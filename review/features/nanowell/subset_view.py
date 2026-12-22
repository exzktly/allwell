"""The Nanowells page's *Subset* control and its editor: which nanowells every view draws.

The band carries a combo with the Starting cells presets the page has always offered (*All nanowells*, *Starting
cells ≥1*, *1*, *1–2*, *≥2*) and *Custom subset…*, and an **Edit…** button that shows the editor under the band.
The editor holds any number of conditions — a field (the cells at the start, a metric, the ring or distance from the
centre, the address, the imaging field), the timepoint a per-timepoint field is read at, a comparison and its
value(s) — and whether a nanowell must meet *all* of them or *any*. Edits change only the conditions written in
the editor, and the line under them says they are not applied yet; **Apply** makes them the page's subset (one
redraw), **Reset** puts back the subset in use. A draft that is not a subset (a range upside down, a tile condition
with no tile) says why, and Apply waits until it is fixed.

Every control writes through :mod:`.controller`; nothing here filters. The editor is a panel in the page, never a
dialog, so nothing modal is reached from it.
"""

from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace

from PySide6.QtWidgets import (
    QComboBox, QFrame, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout,
    QWidget,
)

from review.core import inspector_pages, inspector_panels, inspector_service
from review.features.nanowell import controller as nwc
from review.features.nanowell import starting_cells_compute as sc
from review.features.nanowell import subset_compute as ss
from review.features.nanowell.distribution_compute import is_volume
from review.features.nanowell import _subset_controls as subset_controls
from review.features.nanowell._subset_controls import UNSAVED_LABEL, SubsetDraft, SubsetStore  # noqa: F401
from ui.page_chrome import ActionRow
from ui import theme
from widgets.list_row import literal_ampersands
from widgets.summary_button import set_summary
from ui.controls.binding import Binder
from ui.controls.build import ColumnRows, build_control
from widgets.spin_box import DoubleSpinBox
from ui import text_roles
from ui import buttons

#: The combo's entries: the Starting cells presets as the band names them, then the editor.
_PRESET_LABELS = {"any": "All nanowells", "occupied": "Starting cells ≥1 (occupied)",
                  "single": "Starting cells 1 (single cell)", "one_two": "Starting cells 1–2",
                  "two_plus": "Starting cells ≥2"}
CUSTOM_LABEL = "Custom subset…"
#: The combo's data for a saved subset is this prefix and its name.
SAVED_PREFIX = "saved:"
#: The widest a bound can be typed: far beyond any count, ring, distance or intensity a plate holds.
_LIMIT = 1e9
_DECIMALS = 3
_START_LIMIT = 999
#: The characters a combo in the editor makes room for before eliding (its list still shows every entry in full). A
#: combo sizes to its longest entry by default — a metric's whole name — which made one condition wider than a phone.
_COMBO_CHARS = 12
#: The band row that opens the editor, and the title of its page.
CONDITIONS_TITLE = "Conditions"

_SUBSET_TIP = ("Which nanowells every view draws and summarises. The presets keep the nanowells that held this "
               "many cells at the Baseline; Custom subset… and Edit… build any combination of conditions — starting "
               "cells, a metric at a timepoint, the ring or distance from the centre, the address, the imaging "
               "field. Every figure states how many nanowells it kept; the Array view dims the others instead of "
               "hiding them, and Save nanowell data… keeps every row and flags them.\n"
               "For clonality, use the Earliest baseline: a count taken later may follow a division.")
_EDIT_TIP = "Show the subset's conditions: add, change or remove any of them, and name and save the subset."
_APPLY_TIP = "Use the conditions as written: every view redraws with them."
_NAMES_TIP = "Save the subset in use under the name typed, rename the saved subset in use, or delete it."
_RESET_TIP = "Put back the conditions of the subset in use, discarding the edits not applied."
_FIELD_TIP = ("What the condition tests: the cells at the start (the count at the Baseline), a metric, where the "
              "nanowell sits in its array, the imaging field it was cut from, or whether it lay on a tile seam "
              "(measured from a crop blended from the tiles that cover it). On a tile seam: no at every timepoint "
              "leaves the seam nanowells out; yes at any timepoint keeps only them.\n"
              "Identity verdict: the identity check's verdict on the nanowell's timepoint. Array outline fitted: "
              "whether a circle was fitted to the outline of the well's whole array at that timepoint (no for a fit "
              "that failed, and for an array whose outline is not a circle) — one answer for every nanowell of the "
              "well. Nanowell rim fitted: whether this nanowell's own rim was fitted there (no where its crop says "
              "'rim not fitted').")
_AT_TIP = ("The timepoint the value is read at: the baseline (the count's), the well's earliest or latest, a named "
           "timepoint, or at any / every timepoint of the well (every: the nanowell needs a passing value at each).")
_OP_TIP = "How the value is compared. Both bounds of a range are included."
_TILES_TIP = "The imaging fields (tiles) the condition names."
_VERDICTS_TIP = ("The identity check's verdicts the condition names. A verdict is the timepoint's, shared by every "
                 "nanowell of the well there: partial means most nanowells were confirmed and some left out, and "
                 "inconclusive that the check could not decide (for one, the array's fitted rim centre disagreed "
                 "with the square's registration by more than the fit can be trusted to). Identity contradicted is "
                 "the per-nanowell answer.")
_WINDOW_TIP = ("The nanowells a Distribution window held when it was turned into a subset (Use as subset). The list is "
               "frozen; choose inside to keep them or outside to keep the rest, and remove the row to bring the others back.")
_GATE_TIP = ("A gate drawn on the Scatter Plot over two nanowell metrics (Observations: Nanowells, or the "
             "\"Nanowell ▸\" axes). Inside: the nanowell's point at the chosen timepoint lies in the box. The box "
             "is read from the scatter each time, so moving the gate there moves the subset.")


def _narrow(combo: QComboBox) -> QComboBox:
    combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
    combo.setMinimumContentsLength(_COMBO_CHARS)
    return combo


def _select(combo, value) -> None:
    for i in range(combo.count()):
        if combo.itemData(i) == value:
            combo.setCurrentIndex(i)
            return


#: The Subset list's entry for ``subset_compute.DEFAULT``.
DEFAULT_KEY = "default"


def preset_of(subset: ss.Subset) -> str:
    """The combo entry *subset* is: the default, a Starting cells preset, *any* for no subset, or custom."""
    if subset == ss.DEFAULT:
        return DEFAULT_KEY
    if not subset.is_active():
        return "any"
    if subset.is_starting_only():
        lo, hi = subset.conditions[0].bounds()
        try:
            return sc.preset_of(*sc.normalise(lo, hi))
        except ValueError:
            return sc.CUSTOM
    return sc.CUSTOM


class _ConditionRow(QWidget):
    """One condition: a summary row on the Conditions page that reads its rule (*Starting cells ≥1 ›*), and the page
    it opens, titled *Condition*, where it is edited — the rows *Test*, *At*, *Compare* and *Value* (*Values* for
    imaging fields or verdicts, *Gate* for a gate), each shown only where the test uses it, and **Remove condition** at
    the page's foot. The widget is that page; :attr:`summary` is the row. Edits wait for the editor's Apply, as before.
    """

    def __init__(self, editor, condition: ss.Condition):
        super().__init__()
        self._editor = editor
        page = QVBoxLayout(self)
        page.setContentsMargins(0, 0, 0, 0)
        rows = ColumnRows(self, page)
        self.field_cb = QComboBox()
        self.field_cb.setToolTip(_FIELD_TIP)
        group = None
        for name, label, kind in editor.fields(condition.field):
            if kind != group and self.field_cb.count():
                self.field_cb.insertSeparator(self.field_cb.count())
            group = kind
            self.field_cb.addItem(label, name)
        self.at_cb = QComboBox()
        self.at_cb.setToolTip(_AT_TIP)
        for key, label in ss.ATS.items():
            self.at_cb.addItem(label, key)
        for tp, text in editor.timepoints(condition.at):
            self.at_cb.addItem(f"at {text}", ss.TP_PREFIX + tp)
        self.op_cb = QComboBox()
        self.op_cb.setToolTip(_OP_TIP)
        self.a_spin, self.b_spin = DoubleSpinBox(), DoubleSpinBox()
        self.and_label = QLabel("and")
        self.tiles_btn = buttons.tool_button()
        self.tiles_btn.setToolTip(_TILES_TIP)
        # The values are ticked on a page of the inspector (``inspector_pages.open_multi_select``), over the
        # editor's own page: the one way to pick several in the application.
        self.tiles_btn.clicked.connect(lambda _=False: self.open_tiles())
        #: The category field the values were filled for (:meth:`_fill_tiles`), the values offered and those ticked.
        self._filled_for = ss.TILE
        self._tile_values: list = []
        self._tiles_chosen: tuple = ()
        self.gate_cb = QComboBox()
        self.gate_cb.setToolTip(_GATE_TIP)
        # A window condition is a frozen list of nanowells (``subset_compute.WINDOW``): it cannot be built here, so the
        # row names it and keeps its sites, and only inside | outside can be changed.
        self._frozen = condition if ss.is_window(condition.field) else None
        self.window_label = QLabel()
        self.window_label.setToolTip(_WINDOW_TIP)
        self.remove_btn = buttons.default("Remove condition")
        self.remove_btn.setToolTip("Remove this condition")
        for combo in (self.field_cb, self.at_cb, self.gate_cb):     # the comparisons are short: they keep their width
            _narrow(combo)
        self.window_label.setWordWrap(True)
        # The bounds as one control, so "and" never parts from either of them.
        self.bounds = QWidget(self)
        bounds = QHBoxLayout(self.bounds)
        bounds.setContentsMargins(0, 0, 0, 0)
        bounds.setSpacing(theme.Spacing.sm)
        for w in (self.a_spin, self.and_label, self.b_spin):
            bounds.addWidget(w)
        #: Each control's row, shown and hidden with it (:meth:`_visibility`).
        self._rows = {
            self.field_cb: rows.add_row("Test", self.field_cb),
            self.at_cb: rows.add_row("At", self.at_cb),
            self.op_cb: rows.add_row("Compare", self.op_cb),
            self.bounds: rows.add_row("Value", self.bounds),
            self.window_label: rows.add_row("Value", self.window_label),
            self.tiles_btn: rows.add_row("Values", self.tiles_btn),
            self.gate_cb: rows.add_row("Gate", self.gate_cb),
        }
        foot = QHBoxLayout()
        foot.setContentsMargins(0, theme.Spacing.md, 0, 0)
        foot.addWidget(self.remove_btn)
        foot.addStretch(1)
        page.addLayout(foot)
        page.addStretch(1)
        # The row on the Conditions page: the rule as its caption and value, pressed to open this page.
        from widgets.list_row import make_list_row

        self.summary = make_list_row(buttons.default(""))
        self.summary.clicked.connect(lambda _=False: self.open())
        self._show(condition)
        self.field_cb.currentIndexChanged.connect(self._field_changed)
        self.at_cb.currentIndexChanged.connect(lambda _i: editor.changed())
        self.op_cb.currentIndexChanged.connect(self._op_changed)
        self.a_spin.valueChanged.connect(lambda _v: editor.changed())
        self.b_spin.valueChanged.connect(lambda _v: editor.changed())
        self.gate_cb.currentIndexChanged.connect(lambda _i: editor.changed())
        self.remove_btn.clicked.connect(lambda: editor.remove(self))

    # ── what the row shows ──────────────────────────────────────────────
    def _show(self, c: ss.Condition) -> None:
        _select(self.field_cb, c.field)
        self._fill_ops(c.field, c.op)
        self._fit_spins(c.field)
        if c.a is not None:
            self.a_spin.setValue(float(c.a))
        if c.b is not None:
            self.b_spin.setValue(float(c.b))
        _select(self.at_cb, c.at or "baseline")
        self._fill_tiles(c.field, c.values if ss.is_category(c.field) else ())
        self.fill_gates(c.values[0] if ss.is_gate(c.field) and c.values else None)
        if self._frozen is not None:
            self.field_cb.setEnabled(False)
            self.window_label.setText(f"“{c.values[0] if c.values else ''}” · {len(c.sites):,} nanowells")
        self._visibility()

    def _fill_ops(self, name: str, op: str) -> None:
        blocked = self.op_cb.blockSignals(True)
        self.op_cb.clear()
        for key, label in ss.ops_for(name).items():
            self.op_cb.addItem(label, key)
        _select(self.op_cb, op if op in ss.ops_for(name) else next(iter(ss.ops_for(name))))
        self.op_cb.blockSignals(blocked)

    def _fit_spins(self, name: str) -> None:
        whole = name in ss.INTEGER_FIELDS
        for spin in (self.a_spin, self.b_spin):
            blocked = spin.blockSignals(True)
            spin.setDecimals(0 if whole else _DECIMALS)
            spin.setRange(0 if name == ss.START else -_LIMIT, _START_LIMIT if name == ss.START else _LIMIT)
            spin.blockSignals(blocked)

    def _fill_tiles(self, name, chosen) -> None:
        """Offer the values a category condition on *name* can name — the identity verdicts, or the imaging fields
        recorded — each checked when it is in *chosen*, which is kept even when no longer recorded."""
        identity = name == ss.IDENTITY
        values = (list(ss.IDENTITY_VERDICTS) if identity
                  else sorted(set(self._editor.tiles()) | set(chosen)))
        self.tiles_btn.setToolTip(_VERDICTS_TIP if identity else _TILES_TIP)
        self._tile_values = values
        self._tiles_chosen = tuple(v for v in values if v in chosen)
        self._filled_for = name
        self._tiles_text()

    def open_tiles(self) -> None:
        """Show the values as a page of ticks; each tick is an edit of the condition."""
        name = self._filled_for
        identity = name == ss.IDENTITY
        inspector_pages.open_multi_select(
            self._editor._ctx, self.tiles_btn, key="nanowell/subset_values",
            title="Verdicts" if identity else "Imaging fields",
            items=[(v, ss.value_label(name, v)) for v in self._tile_values],
            checked=self._tiles_chosen, on_change=self._tiles_picked,
            empty_text="No imaging fields recorded")

    def _tiles_picked(self, keys: list) -> None:
        self._tiles_chosen = tuple(v for v in self._tile_values if v in set(keys))
        self._tiles_changed()

    def fill_gates(self, chosen: str | None = None) -> None:
        """Offer the nanowell gates drawn now, keeping *chosen* (or the current choice) even when it is gone, so
        the row still says which gate the subset names."""
        chosen = self.gate_cb.currentData() if chosen is None else chosen
        names = list(self._editor.gates())
        if chosen and chosen not in names:
            names.append(chosen)
        if [self.gate_cb.itemData(i) for i in range(self.gate_cb.count())] == names:
            return
        blocked = self.gate_cb.blockSignals(True)
        self.gate_cb.clear()
        for name in names:
            self.gate_cb.addItem(name if name in self._editor.gates() else f"{name} (gone)", name)
        if chosen in names:
            _select(self.gate_cb, chosen)
        self.gate_cb.blockSignals(blocked)

    def _chosen_tiles(self) -> tuple:
        return self._tiles_chosen

    def _tiles_text(self) -> None:
        chosen = self._chosen_tiles()
        noun = "verdicts" if self._filled_for == ss.IDENTITY else "fields"
        text = (", ".join(ss.value_label(self._filled_for, v) for v in chosen) if 0 < len(chosen) <= 2
                else f"{len(chosen)} {noun}" if chosen else "choose…")
        self.tiles_btn.setText(literal_ampersands(f"{text} {inspector_panels.CHEVRON}"))

    def _visibility(self) -> None:
        name = self.field_cb.currentData()
        category = ss.is_category(name)
        gate = ss.is_gate(name)
        window = self._frozen is not None
        ranged = self.op_cb.currentData() in ("between", "outside")
        typed = not (category or gate or window)          # no bound to type for any of these
        self.a_spin.setVisible(typed and not ss.is_flag(name))
        self.and_label.setVisible(typed and ranged)
        self.b_spin.setVisible(typed and ranged)
        shown = {self.window_label: window, self.at_cb: ss.per_timepoint(name), self.gate_cb: gate,
                 self.bounds: not self.a_spin.isHidden(), self.tiles_btn: category}
        for control, on in shown.items():
            control.setVisible(on)
            self._rows[control].setVisible(on)
        self.refresh_summary()

    def refresh_summary(self) -> None:
        """The summary row reads the rule as written now: *Starting cells* on the left, *≥1* on the right."""
        try:
            c = self.condition()
            label = ss.field_label(c.field)
            if c.at:
                label += (" " + ss.ATS[c.at]) if c.at in ss.ATS else f" at {c.at[len(ss.TP_PREFIX):]}"
            rule = c.text()[len(label):].lstrip(": ").strip() if c.text().startswith(label) else c.text()
        except (KeyError, IndexError, TypeError, ValueError):
            label, rule = self.field_cb.currentText(), ""     # a rule half-written: the test it is of
        # The label and the rule kept apart (``widgets.summary_button``): the list row draws them in its two columns,
        # and a rule that holds ": " itself (a gate named "Ratio: A/B") is not split there (design tracker P12).
        set_summary(self.summary, label, rule)
        # The row may cut a long rule short; the whole of it, and what a press does, on hover.
        self.summary.setToolTip(f"{label} {rule}".strip() + "\n\nEdit this condition")

    def open(self) -> None:
        """Show this condition as a page of the inspector, over the Conditions page — never over another condition's
        page, which is left first."""
        ctx = self._editor._ctx
        if inspector_service.is_showing(ctx, self):
            return
        for other in self._editor.rows:
            if other is not self:
                other.close_page()
        inspector_service.push(ctx, "nanowell/condition", "Condition", self, tab="data", anchor=self.summary)

    def close_page(self) -> None:
        """Leave this condition's page while the inspector holds it, so the page is back in the editor before it is
        deleted or another condition's page is shown (a page deleted while lent is torn from the inspector's stack)."""
        ctx = self._editor._ctx
        if not ctx.widgets.has(inspector_service.KEY):
            return
        insp = inspector_service.inspector(ctx)
        if insp.holds(self):
            # Wherever it is in the stack, and on whichever tab: a pop leaves the page on show, which need not be it.
            for tab, _title in insp.tabs():
                insp.dropPages(tab, lambda w: w is self)

    # ── edits ───────────────────────────────────────────────────────────
    def _field_changed(self, _index=None) -> None:
        name = self.field_cb.currentData()
        self._fill_ops(name, self.op_cb.currentData())
        self._fit_spins(name)
        if ss.is_category(name) and name != self._filled_for:
            self._fill_tiles(name, ())                       # a tile is no verdict, nor a verdict a tile
        self._visibility()
        self._editor.changed()

    def _op_changed(self, _index=None) -> None:
        if self.op_cb.currentData() in ("between", "outside") and self.b_spin.value() < self.a_spin.value():
            blocked = self.b_spin.blockSignals(True)
            self.b_spin.setValue(self.a_spin.value())     # a range starts as one value, never upside down
            self.b_spin.blockSignals(blocked)
        self._visibility()
        self._editor.changed()

    def _tiles_changed(self) -> None:
        self._tiles_text()
        self._editor.changed()

    def condition(self) -> ss.Condition:
        """The condition as written (not yet validated)."""
        if self._frozen is not None:
            return replace(self._frozen, op=self.op_cb.currentData())
        name = self.field_cb.currentData()
        whole = name in ss.INTEGER_FIELDS

        def num(spin):
            return int(round(spin.value())) if whole else float(spin.value())

        values = ((self.gate_cb.currentData(),) if self.gate_cb.currentData() else ()) if ss.is_gate(name) \
            else self._chosen_tiles()
        return ss.Condition(name, self.op_cb.currentData(), num(self.a_spin), num(self.b_spin),
                            self.at_cb.currentData() if ss.per_timepoint(name) else "", values)


class SubsetEditor(QFrame):
    """The Conditions page: the rows *Match* (*All conditions* / *Any condition*), *Saved* (with a ⋯ menu of Save,
    Rename and Delete) and *Name*; the conditions; an **Add condition** row with **Clear** at its right; a line saying
    what the subset is; and **Reset** and **Apply** (the primary) at the page's foot."""

    def __init__(self, ctx, tp_text):
        super().__init__()
        self._ctx, self._tp_text = ctx, tp_text
        self.setProperty("panel", True)
        #: The subset the rows describe: rebuilt from the page's state only when that is another subset.
        self.shown: ss.Subset | None = None
        self._channels: tuple = ()
        self.rows: list[_ConditionRow] = []
        #: The conditions as the rows wrote them when last built from the page's subset or applied. An edit is
        #: pending when the rows now write something else — not when they differ from the page's subset, which a
        #: row cannot always show exactly (a bound past the spin box's decimals or range), and which would then
        #: read as an edit nobody made, one Reset could never clear.
        self._built: ss.Subset | None = None
        # The editor does not scroll itself: the inspector page it is shown as does (``Inspector._new_slot``), so a
        # phone held sideways scrolls the whole editor — a scroll area of its own inside that page collapsed to a
        # few lines. The rows wrap to the width, never past it.
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        # The page's settings are the design's inspector rows (``ui.controls.build.ColumnRows``): Match, Saved and Name,
        # each its caption on the left and its control on the right. The inspector's header carries the page's title,
        # Back and Close.
        names = ColumnRows(self, lay)
        #: What is written beside the rows (the match, the name typed, the saved name the box was filled from), the specs'
        #: state: the editor outlives each opening of its page, and so does what has not been applied.
        self.draft = SubsetDraft()
        self.binder = Binder(SubsetStore(self))
        self.match_cb = self._spec_widget(subset_controls.MATCH)
        names.add_row(subset_controls.MATCH.label, self.match_cb)
        # Every subset saved in this dataset, one choice to switch to: the name row acts on the subset in use, and
        # without this the editor offered no way to reach another saved one. Save, Rename and Delete are the ⋯ menu
        # beside it (:meth:`_names_menu`).
        self.saved_cb = self._spec_widget(subset_controls.SAVED)
        self.save_btn = self._spec_widget(subset_controls.SAVE)
        self.rename_btn = self._spec_widget(subset_controls.RENAME)
        self.delete_btn = self._spec_widget(subset_controls.DELETE)
        self.names_btn, self.names_menu, self.name_actions = self._names_menu()
        names.add_row(subset_controls.SAVED.label, self.saved_cb, self.names_btn)
        self.name_edit = self._spec_widget(subset_controls.NAME)
        self.name_edit.setMaxLength(ss.MAX_NAME)
        self.name_edit.returnPressed.connect(self.save_named)
        names.add_row(subset_controls.NAME.label, self.name_edit)
        self.rows_box = QVBoxLayout()
        self.rows_box.setContentsMargins(0, theme.Spacing.sm, 0, theme.Spacing.sm)
        self.rows_box.setSpacing(theme.Spacing.md)         # a condition wrapped onto two lines stays apart from the next
        lay.addLayout(self.rows_box)
        # Each condition's page lives here, hidden, while it is not on show: the inspector lends a page and gives it
        # back to where it came from (``widgets.inspector``).
        self._pages_home = QWidget(self)
        self._pages_home.hide()
        self._pages = QVBoxLayout(self._pages_home)
        # *Add condition* is a row of its own, the whole row pressed; *Clear* sits at its right, where it does not crowd
        # anything (it empties the rows above it, so it belongs beside the row that fills them).
        self.add_btn = buttons.default("Add condition")
        self.add_btn.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.add_btn.clicked.connect(self.add)
        self.clear_btn = buttons.default("Clear")
        self.clear_btn.setToolTip("Remove every condition: every nanowell is used.")
        self.clear_btn.clicked.connect(self.clear)
        self.add_condition_row = ColumnRows(self, lay).add_row("", self.add_btn, self.clear_btn)
        self.status = QLabel("")
        self.status.setProperty("textRole", "help")
        self.status.setWordWrap(True)
        lay.addWidget(self.status)
        # Edits change the conditions written here only; Apply draws them, Reset puts back the subset in use. A plate
        # redrawn on every keystroke recomputed every view for each half-typed bound. The two sit at the page's foot,
        # Apply the primary at the right.
        self.reset_btn = buttons.default("Reset")
        self.reset_btn.setToolTip(_RESET_TIP)
        self.reset_btn.clicked.connect(self.reset)
        self.apply_btn = buttons.primary("Apply")
        self.apply_btn.setToolTip(_APPLY_TIP)
        self.apply_btn.clicked.connect(self.apply)
        lay.addStretch(1)
        # The page's foot row (``ui.page_chrome.ActionRow``): one line at any width, Apply always on it.
        foot = ActionRow(self.apply_btn, others=(self.reset_btn,))
        foot.setContentsMargins(0, theme.Spacing.sm, 0, 0)
        lay.addWidget(foot)

    def _names_menu(self):
        """The Saved row's ⋯ menu: *Save*, *Rename* and *Delete*. Each entry is its spec's button, which the editor's
        binder keeps greyed with its reason (``_subset_controls``) and which is never placed on the page: the entry
        copies the button's state — enabled, and its tooltip, which says why while it is greyed — after every refresh,
        and pressing the entry presses the button, so the command is the one the button always ran."""
        from PySide6.QtGui import QAction

        from review.core.ui_helpers import make_action_menu_button
        from widgets import touch_glyph

        button, menu = make_action_menu_button("⋯", self, tooltip=_NAMES_TIP)
        touch_glyph.mark(button)                         # one glyph wide, so a thumb wide on a phone
        menu.setToolTipsVisible(True)                    # a greyed entry says why, as the greyed button did
        actions = {}
        for spec_button in (self.save_btn, self.rename_btn, self.delete_btn):
            spec_button.setParent(self)
            spec_button.hide()
            action = QAction(spec_button.text(), menu)
            action.triggered.connect(lambda _=False, b=spec_button: b.click())
            menu.addAction(action)
            actions[spec_button.text()] = action

        def follow() -> None:
            for spec_button in (self.save_btn, self.rename_btn, self.delete_btn):
                action = actions[spec_button.text()]
                action.setEnabled(spec_button.isEnabled())
                action.setToolTip(spec_button.toolTip())

        self.binder.after_refresh(follow)
        menu.aboutToShow.connect(follow)
        return button, menu, actions

    def _spec_widget(self, spec) -> QWidget:
        """The widget of *spec*, kept on the editor's binder (the draft's store)."""
        widget, adapter = build_control(spec, None, store=self.binder.store)
        self.binder.attach(spec, widget, adapter, home=spec.place.home)
        return widget

    # ── names ───────────────────────────────────────────────────────────
    def current_name(self) -> str:
        """The name the subset in use is saved under, or ``""``."""
        st = self._state()
        return ss.saved_name_of(st.saved_subsets, st.subset) if st is not None else ""

    def save_named(self) -> None:
        said = nwc.save_subset(self._ctx, self.draft.name)
        if said:
            self._say(said, warn=True)
            return
        self.draft.named = None                               # refill from the name now in use
        self.refresh(self._state())
        self._say(f"Saved as \u201c{self.current_name()}\u201d in this dataset.")

    def rename_named(self) -> None:
        said = nwc.rename_saved_subset(self._ctx, self.current_name(), self.draft.name)
        if said:
            self._say(said, warn=True)
            return
        self.draft.named = None
        self.refresh(self._state())
        self._say(f"Renamed to \u201c{self.current_name()}\u201d.")

    def delete_named(self) -> None:
        name = self.current_name()
        if not name:
            return
        nwc.delete_saved_subset(self._ctx, name)
        self.draft.named = None
        self.refresh(self._state())
        self._say(f"\u201c{name}\u201d is no longer saved; the figure still uses its conditions.")

    def choose_saved(self, name: str) -> None:
        """Make the saved subset chosen in the dropdown the subset in use; the rows are rebuilt from it."""
        if not name:
            self.binder.refresh()                        # "(not saved)" names no subset: show the one in use again
            return
        self.shown = None                                # rebuild the rows even if it is already the subset in use
        self.draft.named = None                          # and put its name in the name box
        if not nwc.apply_saved_subset(self._ctx, name):
            self._say(f"\u201c{name}\u201d is no longer saved.", warn=True)
        self.refresh(self._state())

    def _enable_names(self) -> None:
        """Save, Rename, Delete and the Saved list on what is written now: the specs' rules (``_subset_controls``)."""
        self.binder.refresh()

    def _fill_name(self) -> None:
        """The name box shows the saved name in use when that changes — unless the user has typed another name
        there, which is kept (Apply then Save is how a draft is saved under a new name). ``draft.named`` ``None`` (after
        Save, Rename or Delete) refills it regardless."""
        name = self.current_name()
        typed = " ".join(self.draft.name.split())
        if name != self.draft.named:
            keep = self.draft.named is not None and typed and typed != self.draft.named
            self.draft.named = name
            if not keep:
                self.draft.name = name
        self._enable_names()

    # ── what the rows may offer ─────────────────────────────────────────
    def _state(self):
        return self._ctx.state.feature_slice("nanowell")

    def fields(self, current: str) -> list:
        """The fields for the loaded dataset's channels, with *current* kept even when it names a channel this
        dataset lacks (a restored subset), so the row still shows what the subset tests."""
        choices = ss.field_choices(self._channels, gates=bool(self.gates()), sizes=nwc.size_rule(self._ctx),
                                   volume=is_volume(getattr(self._state(), "data", None)))
        if current not in {name for name, _l, _g in choices}:
            choices.append((current, ss.field_label(current), "Other"))
        return choices

    def timepoints(self, current: str) -> list:
        st = self._state()
        data = getattr(st, "data", None)
        tps = list(data.timepoints()) if data is not None else []
        named = current[len(ss.TP_PREFIX):] if current.startswith(ss.TP_PREFIX) else None
        if named and named not in tps:
            tps.append(named)
        times = data.times_h if data is not None else {}
        return [(tp, self._tp_text(tp, times)) for tp in tps]

    def tiles(self) -> list:
        return nwc.subset_tiles(self._ctx)

    def gates(self) -> list:
        return nwc.subset_gates(self._ctx)

    # ── edits ───────────────────────────────────────────────────────────
    def written(self) -> ss.Subset:
        return ss.Subset(tuple(r.condition() for r in self.rows), self.draft.match or "all")

    def _draft(self) -> tuple[ss.Subset | None, str]:
        """``(the subset as written, "")``, or ``(None, why it is not one)``."""
        try:
            return self.written().validated(), ""
        except ValueError as exc:
            return None, str(exc)

    def pending(self) -> bool:
        """Whether the rows have been edited since they were built from the subset in use or applied (and so wait
        for Apply or Reset)."""
        if self._built is None:
            return False
        return bool(self._draft()[1]) or self.written() != self._built

    def changed(self) -> None:
        """An edit: say what the conditions as written are and whether they wait for Apply — or why they are not a
        subset yet. Nothing is drawn until Apply."""
        for row in self.rows:
            row.refresh_summary()
        draft, why = self._draft()
        if why:
            self._say(f"Not a subset yet: {why}. Apply waits until it is fixed; Reset puts back the subset in use.",
                      warn=True)
        elif self.pending():
            said = "No conditions: every nanowell." if not draft.is_active() else draft.label()
            self._say(f"Not applied yet — {said}. Apply to draw it, or Reset.", warn=True)
        else:
            st = self._state()
            self._say_subset(st.subset if st is not None else draft)
        self._enable_edits()

    def apply(self) -> None:
        """Make the conditions as written the page's subset; every view redraws once."""
        draft, why = self._draft()
        if why:
            self._say(f"Not applied: {why}.", warn=True)
            return
        self.shown = draft
        self._built = self.written()
        nwc.set_subset(self._ctx, draft)
        self._say_subset(draft)
        self._fill_name()
        self._enable_edits()

    def reset(self) -> None:
        """Rebuild the rows from the subset in use, discarding the edits not applied."""
        self.shown = None
        self.refresh(self._state())

    def _enable_edits(self) -> None:
        draft, why = self._draft()
        pending = self.pending()
        self.apply_btn.setEnabled(pending and not why)
        self.reset_btn.setEnabled(pending)
        self._enable_names()

    def add(self) -> None:
        if len(self.rows) >= ss.MAX_CONDITIONS:
            self._say(f"A subset holds at most {ss.MAX_CONDITIONS} conditions.", warn=True)
            return
        self._add_row(ss.Condition(ss.START, "ge", 1))
        self._reveal(self.rows[-1].summary)     # the new condition, where the page scrolls past what it shows
        self.changed()

    def _reveal(self, row: QWidget) -> None:
        """Scroll the page the editor is shown as so *row*, a condition's summary row, is on screen (once it has been
        laid out)."""
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QScrollArea

        def go() -> None:
            node = self.parentWidget()
            while node is not None and not isinstance(node, QScrollArea):
                node = node.parentWidget()
            if node is not None and any(r.summary is row for r in self.rows):     # still a condition's row
                node.ensureWidgetVisible(row)

        QTimer.singleShot(0, self, go)

    def remove(self, row) -> None:
        self.rows.remove(row)
        self._drop(row)
        self.changed()

    def clear(self) -> None:
        for row in self.rows:
            self._drop(row)
        self.rows = []
        self.changed()

    @staticmethod
    def _drop(row) -> None:
        """Delete a condition: its page (left first, if it is on show) and its summary row."""
        row.close_page()
        # Hidden and deleted where they are, never reparented to nothing first: ``setParent(None)`` on a condition's
        # page that had been lent to the inspector and given back segfaulted (the second removal in a row of them,
        # ``test_nanowell_subset.py::test_removing_and_clearing_…``); why is not established.
        for widget in (row.summary, row):
            widget.hide()
            widget.deleteLater()

    def _add_row(self, condition: ss.Condition) -> None:
        row = _ConditionRow(self, condition)
        self.rows.append(row)
        self._pages.addWidget(row)
        self.rows_box.addWidget(row.summary)
        row.summary.show()                               # now, not on the layout's queued show

    # ── kept in step with the page ──────────────────────────────────────
    def refresh(self, st) -> None:
        """Show the page's subset: the rows are rebuilt only when it is not the one they already describe, or the
        dataset's channels changed, so a value being typed is never pulled from under the cursor."""
        data = getattr(st, "data", None)
        channels = tuple(data.channels) if data is not None else ()
        if st.subset == self.shown and channels == self._channels:
            # The subset in use is the one the rows started from: keep the rows, and any edits not yet applied.
            for row in self.rows:
                row.fill_gates()                         # a gate drawn, renamed or deleted on the scatter since
            self._fill_name()
            self.changed()
            return
        self._channels = channels
        for row in self.rows:
            self._drop(row)
        self.rows = []
        self.draft.match = st.subset.match                # the box follows it (the binder, on the next refresh)
        for condition in st.subset.conditions:
            self._add_row(condition)
        self._built = self.written()
        self.shown = st.subset
        self._say_subset(st.subset)
        self._fill_name()
        self._enable_edits()

    def _say_subset(self, subset: ss.Subset) -> None:
        # Bound, so a condition naming a gate that is no longer drawn says so here too.
        subset = ss.bind_gates(subset, self._ctx.state.cell_gating.scatter_gates or [])
        name = self.current_name()
        said = "No conditions: every nanowell is used." if not subset.is_active() else subset.label()
        self._say(f"\u201c{name}\u201d \u2014 {said}" if name else said)

    def _say(self, text: str, *, warn: bool = False) -> None:
        self.status.setText(text)
        text_roles.set_role(self.status, text_roles.HELP, tone=text_roles.ATTENTION if warn else None)


def build_subset_control(ctx, tp_text, section, combo: QComboBox) -> SimpleNamespace:
    """*Subset*, in *section* (the Data page's first): the list of presets, saved subsets and *Custom subset…*, and
    under it the row that opens the conditions' editor — a full-height page of the inspector. The list is outlined in
    the accent while a subset is set, so one restored with the page's settings is never forgotten. *tp_text* names a
    timepoint as the page's Timepoint control does. *combo* is the list, a spec (``subset_choice`` in
    ``_section_controls``) rendered by the page; this keeps the outline, the editor and the row beside it."""
    reg = ctx.widgets
    edit_btn, content, content_layout = inspector_panels.make_popover_button(
        CONDITIONS_TITLE, section, ctx=ctx, tab="data", large=True,
        summary=lambda: conditions_summary(ctx))
    edit_btn.setToolTip(_EDIT_TIP)
    editor = SubsetEditor(ctx, tp_text)
    content_layout.addWidget(editor)

    def showing() -> bool:
        return inspector_service.is_showing(ctx, content)

    def show_editor(on: bool) -> None:
        if bool(on) != showing():
            inspector_panels.press(edit_btn)

    reg.register("_nw_subset_show_editor", show_editor)

    def outline() -> None:
        """The list is outlined in the accent while a subset is set."""
        active = ctx.state.feature_slice("nanowell").subset.is_active()
        if combo.property("filterActive") != active:
            combo.setProperty("filterActive", active)
            combo.style().unpolish(combo)
            combo.style().polish(combo)

    ctx.widgets.get("_nw_binder").after_refresh(outline)

    def refresh(st) -> None:
        editor.refresh(st)
        inspector_panels.refresh(edit_btn)

    reg.register("_nw_subset_edit_btn", edit_btn)
    reg.register("_nw_subset_editor", editor)
    # The list is the section's one setting, so the section's eyebrow, SUBSET, is its caption (``sections_panel``).
    group = section.add_scope("", combo)
    edit_group = section.add_scope("", edit_btn)

    def shown_on(on: bool) -> None:
        """The Subset on a view that draws nanowells' values, gone with its editor on one that draws none (QC,
        Identity)."""
        group.setVisible(on)
        edit_group.setVisible(on)
        if not on:
            show_editor(False)

    return SimpleNamespace(group=group, edit_group=edit_group, refresh=refresh, editor=editor, shown_on=shown_on, signalling=(),
                           show_editor=show_editor, showing=showing)


def conditions_summary(ctx) -> str:
    """How many conditions the subset in use has — what the band's row reads; nothing while none is set."""
    subset = ctx.state.feature_slice("nanowell").subset
    return str(len(subset.conditions)) if subset.is_active() else ""
