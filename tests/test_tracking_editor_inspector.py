"""Rows U30 to U32: the editor's cell inspector, driven through a real editor and real mouse and key events.

J13's tracked dataset (``tests/fixtures/tracked_dataset.py``) in field 001, opened through the page's real *Correct tracks* menu
with ``tests.test_tracking_editor_tools.Page``, the inspector built by :func:`attach_inspector` and hosted in a plain window
beside it (the editor's own layout is not this feature's). The fixture's CSV is given the columns a real run writes that the
fixture leaves out (``*_total_intensity`` and the max / min / std, ``shape_solidity``, the ``qc_*`` columns, an smFISH count), with
values chosen per cell so that a wrong row or a wrong column cannot show the right number: ``qc_region_area`` is ``30 + id``,
``shape_solidity`` ``0.9 + id / 1000``, the smFISH count ``10 + id``, ``qc_touches_border`` is 1 for cell 7 alone, and cell 8
has no ``qc_edge_focus``.

The script (cells are 5 x 5 squares of their own label, ``(row, col)`` the centre, index ``i`` the ``i``-th half hour): 1 at
``(8, 8 + 2i)`` for every index; 2 at ``(24, 12)`` for ``i`` 0 to 3, dividing into 3 at ``(20, 12)`` (``i`` 4 to 7) and 4 at
``(30, 12)`` (``i`` 4 to 11); 3 divides into 5 at ``(17, 12)`` and 6 at ``(23, 12)`` (``i`` 8 to 11); 7 at ``(40 - 7i, 40)`` for
``i`` 0 to 5; 8 at ``(44, 24)`` for ``i`` 0 to 6. The GFP mean of A01 is ``100 + 10i + n`` for script number ``n``.
"""

from __future__ import annotations

import threading

import numpy as np
import pandas as pd
import pytest
from PySide6.QtGui import QGuiApplication
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel

from domain.image_identity import normalize_fov
from review.features.tracking import controller
from review.features.tracking import editor_inspector_view as view
from review.features.tracking import inspector_compute as ic
from review.features.tracking import link_state_compute as states
from review.features.tracking import problem_search_compute as psc
from review.features.tracking import strip_compute as sc
from review.features.tracking.viewer_view import link_ink
from tests.test_tracking_editor import _shown
from tests.test_tracking_editor_strip import hover
from tests.test_tracking_editor_tools import TP, Page, clean_memo, desk  # noqa: F401 — fixtures
from ui import theme

pytest.importorskip("tifffile")

CENTRE = {1: lambda i: (8, 8 + 2 * i), 2: lambda i: (24, 12), 3: lambda i: (20, 12), 4: lambda i: (30, 12),
          5: lambda i: (17, 12), 6: lambda i: (23, 12), 7: lambda i: (40 - 7 * i, 40), 8: lambda i: (44, 24)}


@pytest.fixture(autouse=True)
def a_real_runs_columns(monkeypatch, tmp_path):
    """Give the fixture's CSV the columns the pipeline writes and the fixture leaves out, per cell."""
    from tests import test_tracking_viewer as viewer_tests
    from tests.fixtures.tracked_dataset import build_tracked_dataset

    def build(*args, **kwargs):
        ds = build_tracked_dataset(*args, **kwargs)
        for path in ds.out_dir.glob("measurements_*.csv"):
            frame = pd.read_csv(path)
            n = frame["nucleus_id"]
            frame["gfp_total_intensity"] = frame["gfp_mean_intensity"] * 25
            frame["gfp_max_intensity"] = frame["gfp_mean_intensity"] + 10
            frame["gfp_min_intensity"] = frame["gfp_mean_intensity"] - 10
            frame["gfp_std_intensity"] = 2.5
            frame["shape_solidity"] = 0.9 + n / 1000
            frame["qc_region_area"] = 30 + n
            frame["qc_touches_border"] = (n == 7).astype(int)
            frame["qc_edge_focus"] = np.where(n == 8, np.nan, 1.8)
            frame["gfp_smfish_count"] = 10 + n
            frame.to_csv(path, index=False)
        return ds

    monkeypatch.setattr(viewer_tests, "build_tracked_dataset", build)


class Rig(Page):
    """A :class:`Page` with its inspector, which the editor attaches in its reserved right column."""

    def __init__(self, qtbot, tmp_path, **kwargs) -> None:
        super().__init__(qtbot, tmp_path, **kwargs)
        self.inspector = self.editor.cell_inspector                   # the editor attaches it in its reserved column
        self.editor.show()
        self.feed = self.inspector.findChild(view.InspectorFeed)

    def ready(self) -> ic.InspectorState:
        """Wait until the rows of the frame on show have been read, and return the state shown."""
        self.qtbot.waitUntil(lambda: not self.feed.reading() and not getattr(self.inspector.state(), "reading", False), timeout=10000)
        return self.inspector.state()

    def pick(self, label: int, index: int, tool: str = "Link") -> ic.CellState:
        """Pick cell *label* of frame *index* with *tool* (Link picks without writing) and return its settled state."""
        self.tools.cancel()                                           # let go of an earlier pick
        self.goto(index)
        if self.tools.tool != tool:                                   # the button is a toggle: pressing the chosen tool drops it
            self.tool(tool)
        self.cell(*CENTRE[label](index))
        state = self.ready()
        assert isinstance(state, ic.CellState) and state.label == label
        return state

    def hover_cell(self, label: int, index: int) -> None:
        hover(self, *CENTRE[label](index))

    def press(self, name: str) -> None:
        self.qtbot.mouseClick(self.inspector.button(name), Qt.LeftButton)

    def redraw_8(self, index: int = 5) -> None:
        """Redraw cell 8 as a 6 x 6 square (rows 42 to 47, columns 22 to 27): 36 pixels, where it had 25."""
        self.goto(index)
        self.tool("Redraw")
        self.cell(*CENTRE[8](index))
        for x, y in ((22, 42), (28, 42), (28, 48), (22, 48)):
            self.click(x, y)
        self.key(Qt.Key_Return)
        self.settle(index)


