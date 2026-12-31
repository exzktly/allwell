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
from util.timepoint import hours_label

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
    sorted well order, ``groups`` is every group's :class:`GroupCoverage`, and ``fields_left_out`` is each ``(well, field,
    reason)`` of a drawn well whose field was skipped or failed, in sorted well order.
    """

    selected: int
    left_out: tuple[tuple[str, str], ...]
    groups: tuple[GroupCoverage, ...]
    fields_left_out: tuple[tuple[str, str, str], ...] = ()

    @property
    def has_notice(self) -> bool:
        """Whether the page says something about what it left out: a well with no usable tracks while others are
        drawn, or a drawn well with a field that was not tracked."""
        return self.partial or bool(self.fields_left_out)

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
    fields = tuple((w, fov, why) for w in wells if statuses[w].kind == "usable"
                   for fov, why in getattr(statuses[w], "untracked", ()))
    return Coverage(len(wells), left_out, cover, fields)


def notice_lead(cover: Coverage) -> str:
    """``<k> of <n> selected wells have no tracks.``, and ``1 of <n> selected wells has no tracks.`` for one. With every
    selected well drawn and some of their fields not, ``<m> of <n> selected wells have a field that was not tracked.``"""
    k = len(cover.left_out)
    if k == 0:
        m = len({well for well, _fov, _why in cover.fields_left_out})
        return f"{m} of {cover.selected} selected wells {'has' if m == 1 else 'have'} a field that was not tracked."
    return f"{k} of {cover.selected} selected wells {'has' if k == 1 else 'have'} no tracks."


def notice_text(cover: Coverage) -> str:
    """``<WELL>: <reason>.`` for each left-out well (at most five), ``And <j> more.``, then
    ``<WELL> field <fov>: <reason>.`` for each field of a drawn well that was not tracked (at most five, ``And <j> more
    fields.``), then what the figures are drawn from."""
    shown = cover.left_out[:NOTICE_WELLS]
    sentences = [f"{well}: {reason}." for well, reason in shown]
    if len(cover.left_out) > NOTICE_WELLS:
        sentences.append(f"And {len(cover.left_out) - NOTICE_WELLS} more.")
    sentences.extend(f"{well} field {fov}: {reason}." for well, fov, reason in cover.fields_left_out[:NOTICE_WELLS])
    if len(cover.fields_left_out) > NOTICE_WELLS:
        sentences.append(f"And {len(cover.fields_left_out) - NOTICE_WELLS} more fields.")
    if cover.left_out:
        sentences.append(f"The figures are drawn from the other {cover.selected - len(cover.left_out)}, and say so.")
    else:
        sentences.append("The figures are drawn from the fields that were tracked.")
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


# --- The Traces view -------------------------------------------------------------------------------------------


def plural(n: int, noun: str) -> str:
    return f"{n} {noun}" if n == 1 else f"{n} {noun}s"


def length_text(steps: int, interval_hours: float | None) -> str:
    """A length of time as the *Shortest track* box shows it: ``2.0 h`` when the interval is known, else ``4 frames``."""
    if interval_hours is None:
        return plural(steps, "frame")
    return f"{steps * interval_hours:.1f} h"


# --- The Divisions view ----------------------------------------------------------------------------------------

#: What the Divisions status line says last: how each group's number is made.
DIVISIONS_UNIT = "The well is the unit: each group's value is taken across its wells"


def divisions_caption(*, cover: Coverage | None, n_born: int, n_complete: int, n_short: int, short_text: str,
                      one_well: bool, no_start: list[str]) -> list[str]:
    """The Divisions figure's caption, one string per line: the warning about wells not drawn first, how many cycles
    were seen whole of the cells born (with the bias sentence when fewer than half were), how many were left out for
    being short, what the marks are, and the wells with no cell at the first timepoint.

    *n_complete* is counted **before** the shortest-cycle filter and *n_short* is how many that filter removed;
    *one_well* is whether any drawn group's value in either panel was made from one well (so has no whisker).
    """
    lines: list[str] = []
    warning = partial_caption(cover) if cover is not None else None
    if warning:
        lines.append(warning)
    head = f"Cell-cycle length counts only cycles seen from one division to the next: {n_complete} of {n_born} cells born."
    if n_complete < n_born / 2:
        head += " Most cycles were cut off by the end of the movie, so this estimate is biased short."
    lines.append(head)
    if n_short:
        lines.append(f"{plural(n_short, 'cycle')} shorter than {short_text} left out "
                     "(most often one division linked as two).")
    marks = ("Bar: the mean of the wells' values, ± SD across wells. Large points: wells (cycle length: each well's "
             "median). Small points: single cycles.")
    lines.append(marks + (" One well: no spread." if one_well else ""))
    if no_start:
        lines.append(" ".join(f"{well}: no cell at the first timepoint." for well in no_start))
    return lines


def divisions_status(cover: Coverage, *, divisions: int) -> str:
    """The Divisions status line: the wells clause (:func:`wells_clause`), the divisions counted and the unit rule."""
    return " · ".join([wells_clause(cover), plural(divisions, "division"), DIVISIONS_UNIT])


def cycle_note(counts) -> str:
    """Under a group's cycle column: ``<complete after the filter> complete of <born> born``."""
    return f"{counts.n_complete - counts.n_short} complete of {counts.n_born} born"


