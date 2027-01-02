"""Finding a well's smFISH images and counting spots inside label images: what apply-global and the edited-cell overlay share.

The smFISH tab's *Apply global threshold* counts, in every frame of a well's output archive (``<WELL>_out.zip``), the
pixels of the LoG-filtered smFISH image above one threshold inside each nucleus label, and writes the counts into the
run's per-well CSV. The Tracking feature's mask-edit projector counts the same thing inside an **edited** cell's
outline, so that a redrawn or drawn cell shows a real count on every page instead of a blank (tracker row M9, decision
D5: the run's CSV is never rewritten for an edit). Both need the same three pieces, which live here so neither feature
imports the other:

* :func:`make_classifier` and :func:`scan_well_zip` find, per ``(field, timepoint)``, the smFISH image and the label
  image of a well's archive, exactly as the smFISH tab does;
* :func:`fov_tp_extractor` builds the function that reads the field and timepoint out of a member name from the run's
  ``pipeline_info.json`` (``separator``, ``fov_index``, ``tp_index``);
* :func:`spot_counts` and :func:`spot_counts_3d` are the counting rules (the second only for a whole-volume run): **a cell's count reads only its own pixels** (the pixels carrying its
  label, and the smFISH image there), so the count of a cell no edit touched is the same whichever label image the
  neighbours are drawn in. The overlay relies on that to leave the neighbours of an edit as the run counted them.

In a whole-volume run both members are stacks and a cell is a 3-D object. :func:`spot_counts` then counts **voxels**
above the threshold (a spot is counted once per plane it appears on), and :func:`spot_counts_3d` groups those voxels into
connected spots and counts each spot once. Neither is comparable with a 2-D run's pixel count.

Qt-free; no feature is imported, so the data layer stays below the features that use it.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable
from pathlib import Path

import numpy as np

from util.json_write import JSON_READ_ERRORS
from review.data.image_discovery import ImgRef as SmfishImgRef
from review.data.image_resolver import output_suffixes_for_kind
from review.data.zip_members import classify_member, scan_zip_members
from review.domain.viewer_state import make_schema_extractor, resolve_pipeline_info_path

logger = logging.getLogger("smfish_tab")

_IMAGE_EXTS = {".tif", ".tiff", ".png", ".jpg", ".jpeg"}

#: The sidecar key under which *Apply global threshold* records, per channel, the threshold it last counted the CSVs with.
SMFISH_THRESHOLDS_KEY = "smfish_thresholds"


def saved_thresholds(out_dir: Path) -> dict[str, float]:
    """The thresholds last applied globally, ``{channel (lower case): value}``, from the dataset's sidecar.

    ``{}`` when the sidecar is absent, unreadable or holds no block; a value that is not a number is left out. This is
    the one record of *which* threshold *Apply global threshold* last counted the per-well CSVs'
    ``<channel>_smfish_count`` columns with, so anything that has to count a cell the way it counts reads it here. The
    block outlives a run of the pipeline, which counts no spots: rows a later run wrote hold no count.
    """
    info_path = resolve_pipeline_info_path(Path(out_dir))
    if not info_path.exists():
        return {}
    try:
        data = json.loads(info_path.read_text())
    except JSON_READ_ERRORS as exc:
        logger.warning("Could not read %s: %s", info_path, exc)
        return {}
    block = data.get(SMFISH_THRESHOLDS_KEY) if isinstance(data, dict) else None
    if not isinstance(block, dict):
        return {}
    out: dict[str, float] = {}
    for channel, value in block.items():
        try:
            out[str(channel).strip().lower()] = float(value)
        except (TypeError, ValueError):
            continue
    return out


def make_classifier(
    separator: str, channel_index: int | None = None,
) -> Callable[[str, str, Callable[[str], tuple[str, str]] | None], tuple[str, str, str]]:
    """Build a ``classify_member`` adapter that knows the schema separator, and where in a name the channel is.

    Without *channel_index* (a run whose sidecar does not say) an image is the channel's whose name stands anywhere in it."""

    def _channel(stem: str) -> dict[str, str]:
        parts = stem.split(separator)
        return {"channel": parts[channel_index]} if channel_index is not None and 0 <= channel_index < len(parts) else {}

    def _classify(name: str, fluor_lower: str, fov_tp_extractor=None, _pipeline_info=None):
        mask_re = re.compile(
            r"(?:%s)$" % "|".join(re.escape(sfx) for sfx in output_suffixes_for_kind("mask")),
            re.I,
        )
        overlay_re = re.compile(
            r"(?:%s)$" % "|".join(re.escape(sfx) for sfx in output_suffixes_for_kind("overlay")),
            re.I,
        )
        tophat_re = re.compile(
            r"(?:%s)$" % "|".join(
                re.escape(sfx).replace(re.escape(fluor_lower), r"\w+")
                for sfx in output_suffixes_for_kind("fluor_processed", target_channel=fluor_lower)
            ),
            re.I,
        )

        def _legacy(stem: str) -> tuple[str, str]:
            parts = stem.split(separator)
            if len(parts) >= 2:
                return parts[-2], parts[-1]
            return "unknown", "unknown"

        return classify_member(
            name=name,
            fluor_lower=fluor_lower,
            mask_re=mask_re,
            overlay_re=overlay_re,
            tophat_fluor_re=tophat_re,
            fov_tp_extractor=fov_tp_extractor or _legacy,
            pipeline_fields_extractor=_channel,
        )

    return _classify


