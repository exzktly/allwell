"""Home's behaviour: paint the page from the record, and act on what it says.

Every function takes ``ctx`` first and reads only typed state — the page holds
no numbers of its own. Repainting is idempotent and cheap because everything it
draws is already in memory: the completeness record was written by the run and
loaded with the sidecar.
"""

from __future__ import annotations

import logging

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from ui import theme
from review.core.analyze_handoff import dataset_root, open_in_analyze
from review.core.lazy import lazy
from review.core.record_sync import resync_run_check
from core.safe import swallow
from ui import text_roles
from review.core.selection_controller import (
    groups_centre_refresh, update_active_group_label,
)

from . import collect as hc
from review.data.focus_gate import wells_needing_review
from .plate_panel import (
    FLAGGED_FIELD_GLYPH, legend_marker_style, paint_field_quality, paint_plate,
    well_tooltip,
)
# The Sample Map tab's layer: which one is showing, and the entry rules for it.
# Module scope, because nothing under ``home/sample_map`` imports this module
# back — there is no cycle here to work around, and the deferred-feature-import
# budget is a ratchet rather than a place to put convenience.
from .sample_map.controller import current_layer, on_tab_entered
from ._phone import apply as apply_phone_form
from ._phone import grid_columns
from .tab_view import (
    build_recent_tile, build_saved_plot_tile, definition_subtabs,
    format_value, legend_label, legend_swatch_style,
)
from ui import buttons
from .import_view import IMPORT_KEY

# Cell Gating's controller is reached for two refreshes the sub-tab handler and
# the selection hook drive. Its tab body, and the other four, are built through
# the feature registry instead — see ``build_home_subtab``.
_cell_gating_sync_scatter_gates = lazy(
    "review.features.home.cell_gating.controller",
    "cell_gating_sync_scatter_gates")
_cell_gating_load_cell_areas = lazy(
    "review.features.home.cell_gating.controller",
    "cell_gating_load_cell_areas")
# Saved Plots is removable and lives on another page, so Home reaches its
# "open this plot" entry point through a proxy — resolved on first click, and
# only in a build that ships the feature.
_focus_saved_plot = lazy("review.features.saved_plots.controller",
                         "focus_saved_plot")

_logger = logging.getLogger("review")

#: The masthead's actions, in the order they appear. Each is handled by
#: :func:`run_home_action`, which is also what the next-step row calls — one
#: place decides what an action means.
#:
#: Deliberately almost empty. Reveal-folder and open-dataset are carried by the
#: shell's own action cluster a few pixels above this page, and Analyze and
#: Datasets are two of the three mode segments in the title bar, permanently on
#: screen. Repeating a control that is already visible does not make it easier
#: to find; it makes two of them to keep working, and teaches that this page is
#: where you go to leave it. Reload stays because nothing else offers it and the
#: page reports a record that another process can replace underneath it.
HOME_ACTIONS = (
    ("reload", "Reload"),
)

#: Index of each pane in the shell's central stack, mirroring
#: ``tab_controller.PANE_MODES``. Read from there rather than restated so a
#: fourth pane cannot leave this mapping behind.
_PANE_INDEX = {"analyze": 1, "datasets": 2}

#: A receipt value's tone for the severity its row carries (``text_roles`` tones: amber, red).
_RECEIPT_TONE = {"warn": text_roles.ATTENTION, "warning": text_roles.ATTENTION,
                 "danger": text_roles.FAILURE, "error": text_roles.FAILURE}

_SEVERITY_COLORS = {
    "ok": theme.Colors.success,
    "info": theme.Colors.text_secondary,
    "accent": theme.Colors.accent,
    "warn": theme.Colors.warn,
    "danger": theme.Colors.danger,
    "warning": theme.Colors.warn,
    "error": theme.Colors.danger,
}


def _widget(ctx, name):
    return ctx.widgets.get_or_none(name)


def _clear(host: QWidget) -> None:
    layout = host.layout()
    if layout is None:
        return
    while layout.count():
        item = layout.takeAt(0)
        child = item.widget()
        if child is not None:
            child.setParent(None)


# ── the sub-tab notebook ────────────────────────────────────────────────────

def _subtabs(ctx):
    return ctx.runtime.home.subtabs


def current_subtab(ctx) -> str:
    """The label of the Home tab now showing, or ``""`` before the page builds."""
    sub = _subtabs(ctx)
    if sub is None or sub.count() == 0:
        return ""
    try:
        return str(sub.tabText(sub.currentIndex()))
    except RuntimeError:
        return ""


def build_home_subtab(ctx, idx: int) -> None:
    """Build the body of the sub-tab at *idx*, once.

    Idempotent: the per-name ``ctx.runtime.home.built`` map guards a second
    call, so the drain and a user's click cannot both construct the same body.
    A builder that raises leaves its tab empty and the rest of the page intact
    — the alternative is a landing page that fails to open because one editor
    could not build.
    """
    sub = _subtabs(ctx)
    if sub is None or idx < 0 or idx >= sub.count():
        return
    name = sub.tabText(idx)
    built = ctx.runtime.home.built
    if built is None:
        built = ctx.runtime.home.built = {}
    if name == "Overview" or built.get(name):
        return
    desc = ctx.features.get(name)
    if desc is None or desc.build is None:
        return
    try:
        desc.build(ctx, sub.widget(idx))
        built[name] = True
    except Exception:
        _logger.exception("Home: build sub-tab %r failed", name)


