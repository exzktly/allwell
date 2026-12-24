"""``agent.try_segmentation``: what the Playground shows when a person opens it on a frame, sets its controls and presses Segment.

The frame, its correction, the outlines and the read-out are the page's own (``_agent_page``). StarDist runs in a job
(``agent/tries.py``), so a request is answered either with the picture or with the job to wait for, after which the same
request finds what the job found.

**The answer says how to put what was tried into a run**, in the names ``plan_run`` takes, and in what a run would differ.
Every setting is spelled out there, because what the page starts from is not what the Analyze form starts from.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

from agent import tries
from agent.protocol import ListSettings, Refused, TrySegmentation, jsonable
from core.safe import swallowed
from pipeline.background import DEFAULT_BACKGROUND_METHOD
from review.core.lazy import lazy_names
from review.data import frame_load
from review.data.dataset_dims import dataset_scale
from review.data.image_discovery import extract_pipeline_fields
from util.acquisition_record import RECORD_FILENAME, AcquisitionRecordError, read_record_file, recorded_pixel_size_um

from . import controller as ctl
from ._agent_page import AskedPage

_fit_gray, _fit_outline, _fitted, _png_base64 = lazy_names(
    "review.features.agent._field_picture", "fit_gray", "fit_outline", "fitted", "png_base64")

METHOD = "stardist_nuclei"
_OTHER_METHODS = {
    "cellpose": "Cellpose", "cellpose_labelfree": "Cellpose", "classical_threshold": "The classical threshold",
    "stardist_seeded_watershed_cell": "The cell outline grown from the nuclei"}
_NO_SUCH_TRY = ("{name} cannot be tried on one field: All-Well's Playground segments with StarDist (stardist_nuclei) only. "
                "To see what {method} finds, plan a run on one well (plan_run with wells and segmentation_method).")
MAX_PX_RANGE = (100, 2000)
#: The parts of a distribution that are given.
_QUANTILES = {"smallest": 0, "10%": 10, "25%": 25, "median": 50, "75%": 75, "90%": 90, "largest": 100}
#: The page's name of a correction setting, as a run's, with the background methods that read it.
_RUN_BACKGROUND = {
    "radius": ("analyze_tophat_radius_nir", ("top_hat", "sliding_disk", "robust_mesh", "fft_bandpass")),
    "fft_small": ("analyze_fft_small_nir", ("fft_bandpass",)),
    "mesh_ratio": ("analyze_mesh_ratio", ("robust_mesh",)), "mesh_sigma": ("analyze_mesh_sigma", ("robust_mesh",))}


def playground_settings(ctx, params: ListSettings) -> dict:
    """``list_settings`` of the page, as it opens on this dataset."""
    if params.channel is not None:
        raise Refused("The Playground's settings do not depend on a channel. Leave it out.")
    page = AskedPage(ctx)
    with page.open():
        page.go_to()
        ctl.settle_opening_correction(ctx)
        before = page.settings.values()
        page.set(params.settings)
        return jsonable({"kind": params.kind, **page.settings.listed(params.group, before),
                         "settings_in_force": page.in_force(), "used_by": "settings of try_segmentation"})


def try_segmentation(ctx, params: TrySegmentation) -> dict:
    """The picture and what was found, or ``{"going": …}`` while StarDist is still at it, or :class:`Refused`."""
    _check_shape(params)
    page = AskedPage(ctx)
    with page.open():
        place = page.place(params)
        page.set(params.settings)
        page.build_references()
        ctl.playground_on_change(ctx)
        found = None
        if page.state.seg_live:
            frame, page.state.seg_stage_note = ctl._segmentation_frame(ctx)
            if frame is None:
                raise Refused(page.state.seg_stage_note)
            wanted = tries.Wanted(frame, page.state.seg_prob_thresh, page.state.seg_nms_thresh)
            answer = tries.segmented([wanted], reads=_folder_read(ctx, params), title=f"Trying a segmentation on {place}",
                                     download_model=params.download_model, job_id=params.job_id)
            if isinstance(answer, tries.Going):
                return {"going": jsonable(answer)}
            found = answer[0]
            ctl.adopt_labels(ctx, found.labels, ctl._seg_key(ctx))
        return _answer(ctx, page, params, place, found)


def _check_shape(params: TrySegmentation) -> None:
    if params.method in _OTHER_METHODS:
        raise Refused(_NO_SUCH_TRY.format(name=params.method, method=_OTHER_METHODS[params.method]), [METHOD])
    if params.method != METHOD:
        raise Refused(f"Unknown method {params.method!r}. Available: {METHOD}.", [METHOD])
    low, high = MAX_PX_RANGE
    if not low <= params.max_px <= high:
        raise Refused(f"max_px must be from {low} to {high}, not {params.max_px}.")


def _folder_read(ctx, params: TrySegmentation) -> Path:
    if params.image is not None:
        return Path(params.image).parent
    dataset = ctx.state.dataset
    return Path(dataset.in_dir or dataset.data_dir)


# ── the answer ──────────────────────────────────────────────────────────────

def _answer(ctx, page: AskedPage, params: TrySegmentation, place: str, found: tries.Found | None) -> dict:
    st = page.state
    mask, _whose = ctl._mask_source(ctx)
    if mask is not None and np.shape(mask) != np.shape(st.display_arr):
        mask = None                 # the page draws none of it, and its read-out says that they do not fit
    pixel_um = _pixel_size_um(ctx, params)
    drawn = {
        "frame": _frame(st, place), "method": METHOD if st.seg_live else None, "settings_in_force": page.in_force(),
        "cells": None if mask is None else _cells(mask, st, pixel_um),
        "image": {"size_px": [st.display_arr.shape[1], st.display_arr.shape[0]], "pixel_size_um": pixel_um},
        "stardist": None if found is None else {
            "seconds": round(found.seconds, 2), "segmented_by_an_earlier_request": found.earlier,
            "model_probability": found.model_prob, "model_overlap": found.model_nms},
        "the_run_found": _the_run_found(st),
        "as_a_run": _as_a_run(ctx, st) if st.seg_live else None,
        "read_out": st.status_text, "notes": _notes(ctx, st, mask, pixel_um)}
    rgb, scale = _picture(ctx, st, params.max_px)
    drawn["picture"] = {"size_px": [rgb.shape[1], rgb.shape[0]], "picture_px_per_image_px": round(scale, 4)}
    return {"png": _png_base64(rgb), "drawn": jsonable(drawn)}


def _frame(st, place: str) -> dict:
    if st.loose_image_path:
        return {"image": st.loose_image_path, "shown": place}
    return {"well": st.well, "channel": st.channel, "timepoint_h": frame_load.numeric_token(st.timepoint), "fov": st.fov,
            "shown": place}


def _pixel_size_um(ctx, params: TrySegmentation) -> float | None:
    if params.image is None:
        return dataset_scale(ctx)[0]
    # A converted dataset keeps its record beside the wells' folders.
    folder = Path(params.image).resolve().parent
    held = next((p for p in (folder / RECORD_FILENAME, folder.parent / RECORD_FILENAME) if p.is_file()), None)
    try:
        return recorded_pixel_size_um(read_record_file(held)) if held is not None else None
    except AcquisitionRecordError:
        swallowed(f"the acquisition record {held} cannot be read, so the image's pixel size is not known")
        return None


def _cells(mask, st, pixel_um: float | None) -> dict:
    """How many cells *mask* holds, how many the QC bounds leave, and how large those are."""
    kept = np.asarray(ctl._qc_size_filtered(mask, st.qc_min_area, st.qc_max_area), dtype=np.int32)
    ids, areas = np.unique(kept[kept > 0], return_counts=True)
    edge = np.unique(np.concatenate([kept[0], kept[-1], kept[:, 0], kept[:, -1]]))
    across = 2 * np.sqrt(areas / np.pi)
    found = ctl._label_count(mask)
    return {"found": found, "left_out_by_qc": found - len(ids), "kept": len(ids), "touching_the_edge": int((edge > 0).sum()),
            "diameter_px": _spread(across), "diameter_um": None if pixel_um is None else _spread(across * pixel_um),
            "area_px": _spread(areas), "area_um2": None if pixel_um is None else _spread(areas * pixel_um ** 2)}


def _spread(values: np.ndarray) -> dict | None:
    if not len(values):
        return None
    return {name: float(f"{v:.4g}") for name, v in zip(_QUANTILES, np.percentile(values, list(_QUANTILES.values())), strict=True)}


def _the_run_found(st) -> int | None:
    """The number of cells in the label map the dataset's own run saved for this frame, before any rule left one out."""
    held = st.mask_arr
    return None if held is None or np.shape(held) != np.shape(st.display_arr) else ctl._label_count(held)


