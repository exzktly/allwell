"""What the Tracking page draws from, collected one well at a time: which wells it is about, and what each one has.

Qt-free. :func:`selection_groups` is the one place the page asks which wells it is about (the rule every plot uses,
``plot_group_well_lists``). :func:`well_status` says whether a well's tracks can be drawn and, when they cannot, in
which words. :func:`collect_wells` reads one well's tracks at a time through ``review.data.track_join.load_for`` and
runs off the GUI thread (``controller.tr_recompute``); reading a well's tracks costs about 30 ms cold, so the page
reads only the wells it is about, when it first needs them, and a dataset load reads none.

This is the page's first row: :class:`WellData` carries each well's :class:`WellStatus` and nothing a view needs yet.
The per-cell rows, the hours and the per-track table a view draws from are added with the views that read them.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from review.data import track_join, track_store

#: The most characters of a launcher's reason a well's status phrase carries.
REASON_CHARS = 80


@dataclass(frozen=True)
class Group:
    """A plotted group: its display name, its colour, and the wells it draws (the page's wells only)."""

    name: str
    colour: str
    wells: tuple[str, ...]


@dataclass(frozen=True)
class WellStatus:
    """Whether a well's tracks can be drawn, and the phrase notices and captions use when they cannot.

    ``kind`` is ``usable`` (one or more fields are ``tracked`` or ``unverified``), ``stale`` (no field is usable
    and one or more are out of date), ``failed`` (every field failed or was skipped), ``untracked`` or
    ``unreadable``. ``reason`` is empty for a usable well.
    """

    kind: str
    reason: str = ""


@dataclass(frozen=True)
class WellData:
    """What the last collection holds for one well. A well that is not usable has its ``status`` and nothing else."""

    status: WellStatus
    timepoints: tuple[str, ...] = ()
    hours: Any = None
    interval: Any = None
    units: Any = None
    drift_corrected: bool = False
    table: Any = None
    cells: Any = None


def _first_line(text: object) -> str:
    lines = str(text or "").strip().splitlines()
    return lines[0].strip()[:REASON_CHARS] if lines else ""


def _field_reason(record: dict, status: str) -> str:
    """The first line of the reason of the first field (in field order) whose record status is *status*."""
    fields = record.get("fields") if isinstance(record, dict) else None
    if not isinstance(fields, dict):
        return ""
    for fov in sorted(fields):
        entry = fields[fov]
        if isinstance(entry, dict) and entry.get("status") == status:
            return _first_line(entry.get("reason"))
    return ""


def well_status(tracks: track_store.WellTracks) -> WellStatus:
    """The :class:`WellStatus` of one well's tracks, built on ``track_store.well_kind`` and the fields' states."""
    kind, why = track_store.well_kind(tracks)
    if kind == "untracked":
        return WellStatus("untracked", why or "not tracked in this run")
    if kind == "unreadable":
        return WellStatus("unreadable", why)
    states = set(tracks.field_states.values())
    if states & {"tracked", "unverified"}:
        return WellStatus("usable", "")
    if "stale" in states:
        return WellStatus("stale", "tracks are out of date")
    verb, status = ("failed", "failed") if "failed" in states or not states else ("skipped", "skipped")
    text = _field_reason(tracks.record or {}, status)
    return WellStatus("failed", f"tracking {verb} ({text})" if text else f"tracking {verb}")


def selection_groups(ctx) -> list[Group]:
    """The page's groups, from the wells ``plot_group_well_lists`` gives (never every well as a fallback).

    Built as the Nanowells page builds its own: a replicate set that has wells among the page's, in order, then each
    well in no set on its own, named by ``review.core.group_names.named_groups`` and coloured as the other plots colour
    them (``plot_group_color``).
    """
    from review.core.group_names import named_groups
    from review.data.data_loading import plot_group_color, plot_group_well_lists
    from review.domain.plot_members import plot_replicate_sets

    have = {w for _name, wells, _rset in plot_group_well_lists(ctx, fallback_to_all=False) for w in wells}
    if not have:
        return []
    sets = []
    for rset in plot_replicate_sets(ctx) or []:
        members = [w for w in rset.wells if w in have]
        if members:
            sets.append((rset, members))
    placed = {w for _rset, members in sets for w in members}
    solo_wells = sorted(have - placed)
    names = named_groups(ctx, sets, solo_wells)
    owners = [*(rset for rset, _members in sets), *solo_wells]
    groups = []
    for (name, members), owner in zip(names.items(), owners):
        colour = (plot_group_color(ctx, owner.name, owner) if not isinstance(owner, str)
                  else plot_group_color(ctx, owner, None))
        groups.append(Group(name, colour, tuple(members)))
    return groups


def page_wells(ctx) -> list[str]:
    """The wells the page is about, sorted, from :func:`selection_groups`."""
    return sorted({w for group in selection_groups(ctx) for w in group.wells})


def collect_wells(ctx, wells) -> dict[str, WellData]:
    """Each of *wells*' tracks read and judged, one well at a time. Called off the GUI thread."""
    return {well: WellData(status=well_status(track_join.load_for(ctx, well))) for well in wells}
