"""A run's options from the Analyze form's typed state, without Qt.

:func:`run_options` is what the form collects when a run starts, a job is queued or a preset is saved
(``AnalyzeTabFormMixin._collect_run_options`` calls it), and what an agent's run is made from (``analyze.agent_run``), so
the same values give the same command line whoever chose them. The sections that own more than plain fields hand their
part in: the Nanowells and Tracking sections (each absent from a build without its feature), the Z stack card, and the
background map.
"""

from __future__ import annotations

import json
from pathlib import Path

from analyze.domain.well_list import parse_well_list
from util.channel_roles import LABELFREE_METHODS, quantified_channel_tokens
from pipeline.output_policy import (
    PHASE_OUTPUT_COPY, PHASE_OUTPUT_REFERENCE, TOPHAT_DTYPE_FLOAT32, TOPHAT_DTYPE_SOURCE)


def well_scope_options(state) -> dict:
    """The run options the three well lists contribute."""
    return {"only_wells": parse_well_list(state.only_wells), "skip_wells": parse_well_list(state.skip_wells),
            "force_wells": parse_well_list(state.force_wells)}


def storage_options(state) -> dict:
    """The run options the two storage checkboxes contribute, in the pipeline's spelling."""
    return {"phase_output": PHASE_OUTPUT_REFERENCE if state.phase_reference else PHASE_OUTPUT_COPY,
            "tophat_dtype": TOPHAT_DTYPE_SOURCE if state.tophat_source_dtype else TOPHAT_DTYPE_FLOAT32}


def correction_options(state, background_map: str) -> dict:
    """The run options of the Image correction section. A nanowell run sends none of them: it would not apply
    them, and a hidden "From blank well(s)" left over from a standard run would otherwise still ask for a
    Background well before the run could start."""
    if state.nanowell_on:
        return {"flatfield": "none", "background": "none", "background_well": "", "background_well_map": ""}
    return {"flatfield": state.flatfield, "background": state.background,
            "background_well": state.background_well.strip(), "background_well_map": background_map}


def uncorrected_sentence(state) -> str:
    """What the two *Disable* boxes will leave uncorrected in a run started from *state*, or ``""``.

    The segmentation channel's box covers the copy cells are outlined from; the other channels' box covers the saved and
    measured copy of every quantified channel, the segmentation channel's among them
    (``process_microscopy._correct_image_group``). A phase channel is corrected by neither, so it is never named. With
    both corrections from blank wells they are one step, so skipping it leaves out the flat-field too.
    """
    if state.nanowell_on or state.background == "none" or not (state.no_tophat_nir or state.no_tophat_fluor):
        return ""
    steps = "no background subtraction"
    if state.flatfield == state.background == "empty_well":
        steps += " and no flat-field"
    method = state.seg_method or "stardist_nuclei"
    phase = state.phase_token().lower()
    nuclear = state.phase_token() if method in LABELFREE_METHODS else state.nuclear_token.strip() or "NIR"
    cytoplasm = state.cytoplasm_token.strip() if method == "stardist_seeded_watershed_cell" else ""
    saved = [t for t in quantified_channel_tokens(state.fluor_tokens(), nuclear_token=nuclear,
                                                  segmentation_method=method, cytoplasm_token=cytoplasm)
             if t.lower() != phase]
    outline = f"the {nuclear} image" if nuclear.lower() != phase else ""
    names = ", ".join(saved)
    if state.auto_detect:       # the run reads its channels from the files, replacing the ones listed here
        names, outline = "Every channel found in the input", "the segmentation channel's image"
    elif state.add_detected_channels:
        names += " and any channel added from the input"
    sentences = []
    if state.no_tophat_fluor and names:
        sentences.append(f"{names} will be saved and measured with {steps}.")
    if state.no_tophat_nir and outline:
        sentences.append(f"Cells will be outlined from {outline} with {steps}.")
    return " ".join(["Disable is ticked.", *sentences]) if sentences else ""


def focus_cut_setting_json(state, z: dict) -> str | None:
    """The Z setting the focus cut is for, as JSON for ``--focus_min_z_setting``; ``None`` with no cut. The box shows a
    cut only while the card reads the setting it is for (``_sync_focus_min_for_z``), so this is the card's setting."""
    from pipeline.zstack_record import z_setting

    return json.dumps(z_setting(opts=z)) if state.focus_min.strip() else None


