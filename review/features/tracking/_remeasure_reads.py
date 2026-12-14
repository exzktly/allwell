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
from dataclasses import replace
from pathlib import Path

import process_microscopy as pm
from pipeline.input_layout import find_well_zips
from pipeline.field_quality_record import recorded_focus_plane
from pipeline.io import load_2d_reduced
from pipeline.output_images import is_phase_token
from pipeline.zip_members import ZipMemberReader
from pipeline.zstack import ZSpec
from pipeline.zstack_record import read_input_record, recorded_plane_kept
from pipeline.zstack_volume import Z_INDICES, load_volume
from review.data.frame_load import find_field_record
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


def _recorded_focus_plane(info: dict, well: str, fov: str, timepoint: str) -> int | None:
    """The plane the run recorded for this field-frame under best focus, or ``None`` when it recorded none.

    Read from the run's own ``field_quality`` block through :func:`review.data.frame_load.find_field_record`, the one lookup of
    a field's record (``A1`` finds a record keyed ``A01``, ``1`` finds ``001``)."""
    return recorded_focus_plane(find_field_record(info.get("field_quality"), well, fov, timepoint))


def _run_z_spec(info: dict, in_dir: Path | None, well: str, fov: str, timepoint: str) -> tuple[ZSpec | None, int | None]:
    """``(the run's ZSpec, the best-focus plane to read)`` for this field-frame, or a refusal raised.

    ``(None, None)`` is page 0: a dataset with no Z handling, or a well the run kept from before Z handling existed
    (``page0_wells``), whose numbers came from page 0. Under ``best_focus`` the plane is the recorded one and is never
    chosen again here, since a plane chosen here could differ from the one the numbers were measured on. A whole-volume
    run's spec is returned like any other (``handling == "volume"``): :func:`_corrected_frames` then reads the field's
    stacks as the run did and the measurement is the run's own 3-D one.
    """
    block = (info.get("z") if isinstance(info.get("z"), dict) else None) or {"handling": None}
    spec = ZSpec.from_block(block)
    if spec is None:
        return None, None
    page0 = {canonical_well_label(w) for w in block.get("page0_wells") or ()}
    if canonical_well_label(well) in page0:
        return None, None
    if in_dir is not None:          # the block's indices are the acquisition's; a member that kept only some planes says which
        spec = spec.with_kept(recorded_plane_kept(Path(in_dir)))
    if spec.handling != "best_focus":
        return spec, None
    focus = _recorded_focus_plane(info, well, fov, timepoint)
    if focus is None:
        raise rc.RemeasureRefused(f"no best-focus plane is recorded for field {fov}, timepoint {timepoint}")
    return spec, focus


def _plate_depth(info: dict) -> int | None:
    """The depth the run planned its volume at: the plate's, which its ``z`` block records as ``planes_total`` (a mixed-depth
    plate has fields of another depth, which the run did not plan at). ``None`` when the block records none: the run then
    planned at the acquisition record's own held depth (``plan_volume(depth=None)``), and so does the re-measurement, which
    must not substitute the field's own depth for it."""
    total = info["z"].get("planes_total") if isinstance(info.get("z"), dict) else None
    return int(total) if isinstance(total, int) and not isinstance(total, bool) and total > 0 else None


def _corrected_frames(out_dir: Path, in_dir: Path | None, well: str, fov: str, timepoint: str):
    """``(settings, nuclear path, corrected nuclear frame, corrected fluor frames)`` of one field-frame, or a refusal.

    Reads the settings and the raw frames of ``in/<WELL>.zip`` as the run read them (its Z handling, from the ``z`` block;
    best focus at the plane the run recorded) and corrects them as the run did; never raises for a
    state a dataset can legitimately be in: every such state is the :class:`~remeasure_compute.RemeasureResult` returned.
    """
    try:
        info = read_pipeline_info(out_dir)
        settings = rc.settings_from_pipeline_info(info)
        zip_path = well_archive(in_dir, well)
        if zip_path is None:
            return rc.refused(refusal_for(out_dir, in_dir, well))
        z_spec, focus = _run_z_spec(info, in_dir, well, fov, timepoint)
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
            if z_spec is not None and z_spec.handling == "volume":
                nir_stack, fluor_stacks, acquisition, _ceilings = load_volume(
                    nuc, fluor, list(settings.fluor_tokens), members.open, z_spec)
                volume = rc.volume_measure(info, read_input_record(in_dir) if in_dir is not None else None,
                                           _plate_depth(info), acquisition[Z_INDICES])
                nir_corr, fluor_tophat = rc.correct_volume_frames(nir_stack, fluor_stacks, settings, nuc, volume.plan)
                return replace(settings, volume=volume), nuc, nir_corr, fluor_tophat
            # A label-free run's nuclear channel is its phase channel, which takes its own best plane (as GroupLoader.load).
            nir_phase = is_phase_token(settings.nuclear_token, settings.phase_token)
            nir_raw = load_2d_reduced(members.open(nuc), z_spec, phase=nir_phase, focus_index=focus, name=nuc.name).image
            fluor_raws = []
            for i, path in enumerate(fluor):
                token = settings.fluor_tokens[i] if i < len(settings.fluor_tokens) else ""
                image = load_2d_reduced(members.open(path), z_spec, phase=is_phase_token(token, settings.phase_token),
                                        focus_index=focus, name=path.name).image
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