@pytest.fixture
def rig(qtbot, tmp_path):
    return Rig(qtbot, tmp_path)


def _track(page, nucleus: int) -> int:
    return page.ds.expected["A01"]["track_ids"]["001"][nucleus][0]


# ── U30: one cell ───────────────────────────────────────────────────────────────────────────────────────────


def test_a_picked_cell_shows_its_identity_its_lineage_as_chips_and_its_link_state_in_words_and_ink(rig):
    state = rig.pick(3, 7)                                          # 3 lives 4-7, has parent 3 at 6, divides at 8 into 5 and 6
    assert (state.label, state.timepoint, state.frame, state.frames, state.hovering) == (3, TP[7], 8, 12, False)
    assert state.track_id == _track(rig, 3) and state.link_state == rig.editor.cell_states()[3] == states.DIVISION
    assert state.parent == ic.Chip(f"3 @ {TP[6]}", TP[6], 3)
    assert [c.text for c in state.daughters] == [f"5 @ {TP[8]}", f"6 @ {TP[8]}"]
    assert (state.track_start.text, state.track_end.text) == (f"Starts {TP[4]}", f"Ends {TP[7]}")
    inspector = rig.inspector
    assert inspector.heading_text() == "Cell 3"
    texts = inspector.texts()
    assert f"track {_track(rig, 3)} · {TP[7]} (frame 8 of 12)" in texts and "Division" in texts
    assert [t for t in texts if "@" in t] == [f"3 @ {TP[6]}", f"5 @ {TP[8]}", f"6 @ {TP[8]}"]
    chip = inspector.link_chip()
    assert chip.ink() == link_ink(states.DIVISION) and chip.text() == "Division"


@pytest.mark.parametrize("label, index, state, word", [
    (7, 3, states.NEITHER, "Linked"), (9, 3, states.BOTH, "No parent, no daughter"), (8, 6, states.NO_DAUGHTER, "No daughter"),
    (4, 4, states.DIVISION, "Division"), (4, 5, states.NEITHER, "Linked"),
])
def test_the_chip_names_the_state_the_editor_draws_and_its_dot_is_that_states_ink(rig, label, index, state, word):
    if label == 9:
        rig.goto(index)
        rig.tool("Link")
        rig.cell(44, 44)
        cell = rig.ready()
    else:
        cell = rig.pick(label, index)
    assert cell.link_state == rig.editor.cell_states()[label] == state
    chip = rig.inspector.link_chip()
    assert chip.text() == word and chip.ink() == link_ink(state)
    centre = chip._dot.geometry().center()                          # the chip paints its dot where its dot widget sits
    pixel = chip.grab().toImage().pixelColor(centre).name().upper()
    assert pixel == link_ink(state).upper()                          # what is drawn, not what was asked for


def test_a_lineage_chip_steps_to_the_frame_and_focuses_the_cell_it_names_as_a_jump_does(rig):
    rig.pick(3, 7)
    rig.press(f"InspectorChip_3 @ {TP[6]}")                          # the parent
    _shown(rig.qtbot, rig.editor, TP[6])
    assert (rig.editor.shown_timepoint(), rig.editor.focus_label()) == (TP[6], 3)
    assert rig.editor.tools().nav.focus == (TP[6], 3)
    assert "Cell 3 at" in rig.editor.message_text()
    state = rig.ready()
    assert (state.label, state.timepoint, state.focused) == (3, TP[6], True)
    rig.press(f"InspectorChip_3 @ {TP[7]}")                          # its daughter, back where it was picked
    _shown(rig.qtbot, rig.editor, TP[7])
    rig.press(f"InspectorChip_6 @ {TP[8]}")                          # one of the two daughters of the division
    _shown(rig.qtbot, rig.editor, TP[8])
    assert (rig.editor.shown_timepoint(), rig.editor.focus_label()) == (TP[8], 6)
    assert rig.ready().label == 6


def test_the_track_chips_go_to_the_first_and_last_cell_of_the_cells_track(rig):
    rig.pick(3, 6)
    rig.press(f"InspectorChip_Starts {TP[4]}")
    _shown(rig.qtbot, rig.editor, TP[4])
    assert (rig.editor.shown_timepoint(), rig.editor.focus_label()) == (TP[4], 3)
    rig.press(f"InspectorChip_Ends {TP[7]}")
    _shown(rig.qtbot, rig.editor, TP[7])
    assert rig.editor.focus_label() == 3 and rig.editor.tools().nav.focus == (TP[7], 3)


# ── U30: what is measured ───────────────────────────────────────────────────────────────────────────────────

CELL_3_AT_7 = {                                                      # GFP mean 100 + 10 * 7 + 3 = 173; cell 3 is not on the border
    "Area (px)": "25", "GFP mean intensity": "173.0", "GFP total intensity": "4325", "DAPI mean intensity": "50.0",
    "Solidity": "0.903", "Shape centroid row": "20.0", "Shape centroid col": "12.0", "Shape circularity": "0.785",
    "Region area (px)": "33", "Touches border": "no", "Edge focus": "1.800", "GFP smFISH count": "13",
    "GFP max intensity": "183.0", "GFP min intensity": "163.0", "GFP std intensity": "2.5",
}


