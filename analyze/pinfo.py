"""Restoring a prior run's settings into the Analyze form.

``AnalyzeTabFormMixin`` inherits :class:`AnalyzePipelineInfoMixin` for the one
cohesive job of reading a ``pipeline_info.json`` sidecar back into every form
field — the "Load previous run" action, the OME-TIFF converter's channel-role
handoff, and Validate & Repair's "Complete this run in Analyze" all arrive
here. Split out of ``analyze/form.py`` for its line budget; the methods
bind to ``self`` exactly as before, so this is a pure relocation.

The sidecar is the only durable record of how a dataset was produced, which is
why restoring it faithfully matters beyond convenience: a re-run whose
``csv_prefix`` or schema doesn't match the original reads its already-done set
from files that don't exist, and silently reprocesses (or skips) the wrong
work.
"""

from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtWidgets import QFileDialog, QMessageBox

from core.safe import swallowed
from analyze.domain.fields import positive_number
from analyze.storage_options import restore_storage_options
from services.remote_batch_step import upload_ahead_mode



def _positive_or_none(value) -> object | None:
    """*value* when it is a number above zero, else ``None``.

    The sidecar spells "unset" as ``0.0`` for the numeric QC settings, which is
    the right spelling on disk (a JSON null in a settings block reads as a
    write that failed) and the wrong one in a form, where an empty box and a
    typed zero are different statements.
    """
    return value if positive_number(value) is not None else None


def hosts_own_cpu_only(d: dict, foreign: bool) -> bool:
    """Whether the ``cpu_only`` of a run recorded elsewhere (*foreign*) says nothing of the person's choice: a host's own launch adds
    it when its login node has no GPU, and Cellpose, which *d* ran, uses the GPU of its node whatever it says. Put back in the
    form it read as a run without a GPU."""
    return foreign and str(d.get("segmentation_method") or "").startswith("cellpose")


def recorded_elsewhere(d: dict, source: Path | None) -> bool:
    """Whether a flattened sidecar's paths belong to another machine.

    A remote run's sidecar is written by the host from the host's own argv and
    fetched home unchanged, so its ``input_dir``, ``output_dir`` and
    ``scratch_dir`` name the host's run directory, and its ``no_run_check`` is
    the one the remote runner adds to every launch rather than the user's
    choice. Two signs, either sufficient: ``suspend_file`` is passed only by
    the remote runner, and a recorded ``output_dir`` that is not the folder
    the file sits in means the paths were written somewhere else (a remote
    run from before ``suspend_file`` existed, or a moved dataset).
    """
    if d.get("suspend_file"):
        return True
    recorded = d.get("output_dir")
    if source is None or not recorded:
        return False
    try:
        return Path(str(recorded)).resolve() != source.parent.resolve()
    except (OSError, ValueError):
        return True


