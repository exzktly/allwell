"""The rosters of the design-language guards: per file, how many sites of each rule's breach existed when the
guard was written. Each only shrinks (``tests/_design_scan.py``); the rules they hold are in
``_Docs/Markdowns/ARCHITECTURE.md`` §8, *The design language* (text roles, buttons, spacing and style sheets, wording). Generated once from the tree and edited down by hand from then on — never regenerated upward.
"""

from __future__ import annotations

TEXT_ROLE: dict[str, int] = {
    # Group rows of the parameter tree set bold: tree items, which the text roles do not reach, in a tree that
    # shows the whole raw pipeline_info.json (the design language kept it a tree).
    "review/features/home/pipeline_info/tab_view.py": 3,
}
BUTTON_CONSTRUCTOR: dict[str, int] = {
    # The "Send back to All-Well" button docked in Motile Tracker's own napari window. That file is run by path with
    # the Python of a separate environment that holds Motile Tracker and no All-Well, so it cannot import ui.buttons;
    # the button belongs to napari's Qt (qtpy), not to this app's window, and napari's theme styles it.
    "review/features/tracking/_motile_launcher.py": 1,
}
STYLE_SHEET: dict[str, int] = {
    # The figure's facet labels at the point sizes the figure plan computes: figure layout, not chrome
    "review/features/image_browser/image_table/facet_view.py": 4,
    # Phone layout's rescale pass rewriting a widget's own font sizes in place (ARCHITECTURE §8, The UI scale), which owns these sizes
    "ui/phone_shell.py": 1,
}
SPACING: dict[str, int] = {
    # -1 is Qt's "use the style's spacing" sentinel, restored when phone layout ends: not a gap.
    "review/features/home/groups/tab_view.py": 1,
    # The margin round the Image Table's tiles and their gap read from the user's settings: the figure's own
    # layout, not chrome.
    "review/features/image_browser/image_table/controller.py": 2,
    # Qt's -1 "use the style's spacing" sentinel, restored when phone layout ends: not a gap. (The touch points
    # are spacing tokens times the phone unit since #1375.)
    "ui/phone_shell.py": 1,
    # The run plate's column gap (14), plate-to-caption gap (6) and legend dot-to-label gap (7, twice), each named
    # with its measured reason beside it: the scale's neighbours crowd the plate or wrap the rail's text. Seen once
    # the guard read numbers held in constants (#1385 review row D3).
    "widgets/plate_progress.py": 4,
    # The stage rows' dot-to-label gap, the same 7 px and the same reason as the plate legend's.
    "widgets/run_dashboard.py": 1,
}
SENTENCE_CASE: dict[str, int] = {
}
STATE_IN_LABEL: dict[str, int] = {
}
UNSET: dict[str, int] = {
}
