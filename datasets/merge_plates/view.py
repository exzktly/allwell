"""Qt builder for the Merge Plates page.

An equation-style dataset 1 + dataset 2 = destination row (the shared
:mod:`datasets.core.equation_row`, which Concatenate draws from too, with
this page's own labels and destination rule), a block-placement control for
remapping dataset 2's wells
onto free positions, and the usual Analyze-style status view (a live per-well
:class:`~datasets.merge_plates.dashboard.MergePlatesDashboard`, raw log
demoted to a collapsible checkbox).

Pure view: it owns widgets and emits intent (``runRequested``,
``openInReviewRequested``); the worker wiring lives in
:mod:`~datasets.merge_plates.controller`.
"""

from __future__ import annotations


from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from datasets.core.tool_page import cards, foot_row, tool_page
from ui import theme
from ui.controls import spec as k
from ui.controls.binding import Binder
from ui.controls.build import build_control, render_actions
from datasets.core.log_panel import LogPanelMixin
from util.well_token import canonical_well_label
from widgets._support import set_variant
from datasets.core.dataset_paths import destination_clash, preview_wells
from datasets.core.equation_row import build_equation_row
from datasets.core.pending_inputs import RUN_WAITS, any_pending, apply_pending
from datasets.merge_plates.dashboard import MergePlatesDashboard
from datasets.merge_plates.merge_plates_compute import MergePlatesError, block_shift_well_map, z_preview
from datasets.core.dataset_fields import promote_open_button
from datasets.merge_plates.controls import (
    DATASET1,
    DATASET2,
    DESTINATION,
    OPEN,
    REMAP,
    REMAP_ORIGIN,
    MergePlatesStore,
)
from datasets.merge_plates.state import MergePlatesState
from ui import text_roles