def test_a_picked_cell_shows_the_measurements_of_its_own_row_exactly_and_the_per_channel_extremes_behind_a_fold(rig):
    rig.pick(3, 7)
    shown = {k: v for k, v in rig.inspector.values().items() if k != "track"}
    assert shown == CELL_3_AT_7
    section = rig.inspector.more_section()
    assert section is not None and not section.isExpanded()          # max, min and std are folded
    folded = [m.name for m in rig.inspector.state().more]
    assert folded == ["GFP max intensity", "GFP min intensity", "GFP std intensity"]
    border = rig.pick(7, 3)                                          # cell 7 is the one on the border
    assert dict((m.name, m.value) for m in border.measures)["Touches border"] == "yes"
    assert rig.inspector.value_text("Region area (px)") == "37"      # 30 + 7: this cell's row, not the last one read


def test_a_value_that_was_not_measured_reads_not_measured_never_zero(rig):
    rig.pick(8, 5)                                                   # cell 8 has no edge focus in the file
    assert rig.inspector.value_text("Edge focus") == "not measured"
    assert rig.inspector.value_tip("Edge focus") == ""               # the file gives no reason, and none is made up
    assert rig.inspector.value_text("Area (px)") == "25"
    assert "0" not in rig.inspector.value_text("Edge focus")


def test_the_projectors_reason_for_a_value_it_could_not_measure_is_shown_with_not_measured(rig, monkeypatch):
    from review.features.tracking import _mask_projector as projector
    from review.features.tracking.mask_projection_compute import MaskPlan

    why, frame_why = "the raw archive is not on this machine", "the frame could not be re-measured"
    plan = MaskPlan(reshaped=frozenset({("1", TP[5], 8)}), unmeasured={("1", TP[5], 8): why},
                    neighbours_unmeasured={("1", TP[5]): frame_why})
    monkeypatch.setattr(projector, "plan_for", lambda ctx, well: plan)
    cell = rig.pick(8, 5)
    assert ic.RESHAPED in cell.status
    for name in ("Area (px)", "GFP mean intensity", "Solidity", "Touches border"):
        assert rig.inspector.value_text(name) == "not measured" and rig.inspector.value_tip(name) == why
    assert why in rig.inspector.texts()                              # also written out under the figures, not only in a tip
    other = rig.pick(7, 5)                                           # an untouched neighbour: only the whole-image column moves
    assert rig.inspector.value_text("Area (px)") == "25" and rig.inspector.value_text("Region area (px)") == "not measured"
    assert rig.inspector.value_tip("Region area (px)") == frame_why


@pytest.mark.parametrize("landed", [False, True], ids=["before the pages are re-projected", "after the pages are re-projected"])
def test_a_reshaped_cell_shows_its_re_measured_area_not_the_one_in_the_file(rig, monkeypatch, landed):
    from review.data.data_loading import get_rows

    if not landed:
        monkeypatch.setattr(controller, "_land", lambda ctx, well: None)   # the cache keeps the file's values
    rig.redraw_8()
    rig.tool("Link")
    rig.cell(*CENTRE[8](5))
    cell = rig.ready()
    from review.features.tracking import _mask_projector as projector

    plan = projector.plan_for(rig.ctx, "A01")
    measured = plan.measured[("1", TP[5], 8)]
    assert measured["area_px"] == 36.0                               # the new outline's pixels, measured by the pipeline's own code
    assert dict((m.name, m.value) for m in cell.measures)["Area (px)"] == "36"
    assert rig.inspector.value_text("Area (px)") == "36"
    assert rig.inspector.value_text("GFP mean intensity") == ic.format_number(measured["gfp_mean_intensity"], ic.decimals_for("gfp_mean_intensity"))
    assert cell.status == (ic.RESHAPED,)
    cached = get_rows(rig.ctx, "A01")
    row = cached[(cached["fov"].astype(str).map(normalize_fov) == normalize_fov("001")) & (cached["timepoint"] == TP[5]) & (cached["nucleus_id"] == 8)].iloc[0]
    assert (float(row["area_px"]) == 36.0) is landed                 # without the overlay the cache's 25 would have been shown


def test_a_cell_the_editor_created_is_created_and_shows_the_area_it_was_measured_at(rig):
    rig.goto(5)
    rig.tool("Draw")
    for x, y in ((30, 30), (38, 30), (38, 34), (30, 34)):             # 8 x 4 = 32 pixels, the new cell is label 9
        rig.click(x, y)
    rig.key(Qt.Key_Return)
    rig.settle(5)
    rig.qtbot.waitUntil(lambda: 9 in rig.editor.cell_states(), timeout=10000)
    rig.tool("Link")
    rig.cell(32, 34)
    cell = rig.ready()
    assert (cell.label, cell.status) == (9, (ic.CREATED, ic.TRACK_EDITED))
    assert rig.inspector.value_text("Area (px)") == "32"
    assert [e.words for e in cell.edits] == ["Added cell 9."]


def _link_names(rig) -> list[str]:
    """The captions of the pane's *Links* section, top to bottom, as drawn."""
    (links,) = [s for s in rig.inspector.sections() if s.titleText() == "Links"]
    names = ("Previous frame", "Parent", "Earlier frame", "Next frame", "Daughters", "Later frame", "Track")
    found = [lab for lab in links.body().findChildren(QLabel) if lab.text() in names]
    return [lab.text() for lab in sorted(found, key=lambda lab: lab.mapTo(links.body(), lab.rect().topLeft()).y())]