class AnalyzePipelineInfoMixin:
    """Read a ``pipeline_info.json`` sidecar back into the Analyze form.

    Shared state: the host's ``_form_shared`` (:class:`analyze.domain.form_shared.FormShared`).
    """

    # ── Load a prior run's settings from its pipeline_info.json sidecar ───────
    def _open_pipeline_info(self) -> None:
        """Pick a pipeline_info.json and repopulate every form field from it."""
        start = ""
        try:
            start = self._form_state.input_dir.strip()
        except Exception:
            swallowed()
        path, _ = QFileDialog.getOpenFileName(
            self, "Open pipeline_info.json", start,
            "Pipeline info (pipeline_info.json);;JSON (*.json);;All files (*.*)",
        )
        if not path:
            return
        try:
            info = json.loads(Path(path).read_text())
            if not isinstance(info, dict):
                raise ValueError("not a pipeline_info object")
        except (OSError, ValueError) as exc:
            QMessageBox.critical(self, "Open failed",
                                 f"Could not read pipeline_info:\n{exc}")
            return
        try:
            self._apply_pipeline_info(info, source=Path(path))
        except Exception as exc:  # never crash the slot
            QMessageBox.warning(self, "Partial load",
                                f"Some fields could not be restored:\n{exc}")

    def _apply_focus_settings(self, d: dict, chk) -> None:
        """Restore the two per-cell focus controls from a flattened sidecar.

        Its own method rather than four more lines in ``_apply_pipeline_info``
        because neither half of it fits that function's ``s`` / ``chk``
        helpers, and because the restore pushed that function over the
        complexity ratchet — which the ratchet asks to be answered with an
        extraction rather than a raised number.

        **The measurement arrives spelled two ways.** A v2+ sidecar's
        ``execution_options`` is a ``vars(args)`` snapshot, so it carries the
        parser's own destination — the *negative* ``no_focus_metric`` — while
        an older sidecar's ``qc_options`` carries the positive
        ``measure_focus`` the flattener builds. Reading only one of them
        restores nothing for half the datasets in existence, and which half
        depends on when the run happened.

        **The threshold is set rather than skipped**, which is the one place
        this restore departs from ``s()``. ``0.0`` means "no cut stated" in
        both blocks, and skipping a stated zero would leave the *previous*
        dataset's cut on screen for a dataset that never had one — a number
        the form would then record into the next run. A sidecar carrying the
        key is making a statement about this dataset; one that predates the
        column makes none, and the box keeps whatever it holds.
        """
        nfm = d.get("no_focus_metric")
        if nfm is not None and hasattr(self, "_focus_metric_cb"):
            self._focus_metric_cb.setChecked(not bool(nfm))
        else:
            chk("_focus_metric_cb", d.get("measure_focus"))
        if "focus_min" in d and hasattr(self, "_focus_min_edit"):
            cut = _positive_or_none(d.get("focus_min"))
            # A restored cut is for the setting the run recorded beside it; the form's Z card is restored with it, and
            # ``_sync_focus_min_for_z`` shows the cut only while the two agree.
            self._form_shared.focus_cut = ((str(cut), self._restored_focus_cut_setting(d)) if cut is not None else ("", None))
            self._form_shared.focus_synced_for = None
            self._focus_min_edit.setText("" if cut is None else str(cut))

    @staticmethod
    def _restored_focus_cut_setting(d: dict) -> dict:
        """The Z setting a restored cut was set for: the one the run recorded beside it (a JSON string or a dict), else
        the setting the run itself measured on."""
        import json

        from pipeline.zstack_record import z_setting

        raw = d.get("focus_min_z_setting")
        if isinstance(raw, str) and raw:
            try:
                raw = json.loads(raw)
            except ValueError:
                raw = None
        if isinstance(raw, dict):
            return z_setting(block=raw)
        return z_setting(opts=d)

    @staticmethod
    def _pinfo_flat(info: dict) -> dict:
        """Flatten a pipeline_info dict to argparse-style keys.

        Prefers ``execution_options`` (the full ``vars(args)`` snapshot recorded
        by the pipeline, v2+); falls back to the top-level / ``qc_options`` keys
        for older sidecars that predate that block.
        """
        exec_opts = info.get("execution_options")
        if isinstance(exec_opts, dict) and exec_opts:
            return dict(exec_opts)
        qc = info.get("qc_options") or {}
        flat = {
            "filename_schema": info.get("schema"),
            "filename_sep": info.get("separator"),
            "nuclear_token": info.get("nuclear_token"),
            "fluor_tokens": info.get("fluor_tokens"),
            "smfish_tokens": info.get("smfish_tokens"),
            "shape_features": info.get("shape_features"),
            "segmentation_method": info.get("segmentation_method"),
            "cytoplasm_token": info.get("cytoplasm_token"),
            "min_nucleus_area_px": info.get("min_nucleus_area_px"),
            "phase_token": info.get("phase_token"),
            "flatfield": qc.get("flatfield"),
            "background": qc.get("background"),
            "background_well": qc.get("background_well"),
            "background_well_map": qc.get("background_well_map"),
            "fft_small_nir": qc.get("fft_small_nir"),
            "fft_small_fluor": qc.get("fft_small_fluor"),
            "mesh_ratio": qc.get("mesh_ratio"),
            "mesh_sigma": qc.get("mesh_sigma"),
            "qc_remove_debris": qc.get("remove_debris"),
            "qc_min_area": qc.get("min_area"),
            "qc_max_area": qc.get("max_area"),
            "qc_min_solidity": qc.get("min_solidity"),
            "measure_focus": qc.get("measure_focus"),
            "focus_min": qc.get("focus_min"),
            "focus_min_z_setting": qc.get("focus_min_z_setting"),
        }
        return {k: v for k, v in flat.items() if v is not None}

    def _restore_channel_rows(self, d: dict) -> None:
        """Apply the channel-token keys of a flattened sidecar to the form's rows.

        An absent key means "leave this alone", the same rule the scalar setters
        follow. That has to be spelled out here because the list is not restored
        field by field: an empty ``fluor_tokens`` reaching ``_set_fluor_rows`` is
        read as "no channels" and collapses the rows to the single default one,
        so a caller that knows nothing about channels — the folder scan that
        recognised no channel slot, say — would wipe a hand-typed list. A caller
        naming only the flags applies them to the rows already on the form.
        """
        if not any(k in d for k in ("fluor_tokens", "smfish_tokens", "phase_token")):
            return
        tokens = d.get("fluor_tokens")
        self._set_fluor_rows(
            list(tokens) if tokens else self._fluor_tokens_list(),
            smfish=list(d.get("smfish_tokens") or []),
            phase=str(d.get("phase_token") or "").strip(),
        )

    def _apply_input_path(self, d: dict, source: Path | None) -> None:
        """Point the form's input field at the dataset a sidecar describes.

        Split out of :meth:`_apply_pipeline_info` because it is the one part of
        applying a sidecar that only one of the two callers wants, and because
        the branch it needed pushed that method past the complexity ratchet.

        Prefers the recorded ``input_dir``; a sidecar that carries none, or
        whose paths were recorded on another machine (:func:`recorded_elsewhere`
        — a remote run's names the host's run directory), is located from its
        own folder, since it lives in the output directory and the input is
        that directory's sibling.
        """
        in_dir = None if recorded_elsewhere(d, source) else d.get("input_dir")
        if not in_dir and source is not None:
            out = source.parent
            sib = out.parent / "in"
            in_dir = str(sib if sib.is_dir() else out.parent)
        if not in_dir:
            return
        self._input_edit.setEnabled(True)
        if getattr(self, "_browse_btn", None) is not None:
            self._browse_btn.setEnabled(True)
        with self.z_restore_sets_input():
            self._input_edit.setText(str(in_dir))

    def _restore_classical_picks(self, d: dict) -> None:
        """The classical page's two pop-ups from a recorded run's options, by value through the controls themselves (the form's
        state follows them). A run recorded with the default seed rule has no value (``""`` or ``None``), which the generic combo
        restore skips as blank, so a recorded key is always applied here: the default is a choice, and the picker may stand on
        another. An unrecorded foreground leaves the picker where it is."""
        for attr, key in (("_classical_foreground_cb", "classical_foreground"), ("_classical_seeds_cb", "classical_seeds")):
            combo = getattr(self, attr, None)
            if combo is None or key not in d or (key == "classical_foreground" and not d[key]):
                continue
            idx = combo.findData(str(d[key] or ""))
            if idx >= 0:
                combo.setCurrentIndex(idx)

    def _apply_background_radii(self, info: dict, d: dict) -> None:
        """Fill the two radius boxes from a sidecar. A radius the run scaled from the pixel size was never typed: its box stays
        blank so that this form scales it again (from its own input's pixel size) rather than pinning the old run's pixels as a
        number somebody chose."""
        from util.settings_digest import radius_was_scaled

        block = info.get("background_radius") or d.get("background_radius")
        for channel, key, attr in (("nir", "tophat_radius_nir", "_tophat_radius_nir_edit"),
                                   ("fluor", "tophat_radius_fluor", "_tophat_radius_fluor_edit")):
            edit = getattr(self, attr, None)
            value = "" if radius_was_scaled(block, channel) else d.get(key)
            if edit is not None and value is not None:
                edit.setText(str(value))

    def _apply_pipeline_info(self, info: dict, *, source: Path | None = None,
                             set_input_path: bool = True) -> None:
        """Apply a sidecar's settings to the form.

        ``set_input_path`` exists because the two callers want opposite things
        from the same payload. **Open pipeline_info.json** is the user saying
        "point me at the dataset this file describes", so the path is the point.
        The pre-run readout's *Load these settings* is the user saying "keep the
        folder I chose, take the settings from what is already in it" — and
        ``execution_options`` is a ``vars(args)`` snapshot, so it always carries
        the ``input_dir`` of the machine the run happened on. Applying it there
        replaced the user's own folder with a path that need not exist locally
        at all, on every dataset produced by anyone else.
        """
        d = self._pinfo_flat(info)

        def s(attr, val):
            w = getattr(self, attr, None)
            if w is not None and val is not None:
                w.setText(str(val))

        def chk(attr, val):
            w = getattr(self, attr, None)
            if w is not None and val is not None:
                w.setChecked(bool(val))

        def combo(attr, val):
            # The recorded value is the pipeline's id; a ValueCombo shows a
            # label for it, so it is selected by value, never by its text.
            w = getattr(self, attr, None)
            if w is not None and val:
                if hasattr(w, "setValue"):
                    w.setValue(str(val))
                else:
                    w.setCurrentText(str(val))

        # Schema first (separator, then the string → the picker syncs its own
        # per-field combos from it).
        picker = getattr(self, "_schema_picker", None)
        if picker is not None:
            if d.get("filename_sep"):
                picker.setSeparator(str(d["filename_sep"]))
            if d.get("filename_schema"):
                picker.setSchema(str(d["filename_schema"]))

        # Segmentation method — the combo carries the canonical value as itemData.
        self._restore_seg_method(d.get("segmentation_method"))

        # Channel tokens.
        s("_nuclear_token_edit", d.get("nuclear_token"))
        self._note_seg_channel(d.get("nuclear_token"))
        self._restore_channel_rows(d)
        self._settle_labelfree_handover()

        # Cellpose / watershed params.
        combo("_cellpose_model_cb", d.get("cellpose_model"))
        self._restore_classical_picks(d)
        s("_expected_nucleus_um_edit", d.get("expected_nucleus_um"))
        s("_cellpose_diameter_edit", d.get("cellpose_diameter"))
        s("_cellpose_flow_thr_edit", d.get("cellpose_flow_threshold"))
        s("_cellpose_cellprob_thr_edit", d.get("cellpose_cellprob_threshold"))
        s("_cellpose_nuclei_channel_edit", d.get("cellpose_nuclei_channel"))
        s("_cytoplasm_edit", d.get("cytoplasm_token"))
        s("_min_nucleus_area_edit", d.get("min_nucleus_area_px"))
        self._restore_stardist_thresholds(d)

        # Shape features.
        feats = d.get("shape_features")
        if feats is not None and hasattr(self, "_shape_chips"):
            try:
                self._shape_chips.setCheckedData(list(feats))
            except Exception:
                swallowed()

        # QC.
        combo("_flatfield_cb", d.get("flatfield"))
        combo("_background_cb", d.get("background"))
        s("_background_well_edit", d.get("background_well"))
        # The map is not a line edit, so it does not go through `s`: it is
        # parsed and held on the tab, and the summary line is redrawn from it.
        # An absent key leaves the form alone, the same rule every setter here
        # follows — a run that predates pairing must not clear a map the user
        # has just written.
        if d.get("background_well_map") is not None:
            self._set_background_map(d.get("background_well_map"))
        # The sidecar records the NEGATIVE (`--no_auto_threshold`), so the
        # checkbox is its inverse; setChecked fires toggled and syncs the rows.
        nat = d.get("no_auto_threshold")
        if nat is not None and hasattr(self, "_auto_threshold_cb"):
            self._auto_threshold_cb.setChecked(not bool(nat))
        # Same inversion for the completeness check. Absent means the run
        # predates the flag, and the checkbox keeps its own default rather than
        # inheriting a decision nobody made.
        # A remote launch always carries ``--no_run_check`` (the check runs on
        # the client after the fetch), so a remote sidecar's value is the
        # runner's, not the user's; see `recorded_elsewhere`.
        foreign = recorded_elsewhere(d, source)
        nrc = None if foreign else d.get("no_run_check")
        if nrc is not None and hasattr(self, "_run_check_cb"):
            self._run_check_cb.setChecked(not bool(nrc))
        s("_pos_control_well_edit", d.get("pos_control_well"))
        s("_neg_control_well_edit", d.get("neg_control_well"))
        # The sidecar records wells, not a method — naming both IS the method on
        # the pipeline side, so infer the combo back from them.
        if hasattr(self, "_auto_threshold_method_cb"):
            used_controls = bool(str(d.get("pos_control_well") or "").strip()
                                 and str(d.get("neg_control_well") or "").strip())
            idx = self._auto_threshold_method_cb.findData(
                "controls" if used_controls else "otsu")
            if idx >= 0:
                self._auto_threshold_method_cb.setCurrentIndex(idx)
        chk("_qc_remove_debris_cb", d.get("qc_remove_debris"))
        s("_qc_min_area_edit", d.get("qc_min_area"))
        s("_qc_max_area_edit", d.get("qc_max_area"))
        s("_qc_min_solidity_edit", d.get("qc_min_solidity"))
        self._apply_focus_settings(d, chk)
        self._apply_nanowell_settings(d)
        self._apply_tracking_settings(d)
        self._apply_z_settings(d)
        self._apply_background_radii(info, d)
        chk("_no_tophat_nir_cb", d.get("no_tophat_nir"))
        chk("_no_tophat_fluor_cb", d.get("no_tophat_fluor"))
        s("_fft_small_nir_edit", d.get("fft_small_nir"))
        s("_fft_small_fluor_edit", d.get("fft_small_fluor"))
        s("_mesh_ratio_edit", d.get("mesh_ratio"))
        s("_mesh_sigma_edit", d.get("mesh_sigma"))

        # Output / compute.
        s("_csv_prefix_edit", d.get("csv_prefix"))
        s("_tf_threads_edit", d.get("tf_threads"))
        s("_workers_edit", d.get("workers"))
        s("_stardist_tile_px_edit", d.get("stardist_tile_px"))
        chk("_cpu_only_cb", False if hosts_own_cpu_only(d, foreign) else d.get("cpu_only"))
        # Not a pipeline argument: the client stamps it into the sidecar after
        # a remote run's fetch (``services.pipeline_runner.record_remote_batch_size``).
        # Absent on a local run's sidecar, which leaves the field alone.
        s("_remote_batch_size_edit", d.get("remote_batch_size"))
        if "remote_upload_ahead" in d:      # recorded beside it (``record_remote_batch_size``)
            self._remote_upload_ahead_cb.setValue(upload_ahead_mode(d.get("remote_upload_ahead")))
        restore_storage_options(self, d)
        # ``allow_low_disk`` is deliberately NOT restored, though the sidecar
        # records it. Every other option here describes how a plate was
        # analysed and is worth reproducing; that one disarms a check that
        # exists because a volume filling part-way costs hours of work, and
        # re-arming it from a folder someone happened to open would be a safety
        # override the user never chose on a disk they may not have measured.
        # It is a per-run decision, so it starts unticked every time.
        self._set_existing_output(force=d.get("force"), incremental=d.get("incremental"))
        forced = d.get("force_wells")
        if forced is not None and hasattr(self, "_force_wells_edit"):
            self._force_wells_edit.setText(", ".join(str(w) for w in forced))
        # ``only_wells`` and ``skip_wells`` are deliberately NOT restored, though
        # the sidecar records the subset: re-applying a previous run's subset or
        # skip list from a folder someone opened would quietly narrow the next run
        # to wells nobody chose. Each is a per-run decision
        # (analyze/well_scope.py), like ``allow_low_disk``.

        # Scratch disk — a recorded value pins the field; absent, it stays blank
        # so the pipeline default (the app folder's scratch/) applies.
        # Not from another machine's sidecar: a remote run pins scratch to the
        # host's output directory, a path that means nothing here.
        scratch = None if foreign else d.get("scratch_dir")
        if scratch and hasattr(self, "_scratch_edit"):
            self._scratch_edit.setText(str(scratch))
            self._form_shared.scratch_user_set = True

        # Paths last, and only when the caller wants them — see the docstring.
        if set_input_path:
            self._apply_input_path(d, source)
        self._z_restore_awaits_scan(set_input_path)
        for refresh in ("_refresh_output", "_refresh_schema_preview",
                        "_refresh_segmentation_hints"):
            fn = getattr(self, refresh, None)
            if callable(fn):
                try:
                    fn()
                except Exception:
                    swallowed()
        try:
            self._dashboard.set_status(
                f"Loaded settings from {source.name}" if source else "Loaded settings")
        except Exception:
            swallowed()
