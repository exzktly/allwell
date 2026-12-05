"""Qt builder for the Validate & Repair Dataset page.

A dataset-folder picker, a **Check** / **Apply repairs** / **Complete this
run** button row, a live per-well health plate
(:class:`~datasets.validate.dashboard.ValidateDashboard`), and a findings
list with the raw scan log demoted to a collapsible checkbox — the same
Analyze-style status shape ``datasets/concatenate/view.py`` uses.

Pure view: it owns widgets and emits intent (``checkRequested``,
``applyRepairsRequested``, ``completeRunRequested``); the worker wiring lives
in :mod:`~datasets.validate.controller`.
"""

from __future__ import annotations


from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
    QWidget,
)

from datasets.core.tool_page import foot_row, tool_page
from datasets.core.log_panel import LogPanelMixin
from widgets.card import Card
from widgets.form_grid import FormGrid
from datasets.core.pending_inputs import RUN_WAITS, any_pending, apply_pending
from datasets.core.dataset_paths import preview_wells
from datasets.validate.dashboard import ValidateDashboard
from datasets.validate.validate_compute import DatasetReport, wells_needing_force
from datasets.validate.controls import CARD, DATASET, SPECS, ValidateStore
from datasets.validate.state import ValidateState
from ui.controls.binding import Binder
from ui.controls.build import render_actions, render_form






#: Each finding's severity as an icon from the drawn set and the ink it is drawn in — not a ✗ / ⚠ / ℹ glyph in
#: front of its words.
_SEVERITY_ICON = {"error": ("x", "danger"), "warning": ("alert-triangle", "warn"), "info": ("info", "text_secondary")}


def _finding_item(text: str, severity: str) -> QListWidgetItem:
    from widgets import icons
    item = QListWidgetItem(text)
    name, ink = _SEVERITY_ICON.get(severity, ("info", "text_secondary"))
    item.setIcon(icons.make_icon(name, 14, normal=ink, active=ink, disabled=ink))
    return item