def test_the_links_are_named_again_when_a_division_is_cut_and_linked_back(rig):
    rig.pick(3, 7)                                                    # 3 divides into 5 and 6 at the next frame
    assert _link_names(rig) == ["Previous frame", "Daughters", "Track"]
    rig.pick(6, 8)
    assert _link_names(rig) == ["Parent", "Next frame", "Track"]
    rig.tools.cancel()
    rig.tool("Cut")
    rig.cell(*CENTRE[5](8))                                           # 3 is left with one linked cell: no division
    rig.qtbot.waitUntil(lambda: len(rig.track_ops()) == 1, timeout=10000)
    rig.settle(8)
    rig.qtbot.waitUntil(lambda: rig.editor.cell_states().get(5) == states.NO_PARENT, timeout=10000)
    assert [c.label for c in rig.pick(3, 7).daughters] == [6]
    assert _link_names(rig) == ["Previous frame", "Next frame", "Track"]
    rig.pick(6, 8)
    assert _link_names(rig) == ["Previous frame", "Next frame", "Track"]
    rig.tools.cancel()
    rig.goto(8)
    if rig.tools.tool != "Link":                                      # the button is a toggle
        rig.tool("Link")
    rig.cell(*CENTRE[5](8))                                           # the child, then its parent a frame back
    rig.goto(7)
    rig.cell(*CENTRE[3](7))
    rig.qtbot.waitUntil(lambda: len(rig.track_ops()) == 2, timeout=10000)
    rig.settle(7)
    assert len(rig.pick(3, 7).daughters) == 2
    assert _link_names(rig) == ["Previous frame", "Daughters", "Track"]
    rig.pick(6, 8)
    assert _link_names(rig) == ["Parent", "Next frame", "Track"]


# ── U30: the edits to a cell, and Undo ──────────────────────────────────────────────────────────────────────


def test_the_undo_link_beside_an_edit_to_a_cell_withdraws_that_cells_operations_and_no_others(rig):
    rig.redraw_8()
    rig.tool("Cut")
    rig.cell(*CENTRE[1](5))
    rig.qtbot.waitUntil(lambda: len(rig.track_ops()) == 1, timeout=10000)
    cut_id = rig.track_ops()[0]["id"]
    (redraw_op,) = rig.mask_ops()
    cell = rig.pick(8, 5)
    assert [e.words for e in cell.edits] == ["Redrew cell 8."] and cell.edits[0].key == redraw_op["id"]
    assert cell.status == (ic.RESHAPED,) and rig.inspector.value_text("Area (px)") == "36"
    rig.press(f"InspectorUndo_{redraw_op['id']}")                     # the older edit, not the newest
    assert rig.mask_ops() == []                                       # its operations are gone from the file
    assert [op["id"] for op in rig.track_ops()] == [cut_id]           # the Cut on another cell is not
    history = rig.editor.tools().history
    assert [e.words for e in history.done] == ["Cut the link of cell 1."] and [e.words for e in history.undone] == ["Redrew cell 8."]
    assert rig.editor.message_text() == "Undone: redrew cell 8."
    rig.qtbot.waitUntil(lambda: rig.inspector.state().edits == () and rig.inspector.state().label == 8, timeout=10000)
    state = rig.ready()
    assert state.status == () and rig.inspector.value_text("Area (px)") == "25"    # the cell is the file's again
    rig.editor.tools().redo()                                          # and Redo writes it back
    assert [op["id"] for op in rig.mask_ops()] == [redraw_op["id"]]


def test_after_undo_the_inspector_never_keeps_the_withdrawn_area_whichever_worker_lands_first(rig, monkeypatch):
    """The read of the rows and the re-measurement that follows the Undo run on two workers. Until the re-measurement lands,
    the well's held frame still carries the area the redraw projected onto it (36) and no plan is left to say otherwise, so
    a read that wins the race reads 36. Here the re-measurement is held until such a read has returned (or, when the
    inspector does not read while it waits, until the frame is on show), which is the order CI met by chance. While it is
    held the inspector says it is reading and shows no area (never the withdrawn 36), and once it lands the cell settles at
    the file's 25."""
    from review.features.tracking import _inspector_reads as reads
    from review.features.tracking import _mask_projector

    rig.redraw_8()
    (redraw_op,) = rig.mask_ops()
    rig.pick(8, 5)
    assert rig.inspector.value_text("Area (px)") == "36"
    release = threading.Event()
    real_read, real_prepare = reads.read_frame_rows, _mask_projector.prepare

    def read_then_release(*args):
        rows = real_read(*args)
        release.set()                                                  # the read has returned before the landing starts
        return rows

    def held_prepare(ctx, well):
        assert release.wait(10), "the re-measurement was never released"
        return real_prepare(ctx, well)

    monkeypatch.setattr(reads, "read_frame_rows", read_then_release)
    monkeypatch.setattr(_mask_projector, "prepare", held_prepare)
    rig.press(f"InspectorUndo_{redraw_op['id']}")
    rig.settle(5)
    rig.qtbot.waitUntil(lambda: not rig.feed._busy and rig.inspector.state().edits == (), timeout=10000)
    waiting = rig.inspector.state()                                    # held: the inspector says it is reading, and no area
    assert waiting.reading and rig.feed.reading() and "Area (px)" not in rig.inspector._values
    assert ic.READING in waiting.notes and ic.NO_ROW not in waiting.notes
    release.set()
    rig.qtbot.waitUntil(lambda: not controller.mask_landing_pending(rig.editor.ctx, "A01"), timeout=10000)
    state = rig.ready()
    assert state.label == 8 and state.status == () and rig.inspector.value_text("Area (px)") == "25"


