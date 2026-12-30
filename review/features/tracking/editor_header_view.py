"""The editor's toolbar: the one row above the strip (row U65).

Left to right: the field's heading (the section-heading role), the frame chip (``02h00m · 5 / 12`` in the number role, the
time and the frame said once, U46) and the save chip (how many edits this window has saved, ``editor_header_compute``); then
the tools, which :class:`~.editor_tools_view.EditorTools` builds as two joined clusters, *Mask* and *Links*, into the slot
:meth:`EditorHeader.set_tools` puts in the row; then Undo and Redo, icon buttons of the app's icon set (``undo-2`` /
``redo-2``, in the primary ink and a quiet ``border_strong`` while disabled, :class:`QuietWhenDisabled`, row U58) whose
tooltips carry their keys (Ctrl+Z, Ctrl+Y); and at the row's right end the **Edit** switch and one **View** menu button.
The Edit switch (``buttons.mode_tool``, pressed in while editing) is what the Cells view of the Tracking page reads to show
or hide the tools, Undo, Redo and the save chip: the header only shows the switch and emits ``editToggled``; the editor
decides what editing shows (``editor_view.TrackEditor.set_editing``). Nothing
else is in the window's top-right corner, where the application's own title-bar icons are: the inspector and the lineage
band fold from handles on their own edges (``editor_toolbar_view.FoldHandle``), not from buttons here.

The **View** menu has two sections, *Layout* (*Middle large*, *All equal*; key ``V``) and *Color* (*Link state*, *Track*; key
``T``). It holds commands, as every menu of the app does (``tests/test_a_menu_holds_commands_only.py``): the current entry
of each section is marked bold (``widgets.menu_marks``), not ticked, and pressing an entry chooses it. Each entry names its
key beside it. The layout is kept as a preference (``editor_layout_view.EQUAL_FRAMES_KEY``); the color mode is the window's.

The button is built by ``review.core.ui_helpers.make_action_menu_button``, which puts the caret in the label and switches Qt's
own menu indicator off, so it draws one arrow (CLAUDE.md §7.12). Every control of the row is ``Metrics.control_h`` tall; the
two chips keep their own height and are centred on the row (U51).

On a screen narrower than the row (the row needs about 1,300 px with the clusters' titles), the titles *MASK* and *LINKS*
are left out first: every tool still names itself and its key, and the row takes about 100 px less. The row never asks the
window for the titles' width (:meth:`EditorHeader.minimumSizeHint`).

The save chip's dot is green right after a save and settles to the disabled ink :data:`SETTLE_MS` later (U52): it reports
that the last edit was written, and a green dot that stayed lit for an edit made an hour ago would report it forever.

The editor owns the behaviour; the header is the surface and emits.
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QHBoxLayout, QWidget, QWidgetAction

from review.core.ui_helpers import make_action_menu_button
from review.features.tracking import editor_header_compute as hc
from review.features.tracking.editor_toolbar_view import CLUSTER_TITLE, ToolCluster, ToolSegment, fit_control, fit_square
from ui import buttons, text_roles, theme
from widgets import icons
from widgets.icon_button import IconButton
from widgets.menu_marks import is_current, mark_current
from widgets.status_chip import StatusChip

HEADER_NAME = "TrackEditorHeader"
VIEW_BUTTON_NAME = "TrackEditorView"
#: Each View menu section's title label (*LAYOUT*, *COLOR*).
VIEW_SECTION_NAME = "TrackEditorViewSection"
UNDO_NAME, REDO_NAME = "TrackEditorUndo", "TrackEditorRedo"
EDIT_BUTTON_NAME = "TrackEditorEdit"
FRAME_CHIP_NAME, SAVE_CHIP_NAME = "TrackEditorFrameChip", "TrackEditorSaveChip"
#: How long the save chip's dot stays green after a save before it settles to the disabled ink.
SETTLE_MS = 1500


def words_of(action: QAction) -> str:
    """A View menu entry's words, without the key the menu draws beside them."""
    return action.text().partition("\t")[0]


