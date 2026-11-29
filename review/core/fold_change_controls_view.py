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

from ui import buttons

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox, QLabel, QWidget,
)


#: The entries that turn fold change off on their axis, named for what they mean (review row F11b: they read "—").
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
    get_scope as _get_scope,
    registered_scopes,
)
from core.safe import swallow, swallowed
from review.domain.control_ref import KIND_LEGACY
from ui import theme

# Pixel geometry for this module's controls. Named rather than written
# inline so the number is stated once and a reader can see what it sizes
# (ARCHITECTURE §8: never hardcode a pixel size at a call site).
_OP_CTRL_COMBO_MIN_W = 110
_OP_T0_COMBO_MIN_W = 110
_ORDER_COMBO_MIN_W = 130
_RENDER_COMBO_MIN_W = 170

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

#: A separator row. Its text is empty so the "did the item list change?"
#: comparison below still lines up with what ``itemText`` reports.
_SEPARATOR = object()
_SEPARATOR_TEXT = ""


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


def _repopulate_control_combo(ctx, combo: QComboBox, *, scope: str = "bar") -> None:
    """Refresh the Control combo's item list from current selections.

    Skips the clear-and-repopulate if (a) the combo's popup is currently
    visible (don't yank the dropdown out from under the user) or (b) the
    candidate list is identical to what the combo already shows. The
    selected index is still re-synced from ctx state.
    """
    entries = _all_member_entries(ctx)
    saved = _upgrade_saved_control(ctx)
    per_member = str(getattr(ctx.state.plot, "fc_control_mode", "single")) == "per_member"

    # The per-sample entry sits directly under "No control", above a separator, so the
    # member list below it stays byte-identical to what it has always been.
    candidate_items: list[tuple[str, object]] = [
        (_NO_CONTROL_LABEL, None),
        (per_sample_combo_text(ctx, scope) if per_member else _PER_SAMPLE_LABEL,
         PER_SAMPLE),
        (_SEPARATOR_TEXT, _SEPARATOR),
        *entries,
    ]
    # A stored control that matches nothing on offer is **not** dropped back to
    # "No control". It stays selected, under a label saying so. Silently resetting the
    # combo left the panel claiming no control while the plot went on dividing
    # by one — the control panel misreporting live state, which is worse than
    # an entry the user has to deal with. This happens whenever the thing the
    # control named goes away: a replicate set deleted, a well not in this
    # dataset.
    if (saved is not None and not per_member
            and not any(ref is not PER_SAMPLE and ref is not _SEPARATOR
                        and ref == saved for _t, ref in candidate_items)):
        candidate_items.append(
            (f"{saved.display_name} — not in current selections", saved))

    current_items = [combo.itemText(i) for i in range(combo.count())]
    popup_visible = False
    try:
        view = combo.view()
        popup_visible = bool(view is not None and view.isVisible())
    except Exception:
        swallowed()  # was: pass (silent except)

    blocked = combo.blockSignals(True)
    try:
        if current_items != [t for t, _r in candidate_items] and not popup_visible:
            combo.clear()
            for text, ref in candidate_items:
                if ref is _SEPARATOR:
                    combo.insertSeparator(combo.count())
                else:
                    combo.addItem(text, ref)
        # Matched on the reference, never on the text: the text carries a
        # display-only suffix that changes as collisions come and go.
        wanted = PER_SAMPLE if per_member else saved
        idx = 0
        for i in range(combo.count()):
            data = combo.itemData(i)
            if data is PER_SAMPLE or wanted is PER_SAMPLE:
                if data is wanted:
                    idx = i
                    break
                continue
            if data == wanted:
                idx = i
                break
        combo.setCurrentIndex(idx)
    finally:
        combo.blockSignals(blocked)


def _available_timepoint_strs(ctx) -> list[str]:
    """Return the dataset's timepoints formatted as the bar tp-strings
    (``f"{t:.4g}"``), so the baseline picker matches the rest of the UI."""
    try:
        tps = sorted(ctx.state.dataset.all_timepoints_cache or [])
    except Exception:
        return []
    return [f"{float(t):.4g}" for t in tps]


def _repopulate_baseline_combo(ctx, combo: QComboBox) -> None:
    """Refresh the Baseline combo with every available timepoint.

    Items: ``—`` (off), ``earliest`` (each member's first finite point —
    the original ``vs t0`` behaviour), then one entry per dataset
    timepoint formatted the same way the Bar Plots tp-multi-select uses
    (``f"{t:.4g}"``). Selection is driven from ``PlotState.fc_vs_t0_on``
    and ``PlotState.fc_baseline_tp``: empty + on → ``earliest``; a
    matching tp string → that timepoint; off → ``—``.
    """
    on = bool(ctx.state.plot.fc_vs_t0_on)
    chosen_tp = str(getattr(ctx.state.plot, "fc_baseline_tp", "") or "").strip()
    tp_strs = _available_timepoint_strs(ctx)

    blocked = combo.blockSignals(True)
    try:
        combo.clear()
        combo.addItem(_NO_BASELINE_LABEL)
        combo.addItem(_EARLIEST_LABEL)
        for tp in tp_strs:
            combo.addItem(tp)
        if not on:
            combo.setCurrentIndex(0)
        elif chosen_tp and chosen_tp in tp_strs:
            combo.setCurrentText(chosen_tp)
        else:
            combo.setCurrentIndex(1)  # earliest
    finally:
        combo.blockSignals(blocked)


