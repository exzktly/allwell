"""The Tracking page's controls as specs (``ui.controls``): the store that keeps them on the page's state, and the
option lists they offer.

:class:`TrackingStore` is the only place that knows how a control's path maps onto :class:`TrackingState`. :data:`SPECS`
is the list ``tab_view.build_tracking_tab`` renders: the Traces view's Channel, Property, Time axis, Tracks and Shortest
track on the band, and its Panels, Lines drawn at most and three marks on the Display page. Each later view adds its own
to it. Channel and Property read another column and collect again (``controller.tr_recompute``); every other control
chooses among, or draws, what was collected and redraws (``controller.tr_redraw``).

A stored length of time is a whole number of steps (``time_compute``); the *Shortest track* box shows hours when the
movie's frame interval is known and frames when it is not, and stores steps either way (a track's or a cycle's length
counts the frames it spans; a lag counts frame intervals).
"""

from __future__ import annotations

from typing import Any

from ui.controls import spec as k
from ui.controls.spec import ControlSpec, Option

from review.features.tracking import controller as trc
from review.features.tracking._editor_choice import ALL_WELL, EDITOR_NAMES, MOTILE, set_editor_preference
from review.features.tracking._page_reads import Chosen, TrackingReads, channel_options, chosen  # noqa: F401  (the page's reads, re-exported)
from review.features.tracking._lineage_reads import field_options, lineage_of_field, lineage_options
from review.features.tracking.lineage_compute import parse_key
from review.features.tracking.time_compute import steps_from_hours


#: Paths whose change collects again: only the column the cells' values are read from. Every other control is a choice
#: among what was collected or how it is drawn (which tracks, how long, which axis, which marks), so it redraws.
_RECOLLECT = frozenset({"channel", "metric"})

#: The boxes that hold a length of time: shown in hours when the movie's interval is known, stored as whole steps.
_STEP_BOXES = frozenset({"min_steps", "min_cycle_steps", "msd_min_steps", "max_lag_steps"})


class TrackingStore(TrackingReads):
    """The Tracking page's state as paths: a read is what the control shows, a write sets the field and collects
    again, or redraws when only how the numbers are drawn changed."""

    def write(self, path: str, value: Any) -> None:
        if path == "editor":
            self._write_editor(value)
            return
        if path in _STEP_BOXES:
            hours = self.interval_hours
            value = steps_from_hours(value, hours) if hours else max(0, round(value))
            if path == "max_lag_steps":
                value = max(1, value)             # a curve has at least the lag of one frame
        if path == "lineage":
            value = parse_key(value)
        if path == "lineage_field":                   # a field is kept as its largest lineage (``state.lineage``)
            path, value = "lineage", lineage_of_field(self.ctx, value)
        setattr(self.st, path, value)
        if path == "channel":
            trc.viewer_follows_figure(self.ctx)          # at once: the figure's channel waits for its collection
        (trc.tr_recompute if path in _RECOLLECT else trc.tr_redraw)(self.ctx)

    def _write_editor(self, value: Any) -> None:
        """Store which editor *Correct tracks* leads with (the app setting ``tracking/editor``), and rebuild that menu
        so it leads with it now. Nothing is collected or redrawn: no figure depends on it."""
        set_editor_preference(value)
        round_trip = self.ctx.widgets.get_or_none("_tr_roundtrip")
        if round_trip is not None:
            round_trip.rebuild_menu()


# ── the option lists and the reasons ────────────────────────────────────────────────────────────────────────

EDITOR_CHOICE_TIP = ("Which editor Correct tracks offers first: All-Well's own, or Motile Tracker. Both stay in its "
                     "menu. A setting of this computer, not of the dataset.")


def _traces(s: TrackingStore) -> bool:
    return s.view == "traces"


def _lineage(s: TrackingStore) -> bool:
    return s.view == "lineage"


def _one_lineage(s: TrackingStore) -> bool:
    """The Lineage control: the view draws one lineage. A probe that knows only the view is told it belongs to it."""
    return s.view == "lineage" and getattr(s, "lineage_show", "one") == "one"


def _all_in_field(s: TrackingStore) -> bool:
    """The controls of *All in field*, by the same rule as :func:`_one_lineage`."""
    return s.view == "lineage" and getattr(s, "lineage_show", "field") == "field"


def _traces_or_lineage(s: TrackingStore) -> bool:
    return s.view in ("traces", "lineage")