def _held_re_measurement(monkeypatch):
    """Hold the re-measurement that follows a save or an Undo until the returned event is set."""
    from review.features.tracking import _mask_projector

    release = threading.Event()
    real_prepare = _mask_projector.prepare

    def held_prepare(ctx, well):
        assert release.wait(20), "the re-measurement was never released"
        return real_prepare(ctx, well)

    monkeypatch.setattr(_mask_projector, "prepare", held_prepare)
    return release


def _pick_without_waiting(rig, label: int, index: int) -> ic.CellState:
    """``rig.pick`` without ``ready()``, for a cell that is meant to be reading."""
    rig.tools.cancel()
    rig.goto(index)
    if rig.tools.tool != "Link":
        rig.tool("Link")
    rig.cell(*CENTRE[label](index))
    rig.qtbot.waitUntil(lambda: not rig.feed._busy and getattr(rig.inspector.state(), "label", None) == label, timeout=10000)
    return rig.inspector.state()


def _pending(rig) -> bool:
    return controller.mask_landing_pending(rig.editor.ctx, "A01")


def test_after_a_plain_redraw_an_untouched_cell_keeps_its_value_while_the_landing_runs(rig, monkeypatch):
    """Nothing was withdrawn, so the held rows plus the plan's neighbour overlay are right for every cell: an untouched cell
    shows its 25 and is not *reading*, a Merge pair of untouched cells shows 25 and 25 (not *not measured*), and the redrawn
    cell shows the plan's 36, all while the re-measurement is out."""
    release = _held_re_measurement(monkeypatch)
    rig.redraw_8()
    state = rig.pick(3, 5)
    assert _pending(rig) and not rig.feed.reading() and not state.reading
    assert rig.inspector.value_text("Area (px)") == "25" and ic.READING not in state.notes
    rig.pick(8, 5)
    assert _pending(rig) and rig.inspector.value_text("Area (px)") == "36" and not rig.feed.reading()
    rig.tools.cancel()
    rig.goto(5)
    rig.tool("Merge")
    rig.cell(*CENTRE[7](5))
    rig.cell(*CENTRE[3](5))
    rig.qtbot.waitUntil(lambda: isinstance(rig.inspector.state(), ic.PairState) and not rig.feed._busy, timeout=10000)
    assert _pending(rig)
    assert [(c.label, c.area) for c in rig.inspector.state().columns] == [(7, "25"), (3, "25")]
    release.set()
    rig.qtbot.waitUntil(lambda: not _pending(rig), timeout=10000)


def test_after_an_undo_the_cells_the_plan_covers_keep_their_value_and_every_other_one_reads(rig, monkeypatch):
    """Two redraws of cell 8 (frames 5 and 6), the second undone with the re-measurement held: the first still has a plan, so
    cell 8 of frame 5 shows its 36 (read while the landing is out); an untouched cell, a Merge pair of them and the summary
    wait for the landing, saying so, and then show the file's values."""
    release = _held_re_measurement(monkeypatch)
    rig.redraw_8(5)
    rig.tool("Redraw")                                                 # the button is a toggle: let go of the tool
    rig.redraw_8(6)
    release.set()
    rig.qtbot.waitUntil(lambda: not _pending(rig), timeout=10000)
    release.clear()
    assert rig.editor.tools().undo()                                   # withdraws the frame-6 redraw; the frame-5 one stays
    covered = _pick_without_waiting(rig, 8, 5)
    rig.qtbot.waitUntil(lambda: _pending(rig) and not rig.feed._busy and rig.inspector.value_text("Area (px)") == "36", timeout=10000)
    assert not rig.feed.reading() and not covered.reading
    other = _pick_without_waiting(rig, 3, 5)
    assert _pending(rig) and other.reading and rig.feed.reading() and "Area (px)" not in rig.inspector._values
    assert ic.READING in other.notes and ic.NO_ROW not in other.notes
    rig.tools.cancel()
    rig.goto(5)
    rig.tool("Merge")
    rig.cell(*CENTRE[7](5))
    rig.cell(*CENTRE[3](5))
    rig.qtbot.waitUntil(lambda: isinstance(rig.inspector.state(), ic.PairState) and not rig.feed._busy, timeout=10000)
    assert [(c.label, c.area) for c in rig.inspector.state().columns] == [(7, ic.READING_VALUE), (3, ic.READING_VALUE)]
    rig.tools.cancel()
    rig.tool("Merge")                                                  # the tool's button is a toggle: off, so nothing is picked
    rig.qtbot.waitUntil(lambda: isinstance(rig.inspector.state(), ic.SummaryState), timeout=10000)
    assert rig.inspector.state().reading and any("Measuring the edited cells…" in t for t in rig.inspector.texts())
    release.set()
    rig.qtbot.waitUntil(lambda: not _pending(rig), timeout=10000)
    assert rig.pick(3, 5).reading is False and rig.inspector.value_text("Area (px)") == "25"