class _ControlCombo(QComboBox):
    """QComboBox that refreshes its item list from current selections on popup."""

    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self._app = ctx

    def showPopup(self) -> None:  # type: ignore[override]
        _repopulate_control_combo(self._app, self)
        super().showPopup()


class _BaselineCombo(QComboBox):
    """QComboBox that re-lists the dataset's timepoints on every popup.

    Without this, the Baseline combo is only populated at build time and on
    fold-change state mutations. If it was built before the dataset's timepoint
    cache was filled (the common case on first load), it would keep showing only
    ``—`` / ``earliest`` and none of the real timepoints. Refreshing on popup —
    like ``_ControlCombo`` — guarantees the live timepoint list is shown.
    """

    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self._app = ctx

    def showPopup(self) -> None:  # type: ignore[override]
        _repopulate_baseline_combo(self._app, self)
        super().showPopup()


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
    """Mirror ``ctx._fc_*`` state into every installed widget set.

    Called after a state mutation so the other tab's widgets reflect the
    new state — the per-tab combos are independent QWidget instances, so
    without this sync the inactive tab's UI would go stale. Iterates the
    scope registry, so adding a third tab only requires registering it. The
    operators, the order and the render choice are specs on each page's binder
    (``fold_change_specs``), registered as ``_fc_binder_<scope>``, and the
    sync refreshes it.
    """
    for scope in registered_scopes():
        reg = ctx.widgets
        if scope.name == skip_scope:
            # Its own combos already hold what was just picked (and a popup must not be yanked), but the render
            # choice appears with per-sample mode, which the pick may have just turned on.
            own = reg.get_or_none(f"_fc_binder_{scope.name}")
            if own is not None:
                own.refresh()
            continue
        ctrl = reg.get_or_none(scope.ctrl_combo_attr)
        base = reg.get_or_none(scope.baseline_combo_attr)
        if ctrl is not None:
            _repopulate_control_combo(ctx, ctrl, scope=scope.name)
        if base is not None:
            _repopulate_baseline_combo(ctx, base)
        binder = reg.get_or_none(f"_fc_binder_{scope.name}")
        if binder is not None:
            binder.refresh()        # the operators, the order and the render choice follow the state
        _refresh_per_sample_row(ctx, scope.name, reg.get_or_none(f"_fc_summary_label_{scope.name}"))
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


