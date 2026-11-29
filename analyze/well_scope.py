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

from PySide6.QtWidgets import QWidget

from analyze import advanced_controls as adv
from analyze.advanced_controls import (  # noqa: F401 — the choice and the tips other code and tests read from here
    EXISTING_OUTPUT_OPTIONS,
    EXISTING_OUTPUT_TIP,
    FORCE_WELLS_TIP,
    ONLY_WELLS_TIP,
    SKIP_WELLS_TIP,
)
from analyze.domain.well_list import parse_well_list, well_scope_error
from widgets.value_combo import ValueCombo


class AnalyzeRunScopeMixin:
    """The Run scope section's builder. Binds to the ``AnalyzeTab``."""

    def _build_run_scope_section(self, parent: QWidget) -> None:
        sec = self._section(parent, "Run scope", collapsible=True, collapsed=True,
                            summary=self._run_scope_summary)
        row = self._row(sec, "If a well already has output", tooltip=EXISTING_OUTPUT_TIP)
        self._existing_output_cb = ValueCombo(EXISTING_OUTPUT_OPTIONS, row)
        # The state starts on what the pop-up's first choice means; the binder keeps the two equal from here on.
        self._form_state.existing_output = self._existing_output_cb.value()
        self._adopt_control(adv.EXISTING_OUTPUT, self._existing_output_cb)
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
    for label, attr, spec in (("Only these wells", "_only_wells_edit", adv.ONLY_WELLS),
                              ("Skip these wells", "_skip_wells_edit", adv.SKIP_WELLS),
                              ("Force these wells", "_force_wells_edit", adv.FORCE_WELLS)):
        row = form._row(sec, label)
        setattr(form, attr, form._spec_control(row, spec, stretch=1))


def well_scope_options(form) -> dict:
    """The run options the three fields contribute."""
    state = form._form_state
    return {"only_wells": parse_well_list(state.only_wells), "skip_wells": parse_well_list(state.skip_wells),
            "force_wells": parse_well_list(state.force_wells)}
