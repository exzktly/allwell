"""The strip on Analyze's Data card after a sample dataset filled the form: how many settings changed, and Reset.

``datasets/tab.py`` calls :meth:`AnalyzeSampleStripMixin.show_sample_strip` once it has handed a sample over (the
Datasets pane passes the sample's title and suggested settings in; Analyze imports nothing from it).

**What is counted.** The baseline is the whole run-options dict, with the two run-time detection boxes, read once the folder's Z scan has answered
(:meth:`~AnalyzeSampleStripMixin._sample_settled`): a whole-volume restore is put back against the folder's own record
only then, so a count taken earlier would report the scan's work as the reader's. From then on every option that
differs from the baseline counts, unless it reads what the sample's settings ask for (a Z step typed as the value the
acquisition record already states, which the form holds as an empty box). Until then the strip shows no count and
*Reset to sample* is off.

**Reset to sample** puts the baseline back and applies the sample's settings again.

The strip goes away when the input folder changes: the form then no longer describes that sample. A sample whose
settings track cells says so, in Analyze's own words, while tracking cannot run on this computer (ruling S3).
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QTimer

from analyze.domain.job_edit import _opts_as_pinfo_keys
from widgets.notice import ATTENTION, INFORMATION, Notice

FILLED = "Filled from the sample “{title}”."
FILLED_CHANGED = "Filled from the sample “{title}”, with {n} {settings} changed."
EDIT_HINT = "You can change any setting before you run."
TRACKING_NOTE = "Its settings track cells, which needs Trackastra on this computer. {problem}"
TRACKING_NOT_IN_BUILD = "Its settings track cells, which this build of All-Well cannot do on this computer."
RESET = "Reset to sample"

#: The run-time detection boxes, by the key each is counted under. The hand-off of a sample unticks both
#: (``AllWellApp._open_dataset_in_analyze``); they ride on the run beside its options, so they are read here too.
DETECT_BOXES = (("auto_detect", "_auto_detect_cb"), ("add_detected_channels", "_add_detected_channels_cb"))

#: How often the strip re-reads the form, in milliseconds: rows, pickers and plain fields have no one change signal.
POLL_MS = 300


def _plain(value):
    """A run option in one form, whether the form reads it back as text or a sample's settings state it typed: unset
    (``None``, ``""``, an unticked flag) is ``""`` and a number is a number, so ``"10.0"`` and ``10.0`` are one."""
    if value is None or value is False or value == "":
        return ""
    if value is True:
        return True
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    try:
        return float(value)
    except (TypeError, ValueError):
        return value


def _same(a, b) -> bool:
    """Whether two run-option values are the same setting."""
    return _plain(a) == _plain(b)


class AnalyzeSampleStripMixin:
    """Mixed into ``AnalyzeTab``; every method binds to that instance."""

    _sample_strip: Notice | None = None
    _sample_timer: QTimer | None = None
    _sample: tuple[str, dict, Path] | None = None      # title, suggested settings, folder
    _sample_baseline: dict | None = None

    def show_sample_strip(self, title: str, preset: dict, folder: str) -> None:
        """Say the form was filled from the sample *title*, whose settings are *preset* (``pipeline_info``-shaped)."""
        options = dict((preset or {}).get("execution_options") or {})
        self._sample = (title, options, Path(folder))
        self._sample_baseline = None
        if self._sample_strip is None:
            self._sample_strip = Notice("", "", action_text=RESET)
            self._sample_strip.setObjectName("SampleStrip")
            self._sample_strip.actionTriggered.connect(self._reset_to_sample)
            self._section_widgets["Data"].body().layout().insertWidget(0, self._sample_strip)
            self._sample_timer = QTimer(self)
            self._sample_timer.setInterval(POLL_MS)
            self._sample_timer.timeout.connect(self._update_sample_strip)
            self._input_edit.textChanged.connect(lambda _text: self._update_sample_strip())
        self._sample_strip.show()
        self._sample_timer.start()
        self._update_sample_strip()

    def _clear_sample_strip(self) -> None:
        self._sample = self._sample_baseline = None
        self._sample_timer.stop()
        self._sample_strip.hide()

    def _sample_settled(self) -> bool:
        """Whether the folder's Z scan has answered. A restore waiting on it is put back in that same answer."""
        wanted = self._z_probe_wanted
        if not wanted:
            return True
        return self._z_probe is not None and self._z_probe_folder == wanted

    def _sample_form(self) -> dict:
        """Everything counted: the run options, and the run-time detection boxes beside them."""
        form = self._collect_run_options()
        for key, attr in DETECT_BOXES:
            box = getattr(self, attr, None)
            if box is not None:
                form[key] = box.isChecked()
        return form

    def _sample_changes(self) -> int:
        """How many settings differ from the form as the sample filled it."""
        _title, options, _folder = self._sample
        now, then = self._sample_form(), self._sample_baseline
        spelled = _opts_as_pinfo_keys(now)
        return sum(1 for key in set(now) | set(then)
                   if key != "raw" and not _same(now.get(key), then.get(key))
                   and not (key in options and _same(spelled.get(key), options[key])))

    def _sample_tracking_note(self) -> str:
        if not str(self._sample[1].get("track") or "").strip():
            return ""
        problem_of = getattr(self, "_local_tracking_problem", None)
        if problem_of is None:                                   # a build without the Tracking feature
            return TRACKING_NOT_IN_BUILD
        state = self._form_state
        if not state.track_on or state.remote_name is not None:
            return ""
        problem = problem_of()
        return TRACKING_NOTE.format(problem=problem) if problem else ""

    def _update_sample_strip(self) -> None:
        if self._sample is None:
            return
        title, _options, folder = self._sample
        text = self._form_state.input_dir.strip()
        if not text or Path(text) != folder:
            self._clear_sample_strip()
            return
        if self._sample_baseline is None and self._sample_settled():
            self._sample_baseline = self._sample_form()
        count = self._sample_changes() if self._sample_baseline is not None else 0
        lead = (FILLED_CHANGED.format(title=title, n=count, settings="setting" if count == 1 else "settings")
                if count else FILLED.format(title=title))
        note = self._sample_tracking_note()
        body = " ".join(part for part in (EDIT_HINT, note) if part)
        severity = ATTENTION if note else INFORMATION
        strip = self._sample_strip
        if (strip.lead(), strip.text()) != (lead, body):
            strip.setMessage(lead, body)
        if strip.severity() != severity:
            strip.setSeverity(severity)
        strip.action_button().setEnabled(self._sample_baseline is not None)

    def _reset_to_sample(self) -> None:
        if self._sample is None or self._sample_baseline is None:
            return
        self.hydrate_options(self._sample_baseline, set_input_path=False)
        self._apply_pipeline_info({"execution_options": dict(self._sample[1])}, set_input_path=False)
        for key, attr in DETECT_BOXES:
            if key in self._sample_baseline:
                getattr(self, attr).setChecked(self._sample_baseline[key])
        self._update_sample_strip()
