"""The Groups card: the plate the export groups are painted on, the list of group cards, and the edits they make.

Functions over a panel. The state they edit is the panel's: ``_groups`` and ``_active_grp``, ``_auto_named_group_ids``
(the groups whose name follows their members) and the drag in progress (``_drag_adding``, ``_drag_visited``). The
plate's three gestures and the two Quick setup rows are the panel's own methods, because Qt signals connect to them."""

from __future__ import annotations

from widgets.color_mark import ColorMark
from widgets.overflow_row import OverflowRow
from ui import theme
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QMenu,
    QToolButton,
    QMessageBox,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)
from widgets.plate_geometry import PLATE_ALIGNMENT, apply_plate_geometry
from widgets.well_plate_selector import WellPlateSelector
from review.features.batch_export._common import (
    WELL_COLORS,
    BarGroup,
    _PLATE_COLS,
    _PLATE_ROWS,
    ask_name_dialog,
    _clear_layout_helper,
)
from review.features.batch_export import controls
from ui.controls.build import render_actions
from ui import buttons
from ui import text_roles
from review.domain.plot_members import plot_replicate_sets_loaded
from widgets.notice import Notice


def build_group_commands(panel) -> tuple[QWidget, ...]:
    """The Groups card's heading: a quiet Clear all, a quiet Quick setup menu, and Add group. Clear all is kept
    apart from Add group by the menu between them, so it is not pressed for its neighbour. Groups autosave to
    the dataset's persistence.json, so there is no Save or Load."""
    clear, add = render_actions([spec for spec in controls.SPECS if spec.id in ("clear_all", "add_group")],
                                panel._cmd_binder)
    # A menu button draws one arrow: the theme's shared chevron, through ``hasMenu`` (CLAUDE.md §7.12).
    qs_btn = buttons.tool_button(panel, buttons.QUIET)
    qs_btn.setText("Quick setup")
    qs_btn.setPopupMode(QToolButton.InstantPopup)
    qs_btn.setProperty("hasMenu", True)
    qs_menu = QMenu(qs_btn)
    qs_btn.setMenu(qs_menu)
    qs_menu.addAction("One group per row  (row A = all A wells, \u2026)", panel._quick_by_row)
    qs_menu.addAction("One group per column  (column 01 = all column-01 wells, \u2026)", panel._quick_by_col)
    panel._vsel_add_quick_setup_menu(qs_menu)
    return clear, qs_btn, add


def build_group_editor(panel, layout: QVBoxLayout) -> None:

    layout.addWidget(text_roles.help_text(
        "Drag wells onto the plate to add them to the selected group, or add every well holding a "
        "sample-variable value."))
    panel._build_variable_select_row(layout)

    # The app's plate control, in its "paint" selection model: the plate
    # reports the press/drag/release gesture and this panel applies it to
    # the active group. It owns no selection of its own, because export
    # group membership is not a set of clicked wells — dropping one well
    # can pull in the replicate set it belongs to, and several groups
    # overlap on the same plate with the last one winning the colour.
    #
    # This used to be 96 flat 28x22px QPushButtons in a QGridLayout, with
    # each one's mousePressEvent/mouseMoveEvent/mouseReleaseEvent
    # reassigned to this panel's methods (enabled buttons swallow mouse
    # events, so the container's handlers never fired). Rectangles on a
    # grid do not read as a plate, and this was the one well grid in the
    # app that shared nothing with the others.
    panel._map_plate = WellPlateSelector()
    # "editor", not "rail": the rail role is exempt from the size caps
    # because Review's left-rail picker is the app's primary interaction
    # surface and scales to whatever width the rail gives it. This plate
    # sits in a panel above a group list, and uncapped it reserves a card
    # as tall as heightForWidth allows — 389px against the old grid's 212,
    # taking 164px from the group list in the side-by-side layout, with the
    # grid floating in the middle of a mostly-empty card.
    apply_plate_geometry(panel._map_plate, role="editor")
    panel._map_plate.setSelectionModel("paint")
    panel._map_plate.setColoredWellsLit(True)
    panel._map_plate.wellPaintPressed.connect(panel._plate_press)
    panel._map_plate.wellPaintDragged.connect(panel._plate_dragged)
    panel._map_plate.paintDragFinished.connect(panel._plate_release)
    # Headers stay inert. The panel's only row/column action ("One group
    # per row / column") replaces every existing group, so putting it on a
    # header click would make a stray click on the plate's edge destroy the
    # groups the user had built.
    panel._map_plate.setRowColumnSelectable(False)
    layout.addWidget(panel._map_plate, 0, PLATE_ALIGNMENT)

    panel._grp_scroll = QScrollArea()
    panel._grp_scroll.setFrameShape(QFrame.NoFrame)
    panel._grp_scroll.setWidgetResizable(True)
    panel._grp_inner = QWidget()
    panel._grp_inner_layout = QVBoxLayout(panel._grp_inner)
    panel._grp_inner_layout.setContentsMargins(0, 0, 0, 0)
    panel._grp_inner_layout.addStretch(1)
    panel._grp_scroll.setWidget(panel._grp_inner)
    layout.addWidget(panel._grp_scroll, 1)


