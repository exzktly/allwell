"""What image of a stack Tracking's frames are, in the words the other Review viewers use (no widget, no pixel read).

Tracking has no Z control: the track, its outlines and its masks belong to the image the run measured, so every frame
it draws is that image (``TRACKING_Z_VIEW``, passed by the film loader and the editor's reader). This module says so:
:func:`measured_z_note` is :func:`review.domain.z_view.chip_text` for ``ZView.MEASURED`` with the same inputs the Z
bar's chip is given, so a dataset cut by a Subset or a stride reads against the planes acquired (``plane 7 of 11``,
not ``plane 3 of 5``) and a stack dataset from before Z handling reads ``As measured · plane 1 of N``.
"""

from __future__ import annotations

import logging

from review.data import dataset_dims, frame_load
from review.domain.z_view import ZView, chip_text

log = logging.getLogger(__name__)

#: Tracking has no Z control: every frame it draws is the image the run measured (§6.4 rule 6), whatever the shared Z
#: view says.
TRACKING_Z_VIEW = ZView.MEASURED

_logged: set[str] = set()
#: ``(the pipeline_info it was counted for, its depth)``: a stack dataset from before Z handling has no block to say how
#: many planes its files hold, so one image is counted, once per loaded dataset and not on every frame step.
_depth_memo: tuple[object, int] | None = None


def _legacy_depth(ctx, info: dict) -> int:
    """The plane count of a dataset with no ``z`` block, counted once per loaded dataset (memoised on its info dict).

    An image that cannot be counted counts as one plane (``imgref_page_count`` already answers 1 for an unreadable
    member), so the note then says nothing about planes rather than claiming a count; the memo keeps that answer for
    the dataset's life. The depth is the deepest channel's of the dataset's first well (:func:`review.data.dataset_dims._first_image_depth`), not the shown channel's.
    """
    global _depth_memo
    if _depth_memo is None or _depth_memo[0] is not info:
        try:
            _depth_memo = (info, len(dataset_dims.plane_options(ctx)) or 1)
        except (OSError, ValueError) as exc:
            _say_once(f"the images could not be counted: {exc}")
            return 1
    return _depth_memo[1]


def _say_once(reason: str) -> None:
    if reason not in _logged:
        _logged.add(reason)
        log.warning("Tracking: no Z words for its frames (%s)", reason)


def measured_z_note(ctx, well: str, fov: str, timepoint: str, channel: str) -> str:
    """What the frame of *well*, *fov*, *timepoint* in *channel* is: ``As measured · max of 11 planes``.

    Empty for a 2-D dataset (its text is unchanged), and empty, with the reason logged once, for a block the other
    viewers draw no chip for either (a whole-volume run, a ``plane`` run with no plane): never ``As measured`` over
    frames that cannot be drawn. Reads no image; it is the run's ``z`` block, the field's quality record and the
    acquisition record.
    """
    info = getattr(getattr(getattr(ctx, "state", None), "dataset", None), "pipeline_info", None) or {}
    z_block = info.get("z") or {"handling": None}
    handling = z_block.get("handling")
    phase = bool(channel) and channel.strip().lower() == frame_load.phase_channel(info)
    record = frame_load.field_record(ctx, well, fov, timepoint) if handling is not None else None
    depth = None
    if handling is None:
        depth = _legacy_depth(ctx, info)
        pages = depth
    else:
        pages = z_block.get("planes_total")
    numbers, source_total = (dataset_dims.source_numbering(ctx, int(pages))
                             if isinstance(pages, int) and not isinstance(pages, bool) and pages > 0 else (None, None))
    try:
        return chip_text(TRACKING_Z_VIEW, z_block=z_block, field_record=record, stage=None, well=well, phase=phase,
                         numbers=numbers, source_total=source_total, depth=depth)
    except (NotImplementedError, ValueError) as exc:
        _say_once(str(exc))
        return ""
