"""The Image Table builder shelf's rules, carried in the application sheet.

Its own module, beside the pane it styles, so the rules can join the application sheet before that sheet is first
applied: ``features/registry.py`` names it on the pane's descriptor (``FeatureDescriptor.sheet``) and the
application imports every present pane's sheet module before it builds the sheet. Registered from the pane's own
module instead, at the lazy import of a pane first opened, the rules re-applied the whole application sheet, which
re-polishes every widget in the window — about five seconds the first time Image Table or Batch Export was opened
(#1385 review row D1).
"""

from __future__ import annotations

from string import Template

from ui import component_qss, theme


# Scoped stylesheet — applied to the shelf root; object-name selectors keep it
# from leaking onto the rest of the app. Colours mirror ``ui/theme.py`` tokens.
_QSS_TEMPLATE = Template("""
QWidget#ITBShelf { background: transparent; }
QLabel#ITBTitle { color: $text_primary; font-weight: 640; font-size: ${fs_title}px; }
QLabel#ITBShape { color: $text_secondary; font-size: ${fs_caption}px; }
QLabel#ITBShape b { color: $text_primary; }

/* The shelf's sections are not boxes. The page is the card; each section
   (Channels, Rows and Columns, Fixed, LUT) is a stretch of it under a hairline,
   and Columns has a hairline down its left. Design rule 5: a card has a hairline,
   nothing else draws a box. The edge stays 1px, transparent, so the dashed drop
   outline that appears while a drag hovers moves nothing. */
QFrame#ITBTray, QFrame#ITBZone, QFrame#ITBFixed, QFrame#ITBLut {
    border: 1px solid transparent; border-top-color: $hairline;
    border-radius: 0px; background: transparent;
}
QFrame#ITBZone[axis="cols"] { border-left-color: $hairline; }
QFrame#ITBTray[dropActive="true"], QFrame#ITBZone[dropActive="true"],
QFrame#ITBFixed[dropActive="true"] {
    border: 1px dashed $accent; border-radius: 6px; background: $selected;
}

QLabel#ITBHead { color: $text_primary; font-weight: 620; font-size: ${fs_small}px; }
QLabel#ITBSub  { color: $text_secondary; font-size: ${fs_xs}px; }
QLabel#ITBHint { color: $text_secondary; font-style: italic; font-size: ${fs_caption}px; }

QFrame#ITBRoot {
    background: $selected; border: 1px solid $accent; border-radius: 7px;
}
QLabel#ITBRootLbl { color: $text_primary; font-weight: 640; font-size: ${fs_small}px; }
QToolButton#ITBRootBtn { color: $text_primary; font-weight: 640; font-size: ${fs_small}px;
    border: none; background: transparent; padding: 0; }

QWidget#ITBNest { border-left: 2px solid $selected; background: transparent; }

QFrame#ITBChip {
    background: $control; border: 1px solid $button_edge; border-radius: 7px;
}
QFrame#ITBChip:hover { border-color: $accent; }
/* A channel nested under a root is a row of a list, not a box: hairlines
   between rows, and the hover fill says which row a press reaches. */
QFrame#ITBChan {
    background: transparent; border: 1px solid transparent; border-bottom-color: $hairline;
    border-radius: 0px;
}
QFrame#ITBChan:hover { background: $hover; }
/* Reorder cue: the edge a dragged channel would be inserted at. The rule is
   drawn 2px against the pill's 1px resting border, which nudges the pill's
   contents by a pixel while the drag hovers — cheap, and unmistakable about
   which side the drop lands on. */
QFrame#ITBChan[dropEdge="above"] { border-top: 2px solid $accent; }
QFrame#ITBChan[dropEdge="below"] { border-bottom: 2px solid $accent; }
QLabel#ITBChanLbl { color: $text_primary; font-size: ${fs_small}px; font-weight: 560; }
QLabel#ITBVar { color: $text_secondary; font-size: ${fs_var}px; }
QLabel#ITBGrip { color: $text_secondary; font-size: ${fs_caption}px; }
QLabel#ITBNote { color: $text_secondary; font-size: ${fs_xs}px; }

QToolButton#ITBOpt {
    color: $text_secondary; background: $card; border: 1px solid $button_edge;
    border-radius: 5px; padding: 3px 8px; font-size: ${fs_small}px;
}
QToolButton#ITBOpt:hover { color: $text_primary; border-color: $accent; }
QToolButton#ITBOpt::menu-indicator { image: none; width: 0px; }

QToolButton#ITBX {
    color: $text_secondary; background: transparent; font-size: ${fs_h3}px; ${x_box}
}
QToolButton#ITBX:hover { color: $danger; }

QToolButton#ITBSeg {
    background: $card; color: $text_secondary; border: 1px solid $button_edge;
    padding: 3px 11px; font-size: ${fs_caption}px;
}
QToolButton#ITBSeg:hover { color: $text_primary; }
QToolButton#ITBSeg[on="true"] { background: $selected; color: $selected_fg; }
QToolButton#ITBSeg[on="true"][ov="true"] { background: $threshold_dim; color: $threshold; }

QComboBox#ITBCombo {
    background: $canvas; color: $text_primary; border: 1px solid $field_edge;
    border-radius: 6px; padding: 2px 6px; ${combo_min}
}
QComboBox#ITBCombo:hover { border-color: $text_secondary; }
QLabel#ITBFixLbl { color: $text_primary; font-size: ${fs_small}px; }
QLabel#ITBEq { color: $text_secondary; font-size: ${fs_small}px; }

QFrame#ITBLutRow { background: transparent; border: none; }
QLabel#ITBLutChan { color: $text_primary; font-size: ${fs_small}px; font-weight: 560; }
QLabel#ITBLutTag { color: $text_secondary; font-size: ${fs_caption}px; }
QLineEdit#ITBLutEdit {
    background: $canvas; color: $text_primary; border: 1px solid $field_edge;
    border-radius: 6px; padding: 2px 6px; ${edit_min} max-width: 66px;
}
QLineEdit#ITBLutEdit:focus { border-color: $accent; }
QToolButton#ITBLutFit {
    color: $text_secondary; background: $card; border: 1px solid $button_edge;
    border-radius: 5px; padding: 2px 9px; font-size: ${fs_caption}px;
}
QToolButton#ITBLutFit:hover { color: $text_primary; border-color: $accent; }

QToolButton#ITBClear {
    color: $text_secondary; background: $card; border: 1px solid $button_edge;
    border-radius: 6px; padding: 3px 10px; font-size: ${fs_caption}px;
}
QToolButton#ITBClear:hover { color: $danger; border-color: $danger; }
QFrame#ITBSegFrame { border: none; }
""")


