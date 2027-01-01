"""The Tracking page's hooks and setters: the lifecycle the registry calls, the collection of the wells' tracks, and the
empty states.

Modelled on the Nanowells controller (``nw_on_activate``, ``nw_on_selection_changed``, ``nw_on_channel_changed``,
``nw_on_dataset_loaded``). **A dataset load reads no well's tracks**: reading one costs about 30 ms cold, which is
about 3 s for a 96-well plate on the window thread. The page reads the wells it is about, off the GUI thread, when it
is first shown (:func:`tr_recompute`), and the page's settings start at their defaults on every load
(:func:`tr_on_dataset_loaded`): they are not part of the dataset's persistence file and travel only with a Saved Plot.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Iterable
from pathlib import Path

import numpy as np
import shiboken6

from pipeline import track_tables as tt
from review.core.csv_export import write_csv_rows
from review.core.figure_toolbar import toolbar_owns
from review.core.ui_helpers import EmptyReason
from review.data import track_join, track_store
from review.data.volume_mask import is_volume
from review.domain.mask_edits import MaskEditReport
from review.domain.track_edits import EditReport, apply_edits
from review.persistence import mask_edits as mask_file
from review.persistence.track_edits import append_ops, op_problem, remove_ops
from review.features.tracking import (
    caption_compute, collect, divisions_compute, pick_compute, renderer, table_compute, table_view, traces_compute,
)
from review.features.tracking import _frame_masks, film_compute, _mask_projector, _viewer_phone, mask_preview_compute
from review.features.tracking._lineage_page import plan_lineage
from review.features.tracking.lineage_compute import root_of
from review.features.tracking import _units_page as units_page
from review.features.tracking._table_page import plan_table
from review.features.tracking.viewer_view import TrackViewer
from widgets.canvas import pin_min_height, release_min_height
from review.features.tracking._motility_page import plan_motility
from review.features.tracking._page_reads import TrackingReads, chosen
from review.features.tracking._figure_phone import narrow_figure
from review.features.tracking.state import VIEWS, Drawn, TrackingState

log = logging.getLogger(__name__)

#: How many selected wells a "None of the selected wells has tracks" hint spells out, and how many tracked wells it
#: lists by name.
_HINT_WELLS = 3
_LISTED_WELLS = 12


def _state(ctx):
    return ctx.state.feature_slice("tracking")


def _page_built(ctx) -> bool:
    return ctx.widgets.get_or_none("_tr_canvas") is not None


def _page_deleted(ctx) -> bool:
    """Whether the page was built and has since been deleted (the window closed, or a test's widgets reaped): a
    worker's result can arrive after that, and refreshing the band then reaches into deleted Qt widgets."""
    import shiboken6

    canvas = ctx.widgets.get_or_none("_tr_canvas")
    return canvas is not None and not shiboken6.isValid(canvas)


def _call(ctx, name: str) -> None:
    """Call the page's callback *name*, if the page registered one and still exists."""
    fn = ctx.widgets.get_or_none(name)
    if callable(fn) and not _page_deleted(ctx):
        fn()


def _page_visible(ctx) -> bool:
    visible = ctx.widgets.get_or_none("_tr_page_visible")
    return callable(visible) and bool(visible())


# --- The empty states ------------------------------------------------------------------------------------------

NO_TRACKS = EmptyReason("This dataset has no tracks",
                        "Tracks are made by a run with Track cells ticked on the Analyze form, on this computer "
                        "or on a remote host. Nanowell runs are not tracked.")


def _names(wells: list[str]) -> str:
    shown = ", ".join(wells[:_LISTED_WELLS])
    return shown + (f" and {len(wells) - _LISTED_WELLS} more" if len(wells) > _LISTED_WELLS else "")


def tracking_empty_reason(ctx) -> EmptyReason | None:
    """Why the page has nothing to draw, or ``None`` when it draws.

    The first match of: the dataset has no tracks (a directory listing, nothing is loaded); no collection has landed
    yet; no well is selected; no selected well is usable and all of them are out of date; no selected well is usable.
    The wrapper shows "No dataset" itself and does not ask without one.
    """
    st = _state(ctx)
    data_dir = ctx.state.dataset.data_dir
    if st is None or not data_dir:
        return None
    tracked = track_store.record_wells(Path(data_dir))
    if not tracked:
        return NO_TRACKS
    if st.data is None:
        return EmptyReason("Reading tracks…", busy=True)
    wells = collect.page_wells(ctx)
    if not wells:
        return EmptyReason("No wells selected", "Select wells on the plate to see their tracks.")
    held = [w for w in wells if w in st.data]
    statuses = {w: st.data[w].status for w in held}
    if any(s.kind == "usable" for s in statuses.values()):
        return None
    if len(held) < len(wells):
        return EmptyReason("Reading tracks…", busy=True)        # a well just selected, whose tracks are on their way
    if all(s.kind == "stale" for s in statuses.values()):
        return EmptyReason("The tracks are out of date",
                           "These tracks were made from earlier segmentation masks, so they no longer describe the "
                           "plate's cells. Run the plate again with Track cells ticked to draw this page.")
    sentences = [f"{w}: {statuses[w].reason}." for w in wells[:_HINT_WELLS]]
    if len(wells) > _HINT_WELLS:
        sentences.append(f"And {len(wells) - _HINT_WELLS} more.")
    hint = " ".join([f"Tracked wells in this dataset: {_names(tracked)}.", *sentences])
    return EmptyReason("None of the selected wells has tracks", hint)


# --- Redraw and collect ----------------------------------------------------------------------------------------


def _refresh_empty(ctx) -> None:
    from core.safe import swallow
    from review.core.ui_helpers import refresh_empty_state_pages

    with swallow("refresh the Tracking page's empty state"):
        refresh_empty_state_pages(ctx.window)


def page_coverage(ctx) -> caption_compute.Coverage | None:
    """Which of the page's wells are drawn, from what the last collection holds; ``None`` while any of them has not
    been read (nothing is then said about the wells, since "not read yet" is not "has no tracks")."""
    st = _state(ctx)
    wells = collect.page_wells(ctx)
    if st is None or st.data is None or not wells or any(w not in st.data for w in wells):
        return None
    return caption_compute.coverage(collect.selection_groups(ctx), {w: st.data[w].status for w in wells})


def refresh_status(ctx) -> None:
    """Set the page's status line: the views' summary (``state.summary``) and the round trip's sentence, joined by
    ``" · "`` when both are present, in phone layout the note that editing needs the desk layout, and a whole-volume run's notes. The one writer of ``_tr_status``: a view sets ``state.summary`` and calls this,
    and ``RoundTrip`` emits ``status_changed``, which is connected here; neither sets the label."""
    st = _state(ctx)
    label = ctx.widgets.get_or_none("_tr_status")
    if st is None or label is None or _page_deleted(ctx):
        return
    rt = ctx.widgets.get_or_none("_tr_roundtrip")
    session = rt.status_text() if rt is not None else ""
    note = _viewer_phone.editing_reason() or ""        # phone layout: the editor is for the desk (decision D12)
    label.setText(" · ".join(t for t in (st.summary, session, note, *_volume_notes(ctx, st)) if t))


def _volume_notes(ctx, st) -> tuple[str, ...]:
    """What a whole-volume run's wells on the page owe the reader: why distances are in X and Y only, and that drift is not
    corrected in Z (``_units_page.page_notes``). Nothing for a 2-D dataset, and nothing before the wells are read."""
    if st.data is None:
        return ()
    return units_page.page_notes(st.data[w] for w in collect.page_wells(ctx) if w in st.data)


def _refresh_notice(ctx) -> None:
    """Show the notice naming the selected wells that are not drawn when the page draws from the others, and hide it
    otherwise (with none drawn the empty state says it, and with all drawn there is nothing to say)."""
    notice = ctx.widgets.get_or_none("_tr_notice")
    if notice is None:
        return
    cover = page_coverage(ctx)
    if cover is None or not cover.has_notice or tracking_empty_reason(ctx) is not None:
        notice.hide()
        return
    notice.setMessage(caption_compute.notice_lead(cover), caption_compute.notice_text(cover))
    notice.show()


#: The views drawn as a figure: a click there finds a track in ``state.hits``, what the last draw left to pick.
FIGURE_VIEWS = ("traces", "lineage", "divisions", "motility")


def offers_pick(ctx) -> bool:
    """Whether a click on the page as it stands fills the Detail tab, for the tab's hint: the tracks are being read, the
    figure drawn has something to pick (Traces without its single tracks and Divisions with no cycle long enough to count
    have not), the Table lists a row, or the Cells view shows a field, which it does whenever a selected well is usable. Never
    while the viewer is popped out into a window of its own (a pick then shows there)."""
    viewer = _viewer(ctx)
    if not ctx.state.dataset.data_dir or (viewer is not None and viewer.popped_out()):
        return False
    reason = tracking_empty_reason(ctx)
    if reason is not None:
        return reason.busy
    st = _state(ctx)
    if st.view in FIGURE_VIEWS:
        return bool(st.hits)
    if st.view == "table":
        table = ctx.widgets.get_or_none("_tr_table")
        return table is not None and table.rowCount() > 0
    return True


def tr_redraw(ctx) -> None:
    """Draw the current view from ``state.data`` without collecting. With no view drawn yet it settles the page's
    empty state, which is what says why the page has nothing on it, and the notice about wells left out."""
    st = _state(ctx)
    if st is None or not _page_built(ctx) or _page_deleted(ctx):
        return
    _refresh_empty(ctx)
    _refresh_notice(ctx)
    from review.core.plot_style import mark_style_view

    # Which Properties controls the view offers (``_style_facets.py``): stamped before any path below, an empty page's
    # and the Table view's included, so an open panel follows the view chosen.
    mark_style_view(ctx, ctx.widgets.get_or_none("_tr_fig"), st.view)
    _draw_view(ctx)
    _call(ctx, "_tr_lineage_sync")
    from review.core import inspector_service

    inspector_service.sync_hint(ctx)         # whether there is anything to click may have changed


def _draw_view(ctx) -> None:
    """Draw the open view into the card's figure and say what it shows on the status line. A view with nothing to draw
    (the page's empty state is showing, or its tracks are still being read) leaves the figure as it is."""
    st = _state(ctx)
    st.drawn = None
    st.narrow_drawn = None                    # the views that stack set it; the others have no layout to change
    if st.view != "lineage":
        _fit_height(ctx, None)
    if st.view == "traces":
        _draw_traces(ctx, st)
        return
    if st.view == "lineage":
        _draw_lineage(ctx, st)
        return
    if st.view == "divisions":
        _draw_divisions(ctx, st)
        return
    if st.view == "table":
        _draw_table(ctx, st)
        return
    if st.view == "cells":
        _draw_cells(ctx, st)
        return
    if st.view == "motility":
        _draw_motility(ctx, st)
        return
    if st.view != "table":
        st.summary = ""                       # the other views are drawn by their own rows
        refresh_status(ctx)



#: The status line on the Cells view.
CELLS_SUMMARY = "Click a cell to follow its track on every view."


def _draw_cells(ctx, st) -> None:
    """The Cells view draws no figure: its field follows the page's focus (``cells_view.sync``)."""
    _call(ctx, "_tr_cells_sync")
    st.summary = CELLS_SUMMARY
    refresh_status(ctx)


def _hours_known(data: dict, wells) -> bool:
    """Whether the figure is drawn in hours: every usable one of *wells* has hours (``_units_page.hours_known``)."""
    return units_page.hours_known(data[w] for w in wells)


def _say_nothing(ctx, st, fig=None, canvas=None) -> None:
    """The view has nothing to draw: the status line says nothing either, and a figure (when given) is emptied."""
    st.summary = ""
    refresh_status(ctx)
    if fig is not None:
        fig.clear()
        st.hits = []
        canvas.draw_idle()


def _draw_traces(ctx, st) -> None:
    """Collect-free: the Traces view from ``state.data``, through :func:`traces_compute.collect_traces` and
    :func:`renderer.draw_traces`, ending with the style pass. Only the page's wells that have been read are drawn, so a
    well no longer chosen is gone at once and one just chosen is added when its tracks land."""
    from review.core.plot_style import apply_export_style_to_current
    from review.data.metric_labels import value_column_label

    fig, canvas = (ctx.widgets.get_or_none(k) for k in ("_tr_fig", "_tr_canvas"))
    if fig is None or canvas is None or st.data is None:
        return _say_nothing(ctx, st)
    if tracking_empty_reason(ctx) is not None:
        return _say_nothing(ctx, st, fig, canvas)
    page_groups = _page_groups(ctx, st)
    if not page_groups:
        return _say_nothing(ctx, st, fig, canvas)
    cover = caption_compute.coverage(page_groups, {w: st.data[w].status for g in page_groups for w in g.wells})
    groups = [(g.name, list(g.wells)) for g in page_groups]
    store = TrackingReads(ctx)
    interval = store.interval_hours
    data = traces_compute.collect_traces(
        st.data, groups, x_mode=st.x_mode, tracks=st.tracks, min_steps=store.min_steps, max_lines=st.max_lines,
        focus=st.focus)
    drawn_from = [st.data[w] for _n, ms in groups for w in ms if st.data[w].status.kind == "usable"]
    column = drawn_from[0].column if drawn_from else ""
    hours_known = _hours_known(st.data, [w for _n, ms in groups for w in ms])
    labels = renderer.TraceLabels(
        x=caption_compute.traces_x_label(st.x_mode, hours_known), y=value_column_label(column),
        caption=tuple(caption_compute.traces_caption(
            data.counts, cover=cover, group_sizes=[len(data.group_wells[n]) for n, _w in groups
                                                     if n in data.group_wells],
            x_mode=st.x_mode, short_text=caption_compute.length_text(store.min_steps, interval),
            min_tracks_for_mean=traces_compute.MIN_TRACKS_FOR_MEAN, show_tracks=st.show_tracks,
            show_band=st.show_band)),
        warns=bool(cover.left_out),
        group_lines={g.name: caption_compute.group_label_line(g) for g in cover.groups})
    options = renderer.TraceOptions(st.panels, st.show_tracks, st.show_well_means, st.show_band)
    # On a figure narrower than a desk's the panels stack, and the card is as tall as they need (it scrolls when taller
    # than the window), or the card's own height again when they do not.
    n_panels = 1 if st.panels == "together" else max(1, sum(1 for name, _w in groups if name in data.group_means))
    narrow = _mark_narrow(ctx, st, fig)
    height_in = renderer.traces_height(fig, n_panels, labels.caption, labels.warns, narrow=narrow)
    _fit_height(ctx, height_in)
    st.hits = renderer.draw_traces(fig, data, groups, colours={g.name: g.colour for g in page_groups},
                                   labels=labels, options=options, focus=st.focus, cursor_x=_cursor_x(st),
                                   height_in=height_in, narrow=narrow)
    st.drawn = Drawn("traces", groups, data, labels.caption, cover, labels.y)
    apply_export_style_to_current(ctx, fig, canvas)
    canvas.draw_idle()
    totals = traces_compute.selection_totals(st.data, groups)
    st.summary = caption_compute.traces_status(
        cover, timepoints=totals.timepoints, hours=totals.hours if hours_known else None,
        tracks=totals.tracks, lineages=totals.lineages)
    refresh_status(ctx)


def _cursor_x(st) -> float | None:
    """Where the scrubber's cursor goes on the Traces x axis for the focused track at ``state.frame``, or ``None`` with
    no focus, no frame or no collected well."""
    if st.focus is None or st.frame is None or not st.data or st.data.get(st.focus[0]) is None:
        return None
    wd = st.data[st.focus[0]]
    if wd.status.kind != "usable":
        return None
    return traces_compute.cursor_x(wd, st.focus[1], st.frame, x_mode=st.x_mode)


def on_frame_changed(ctx, timepoint: str) -> None:
    """The viewer's scrubber moved to *timepoint*: remember it and, with the Traces view open, move the cursor to it
    without drawing the figure again. The Lineage view shows the focus and no cursor (decision 17)."""
    st = _state(ctx)
    if st is None:
        return
    st.frame = timepoint
    if not _page_built(ctx) or _page_deleted(ctx):
        return
    if st.view == "cells":
        _call(ctx, "_tr_cells_sync")             # the field follows the scrubber to the track's cell at that frame
        return
    if st.view != "traces":
        return
    fig, canvas = (ctx.widgets.get_or_none(k) for k in ("_tr_fig", "_tr_canvas"))
    x = _cursor_x(st)
    if fig is not None and canvas is not None and x is not None and renderer.move_cursor(fig, x):
        canvas.draw_idle()


def track_of(ctx, well: str, fov: str, timepoint: str, nucleus_id) -> int | None:
    """The ``track_id`` of the cell ``(fov, timepoint, nucleus_id)`` of *well*, from the well's rows, or ``None`` when the
    cell is in no track, is not a row, or the well has no usable tracks (service ``tracking.track_of``). The cell is looked up
    as every one-cell lookup does (``domain.image_identity.cell_row_mask``: the field normalised)."""
    import pandas as pd

    from domain.image_identity import cell_row_mask, resolve_identity_column
    from review.data.data_loading import get_rows

    rows = get_rows(ctx, well)
    if rows is None or not len(rows) or "track_id" not in rows.columns:
        return None
    keep = cell_row_mask(rows, fov, timepoint, nucleus_id)
    if keep is None or resolve_identity_column(rows, "timepoint") is None:
        return None
    track = pd.to_numeric(rows[keep]["track_id"], errors="coerce").dropna()
    return int(track.iloc[0]) if len(track) else None


def track_frames(ctx, well: str, track_id: int) -> tuple[list[tuple[str, str, int | None]], bool] | None:
    """``(frames, ends_early)`` of track *track_id* of *well* (service ``tracking.track_frames``). *frames* are the track's
    frames first to last as ``(fov, timepoint, nucleus_id)``; a timepoint the track has no cell at (a correction linked across
    it) is a step of its own with the nucleus id ``None``, so a caller names it instead of skipping it. *ends_early* is true when
    the track's last frame is before the movie's last timepoint (a track that runs to the movie's end has not *ended*). ``None``
    when the well has no usable tracks or the track is not in them. Reads the well's tracks (files), so it belongs on a worker
    thread."""
    data = collect.collect_wells(ctx, [well], chosen(ctx).column).get(well)
    if data is None or data.status.kind != "usable":
        return None
    frames = film_compute.track_frames(data.cells, int(track_id), data.timepoints)
    if not frames:
        return None
    first = int(data.cells[data.cells["track_id"] == int(track_id)]["index"].min())
    out: list[tuple[str, str, int | None]] = []
    for i, f in enumerate(frames):
        if f is not None:
            out.append((f.fov, f.timepoint, f.nucleus_id))
        else:
            out.append((out[-1][0] if out else "", str(data.timepoints[first + i]), None))   # a gap keeps the field it fell in
    ends_early = first + len(frames) < len(data.timepoints)
    return out, ends_early


def show_track(ctx, well: str, fov: str, timepoint: str, nucleus_id) -> bool:
    """Show the track that holds a cell, on the Tracking page, at the cell's timepoint (service ``tracking.show_track``):
    ``True`` when it is shown. A cell in no track and a well the page is not about say so on the status line and return
    ``False``; focusing a track never changes the selection."""
    st = _state(ctx)
    if st is None:
        return False
    track = track_of(ctx, well, fov, timepoint, nucleus_id)
    if track is None:
        ctx.notify.set_status("This cell is in no track.")
        return False
    if well not in collect.page_wells(ctx):
        ctx.notify.set_status(f"Select {well} on the plate to see its track.")
        return False
    notebook = getattr(ctx.window, "_notebook", None)
    if notebook is not None:
        notebook.setCurrentByName("Tracking")
    set_focus(ctx, well, track, timepoint=str(timepoint))
    return True


def _mark_narrow(ctx, st, fig) -> bool:
    """:func:`narrow_figure` of *fig*, remembered as the layout this drawing is made with."""
    st.narrow_drawn = narrow_figure(fig)
    return st.narrow_drawn


def _fit_height(ctx, inches: float | None) -> None:
    """Make the figure's canvas at least *inches* tall (a lineage is never compressed, so a large one scrolls), or leave
    the height to the window again with ``None``. The size is in logical pixels: the figure's dpi is the screen's, scaled
    by the device pixel ratio, as ``nanowell._rare_controller.fit_canvas_height`` divides it out. Only a canvas this
    page pinned is let go."""
    canvas, fig = ctx.widgets.get_or_none("_tr_canvas"), ctx.widgets.get_or_none("_tr_fig")
    if canvas is None or fig is None or _page_deleted(ctx):
        return
    if inches is None:
        if canvas.property("trHeightPinned"):
            release_min_height(canvas)
            canvas.setProperty("trHeightPinned", False)
        return
    ratio = getattr(canvas, "device_pixel_ratio", 1.0) or 1.0
    pin_min_height(canvas, int(math.ceil(inches * fig.dpi / ratio)))
    canvas.setProperty("trHeightPinned", True)


def _draw_lineage(ctx, st) -> None:
    """The Lineage view from ``state.data``: the lineage chosen, or the focused track's, or every one of its field, through
    :func:`_lineage_page.plan_lineage` and :func:`renderer.draw_lineage`, ending with the style pass."""
    from review.core.plot_style import apply_export_style_to_current

    fig, canvas = (ctx.widgets.get_or_none(k) for k in ("_tr_fig", "_tr_canvas"))
    plan = None
    if fig is not None and canvas is not None and st.data is not None and tracking_empty_reason(ctx) is None:
        plan = plan_lineage(ctx, st)
    if plan is None:                               # nothing to draw: the page's empty state, and no tall card left
        _fit_height(ctx, None)
        return _say_nothing(ctx, st, fig, canvas)
    _fit_height(ctx, plan.height_in)
    st.hits = renderer.draw_lineage(
        fig, plan.layout, well=plan.entry.well, values=plan.values, timepoints=plan.timepoints, labels=plan.labels,
        colour=plan.colour, focus=plan.focus, height_in=plan.height_in,
        roots=None if plan.field is None else frozenset(e.root for e in plan.field))
    st.drawn = Drawn("lineage", [], plan, plan.labels.caption)
    apply_export_style_to_current(ctx, fig, canvas)
    canvas.draw_idle()
    st.summary = plan.status
    refresh_status(ctx)


def _page_groups(ctx, st) -> list:
    """The page's groups cut to the wells the last collection has read (a well just chosen is added when its tracks
    land), each group with at least one such well."""
    out = []
    for g in collect.selection_groups(ctx):
        held = tuple(w for w in g.wells if w in st.data)
        if held:
            out.append(collect.Group(g.name, g.colour, held))
    return out


def _draw_divisions(ctx, st) -> None:
    """Collect-free: the Divisions view from ``state.data``, through :func:`divisions_compute.collect_divisions` and
    :func:`renderer.draw_divisions`, ending with the style pass, and the status line from the divisions counted."""
    from review.core.plot_style import apply_export_style_to_current

    fig, canvas = (ctx.widgets.get_or_none(k) for k in ("_tr_fig", "_tr_canvas"))
    if fig is None or canvas is None or st.data is None:
        return _say_nothing(ctx, st)
    if tracking_empty_reason(ctx) is not None:
        return _say_nothing(ctx, st, fig, canvas)
    page_groups = _page_groups(ctx, st)
    if not page_groups:
        return _say_nothing(ctx, st, fig, canvas)
    cover = caption_compute.coverage(page_groups, {w: st.data[w].status for g in page_groups for w in g.wells})
    groups = [(g.name, list(g.wells)) for g in page_groups]
    store = TrackingReads(ctx)
    hours_known = _hours_known(st.data, [w for _n, ms in groups for w in ms])
    steps = store.min_cycle_steps
    data = divisions_compute.collect_divisions(st.data, groups, min_cycle_steps=steps, in_hours=hours_known)
    labels = renderer.DivisionsLabels(
        y_cycle=divisions_compute.cycle_label(hours_known),
        x_time=caption_compute.traces_x_label("time", hours_known),
        caption=tuple(caption_compute.divisions_caption(
            cover=cover, n_born=data.n_born, n_complete=data.n_complete, n_short=data.n_short,
            short_text=caption_compute.length_text(steps, store.interval_hours if hours_known else None),
            one_well=data.one_well(), no_start=data.no_start)),
        warns=bool(cover.left_out),
        cycle_notes={n: caption_compute.cycle_note(c) for n, c in data.counts.items()},
        fraction_notes={n: caption_compute.fraction_note(c) for n, c in data.counts.items()},
        group_lines={g.name: caption_compute.group_label_line(g) for g in cover.groups})
    narrow = _mark_narrow(ctx, st, fig)
    height_in = renderer.divisions_height(fig, labels.caption, labels.warns, narrow=narrow)   # None unless narrow
    _fit_height(ctx, height_in)
    st.hits = renderer.draw_divisions(fig, data, groups, colours={g.name: g.colour for g in page_groups},
                                      labels=labels, height_in=height_in, narrow=narrow)
    st.drawn = Drawn("divisions", groups, data, labels.caption, cover)
    apply_export_style_to_current(ctx, fig, canvas)
    canvas.draw_idle()
    st.summary = caption_compute.divisions_status(cover, divisions=data.divisions)
    refresh_status(ctx)


def _draw_table(ctx, st) -> None:
    """The Table view from ``state.data``: the rows of :func:`_table_page.plan_table`, the focused track's row selected,
    and the status line from the table's counts. With nothing to list the table is emptied and the status line says
    nothing."""
    table = ctx.widgets.get_or_none("_tr_table")
    if table is None:
        return _say_nothing(ctx, st)
    plan = plan_table(ctx, st) if tracking_empty_reason(ctx) is None else None
    table_view.fill_table(table, plan)
    if plan is None:
        return _say_nothing(ctx, st)
    table_view.sync_selection(table, st.focus)
    st.summary = table_compute.status_text(plan)
    refresh_status(ctx)


def _draw_motility(ctx, st) -> None:
    """Collect-free: the Motility view from ``state.data``, through :func:`_motility_page.plan_motility` and
    :func:`renderer.draw_motility`, ending with the style pass. The figure is as tall as its panels need (a figure of
    several rows of path panels scrolls); a view with nothing to draw leaves no tall card behind."""
    from review.core.plot_style import apply_export_style_to_current

    fig, canvas = (ctx.widgets.get_or_none(k) for k in ("_tr_fig", "_tr_canvas"))
    if fig is None or canvas is None or st.data is None:
        return _say_nothing(ctx, st)
    page_groups = _page_groups(ctx, st) if tracking_empty_reason(ctx) is None else []
    if not page_groups:
        return _say_nothing(ctx, st, fig, canvas)
    cover = caption_compute.coverage(page_groups, {w: st.data[w].status for g in page_groups for w in g.wells})
    narrow = _mark_narrow(ctx, st, fig)
    plan = plan_motility(fig, st, TrackingReads(ctx), page_groups, cover, narrow=narrow,
                         hours_known=_hours_known(st.data, [w for g in page_groups for w in g.wells]))
    _fit_height(ctx, plan.height_in)
    st.hits = renderer.draw_motility(fig, plan.data, plan.groups, colours={g.name: g.colour for g in page_groups},
                                     labels=plan.labels, focus=st.focus, height_in=plan.height_in,
                                     narrow=narrow)
    st.drawn = Drawn("motility", plan.groups, plan.data, plan.labels.caption, cover)
    apply_export_style_to_current(ctx, fig, canvas)
    canvas.draw_idle()
    st.summary = plan.status
    refresh_status(ctx)


def _landed(ctx) -> None:
    _call(ctx, "_tr_refresh_controls")
    _refocus(ctx)
    tr_redraw(ctx)
    st = _state(ctx)
    if st is None:
        return
    from review.core import inspector_service

    owed, st.reveal_owed = st.reveal_owed, False
    if owed and inspector_service.serves(ctx, ctx.widgets.get_or_none("_tr_page")):
        show_viewer(ctx, picked=True)          # a Show track from another page, whose well has now been read
    else:
        _catch_up_viewer(ctx, st)


def tr_recompute(ctx, *, activating: bool = False) -> None:
    """Collect the page's wells' tracks off the GUI thread, then draw.

    Does nothing while the page is not built or not visible: a hidden page collects when it is next shown
    (:func:`tr_on_activate`). *activating* is that call: the page is being chosen, so it is not "hidden" even when it
    does not yet look shown. On a first visit the lazy builder's frame is shown only after the activation hook has
    run, so ``_tr_page_visible`` is still false then, and a collection that waited for it never ran until the page was
    left and chosen again. Each call raises ``state.request``, and a result whose number is no longer the
    state's is dropped, so a quick second selection never shows the first one's wells.
    """
    st = _state(ctx)
    if st is None or not _page_built(ctx) or _page_deleted(ctx) or not (activating or _page_visible(ctx)):
        return
    st.request += 1
    request = st.request
    wells = collect.page_wells(ctx)
    if not wells:
        st.data, st.bridge = {}, None
        _landed(ctx)
        return

    column = chosen(ctx).column

    def job():
        return collect.collect_wells(ctx, wells, column)

    def done(result) -> None:
        if request != st.request or _page_deleted(ctx):
            return
        st.data, st.bridge = result, None
        if st.refocus is None:                       # a refresh finds its track by its cell, so ids that moved are not "missing"
            _forget_missing_focus(ctx)
        _landed(ctx)

    def failed(message: str) -> None:
        if request != st.request or _page_deleted(ctx):
            return
        log.error("Tracking: the tracks of %s could not be read: %s", ", ".join(wells), message)
        why = f"the tracks could not be read ({message})"
        st.data = {w: collect.WellData(status=collect.WellStatus("unreadable", why)) for w in wells}
        st.bridge = None
        _landed(ctx)

    from core.worker_bridge import run_off_thread

    st.bridge = run_off_thread(job, on_done=done, on_failed=failed)


# --- The hooks -------------------------------------------------------------------------------------------------


def tr_on_activate(ctx) -> None:
    """The page was shown: refresh its controls, and collect when nothing has been or the wells changed."""
    st = _state(ctx)
    if st is None or not _page_built(ctx):
        return
    wells = set(collect.page_wells(ctx))
    if st.focus is not None and st.data and st.focus[0] in st.data and st.focus[0] not in wells:
        _drop_focus(ctx)                          # its well was deselected while the page was off screen
    _call(ctx, "_tr_refresh_controls")
    if st.data is None or set(st.data) != wells:
        tr_recompute(ctx, activating=True)
    else:
        tr_redraw(ctx)
    _catch_up_viewer(ctx, st)


def _focus_read(st) -> bool:
    """Whether the focused track's well is among the wells the last collection read."""
    return st.focus is not None and bool(st.data) and st.focus[0] in st.data


def _catch_up_viewer(ctx, st) -> None:
    """Show the viewer on the focus when it was moved without it (the page off screen, a well not yet collected), when its
    well is no longer read, or when the page has nothing to get back. Not a pick: nothing is opened or brought forward."""
    from review.core import inspector_service

    viewer = _viewer(ctx)
    if (viewer is None or viewer.focused_track() != st.focus or viewer.current_timepoint() != st.frame
            or not _focus_read(st)
            or inspector_service.pick_beside(ctx, ctx.widgets.get_or_none("_tr_page")) is None):
        show_viewer(ctx)


def tr_on_dataset_loaded(ctx) -> None:
    """A new dataset: free the old one's tracks, start the settings again, say which wells' tracks are not shown.

    Reads no well's tracks. ``report_unreported`` speaks only for the wells the projector has already loaded, once
    each, and runs here because the projector itself may run on a worker thread and never notifies.
    """
    st = _state(ctx)
    if st is None:
        return
    follow_app_focus(ctx)
    data_dir = ctx.state.dataset.data_dir
    track_store.clear_memo(keep=str(data_dir) if data_dir else None)
    _mask_projector.forget_other_datasets(data_dir if data_dir else None)
    st.request += 1                                  # a collection still running is for the old dataset
    _drop_focus(ctx)                                 # closes the viewer and its pop-out, which hold the old dataset's frames
    viewer = _viewer(ctx)
    if viewer is not None:
        viewer.forget_images()
    editor = ctx.widgets.get_or_none("_tr_editor")   # its field, frames, half-drawn shape and undo history are the old dataset's
    if editor is not None and shiboken6.isValid(editor):
        editor.dataset_changed()
    st.adopt(TrackingState())
    show_view(ctx, st.view)                          # the stack follows the view the state was reset to (Traces)
    if data_dir:
        track_join.report_unreported(ctx)
    if _page_built(ctx) and _page_visible(ctx):
        _call(ctx, "_tr_refresh_controls")
        tr_recompute(ctx)
    else:
        tr_redraw(ctx)
    rt = ctx.widgets.get_or_none("_tr_roundtrip")
    if rt is not None:
        rt.dataset_changed()
    refresh_status(ctx)


def tr_on_selection_changed(ctx) -> None:
    """Draw for the new selection at once from the wells already collected (a well no longer chosen is not drawn),
    then collect again, which a hidden page skips."""
    st = _state(ctx)
    if st is None or not _page_built(ctx):
        return
    wells = set(collect.page_wells(ctx))
    if st.focus is not None and st.focus[0] not in wells:
        _drop_focus(ctx)
    _call(ctx, "_tr_refresh_controls")
    tr_redraw(ctx)
    tr_recompute(ctx)


def tr_on_channel_changed(ctx) -> None:
    """The dataset's channels changed: the Channel and Property lists are read again, and the wells collected again."""
    if not _page_built(ctx):
        return
    _call(ctx, "_tr_refresh_controls")
    tr_recompute(ctx)


def set_view(ctx, view: str) -> None:
    """Show *view*: the band shows its controls, the stacked widget its figure or table, and the page draws it."""
    st = _state(ctx)
    if st is None or view not in VIEWS or st.view == view:
        return
    if st.view == "cells":
        _call(ctx, "_tr_cells_leave")            # leaving the Cells view turns editing off (ruling 4)
    st.view = view
    _call(ctx, "_tr_refresh_controls")
    show_view(ctx, view)
    tr_redraw(ctx)


def show_view(ctx, view: str) -> None:
    """Switch the page's stacked widget to the table for the Table view, to the field for the Cells view, and to the
    figure's card, in its scroll area, for every other."""
    from PySide6.QtWidgets import QStackedWidget

    card, table = ctx.widgets.get_or_none("_tr_card_scroll"), ctx.widgets.get_or_none("_tr_table")
    if card is None or table is None or _page_deleted(ctx):
        return
    cells = ctx.widgets.get_or_none("_tr_cells_host")
    stack = card.parentWidget()
    if isinstance(stack, QStackedWidget):
        stack.setCurrentWidget({"table": table, "cells": cells}.get(view) or card)


# --- Focus: the page's own, also written as the app's focused cell (one focus) ---------------------------------


def _first_timepoint(st, well: str, track_id: int) -> str | None:
    """The timepoint token of *track_id*'s first cell in *well*, from the last collection; ``None`` when the well was
    not collected or has no such track."""
    data = st.data.get(well) if st.data else None
    table = getattr(data, "table", None)
    if table is None or not len(table):
        return None
    row = table[table["track_id"] == track_id]
    return str(row["first_timepoint"].iloc[0]) if len(row) else None


def _viewer(ctx):
    """The track viewer when it has been built and still exists, else ``None``."""
    import shiboken6

    viewer = ctx.widgets.get_or_none("_tr_viewer")
    return viewer if viewer is not None and shiboken6.isValid(viewer) else None


def _drop_focus(ctx) -> None:
    """Forget the focused track and the frame under the scrubber, without drawing, and close the track viewer: empty it,
    and empty the inspector's Detail tab when that tab holds it (another page's Detail tab is never cleared). Every way
    the focus is lost goes through here."""
    st = _state(ctx)
    st.focus = None
    st.frame = None
    st.restored = False
    viewer = _viewer(ctx)
    if viewer is None:
        return
    from review.core import inspector_service

    viewer.clear()
    inspector_service.forget_detail(ctx, viewer)


def set_focus(ctx, well: str, track_id: int, *, timepoint: str | None = None, picked: bool = True) -> None:
    """Focus the track *track_id* of *well*: ``state.focus`` and ``state.frame`` (the given timepoint, else the track's
    first), then a redraw of the open view, which draws the track last.

    The focused track's cell at that frame becomes the app-wide focused cell (``review.core.cell_focus``), so the
    Segmentation page and every other surface that rings a focused cell follow it (:func:`_write_app_focus`). The track
    viewer is shown on the track at that timepoint, and when the user picked it (*picked*; false for a focus that
    followed the app's) the inspector is revealed on it, also for the track already focused: now, or when its well
    lands if it has not been read. Never on Cells, where the field shows the cell already.
    Selecting the Table's row belongs to row J8.
    """
    st = _state(ctx)
    if st is None:
        return
    st.focus = (well, int(track_id))
    st.lineage = None                          # the last action wins: the Lineage view goes to this track's family
    st.restored = False
    st.frame = timepoint if timepoint is not None else _first_timepoint(st, well, int(track_id))
    st.reveal_owed = picked and not _focus_read(st)
    tr_redraw(ctx)
    show_viewer(ctx, picked=picked)
    _write_app_focus(ctx)


# --- One focus with the app's focused cell (the Segmentation page's, the Scatter Plot's) ------------------------

#: The registry key that marks the app's focused-cell signal as connected to the page (once per window).
APP_FOCUS_HOOK = "_tr_app_focus_hook"


def _write_app_focus(ctx) -> None:
    """Make the focused track's cell at the page's frame the app's focused cell, so the Segmentation page, the Scatter
    Plot and the cell inspector mark the cell the page follows. Nothing is written at a frame the track has no cell (the
    app's focus is a cell, and there is none to name)."""
    from review.core.cell_focus import focused_cell as app_cell
    from review.core.cell_focus import same_frame, set_focused_cell
    from review.core.focus_state import FocusedCell

    cell = focused_cell(ctx)
    if cell is None or cell[3] is None or ctx.state.focus is None:
        return
    well, fov, timepoint, nucleus = cell
    held = app_cell(ctx)
    if held is not None and held.nucleus_id == nucleus and same_frame(held, well, fov, timepoint):
        return                                       # already the app's focus: emit nothing, and so start no echo
    set_focused_cell(ctx, FocusedCell(well=well, fov=fov, tp=timepoint, nucleus_id=nucleus))


def on_app_focus(ctx, cell) -> None:
    """The app's focused cell changed (a click on the Segmentation page, the Scatter Plot's cell viewer, the 3-D view):
    when a track holds that cell it becomes the page's focus, at the cell's frame. With the page on screen this is
    :func:`set_focus` (the figures, the Table, the track viewer and the Cells view follow); with it hidden only the focus
    is kept, and the page draws it when it is next shown. A cell no track holds, a cleared focus and a well with no tracks
    change nothing."""
    st = _state(ctx)
    if st is None or cell is None or not getattr(cell, "well", ""):
        return
    track = _track_of_cell(st, cell.well, (cell.fov, cell.tp, int(cell.nucleus_id)))
    if track is None and (not st.data or st.data.get(cell.well) is None):
        track = track_of(ctx, cell.well, cell.fov, cell.tp, cell.nucleus_id)      # the well's rows, before any collection
    if track is None:
        return
    timepoint = _frame_token(st, cell.well, track, cell.tp)
    if st.focus == (cell.well, track) and st.frame == timepoint:
        return
    if _page_built(ctx) and _page_visible(ctx):
        set_focus(ctx, cell.well, track, timepoint=timepoint, picked=False)
        return
    st.focus, st.frame, st.restored, st.lineage = (cell.well, track), timepoint, False, None


def _frame_token(st, well: str, track_id: int, timepoint: str) -> str:
    """*timepoint* spelled as the collected rows of track *track_id* spell it (the app's focus normalises a timepoint, and
    ``state.frame`` is compared with the rows' own token); *timepoint* as given when the well was not collected."""
    from domain.image_identity import normalize_tp

    data = st.data.get(well) if st.data else None
    cells = getattr(data, "cells", None)
    if cells is None or not len(cells):
        return timepoint
    rows = cells[cells["track_id"] == track_id]
    wanted = normalize_tp(timepoint)
    for token in rows["timepoint"].astype(str):
        if normalize_tp(token) == wanted:
            return token
    return timepoint


def follow_app_focus(ctx) -> None:
    """Connect the app's focused-cell signal to :func:`on_app_focus`, once per window: on the first dataset load and when
    the page is built, whichever comes first."""
    bus = ctx.bus
    if bus is None or ctx.widgets.get_or_none(APP_FOCUS_HOOK) is not None:
        return
    from core.weak_slot import connect_for_window_life, weak_ctx_slot

    connect_for_window_life(ctx, bus.focused_cell_changed,
                            weak_ctx_slot(ctx, lambda live, focus, *_a: on_app_focus(live, getattr(focus, "cell", None))))
    ctx.widgets.register(APP_FOCUS_HOOK, True)


def _forget_missing_focus(ctx) -> None:
    """Clear a focus that names a track its well's table does not hold, and say so: what a Saved Plot restored for a
    dataset whose tracks were made again since. Only a well whose tracks were read is judged, so a focus waits for a well
    that is still being collected or could not be read."""
    st = _state(ctx)
    if st is None or st.focus is None or not st.data:
        return
    well, track_id = st.focus
    held = st.data.get(well)
    table = getattr(held, "table", None)
    if held is None or held.status.kind != "usable" or table is None:
        return
    restored, st.restored = st.restored, False          # the first judgement of a restored focus is the only one
    if (table["track_id"] == track_id).any():
        return
    _drop_focus(ctx)
    if restored:
        ctx.notify.set_status(f"The saved track {well} · #{track_id} is not in this dataset's tracks.")
    else:
        ctx.notify.set_status(f"Track {well} · #{track_id} is no longer in this dataset's tracks.")


def on_press(ctx, event) -> None:
    """A mouse press on the figure's canvas: a left press within :data:`pick_compute.PICK_RADIUS_PX` of a drawn track
    focuses that track at the vertex it is nearest to; a press anywhere else does nothing (the focus is cleared by the
    viewer's own button, never by a click on empty figure)."""
    st = _state(ctx)
    if st is None or st.view == "table" or getattr(event, "button", None) != 1 or event.x is None or event.y is None:
        return
    if toolbar_owns(event):                    # Pan or Zoom is on: the press begins a drag, and a redraw would end it
        return
    candidates = [(h.key, h.ax.transData.transform(h.xy_data), h.timepoints) for h in st.hits]
    # matplotlib's Qt events and transData are in physical pixels, so the radius is scaled to stay six logical ones.
    ratio = getattr(getattr(event, "canvas", None), "device_pixel_ratio", 1.0) or 1.0
    picked = pick_compute.nearest_track(candidates, event.x, event.y, focus=st.focus,
                                        radius=pick_compute.PICK_RADIUS_PX * ratio)
    if picked is not None:
        key, timepoint = picked
        set_focus(ctx, key[0], key[1], timepoint=timepoint)


def clear_focus(ctx) -> None:
    """Forget the focused track, close the track viewer and redraw. Changing view keeps the focus; selecting wells that
    leave the focused track's well out, and loading a dataset, clear it."""
    st = _state(ctx)
    if st is None:
        return
    if st.lineage is None and st.data:         # the Lineage view stays on the family it shows
        st.lineage = root_of(st.data, st.focus)
    _drop_focus(ctx)
    tr_redraw(ctx)


def export_track_table(ctx) -> None:
    """Share ▸ Save track table…: writes the Table view's header and rows, with its current filters, through the shared
    CSV dialog. Offered on every view, so it builds the table itself (:func:`_table_page.plan_table`) and does not read
    the widget; with no table, or none that the filters keep, it says so and opens no dialog."""
    st = _state(ctx)
    plan = plan_table(ctx, st) if st is not None and tracking_empty_reason(ctx) is None else None
    if plan is None:
        ctx.notify.set_status("There are no tracks to save: none of the selected wells has tracks that are read.")
    elif not plan.rows:
        ctx.notify.set_status("No track matches the Table's filters, so there is no track table to save.")
    else:
        write_csv_rows(ctx, "tracks", plan.header, plan.rows)


# --- The track viewer and the refresh after an edit ------------------------------------------------------------


def viewer_follows_figure(ctx) -> None:
    """Tell the track viewer, once built, that the page's Channel may have changed (its *Match figure* switch)."""
    viewer = _viewer(ctx)
    if viewer is not None:
        viewer.follow_figure()


def show_viewer(ctx, *, picked: bool = False) -> None:
    """Show the track viewer on the focused track at ``state.frame``, in the inspector's Detail tab.

    The viewer is made on first use and registered as ``_tr_viewer`` (and its empty edit row as
    ``_tr_viewer_edit_row``). The inspector is revealed only when the user *picked* the track. A viewer popped out
    into its own window is not taken back into the tab. A focus in a well the page has not read shows no viewer: the Detail
    tab gives it up, and unless a collection is on its way it is emptied.
    """
    st = _state(ctx)
    if st is None or st.focus is None:
        return
    from review.core import inspector_service

    viewer = _viewer(ctx)
    if viewer is None:
        viewer = TrackViewer(ctx.window, ctx)
        viewer.hide()
        viewer.clearRequested.connect(lambda: clear_focus(ctx))
        viewer.relativeRequested.connect(lambda track, timepoint: _open_relative(ctx, track, timepoint))
        viewer.positionChanged.connect(lambda timepoint: on_frame_changed(ctx, timepoint))
        ctx.widgets.register("_tr_viewer", viewer)
        ctx.widgets.register("_tr_viewer_edit_row", viewer.edit_row)
        add_entry = ctx.widgets.get_or_none("_tr_viewer_entry")
        if add_entry is not None:
            add_entry(viewer)                               # the editor's entry fills the viewer's action row (tab_view)
    well, track_id = st.focus
    if _focus_read(st):
        viewer.set_track(well, track_id, st.frame)
    elif st.bridge is None:
        viewer.clear()
    if not _focus_read(st) or viewer.focused_track() is None:
        inspector_service.forget_detail(ctx, viewer)  # the track is not in the collected data: nothing to show
        return
    if viewer.popped_out():
        return
    # On Cells the field itself shows the followed cell, so the viewer follows in the Detail tab without taking the
    # inspector from the page's controls (the Channel the field is drawn in) at every click.
    on_cells = st.view == "cells"
    inspector_service.show_detail(ctx, viewer, "Track", anchor=ctx.widgets.get_or_none("_tr_page"),
                                  reveal=picked and not on_cells)  # not ``fill``: the viewer has a height of its own


def _open_relative(ctx, track_id: int, timepoint: str) -> None:
    """A relative's card in the viewer was pressed: focus that track, in the focused track's well, at the frame the card
    shows (a parent's last, a daughter's first)."""
    st = _state(ctx)
    if st is not None and st.focus is not None:
        set_focus(ctx, st.focus[0], int(track_id), timepoint=timepoint)


def _cell_of_track(st, well: str, track_id: int) -> tuple | None:
    """The first cell of *track_id* in the collected *well*, as ``(fov, timepoint, nucleus_id)``, or ``None``."""
    data = st.data.get(well) if st.data else None
    cells = getattr(data, "cells", None)
    if cells is None:
        return None
    rows = cells[cells["track_id"] == track_id].sort_values("index")
    if not len(rows):
        return None
    first = rows.iloc[0]
    return str(first["fov"]), str(first["timepoint"]), int(first["nucleus_id"])


def _track_of_cell(st, well: str, cell: tuple) -> int | None:
    """The ``track_id`` holding *cell* in the collected *well*, or ``None`` when no track does."""
    data = st.data.get(well) if st.data else None
    cells = getattr(data, "cells", None)
    if cells is None or not len(cells):
        return None
    from domain.image_identity import normalize_fov

    fov, timepoint, nucleus = cell
    fovs = cells["fov"].astype(str).map(normalize_fov)          # the table's field is "1", an address's is "001"
    hit = cells[(fovs == normalize_fov(fov)) & (cells["timepoint"] == timepoint) & (cells["nucleus_id"] == nucleus)]
    return int(hit.iloc[0]["track_id"]) if len(hit) else None


def focused_cell(ctx) -> tuple[str, str, str, int | None] | None:
    """The cell the focused track has at ``state.frame``, as ``(well, fov, timepoint, nucleus_id)``: what the Cells view
    shows and rings. At a frame the track has no cell (a gap a correction linked across, or no frame chosen) it is the
    track's first cell's field and frame with ``nucleus_id`` ``None`` when the frame is not the track's, so the view still
    opens the right field. ``None`` with no focus or a focus on a well that was not collected."""
    st = _state(ctx)
    if st is None or st.focus is None:
        return None
    well, track_id = st.focus
    data = st.data.get(well) if st.data else None
    cells = getattr(data, "cells", None)
    if cells is None or not len(cells):
        return None
    rows = cells[cells["track_id"] == track_id].sort_values("index")
    if not len(rows):
        return None
    at = rows[rows["timepoint"].astype(str) == str(st.frame)] if st.frame is not None else rows.iloc[0:0]
    if len(at):
        return well, str(at.iloc[0]["fov"]), str(st.frame), int(at.iloc[0]["nucleus_id"])
    first = rows.iloc[0]
    return well, str(first["fov"]), str(st.frame or first["timepoint"]), None


def follow_cell(ctx, well: str, fov: str, timepoint: str, nucleus_id: int) -> int | None:
    """Focus the track that holds cell ``(fov, timepoint, nucleus_id)`` of *well*, at *timepoint*: a cell chosen on the Cells
    view. Returns the track's id, or ``None`` (and the focus unchanged) when no collected track holds the cell."""
    st = _state(ctx)
    if st is None:
        return None
    track = _track_of_cell(st, well, (fov, timepoint, int(nucleus_id)))
    if track is None:
        return None
    if st.focus != (well, track) or st.frame != timepoint:
        set_focus(ctx, well, track, timepoint=timepoint)
    return track


def tr_refresh_well(ctx, well: str) -> None:
    """Refresh the page after an edit of *well*: every other writer of the edits file ends here, and nothing else
    refreshes the page.

    Track ids are numbered well-wide in field order, so a cut in one field shifts every id after it, and the focus is held
    by a cell address ``(fov, timepoint, nucleus_id)`` and never by the id. When the focus is on *well* an anchor cell is
    taken first (the viewer's current cell when it belongs to the focused track, else the focused track's first cell),
    then *well* is removed from ``state.data`` and collected again (:func:`tr_recompute`). When that collection lands
    the track that holds the anchor cell is found in the new rows: the focus moves to it and the viewer is rebuilt
    (``set_track(well, id, timepoint=<the anchor's>, reload=True)``); when no track holds it (the cell was deleted, or
    its track was) the focus is cleared, which closes the viewer. A focus on another well is left as it is, and the well
    is still collected again.
    """
    st = _state(ctx)
    if st is None:
        return
    pending, st.refocus = st.refocus, None
    if pending is not None and pending[0] == well and st.focus is not None and st.focus[0] == well:
        st.refocus = pending                         # a second edit before the first landed: the anchor is still the first's
    elif st.focus is not None and st.focus[0] == well:
        anchor = None
        viewer = _viewer(ctx)
        current = viewer.current_cell() if viewer is not None and viewer.focused_track() == st.focus else None
        if current is not None and _track_of_cell(st, well, current) == st.focus[1]:
            anchor = tuple(current)
        else:
            anchor = _cell_of_track(st, well, st.focus[1])
        st.refocus = (well, anchor)
    if st.data is not None:
        st.data.pop(well, None)
    tr_recompute(ctx)


def _refocus(ctx) -> None:
    """Finish :func:`tr_refresh_well` once the well's new rows are in ``state.data``."""
    st = _state(ctx)
    pending, st.refocus = st.refocus, None
    if pending is None or st.focus is None or st.focus[0] != pending[0]:
        return
    well, anchor = pending
    track = _track_of_cell(st, well, anchor) if anchor is not None else None
    if track is None:
        _drop_focus(ctx)
        return
    st.focus, st.frame = (well, track), anchor[1]
    viewer = _viewer(ctx)
    if viewer is not None:
        viewer.set_track(well, track, timepoint=anchor[1], reload=True)


# --- The one write path of corrections (decision 21, row L10) ------------------------------------------------------


def _no_report() -> EditReport:
    return EditReport((), (), (), (), frozenset(), frozenset())


def _out_dir(ctx) -> Path:
    return Path(ctx.state.dataset.data_dir)


def _report_of(ctx, well: str) -> EditReport:
    """The report of the store's entry for *well* as it stands now (``None`` for a well with no tracks is empty)."""
    return track_join.load_for(ctx, well).edit_report or _no_report()


def _archive_of(out_dir: Path, well: str) -> Path | None:
    """The well's ``<WELL>_out.zip`` under any spelling of its label (the store's rule), or ``None``. The listing
    compares each stem as a whole, so a pattern built from the label cannot take ``A10``'s for ``A1``."""
    from util.well_token import canonical_well_label

    suffix = "_out.zip"
    try:
        names = sorted(entry.name for entry in out_dir.iterdir() if entry.name.endswith(suffix))
    except OSError:
        return None
    for name in names:
        stem = name[: -len(suffix)]
        if (canonical_well_label(stem) or stem) == well:
            return out_dir / name
    return None


def _checksums(ctx, well: str, tracks) -> tuple[dict | None, str | None]:
    """``(checksums, problem)``: the archive's frame checksums as the store reads them, ``None`` without the archive.

    An archive that cannot be read is a *problem*, as it is for the store (which then marks the whole well unreadable):
    the operations are judged against nothing, so none is saved.
    """
    record = tracks.record
    archive = _archive_of(_out_dir(ctx), well)
    if not isinstance(record, dict) or archive is None:
        return None, None
    info = ctx.state.dataset.pipeline_info or {}
    parameters = record.get("parameters") if isinstance(record.get("parameters"), dict) else {}
    schema = info.get("schema") if info.get("schema") is not None else parameters.get("filename_schema")
    sep = info.get("separator") if info.get("separator") is not None else parameters.get("filename_sep")
    try:
        return tt.frame_checksums(archive, schema=schema, sep=sep), None
    except tt.TrackError as err:
        log.warning("Tracking: the image archive %s cannot be read: %s", archive.name, err)
        return None, f"{archive.name} cannot be read ({err}), so corrections to {well} cannot be checked."


def _own_id(op: object, index: int) -> str:
    """The id the edit engine reports an operation under: its own when it is a non-empty string, else ``#<index>``."""
    op_id = op.get("id") if isinstance(op, dict) else None
    return op_id if isinstance(op_id, str) and op_id else f"#{index}"


def preview_track_ops(ctx, well: str, ops: list[dict]) -> EditReport:
    """What applying *ops* to *well* would do, touching no file and no widget.

    The links are the store's, which already have every saved correction applied; the frame checksums are read as the
    store reads them. An operation with no ``id`` is reported as ``"#<index>"``. An operation the save would refuse
    (``review.persistence.track_edits.op_problem``, such as an ``id`` that is not 32 hex digits) is declined here as
    malformed, so a preview and a save agree. An archive that cannot be read declines everything, with ``problem`` set.
    An editor calls this to refuse an operation before it saves it.
    """
    tracks = track_join.load_for(ctx, well)
    ops = list(ops)
    checksums, problem = _checksums(ctx, well, tracks) if ops else (None, None)
    if problem is not None:
        return EditReport((), (), (), (), frozenset(), frozenset(), problem=problem)
    # an operation the writer would refuse is made malformed (no ``frames``) so the engine declines it under its own id
    judged = [{**op, "frames": None} if isinstance(op, dict) and op_problem(op) else op for op in ops]
    return apply_edits(tracks.links, judged, checksums)[1]


def _refresh_after_write(ctx, well: str) -> None:
    """Steps 3 to 5 of both writers, in this order: the store forgets the well, the loaded cells are projected again,
    and the page refreshes by :func:`tr_refresh_well` (which holds the focus by a cell, never by an id)."""
    track_store.invalidate(_out_dir(ctx), well)
    if well in ctx.state.dataset.cache:
        track_join.apply_tracks_to_cache(ctx, well)
    tr_refresh_well(ctx, well)
    editor = ctx.widgets.get_or_none("_tr_editor")             # the editor window, when one is open on this well
    if editor is not None and shiboken6.isValid(editor) and getattr(editor, "well", None) == well:
        editor.refresh()


def _refresh_after_mask_write(ctx, well: str) -> None:
    """What both mask writers end with: :func:`_refresh_after_write` now, and every other page when the plan is built.

    The first half is cheap and the editor needs only it: the effective masks are read from the file just written. The
    second half is :func:`_reach_every_page`.
    """
    _refresh_after_write(ctx, well)
    _reach_every_page(ctx, well)


def _reach_every_page(ctx, well: str) -> None:
    """Make a saved or withdrawn mask edit of *well* change the values and the notices of every page (decision D10).

    The re-measurement (``_mask_projector.prepare``, which reads the raw frames and runs the pipeline's quantification)
    is built on a worker through ``core.worker_bridge.run_off_thread``; its landing is a queued signal, on the window's
    thread, and is where :func:`_land` re-projects the well and repaints. Each call takes the next request number for the
    well, and a landing under a number that is no longer the well's newest is dropped: the newer request builds its plan
    from the file as it then stands, so two saves made in quick succession cost one refresh, and it shows both. A landing
    after the dataset changed or the window closed does nothing. With no Qt application there is no window's thread to
    keep free, and the same steps run inline.
    """
    from PySide6.QtCore import QCoreApplication

    from core.worker_bridge import run_off_thread

    st = _state(ctx)
    if st is None or QCoreApplication.instance() is None:
        _mask_projector.prepare(ctx, well)
        _land(ctx, well)
        return
    st.mask_request += 1
    request = st.mask_request
    st.mask_latest[well] = request
    holder: list = []

    def finish() -> None:
        if holder and holder[0] in st.mask_bridges:
            st.mask_bridges.remove(holder[0])
        if st.mask_latest.get(well) == request:
            del st.mask_latest[well]
            _land(ctx, well)

    def failed(message: str) -> None:
        # the plan could not be built, so the re-projection will try it where it runs, and a page is told what that finds
        log.error("Tracking: the edits of %s could not be re-measured: %s", well, message)
        finish()

    bridge = run_off_thread(lambda: _mask_projector.prepare(ctx, well), on_done=lambda _plan: finish(), on_failed=failed)
    holder.append(bridge)
    st.mask_bridges.append(bridge)


def mask_landing_pending(ctx, well: str | None) -> bool:
    """Whether a saved or withdrawn mask edit of *well* is still being re-measured (:func:`_reach_every_page`): until it
    lands, the held frame of *well* carries the values projected from the edits as they stood before the save, so a value
    read from it now could be one the save withdrew (the cell inspector waits for the landing, row U30)."""
    st = _state(ctx)
    return well is not None and st is not None and well in st.mask_latest


def _land(ctx, well: str) -> None:
    """The window's thread, after the plan of *well* is built: re-project the well, then repaint what shows it.

    Order: the held frame is read again with the plan (so every page's values are the new ones), the Tracking page
    collects again from that frame, and only then are the plots, the image pages' status text and the Cell Browser's count
    drawn, so none reads the frame before it is replaced. A step that fails is logged and the rest still run.
    """
    from core.safe import swallow

    window = ctx.window
    if window is not None and not shiboken6.isValid(window):
        return
    with swallow(f"re-projecting the mask edits of {well}", level=logging.WARNING):
        _mask_projector.refresh_well(ctx, well, keep_plan=True)
    editor = ctx.widgets.get_or_none("_tr_editor")             # its inspector may be holding a withdrawn edit's cells back for this landing
    if editor is not None and shiboken6.isValid(editor):
        with swallow(f"saying what the editor's mask edits of {well} reshaped", level=logging.WARNING):
            editor.tools().landed(well)
        if getattr(editor, "well", None) == well:
            with swallow(f"refreshing the editor's inspector after the mask edits of {well}", level=logging.WARNING):
                editor.inspectionChanged.emit()
    with swallow(f"refreshing the Tracking page after the mask edits of {well}", level=logging.WARNING):
        tr_refresh_well(ctx, well)
    if window is None:
        return
    from review.core.plot_orchestrator import redraw_every_scope

    with swallow(f"redrawing the plots after the mask edits of {well}", level=logging.WARNING):
        redraw_every_scope(ctx)
    with swallow(f"refreshing Segmentation's status after the mask edits of {well}", level=logging.WARNING):
        ctx.features.call("review_image.refresh", ctx)
    with swallow(f"refreshing the Cell Browser's count after the mask edits of {well}", level=logging.WARNING):
        ctx.features.call("cell_browser.refresh_count", ctx)
    with swallow(f"redrawing the Cell Browser's thumbnails after the mask edits of {well}", level=logging.WARNING):
        ctx.features.call("cell_browser.redraw_outlines", ctx, well)
    with swallow(f"redrawing the Image Table after the mask edits of {well}", level=logging.WARNING):
        ctx.features.call("image_table.refresh_outlines", ctx, well)


def apply_track_ops(ctx, well: str, ops: list[dict]) -> EditReport:
    """Save the operations that apply to *well*, and refresh everything that shows its tracks.

    The only writer of corrections besides :func:`withdraw_track_ops`. An operation that :func:`preview_track_ops`
    does not report as applied (declined, stale or unknown) is never saved. ``source`` and ``batch`` are the caller's;
    a missing ``id`` and ``written_at`` are filled in on writing. Returns the report of the store's rebuilt entry, in
    which a caller that gave its operations ids finds them in ``applied``; when nothing was saved it is the entry as
    it was.

    Raises, and then writes and refreshes nothing: ``EditsFormatTooNew`` (a file a newer All-Well wrote),
    ``EditsUnreadable`` (a file that is not the JSON this module writes), ``OSError`` (the folder cannot be written,
    ``WritesSuspended`` included) and ``ValueError`` (a duplicate id carrying different content; an operation the writer
    refuses is declined by the preview first). A caller that shows the result catches all four.
    """
    ops = list(ops)
    applied = set(preview_track_ops(ctx, well, ops).applied)
    keep = [op for i, op in enumerate(ops) if _own_id(op, i) in applied]
    if keep:
        append_ops(_out_dir(ctx), well, keep)
        _refresh_after_write(ctx, well)
    return _report_of(ctx, well)


def withdraw_track_ops(ctx, well: str, ids: Iterable[str]) -> EditReport:
    """Remove the operations with these ids from *well*'s corrections and refresh as :func:`apply_track_ops` does.

    When no operation was removed nothing is refreshed. Returns the report of the store's entry as it is now. Raises
    ``EditsFormatTooNew``, ``EditsUnreadable`` or ``OSError`` as :func:`apply_track_ops` does, and then removes nothing.
    """
    if remove_ops(_out_dir(ctx), well, ids):
        _refresh_after_write(ctx, well)
    return _report_of(ctx, well)


# --- The one write path of segmentation corrections (row U7) ----------------------------------------------------------


def _checksum_reader(sums: dict | None):
    """``(fov, timepoint) -> checksum`` over the archive's checksums, or ``None`` for everything without the archive.

    A field is looked up as written and then by its normalised spelling (``1`` and ``001`` are one field), as the
    track operations' cells are.
    """
    if sums is None:
        return lambda _fov, _timepoint: None
    from domain.image_identity import normalize_fov

    by_normal = {(normalize_fov(fov), timepoint): text for (fov, timepoint), text in sums.items()}

    def read(fov: str, timepoint: str) -> str | None:
        text = sums.get((fov, timepoint))
        return text if text is not None else by_normal.get((normalize_fov(fov), timepoint))

    return read


def frame_stamp(ctx, well: str, fov: str, timepoint: str) -> dict[str, str]:
    """The ``frames`` of a mask operation made on this field-frame: ``{timepoint: checksum}``, as the archive holds it.

    ``{}`` when the archive is not on this machine or cannot be read (a stamp the preview cannot judge staleness
    against). An editor builds every operation's ``frames`` here.
    """
    sums, _problem = _checksums(ctx, well, track_join.load_for(ctx, well))
    text = _checksum_reader(sums)(fov, timepoint)
    return {} if text is None else {timepoint: text}


def frame_mask(ctx, well: str, fov: str, timepoint: str, *, cache: dict | None = None) -> np.ndarray | None:
    """The label image of one field-frame as the editor draws it and a preview judges against; ``None`` when the
    pipeline's label image is not on this machine.

    It is the frame's effective label image, the original with the saved mask corrections applied, read through the
    one effective-mask function the viewer and the store use (:mod:`._frame_masks`). *cache* is the image-loading dict
    (:func:`review.data.frame_load.load_mask_array`'s); with none, a fresh one is used and the scan of the well repeats.
    """
    cache = {} if cache is None else cache
    return _frame_masks.frame_mask(ctx, cache, well, fov, timepoint)


def preview_mask_ops(ctx, well: str, ops: list[dict], *, cache: dict | None = None) -> MaskEditReport:
    """What applying *ops* to *well* would do, touching no file and no widget.

    Each operation is judged against its field-frame as it stands now (:func:`frame_mask`: the saved operations of the
    frame are already in it, so a second operation is judged after the first), by
    :func:`review.features.tracking.mask_preview_compute.preview`. An operation the save would refuse
    (``review.persistence.mask_edits.op_problem``) is reported ``not_applicable`` with that reason, a frame whose label
    image is not on this machine declines its operations, and an archive that cannot be read declines everything with
    its sentence as the reason. *cache* is as for :func:`frame_mask`.
    """
    ops = list(ops)
    tracks = track_join.load_for(ctx, well)
    sums, problem = _checksums(ctx, well, tracks) if ops else (None, None)
    if problem is not None:
        return MaskEditReport(
            (), tuple((mask_preview_compute.own_id(op, i), problem) for i, op in enumerate(ops)), (), (), (), (),
            frozenset(), frozenset(), frozenset())
    cache = {} if cache is None else cache
    read = _checksum_reader(sums)
    planes: dict[tuple[str, str], tuple[int, ...]] = {}
    volume = is_volume(ctx)

    def mask_of(fov: str, timepoint: str) -> np.ndarray | None:
        if not volume:
            return _frame_masks.frame_mask(ctx, cache, well, fov, timepoint)
        found = _frame_masks.edited_stack(ctx, cache, well, fov, timepoint)      # the whole stack and each page's plane
        if found is None:
            return None
        planes[(fov, timepoint)] = found[1]
        return found[0]

    return mask_preview_compute.preview(ops, mask_of, read, mask_file.op_problem,
                                        lambda fov, timepoint: planes.get((fov, timepoint)))


def apply_mask_ops(ctx, well: str, ops: list[dict], *, cache: dict | None = None) -> MaskEditReport:
    """Save the mask operations that apply to *well*, and refresh everything that shows it.

    The only writer of ``<WELL>_mask_corrections.json`` besides :func:`withdraw_mask_ops`. An operation that
    :func:`preview_mask_ops` does not report as applied (declined, stale or unknown) is never saved. ``source`` and
    ``batch`` are the caller's; a missing ``id`` and ``written_at`` are filled in on writing. Returns the preview's
    report, in which ``applied`` names what was saved (an operation given no id is named ``"#<index>"``) and the
    other lists what was refused and why; nothing is written when ``applied`` is empty.

    Raises, and then writes and refreshes nothing, ``EditsFormatTooNew``, ``EditsUnreadable``, ``OSError`` (the folder
    cannot be written, ``WritesSuspended`` included) and ``ValueError`` (a duplicate id carrying different content); a
    caller that shows the result catches all four, as for :func:`apply_track_ops`.
    """
    ops = list(ops)
    report = preview_mask_ops(ctx, well, ops, cache=cache)
    applied = set(report.applied)
    keep = [op for i, op in enumerate(ops) if mask_preview_compute.own_id(op, i) in applied]
    if keep:
        mask_file.append_ops(_out_dir(ctx), well, keep)
        _refresh_after_mask_write(ctx, well)
    return report


def withdraw_mask_ops(ctx, well: str, ids: Iterable[str]) -> int:
    """Remove the mask operations with these ids from *well*'s file, refresh as :func:`apply_mask_ops` does, and return
    how many were removed (an id not in the file is ignored; nothing is refreshed when none was). Raises
    ``EditsFormatTooNew``, ``EditsUnreadable`` or ``OSError``, and then removes nothing."""
    removed = mask_file.remove_ops(_out_dir(ctx), well, ids)
    if removed:
        _refresh_after_mask_write(ctx, well)
    return removed
