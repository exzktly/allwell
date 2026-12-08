"""The label image a Review page draws, and the one seam a removable feature uses to change it.

Every image page that draws or measures a stored label image (Segmentation, Image Table, Cell Browser, the cell
crops) passes the image it has decoded through :func:`edit_frame_mask` (and, where it caches the decoded frame,
adds :func:`mask_signature` to the cache key). With nothing registered that is the original image, so a build
without the Tracking feature draws exactly the run's own masks. The Tracking feature registers a source at app
construction (``review.features.registry.build_feature_registry``, the one module allowed to name a feature), whose
``edit`` applies the well's saved mask corrections (``review.data.effective_mask``). The data layer and the pages
therefore import neither the Tracking feature nor its modules: the arrow runs from the registry down, the same shape
as ``review.data.cache_projectors``.

**Callers that cache a frame** (Segmentation keeps its decoded outline keyed on the mask file) add
:func:`mask_signature` to that key, so saving a correction invalidates the cached outline the same way a changed file
would. The signature is ``None`` when nothing is registered or the well has no corrections.

Qt-free. The hooks are plain callables, and a hook that raises is the page's problem to see, not a swallowed one.
"""

from __future__ import annotations

from collections.abc import Callable, Hashable
from dataclasses import dataclass

import numpy as np

__all__ = [
    "MaskSource",
    "clear_mask_source",
    "edit_frame_mask",
    "has_mask_source",
    "mask_signature",
    "register_mask_source",
]


@dataclass(frozen=True)
class MaskSource:
    """What a feature supplies: *edit* maps ``(ctx, well, fov, timepoint, original)`` to the label image to draw
    (the *original* itself when nothing addresses the frame), and *signature* maps ``(ctx, well)`` to a hashable that
    changes whenever *edit*'s answer for some frame of the well could (``None`` for "no corrections")."""

    edit: Callable
    signature: Callable


_SOURCE: MaskSource | None = None


def register_mask_source(edit: Callable, signature: Callable) -> None:
    """Install the one mask source. A second registration replaces the first (app construction re-registers)."""
    global _SOURCE
    _SOURCE = MaskSource(edit, signature)


def clear_mask_source() -> None:
    """Drop the registered source: every page then draws the run's own masks."""
    global _SOURCE
    _SOURCE = None


def has_mask_source() -> bool:
    return _SOURCE is not None


def edit_frame_mask(ctx, well, fov, tp, original: np.ndarray | None) -> np.ndarray | None:
    """*original*, the label image of ``(well, fov, tp)``, as the registered source says it stands (read it, never
    write it); *original* itself with no source, no ``ctx`` or no image."""
    source = _SOURCE
    if source is None or ctx is None or original is None:
        return original
    return source.edit(ctx, well, fov, tp, original)


def mask_signature(ctx, well) -> Hashable | None:
    """A hashable naming the corrections the well's masks carry now, for a cache key; ``None`` for none."""
    source = _SOURCE
    if source is None or ctx is None:
        return None
    return source.signature(ctx, well)