def fraction_note(counts) -> str:
    """Under a group's fraction column: ``<divided> of <starting> starting cells``."""
    return f"{counts.divided} of {counts.starting} starting cells"


def _left_out_sentence(counts: dict, *, short_text: str) -> str | None:
    parts = [(counts["one_frame"], "one frame long"), (counts["short"], f"shorter than {short_text}"),
             (counts["no_birth"], "with no birth in the movie"),
             (counts["not_whole_movie"], "not spanning the whole movie"),
             (counts["excluded"], "with no included cell")]
    shown = [f"{n} {text}" for n, text in parts if n]
    if not shown:
        return None
    return f"{plural(sum(n for n, _t in parts), 'track')} left out: {', '.join(shown)}."


def _wells_n(group_sizes: list[int]) -> str:
    low, high = min(group_sizes), max(group_sizes)
    return f"{low} to {high} wells" if low != high else plural(low, "well")


def traces_caption(counts: dict, *, cover: Coverage | None, group_sizes: list[int], x_mode: str, short_text: str,
                   min_tracks_for_mean: int, show_tracks: bool = True, show_band: bool = True) -> list[str]:
    """The Traces figure's caption, one string per line: the warning about wells not drawn first (row J3's
    :func:`partial_caption`), how many tracks are drawn, how many were left out and why, what the marks are and, in
    "since birth", what that axis does to the means.

    *counts* is ``TracesData.counts``, *group_sizes* the number of usable wells of each drawn group and *short_text*
    the shortest track as the box shows it (:func:`length_text`). A mark the Display page has switched off is not
    described: with single tracks off the caption says none is drawn, and with the band off it says nothing of one.
    """
    lines: list[str] = []
    warning = partial_caption(cover) if cover is not None else None
    if warning:
        lines.append(warning)
    kept, drawn = counts["kept"], counts["drawn"]
    lines_drawn = show_tracks and drawn > 0
    if kept == 0:
        lines.append("No track is drawn.")
    elif not show_tracks:
        lines.append(f"No single track is drawn: single tracks are switched off. The means use all {kept}.")
    elif drawn == 0:
        lines.append(f"No single track is drawn: the most lines drawn is 0. The means use all {kept}.")
    elif drawn >= kept:
        lines.append(f"All {plural(kept, 'track')} drawn.")
    else:
        lines.append(f"{drawn} of {plural(kept, 'track')} drawn: a random sample that stays the same on a redraw. "
                     f"The means use all {kept}.")
    left = _left_out_sentence(counts, short_text=short_text)
    if left:
        lines.append(left)
    if group_sizes:
        parts = [f"Thick line: the mean of the group's well means (n = {_wells_n(group_sizes)})."]
        if show_band:
            if all(n == 1 for n in group_sizes):
                parts.append("One well: no spread.")
            elif any(n == 1 for n in group_sizes):
                parts.append("Band: ± SD across wells; one well: no spread.")
            else:
                parts.append("Band: ± SD across wells.")
        if lines_drawn:
            parts.append("Thin lines: single tracks.")
        lines.append(" ".join(parts))
    if x_mode == "since_birth":
        lines.append("Time since birth starts each track at the division that made it. A mean stops where fewer "
                     f"than {min_tracks_for_mean} tracks of a well remain.")
    return lines


def traces_status(cover: Coverage, *, timepoints: int, hours: float | None, tracks: int, lineages: int) -> str:
    """The Traces status line: the wells clause (:func:`wells_clause`), the timepoints and the hours they span (frames
    when the hours are unknown), the tracks and lineages, and the hint that a click follows a cell."""
    span = (f"{plural(timepoints, 'timepoint')}, 0 to {hours_label(round(hours, 1))}" if hours is not None
            else plural(timepoints, "frame"))
    return " · ".join([wells_clause(cover), span, f"{plural(tracks, 'track')} in {plural(lineages, 'lineage')}",
                       "Click a line to follow that cell"])


def panel_sub(wells: int, tracks: int) -> str:
    """The line under a Traces panel's group name: ``3 wells · 177 tracks`` (``1 well``, ``1 track``)."""
    return f"{plural(wells, 'well')} · {plural(tracks, 'track')}"


