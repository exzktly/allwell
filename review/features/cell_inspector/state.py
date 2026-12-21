"""The inspector's state: the view it shows, never a selection of its own (the cell is ``review.core.focus_state.FocusState.cell``).

Dataclass only. Not written to the dataset: a Saved Plot of an inspector carries these values in its own parameters
(``inspector_view.CellInspectorCard.params``)."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class CellInspectorState:
    #: The channel the triplet shows; ``""`` until the first cell is shown (then the page's active image channel).
    channel: str = ""
    #: The surface's view angles in degrees.
    azim: float = -60.0
    elev: float = 20.0
    show_neighbours: bool = False
    #: Where the focused cell sits on its track, 0-based over ``tracking.track_frames``; ``None`` for a cell in no track.
    track_index: int | None = None
    #: A counter that only rises: a read whose number is no longer this one is dropped.
    request: int = 0

    def reset_view(self) -> None:
        self.azim, self.elev = -60.0, 20.0
