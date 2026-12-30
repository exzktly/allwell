"""Shared UI controls for the Fold-change normalization feature.

Used by the Bar Plots and Line Graphs tabs. Two parallel dropdowns:

* Control — divides each bar / curve by the picked well or replicate set's
  mean at the matching timepoint. *No control* turns this axis off.
* Baseline — divides each bar / curve by its own value at the chosen
  reference timepoint. Pick any available timepoint, or "earliest" to
  mean "each member's first finite point" (the legacy ``vs t0``
  behaviour); *No baseline* turns this axis off.

Both dropdowns are independent and may be combined. They mirror the
shared ``ctx._fc_*`` state so the same selection applies to both tabs.
"""

from __future__ import annotations

import weakref

import shiboken6
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QWidget


#: The entries that turn fold change off on their axis, named for what they mean (#1385 review row F11b: they read "—").
#: The control is read back by its data (``None``); the baseline by these words.
_NO_CONTROL_LABEL = "No control"
_NO_BASELINE_LABEL = "No baseline"
# "earliest" means: pick each member's own earliest finite point — the
# original ``vs t0`` semantics. Distinct from naming an explicit tp so
# datasets with different first-tp values keep behaving consistently.
_EARLIEST_LABEL = "earliest (each member's first tp)"


# Re-export the scope registry + dirty-flag helpers from the pure-logic
# module. They live there so the unit tests can import them without
# pulling in PySide6; callers below use the same names as if they were
# defined here.
from review.domain.fold_change_scopes import (
    flush_dirty_scopes,  # noqa: F401 - re-exported for the tab-change handler
    registered_scopes,
)
from core.safe import swallow
from util.timepoint import label as timepoint_label
from review.domain.control_ref import KIND_LEGACY
from ui import theme

# Pixel geometry for this module's controls. Named rather than written
# inline so the number is stated once and a reader can see what it sizes
# (ARCHITECTURE §8: never hardcode a pixel size at a call site).
_OP_CTRL_COMBO_MIN_W = 110
_OP_T0_COMBO_MIN_W = 110
_ORDER_COMBO_MIN_W = 130
_RENDER_COMBO_MIN_W = 170

#: The characters a control's name keeps in the *Fold change* row's value when a baseline stands after it.
_CONTROL_CHARS_BESIDE_BASELINE = 8
#: And before *(missing)* beside a baseline: the two do not both fit that row, and the marker must be what stays whole.
_CONTROL_CHARS_MISSING_BESIDE_BASELINE = 6

# Disambiguation suffix appended to a well-token combo entry when there is
# a replicate set with the same name. Without this, picking the entry
# would silently resolve to the replicate set (see resolve_control_wells)
# leaving the user no way to address the bare well. The suffix is stripped
# before the label is stored / dispatched, so existing saved selections
# without collisions are unaffected.
_WELL_DISAMBIG_SUFFIX = " (well)"

#: What the per-sample entry reads before it is switched on.
_PER_SAMPLE_LABEL = "Per-sample control…"


def _all_member_entries(ctx) -> list[tuple[str, object]]:
    """``(display text, ControlRef)`` for everything the Control combo offers.

    Replicate-set names first, then the plotted wells, then every remaining
    dataset well — so a well used purely as a reference (a background well
    subtracted from the samples, say) can be chosen even when it is not part
    of the current plot selection.

    Each entry carries its own :class:`~review.domain.control_ref.ControlRef`,
    which is what makes the choice unambiguous. The ``" (well)"`` suffix on a
    well whose token equals a replicate-set name is now **display only**:
    nothing parses it back, so a set that happens to be *named* ``A01 (well)``
    can no longer be mistaken for the well ``A01``.

    A8 teardown: reads typed ``ctx.state.selection`` / ``ctx.state.dataset``
    so it takes ``ctx`` and names no god-object.
    """
    from review.domain.control_ref import ControlRef

    entries: list[tuple[str, object]] = []
    repset_names: set[str] = set()
    # Replicate-set names and well tokens are tracked apart. Sharing one "seen"
    # set makes a well whose token equals a replicate-set name look like a
    # duplicate of it, so the well is dropped from the list entirely and the
    # suffixed entry below is never reached — which is the case the suffix
    # exists for.
    seen_wells: set[str] = set()
    for s in (ctx.state.selection.selections or []):
        if s.get("hidden"):
            continue
        name = s.get("name") or ""
        if not name or name in repset_names:
            continue
        wells = s.get("wells") or []
        if any(w in (ctx.state.dataset.well_paths or {}) for w in wells):
            entries.append((name, ControlRef.for_replicate_set(name)))
            repset_names.add(name)
    well_paths = ctx.state.dataset.well_paths or {}
    for w in sorted(ctx.state.selection.selected_wells or [], key=lambda x: x):
        if w in well_paths and w not in seen_wells:
            ref = ControlRef.for_well(w)
            entries.append((ref.combo_text(disambiguate=w in repset_names), ref))
            seen_wells.add(w)
    # Expose every remaining dataset well too, so a well used purely as a
    # reference — e.g. a negative-control or background well subtracted from the
    # samples via "vs Control → Subtract" at each matching timepoint — can be
    # chosen as the Control even when it isn't part of the current plot
    # selection. Plotted members stay first; the rest follow in plate order.
    for w in sorted(well_paths.keys(), key=lambda x: x):
        if w not in seen_wells:
            ref = ControlRef.for_well(w)
            entries.append((ref.combo_text(disambiguate=w in repset_names), ref))
            seen_wells.add(w)
    return entries


