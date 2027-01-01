"""The Analyze form's **Track cells** section: its widgets, its run options, its problems and its restore.

The section ships with the Tracking feature; the form reaches it only through ``analyze.tracking_hook``, which offers
:class:`AnalyzeTrackingSectionMixin` or a stand-in with the same eight methods. Tracking runs on a remote host or on this
computer; what this computer can do is ``analyze.tracking_local``. The control specs are in
``analyze.tracking_controls``; the argument list the options become is
``services.pipeline_service._emit_tracking_flags``. The widgets land on the ``AnalyzeTab`` as ``self._track_*``.
"""

from __future__ import annotations

import weakref
from collections.abc import Callable, Mapping

import shiboken6
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QLabel, QWidget

from analyze import tracking_controls as tc
from analyze import tracking_local
from analyze.domain.fields import positive_number
from services.tracking_env import LocalTracking, Problem, fact, refusal, static_problem
from ui.text_roles import HELP, set_role
from util.track_models import volume_model_note
from widgets.breaking_label import BreakingLabel

SECTION_NOTE = ("Wells already analysed are not tracked; to track them, choose “Redo it” for wells that "
                "already have output.")

# Each sentence names only what the person can do in that state: the box stays enabled while it is ticked, and a
# remote can be chosen under Run on.
UNSET_PROBLEM = ("Local tracking is not set up. Set it up under Track cells, choose a remote under Run on, or untick "
                 "Track cells.")
NOT_READY_PROBLEM = ("Local tracking is not working. {fact} Fix it under Track cells, choose a remote under Run on, or "
                     "untick Track cells.")
INTEL_PROBLEM = "Tracking cannot run on an Intel Mac. Choose a remote under Run on, or untick Track cells."
ILP_PROBLEM = "{fact} Choose another Linking, or fix local tracking under Track cells."
MODEL_PROBLEM = "{fact} Choose another Model, or fix local tracking under Track cells."
VOLUME_PROBLEM = "{fact} Fix local tracking under Track cells, or untick Track cells."
NANOWELL_PROBLEM = "Nanowell runs are not tracked. Untick Track cells."
INCREMENTAL_PROBLEM = ("A run that fills in what is missing is not tracked. Choose Redo it under If a well already "
                       "has output, or untick Track cells.")
INTERVAL_PROBLEM = "Frame interval (min) must be a number greater than 0, or blank."


class _StatusLabel(BreakingLabel):
    """The status line, which says when it is first shown: the check of this computer waits until somebody looks."""

    def __init__(self, parent: QWidget, on_first_show: Callable[[], None]) -> None:
        super().__init__(parent)
        self._on_first_show: Callable[[], None] | None = on_first_show

    def showEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().showEvent(event)
        callback, self._on_first_show = self._on_first_show, None
        if callback is not None:
            callback()


