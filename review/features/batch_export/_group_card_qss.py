"""Batch Export's group-card rule, carried in the application sheet.

Its own module, beside the pane it styles, so the rules can join the application sheet before that sheet is first
applied: ``features/registry.py`` names it on the pane's descriptor (``FeatureDescriptor.sheet``) and the
application imports every present pane's sheet module before it builds the sheet. Registered from the pane's own
module instead, at the lazy import of a pane first opened, the rules re-applied the whole application sheet, which
re-polishes every widget in the window — about five seconds the first time Image Table or Batch Export was opened
(#1385 review row D1).
"""

from __future__ import annotations

from ui import component_qss, theme



def _group_card_qss() -> str:
    """The selected export group's card: the accent edge on the control fill (``ui.component_qss``)."""
    c = theme.Colors
    return (f'QFrame#ExportGroupCard[selected="true"] {{ border: {2 * theme.Metrics.hairline}px solid {c.accent};'
            f' background: {c.control}; }}')


component_qss.register_pane_sheet("batch_export.group_card", _group_card_qss)