def all_well_tokens(panel) -> list[str]:
    """Every plate position, so a colour map can clear the ones no group
    owns as well as set the ones that do."""
    return [f"{row}{col}" for row in _PLATE_ROWS for col in _PLATE_COLS]


def active_group(panel) -> BarGroup | None:
    if 0 <= panel._active_grp < len(panel._groups):
        return panel._groups[panel._active_grp]
    return None


def default_group_name(panel, grp: BarGroup) -> str:
    labels = [r.name for r in grp.members]
    labels.extend(grp.solo_wells)
    if not labels:
        return "New Group"
    return ", ".join(labels)


def refresh_auto_group_name(panel, grp: BarGroup | None) -> None:
    if grp is None:
        return
    if id(grp) in panel._auto_named_group_ids:
        grp.name = default_group_name(panel, grp)


def apply_drag(panel, tok: str) -> None:
    if tok in panel._drag_visited:
        return
    panel._drag_visited.add(tok)
    grp = active_group(panel)
    if grp is None or tok not in panel._ctx.state.dataset.well_paths:
        return
    rset = next((r for r in plot_replicate_sets_loaded(panel._ctx) if tok in r.wells), None)
    if rset is not None:
        # Membership is tested by *name*, not by object identity.
        # ``rep_sets_loaded`` builds a fresh ``ReplicateSet`` on every call
        # and the class has no ``__eq__``, so ``rset in grp.members`` was
        # always False: dragging across two wells of one sample appended
        # that sample twice (the group then exports the condition twice),
        # and dragging a sample back off a group removed nothing at all.
        # The name is already the identity key everywhere else — it is what
        # ``_saved_groups.serialize_groups`` persists and what hydration matches on.
        existing = next((m for m in grp.members if m.name == rset.name), None)
        if panel._drag_adding:
            if existing is None:
                grp.members.append(rset)
        elif existing is not None:
            grp.members.remove(existing)
    else:
        if panel._drag_adding:
            if tok not in grp.solo_wells:
                grp.solo_wells.append(tok)
        else:
            if tok in grp.solo_wells:
                grp.solo_wells.remove(tok)
    refresh_auto_group_name(panel, grp)
    refresh_single_btn(panel, tok)


def group_color(panel, index: int) -> str:
    """Distinct palette colour for export group *index*.

    Export groups are coloured by their position in the group list, NOT by
    their wells' plate rank — otherwise two groups spanning the same columns
    get the same hue (well-position ranking is column-based). Group-index
    colouring guarantees each group a distinct colour in the plate map,
    group-card dot, and member chips.
    """
    return WELL_COLORS[index % len(WELL_COLORS)]


def refresh_single_btn(panel, tok: str) -> None:
    """Repaint one well mid-drag, without the whole-plate pass.

    A drag can cross dozens of wells, and each one only changes its own
    colour; ``_refresh_map`` runs once at the end of the gesture.
    """
    if tok not in panel._ctx.state.dataset.well_paths:
        return
    # Last group containing the well wins, matching _refresh_map.
    owner = next((gi for gi in range(len(panel._groups) - 1, -1, -1)
                  if tok in panel._groups[gi].wells), None)
    panel._map_plate.setWellColor(
        tok, group_color(panel, owner) if owner is not None else None)
    # The ring says "in the group being edited", so it has to move with the
    # colour. Left to the end-of-gesture ``_refresh_map``, a well dragged
    # out of the active group would sit ringed but uncoloured for the rest
    # of the drag.
    grp = active_group(panel)
    panel._map_plate.setWellRing(tok, bool(grp is not None and tok in grp.wells))