def drain_home_subtabs(ctx) -> None:
    """Build the definition tabs one per event-loop tick, after Overview.

    Home is the page the app opens on and is built eagerly, so its bodies
    cannot all be constructed inline. They are not built lazily on first click
    either: these editors' widgets are read after a load by persistence
    hydration and by other tabs, without the user having opened them, and that
    was true when they were drained as a page of their own. Draining preserves
    that while keeping startup off the hook.
    """
    sub = _subtabs(ctx)
    if sub is None:
        return

    def _step(idx: int = 0) -> None:
        if _subtabs(ctx) is not sub:
            return          # the page was rebuilt under us; that build drains itself
        try:
            count = sub.count()
        except RuntimeError:
            return          # the window went away mid-drain
        if idx >= count:
            return
        build_home_subtab(ctx, idx)
        QTimer.singleShot(0, lambda: _step(idx + 1))

    QTimer.singleShot(0, _step)


def sync_home_sidebar(ctx) -> None:
    """Put the page's own chrome in the state the current tab warrants.

    **Home has no rail body**, which is what :func:`activate_home` has always
    said and what the rail's sample frame used to contradict. That frame is
    gone — Home declares no ``rail_sections``, so the tab switch shows none. It
    carried
    ``_rep_map_plate``, and two descriptor fields grew to manage it:
    ``reads_well_selection``, which greyed it on a tab that asked nothing of it,
    and ``owns_plate``, which hid it on a tab drawing a plate of its own —
    because two plates on one screen said different things, the rail's coloured
    by group membership and the tab's by variable value, which is the hazard
    ``groups/panel_view`` guards its commit against.

    Both are gone, and so is the plate. It edited a group's membership and never
    wrote ``ctx.state.selection.selected_wells`` — measured, not assumed — so the
    two tabs it was described as feeding, Cell Gating's CDFs and Add Prefix's
    fallback, were reading a selection it could not set. It is the Groups layer's
    plate on the Sample Map tab now, one of three that take turns in one slot,
    and that tab publishes its selection so those two finally read the plate the
    user is looking at. With nothing in the rail frame there is no state to
    manage: it stays hidden, and the fields that decided between three states
    have no reader.

    All that is left here is the **Import** button, which brings in the
    *groups* a JSON file holds (``selection_controller.import_selections_from_json``)
    — so it names nothing on Overview, and nothing on the Variables layer
    either. The Sample Map tab reaches this through
    ``ctx.runtime.home.sync_sidebar`` rather than importing it: this module
    imports that one, so the call has to travel by attribute lookup, which is
    the indirection ``plot_members`` already uses for the bar tab's drag order.
    """
    name = current_subtab(ctx)
    btn = ctx.widgets.get_or_none(IMPORT_KEY)
    if btn is not None:
        # Import brings in replicate groups and nothing else: a file's well
        # labels, notes and plot groups are not read
        # (``imported_selection_items`` returns only its selections). Groups
        # are not the thing a user on a page of variables would expect a button
        # called Import to take, so the rule is per **layer**: hidden on the
        # Variables layer of Sample Map, shown on its other layers.
        btn.setVisible(name in definition_subtabs(ctx)
                       and current_layer(ctx) != "Variables")


def current_help_subject(ctx) -> str:
    """What the help drawer should scroll to for the tab Home is showing.

    The sub-tab's own name, except on **Sample Map**, where the three ways of
    annotating a well are layers with a heading each — so the drawer lands on
    the one the user is looking at rather than at the top of the section.

    Answered here rather than in ``allwell`` so the shell makes **one** deferred
    feature import instead of two. That budget is a ratchet, and a page's own
    "which of me is showing" question belongs to the page.
    """
    name = current_subtab(ctx) or ""
    if name != "Sample Map":
        return name
    return current_layer(ctx) or name


def pay_cell_gating_if_shown(ctx) -> None:
    """Read Cell Gating's curves now, if a load left them owed and the tab is in front.

    A dataset load rebuilds the Cell Gating controls but reads no cells for its
    CDFs and optimizer lists — a first-frame read of every well, for figures only
    this tab draws. The reading is done here, the first time the tab is shown
    after the load (and is a no-op when nothing is owed). While a gating pass
    is still writing the frames it would read, the reading stays owed and the
    pass's end calls this again (the ``home.pay_cell_gating_if_shown`` service).
    """
    if current_subtab(ctx) == "Cell Gating":
        ctx.features.call("cell_gating.read_owed_cell_areas", ctx)


def on_home_subtab_changed(ctx, idx: int) -> None:
    """Build the now-current tab if the drain has not reached it, then refresh."""
    build_home_subtab(ctx, idx)
    name = current_subtab(ctx)
    if name == "Cell Gating":
        # Pick up any gates drawn on the Scatter tab since the last visit.
        _cell_gating_sync_scatter_gates(ctx)
        pay_cell_gating_if_shown(ctx)
    elif name == "Pipeline Info":
        cb = ctx.runtime.pipeline_info.refresh
        if callable(cb):
            cb()            # re-read in case the dataset changed
    elif name == "QC Triage":
        cb = ctx.runtime.triage.refresh
        if callable(cb):
            cb()            # the records may have changed since the last visit
    elif name == "Sample Map":
        # The three annotation editors are layers of this tab, so the entry
        # rules are the layer's rather than the sub-tab's. This branch used to
        # read ``"Replicates"``, which the registry stopped being able to produce
        # when they merged — so entering the tab quietly stopped deselecting the
        # active group, and the first drag on the plate rewrote whichever group
        # was left over from the last visit.
        on_tab_entered(ctx)
        if ctx.widgets.has("_rep_active_group_lbl"):
            update_active_group_label(ctx)
    sync_home_sidebar(ctx)


