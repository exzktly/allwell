"""``agent.smfish_image``: one field as the smFISH page shows it, with the spots it counts, or the field's CDF.

The page's own functions load, count and draw it (``_agent_page``). The count of each cell, which the page writes and does not
show, is made by the function *Apply global threshold* counts with. A plane or projection is the raw input, where the page counts
nothing, and neither does this.
"""

from __future__ import annotations

import base64
import io
import statistics
from pathlib import Path

from agent.protocol import Refused, SmfishImage, jsonable, need
from review.core.lazy import lazy
from review.data.dataset_dims import dataset_is_volume, measured_page
from review.data.image_repository import ImageRepository
from review.data.smfish_frames import spot_counts, spot_counts_3d
from review.domain.z_view import ZView, is_look_only
from util.timepoint import parse_hours
from widgets.rc_lock import rc_overrides

from . import tab_view
from ._agent_page import AskedPage
from .controller import z_field

_check_dpi = lazy("review.features.agent._draw_params", "check_dpi")

#: How many cells are listed with their counts. The summary beside them is of all.
MAX_CELLS = 300
#: The most voxels of a whole-volume field that are counted, so that a request ends in time.
MAX_VOXELS = 150_000_000
_ONE_PLANE = "This dataset's images are single planes, so there is no plane or projection to choose. Leave both out."
_NO_SPOTS = ("A plane or projection shows the raw image, and spots are counted only on the image the run filtered, so {} no use "
             "there. Leave plane and projection out to count spots.")
COUNTED = {
    False: "A cell's count is the number of its pixels above the threshold in that image, not a number of separate spots.",
    True: "voxels is a cell's voxels above the threshold over all its planes, a spot counted once on each plane it appears on; "
          "spots joins the voxels that touch and counts each spot once.",
}
EVERY_CELL = "Every cell of the label map is counted. Gates and quality filters leave none out, as on the page."


def smfish_image(ctx, params: SmfishImage) -> dict:
    """The picture *params* asks for and what it shows, or :class:`Refused`."""
    _check(params)
    page = AskedPage(ctx)
    page.choose_channel(params.channel)
    page.go_to(params.well, params.fov, params.timepoint_h)
    sm, own = page.state.smfish, page.runtime.smfish
    came_from = page.threshold_from()
    if params.threshold is not None:
        sm.threshold, came_from = f"{params.threshold:.12g}", "the request"
    sm.lut_min, sm.lut_max = ("" if v is None else f"{v:.12g}" for v in (params.window_low, params.window_high))
    sm.show_overlays = params.overlays
    looking = _choose_z(page, params)
    if not looking:
        page.refuse_another_channels_image()
        _refuse_before_reading(page)
    tab_view._smfish_load_selected_images(page)
    if own.current_log_img is None:
        raise Refused(page.painted())
    height, width = own.current_log_img.shape
    if params.crop is not None:
        _zoom(own.ax_img, params.crop, width, height)
    threshold = tab_view._smfish_get_threshold(page)
    figure = own.cdf_fig if params.show == "cdf" else own.fig_img
    values = own.current_log_img
    return jsonable({"png": _png(figure, params.dpi), "drawn": {
        "kind": "smFISH, this frame CDF" if params.show == "cdf" else "smFISH",
        "well": params.well, "fov": sm.fov, "timepoint": sm.timepoint, "timepoint_h": parse_hours(sm.timepoint), "channel": sm.channel,
        "image": "the raw input" if looking else "the run's image of the channel", "file": None if looking else _file(page),
        "in_words": page.said(), "size_px": [width, height],
        "window": {"low": _ends(params.window_low, values.min()), "high": _ends(params.window_high, values.max()),
                   "image_lowest": float(values.min()), "image_highest": float(values.max())},
        "threshold": None if looking else {"value": threshold, "from": came_from, "saved": page.saved_threshold()},
        "spots": None if looking else _spots(page, threshold),
        "title": own.ax_img.get_title(),
        "outlines_and_circles": params.overlays and params.show == "image",
        "fields_with_images": sm.fov_options, "timepoints_with_images": sm.tp_options,
    }})


def _check(params: SmfishImage) -> None:
    _check_dpi(params.dpi)
    if params.plane is not None and params.projection is not None:
        raise Refused("Ask for one plane or for a projection of the planes, not both.")
    if params.plane is not None or params.projection is not None:
        for name, given in (("threshold", params.threshold is not None), ("the CDF", params.show == "cdf"),
                            ("overlays", not params.overlays)):
            if given:
                raise Refused(_NO_SPOTS.format(f"{name} has"))
    if params.show == "cdf" and (params.crop is not None or params.window_low is not None or params.window_high is not None
                                 or not params.overlays):
        raise Refused("crop, window_low, window_high and overlays are the image's, and the CDF has none of them. Leave them out.")
    if params.window_low is not None and params.window_high is not None and params.window_low >= params.window_high:
        raise Refused(f"window_low must be below window_high, not {params.window_low:g} and {params.window_high:g}.")