def test_a_read_that_follows_a_change_of_the_held_rows_is_still_made_while_a_withdrawal_is_pending(rig, monkeypatch):
    """The gate on reading is the saved mask edit left to cover a cell, not the landing alone: with the landing held, the
    rows of frame 5 are dropped (``rows_version`` moved) and read again, and cell 8 still has its 36."""
    release = _held_re_measurement(monkeypatch)
    rig.redraw_8(5)
    rig.tool("Redraw")                                                 # the button is a toggle: let go of the tool
    rig.redraw_8(6)
    release.set()
    rig.qtbot.waitUntil(lambda: not _pending(rig), timeout=10000)
    release.clear()
    assert rig.editor.tools().undo()
    rig.pick(8, 5)
    rig.qtbot.waitUntil(lambda: _pending(rig) and not rig.feed._busy and rig.inspector.value_text("Area (px)") == "36", timeout=10000)
    rig.editor.ctx.state.dataset.note_rows_changed()
    rig.editor.inspectionChanged.emit()
    rig.qtbot.waitUntil(lambda: not rig.feed._busy and rig.inspector.value_text("Area (px)") == "36", timeout=10000)
    assert _pending(rig) and not rig.feed.reading()
    release.set()
    rig.qtbot.waitUntil(lambda: not _pending(rig), timeout=10000)


def test_the_rows_read_are_dropped_when_the_held_rows_change(rig):
    """The inspector reads a cell's measurements from the well's held frame, so a change of that frame (``rows_version``,
    which a mask edit's landing bumps) drops what was read: the next refresh shows the frame's new value, not the old."""
    rig.pick(8, 5)
    assert rig.inspector.value_text("Area (px)") == "25"
    dataset = rig.editor.ctx.state.dataset
    frame = dataset.cache["A01"]
    frame.loc[frame["area_px"] == 25, "area_px"] = 27                   # every 5 x 5 cell of the held frame now reads 27
    dataset.note_rows_changed()
    rig.editor.inspectionChanged.emit()
    rig.ready()
    assert rig.inspector.value_text("Area (px)") == "27"


def test_a_cell_with_no_edits_says_so_and_has_no_undo_link(rig):
    state = rig.pick(3, 7)
    assert state.edits == () and "None in this window." in rig.inspector.texts()
    assert not [n for n in rig.inspector.button_names() if n.startswith("InspectorUndo_")]


# ── U30: hovering, copying ──────────────────────────────────────────────────────────────────────────────────


def test_a_hovered_cell_is_a_preview_headed_hovering_and_a_picked_cell_wins_over_it(rig):
    rig.goto(5)
    rig.hover_cell(3, 5)
    state = rig.ready()
    assert (state.label, state.hovering) == (3, True) and rig.inspector.heading_text() == "Hovering · Cell 3"
    assert not [n for n in rig.inspector.button_names() if n.startswith("InspectorUndo_") or n == view.SUMMARY_NAME]
    rig.tool("Link")
    rig.cell(*CENTRE[7](5))                                           # picks 7 (the pointer is there, so also hovers it)
    assert rig.ready().hovering is False and rig.inspector.heading_text() == "Cell 7"
    rig.hover_cell(3, 5)
    assert rig.ready().label == 7                                     # the pick still wins
    rig.key(Qt.Key_Escape)                                            # let go of it
    assert (rig.ready().label, rig.inspector.state().hovering) == (3, True)
    hover(rig, 0, 0)                                                  # the background: nothing under the pointer
    assert isinstance(rig.ready(), ic.SummaryState)


def test_copy_values_puts_the_cells_identity_and_every_measurement_on_the_clipboard(rig):
    rig.pick(3, 7)
    QGuiApplication.clipboard().clear()
    rig.press(view.COPY_NAME)
    head = f"Cell 3 · track {_track(rig, 3)} · {TP[7]} (frame 8 of 12) · Division"
    expected = [head] + [f"{name}\t{value}" for name, value in CELL_3_AT_7.items()]
    assert QGuiApplication.clipboard().text() == "\n".join(expected)
    assert QGuiApplication.clipboard().text() == rig.inspector.state().copy_text()


def test_the_rows_are_read_off_the_gui_thread_once_per_frame_and_a_hover_reads_nothing(qtbot, tmp_path, monkeypatch):
    calls: list[tuple[str, bool]] = []
    real = view.reads.read_frame_rows

    def spy(ctx, well, fov, timepoint):
        calls.append((timepoint, threading.current_thread() is threading.main_thread()))
        return real(ctx, well, fov, timepoint)

    monkeypatch.setattr(view.reads, "read_frame_rows", spy)
    rig = Rig(qtbot, tmp_path)
    rig.goto(5)
    rig.ready()
    assert calls and all(not on_main for _tp, on_main in calls)       # every read ran on a worker
    seen = len(calls)
    for label in (1, 3, 4, 7, 8):
        rig.hover_cell(label, 5)
        state = rig.ready()
        assert state.label == label and state.measures                # a hover has its numbers at once
    assert len(calls) == seen
    rig.goto(6)
    rig.ready()
    assert [tp for tp, _ in calls][seen:] == [TP[6]]                  # a new frame is one read


def test_a_read_that_fails_leaves_the_identity_and_lineage_and_says_so(qtbot, tmp_path, monkeypatch):
    def boom(ctx, well, fov, timepoint):
        raise OSError("disk gone")

    monkeypatch.setattr(view.reads, "read_frame_rows", boom)
    rig = Rig(qtbot, tmp_path)
    cell = rig.pick(3, 7)
    assert cell.measures == () and cell.notes == ("The measurements could not be read: disk gone",)
    assert cell.parent is not None and rig.inspector.heading_text() == "Cell 3"
    assert "The measurements could not be read: disk gone" in rig.inspector.texts()


# ── U31: the frame ──────────────────────────────────────────────────────────────────────────────────────────