class AnalyzeTrackingSectionMixin:
    """The Track cells section's builder and rules. Binds to the ``AnalyzeTab``."""

    def _build_tracking_section(self, parent: QWidget) -> None:
        sec = self._section(
            parent, "Track cells",
            info="Follow each cell through the timepoints of a well. Tracking runs after a well is analysed, on this "
                 "computer or on a remote host, and writes its tracks beside the well's other results.")
        # The check boxes label themselves, so they sit in the section as the other sections place theirs
        # (analyze/advanced_section.py), not in a labelled row, which would print the label twice.
        self._track_on_cb = self._spec_control(sec, tc.TRACK_ON)
        self._build_local_tracking_row(sec)
        row = self._row(sec, "Linking", tooltip=tc.LINKING.tooltip)
        self._track_mode_combo = self._spec_control(row, tc.LINKING)
        row.layout().addStretch(1)
        row = self._row(sec, "Model", tooltip=tc.MODEL.tooltip)
        self._track_model_combo = self._spec_control(row, tc.MODEL)
        row.layout().addStretch(1)
        # What a Whole volume run links with, said under the Model choice while both are on (the choice itself is left as the
        # person made it: the run links volumes with the model that takes them, and this sentence says which and why).
        self._track_volume_note = QLabel("", sec)
        self._track_volume_note.setProperty("textRole", "help")
        self._track_volume_note.setWordWrap(True)
        self._track_volume_note.setVisible(False)
        sec.layout().addWidget(self._track_volume_note)
        self._after_form_refresh(AnalyzeTrackingSectionMixin._sync_track_volume_note)
        self._track_drift_cb = self._spec_control(sec, tc.DRIFT)
        self._track_division_filter_cb = self._spec_control(sec, tc.DIVISIONS)
        row = self._row(sec, "Frame interval (min)", tooltip=tc.INTERVAL.tooltip)
        self._track_interval_edit = self._spec_entry(row, tc.INTERVAL)
        note = QLabel(SECTION_NOTE, sec)
        note.setProperty("textRole", "help")
        note.setWordWrap(True)
        sec.layout().addWidget(note)

    def _build_local_tracking_row(self, sec: QWidget) -> None:
        """The status line and setup button under the check box. The first state is what a ``stat`` can say: nothing is
        run here, because the Analyze page is built at every start and the check loads Torch."""
        path = tracking_local.saved_python()
        problem = static_problem(path)
        if problem is None:
            self._form_state.track_local, self._form_state.track_local_result = "checking", None
        else:
            result = LocalTracking(path, problem)
            self._form_state.track_local_result = result
            self._form_state.track_local = tracking_local.state_of(result)
        # Weakly: the check and the label must not keep a deleted page's wrapper alive.
        ref = weakref.ref(self)

        def deliver(result: LocalTracking) -> None:
            page = ref()
            if page is not None and shiboken6.isValid(page):
                page._show_local_tracking(result)

        def first_shown() -> None:
            page = ref()
            if page is not None:
                page._request_local_tracking_check()

        self._local_check = tracking_local.LocalTrackingCheck(deliver)
        self.destroyed.connect(self._local_check.drop)
        self._track_was_local = self._tracking_is_local()
        self._track_local_status = _StatusLabel(sec, first_shown)
        self._track_local_status.setProperty("textRole", HELP)
        self._track_local_status.setWordWrap(True)
        sec.layout().addWidget(self._track_local_status)
        self._track_local_btn = self._spec_control(None, tc.LOCAL_SETUP)
        sec.layout().addWidget(self._track_local_btn, 0, Qt.AlignLeft)
        self._after_form_refresh(AnalyzeTrackingSectionMixin._sync_local_tracking_row)

    def _tracking_is_local(self) -> bool:
        """Whether this computer is what a tracked run from this form would use."""
        return self._form_state.remote_name is None and not self._form_state.nanowell_on

    def _sync_local_tracking_row(self) -> None:
        """Write the status line. It runs inside a binder refresh, so it starts no other: a check it wants (a switch to
        Local with no answer yet) is asked for after the event loop turns."""
        row = tracking_local.local_row(self._form_state)
        label = self._track_local_status
        label.setText(row.line)
        label.setToolTip(row.tip)
        set_role(label, HELP, tone=row.tone)
        label.setVisible(bool(row.line))
        was_local, self._track_was_local = self._track_was_local, self._tracking_is_local()
        if self._track_was_local and not was_local and self._form_state.track_local_result is None:
            self._request_local_tracking_check()

    def _request_local_tracking_check(self) -> None:
        """Check this computer after the event loop turns, if it is still wanted then."""
        QTimer.singleShot(0, self, self._check_local_tracking_if_wanted)

    def _check_local_tracking_if_wanted(self) -> None:
        if self._tracking_is_local() and not self._local_check.running:
            self._check_local_tracking()

    def _check_local_tracking(self) -> None:
        """Ask the saved Python whether it can track. What a ``stat`` rules out is said at once, with no process. An
        answer already on screen for the same path stays there while it is asked again."""
        path = tracking_local.saved_python()
        problem = static_problem(path)
        if problem is not None:
            self._local_check.drop()
            self._show_local_tracking(LocalTracking(path, problem))
            return
        state = self._form_state
        shown = state.track_local_result
        if not (state.track_local in ("ready", "not_ready") and shown is not None and shown.path == path):
            state.track_local, state.track_local_result = "checking", None
            self._form_binder.refresh()
        self._local_check.start(path)

    def _recheck_local_tracking(self) -> None:
        """A tracked run was refused for what this computer cannot do, so the answer on screen is not to be trusted:
        drop it and ask again."""
        state = self._form_state
        state.track_local, state.track_local_result = "checking", None
        self._check_local_tracking()

    def _refuse_local_tracking(self, problem: Problem) -> str:
        """The sentence a tracked run on this computer is refused with, as far as a ``stat`` can say; the card is
        brought up to date with it."""
        self._recheck_local_tracking()
        return refusal(problem)

    def _show_local_tracking(self, result: LocalTracking) -> None:
        state = self._form_state
        # Both before the refresh: a ``not_ready`` state is read together with its result.
        state.track_local_result = result
        state.track_local = tracking_local.state_of(result)
        self._form_binder.refresh()

    def open_local_tracking_setup(self) -> None:
        """Open the *Local tracking* dialog and check again when it changed the path or a test result."""
        # replaced by tests: in sys.modules
        from analyze.tracking_env_dialog import LocalTrackingDialog

        dialog = LocalTrackingDialog(self)
        dialog.exec()
        changed = dialog.changed
        dialog.deleteLater()
        if changed:
            self._check_local_tracking()

    def _sync_track_volume_note(self) -> None:
        """Show :func:`util.track_models.volume_model_note` for the chosen model while a tracked run would measure a Whole
        volume (the run's own options say so, so the note and the run cannot differ)."""
        state = self._form_state
        tracked = bool(self._tracking_option_values()["track"])
        volume = tracked and self._z_option_values().get("z_handling") == "volume"
        self._track_volume_note.setText(volume_model_note(state.track_model) if volume else "")
        self._track_volume_note.setVisible(volume)

    def _tracking_option_values(self) -> dict:
        """The section's run options. ``track`` is the linking mode, or empty (tracking off) when the box is
        unticked or the form is in nanowell mode. A local form that cannot track keeps the mode: the run is refused
        (:meth:`_tracking_validation_error`), never run untracked."""
        return tc.option_values(self._form_state)

    def _tracking_validation_error(self, *, check_input: bool, for_run: bool = True) -> str | None:
        """What stops a tracked run before it starts, or ``None``. Read from the form's state, so a restored job or
        preset that ticks tracking on a form that cannot track is reported."""
        state = self._form_state
        if not state.track_on:
            return None
        if state.nanowell_on:
            return NANOWELL_PROBLEM
        if state.remote_name is None and (problem := self._local_tracking_problem()):
            return problem
        if state.existing_output == "incremental":
            return INCREMENTAL_PROBLEM
        interval = state.track_interval_min.strip()
        if interval and positive_number(interval) is None:
            return INTERVAL_PROBLEM
        return None

    def _local_tracking_problem(self, options: Mapping | None = None) -> str | None:
        """What stops tracking on this computer, or ``None``: its state, else what is wrong with the chosen linking or
        model. A check that is still running is no problem. The linking, the model and whether the run is a whole volume
        are the form's, or, given *options* (a sample's ``execution_options``: ``track``, ``track_model``,
        ``z_handling``), those settings' — the Sample Data page asks about a sample's settings before they are in the form,
        and the form's would answer for another run (WEEKLY_REVIEW_DEC26_TRACKER.md S4)."""
        state = self._form_state
        if state.track_local == "unset":
            return UNSET_PROBLEM
        if state.track_local == "unsupported":
            return INTEL_PROBLEM
        if state.track_local == "not_ready":
            return NOT_READY_PROBLEM.format(fact=fact(state.track_local_result.problem))
        if state.track_local != "ready":
            return None
        if options is None:
            mode, model = state.track_mode, state.track_model
            volume = self._z_option_values().get("z_handling") == "volume"
        else:
            mode = str(options.get("track") or state.track_mode)
            model = str(options.get("track_model") or state.track_model)
            volume = options.get("z_handling") == "volume"
        found = state.track_local_result.problem_for(mode, model, volume=volume)
        if found is None:
            return None
        if found.code.startswith("ilp_"):
            text = ILP_PROBLEM
        else:
            text = VOLUME_PROBLEM if found.code == "volume_model_missing" else MODEL_PROBLEM
        return text.format(fact=fact(found))

    def _local_tracking_python(self) -> str:
        """The interpreter chosen for tracking on this computer, or ``""``."""
        return tracking_local.saved_python()

    def _apply_tracking_settings(self, d: dict) -> None:
        """Restore the section from argparse-style keys (a sidecar's ``execution_options``, or a job's ``opts``).

        An absent ``track`` key leaves the section alone (the dataset predates tracking); an empty or ``None`` one
        unticks it, and a known mode ticks it and sets the mode. The other four keys are applied when present."""
        if "track" not in d or not hasattr(self, "_track_on_cb"):
            return
        index = self._track_mode_combo.findData(str(d.get("track") or "").strip())
        self._track_on_cb.setChecked(index >= 0)
        if index >= 0:
            self._track_mode_combo.setCurrentIndex(index)
        model_index = self._track_model_combo.findData(str(d.get("track_model") or "").strip())
        if model_index >= 0:
            self._track_model_combo.setCurrentIndex(model_index)
        if "track_no_drift" in d:
            self._track_drift_cb.setChecked(not d.get("track_no_drift"))
        if "track_no_division_filter" in d:
            self._track_division_filter_cb.setChecked(not d.get("track_no_division_filter"))
        if "track_interval_min" in d:
            interval = d.get("track_interval_min")
            self._track_interval_edit.setText("" if interval is None else str(interval))