def _all_member_labels(ctx) -> list[str]:
    """Just the display texts of :func:`_all_member_entries`.

    Kept for the Cell Gating optimizer, which builds its own combo and hands
    the text straight to the resolver — a legacy reference, resolved by the
    old precedence.
    """
    return [text for text, _ref in _all_member_entries(ctx)]


#: Item data marking the "one control per sample" entry. A sentinel object
#: rather than a magic string, so it can never collide with a group someone
#: named "Per-sample control…".
PER_SAMPLE = object()

def controls_for_scope(ctx, scope: str):
    """The resolved mapping for one tab's members.

    *scope* is not optional and not defaulted. The Bar and Line tabs draw
    different member lists — switch pooling off and Bar keys on eight well
    tokens while Line keys on four set names — so a count taken against one
    and shown on the other reports a plot that is not on screen.
    """
    from review.domain import plot_members as _members
    from review.domain.fold_change_pairing import build_per_member_controls

    plot = ctx.state.plot
    return build_per_member_controls(
        ctx, _members.plotted_member_keys(ctx, scope),
        dict(getattr(plot, "fc_control_map", {}) or {}),
        member_wells=_members.member_wells(ctx, scope),
        member_rsets=_members.member_replicate_sets(ctx),
        render=str(getattr(plot, "fc_control_render", "self") or "self"),
    )


def per_sample_combo_text(ctx, scope: str) -> str:
    """What *scope*'s Control combo reads while per-sample mode is on.

    Resolved-out-of-plotted, not entries-out-of-entries: a mapping with
    twenty-four entries of which two name deleted groups is not complete, and
    a count taken from the mapping would call it complete.
    """
    from review.domain.fold_change_pairing import summary_text

    return summary_text(controls_for_scope(ctx, scope))


def _upgrade_saved_control(ctx):
    """Give a document's legacy control reference a concrete kind, in place.

    A reference read from a document written before the kind was recorded is
    ``ControlRef(kind="legacy", …)``, and the combo matches items by equality
    — so a legacy ``CTRL`` never equals the ``kind="set"`` entry offered for
    the same group. Every pre-existing saved plot therefore reopened with its
    control shown as "not in current selections" while the plot went on
    normalizing correctly: the control panel misreporting live state, which is
    exactly what that fallback entry exists to prevent.

    Resolving it here is what makes the ambiguity retire once per document
    rather than living forever: this runs whenever the combo is populated, and
    the next save writes the concrete form. A reference that resolves to
    nothing — a dataset that has not finished loading, a group that is gone —
    is left legacy, because guessing at it is what the kind exists to stop.
    """
    from review.domain.fold_change import concrete_control

    saved = ctx.state.plot.fc_control
    if saved is None or getattr(saved, "kind", "") != KIND_LEGACY:
        return saved
    concrete = concrete_control(ctx, saved)
    if concrete is None:
        return saved
    ctx.state.plot.fc_control = concrete
    return concrete


def _available_timepoint_strs(ctx) -> list[str]:
    """Return the dataset's timepoints formatted as the bar tp-strings
    (``f"{t:.4g}"``), so the baseline picker matches the rest of the UI."""
    try:
        tps = sorted(ctx.state.dataset.all_timepoints_cache or [])
    except Exception:
        return []
    return [f"{float(t):.4g}" for t in tps]


def _refresh_per_sample_row(ctx, scope: str, summary) -> None:
    """Show or hide the per-sample summary, and fill it in.

    The summary carries an ``Edit…`` link because ``currentIndexChanged`` does
    not fire when a user re-selects the item already showing, so the combo
    cannot be the only way back into the editor.
    """
    from review.core.fold_change_specs import per_sample_on

    on = per_sample_on(ctx)
    if summary is not None:
        if on:
            from review.domain.fold_change_pairing import shortfall_text
            short = shortfall_text(controls_for_scope(ctx, scope))
            summary.setText(
                (f"{short} &nbsp; " if short else "")
                + '<a href="#edit">Edit…</a>')
        summary.setVisible(on)


