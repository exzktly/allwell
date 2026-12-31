"""The Analyze form's **Image correction & QC** section: its widgets and their rules.

One section of the form, gathered into one module, the way
:mod:`analyze.schema_section` and :mod:`analyze.seg_params` already are. It
came out of ``analyze/form.py`` because that file sat one line under its
budget while this section had two controls still to gain, and because the
section is genuinely cohesive: everything here is a pre-measurement decision
about the pixels, and nothing here is about segmentation or output.

Three independent things live under one heading, and the section's own
tooltip says so, because collapsing any two of them is the substitution this
subsystem exists to prevent:

* **The pixel corrections** — flat-field, then background subtraction. These
  change the measured values, so they can only be revisited by re-running.
* **The debris gate** — a size / shape rule about regions, applied at
  quantification time and editable afterwards in Review's Segmentation tab.
* **The focus measurement** — a per-cell number the run records and *does not
  act on*. See :func:`_build_focus_rows` for why the threshold is recorded
  rather than applied, which is the one decision in this module that is not
  obvious from the control.

Mixed into ``AnalyzeTabFormMixin``, so every widget still lands on the
``AnalyzeTab`` instance under the ``self._<name>`` attribute the rest of the
pane reaches for: ``analyze/pinfo.py`` restores them by name,
``analyze/form.py`` reads them when it assembles the run's options, and
``analyze/bg_map.py`` owns the background-map row this section hosts.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QWidget

from analyze import qc_controls as qc
from analyze.qc_controls import (  # noqa: F401 — the choices and defaults other modules and tests read from here
    BACKGROUND_OPTIONS,
    DEFAULT_BACKGROUND,
    DEFAULT_FLATFIELD,
    FLATFIELD_OPTIONS,
)
from ui.controls.binding import bound_of
from widgets.value_combo import ValueCombo
from widgets.wrap_checkbox import WrapCheckBox
from ui import text_roles


class AnalyzeQCSectionMixin:
    """The Image correction & QC section's builders. Binds to the ``AnalyzeTab``."""

    def _refresh_radius_hint(self) -> None:
        """Show, in the two radius boxes, what a blank one runs with: the pixel size the input's acquisition record states (or
        Pixel size, for a whole-volume run) turns Robust local mesh's 60 µm into pixels, else 100 px.

        The record is read once the input field settles (``_read_input_pixel_size``, called by ``settle_folder_banners``),
        never here: this runs on every form refresh, and a keystroke in the input field must open no file. Until the field
        settles on a folder whose record has been read, the hint is the one for an unknown pixel size."""
        edits = (getattr(self, "_tophat_radius_nir_edit", None), getattr(self, "_tophat_radius_fluor_edit", None))
        state = self._form_state
        pixel = state.pixel_size_typed if state.z_handling == "volume" else None
        if pixel is None:
            read_for, read_pixel = getattr(self, "_input_record_pixel", ("", None))
            if read_for and read_for == state.input_dir.strip():
                pixel = read_pixel
        text = qc.radius_hint(state.background, pixel)
        for edit in edits:
            if edit is not None:
                edit.setPlaceholderText(text)

    def _read_input_pixel_size(self) -> None:
        """Read the pixel size the settled input folder's acquisition record states, for the radius hint."""
        folder = self._form_state.input_dir.strip()
        pixel = None
        if folder:
            from pipeline.zstack_record import read_input_record
            from util.acquisition_record import recorded_pixel_size_um

            pixel = recorded_pixel_size_um(read_input_record(folder))
        self._input_record_pixel = (folder, pixel)
        self._refresh_radius_hint()

    def _build_image_correction_section(self, parent: QWidget) -> None:
        sec = self._image_correction_body = self._section(
            parent, "Image correction",
            collapsible=True, collapsed=False,
            summary=self._image_correction_summary,
            info="Applied per channel before measuring: flat-field (divide out "
                 "uneven illumination), then background subtraction (remove a "
                 "baseline). Both change the measured values, so they can only "
                 "be changed by re-running.",
        )

        r = self._row(sec, "Flat-field correction")
        self._flatfield_cb = ValueCombo(FLATFIELD_OPTIONS, r)
        # The dropdown doesn't persist, so this build default is what fresh runs
        # use; reprocessing a dataset still restores its saved pipeline_info value.
        self._flatfield_cb.setValue(DEFAULT_FLATFIELD)
        self._adopt_control(qc.FLATFIELD, self._flatfield_cb)
        r.layout().addWidget(self._flatfield_cb)
        r.layout().addStretch(1)

        rbg = self._row(sec, "Background subtraction")
        self._background_cb = ValueCombo(BACKGROUND_OPTIONS, rbg)
        # Robust local mesh is the method to reach for when background needs
        # removing — a sigma-clipped local background on a coarse grid
        # (SExtractor/Background2D style), robust to bright/confluent objects on
        # uneven background where the morphological methods (top-hat's square
        # halos, rolling disk) struggle — which is why it is listed first after
        # None. It is also the default: see DEFAULT_BACKGROUND.
        self._background_cb.setValue(DEFAULT_BACKGROUND)
        self._adopt_control(qc.BACKGROUND, self._background_cb)
        rbg.layout().addWidget(self._background_cb)
        rbg.layout().addStretch(1)

        # Radius / enable controls — folded in from the former standalone
        # "Top-Hat Background Subtraction" section. Each row holds a radius box, offered for
        # the methods that take a radius, and a Disable box, offered for every method but
        # none. The specs say when each is offered; the row (its label with them) shows while
        # either box is, and ``qc_controls.sync_hints`` words the label for what it holds.
        nir_row = self._row(sec, "Segmentation-channel radius")
        nir_item = nir_row.parentWidget()
        self._tophat_radius_nir_edit = self._spec_entry(nir_row, qc.RADIUS_NIR)
        self._no_tophat_nir_cb = self._spec_control(nir_row, qc.NO_TOPHAT_NIR)
        nir_row.layout().addStretch(1)
        fluor_row = self._row(sec, "Other channels' radius")
        fluor_item = fluor_row.parentWidget()
        self._tophat_radius_fluor_edit = self._spec_entry(fluor_row, qc.RADIUS_FLUOR)
        self._radius_help_icon = self._info_icon(fluor_row, qc.RADIUS_HELP)
        fluor_row.layout().addWidget(self._radius_help_icon)
        self._no_tophat_fluor_cb = self._spec_control(fluor_row, qc.NO_TOPHAT_FLUOR)
        fluor_row.layout().addStretch(1)
        # _row() returns the right-hand cell, not the full row — the
        # "Segmentation-channel radius" / "Other channels' radius" label lives in
        # the cell's parent, which is what a spec hides with its box.
        self._bg_radius_rows = (nir_item, fluor_item)
        for item, boxes in ((nir_item, (self._tophat_radius_nir_edit, self._no_tophat_nir_cb)),
                            (fluor_item, (self._tophat_radius_fluor_edit, self._no_tophat_fluor_cb))):
            self._form_binder.attach_group(item, [bound_of(box) for box in boxes])
        self._bg_radius_labels = tuple(item.findChild(QLabel, "", Qt.FindDirectChildrenOnly)
                                       for item in self._bg_radius_rows)
        self._disable_note_lbl = QLabel(qc.BLANK_DISABLE_NOTE, sec)
        text_roles.set_role(self._disable_note_lbl, text_roles.HELP)
        self._disable_note_lbl.setWordWrap(True)
        sec.layout().addWidget(self._disable_note_lbl)
        # What a blank box runs with follows the method, the input's record, the handling and the Pixel size, so it is
        # settled after every refresh of the form rather than by connecting each of those controls.
        self._after_form_refresh(AnalyzeQCSectionMixin._refresh_radius_hint)
        self._refresh_radius_hint()

        # fft_bandpass-only small-structure (high-frequency) cutoffs — the
        # optional low-pass that denoises for a true band-pass. 0 = high-pass
        # only (preserves signal; the default, faithful for quantification).
        fft_nir_row = self._row(sec, "Segmentation small px")
        self._fft_small_nir_edit = self._spec_entry(fft_nir_row, qc.FFT_SMALL_NIR, item=fft_nir_row.parentWidget())
        fft_nir_row.layout().addStretch(1)
        fft_fluor_row = self._row(sec, "Other small px")
        self._fft_small_fluor_edit = self._spec_entry(
            fft_fluor_row, qc.FFT_SMALL_FLUOR, item=fft_fluor_row.parentWidget())
        fft_fluor_row.layout().addStretch(1)
        fft_hint = QLabel(qc.FFT_HINT, sec)
        fft_hint.setProperty("textRole", "help")
        fft_hint.setWordWrap(True)
        sec.layout().addWidget(fft_hint)
        self._fft_small_rows = (fft_nir_row.parentWidget(), fft_fluor_row.parentWidget(), fft_hint)

        # robust_mesh-only tuning. These are algorithm constants (applied to all
        # channels), not per-channel like the radius: the tile size relative to
        # the radius, and the per-tile sigma-clip threshold.
        mesh_ratio_row = self._row(sec, "Mesh tile ratio")
        self._mesh_ratio_edit = self._spec_entry(mesh_ratio_row, qc.MESH_RATIO, item=mesh_ratio_row.parentWidget())
        mesh_ratio_row.layout().addStretch(1)
        mesh_sigma_row = self._row(sec, "Mesh sigma-clip")
        self._mesh_sigma_edit = self._spec_entry(mesh_sigma_row, qc.MESH_SIGMA, item=mesh_sigma_row.parentWidget())
        mesh_sigma_row.layout().addStretch(1)
        mesh_hint = QLabel(qc.MESH_HINT, sec)
        mesh_hint.setProperty("textRole", "help")
        mesh_hint.setWordWrap(True)
        sec.layout().addWidget(mesh_hint)
        self._mesh_param_rows = (mesh_ratio_row.parentWidget(), mesh_sigma_row.parentWidget(), mesh_hint)

        rbw = self._row(sec, "Background well")
        self._background_well_edit = self._spec_entry(rbw, qc.BACKGROUND_WELL)
        rbw.layout().addStretch(1)
        self._background_well_row = rbw.parentWidget()
        # Stated while the field is shown and empty: a correction that reads a
        # blank well cannot run without one, and the run would otherwise refuse
        # in a dialog about a field the user may never have looked at.
        self._background_well_needed_lbl = QLabel(qc.BLANK_WELL_NEEDED, sec)
        text_roles.set_role(self._background_well_needed_lbl, text_roles.HELP, tone=text_roles.FAILURE)
        self._background_well_needed_lbl.setWordWrap(True)
        sec.layout().addWidget(self._background_well_needed_lbl)

        self._build_background_map_row(sec)

        self._refresh_section_summary("Image correction")

    def _corrections_unused(self) -> bool:
        """Whether this run applies no Image correction: a nanowell run, whose fluorescence background is the
        Nanowell section's own (``--nanowell_fluor_background``) and which never reads the flat-field or the
        background method."""
        return bool(self._form_state.nanowell_on)

    def _hide_corrections_for_nanowells(self, on: bool) -> None:
        """Hide the Image correction section while Nanowell array is chosen: none of it applies to such a run."""
        body = getattr(self, "_image_correction_body", None)
        if body is not None and body.parentWidget() is not None:
            body.parentWidget().setVisible(not on)

    def _image_correction_summary(self) -> str:
        """The folded header's line: the two corrections, by their labels."""
        state = self._form_state
        return (f"{dict(FLATFIELD_OPTIONS).get(state.flatfield, state.flatfield)} · "
                f"{dict(BACKGROUND_OPTIONS).get(state.background, state.background)}")

    def _build_measurements_section(self, parent: QWidget) -> None:
        """What is measured beyond intensity, and what is filtered out: shape
        metrics, the debris gate and the per-cell focus measurement."""
        sec = self._section(
            parent, "Measurements & filters",
            collapsible=True, collapsed=True,
            summary=lambda: self._changed_summary("Measurements & filters"),
            info="Per-cell shape metrics, a size / solidity filter for debris "
                 "(editable later in Review's Segmentation tab), and the "
                 "per-cell focus measurement.\n\n"
                 "The per-cell focus measurement and its Out of focus cut "
                 "apply to the standard per-cell pipeline only. A nanowell "
                 "run ignores both: it always measures each nanowell's rim "
                 "sharpness instead, and Review's Nanowells page leaves out a "
                 "nanowell at any timepoint its rim was out of focus "
                 "(Rim focus, on the page's band).",
        )
        self._build_shape_metrics_row(sec)
        self._qc_remove_debris_cb = self._adopt_control(qc.REMOVE_DEBRIS, WrapCheckBox(qc.REMOVE_DEBRIS.label, sec))
        sec.layout().addWidget(self._qc_remove_debris_cb)

        # The size / solidity bounds only apply when debris removal is on, so
        # they are hidden entirely until it's checked (rather than showing greyed-out
        # orphan fields) — the cleaning-step options then read as one coherent
        # group that appears only when relevant. Each box's spec says so (``visible``) and the
        # binder hides its whole row, label included.
        ra = self._row(sec, "Min / max area (px)")
        ra_item = ra.parentWidget()
        self._qc_min_area_edit = self._spec_entry(ra, qc.QC_MIN_AREA, item=ra_item)
        self._qc_max_area_edit = self._spec_entry(ra, qc.QC_MAX_AREA, item=ra_item)
        ra.layout().addStretch(1)

        rs = self._row(sec, "Min solidity (0-1)")
        rs_item = rs.parentWidget()
        self._qc_min_solidity_edit = self._spec_entry(rs, qc.QC_MIN_SOLIDITY, item=rs_item)
        rs.layout().addStretch(1)
        self._qc_debris_rows = (ra_item, rs_item)

        self._build_focus_rows(sec)
        self._after_form_refresh(qc.sync_hints)

    def _build_shape_metrics_row(self, sec: QWidget) -> None:
        """The shape-metric picker: per-cell morphology features (emitted as
        ``shape_…`` columns; cell centroids are always recorded)."""
        from widgets.multi_select import MultiSelectButton

        row = self._row(sec, "Shape metrics", tooltip=qc.SHAPE_METRICS_TIP)
        self._shape_chips = MultiSelectButton(row, noun="metrics selected",
                                              empty_text="No metrics selected",
                                              title="Shape metrics")
        # The state holds the defaults in the picker's own order before the control shows it: the state is what a run
        # reads, and the picker lists its choices from the spec.
        self._form_state.shape_features = [o.value for o in qc.shape_options(None) if o.value in self._SHAPE_DEFAULTS]
        self._adopt_control(qc.SHAPE_METRICS, self._shape_chips)
        row.layout().addWidget(self._shape_chips, 1)

    def _build_focus_rows(self, sec: QWidget) -> None:
        """Per-cell focus: measure it by default, and state a cut without
        applying one.

        **The measurement is on by default and the cut is not set**, and the
        asymmetry is the whole design.

        Measuring costs a few percent of quantification time and one CSV
        column, and it is the only evidence a later reader has that part of a
        field was soft. A run without it cannot be asked the question
        afterwards without being re-run over the images, so the default is on
        and the checkbox is there for a user who knows they do not want the
        column.

        The cut is the opposite. It is mostly a number about a
        **microscope** — it depends on the point-spread function, the pixel
        size and the nuclear contrast. The column is a transition width in
        pixels, so gain, pedestal, brightness, nucleus size and crowding each
        move it by under 5 %, and a cut carries from plate to plate on one
        instrument at one magnification. Two things do move it and a user
        carrying a number between plates should know both: a clipped nucleus
        reads sharper (to 1.45x), and chromatin texture reaches 1.14x. Either
        way this application cannot guess it, and measuring said so rather than leaving it unexamined:
        Otsu's method on the per-cell values returns a number for a plate with
        nothing wrong with it and throws away two fifths of its good cells,
        and on a uniformly defocused plate it splits the bad population
        against itself and keeps three quarters of the cells it exists to
        catch. Otsu's own separability cannot tell those two cases apart from
        the useful ones, so there is nothing to gate a recommendation on.
        Review's Image Playground draws the distribution instead, which is
        where a user finds their own number.

        And the run **records** that number rather than acting on it. A
        threshold is what a user gets wrong the first time; a pipeline that
        dropped the cells would make revisiting it cost a re-run over the
        images, while a value recorded in ``pipeline_info.json`` seeds Review's
        Cell Gating tab, where the same cut is one tick to change and one tick
        to undo.
        """
        self._focus_metric_cb = self._adopt_control(qc.MEASURE_FOCUS, WrapCheckBox(qc.MEASURE_FOCUS.label, sec))
        sec.layout().addWidget(self._focus_metric_cb)

        rf = self._row(sec, "Out of focus below")
        self._focus_min_edit = self._spec_entry(rf, qc.FOCUS_MIN, item=rf.parentWidget())
        rf.layout().addStretch(1)

        focus_hint = QLabel(qc.FOCUS_HINT, sec)
        focus_hint.setProperty("textRole", "help")
        focus_hint.setWordWrap(True)
        sec.layout().addWidget(focus_hint)

        # The cut is meaningless without the column, so the whole group hides
        # with it rather than sitting greyed out — the same treatment the
        # debris bounds get above, and for the same reason. The cut's own row hides with its spec;
        # the hint under it is the section's (``qc_controls.sync_hints``).
        self._focus_rows = (rf.parentWidget(), focus_hint)

        # Visible in the state where the rows above are NOT: the metric is off
        # and a cut has been typed anyway. Without it that number is collected
        # by the form, skipped by the validator (its gate is falsy), dropped by
        # the service, and never mentioned -- a value the user entered and
        # watched disappear with the row it sat in.
        self._focus_dropped_hint = QLabel(qc.FOCUS_DROPPED, sec)
        text_roles.set_role(self._focus_dropped_hint, text_roles.HELP, tone=text_roles.ATTENTION)
        self._focus_dropped_hint.setWordWrap(True)
        self._focus_dropped_hint.setVisible(False)
        sec.layout().addWidget(self._focus_dropped_hint)

        # **Remembered between sessions**, alone among this form's fields, and
        # for the reason its own tooltip gives: the cut is a property of the
        # microscope rather than of the plate, so a user typing it afresh on
        # every run is being asked to re-derive a number the application just
        # told them carries between plates. Written on commit and seeded at
        # build; a dataset restore (``analyze.pinfo._apply_focus_settings``)
        # runs after the build and therefore still wins, which is the right
        # precedence -- what THIS dataset recorded beats what this user last
        # typed.
        self._focus_min_edit.editingFinished.connect(self._remember_focus_min)
        #: The focus cut the form holds and the Z setting (``pipeline.zstack_record.z_setting``) it is for, as
        #: ``(text, setting)``: typed, restored from a dataset or a job, or remembered from the last session. The box shows
        #: it only while the Z card reads that setting (a cut is on the focus scale of the pixels it was measured on).
        self._focus_cut: tuple[str, dict | None] = ("", None)
        self._focus_synced_for: dict | None = None
        self._focus_z_note = QLabel("", sec)
        self._focus_z_note.setProperty("textRole", "help")
        self._focus_z_note.setWordWrap(True)
        self._focus_z_note.setVisible(False)
        sec.layout().addWidget(self._focus_z_note)
        self._seed_focus_min_from_settings()
        self._after_form_refresh(AnalyzeQCSectionMixin._sync_focus_min_for_z)

    # ── the remembered cut ──────────────────────────────────────────────────

    #: Where the cut is kept between sessions. Namespaced under ``analyze/``
    #: so a second remembered field later is an obvious sibling rather than a
    #: bare key at the top level of everyone's settings file.
    FOCUS_MIN_SETTING = "analyze/focus_min"
    #: The Z setting the remembered cut was typed for, beside it: the column is on another scale under another Z
    #: handling, so a cut is only offered again for the setting it was set on.
    FOCUS_MIN_Z_SETTING = "analyze/focus_min_z_setting"

    def _focus_z_now(self) -> dict:
        """The Z setting the form would run with (``z_setting`` of the card's run options)."""
        from pipeline.zstack_record import z_setting

        return z_setting(opts=self._z_option_values())

    def _remembered_focus_cut(self) -> tuple[str, dict | None]:
        """``(cut, the Z setting it was set on)`` as last remembered; ``("", None)`` when none is. A cut remembered
        before the setting was kept reads as set on a run that had no Z handling (page 0 of each stack)."""
        import json

        from core.app_settings import app_settings
        from core.safe import swallow
        from pipeline.zstack_record import z_setting

        value, stamp = "", None
        with swallow("reading the remembered focus cut"):
            settings = app_settings()
            value = str(settings.value(self.FOCUS_MIN_SETTING, "") or "")
            raw = settings.value(self.FOCUS_MIN_Z_SETTING, "")
            if raw:
                with swallow("reading the Z setting the focus cut was set on"):
                    loaded = json.loads(str(raw))
                    stamp = z_setting(block=loaded) if isinstance(loaded, dict) else None
        if value and stamp is None:
            stamp = z_setting(block={})
        return value, stamp

    def _remember_focus_min(self) -> None:
        import json

        from core.app_settings import app_settings
        from core.safe import swallow

        text = self._form_state.focus_min.strip()
        self._focus_cut = (text, self._focus_z_now()) if text else ("", None)
        with swallow("remembering the focus cut"):
            settings = app_settings()
            if text:
                settings.setValue(self.FOCUS_MIN_SETTING, text)
                settings.setValue(self.FOCUS_MIN_Z_SETTING, json.dumps(self._focus_cut[1]))
            else:
                # A cleared box is a decision too, and leaving the old value in
                # the file would put it back on the next launch.
                settings.remove(self.FOCUS_MIN_SETTING)
                settings.remove(self.FOCUS_MIN_Z_SETTING)

    def _seed_focus_min_from_settings(self) -> None:
        value, stamp = self._remembered_focus_cut()
        if value and not self._form_state.focus_min.strip():
            self._focus_cut = (value, stamp)
        self._sync_focus_min_for_z(force=True)

    def _sync_focus_min_for_z(self, force: bool = False) -> None:
        """Show the form's focus cut only while the Z card reads the setting it is for, and say so when it does not.

        Runs after every refresh of the form but acts only when the card's setting changed (``force`` for the first
        call), so a user clearing the box is not undone. A cut typed since the box last committed belongs to the setting
        the card read before. Away from its setting the box is emptied with a note and the cut kept aside; back at it the
        cut returns. So ``--focus_min`` and ``--focus_min_z_setting`` never disagree with the run's Z setting."""
        from pipeline.zstack_record import setting_words

        edit = getattr(self, "_focus_min_edit", None)
        if edit is None:
            return
        now = self._focus_z_now()
        if not force and now == self._focus_synced_for:
            return
        before, self._focus_synced_for = self._focus_synced_for, now
        text = self._form_state.focus_min.strip()
        held, held_for = self._focus_cut
        if text and text != held:
            held, held_for = text, (before if before is not None else now)
            self._focus_cut = (held, held_for)
        if not held:                                # nothing held by this form: the last session's cut, if any
            held, held_for = self._remembered_focus_cut()
            self._focus_cut = (held, held_for)
        if not held:
            self._focus_z_note.setVisible(False)
        elif held_for == now:
            if not text:
                edit.setText(held)
            self._focus_z_note.setVisible(False)
        else:
            if text:
                edit.setText("")
            self._focus_z_note.setText(
                f"The cut you used before was set on {setting_words(held_for)}, so it is not filled in.")
            self._focus_z_note.setVisible(True)
