"""The Tracking page's state: what the user chose, and what the last collection and draw left behind.

Qt-free and dataclass only. The page's settings are not written to the dataset's persistence file: a
:class:`TrackingState` starts at its defaults on every dataset load and travels only with a Saved Plot, through
:meth:`TrackingState.to_config` and :meth:`TrackingState.from_config` (``view_state_io``). ``from_config`` accepts only
values it recognises, so a block written by another version, or edited by hand, cannot put the page in a state its
controls cannot show.

These fields are not settings and are left out of ``to_config``: ``data`` (what the last collection returned),
``hits`` (what the last draw left for picking), ``drawn`` (the numbers and the caption the last draw of a figure was made from, which an
agent's answer is read off, ``_agent_draw``), ``request`` (the collection counter) and ``bridge`` (the
``WorkerBridge`` of the collection in flight, kept here so it is not garbage-collected; ``ctx.runtime`` has a fixed
set of namespaces and Tracking adds none), ``summary`` (the status line's sentence), ``restored`` (whether the focus came from a Saved Plot and has not been
checked yet), ``refocus`` (a refresh after an edit waiting for its collection), ``reveal_owed`` (a track asked for before its well was read) and ``narrow_drawn`` (whether the figure on show was drawn
stacked, which ``_narrow_watch`` compares with the page's width and phone state), ``mask_request`` and
``mask_latest`` and ``mask_bridges`` (the bookkeeping of the re-measurements that follow a saved mask edit, see
``controller._reach_every_page``: a counter that only rises, the newest request per well, and the bridges in flight), and
``film_side_views`` / ``film_side_mode`` (the track viewer's *Side views* toggle and *Side views show* choice, which last
for the session only, as the Segmentation page's and the Playground's do).
"""

from __future__ import annotations

from dataclasses import dataclass, field, fields

#: The page's views, in the order its tab bar lists them, and the tab each is shown as.
VIEWS = ("traces", "cells", "lineage", "divisions", "motility", "table")
VIEW_LABELS = {"traces": "Traces", "cells": "Cells", "lineage": "Lineage", "divisions": "Divisions", "motility": "Motility",
               "table": "Table"}
#: The Traces view's x axis: acquisition time, or time since each track's birth.
X_MODES = ("time", "since_birth")
#: Which tracks the Traces view keeps.
TRACK_FILTERS = ("all", "whole_movie", "born")
#: One panel per group, or every group in one panel.
PANELS = ("per_group", "together")
#: What colours a Lineage branch.
COLOUR_BY = ("measurement", "none")
#: What the Lineage view draws: one lineage, or every lineage of one field stacked on one time axis.
LINEAGE_SHOW = ("one", "field")

#: What the Table view's Start and Fate filters keep: ``""`` is every track, the rest are the per-track table's own
#: ``start`` and ``fate`` values.
TABLE_STARTS = ("", "first_frame", "born", "after_gap", "appeared")
TABLE_FATES = ("", "divided", "present_at_end", "before_gap", "left_field", "lost")

#: The fields that are not settings (see the module docstring).
_NOT_STORED = frozenset({"data", "hits", "drawn", "request", "bridge", "summary", "restored", "refocus", "reveal_owed", "narrow_drawn",
                         "mask_request", "mask_latest", "mask_bridges", "film_side_views", "film_side_mode",
                         "lineage_memo", "film_folded"})


def _one_of(value, allowed, default):
    """*value* when it is one of *allowed*, else *default*: how a saved choice is read back."""
    return value if isinstance(value, str) and value in allowed else default


def _text(value, default: str) -> str:
    return value if isinstance(value, str) else default


def _bool(value, default: bool) -> bool:
    return value if isinstance(value, bool) else default


def _whole(value, default):
    """A whole number that is not negative; a bool is not one."""
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return value
    return default


def _pair(value, default):
    """A ``(well, id)`` pair as JSON writes it (a two-item list), else *default*."""
    if (isinstance(value, (list, tuple)) and len(value) == 2 and isinstance(value[0], str)
            and isinstance(value[1], int) and not isinstance(value[1], bool)):
        return (value[0], int(value[1]))
    return default