def traces_x_label(x_mode: str, hours_known: bool) -> str:
    """The Traces x axis: hours when the movie's hours are known, else the timepoint index."""
    if x_mode == "since_birth":
        return "Time since birth (h)" if hours_known else "Frames since birth"
    return "Time (h)" if hours_known else "Frame"


# --- The Motility view -----------------------------------------------------------------------------------------


def _left_clause(left: int, short_text: str) -> str:
    """``; <left> shorter than <X> left out`` and nothing when no track was left out (a zero part is omitted)."""
    return f"; {left} shorter than {short_text} left out" if left else ""


def lag_note(shortest: int, longest: int, short_wells: int, asked: int, interval_hours: float | None) -> str:
    """The sentence a displacement curve cut short gains, the lags as the *Displacement up to* box writes them.

    *shortest* and *longest* are the lags the wells' curves reached and *short_wells* how many wells fall short of the
    longest. "Drawn to a lag of X" is said only when every well reached X; otherwise the longest is the most any well
    shows and the wells that stop sooner are counted.
    """
    if shortest == longest:
        return (f"Displacement is drawn to a lag of {length_text(longest, interval_hours)}, half the movie, not the "
                f"{length_text(asked, interval_hours)} asked for.")
    asked_clause = f", not the {length_text(asked, interval_hours)} asked for" if longest < asked else ""
    movies = "whose movie is shorter" if short_wells == 1 else "whose movies are shorter"
    return (f"Displacement is drawn up to a lag of {length_text(longest, interval_hours)}; shorter in "
            f"{plural(short_wells, 'well')} {movies}{asked_clause}.")


def _drift_sentence(drift_corrected: bool) -> str:
    return "Positions are drift-corrected." if drift_corrected else "Positions are not drift-corrected."


def motility_caption(*, cover: Coverage | None, counts: dict, short_text: str, msd_short_text: str,
                     lag: str | None, sampled: bool, max_paths: int, drift_corrected: bool, bar_ns: list[int],
                     one_well: bool) -> list[str]:
    """The Motility figure's caption, one string per line: the warning about wells not drawn first, the tracks the speed,
    straightness and displacement panels are made from and how many were left out for being short, the displacement's
    lag when it was cut to half the movie, what the paths are, and what the marks are.

    *counts* is ``MotilityData.counts``; *short_text* and *msd_short_text* are the two shortest-track boxes as they show
    themselves (:func:`length_text`); *lag* is :func:`lag_note` or ``None``; *bar_ns* the number of wells each bar of the
    speed and straightness panels is made from (``group_value``'s n); *one_well* whether any drawn group's value in the speed or straightness panel was made from one well
    (so it has no whisker). Positions that are not drift-corrected say so in the paths sentence, whether or not paths
    were sampled.
    """
    lines: list[str] = []
    warning = partial_caption(cover) if cover is not None else None
    if warning:
        lines.append(warning)
    all_tracks, kept, msd_kept = counts["all"], counts["kept"], counts["msd_kept"]
    lines.append(f"Speed and straightness: {kept} of {plural(all_tracks, 'track')}"
                 f"{_left_clause(all_tracks - kept, short_text)}. "
                 f"Displacement: {plural(msd_kept, 'track')}{_left_clause(all_tracks - msd_kept, msd_short_text)}.")
    if lag:
        lines.append(lag)
    if kept == 0:
        lines.append("No path is drawn." + ("" if drift_corrected else f" {_drift_sentence(False)}"))
    elif sampled:
        lines.append(f"Paths: {max_paths} per group, each drawn from its own start at the cross: a random sample that "
                     f"stays the same on a redraw. y runs down, as in the image. {_drift_sentence(drift_corrected)}")
    else:
        lines.append("All paths drawn, each from its own start at the cross. y runs down, as in the image."
                     + ("" if drift_corrected else f" {_drift_sentence(False)}"))
    n = (f"{min(bar_ns)} to {max(bar_ns)}" if bar_ns and min(bar_ns) != max(bar_ns) else str(bar_ns[0] if bar_ns else 0))
    lines.append(f"Bar: the mean of the wells' medians, ± SD across wells (n = {n}). Large points: wells. Small points: "
                 "single tracks; n is the number of tracks." + (" One well: no spread." if one_well else ""))
    return lines


def motility_status(cover: Coverage, *, drift_corrected: bool) -> str:
    """The Motility status line: the wells clause (:func:`wells_clause`), whether positions are drift-corrected and the
    hint that a click follows a cell."""
    drift = "positions are drift-corrected" if drift_corrected else "positions are not drift-corrected"
    return " · ".join([wells_clause(cover), drift, "Click a path to follow that cell"])


def n_note(tracks: int) -> str:
    """Under a group's speed or straightness column: ``n = <tracks>``."""
    return f"n = {tracks}"
