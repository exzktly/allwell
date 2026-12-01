"""The **Nanowell crops** pop-out's Controls panel: its settings as the design's inspector rows.

Every control of the pop-out is a row of one ``ui.controls.build.ColumnRows`` — the caption on the left and the
control on the right, a single on/off setting a switch, a setting that opens a list a list row (caption, value, ›) —
in the order *what is drawn* (Image channel), *what is shown* (Show, and Layout, Color, Sort, Corner and the pager
where they apply), *how the panels are laid out* (Timepoints, Channels, Grid) and *what is drawn on them* (Cells,
Metrics, Labels), with **Go to nanowell** and **Share ▾** at the panel's foot. The panel has a title, *Controls*, and
closes by its ✕ at the top right, as every panel does.

At a desk the panel stands beside the figure, the width of the inspector's narrowest column; on a phone it is a sheet
over the lower part of the figure, so the figure keeps the window (:meth:`PopoutPanel.place`). The window's
**Controls** button (``window_view.build_popout_chrome``) opens and closes it either way.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QScrollArea, QVBoxLayout, QWidget

from review.features.nanowell._section_controls import SECTION_SPECS, render_setting
from review.features.nanowell.popout_view import build_popout_view_controls
from review.features.nanowell.window_view import build_popout_window_controls
from ui import text_roles, theme
from ui.controls.binding import bound_of
from ui.controls.build import ColumnRows

#: The panel's width at a desk: the inspector column's narrowest (``inspector_service.MIN_WIDTH``) to a little more.
DESK_WIDTH = (280, 340)

#: The most of a phone's window the sheet covers, as a share of its height: the figure keeps the rest.
SHEET_SHARE = 0.6

_QWIDGETSIZE_MAX = (1 << 24) - 1


class PopoutPanel(QFrame):
    """The panel: its header (*Controls* and ✕), its rows in a scroll area, and its foot. :attr:`closed` is emitted
    when its ✕ is pressed; the window's Controls button follows it."""

    closed = Signal()

    def __init__(self, parent: QWidget) -> None:
        from widgets.icon_button import IconButton

        super().__init__(parent)
        self.setProperty("panel", True)
        self.setAttribute(Qt.WA_StyledBackground, True)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(theme.Spacing.md, theme.Spacing.sm, theme.Spacing.md, theme.Spacing.md)
        outer.setSpacing(theme.Spacing.sm)
        head = QHBoxLayout()
        head.addWidget(text_roles.section_heading("Controls", self))
        head.addStretch(1)
        # Close is the ✕ symbol at the top right, named in its tooltip and accessible name (ARCHITECTURE.md §8).
        self.close_button = IconButton("x", self, tooltip="Close")
        self.close_button.setAccessibleName("Close")
        self.close_button.clicked.connect(lambda _=False: self.closed.emit())
        head.addWidget(self.close_button)
        outer.addLayout(head)
        self.scroll = QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.body = QWidget(self.scroll)
        self.column = QVBoxLayout(self.body)
        self.column.setContentsMargins(0, 0, 0, 0)
        self.column.setSpacing(0)
        self.rows = ColumnRows(self.body, self.column, inspector=True)
        self.scroll.setWidget(self.body)
        outer.addWidget(self.scroll, 1)
        self.foot = QHBoxLayout()
        self.foot.setSpacing(theme.Spacing.sm)
        outer.addLayout(self.foot)
        self._overlay = False

    def is_sheet(self) -> bool:
        return self._overlay

    def place(self, body: QHBoxLayout, *, sheet: bool) -> None:
        """Stand beside the figure in *body* (a desk), or lie over its lower part as a sheet (*sheet*, a phone)."""
        if sheet == self._overlay and (sheet or body.indexOf(self) >= 0):
            self.fit()
            return
        self._overlay = sheet
        if sheet:
            body.removeWidget(self)
            self.setMinimumWidth(0)
            self.setMaximumWidth(_QWIDGETSIZE_MAX)
            self.raise_()
        else:
            self.setMinimumWidth(DESK_WIDTH[0])
            self.setMaximumWidth(DESK_WIDTH[1])
            body.addWidget(self)
        layout = self.parentWidget().layout()
        if layout is not None:
            layout.invalidate()                         # the window's minimum is the figure's alone once it is a sheet
            layout.activate()
        self.fit()

    def fit(self) -> None:
        """As a sheet, cover the window's width and the lower part of its height."""
        if not self._overlay:
            return
        window = self.parentWidget()
        height = min(max(self.sizeHint().height(), self.minimumSizeHint().height()),
                     int(window.height() * SHEET_SHARE))
        self.setGeometry(0, window.height() - height, window.width(), height)
        self.raise_()


def _spec_label(spec_id: str) -> str:
    return next(s.label for s in SECTION_SPECS if s.id == spec_id)


def build_popout_panel(ctx, window, timepoint_text) -> PopoutPanel:
    """The panel, every control of the pop-out rendered into its rows under the names it always had."""
    binder = ctx.widgets.get("_nw_binder")
    panel = PopoutPanel(window)
    rows = panel.rows

    def setting_row(caption: str, spec_id: str, name: str) -> QWidget:
        widget = render_setting(ctx, spec_id, name, inspector=True)
        row = rows.add_row(caption, widget)
        binder.attach_group(row, [bound_of(widget)])        # a row hidden whole when its control is not offered
        return row

    setting_row(_spec_label("image_channel"), "image_channel", "_nw_popout_image_channel_cb")
    build_popout_window_controls(ctx, window, rows)
    share = build_popout_view_controls(ctx, window, rows, timepoint_text)
    # On/off settings are switches carrying their own caption, on rows of their own.
    for spec_id, name in (("crop_cells", "_nw_popout_cells_box"), ("popout_metrics", "_nw_popout_metrics_box"),
                          ("popout_labels", "_nw_popout_labels_box")):
        setting_row("", spec_id, name)
    panel.column.addStretch(1)
    go_to = render_setting(ctx, "go_to_popout", "_nw_popout_go_to_btn")
    panel.foot.addWidget(go_to)
    panel.foot.addStretch(1)
    panel.foot.addWidget(share)
    return panel
