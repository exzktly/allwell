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
    "edited_wells",
    "edit_notice",
    "edit_notice_line",
    "has_mask_source",
    "mask_signature",
    "prepare_edits",
    "register_edit_notice",
    "register_edit_prepare",
    "register_mask_source",
]


@dataclass(frozen=True)
class MaskSource:
    """What a feature supplies: *edit* maps ``(ctx, well, fov, timepoint, original)`` (and, in a whole-volume dataset, a
    ``plane_indices=`` keyword naming the acquisition plane of each page of a ``ZYX`` *original*) to the label image to draw (the *original* itself when nothing addresses the frame), and *signature* maps ``(ctx, well)`` to a hashable that
    changes whenever *edit*'s answer for some frame of the well could (``None`` for "no corrections")."""

    edit: Callable
    signature: Callable


_SOURCE: MaskSource | None = None
_NOTICE: Callable | None = None
_PREPARE: Callable | None = None


def register_mask_source(edit: Callable, signature: Callable) -> None:
    """Install the one mask source. A second registration replaces the first (app construction re-registers)."""
    global _SOURCE
    _SOURCE = MaskSource(edit, signature)


def clear_mask_source() -> None:
    """Drop the registered source and notice: every page then draws the run's own masks and says nothing of edits."""
    global _SOURCE, _NOTICE, _PREPARE
    _SOURCE = None
    _NOTICE = None
    _PREPARE = None


def register_edit_notice(notice: Callable) -> None:
    """Install the one notice source: *notice* maps ``(ctx, wells)`` to the sentence(s) a page that shows edited
    cells says, ``""`` when no cell it shows is edited. *wells* is ``None`` (every well of the dataset, for a figure
    that cannot say which it holds) or the well labels a page shows. Cheap and thread-free: every plot's redraw calls
    it."""
    global _NOTICE
    _NOTICE = notice


def register_edit_prepare(prepare: Callable) -> None:
    """Install the one preparer: *prepare* maps ``(ctx, well)`` to nothing, and does the heavy part of showing the well's
    edited cells (re-measuring them, counting their smFISH spots) so that the next read of the well finds it done."""
    global _PREPARE
    _PREPARE = prepare


def edited_wells(ctx, wells) -> list[str]:
    """The wells among *wells* that carry saved mask corrections (a ``stat`` each, no read); ``[]`` with no source.

    Cheap, so a caller on the window's thread asks it to decide whether :func:`prepare_edits` is worth a worker."""
    if _SOURCE is None or ctx is None:
        return []
    return [well for well in wells if _SOURCE.signature(ctx, well) is not None]


def prepare_edits(ctx, wells) -> int:
    """Do the heavy part of showing the edited cells of each of *wells* (see :func:`register_edit_prepare`); returns how
    many wells were prepared. **Call it on a worker**: it reads raw frames and runs the pipeline's measurement. The one
    caller that changes what the edited cells are measured with, other than the editor itself, is the smFISH tab's
    *Apply global threshold*, whose threshold the edited cells' spot counts follow."""
    prepare = _PREPARE
    if prepare is None or ctx is None:
        return 0
    done = 0
    for well in wells:
        prepare(ctx, well)
        done += 1
    return done


def edit_notice(ctx, wells=None) -> str:
    """What a page showing this dataset's cells must say about the saved mask edits (tracker rows M3 and M5): ``""``
    with no notice source, no ``ctx`` or no edited cell. Every plot figure carries it through
    ``review.core.plot_style.apply_export_style_to_current``, naming the dataset's edited wells. A page that knows which
    wells it shows (Segmentation, the Image Table, the Cell Browser) passes them as *wells* and hears only about those."""
    notice = _NOTICE
    if notice is None or ctx is None:
        return ""
    return notice(ctx, wells) or ""


def edit_notice_line(ctx, wells) -> str:
    """:func:`edit_notice` for *wells* on one line, for a status label or caption that has no second row. A notice
    that raises is logged and reads as none: the page's own text matters more than this sentence."""
    from core.safe import swallow

    # A status line must still say what it says if the notice cannot be worked out (the failure is logged).
    with swallow("state the saved mask edits on an image page"):
        return " ".join(edit_notice(ctx, wells).split("\n"))
    return ""


def has_mask_source() -> bool:
    return _SOURCE is not None


def edit_frame_mask(ctx, well, fov, tp, original: np.ndarray | None,
                    plane_indices: tuple[int, ...] | None = None) -> np.ndarray | None:
    """*original*, the label image of ``(well, fov, tp)``, as the registered source says it stands (read it, never
    write it); *original* itself with no source, no ``ctx`` or no image.

    In a whole-volume dataset *original* is the ``ZYX`` stack of the measured planes and *plane_indices* the **acquisition plane
    index** of each page, so the source applies every correction to the whole volume (a page is then the plane's view of it);
    ``None`` for every other dataset, which no source is then asked a second question of."""
    source = _SOURCE
    if source is None or ctx is None or original is None:
        return original
    if plane_indices is None:
        return source.edit(ctx, well, fov, tp, original)
    return source.edit(ctx, well, fov, tp, original, plane_indices=tuple(int(i) for i in plane_indices))


def mask_signature(ctx, well, plane: int | None = None) -> Hashable | None:
    """A hashable naming the corrections the well's masks carry now, for a cache key; ``None`` for none.

    In a whole-volume dataset the key is also the plane (*plane*, the acquisition plane index of the slice drawn): two planes of one
    field are two label images, so a cache keyed on the well's corrections alone would return plane 5's outlines for plane 6.
    With a plane the answer is never ``None`` while a source is registered."""
    source = _SOURCE
    if source is None or ctx is None:
        return None
    signature = source.signature(ctx, well)
    return signature if plane is None else (signature, int(plane))
