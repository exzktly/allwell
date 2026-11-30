"""The two reset commands and the scope-picker dialog behind one of them.

Qt builders only: what each scope actually clears lives in
``review/persistence/reset_scopes.py``, which is where a new scope should
be added. This module turns the scope table into a checklist and reports what
ran, so the dialog can never list a scope the reset does not implement.

* :func:`prompt_reset_view` — the title bar's circular arrow.
* :func:`prompt_reset_analysis` — the title bar's trash can.
"""

from __future__ import annotations

import logging

from PySide6.QtWidgets import QDialog, QMessageBox

from review.persistence.reset_scopes import ANALYSIS_SCOPES, clear_analysis, reset_view
from ui import dialog_chrome, text_roles
from ui.controls import spec as k
from ui.controls.binding import Binder
from ui.controls.build import render_actions, render_rows
from ui.controls.spec import ControlSpec, Placement
from ui.dialog_checklist import Entry, OptionRows, initial_values, specs_for, ticked
from ui.dialog_store import DialogState
from widgets.card import Card

_logger = logging.getLogger("review")

NOTHING_TICKED = "Tick at least one item to discard."


def prompt_reset_view(ctx) -> bool:
    """Confirm and reset the whole view tier. Returns ``True`` when it ran.

    One confirmation and no scope picker: nothing in this tier is a scientific
    decision, so there is no sub-selection worth offering.
    """
    resp = QMessageBox.question(
        ctx.window,
        "Reset view?",
        "This returns the view to how a freshly-opened dataset looks:\n\n"
        "  • selected wells and group visibility\n"
        "  • fold-change scopes\n"
        "  • per-tab controls, plot options, and draw order\n"
        "  • figure style and axis preferences\n"
        "  • heatmap arrangement, Multivariate configuration, Image Table grid\n\n"
        "Your sample definitions, gating, curation, and data files are left "
        "alone.\n\nContinue?",
        QMessageBox.Yes | QMessageBox.No,
        QMessageBox.No,
    )
    if resp != QMessageBox.Yes:
        return False
    reset_view(ctx)
    ctx.notify.set_status("View reset.")
    return True


class ResetAnalysisDialog(QDialog):
    """Checklist of analysis scopes, all ticked by default.

    Built from ``ANALYSIS_SCOPES`` rather than a hand-written list so a scope
    added to the table appears here automatically — the drift this whole
    change exists to remove starts with a dialog that lists one thing and a
    command that clears another.
    """

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Reset analysis")
        self.setModal(True)
        self._entries = [Entry(scope.key, scope.title, scope.detail) for scope in ANALYSIS_SCOPES]
        self.state = DialogState(initial_values(self._entries, "reset")).attach(self)
        self.binder = Binder(self.state)
        layout = dialog_chrome.frame(self, "Reset analysis")

        intro = text_roles.help_text(
            "Choose what to discard. Each item is cleared everywhere it is "
            "saved, and the dataset is reloaded afterwards. Your image and CSV "
            "files are never touched.",
            self,
        )
        layout.addWidget(intro)

        card = Card("What to discard", self)
        render_rows(OptionRows(card, card.body(), [e.detail for e in self._entries]),
                    specs_for(self._entries, "reset", "What to discard"), self.binder)
        layout.addWidget(card)
        layout.addStretch(1)

        # Reset discards what cannot be got back, so it is the destructive kind (red text) and never the default: Enter
        # does not discard. It still ends the row, where the primary goes. Greyed, with its reason, when nothing is
        # ticked: an empty reset that reports success is indistinguishable from one that silently failed.
        entries = self._entries
        reset, cancel = render_actions([
            ControlSpec(id="reset", kind=k.ACTION, label="Reset", place=Placement(k.DIALOG_FOOT),
                        button=k.DESTRUCTIVE, disabled=lambda s: None if ticked(s, entries, "reset") else NOTHING_TICKED,
                        on_press=lambda s: s.accept()),
            ControlSpec(id="cancel", kind=k.ACTION, label="Cancel", place=Placement(k.DIALOG_FOOT),
                        button=k.DEFAULT, on_press=lambda s: s.reject())], self.binder)
        self._footer = dialog_chrome.footer(self, reset, cancel)
        reset.setDefault(False)
        layout.addWidget(self._footer)
        footer = self._footer
        self.binder.after_refresh(lambda: footer.setDisabledReason(NOTHING_TICKED))
        self._reset_btn, self._cancel_btn = reset, cancel
        self.binder.refresh()
        dialog_chrome.fit_to_content(self, width=520)

    def selected_keys(self) -> list[str]:
        """Keys of the ticked scopes, in table order."""
        return ticked(self.state, self._entries, "reset")


def prompt_reset_analysis(ctx, *, reload_after=None) -> list[str]:
    """Ask which analysis scopes to clear, clear them, and reload.

    *reload_after* is called with no arguments once the clears have run; the
    shell passes its dataset-reload callable. Returns the scope keys that
    actually completed — which is not necessarily what was ticked, since a scope
    that raises is logged and skipped so the others still run.
    """
    if not ctx.state.dataset.data_dir:
        QMessageBox.information(
            ctx.window, "No dataset", "Load a dataset before resetting.")
        return []

    dialog = ResetAnalysisDialog(ctx.window)
    if dialog.exec() != QDialog.Accepted:
        return []
    keys = dialog.selected_keys()
    if not keys:
        return []

    done = clear_analysis(ctx, keys)
    if reload_after is not None:
        try:
            reload_after()
        except Exception:
            _logger.exception("reset: reloading the dataset failed")

    titles = [s.title for s in ANALYSIS_SCOPES if s.key in done]
    if not titles:
        ctx.notify.set_status("Reset failed — see the log for details.")
    elif len(titles) == len(keys):
        ctx.notify.set_status(f"Reset: {', '.join(titles).lower()}.")
    else:
        # Never report a partial reset as a whole one: the user has to know
        # which of the things they ticked are still on disk.
        missed = [s.title for s in ANALYSIS_SCOPES
                  if s.key in keys and s.key not in done]
        ctx.notify.set_status(
            f"Reset: {', '.join(titles).lower()}. FAILED: "
            f"{', '.join(missed).lower()} — see the log.")
    return done
