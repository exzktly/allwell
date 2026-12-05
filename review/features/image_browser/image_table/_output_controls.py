"""The Image Table's Output row: what Generate makes of the layout, as specs.

The builder shelf says *what* the table is of; this row says what to make of it:

* **Table** — Generate draws the layout as the grid below (the default).
* **Movie** — Generate becomes **Export movie…** and plays the same layout over
  the timepoints into an MP4 or a GIF (``_movie``). Four settings appear beside
  the switch only then: frames per second, format, cell size and whether the
  timepoint is written above each frame.

Each control is a :class:`ui.controls.spec.ControlSpec` bound by one
:class:`ui.controls.binding.Binder` to fields of ``ImageTableState``
(``output`` and ``movie_*``), so the row shows what is saved and a restored view
state shows on it. :class:`OutputStore` is the one place those paths are read
and written; a change of Output also relabels Generate and redraws the shelf,
whose Fixed Timepoint reads "plays over time" in Movie mode.
"""

from __future__ import annotations

from typing import Any, Callable

from PySide6.QtWidgets import QWidget

from review.features.image_browser.image_table import movie_compute as M
from ui.controls import spec as k
from ui.controls.binding import Binder
from ui.controls.build import render_form
from ui.controls.spec import ControlSpec, Option
from widgets.form_grid import FormGrid

#: The fields of ``ImageTableState`` the row binds, and how each is read back.
OUTPUT_KEYS: dict[str, Callable[[Any], Any]] = {
    "output": lambda v: "movie" if v == "movie" else "table",
    "movie_fps": lambda v: max(M.MIN_FPS, min(M.MAX_FPS, int(round(float(v))))),
    "movie_fmt": lambda v: str(v) if str(v) in M.MOVIE_FORMATS else "gif",
    "movie_cell_size": lambda v: str(v) if str(v) in M.CELL_SIZE_PRESETS else M.DEFAULT_CELL_SIZE,
    "movie_show_time": bool,
}

#: The tooltip on MP4 and AVI when no ffmpeg was found — the reason the entries
#: are greyed.
NO_FFMPEG_TIP = ("{fmt} needs ffmpeg, and none was found. Install it (for example "
                 "`brew install ffmpeg`, or `pip install imageio-ffmpeg` into "
                 "All-Well's environment) and restart All-Well, or save a GIF.")

#: What each ffmpeg format is for, shown as its tooltip when ffmpeg is present.
_FFMPEG_TIPS = {
    "mp4": "Small files that play in QuickTime, PowerPoint, Keynote and browsers.",
    "avi": "Motion JPEG in an AVI, which Fiji / ImageJ opens and Windows players play. "
           "QuickTime and Keynote on a Mac open no AVI — use MP4 there. "
           "Files are several times larger than MP4.",
}

_SIZE_LABELS = {"draft": "Small", "standard": "Standard", "high": "Large"}

#: The label Generate carries in each mode.
GENERATE_LABEL = {"table": "Generate", "movie": "Export movie…"}


def is_movie(ctx) -> bool:
    """Whether Generate makes a movie rather than drawing the table."""
    return getattr(ctx.state.image_table, "output", "table") == "movie"


class OutputStore:
    """``image_table.<field>`` for the Output row's fields of ``ImageTableState``.

    A write normalises the value (``OUTPUT_KEYS``) and, when it changed Output,
    calls *on_output* — which relabels Generate and redraws the shelf.
    """

    def __init__(self, ctx, on_output: Callable[[], None] | None = None) -> None:
        self.ctx = ctx
        self.on_output = on_output

    @staticmethod
    def _key(path: str) -> str:
        key = path.split(".", 1)[1] if path.startswith("image_table.") else ""
        if key not in OUTPUT_KEYS:
            raise KeyError(path)
        return key

    def read(self, path: str) -> Any | None:
        key = self._key(path)
        return OUTPUT_KEYS[key](getattr(self.ctx.state.image_table, key))

    def write(self, path: str, value) -> None:
        key = self._key(path)
        before = getattr(self.ctx.state.image_table, key, None)
        setattr(self.ctx.state.image_table, key, OUTPUT_KEYS[key](value))
        if key == "output" and before != self.ctx.state.image_table.output and self.on_output is not None:
            self.on_output()