# ── page lifecycle ──────────────────────────────────────────────────────────

def activate_home(ctx) -> None:
    """Fired when the page is shown.

    Home is the one page that shows **no rail frame**. Every other feature's
    activation hook re-shows one of the sidebar's per-page frames, which
    ``on_tab_change`` has just hidden; Home does not, because its own plate is
    on the page and the rail's picker would be a second one on screen.

    That used to leave the rail's nav as the only growable item in its column,
    so its links spread over the full height. The column now carries a trailing
    spacer and ``RailNav`` refuses to exceed its size hint, so a page with no
    rail body is a supported state rather than one that happens to work.
    """
    hide_rail_body(ctx)
    resync_run_check(ctx)
    refresh_home(ctx)
    sync_home_sidebar(ctx)
    pay_cell_gating_if_shown(ctx)
    if current_subtab(ctx) in definition_subtabs(ctx):
        groups_centre_refresh(ctx)
        _cell_gating_sync_scatter_gates(ctx)


def hide_rail_body(ctx) -> None:
    """Put the rail into the state Home wants: navigation, and nothing else.

    ``on_tab_change`` has already hidden every frame by the time
    :func:`activate_home` runs, so this is redundant there — and it is not
    redundant at startup, which is the case it exists for. The landing page is
    selected before the change handler is connected
    (``core/centre_view.build_centre``), so the handler never fires for it and
    the rail keeps whatever it was built showing. Without this, Home had two
    appearances: the plate picker on launch, none after visiting another page
    and coming back.
    """
    frame = ctx.widgets.get_or_none("_sidebar_main_frame")
    if frame is not None:
        frame.setVisible(False)


def on_home_dataset_loaded(ctx) -> None:
    """Fired after a dataset loads, once the sidecar is in state.

    The notes editor is re-read here rather than only at build time: the
    hydrator writes the slice before any widget exists, and Home may have been
    built for a previous dataset.
    """
    edit = _widget(ctx, "_home_notes_edit")
    if edit is not None:
        text = ctx.state.selection.notes_text or ""
        if edit.toPlainText() != text:
            blocked = edit.blockSignals(True)
            try:
                edit.setPlainText(text)
            finally:
                edit.blockSignals(blocked)
    # A new dataset's notes are whatever it carries, not an unsaved edit — the
    # status line has to start over with them or the previous dataset's "Saved."
    # reads as a statement about this one.
    from .tab_view import NOTES_IDLE
    status = _widget(ctx, "_home_notes_status")
    if status is not None:
        status.setText(NOTES_IDLE)
    # During a load the page is repainted by the load's own tab refresh, at its
    # end (``load_controller`` re-runs the current tab's activation, and a load
    # lands on Home). Painting it here as well scanned every well for the
    # quality markers twice per open, and with a gating pass started in between,
    # the first scan was thrown away. Outside a load (a hook fired on its own),
    # it is painted here as before.
    from review.domain.fold_change_scopes import plots_held
    if not plots_held(ctx):
        refresh_home(ctx)


def on_home_selection_changed(ctx) -> None:
    """Keep Home's plate showing the app-wide selection, and Cell Gating fed.

    Cell Gating is a tab on this page, and its CDF is drawn from the selected
    wells' cell areas — so a selection change reloads them, exactly as it did
    when Cell Gating lived on a page of its own.

    Only while that tab is the one showing. The reload is a per-well ``get_rows``
    plus a Python-level pass over every cell, per channel; on the page the app
    opens on, where clicking wells is the primary interaction and nothing draws a
    CDF, paying it on every click is the same cost the ``_is_tab_visible`` guard
    exists to keep off the plot tabs.
    """
    if (current_subtab(ctx) == "Cell Gating"
            and ctx.runtime.cell_gating.fluor_gate_edits is not None):
        _cell_gating_load_cell_areas(ctx)
    plate = _widget(ctx, "_home_plate")
    if plate is None:
        return
    wells = sorted(ctx.state.selection.selected_wells or ())
    if sorted(plate.selectedWellIds() or ()) != wells:
        blocked = plate.blockSignals(True)
        try:
            plate.setSelectedWellIds(wells)
        finally:
            plate.blockSignals(blocked)


def on_home_plate_selection(ctx, wells) -> None:
    """A click on Home's plate is an app-wide well selection.

    Selecting rather than navigating: a click that teleported the reader off the
    summary page would make multi-select impossible and an exploratory click
    expensive. The next-step row is where navigation lives.
    """
    slice_ = ctx.state.feature_slice("home")
    if slice_ is not None:
        slice_.last_plate_selection = set(wells or ())
    from review.core.selection_controller import set_selected_wells
    with swallow("home plate selection"):
        set_selected_wells(ctx, set(wells or ()))


