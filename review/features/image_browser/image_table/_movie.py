"""Image Table in Movie output: the layout played over time.

Every cell of the grid keeps its well, channel and field; each frame of the
movie redraws all of them at one timepoint, through the same per-cell renderer
the saved figure uses (``export.export_cell_rgb``), so a frame is the picture
Save figure would write at that timepoint — same LUT, colormap, binary /
boundary display, crop, scale bar, identity label and uncorrected mark.

The timepoints are the Image Table's timepoint list as the grid's own axes
would expand it (``grid_layout._axis_dim_values(ctx, "timepoint")``): every
timepoint, or only the ones ticked in the timepoint filter when any are.

What a frame is short of is drawn in the frame (a grey cell naming why) and
counted in the status line when the file is written. A movie on disk outlives
the status line, so a cell that had no image at some timepoint has to be visible
in the movie itself.

Runs on the GUI thread with a modal, cancellable progress dialog pumping the
event loop after each frame — the pattern every Image Table export uses, since
the per-cell work reads the app's state and the shared decode cache.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PySide6.QtWidgets import QFileDialog, QMessageBox

from core.safe import swallowed
from review.data.frame_load import missing_frame_note
from review.features.image_browser.image_table import movie_compute as M
from review.features.image_browser.image_table.controller import _prefetch_cell_arrays
from review.features.image_browser.image_table.export import export_cell_rgb
from review.features.image_browser.image_table.grid_layout import _axis_dim_values
from review.features.image_browser.image_table.image_compose import (
    OVERLAY_CHAN,
    _load_chrome_font,
    partial_scan_clause,
    reset_scan_misses,
    resolve_chrome_plan,
    scale_bar_refusal_clause,
)


@dataclass
class MovieReport:
    """What a movie export wrote, and what it was short of."""

    path: Path | None = None
    frames: int = 0
    panels: int = 0           # cells × frames
    missing: int = 0          # of those, drawn as a "(no image)" placeholder
    cancelled: bool = False

    def status(self, fps: int) -> str:
        """The status line for a finished export, every shortfall included."""
        if self.cancelled or self.path is None:
            return "Movie export cancelled — nothing was saved."
        msg = f"Movie saved → {self.path.name} ({self.frames} frames at {fps} fps)."
        if self.missing:
            msg += (f" {self.missing} of {self.panels} cell-frames had no image and "
                    "show a grey placeholder.")
        return msg


def frame_cells(cells, tp: str) -> list[list[dict]]:
    """The grid's cells, each moved to timepoint *tp* (copies; *cells* untouched)."""
    return [[dict(cell, tp=tp) for cell in row] for row in cells]


def movie_timepoints(ctx) -> list[str]:
    """The timepoints the movie plays, in the Image Table's own order."""
    return list(_axis_dim_values(ctx, "timepoint"))


def _render_grid(ctx, cache, cells, *, crop_tool, chrome_plan, overlay_chans):
    """Every cell of one frame → ``(grid of RGB-or-None, notes)``."""
    grid, notes = [], []
    for r, row in enumerate(cells):
        g_row, n_row = [], []
        for c, cell in enumerate(row):
            # ``rendered`` stays empty: the live grid's decoded arrays are the
            # Generate timepoint's, and reusing them would play that one frame
            # over and over under every other timepoint's label.
            _clean, _chrome, rgb = export_cell_rgb(
                ctx, cache, cell, r, c, crop_tool=crop_tool,
                chrome_plan=chrome_plan, overlay_chans=overlay_chans, rendered=None)
            g_row.append(rgb)
            chan = cell.get("chan", "")
            n_row.append("" if rgb is not None else
                         ("(no image)" if chan == OVERLAY_CHAN else missing_frame_note(ctx, chan)))
        grid.append(g_row)
        notes.append(n_row)
    return grid, notes


def _first_picture(grid) -> Any | None:
    for row in grid:
        for rgb in row:
            if rgb is not None:
                return rgb
    return None


