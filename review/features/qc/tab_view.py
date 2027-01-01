"""QC debris-gate controls, embedded in the Home → Cell Gating tab.

The Cell Gating tab is the QC editing home: the QC debris gate is a *fundamental*
inclusion layer that is always applied (``QC_Pass`` at the ``df_included_mask``
chokepoint), composing with the FluorGating thresholds and the scatter gates that
also live on this tab. A checkbox applies when it is clicked and a typed bound
when the user presses Enter, leaves its box, or stops typing for
:data:`_TYPING_PAUSE_MS` — never per keystroke; each change
that alters a value recomputes the per-cell
``QC_Pass`` verdict, re-flags every plot/stat/the Review table, and refreshes the
Segmentation overlay (which still *renders* the verdict so excluded cells show
there).

The verdict is non-destructive and composes with manual curation (effective =
manual-keep AND passes-QC AND inside-gate). Flat-field correction is a run-time
step, not part of this gate.
"""

from __future__ import annotations


from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (
    QGridLayout, QHBoxLayout, QLabel, QVBoxLayout, QWidget,
)

from review.data.field_quality_cache import (
    REGISTER_PROBLEM, exclusion_can_apply, exclusion_effect_text,
    field_quality_status,
)
from review.data.focus_gate import (
    focus_effect_text, focus_gate_can_apply, focus_status, recorded_cut_note,
    well_focus_distribution,
)
from review.data.border_gate import border_status
from review.data.data_loading import held_wells_note

from . import controls, nanowell_focus_view, size_class_view
from .controller import (
    get_qc_params, only_size_classes_differ, qc_excluded_count, set_qc_params_with_progress,
    set_size_classes,
)
from .params import QCParams
from review.domain.qc_params import _pos, dataset_size_unit
from core.safe import swallowed
from ui import theme
from widgets.breaking_label import breakable
from widgets.capped_label import CappedLabel
from widgets.flow_layout import FlowLayout, flow_group
from ui import text_roles
from ui.controls import spec as k
from ui.controls.binding import Binder, bound_of
from ui.controls.build import build_control
from review.domain.nanowell_rim_focus import refused_percentage
from review.core.focus_curve_view import show_focus_distribution

# Pixel geometry for this module's controls (ARCHITECTURE §8: named once, never
# written inline at a call site).
_FQ_TOOLTIP = controls.FQ_TOOLTIP
_FOCUS_TOOLTIP = controls.FOCUS_TOOLTIP
_BORDER_TOOLTIP = controls.BORDER_TOOLTIP

_GRID_INDENT = theme.Spacing.lg
_QUANTITY_LBL_W = 92
#: How wide the field-quality sentence is allowed to run.
#:
#: Unconstrained it fills the panel — about 1,200 px on a normal window —
#: while the controls above it stop at 612 (the debris grid's last field) and
#: 691 (the scatter hint). A note attached to the checkbox then read as a
#: page-wide alert, which ``QLabel#Notice``'s wash and left rule make
#: unmissable. Measured off the render rather than guessed at.
_FQ_TEXT_W = 700

#: Where a sentence that belongs to a checkbox starts.
#:
#: The panel already has this idiom and the first version of this row did not
#: use it: "No gates drawn yet — draw one on the Scatter Plot tab." sits at
#: its control's *label* column and is muted, while this sentence sat 26 px
#: further left, at the checkbox's *indicator* column, in full primary ink —
#: the brightest, left-most non-heading line in the block, directly above
#: "Then include cells by (choose one):". It read as that group's heading.
_FQ_TEXT_INDENT = 27

#: How long typing must pause before a typed bound applies on its own. Enter
#: and leaving the box apply at once; this is for the click that moves no focus
#: — a plot canvas, a tool button, a tab bar, a chip — after which
#: ``editingFinished`` never comes and the box would go on showing a bound that
#: is not in force. Long enough that typing "120" at an ordinary pace applies
#: only 120: the 350 ms this once was applied 1, then 12, then 120.
_TYPING_PAUSE_MS = 1000


_fmt = controls.fmt