def _sync_widgets_to_state(ctx, *, skip_scope: str = "") -> None:
    """Bring every installed Fold change panel up to date with ``ctx.state.plot``.

    Called after a state mutation so the other tab's controls reflect the new state — each tab's panel is its own
    set of widgets, so without this the inactive tab's UI would go stale. Iterates the scope registry, so adding a
    third tab only requires registering it. Every control of the panel (the Control and Baseline choices, the
    operators, the Order, the render choice and the per-sample summary) is read from the state by the page's binder,
    registered as ``_fc_binder_<scope>``; the sync refreshes it and reads no widget by name.
    """
    for scope in registered_scopes():
        binder = ctx.widgets.get_or_none(f"_fc_binder_{scope.name}")
        if binder is not None:
            binder.refresh()
        if scope.name == skip_scope:
            # The pick that started this came from that page, whose own controls already hold it.
            continue
        from review.core.fold_change_pairing_view import (
            refresh_pairing_window,
        )
        refresh_pairing_window(ctx, scope.name)


def _reset_bar_ylim_edits(ctx) -> None:
    """Drop the bar plot's user-entered axis limits so the autofit reclaims the
    panels after a fold-change change.

    A fold-change mutation moves the bar values onto a different scale (raw
    100-1500 vs ratio 0-10 vs subtract -100..300), so previously pinned limits no
    longer make sense. The limits live in the per-figure export-axis store
    (``ctx.state.export_prefs.axis_prefs['bar']``) — both the flat keys and the
    per-panel ``axis_buckets``, which is what ``plot_style.drop_axis_limits``
    clears; log scale / font sizes / axis target are kept. Idempotent and a
    no-op when nothing is stored yet."""
    from review.core.plot_style import drop_axis_limits

    export_prefs = getattr(getattr(ctx, "state", None), "export_prefs", None)
    axis_prefs = getattr(export_prefs, "axis_prefs", None)
    if not isinstance(axis_prefs, dict):
        return
    drop_axis_limits(axis_prefs.get("bar"))


def set_fold_change_state(
    ctx, *,
    vs_control_on: bool | None = None,
    control=None,
    clear_control: bool = False,
    control_mode: str | None = None,
    control_map: dict | None = None,
    control_render: str | None = None,
    vs_t0_on: bool | None = None,
    baseline_tp: str | None = None,
    op: str | None = None,
    op_ctrl: str | None = None,
    op_t0: str | None = None,
    order: str | None = None,
    initiating_scope: str = "",
) -> None:
    """Single entry point for fold-change state mutations.

    Mirrors the shape of ``runtime_app._set_active_channel`` — every
    combo handler funnels through here so state mutation, widget sync,
    and redraw fire in a fixed order regardless of which tab initiated
    the change. ``None`` arguments leave the corresponding field
    unchanged. ``initiating_scope`` lets the caller skip syncing back
    into the widget that just wrote the value (it already holds it,
    and re-applying could yank an open popup).
    """
    # The control travels as a ``ControlRef``, not as text. The combo's
    # " (well)" suffix is display chrome and nothing parses it back: the item
    # carries the reference, and the reference states its own kind. That is
    # what makes a group named `A01 (well)` selectable and stops a hidden
    # group named `A01` from capturing the real well. A document written
    # before the kind was recorded loads as a *legacy* reference, resolves by
    # the precedence it was saved under, and is written concrete the first
    # time the combo is populated against a loaded dataset.
    ctx.state.plot.set_fold_change(
        vs_control_on=vs_control_on,
        control=control,
        clear_control=clear_control,
        control_mode=control_mode,
        control_map=control_map,
        control_render=control_render,
        vs_t0_on=vs_t0_on,
        baseline_tp=baseline_tp,
        op=op,
        op_ctrl=op_ctrl,
        op_t0=op_t0,
        order=order,
    )

    # Any FC mutation invalidates the user's previous y-axis range —
    # under different FC settings the bar values live on a different
    # scale (raw 100-1500 vs ratio 0-10 vs subtract -100 to 300). Clear
    # the stored bar axis limits so the renderer's autofit takes over.
    _reset_bar_ylim_edits(ctx)

    _sync_widgets_to_state(ctx, skip_scope=initiating_scope)

    # Announce on the bus. The RedrawCoordinator subscriber coalesces the
    # redraw — visible scope now, others marked dirty for redraw on tab switch
    # (the tab-change handler calls ``flush_dirty_scopes``). The bus emit *is*
    # the redraw trigger; see redraw_coordinator.py / fold_change_scopes.py.
    ctx.bus.plot_options_changed.emit(ctx.state.plot)