def scan_well_zip(
    *,
    zip_path: Path,
    channel: str,
    classifier,
    fov_tp_extractor=None,
):
    """Scan a per-well output zip and return (smfish-or-tophat, mask) maps."""
    _g, _ov, mask, tophat, smfish = scan_zip_members(
        zip_path=zip_path,
        fluor_lower=channel,
        image_exts=_IMAGE_EXTS,
        classify_member_fn=classifier,
        imgref_factory=lambda p, m: SmfishImgRef(zip_path=p, zip_member=m),
        logger=logger,
        fov_tp_extractor=fov_tp_extractor,
    )
    source = smfish if smfish else tophat
    return source, mask


def fov_tp_extractor(info: dict, separator: str) -> Callable[[str], tuple[str, str]] | None:
    """The function that reads ``(field, timepoint)`` out of a member's stem, from a run's sidecar *info*.

    ``None`` when the sidecar names no timepoint position (the classifier then falls back to the last two parts of the
    stem). A run with a timepoint but no field (single-field schema) gets a constant field ``"1"``, as the viewer does:
    without it the mask and the smFISH image, whose stems end in different channel names, never share a key.
    """
    fov_idx = int(info.get("fov_index", -1))
    tp_idx = int(info.get("tp_index", -1))
    if tp_idx >= 0 and fov_idx >= 0:
        return make_schema_extractor(separator, fov_idx, tp_idx)
    if tp_idx >= 0:
        def _single_fov_extractor(stem: str):
            parts = stem.split(separator)
            tp = parts[tp_idx] if 0 <= tp_idx < len(parts) else "unknown"
            return "1", tp

        return _single_fov_extractor
    return None


def spot_counts(smfish_image: np.ndarray, labels: np.ndarray, threshold: float) -> dict[int, int]:
    """The spots above *threshold* inside each label of *labels*: ``{label: count}`` for **every** label present, ``0``
    for a label with no pixel above the threshold (a measured zero, which is not a cell that was never counted).

    Reads each cell's own pixels only (the pixels carrying its label); the count of a cell is therefore the same in any
    label image that gives it the same pixels.
    """
    log_img = np.asarray(smfish_image, dtype=np.float32)
    hits = labels[(labels > 0) & (log_img > threshold)].astype(np.int64, copy=False)
    present = np.unique(labels[labels > 0]).astype(np.int64, copy=False)
    if not present.size:
        return {}
    hit_counts = np.bincount(hits, minlength=int(present.max()) + 1)
    return {int(n): int(hit_counts[n]) for n in present}


#: The connectivity :func:`spot_counts_3d` groups above-threshold voxels with: full connectivity, 26 neighbours in 3-D (8
#: in 2-D, which is what a one-plane member read as ``YX`` gets: skimage refuses a connectivity above the array's rank). With anisotropic voxels (a Z step several times the pixel size) the planes of one spot touch diagonally as often
#: as face to face, and face connectivity (6 neighbours) would split one spot into several.
SPOT_CONNECTIVITY = 3


def spot_counts_3d(smfish_stack: np.ndarray, labels_stack: np.ndarray, threshold: float) -> dict[int, int]:
    """The connected spots above *threshold* inside each 3-D cell of *labels_stack*: ``{label: spots}`` for **every** label
    present, ``0`` for a cell with no voxel above the threshold.

    Voxels above the threshold inside a cell are grouped by :data:`SPOT_CONNECTIVITY` and each group is one spot. Two
    different cells never join (the grouping runs on the label of each voxel, so a spot that crosses a cell's boundary is
    cut there and each piece counts in its own cell). The shapes of the two stacks must match.
    """
    from scipy import ndimage as ndi
    from skimage.measure import label as connected_components

    img = np.asarray(smfish_stack, dtype=np.float32)
    labels = np.asarray(labels_stack)
    if img.shape != labels.shape:
        raise ValueError(f"The smFISH image is {img.shape} but the labels are {labels.shape}; a count needs them to match.")
    present = np.unique(labels[labels > 0]).astype(np.int64, copy=False)
    if not present.size:
        return {}
    above = np.where((labels > 0) & (img > threshold), labels, 0)
    spots = connected_components(above, connectivity=min(SPOT_CONNECTIVITY, above.ndim), background=0)
    count = int(spots.max())
    per_cell = np.zeros(int(present.max()) + 1, dtype=np.int64)
    if count:
        # One label of the cell holds each spot (a component is made of equal-valued voxels), read once per component.
        owner = np.asarray(ndi.maximum(above, spots, index=np.arange(1, count + 1))).astype(np.int64)
        per_cell += np.bincount(owner, minlength=per_cell.size)
    return {int(n): int(per_cell[n]) for n in present}


def whole_cell_totals(smfish_stack: np.ndarray, labels_stack: np.ndarray, threshold: float) -> tuple[int, int]:
    """``(voxels, spots)`` over every cell of a whole-volume frame: the sum of :func:`spot_counts` and of
    :func:`spot_counts_3d`, the two numbers the smFISH page shows for the frame, which the CSV columns hold per cell."""
    return (sum(spot_counts(smfish_stack, labels_stack, threshold).values()),
            sum(spot_counts_3d(smfish_stack, labels_stack, threshold).values()))
