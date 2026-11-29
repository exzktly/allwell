"""The Analyze form's **Run scope** section: what to do with wells that
already have output, and which wells to run.

**Existing output** is one three-way choice — skip such a well, fill in what it
is missing, or redo it — and is the pipeline's ``--incremental`` / ``--force``
pair. It was two checkboxes, which allowed a fourth state the pipeline resolved
silently (``--force`` wins, ``--incremental`` is ignored) and which a tooltip
had to explain.

Then the three per-well fields.

*Only these wells* narrows a run to a subset of the plate
(``process_microscopy --only_wells``); *Skip these wells* leaves named wells out
of it — the run takes them off the plate's well list and runs the rest as that
same subset (``PipelineRunner._apply_skip_wells``), so a skipped well's output
and records are left as they are; *Force these wells* re-segments named wells
from scratch (``--force_wells``). All three are visible fields rather than
hidden run state, because each changes what a run does to wells the user may not
be looking at, so they must never be something the user cannot see or clear.
The two "complete this run" handoffs (Datasets → Validate & Repair, Review →
Home) fill them with the wells that still need work.

Held apart from ``analyze/form.py`` for the reason ``analyze/qc_section.py``
is: that file sits at its line budget.
"""

from __future__ import annotations

from analyze.form_controls import follow_text, follow_value

from PySide6.QtWidgets import QLineEdit, QWidget

from analyze.domain.well_list import parse_well_list, well_scope_error
from ui.text_roles import NOT_SET
from widgets.value_combo import ValueCombo

#: The existing-output choice, ``(value, label)``. ``skip`` is the pipeline's
#: default (neither flag); ``incremental`` and ``force`` are its two flags.
EXISTING_OUTPUT_OPTIONS = (
    ("skip", "Skip it"),
    ("incremental", "Fill in what's missing"),
    ("force", "Redo it"),
)

EXISTING_OUTPUT_TIP = (
    "What a run does to a well whose output is already in the output folder.\n"
    "• Skip it (default): leave the well as it is.\n"
    "• Fill in what's missing: process only the fields and timepoints its "
    "output lacks and merge them in — how a crashed or partial run is "
    "finished.\n"
    "• Redo it: process every well from scratch and overwrite its output.")

ONLY_WELLS_TIP = (
    "Comma-separated wells to process — and no others. Every other well's "
    "output, and its records in pipeline_info.json, are left exactly as they "
    "are. The run refuses to start if a named well is not in the input. Empty "
    "means the whole plate.\n"
    "Combine with Fill in what's missing to finish partial wells, and with Force these "
    "wells to regenerate named ones. This field is never restored from a "
    "previous run's settings: a subset is a decision for this run only.\n"
    "A colon writes a rectangle of wells: A01:C06 is rows A–C, columns 1–6.")

SKIP_WELLS_TIP = (
    "Comma-separated wells to leave out of this run: they are not processed, "
    "and their output and records in pipeline_info.json are left exactly as "
    "they are. Every other well runs (or, with Only these wells, every well "
    "named there that is not skipped). A skipped well is skipped even if Force "
    "these wells names it. A named well the input does not hold is reported "
    "in the log. Never restored from a previous run's settings.\n"
    "A colon writes a rectangle of wells: A01:C06 is rows A–C, columns 1–6.")

FORCE_WELLS_TIP = (
    "Comma-separated wells to reprocess in full, whatever else the run "
    "decides. A well whose <WELL>_out.zip exists but whose measurements "
    "CSV is missing looks complete to an incremental run — its archive "
    "members are counted as already done — so only forcing it "
    "regenerates the CSV. Re-segments those wells and overwrites their "
    "outputs; everything else is unaffected.\n"
    "A colon writes a rectangle of wells: A01:C06 is rows A–C, columns 1–6.")


class AnalyzeRunScopeMixin:
    """The Run scope section's builder. Binds to the ``AnalyzeTab``."""

    def _build_run_scope_section(self, parent: QWidget) -> None:
        sec = self._section(parent, "Run scope", collapsible=True, collapsed=True,
                            summary=self._run_scope_summary)
        row = self._row(sec, "If a well already has output", tooltip=EXISTING_OUTPUT_TIP)
        self._existing_output_cb = ValueCombo(EXISTING_OUTPUT_OPTIONS, row)
        self._existing_output_cb.setToolTip(EXISTING_OUTPUT_TIP)
        self._form_state.existing_output = self._existing_output_cb.value()
        follow_value(self, "existing_output", self._existing_output_cb)
        row.layout().addWidget(self._existing_output_cb, 1)
        build_well_scope_rows(self, sec)

    def _run_scope_summary(self) -> str:
        """The folded header's line: anything that is not "every well, skip
        what is done"."""
        parts = []
        choice = self._form_state.existing_output
        if choice != "skip":
            parts.append(self._existing_output_cb.currentText())
        only = self._form_state.only_wells.strip()
        if only:
            parts.append(f"only {only}")
        skipped = self._form_state.skip_wells.strip()
        if skipped:
            parts.append(f"skip {skipped}")
        forced = self._form_state.force_wells.strip()
        if forced:
            parts.append(f"redo {forced}")
        return " · ".join(parts)

    def _well_scope_validation_error(self, *, check_input: bool = True) -> str | None:
        """Block the run when a scope field holds an entry that is not a well or a range of wells.

        *check_input* is accepted for the run-problem roster's signature and not read: the check is
        about the text alone.
        """
        del check_input
        state = self._form_state
        fields = {}
        for label, attr, value in (("Only these wells", "_only_wells_edit", state.only_wells),
                                   ("Skip these wells", "_skip_wells_edit", state.skip_wells),
                                   ("Force these wells", "_force_wells_edit", state.force_wells)):
            if getattr(self, attr, None) is not None:
                fields[label] = value
        return well_scope_error(fields)

    def _set_existing_output(self, *, force=None, incremental=None) -> None:
        """Set the choice from the pipeline's two flags, as a sidecar records
        them: ``force`` wins, as it does in the pipeline. ``None`` for both
        leaves the choice alone."""
        if (force is None and incremental is None) or not hasattr(self, "_existing_output_cb"):
            return
        if force:
            self._existing_output_cb.setValue("force")
        elif incremental:
            self._existing_output_cb.setValue("incremental")
        else:
            self._existing_output_cb.setValue("skip")


def build_well_scope_rows(form, sec: QWidget) -> None:
    """Add the three rows to *sec*, storing ``_only_wells_edit``,
    ``_skip_wells_edit`` and ``_force_wells_edit`` on *form* (the ``AnalyzeTab``)."""
    for label, attr, tip in (("Only these wells", "_only_wells_edit", ONLY_WELLS_TIP),
                             ("Skip these wells", "_skip_wells_edit", SKIP_WELLS_TIP),
                             ("Force these wells", "_force_wells_edit", FORCE_WELLS_TIP)):
        row = form._row(sec, label)
        edit = QLineEdit(row)
        edit.setPlaceholderText("all wells" if attr == "_only_wells_edit" else NOT_SET)
        edit.setToolTip(tip)
        row.layout().addWidget(edit, 1)
        setattr(form, attr, edit)
        follow_text(form, attr.strip("_").replace("_edit", ""), edit)


def well_scope_options(form) -> dict:
    """The run options the three fields contribute."""
    state = form._form_state
    return {"only_wells": parse_well_list(state.only_wells), "skip_wells": parse_well_list(state.skip_wells),
            "force_wells": parse_well_list(state.force_wells)}
