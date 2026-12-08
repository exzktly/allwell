"""The Analyze form's **Auto-threshold** section: its builder, the folded header's summary and the control-well check.

Split from ``analyze/form.py`` (which has no headroom) as one cohesive piece: the switch in the section's header, the
method, the two control wells, and the rule that blocks a run when the wells are half-given or unusable. The specs are in
``analyze.advanced_controls``; the form inherits this mixin, so every name stays reachable on the form.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QWidget

from analyze import advanced_controls as adv
from analyze.form_controls import AUTO_THRESHOLD_METHODS as _AUTO_THRESHOLD_METHODS
from util.well_token import canonical_well_label, is_valid_well_name


class AnalyzeAutoThresholdSectionMixin:
    """The Auto-threshold section's builder and rules. Binds to the ``AnalyzeTab``."""

    def _build_auto_threshold_section(self, parent: QWidget) -> None:
        """Auto-threshold — every threshold-related control in one place.

        Three controls, in the order they apply: the checkbox drives the
        pipeline's ``--no_auto_threshold``; the method combo picks how the cut is
        chosen; the two well fields name the controls the second method compares.

        The method is an explicit choice rather than being inferred from whether
        the wells are filled, so switching back to Otsu does not lose them.
        Collapsed by default, like the other optional sections.
        """
        # The switch sits in the section header, so whether thresholds will be
        # calculated can be read — and changed — with the section folded.
        self._auto_threshold_cb = self._spec_control(None, adv.AUTO_THRESHOLD)
        sec = self._section(
            parent, "Auto-threshold",
            collapsible=True, collapsed=True,
            switch=self._auto_threshold_cb,
            summary=self._auto_threshold_summary,
            info="After a run finishes, All-Well can pick a default 'on' "
                 "threshold for each channel and store it with the dataset, so "
                 "the Cell Gating tab opens with sensible values. Otsu (the "
                 "default) splits cell signal from background across the whole "
                 "dataset. Control wells instead take the cut that best "
                 "separates a well you know is ON from one you know is OFF, "
                 "which is usually the better answer because it is anchored to "
                 "biology rather than to pixel statistics. The segmentation "
                 "channel is always set to 0 — it defines cell boundaries and is "
                 "not something to gate on.",
        )

        rmethod = self._row(sec, "Method")
        self._auto_threshold_method_row = rmethod.parentWidget()
        self._auto_threshold_method_cb = self._spec_control(rmethod, adv.AUTO_THRESHOLD_METHOD,
                                                            item=self._auto_threshold_method_row)
        rmethod.layout().addStretch(1)

        # Each row's spec says when it is offered (the method while the pass is on, the wells while it compares
        # controls). The text is left alone when they hide — switching to Otsu and back must not cost the user
        # their wells.
        rpos = self._row(sec, "Positive control well")
        self._pos_control_well_edit = self._spec_entry(rpos, adv.POS_CONTROL_WELL, item=rpos.parentWidget())
        rpos.layout().addStretch(1)

        rneg = self._row(sec, "Negative control well")
        self._neg_control_well_edit = self._spec_entry(rneg, adv.NEG_CONTROL_WELL, item=rneg.parentWidget())
        rneg.layout().addStretch(1)

        # ``_row`` returns the right-hand cell; the labels live in its parent,
        # so the rows are the parents or the labels stay behind on their own.
        self._auto_threshold_rows = (rpos.parentWidget(), rneg.parentWidget())
        # The folded header says what the pass will do; it follows the binder's state.
        self._after_form_refresh(lambda page: page._refresh_section_summary("Auto-threshold"))

    def _auto_threshold_summary(self) -> str:
        """The folded header's line: what the pass will do."""
        if not self._form_state.auto_threshold:
            return ""
        return _AUTO_THRESHOLD_METHODS.get(self._form_state.auto_threshold_method, "")

    def _auto_threshold_method(self) -> str:
        """``"otsu"`` or ``"controls"`` — the selected estimator."""
        return str(self._form_state.auto_threshold_method or "otsu")

    def _auto_threshold_validation_error(self, *, check_input: bool = True) -> str | None:
        """Block the run when the control wells are half-given or unusable.

        ``None`` when valid — including the pass being off or Otsu selected,
        neither of which reads the well fields.
        """
        if not self._form_state.auto_threshold:
            return None
        if self._auto_threshold_method() != "controls":
            return None       # Otsu needs no wells; any text is dormant
        pos = self._form_state.pos_control_well.strip()
        neg = self._form_state.neg_control_well.strip()
        if not pos or not neg:
            missing = "positive" if not pos else "negative"
            return (
                f"The control-well method needs both wells — the {missing} "
                f"control well is empty.\n\n"
                "The threshold is chosen from the separation between the two "
                "wells, so one on its own says nothing. Switch Method back to "
                "Otsu if you don't have a pair."
            )
        bad = [w for w in (pos, neg) if not is_valid_well_name(w)]
        if bad:
            label = ", ".join(f"'{w}'" for w in bad)
            return (f"Control well {label} is not a valid 96-well position.\n\n"
                    "Use a row letter A–H followed by a column number 1–12 "
                    "(e.g. B02).")
        if canonical_well_label(pos) == canonical_well_label(neg):
            return ("The positive and negative control wells are the same well "
                    f"('{pos}').\n\nThey have to differ — the threshold comes "
                    "from the separation between them.")
        input_dir = Path(self._form_state.input_dir.strip())
        from services.input_resolution_service import well_present_in_input
        missing_wells = [w for w in (pos, neg) if check_input  # False: input not readable yet
                         and not well_present_in_input(input_dir, w)]
        if missing_wells:
            label = ", ".join(f"'{w}'" for w in missing_wells)
            return (f"Control well {label} was not found in the input folder.\n\n"
                    f"The threshold pass reads each control well's measurements "
                    f"after the run — confirm they exist in:\n{input_dir}")
        return None