@dataclass(frozen=True)
class Drawn:
    """What a figure view was drawn from: the very objects its renderer was given."""

    view: str
    #: ``[(group's name, [its wells])]``.
    groups: list
    #: The view's own numbers: ``TracesData``, ``DivisionsData``, ``MotilityData`` or ``LineagePlan``.
    data: object
    caption: tuple[str, ...]
    #: Which wells are drawn (``caption_compute.Coverage``); ``None`` for the Lineage view, which draws one family of one well.
    cover: object = None
    #: What is on the y axis of the Traces view.
    measured: str = ""


@dataclass
class TrackingState:
    """Everything the Tracking page remembers while a dataset is open."""

    view: str = "traces"
    #: A Channel entry (the ``value`` of one enabled option of ``controls.channel_options(ctx)``); empty, or no
    #: longer offered, means the first enabled option.
    channel: str = ""
    #: A Property label (one enabled option of ``metric_options``); empty, or no longer offered, means
    #: ``metric_choice``.
    metric: str = ""
    x_mode: str = "time"
    tracks: str = "all"
    #: The shortest track, in frames spanned (first to last, inclusive; see ``time_compute.frames_seen``); ``None`` is the default for the movie's interval.
    min_steps: int | None = None
    panels: str = "per_group"
    max_lines: int = 300
    show_tracks: bool = True
    show_well_means: bool = True
    show_band: bool = True
    #: A well and a ``root_track_id``; ``None`` means the focused track's lineage, else the largest. The last action wins:
    #: choosing or stepping sets it, and focusing a track clears it (``controller.set_focus``). The field the *All in
    #: field* figure draws is this lineage's, so there is no second choice to fall out of step with it.
    lineage: tuple[str, int] | None = None
    lineage_show: str = "one"
    #: Whether *All in field* leaves out the lineages that never divide.
    lineage_dividing: bool = True
    colour_by: str = "measurement"
    min_cycle_steps: int | None = None
    msd_min_steps: int | None = None
    max_lag_steps: int | None = None
    table_start: str = ""
    table_fate: str = ""
    table_search: str = ""
    #: Whether the figure on show was drawn stacked (``controller.narrow_figure`` at that draw); ``None`` before any
    #: figure view is drawn. ``_narrow_watch`` draws again when the answer changes.
    narrow_drawn: bool | None = None
    #: The focused track: a well and a ``track_id``. Not an event-bus signal and not the app-wide focused cell.
    focus: tuple[str, int] | None = None
    #: The timepoint token under the track viewer's scrubber.
    frame: str | None = None
    #: The track viewer's *Match figure* switch: its image channel is the page's Channel and follows it.
    viewer_match_channel: bool = False

    # Not settings: see the module docstring.
    data: dict | None = None
    hits: list = field(default_factory=list)
    drawn: Drawn | None = None
    request: int = 0
    bridge: object | None = None
    #: The page's summary sentence for the status line; the view that draws sets it and calls
    #: ``controller.refresh_status``, which joins it with the round trip's own sentence. ``""`` until a view fills it.
    summary: str = ""
    #: Whether ``focus`` came from a Saved Plot and has not been checked against a collection yet (it words the notice
    #: when the track is missing); any other way the focus changes clears it.
    restored: bool = False
    #: A refresh of one well after an edit that is waiting for its collection: ``(well, (fov, timepoint,
    #: nucleus_id))``, the cell the focused track is found again by (track ids shift across an edit).
    refocus: tuple | None = None
    #: The focused track was asked for (Show track) before its well was read: the inspector opens on it when the well lands.
    reveal_owed: bool = False
    #: A counter that only rises: each saved or withdrawn mask edit takes the next number for its re-measurement.
    mask_request: int = 0
    #: ``{well: the newest request number}``. A re-measurement that lands under an older number is dropped, because the
    #: newer one builds its plan from the file as it then stands, edits of the older included.
    mask_latest: dict = field(default_factory=dict)
    #: The ``WorkerBridge`` of every re-measurement in flight, kept so none is garbage-collected before it delivers.
    mask_bridges: list = field(default_factory=list)
    #: The track viewer's side views (a whole-volume run only): whether they are drawn, and what the strips show (one of
    #: ``review.domain.side_views.MODES``' keys).
    film_side_views: bool = False
    film_side_mode: str = "cut"
    #: The names of the track viewer's sections that are folded (``_viewer_sections``), for as long as the app runs.
    film_folded: set = field(default_factory=set)
    #: The last list of lineages and the wells' collections it was made from (``_lineage_reads.lineage_entries``).
    lineage_memo: tuple | None = None

    def to_config(self) -> dict:
        """The settings as JSON types (a pair becomes a two-item list)."""
        out: dict = {}
        for f in fields(self):
            if f.name in _NOT_STORED:
                continue
            value = getattr(self, f.name)
            out[f.name] = list(value) if isinstance(value, tuple) else value
        return out

    @classmethod
    def from_config(cls, config) -> TrackingState:
        """A state holding the settings of *config*; an unknown key is ignored, and a missing or mistyped one is the
        default."""
        d = config if isinstance(config, dict) else {}
        fresh = cls()
        return cls(
            view=_one_of(d.get("view"), VIEWS, fresh.view),
            channel=_text(d.get("channel"), fresh.channel),
            metric=_text(d.get("metric"), fresh.metric),
            x_mode=_one_of(d.get("x_mode"), X_MODES, fresh.x_mode),
            tracks=_one_of(d.get("tracks"), TRACK_FILTERS, fresh.tracks),
            min_steps=_whole(d.get("min_steps"), fresh.min_steps),
            panels=_one_of(d.get("panels"), PANELS, fresh.panels),
            max_lines=_whole(d.get("max_lines"), fresh.max_lines),
            show_tracks=_bool(d.get("show_tracks"), fresh.show_tracks),
            show_well_means=_bool(d.get("show_well_means"), fresh.show_well_means),
            show_band=_bool(d.get("show_band"), fresh.show_band),
            lineage=_pair(d.get("lineage"), fresh.lineage),
            lineage_show=_one_of(d.get("lineage_show"), LINEAGE_SHOW, fresh.lineage_show),
            lineage_dividing=_bool(d.get("lineage_dividing"), fresh.lineage_dividing),
            colour_by=_one_of(d.get("colour_by"), COLOUR_BY, fresh.colour_by),
            min_cycle_steps=_whole(d.get("min_cycle_steps"), fresh.min_cycle_steps),
            msd_min_steps=_whole(d.get("msd_min_steps"), fresh.msd_min_steps),
            max_lag_steps=_whole(d.get("max_lag_steps"), fresh.max_lag_steps),
            table_start=_one_of(d.get("table_start"), TABLE_STARTS, fresh.table_start),
            table_fate=_one_of(d.get("table_fate"), TABLE_FATES, fresh.table_fate),
            table_search=_text(d.get("table_search"), fresh.table_search),
            focus=_pair(d.get("focus"), fresh.focus),
            frame=d["frame"] if isinstance(d.get("frame"), str) else fresh.frame,
            viewer_match_channel=_bool(d.get("viewer_match_channel"), fresh.viewer_match_channel),
        )

    def adopt(self, other: TrackingState) -> None:
        """Take *other*'s stored settings and empty ``data``, ``hits``, ``drawn`` and ``bridge``.

        The request counter is the slice's own and is left alone, so a collection still running for the old
        dataset is dropped by its number (``controller.tr_on_dataset_loaded`` raises it).
        """
        for f in fields(self):
            if f.name in _NOT_STORED:
                continue
            setattr(self, f.name, getattr(other, f.name))
        self.data = None
        self.hits = []
        self.drawn = None
        self.bridge = None
        self.summary = ""
        self.restored = False
        self.refocus = None
        self.reveal_owed = False
        self.narrow_drawn = None
        self.lineage_memo = None
        self.mask_latest = {}                        # a re-measurement still running for the old dataset lands nowhere