def refresh_home(ctx) -> None:
    """Repaint every block from the record. Safe before the page is built."""
    if _widget(ctx, "_home_title") is None:
        return
    _paint_masthead(ctx)
    _paint_next_step(ctx)
    _paint_plate(ctx)
    _paint_tiles(ctx)
    _paint_rows(ctx, "_home_health", hc.health_rows(ctx), kind="health",
                on_anchor=lambda well, tp: _open_anchor(ctx, well, tp))
    _paint_rows(ctx, "_home_receipt", hc.run_parameters(ctx), kind="receipt")
    _paint_rows(ctx, "_home_work", hc.your_work(ctx), kind="work")
    _paint_saved_plots(ctx)
    _paint_recents(ctx)
    paint_recents_placeholder(ctx)
    # The triage table reads the same record, so it is repainted with the rest
    # of the page — after a load, a resync of ``run_check`` or a reset.
    triage_refresh = ctx.runtime.triage.refresh
    if callable(triage_refresh):
        triage_refresh()
    # Last, so the phone pass measures the page as it now stands.
    apply_phone_form(ctx, repaint=False)
    slice_ = ctx.state.feature_slice("home")
    if slice_ is not None:
        slice_.last_rendered_for = str(
            getattr(ctx.state.dataset, "data_dir", "") or "")


def _paint_masthead(ctx) -> None:
    ident = hc.identity(ctx)
    _widget(ctx, "_home_title").setText(ident["name"] or "No dataset open")
    _widget(ctx, "_home_path").setText(ident["path"])
    schema = ident["schema"]
    _widget(ctx, "_home_schema").setText(
        f"{schema}   ·   separator \"{ident['separator']}\"" if schema
        else "no filename schema recorded")

    bits = []
    if ident["finished_at"]:
        # A record written by the Datasets Validate tool describes the folder
        # at the moment it was scanned, which can be long after the run — the
        # wording has to say so or the two become indistinguishable.
        bits.append(
            f"checked {ident['finished_at']}"
            if ident["source"] == "validate"
            else f"run finished {ident['finished_at']}")
    else:
        bits.append("no completeness record")
    if ident["host"]:
        bits.append(ident["host"])
    if ident["suspended"]:
        bits.append("run was suspended")
    _widget(ctx, "_home_run_meta").setText("   ·   ".join(bits))


#: The notice's severity for each of ``collect.next_step``'s: amber only for what the reader should look at, red
#: only for what went wrong, and the rest — no dataset, a nudge, nothing to do — information (design language §2.6).
_NOTICE_SEVERITY = {"warn": "attention", "danger": "failure"}


def _paint_next_step(ctx) -> None:
    step = hc.next_step(ctx)
    notice = _widget(ctx, "_home_next_step")
    notice.setSeverity(_NOTICE_SEVERITY.get(step["severity"], "information"))
    lead, text = step["lead"], step["text"]
    notice.setMessage(lead, text[len(lead):].strip() if text.startswith(lead) else text)
    notice.action_button().setText(step["label"])


def _plate_has_focus(ctx) -> bool:
    """Whether the dataset carries what the quality markers are scored from.

    The per-field quality block the run recorded, or the per-cell focus column
    (read from the wells' summaries, so nothing is read from disk to ask).
    """
    from pipeline.field_quality import FIELD_QUALITY_BLOCK
    from pipeline.field_quality_record import FOCUS_COLUMN

    if (ctx.state.dataset.pipeline_info or {}).get(FIELD_QUALITY_BLOCK):
        return True
    summaries = getattr(ctx.state.dataset, "summaries", None) or {}
    return any(FOCUS_COLUMN in summary.columns for summary in summaries.values())


