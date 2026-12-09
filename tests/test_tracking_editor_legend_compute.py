"""Row U24: what the editor's legend names in each mode, on no widget. The entries are written out here from the design, not read
off the function: link state names the four states, track names only the track, and the peek line comes and goes with the key."""

from __future__ import annotations

from review.features.tracking import editor_legend_compute as lc
from review.features.tracking import link_state_compute as states


def words(by_track: bool, peeking: bool) -> list[str]:
    return [e.word for e in lc.legend_entries(by_track, peeking)]


def test_by_link_state_the_legend_names_the_five_states_in_the_viewer_s_words_and_nothing_else():
    assert words(False, False) == ["Linked", "No parent", "No daughter", "No parent, no daughter", "Division"]
    assert [e.key for e in lc.legend_entries(False, False)] == list(states.STATES)
    assert all(e.kind == lc.STATE and e.meaning for e in lc.legend_entries(False, False))


def test_by_track_the_legend_says_the_color_is_the_track_and_names_no_link_state():
    entries = lc.legend_entries(True, False)
    assert [e.word for e in entries] == ["Color is the track"] and entries[0].kind == lc.TRACK
    assert not {"Linked", "No parent", "No daughter"} & set(words(True, True))      # the link states key no picture here


def test_holding_p_adds_one_line_for_the_previous_frame_in_either_mode_and_releasing_removes_it():
    assert words(False, True) == [*words(False, False), "Previous frame (P held)"]
    assert words(True, True) == ["Color is the track", "Previous frame (P held)"]
    assert lc.legend_entries(False, True)[-1].kind == lc.PEEK
