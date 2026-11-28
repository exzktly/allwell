"""The rosters of the design-language guards: per file, how many sites of each rule's breach existed when the
guard was written. Each only shrinks (``tests/_design_scan.py``); the rows that empty them are in
``_Docs/Markdowns/DESIGN_LANGUAGE_TRACKER.md`` (D10 text roles, D11 buttons, D12 spacing and style sheets, D13
wording). Generated once from the tree and edited down by hand from then on — never regenerated upward.
"""

from __future__ import annotations

TEXT_ROLE: dict[str, int] = {
    # Group rows of the parameter tree set bold: tree items, which the text roles do not reach, in a tree that
    # shows the whole raw pipeline_info.json (D27 kept it a tree).
    "review/features/home/pipeline_info/tab_view.py": 3,
}
BUTTON_CONSTRUCTOR: dict[str, int] = {
}
STYLE_SHEET: dict[str, int] = {
    # The figure's facet labels at the point sizes the figure plan computes: figure layout, not chrome
    "review/features/image_browser/image_table/facet_view.py": 4,
    # Phone layout's rescale pass rewriting a widget's own font sizes in place (ARCHITECTURE §8, The UI scale); D29 owns it
    "ui/phone_shell.py": 1,
    # install_qss_refresh, the opt-in helper that re-applies a widget's own sheet on a style change: it exists to
    # carry a caller's per-instance sheet, so it writes whatever sheet the caller's factory gives it
    "widgets/_support.py": 1,
    # The demo's swatch in a well colour (data), under __main__
    "widgets/collapsible_section.py": 1,
    # A picker swatch in the colour it offers (data)
    "widgets/color_picker_popover.py": 1,
    # A saved selection's dot in its own colour (data)
    "widgets/saved_selections_list.py": 1,
    # The toast shown with no parent gets the application's sheet prepended to its own, so it is styled when it
    # outlives the window that raised it; the sheet is the app's own, not a rule of the toast's
    "widgets/toast.py": 1,
    # Resets the app's checkbox indicator for the switch it paints itself (scoped to itself)
    "widgets/toggle_switch.py": 1,
    # Resets the app's checkbox spacing for the wrapping label it paints itself (scoped to itself)
    "widgets/wrap_checkbox.py": 1,
    # Resets the app's radio spacing for the wrapping label it paints itself (scoped to itself)
    "widgets/wrap_radio.py": 1,
}
SPACING: dict[str, int] = {
    # -1 is Qt's "use the style's spacing" sentinel, restored when phone layout ends: not a gap.
    "review/features/home/groups/tab_view.py": 1,
    # The margin round the Image Table's tiles and their gap read from the user's settings: the figure's own
    # layout, not chrome.
    "review/features/image_browser/image_table/controller.py": 2,
    # Phone layout's touch points (self.pt(n)) and Qt's -1 default sentinel: sizes in phone points, scaled by
    # the touch unit, which the Spacing scale does not express.
    "ui/phone_shell.py": 5,
}
SENTENCE_CASE: dict[str, int] = {
}
STATE_IN_LABEL: dict[str, int] = {
}
UNSET: dict[str, int] = {
}
