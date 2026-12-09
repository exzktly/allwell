"""What the editor's legend names, worked out with no widget (row U24).

The legend is the key to the colours on the picture, so it must describe the picture that is there. With the outlines by link
state it names the four states; with them by track it says that the colour is the track (naming the four link states there
would key a picture that does not use them); and while the previous frame's outlines are laid over the frame (``P`` held) it
adds one entry for that overlay. :func:`legend_entries` is the one function that decides, and :mod:`.editor_legend_view` draws it.
"""

from __future__ import annotations

from dataclasses import dataclass

from review.features.tracking import link_state_compute as states

STATE, TRACK, PEEK = "state", "track", "peek"

TRACK_WORD = "Color is the track"
TRACK_MEANING = "Every cell is outlined in the color of its track, the same color in all three frames."
PEEK_WORD = "Previous frame (P held)"
PEEK_MEANING = "The outlines of the previous frame, laid over this one while P is held."


@dataclass(frozen=True)
class Entry:
    """One line of the legend: what kind it is, the state it keys (for a link state), its words and what they mean."""

    kind: str
    key: str
    word: str
    meaning: str


def legend_entries(by_track: bool, peeking: bool) -> tuple[Entry, ...]:
    """The entries to show: the four link states, or the one track line when outlines are by track, then the peek line while
    the previous frame is laid over this one."""
    if by_track:
        out = [Entry(TRACK, "track", TRACK_WORD, TRACK_MEANING)]
    else:
        out = [Entry(STATE, state, states.WORDS[state], states.MEANINGS[state]) for state in states.STATES]
    if peeking:
        out.append(Entry(PEEK, "peek", PEEK_WORD, PEEK_MEANING))
    return tuple(out)