def install_fold_change_controls(ctx, parent: QWidget, layout, *, scope: str, binder=None) -> None:
    """Insert the Fold-change Control + Baseline dropdowns into *layout*.

    ``scope`` is "bar" or "line" — used to namespace the per-tab widget
    references stashed on ``ctx``. The dropdowns write through to the
    shared ``ctx._fc_*`` state so both tabs stay in lockstep.

    A8: takes ``ctx``; the combos stash per-tab handles on the ctx and write the
    shared fold-change state, so it unwraps the handle once at this boundary.

    The operators, the Order and the render choice are specs (``fold_change_specs``) rendered into *layout* and held
    by *binder*, the host page's own, whose store resolves their ``fc.<scope>.<field>`` paths; a page without one
    (Line Graphs) gets a binder of just these.
    """
    from review.core import fold_change_specs as fcs
    from ui.controls.binding import Binder
    from ui.controls.build import render_rows

    if binder is None:
        binder = Binder(fcs.FoldChangeStore(ctx))
    ctx.widgets.register(f"_fc_binder_{scope}", binder)
    fc_specs = fcs.specs_for(scope)

    class _Inline:
        """The panel's column as a host for ``render_rows``: the caption of a labelled control above it, then it."""

        def add_row(self, caption: str, *widgets: QWidget) -> QWidget:
            if caption:
                layout.addWidget(QLabel(caption, parent))
            for w in widgets:
                layout.addWidget(w)
            return widgets[0]

    def _spec_widget(field_name: str, min_width: int) -> None:
        render_rows(_Inline(), [fc_specs[field_name]], binder, registry=ctx.widgets)
        binder.widget(fc_specs[field_name].id).setMinimumWidth(min_width)

    title = QLabel("Fold change", parent)
    title.setProperty("textRole", "label")
    layout.addWidget(title)

    layout.addWidget(QLabel("Control", parent))
    ctrl_combo = _ControlCombo(ctx, parent)
    ctrl_combo.setMinimumWidth(theme.Metrics.combo_min_w)
    ctrl_combo.setToolTip(
        "Divide each bar / curve by the picked well or replicate set's "
        "mean at the same timepoint. No control turns this axis off."
    )
    _repopulate_control_combo(ctx, ctrl_combo, scope=scope)
    layout.addWidget(ctrl_combo)

    # Hidden unless per-sample mode is on. ``currentIndexChanged`` does not
    # fire when the user re-selects the item already showing, so the combo
    # cannot be the only way back into the editor — this link is the other one.
    summary = QLabel("", parent)
    summary.setTextFormat(Qt.RichText)
    summary.setOpenExternalLinks(False)
    summary.setVisible(False)
    layout.addWidget(summary)

    # What a member that is itself somebody's control draws as. There is no
    # "raw" option: a raw control beside ratio bars puts two units on one axis.
    # Hidden unless per-sample mode is on (the spec's ``visible``).
    _spec_widget("render", _RENDER_COMBO_MIN_W)

    # Per-axis operator selector for the control axis.
    _spec_widget("op_ctrl", _OP_CTRL_COMBO_MIN_W)

    layout.addWidget(QLabel("Baseline", parent))
    baseline_combo = _BaselineCombo(ctx, parent)
    baseline_combo.setMinimumWidth(theme.Metrics.combo_min_w)
    baseline_combo.setToolTip(
        "Normalise each bar / curve against its own value at the "
        "reference timepoint. No baseline turns this axis off."
    )
    _repopulate_baseline_combo(ctx, baseline_combo)
    layout.addWidget(baseline_combo)

    # Per-axis operator selector for the baseline-tp axis.
    _spec_widget("op_t0", _OP_T0_COMBO_MIN_W)

    # Order selector — which axis applies first. Matters only with mixed
    # ops (same-op cases commute mathematically).
    _spec_widget("order", _ORDER_COMBO_MIN_W)

    # Per-sample control is a row you can see, not only the last entry of the
    # Control combo: pressing it turns the mode on and opens its page.
    pairs_btn = buttons.default("Per-sample control ›", parent)
    pairs_btn.setObjectName("FoldChangePairsRow")
    pairs_btn.setToolTip("Give each sample its own control, in a table.")
    layout.addWidget(pairs_btn)

    def _open_pairs_row() -> None:
        index = next((i for i in range(ctrl_combo.count())
                      if ctrl_combo.itemData(i) is PER_SAMPLE), -1)
        if index >= 0 and ctrl_combo.currentIndex() != index:
            ctrl_combo.setCurrentIndex(index)      # the handler below opens the page
        else:
            _open_editor()

    pairs_btn.clicked.connect(lambda _=False: _open_pairs_row())

    def _on_ctrl_changed(_idx: int) -> None:
        # The reference, not the text. The text is chrome and may carry a
        # display-only suffix; parsing it back is what made a replicate set
        # named "A01 (well)" unselectable.
        ref = ctrl_combo.currentData()
        if ref is PER_SAMPLE:
            set_fold_change_state(
                ctx, vs_control_on=True, control_mode="per_member",
                initiating_scope=scope,
            )
            _open_editor()
        elif ref is None:
            set_fold_change_state(
                ctx, vs_control_on=False, clear_control=True,
                control_mode="single", initiating_scope=scope,
            )
        else:
            set_fold_change_state(
                ctx, vs_control_on=True, control=ref, control_mode="single",
                initiating_scope=scope,
            )

    def _open_editor() -> None:
        from review.core.fold_change_pairing_view import open_pairing_editor
        with swallow("open the per-sample control editor"):
            open_pairing_editor(ctx, scope)

    def _on_baseline_changed(_idx: int) -> None:
        text = baseline_combo.currentText()
        if text == _NO_BASELINE_LABEL or not text:
            set_fold_change_state(
                ctx, vs_t0_on=False, baseline_tp="",
                initiating_scope=scope,
            )
        elif text == _EARLIEST_LABEL:
            set_fold_change_state(
                ctx, vs_t0_on=True, baseline_tp="",
                initiating_scope=scope,
            )
        else:
            # An explicit timepoint string from ``_available_timepoint_strs``.
            set_fold_change_state(
                ctx, vs_t0_on=True, baseline_tp=text,
                initiating_scope=scope,
            )

    ctrl_combo.currentIndexChanged.connect(_on_ctrl_changed)
    summary.linkActivated.connect(lambda _href: _open_editor())
    baseline_combo.currentIndexChanged.connect(_on_baseline_changed)

    # Stash references using the scope descriptor's attribute names so
    # the cross-tab sync helper picks them up via the registry. Falls
    # back to the standard naming pattern when the scope isn't
    # registered (e.g. a test stub).
    descriptor = _get_scope(scope)
    ctrl_attr = (descriptor.ctrl_combo_attr if descriptor
                 else f"_fc_ctrl_combo_{scope}")
    baseline_attr = (descriptor.baseline_combo_attr if descriptor
                     else f"_fc_baseline_combo_{scope}")
    # These combo handles live in the widget registry (``ctx`` is a frozen
    # dataclass — it can't hold per-scope widget attrs), keyed by the same
    # names the cross-tab sync helper looks them up under. register() also
    # stamps ``app.<name>`` so any legacy attribute reader still resolves.
    ctx.widgets.register(ctrl_attr, ctrl_combo)
    ctx.widgets.register(baseline_attr, baseline_combo)
    ctx.widgets.register(f"_fc_summary_label_{scope}", summary)
    _refresh_per_sample_row(ctx, scope, summary)
    binder.refresh()