def _as_a_run(ctx, st) -> dict:
    """What was tried, as ``settings`` of ``plan_run``."""
    other = {"analyze_stardist_prob": "auto" if st.seg_prob_thresh is None else st.seg_prob_thresh,
             # Blank is the form's own word for the model's value here, and its default: "auto" would read as a change.
             "analyze_stardist_nms": "" if st.seg_nms_thresh is None else st.seg_nms_thresh,
             "analyze_flatfield": st.flatfield_mode, "analyze_background": st.background_method}
    for name, (theirs, methods) in _RUN_BACKGROUND.items():
        if st.background_method in methods:
            other[theirs] = getattr(st, name)
    if "empty_well" in (st.flatfield_mode, st.background_method):
        other["analyze_background_well"] = st.background_well
    if st.qc_min_area or st.qc_max_area:
        other |= {"analyze_qc_remove_debris": True, "analyze_qc_min_area": st.qc_min_area, "analyze_qc_max_area": st.qc_max_area}
    channel = {} if st.loose_image_path else {"segmentation_channel": _channel_of_the_files(ctx, st)}
    return {"segmentation_method": METHOD, **channel, "other": other}


def _channel_of_the_files(ctx, st) -> str:
    """The channel as the frame's own file name spells it. A run takes it so, and the results spell it in lower case."""
    ref, _kind = frame_load.resolve_member_ref(ctx, st.image_cache, st.well, st.channel.lower(), st.fov, st.timepoint)
    stem = Path(ref.zip_member or ref.disk_path).stem if ref is not None else ""
    spelt = extract_pipeline_fields(stem, ctx.state.dataset.pipeline_info).get("channel", "")
    return spelt if spelt.lower() == st.channel.lower() else st.channel


