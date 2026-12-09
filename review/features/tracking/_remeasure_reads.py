"""Gathering what a re-measurement reads, from a dataset folder and off any GUI context.

``remeasure_compute`` measures; this module finds the inputs. It takes folders, never a ``ctx``, so it can run on a
worker thread and in a test with nothing built: the run's ``pipeline_info.json`` (looked for where the app looks), and
the raw frames of one field-frame in ``in/<WELL>.zip`` (D11: the mask tools need them, and without them the answer is
:attr:`~review.features.tracking.remeasure_compute.RemeasureResult.refusal`, never a measurement from the corrected
copies in ``out/``, whose correction would then be applied twice).

The frames are found the way the pipeline found them: ``process_microscopy.find_image_groups_in_zip`` groups the
archive's members by the run's channel tokens and schema, and the group whose nuclear frame names the asked field and
timepoint is read through ``pipeline.zip_members.ZipMemberReader``, in place. A field-frame that two groups claim is
refused rather than resolved by taking the first.
"""

from __future__ import annotations

import json
from pathlib import Path

import process_microscopy as pm
from pipeline.input_layout import find_well_zips
from pipeline.io import load_2d_gray_with_ceiling
from pipeline.zip_members import ZipMemberReader
from review.data.image_resolver import normalize_numeric_token
from review.domain.viewer_state import resolve_pipeline_info_path
from review.features.tracking import remeasure_compute as rc
from util.well_token import canonical_well_label


def read_pipeline_info(out_dir: Path) -> dict:
    """The dataset's ``pipeline_info.json`` (``{}`` when there is none or it is not a JSON object)."""
    path = resolve_pipeline_info_path(Path(out_dir))
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def well_archive(in_dir: Path | None, well: str) -> Path | None:
    """``in/<WELL>.zip`` for *well* under any spelling of the label (``A1`` / ``A01``), or ``None``."""
    if in_dir is None or not Path(in_dir).is_dir():
        return None
    want = canonical_well_label(well)
    for label, path in find_well_zips(Path(in_dir)):
        if want is not None and label == want:
            return path
    return None


def refusal_for(out_dir: Path, in_dir: Path | None, well: str) -> str:
    """Why masks of *well* cannot be edited, or ``""`` when they can: the settings are recoverable and the archive is here.

    Cheap (no frame is read), so the editor can ask it to disable the mask tools with the reason as their tooltip.
    """
    try:
        rc.settings_from_pipeline_info(read_pipeline_info(out_dir))
    except rc.RemeasureRefused as exc:
        return exc.reason
    if well_archive(in_dir, well) is None:
        return (f"the raw images for {well} (in/{well}.zip) are not on this machine; masks are re-measured from them, "
                "so they cannot be edited until they are")
    return ""


def _same_token(a: object, b: object) -> bool:
    return normalize_numeric_token(a) == normalize_numeric_token(b)


def _corrected_frames(out_dir: Path, in_dir: Path | None, well: str, fov: str, timepoint: str):
    """``(settings, nuclear path, corrected nuclear frame, corrected fluor frames)`` of one field-frame, or a refusal.

    Reads the settings and the raw frames of ``in/<WELL>.zip`` and corrects them as the run did; never raises for a
    state a dataset can legitimately be in: every such state is the :class:`~remeasure_compute.RemeasureResult` returned.
    """
    try:
        settings = rc.settings_from_pipeline_info(read_pipeline_info(out_dir))
        zip_path = well_archive(in_dir, well)
        if zip_path is None:
            return rc.refused(refusal_for(out_dir, in_dir, well))
        groups, _members = pm.find_image_groups_in_zip(
            zip_path, settings.nuclear_token, list(settings.fluor_tokens), Path(zip_path.stem),
            schema=list(settings.schema), sep=settings.sep)
        matching = []
        for nuc, fluor in groups:
            meta = pm.parse_filename(nuc, schema=list(settings.schema), sep=settings.sep)
            if _same_token(meta.get("fov"), fov) and _same_token(meta.get("timepoint"), timepoint):
                matching.append((nuc, fluor))
        if not matching:
            return rc.refused(f"{zip_path.name} holds no complete image group for field {fov}, timepoint {timepoint}")
        if len(matching) > 1:
            return rc.refused(f"{zip_path.name} holds {len(matching)} image groups for field {fov}, timepoint "
                              f"{timepoint}; which one the run measured is not decidable")
        nuc, fluor = matching[0]
        with ZipMemberReader(zip_path) as members:
            nir_raw, _ceiling = load_2d_gray_with_ceiling(members.open(nuc))
            fluor_raws = []
            for path in fluor:
                image, _ceiling = load_2d_gray_with_ceiling(members.open(path))
                if image.shape != nir_raw.shape:
                    return rc.refused(f"{path.name} is {image.shape} but the nuclear frame is {nir_raw.shape}")
                fluor_raws.append(image)
        nir_corr, fluor_tophat = rc.correct_frames(nir_raw, fluor_raws, settings, nuc)
        return settings, nuc, nir_corr, fluor_tophat
    except rc.RemeasureRefused as exc:
        return rc.refused(exc.reason)
    except (OSError, ValueError, KeyError) as exc:
        return rc.refused(f"the raw images of {well} could not be read ({type(exc).__name__}: {exc})")


def remeasure_field_frame(out_dir: Path, in_dir: Path | None, well: str, fov: str, timepoint: str, labels,
                          wanted) -> rc.RemeasureResult:
    """Re-measure the labels *wanted* of one field-frame whose effective label image is *labels*.

    Reads the settings and the raw frames itself and never raises for a state a dataset can legitimately be in: every
    such state is the result's ``refusal``.
    """
    return remeasure_field_frame_images(out_dir, in_dir, well, fov, timepoint, [(labels, wanted)])[0]


def remeasure_field_frame_images(out_dir: Path, in_dir: Path | None, well: str, fov: str, timepoint: str,
                                 images) -> list[rc.RemeasureResult]:
    """:func:`remeasure_field_frame` for several ``(label image, wanted labels)`` pairs of the same field-frame, reading and
    correcting the raw frames once. One result per pair, in order; a refusal is returned for every pair."""
    frames = _corrected_frames(out_dir, in_dir, well, fov, timepoint)
    if isinstance(frames, rc.RemeasureResult):
        return [frames for _ in images]
    settings, nuc, nir_corr, fluor_tophat = frames
    out = []
    for labels, wanted in images:
        try:
            out.append(rc.remeasure(labels, wanted, nir_corr=nir_corr, fluor_tophat=fluor_tophat, nuclear_path=nuc,
                                    settings=settings))
        except rc.RemeasureRefused as exc:
            out.append(rc.refused(exc.reason))
        except (OSError, ValueError, KeyError) as exc:
            out.append(rc.refused(f"the raw images of {well} could not be read ({type(exc).__name__}: {exc})"))
    return out
