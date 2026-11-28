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
    # A menu button's own menu-indicator hide (CLAUDE.md §7.12) and each map entry's swatch in its data colour
    "analyze/bg_map.py": 2,
    # The Advanced disclosure's flat look; the dialog is restyled in D28
    "analyze/remote_dialog.py": 1,
    # Each phase row's dot in its state colour (data: the colour is the run's state, drawn per row)
    "datasets/concatenate/dashboard.py": 1,
    # Menu buttons' own menu-indicator hides (CLAUDE.md §7.12)
    "review/core/ui_helpers.py": 1,
    # Each export group's dot, name tag, well chips, solo-well tags and selected border in the group's own colour (data)
    "review/features/batch_export/base_panel.py": 5,
    # The plate legend's state swatches and markers and each health row's severity dot, in their state colours (data)
    "review/features/home/controller.py": 3,
    # Home › Labels' own sheet (the grid, its headers and cells). The rules are keyed by object name and
    # could live in the application sheet, but the sheet is assembled by ui/, which may not import a pane, and no
    # registry lets a pane contribute rules to it; that mechanism is a decision the plan has not made (see D31).
    "review/features/home/labels/tab_view.py": 1,
    # A channel button filled with the channel's own colour (data)
    "review/features/image_browser/cell_browser/tab_view.py": 1,
    # Channel and colour-map swatches in their data colours (2), and the builder shelf's own sheet (1): an object-name
    # keyed template read at the type sizes in force when the shelf is built, which phone layout changes. It cannot
    # move into the application sheet for the reason given for Home › Labels above (a pane's rules; D31).
    "review/features/image_browser/image_table/builder_view.py": 3,
    # The figure's facet labels at the point sizes the figure plan computes: figure layout, not chrome
    "review/features/image_browser/image_table/facet_view.py": 4,
    # A channel button filled with the channel's own colour (data)
    "review/features/image_browser/review_image/renderer.py": 1,
    # A comparison group's dot in its group colour (data)
    "review/features/stats/controller.py": 1,
    # Phone layout's rescale pass rewriting a widget's own font sizes in place (ARCHITECTURE §8, The UI scale); D29 owns it
    "ui/phone_shell.py": 1,
    # install_qss_refresh, the opt-in helper that re-applies a widget's own sheet on a style change: it exists to
    # carry a caller's per-instance sheet, so it writes whatever sheet the caller's factory gives it
    "widgets/_support.py": 1,
    # The demo's swatch in a well colour (data), under __main__
    "widgets/collapsible_section.py": 1,
    # A picker swatch in the colour it offers (data)
    "widgets/color_picker_popover.py": 1,
    # The badge's fill in the tone it is showing and its corner radius, half the diameter this instance was given
    "widgets/notice_badge.py": 1,
    # Plate dots and legend swatches in their state colours (data), and the legend's small size on a phone
    "widgets/plate_progress.py": 4,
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