def refresh_map(panel) -> None:
    avail = set(panel._ctx.state.dataset.well_paths.keys())
    tok_color: dict[str, str] = {}
    for gi, grp in enumerate(panel._groups):
        c = group_color(panel, gi)
        for w in grp.wells:
            tok_color[w] = c   # last group wins — matches the main-viewer plates
    active_wells: set = set()
    grp = active_group(panel)
    if grp:
        for w in grp.wells:
            active_wells.add(w)
    # Wells the dataset does not have are disabled rather than tinted grey
    # by hand — the plate already draws an absent well as an empty socket,
    # and a disabled well ignores the paint gesture for free.
    # ``sorted(avail)``, never ``or None`` — ``None`` means "all 96
    # enabled", so a dataset with no wells at all would render a full plate
    # of live-looking wells that silently reject every click, instead of 96
    # empty sockets.
    panel._map_plate.setEnabledWells(sorted(avail))
    panel._map_plate.setWellColors(
        {tok: tok_color.get(tok) for tok in all_well_tokens(panel)})
    # The active group's wells carry an accent ring on top of their group
    # colour: which group you are editing is a different question from
    # which group a well is in, so it gets its own channel rather than
    # overloading the fill.
    panel._map_plate.setWellRings(sorted(active_wells & avail))


def clear_layout(panel, layout) -> None:
    _clear_layout_helper(layout)


def refresh_group_list(panel) -> None:
    # Groups changed → mirror them into persistence.json (no-op while the
    # panel is still building or hydrating from disk).
    panel._persist_groups()
    binder = getattr(panel, "_cmd_binder", None)
    if binder is not None:
        binder.refresh()        # Clear all is offered while there is a group
    # Remove everything except the trailing stretch
    while panel._grp_inner_layout.count() > 1:
        item = panel._grp_inner_layout.takeAt(0)
        w = item.widget()
        if w is not None:
            w.deleteLater()
        else:
            inner = item.layout()
            if inner is not None:
                clear_layout(panel, inner)

    if not panel._groups:
        panel._grp_inner_layout.insertWidget(0, Notice(
            "No export groups yet.", "Add one, or use Quick setup."))
        refresh_map(panel)
        return

    for gi, grp in enumerate(panel._groups):
        card = build_group_card(panel, gi, grp)
        panel._grp_inner_layout.insertWidget(gi, card)

    refresh_map(panel)


