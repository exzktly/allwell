"""The Detail tab's page for a Distribution window held in the Subset (``gate_compute``).

Shown on the inspector's **Detail** tab while the Subset holds a window condition and no nanowell is selected —
opened unasked by *Use as subset*, as the Window page was opened by drawing the box. Read top down:

* the heading, ``Window 1 · in the Subset``, in the section-heading role;
* what it kept, ``2 nanowells kept: 1 in A01, 1 in B01``;
* **Remove from subset** — takes the condition out of the Subset and draws its box again as it was
  (``_window_controller.remove_window_gate``): the undo of *Use as subset*, near the top, with one line under it
  saying what it does to the plot. A default button: it is undone by drawing the box again, so it is neither the
  page's one primary action nor a destructive one;
* how the box was drawn, and the Subset's other conditions, which stay, in the help role;
* the eyebrow ``NANOWELLS KEPT``, ``Tap one to see its detail.``, and the nanowells, one row each, named as the site
  detail names them and carrying the values the figure plots for them. Tapping one selects it, which puts its site
  detail on the tab; its **Clear selection** comes back here. The list is as tall as its rows, rather than a bordered
  box mostly empty; in phone layout the theme's touch floor sizes each row.

Everything a person must know is on the page: a tooltip is never raised by a finger.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QFrame, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QVBoxLayout, QWidget,
)

from review.features.nanowell import _window_controller as wnc
from review.features.nanowell import controller as nwc
from review.features.nanowell import gate_compute as gc
from ui import buttons
from ui import text_roles
from ui import theme

#: The Detail tab's title while it shows this page.
GATE_TITLE = "Window in the Subset"
#: Sentence case, as its partner *Use as subset* reads: labels are written in sentence case and Subset is not on the
#: guard's roster of names (``tests/test_labels_are_sentence_case.py``); the design review's D4 asked for "Subset",
#: declined for that reason in the tracker.
REMOVE_TEXT = "Remove from subset"
LIST_EYEBROW = "Nanowells kept"
LIST_HELP = "Tap one to see its detail."


class _FittedList(QListWidget):
    """A list as tall as its rows (and its frame), so two members do not stand in a box sized for twenty; the page's
    scroll area scrolls a longer one."""

    def sizeHint(self):  # Qt naming
        hint = super().sizeHint()
        rows = sum(self.sizeHintForRow(i) for i in range(self.count()))
        hint.setHeight(rows + 2 * self.frameWidth())
        return hint

    def minimumSizeHint(self):  # Qt naming
        hint = super().minimumSizeHint()
        hint.setHeight(self.sizeHint().height())
        return hint


def _label(parent, role: str, *, wrap: bool = True) -> QLabel:
    label = QLabel("", parent)
    text_roles.set_role(label, role)
    label.setWordWrap(wrap)
    label.setTextInteractionFlags(Qt.TextSelectableByMouse)
    return label


def build_gate_page(ctx, pages_holder: QWidget) -> QWidget:
    """The page, built hidden in *pages_holder* and in no layout, for the inspector's Detail tab. Registers
    ``_nw_gate_page``, ``_nw_gate_heading``, ``_nw_gate_kept``, ``_nw_gate_after``, ``_nw_gate_text``,
    ``_nw_gate_remove_btn``, ``_nw_gate_list`` and ``_nw_gate_refresh`` (which returns whether the page has a window
    condition to show)."""
    from review.core import inspector_service

    page = QWidget(pages_holder)
    page.setProperty(inspector_service.DETAIL_NOTE_PROPERTY, inspector_service.NO_LINE)     # a window, not one thing clicked
    lay = QVBoxLayout(page)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(theme.Spacing.sm)
    heading = _label(page, text_roles.SECTION_HEADING)
    kept = _label(page, text_roles.BODY)
    remove = buttons.default(REMOVE_TEXT, page)
    after = _label(page, text_roles.HELP)
    text = _label(page, text_roles.HELP)
    eyebrow = _label(page, text_roles.EYEBROW, wrap=False)
    eyebrow.setText(LIST_EYEBROW.upper())
    list_help = _label(page, text_roles.HELP)
    list_help.setText(LIST_HELP)
    members = _FittedList(page)
    members.setFrameShape(QFrame.NoFrame)
    members.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    members.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    members.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
    members.setWordWrap(True)
    for widget in (heading, kept):
        lay.addWidget(widget)
    lay.addSpacing(theme.Spacing.xs)
    for widget in (remove, after):
        lay.addWidget(widget)
    lay.addSpacing(theme.Spacing.sm)
    lay.addWidget(text)
    lay.addSpacing(theme.Spacing.sm)
    for widget in (eyebrow, list_help, members):
        lay.addWidget(widget)
    lay.addStretch(1)
    page.hide()

    def refresh() -> bool:
        st = ctx.state.feature_slice("nanowell")
        summary = (gc.summarise(st.subset, st.gate_windows, model=st.window_model, tp_names=nwc.timepoint_names(st))
                   if st is not None else None)
        if summary is None:
            return False
        heading.setText(summary.heading)
        kept.setText(summary.kept)
        after.setText(summary.after_remove)
        text.setText("\n\n".join(part for part in (summary.drawn, summary.others) if part))
        text.setVisible(bool(summary.drawn or summary.others))
        listed = tuple((tuple(members.item(i).data(Qt.UserRole)), members.item(i).text())
                       for i in range(members.count()))
        if listed != tuple(zip(summary.sites, summary.rows)):
            members.clear()
            for site, row in zip(summary.sites, summary.rows):
                item = QListWidgetItem(row)
                item.setData(Qt.UserRole, site)
                members.addItem(item)
            members.updateGeometry()
        return True

    remove.clicked.connect(lambda _=False: wnc.remove_window_gate(ctx))
    members.itemClicked.connect(lambda item: nwc._select(ctx, tuple(item.data(Qt.UserRole))))
    reg = ctx.widgets
    reg.register("_nw_gate_page", page)
    reg.register("_nw_gate_heading", heading)
    reg.register("_nw_gate_kept", kept)
    reg.register("_nw_gate_after", after)
    reg.register("_nw_gate_text", text)
    reg.register("_nw_gate_remove_btn", remove)
    reg.register("_nw_gate_list", members)
    reg.register("_nw_gate_refresh", refresh)
    return page


def build_gate_row(ctx, parent: QWidget) -> QWidget:
    """The row at the top of a selected nanowell's detail while it is one a window in the Subset keeps: ``In “Window
    1”`` and **Remove from subset**. Selecting a nanowell puts its detail in place of the window's page, and with it
    the page's undo; this keeps the undo one tap away (design review D9). Hidden otherwise. Registers
    ``_nw_gate_row``, ``_nw_gate_row_label``, ``_nw_gate_row_btn`` and ``_nw_gate_row_refresh``."""
    row = QWidget(parent)
    lay = QHBoxLayout(row)
    lay.setContentsMargins(0, 0, 0, 0)
    label = _label(row, text_roles.HELP, wrap=False)
    remove = buttons.default(REMOVE_TEXT, row)
    remove.setToolTip("Take this window out of the Subset: the other nanowells come back and its box is drawn again")
    lay.addWidget(label)
    lay.addStretch(1)
    lay.addWidget(remove)
    row.hide()

    def refresh() -> None:
        st = ctx.state.feature_slice("nanowell")
        condition = gc.window_condition(st.subset) if st is not None else None
        picked = {tuple(site) for site in (st.selected_sites or [])} if st is not None else set()
        members = {tuple(site) for site in condition.sites} if condition is not None else set()
        inside = bool(picked & members)
        if inside:
            label.setText(f"In “{gc.condition_name(condition)}”")
        row.setVisible(inside)

    remove.clicked.connect(lambda _=False: wnc.remove_window_gate(ctx))
    reg = ctx.widgets
    reg.register("_nw_gate_row", row)
    reg.register("_nw_gate_row_label", label)
    reg.register("_nw_gate_row_btn", remove)
    reg.register("_nw_gate_row_refresh", refresh)
    return row
