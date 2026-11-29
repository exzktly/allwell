"""What the Merge Plates page holds, as one typed object.

The page kept its settings in its widgets (three path fields, a check box, a text box) and read them back by asking
the widgets. They are fields here; the controls are rendered from specs (``datasets.merge_plates.controls``) and one
binder keeps them on this state, and the controller reads the state through the page. The three folders are kept
equal to the page's ``widgets.path_field.PathField``s, which own what a path says about itself (a refused folder, a
queued job's pending output).
"""

from __future__ import annotations

from dataclasses import dataclass

#: The well the remap starts at when the person has not typed one.
DEFAULT_REMAP_ORIGIN = "E01"


@dataclass
class MergePlatesState:
    """The Merge Plates page's settings and where its last run wrote."""

    dataset1: str = ""
    dataset2: str = ""
    destination: str = ""
    #: Place dataset 2 starting at *remap_origin* rather than where its wells are.
    remap_enabled: bool = False
    remap_origin: str = DEFAULT_REMAP_ORIGIN
    #: A merge is running: its inputs are locked.
    running: bool = False
    #: The destination of the last successful merge, which the *Open merged dataset in Review* button opens; empty
    #: when no merge has finished since a run started.
    dest_root: str = ""