def _paint_plate(ctx) -> None:
    plate = _widget(ctx, "_home_plate")
    if plate is None:
        return
    cells = hc.plate_cells(ctx)
    record_wells = (ctx.state.dataset.pipeline_info or {}).get("run_check") or {}
    record_wells = record_wells.get("wells") or {}
    ended_early = hc.run_ended_early(ctx)
    if cells:
        plate.setEnabledWells(sorted(cells))
    paint_plate(plate, cells, hc.plate_fractions(ctx))
    # Image quality, on the marker channel rather than as a ninth colour —
    # see ``plate_panel.FLAGGED_FIELD_GLYPH`` for why the colour vocabulary is
    # closed, and why field quality would not belong in it even if it were
    # not. The same mapping feeds the tooltip, so a glyph cannot appear
    # without the sentence that explains it.
    #
    # The composite, not the field verdict alone: a well whose fields all look
    # ordinary while a third of its cells are soft is exactly the well this
    # marker exists for, and no whole-field verdict can see it. See
    # ``review.domain.well_composite`` for the three reasons and where each
    # of their bounds comes from.
    # Held while the gating pass a load started runs (``core/plot_hold.py``):
    # the markers count *included* cells, the pass is changing which cells are
    # included one well at a time, and every well it gates invalidates what a
    # scan read before it. So the scan waits for the pass, whose end repaints
    # this page, and the legend says the markers are pending rather than
    # showing a plate with none — which would read as "no well needs a look".
    from review.core import plot_hold
    gating_pending = (plot_hold.held_for(ctx) == plot_hold.HOLD_GATING
                      and _plate_has_focus(ctx))
    quality = {} if gating_pending else wells_needing_review(ctx)
    paint_field_quality(plate, quality)
    plate.setWellTooltipProvider(
        lambda well: well_tooltip(well, cells, record_wells, quality, ended_early=ended_early))

    host = _widget(ctx, "_home_legend")
    _clear(host)
    layout = host.layout()
    for index, (state, _label, count) in enumerate(hc.plate_legend(ctx)):
        swatch = QLabel("", host)
        swatch.setFixedSize(theme.Spacing.md, theme.Spacing.md)
        swatch.setStyleSheet(legend_swatch_style(state))
        layout.addWidget(swatch, index, 0)
        layout.addWidget(QLabel(legend_label(state, ended_early=ended_early), host), index, 1)
        value = QLabel(str(count), host)
        if not count:
            text_roles.set_role(value, text_roles.HELP)
        layout.addWidget(value, index, 2)
    # The marker gets a legend row of its own, and only when the plate carries
    # one. The plate's own invariant is that no well can be left without a row
    # to explain it; a glyph nobody can look up breaks that just as surely as
    # two states sharing a colour would. It is listed last and with the glyph
    # in place of a swatch, because it is a different channel rather than a
    # ninth colour — see ``plate_panel.FLAGGED_FIELD_GLYPH``.
    if quality:
        # A blank row first. The column above partitions the plate — its
        # counts sum to the wells, because the states are mutually exclusive —
        # and this one is an overlay whose well is already counted somewhere
        # above it. Appended flush it reads as state 9 of 9 and a reader
        # totalling the column gets more wells than the plate holds; separated,
        # it reads as the annotation layer it is.
        spacer = QLabel("", host)
        spacer.setFixedHeight(theme.Spacing.xs)
        layout.addWidget(spacer, len(hc.plate_legend(ctx)), 0)
        row = len(hc.plate_legend(ctx)) + 1
        mark = QLabel(FLAGGED_FIELD_GLYPH, host)
        mark.setFixedSize(theme.Spacing.md, theme.Spacing.md)
        mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        mark.setStyleSheet(legend_marker_style())
        layout.addWidget(mark, row, 0)
        # "Wells", because the count IS a well count and the column above it
        # partitions the plate by state. Labelling it "Field" put a field
        # noun on a well number in a column that otherwise sums to the plate —
        # and on a real plate the two surfaces would then print different
        # numbers for what the reader takes to be one quantity.
        #
        # And no longer "with a flagged field", which the render caught: the
        # glyph is driven by a composite now, and one of its three reasons is
        # a share of *cells* whose own outlines read soft — a well marked for
        # that has no flagged field at all, so the old row named a cause that
        # is not there. "Needing a look" is the one thing true of every well
        # under the mark; what is actually wrong with each is in its tooltip,
        # which is the surface that can afford to say three different things.
        layout.addWidget(
            QLabel("Wells needing a look", host), row, 1)
        layout.addWidget(QLabel(str(len(quality)), host), row, 2)
    elif gating_pending:
        # The markers are owed, not absent: say so where they would be counted.
        pending = QLabel("Wells needing a look — counted once cell gating finishes", host)
        pending.setProperty("textRole", "help")
        layout.addWidget(pending, len(hc.plate_legend(ctx)) + 1, 0, 1, 3)

    totals = ((ctx.state.dataset.pipeline_info or {}).get("run_check") or {}
              ).get("totals") or {}
    if totals.get("intent"):
        covered = int(totals.get("covered_any") or 0)
        intent = int(totals.get("intent") or 0)
        _widget(ctx, "_home_plate_summary").setText(
            f"{covered:,} of {intent:,} field groups covered")
    else:
        _widget(ctx, "_home_plate_summary").setText(hc.record_reason(ctx))