class ValidatePage(LogPanelMixin, QWidget):
    """The Validate & Repair Dataset feature body."""

    checkRequested = Signal()
    applyRepairsRequested = Signal()
    completeRunRequested = Signal(str)
    queueRequested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._running = False
        self._state = ValidateState()
        self._binder = Binder(ValidateStore(
            self._state, apply_repairs=self.applyRepairsRequested.emit,
            complete_run=self.completeRunRequested.emit))
        self._build_ui()

    def _build_ui(self) -> None:
        # Wrap in a scroll area — see datasets/concatenate/view.py's
        # _build_ui for why (the dashboard's plate map used to render
        # illegibly small at the app's default window height).
        scroll, outer = tool_page(
            self, "Validate & Repair",
            "Check what an Analyze run actually finished, and repair the "
            "metadata a crashed or partial run can leave stale — never "
            "measurement data or images.",
            help_tip="A crash or partial run can leave pipeline_info.json advertising "
                     "more than out/ actually holds. Repairs touch only the "
                     "availability lists, stale cell overrides, and leftover staging "
                     "files.")

        card = Card(CARD, self)
        grid = FormGrid(card)
        card.body().addWidget(grid)
        outer.addWidget(card)
        self._dataset_field = render_form(grid, [DATASET], self._binder)["validate_dataset"].widget
        # The field owns what a path is (pending, refused); the state follows it, whoever set it.
        self._dataset_field.stateChanged.connect(lambda: setattr(self._state, "dataset", self._dataset_field.path()))
        self._dataset_field.changed.connect(self._on_dataset_changed)

        # The two follow-ups a check can offer sit between Add to queue and the primary Check, which is last
        # (the foot row, datasets/core/tool_page.py). Check is the first step and stays last all the same: every tool
        # page ends its foot row with its primary action, and moving one page's would make it the exception. What the
        # UX review (row U9) read as "the first step last" was a disabled Check drawn like the buttons beside it; a
        # disabled primary is edged in the accent now (ui/buttons.py), and the follow-ups stay greyed until a check
        # finds something they apply to (controls.py).
        follow_ups = render_actions(SPECS, self._binder)
        self._repair_btn, self._complete_btn = follow_ups
        self._action_row = foot_row(self, "Check", on_run=self.checkRequested, on_queue=self.queueRequested,
                                    queue_tip="Add this check to the Job Queue instead of running it now.",
                                    after=tuple(follow_ups))
        outer.addWidget(self._action_row)
        # The page's rows in cards, as the design language's tool page has them (datasets/core/tool_page.py).
        self._binder.refresh()

        self._build_status_section(outer)

    def _build_status_section(self, outer: QVBoxLayout) -> None:
        self.build_log_header(outer, "Findings", clear=False)

        self.dashboard = ValidateDashboard(self)
        # Not shown until a run actually starts — an idle status strip above
        # an empty log reads as "something is wrong" rather than "nothing
        # has happened yet". ValidateController reveals it in _run().
        self.dashboard.setVisible(False)
        outer.addWidget(self.dashboard)

        # Hidden until a check produces something to put in it. An empty
        # findings list is not a small widget: it carries a layout stretch and
        # a panel border, so before a check it drew a page-height bordered box
        # holding one line of text. That line said "Pick a dataset folder and
        # press Check", which stayed exactly as it was after the user picked
        # one — the single largest thing on the page, describing a step they
        # had already completed. Showing nothing says the same thing honestly
        # and takes no room; the run row above is where the state actually
        # reads (Check enables the moment the folder is valid, and the
        # dashboard appears beside it with the wells a check would cover).
        self._findings_list = QListWidget(self)
        self._findings_list.setObjectName("ValidateFindings")
        self._findings_list.setVisible(False)
        outer.addWidget(self._findings_list, 1)

        self.build_log_tail(outer, object_name="ValidateStatus",
                            placeholder="Log will appear here.", log_header="Raw log")
        # The same trailing stretch every other Datasets page carries, and for
        # the same reason: `QScrollArea.setWidgetResizable(True)` grows this
        # content widget to fill the viewport, and with the findings list and
        # the raw log both hidden nothing else in the column would absorb the
        # leftover height — the dashboard would, turning into a growing dead
        # zone below its own plate. A trailing stretch outranks every 0-stretch
        # item above it, so the slack collects as blank page background at the
        # bottom instead. The other five pages add theirs in _build_ui after
        # this section returns; Validate's belongs here, at the end of its own.
        outer.addStretch(1)

    # ── public API used by the controller ──────────────────────────────
    def dataset_path(self) -> str:
        return self._dataset_field.path()

    def set_dataset_path(self, path: str) -> None:
        # PathField.set_path() deliberately doesn't emit `changed` (only an
        # interactive Browse pick does), so a page populated this way —
        # QueueBridge.show_job is the only caller — never ran the handler that
        # enables "▶ Check" and paints the plate map. Selecting a queued
        # Validate job therefore filled in a perfectly valid dataset folder
        # and left the page inert: a disabled Check button that did nothing at
        # all when pressed, above a blank plate. Run the same handler an
        # interactive pick runs.
        self._dataset_field.set_path(path)
        self._on_dataset_changed()

    def clear_findings(self) -> None:
        self._hide_findings()

    def show_failure(self, message: str) -> None:
        """Replace the findings with why the check failed, and withdraw the
        offer to complete a run.

        A failed check used to reset the list to an empty state — which says
        nothing happened, directly under a red "Failed" headline and *next to a
        still-visible* "Complete this run in Analyze" button left over from an
        earlier successful check. That button then handed Analyze a dataset
        root whose sidecar had just proved unreadable, so the settings could
        not travel with it and the user landed on an Analyze tab that looked
        untouched. The failure is now what the list says, and the completion
        offer goes with the report it belonged to.
        """
        self._findings_list.clear()
        item = _finding_item(f"Check failed — {message}", "error")
        item.setFlags(item.flags() & ~Qt.ItemIsSelectable)
        self._findings_list.addItem(item)
        self._show_findings()
        self._state.clear()
        self._binder.refresh()

    def show_note(self, message: str) -> None:
        """Add a line to the findings list without disturbing what's there.

        For something the user must see that isn't a scan finding — the
        completion handoff reporting that a dataset's settings could not be
        read. Writing that to the raw log alone hid it: the log is behind a
        checkbox that is off by default.
        """
        item = QListWidgetItem(message)
        item.setFlags(item.flags() & ~Qt.ItemIsSelectable)
        self._findings_list.addItem(item)
        self._show_findings()

    def _hide_findings(self) -> None:
        """Empty the findings list and take it off the page entirely.

        There is no empty-state text: a placeholder here is a page-height
        bordered box saying one thing, and the only thing it had to say was
        an instruction the run row above already carries.
        """
        self._findings_list.clear()
        self._findings_list.setVisible(False)

    def _show_findings(self) -> None:
        """Reveal the list for the rows a caller is about to add to it."""
        self._findings_list.setVisible(True)

    def set_running(self, running: bool) -> None:
        self._running = running
        self._run_btn.setEnabled(not running and self._can_run())
        self._queue_btn.setEnabled(not running and self._inputs_ready())
        if running:
            # Only force-disable while starting a run — leave it alone on
            # stop, since show_report() (driven by the worker's `succeeded`,
            # which the QThread's own `finished` always fires after) has
            # already set the correct enabled state for the fresh report.
            self._state.repairable = False
        self._binder.refresh()
        self._run_btn.setText("Checking…" if running else "Check")
        # Locked for the run's duration — picking a new dataset mid-run would
        # let the running worker's report land against a path the user has
        # already moved on from (ValidateController._on_succeeded uses the
        # worker's own report.root, not this field, but the field itself must
        # not drift out from under the user while a scan is in flight).
        # setLocked(), not setEnabled(False) — see PathField.setLocked.
        self._dataset_field.setLocked(running)

    def show_report(self, report: DatasetReport) -> None:
        self._state.root = str(report.root)
        self._findings_list.clear()
        if not report.findings:
            item = QListWidgetItem("No issues found.")
            self._findings_list.addItem(item)
        for f in report.findings:
            self._findings_list.addItem(_finding_item(f.message, f.severity))
        self._show_findings()
        # A greyed button with findings still listed above it looks broken ("it found problems, why won't it fix
        # them?"): the spec's reason says whether it is "nothing to repair" or "can't repair this".
        self._state.repairable = report.repairable
        self._state.has_findings = bool(report.findings)
        # Missing (fov, timepoint) pairs are not the only thing a completion run fixes. A well with images and no
        # measurements CSV has no missing pairs at all — its own output archive covers them — yet it is the one
        # kind of well an incremental run can never repair on its own, so the offer has to be on screen for a
        # dataset whose only fault is that.
        self._state.needs_completion = (
            any(w.missing for w in report.wells) or bool(wells_needing_force(report))
        )
        self._binder.refresh()
        self._run_btn.setEnabled(self._can_run())
        self._run_btn.setToolTip(RUN_WAITS if self.has_pending_inputs() else "")
        self._queue_btn.setEnabled(self._inputs_ready())

    # ── internals ────────────────────────────────────────────────────────────
    def _inputs_ready(self) -> bool:
        return self._dataset_field.is_valid()

    def _can_run(self) -> bool:
        """Ready, and naming a dataset that exists now rather than one a
        queued job has still to write."""
        return self._inputs_ready() and not self.has_pending_inputs()

    def set_pending_inputs(self, pending: dict) -> None:
        """Show the dataset as the output of a queued job not yet run
        (``datasets.core.pending_inputs``); an empty dict clears it."""
        apply_pending({"dataset": self._dataset_field}, pending)
        self._on_dataset_changed()

    def has_pending_inputs(self) -> bool:
        return any_pending({"dataset": self._dataset_field})

    def input_fields(self) -> dict:
        """The dataset field an earlier queued job's output can fill."""
        return {"dataset": self._dataset_field}

    def _on_dataset_changed(self) -> None:
        self._run_btn.setEnabled(self._can_run())
        self._run_btn.setToolTip(RUN_WAITS if self.has_pending_inputs() else "")
        self._queue_btn.setEnabled(self._inputs_ready())
        self._state.clear()
        self._binder.refresh()
        self._hide_findings()
        self._update_status_preview()

    def _update_status_preview(self) -> None:
        # Reveals the plate once there's a real dataset to show, seeded with
        # its actual wells, instead of hiding until Check starts (an idle
        # status strip above an empty findings list used to read as "nothing
        # has happened yet" either way, so there was nothing lost by
        # answering the wells question as soon as it has a real answer).
        if self._running:
            return
        self.dashboard.reset()
        if not self._can_run():
            self.dashboard.setVisible(False)
            return
        wells = preview_wells(self.dataset_path())
        self.dashboard.set_wells(wells)
        self.dashboard.set_headline(f"Ready — {len(wells)} well(s) to check.")
        self.dashboard.setVisible(True)
