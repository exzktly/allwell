"""Pure logic + I/O helpers for the smFISH tab.

Holds the image-reference dataclass, member classifier, and zip scanning so
``review/tabs/smfish_tab_view.py`` only handles GUI work.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import NamedTuple

import numpy as np

from review.data.image_discovery import ImgRef as SmfishImgRef
from review.data.smfish_frames import make_classifier, scan_well_zip  # noqa: F401  (the tab and the worker take them from here)
from review.data.zip_members import read_member_bytes
from review.domain.z_view import ZView


logger = logging.getLogger("smfish_tab")


def read_image_arrays(sm_ref: SmfishImgRef, mk_ref: SmfishImgRef) -> tuple | None:
    """Decode a (smFISH/log image, mask) pair into ``np.ndarray``s.

    Returns ``(log_img, labels, sorted_inside_label_vals)`` or ``None`` when
    either image fails to load.
    """
    sm_raw = read_member_bytes(zip_path=sm_ref.zip_path, member=sm_ref.zip_member, logger=logger)
    mk_raw = read_member_bytes(zip_path=mk_ref.zip_path, member=mk_ref.zip_member, logger=logger)
    if sm_raw is None or mk_raw is None:
        return None
    from pipeline.zstack import read_plane

    log_img = read_plane(sm_raw, 0).astype(np.float32)
    labels = read_plane(mk_raw, 0)
    vals = log_img[labels > 0]
    sorted_vals = np.sort(vals) if vals.size else np.array([], dtype=np.float32)
    return log_img, labels, sorted_vals


class VolumeFrame(NamedTuple):
    """What reading a whole-volume frame's two members gave: both stacks, or why neither is usable (*problem*, ``""`` when
    both are)."""

    image: np.ndarray | None
    labels: np.ndarray | None
    problem: str
    #: True when the two stacks loaded and their shapes differ (a different failure from a member that could not be read).
    shape_mismatch: bool = False


def read_volume_frame(sm_ref: SmfishImgRef, mk_ref: SmfishImgRef) -> VolumeFrame:
    """The whole stacks of a whole-volume frame's smFISH and label members, read through ``pipeline.zstack.read_stack`` (the
    count of a 3-D cell is over every plane). The one reader the smFISH page's totals and the Apply global threshold worker
    share, so they cannot disagree about what a frame is: a member that fails to load, or two stacks whose shapes differ
    (a count over mismatched grids is a number that was never measured), come back with a *problem* naming which."""
    sm_raw = read_member_bytes(zip_path=sm_ref.zip_path, member=sm_ref.zip_member, logger=logger)
    mk_raw = read_member_bytes(zip_path=mk_ref.zip_path, member=mk_ref.zip_member, logger=logger)
    if sm_raw is None or mk_raw is None:
        return VolumeFrame(None, None, f"{sm_ref.zip_member if sm_raw is None else mk_ref.zip_member} could not be read")
    from pipeline.zstack import read_stack

    image, labels = read_stack(sm_raw).astype(np.float32), read_stack(mk_raw)
    if image.shape != labels.shape:
        return VolumeFrame(None, None, f"the smFISH stack is {image.shape} but the labels are {labels.shape}", True)
    return VolumeFrame(image, labels, "")


def read_labels(mk_ref: SmfishImgRef) -> np.ndarray | None:
    """The mask member of a frame (plane 0, as :func:`read_image_arrays` reads it), or ``None`` when it fails to load."""
    raw = read_member_bytes(zip_path=mk_ref.zip_path, member=mk_ref.zip_member, logger=logger)
    if raw is None:
        return None
    from pipeline.zstack import read_plane

    return read_plane(raw, 0)


def _frame_cache(ctx) -> dict:
    """The page's per-dataset image-discovery cache (``review.data.frame_load``), emptied when a dataset opens."""
    cache = ctx.runtime.smfish.frame_cache
    if cache is None:
        cache = {}
        ctx.runtime.smfish.frame_cache = cache
    return cache


