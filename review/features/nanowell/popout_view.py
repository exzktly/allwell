"""The **Nanowell crops** pop-out's rows for its grid, and saving it.

**Timepoints** chooses which of the timepoints are panels (**All**, **None**, or a tick each, on the application's one
multi-select page, ``widgets.multi_select``), **Channels** adds channels beside the page's
image channel (a row of crops each), **Grid** sets the shape the panels are laid out in — or, while the pop-out shows many nanowells as rows of crops
(the Distribution window's in the Rows layout, or the rare-responder tests' flagged ones), how many rows a page holds,
the pager recounting its pages to match — each a list row of the pop-out's Controls panel (caption, value, ›) — and
**Share ▾**, at the panel's foot, saves, copies or files the figure. Each writes one ``NanowellState`` field through the controller
(``set_popout_timepoints``, ``set_popout_channels``, ``set_popout_grid`` / ``set_popout_rows``,
``save_popout_figure``); the rules those
fields follow are ``crop_grid_compute``'s.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMenu, QSizePolicy, QToolButton

from review.features.nanowell import controller as nwc
from review.features.nanowell.controls import (
    POPOUT_CHANNELS_TIP, POPOUT_PICKER_SPECS, POPOUT_TPS_TIP, popout_tps_shown,
)
from ui.controls.build import adopt
from review.features.nanowell.crop_grid_compute import POPOUT_MAX_COLS, POPOUT_ROW_CHOICES, grid_label, rows_label
from widgets.menu_marks import mark_current
from widgets.multi_select import MultiSelectButton
from widgets.owned_action import owned_action
from ui import buttons

_GRID_TIP = ("The shape of the pop-out's grid. Auto: one channel wraps into a near-square grid, several take a row "
             "each. One row: every timepoint across. One column: every timepoint down, one column per channel. "
             "N across: the timepoints wrap every N panels. While many nanowells are shown, a row each: how many rows "
             "a page holds — fewer rows are drawn larger, and the pages are recounted.")
_SAVE_TIP = "Save the nanowell over time as it is drawn here: a figure file, the clipboard, or Saved Plots"


def _menu_button(parent, name: str, tip: str, ctx) -> tuple[QToolButton, QMenu]:
    button = buttons.tool_button(parent)
    button.setToolButtonStyle(Qt.ToolButtonTextOnly)
    button.setPopupMode(QToolButton.InstantPopup)
    button.setToolTip(tip)
    button.setProperty("variant", "default")
    button.setProperty("hasMenu", True)
    menu = QMenu(button)
    button.setMenu(menu)
    ctx.widgets.register(f"_nw_popout_{name}_btn", button)
    ctx.widgets.register(f"_nw_popout_{name}_menu", menu)
    return button, menu


def _state(ctx):
    return ctx.state.feature_slice("nanowell")


def _picker(parent, name: str, tip: str, title: str, ctx) -> MultiSelectButton:
    """A list to tick, opened as the one multi-select page in a small window over the pop-out (which has no
    inspector of its own)."""
    picker = MultiSelectButton(parent, noun=name, title=title)
    picker.setToolTip(tip)
    ctx.widgets.register(f"_nw_popout_{name}_btn", picker)
    return picker


def build_popout_view_controls(ctx, window, rows, timepoint_text) -> QToolButton:
    """**Timepoints**, **Channels** and **Grid** as list rows of *rows* (the panel's ``ColumnRows``), each timepoint
    named by *timepoint_text* ``(tp, times_h)`` as the page's Timepoint control names it; returns **Share ▾** for the
    panel's foot. Registers ``_nw_popout_refresh`` (each row's value put back on the state) and
    ``_nw_popout_rebuild_menus`` (what opening each menu does)."""
    from widgets.list_row import make_list_row

    from review.core.plot_card_actions import copy_active_card_as_svg, save_card_to_gallery
    from review.core.ui_helpers import add_menu_action, make_action_menu_button

    binder = ctx.widgets.get("_nw_binder")
    tps_btn = _picker(window, "tps", POPOUT_TPS_TIP, "Timepoints", ctx)
    ch_btn = _picker(window, "channels", POPOUT_CHANNELS_TIP, "Channels", ctx)
    grid_btn, grid_menu = _menu_button(window, "grid", _GRID_TIP, ctx)
    # Each a list row (its caption, its value, ›), the whole row pressed: the design's row for a setting that opens a
    # list. The face reads "Caption: value", which the row splits.
    for face in (tps_btn._button, ch_btn._button, grid_btn):
        make_list_row(face)
    for widget in (tps_btn, ch_btn, grid_btn):
        widget.setSizePolicy(QSizePolicy.Expanding, widget.sizePolicy().verticalPolicy())
    picker_rows = {"popout_tps": rows.add_row("", tps_btn), "popout_channels": rows.add_row("", ch_btn)}
    grid_row = rows.add_row("", grid_btn)

    def shown_tps(st) -> set:
        return set(popout_tps_shown(st))

    def drawn_first() -> list:
        return nwc.popout_channels(_state(ctx))[:1]

    def many_rows(st) -> bool:
        """Rows of many nanowells, paged: the Grid control sets how many rows a page holds, not a grid's shape."""
        return st is not None and (st.popout_source == "responders"
                                   or (st.popout_source == "window" and st.popout_layout != "hex"))

    def rebuild_grid() -> None:
        st = _state(ctx)
        grid_menu.clear()
        if many_rows(st):
            grid_menu.addSection("Rows per page")
            for rows in POPOUT_ROW_CHOICES:
                # A command, the current one marked: not a tick (``widgets.menu_marks``).
                action = mark_current(owned_action(grid_menu, ""), f"{rows} row{'' if rows == 1 else 's'}",
                                      st.popout_rows == rows)
                action.setData(("rows", rows))
                action.triggered.connect(lambda _=False, rows=rows: nwc.set_popout_rows(ctx, rows))
            return
        n_tps = max(1, len(shown_tps(st)))
        shapes = [("auto", 0), ("row", 0), ("column", 0)] + [
            ("columns", n) for n in range(2, min(POPOUT_MAX_COLS, n_tps - 1) + 1)]
        for grid, cols in shapes:
            # The menu is titled Grid already: its entries drop the label's own lead-in.
            entry = grid_label(grid, cols).partition(":")[2].strip().capitalize()
            action = mark_current(owned_action(grid_menu, ""), entry,
                                  st is not None and (st.popout_grid, st.popout_cols) == (grid, cols))
            action.setData((grid, cols))
            action.triggered.connect(lambda _=False, grid=grid, cols=cols: nwc.set_popout_grid(ctx, grid, cols))

    def refresh() -> None:
        st = _state(ctx)
        binder.refresh()
        grid_btn.setText("Grid: auto" if st is None else rows_label(st.popout_rows) if many_rows(st)
                         else grid_label(st.popout_grid, st.popout_cols))
        # The hex composite draws the image channel alone, one composite per timepoint in a row, on tiles too small
        # for a line of numbers: Channels, Grid and Metrics would change nothing there, so they are not offered.
        hex_shown = st is not None and st.popout_source == "window" and st.popout_layout == "hex"
        grid_btn.setVisible(not hex_shown)              # Metrics is the spec's own (``_section_controls._popout_hex``)
        grid_row.setVisible(not hex_shown)

    tps_btn.setFaceFormatter(lambda chosen, every: "Timepoints: none" if not chosen else "Timepoints: all"
                             if len(chosen) >= len(every) else f"Timepoints: {len(chosen)} of {len(every)}")
    ch_btn.setFaceFormatter(lambda chosen, _every: f"Channels: {len(chosen)}")
    # The two lists are the page store's (``controls.POPOUT_PICKER_SPECS``): the binder lists their options, keeps their
    # ticks on the state and writes a person's. The image channel's tick is locked on, as it always was.
    for spec in POPOUT_PICKER_SPECS:
        bound = adopt(spec, tps_btn if spec.id == "popout_tps" else ch_btn, binder)
        binder.attach_group(picker_rows[spec.id], [bound])     # the row hidden with its list (Channels on the hex)
    binder.after_refresh(lambda: ch_btn.setLocked(drawn_first()))
    grid_menu.aboutToShow.connect(rebuild_grid)
    ctx.widgets.register("_nw_popout_refresh", refresh)
    ctx.widgets.register("_nw_popout_rebuild_menus", lambda: (binder.refresh(), rebuild_grid()))

    save_btn, save_menu = make_action_menu_button("Share ▾", window, tooltip=_SAVE_TIP)
    add_menu_action(save_menu, "Save figure…", lambda: nwc.save_popout_figure(ctx))
    add_menu_action(save_menu, "Copy figure as SVG", lambda: copy_active_card_as_svg(ctx, "_nw_popout_card"))
    save_menu.addSeparator()
    add_menu_action(save_menu, "Save to Saved Plots", lambda: save_card_to_gallery(ctx, "_nw_popout_card"))
    ctx.widgets.register("_nw_popout_save_btn", save_btn)
    ctx.widgets.register("_nw_popout_save_menu", save_menu)

    refresh()
    return save_btn