def test_with_nothing_picked_the_counts_by_link_state_are_the_editors_own_cell_states(rig):
    rig.goto(5)                                                       # cells 1, 3, 4, 7, 8; 7 and 8 end here and next frame
    summary = rig.ready()
    assert isinstance(summary, ic.SummaryState) and rig.inspector.heading_text() == "This frame"
    by_state = {}
    for label, state in rig.editor.cell_states().items():
        by_state.setdefault(state, []).append(label)
    assert {c.state: list(c.labels) for c in summary.counts if c.count} == {k: sorted(v) for k, v in by_state.items()}
    assert [(c.word, c.count) for c in summary.counts] == [
        ("Linked", 4), ("No parent", 0), ("No daughter", 1), ("No parent, no daughter", 0), ("In a division", 0)]
    assert sum(c.count for c in summary.counts) == summary.cells == len(rig.editor.cell_states()) == 5
    for state in states.STATES:
        assert rig.inspector.value_text(f"count:{state}") == str(len(by_state.get(state, [])))
        assert rig.inspector.button(view.COUNT_PREFIX + state).text() == ic.COUNT_WORDS[state]
        assert rig.inspector.button(view.COUNT_PREFIX + state).isEnabled() is bool(by_state.get(state))


def test_a_count_goes_to_the_first_cell_in_that_state_and_next_cycles_through_the_rest_in_label_order(rig):
    rig.goto(5)
    rig.ready()
    rig.press(view.COUNT_PREFIX + states.NEITHER)
    state = rig.ready()
    assert (state.label, state.focused) == (1, True) and rig.editor.tools().nav.focus == (TP[5], 1)
    assert state.same_state == (1, 3, 4, 8)
    seen = [1]
    for _ in range(4):
        rig.press(view.NEXT_NAME)
        seen.append(rig.ready().label)
    assert seen == [1, 3, 4, 8, 1]                                    # wraps within the frame
    rig.press(view.SUMMARY_NAME)
    assert isinstance(rig.ready(), ic.SummaryState)                   # the focus is let go
    rig.press(view.COUNT_PREFIX + states.NO_DAUGHTER)
    only = rig.ready()
    assert (only.label, only.same_state) == (7, (7,))
    assert view.NEXT_NAME not in rig.inspector.button_names()          # nothing to cycle to


def test_the_summary_counts_the_problems_from_here_to_the_end_as_plain_numbers_and_the_lost_cells_step_to_each(rig):
    rig.goto(5)
    summary = rig.ready()
    assert [(p.kind, p.count) for p in summary.problems] == [(psc.NO_PARENT, 0), (psc.NO_DAUGHTER, 2), (psc.DIVISION, 1)]
    # 7 ends at index 5 and 8 at 6 (the two cells with no daughter); 3 divides at 7 into 5 and 6; nothing starts without a parent
    assert [p.word for p in summary.problems] == ["Cells with no parent", "Cells with no daughter", "Divisions ahead"]
    assert [rig.inspector.value_text(f"problem:{k}") for k in psc.KINDS] == ["0", "2", "1"]
    assert not [n for n in rig.inspector.button_names() if "Problem" in n]     # numbers: the frame bar's Jump to is the action
    assert "Cells with no daughter" in rig.inspector.texts() and "Cell with no daughter" not in rig.inspector.texts()
    rig.goto(6)                                                       # 7 had no daughter in frame 5, so it is lost from here
    summary = rig.ready()
    assert summary.lost == (7,) and rig.editor.ghost_labels() == [7] and summary.lost_timepoint == TP[5]
    assert summary.saved == ic.NO_EDITS
    assert [p.count for p in summary.problems] == [0, 1, 1]
    lost = rig.inspector.button(view.LOST_PREFIX + "7")
    assert lost.text() == "cell 7" and lost.property("variant") == "quiet"
    rig.press(view.LOST_PREFIX + "7")                                 # steps back to the frame the cell is in, and focuses it
    _shown(rig.qtbot, rig.editor, TP[5])
    assert rig.editor.tools().nav.focus == (TP[5], 7) and rig.ready().label == 7


def test_the_summary_counts_this_windows_edits_and_says_they_are_saved(rig):
    rig.redraw_8()
    summary = rig.ready()
    assert isinstance(summary, ic.SummaryState) and summary.edits == 1 and summary.saved == "1 edit this session, all saved."
    rig.tool("Cut")
    rig.cell(*CENTRE[1](5))
    rig.qtbot.waitUntil(lambda: rig.inspector.state().edits == 2, timeout=10000)
    assert rig.inspector.state().saved == "2 edits this session, all saved."


# ── U32: two cells ──────────────────────────────────────────────────────────────────────────────────────────


def test_two_cells_picked_for_swap_show_each_cells_parent_now_and_after_and_the_swap_does_what_it_showed(rig):
    rig.goto(5)
    rig.tool("Swap parents")
    rig.cell(*CENTRE[1](5))
    rig.cell(*CENTRE[3](5))
    pair = rig.ready()
    assert isinstance(pair, ic.PairState) and pair.mode == "Swap parents" and rig.inspector.heading_text() == "Swap parents · 2 cells"
    assert [(c.label, c.track_id, c.area, c.parent_now, c.parent_after) for c in pair.columns] == [
        (1, _track(rig, 1), "25", f"1 @ {TP[4]}", f"3 @ {TP[4]}"), (3, _track(rig, 3), "25", f"3 @ {TP[4]}", f"1 @ {TP[4]}")]
    values = rig.inspector.values()
    assert values["Parent now:1"] == f"1 @ {TP[4]}" and values["Parent after:1"] == f"3 @ {TP[4]}"
    assert values["Parent now:3"] == f"3 @ {TP[4]}" and values["Parent after:3"] == f"1 @ {TP[4]}"
    rig.qtbot.mouseClick(rig.editor.tools().confirm_button(), Qt.LeftButton)
    rig.qtbot.waitUntil(lambda: sc.parent_of(rig.editor._links, "001", TP[5], 1) == (TP[4], 3), timeout=10000)
    assert sc.parent_of(rig.editor._links, "001", TP[5], 3) == (TP[4], 1)       # each now has the parent the column promised


