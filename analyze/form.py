"""Analyze-tab form construction (Qt widget builders), split from analyze/tab.py.

``AnalyzeTab`` mixes in :class:`AnalyzeTabFormMixin` to inherit the ``_build_*``
section builders verbatim — they still bind to ``self`` exactly as before, so
this is a pure relocation (no behaviour change), trimming the 1.8k-line god-class
down to its run / validation / log-poll core. The schema vocabulary constants
live here too (the form reads them) and are re-exported by ``analyze.tab``.

Restoring a prior run's settings from its ``pipeline_info.json`` sidecar is its
own cohesive job and lives in ``analyze/pinfo.py``; the form's own chrome
(``_section``/``_row``/``_entry``/``_info_icon``/``reveal_section``) lives in
``analyze/form_chrome.py``; the per-method segmentation params, thresholds and
hints in ``analyze/seg_params.py``; the Image correction & QC section in
``analyze/qc_section.py``. This mixin inherits them all, so every
name stays reachable on the form exactly where callers expect it.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QHBoxLayout, QLabel, QLineEdit,
    QSizePolicy, QVBoxLayout, QWidget,
)

from analyze.advanced_section import AnalyzeAdvancedSectionMixin
from analyze.form_chrome import AnalyzeFormChromeMixin
from analyze.form_state import DEFAULT_SEG_METHOD
from analyze.form_controls import (
    COPY_FROM_RUN,
    INPUT_BROWSE,
    SEG_METHOD,
    follow_checked,
    follow_form,
    follow_text,
    follow_value_data,
)
from ui.controls.build import build_control, render_actions
from analyze.storage_options import storage_options
from analyze.well_scope import AnalyzeRunScopeMixin, well_scope_options
from analyze.domain.fields import (  # noqa: F401 — re-exported for analyze.tab
    _INT_FIELDS,
    _numeric_option_errors,
)
from analyze.pinfo import AnalyzePipelineInfoMixin
from analyze.presets import AnalyzePresetsMixin
from analyze.nanowell_hook import nanowell_section_mixin
from analyze.qc_section import AnalyzeQCSectionMixin
from analyze.run_footer import AnalyzeRunFooterMixin
from analyze.schema_section import AnalyzeSchemaSectionMixin
from analyze.section_summaries import AnalyzeSectionSummaryMixin
from analyze.seg_params import AnalyzeSegParamsMixin

# ---------------------------------------------------------------------------
# Schema vocabulary — shared with process_microscopy and well_plate_zipper via
# util.schema, so the Analyze form's field picker offers exactly the tokens the
# pipeline parses. This module previously kept its own copy "in sync with
# process_microscopy.py" by hand, which is the arrangement util.schema exists
# to replace. The picker widget itself is shared with the Datasets pane's Zip
# Loose Folder page — see widgets/schema_picker.py.
# ---------------------------------------------------------------------------
from util.schema import SCHEMA_FIELDS, DEFAULT_SCHEMA, DEFAULT_SEP  # noqa: F401 (re-export)
from util.well_token import canonical_well_label, is_valid_well_name
from ui import buttons, theme
from ui.text_roles import NOT_SET


#: The nanowell section, or a stand-in that is nothing, by the build's profile (``analyze.nanowell_hook``).
AnalyzeNanowellSectionMixin = nanowell_section_mixin()


#: The auto-threshold methods, ``{value: label}``, in the order the picker lists them.
_AUTO_THRESHOLD_METHODS = {"otsu": "Otsu (whole dataset)", "controls": "Positive / negative controls"}


class AnalyzeTabFormMixin(AnalyzeFormChromeMixin, AnalyzeAdvancedSectionMixin,
                          AnalyzeNanowellSectionMixin, AnalyzeSectionSummaryMixin,
                          AnalyzePipelineInfoMixin, AnalyzePresetsMixin, AnalyzeQCSectionMixin,
                          AnalyzeRunFooterMixin, AnalyzeRunScopeMixin,
                          AnalyzeSchemaSectionMixin,
                          AnalyzeSegParamsMixin):
    """The Analyze-tab Qt form builders. Mixed into ``AnalyzeTab`` (with
    ``QWidget``); every method binds to the ``AnalyzeTab`` instance ``self``."""

    def _build_form(self, parent: QWidget) -> None:
        """The form, one section per question a run asks, in the order a user
        answers them: what data, how its files are named, which channels, how
        to segment, how to correct, what to measure, which wells, and the
        rarely-changed rest. The run controls are not a section: they are the
        footer pinned under the form (``analyze.run_footer``)."""
        self._build_page_header(parent)
        self._build_banner_strips(parent)
        self._build_data_section(parent)
        self._build_schema_section(parent)
        self._build_channels_section(parent)
        self._build_segmentation_section(parent)
        self._refresh_schema_preview()
        # Shown only for a nanowell plate (Plate type, in Channels).
        self._build_nanowell_section(parent)
        self._build_image_correction_section(parent)
        self._build_measurements_section(parent)
        self._build_auto_threshold_section(parent)
        self._build_run_scope_section(parent)
        self._build_advanced_section(parent)
        # Shown only while a remote is chosen in the run footer.
        self._build_remote_options_section(parent)
        parent.layout().addStretch(1)
        follow_form(self)
        self._form_binder.refresh()
        self._normalise_field_widths(parent)
        self._snapshot_form_defaults()
        # The wheel scrolls the form rather than changing the field under the pointer — a filter on each of this
        # form's dropdowns and number boxes, never one on the application (core/wheel_guard.py says why).
        from core import wheel_guard
        wheel_guard.keep_guarding(parent)

    def _build_page_header(self, parent: QWidget) -> None:
        """The page's title, with the two shortcuts that fill the whole form as quiet commands beside it: a
        previous run's settings (its pipeline_info.json, input folder included — to re-run a failed run or append
        new data) and the user's own named presets (``analyze/presets.py``)."""
        from ui.page_chrome import PageHeader

        (self._open_pinfo_btn,) = render_actions([COPY_FROM_RUN], self._form_binder)
        presets = self._build_presets_button(None)
        buttons.set_kind(presets, buttons.QUIET)
        parent.layout().addWidget(PageHeader("New run", parent, commands=(self._open_pinfo_btn, presets)))

    def _build_data_section(self, parent: QWidget) -> None:
        """The input folder and what it resolves to."""
        sec = self._section(parent, "Data")

        in_pick = self._row(sec, "Input folder")
        ipl = in_pick.layout()
        self._input_edit = QLineEdit(in_pick)
        self._input_edit.setReadOnly(True)
        self._input_edit.setPlaceholderText(NOT_SET)
        self._input_edit.setMinimumWidth(0)
        self._input_edit.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        ipl.addWidget(self._input_edit, 1)
        # Never disabled: choosing a folder is what lets the schema be detected,
        # so a lock on the folder until the schema was valid pointed each half
        # of the form at the other. A schema problem stops Run instead.
        (self._browse_btn,) = render_actions([INPUT_BROWSE], self._form_binder)
        ipl.addWidget(self._browse_btn)

        # Where the run writes, once the input resolves to an output folder:
        # "—" on its own said nothing, so the row is hidden until then.
        self._output_row = QWidget(sec)
        orl = QHBoxLayout(self._output_row)
        orl.setContentsMargins(0, 0, 0, 0)
        orl.setSpacing(theme.Spacing.xs)
        out_cap = QLabel("Output to", self._output_row)
        out_cap.setProperty("textRole", "help")
        orl.addWidget(out_cap, 0, Qt.AlignTop)
        self._output_lbl = QLabel("", self._output_row)    # hidden until a folder is chosen
        self._output_lbl.setWordWrap(True)
        self._output_lbl.setMinimumWidth(0)
        orl.addWidget(self._output_lbl, 1)
        sec.layout().addWidget(self._output_row)
        self._output_row.setVisible(False)

        self._layout_lbl = QLabel("", sec)
        self._layout_lbl.setWordWrap(True)
        sec.layout().addWidget(self._layout_lbl)
        self._set_status(self._layout_lbl, "", quiet=False)


        # The state follows the display on every change, typed or set (a pick, a preset, a sidecar, a queued job),
        # before anything reacts to it; every reader reads the state.
        self._input_edit.textChanged.connect(lambda text: setattr(self._form_state, "input_dir", text))
        self._input_edit.textChanged.connect(lambda _: (self.forget_carried_run_problems(), self._refresh_output()))
        self._form_binder.refresh()

    def _build_channels_section(self, parent: QWidget) -> None:
        """What the plate is, and its channels: one row each, with its role."""
        sec = self._section(parent, "Channels")
        # Standard plate / Nanowell array, from the nanowell section when the
        # build has one (``analyze.nanowell_section``).
        plate_type = getattr(self, "_build_plate_type_row", None)
        if callable(plate_type):
            plate_type(sec)

        fl_header = self._subheading(
            sec, "Channels in the filenames",
            info="One row per channel name as it appears in the filenames. "
                 "Every channel is quantified; mark smFISH channels for spot "
                 "counting, and at most one Phase (brightfield) channel, which "
                 "skips correction and is what Label-free segments.")
        self._fluor_header = fl_header  # for an OME-mode hide nothing performs yet

        self._fluor_frame = QWidget(sec)
        self._fluor_frame_layout = QVBoxLayout(self._fluor_frame)
        self._fluor_frame_layout.setContentsMargins(0, 0, 0, 0)
        self._fluor_frame_layout.setSpacing(theme.Spacing.xs)
        sec.layout().addWidget(self._fluor_frame)
        self._fluor_add_row("GFP")
        self._build_channel_list_controls(sec)

    def _follow_seg_method(self, _index: int = 0) -> None:
        """The method picker changed (a person, a restore or the nanowell mode): the state follows, before anything reacts."""
        self._form_state.seg_method = self._seg_method_cb.currentData() or DEFAULT_SEG_METHOD
        self._form_binder.refresh()          # the tooltip names the chosen method

    def _build_segmentation_section(self, parent: QWidget) -> None:
        """The method, the channel it segments, and the method's own settings."""
        sec = self._section(parent, "Segmentation")

        seg_row = self._row(sec, "Method")
        # A spec (analyze/form_controls.py): the methods this build can run, the tooltip naming the chosen one, and
        # the reason the picker is fixed in nanowell mode. The state follows the picker on every change.
        widget, adapter = build_control(SEG_METHOD, seg_row, store=self._form_binder.store)
        self._form_binder.attach(SEG_METHOD, widget, adapter, home=SEG_METHOD.place.home)
        self._seg_method_cb = widget
        self._seg_method_cb.currentIndexChanged.connect(self._follow_seg_method)
        seg_row.layout().addWidget(self._seg_method_cb, 1)
        self._form_binder.refresh()          # fills the methods and shows the state's, now that it is in its row
        # The method's "use when…" line sits under the picker it describes. It
        # turns into the segmentation error, in the error style, while the
        # method cannot run.
        self._segmentation_hint_lbl = QLabel("", sec)
        self._segmentation_hint_lbl.setProperty("textRole", "help")
        self._segmentation_hint_lbl.setWordWrap(True)
        sec.layout().addWidget(self._segmentation_hint_lbl)
        self._seg_method_cb.currentIndexChanged.connect(lambda _: self._refresh_segmentation_hints())

        nuc_row = self._row(sec, "Segmentation channel")
        # The whole row, not the field cell ``_row`` returns: the label lives in
        # the cell's parent, so hiding the cell alone (Label-free mode) left
        # "Segmentation channel" floating beside nothing.
        self._nuclear_row_widget = nuc_row.parentWidget()
        self._build_segmentation_channel_field(nuc_row, sec)
        self._nuclear_token_edit.textChanged.connect(lambda _: self._refresh_schema_preview())
        self._nuclear_token_edit.textChanged.connect(lambda _: self._refresh_segmentation_hints())

        # Per-method parameter pages + the shared StarDist thresholds
        # (analyze.seg_params.AnalyzeSegParamsMixin).
        self._build_seg_param_stack(sec)
        self._refresh_segmentation_hints()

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
        self._auto_threshold_cb = QCheckBox("On")
        self._auto_threshold_cb.setChecked(True)
        self._auto_threshold_cb.setToolTip(
            "Calculate cell-gating thresholds when the run finishes. On "
            "(default): a per-channel threshold is written with the dataset. "
            "Off: none are written and Cell Gating starts from its own defaults.")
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
        self._auto_threshold_method_cb = QComboBox(rmethod)
        for _value, _label in _AUTO_THRESHOLD_METHODS.items():
            self._auto_threshold_method_cb.addItem(_label, _value)
        self._auto_threshold_method_cb.setToolTip(
            "Otsu: split each channel's per-cell signal from image background, "
            "pooled across the dataset — no controls needed, but it cannot tell "
            "which cells are biologically positive.\n"
            "Positive / negative controls: sweep for the cut that best separates "
            "the two named wells."
        )
        rmethod.layout().addWidget(self._auto_threshold_method_cb)
        rmethod.layout().addStretch(1)
        self._auto_threshold_method_row = rmethod.parentWidget()

        rpos = self._row(sec, "Positive control well")
        self._pos_control_well_edit = self._entry(rpos, "", width=160)
        self._pos_control_well_edit.setPlaceholderText("e.g. B02")
        self._pos_control_well_edit.setToolTip(
            "A well where the signal is known to be ON. Optional — but if you "
            "give one you must give the negative control too."
        )
        rpos.layout().addStretch(1)

        rneg = self._row(sec, "Negative control well")
        self._neg_control_well_edit = self._entry(rneg, "", width=160)
        self._neg_control_well_edit.setPlaceholderText("e.g. B11")
        self._neg_control_well_edit.setToolTip(
            "A well where the signal is known to be OFF. The threshold chosen "
            "for each channel is the one that best separates this well from the "
            "positive control."
        )
        rneg.layout().addStretch(1)

        # ``_row`` returns the right-hand cell; the labels live in its parent,
        # so hide the parents or the labels stay behind on their own.
        self._auto_threshold_rows = (rpos.parentWidget(), rneg.parentWidget())

        # The state follows the three boxes (before the handlers below react to it).
        follow_checked(self, "auto_threshold", self._auto_threshold_cb)
        follow_value_data(self, "auto_threshold_method", self._auto_threshold_method_cb)
        follow_text(self, "pos_control_well", self._pos_control_well_edit)
        follow_text(self, "neg_control_well", self._neg_control_well_edit)

        def _sync_auto_threshold(_=None) -> None:
            on = self._form_state.auto_threshold
            self._auto_threshold_method_row.setVisible(on)
            self._refresh_section_summary("Auto-threshold")
            # Text is left alone — switching to Otsu and back must not cost the
            # user their wells.
            wells = on and self._auto_threshold_method() == "controls"
            for row in self._auto_threshold_rows:
                row.setVisible(wells)

        self._auto_threshold_cb.toggled.connect(_sync_auto_threshold)
        self._auto_threshold_method_cb.currentIndexChanged.connect(_sync_auto_threshold)
        _sync_auto_threshold()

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

    def _collect_run_options(self) -> dict:
        """The form's fields as one run-options dict. Every numeric field is
        carried as the **raw text** the user typed: coercing here would put the
        value out of ``_numeric_option_errors``' reach, which cannot tell a typo
        from a deliberate blank once both have become ``0.0``.
        ``build_pipeline_args`` coerces once, after validation has had its say.
        """
        method = self._seg_method()
        cyto = self._form_state.cytoplasm_token.strip()
        if method != "stardist_seeded_watershed_cell":
            cyto = ""
        sd_prob, sd_nms = self._stardist_threshold_values()
        opts = dict(
            raw=Path(raw_text) if (raw_text := self._form_state.input_dir.strip()) else "",
            scratch_dir=self._form_state.scratch_dir.strip() or None,
            nuclear_token=self._form_state.nuclear_token.strip() or "NIR",
            fluor_tokens=self._fluor_tokens_list(),
            csv_prefix=self._form_state.csv_prefix.strip() or "measurements",
            tophat_radius_nir=self._form_state.tophat_radius_nir,
            tophat_radius_fluor=self._form_state.tophat_radius_fluor,
            fft_small_nir=self._form_state.fft_small_nir,
            fft_small_fluor=self._form_state.fft_small_fluor,
            mesh_ratio=self._form_state.mesh_ratio,
            mesh_sigma=self._form_state.mesh_sigma,
            no_tophat_nir=self._form_state.no_tophat_nir,
            no_tophat_fluor=self._form_state.no_tophat_fluor,
            # Always-on (no longer user options): zip in/out.
            compress_input_well_folders=True,
            compress_output_well_folders=True,
            remote_batch_size=self._form_state.remote_batch_size,
            remote_upload_ahead=self._form_state.remote_upload_ahead,
            force=self._form_state.existing_output == "force",
            incremental=self._form_state.existing_output == "incremental",
            **well_scope_options(self),
            **storage_options(self),
            cpu_only=self._form_state.cpu_only,
            allow_low_disk=self._form_state.allow_low_disk,
            tf_threads=self._form_state.tf_threads,
            workers=self._form_state.workers,
            stardist_tile_px=self._form_state.stardist_tile_px,
            stardist_prob_thresh=sd_prob,
            stardist_nms_thresh=sd_nms,
            filename_schema=self._build_schema_arg(),
            filename_sep=self._form_state.filename_sep,
            smfish_tokens=self._smfish_tokens_list(),
            shape_features=list(self._form_state.shape_features),
            **self._correction_options(),
            auto_threshold=self._form_state.auto_threshold,
            run_check=self._form_state.run_check,
            auto_threshold_method=self._auto_threshold_method(),
            pos_control_well=self._form_state.pos_control_well.strip(),
            neg_control_well=self._form_state.neg_control_well.strip(),
            qc_remove_debris=self._form_state.qc_remove_debris,
            qc_min_area=self._form_state.qc_min_area.strip(),
            qc_max_area=self._form_state.qc_max_area.strip(),
            qc_min_solidity=self._form_state.qc_min_solidity.strip(),
            measure_focus=self._form_state.measure_focus,
            focus_min=self._form_state.focus_min.strip(),
            phase_token=self._phase_token(),
            segmentation_method=method,
            cytoplasm_token=cyto,
            min_nucleus_area_px=self._form_state.min_nucleus_area.strip(),
            cellpose_model=self._form_state.cellpose_model,
            cellpose_diameter=self._form_state.cellpose_diameter.strip(),
            cellpose_flow_threshold=self._form_state.cellpose_flow_threshold.strip(),
            cellpose_cellprob_threshold=self._form_state.cellpose_cellprob_threshold.strip(),
            cellpose_nuclei_channel=self._form_state.cellpose_nuclei_channel.strip(),
            **self._nanowell_option_values(),
        )
        return opts
