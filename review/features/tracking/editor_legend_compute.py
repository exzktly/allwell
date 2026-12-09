"""What the editor's key to its outline colors names, worked out with no widget (rows U24 and U47).

The key describes the picture that is there. With the outlines by link state it names the four states; with them by track it
says that the color is the track (naming the four link states there would key a picture that does not use them); while the
previous frame's outlines are laid over the frame (``P`` held) it adds one entry for that overlay; and while the frame shows
the dashed ghosts of cells lost from the previous frame it adds one entry for those.

The key has two homes and one decision. With the cell inspector open it is the inspector's frame summary: each *Cells by link
state* row carries its state's swatch, and :func:`extra_entries` is what the summary adds under those rows (the track line,
the peek, the ghosts). With the inspector folded it is one caption line beside the lineage band's key
(:class:`.editor_legend_view.EditorLegend`), drawing every entry of :func:`legend_entries`. Both read the same entries, so the
two can never key the picture differently.
"""

from __future__ import annotations

from dataclasses import dataclass

from review.features.tracking import link_state_compute as states

STATE, TRACK, PEEK, GHOST = "state", "track", "peek", "ghost"

TRACK_WORD = "Color is the track"
TRACK_MEANING = "Every cell is outlined in the color of its track, the same color in all three frames."
PEEK_WORD = "Previous frame (P held)"
PEEK_MEANING = "The outlines of the previous frame, laid over this one while P is held."
GHOST_WORD = "Lost from the previous frame"
GHOST_MEANING = ("A cell of the previous frame that no cell of this frame names as its parent, drawn dashed where it was. "
                 "With Link armed and a cell picked, click it to make it that cell's parent.")


@dataclass(frozen=True)
class Entry:
    """One line of the key: what kind it is, the state it keys (for a link state), its words and what they mean."""

    kind: str
    key: str
    word: str
    meaning: str


def extra_entries(by_track: bool, peeking: bool, ghosts: bool = False) -> tuple[Entry, ...]:
    """The entries besides the four link states: the track line when outlines are by track, the peek line while the previous
    frame is laid over this one, and the ghost line while the frame shows a lost cell."""
    out = [Entry(TRACK, "track", TRACK_WORD, TRACK_MEANING)] if by_track else []
    if peeking:
        out.append(Entry(PEEK, "peek", PEEK_WORD, PEEK_MEANING))
    if ghosts:
        out.append(Entry(GHOST, "ghost", GHOST_WORD, GHOST_MEANING))
    return tuple(out)


def legend_entries(by_track: bool, peeking: bool, ghosts: bool = False) -> tuple[Entry, ...]:
    """Every entry to show, in order: the four link states (or none, when outlines are by track), then :func:`extra_entries`."""
    out = [] if by_track else [Entry(STATE, state, states.WORDS[state], states.MEANINGS[state]) for state in states.STATES]
    return (*out, *extra_entries(by_track, peeking, ghosts))
