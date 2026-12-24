"""smFISH spot counts inside the outlines of edited cells: the overlay the mask-edit projector carries onto every page.

Tracker row M9. *Apply global threshold* (the smFISH tab) counts, inside each nucleus label of the run's own label
archive, the pixels of the LoG-filtered smFISH image above one threshold, and writes the counts into the run's per-well
CSV; it records the threshold per channel in the sidecar's ``smfish_thresholds`` block. A cell the Track editor reshaped
or drew has a different outline from the one the CSV was counted in, and the CSV is never rewritten for an edit
(decision D5: deleting the corrections file returns the original), so its count is made here instead, **in the effective
outline, at the threshold the last apply-global used**, and held in the projector's plan beside the other re-measured
values. Every page then reads a real count for the cell, and the CSV on disk keeps the run's counts.

**Why this and not an overlay file written by the smFISH worker** (the options weighed in the tracker row): the worker has
no ``ctx`` to find the corrections with, would have to import the effective-mask code (a removable feature), and the file
it wrote would be a second record to keep in step with the corrections file, the label archive and the threshold. Counting
where the re-measurement already runs reuses the projector's plan and its memo key, so a change to the corrections, the
archive or the threshold re-counts through the same invalidation, and deleting the corrections file removes the overlay
because there is nothing left to project.

**What it relies on, checked rather than assumed.** A cell's count reads only the pixels that carry its label
(:func:`review.data.smfish_frames.spot_counts`) and the smFISH image, which the pipeline writes from the raw frame and the
top-hat alone, never from the masks. So the count of a cell an edit did not touch is the one the CSV holds, in any label
image: the neighbours of an edit are left as the run counted them, and only reshaped and created cells are counted here.

**Which plane it counts.** A multi-page output archive member would be counted at plane 0 (``count`` reads plane 0 through
``pipeline.zstack.read_plane(raw, 0)``), and nothing here refuses it: the run writes one plane of LoG output per field, and rejecting a multi-page output is the
whole-volume rows' job (the Z-stack work), not this module's.

Qt-free and ``ctx``-free; it runs wherever the plan is built (a worker, through ``_mask_projector.prepare``). Which
channels are counted is whatever the sidecar holds a threshold for; a channel with none is left exactly as before (the
edited cell's count is blank), and a frame whose smFISH image is not in the archive is named, never counted as zero.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

import numpy as np

from domain.image_identity import normalize_fov, normalize_tp
from review.data.smfish_frames import (
    fov_tp_extractor,
    make_classifier,
    saved_thresholds,
    scan_well_zip,
    spot_counts,
)
from review.data.zip_members import read_member_bytes
from review.features.tracking import _remeasure_reads as reads

COLUMN_SUFFIX = "_smfish_count"
VOLUME_COUNT_NOT_DONE = "counting smFISH spots in a whole volume's edited cells is not done"
"""Why a whole-volume run's edited cells have no smFISH count: the overlay counts one image's spots inside a ``YX`` label image."""


def column_of(channel: str) -> str:
    """The CSV column *Apply global threshold* writes for *channel* (lower case)."""
    return f"{channel}{COLUMN_SUFFIX}"


def settings_key(out_dir: Path) -> tuple:
    """What the counts depend on beyond the archive: each channel's applied threshold and how a member name is read.

    ``()`` when no threshold was ever applied (nothing is counted). Part of the projector's plan signature, so a changed
    threshold re-counts whatever the sidecar's own size and time say.
    """
    thresholds = saved_thresholds(out_dir)
    if not thresholds:
        return ()
    info = reads.read_pipeline_info(out_dir)
    return (tuple(sorted(thresholds.items())), str(info.get("separator", "_")), info.get("fov_index"),
            info.get("tp_index"), info.get("channel_index"))


class Overlay:
    """The counting of one well's edited cells: its archive, the applied thresholds and the member-name reading."""

    def __init__(self, archive: Path, thresholds: Mapping[str, float], separator: str, extractor,
                 channel_index: int | None = None) -> None:
        self.archive = archive
        self.thresholds = dict(thresholds)
        self._classifier = make_classifier(separator, channel_index)
        self._extractor = extractor
        self._images: dict[str, dict] = {}

    @classmethod
    def load(cls, out_dir: Path, archive: Path | None) -> Overlay | None:
        """The overlay for a well, or ``None`` when no threshold was applied or the well has no label archive."""
        thresholds = saved_thresholds(out_dir)
        if not thresholds or archive is None:
            return None
        info = reads.read_pipeline_info(out_dir)
        separator = str(info.get("separator", "_"))
        return cls(archive, thresholds, separator, fov_tp_extractor(info, separator), info.get("channel_index"))

    def _image_map(self, channel: str) -> dict:
        """``{(normalised field, normalised timepoint): image reference}`` of *channel*'s smFISH images in the archive."""
        if channel not in self._images:
            smfish, _mask = scan_well_zip(zip_path=self.archive, channel=channel, classifier=self._classifier,
                                          fov_tp_extractor=self._extractor)
            self._images[channel] = {(normalize_fov(f), normalize_tp(t)): ref for (f, t), ref in smfish.items()}
        return self._images[channel]

    def count(self, fov: str, timepoint: str, labels: np.ndarray) -> tuple[dict[str, dict[int, int]], dict[str, str]]:
        """``(counts, reasons)`` for the field-frame whose effective label image is *labels*.

        *counts* maps a column to ``{label: spots}`` for every label in the image; *reasons* maps a column that could
        not be counted in this frame to why (no smFISH image for it in the archive, one that cannot be read, one of
        another size than the label image, or a whole volume's ``ZYX`` stack, which is not counted: :data:`VOLUME_COUNT_NOT_DONE`).
        A column is in exactly one of the two.

        The smFISH image counted is plane 0 of the run's measured output, and a stage-1 run writes one plane per field, so
        plane 0 is the whole image. It needs no Z view and has no control: the outlines and the counts belong to the
        measured image whatever the Z bar of the viewers shows.
        """
        from pipeline.zstack import read_plane

        counts: dict[str, dict[int, int]] = {}
        reasons: dict[str, str] = {}
        where = f"field {fov}, timepoint {timepoint}"
        for channel, threshold in sorted(self.thresholds.items()):
            column = column_of(channel)
            if np.ndim(labels) == 3:                 # a whole-volume run's ``ZYX`` stack: its spots are counted in 3-D, which this is not
                reasons[column] = VOLUME_COUNT_NOT_DONE
                continue
            ref = self._image_map(channel).get((normalize_fov(fov), normalize_tp(timepoint)))
            if ref is None:
                reasons[column] = f"the label archive holds no {channel} smFISH image for {where}"
                continue
            raw = read_member_bytes(zip_path=ref.zip_path, member=ref.zip_member, logger=None)
            if raw is None:
                reasons[column] = f"the {channel} smFISH image for {where} could not be read"
                continue
            image = read_plane(raw, 0)
            if image.shape != labels.shape:
                reasons[column] = (f"the {channel} smFISH image for {where} is {image.shape} but the label image is "
                                   f"{labels.shape}")
                continue
            counts[column] = spot_counts(image, labels, threshold)
        return counts, reasons
