"""The Well Labels grid's rules, carried in the application sheet.

Its own module, beside the pane it styles, so the rules can join the application sheet before that sheet is first
applied: ``features/registry.py`` names it on the pane's descriptor (``FeatureDescriptor.sheet``) and the
application imports every present pane's sheet module before it builds the sheet. Registered from the pane's own
module instead, at the lazy import of a pane first opened, the rules re-applied the whole application sheet, which
re-polishes every widget in the window — about five seconds the first time Image Table or Batch Export was opened
(#1385 review row D1).
"""

from __future__ import annotations

from ui import component_qss, theme



def _labels_qss() -> str:
    """The Well Labels grid's rules, carried in the application sheet (``ui.component_qss.register_pane_sheet``)
    and rebuilt with it, so they follow the palette and phone layout's type scale."""
    c, r, t = theme.Colors, theme.Radii, theme.Typography
    return f"""
    #LabelGridHost {{
        background-color: {c.card};
        border: 1px solid {c.border_subtle};
        border-radius: {r.md}px;
    }}
    QLabel#LabelGridHeader {{
        color: {c.text_secondary};
        font-family: {t.family_mono};
        font-size: {t.caption_size}px;
        font-weight: 600;
        background: transparent;
        border-radius: {r.xs}px;
    }}
    QLabel#LabelGridHeader:hover {{
        color: {c.accent_text};
        background-color: {c.control};
    }}
    QLabel#LabelGridHeader[active="true"] {{
        color: {c.accent_text};
        background-color: {c.selected};
    }}
    QLineEdit#LabelCell {{
        background-color: {c.control};
        border: 1px solid {c.border_subtle};
        border-radius: {r.xs}px;
        color: {c.text_primary};
        padding: 2px 4px;
        font-size: {t.caption_size}px;
    }}
    QLineEdit#LabelCell:focus {{
        border-color: {c.accent_text};
    }}
    QLineEdit#LabelCell[selected="true"] {{
        border-color: {c.accent_text};
        background-color: {c.selected};
    }}
    QLineEdit#LabelCell:disabled {{
        color: {c.text_disabled};
        background-color: {c.rail};
    }}
    """


component_qss.register_pane_sheet("home.labels", _labels_qss)
