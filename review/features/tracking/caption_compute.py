"""The sentences the Tracking page says about wells it could not draw, as functions of which wells those are.

Qt-free. A selected well can have no usable tracks (not tracked in the run, out of date, failed, unreadable). When the
page still draws from the others, four things must say so, and each is built here so the notice, the status line, the
figure's first caption line and the group's label cannot disagree about which wells were left out: :func:`notice_lead`
and :func:`notice_text` (the page's notice), :func:`wells_clause` (the start of the status line),
:func:`partial_caption` (the figure's first caption line, drawn in the warning colour) and :func:`group_label_line`
(a group's own label). :func:`coverage` is the one place the wells are partitioned.

The functions take the wells' statuses as ``{well: (kind, reason)}``-like objects (anything with ``kind`` and
``reason``) and the page's groups as anything with ``name`` and ``wells``, so nothing here imports the collection.
"""

from __future__ import annotations

from dataclasses import dataclass

#: How many left-out wells the notice spells out before it says how many more there are.
NOTICE_WELLS = 5


@dataclass(frozen=True)
class GroupCoverage:
    """One group's name, how many of its selected wells have usable tracks (``drawn``) and how many it has (``total``)."""

    name: str
    drawn: int
    total: int


@dataclass(frozen=True)
class Coverage:
    """Which of the selected wells are drawn.

    ``selected`` is the number of selected wells, ``left_out`` is each well with no usable tracks and its reason, in
    sorted well order, and ``groups`` is every group's :class:`GroupCoverage`.
    """

    selected: int
    left_out: tuple[tuple[str, str], ...]
    groups: tuple[GroupCoverage, ...]

    @property
    def partial(self) -> bool:
        """Whether some, but not every, selected well is drawn. A page with none drawn shows an empty state instead."""
        return 0 < len(self.left_out) < self.selected


def coverage(groups, statuses) -> Coverage:
    """The :class:`Coverage` of *groups* (anything with ``name`` and ``wells``) given *statuses* (``{well: status}``).

    A well with no status has not been read; the caller decides what to say before every selected well has one, so a
    well missing from *statuses* is an error here and not a well that is silently counted as drawn or as left out.
    """
    wells: list[str] = []
    for group in groups:
        for well in group.wells:
            if well not in wells:
                wells.append(well)
    wells.sort()
    left_out = tuple((w, statuses[w].reason) for w in wells if statuses[w].kind != "usable")
    cover = tuple(GroupCoverage(g.name, sum(1 for w in g.wells if statuses[w].kind == "usable"), len(g.wells))
                  for g in groups)
    return Coverage(len(wells), left_out, cover)


def notice_lead(cover: Coverage) -> str:
    """``<k> of <n> selected wells have no tracks.``, and ``1 of <n> selected wells has no tracks.`` for one."""
    k = len(cover.left_out)
    return f"{k} of {cover.selected} selected wells {'has' if k == 1 else 'have'} no tracks."


def notice_text(cover: Coverage) -> str:
    """``<WELL>: <reason>.`` for each left-out well (at most five), ``And <j> more.``, then what the figures are
    drawn from."""
    shown = cover.left_out[:NOTICE_WELLS]
    sentences = [f"{well}: {reason}." for well, reason in shown]
    if len(cover.left_out) > NOTICE_WELLS:
        sentences.append(f"And {len(cover.left_out) - NOTICE_WELLS} more.")
    sentences.append(f"The figures are drawn from the other {cover.selected - len(cover.left_out)}, and say so.")
    return " ".join(sentences)


def wells_clause(cover: Coverage) -> str:
    """The status line's opening words: ``<n − k> of <n> selected wells in <g> groups`` when some are left out and
    ``<n> wells in <g> groups`` when none is. ``<g>`` counts the groups of the selected wells, drawn or not, since the
    clause describes the selection. ``1 well`` and ``1 group`` are singular."""
    groups = f"{len(cover.groups)} group{'' if len(cover.groups) == 1 else 's'}"
    if not cover.left_out:
        return f"{cover.selected} well{'' if cover.selected == 1 else 's'} in {groups}"
    return f"{cover.selected - len(cover.left_out)} of {cover.selected} selected wells in {groups}"


def partial_caption(cover: Coverage) -> str | None:
    """The figure's first caption line, or ``None`` when every selected well is drawn.

    ``<k> of <n> selected wells are not drawn: <WELL> (<reason>), ….`` and then, for each group drawn from fewer wells
    than it has, `` <group> is drawn from <a> of its <b> wells.`` A group with no usable well is not drawn and gets no
    clause: its wells are named in the first sentence already.
    """
    if not cover.left_out:
        return None
    named = ", ".join(f"{well} ({reason})" for well, reason in cover.left_out)
    parts = [f"{len(cover.left_out)} of {cover.selected} selected wells are not drawn: {named}."]
    parts.extend(f"{g.name} is drawn from {g.drawn} of its {g.total} wells."
                 for g in cover.groups if 0 < g.drawn < g.total)
    return " ".join(parts)


def group_label_line(group: GroupCoverage) -> str | None:
    """The line a group's own label gains, ``<a> of <b> wells``, or ``None`` when every well of the group is drawn.

    A group with nothing drawn is not drawn at all and gets no label, so it is ``None`` too: a view must never draw
    ``0 of <b> wells``.
    """
    return f"{group.drawn} of {group.total} wells" if 0 < group.drawn < group.total else None