def build_group_card(panel, gi: int, grp: BarGroup) -> QWidget:
    is_sel = (gi == panel._active_grp)
    color = group_color(panel, gi)
    card = QFrame()
    card.setFrameShape(QFrame.StyledPanel)
    # The selected group is marked by a property the application sheet draws (``_group_card_qss``); the group's
    # own colour is its dot and its chips, painted below.
    card.setObjectName("ExportGroupCard")
    card.setProperty("selected", bool(is_sel))
    card_layout = QVBoxLayout(card)
    card_layout.setContentsMargins(theme.Spacing.xs, theme.Spacing.xs, theme.Spacing.xs, theme.Spacing.xs)

    hdr = QHBoxLayout()
    hdr.addWidget(ColorMark(color, shape="dot"))
    hdr.addWidget(text_roles.body(grp.name))
    n_mem, n_sol = len(grp.members), len(grp.solo_wells)
    parts = []
    if n_mem:
        parts.append(f"{n_mem} set{'s' if n_mem != 1 else ''}")
    if n_sol:
        parts.append(f"{n_sol} solo well{'s' if n_sol != 1 else ''}")
    if not parts:
        parts = ["empty"]
    hdr.addWidget(text_roles.help_text(", ".join(parts)))
    hdr.addStretch(1)
    # Quiet commands, as a list row's are (ARCHITECTURE.md §8, *The pages*): Rename… asks for the new name first.
    # One shared row (``widgets.overflow_row``): in a narrow panel they are a ⋯ menu rather than pushing the
    # group's name off its card.
    commands = OverflowRow(card, right=True)
    commands.add(buttons.quiet("Rename\u2026", on_click=lambda i=gi: rename_group(panel, i)))
    commands.add(buttons.quiet("Clear", on_click=lambda i=gi: clear_group(panel, i)))
    hdr.addWidget(commands)
    hdr.addWidget(buttons.icon_button("x", "Delete this export group", on_click=lambda i=gi: delete_group(panel, i)))
    card_layout.addLayout(hdr)

    if grp.members or grp.solo_wells:
        for rset in grp.members:
            mrow = QHBoxLayout()
            mrow.addWidget(ColorMark(color, shape="text", text=f"[{rset.name}]"))
            for w in rset.wells:
                mrow.addWidget(ColorMark(color, shape="chip", text=w))
            if is_sel:
                mrow.addWidget(buttons.icon_button("minus", "Take this replicate set out of the group", on_click=lambda g=gi, r=rset: remove_member(panel, g, r)))
            mrow.addStretch(1)
            card_layout.addLayout(mrow)
        for w in grp.solo_wells:
            srow = QHBoxLayout()
            srow.addWidget(ColorMark(color, shape="text", text=f"[solo] {w}"))
            if is_sel:
                srow.addWidget(buttons.icon_button("minus", "Take this well out of the group", on_click=lambda g=gi, wl=w: remove_solo(panel, g, wl)))
            srow.addStretch(1)
            card_layout.addLayout(srow)

    def _on_click(_event, _idx=gi):
        select_group(panel, _idx)
    card.mousePressEvent = _on_click
    return card


def select_group(panel, idx: int) -> None:
    panel._active_grp = idx
    refresh_group_list(panel)


def add_group(panel) -> None:
    grp = BarGroup("New Group")
    panel._groups.append(grp)
    panel._auto_named_group_ids.add(id(grp))
    refresh_auto_group_name(panel, grp)
    panel._active_grp = len(panel._groups) - 1
    refresh_group_list(panel)


def rename_group(panel, idx: int) -> None:
    if 0 <= idx < len(panel._groups):
        name = ask_name_dialog(
            panel, title="Rename group", prompt="Group name:",
            default=panel._groups[idx].name,
        )
        if name:
            grp = panel._groups[idx]
            grp.name = name
            panel._auto_named_group_ids.discard(id(grp))
            panel._vsel_forget_name(grp)
            refresh_group_list(panel)


def clear_group(panel, idx: int) -> None:
    if 0 <= idx < len(panel._groups):
        grp = panel._groups[idx]
        grp.members.clear()
        grp.solo_wells.clear()
        refresh_auto_group_name(panel, grp)
        refresh_group_list(panel)


def delete_group(panel, idx: int) -> None:
    if 0 <= idx < len(panel._groups):
        grp = panel._groups.pop(idx)
        panel._auto_named_group_ids.discard(id(grp))
        panel._vsel_forget_name(grp)
        panel._active_grp = min(panel._active_grp, len(panel._groups) - 1)
        refresh_group_list(panel)


def clear_all_groups(panel) -> None:
    if not panel._groups:
        return
    ret = QMessageBox.question(
        panel, "Clear all groups?",
        f"Remove all {len(panel._groups)} group(s)?",
        QMessageBox.Yes | QMessageBox.No,
    )
    if ret == QMessageBox.Yes:
        panel._groups.clear()
        panel._auto_named_group_ids.clear()
        panel._vsel_value_names().clear()
        panel._active_grp = -1
        panel._vsel_say("")
        refresh_group_list(panel)


def remove_member(panel, grp_idx: int, rset) -> None:
    if 0 <= grp_idx < len(panel._groups):
        grp = panel._groups[grp_idx]
        if rset in grp.members:
            grp.members.remove(rset)
        refresh_auto_group_name(panel, grp)
        refresh_group_list(panel)


def remove_solo(panel, grp_idx: int, well: str) -> None:
    if 0 <= grp_idx < len(panel._groups):
        grp = panel._groups[grp_idx]
        if well in grp.solo_wells:
            grp.solo_wells.remove(well)
        refresh_auto_group_name(panel, grp)
        refresh_group_list(panel)
