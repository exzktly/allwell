"""The Export movie dialog: format, frame rate, cell size and the time label.

Qt builder only. The controls are specs (``ui.controls``) bound to a
:class:`ui.dialog_store.DialogState`, so what the dialog returns is read from
that state (:meth:`MovieDialog.options`) rather than from the widgets. What the
choices do is ``movie_compute``'s and ``_movie``'s.
"""

from __future__ import annotations

from PySide6.QtWidgets import QDialog

from review.features.image_browser.image_table.movie_compute import (
    CELL_SIZE_PRESETS,
    DEFAULT_CELL_SIZE,
    DEFAULT_FPS,
    MAX_FPS,
    MIN_FPS,
    MOVIE_FORMATS,
    MovieOptions,
)
from ui import dialog_chrome, text_roles
from ui.controls import spec as k
from ui.controls.binding import Binder
from ui.controls.build import render_foot, render_form
from ui.controls.spec import ControlSpec, Option, Placement
from ui.dialog_store import DialogState
from widgets.form_grid import FormGrid

_BODY = Placement(k.DIALOG_BODY)
_FOOT = Placement(k.DIALOG_FOOT)

#: The tooltip on MP4 when no ffmpeg was found — the reason the entry is greyed.
NO_FFMPEG_TIP = ("MP4 needs ffmpeg, and none was found. Install it (for example "
                 "`brew install ffmpeg`, or `pip install imageio-ffmpeg` into "
                 "All-Well's environment) and reopen this dialog, or save a GIF.")

_SIZE_LABELS = {
    "draft": "Small (fastest)",
    "standard": "Standard",
    "high": "Large (slower)",
}


def _format_options(has_ffmpeg: bool) -> list[Option]:
    return [
        Option("mp4", MOVIE_FORMATS["mp4"], enabled=has_ffmpeg,
               tip="" if has_ffmpeg else NO_FFMPEG_TIP),
        Option("gif", MOVIE_FORMATS["gif"],
               tip="Plays anywhere, including slides and chat, but holds at most "
                   "256 colours a frame and makes much larger files."),
    ]


def movie_specs(has_ffmpeg: bool) -> list[ControlSpec]:
    """The dialog's body controls, in the order they are drawn."""
    return [
        ControlSpec(id="movie_format", kind=k.CHOICE, label="Format", place=_BODY,
                    bind="fmt", options=_format_options(has_ffmpeg)),
        ControlSpec(id="movie_fps", kind=k.NUMBER, label="Frames per second", place=_BODY,
                    bind="fps", minimum=MIN_FPS, maximum=MAX_FPS, step=1,
                    help="Each frame is one timepoint."),
        ControlSpec(id="movie_cell_size", kind=k.CHOICE, label="Cell size", place=_BODY,
                    bind="cell_size",
                    options=[Option(key, f"{_SIZE_LABELS[key]} — {px} px")
                             for key, px in CELL_SIZE_PRESETS.items()],
                    help="The longest side of each cell. A cell is never enlarged "
                         "beyond its own pixels."),
        ControlSpec(id="movie_show_time", kind=k.CHECKBOX, label="Write the timepoint above each frame",
                    place=_BODY, bind="show_time"),
    ]


class MovieDialog(QDialog):
    """Choose how the Image Table is written as a movie."""

    def __init__(self, parent=None, *, has_ffmpeg: bool, n_frames: int) -> None:
        super().__init__(parent)
        self.setWindowTitle("Export movie")
        self.setModal(True)
        self.state = DialogState({
            "fmt": "mp4" if has_ffmpeg else "gif",
            "fps": DEFAULT_FPS,
            "cell_size": DEFAULT_CELL_SIZE,
            "show_time": True,
        }).attach(self)
        self.binder = Binder(self.state)
        layout = dialog_chrome.frame(self, "Export movie")
        layout.addWidget(text_roles.help_text(
            f"Plays the grid as it stands over {n_frames} timepoints: every cell keeps "
            "its well, channel and field, its display settings, scale bar and label, "
            "and each frame redraws it at the next timepoint.", self))
        form = FormGrid(self)
        render_form(form, movie_specs(has_ffmpeg), self.binder)
        layout.addWidget(form)
        layout.addStretch(1)
        foot, _bound = render_foot(self, [
            ControlSpec(id="movie_export", kind=k.ACTION, label="Export…", place=_FOOT,
                        button=k.PRIMARY, on_press=lambda s: s.accept()),
            ControlSpec(id="movie_cancel", kind=k.ACTION, label="Cancel", place=_FOOT,
                        button=k.DEFAULT, on_press=lambda s: s.reject()),
        ], self.binder)
        layout.addWidget(foot)
        self.binder.refresh()
        dialog_chrome.fit_to_content(self)

    def options(self) -> MovieOptions:
        """What the dialog's fields hold now."""
        return MovieOptions(
            fmt=str(self.state.read("fmt") or "gif"),
            fps=int(self.state.read("fps") or DEFAULT_FPS),
            cell_size=str(self.state.read("cell_size") or DEFAULT_CELL_SIZE),
            show_time=bool(self.state.read("show_time")),
        )


def ask_movie_options(parent, *, has_ffmpeg: bool, n_frames: int) -> MovieOptions | None:
    """Show the dialog; the chosen options, or ``None`` when it was cancelled."""
    dialog = MovieDialog(parent, has_ffmpeg=has_ffmpeg, n_frames=n_frames)
    if dialog.exec() != QDialog.Accepted:
        return None
    return dialog.options()