def _channel_shown(s: TrackingStore) -> bool:
    """The Channel is the measurement's on Traces and Lineage and the picture's on Cells."""
    return s.view in ("traces", "lineage", "cells")


def _lineage_options(s: TrackingStore) -> list[Option]:
    return lineage_options(s.ctx)


def _field_options(s: TrackingStore) -> list[Option]:
    return field_options(s.ctx)


def _divisions(s: TrackingStore) -> bool:
    return s.view == "divisions"


def _table(s: TrackingStore) -> bool:
    return s.view == "table"
def _motility(s: TrackingStore) -> bool:
    return s.view == "motility"


def _traces_or_motility(s: TrackingStore) -> bool:
    return s.view in ("traces", "motility")


def _channel_options(s: TrackingStore) -> list[Option]:
    return channel_options(s.ctx)


def _metric_options(s: TrackingStore) -> list[Option]:
    from review.core.channel_state_controller import metric_options

    channel = s.chosen.channel
    return metric_options(s.ctx, channel_entry=channel, smfish_channel=channel)


def _metric_disabled(s: TrackingStore) -> str | None:
    from review.core.channel_state_controller import metric_disabled_reason

    return metric_disabled_reason(s.ctx, channel_entry=s.chosen.channel)


def _shortest_label(s: TrackingStore) -> str:
    return "Shortest track (h)" if s.interval_hours else "Shortest track (frames)"


def _shortest_cycle_label(s: TrackingStore) -> str:
    return "Shortest cycle counted (h)" if s.interval_hours else "Shortest cycle counted (frames)"


def _shortest_displacement_label(s: TrackingStore) -> str:
    return "Shortest for displacement (h)" if s.interval_hours else "Shortest for displacement (frames)"


def _longest_lag_label(s: TrackingStore) -> str:
    return "Displacement up to\u00a0(h)" if s.interval_hours else "Displacement up to\u00a0(frames)"


def _one_frame(s: TrackingStore) -> float:
    """The smallest lag, one frame, in the box's own unit."""
    return s.interval_hours or 1


def _shortest_step(s: TrackingStore) -> float:
    return s.interval_hours or 1


def _shortest_places(s: TrackingStore) -> int:
    return 1 if s.interval_hours else 0


TABLE_START_OPTIONS = (Option("", "Any start"), Option("first_frame", "First frame"), Option("born", "Born"),
                       Option("after_gap", "After gap"), Option("appeared", "Appeared"))
TABLE_FATE_OPTIONS = (Option("", "Any fate"), Option("divided", "Divided"), Option("present_at_end", "Present at end"),
                      Option("before_gap", "Before gap"), Option("left_field", "Left the field"),
                      Option("lost", "Lost"))
TABLE_START_TIP = ("How a track began: in the first frame, born at a division, after a gap in the movie, or appeared "
                   "with no earlier cell.")
TABLE_FATE_TIP = ("How a track ended: it divided, was still there at the end of the movie, ended before a gap, left the "
                  "field, or was lost.")
TABLE_SEARCH_TIP = "Keep the tracks whose well, track number or lineage number contains this text."

CHANNEL_TIP = ("The channel, or the shape feature, whose value each track's line follows. On Cells, the channel the field is "
               "drawn in.")
PROPERTY_TIP = "What is measured in that channel: the value of each cell at each timepoint."
X_TIP = ("Real time: x is the acquisition time of the timepoint. Since birth: each track starts at the division that "
         "made it, so only tracks born in the movie are drawn.")
TRACKS_TIP = "Which tracks are drawn: all of them, those that last the whole movie, or those born in it."
SHORTEST_TIP = ("The shortest track drawn. A track is as long as the frames it spans, first to last "
                "inclusive, as a cell cycle is (a track spanning 4 frames is 4 frames long); one frame long is left "
                "out whatever this is. In hours when the movie's frame interval is known, in frames when it is not.")
CYCLE_TIP = ("The shortest cell cycle counted. A cycle shorter than this is left out of the cell-cycle length, most "
             "often because one division was linked as two; the caption says how many. In hours when the movie's "
             "frame interval is known, in frames when it is not.")
DISPLACEMENT_TIP = ("The shortest track the displacement is made from. Displacement needs long tracks: the further "
                    "apart two cells of a track are in time, the fewer pairs a short track has. In hours when the "
                    "movie's frame interval is known, in frames when it is not.")
