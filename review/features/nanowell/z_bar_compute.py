"""What the Nanowells page's Z bar offers, and the chip over its image (tracker N9). Qt-free.

The bar is the page's **display** control, a look through the stack the wells were located on: it changes which plane of
each raw tile the Array view's *Full resolution* layer draws, and nothing else on the page. The counts, the metrics, the
tables and the observations are the run's (the data ``Plane`` of per-plane results is not built); the page says so in the
chip, which names what the wells were located on beside what is shown.

The bar is offered on a dataset whose run recorded a Z handling that Review can show (``max``, ``mean``, ``best_focus``
or ``plane``; a whole-volume run's frame is a later row's), and while the Array view draws its raw tiles. A dataset with
no handling is read at page 0 and has no stack to look through, so it has no bar and its page is as it always was.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from review.domain.z_view import is_look_only, nanowell_chip_text
from util.acquisition_record import dataset_z

log = logging.getLogger("review")

#: The handlings whose raw tiles the page can show a plane of.
SHOWN_HANDLINGS = ("max", "mean", "best_focus", "plane")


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


def has_z(data) -> bool:
    """Whether the dataset's run recorded a Z handling whose planes the page can show."""
    block = getattr(data, "z_block", None) or {}
    return block.get("handling") in SHOWN_HANDLINGS


def plan(data) -> ZBarPlan:
    """The bar's plane count and numbering for *data* (``ZBarPlan()`` with no planes when it has no Z to show)."""
    if not has_z(data):
        return ZBarPlan()
    block = data.z_block
    depth = int(block.get("planes_total") or 0)
    kept = getattr(data, "z_kept", None)
    numbers = tuple(int(i) + 1 for i in kept) if kept and len(kept) == depth else None
    total = None
    if numbers is not None:
        planes = dataset_z(getattr(data, "z_record", None)).get("z_planes")
        total = planes if isinstance(planes, int) and not isinstance(planes, bool) and planes >= 1 else None
    measured = None
    if block.get("handling") == "plane" and block.get("plane_index") is not None:
        index = int(block["plane_index"])
        measured = list(kept).index(index) if numbers is not None and index in kept else (None if numbers is not None
                                                                                          else index)
    return ZBarPlan(depth, measured, numbers, total)


def shows_tiles(st) -> bool:
    """Whether the Array view is drawing the raw tiles now, the one picture the bar changes."""
    return st.view == "array" and st.layers.image == "tiles" and not st.layers.lattice()


def offered(st) -> bool:
    """Whether the page offers the bar now: the raw tiles of a dataset with a Z handling to look through."""
    return st.data is not None and has_z(st.data) and shows_tiles(st)


def looking(st) -> bool:
    """Whether the picture is a look at a plane or a projection the run did not measure the wells on, so what the page
    prints beside it (a nanowell's value) is the run's and not the picture's."""
    return offered(st) and is_look_only(st.z_view)


def chip(st, channel: str) -> str:
    """The chip's words for the page's state, ``""`` when the bar is not offered or the block cannot be worded (said in the
    log; the picture itself fails in words on the figure)."""
    if not offered(st):
        return ""
    shown = plan(st.data)
    try:
        return nanowell_chip_text(st.z_view, st.data.z_block, channel, numbers=shown.numbers, source_total=shown.total)
    except (NotImplementedError, ValueError) as exc:
        log.warning("Nanowells: Z chip not drawn: %s", exc)
        return ""