def build_qc_gate_controls(ctx, parent: QWidget) -> QWidget:
    """The QC debris-gate controls for the Cell Gating tab.

    Returns the widget (already laid out): an enable checkbox with the flagged
    count beside it, over a grid with one row per measured quantity and its
    min / max bounds in aligned columns. A typed bound applies to the whole
    dataset on Enter or focus-out (an unchanged value applies nothing) and
    refreshes the Segmentation overlay so excluded cells show there
    immediately.

    A8 teardown: takes ``ctx`` — reads params off typed state, registers its
    widget handles through ``ctx.widgets`` and drives the QC controllers /
    Segmentation refresh through their ctx-native entry points.
    """
    row = QWidget(parent)
    outer = QVBoxLayout(row)
    outer.setContentsMargins(theme.Spacing.sm, theme.Spacing.xs, theme.Spacing.sm, theme.Spacing.xs)
    outer.setSpacing(theme.Spacing.xs)

    params = get_qc_params(ctx)

    # The gates' checkboxes, the bounds' and the cut's text fields and the Distribution command are specs
    # (``controls.specs``) kept by one binder; this function only places them. They are filled by the refresh at the end.
    store = controls.QcGateStore(ctx)
    binder = ctx.widgets.register(controls.BINDER, Binder(store))
    by_id = {spec.id: spec for spec in controls.specs()}

    def _spec_widget(spec_id: str, parent: QWidget) -> QWidget:
        spec = by_id[spec_id]
        widget, adapter = build_control(spec, parent, store=store)
        binder.attach(spec, widget, adapter, home=k.CARD)
        return widget

    head = QWidget(row)
    head_layout = QHBoxLayout(head)
    head_layout.setContentsMargins(0, 0, 0, 0)
    enable_cb = _spec_widget("qc_enabled", head)
    head_layout.addWidget(enable_cb)
    head_layout.addSpacing(12)
    status = QLabel("", head)
    status.setProperty("textRole", "help")
    head_layout.addWidget(status)
    head_layout.addStretch(1)
    outer.addWidget(head)

    # One row per measured quantity, min and max in aligned columns. Laid out as
    # a grid rather than a single wrapping row of "min area / max area / min
    # solidity / …" fields: those are three different quantities with six labels
    # that read as one undifferentiated strip, and a bound is only meaningful
    # beside the thing it bounds. Quantities that admit only one bound show an
    # em-dash in the other column, so "no such bound" is visibly different from
    # "a bound I have not filled in".
    _circ_tip, _area_tip, _sol_tip, _region_tip = (
        controls.CIRC_TIP, controls.AREA_TIP, controls.SOLIDITY_TIP, controls.REGION_TIP)

    grid = QWidget(row)
    gl = QGridLayout(grid)
    gl.setContentsMargins(_GRID_INDENT, 0, 0, 0)
    gl.setHorizontalSpacing(theme.Spacing.sm)
    gl.setVerticalSpacing(theme.Spacing.xs)
    gl.setColumnMinimumWidth(0, _QUANTITY_LBL_W)
    gl.setColumnStretch(3, 1)
    for col, cap in ((1, "min"), (2, "max")):
        head_lbl = QLabel(cap, grid)
        head_lbl.setProperty("textRole", "help")
        gl.addWidget(head_lbl, 0, col)

    def _absent() -> QLabel:
        """The column a quantity has no bound for. Marked, not a gap: a bound
        that does not exist should not look like one left blank, nor like one
        not set yet (``text_roles.NOT_APPLICABLE``)."""
        lbl = QLabel(grid)
        lbl.setProperty("textRole", "help")
        text_roles.show_not_applicable(lbl)
        return lbl

    min_area_edit = _spec_widget("qc_min_area", grid)
    max_area_edit = _spec_widget("qc_max_area", grid)
    min_sol_edit = _spec_widget("qc_min_solidity", grid)
    max_region_edit = _spec_widget("qc_max_region_area", grid)
    min_circ_edit = _spec_widget("qc_min_circularity", grid)
    max_circ_edit = _spec_widget("qc_max_circularity", grid)

    rows = (
        ("Area", _area_tip, min_area_edit, max_area_edit),
        ("Solidity", _sol_tip, min_sol_edit, None),
        ("Region area", _region_tip, None, max_region_edit),
        ("Circularity", _circ_tip, min_circ_edit, max_circ_edit),
    )
    for r, (name, tip, lo, hi) in enumerate(rows, start=1):
        name_lbl = QLabel(name, grid)
        name_lbl.setToolTip(tip)
        if name == "Area":
            area_name_lbl = name_lbl        # re-read on every refresh: in a volume dataset the row is the volume
        gl.addWidget(name_lbl, r, 0)
        gl.addWidget(lo if lo is not None else _absent(), r, 1)
        gl.addWidget(hi if hi is not None else _absent(), r, 2)
    outer.addWidget(grid)

    _edits = (min_area_edit, max_area_edit, min_sol_edit, max_region_edit,
              min_circ_edit, max_circ_edit)

    # ── size classes: which class a kept cell is in, outlined and (nanowell) counted ────
    #
    # Beside the area bounds because they read the same area in the same pixels, and below them because they act on
    # what the gate keeps. Not a gate: they leave every cell in, so a change applies without re-projecting a single
    # verdict (``controller.set_size_classes``). Shown on every dataset; the title and sentence say whether it also
    # counts per nanowell (``size_class_view.refresh``).
    sc_row, sc_widgets = size_class_view.build_row(row, params, _GRID_INDENT, _FQ_TEXT_W)
    sc_touched: set[str] = set()        # the class bounds typed in since the last apply (``_fields_params``)
    outer.addWidget(sc_row)

    # ── image quality, as reported by the run that produced this dataset ─────
    #
    # A second, independent gate on the same panel, and deliberately worded so
    # it cannot be mistaken for the first. The debris gate is a rule the user
    # writes about cells; this is a verdict the *pipeline* already reached
    # about whole fields — out of focus, clipped, or nothing like the rest of
    # the plate. It is reported whether or not it is applied, because a plate
    # with six defocused fields is worth knowing about even from a user who
    # would rather keep them.
    #
    # Off by default. Turning it on drops every row from a flagged field, which
    # moves every number in the app, so it is a thing chosen after reading what
    # was flagged rather than discovered afterwards.
    fq = QWidget(row)
    fq_layout = QVBoxLayout(fq)
    fq_layout.setContentsMargins(0, theme.Spacing.xs, 0, 0)
    fq_layout.setSpacing(theme.Spacing.xs)
    fq_head = QWidget(fq)
    fq_head_layout = QHBoxLayout(fq_head)
    fq_head_layout.setContentsMargins(0, 0, 0, 0)
    fq_cb = _spec_widget("qc_flagged_fields", fq_head)
    fq_head_layout.addWidget(fq_cb)
    fq_head_layout.addStretch(1)
    fq_layout.addWidget(fq_head)
    fq_status = CappedLabel("", fq)
    fq_status.setWordWrap(True)
    fq_status.setMaximumWidth(_FQ_TEXT_W)
    fq_layout.addWidget(fq_status)
    # The one line that depends on the checkbox. The finding above it stays
    # the same whether or not the box is ticked — the flags are reported
    # either way — which left the panel saying nothing at all about what
    # ticking it did.
    fq_effect = CappedLabel("", fq)
    fq_effect.setProperty("textRole", "help")
    fq_effect.setWordWrap(True)
    fq_effect.setMaximumWidth(_FQ_TEXT_W)
    fq_layout.addWidget(fq_effect)
    # Indented on the labels rather than on the container: the checkbox must
    # stay in the debris gate's own column, so it reads as a sibling gate
    # rather than as a fifth debris row, and only the sentences move. A
    # negative margin on the head does not do it — Qt clamps those to zero,
    # and the render showed the whole row shifted right.
    for _lbl in (fq_status, fq_effect):
        _lbl.setIndent(_FQ_TEXT_INDENT)
    outer.addWidget(fq)

    # ── the same question one pooling down: which CELLS are soft ────────────
    #
    # A third gate, and the reason it is not folded into the one above is that
    # they answer different questions and neither subsumes the other. That one
    # is the run's verdict about a whole FIELD — it removes all of a field or
    # none of it, and it is the only thing that can see a field that is
    # clipped, low-contrast, or unlike the rest of the plate. This one is an
    # absolute cut on each cell's own boundary sharpness, so it removes the
    # soft PART of a field: a focus gradient, a coverslip tilt. Neither is a
    # whole-field fact and neither is a rectangle, which is why this is a
    # column rather than a crop.
    #
    # Off by default for the same reason as its neighbour, and with its cut in
    # a field rather than a default, because no threshold can be guessed --
    # the Playground is where a user finds theirs.
    foc = QWidget(row)
    foc_layout = QVBoxLayout(foc)
    foc_layout.setContentsMargins(0, theme.Spacing.xs, 0, 0)
    foc_layout.setSpacing(theme.Spacing.xs)
    foc_head = QWidget(foc)
    # A flow row: the checkbox, its cut and the curve button together are wider
    # than a phone, and a horizontal row would hold the whole page that wide.
    foc_head_layout = FlowLayout(foc_head)
    foc_head_layout.setContentsMargins(0, 0, 0, 0)
    foc_cb = _spec_widget("qc_soft_cells", foc_head)
    foc_head_layout.addWidget(foc_cb)
    foc_below = QLabel("below", foc_head)
    foc_below.setProperty("textRole", "help")
    # The cut sits ON the checkbox's own row rather than under it: it is the
    # checkbox's operand, and every other number on this panel that qualifies
    # a rule sits beside the rule. A row of its own read as a fifth debris
    # bound, which is a rule about cells rather than about the imaging.
    foc_edit = _spec_widget("qc_focus_min", foc_head)
    # "below" stays glued to the box it qualifies when the row wraps.
    foc_head_layout.addWidget(flow_group(foc_head, foc_below, foc_edit))
    # The evidence for the number, beside the box it goes in. The Playground
    # draws one FIELD of one channel; the cut applies to the whole dataset, so
    # a per-WELL curve is the one that answers "what will this do to my data".
    # Pooling every field and timepoint the well holds, from the column the
    # run already wrote -- no image decode.
    foc_curve_btn = _spec_widget("qc_focus_curve", foc_head)
    foc_head_layout.addWidget(foc_curve_btn)
    foc_layout.addWidget(foc_head)
    foc_status = CappedLabel("", foc)
    foc_status.setWordWrap(True)
    foc_status.setMaximumWidth(_FQ_TEXT_W)
    foc_layout.addWidget(foc_status)
    foc_effect = CappedLabel("", foc)
    foc_effect.setProperty("textRole", "help")
    foc_effect.setWordWrap(True)
    foc_effect.setMaximumWidth(_FQ_TEXT_W)
    foc_layout.addWidget(foc_effect)
    for _lbl in (foc_status, foc_effect):
        _lbl.setIndent(_FQ_TEXT_INDENT)
    outer.addWidget(foc)

    # ── the same question for a nanowell run: which NANOWELL-TIMEPOINTS were soft ──
    #
    # Its own switch and its own verdict column (``NW_Focus_Pass``), judged from each nanowell's rim against its
    # well's sharp rims: a nanowell run records no per-cell focus, and its rim is measured for every fitted
    # nanowell. Shown only on a dataset with nanowell tables, where the per-cell row above is hidden unless the
    # plate also holds ordinary wells (``nanowell_focus_view.refresh``).
    nw_row, nw_widgets = nanowell_focus_view.build_row(row, params, _FQ_TEXT_INDENT, _FQ_TEXT_W)
    outer.addWidget(nw_row)

    # ── cells the image border cuts (imclearborder) ──────────────────────────
    #
    # A fourth switch, and its own verdict column (``Border_Pass``) rather than
    # a debris bound: a partial cell is not debris, and every surface that
    # explains an exclusion names the column that made it. Independent of the
    # debris gate's enable box for the same reason.
    brd = QWidget(row)
    brd_layout = QVBoxLayout(brd)
    brd_layout.setContentsMargins(0, theme.Spacing.xs, 0, 0)
    brd_layout.setSpacing(theme.Spacing.xs)
    brd_cb = _spec_widget("qc_border_cells", brd)
    brd_layout.addWidget(brd_cb)
    brd_status = CappedLabel("", brd)
    brd_status.setProperty("textRole", "help")
    brd_status.setWordWrap(True)
    brd_status.setMaximumWidth(_FQ_TEXT_W)
    brd_status.setIndent(_FQ_TEXT_INDENT)
    brd_layout.addWidget(brd_status)
    outer.addWidget(brd)

    # stash refs so persistence / external recomputes can refresh the row.
    # ``ctx.widgets.register`` also stamps ``app._qc_gate_widgets`` so the legacy
    # ``qc_gate_refresh_widgets`` reader resolves it unchanged.
    ctx.widgets.register("_qc_gate_widgets", {
        "enable": enable_cb, "min_area": min_area_edit,
        "max_area": max_area_edit, "min_solidity": min_sol_edit,
        "max_region_area": max_region_edit,
        "min_circularity": min_circ_edit, "max_circularity": max_circ_edit,
        "status": status,
        "exclude_flagged_fields": fq_cb, "field_quality_status": fq_status,
        "field_quality_effect": fq_effect,
        "exclude_soft_cells": foc_cb, "focus_min": foc_edit,
        "focus_status": foc_status, "focus_effect": foc_effect,
        "exclude_border_cells": brd_cb, "border_status": brd_status,
        "focus_row": foc, "area_row_label": area_name_lbl, **nw_widgets, **sc_widgets,
    })

    def _fields_params(notify: bool = False) -> QCParams:
        """The six boxes as a normalised :class:`QCParams`.

        The bounds go through ``with_updates`` **as keyword arguments**, which
        is the only way its ``_pos`` normalisation runs — it filters on
        ``k in changes``, so a bare ``.with_updates()`` after the constructor
        normalises nothing. ``_pos`` is where the rule lives: a blank,
        unparseable, zero or negative box means *no bound*, which for a
        **maximum** is the whole point (``qc_params._pos``'s own docstring calls
        ``max_area == 0`` a foot-gun — it would exclude every cell), and for a
        minimum is the same population a bound of zero would keep anyway. This
        function briefly coerced the text itself and passed the result to the
        constructor, which left a typed ``0`` in ``max_area`` intact and blanked
        every plot.
        """
        # From the parameters in force rather than from the constructor's defaults: a field this panel's boxes do
        # not hold must survive an edit of one they do.
        current = get_qc_params(ctx)
        # The size boxes typed in since the last apply count as committed even when the value is the one in force
        # (``QCParams.restamp_size_unit``): retyping a pixel bound on a volume dataset says "this is a volume now".
        touched = (store.editing & {"min_area", "max_area"}) | sc_touched
        params, cleared = current.with_updates(
            enabled=store.flag("enabled"),
            exclude_flagged_fields=store.flag("exclude_flagged_fields"),
            exclude_soft_cells=store.flag("exclude_soft_cells"),
            exclude_border_cells=store.flag("exclude_border_cells"),
            exclude_soft_nanowells=nw_widgets["exclude_soft_nanowells"].isChecked(),
            nanowell_focus_fraction=nw_widgets["nanowell_focus_fraction"].value() / 100.0,
            focus_min=store.text("focus_min"),
            min_area=store.text("min_area"),
            max_area=store.text("max_area"),
            min_solidity=store.text("min_solidity"),
            max_region_area=store.text("max_region_area"),
            min_circularity=store.text("min_circularity"),
            max_circularity=store.text("max_circularity"),
            size_classes=size_class_view.rule_from(sc_widgets),
        ).restamp_size_unit(current, dataset_size_unit(ctx), touched)   # a bound just typed is in the unit this table is in
        if cleared and notify:
            ctx.notify.set_status(f"Cleared {', '.join(cleared)}: a gate or a rule holds one unit; type it again in "
                                  f"{dataset_size_unit(ctx)} to keep it.")
        return params

    def _update_status(counts: tuple[int, int] | None = None) -> None:
        """Repaint the flagged count — from *counts* when the apply measured it."""
        if not ctx.state.dataset.well_paths:
            status.setText("")
            return
        n_excl, n_tot = counts if counts is not None else qc_excluded_count(ctx)
        # Blank when nothing is held to count (a reset just emptied the cache):
        # the previous count would otherwise stay on screen as if current.
        status.setText(f"flagged {n_excl:,} / {n_tot:,}{held_wells_note(ctx)}" if n_tot else "")

    def _update_field_quality_status() -> None:
        _refresh_field_quality_status(
            ctx, {"field_quality_status": fq_status,
                  "field_quality_effect": fq_effect,
                  "exclude_flagged_fields": fq_cb})
        _refresh_focus_status(
            ctx, {"focus_status": foc_status, "focus_effect": foc_effect,
                  "exclude_soft_cells": foc_cb})
        _refresh_border_status(ctx, {"border_status": brd_status})
        nanowell_focus_view.refresh(ctx, {"focus_row": foc, **nw_widgets})
        size_class_view.refresh(ctx, sc_widgets, get_qc_params(ctx))
        _refresh_size_row(ctx, {"area_row_label": area_name_lbl})

    def _apply() -> None:
        try:
            _apply_params()
        finally:
            store.editing.clear()       # what was typed is in force now: the box reads back from the state
            sc_touched.clear()
            binder.refresh()

    def _apply_params() -> None:
        params = _fields_params(notify=True)
        current = get_qc_params(ctx)
        if only_size_classes_differ(params, current):
            set_size_classes(ctx, params)
            size_class_view.refresh(ctx, sc_widgets, params)
            return
        if params == current:
            # Enter or a focus change on a box whose value is already in force
            # (or a box edited back to it) changes nothing, so it recomputes
            # nothing: the verdict over every held cell, the save and a redraw
            # of every plot are not free on a large plate.
            return
        # The recompute runs behind a progress popup (off the GUI thread); the
        # panel's own sentences repaint once it has finished, from the frames it
        # rewrote — repainting them here would count the old verdicts.
        set_qc_params_with_progress(ctx, params, on_done=_after_apply)

    def _after_apply(counts: tuple[int, int]) -> None:
        try:
            # the feature can be removed: a build profile may leave it out
            from review.features.image_browser.review_image.display_view import refresh_review_image_ctx
            refresh_review_image_ctx(ctx)  # reflect QC in the segmentation overlay
        except Exception:
            swallowed()  # was: pass (silent except)
        _update_status(counts)
        _update_field_quality_status()

    # A typed bound applies when the user is done with it: Enter or leaving
    # the box (``editingFinished``), or a pause in typing of _TYPING_PAUSE_MS.
    # The pause is not optional. Clicking a control that takes no focus — a
    # plot canvas, a tool button, a tab bar, a chip — emits no
    # ``editingFinished``, and without the pause the box went on showing the
    # typed bound while the old one stayed in force. It is long because the
    # 350 ms it once was fired between characters typed at a normal pace,
    # applying 1, then 12, then 120: three recomputes of the verdict over every
    # held cell, three saves and three redraws of every plot. ``_apply`` skips
    # a value that is already in force, so the pause and a later Enter or focus
    # change cost one update between them, not two. The pause is armed only
    # while the box has focus, so a programmatic refill
    # (``qc_gate_refresh_widgets``'s ``setText``) does not start it.
    _pause = QTimer(row)
    _pause.setSingleShot(True)
    _pause.setInterval(_TYPING_PAUSE_MS)
    _pause.timeout.connect(_apply)

    def _arm_pause(edit) -> None:
        if edit.hasFocus():
            _pause.start()

    # The four gate checkboxes apply through the binder (``QcGateStore.write``).
    nw_widgets["exclude_soft_nanowells"].toggled.connect(lambda _=None: _apply())
    nw_widgets["nanowell_focus_fraction"].valueChanged.connect(lambda _=None: _apply())
    # A percentage outside the range is put back by the box on Enter or on leaving it; say so where the row's own
    # sentence is, and on the status line (``widgets.spin_box``, "refused out loud").
    nw_widgets["nanowell_focus_fraction"].refused.connect(lambda typed: _say_refused_focus(typed))

    def _say_refused_focus(typed: str) -> None:
        spin = nw_widgets["nanowell_focus_fraction"]
        text = refused_percentage(spin.range_text(), typed, spin.value())
        label = nw_widgets.get("nanowell_focus_status")
        if label is not None:
            nanowell_focus_view.show_problem(label, text)
        ctx.notify.set_status(text)
    # The cut applies on ``editingFinished`` like the debris bounds.
    def _finish_cut() -> None:
        """Apply, then make the box show the number that is actually in force.

        Typing an unparseable value left the box reading "abc" while
        ``params.focus_min`` was ``None`` and the sentence beneath said "No
        threshold set" — the control and the state disagreeing on screen, with
        nothing to correct it. ``_pos`` already treats a blank, unparseable,
        zero or negative box as *no cut*, which is the right rule; what was
        missing is saying so.

        Only on ``editingFinished`` — focus-out or Enter — never on the
        debounced typing path, where "0." and "." are transiently unparseable
        and rewriting the box under the cursor would fight the user.
        """
        _apply()
        params = get_qc_params(ctx)
        cut = None if params is None else params.focus_min
        # Compared as **values**, not as strings: "0.10" and "0.1" are the same
        # cut, and rewriting one to the other on every commit is churn the user
        # did not ask for. Only a box that does not mean what is in force gets
        # corrected.
        #
        # The second clause is the one this fix was FOR and the first draft of
        # it missed: "abc" parses to ``None`` and so does an absent cut, so a
        # value comparison alone calls them equal and leaves the box reading
        # "abc" beside a sentence saying no threshold is set -- which is the
        # exact disagreement being repaired. Text that says something and means
        # nothing is corrected; an empty box already agrees with ``None``.
        typed = foc_edit.text().strip()
        parsed = _pos(typed)
        if parsed != cut or (typed and parsed is None):
            store.typed.pop("focus_min", None)
            binder.refresh()

    def _finish(handler) -> None:
        _pause.stop()
        handler()

    foc_edit.editingFinished.connect(lambda: _finish(_finish_cut))
    foc_edit.textChanged.connect(lambda _t=None: _arm_pause(foc_edit))
    for w in (*_edits, *size_class_view.edits(sc_widgets)):
        w.editingFinished.connect(lambda: _finish(_apply))
        w.textChanged.connect(lambda _t=None, _w=w: _arm_pause(_w))
    # A size-class bound the user typed in (not one a refill set): it is committed even if the value is the one in force.
    for name, box in sc_widgets.items():
        if name.startswith(("size_min_", "size_max_")):
            box.textEdited.connect(lambda _t=None, _n=name: sc_touched.add(_n))

    def _commit_for_close() -> None:
        """Put a bound still being typed into state and queue its save.

        Closing a window moves no focus until it hides, so ``editingFinished``
        arrived *after* the close had drained the save queue, and the bound was
        applied during teardown with its save armed on a timer that never
        fired. The close sequence calls this first, through
        ``ctx.runtime.qc.commit_pending_cb``
        (:func:`review.core.ui_helpers.commit_pending_qc_bounds`), as it calls
        ``commit_focused_notes``. State and the save only: the verdict
        recompute and the redraw of every plot are work for a window about to
        disappear, and the later ``editingFinished`` finds the value in force
        and does nothing.
        """
        _pause.stop()
        params = _fields_params()
        if params == get_qc_params(ctx):
            return
        ctx.state.qc.params = params
        pers = getattr(ctx, "persistence", None)
        if pers is not None:
            pers.schedule_save("qc_params")

    ctx.runtime.qc.commit_pending_cb = _commit_for_close

    # Let a reset that clears the QC params re-fill this row without naming the
    # QC feature: the Gating reset scope fires whatever is stamped here and
    # no-ops when the row was never built (core/reset_scopes.py).
    ctx.runtime.qc.refresh_widgets_cb = lambda: qc_gate_refresh_widgets(ctx.window)

    store.apply = _apply
    store.show_curve = lambda: _show_well_focus_curve(ctx)
    binder.refresh()
    _update_status()
    _update_field_quality_status()
    return row