LAG_TIP = ("The longest time difference (lag) the displacement is drawn to. It is never drawn beyond half the movie, and the "
           "caption says so when that cuts it short. In hours when the movie's frame interval is known, in frames when "
           "it is not.")
PANELS_TIP = "One panel for each group, side by side on one y axis, or every group in one panel."
#: The group of the controls that stand in the Lineage view's own row over the figure and not in the band
#: (``lineage_row_view``): the band is a tab of the inspector, which the track viewer covers as soon as a track is focused.
LINEAGE_ROW = "lineage row"
#: The groups of the band's controls, and the heading the band's form (the inspector's Data tab) stands above each:
#: what is measured, which tracks count, the figure's time axis, and what only the displacement panel reads.
MEASURE, WHICH, AXIS, DISPLACEMENT = "measure", "which tracks", "axis", "displacement"
BAND_HEADINGS = {MEASURE: "Measure", WHICH: "Which tracks", AXIS: "Axis", DISPLACEMENT: "Displacement"}
SHOW_TIP = ("One lineage: the family tree of one cell. All in field: every family tree of one field, stacked on one time axis.")
LINEAGE_TIP = "The family tree drawn: any lineage of the selected wells, the largest first."
FIELD_TIP = "The field whose lineages are drawn."
DIVIDING_TIP = "Leave out the lineages in which no cell divides. The caption says how many are left out."
COLOUR_BY_TIP = "Color each branch by the value of its cells, or draw every branch grey."
LINES_TIP = ("The most single tracks drawn, a random sample that stays the same on a redraw. The means use every "
             "track. 0 draws no single track.")

