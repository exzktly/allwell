"""Qt builder for the Concatenate Datasets page (the main viewer area).

One equation-style input row — dataset 1 (the base / earlier timepoints) +
dataset 2 (the one appended after) = a fresh destination, built by the shared
:mod:`datasets.core.equation_row` that Merge Plates draws from too — over an
Analyze-style status view: a live per-well :class:`~datasets.concatenate.dashboard.ConcatDashboard`
with the raw text log demoted to a collapsible "Show raw log" checkbox (the
same furniture as ``analyze/log_pane.py``'s ``_build_log``/``_on_toggle_raw_log``,
though Analyze starts its log open and this page starts it closed — see
:mod:`datasets.core.log_panel` for why).

Pure view: it owns widgets and emits intent (``runRequested``,
``openInReviewRequested``); the worker wiring lives in
:mod:`~datasets.concatenate.controller`. Colours/spacing come from the app QSS
and theme tokens — nothing hardcoded (CLAUDE.md §5).
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QHBoxLayout,
    QLabel,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from datasets.core.tool_page import cards, foot_row, tool_page
from ui import theme
from widgets._support import set_variant
from datasets.core.dataset_paths import destination_clash, preview_wells
from datasets.core.equation_row import build_equation_row
from datasets.core.pending_inputs import RUN_WAITS, any_pending, apply_pending
from datasets.core.log_panel import LogPanelMixin
from datasets.concatenate.concatenate_compute import GapPreview, gap_preview
from datasets.concatenate.controls import DATASET1, DATASET2, DESTINATION, GAP, OPEN, UNDO, ConcatenateStore
from datasets.concatenate.state import ConcatenateState
from datasets.concatenate.dashboard import ConcatDashboard
from datasets.concatenate.in_place import in_place_refusal
from util.zip_append import pending_journals
from datasets.core.dataset_fields import promote_open_button
from ui import text_roles
from ui.controls import spec as k
from ui.controls.binding import Binder
from ui.controls.build import build_control, render_actions

_PICK_BOTH = "Pick dataset 1 and dataset 2 first."
_GAP_WHEN_IT_RUNS = (
    "Left as it is, the gap is worked out from the two datasets' recorded "
    "acquisition times when the job runs. Type one to fix it now.")
_IN_PLACE_WHEN_IT_RUNS = (
    "Whether dataset 2 can be added in place is checked when the job runs; a "
    "pair that can't be fails then, with the reason.")
_IN_PLACE_NOTE = (
    "Dataset 2's images are added to dataset 1's own archives under their shifted names, so "
    "nothing is copied and no destination is needed. Dataset 1 is changed; dataset 2 is left "
    "as it is, and the log ends with its files so you can delete them by hand. If anything "
    "fails, dataset 1 is restored exactly as it was.")





class ConcatenatePage(LogPanelMixin, QWidget):
    """The Concatenate Datasets feature body."""

    runRequested = Signal()
    queueRequested = Signal()
    #: The dataset root whose unfinished in-place addition the user asked to undo.
    undoAppendRequested = Signal(str)
    openInReviewRequested = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._running = False
        self._state = ConcatenateState()
        self._binder = Binder(ConcatenateStore(
            self._state, open_in_review=self.openInReviewRequested.emit,
            undo_append=self.undoAppendRequested.emit))
        # What the gap box (``self._state.gap_text``) was last pre-filled with. Text equal to it is the
        # default untouched, and is sent as "no entry" so a run takes whatever
        # the default is when it runs; anything else is the user's own gap.
        self._gap_default_text = ""
        self._gap_preview = GapPreview()
        # Why "Add to dataset 1 in place" can't be chosen for the current pair
        # ("" when it can); see datasets.concatenate.in_place.in_place_refusal.
        self._in_place_reason = _PICK_BOTH
        self._build_ui()

    def _build_ui(self) -> None:
        # Wrap in a scroll area so the page's content (fields, plate
        # selector, dashboard, log) can exceed the window's default height
        # (1640x980 — allwell.py) without crushing whatever's at the bottom —
        # that used to make ConcatDashboard._plate render illegibly small,
        # since its cell size derives from its actual allotted width/height
        # (well_plate_selector's _metrics()). Mirrors the pattern
        # analyze/tab.py already uses for its own form panel.
        scroll, outer = tool_page(
            self, "Concatenate Datasets",
            "Append dataset 2 onto dataset 1: the same plate imaged in separate "
            "sessions, with dataset 2's timepoints relabelled to continue after "
            "dataset 1's last.",
            more="Both can be "
            "analysed datasets, or both raw (converted images with no analysis "
            "yet — merge those first, then analyse the plate once). Create a new "
            "dataset to write the merged result to a destination folder, leaving "
            "both originals untouched; or, when dataset 2 is raw, add it to "
            "dataset 1 in place, which copies nothing.")

        self._build_equation_row(outer)
        self._build_z_lines(outer)
        self._build_mode_row(outer)
        self._build_gap_row(outer)

        # The foot row (datasets/core/tool_page.py): why it cannot run yet, Add to queue, the primary last.
        self._action_row = foot_row(self, "Concatenate", on_run=self.runRequested,
                                    on_queue=self.queueRequested, queue_tip="Add this run to the Job Queue instead of running it now.")
        outer.addWidget(self._action_row)
        # The page's rows in cards, as the design language's tool page has them (datasets/core/tool_page.py).
        cards(outer, ("Folders", 1, 2), ("How to combine", 3, 5))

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

    def _spec_widget(self, spec, *, path_state: str = "", item=None):
        """The widget for *spec*, bound to the page's binder. A path field owns what a path is (pending, refused);
        the state follows it, whoever set it (a Browse, a swap, a queued job)."""
        widget, adapter = build_control(spec, None, store=self._binder.store)
        self._binder.attach(spec, widget, adapter, item=item, home=k.CARD)
        if path_state:
            widget.stateChanged.connect(lambda: setattr(self._state, path_state, widget.path()))
        return widget

    def _build_equation_row(self, outer: QVBoxLayout) -> None:
        fields = (self._spec_widget(DATASET1, path_state="dataset1"),
                  self._spec_widget(DATASET2, path_state="dataset2"),
                  self._spec_widget(DESTINATION, path_state="destination"))
        eq = build_equation_row(
            self, outer, fields=fields,
            on_changed=self._on_field_changed,
            on_swap=self.swap_datasets,
            swap_note="Dataset 1 supplies the earlier timepoints.",
        )
        self._ds1_field, self._ds2_field = eq.ds1, eq.ds2
        self._swap_btn = eq.swap
        self._dest_field, self._cross_hint = eq.dest, eq.cross_hint

    def _build_z_lines(self, outer: QVBoxLayout) -> None:
        """What each dataset holds in Z, under the two dataset rows; hidden when neither states a depth."""
        self._z_lines = QLabel("", self)
        self._z_lines.setObjectName("ConcatZLines")
        text_roles.set_role(self._z_lines, text_roles.HELP)
        self._z_lines.setWordWrap(True)
        self._z_lines.setVisible(False)
        outer.addWidget(self._z_lines)

    def _show_z_lines(self, lines: tuple[str, str]) -> None:
        shown = [f"Dataset {n}: {line}" for n, line in ((1, lines[0]), (2, lines[1])) if line]
        self._z_lines.setText("\n".join(shown))
        self._z_lines.setVisible(bool(shown))

    def _build_mode_row(self, outer: QVBoxLayout) -> None:
        """Where the result goes: a new dataset (the default) or dataset 1 itself."""
        box_widget = QWidget(self)
        box = QVBoxLayout(box_widget)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(theme.Spacing.xs)
        self._mode_new = QRadioButton("Create a new dataset in the destination folder", box_widget)
        self._mode_new.setObjectName("ConcatModeNew")
        self._mode_in_place = QRadioButton("Add dataset 2 to dataset 1 in place", box_widget)
        self._mode_in_place.setObjectName("ConcatModeInPlace")
        self._mode_group = QButtonGroup(self)
        self._mode_group.addButton(self._mode_new)
        self._mode_group.addButton(self._mode_in_place)
        self._mode_new.setChecked(True)
        self._mode_in_place.setEnabled(False)
        self._mode_in_place.toggled.connect(lambda checked: self._on_mode_changed(checked))
        self._mode_hint = QLabel("", box_widget)
        self._mode_hint.setProperty("textRole", "help")
        self._mode_hint.setWordWrap(True)
        for widget in (self._mode_new, self._mode_in_place, self._mode_hint):
            box.addWidget(widget)
        # Shown only while a picked dataset holds an in-place addition a crash
        # left unfinished; the controller confirms before undoing anything.
        self._undo_row = QWidget(box_widget)
        undo = QHBoxLayout(self._undo_row)
        undo.setContentsMargins(0, 0, 0, 0)
        undo.setSpacing(theme.Spacing.sm)
        self._undo_note = QLabel("", self._undo_row)
        text_roles.set_role(self._undo_note, text_roles.HELP, tone=text_roles.ATTENTION)
        self._undo_note.setWordWrap(True)
        self._undo_btn = self._spec_widget(UNDO, item=self._undo_row)
        self._undo_btn.setParent(self._undo_row)
        self._undo_btn.setObjectName("ConcatUndoAppend")
        self._undo_btn.setProperty("variant", "default")
        undo.addWidget(self._undo_note, 1)
        undo.addWidget(self._undo_btn)
        self._undo_row.setVisible(False)
        box.addWidget(self._undo_row)
        outer.addWidget(box_widget)
        self._refresh_mode_hint()

    def _build_gap_row(self, outer: QVBoxLayout) -> None:
        """The time between the two datasets: a field, what it will do, and why."""
        self._gap_box = QWidget(self)
        box = QVBoxLayout(self._gap_box)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(theme.Spacing.xs)
        row = QHBoxLayout()
        row.setSpacing(theme.Spacing.sm)
        caption = QLabel("Dataset 2's first timepoint comes", self._gap_box)
        row.addWidget(caption)
        self._gap_edit = self._spec_widget(GAP)
        self._gap_edit.setObjectName("ConcatGapField")
        # The box reports every change, typed or set, as it always has; the state follows it.
        self._gap_edit.textChanged.connect(self._on_gap_text)
        row.addWidget(self._gap_edit)
        row.addWidget(QLabel("after dataset 1's last", self._gap_box))
        row.addStretch(1)
        box.addLayout(row)
        self._gap_hint = QLabel("", self._gap_box)
        self._gap_hint.setProperty("textRole", "help")
        self._gap_hint.setWordWrap(True)
        box.addWidget(self._gap_hint)
        self._gap_labels = QLabel("", self._gap_box)
        self._gap_labels.setProperty("textRole", "help")
        self._gap_labels.setWordWrap(True)
        box.addWidget(self._gap_labels)
        self._gap_box.setVisible(False)
        outer.addWidget(self._gap_box)

    def _build_status_section(self, outer: QVBoxLayout) -> None:
        self.build_log_header(
            outer, "Concatenate output",
            toggle_tooltip="Show the full per-file merge log beneath the progress dashboard")

        self.dashboard = ConcatDashboard(self)
        # Hidden until the two source datasets are both valid — the plate
        # used to be visible from the moment the page loaded, painted with
        # no wells at all (set_wells() is only ever called once a run's
        # worker reports them), reading as "something is wrong" rather than
        # "nothing has happened yet". _update_status_preview() reveals it
        # once there's a real answer to show, seeded with the wells the run
        # would actually touch.
        self.dashboard.setVisible(False)
        outer.addWidget(self.dashboard)

        self.build_log_tail(outer, placeholder="Status will appear here.", object_name="ConcatStatus")

    # ── public API used by the controller ──────────────────────────────
    def dataset1_path(self) -> str:
        return self._state.dataset1

    def dataset2_path(self) -> str:
        return self._state.dataset2

    def destination_path(self) -> str:
        return self._state.destination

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
        """Show the named datasets as outputs of queued jobs not yet run.

        *pending* maps ``"dataset1"`` / ``"dataset2"`` to the note the field
        shows (``datasets.core.pending_inputs``); an empty dict clears it.
        """
        apply_pending(self._input_fields(), pending)
        self._on_field_changed()

    def has_pending_inputs(self) -> bool:
        return any_pending(self._input_fields())

    def swap_datasets(self) -> None:
        """Exchange dataset 1 and dataset 2, each keeping its pending note.

        Dataset 1 is the base whose timepoints come first, so which of two
        conversions is which matters, and it is easier to see after both are
        filled in than before.
        """
        a, b = self._ds1_field, self._ds2_field
        state_a = (a.path(), a.pending_note())
        state_b = (b.path(), b.pending_note())
        a.set_pending(*state_b)
        b.set_pending(*state_a)
        self._on_field_changed()

    def gap_text_if_entered(self) -> str:
        """The gap field's text when the user chose it, else ``""`` (use the default)."""
        text = self._state.gap_text.strip()
        return "" if text == self._gap_default_text else text

    def set_gap_text(self, text: str) -> None:
        """Show *text* as the user's own gap; ``""`` puts the default back."""
        self._binder.write("concat.gap_text", text or self._gap_default_text)
        self._on_gap_changed()

    def gap_preview(self) -> GapPreview:
        return self._gap_preview

    def in_place(self) -> bool:
        """Whether the run adds dataset 2 to dataset 1 in place rather than writing a new dataset."""
        return self._state.in_place

    def set_in_place(self, on: bool) -> None:
        """Choose the mode, as a queued job asks for it.

        Checked even when the page's own gate would not offer it: a queued
        in-place job must never quietly become a new-dataset run, and the run
        itself refuses a pair that can't be appended, with the reason.
        """
        (self._mode_in_place if on else self._mode_new).setChecked(True)

    def revalidate_fields(self, *, ok: bool = False) -> None:
        """Re-run every field's validator against current disk state.

        A run changes what's on disk under the destination path (and the
        button's enabled state already reflects that on the next check), so
        call this once a run finishes to refresh the inline hints too —
        otherwise a destination that just became "already holds a finished
        dataset" silently disables Concatenate without saying why.

        *ok*: after a successful run, the destination's validator message is
        this exact "already holds a finished dataset" wording — technically
        true, but it's the *expected* result of the run that just succeeded,
        not a problem with the pick. Swap it for a neutral note instead of
        re-showing the pre-run warning verbatim.
        """
        for field in (self._ds1_field, self._ds2_field, self._dest_field):
            field.revalidate()
        if ok and not self.in_place() and self._dest_field.message():
            self._dest_field.show_note(
                "This destination now holds the merged dataset from that "
                "run — pick a new folder to merge again."
            )
        # An in-place run changed dataset 1, so whether the pair can (still)
        # be appended is a new question.
        self._refresh_in_place_gate()
        self._refresh_undo_row()
        self._revalidate_cross()

    def set_running(self, running: bool) -> None:
        self._running = running
        self._run_btn.setEnabled(not running and self._inputs_ready()
                                 and not self.has_pending_inputs())
        self._queue_btn.setEnabled(not running and self._inputs_ready())
        if self._swap_btn is not None:
            self._swap_btn.setEnabled(not running)
        self._run_btn.setText("Concatenating…" if running else "Concatenate")
        self._state.running = running
        if running:
            self._state.dest_root = ""
            set_variant(self._run_btn, "primary")
        self._binder.refresh()          # the gap, the destination, the undo offer and Open follow the state
        # Locked for the run's duration — Concatenate used to lock none of
        # its fields at all, the one Datasets tool where a mid-run pick
        # could silently change what a subsequent Run press would act on.
        # setLocked(), not setEnabled(False): the latter dims the whole
        # field (including its already-read-only path text) rather than
        # just disabling the one truly interactive control (Browse).
        self._ds1_field.setLocked(running)
        self._ds2_field.setLocked(running)
        self._dest_field.setLocked(running)
        self._mode_new.setEnabled(not running)
        self._mode_in_place.setEnabled(not running and not self._in_place_reason)

    def show_open_in_review(self, dest_root: str) -> None:
        self._state.dest_root = dest_root
        self._binder.refresh()
        promote_open_button(self._open_btn, self._run_btn)

    # ── internals ────────────────────────────────────────────────────────────
    def _inputs_ready(self) -> bool:
        if self.in_place():
            return (
                self._ds1_field.is_valid()
                and self._ds2_field.is_valid()
                and not self._in_place_reason
                and not self._gap_preview.error
            )
        return (
            self._ds1_field.is_valid()
            and self._ds2_field.is_valid()
            and self._dest_field.is_valid()
            and not self._cross_message()
            and not self._gap_preview.error
        )

    def _cross_message(self) -> str:
        if self.in_place():
            return ""
        d1, d2, dest = self.dataset1_path(), self.dataset2_path(), self.destination_path()
        if dest and (dest == d1 or dest == d2):
            return "Destination must be a different folder from both datasets."
        clash = destination_clash(dest, *(d for d in (d1, d2) if d)) if dest else ""
        if clash:
            return clash
        return ""

    def _on_field_changed(self) -> None:
        # A dataset picked again is the point a fresh run becomes the
        # relevant next action once more — hand the primary emphasis back
        # from a still-visible post-success Open button (show_open_in_review),
        # and let the dashboard go back to previewing the (now different)
        # inputs instead of continuing to show the previous run's result.
        # Deliberately not inside _revalidate_cross() itself: revalidate_fields()
        # (called from _on_finished, right after show_open_in_review/set_done
        # already set the post-run state) calls _revalidate_cross() too, and
        # doing either reset there would immediately undo that run's own
        # result — self._running is already False by then, so a guard on it
        # doesn't help; only a genuine field edit may clear a shown result.
        set_variant(self._run_btn, "primary")
        self._update_status_preview()
        self._refresh_gap(datasets_changed=True)
        self._refresh_in_place_gate()
        self._refresh_undo_row()
        self._revalidate_cross()

    def set_undo_busy(self, busy: bool) -> None:
        """While an undo runs, its button is a status rather than a control."""
        self._state.undo_busy = busy
        self._binder.refresh()
        self._undo_btn.setText("Undoing…" if busy else "Undo the unfinished addition")

    def datasets_changed_on_disk(self) -> None:
        """Re-read both datasets after something outside the fields changed them."""
        self._on_field_changed()

    def _refresh_undo_row(self) -> None:
        """Offer the undo for the first picked dataset holding an unfinished addition."""
        root = next((path for path in (self.dataset1_path(), self.dataset2_path())
                     if path and pending_journals(Path(path) / "in")), "")
        self._state.undo_root = root
        if root:
            self._undo_note.setText(
                f"{Path(root).name} holds an in-place addition that did not finish. It is "
                "undone the next time the dataset is opened or analysed, or now:")
        self._binder.refresh()

    def _refresh_in_place_gate(self) -> None:
        """Offer "in place" only for a pair that can be appended, and say why not otherwise."""
        if self._running:
            return
        if self.has_pending_inputs():
            # Whether the pair can be appended is a question about two folders
            # that do not exist yet; the run answers it and refuses with the
            # reason (set_in_place).
            self._in_place_reason = ""
        elif self._ds1_field.is_valid() and self._ds2_field.is_valid():
            self._in_place_reason = in_place_refusal(self.dataset1_path(), self.dataset2_path())
        else:
            self._in_place_reason = _PICK_BOTH
        self._mode_in_place.setEnabled(not self._in_place_reason)
        if self._in_place_reason and self.in_place():
            self._mode_new.setChecked(True)
        self._refresh_mode_hint()

    def _on_mode_changed(self, in_place: bool) -> None:
        set_variant(self._run_btn, "primary")
        self._state.in_place = bool(in_place)
        # In place, dataset 1 is the target: the destination field means nothing (its spec says so).
        self._binder.refresh()
        self._refresh_mode_hint()
        self._revalidate_cross()

    def _refresh_mode_hint(self) -> None:
        if self.in_place() and self.has_pending_inputs() and not self._in_place_reason:
            text = f"{_IN_PLACE_NOTE} {_IN_PLACE_WHEN_IT_RUNS}"
        elif self.in_place():
            text = self._in_place_reason or _IN_PLACE_NOTE
        elif self._in_place_reason and self._in_place_reason != _PICK_BOTH:
            text = f"Adding in place is unavailable: {self._in_place_reason}"
        else:
            text = ""
        self._mode_hint.setText(text)
        self._mode_hint.setVisible(bool(text))

    def _on_gap_text(self, text: str) -> None:
        self._state.gap_text = text
        self._on_gap_changed()

    def _on_gap_changed(self) -> None:
        set_variant(self._run_btn, "primary")
        self._refresh_gap(datasets_changed=False)
        self._refresh_run_enabled()

    def _refresh_gap(self, *, datasets_changed: bool) -> None:
        """Re-read the two datasets' times and redraw the gap row.

        Runs when a dataset changes (re-pre-filling a field the user has not
        touched) and on every edit of the field itself.
        """
        if self._running:
            return
        if self.has_pending_inputs():
            # Nothing to read yet: the default is worked out when the job runs,
            # which is what an untouched field already means in a queued spec.
            self._gap_preview = GapPreview()
            self._gap_box.setVisible(True)
            self._gap_hint.setProperty("textRole", "help")
            self._gap_hint.setText(_GAP_WHEN_IT_RUNS)
            self._gap_hint.style().unpolish(self._gap_hint)
            self._gap_hint.style().polish(self._gap_hint)
            self._gap_hint.setVisible(True)
            self._gap_labels.setVisible(False)
            self._show_z_lines(("", ""))
            return
        if not (self._ds1_field.is_valid() and self._ds2_field.is_valid()):
            self._gap_preview = GapPreview()
            self._gap_box.setVisible(False)
            self._show_z_lines(("", ""))
            return
        d1, d2 = self.dataset1_path(), self.dataset2_path()
        base = gap_preview(d1, d2, "")
        if datasets_changed:
            typed = self._state.gap_text.strip()
            if not typed or typed == self._gap_default_text:
                self._gap_default_text = base.default_text
                self._binder.write("concat.gap_text", base.default_text)      # shown without a change report
            else:
                self._gap_default_text = base.default_text
        entered = self.gap_text_if_entered()
        preview = gap_preview(d1, d2, entered) if entered else base
        self._gap_preview = preview
        self._gap_box.setVisible(True)
        self._show_z_lines(preview.z_lines)
        if preview.error:
            text_roles.set_role(self._gap_hint, text_roles.HELP, tone=text_roles.FAILURE)
            self._gap_hint.setText(preview.error)
        elif preview.warning:
            text_roles.set_role(self._gap_hint, text_roles.HELP, tone=text_roles.ATTENTION)
            self._gap_hint.setText(preview.warning)
        else:
            self._gap_hint.setProperty("textRole", "help")
            self._gap_hint.setText(preview.note)
        self._gap_hint.style().unpolish(self._gap_hint)
        self._gap_hint.style().polish(self._gap_hint)
        self._gap_hint.setVisible(bool(self._gap_hint.text()))
        self._gap_labels.setText(
            "Dataset 2's timepoints become " + ", ".join(preview.labels)
            if preview.labels else "")
        self._gap_labels.setVisible(bool(preview.labels))

    def _revalidate_cross(self) -> None:
        message = self._cross_message()
        self._cross_hint.setText(message)
        self._cross_hint.setVisible(bool(message))
        self._refresh_run_enabled()

    def _update_status_preview(self) -> None:
        # Never touches the dashboard once a run has actually started — a
        # run's own worker (ConcatenateController) drives set_wells()/
        # set_phase()/well colouring from that point on, and both source
        # fields should already be locked for the run's duration; this only
        # ever runs from a field's own changed() signal, so in practice a
        # running worker's own dashboard state is never at risk here, but the
        # guard costs nothing and keeps the two responsibilities visibly
        # separate.
        if self._running:
            return
        if self.has_pending_inputs() or not (
                self._ds1_field.is_valid() and self._ds2_field.is_valid()):
            self.dashboard.setVisible(False)
            self.dashboard.reset()
            return
        wells = sorted(set(preview_wells(self.dataset1_path())) | set(preview_wells(self.dataset2_path())))
        self.dashboard.reset()
        self.dashboard.set_wells(wells)
        self.dashboard.set_headline(f"Ready — {len(wells)} well(s) to merge.")
        self.dashboard.setVisible(True)

    def _refresh_run_enabled(self) -> None:
        pending = self.has_pending_inputs()
        self._run_btn.setEnabled(self._inputs_ready() and not pending)
        self._run_btn.setToolTip(RUN_WAITS if pending else "")
        self._queue_btn.setEnabled(self._inputs_ready())
