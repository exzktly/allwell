"""The Distribution window's strip and the pop-out's controls for it.

The **strip** is the inspector's **Window** page, opened from the status line's Window chip under the figure
(``status_view``) — unasked when a window is drawn — and shown on the Distribution view while a window exists for the
metric and axis drawn: the sentence ``_window_controller.strip_text`` writes, on a line of its own the width of
the strip, and beneath it the controls — typed **Low** and **High** fields (precision, and a way to edit on a phone,
where dragging is clumsy), the *every | any timepoint* choice, **This panel only**, **Open in pop-out**, **Use as
Subset** and **✕** — in a flow that wraps onto as many lines as the width needs, so none is cut off on a phone. Each
control writes the window through the controller; the strip reads it back through ``_nw_window_refresh``.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QHBoxLayout, QLabel, QLineEdit, QVBoxLayout, QWidget)

from review.features.nanowell import _window_controller as wnc
from review.features.nanowell._section_controls import SECTION_SPECS, render_setting
from ui.controls.binding import bound_of
from widgets.flow_layout import FlowLayout, sync_flow_height
from ui import buttons
from ui import theme

_RANGE_TIP = ("The window's range of the metric, both ends inclusive. Type a number and press Enter. A window of "
              "several boxes (drawn with Shift held) edits its newest box here.")
_RULE_TIP = ("Over several timepoints: keep a nanowell only if it is inside the range at every covered timepoint, or "
             "if it is inside at any one of them. Both counts are in the sentence.")
_PANEL_TIP = "Cover only the panel the window was drawn in, rather than every panel."
_POPOUT_TIP = "Show the nanowells inside the window in the pop-out, as rows of crops over time."
_SUBSET_TIP = ("Keep only the nanowells inside the window: they are added to the Subset, applied at once, and the "
               "others leave the Distribution (and every view the Subset governs). The Subset holds one window at a "
               "time: drawing another box takes this one out first, so the new box selects from every nanowell. Hold "
               "Shift while dragging to add the new box to it instead, so the Subset keeps both regions. The "
               "Subset's editor lists it and removes it.")
_CLEAR_TIP = "Clear the window"
#: The widest the strip's Low and High fields grow, in pixels: a number of a few digits.
_FIELD_MAX_W = 80


def _state(ctx):
    return ctx.state.feature_slice("nanowell")


def build_window_strip(ctx, parent) -> QWidget:
    """The strip; registers ``_nw_window_label``, ``_nw_window_lo``, ``_nw_window_hi``, ``_nw_window_rule_cb``,
    ``_nw_window_panel_box``, ``_nw_window_popout_btn``, ``_nw_window_clear_btn`` and ``_nw_window_refresh``."""
    strip = QWidget(parent)
    strip.setObjectName("NanowellWindowStrip")
    # The sentence takes the strip's whole width on a line of its own, and the controls flow beneath it, wrapping onto
    # as many lines as the width needs: one row of a sentence and eight controls was cut off at phone width. Each
    # caption travels with its field, so a wrap never strands "Low" from its box.
    column = QVBoxLayout(strip)
    column.setContentsMargins(0, 0, 0, 0)
    column.setSpacing(theme.Spacing.xs)
    label = QLabel("", strip)
    label.setWordWrap(True)
    column.addWidget(label)
    controls_host = QWidget(strip)
    row = FlowLayout(controls_host, h_spacing=8)
    sync_flow_height(controls_host)
    column.addWidget(controls_host)
    low, high = QLineEdit(controls_host), QLineEdit(controls_host)
    for field in (low, high):
        field.setToolTip(_RANGE_TIP)
        field.setMaximumWidth(_FIELD_MAX_W)
    rule = QComboBox(controls_host)
    rule.addItem("every timepoint", "every")
    rule.addItem("any timepoint", "any")
    rule.setToolTip(_RULE_TIP)
    panel_only = QCheckBox("This panel only", controls_host)
    panel_only.setToolTip(_PANEL_TIP)
    popout = buttons.default("Open in pop-out", controls_host)
    popout.setToolTip(_POPOUT_TIP)
    use_subset = buttons.default("Use as subset", controls_host)
    use_subset.setToolTip(_SUBSET_TIP)
    clear = buttons.icon_button("x", _CLEAR_TIP, controls_host)
    clear.setToolTip(_CLEAR_TIP)
    for caption, field in (("Low", low), ("High", high)):
        pair = QWidget(controls_host)
        inner = QHBoxLayout(pair)
        inner.setContentsMargins(0, 0, 0, 0)
        inner.setSpacing(theme.Spacing.xs)
        inner.addWidget(QLabel(caption, pair))
        inner.addWidget(field)
        field.setParent(pair)
        row.addWidget(pair)
    for widget in (rule, panel_only, popout, use_subset, clear):
        row.addWidget(widget)
    controls = (low, high, rule, panel_only)

    def refresh() -> None:
        st = _state(ctx)
        window = wnc.current(st)[0] if st is not None else None
        strip.setVisible(st is not None and st.view == "distribution" and window is not None)
        if window is None:
            return
        blocked = [w.blockSignals(True) for w in controls]
        try:
            label.setText(wnc.strip_text(st))
            low.setText(f"{window.lo:.6g}")
            high.setText(f"{window.hi:.6g}")
            rule.setCurrentIndex(rule.findData(window.rule))
            rule.setVisible(window.axis == "time" and len(window.all_keys()) > 1)
            panel_only.setChecked(window.panel_only)
        finally:
            for widget, was in zip(controls, blocked):
                widget.blockSignals(was)

    def range_typed() -> None:
        # Qt says editingFinished when focus merely leaves a field. The fields show the bounds to six figures, so
        # reading them back unchanged would round a dragged window and start the pop-out's pages over: nothing
        # typed is nothing changed.
        window = wnc.current(_state(ctx))[0] if _state(ctx) is not None else None
        if window is not None and (low.text(), high.text()) == (f"{window.lo:.6g}", f"{window.hi:.6g}"):
            return
        try:
            lo, hi = float(low.text()), float(high.text())
        except ValueError:
            refresh()                                    # not a number: put the window's own back
            return
        wnc.set_window_range(ctx, lo, hi)

    low.editingFinished.connect(range_typed)
    high.editingFinished.connect(range_typed)
    rule.currentIndexChanged.connect(lambda _i: wnc.set_window_rule(ctx, rule.currentData()))
    panel_only.toggled.connect(lambda on: wnc.set_window_panel_only(ctx, on))
    popout.clicked.connect(lambda _=False: wnc.open_window_popout(ctx))
    use_subset.clicked.connect(lambda _=False: wnc.use_window_as_subset(ctx))
    clear.clicked.connect(lambda _=False: wnc.clear_window(ctx))
    reg = ctx.widgets
    reg.register("_nw_window_label", label)
    reg.register("_nw_window_lo", low)
    reg.register("_nw_window_hi", high)
    reg.register("_nw_window_rule_cb", rule)
    reg.register("_nw_window_panel_box", panel_only)
    reg.register("_nw_window_popout_btn", popout)
    reg.register("_nw_window_subset_btn", use_subset)
    reg.register("_nw_window_clear_btn", clear)
    reg.register("_nw_window_refresh", refresh)
    strip.hide()
    return strip


def build_popout_window_controls(ctx, window, rows) -> None:
    """The pop-out's rows for what it shows, in *rows* (the Controls panel's ``ColumnRows``): **Show** (this nanowell |
    the window | flagged), **Layout**, and ◀ Page k of n ▶. The controls are specs of ``_section_controls``
    (``POPOUT_WINDOW_SPECS``) rendered once here, each row its caption on the left and its control on the right, and a
    row shown while one of its controls is. The hex composite's
    timepoints are the **Timepoints** menu's, drawn side by side (``popout_view``), so there is no stepper here. While
    the window is shown, **Go to nanowell** is hidden: it names one nanowell, and the figure is of many from several
    wells. **Color** (the hex layout only) chooses what the composite's stripes say, **Sort** and its order what its
    tiles are placed by, **Corner** the metric written in each tile's corner.
    Registers each control under its old name, ``_nw_popout_page_prev``, ``_nw_popout_page_label``,
    ``_nw_popout_page_next`` and ``_nw_popout_window_refresh``."""
    binder = ctx.widgets.get("_nw_binder")

    def grouped(caption: str, *spec_ids: str):
        widgets = [render_setting(ctx, spec_id, ctx_name(spec_id), inspector=True) for spec_id in spec_ids]
        row = rows.add_row(caption, *widgets)
        binder.attach_group(row, [bound_of(w) for w in widgets])
        return row

    def ctx_name(spec_id: str) -> str:
        return next(s.registry for s in SECTION_SPECS if s.id == spec_id)

    prev, following = buttons.tool_button(window), buttons.tool_button(window)
    buttons.set_icon(prev, "chevron-left")
    buttons.set_icon(following, "chevron-right")
    page = QLabel("", window)
    pager = (prev, page, following)
    # Each row is hidden whole, so no caption is left without its control.
    for caption, ids in (("Show", ("popout_source",)), ("Layout", ("popout_layout",)), ("Color", ("popout_colour",)),
                         ("Sort", ("popout_sort", "popout_order")), ("Corner", ("popout_corner",))):
        grouped(caption, *ids)
    pages_row = rows.add_row("", prev, page, following)

    def refresh() -> None:
        st = _state(ctx)
        if st is None:
            return
        many = st.popout_source in ("window", "responders")     # rows of many nanowells, paged
        binder.refresh()
        pages = wnc.page_count(st)
        page.setText(f"Page {st.window_page + 1} of {pages}")
        for widget in pager:
            widget.setVisible(many and pages > 1)
        pages_row.setVisible(many and pages > 1)

    prev.clicked.connect(lambda _=False: wnc.step_window_page(ctx, -1))
    following.clicked.connect(lambda _=False: wnc.step_window_page(ctx, 1))
    reg = ctx.widgets
    reg.register("_nw_popout_page_prev", prev)
    reg.register("_nw_popout_page_label", page)
    reg.register("_nw_popout_page_next", following)
    reg.register("_nw_popout_window_refresh", refresh)
    refresh()


_CONTROLS_TIP = ("The pop-out's controls: beside the figure at a desk, over it on a phone. Pressed in while they are "
                 "shown; their ✕ closes them too.")


def build_popout_chrome(ctx, window, panel, hidden: bool = False) -> QHBoxLayout:
    """The bar above the pop-out's figure, always visible: **Controls**, pressed in while the Controls panel is shown
    (the app's one way of saying a panel is open: the button keeps its name and is checked), and **Reset zoom**, which
    returns the hex composite to the whole of it after the wheel or a drag moved it. *panel* is the Controls panel,
    closed from the start when *hidden* (a phone's window opens on the figure); its own ✕ unchecks the button.

    Registers ``_nw_popout_controls_btn``, ``_nw_popout_reset_zoom_btn`` and ``_nw_popout_zoom_refresh`` (the reset
    button shown for the hex layout in Window mode and enabled while the view is not whole — the controller calls it
    whenever the zoom, the layout or the source changes)."""
    toggle = buttons.tool_button(window)
    toggle.setCheckable(True)
    toggle.setToolButtonStyle(Qt.ToolButtonTextOnly)
    toggle.setProperty("variant", "default")
    toggle.setText("Controls")
    toggle.setToolTip(_CONTROLS_TIP)
    reset = render_setting(ctx, "popout_reset_zoom", "_nw_popout_reset_zoom_btn")

    def zoom_refresh() -> None:
        ctx.widgets.get("_nw_binder").refresh()

    toggle.toggled.connect(panel.setVisible)
    panel.closed.connect(lambda: toggle.setChecked(False))
    reg = ctx.widgets
    reg.register("_nw_popout_controls_btn", toggle)
    reg.register("_nw_popout_zoom_refresh", zoom_refresh)
    toggle.setChecked(not hidden)
    panel.setVisible(not hidden)
    zoom_refresh()
    bar = QHBoxLayout()
    bar.setContentsMargins(theme.Spacing.sm, theme.Spacing.xs, theme.Spacing.sm, 0)
    bar.addWidget(toggle)
    bar.addStretch(1)
    bar.addWidget(reset)
    return bar
