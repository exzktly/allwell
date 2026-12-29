"""Doubtful divisions: the cleanup the tracking step applies to the linker's edges before they become tracks.

Trackastra's greedy linker keeps any edge above its threshold that leaves a cell with at most two successors, so a
cell that gains a spurious neighbour in the next frame becomes a "division". A fragment of a nucleus, an object the
segmentation found for one frame only, or a neighbour that was missed or merged in the previous frame all produce one.
On the Cell Tracking Challenge's HeLa sequences (``Fluo-N2DL-HeLa``, 92 frames, two fields) the linker reported 601
divisions where the challenge's truth holds 303; 246 of the 601 were real.

Two rules separate most of the false ones from the real ones, and :func:`drop_doubtful_divisions` applies them to each
division, latest first, so a division judged earlier sees the branches below it already cleaned:

* **A short-lived daughter.** A daughter whose branch (the daughter and its single successors) holds at most
  :data:`SHORT_BRANCH_FRAMES` cells and then ends before the last frame of its run, without dividing, is not a
  daughter: the edge to it is dropped. A branch that reaches the run's last frame, or that divides, is never short,
  because the movie (or the run) ending is not the cell ending. When every daughter is short the edge of the highest
  ``weight`` is kept, so the parent's track goes on.
* **Unequal daughters.** Of the daughters left, when the smaller holds less than :data:`MIN_DAUGHTER_AREA_RATIO` of the
  larger's area (a volume's voxels), only the edge of the highest ``weight`` is kept: a cell does not divide into two
  so unequal nuclei, and the edge the linker was surer of is the one that continues the parent.

A dropped edge leaves its later cell without a predecessor, so that cell starts a track of its own; nothing else
changes. On HeLa the rules leave 355 divisions, 228 of them real (of 246), and the link scores against the truth move
by at most 0.001; on the GOWT1 sequences (``Fluo-N2DH-GOWT1``) they take the linker's 26 divisions to 3 and keep the one
real division among them. The two thresholds were chosen on HeLa; GOWT1 is the independent check. What they cannot tell from a real division is a cell that takes over a neighbour which the segmentation
missed or merged in the previous frame, a daughter that lives on; most of the false divisions left on HeLa are that.

Qt-free and pandas-only: the step imports it on the tracking host (``services/remote_manifest.py``).
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence

import numpy as np
import pandas as pd

#: A daughter whose branch holds at most this many cells and then ends before its run's last frame is dropped.
SHORT_BRANCH_FRAMES = 3
#: Daughters whose smaller holds less than this share of the larger's area are not both kept.
MIN_DAUGHTER_AREA_RATIO = 0.5

Cell = tuple[int, int]


def _weight(edges: pd.DataFrame) -> dict[Cell, float]:
    """``{later cell: weight}``, a missing weight counting as the lowest."""
    weights = edges["weight"].to_numpy(dtype=np.float64)
    weights = np.where(np.isnan(weights), -np.inf, weights)
    return {(int(t), int(i)): float(w) for t, i, w in zip(edges["t_next"], edges["id_next"], weights)}


def drop_doubtful_divisions(
    edges: pd.DataFrame, area: Mapping[Cell, float], run_last: Sequence[int]
) -> tuple[pd.DataFrame, int]:
    """*edges* without the edges of doubtful divisions, and how many divisions lost at least one edge.

    *edges* has the columns ``t_prev``, ``id_prev``, ``t_next``, ``id_next`` and ``weight`` (frame indices and label
    values, as the step's edge table). ``area[(t, id)]`` is a cell's area, or its voxels in a volume, and must hold every
    cell an edge names. ``run_last[t]`` is the last frame index of the run of consecutive timepoints frame *t* belongs
    to (edges never join two runs). The rows kept are in their original order.
    """
    if len(edges) == 0:
        return edges, 0
    weight = _weight(edges)
    children: dict[Cell, list[Cell]] = defaultdict(list)
    for tp, ip, tn, i_n in zip(edges["t_prev"], edges["id_prev"], edges["t_next"], edges["id_next"]):
        children[(int(tp), int(ip))].append((int(tn), int(i_n)))
    dropped: set[Cell] = set()

    def live(cell: Cell) -> list[Cell]:
        return [c for c in children.get(cell, ()) if c not in dropped]

    def short(cell: Cell) -> bool:
        cells = 1
        while True:
            after = live(cell)
            if len(after) != 1:
                return not after and cell[0] < run_last[cell[0]] and cells <= SHORT_BRANCH_FRAMES
            cell = after[0]
            cells += 1

    def best(cells: Sequence[Cell]) -> Cell:
        return max(cells, key=lambda c: (weight[c], area[c], -c[1]))

    divided = 0
    for parent in sorted((p for p, c in children.items() if len(c) >= 2), reverse=True):
        daughters = live(parent)
        if len(daughters) < 2:
            continue
        before = len(dropped)
        brief = [c for c in daughters if short(c)]
        if len(brief) == len(daughters):
            brief.remove(best(brief))
        dropped.update(brief)
        daughters = [c for c in daughters if c not in dropped]
        if len(daughters) >= 2:
            sizes = [area[c] for c in daughters]
            if min(sizes) < MIN_DAUGHTER_AREA_RATIO * max(sizes):
                keep = best(daughters)
                dropped.update(c for c in daughters if c != keep)
        divided += len(dropped) > before
    if not dropped:
        return edges, 0
    later = list(zip(edges["t_next"].astype(int), edges["id_next"].astype(int)))
    kept = np.array([cell not in dropped for cell in later], dtype=bool)
    return edges[kept], divided


def run_last_frames(n_frames: int, runs: Sequence[Sequence[int]]) -> list[int]:
    """``run_last[t]`` for :func:`drop_doubtful_divisions`: each frame's run's last frame index, from the runs as lists of
    frame indices. A frame in no run is its own last frame."""
    last = list(range(n_frames))
    for run in runs:
        if run:
            end = max(run)
            for t in run:
                last[t] = end
    return last