def _ends(given: float | None, own) -> float:
    return float(own) if given is None else given


def _zoom(ax, crop: list[int], width: int, height: int) -> None:
    left, top, right, bottom = crop if len(crop) == 4 else (0, 0, 0, 0)
    if not (0 <= left < right <= width and 0 <= top < bottom <= height):
        raise Refused(f"crop must be [left, top, right, bottom] inside the image, which is {width} by {height} pixels, not {crop}.")
    ax.set_xlim(left - 0.5, right - 0.5)
    ax.set_ylim(bottom - 0.5, top - 0.5)


def _png(figure, dpi: int) -> str:
    out = io.BytesIO()
    with rc_overrides():        # a font setting another figure's save has changed would reach this one
        figure.savefig(out, format="png", dpi=dpi, bbox_inches="tight", facecolor=figure.get_facecolor())
    return base64.b64encode(out.getvalue()).decode("ascii")


# ── the stack ────────────────────────────────────────────────────────────────
def _choose_z(page: AskedPage, params: SmfishImage) -> bool:
    """Put the plane or projection asked for on the page's Z view, else *As measured*. Answers whether spots are off for it."""
    view = ZView.MEASURED
    sm = page.state.smfish
    if params.projection is not None or params.plane is not None:
        field = z_field(page, params.well, sm.channel.lower(), sm.timepoint, sm.fov)
        if not field.stacks:
            raise Refused(_ONE_PLANE)
        view = ZView(params.projection) if params.projection is not None else None
        if view is None and field.depth:
            numbers = list(field.numbers or range(1, field.depth + 1))
            need(params.plane, numbers, "plane")
            view = ZView("plane", measured_page(params.plane - 1, field.depth, field.numbers))
        view = view or ZView("plane", params.plane - 1)         # no input: the page says so in the image's place
    page.state.image_view.z_view = view
    return is_look_only(view)


def _file(page: AskedPage) -> str:
    """The image the page took: the filtered one, or the background-corrected one where a run saved no filtered image."""
    images, _masks = tab_view._smfish_scan_selected_zip(page)
    return Path(images[page.state.smfish.fov, page.state.smfish.timepoint].zip_member).name


def _refuse_before_reading(page: AskedPage) -> None:
    """What the page would stop at with an error, or take too long over."""
    images, masks = tab_view._smfish_scan_selected_zip(page)
    key = page.state.smfish.fov, page.state.smfish.timepoint
    if key not in images or key not in masks:
        return                                  # the page says so in the image's place
    ref = images[key]
    if not dataset_is_volume(page):
        image, labels = (ImageRepository.array(r, greyscale=True) for r in (ref, masks[key]))
        if image is not None and labels is not None and image.shape != labels.shape:
            raise Refused(f"The channel's image is {image.shape} pixels and the label map {labels.shape}, so no spot belongs to a cell.")
        return
    voxels = ImageRepository.voxel_count(ref)
    if voxels > MAX_VOXELS:
        raise Refused(f"This field holds {voxels:,} voxels, and counting whole cells in more than {MAX_VOXELS:,} takes longer than one "
                      "request can wait. The smFISH page counts them. plane and projection show the raw image here.")


# ── the counts ───────────────────────────────────────────────────────────────
def _spots(page: AskedPage, threshold: float) -> dict:
    own = page.runtime.smfish
    volume, frame = dataset_is_volume(page), own.current_volume
    plane = spot_counts(own.current_log_img, own.current_labels, threshold)
    out = {"on_the_image_shown": sum(plane.values()), "note": f"{COUNTED[volume]} {EVERY_CELL}"}
    if volume and frame.image is None:
        return {**out, "cells": None, "not_counted": f"Whole cells were not counted: {frame.problem}."}
    by_cell = {"spots": plane} if not volume else {
        "voxels": spot_counts(frame.image, frame.labels, threshold), "spots": spot_counts_3d(frame.image, frame.labels, threshold)}
    cells = sorted(next(iter(by_cell.values())))
    return {**out, "cells": len(cells),
            "per_cell": {name: {"total": sum(c.values()), "cells_with_none": sum(1 for n in c.values() if n == 0),
                                "median": statistics.median(c.values()) if c else None, "highest": max(c.values(), default=None)}
                         for name, c in by_cell.items()},
            "each_cell": [{"cell": cell, **{name: c[cell] for name, c in by_cell.items()}} for cell in cells[:MAX_CELLS]],
            **({"cells_not_listed": len(cells) - MAX_CELLS} if len(cells) > MAX_CELLS else {})}
