"""The doubtful-division cleanup (``pipeline/track_divisions.py``) and its place in the tracking step.

Each case is built so that the rule and the obvious wrong rules give different edge sets: a branch one cell longer than
the limit, a short branch that ends at its run's last frame rather than the movie's, an area ratio on either side of
the limit, two daughters both short with the weaker listed first, and a nested pair whose answer depends on judging the
later division first.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from pipeline import track_divisions as td
from pipeline import tracking as trk


def _edges(*rows) -> pd.DataFrame:
    """``(t_prev, id_prev, t_next, id_next, weight)`` rows as the step's edge table."""
    return pd.DataFrame(rows, columns=["t_prev", "id_prev", "t_next", "id_next", "weight"]).astype(
        {"t_prev": np.int64, "id_prev": np.int64, "t_next": np.int64, "id_next": np.int64, "weight": np.float64})


def _chain(start_t: int, label: int, cells: int, weight: float = 0.9) -> list[tuple]:
    """Edges carrying cell *label* from frame *start_t* on, so its branch holds *cells* cells."""
    return [(t, label, t + 1, label, weight) for t in range(start_t, start_t + cells - 1)]


def _area(edges: pd.DataFrame, default: float = 100.0, **sizes) -> dict:
    """Every cell the edges name at *default*, label ``n`` at ``sizes[f"l{n}"]`` instead."""
    cells = set(zip(edges["t_prev"], edges["id_prev"])) | set(zip(edges["t_next"], edges["id_next"]))
    return {(int(t), int(i)): float(sizes.get(f"l{int(i)}", default)) for t, i in cells}


def _later(edges: pd.DataFrame) -> set[tuple[int, int]]:
    return set(zip(edges["t_next"].astype(int), edges["id_next"].astype(int)))


def _division(daughter_cells: int, *, frames: int = 20, other_cells: int = 15) -> pd.DataFrame:
    """Cell 1 divides at frame 0 into 2 (lives *other_cells* cells) and 3 (lives *daughter_cells*), both ending
    before the movie's last frame."""
    assert 1 + other_cells < frames and 1 + daughter_cells < frames
    return _edges((0, 1, 1, 2, 0.9), (0, 1, 1, 3, 0.8), *_chain(1, 2, other_cells), *_chain(1, 3, daughter_cells))


def test_a_daughter_lost_within_the_limit_is_cut_and_one_cell_longer_is_kept():
    at_limit = _division(td.SHORT_BRANCH_FRAMES)
    kept, dropped = td.drop_doubtful_divisions(at_limit, _area(at_limit), [19] * 20)
    assert dropped == 1
    assert (1, 3) not in _later(kept)                       # the edge to the short daughter is gone
    assert len(kept) == len(at_limit) - 1                   # and nothing else: its own later cells keep their links

    longer = _division(td.SHORT_BRANCH_FRAMES + 1)
    kept, dropped = td.drop_doubtful_divisions(longer, _area(longer), [19] * 20)
    assert dropped == 0 and len(kept) == len(longer)


def test_a_short_branch_that_reaches_its_run_s_last_frame_is_not_lost():
    """The daughter's branch ends at frame 3; that is the end of its run (frames 0 to 3) though the movie goes on."""
    edges = _division(3, other_cells=3)
    kept, dropped = td.drop_doubtful_divisions(edges, _area(edges), [3, 3, 3, 3] + [19] * 16)
    assert dropped == 0 and len(kept) == len(edges)
    # the same edges in a run that goes on past frame 3: both daughters are lost early, so one is cut
    kept, dropped = td.drop_doubtful_divisions(edges, _area(edges), [19] * 20)
    assert dropped == 1 and _later(edges) - _later(kept) == {(1, 3)}   # the weaker of two short daughters goes


def test_a_short_daughter_that_divides_again_is_kept():
    edges = _edges((0, 1, 1, 2, 0.9), (0, 1, 1, 3, 0.8), *_chain(1, 2, 15),
                   (1, 3, 2, 4, 0.9), (1, 3, 2, 5, 0.9), *_chain(2, 4, 12), *_chain(2, 5, 12))
    kept, dropped = td.drop_doubtful_divisions(edges, _area(edges), [19] * 20)
    assert dropped == 0 and len(kept) == len(edges)


def test_when_every_daughter_is_short_the_strongest_edge_is_kept_whatever_the_order():
    edges = _edges((0, 1, 1, 3, 0.4), (0, 1, 1, 2, 0.95), *_chain(1, 2, 2), *_chain(1, 3, 2))
    kept, dropped = td.drop_doubtful_divisions(edges, _area(edges), [19] * 20)
    assert dropped == 1 and (1, 2) in _later(kept) and (1, 3) not in _later(kept)


