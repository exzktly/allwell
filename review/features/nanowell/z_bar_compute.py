"""What the Nanowells page's Z bar offers, and the chip over its image (tracker N9). Qt-free.

The bar is the page's **display** control, a look through the stack the wells were located on: it changes which plane of
each raw tile the Array view's *Full resolution* layer draws, and nothing else on the page. The counts, the metrics, the
tables and the observations are the run's (the data ``Plane`` of per-plane results is not built); the page says so in the
chip, which names what the wells were located on beside what is shown.

The bar is offered on a dataset whose run recorded a Z handling that Review can show (``max``, ``mean``, ``best_focus``,
``plane`` or ``volume``), and on one from before the ``z`` block whose raw tiles hold
more than one page (measured on page 0, and a stack all the same), while the Array view draws its raw tiles. A dataset
with no handling and 1-page tiles is 2-D: no bar, and its page is as it always was.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from review.data.dataset_dims import measured_page, original_numbers, planes_of_record
from review.domain.z_view import ZView, is_look_only, is_volume_block, nanowell_chip_text, volume_default_plane

log = logging.getLogger("review")

#: The handlings whose raw tiles the page can show a plane of.
SHOWN_HANDLINGS = ("max", "mean", "best_focus", "plane", "volume")


@dataclass(frozen=True)
class ZBarPlan:
    """What the bar holds for one dataset: how many planes each tile has, and how they are numbered."""

    depth: int = 0
    #: The page of the file the run measured, for a ``plane`` run (the slider opens there); ``None`` when no single plane
    #: was measured for every tile (a best-focus run measured a different one in each).
    measured_index: int | None = None
    #: The acquisition's number of each page, and the acquired stack's plane count, for a file a converter cut.
    numbers: tuple[int, ...] | None = None
    total: int | None = None


def tile_depth(st) -> int:
    """How many pages the page's raw tiles hold when the run recorded no Z handling (counted once, with the tile store's
    source), else 0: a run that recorded a handling says its own ``planes_total``. The count outlives the tile store: once
    the page has gone back to the run's montage (``NanowellState.release_tiles``) the figures cut at a plane still say it."""
    store = getattr(st, "tile_store", None)
    source = getattr(store, "source", None)
    return int(getattr(source, "depth", 0) or 0) or int(getattr(st, "tile_depth_held", 0) or 0)


def has_z(data, pages: int = 0) -> bool:
    """Whether the dataset's tiles are a stack the page can show a plane of: a run that recorded a Z handling the page can
    show, or a run from before the ``z`` block whose tiles hold more than one page (*pages*, ``tile_depth(st)``), which
    measured them on page 0 and is a stack all the same (Segmentation offers it a bar too). 1-page tiles with no
    handling are a 2-D dataset: no bar."""
    handling = (getattr(data, "z_block", None) or {}).get("handling")
    return handling in SHOWN_HANDLINGS or (handling is None and pages > 1)


def plan(data, pages: int = 0) -> ZBarPlan:
    """The bar's plane count and numbering for *data* (``ZBarPlan()`` with no planes when it has no Z to show).

    The depth is the run's ``planes_total``, or *pages* for a run with no handling. The numbering is the shared one
    (:func:`review.data.dataset_dims.original_numbers`, ``planes_of_record``), and the page the run measured is
    :func:`review.data.dataset_dims.measured_page` (§10.18 A19), which every viewer's bar
    (Segmentation, smFISH and the Playground, through ``frame_load.resolve_frame``) uses too."""
    if not has_z(data, pages):
        return ZBarPlan()
    block = getattr(data, "z_block", None) or {}
    handling = block.get("handling")
    depth = int(block.get("planes_total") or 0) if handling else int(pages)
    numbers = original_numbers(getattr(data, "z_kept", None), depth)
    total = planes_of_record(getattr(data, "z_record", None))[1] if numbers is not None else None
    if handling == "plane" and block.get("plane_index") is not None:
        measured = measured_page(int(block["plane_index"]), depth, numbers)
    else:
        measured = 0 if handling is None else None        # a run with no handling measured page 0; best-focus: a different one per tile
    return ZBarPlan(depth, measured, numbers, total)


def is_volume(data) -> bool:
    """Whether the dataset is a whole-volume run, which has no single measured image: its bar has no *As measured*."""
    return data is not None and is_volume_block(getattr(data, "z_block", None))


def opening_view(data) -> ZView:
    """The view the page opens a dataset on: **the one place that chooses it**. A whole-volume run opens on its middle measured
    plane (``z_view.volume_default_plane``, as Segmentation, the Playground and smFISH open it), the page of the tiles that
    plane is (``measured_page``); every other run opens *As measured*. Never restored from disk: a plane means nothing on
    another dataset."""
    if not is_volume(data):
        return ZView.MEASURED
    shown = plan(data, 0)
    page = measured_page(volume_default_plane(data.z_block), shown.depth, shown.numbers)
    return ZView("plane", page if page is not None else 0)


def open_on(st) -> None:
    """Put the page on :func:`opening_view` of the dataset it just loaded. Only a page still on *As measured* is moved, so a
    reload of the same dataset (another set of wells, a gate edit) keeps the plane the user stepped to."""
    if st.data is not None and st.z_view == ZView.MEASURED:
        st.z_view = opening_view(st.data)


def shows_tiles(st) -> bool:
    """Whether the Array view is drawing the raw tiles now, the one picture the bar changes."""
    return st.view == "array" and st.layers.image == "tiles" and not st.layers.lattice()


def offered(st) -> bool:
    """Whether the page offers the bar now: the raw tiles of a dataset that is a stack to look through."""
    return st.data is not None and shows_tiles(st) and has_z(st.data, tile_depth(st))


def looking(st) -> bool:
    """Whether the picture is a look at a plane or a projection the run did not measure the wells on, so what the page
    prints beside it (a nanowell's value) is the run's and not the picture's."""
    return offered(st) and is_look_only(st.z_view)


def chip(st, channel: str) -> str:
    """The chip's words for the page's state, ``""`` when the bar is not offered or the block cannot be worded (said in the
    log; the picture itself fails in words on the figure)."""
    return chip_of_view(st, channel) if offered(st) else ""


def chip_of_view(st, channel: str) -> str:
    """The chip's words for the plane the page holds (``st.z_view``) whether or not the Array view is drawing its tiles: the
    Extremes crops and the Distribution window's crops are cut at that plane too, and say so beside the figure. ``""`` for a
    dataset with no Z the page can show, or a block that cannot be worded (said in the log)."""
    if st.data is None or not has_z(st.data, tile_depth(st)):
        return ""
    shown = plan(st.data, tile_depth(st))
    try:
        return nanowell_chip_text(st.z_view, st.data.z_block, channel, numbers=shown.numbers, source_total=shown.total,
                                  depth=shown.depth)
    except ValueError as exc:
        log.warning("Nanowells: Z chip not drawn: %s", exc)
        return ""
