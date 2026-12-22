"""The 3-D view's data: the field's stack and label volume read through the side views' own reader, then shrunk to the
graphics card's limit and turned into the cells' surfaces. No Qt; the two worker steps the controller runs off the GUI thread.

Nothing here reads a file itself. The stack and the label volume (corrections applied) come from the Segmentation page's
``image_browser.stack_source`` / ``image_browser.read_stack`` services, which are ``review.data.frame_load.field_stack`` and
``review.data.volume_mask.label_stack`` exactly as the side views read them, so there is one stack reader in the app.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from review.features.view_3d import volume_compute as vc


@dataclass(frozen=True)
class Prepared:
    """What the canvas uploads: the shrunk ``image`` (``ZYX``, the stack's own dtype: vispy scales it to float32 itself, so the
    window holds no second full-size copy) and its display range, the ``meshes`` of the included cells (``None`` with no label
    volume, and then ``masks`` says which of the three reasons), the XY ``stride``, the limit it was computed for, and the shrunk
    ``labels`` (kept for picking; ``None`` with no label volume)."""

    image: np.ndarray
    clim: tuple[float, float]
    meshes: vc.Meshes | None
    labels: np.ndarray | None
    stride: int
    limit: int
    masks: str = ""


def prepare(stack: np.ndarray, labels: np.ndarray | None, included, *, max_3d: int, focused: int | None,
            lut: tuple, budget: int = vc.FACE_BUDGET, volume: bool = True, um=(None, None)) -> Prepared:
    """Worker thread: shrink *stack* and *labels* to *max_3d* pixels a side (the image by block maximum, the labels by taking
    each block's centre pixel) and build the surfaces of the *included* cells within *budget* faces, the *focused* cell first. The
    display range is the page's (*lut*), so the 3-D view is as bright as the image beside it; a window that is no window
    (``(0, 0)``: the channel has none saved) is the data's own. *volume* is whether the run made whole-volume masks, which decides
    what a missing or mismatched label volume is called. *um* is ``(µm per pixel, µm per plane)`` (``dataset_dims.dataset_scale``),
    which the order the surfaces are built in measures distance with (``volume_compute.order_spacing``)."""
    stride = vc.xy_stride(stack.shape[1], stack.shape[2], max_3d)
    image = np.ascontiguousarray(vc.shrink_image(np.asarray(stack), stride))
    lo, hi = float(lut[0]), float(lut[1])
    if not hi > lo:
        lo, hi = float(image.min()), float(image.max())
        hi = hi if hi > lo else lo + 1.0
    shrunk = None
    meshes = None
    if labels is None:
        masks = vc.WHY_UNREADABLE if volume else vc.WHY_NONE
    elif labels.shape != stack.shape:
        masks = vc.WHY_MISMATCH
    else:
        masks = ""
        shrunk = np.ascontiguousarray(vc.shrink_labels(labels, stride))
        meshes = vc.build_meshes(shrunk, included, focused=focused, budget=budget,
                                 spacing=vc.order_spacing(um[0], um[1], stride))
    return Prepared(image, (lo, hi), meshes, shrunk, stride, int(max_3d), masks)