def test_two_cells_picked_for_merge_show_both_areas_and_the_merged_area_which_is_what_the_merge_makes(rig):
    rig.goto(5)
    rig.tool("Merge")
    rig.cell(*CENTRE[7](5))
    rig.cell(*CENTRE[8](5))
    pair = rig.ready()
    assert isinstance(pair, ic.PairState) and pair.mode == "Merge"
    assert [(c.label, c.area, c.parent_after) for c in pair.columns] == [(7, "25", ""), (8, "25", "")]
    assert pair.merged_area == "50" and rig.inspector.value_text("Merged area (px)") == "50"
    assert pair.sentence == "Merging makes cells 7 and 8 one cell, 7, of 50\u00a0px, with no parent and no daughter."
    rig.qtbot.mouseClick(rig.editor.tools().confirm_button(), Qt.LeftButton)
    rig.qtbot.waitUntil(lambda: int((rig.effective(5) == 7).sum()) == 50, timeout=10000)   # the merged cell has the shown pixels


def test_a_pair_names_a_cell_with_no_area_not_measured_and_one_pick_is_one_cell_not_a_pair(rig):
    rig.goto(5)
    rig.tool("Merge")
    rig.cell(*CENTRE[8](5))
    assert isinstance(rig.ready(), ic.CellState) and rig.inspector.heading_text() == "Cell 8"   # one pick: the cell
    rig.cell(*CENTRE[7](5))
    pair = rig.ready()
    assert isinstance(pair, ic.PairState) and [c.label for c in pair.columns] == [8, 7]
    rig.key(Qt.Key_Escape)
    assert not isinstance(rig.ready(), ic.PairState)


# ── attaching, and the column ───────────────────────────────────────────────────────────────────────────────


def test_the_editors_attached_inspector_sits_in_its_reserved_column_follows_the_editor_and_carries_its_requests_back(rig):
    inspector = rig.inspector
    assert inspector is rig.editor.cell_inspector and rig.feed.parent() is inspector
    assert inspector.parent() is rig.editor.inspector_slot()
    assert isinstance(inspector.state(), ic.SummaryState) and inspector.state().timepoint == TP[0]
    rig.goto(5)
    assert rig.ready().timepoint == TP[5]                             # a step reaches it through the editor's own signal
    inspector.jump_requested.emit(TP[3], 2)                           # a request goes to the editor's navigator
    _shown(rig.qtbot, rig.editor, TP[3])
    assert rig.editor.tools().nav.focus == (TP[3], 2)
    inspector.summary_requested.emit()                                # the focus is let go
    assert rig.editor.tools().nav.focus is None
    inspector.undo_requested.emit("not an edit")                      # nothing to withdraw: said, not raised
    assert "no longer among this window's saved edits" in rig.editor.message_text()


def test_the_column_is_280_wide_open_folds_to_nothing_and_the_choice_is_kept_for_the_next_one(qtbot):
    assert theme.Metrics.cell_inspector_w == 280
    first = view.CellInspector()
    qtbot.addWidget(first)
    first.show()
    assert first.is_open() and first.width() == 280
    first.set_open(False)                                             # the column's handle does this (test_tracking_editor_toolbar)
    assert not first.is_open() and first.maximumWidth() == 0 and not first.heading().isVisibleTo(first)
    assert view.inspector_open() is False                             # kept in the app settings
    second = view.CellInspector()
    qtbot.addWidget(second)
    assert not second.is_open() and second.maximumWidth() == first.maximumWidth()
    first.set_open(True)
    qtbot.waitUntil(lambda: first.width() == 280, timeout=5000)
    assert first.is_open() and view.inspector_open() is True
    assert view.CellInspector().is_open()


def test_an_unset_preference_reads_open_and_a_hand_edited_one_closed_only_when_false(qtbot):
    from core import app_settings

    settings = app_settings.app_settings()
    settings.remove(view.OPEN_KEY)
    assert view.inspector_open() is True
    settings.setValue(view.OPEN_KEY, "false")
    assert view.inspector_open() is False
    settings.setValue(view.OPEN_KEY, "banana")
    assert view.inspector_open() is True


def test_the_edge_focus_line_names_what_the_column_was_measured_on(rig):
    """Through the real inspector view: a dataset recorded on the max projection labels its focus line with it (the plain
    ``Edge focus`` label, the compute layer's default, would fail this), and a dataset with no stacks keeps the plain one.
    The record is set after the cell is picked and the inspector refreshed, so the frame itself is read as it was."""
    info = rig.editor.ctx.state.dataset.pipeline_info
    before = dict(info)
    try:
        rig.pick(3, 7)
        assert rig.inspector.value_text("Edge focus") == "1.800"
        for record, name in (({"handling": "max", "planes_total": 5}, "Edge focus (on the max projection)"),
                             ({"handling": "plane", "plane_index": 2, "planes_total": 5}, "Edge focus (on plane 3)")):
            info["z"] = record
            rig.feed.refresh()
            names = [m.name for m in rig.inspector.state().measures]
            assert name in names and "Edge focus" not in names, names
            assert rig.inspector.value_text(name) == "1.800"
    finally:
        info.clear()
        info.update(before)
