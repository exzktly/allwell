"""What the Tracking feature registers as the mask source (``review.data.mask_source``).

:func:`edit_frame` applies a well's saved mask corrections to a label image an image page has already decoded, by the
same function the track viewer and the track store use (:func:`review.data.effective_mask.effective_frame`), so the
outline a page draws and the cell the track table describes are the same pixels. :func:`signature` names the
corrections file's state for a page that caches the decoded frame.

A well with no corrections file costs one directory listing and a ``stat``; the label image is returned as it came.
The timepoint a page holds may be a normalised form of the archive's token (``"1.5"`` for ``"01h30m"``); the
operations are matched by it, so a page need not know the archive's spelling. A corrections file that cannot be used
is logged once and the original image is returned, as :func:`review.data.effective_mask.load_effective_mask` does.
"""

from __future__ import annotations

import logging
from pathlib import Path

import numpy as np

from domain.image_identity import normalize_tp
from review.data import effective_mask
from review.persistence import mask_edits as mask_file

log = logging.getLogger("review")

_SAID: set[str] = set()


def _out_dir(ctx) -> Path | None:
    # getattr: written for a caller that passes no context, or a partial one.
    data_dir = getattr(getattr(getattr(ctx, "state", None), "dataset", None), "data_dir", None)
    return Path(data_dir) if data_dir else None


def signature(ctx, well) -> tuple[str, int, int] | None:
    """``(path, size, mtime_ns)`` of the well's corrections file, ``None`` when there is none."""
    out_dir = _out_dir(ctx)
    if out_dir is None:
        return None
    path = mask_file.mask_edits_path(out_dir, well)
    try:
        info = path.stat()
    except OSError:
        return None
    return (str(path), info.st_size, info.st_mtime_ns)


def _archive_token(ops: list[dict], fov: str, tp: str) -> str | None:
    """The timepoint spelling an operation addressing this frame carries, or ``None`` when none does."""
    from domain.image_identity import normalize_fov

    want = normalize_tp(tp)
    for op in ops:
        token = op.get("timepoint")
        if (
            isinstance(token, str)
            and isinstance(op.get("fov"), str)
            and normalize_fov(op["fov"]) == normalize_fov(fov)
            and (token == str(tp) or normalize_tp(token) == want)
        ):
            return token
    return None


def edit_frame(ctx, well, fov, tp, original: np.ndarray, plane_indices: tuple[int, ...] | None = None) -> np.ndarray:
    """*original* with the well's saved mask corrections to ``(fov, tp)`` applied; *original* itself when none.

    *plane_indices* is, in a whole-volume dataset (``None`` elsewhere), the acquisition plane index of each page of the ``ZYX``
    *original*: the corrections are applied to the whole volume (:func:`review.data.effective_mask.effective_frame`)."""
    if signature(ctx, well) is None:
        return original
    out_dir = _out_dir(ctx)  # not None: the signature found a file under it
    try:
        ops = mask_file.read_mask_edits(out_dir, well)
    except (mask_file.EditsFormatTooNew, mask_file.EditsUnreadable) as err:
        _say(f"The mask corrections file for {well} is not applied: {err}")
        return original
    token = _archive_token(ops, str(fov), str(tp))
    if token is None:
        return original
    info = ctx.state.dataset.pipeline_info or {}
    result = effective_mask.effective_frame(
        out_dir, well, str(fov), token, original, schema=info.get("schema"), sep=info.get("separator"),
        plane_indices=plane_indices,
    )
    if result.problem:
        _say(result.problem)
    return result.mask


def _say(text: str) -> None:
    if text not in _SAID:
        _SAID.add(text)
        log.warning("Tracking: %s", text)
