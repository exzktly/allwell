"""A Scatter page's axes as one Data row, "Axes: X GFP Mean · Y RFP Mean ›", whose inspector page holds every
axis picker — each axis's channel and property, and under Observations: Nanowells the X / Y metrics, Subset and
Baseline — rather than eight band items (the user's decision, #1375).

Every picker is a spec on the page's binder (``controls.SPECS``), so the page is made of specs only and is built for the
inspector each time it opens and deleted when it leaves (``inspector_panels.make_spec_panel``): its controls exist
only while it is on show, and nothing reads them by name — the state they are bound to is what the figure, the
exports and the saved view read. Each picker sits in its own :class:`widgets.labelled_field.LabelledField` (label
beside it), the item the binder shows and hides with its spec.
"""

from __future__ import annotations

from PySide6.QtWidgets import QComboBox, QVBoxLayout, QWidget

from review.core import inspector_panels
from review.features.scatter import _axes
from ui.controls.build import render_rows
from widgets.labelled_field import LabelledField


class _Fields:
    """The rows host of ``render_rows`` over a panel's column: each picker in a labelled field, label beside it."""

    def __init__(self, panel: QWidget, layout: QVBoxLayout) -> None:
        self._panel, self._layout = panel, layout

    def add_row(self, caption: str, *widgets: QWidget) -> QWidget:
        (control,) = widgets
        field = LabelledField(caption, control, self._panel, above=False)
        self._layout.addWidget(field)
        return field


class AxesPage:
    """The Axes row of a Scatter page's band; the page behind it is built when the row is pressed."""

    def __init__(self, ctx, band, binder, specs, page: str) -> None:
        self._ctx, self._binder, self._specs, self._page = ctx, binder, list(specs), page
        self.button = inspector_panels.make_spec_panel(
            "Axes", band, self._build, ctx=ctx, tab="data", summary=self.summary)
        self.button.setToolTip("What each axis plots")

    def _build(self, panel: QWidget, layout: QVBoxLayout) -> None:
        bound = render_rows(_Fields(panel, layout), self._specs, self._binder, registry=self._ctx.widgets)
        for spec_id, item in bound.items():
            combo = item.widget
            if not isinstance(combo, QComboBox):
                continue
            if "nw_" in spec_id and spec_id.endswith(("_x", "_y")):
                combo.setFitsWidest(True)                        # one width whatever metric is chosen
            elif "nw_" not in spec_id:
                combo.setSizeAdjustPolicy(QComboBox.AdjustToContents)    # widest entry, refitted when repopulated
        self._binder.refresh()

    def summary(self) -> str:
        """What each axis plots, X first, kept short enough for the band: "X GFP · Y RFP" — the channel (or, under
        Nanowells, the metric); the properties are on the page."""
        store, agg = self._binder.store, self._page == "aggregate"
        nanowells = store.nanowells()
        parts = []
        for i, axis in enumerate(("x", "y")):
            if nanowells:
                key = store.nw_axes(self._page)[i]
                text = next((o.label for o in store.nw_metric_options(self._page) if o.value == key), "")
            else:
                text = _axes.axis_channel(self._ctx, axis, agg)
            if text:
                parts.append(f"{axis.upper()} {inspector_panels.short(text)}")
        return " · ".join(parts) or "—"