def _arm_state(box, can_apply: bool) -> None:
    """Disable a box that would do nothing — **unless it is already ticked**.

    Disabling does not untick, and the pair of facts "checked" and "disabled"
    is a trap: the gate is armed, ``_fields_params`` reads ``isChecked()`` and
    persists it as on, and the user cannot reach the control to turn it off.
    Lowering the cut until nothing is soft was enough to get there. Raising it
    again later then fired the gate immediately, without the user re-arming
    anything, on a control they were last able to touch in a different state.

    Disabling exists to stop someone **arming** a control that would do
    nothing. A control that is already armed must stay disarmable, so a
    ticked box stays live and its tooltip says why it currently drops
    nothing.
    """
    if box.isChecked():
        box.setEnabled(True)
        return
    box.setEnabled(bool(can_apply))


def _arm(ctx, which: str, box, can_apply: bool, ok_tip: str, nothing_tip: str) -> None:
    """Tell a gate's checkbox whether ticking it would exclude anything. A spec-bound box (every one the panel builds)
    takes it from the store, which greys it with the reason and words its tooltip; a bare box handed in by a caller
    that built its own is armed by :func:`_arm_state`."""
    binder = ctx.widgets.get_or_none(controls.BINDER)
    if binder is not None and bound_of(box) is not None:
        binder.store.can_apply[which] = bool(can_apply)
        binder.refresh()
        return
    _arm_state(box, can_apply)
    # Keyed on ``can_apply`` rather than on ``isEnabled()``: a ticked box stays enabled so it can be unticked, and asking
    # the widget would then give it the tooltip for a control that IS doing something.
    box.setToolTip(ok_tip if can_apply else nothing_tip)