def open_per_sample_editor(ctx, scope: str) -> None:
    """Open *scope*'s per-sample control editor (the one intent behind the Control entry, the *Per-sample control ›*
    row and the summary's *Edit…* link)."""
    from review.core.fold_change_pairing_view import open_pairing_editor
    with swallow("open the per-sample control editor"):
        open_pairing_editor(ctx, scope)


_SUMMARY_HOOKED: "weakref.WeakSet" = weakref.WeakSet()


def _keep_summary_current(ctx, binder, scope: str) -> None:
    """Re-fill the per-sample summary line after every refresh of *binder*, once per binder: the line is a label of
    the page the inspector builds (and deletes) each time it opens, so the hook finds it by its registered name and
    leaves a deleted one alone."""
    if binder in _SUMMARY_HOOKED:
        return
    _SUMMARY_HOOKED.add(binder)

    def refresh() -> None:
        label = ctx.widgets.get_or_none(f"_fc_summary_label_{scope}")
        if label is not None and shiboken6.isValid(label):
            _refresh_per_sample_row(ctx, scope, label)

    binder.after_refresh(refresh)


def build_fold_change_page(ctx, parent: QWidget, layout, *, scope: str, binder) -> None:
    """Build the Fold change controls into *layout*: the Control and Baseline choices, the operators, the Order, the
    render choice and the *Per-sample control ›* row, all specs (``fold_change_specs``) rendered on *binder*, with the
    per-sample summary line (the shortfall and its *Edit…* link) between the Control choice and the rest.

    The summary is not an input: a label built here, filled by the binder's after-refresh, whose link presses the
    same intent as the row. *binder* is the host page's own, whose store resolves the ``fc.<scope>.<field>`` paths."""
    from review.core import fold_change_specs as fcs
    from ui.controls.build import render_rows

    fc_specs = fcs.specs_for(scope)

    class _Inline:
        """The panel's column as a host for ``render_rows``: the caption of a labelled control above it, then it."""

        def add_row(self, caption: str, *widgets: QWidget) -> QWidget:
            if caption:
                layout.addWidget(QLabel(caption, parent))
            for w in widgets:
                layout.addWidget(w)
            return widgets[0]

    def _spec_widget(field_name: str, min_width: int):
        # The widget this call built, from what ``render_rows`` returns: the binder may still hold the previous opening's
        # copy of the page (deleted, but not yet), and ``binder.widget`` answers with the first it finds.
        widget = render_rows(_Inline(), [fc_specs[field_name]], binder, registry=ctx.widgets)[
            fc_specs[field_name].id].widget
        if min_width:
            widget.setMinimumWidth(min_width)
        return widget

    title = QLabel("Fold change", parent)
    title.setProperty("textRole", "label")
    layout.addWidget(title)

    _spec_widget("control", theme.Metrics.combo_min_w)

    # Hidden unless per-sample mode is on. Choosing the entry already showing changes nothing, so the choice cannot
    # be the only way back into the editor — this link is the other one.
    summary = QLabel("", parent)
    summary.setTextFormat(Qt.RichText)
    summary.setOpenExternalLinks(False)
    summary.setVisible(False)
    layout.addWidget(summary)
    summary.linkActivated.connect(lambda _href: open_per_sample_editor(ctx, scope))
    ctx.widgets.register(f"_fc_summary_label_{scope}", summary)

    # What a member that is itself somebody's control draws as. There is no "raw" option: a raw control beside ratio
    # bars puts two units on one axis. Hidden unless per-sample mode is on (the spec's ``visible``).
    _spec_widget("render", _RENDER_COMBO_MIN_W)
    _spec_widget("op_ctrl", _OP_CTRL_COMBO_MIN_W)
    _spec_widget("baseline", theme.Metrics.combo_min_w)
    _spec_widget("op_t0", _OP_T0_COMBO_MIN_W)
    # Which axis applies first. Matters only with mixed ops (same-op cases commute mathematically).
    _spec_widget("order", _ORDER_COMBO_MIN_W)
    # Per-sample control is a row you can see, not only an entry of the Control choice.
    _spec_widget("pairs", 0).setObjectName("FoldChangePairsRow")

    _keep_summary_current(ctx, binder, scope)
    binder.refresh()


