"""Image Table movie export — the Qt-free half: frames, labels and encoders.

A movie of the Image Table is the grid as it stands, played over time: every
cell keeps its well, channel and field, and each frame redraws all of them at
one timepoint. ``_movie.py`` decides what goes in each frame (it needs the app's
state to render a cell); this module turns already-rendered cell pictures into
frames and frames into a file:

* :func:`timepoint_axis_refusal` — a grid that already lays timepoints out
  across a row or column has nothing to animate, and says so;
* :func:`fit_to_box` / :func:`tile_frame` — every cell scaled into one box size
  and laid out on the grid's rows and columns, with a named placeholder where a
  cell has no image at that timepoint, so a missing frame is visible in the
  movie rather than being a black square nobody can tell from a dark field;
* :func:`add_time_header` — the timepoint written in a strip above the grid,
  never over the pixels;
* :class:`MovieWriter` — MP4 (H.264) or AVI (Motion JPEG), both through an
  ``ffmpeg`` executable, an animated GIF (Pillow), or an ImageJ TIFF stack
  (tifffile); the last two need nothing outside the app.

Scaling is area-averaging (Pillow's ``BOX`` filter) for the same reason
``export._area_pool_rgb`` uses it: it is what the live thumbnail's smooth scale
does, so a frame reads at the grid's brightness. Peak-preserving reduction would
dilate sparse fluorescence.

No Qt, no app state: numpy, Pillow, tifffile and the standard library only.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from core.safe import swallow, swallowed
from review.data.metric_labels import timepoint_title

#: The container formats offered, keyed by file suffix.
MOVIE_FORMATS: dict[str, str] = {
    "mp4": "MP4 video (H.264)",
    "avi": "AVI video (Motion JPEG)",
    "gif": "Animated GIF",
    "tif": "TIFF stack (ImageJ)",
}

#: Every file suffix a format accepts in the save dialog, the key first. A name
#: the user ends in another of them (``.tiff``) is kept rather than renamed.
FORMAT_SUFFIXES: dict[str, tuple[str, ...]] = {
    "tif": ("tif", "tiff"),
}

#: The formats encoded by streaming frames into ``ffmpeg``, each with the
#: codec arguments that follow its raw-video input. AVI carries Motion JPEG
#: rather than H.264 because that is the codec Fiji / ImageJ's AVI reader opens
#: (it reads no H.264), which is the reason to choose AVI over MP4 at all;
#: ``-q:v 2`` is near the top of ffmpeg's JPEG quality scale (2–31, lower is
#: better). Apple's players open no AVI whatever its codec, so MP4 stays the
#: format for QuickTime and slides.
FFMPEG_CODEC_ARGS: dict[str, list[str]] = {
    "mp4": ["-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
            "-pix_fmt", "yuv420p", "-movflags", "+faststart"],
    "avi": ["-c:v", "mjpeg", "-q:v", "2", "-pix_fmt", "yuvj420p"],
}


def needs_ffmpeg(fmt: str) -> bool:
    """Whether *fmt* can only be written through an ``ffmpeg`` executable."""
    return str(fmt).lower() in FFMPEG_CODEC_ARGS

#: Frames per second offered by default, and the bounds of the control.
DEFAULT_FPS = 4
MIN_FPS = 1
MAX_FPS = 30

#: Longest side of one cell in the movie, in pixels — the same three steps as
#: Save to Saved Plots' quality presets, so the two exports speak one language.
CELL_SIZE_PRESETS: dict[str, int] = {
    "draft": 280,
    "standard": 480,
    "high": 800,
}
DEFAULT_CELL_SIZE = "standard"

#: The placeholder drawn where a cell has no image at a frame's timepoint.
MISSING_RGB = (48, 48, 48)
MISSING_TEXT_RGB = (200, 200, 200)
#: Movie background, between cells and behind the time header.
BACKGROUND_RGB = (0, 0, 0)
HEADER_TEXT_RGB = (255, 255, 255)

#: Where a bundled or packaged ffmpeg usually lives when it is not on PATH. A
#: macOS app launched from the Finder inherits only /usr/bin:/bin:/usr/sbin:/sbin,
#: so a Homebrew ffmpeg the user can run in a terminal is invisible to ``which``.
_FFMPEG_FALLBACK_PATHS = (
    "/opt/homebrew/bin/ffmpeg",
    "/usr/local/bin/ffmpeg",
    "/usr/bin/ffmpeg",
)


def find_ffmpeg() -> str | None:
    """The path of an ``ffmpeg`` executable, or ``None`` when there is none.

    Tried in order: the binary the optional ``imageio-ffmpeg`` package ships,
    ``ffmpeg`` on PATH, then the usual Homebrew / system locations (see
    :data:`_FFMPEG_FALLBACK_PATHS`). MP4 export needs one; GIF does not.
    """
    try:
        import imageio_ffmpeg  # type: ignore[import-not-found]
        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and Path(exe).is_file():
            return str(exe)
    except Exception:  # noqa: BLE001 — optional package, any failure means "not this route"
        swallowed("movie: imageio-ffmpeg not usable")
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    for candidate in _FFMPEG_FALLBACK_PATHS:
        if Path(candidate).is_file() and os.access(candidate, os.X_OK):
            return candidate
    return None


def timepoint_axis_refusal(cells) -> str | None:
    """Why this layout cannot be played as a movie, or ``None`` when it can.

    The movie animates the timepoint, so every cell must be showing the same one
    — Timepoint must sit in the shelf's Fixed panel, not on Rows or Columns. A
    layout whose cells already show different timepoints would have each of them
    overwritten by the frame's timepoint, turning a time-course layout into
    several copies of the same picture, so it is refused instead.
    """
    tps = {str(cell.get("tp") or "") for row in (cells or []) for cell in row}
    tps.discard("")
    if len(tps) > 1:
        return ("Timepoint is on Rows or Columns. A movie plays the timepoints one per "
                "frame, so drag Timepoint back to Fixed (or press its × on the shelf).")
    if not any(cell.get("well") for row in (cells or []) for cell in row):
        return ("The layout is empty. Put a root (Well, FOV) and its channels on Rows "
                "or Columns, and pick wells on the plate.")
    return None


def frame_label(tp: str) -> str:
    """The text written above a frame: the timepoint token as the dataset names it.

    The token is written as it is (``"t = 24h"``, ``"t = T03"``) rather than
    re-derived through ``parse_timepoint_hours``: that parser reads a trailing
    number out of an opaque label (``"treated_arm_2"`` becomes 2 h), and a movie
    stamped "2 h" over a frame the dataset calls ``treated_arm_2`` would be a
    number nobody measured. A bare number, which the app reads as hours
    everywhere, gets its unit.
    """
    token = str(tp).strip()
    try:
        float(token)
    except ValueError:
        return f"t = {token}"
    # The one spelling of the hours clause (tests/test_one_spelling_for_the_plot_title_words.py).
    return timepoint_title([token], token)


def box_for(rgb, max_side: int) -> tuple[int, int]:
    """The ``(width, height)`` every cell is fitted into, from one sample cell.

    The box keeps the sample's aspect ratio and has its longest side at
    *max_side*, or at the sample's own size when that is smaller — a movie never
    enlarges a cell beyond its pixels.
    """
    import numpy as np

    a = np.asarray(rgb)
    h, w = int(a.shape[0]), int(a.shape[1])
    longest = max(h, w, 1)
    scale = min(1.0, float(max_side) / float(longest))
    return max(1, round(w * scale)), max(1, round(h * scale))


def fit_to_box(rgb, box_w: int, box_h: int):
    """Scale *rgb* to fit inside ``box_w × box_h`` and centre it on black.

    Only ever shrinks (area-averaged); a smaller cell is centred at its own
    size. Returns an ``(box_h, box_w, 3)`` uint8 array.
    """
    import numpy as np
    from PIL import Image

    a = np.asarray(rgb)
    if a.ndim == 2:
        a = np.stack([a, a, a], axis=-1)
    a = a[..., :3]
    if a.dtype != np.uint8:
        a = np.clip(a, 0, 255).astype(np.uint8)
    h, w = a.shape[:2]
    scale = min(1.0, box_w / float(w), box_h / float(h))
    if scale < 1.0:
        nw, nh = max(1, round(w * scale)), max(1, round(h * scale))
        a = np.asarray(Image.fromarray(a).resize((nw, nh), Image.BOX))
        h, w = a.shape[:2]
    out = np.zeros((box_h, box_w, 3), dtype=np.uint8)
    out[...] = BACKGROUND_RGB
    y0, x0 = (box_h - h) // 2, (box_w - w) // 2
    out[y0:y0 + h, x0:x0 + w] = a
    return out


def _draw_centered_text(img, box, text: str, fill, font) -> None:
    """Write *text* centred in *box* (x0, y0, x1, y1) on a PIL image."""
    from PIL import ImageDraw

    draw = ImageDraw.Draw(img)
    l, t, r, b = 0, 0, 0, 0
    with swallow("movie: text extent unavailable, placing at the corner"):
        l, t, r, b = draw.textbbox((0, 0), text, font=font)
    x = box[0] + (box[2] - box[0] - (r - l)) // 2 - l
    y = box[1] + (box[3] - box[1] - (b - t)) // 2 - t
    draw.text((x, y), text, fill=fill, font=font)


def placeholder(box_w: int, box_h: int, note: str, font=None):
    """A grey cell naming why it holds no picture — never a plain black square."""
    import numpy as np
    from PIL import Image

    img = Image.new("RGB", (box_w, box_h), MISSING_RGB)
    if note:
        _draw_centered_text(img, (0, 0, box_w, box_h), note, MISSING_TEXT_RGB, font)
    return np.asarray(img)


def tile_frame(grid, box_w: int, box_h: int, *, gap: int, notes=None, font=None):
    """Lay a grid of cell pictures out as one frame.

    *grid* is a list of rows, each a list of RGB arrays or ``None``. Every
    picture is fitted into ``box_w × box_h`` (:func:`fit_to_box`); a ``None``
    becomes a :func:`placeholder` carrying ``notes[r][c]`` (default
    ``"(no image)"``). Cells are separated by *gap* pixels of background. A
    shorter row is padded with background on the right, as the live grid does.
    """
    import numpy as np

    rows = len(grid)
    cols = max((len(row) for row in grid), default=0)
    gap = max(0, int(gap))
    H = rows * box_h + max(0, rows - 1) * gap
    W = cols * box_w + max(0, cols - 1) * gap
    frame = np.zeros((max(H, 1), max(W, 1), 3), dtype=np.uint8)
    frame[...] = BACKGROUND_RGB
    for r, row in enumerate(grid):
        for c, rgb in enumerate(row):
            if rgb is None:
                note = "(no image)"
                if notes is not None and r < len(notes) and c < len(notes[r]):
                    note = notes[r][c] or note
                tile = placeholder(box_w, box_h, note, font)
            else:
                tile = fit_to_box(rgb, box_w, box_h)
            y0, x0 = r * (box_h + gap), c * (box_w + gap)
            frame[y0:y0 + box_h, x0:x0 + box_w] = tile
    return frame


def header_height(font_px: int) -> int:
    """The height of the strip :func:`add_time_header` adds above the grid."""
    return max(1, round(font_px * 1.8))


def add_time_header(frame, text: str, *, font_px: int, font=None):
    """Prepend a strip holding *text* above *frame* (white on the background).

    Written outside the grid rather than burned into a cell, so the label never
    covers image data and every frame keeps the same height.
    """
    import numpy as np
    from PIL import Image

    h = header_height(font_px)
    strip = Image.new("RGB", (frame.shape[1], h), BACKGROUND_RGB)
    _draw_centered_text(strip, (0, 0, frame.shape[1], h), text, HEADER_TEXT_RGB, font)
    return np.concatenate([np.asarray(strip), frame], axis=0)


def even_dims(frame):
    """Pad *frame* with background to an even width and height.

    H.264 in the ``yuv420p`` pixel format every player understands halves the
    colour resolution in both directions, so ffmpeg refuses an odd dimension.
    The GIF writer pads too, so the two formats produce the same picture.
    """
    import numpy as np

    h, w = frame.shape[:2]
    ph, pw = h % 2, w % 2
    if not (ph or pw):
        return frame
    out = np.zeros((h + ph, w + pw, 3), dtype=np.uint8)
    out[...] = BACKGROUND_RGB
    out[:h, :w] = frame
    return out


@dataclass
class MovieOptions:
    """The movie's settings, as the Image Table's Output row holds them."""

    fmt: str = "mp4"
    fps: int = DEFAULT_FPS
    cell_size: str = DEFAULT_CELL_SIZE
    show_time: bool = True

    @property
    def cell_max_px(self) -> int:
        return CELL_SIZE_PRESETS.get(self.cell_size, CELL_SIZE_PRESETS[DEFAULT_CELL_SIZE])

    @property
    def clamped_fps(self) -> int:
        return max(MIN_FPS, min(MAX_FPS, int(self.fps)))


class MovieWriter:
    """Write frames, one call at a time, to an MP4, an AVI, a GIF or a TIFF stack.

    MP4 and AVI frames are streamed straight into an ``ffmpeg`` process, so a long
    movie never sits in memory. A GIF has to be written in one call, so its
    frames are held — quantised to one byte a pixel — until :meth:`close`.

    A TIFF stack is written in one call too, because an ImageJ stack's header
    states how many frames it holds, and frames appended one write at a time
    are read by ImageJ as *channels*. So its frames are spooled, uncompressed
    and lossless, to an anonymous temporary file and read back one at a time by
    :meth:`close` — the movie never sits in memory, and nothing is left on disk
    if the process dies. The stack is RGB with the frames on ImageJ's time
    axis (``TYXS``) and ``fps`` set to the chosen rate, so Fiji opens it as a
    time series that plays at that speed. No frame interval is written: the
    rate is a playback speed, and stating it as ``finterval`` would claim that
    many seconds between timepoints the dataset names in hours.

    Frames for ffmpeg are padded to even dimensions (:func:`even_dims`); GIF and
    TIFF frames are written at their own size.

    Every frame must have the size of the first one. :meth:`abort` stops the
    encoder and removes the partial file, which is what a cancelled export does:
    a half-written movie on disk would read as a finished one.
    """

    def __init__(self, path, fmt: str, fps: int, *, ffmpeg: str | None = None):
        self.path = Path(path)
        self.fmt = fmt.lower()
        if self.fmt not in MOVIE_FORMATS:
            raise ValueError(f"unknown movie format {fmt!r}")
        self.fps = max(MIN_FPS, min(MAX_FPS, int(fps)))
        self._ffmpeg = ffmpeg
        self._proc: subprocess.Popen | None = None
        self._gif_frames: list[Any] = []
        self._spool: Any = None
        self._size: tuple[int, int] | None = None
        self.frames_written = 0
        if needs_ffmpeg(self.fmt) and not ffmpeg:
            raise RuntimeError(f"{self.fmt.upper()} needs ffmpeg, and none was found.")

    def _start_ffmpeg(self, w: int, h: int) -> None:
        cmd = [
            str(self._ffmpeg), "-y", "-loglevel", "error",
            "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}",
            "-r", str(self.fps), "-i", "-",
            "-an", *FFMPEG_CODEC_ARGS[self.fmt],
            str(self.path),
        ]
        self._proc = subprocess.Popen(
            cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE)

    def add(self, frame) -> None:
        """Append one ``(H, W, 3)`` uint8 frame."""
        import numpy as np
        from PIL import Image

        f = np.ascontiguousarray(np.asarray(frame, dtype=np.uint8)[..., :3])
        if needs_ffmpeg(self.fmt):
            f = even_dims(f)
        size = (f.shape[1], f.shape[0])
        if self._size is None:
            self._size = size
            if needs_ffmpeg(self.fmt):
                self._start_ffmpeg(*size)
        elif size != self._size:
            raise ValueError(f"frame size {size} differs from the first frame's {self._size}")
        if needs_ffmpeg(self.fmt):
            assert self._proc is not None and self._proc.stdin is not None
            try:
                self._proc.stdin.write(f.tobytes())
            except BrokenPipeError as exc:
                raise RuntimeError(self._ffmpeg_error() or "ffmpeg stopped early") from exc
        elif self.fmt == "tif":
            if self._spool is None:
                import tempfile

                self._spool = tempfile.TemporaryFile(prefix="allwell-movie-")
            self._spool.write(f.tobytes())
        else:
            self._gif_frames.append(
                Image.fromarray(f).quantize(colors=256, method=Image.Quantize.MEDIANCUT))
        self.frames_written += 1

    def _ffmpeg_error(self) -> str:
        if self._proc is None or self._proc.stderr is None:
            return ""
        with swallow("movie: reading ffmpeg's error output"):
            return self._proc.stderr.read().decode("utf-8", "replace").strip()
        return ""

    def close(self) -> Path:
        """Finish the file and return its path. Raises when nothing was written."""
        if self.frames_written == 0:
            self.abort()
            raise RuntimeError("no frames were written")
        if needs_ffmpeg(self.fmt):
            assert self._proc is not None and self._proc.stdin is not None
            self._proc.stdin.close()
            rc = self._proc.wait()
            if rc != 0:
                err = self._ffmpeg_error()
                self._remove_partial()
                raise RuntimeError(f"ffmpeg failed ({rc}): {err}")
        elif self.fmt == "tif":
            try:
                self._write_tiff()
            except Exception:
                self.abort()
                raise
            self._close_spool()
        else:
            first, rest = self._gif_frames[0], self._gif_frames[1:]
            first.save(self.path, save_all=True, append_images=rest,
                       duration=round(1000 / self.fps), loop=0, optimize=False)
            self._gif_frames = []
        return self.path

    def abort(self) -> None:
        """Stop without finishing, and delete whatever was written."""
        if self._proc is not None:
            with swallow("movie: closing ffmpeg's input on abort"):
                if self._proc.stdin is not None:
                    self._proc.stdin.close()
            self._proc.kill()
            self._proc.wait()
        self._gif_frames = []
        self._close_spool()
        self._remove_partial()

    def _write_tiff(self) -> None:
        import numpy as np
        import tifffile

        assert self._spool is not None and self._size is not None
        w, h = self._size
        n = self.frames_written
        self._spool.seek(0)
        spool = self._spool

        def frames():
            for _ in range(n):
                yield np.frombuffer(spool.read(w * h * 3), np.uint8).reshape(h, w, 3)

        with tifffile.TiffWriter(self.path, imagej=True) as tw:
            tw.write(frames(), shape=(n, h, w, 3), dtype=np.uint8, photometric="rgb",
                     metadata={"axes": "TYXS", "fps": float(self.fps)})

    def _close_spool(self) -> None:
        if self._spool is not None:
            with swallow("movie: closing the TIFF frame spool"):
                self._spool.close()
            self._spool = None

    def _remove_partial(self) -> None:
        try:
            self.path.unlink()
        except FileNotFoundError:
            pass