def _refresh_size_row(ctx, w) -> None:
    """Name the size bound's row for what the gate judges on this dataset: ``Area`` (pixels) as ever, or ``Volume (µm³)`` /
    ``Volume (voxels)`` in a whole-volume dataset (``qc_params.SIZE_COLS``) — the unit on every bound."""
    label = w.get("area_row_label")
    if label is None:
        return
    unit = dataset_size_unit(ctx)
    label.setText("Area" if unit == "px" else f"Volume ({unit})")
    label.setToolTip(controls.AREA_TIP if unit == "px" else controls.VOLUME_TIP.format(unit=unit))


def _refresh_field_quality_status(ctx, w) -> None:
    """Re-read the dataset's field-quality block into the panel's sentence.

    Shared by the builder's own handler and by
    :func:`qc_gate_refresh_widgets`, so the panel cannot say one thing when it
    is built and another when it is refilled.

    Three registers, because the three states are genuinely different and a
    reader who cannot tell them apart is the failure this subsystem exists to
    prevent: a refusal (amber, it says what it could not do), a finding (the
    app's normal text), and nothing to say (muted). The checkbox is disabled
    where there is nothing to apply, so a control that would do nothing does
    not look live.
    """
    label = w.get("field_quality_status")
    box = w.get("exclude_flagged_fields")
    if label is None or box is None:
        return
    text, register = field_quality_status(ctx)
    label.setText(breakable(text))      # a note names a folder, which Qt would not wrap
    # Amber for a refusal, the panel's sub-status ink for everything else.
    # A finding and a dataset with nothing to say are two different sentences
    # and they share one style **today**, deliberately: the sibling idiom on
    # this panel ("No gates drawn yet — draw one on the Scatter Plot tab.")
    # is muted, and a finding rendered at full primary ink was measured to be
    # the brightest, left-most non-heading line in the block, reading as the
    # heading of the radio group beneath it. The registers stay three because
    # they are three statements; the styling is a separate decision and this
    # is the one the render supports.
    text_roles.set_role(label, text_roles.HELP, tone=text_roles.ATTENTION if register == REGISTER_PROBLEM else None)
    label.style().unpolish(label)
    label.style().polish(label)
    effect = w.get("field_quality_effect")
    if effect is not None:
        effect.setText(exclusion_effect_text(ctx))
    # Enabled only when ticking it would actually exclude something — see
    # ``exclusion_can_apply``. Gating on "is there a block" left the box live
    # on a plate the scorer refuses, where a tick stays ticked and drops
    # nothing.
    _arm(ctx, "fq", box, exclusion_can_apply(ctx), _FQ_TOOLTIP, controls.FQ_NOTHING)