class MergePlatesPage(LogPanelMixin, QWidget):
    """The Merge Plates feature body."""

    runRequested = Signal()
    queueRequested = Signal()
    openInReviewRequested = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._running = False
        self._state = MergePlatesState()
        self._binder = Binder(MergePlatesStore(
            self._state, on_input_changed=self._on_input_changed,
            open_in_review=self.openInReviewRequested.emit))
        self._build_ui()

    def _build_ui(self) -> None:
        # Wrap in a scroll area — see datasets/concatenate/view.py's
        # _build_ui for why (the dashboard's plate map used to render
        # illegibly small at the app's default window height).
        scroll, outer = tool_page(
            self, "Merge Plates",
            "Join two different datasets along the well axis into one — the "
            "well-axis sibling of Concatenate Datasets, which joins the same dataset "
            "across time.",
            more="A well present in both is refused, not stitched: "
            "remap dataset 2's wells onto free positions first if they overlap.")

        self._build_equation_row(outer)
        self._build_remap_row(outer)

        # The foot row (datasets/core/tool_page.py): why it cannot run yet, Add to queue, the primary last.
        self._action_row = foot_row(self, "Merge", on_run=self.runRequested,
                                    on_queue=self.queueRequested, queue_tip="Add this run to the Job Queue instead of running it now.")
        outer.addWidget(self._action_row)
        # The page's rows in cards, as the design language's tool page has them (datasets/core/tool_page.py).
        cards(outer, ("Folders", 1, 2), ("Placement", 3, 5))

        self._build_status_section(outer)

        (self._open_btn,) = render_actions([OPEN], self._binder)
        outer.addWidget(self._open_btn, 0, Qt.AlignLeft)
        self._binder.refresh()

        # A trailing stretch outranks every 0-stretch item above it for any
        # leftover space the QScrollArea's content widget picks up filling
        # the viewport, so slack collects as blank page background below
        # everything instead of inflating the dashboard's own plate map (the
        # dashboard has no maximumHeight of its own, and with the raw log
        # hidden by default there was nothing else to absorb the growth).
        outer.addStretch(1)

    def _spec_field(self, spec, state_attr: str):
        """A path field rendered from *spec* and bound to the page's binder. The field owns what a path is (pending,
        refused); the state follows it, whoever set it (a Browse, a swap, a queued job)."""
        widget, adapter = build_control(spec, None, store=self._binder.store)
        self._binder.attach(spec, widget, adapter, home=k.CARD)
        widget.stateChanged.connect(lambda: setattr(self._state, state_attr, widget.path()))
        return widget

    def _build_equation_row(self, outer: QVBoxLayout) -> None:
        fields = (self._spec_field(DATASET1, "dataset1"), self._spec_field(DATASET2, "dataset2"),
                  self._spec_field(DESTINATION, "destination"))
        eq = build_equation_row(
            self, outer, fields=fields,
            on_changed=self._on_input_changed,
            on_swap=self.swap_datasets,
            swap_note="Dataset 2 is the one moved by “Place dataset 2 starting at well”.",
        )
        self._ds1_field, self._ds2_field = eq.ds1, eq.ds2
        self._swap_btn = eq.swap
        self._dest_field, self._cross_hint = eq.dest, eq.cross_hint

    def _build_remap_row(self, outer: QVBoxLayout) -> None:
        row = QWidget(self)
        hl = QHBoxLayout(row)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(theme.Spacing.sm)
        built = []
        for spec in (REMAP, REMAP_ORIGIN):
            widget, adapter = build_control(spec, None, store=self._binder.store)
            self._binder.attach(spec, widget, adapter, home=k.CARD)
            hl.addWidget(widget)
            built.append(widget)
        self._remap_cb, self._remap_origin_edit = built
        hl.addStretch(1)
        outer.addWidget(row)

        self._remap_hint = QLabel("", self)
        text_roles.set_role(self._remap_hint, text_roles.HELP, tone=text_roles.FAILURE)
        self._remap_hint.setWordWrap(True)
        self._remap_hint.setVisible(False)
        outer.addWidget(self._remap_hint)

    def _build_status_section(self, outer: QVBoxLayout) -> None:
        self.build_log_header(outer, "Merge output")

        # What each source holds in Z and how the two differ, stated before the run (a plan's warning is otherwise
        # only in the run log). Hidden until there is something to say.
        self._z_lines = QLabel("", self)
        text_roles.set_role(self._z_lines, text_roles.HELP)
        self._z_lines.setWordWrap(True)
        self._z_lines.setVisible(False)
        outer.addWidget(self._z_lines)
        self._z_warning = QLabel("", self)
        text_roles.set_role(self._z_warning, text_roles.HELP, tone=text_roles.ATTENTION)
        self._z_warning.setWordWrap(True)
        self._z_warning.setVisible(False)
        outer.addWidget(self._z_warning)

        self.dashboard = MergePlatesDashboard(self)
        # Hidden until both datasets are valid — _update_status_preview()
        # reveals it seeded with the wells the merge would actually
        # produce (remap applied), and MergePlatesController takes over
        # colouring it once a run actually starts.
        self.dashboard.setVisible(False)
        outer.addWidget(self.dashboard)

        self.build_log_tail(outer, object_name="MergePlatesStatus", placeholder="Status will appear here.")

    # ── public API used by the controller ──────────────────────────────
    def dataset1_path(self) -> str:
        return self._state.dataset1

    def dataset2_path(self) -> str:
        return self._state.dataset2

    def destination_path(self) -> str:
        return self._state.destination

    def remap_enabled(self) -> bool:
        return self._state.remap_enabled

    def remap_origin(self) -> str:
        return self._state.remap_origin.strip()

    def set_dataset1_path(self, path: str) -> None:
        self._ds1_field.set_path(path)

    def set_dataset2_path(self, path: str) -> None:
        self._ds2_field.set_path(path)

    def set_destination_path(self, path: str) -> None:
        self._dest_field.set_path(path)

    def input_fields(self) -> dict:
        """The dataset fields an earlier queued job's output can fill, by
        their job-spec key (``services.job_kinds.INPUT_TARGETS``)."""
        return self._input_fields()

    def _input_fields(self) -> dict:
        return {"dataset1": self._ds1_field, "dataset2": self._ds2_field}

    def set_pending_inputs(self, pending: dict) -> None:
        """Show the named datasets as outputs of queued jobs not yet run
        (``datasets.core.pending_inputs``); an empty dict clears it."""
        apply_pending(self._input_fields(), pending)
        self._on_input_changed()

    def has_pending_inputs(self) -> bool:
        return any_pending(self._input_fields())

    def swap_datasets(self) -> None:
        """Exchange dataset 1 and dataset 2, each keeping its pending note."""
        a, b = self._ds1_field, self._ds2_field
        state_a = (a.path(), a.pending_note())
        state_b = (b.path(), b.pending_note())
        a.set_pending(*state_b)
        b.set_pending(*state_a)
        self._on_input_changed()

    def set_remap_enabled(self, enabled: bool) -> None:
        self._binder.write("merge.remap_enabled", bool(enabled))

    def set_remap_origin(self, origin: str) -> None:
        self._binder.write("merge.remap_origin", origin or "")

    def set_running(self, running: bool) -> None:
        self._running = running
        self._run_btn.setEnabled(not running and self._inputs_ready()
                                 and not self.has_pending_inputs())
        self._queue_btn.setEnabled(not running and self._inputs_ready())
        if self._swap_btn is not None:
            self._swap_btn.setEnabled(not running)
        self._run_btn.setText("Merging…" if running else "Merge")
        self._state.running = running
        if running:
            self._state.dest_root = ""
            set_variant(self._run_btn, "primary")
        # Locked for the run's duration — MergePlatesController._on_wells_planned
        # re-resolves dataset1_path()/dataset2_path() live to colour the
        # dashboard by origin, so a mid-run change would misattribute the
        # colours (same class of bug as Subset's picker/source-field lock).
        # setLocked(), not setEnabled(False) — see PathField.setLocked.
        self._ds1_field.setLocked(running)
        self._ds2_field.setLocked(running)
        self._dest_field.setLocked(running)
        self._binder.refresh()

    def show_open_in_review(self, dest_root: str) -> None:
        self._state.dest_root = dest_root
        self._binder.refresh()
        promote_open_button(self._open_btn, self._run_btn)

    def revalidate_fields(self, *, ok: bool = False) -> None:
        """*ok*: after a successful run, the destination's validator message
        would be the exact "already holds a finished dataset" wording a
        pre-run pick gets — technically true, but it's the expected result
        of the run that just succeeded. Swap it for a neutral note instead
        of re-showing the pre-run warning verbatim (mirrors
        ConcatenatePage.revalidate_fields)."""
        for field in (self._ds1_field, self._ds2_field, self._dest_field):
            field.revalidate()
        if ok and self._dest_field.message():
            self._dest_field.show_note(
                "This destination now holds the merged plate from that run "
                "— pick a new folder to merge again."
            )
        self._refresh_run_enabled()

    # ── internals ────────────────────────────────────────────────────────────
    def _cross_message(self) -> str:
        d1, d2, dest = self.dataset1_path(), self.dataset2_path(), self.destination_path()
        if dest and (dest == d1 or dest == d2):
            return "Destination must be a different folder from both datasets."
        clash = destination_clash(dest, *(d for d in (d1, d2) if d)) if dest else ""
        if clash:
            return clash
        if d1 and d1 == d2:
            return "Dataset 1 and Dataset 2 must be different folders."
        return ""

    def _remap_message(self) -> str:
        if not self.remap_enabled():
            return ""
        if not canonical_well_label(self.remap_origin()):
            return f"{self.remap_origin()!r} isn't a valid 96-well position."
        return ""

    def _inputs_ready(self) -> bool:
        return (
            self._ds1_field.is_valid()
            and self._ds2_field.is_valid()
            and self._dest_field.is_valid()
            and not self._cross_message()
            and not self._remap_message()
        )

    def _on_input_changed(self, *_args) -> None:
        # A dataset/remap picked again is the point a fresh run becomes the
        # relevant next action once more — hand the primary emphasis back
        # from a still-visible post-success Open button (show_open_in_review).
        set_variant(self._run_btn, "primary")
        self._refresh_run_enabled()
        self._update_status_preview()

    def _update_status_preview(self) -> None:
        # Deliberately not called from _refresh_run_enabled() -- that
        # function is also reached from revalidate_fields(), which
        # MergePlatesController._on_finished calls right after a run
        # completes (to refresh the fields' inline validity hints), by
        # which point self._running is already False. Calling this from
        # there would immediately overwrite the just-finished run's own
        # result colours/headline with a plain pending-coloured preview.
        # Wired instead to the specific interactive-change handler above,
        # none of which fire mid-run (every field is locked for the run's
        # duration) or as part of run completion.
        if self._running:
            return
        if self.has_pending_inputs() or not (
                self._ds1_field.is_valid() and self._ds2_field.is_valid()):
            self.dashboard.setVisible(False)
            self._show_z_preview("", "", None)
            return
        self._show_z_preview(*z_preview(self.dataset1_path(), self.dataset2_path()))
        wells1 = set(preview_wells(self.dataset1_path()))
        wells2 = self._preview_ds2_wells()
        self.dashboard.reset()
        self.dashboard.set_wells(wells1, wells2)
        self.dashboard.set_headline(f"Ready — {len(wells1 | wells2)} well(s) to merge.")
        self.dashboard.setVisible(True)

    def _show_z_preview(self, line1: str, line2: str, warning: str | None) -> None:
        lines = [f"Dataset {n}: {line}" for n, line in ((1, line1), (2, line2)) if line]
        self._z_lines.setText("\n".join(lines))
        self._z_lines.setVisible(bool(lines))
        self._z_warning.setText(warning or "")
        self._z_warning.setVisible(bool(warning))

    def _preview_ds2_wells(self) -> set[str]:
        raw = set(preview_wells(self.dataset2_path()))
        if not self.remap_enabled() or not canonical_well_label(self.remap_origin()):
            return raw
        try:
            return set(block_shift_well_map(raw, target_origin=self.remap_origin()).values())
        except MergePlatesError:
            # An out-of-range/invalid remap is already surfaced by
            # _remap_message()'s inline hint -- the preview just falls back
            # to the unmapped positions rather than showing nothing.
            return raw

    def _refresh_run_enabled(self) -> None:
        cross = self._cross_message()
        self._cross_hint.setText(cross)
        self._cross_hint.setVisible(bool(cross))
        remap_msg = self._remap_message()
        self._remap_hint.setText(remap_msg)
        self._remap_hint.setVisible(bool(remap_msg))
        pending = self.has_pending_inputs()
        self._run_btn.setEnabled(self._inputs_ready() and not pending)
        self._run_btn.setToolTip(RUN_WAITS if pending else "")
        self._queue_btn.setEnabled(self._inputs_ready())
