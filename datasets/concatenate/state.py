"""What the Concatenate Datasets page holds, as one typed object.

The page kept its three folders, its gap, the in-place choice and the destination of its last run in widgets and loose
attributes, and each method that changed one hand-set the others. They are fields here; the controls are rendered from
specs (``datasets.concatenate.controls``) and one binder keeps them on this state, and the controller reads the state
through the page. The three folders are kept equal to the page's ``widgets.path_field.PathField``s, which own what a
path says about itself (a refused folder, a queued job's pending output); the gap text is kept equal to its box, and
the in-place choice to its radio button (the one control here the builder has no kind for).
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class ConcatenateState:
    """The Concatenate page's settings and what it knows of its last run."""

    dataset1: str = ""
    dataset2: str = ""
    destination: str = ""
    #: The gap box's text: the pre-filled default until the person types their own.
    gap_text: str = ""
    #: Add dataset 2 to dataset 1 in place rather than write a new dataset.
    in_place: bool = False
    #: The first picked dataset holding an in-place addition a crash left unfinished ("" when none), which *Undo the
    #: unfinished addition* offers to undo, and whether that undo is running.
    undo_root: str = ""
    undo_busy: bool = False
    #: A concatenation is running: its inputs are locked.
    running: bool = False
    #: The destination of the last successful run, which the Open button opens; empty when no run has finished since
    #: a field last changed or a run started.
    dest_root: str = ""