def render_movie(ctx, path, opts: M.MovieOptions, *, ffmpeg: str | None = None,
                 progress=None, cancelled=None) -> MovieReport:
    """Write the Image Table's grid as a movie at *path*.

    ``progress(done, total)`` is called after each frame; ``cancelled()``, when
    it returns true, stops the export and removes the partial file. Raises
    ``ValueError`` with a sentence for the user when the grid cannot be played
    (see :func:`movie_compute.timepoint_axis_refusal`), and whatever the encoder
    raised when writing fails — the partial file is removed first.
    """
    cells = getattr(ctx.runtime.image_table, "cells", None) or []
    refusal = M.timepoint_axis_refusal(cells)
    if refusal:
        raise ValueError(refusal)
    tps = movie_timepoints(ctx)
    if len(tps) < 2:
        raise ValueError(movie_refusal(ctx) or "A movie needs at least two timepoints.")

    cache = ctx.state.image_table.image_cache
    if not isinstance(cache, dict):
        cache = {}
        ctx.state.image_table.image_cache = cache
    reset_scan_misses(ctx)
    crop_tool = getattr(ctx.runtime.image_table, "crop_tool", None)
    overlay_on = bool(getattr(ctx.state.image_table, "composite", False))
    overlay_chans = _axis_dim_values(ctx, "channel", collapse_overlay=False) if overlay_on else []
    chrome_plan = resolve_chrome_plan(ctx, frame_cells(cells, tps[0]))
    gap = max(0, int(getattr(ctx.state.image_table, "cell_gap", 2) or 0))

    writer = M.MovieWriter(path, opts.fmt, opts.clamped_fps, ffmpeg=ffmpeg)
    report = MovieReport()
    box = None
    fonts = None
    try:
        for i, tp in enumerate(tps):
            if cancelled is not None and cancelled():
                writer.abort()
                report.cancelled = True
                return report
            fcells = frame_cells(cells, tp)
            _prefetch_cell_arrays(ctx, fcells, cache)
            grid, notes = _render_grid(ctx, cache, fcells, crop_tool=crop_tool,
                                       chrome_plan=chrome_plan, overlay_chans=overlay_chans)
            if box is None:
                sample = _first_picture(grid)
                box = (M.box_for(sample, opts.cell_max_px) if sample is not None
                       else (opts.cell_max_px, opts.cell_max_px))
                note_px = max(10, box[1] // 14)
                frame_w = len(cells[0]) * box[0] if cells and cells[0] else box[0]
                head_px = max(14, min(48, frame_w // 30))
                fonts = (_load_chrome_font(note_px), _load_chrome_font(head_px), head_px)
            frame = M.tile_frame(grid, box[0], box[1], gap=gap, notes=notes, font=fonts[0])
            if opts.show_time:
                frame = M.add_time_header(frame, M.frame_label(tp), font_px=fonts[2], font=fonts[1])
            writer.add(frame)
            report.panels += sum(len(row) for row in grid)
            report.missing += sum(1 for row in grid for rgb in row if rgb is None)
            report.frames += 1
            if progress is not None:
                progress(i + 1, len(tps))
        report.path = writer.close()
    except Exception:
        writer.abort()
        raise
    return report


def _progress_dialog(ctx, total: int) -> Any | None:
    """A modal progress dialog with a Cancel button, or ``None`` if it can't be built."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication, QProgressDialog

    try:
        dlg = QProgressDialog("Rendering movie…", "Cancel", 0, total, ctx.window)
        dlg.setWindowTitle("Export movie")
        dlg.setWindowModality(Qt.WindowModal)
        dlg.setMinimumDuration(0)
        dlg.setAutoClose(False)
        dlg.setAutoReset(False)
        dlg.setValue(0)
        dlg.show()
        QApplication.processEvents()
        return dlg
    except Exception:
        swallowed("movie: progress dialog")  # never let the progress UI block the export
        return None


def movie_options(ctx) -> M.MovieOptions:
    """The movie settings the Output row holds (``ImageTableState.movie_*``)."""
    st = ctx.state.image_table
    return M.MovieOptions(
        fmt=str(getattr(st, "movie_fmt", "mp4") or "mp4"),
        fps=int(getattr(st, "movie_fps", M.DEFAULT_FPS) or M.DEFAULT_FPS),
        cell_size=str(getattr(st, "movie_cell_size", M.DEFAULT_CELL_SIZE) or M.DEFAULT_CELL_SIZE),
        show_time=bool(getattr(st, "movie_show_time", True)),
    )


def movie_refusal(ctx) -> str | None:
    """Why the current layout cannot be exported as a movie, or ``None``."""
    cells = getattr(ctx.runtime.image_table, "cells", None) or []
    refusal = M.timepoint_axis_refusal(cells)
    if refusal:
        return refusal
    n = len(movie_timepoints(ctx))
    if n < 2:
        return (f"A movie needs at least two timepoints, and the Timepoint filter leaves {n}. "
                "Open Timepoint on the shelf's Fixed panel and tick more.")
    return None


def image_table_export_movie(ctx, *, ffmpeg: str | None = None) -> None:
    """Generate in Movie output: ask where to save, then write the movie.

    The layout is the shelf's and the settings are the Output row's; nothing
    has to be drawn first, because every frame is rendered here from the cells.
    The caller flushes any debounced shelf edit before calling, as Generate does.
    """
    from PySide6.QtWidgets import QApplication

    refusal = movie_refusal(ctx)
    if refusal:
        QMessageBox.information(ctx.window, "Export movie", refusal)
        return
    opts = movie_options(ctx)
    if ffmpeg is None:
        ffmpeg = M.find_ffmpeg()
    if M.needs_ffmpeg(opts.fmt) and not ffmpeg:
        name = opts.fmt.upper()
        QMessageBox.information(ctx.window, "Export movie",
                                f"{name} needs ffmpeg, and none was found, so this movie is saved "
                                f"as a GIF. Install ffmpeg to save {name}.")
        opts.fmt = "gif"
    tps = movie_timepoints(ctx)

    data_dir = ctx.state.dataset.data_dir
    initial = str(Path(data_dir) / f"image_table.{opts.fmt}") if data_dir else f"image_table.{opts.fmt}"
    suffixes = M.FORMAT_SUFFIXES.get(opts.fmt, (opts.fmt,))
    out, _ = QFileDialog.getSaveFileName(
        ctx.window, "Export movie", initial,
        f"{M.MOVIE_FORMATS[opts.fmt]} ({' '.join(f'*.{s}' for s in suffixes)})")
    if not out:
        return
    if Path(out).suffix.lower().lstrip(".") not in suffixes:
        out = str(Path(out).with_suffix(f".{opts.fmt}"))

    dlg = _progress_dialog(ctx, len(tps))

    def _report(done: int, total: int) -> None:
        if dlg is None:
            return
        try:
            dlg.setLabelText(f"Rendering movie… frame {done} of {total}")
            dlg.setValue(done)
            QApplication.processEvents()
        except Exception:
            swallowed("movie: progress update")

    def _cancelled() -> bool:
        return bool(dlg is not None and dlg.wasCanceled())

    try:
        report = render_movie(ctx, out, opts, ffmpeg=ffmpeg, progress=_report,
                              cancelled=_cancelled)
    except Exception as exc:
        QMessageBox.critical(ctx.window, "Export movie failed", str(exc))
        return
    finally:
        if dlg is not None:
            try:
                dlg.close()
            except Exception:
                swallowed("movie: closing the progress dialog")
    msg = report.status(opts.clamped_fps)
    if report.path is not None:
        # The same two shortfall clauses Save figure states, in the same words:
        # frames a truncated scan never reached, and cells too small for a bar.
        msg += partial_scan_clause(ctx) + scale_bar_refusal_clause(ctx)
    ctx.notify.set_status(msg)