def _fold_change_binder(ctx, scope: str, binder):
    from review.core import fold_change_specs as fcs
    from ui.controls.binding import Binder

    if binder is None:
        binder = Binder(fcs.FoldChangeStore(ctx))
    ctx.widgets.register(f"_fc_binder_{scope}", binder)
    return binder


def install_fold_change_controls(ctx, parent: QWidget, layout, *, scope: str, binder=None) -> None:
    """Build the Fold change controls into a panel the caller owns.

    **No page uses this.** Line Graphs, Response Curves and Bar Plots all declare their Fold change page with
    :func:`make_fold_change_panel`, which builds it for the inspector each time the row opens; this stays for the
    tests that need the controls without a band and an inspector (``tests/test_fold_change_editor_opens.py``'s stand-in
    page, ``tests/test_response_tab.py``). *scope* is "bar", "line" or "response", naming the per-tab registry entries;
    the controls write through to the shared ``ctx.state.plot`` so the tabs stay in lockstep.

    *binder* is the host page's own, whose store resolves the ``fc.<scope>.<field>`` paths; a page without one gets a
    binder of just these."""
    binder = _fold_change_binder(ctx, scope, binder)
    build_fold_change_page(ctx, parent, layout, scope=scope, binder=binder)


def fold_change_summary(ctx, scope: str) -> str:
    """What *scope*'s *Fold change* row shows as its value, naming what the figure's suffix names
    (``fold_change.fold_change_suffix_for``): *Off*, or ``vs`` the control, the baseline or both, and in per-sample mode
    *Per sample* with the baseline when one is on. A control that resolves to nothing reads ``(missing)``. A name is cut
    shorter beside a baseline or before that marker, so that the value fits the inspector's row. The Bar tab's *Then
    relative to*, a second stage on the same page, is left out: the row names the two choices every plot page shares."""
    from review.core import fold_change_specs as fcs
    from review.core.inspector_panels import short
    from review.domain.fold_change import parse_baseline_tp, resolve_control

    plot = ctx.state.plot
    baseline = ""
    if plot.fc_vs_t0_on:
        # The stored timepoint, as the figure names it, whether or not this dataset still lists it.
        tp = parse_baseline_tp(ctx)
        baseline = "earliest" if tp is None else timepoint_label(f"{tp:.4g}")
    if fcs.per_sample_on(ctx):
        return f"Per sample, {baseline}" if baseline else "Per sample"
    control = ""
    if plot.fc_vs_control_on and plot.fc_control is not None:
        ref = plot.fc_control
        if not resolve_control(ctx, ref)[0]:
            limit = _CONTROL_CHARS_MISSING_BESIDE_BASELINE if baseline else _CONTROL_CHARS_BESIDE_BASELINE
            control = f"{short(ref.display_name, limit)} (missing)"
        elif baseline:
            control = short(ref.display_name, _CONTROL_CHARS_BESIDE_BASELINE)
        else:
            control = short(ref.display_name)
    chosen = ", ".join(part for part in (control, baseline) if part)
    return f"vs {chosen}" if chosen else "Off"


def make_fold_change_panel(ctx, band, *, scope: str, binder=None, tooltip: str = "", extra=None):
    """The **Fold change** row of *band*, whose page holds specs and nothing else: built for the inspector each time
    the row is pressed and deleted when it leaves (``inspector_panels.make_spec_panel``). *extra*, when given, is the
    host's own rows below the shared ones, ``extra(panel, layout)``, rendered on the same *binder* (the Bar tab's
    *Then relative to*). Returns the row's button; the caller adds it to the band.

    The row reads :func:`fold_change_summary`. It is read again after every refresh of *binder*, which each change of
    the shared setting runs on every tab (:func:`_sync_widgets_to_state`), and after a dataset has loaded, which
    turns the setting off without going through that sync."""
    from review.core import inspector_panels

    binder = _fold_change_binder(ctx, scope, binder)

    def build(panel, layout) -> None:
        build_fold_change_page(ctx, panel, layout, scope=scope, binder=binder)
        if extra is not None:
            extra(panel, layout)
            binder.refresh()

    button = inspector_panels.make_spec_panel(
        "Fold change", band, build, ctx=ctx, tab="data", summary=lambda: fold_change_summary(ctx, scope))
    if tooltip:
        button.setToolTip(tooltip)
    binder.after_refresh(lambda: inspector_panels.refresh(button))
    # Held weakly by the bus: the button leads back to *ctx*, which owns the bus.
    held = weakref.ref(button)
    ctx.bus.dataset_loaded.connect(lambda _dataset: held() is not None and inspector_panels.refresh(held()))
    return button