SPECS: tuple[ControlSpec, ...] = (
    # ── the Lineage view's row over the figure: what is drawn ──
    ControlSpec(id="lineage_show", kind=k.SEGMENTED, label="Show", place=k.band(LINEAGE_ROW), bind="lineage_show",
                options=(Option("one", "One lineage"), Option("field", "All in field")), visible=_lineage,
                tooltip=SHOW_TIP, registry="_tr_lineage_show_seg",
                label_hidden="its two choices name what is drawn"),
    ControlSpec(id="lineage", kind=k.CHOICE, label="Lineage", place=k.band(LINEAGE_ROW), bind="lineage",
                options=_lineage_options, visible=_one_lineage, tooltip=LINEAGE_TIP, registry="_tr_lineage_cb",
                label_hidden="each entry begins with the word Lineage"),
    ControlSpec(id="lineage_field", kind=k.CHOICE, label="Field", place=k.band(LINEAGE_ROW), bind="lineage_field",
                options=_field_options, visible=_all_in_field, tooltip=FIELD_TIP, registry="_tr_lineage_field_cb",
                label_hidden="each entry names its well and field"),
    ControlSpec(id="lineage_dividing", kind=k.CHECKBOX, label="Only lineages that divide", place=k.band(LINEAGE_ROW),
                bind="lineage_dividing", visible=_all_in_field, tooltip=DIVIDING_TIP, registry="_tr_lineage_dividing_cb"),
    # ── the band: Channel and Property (the Traces view's two controls, shown in the Lineage view too), the Traces
    #    view's own, and the Lineage view's Color by ──
    ControlSpec(id="channel", kind=k.CHOICE, label="Channel", place=k.band(MEASURE), bind="channel",
                options=_channel_options, visible=_channel_shown, tooltip=CHANNEL_TIP, registry="_tr_channel_cb"),
    ControlSpec(id="metric", kind=k.CHOICE, label="Property", place=k.band(MEASURE), bind="metric",
                options=_metric_options, visible=_traces_or_lineage, disabled=_metric_disabled, tooltip=PROPERTY_TIP,
                compact=True, registry="_tr_metric_cb"),
    ControlSpec(id="x_mode", kind=k.SEGMENTED, label="Time axis", place=k.band(AXIS), bind="x_mode",
                options=(Option("time", "Real time"), Option("since_birth", "Since birth")), visible=_traces,
                tooltip=X_TIP, registry="_tr_x_seg"),
    ControlSpec(id="tracks", kind=k.CHOICE, label="Tracks", place=k.band(WHICH), bind="tracks",
                options=(Option("all", "All tracks"), Option("whole_movie", "Whole movie"),
                         Option("born", "Born in movie")), visible=_traces, tooltip=TRACKS_TIP,
                registry="_tr_tracks_cb"),
    ControlSpec(id="min_steps", kind=k.NUMBER, label=_shortest_label, place=k.band(WHICH), bind="min_steps", minimum=0,
                maximum=9999, step=_shortest_step, decimals=_shortest_places, visible=_traces_or_motility,
                tooltip=SHORTEST_TIP,
                registry="_tr_min_steps_spin"),
    ControlSpec(id="colour_by", kind=k.SEGMENTED, label="Color by", place=k.band(MEASURE), bind="colour_by",
                options=(Option("measurement", "Property"), Option("none", "None")), visible=_lineage,
                tooltip=COLOUR_BY_TIP, registry="_tr_colour_by_seg"),
    # ── the band: what the Divisions view counts ──
    ControlSpec(id="min_cycle_steps", kind=k.NUMBER, label=_shortest_cycle_label, place=k.band(WHICH),
                bind="min_cycle_steps", minimum=0, maximum=9999, step=_shortest_step, decimals=_shortest_places,
                visible=_divisions, tooltip=CYCLE_TIP, registry="_tr_min_cycle_steps_spin"),
    # ── the band: what the Table view lists ──
    ControlSpec(id="table_start", kind=k.CHOICE, label="Start", place=k.band(WHICH), bind="table_start",
                options=TABLE_START_OPTIONS, visible=_table, tooltip=TABLE_START_TIP, registry="_tr_table_start_cb"),
    ControlSpec(id="table_fate", kind=k.CHOICE, label="Fate", place=k.band(WHICH), bind="table_fate",
                options=TABLE_FATE_OPTIONS, visible=_table, tooltip=TABLE_FATE_TIP, registry="_tr_table_fate_cb"),
    ControlSpec(id="table_search", kind=k.TEXT, label="Search", place=k.band(WHICH), bind="table_search",
                placeholder="Well, track or lineage…", commit="change", visible=_table, tooltip=TABLE_SEARCH_TIP,
                registry="_tr_table_search", extra={"sample": "a01", "size_to_placeholder": True}),
    # ── the band: what the Motility view is made from (its Shortest track is the Traces view's box) ──
    ControlSpec(id="msd_min_steps", kind=k.NUMBER, label=_shortest_displacement_label, place=k.band(DISPLACEMENT),
                bind="msd_min_steps", minimum=0, maximum=9999, step=_shortest_step, decimals=_shortest_places,
                visible=_motility, tooltip=DISPLACEMENT_TIP, registry="_tr_msd_min_steps_spin"),
    ControlSpec(id="max_lag_steps", kind=k.NUMBER, label=_longest_lag_label, place=k.band(DISPLACEMENT), bind="max_lag_steps",
                minimum=_one_frame, maximum=9999, step=_shortest_step, decimals=_shortest_places, visible=_motility,
                tooltip=LAG_TIP, registry="_tr_max_lag_steps_spin"),
    # ── the Display page: how the view draws what was computed ──
    ControlSpec(id="editor", kind=k.SEGMENTED, label="Correct tracks in", place=k.appearance("Corrections"), bind="editor",
                options=(Option(ALL_WELL, EDITOR_NAMES[ALL_WELL]), Option(MOTILE, EDITOR_NAMES[MOTILE])),
                tooltip=EDITOR_CHOICE_TIP, registry="_tr_editor_seg"),
    ControlSpec(id="panels", kind=k.SEGMENTED, label="Panels", place=k.appearance("Traces"), bind="panels",
                options=(Option("per_group", "One per group"), Option("together", "Together")), visible=_traces,
                tooltip=PANELS_TIP, registry="_tr_panels_seg"),
    ControlSpec(id="max_lines", kind=k.NUMBER, label="Lines drawn at most", place=k.appearance("Traces"),
                bind="max_lines", minimum=0, maximum=5000, visible=_traces, tooltip=LINES_TIP,
                registry="_tr_max_lines_spin"),
    ControlSpec(id="show_tracks", kind=k.SWITCH, label="Single tracks", place=k.appearance("Traces"),
                bind="show_tracks", visible=_traces, registry="_tr_show_tracks"),
    ControlSpec(id="show_well_means", kind=k.SWITCH, label="Well means", place=k.appearance("Traces"),
                bind="show_well_means", visible=_traces, registry="_tr_show_well_means"),
    ControlSpec(id="show_band", kind=k.SWITCH, label="Band: ± SD across wells", place=k.appearance("Traces"),
                bind="show_band", visible=_traces, registry="_tr_show_band"),
)
