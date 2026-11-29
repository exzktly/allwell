"""What a Batch Export panel's Output form holds, as typed state (Qt-free).

Every mode's panel has one :class:`OutputState`: where the run's files go and in what format, the style preset its
figures take, and which destinations it writes to. The form's controls (``controls.py``) are bound to it, and the
runner reads it — never a widget — so a run is what the state says, whatever the controls are drawn as.

``to_files`` is the **Image files** destination, which defaults on; the deck and the gallery are offered only where the
build has Saved Plots, and are off until ticked. ``running`` is set for the length of a run: it locks the destination
boxes and the per-cell box, so what they show is what the run is using (``base_panel._destinations`` snapshots the same
answer, which is what keeps a mid-run click harmless).
"""

from __future__ import annotations

from dataclasses import dataclass

#: The image formats a run can write, in the order the Format list offers them.
FORMATS = ("png", "svg", "eps", "pdf")
#: What each format is, in the words beside the Format list.
FORMAT_HINTS = {"png": "300 DPI raster", "svg": "vector — text editable",
                "eps": "vector — text editable", "pdf": "vector"}


@dataclass
class OutputState:
    out_dir: str = ""
    fmt: str = "png"
    profile: str = "Custom"
    to_files: bool = True
    to_deck: bool = False
    to_gallery: bool = False
    cell_rows: bool = False
    running: bool = False