def _selected_well(ctx) -> str:
    """The well this panel's curve is about.

    The plate's current selection when there is exactly one, otherwise the
    last one clicked, otherwise the first the dataset holds — in that order,
    because a user who has selected one well means that one, and a user who
    has selected six is not asking a per-well question.
    """
    sel = ctx.state.selection
    wells = sorted(sel.selected_wells or ())
    if len(wells) == 1:
        return wells[0]
    last = sel.last_sel or ""
    if last:
        return str(last)
    if wells:
        return wells[0]
    return next(iter(sorted(ctx.state.dataset.well_paths)), "")


def _show_well_focus_curve(ctx) -> None:
    """Open the selected well's focus distribution.

    Reuses the Playground's window and renderer rather than drawing a second
    one: the two views answer the same question at different scopes, and a
    user comparing them must not have to decide whether two differently-drawn
    curves mean the same thing.
    """
    well = _selected_well(ctx)
    if not well:
        return
    show_focus_distribution(ctx, well_focus_distribution(ctx, well))


def _refresh_focus_status(ctx, w) -> None:
    """Re-read the dataset's focus column into the panel's third row.

    Shared by the builder's own handler and by
    :func:`qc_gate_refresh_widgets`, for the same reason its field-quality
    sibling is: the panel must not say one thing when it is built and another
    when it is refilled.
    """
    label = w.get("focus_status")
    box = w.get("exclude_soft_cells")
    if label is None or box is None:
        return
    text, register = focus_status(ctx)
    label.setText(text)
    text_roles.set_role(label, text_roles.HELP, tone=text_roles.ATTENTION if register == REGISTER_PROBLEM else None)
    label.style().unpolish(label)
    label.style().polish(label)
    effect = w.get("focus_effect")
    if effect is not None:
        # The provenance rides on the effect line rather than taking a third
        # row of its own: it is empty in the ordinary case (the cut in force
        # IS the run's), and when it is not, a user comparing this panel with
        # Analyze's form needs both numbers side by side rather than a warning
        # that they disagree.
        effect.setText(" ".join(
            part for part in (focus_effect_text(ctx), recorded_cut_note(ctx))
            if part))
    # Live only when ticking it would exclude something. "Is there a column"
    # is the weaker predicate that leaves the box live on a dataset with no
    # threshold, where the tick stays ticked and drops nothing -- and every
    # number is then read by someone who believes a focus filter is on.
    _arm(ctx, "foc", box, focus_gate_can_apply(ctx), _FOCUS_TOOLTIP, controls.FOCUS_NOTHING)


