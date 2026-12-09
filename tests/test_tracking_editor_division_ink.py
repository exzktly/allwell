"""Rows U78 and U81: in the *Link state* color mode a division has its own ink, ``track_division``, and each count of divisions says what it counts.

J13's tracked movie (``tests/fixtures/tracked_dataset.py``): nucleus 2 divides into 3 and 4, which appear at index 4, so the
mother is in the division state at index 3, where she divides, and the daughters at index 4, where they appear; 3 divides
again into 5 and 6, which appear at index 8. Every other cell keeps the state it had. The middle frame's outlines and ids,
the neighbours' outlines, the inspector's *Cells by link state* key with its jump, and the folded key all read it; a Cut
that leaves the mother one daughter takes the division away.
"""

from __future__ import annotations

import numpy as np
import pytest

from review.features.tracking import editor_inspector_view as view
from review.features.tracking import link_state_compute as states
from review.features.tracking import problem_search_compute as psc
from review.features.tracking import strip_compute as sc
from tests.test_tracking_editor_inspector import Rig
from tests.test_tracking_editor_strip import pane_at
from tests.test_tracking_editor_tools import TP, clean_memo, desk  # noqa: F401 — fixtures
from ui import theme

pytest.importorskip("tifffile")

MAGENTA = theme.Colors.track_division.upper()


@pytest.fixture
def rig(qtbot, tmp_path):
    return Rig(qtbot, tmp_path)


def _inked(editor, mask: np.ndarray) -> set[int]:
    """The labels whose outline pixels in the middle frame are drawn in the division ink, read off the drawn outline image."""
    rgba = editor._rgba
    hit = (rgba[..., 3] > 0) & np.all(rgba[..., :3] == np.array([int(MAGENTA[i:i + 2], 16) for i in (1, 3, 5)]), axis=-1)
    return {int(v) for v in np.unique(mask[hit]) if v}


def _divided(editor) -> set[int]:
    return {label for label, state in editor.cell_states().items() if state == states.DIVISION}


@pytest.mark.parametrize("index, expected", [(3, {2}), (4, {3, 4}), (5, set()), (7, {3}), (8, {5, 6})])
def test_the_mother_where_she_divides_and_her_daughters_where_they_appear_are_drawn_in_the_division_ink_and_nothing_else(
        rig, index, expected):
    rig.goto(index)
    mask = rig.effective(index)
    assert _divided(rig.editor) == expected
    assert _inked(rig.editor, mask) == expected
    for label in rig.editor.id_texts():
        assert (rig.editor.id_ink(label) == MAGENTA) is (label in expected), label


def test_the_previous_frame_draws_the_mother_in_the_division_ink(rig):
    rig.goto(4)
    pane_at(rig, sc.PREVIOUS, TP[3])
    pane = rig.editor.pane(sc.PREVIOUS)
    assert pane.outline_at(22, 10)[0] == MAGENTA                        # cell 2's top-left outline pixel at 01h30m
    rows, cols = np.nonzero(pane.mask() == 1)
    assert pane.outline_at(int(rows.min()), int(cols.min()))[0] == theme.Colors.track_linked.upper()


def test_the_inspector_counts_the_division_and_its_entry_jumps_to_the_first_daughter(rig):
    rig.goto(4)
    summary = rig.ready()
    assert [(c.word, c.count) for c in summary.counts if c.state == states.DIVISION] == [("In a division", 2)]
    assert rig.inspector.value_text(f"count:{states.DIVISION}") == "2"
    rig.press(view.COUNT_PREFIX + states.DIVISION)
    assert rig.ready().label == 3 and rig.editor.tools().nav.focus == (TP[4], 3)


def test_each_division_count_names_what_it_counts(rig):
    """Row U81. At index 4 of J13's field 001 three numbers about divisions are on show and all differ: the link-state row
    counts the cells in a division here (daughters 3 and 4: 2), *Problems ahead* the divisions from this frame on (3 divides at
    index 7: 1), and the *Splits* jump the divisions in the whole field (2 at index 3, 3 at index 7: 2). Each label says which."""
    rig.goto(4)
    summary = rig.ready()
    assert [(c.word, c.count) for c in summary.counts if c.state == states.DIVISION] == [("In a division", 2)]
    assert [(p.word, p.count) for p in summary.problems if p.kind == psc.DIVISION] == [("Divisions ahead", 1)]
    assert rig.inspector.button(view.COUNT_PREFIX + states.DIVISION).text() == "In a division"
    assert "Divisions ahead" in rig.inspector.texts() and rig.inspector.value_text(f"problem:{psc.DIVISION}") == "1"
    splits = rig.editor.tools().nav.jump_button(psc.DIVISION)
    assert splits.text() == "Splits \u00b7 2"
    assert splits.toolTip() == ("Jump to the next cell that divides, from this frame forward. "
                                "The count is of the whole field: 2 divisions. Key: 3.")


def test_the_folded_key_names_the_division(rig):
    words = [entry.word for entry in rig.editor.legend().entries()]
    assert words[-1] == "Division" and words.count("Division") == 1


def test_a_cut_that_leaves_the_mother_one_daughter_takes_the_division_away(rig):
    rig.goto(4)
    rig.tool("Cut")
    rig.cell(20, 12)                                                 # cell 3, a daughter of 2
    rig.settle(4)
    rig.qtbot.waitUntil(lambda: rig.editor.cell_states().get(3) == states.NO_PARENT, timeout=10000)
    assert _divided(rig.editor) == set()                             # 4 is 2's one daughter now: plainly linked
    assert _inked(rig.editor, rig.effective(4)) == set()
    rig.goto(3)
    assert _divided(rig.editor) == set()                             # and 2 no longer divides
