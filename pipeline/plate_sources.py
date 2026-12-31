"""Which plate each well of a dataset came from, for a dataset made by Merge plates.

Review compares a field's focus and dynamic range with the other fields of its own plate, so a merged dataset has to
go on knowing its plates. The sidecar's ``plate_sources`` block holds that: a list with one ``{well: [timepoint, …]}``
for each plate. It is kept apart from the per-field quality records because a run measures those again and replaces
them, while no run can work out where a well came from. It is one of :data:`pipeline.sidecar.USER_SIDE_BLOCKS`, so
every run, on this computer or a remote host, leaves it in place.

A dataset of one plate has no block. Stdlib only, like the rest of the sidecar code.
"""

from __future__ import annotations

import logging
from functools import lru_cache

from util.timepoint import parse_hours
from util.well_token import canonical_well_label

#: The block's key in ``pipeline_info.json``.
PLATE_SOURCES_BLOCK = "plate_sources"

_log = logging.getLogger(__name__)


def well_key(label) -> str:
    """The one spelling of a well label (``A1`` and ``A01`` are one well)."""
    return canonical_well_label(str(label)) or str(label)


def timepoint_key(token):
    """What two spellings of one timepoint share: its hours, or the text when it is no time."""
    text = str(token).strip()
    hours = parse_hours(text)
    return text if hours is None else hours


@lru_cache(maxsize=64)
def _warn_malformed(shown: str) -> None:
    """Say it once for each malformed list: Review reads the list again at every refresh."""
    _log.warning("The sidecar's %s list cannot be read, so every field is compared with the whole dataset and not with "
                 "its own plate: %s", PLATE_SOURCES_BLOCK, shown)


def plate_sources(info: dict | None) -> list[dict]:
    """The plates of the sidecar *info*, or ``[]`` for a dataset of one plate. A malformed list is ignored and warned
    of."""
    held = info.get(PLATE_SOURCES_BLOCK) if isinstance(info, dict) else None
    if held is None:
        return []
    if not isinstance(held, list) or not all(
            isinstance(p, dict) and p and all(isinstance(t, list) for t in p.values()) for p in held):
        _warn_malformed(repr(held)[:200])
        return []
    return held if len(held) > 1 else []


def source_finder(sources: list[dict]):
    """``find(well, timepoint)``: the index in *sources* of the plate a field came from.

    A timepoint no plate lists was added by a later run, and belongs to the last plate listed that holds the well.
    ``None`` for a well of no plate, which a later run added.
    """
    exact: dict[tuple, int] = {}
    last: dict[str, int] = {}
    for index, plate in enumerate(sources):
        for well, tps in plate.items():
            last[well_key(well)] = index
            for tp in tps:
                exact[(well_key(well), timepoint_key(tp))] = index

    def find(well, timepoint) -> int | None:
        return exact.get((well_key(well), timepoint_key(timepoint)), last.get(well_key(well)))
    return find


def sources_held(info: dict, wells, timepoints) -> list[dict]:
    """The plates of the part of *info*'s dataset that holds *wells* at *timepoints*: one entry for an unmerged one,
    and one of their own for wells a later run added to a merged one."""
    timepoints = [str(t) for t in timepoints]
    known = plate_sources(info)
    find = source_finder(known)
    plates: list[dict] = [{} for _ in range(len(known) + 1)]
    for well in sorted(wells):
        for tp in timepoints or [None]:
            index = find(well, tp)
            tps = plates[len(known) if index is None else index].setdefault(well, [])
            if tp is not None:
                tps.append(tp)
    return [p for p in plates if p]


def join_over_time(first: list[dict], second: list[dict], *, listed: tuple[bool, bool]) -> list[dict]:
    """The plates of two datasets joined over time, from each one's :func:`sources_held` (the second's under its new
    timepoints). *listed* says which of them has a list of its own.

    A well label is the same well in both, so a dataset that was never merged says nothing about plates: its wells go
    on the plate the other's list holds them on, and those the other lacks are one plate more. Where both have a list,
    wells share a plate only if both lists put them on one. Lists that disagree therefore give smaller plates, which
    can leave a field uncompared but never compares it with a plate that either list keeps it apart from. A well only
    one list holds goes with that list's plate, unless the other splits that plate: it is then kept apart, since
    nothing says which part it belongs to.
    """
    one, two = ({well: i for i, plate in enumerate(plates) for well in plate} if known else {}
                for plates, known in zip((first, second), listed, strict=True))
    shared = {(one[well], two[well]) for well in one.keys() & two.keys()}

    def plate_of(well: str) -> tuple:
        a, b = one.get(well), two.get(well)
        if a is None or b is None:
            mates = [pair for pair in shared if a in (None, pair[0]) and b in (None, pair[1])]
            if len(mates) == 1:
                return mates[0]
        return a, b

    joined: dict[tuple, dict] = {}
    for plate in (*first, *second):
        for well, tps in plate.items():
            joined.setdefault(plate_of(well), {}).setdefault(well, []).extend(tps)
    return list(joined.values())


def relabel_sources(sources: list[dict], *, well=None, timepoint=None) -> list[dict]:
    """*sources* under other well labels or timepoint tokens (each a function, old → new)."""
    return [{(well(w) if well else w): [timepoint(t) if timepoint else t for t in tps] for w, tps in plate.items()}
            for plate in sources]


def set_plate_sources(info: dict, sources: list[dict]) -> None:
    """Put *sources* on the sidecar *info*, which has no block when they are one plate."""
    info.pop(PLATE_SOURCES_BLOCK, None)
    if len(sources) > 1:
        info[PLATE_SOURCES_BLOCK] = sources