def _refresh_border_status(ctx, w) -> None:
    """Re-read the dataset's border flag into the border row's sentence.

    Amber (``Notice``) only when the box is ticked on a dataset that predates
    the column — the user has asked for an exclusion that is not happening,
    and a ticked box over unchanged numbers must not look like it worked.
    """
    label = w.get("border_status")
    if label is None:
        return
    text, is_problem = border_status(ctx)
    label.setText(text)
    text_roles.set_role(label, text_roles.HELP, tone=text_roles.ATTENTION if is_problem else None)
    label.style().unpolish(label)
    label.style().polish(label)


def qc_gate_refresh_widgets(win) -> None:
    """Re-fill the embedded gate row from the current params (after a load /
    external change). No-op when the Cell Gating tab hasn't been built.

    Signals are blocked throughout: these are programmatic updates that *mirror*
    already-applied params, so they must not fire the gate's change handlers.
    In particular ``setChecked`` fires the enable toggle → ``_apply``, which
    would read the not-yet-populated min/max fields and clobber the freshly
    loaded bounds back to ``None`` — the bug where a reopened set's QC filter
    showed its values but didn't apply until a field was re-entered.
    """
    w = getattr(win, "_qc_gate_widgets", None)
    if not w:
        return
    p = get_qc_params(win._ctx)
    # The spec-bound controls (the gate checkboxes, the bounds and the cut) are read back from the state by the binder,
    # which fills them with their signals blocked: these are programmatic updates that *mirror* already-applied
    # params, so they must not fire the gate's change handlers. In particular a tick fires ``_apply``, which would
    # read the not-yet-populated bounds and clobber the freshly loaded ones back to ``None`` — the bug where a
    # reopened set's QC filter showed its values but didn't apply until a field was re-entered.
    binder = win._ctx.widgets.get_or_none(controls.BINDER)
    if binder is not None:
        binder.store.reset()
        binder.refresh()
    # The nanowell pair is the panel's own.
    fields = [w["exclude_soft_nanowells"], w["nanowell_focus_fraction"]]
    blocked = [f.blockSignals(True) for f in fields]
    try:
        w["exclude_soft_nanowells"].setChecked(bool(p.exclude_soft_nanowells))
        w["nanowell_focus_fraction"].show_value(int(round(100 * p.nanowell_focus_fraction)))
    finally:
        for f, b in zip(fields, blocked):
            f.blockSignals(b)
    # And the field-quality sentence, which is a fact about the **dataset**
    # rather than about the params — so it is the one thing on this panel that
    # a load changes without any control moving. Refilling only the widget
    # *values* left it reading "analysed before field quality was recorded"
    # over a plate whose block was right there, which the render caught.
    _refresh_field_quality_status(win._ctx, w)
    # And the focus row, which is a fact about the dataset in the same way.
    _refresh_focus_status(win._ctx, w)
    _refresh_border_status(win._ctx, w)
    _refresh_size_row(win._ctx, w)
    stale = binder.store.size_stale_reason() if binder is not None else None
    if stale:
        win._ctx.notify.set_status(f"{stale} They judge nothing until a value is typed in "
                                   f"{dataset_size_unit(win._ctx)} or cleared.")
    nanowell_focus_view.refresh(win._ctx, w)
    if "size_classes_row" in w:
        size_class_view.fill(w, p.size_classes)
        size_class_view.refresh(win._ctx, w, p)
