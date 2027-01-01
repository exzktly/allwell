"""QC Triage's six commands as specs (``ui.controls``): each acts on the findings selected in the table, and is offered
only when at least one selected finding supports it — a greyed command says what to select (CLAUDE.md §7.6).

``tab_view.build_triage_subtab`` renders the specs into the button row under the table and one
:class:`ui.controls.binding.Binder` keeps them on the table's selection. :class:`TriageStore` holds the table's rows
and selection (set by the tab as the table is filled and as the selection moves) and does what each command does.
It has no state paths: the commands hold no value.
"""

from __future__ import annotations

from collections.abc import Callable

from ui.controls import spec as k
from ui.controls.spec import ControlSpec

from . import collect as tc
from . import controller as tcc

NEEDS_ONE_WELL = "Select one finding that names a well."
NEEDS_EXCLUDABLE = "Select a finding whose field can be excluded and is not excluded already."
NEEDS_OPEN = "Select a finding that has not been accepted or excluded."
NEEDS_DECIDED = "Select an accepted finding, or an excluded field."
NEEDS_RERUN = "Select findings on wells that can be re-segmented."
NEEDS_ANCHOR = "Select one finding that an anchor can fix."


class TriageStore:
    """The triage table's rows and selection, and what each command does with them."""

    def __init__(self, ctx) -> None:
        self.ctx = ctx
        #: Set by the tab: the findings selected in the table, and a redraw of the table.
        self.selected: Callable[[], list] = lambda: []
        self.refresh_table: Callable[[], None] = lambda: None

    def states(self) -> tuple[list, list]:
        sel = self.selected()
        return sel, [tc.row_state(self.ctx, r) for r in sel]

    # ── what the commands offer ─────────────────────────────────────────────
    def can_open(self) -> bool:
        sel = self.selected()
        return len(sel) == 1 and bool(sel[0].well)

    def can_exclude(self) -> bool:
        sel, states = self.states()
        return any(r.can_exclude and s != tc.STATE_EXCLUDED for r, s in zip(sel, states, strict=True))

    def can_accept(self) -> bool:
        return tc.STATE_OPEN in self.states()[1]

    def can_reopen(self) -> bool:
        return any(s != tc.STATE_OPEN for s in self.states()[1])

    def can_rerun(self) -> bool:
        return bool(tc.rerun_wells(self.selected()))

    def can_anchor(self) -> bool:
        sel = self.selected()
        return len(sel) == 1 and sel[0].can_anchor

    # ── the commands ────────────────────────────────────────────────────────
    def read(self, path: str):
        raise KeyError(path)

    def write(self, path: str, value) -> None:
        raise KeyError(path)

    def open_field(self) -> None:
        sel = self.selected()
        if sel and not tcc.open_field(self.ctx, sel[0]):
            self.ctx.notify.set_status("Image Browser is not part of this build.")

    def exclude(self) -> None:
        # heavy: would load PySide6
        from review.core.ui_helpers import ask_name_dialog

        reason = ask_name_dialog(self.ctx.window, title="Exclude field",
                                 prompt="Why are these fields being excluded?", default="")
        if not reason:
            return
        n = tcc.exclude_fields(self.ctx, self.selected(), reason)
        self.ctx.notify.set_status(f"Excluded {n} field(s): {reason}.")
        self.refresh_table()

    def accept(self) -> None:
        n = tcc.accept(self.ctx, self.selected())
        self.ctx.notify.set_status(f"Accepted {n} finding(s).")
        self.refresh_table()

    def reopen(self) -> None:
        n = tcc.reopen(self.ctx, self.selected())
        self.ctx.notify.set_status(f"Reopened {n} finding(s).")
        self.refresh_table()

    def rerun(self) -> None:
        wells = tcc.rerun_wells(self.ctx, self.selected())
        if wells:
            self.ctx.notify.set_status(f"Analyze is set up to re-run {', '.join(wells)} — press Run there.")
        else:
            self.ctx.notify.set_status("Could not open Analyze for a rerun: this build has no Analyze "
                                       "pane, or this folder is not a dataset Analyze can open.")

    def anchor(self) -> None:
        sel = self.selected()
        if sel and not tcc.open_anchor(self.ctx, sel[0]):
            self.ctx.notify.set_status("Could not open Nanowells → Array: this build has no Nanowells page.")


def _action(id_, label, press, can, reason, tip):
    return ControlSpec(id=id_, kind=k.ACTION, label=label, place=k.card("Findings"), button=k.DEFAULT,
                       on_press=press, disabled=lambda s: None if can(s) else reason, tooltip=tip)


SPECS: tuple[ControlSpec, ...] = (
    _action("open", "Open in Segmentation", lambda s: s.open_field(), lambda s: s.can_open(), NEEDS_ONE_WELL,
            "Show this field in Image Browser → Segmentation."),
    _action("exclude", "Exclude field…", lambda s: s.exclude(), lambda s: s.can_exclude(), NEEDS_EXCLUDABLE,
            "Leave the selected fields out of every plot, statistic and export, with a reason. "
            "Reversible with Reopen."),
    _action("accept", "Accept", lambda s: s.accept(), lambda s: s.can_accept(), NEEDS_OPEN,
            "Mark the selected findings as seen and acceptable."),
    _action("reopen", "Reopen", lambda s: s.reopen(), lambda s: s.can_reopen(), NEEDS_DECIDED,
            "Undo Accept, and put excluded fields back."),
    _action("rerun", "Re-run wells…", lambda s: s.rerun(), lambda s: s.can_rerun(), NEEDS_RERUN,
            "Open Analyze set up to re-segment the selected wells from scratch, leaving every other well alone."),
    _action("anchor", "Set anchor…", lambda s: s.anchor(), lambda s: s.can_anchor(), NEEDS_ANCHOR,
            "Open this well's timepoint in Nanowells → Array with Set anchor on: click its central square, "
            "then re-run the well."),
)