def _paint_tiles(ctx) -> None:
    host = _widget(ctx, "_home_tiles")
    _clear(host)
    layout = host.layout()
    tiles = hc.stat_tiles(ctx)
    chips = hc.channel_chips(ctx)
    cells = [_tile_widget(host, tile) for tile in tiles]
    if chips:
        cells.append(_channel_widget(host, chips))
    # One row at the desk, one column on a phone (``_phone``).
    columns = max(1, grid_columns(len(cells)))
    for index, cell in enumerate(cells):
        layout.addWidget(cell, index // columns, index % columns)


def repaint_grids(ctx) -> None:
    """Redraw the two grids whose column count follows phone layout."""
    if _widget(ctx, "_home_title") is None:
        return
    _paint_tiles(ctx)
    _paint_saved_plots(ctx)


def _tile_widget(parent: QWidget, tile) -> QWidget:
    card = QWidget(parent)
    card.setObjectName("HomeTile")
    column = QVBoxLayout(card)
    column.setContentsMargins(theme.Spacing.md, theme.Spacing.sm,
                              theme.Spacing.md, theme.Spacing.sm)
    column.setSpacing(theme.Spacing.xs)
    column.addWidget(text_roles.field_label(tile.label, card))
    value = QLabel(format_value(tile.value), card)
    if tile.available:
        text_roles.set_role(value, text_roles.PAGE_TITLE)
    else:
        text_roles.show_not_recorded(value)
        value.setToolTip(tile.value.reason)
    column.addWidget(value)
    sub = QLabel(tile.sub, card)
    sub.setProperty("textRole", "help")
    sub.setWordWrap(True)
    column.addWidget(sub)
    return card


def _channel_widget(parent: QWidget, chips) -> QWidget:
    card = QWidget(parent)
    card.setObjectName("HomeTile")
    column = QVBoxLayout(card)
    column.setContentsMargins(theme.Spacing.md, theme.Spacing.sm,
                              theme.Spacing.md, theme.Spacing.sm)
    column.setSpacing(theme.Spacing.xs)
    column.addWidget(text_roles.field_label("Channels", card))
    row = QHBoxLayout()
    row.setSpacing(theme.Spacing.xs)
    for chip in chips:
        text = chip["token"]
        if chip["role"]:
            text += f" · {chip['role']}"
        widget = QLabel(text, card)
        widget.setObjectName("HomeChipSeg" if chip["segmentation"] else "HomeChip")
        if chip["segmentation"]:
            widget.setToolTip("segmentation channel — nuclei are found here")
        row.addWidget(widget)
    row.addStretch(1)
    column.addLayout(row)
    return card


#: How many thumbnails fit on one row of the strip. Fixed rather than computed
#: from the card's width so the grid does not reflow while the page is being
#: painted, which is when its width is still zero.
_THUMBS_PER_ROW = 6


#: Rows on the Overview card. More than the placeholder shows, because here the
#: user is already in a dataset and browsing sideways rather than picking one to
#: start on — but still short of the store's cap, so the card cannot grow into
#: the page's dominant block.
RECENTS_ON_CARD = 8


def _paint_recents(ctx) -> None:
    """Fill the recent-datasets card, or hide it when there is no history yet.

    Hidden rather than shown empty: "you have opened no datasets" is a sentence
    only ever read by someone who has, at that moment, a dataset open — which
    makes it a contradiction on the page it appears on. The first launch's
    version of this list lives on the placeholder instead, where it is true.

    The dataset currently open is dropped from the rows. It is the subject of
    every other block on this page, and offering to open it again is offering to
    do nothing.
    """
    card = _widget(ctx, "_home_recents_card")
    host = _widget(ctx, "_home_recents")
    note = _widget(ctx, "_home_recents_note")
    if card is None or host is None or note is None:
        return
    rows = recent_rows(ctx, RECENTS_ON_CARD,
                       exclude=getattr(ctx.state.dataset, "data_dir", None))
    # Cleared before the early return, not after it: a card hidden while still
    # holding the last dataset's rows shows them again the moment anything
    # re-shows it, and the state that gets here is a *transition* (the history
    # emptied, or every row filtered out) rather than the static
    # feature-presence check the saved-plots card early-outs on.
    _clear(host)
    card.setVisible(bool(rows))
    if not rows:
        return
    unreachable = sum(1 for row in rows if not row[3])
    note.setText(
        "Click one to open it."
        + (f" {unreachable} of these cannot be reached right now — hover for "
           "why." if unreachable else ""))
    layout = host.layout()
    for row in rows:
        layout.addWidget(build_recent_tile(ctx, host, row))


def _paint_saved_plots(ctx) -> None:
    """Fill the saved-plot strip, or hide the card when there is nothing to show.

    Hidden rather than shown empty in two different situations, which the note
    keeps apart: a build without the Saved Plots feature has no such thing to
    report, and a build with it and an empty gallery has nothing saved *yet*.
    The first is not a state the user can act on, so the card goes away
    entirely; the second is, so it says so and points at how.
    """
    card = _widget(ctx, "_home_saved_plots_card")
    host = _widget(ctx, "_home_saved_plots")
    note = _widget(ctx, "_home_saved_plots_note")
    if card is None or host is None or note is None:
        return
    strip = hc.saved_plots_strip(ctx)
    if not strip["available"]:
        card.setVisible(False)
        return
    card.setVisible(True)
    _clear(host)
    total = strip["total"]
    shown = strip["shown"]
    if not shown:
        note.setText("No plots saved from this dataset yet — hover a plot's "
                     "top-right corner and click “Save” to put one here.")
        return
    hidden = total - len(shown)
    note.setText(
        f"{total} saved plot{'' if total == 1 else 's'}"
        + (f" — the {len(shown)} most recent are shown; open Saved Plots for "
           f"the other {hidden}." if hidden else ". Click one to open it."))
    grid = host.layout()
    columns = grid_columns(_THUMBS_PER_ROW)
    for index, entry in enumerate(shown):
        grid.addWidget(build_saved_plot_tile(ctx, host, entry),
                       index // columns, index % columns)


def open_saved_plot(ctx, plot_id: str) -> None:
    """Send the user from a Home thumbnail to that plot in the gallery.

    Reached through the feature registry rather than by importing Saved Plots:
    the feature is removable, and Home must build in a profile that ships without
    it. Anything that stops the jump working is said out loud — arriving at the
    top of an unrelated page with no explanation is the shape this exact kind of
    cross-page link fails in.
    """
    if ctx.features.get("Saved Plots") is None:
        return
    with swallow("home: open saved plot"):
        if not _focus_saved_plot(ctx, plot_id):
            ctx.notify.set_status(
                "That saved plot could not be opened — it may have been "
                "deleted. Open Saved Plots to see what is there.")


def _open_anchor(ctx, well: str, timepoint: str) -> None:
    """A not-addressed well's chip: Nanowells → Array on its timepoint, with *Set anchor* on."""
    with swallow("open the Nanowells page to set an anchor"):
        if not ctx.features.query("nanowell.open_anchor", ctx, well, timepoint, default=False):
            ctx.notify.set_status("Could not open Nanowells → Array: this build has no Nanowells page.")


def _paint_rows(ctx, widget_name: str, rows, *, kind: str, on_anchor=None) -> None:
    host = _widget(ctx, widget_name)
    if host is None:
        return
    _clear(host)
    layout = host.layout()
    for row in rows:
        layout.addWidget(_row_widget(host, row, kind=kind, on_anchor=on_anchor))


def _anchor_chips(parent: QWidget, wells, targets: dict, on_anchor) -> QWidget:
    """The well chips of a not-addressed row: a well an anchor can fix is a button that opens it."""

    box = QWidget(parent)
    line = QHBoxLayout(box)
    line.setContentsMargins(0, 0, 0, 0)
    line.setSpacing(theme.Spacing.xs)
    for well in wells:
        tp = targets.get(well)
        if tp is None:
            line.addWidget(QLabel(well, box))
            continue
        chip = buttons.default(well, box)
        chip.setObjectName("HomeWellChip")
        chip.setFlat(True)
        chip.setCursor(Qt.PointingHandCursor)
        chip.setToolTip(f"Open {well} at {tp} in Nanowells → Array with Set anchor on.")
        chip.clicked.connect(lambda _=False, w=well, t=tp: on_anchor(w, t))
        line.addWidget(chip)
    return box


def _row_widget(parent: QWidget, row: dict, *, kind: str, on_anchor=None) -> QWidget:
    host = QWidget(parent)
    line = QHBoxLayout(host)
    line.setContentsMargins(0, 0, 0, 0)
    line.setSpacing(theme.Spacing.sm)

    if kind == "health":
        dot = QLabel("●", host)
        dot.setStyleSheet(
            f"color:{_SEVERITY_COLORS.get(row.get('severity'), theme.Colors.text_secondary)};")
        line.addWidget(dot)
        label = QLabel(str(row.get("label") or ""), host)
        line.addWidget(label)
        value = QLabel(str(row.get("value") or ""), host)
        value.setProperty("textRole", "help")
        value.setWordWrap(True)
        line.addWidget(value, 1)
        if row.get("wells") and row.get("anchor") and on_anchor is not None:
            line.addWidget(_anchor_chips(host, row["wells"][:8], row["anchor"], on_anchor))
        elif row.get("wells"):
            wells = QLabel("  ".join(row["wells"][:8]), host)
            wells.setObjectName("HomeWellChips")
            line.addWidget(wells)
        return host

    if kind == "receipt":
        line.addWidget(text_roles.field_label(str(row.get("label") or ""), host))
        value = QLabel(host)
        value.setWordWrap(True)
        if row.get("value") is None:
            text_roles.show_not_recorded(value)
        else:
            value.setText(str(row["value"]))
        # A receipt line is normally a plain statement of what was set, but a
        # setting can record that a step did not run — a reference-well
        # correction with no well named leaves every frame untouched, and the
        # output is bit-for-bit identical to a corrected one. That reads as
        # ordinary text unless it is coloured like the warning it is.
        tone = _RECEIPT_TONE.get(row.get("severity") or "")
        if tone:
            text_roles.set_role(value, text_roles.BODY, tone=tone)
        line.addWidget(value, 1)
        if row.get("is_default"):
            chip = QLabel("default", host)
            chip.setObjectName("HomeChip")
            chip.setToolTip(
                "this value came from the pretrained model, not from a choice "
                "made for this run")
            line.addWidget(chip)
        return host

    label = QLabel(str(row.get("label") or ""), host)
    line.addWidget(label)
    # What this declaration *does*, beside what there is of it. A count alone
    # puts groups, variables, labels and saved selections in one column as
    # four interchangeable tallies, which is exactly the reading that made
    # them hard to tell apart: two of the four change which bars exist, one
    # changes only what a bar is called, and one changes nothing on any figure.
    effect = str(row.get("effect") or "")
    if effect:
        chip = QLabel(effect, host)
        chip.setProperty("textRole", "help")
        line.addWidget(chip)
    line.addStretch(1)
    count = int(row.get("count") or 0)
    total = row.get("total")
    if count:
        text = f"{count} of {total}" if total else str(count)
    else:
        # A real zero: the user has defined nothing. Not an em-dash — that is
        # reserved for a figure the page could not obtain at all.
        text = "None yet"
    value = QLabel(text, host)
    if not count:
        text_roles.set_role(value, text_roles.HELP)
    line.addWidget(value)
    return host


#: Where each action lands, for the ones that are a Review page.
#:
#: The shortfall states are not here. Showing a user the gap a second time is
#: not a next step — every one of them is fixed by running the pipeline again
#: over what is missing, so they all route to ``complete``.
_ACTION_PAGE = {
    "plot": "Plotting",
}

#: Actions that land on a tab of this page rather than on another page.
_ACTION_SUBTAB = {"samples": "Sample Map"}


def run_home_action(ctx, action: str) -> None:
    """Everything a Home button can do, in one place.

    The next-step row and the masthead share this, so "open this in Analyze"
    cannot come to mean two things depending on which control was pressed.

    Actions that cannot be performed — no dataset to reload, a pane the running
    profile does not include — do nothing rather than half-doing something.
    """
    with swallow(f"home action {action}"):
        if action == "open":
            _open_dataset(ctx)
            return
        if action == "reload":
            _reload_dataset(ctx)
            return
        if action in _PANE_INDEX:
            _show_pane(ctx, _PANE_INDEX[action])
            return
        if action == "validate":
            _open_validate(ctx)
            return
        subtab = _ACTION_SUBTAB.get(action)
        if subtab:
            show_home_subtab(ctx, subtab)
            return
        if action == "complete":
            _complete_run_in_analyze(ctx)
            return
        page = _ACTION_PAGE.get(action)
        if page:
            notebook = getattr(ctx.window, "_notebook", None)
            if notebook is not None:
                notebook.setCurrentByName(page)


def show_home_subtab(ctx, name: str) -> None:
    """Select the Home tab labelled *name*.

    Navigating within the page rather than to it: the button that offers to take
    the user to their groups is itself on Home, so ``setCurrentByName("Home")``
    would be a no-op and the offer would do nothing.
    """
    sub = _subtabs(ctx)
    if sub is None:
        return
    for i in range(sub.count()):
        if sub.tabText(i) == name:
            sub.setCurrentIndex(i)
            return


#: Ten entries is the store's cap; the placeholder shows fewer, because a
#: launch screen offering ten folders is a file manager and the user came here
#: to get back to the one or two they are actually working on.
RECENTS_ON_PLACEHOLDER = 5


def recent_rows(ctx, limit: int, *, exclude=None) -> list:
    """The recent-datasets rows, with Home's own answer to "and then repaint".

    The rules — which folders are reachable, what each row is called, what its
    tooltip says — are ``core.recent_view.entry_rows``, shared with the rail
    head's dataset menu so the three surfaces cannot drift. What Home adds is
    the callback a removal runs afterwards: **both** of its surfaces, because
    the card and the placeholder are the same list in the two states of one
    page, and a row forgotten on one while the other still holds it is a list
    that disagrees with itself the moment a dataset is opened or closed.
    """
    from review.core.recent_view import entry_rows

    return entry_rows(ctx, limit, exclude=exclude,
                      on_removed=lambda: _repaint_recents(ctx))


def _repaint_recents(ctx) -> None:
    """Redraw both surfaces that show the history. See :func:`recent_rows`."""
    _paint_recents(ctx)
    paint_recents_placeholder(ctx)
    # Both were rebuilt, so in phone layout both are fitted again.
    apply_phone_form(ctx, repaint=False)


def paint_recents_placeholder(ctx) -> None:
    """Put the recents on Home's no-dataset placeholder.

    The one moment this list matters most is launch, with nothing loaded — and
    that is precisely the moment Home's body is hidden behind the shared
    placeholder. So the placeholder carries them, through ``EmptyState``'s own
    entries API, rather than Home growing a no-dataset state of its own: the
    shared wording and the shared moment of the swap are what
    ``core/empty_state_copy.py`` exists to protect, and one page opting out of
    them re-introduces exactly the drift that module ended.
    """
    stack = _widget(ctx, "_home_empty_stack")
    placeholder = getattr(stack, "_empty_placeholder", None) if stack else None
    if placeholder is None or not hasattr(placeholder, "setEntries"):
        return
    placeholder.setEntries(recent_rows(ctx, RECENTS_ON_PLACEHOLDER))


def _open_dataset(ctx) -> None:
    """The folder picker, reached from Home's empty state and its next-step row.

    The window's own ``_browse`` rather than a second ``QFileDialog`` here: the
    rail head's Open menu action already calls it, and it is the only place
    that knows what happens after a folder is chosen — the picker is followed by
    a deferred load, not a direct one.
    """
    browse = getattr(ctx.window, "_browse", None)
    if callable(browse):
        browse()


def _reload_dataset(ctx) -> None:
    data_dir = getattr(ctx.state.dataset, "data_dir", None)
    if data_dir is None:
        return
    from review.core.load_controller import load_directory
    load_directory(ctx, data_dir)


def _open_validate(ctx) -> None:
    """Hand this dataset to Datasets → Validate & Repair.

    The offer Home makes to a dataset with no completeness record — one
    produced before the check existed, or whose remote check could not run.
    The folder is carried across: a button labelled "Check this dataset now"
    that lands on an empty form with the wrong tool showing does less than it
    says, and the user has to re-find a folder the app already had open.
    """
    _show_pane(ctx, _PANE_INDEX["datasets"])
    pane = getattr(ctx.window, "_datasets_pane", None)
    open_tool = getattr(pane, "open_tool", None)
    if not callable(open_tool):
        return
    open_tool("validate", dataset_path=dataset_root(ctx))


def _complete_run_in_analyze(ctx) -> None:
    """Hand this dataset to Analyze, configured to finish what it started.

    The offer Home makes for every kind of shortfall it can report. Opening
    Analyze on the folder alone is not enough to complete a run, in two
    independent ways, and both were paid for once already in Validate & Repair's
    own handoff — this goes through the same shell entry point rather than
    re-deriving them:

    * the form keeps whatever was in it, so the schema, separator, channel roles
      and — the one that silently breaks the done-set lookup — the ``csv_prefix``
      would all have to be re-entered by hand and matched exactly. The dataset's
      own recorded sidecar goes with it instead. Review has already read that
      file, so it is passed from state rather than re-read.
    * a plain re-run *skips* any well whose archive and CSV both exist, however
      few of its FOV-groups landed, which is precisely the state this page
      exists to report. So the run is asked for FOV-level incremental mode, and
      the wells an incremental run would skip forever are named explicitly —
      and the run is limited to the wells that need work at all.

    Reached through the top-level window because the Analyze pane is the outer
    shell's, not Review's; ``ctx.window`` is Review's own. Duck-typed and
    guarded, the same shape as the Datasets handoff above, because a build that
    mounts no Analyze pane must do nothing rather than raise.
    """
    open_in_analyze(ctx, force_wells=hc.wells_needing_force(ctx),
                    only_wells=hc.wells_needing_work(ctx))


def _show_pane(ctx, index: int) -> None:
    """Switch the shell's central pane stack.

    The stack lives on the Review window because the rail has to stay put
    across a mode change (§2); reaching it here is the same route the title
    bar's own mode segments take.
    """
    stack = getattr(ctx.window, "_central_pane_stack", None)
    if stack is None or not (0 <= index < stack.count()):
        return
    if stack.currentIndex() != index:
        stack.setCurrentIndex(index)