def read_input_view(ctx, well: str, channel: str, tp: str, fov: str, view: ZView, *,
                    notes: dict | None = None) -> np.ndarray | None:
    """The smFISH channel's **raw input** frame at *view*: what the page shows when it is not showing the measured image.

    The run's LoG output exists only as measured (the pipeline reduces the channel before the filter), so another plane or
    a projection can only be the input member, read through the one frame reader (``frame_load.load_frame_array``, which
    resolves an smFISH token as it does any channel's). *notes* receives ``(well, tp, fov) -> sentence`` when the field
    cannot be read at *view* (a best-focus field with no recorded plane); ``None`` comes back for it, never another plane.
    Raises ``ValueError`` / ``NotImplementedError`` for a ``z`` block the reader refuses."""
    from review.data import frame_load

    return frame_load.load_frame_array(ctx, _frame_cache(ctx), well, channel.upper(), tp, fov, use_tophat=False,
                                       z_view=view, frame_notes=notes)


def input_depth(ctx, well: str, channel: str, tp: str, fov: str) -> int:
    """How many planes the smFISH channel's raw input member of this field holds; ``0`` when the dataset's ``in/`` has
    none (the bar then says so). No pixel is decoded."""
    from review.data import frame_load
    from review.data.image_repository import ImageRepository

    members = frame_load.load_well_channel(ctx, _frame_cache(ctx), well, channel.lower(), use_tophat=False)
    ref, _kind = frame_load.match_image_ref(members, fov, tp) if members else (None, "")
    return ImageRepository.page_count(ref) if ref is not None else 0


@dataclass(frozen=True)
class ZField:
    """What the shown field's Z handling comes to, for one load of the page."""

    #: Whether the dataset's images are stacks, so the bar and the chip are on the page at all.
    stacks: bool
    #: The planes of the field's raw input member, ``0`` when the dataset's ``in/`` holds none.
    depth: int
    #: The plane a ``plane`` or ``best_focus`` run measured this field on (0-based); ``None`` for a projection run.
    measured_index: int | None
    #: The field's quality record (``None`` when the run recorded none), for the chip.
    record: dict | None
    #: The acquisition's number of each of the input's pages and the acquired stack's plane count, for a cut file
    #: (``frame_load.FrameZ``); the bar numbers its readout by them.
    numbers: tuple[int, ...] | None = None
    total: int | None = None
    #: Whether the channel is the phase channel (never an smFISH channel), for the chip's frame.
    phase: bool = False


def z_field(ctx, well: str, channel: str, tp: str, fov: str) -> ZField:
    """Resolve the Z handling of one field of the smFISH channel *channel*.

    A dataset of 2-D images is ``stacks=False`` (``dataset_dims.dataset_offers_z_bar``, the rule Segmentation and the
    Playground share): no bar and no chip, so the page reads and draws as it always did. The field's own depth never decides
    that; it only sets the bar's state (greyed on a one-plane field or a missing input). The frame is :func:`review.data.frame_load.resolve_frame`, as for every viewer; an smFISH channel
    is never the phase channel. Raises ``ValueError`` / ``NotImplementedError`` for a ``z`` block the frame reader refuses."""
    from review.data import frame_load
    from review.data.dataset_dims import dataset_offers_z_bar

    depth = input_depth(ctx, well, channel, tp, fov)
    frame = frame_load.resolve_frame(ctx, well=well, fov=fov, tp=tp, chan_lower=channel, depth=depth, phase=False)
    return ZField(dataset_offers_z_bar(ctx), depth, frame.measured_index, frame.record, frame.numbers,
                  frame.total, frame.phase)


# Re-exports — the canonical implementations now live in image_identity.
# Kept here so existing callers `from review.features.smfish.controller
# import normalize_well_token, normalize_id` keep working without churn.
