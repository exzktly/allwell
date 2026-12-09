"""Finding the next cell that needs a person's eye, worked out from the effective links with no widget.

The editor's jump keys go from the frame on show forward to the next **cell with no parent**, the next **cell with no
daughter** and the next **division**; stepping forward past a frame that still has cells with no daughter says how many.
This module is the search; :mod:`.editor_nav_view` is the Qt that carries it.

**What counts, and what does not.** The states are :mod:`.link_state_compute`'s, so the exemptions are the same ones the
outlines use and need no second statement: a cell of the field's first timepoint is never "no parent", one of its last
never "no daughter", and the bounds are the field's, not the screen's. A cell an edit made has a row in the effective links with no parent and no
daughter (``track_store`` gives every created cell one), so it is found like any other: a cell drawn in the field's first frame
is not "no parent" and one drawn in a later frame is. A label the pipeline never tracked and no edit made has no row, so the
jump does not find it (the outlines still colour it, ``editor_compute.unlinked_state``); :func:`lost_cells` can judge such
cells when given the frame's labels.

**Order.** A cell is addressed ``(frame index, label)``, the frame index being its position among the field's timepoints,
so "next" is the smallest address greater than the one being searched from. A search stops at the end of the field and
says so: it does not wrap, so a person working down a field is told plainly that nothing is left ahead rather than being
carried silently back to cells already seen (the message names how many lie behind).

**A division** is the cell that divides, found at the frame where it is the parent of two cells; the jump lands on it and
the editor's strip then outlines both its daughters in the next pane.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence

import pandas as pd

from review.features.tracking import editor_compute
from review.features.tracking import link_state_compute as states

NO_PARENT = "no_parent"
NO_DAUGHTER = "no_daughter"
DIVISION = "division"

#: The three searches, in the order the toolbar lists them.
KINDS = (NO_PARENT, NO_DAUGHTER, DIVISION)

#: What each search is called in a sentence: "the next cell with no parent".
WORDS = {NO_PARENT: "cell with no parent", NO_DAUGHTER: "cell with no daughter", DIVISION: "division"}

#: The states each search accepts.
_ACCEPTS = {NO_PARENT: (states.NO_PARENT, states.BOTH), NO_DAUGHTER: (states.NO_DAUGHTER, states.BOTH)}

Address = tuple[int, int]  # (frame index, label)


def _state(table: Mapping[tuple[str, str, int], str], bounds: Mapping[str, tuple[str, str]], fov: str, timepoint: str, label: int) -> str:
    return table.get((fov, timepoint, int(label))) or editor_compute.unlinked_state(timepoint, bounds.get(fov))


def problem_cells(
    kind: str,
    links: pd.DataFrame | None,
    bounds: Mapping[str, tuple[str, str]],
    timepoints: Sequence[str],
    fov: str,
) -> list[Address]:
    """Every ``(frame index, label)`` of *fov* that *kind* names, in order.

    *links* is the field's effective link table, *bounds* ``link_state_compute.field_bounds``, *timepoints* the field's
    timepoints in order. A cell at a timepoint *timepoints* does not list is not found.
    """
    index = {str(t): i for i, t in enumerate(timepoints)}
    rows = links if links is not None and len(links) else None
    if rows is not None:
        rows = rows[rows["fov"].astype(str) == str(fov)]
        rows = rows if len(rows) else None
    found: set[Address] = set()
    if kind == DIVISION:
        if rows is not None:
            named = rows[rows["prev_timepoint"].notna() & rows["prev_nucleus_id"].notna()]
            counts = named.groupby([named["prev_timepoint"].astype(str), named["prev_nucleus_id"].astype("int64")]).size()
            for (tp, label), n in counts.items():
                if n >= 2 and tp in index:
                    found.add((index[tp], int(label)))
        return sorted(found)
    wanted = _ACCEPTS[kind]
    table = states.states_by_cell(rows, bounds) if rows is not None else {}
    for (f, tp, label), state in table.items():
        if f == str(fov) and tp in index and state in wanted:
            found.add((index[tp], int(label)))
    return sorted(found)


def next_after(cells: Sequence[Address], after: Address) -> Address | None:
    """The first of the sorted *cells* strictly after *after*, or ``None`` when none lies ahead."""
    for cell in cells:
        if cell > after:
            return cell
    return None


def lost_cells(
    links: pd.DataFrame | None,
    bounds: Mapping[str, tuple[str, str]],
    fov: str,
    timepoint: str,
    labels: Iterable[int] | None = None,
) -> list[int]:
    """The labels at *timepoint* that have no daughter (and are not at the field's last timepoint), sorted.

    *labels* are the cells the frame's label image holds, so a cell with no row in the links is judged as well; without them
    only cells the links name are.
    """
    rows = links if links is not None and len(links) else None
    table = states.states_by_cell(rows[rows["fov"].astype(str) == str(fov)], bounds) if rows is not None else {}
    names = set(labels) if labels is not None else {n for (f, t, n) in table if f == str(fov) and t == str(timepoint)}
    return sorted(int(n) for n in names if n and _state(table, bounds, str(fov), str(timepoint), int(n)) in _ACCEPTS[NO_DAUGHTER])


# ── the words ───────────────────────────────────────────────────────────────────────────────────────────────


def _ids(labels: Sequence[int], limit: int = 8) -> str:
    names = ", ".join(str(v) for v in labels[:limit])
    return names + (f" and {len(labels) - limit} more" if len(labels) > limit else "")


def lost_words(timepoint: str, lost: Sequence[int]) -> str:
    """What stepping forward past a frame with cells that have no daughter says, or ``""`` when there are none."""
    if not lost:
        return ""
    many = len(lost) != 1
    return (f"{len(lost)} cell{'s' if many else ''} of the previous frame ({timepoint}) {'have' if many else 'has'} no daughter: "
            f"{_ids(lost)}.")


def jump_words(kind: str, address: Address, timepoint: str, ahead: int, behind: int) -> str:
    """The sentence for a jump that landed: which cell, and how many more of the kind lie further on."""
    text = f"The next {WORDS[kind]} is cell {address[1]} at {timepoint}."
    if ahead:
        text += f" {ahead} more further on."
    elif behind:
        text += f" It is the last one ahead; {behind} lie{'s' if behind == 1 else ''} earlier in the field."
    else:
        text += " It is the only one in this field."
    return text


def none_ahead_words(kind: str, timepoint: str, behind: int) -> str:
    """The sentence for a jump that found nothing after *timepoint* (the search does not wrap)."""
    if behind:
        return (f"No {WORDS[kind]} after {timepoint}. {behind} lie{'s' if behind == 1 else ''} earlier in the field: "
                "step back to the first frame and search again.")
    return f"This field has no {WORDS[kind]}."
