"""The Lineage view's row over the figure: what is drawn, and the way to the next one.

``One lineage | All in field``, then ``‹ [Lineage 2 · A01 · field 001 · 5 tracks ▾] › 1 of 26``. *All in field* puts the
field in the list's place and adds *Only lineages that divide*.

The row stands on the page and not in the control band, because on the desk the band is the inspector's Data tab and on a
phone it is the Controls sheet: focusing a track, which is how a person arrives here, turns the inspector to its Detail tab,
and the one control that reaches another lineage went out of sight with it. The controls are specs of ``controls.SPECS``
(the group ``controls.LINEAGE_ROW``) on the page's own binder; the arrows step the list's own order.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox, QLabel, QSizePolicy, QWidget

from review.features.tracking import controls
from review.features.tracking._lineage_reads import current_entry
from ui import buttons, theme
from ui.controls.build import build_control
from ui.metrics import chars_width
from widgets.flow_layout import FlowLayout, flow_group, sync_flow_height

#: The characters a list asks room for, and the fewest it can be squeezed to (it then shortens its entry).
_LIST_CHARS, _LIST_MIN_CHARS = 32, 12


class LineageRow(QWidget):
    """See the module docstring. :meth:`sync` puts the row in step with the page's state after every drawing."""

    def __init__(self, ctx, binder, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ctx, self._binder = ctx, binder
        lay = FlowLayout(self, h_spacing=theme.Spacing.lg, v_spacing=theme.Spacing.sm)
        lay.setContentsMargins(theme.Metrics.page_inset, theme.Spacing.sm, theme.Metrics.page_inset, theme.Spacing.sm)
        made = {}
        for spec in controls.SPECS:
            if spec.place.group != controls.LINEAGE_ROW:
                continue
            widget, adapter = build_control(spec, self, store=binder.store)
            widget.setProperty("specId", spec.id)
            widget.setAccessibleName(spec.label_for(binder.store))
            ctx.widgets.register(spec.registry, widget)
            binder.attach(spec, widget, adapter)
            made[spec.id] = widget
        self._lists = {"one": made["lineage"], "field": made["lineage_field"]}
        for box in self._lists.values():
            box.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            box.setMinimumContentsLength(_LIST_CHARS)
            box.setMinimumWidth(chars_width(box, _LIST_MIN_CHARS))
            box.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.previous = buttons.icon_button("chevron-left", "Previous lineage", self, on_click=lambda: self._step(-1))
        self.following = buttons.icon_button("chevron-right", "Next lineage", self, on_click=lambda: self._step(1))
        self.count = QLabel("", self)
        self.count.setProperty("textRole", "help")
        lay.addWidget(made["lineage_show"])
        lay.addWidget(flow_group(self, self.previous, *self._lists.values(), self.following, self.count,
                                 spacing=theme.Spacing.xs))
        lay.addWidget(made["lineage_dividing"])
        lay.setAlignment(Qt.AlignLeft)
        sync_flow_height(self)
        self.hide()

    def _list(self) -> QComboBox:
        return self._lists["field" if self._binder.store.lineage_show == "field" else "one"]

    def _step(self, by: int) -> None:
        """Choose the entry *by* places on, as picking it from the list does."""
        box = self._list()
        at = box.currentIndex() + by
        if 0 <= at < box.count():
            box.setCurrentIndex(at)

    def sync(self) -> None:
        """Show the row on the Lineage view while it draws one, with every control, the arrows and the count on what is
        drawn: a focus, a new selection and a finished collection all change that without touching the row."""
        shown = self._binder.store.view == "lineage" and current_entry(self._ctx)[0] is not None
        if shown:
            self._binder.refresh()
            box, what = self._list(), "field" if self._binder.store.lineage_show == "field" else "lineage"
            for button, word, on in ((self.previous, "Previous", box.currentIndex() > 0),
                                     (self.following, "Next", box.currentIndex() < box.count() - 1)):
                button.setEnabled(on)
                button.setToolTip(f"{word} {what}")
                button.setAccessibleName(f"{word} {what}")
            self.count.setText(f"{box.currentIndex() + 1} of {box.count()}")
        self.setVisible(shown)