def key_of(action: QAction) -> str:
    """The key a View menu entry names beside its words (``""`` for a section title)."""
    return action.text().partition("\t")[2]


class QuietWhenDisabled(IconButton):
    """Undo and Redo: an ``IconButton`` whose glyph is drawn in the primary text ink while it can be pressed and in
    ``border_strong`` while it cannot, so a disabled Undo or Redo differs from an enabled one by far more than a tint (row U58:
    the icon set's own inks gave 7.48 : 1 against 4.87 : 1 on the header's ground). The inks are set where the button draws its
    icon, which it does again on every show, so they hold for the life of the button."""

    def _refresh_icon(self) -> None:
        dpr = self.devicePixelRatioF() or 1.0
        self.setIcon(icons.make_icon(self.iconName(), self._px, normal="text_primary", active="text_primary",
                                     disabled="border_strong", dpr=dpr))
        self.setIconSize(QSize(self._px, self._px))


class EditorHeader(QWidget):
    """See the module docstring."""

    colorByTrackChanged = Signal(bool)
    equalFramesChanged = Signal(bool)
    editToggled = Signal(bool)                         # the Edit switch was pressed by a person (not set_editing)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName(HEADER_NAME)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(theme.Spacing.sm)
        self._lay = lay
        self._heading = text_roles.section_heading("", self)
        self._frame = StatusChip("", self, dot=False)
        self._frame.setObjectName(FRAME_CHIP_NAME)
        text_roles.set_role(self._frame._label, text_roles.NUMBER)
        self._save = StatusChip("", self)
        self._save.setObjectName(SAVE_CHIP_NAME)
        for widget in (self._heading, self._frame, self._save):
            lay.addWidget(widget, 0, Qt.AlignVCenter)
        lay.addSpacing(theme.Spacing.sm)
        self._tools_at = lay.count()                   # where set_tools puts the clusters
        self.undo_button = QuietWhenDisabled("undo-2", self, tooltip="Withdraw the last edit saved in this window. Key: Ctrl+Z.")
        self.undo_button.setObjectName(UNDO_NAME)
        self.redo_button = QuietWhenDisabled("redo-2", self,
                                      tooltip="Write back the edit that was just undone. Key: Ctrl+Shift+Z or Ctrl+Y.")
        self.redo_button.setObjectName(REDO_NAME)
        for button in (self.undo_button, self.redo_button):
            fit_square(button)
            lay.addWidget(button, 0, Qt.AlignVCenter)
        lay.addStretch(1)
        self._edit = buttons.mode_tool(hc.EDIT_TEXT, self)
        self._edit.setObjectName(EDIT_BUTTON_NAME)
        self._edit.setToolTip(hc.EDIT_TIP)
        fit_control(self._edit)
        self._edit.toggled.connect(self.editToggled.emit)
        lay.addWidget(self._edit, 0, Qt.AlignVCenter)
        self._view, self._view_menu = make_action_menu_button(hc.VIEW_TEXT, self, hc.VIEW_TIP)
        self._view.setObjectName(VIEW_BUTTON_NAME)
        fit_control(self._view)
        lay.addWidget(self._view, 0, Qt.AlignVCenter)
        self._view_menu.setToolTipsVisible(True)
        self._layout_actions = self._section(hc.LAYOUT_TITLE, hc.LAYOUT_MODES, hc.LAYOUT_KEY, hc.LAYOUT_TIP,
                                             lambda index: self.equalFramesChanged.emit(index == 1))
        self._color_actions = self._section(hc.COLOR_TITLE, hc.COLOR_MODES, hc.COLOR_KEY, hc.COLOR_TIP,
                                            lambda index: self.colorByTrackChanged.emit(index == 1))
        self._settle = QTimer(self)
        self._settle.setSingleShot(True)
        self._settle.setInterval(SETTLE_MS)
        self._settle.timeout.connect(self._settled)
        self._saved_edits = 0
        self.set_frame(None)
        self.set_save_state(0, False)

    def _section(self, title: str, words: tuple[str, ...], key: str, tip: str, chosen) -> list[QAction]:
        """A titled section of the View menu: one entry per choice, the first current, each naming the section's key."""
        menu = self._view_menu
        if menu.actions():
            menu.addSeparator()
        # The title is a label of its own: ``QMenu.addSection`` draws only a separator in the app's style (Fusion does not
        # support section titles), which left the two groups unnamed.
        heading = QWidgetAction(menu)
        heading.setText(title)
        label = text_roles.eyebrow(title)
        label.setObjectName(VIEW_SECTION_NAME)
        label.setContentsMargins(theme.Spacing.md, theme.Spacing.xs, theme.Spacing.md, 0)
        heading.setDefaultWidget(label)
        heading.setEnabled(False)
        menu.addAction(heading)
        actions = []
        for index, text in enumerate(words):
            action = QAction(menu)
            # The key in the menu's shortcut column, written after a tab: a real ``QAction`` shortcut would be a second binding
            # of the key the canvas already answers, and two entries sharing one key make it ambiguous (Qt then eats it).
            mark_current(action, f"{text}\t{key}", index == 0)
            action.setToolTip(tip)
            action.triggered.connect(lambda _c=False, i=index, group=actions, fire=chosen: self._choose(group, i, fire))
            menu.addAction(action)
            actions.append(action)
        return actions

    def _choose(self, group: list[QAction], index: int, fire) -> None:
        current = next((i for i, a in enumerate(group) if is_current(a)), -1)
        if index == current:
            return
        self._mark(group, index)
        fire(index)

    @staticmethod
    def _mark(group: list[QAction], index: int) -> None:
        for i, action in enumerate(group):
            mark_current(action, action.text(), i == index)


    # ── what the editor sets ────────────────────────────────────────────────────────────────────────────────

    def set_tools(self, widget: QWidget) -> None:
        """Put the tools' clusters (the editor's tool row) in this row, after the chips and before Undo."""
        widget.setParent(self)
        self._lay.insertWidget(self._tools_at, widget, 0, Qt.AlignVCenter)
        self._lay.insertSpacing(self._tools_at + 1, theme.Spacing.sm)
        self._tools = widget

    def cluster_titles(self) -> list[QWidget]:
        """The clusters' titles (*MASK*, *LINKS*), which the row leaves out when it is too narrow for them."""
        tools = getattr(self, "_tools", None)
        return [] if tools is None else [w for w in tools.findChildren(QWidget) if w.property(CLUSTER_TITLE)]

    def segments(self) -> list:
        """The tool segments in the row, whose key letters are the second thing a narrow row leaves out."""
        tools = getattr(self, "_tools", None)
        return [] if tools is None else tools.findChildren(ToolSegment)

    def _extras(self) -> tuple[int, int]:
        """The width the titles and the key letters add to the row now (each counted only while it is shown)."""
        titles = sum(t.sizeHint().width() + theme.Spacing.sm for t in self.cluster_titles() if not t.isHidden())
        keys = sum(s.key_saving() for s in self.segments() if s.key_shown())
        return titles, keys

    def minimumSizeHint(self) -> QSize:  # noqa: N802 — Qt naming
        # the narrowest row: neither the clusters' titles nor the key letters, which the tooltips still name
        hint = super().minimumSizeHint()
        return QSize(hint.width() - sum(self._extras()), hint.height())

    def resizeEvent(self, event) -> None:  # noqa: N802 — Qt naming
        super().resizeEvent(event)
        self._fit()

    def event(self, event) -> bool:
        handled = super().event(event)
        if event.type() == QEvent.LayoutRequest:
            self._fit()                       # again once the letters' change has reached the layout's cached sizes
        return handled

    def _fit(self) -> None:
        segments, titles = self.segments(), self.cluster_titles()
        shown_titles, shown_keys = self._extras()
        bare = super().minimumSizeHint().width() - shown_titles - shown_keys
        all_titles = sum(t.sizeHint().width() + theme.Spacing.sm for t in titles)
        all_keys = sum(s.key_saving() for s in segments)
        # the key letters go last: first the titles leave, then the letters (row U65's narrow steps)
        keys = self.width() >= bare + all_keys
        show_titles = keys and self.width() >= bare + all_keys + all_titles
        changed = any(s.key_shown() != keys for s in segments) or any(t.isHidden() == show_titles for t in titles)
        for segment in segments:
            segment.set_key_shown(keys)
        for title in titles:
            if title.isHidden() == show_titles:
                title.setVisible(show_titles)
        if changed:
            self._resize_now()

    def _resize_now(self) -> None:
        """Drop the cached sizes from the segments up to this row at once, so the window's minimum follows the letters and
        titles now rather than at the next event loop pass (a resize in between would be held to the stale minimum)."""
        tools = getattr(self, "_tools", None)
        clusters = [] if tools is None else tools.findChildren(ToolCluster)
        holders = [*clusters, *(c.parentWidget() for c in clusters if c.parentWidget() is not tools)]
        holders += [] if tools is None else [tools]
        for widget in [*holders, self]:
            if widget.layout() is not None:
                widget.layout().invalidate()
            widget.updateGeometry()

    def set_heading(self, text: str) -> None:
        self._heading.setText(text)

    def set_frame(self, timepoint: str | None, index: int = -1, count: int = 0, z_note: str = "") -> None:
        self._frame.setText(hc.frame_chip(timepoint, index, count))
        self._frame.setToolTip(z_note)

    def set_save_state(self, edits: int, refused: bool) -> None:
        text, tone = hc.save_state(edits, refused)
        self._save.setText(text)
        if tone == "done" and edits == self._saved_edits and self._save.tone() == "settled":
            tone = "settled"                           # nothing new was saved: the dot stays settled
        elif tone == "done":
            self._settle.start()
        self._saved_edits = edits
        self._save.setTone(tone)

    def _settled(self) -> None:
        if self._save.tone() == "done":
            self._save.setTone("settled")

    def set_editing(self, on: bool) -> None:
        """Show the Edit switch pressed in (*on*) or out, without emitting."""
        blocked = self._edit.blockSignals(True)
        try:
            self._edit.setChecked(on)
        finally:
            self._edit.blockSignals(blocked)

    def set_edit_blocked(self, reason: str | None) -> None:
        """Disable the Edit switch with *reason* as its tooltip (``None``: enabled, with its own tooltip)."""
        self._edit.setEnabled(reason is None)
        self._edit.setToolTip(reason or hc.EDIT_TIP)

    def set_colour_by_track(self, on: bool) -> None:
        """Mark the color mode the outlines are in (without emitting)."""
        self._mark(self._color_actions, 1 if on else 0)

    def set_equal_frames(self, on: bool) -> None:
        """Mark the layout the strip is in (without emitting)."""
        self._mark(self._layout_actions, 1 if on else 0)

    # ── what tests read ─────────────────────────────────────────────────────────────────────────────────────

    def heading_text(self) -> str:
        return self._heading.text()

    def frame_text(self) -> str:
        return self._frame.text()

    def frame_chip(self) -> StatusChip:
        return self._frame

    def save_chip(self) -> StatusChip:
        return self._save

    def save_text(self) -> str:
        return self._save.text()

    def save_tone(self) -> str:
        return self._save.tone()

    def view_button(self):
        return self._view

    def edit_button(self):
        return self._edit

    def view_menu(self):
        return self._view_menu

    def layout_actions(self) -> list[QAction]:
        return list(self._layout_actions)

    def color_actions(self) -> list[QAction]:
        return list(self._color_actions)
