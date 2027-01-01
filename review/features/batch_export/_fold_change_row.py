"""The Plot form's fold change controls and its timepoint list: the widgets, and what the control combo offers.

Functions over a panel. The values are the panel's (``_fc_state`` reads them for a run)."""

from __future__ import annotations

from ui import theme
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QWidget,
)
from widgets.form_grid import FormGrid
from review.features.batch_export import controls
from review.features.batch_export._page import AttrRegistry, form_wide
from ui.controls.build import render_rows
from review.domain.control_ref import ControlRef

_FC_CTRL_COMBO_MIN_W = 160
# Pixel geometry for this module's controls. Named rather than written
# inline so the number is stated once and a reader can see what it sizes
# (ARCHITECTURE §8: never hardcode a pixel size at a call site).
_FC_BASELINE_COMBO_MIN_W = 160
_TP_LB_MIN_H = 120


def build_fold_change_widgets(panel, row: QHBoxLayout) -> None:
    """Append the Control + Baseline dropdowns to *row*.

    Two specs (``controls.FOLD_CHANGE_SPECS``) over the panel's own fold-change state — Control selects the
    well / replicate set whose mean each bar is divided by, Baseline picks a per-member reference timepoint, and
    *No control* / *No baseline* turns that axis off. The widgets are ``_fc_ctrl_combo`` and
    ``_fc_baseline_combo``; the run reads ``_fc_state()``, which is the same fields the controls write.
    """
    class _Inline:
        """A row of the form as a host for ``render_rows``: each control after its caption, in one line."""

        def add_row(panel, caption: str, *widgets: QWidget) -> QWidget:
            row.addWidget(QLabel(caption))
            for w in widgets:
                row.addWidget(w)
            return widgets[0]

    ctrl, baseline = controls.FOLD_CHANGE_SPECS
    render_rows(_Inline(), [ctrl], panel._cmd_binder, registry=AttrRegistry(panel))
    panel._fc_ctrl_combo.setMinimumWidth(_FC_CTRL_COMBO_MIN_W)
    render_rows(_Inline(), [baseline], panel._cmd_binder, registry=AttrRegistry(panel))
    panel._fc_baseline_combo.setMinimumWidth(_FC_BASELINE_COMBO_MIN_W)
    panel._cmd_binder.refresh()


def fc_control_entries(panel) -> list[tuple[str, object]]:
    """What the Control list offers beyond *No control*: ``(label, ControlRef)`` for each replicate set and solo
    well of the export groups (plate wells until there are groups), and the inherited per-sample entry first when
    that mode is in force — a statement about the panel's inherited state, not a mode the user can switch into."""
    # Replicate-set names and well tokens are tracked apart. One shared "seen" set made a solo well whose token
    # equalled a group name look like a duplicate of it, so the well vanished from the list entirely — the same
    # collision the plot tab's combo had.
    entries: list[tuple[str, object]] = []
    set_names: set = set()
    seen_wells: set = set()
    for grp in panel._groups_for_export() if hasattr(panel, "_groups_for_export") else panel._groups:
        for rset in grp.members:
            if rset.name and rset.name not in set_names:
                entries.append((rset.name, ControlRef.for_replicate_set(rset.name)))
                set_names.add(rset.name)
        for w in grp.solo_wells:
            if w and w not in seen_wells:
                ref = ControlRef.for_well(w)
                entries.append((ref.combo_text(disambiguate=w in set_names), ref))
                seen_wells.add(w)
    # Fall back to plate-loaded wells when no groups are defined yet — users may want to pick a control before
    # they've finished building the group editor.
    if not entries:
        for w in sorted((panel._ctx.state.dataset.well_paths or {})):
            entries.append((w, ControlRef.for_well(w)))
    return entries


def fc_per_sample_in_force(panel) -> bool:
    return str(panel._fc_control_mode or "single") == "per_sample" and bool(panel._fc_control_map)


def fc_control_value(panel):
    """The Control list's value: the inherited per-sample sentinel while that mapping is in force, else the one
    control (``None`` for no control)."""
    return panel._FC_PER_SAMPLE if fc_per_sample_in_force(panel) else panel._fc_control


def set_fc_control(panel, ref) -> None:
    """The state half of the Control list."""
    if ref is panel._FC_PER_SAMPLE:
        # Re-selecting the inherited mapping is not a control pick — it leaves the panel exactly as it was seeded.
        return
    panel._fc_vs_control_on = ref is not None
    panel._fc_control = ref
    # Naming one control here is a request for one control. Leaving the inherited per-sample mapping on would
    # ignore the pick silently — and clearing it also takes the per-sample entry out of the list.
    panel._fc_control_mode = "single"
    panel._fc_control_map = {}


def repopulate_fc_control_combo(panel) -> None:
    """Re-read the Control list (the groups changed, or a dataset opened after the panel was built)."""
    if getattr(panel, "_fc_ctrl_combo", None) is not None:
        panel._cmd_binder.refresh()


def build_timepoints_section(panel, form: FormGrid) -> None:
    """The Timepoints block: a multi-select list under an eyebrow, with quiet All and None above it (Bar,
    Scatter, Response). Under an eyebrow across the form, like the Axes block, rather than beside a label: a
    label beside a list this tall would sit at its middle."""
    form.add_eyebrow("Timepoints")

    class _Wide:
        def add_row(panel, _caption: str, *widgets: QWidget) -> QWidget:
            return form_wide(form, *widgets)

    render_rows(_Wide(), [controls.TIMEPOINTS_SPEC], panel._cmd_binder, registry=AttrRegistry(panel))
    panel._tp_lb.setMinimumHeight(_TP_LB_MIN_H)
    # A row's label is at its left and its box at its right edge (``widgets.check_row``): across the form's whole
    # width the two were ~750 px apart (UX review U22). The list keeps the inspector's width, where its rows were
    # drawn to be read; in phone layout the ceiling yields as every desk ceiling does.
    theme.hold_desk_ceiling(panel._tp_lb, theme.Metrics.dock_w)
    panel._cmd_binder.refresh()