def run_options(state, *, background_map: str, nanowell: dict, tracking: dict, z: dict) -> dict:
    """The form's state as one run-options dict. Every numeric field is
    carried as the **raw text** the user typed: coercing here would put the
    value out of ``_numeric_option_errors``' reach, which cannot tell a typo
    from a deliberate blank once both have become ``0.0``.
    ``build_pipeline_args`` coerces once, after validation has had its say.
    """
    method = state.seg_method or "stardist_nuclei"
    return dict(
        raw=Path(raw_text) if (raw_text := state.input_dir.strip()) else "",
        scratch_dir=state.scratch_dir.strip() or None,
        nuclear_token=state.nuclear_token.strip() or "NIR",
        fluor_tokens=state.fluor_tokens(),
        csv_prefix=state.csv_prefix.strip() or "measurements",
        tophat_radius_nir=state.tophat_radius_nir,
        tophat_radius_fluor=state.tophat_radius_fluor,
        fft_small_nir=state.fft_small_nir,
        fft_small_fluor=state.fft_small_fluor,
        mesh_ratio=state.mesh_ratio,
        mesh_sigma=state.mesh_sigma,
        no_tophat_nir=state.no_tophat_nir,
        no_tophat_fluor=state.no_tophat_fluor,
        # Always-on (no longer user options): zip in/out.
        compress_input_well_folders=True,
        compress_output_well_folders=True,
        remote_batch_size=state.remote_batch_size,
        remote_upload_ahead=state.remote_upload_ahead,
        force=state.existing_output == "force",
        incremental=state.existing_output == "incremental",
        **well_scope_options(state),
        **storage_options(state),
        cpu_only=state.cpu_only,
        allow_low_disk=state.allow_low_disk,
        tf_threads=state.tf_threads,
        workers=state.workers,
        stardist_tile_px=state.stardist_tile_px,
        # Text rather than floats, so ``build_pipeline_args`` applies the one blank/auto/out-of-range rule for every caller.
        stardist_prob_thresh=state.stardist_prob_thresh.strip(),
        stardist_nms_thresh=state.stardist_nms_thresh.strip(),
        filename_schema=state.filename_schema,
        filename_sep=state.filename_sep,
        smfish_tokens=state.smfish_tokens(),
        shape_features=list(state.shape_features),
        **correction_options(state, background_map),
        auto_threshold=state.auto_threshold,
        run_check=state.run_check,
        auto_threshold_method=str(state.auto_threshold_method or "otsu"),
        pos_control_well=state.pos_control_well.strip(),
        neg_control_well=state.neg_control_well.strip(),
        qc_remove_debris=state.qc_remove_debris,
        qc_min_area=state.qc_min_area.strip(),
        qc_max_area=state.qc_max_area.strip(),
        qc_min_solidity=state.qc_min_solidity.strip(),
        measure_focus=state.measure_focus,
        focus_min=state.focus_min.strip(),
        focus_min_z_setting=focus_cut_setting_json(state, z),
        phase_token=state.phase_token(),
        segmentation_method=method,
        cytoplasm_token=state.cytoplasm_token.strip() if method == "stardist_seeded_watershed_cell" else "",
        min_nucleus_area_px=state.min_nucleus_area.strip(),
        cellpose_model=state.cellpose_model,
        classical_foreground=state.classical_foreground,
        classical_seeds=state.classical_seeds,
        expected_nucleus_um=state.expected_nucleus_um.strip(),
        cellpose_diameter=state.cellpose_diameter.strip(),
        cellpose_flow_threshold=state.cellpose_flow_threshold.strip(),
        cellpose_cellprob_threshold=state.cellpose_cellprob_threshold.strip(),
        cellpose_nuclei_channel=state.cellpose_nuclei_channel.strip(),
        **nanowell,
        **tracking,
        **z,
    )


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


def same_setting(a, b) -> bool:
    """Whether two run-option values are the same setting."""
    return _plain(a) == _plain(b)