def _notes(ctx, st, mask, pixel_um: float | None) -> list[str]:
    """What the numbers and the picture do not say by themselves."""
    notes = []
    if mask is None:
        notes.append("There are no outlines of this frame to show, so how many cells it has is not known here." if not st.seg_live
                     else "The labels do not fit this image, so none is counted.")
    if pixel_um is None:
        notes.append("The size of a pixel is not recorded for this image, so sizes are in pixels only.")
    if not st.seg_live:
        return [*notes, "Live StarDist is off, so nothing was segmented: the outlines are those the dataset's own run saved, "
                        "and the correction set here did not change them."]
    if st.qc_min_area or st.qc_max_area:
        notes.append("A run keeps every cell it finds in its table and leaves out those outside the size bounds as a filter, "
                     "which can be changed later without a new run.")
    if st.loose_image_path:
        notes.append("as_a_run names no segmentation_channel, because one image file does not say which channel it is.")
    elif st.channel.lower() == frame_load.phase_channel(ctx.state.dataset.pipeline_info):
        notes.append("This is the phase channel, whose image a run does not correct. The Playground corrects any image, so with "
                     "a correction set here a run can find other cells.")
    if {"empty_well", "basic"} & {st.flatfield_mode, st.background_method}:
        notes.append("The reference was made here from the first 30 images of the well given, at any timepoint. A run makes "
                     "empty_well's for each timepoint, and basic's from the whole plate, so its cells can differ a little.")
    if st.background_method not in ("none", DEFAULT_BACKGROUND_METHOD) or st.flatfield_mode != "none":
        notes.append("A run corrects every channel it measures with this flat-field and background method, not only the one "
                     "cells are found in.")
    return notes


# ── the picture ─────────────────────────────────────────────────────────────

def _picture(ctx, st, max_px: int) -> tuple[np.ndarray, float]:
    """The page's picture no larger than *max_px*, and its scale. An outline is one pixel wide and would fade as the image
    is averaged down, so it is put back over the image at the picture's own size."""
    whole = np.asarray(st.base_rgb)
    size, scale = _fitted(whole.shape[:2], max_px)
    plain = whole
    if st.show_overlay and not st.binary_mask:
        st.show_overlay = False
        ctl._render(ctx, st.display_arr)
        plain = np.asarray(st.base_rgb)
        st.show_overlay = True
    rgb = np.stack([_fit_gray(np.ascontiguousarray(plain[..., c]), size) for c in range(3)], axis=-1)
    changed = (whole != plain).any(axis=-1)
    rgb[_fit_outline(changed, size)] = 255
    return rgb, scale