def _movie_only(store) -> bool:
    return store.read("image_table.output") == "movie"


def output_specs(has_ffmpeg: bool) -> list[ControlSpec]:
    """The row's controls, in the order they are drawn."""
    place = k.appearance("Output")
    return [
        ControlSpec(id="image_table_output", registry="_image_table_output", kind=k.SEGMENTED, label="Output", place=place,
                    bind="image_table.output",
                    options=[Option("table", "Table"), Option("movie", "Movie")],
                    tooltip="Table draws the layout below. Movie plays the same layout over the "
                         "timepoints and saves it as a video file."),
        ControlSpec(id="image_table_movie_fps", registry="_image_table_movie_fps", kind=k.NUMBER, label="Frames per second", place=place,
                    bind="image_table.movie_fps", minimum=M.MIN_FPS, maximum=M.MAX_FPS, step=1,
                    visible=_movie_only,
                    tooltip="Each frame is one timepoint, so 4 fps plays four timepoints a second."),
        ControlSpec(id="image_table_movie_fmt", registry="_image_table_movie_fmt", kind=k.CHOICE, label="Format", place=place,
                    bind="image_table.movie_fmt", visible=_movie_only,
                    options=[
                        *(Option(fmt, M.MOVIE_FORMATS[fmt], enabled=has_ffmpeg,
                                 tip=_FFMPEG_TIPS[fmt] if has_ffmpeg
                                 else NO_FFMPEG_TIP.format(fmt=fmt.upper()))
                          for fmt in ("mp4", "avi")),
                        Option("gif", M.MOVIE_FORMATS["gif"],
                               tip="Plays anywhere, including slides and chat, but holds at most "
                                   "256 colours a frame and makes much larger files."),
                        Option("tif", M.MOVIE_FORMATS["tif"],
                               tip="Every frame as an uncompressed RGB image in one TIFF, on "
                                   "ImageJ's time axis at the chosen frame rate: Fiji opens it "
                                   "as a time series, lossless. The frames are the rendered "
                                   "picture, not the raw measurements, and the files are large."),
                    ]),
        ControlSpec(id="image_table_movie_size", registry="_image_table_movie_size", kind=k.CHOICE, label="Cell size", place=place,
                    bind="image_table.movie_cell_size", visible=_movie_only,
                    options=[Option(key, f"{_SIZE_LABELS[key]} — {px} px")
                             for key, px in M.CELL_SIZE_PRESETS.items()],
                    tooltip="The longest side of each cell in the movie. A cell is never enlarged "
                         "beyond its own pixels."),
        ControlSpec(id="image_table_movie_time", registry="_image_table_movie_time", kind=k.CHECKBOX,
                    label="Write the timepoint above each frame", place=place,
                    bind="image_table.movie_show_time", visible=_movie_only),
    ]


def build_output_row(ctx, parent: QWidget, *, on_output: Callable[[], None] | None = None,
                     has_ffmpeg: bool | None = None) -> QWidget:
    """Build the Output row and bind it; registered as ``_image_table_output_binder``.

    *has_ffmpeg* defaults to :func:`movie_compute.find_ffmpeg` at build time. A
    saved MP4 or AVI choice on a machine without ffmpeg is moved to GIF here, so the row
    never shows a format that cannot be written.
    """
    if has_ffmpeg is None:
        has_ffmpeg = bool(M.find_ffmpeg())
    if not has_ffmpeg and M.needs_ffmpeg(ctx.state.image_table.movie_fmt):
        ctx.state.image_table.movie_fmt = "gif"
    binder = ctx.widgets.register("_image_table_output_binder",
                                  Binder(OutputStore(ctx, on_output)))
    form = FormGrid(parent)
    render_form(form, output_specs(has_ffmpeg), binder, registry=ctx.widgets)
    binder.refresh()
    return form
