"""``agent.image_movie``: the Image Table's movie, written to a new file.

The frames are the page's own (``_movie.render_movie``). One thing is added: the page leaves each image of a movie at its own
brightness until a grid has been drawn, and then takes that one timepoint's window, so a movie of an agent has its windows
settled over every frame before the first is drawn. The file is new, never one that is there, and appears whole.
"""

from __future__ import annotations

from dataclasses import replace
from importlib import import_module

from agent.protocol import ImageMovie, Refused
from review.core.lazy import lazy_names

from . import _image_page as ip
from ._new_file import destination, write_whole
from .describe import _gates, _notices, _quality_filters
from .image_grid import Missing, notes_of, open_page, scale_bar, what_is_shown

_find_ffmpeg, _needs_ffmpeg = lazy_names(f"{ip._PACKAGE}.movie_compute", "find_ffmpeg", "needs_ffmpeg")
_render, _options, _frame_cells, _times = lazy_names(
    f"{ip._PACKAGE}._movie", "render_movie", "movie_options", "frame_cells", "movie_timepoints")


def image_movie(ctx, params: ImageMovie) -> dict:
    """Write the movie *params* asks for and say what it shows, or :class:`Refused` with nothing written."""
    if params.max_px != type(params).max_px:
        raise Refused("A movie has no max_px. The setting image_table_movie_size says how large each image is.")
    if "timepoint" in params.rows + params.columns:
        raise Refused("A movie plays over time, so the timepoint cannot be on the rows or the columns.")
    page, names = open_page(ctx, params, over_time=True)
    compute = import_module(f"{ip._PACKAGE}.movie_compute")
    formats = {fmt: compute.FORMAT_SUFFIXES.get(fmt, (fmt,)) for fmt in compute.MOVIE_FORMATS}
    dest = destination(params.destination, [f".{s}" for held in formats.values() for s in held],
                       "The ending says which kind of movie it is.", "movie")
    if dest.exists():
        raise Refused(f"{dest} is already there, and a movie is never written over. Choose another name.")
    fmt = next(f for f, held in formats.items() if dest.suffix.lower().lstrip(".") in held)
    ffmpeg = _find_ffmpeg()
    if _needs_ffmpeg(fmt) and not ffmpeg:
        raise Refused(f"A {dest.suffix} movie needs ffmpeg, and none was found on this computer. A name that ends in .gif or .tif "
                      "needs none.")
    if len(names.timepoints) < 2:
        raise Refused("A movie needs at least two timepoints. image_grid shows one.")
    force = ip.InForce.put(ip.settings_of(page, movie=True), params.settings)
    order = list(_times(page))
    grids = [_frame_cells(page.cells, tp) for tp in order]
    missing = Missing(page, names)
    windows = ip.set_brightness(page, ip.read_images(page, grids, look=missing.look))
    images = sum(all(c.values()) for row in page.cells for c in row) * len(order)
    if len(missing.no_image) == images:
        raise Refused(f"None of these images is there. {missing.no_image[0]['why']}")
    options = replace(_options(page), fmt=fmt)

    def frame(done: int, total: int) -> None:
        page.need_time(f"Drawing a movie of {total} frames takes too long for one request: {done} were drawn", done == total)
    report = write_whole(dest, lambda part: _render(page, part, options, ffmpeg=ffmpeg, progress=frame))
    shown = what_is_shown(page, names)
    shown["in_every_cell"].pop("timepoint_h")
    return {
        "path": str(dest), "bytes": dest.stat().st_size, "frames": report.frames, "frames_per_second": options.clamped_fps,
        "timepoints_h": [names.hours[tp] for tp in order], **shown, "windows": windows, "scale_bar": scale_bar(page),
        "um_per_image_px": page.table.pixel_size_um or None, "largest_side_of_a_cell_px": options.cell_max_px,
        **missing.listed(), "gates": _gates(ctx), "quality_filters": _quality_filters(ctx),
        "settings_in_force": force.said(),
        "notes": [*names.chosen, *notes_of(page), *_notices(ctx.state.dataset)],
    }
