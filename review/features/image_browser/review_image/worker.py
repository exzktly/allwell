"""The Segmentation page's Z step: decoding a plane off the UI thread, and the planes beside it.

A step on the Z bar asks for a plane the decode cache may not hold, and decoding a plane of a large stack on the UI thread
is a pause the bar's slider would show as stutter. So a step is decoded here, through
:func:`core.worker_bridge.run_off_thread` (a queued signal, never ``QTimer.singleShot`` from the worker, which has no event
loop), and the page is redrawn when the plane has landed, from the cache the decode filled. The :data:`PREFETCH` planes
either side of it are then decoded the same way with their results left in the cache, so the next step lands at once.

The first decode of a member shows ``Loading planes…`` on the bar, and later steps in the same field do not
(``ReviewImageState.z_warm``). A result that comes back after a newer step was asked for is not drawn: the newer one will be.
Initial loads (opening a field, changing the FOV or timepoint) do not come here; they keep the synchronous path.
"""

from __future__ import annotations

import logging

import shiboken6

from core.safe import swallow
from review.domain.z_view import ZRead

_logger = logging.getLogger("review")

#: How many planes either side of a step are decoded behind it.
PREFETCH = 2


def prefetch_reads(read: ZRead, depth: int) -> list[ZRead]:
    """The reads beside *read*: the planes up to :data:`PREFETCH` either side of a plane read, nearest first; none for a
    projection (there is no neighbouring one)."""
    if read.kind != "plane":
        return []
    near = []
    for step in range(1, PREFETCH + 1):
        near.extend(read.plane_index + sign * step for sign in (1, -1))
    return [ZRead("plane", i) for i in near if 0 <= i < depth]


def _decode(ref, reads: list[ZRead]) -> None:
    """Worker thread: decode each of *reads* of *ref* into the decode cache. A read that cannot be met is left for the redraw,
    which says why on the frame."""
    from review.data.image_repository import ImageRepository

    for read in reads:
        try:
            ImageRepository.array(ref, greyscale=True, z=read)
        except Exception:                          # the redraw reads it again and names the reason on the frame
            _logger.debug("Z step: %s could not be decoded at %s", getattr(ref, "name", ref), read, exc_info=True)
            return


def _run(ri, fn, then) -> None:
    """Run *fn* off the UI thread and call ``then()`` on it when it is done or has failed, holding the bridge until then (a
    garbage-collected bridge never delivers)."""
    from core.worker_bridge import run_off_thread

    def _done(_result=None) -> None:
        if bridge in ri.z_bridges:
            ri.z_bridges.remove(bridge)
        then()

    bridge = run_off_thread(fn, on_done=_done, on_failed=_done)
    ri.z_bridges.append(bridge)


def request_decode(ctx, ref, read: ZRead, depth: int, *, redraw, holder=None, bar_key: str = "_review_image_z_bar") -> None:
    """Decode *read* of *ref* off the UI thread, call ``redraw(ctx)`` on the UI thread when it has landed, then decode the
    planes beside it. ``Loading planes…`` shows on the bar for the first decode of a member.

    *holder* is the object that keeps the step's state (``z_decode_seq``, ``z_warm``, ``z_bridges``): the Segmentation page's
    ``ReviewImageState`` by default, and the Playground passes its own state with the key of its own bar, so two pages'
    steps never cancel one another."""
    ri = holder if holder is not None else ctx.state.review_image
    ri.z_decode_seq += 1
    seq = ri.z_decode_seq
    key = getattr(ref, "full_path_str", None) or id(ref)
    bar = ctx.widgets.get_or_none(bar_key)
    if bar is not None and key not in ri.z_warm:
        bar.set_loading(True)

    def _landed() -> None:
        ri.z_warm.add(key)
        if seq != ri.z_decode_seq:
            return                                 # a newer step is on its way; it draws and clears the loading mark
        if bar is not None and shiboken6.isValid(bar):
            bar.set_loading(False)
        with swallow("Z step: redrawing the page after a plane landed failed", level=logging.WARNING):
            redraw(ctx)
        beside = prefetch_reads(read, depth)
        if beside:
            _run(ri, lambda: _decode(ref, beside), lambda: None)

    _run(ri, lambda: _decode(ref, [read]), _landed)