def test_a_missing_weight_counts_as_the_lowest():
    edges = _edges((0, 1, 1, 2, np.nan), (0, 1, 1, 3, 0.1), *_chain(1, 2, 2), *_chain(1, 3, 2))
    kept, _ = td.drop_doubtful_divisions(edges, _area(edges), [19] * 20)
    assert (1, 3) in _later(kept) and (1, 2) not in _later(kept)


@pytest.mark.parametrize("smaller, cut", [(49.0, True), (50.0, False)])
def test_unequal_daughters_keep_only_the_stronger_edge(smaller, cut):
    """Both daughters live long; the smaller holds 49 % or 50 % of the larger's 100. The stronger edge goes to the
    smaller daughter, so a rule that kept the larger one instead would cut the other edge."""
    edges = _edges((0, 1, 1, 2, 0.6), (0, 1, 1, 3, 0.9), *_chain(1, 2, 15), *_chain(1, 3, 15))
    area = _area(edges, l2=100.0, l3=smaller)
    kept, dropped = td.drop_doubtful_divisions(edges, area, [19] * 20)
    assert dropped == int(cut)
    assert ((1, 2) not in _later(kept)) is cut and (1, 3) in _later(kept)


def test_the_later_division_is_judged_first():
    """1 divides at frame 0 into 2 (long) and 3; 3 divides at frame 1 into 4 and 5, both lost at once. Judged later
    first, the inner division keeps its stronger daughter (4), and 3's branch is then 3 → 4: two cells, lost, so the
    outer edge to 3 goes too. Judged earlier first, 3's branch would end in a division and be kept."""
    edges = _edges((0, 1, 1, 2, 0.9), (0, 1, 1, 3, 0.8), *_chain(1, 2, 15), (1, 3, 2, 4, 0.9), (1, 3, 2, 5, 0.5))
    kept, dropped = td.drop_doubtful_divisions(edges, _area(edges), [19] * 20)
    assert _later(edges) - _later(kept) == {(2, 5), (1, 3)}
    assert dropped == 2


def test_the_rows_kept_keep_their_order_and_no_edges_is_no_division():
    edges = _division(1)
    kept, _ = td.drop_doubtful_divisions(edges, _area(edges), [19] * 20)
    assert list(kept.index) == [k for k in edges.index if (edges.at[k, "t_next"], edges.at[k, "id_next"]) != (1, 3)]
    empty = _edges()
    kept, dropped = td.drop_doubtful_divisions(empty, {}, [])
    assert dropped == 0 and len(kept) == 0


def test_run_last_frames_gives_each_frame_its_run_s_end():
    assert td.run_last_frames(7, [[0, 1, 2], [4, 5, 6]]) == [2, 2, 2, 3, 6, 6, 6]


# ── through the step ────────────────────────────────────────────────────────


def _field() -> tuple[trk.FieldStacks, pd.DataFrame]:
    """Twelve frames of two cells, 1 and 2, and a third cell 3 present at frames 3 and 4 only (a fragment beside 1).
    The stand-in linker links each cell to itself and makes 3 a daughter of 1 at frame 2."""
    n = 12
    labels = np.zeros((n, 64, 64), np.int32)
    for t in range(n):
        labels[t, 10:18, 10:18] = 1
        labels[t, 40:48, 40:48] = 2
        if t in (3, 4):
            labels[t, 10:18, 20:28] = 3
    edges = _edges(*_chain(0, 1, n), *_chain(0, 2, n), (2, 1, 3, 3, 0.7), (3, 3, 4, 3, 0.9))
    stacks = trk.FieldStacks(fov="1", timepoints=tuple(f"T{t}" for t in range(n)), labels=labels,
                             images=labels.astype(np.uint16), shape_px=(64, 64))
    return stacks, edges


@pytest.mark.parametrize("on", [True, False])
def test_the_step_applies_the_cleanup_only_when_asked_and_records_what_it_dropped(monkeypatch, on):
    stacks, edges = _field()
    monkeypatch.setattr(trk, "link_stack", lambda *a, **k: edges.copy())
    links, entry = trk.track_field(stacks, list(stacks.timepoints), mode="greedy", model="general_2d",
                                   drift_correction=False, division_filter=on)
    fragment = links[(links["timepoint"] == "T3") & (links["nucleus_id"] == 3)].iloc[0]
    if on:
        assert entry["n_divisions_dropped"] == 1
        assert pd.isna(fragment["prev_nucleus_id"])           # the fragment starts a track of its own
    else:
        assert entry["n_divisions_dropped"] is None           # not computed, which is not zero
        assert (fragment["prev_timepoint"], int(fragment["prev_nucleus_id"])) == ("T2", 1)