def _qss_for_shelf() -> str:
    """The shelf's rules at the tokens in force *now*, carried in the application sheet
    (``ui.component_qss.register_pane_sheet``, below), which rebuilds them with the sheet.

    Built with the sheet, not at import: a sheet frozen at import carries
    whatever type sizes were current then, so a shelf first opened in phone
    layout would get desktop-sized text. The sizes are the theme's type
    scale — ``fs_xs`` is one step under the caption size, which is where the
    shelf's two smallest labels sit, and the half steps keep the two
    sizes the shelf was drawn with between the scale's own steps.
    """
    t = theme.Typography
    # In phone layout the touch sheet (``theme._touch_qss``) owns these controls' minimums. Its floors are rules on
    # the bare classes, which a rule naming an object outranks whatever its order, so a desk ``min-height`` here held
    # the LUT fields and combos at 34 px under a 66 px floor wherever no rule of the sheet's own outranked it (the
    # Duo's Controls panel). The × keeps the theme's edge, transparent, and its padding, because the floor's width
    # for a glyph button is the touch floor less those.
    touch = theme.touch_unit() is not None
    return _QSS_TEMPLATE.substitute(
        vars(theme.Colors), fs_xs=t.caption_size - 1, fs_var=t.caption_size - 0.5,
        fs_caption=t.caption_size, fs_small=t.small_size,
        fs_title=t.small_size + 0.5, fs_h3=t.h3_size,
        combo_min="" if touch else "min-height: 20px;", edit_min="" if touch else "min-height: 18px;",
        x_box="border-color: transparent;" if touch else "border: none; padding: 0px 4px;")


component_qss.register_pane_sheet("image_table.shelf", _qss_for_shelf)
