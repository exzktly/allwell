"""Lay one saved plot out on the PDF report's pages: its title, its picture as large as it can be read, its caption.

A picture is placed at the scale that fits its width, and shrunk to fit a page's height only down to :data:`MIN_TEXT_PT`:

* one page, portrait or landscape, when the smallest text in the figure stays readable there;
* else the figure continues over several pages, cut only where the picture is empty from edge to edge, so no text and no
  plot is sliced. The cuts are those that leave the pages fullest (:func:`_cuts`): between two sections where they can be,
  between two rows of panels inside one section's frame where the page would else be half empty or the section is taller
  than a page, and never just below a heading. The figure is printed up to a fifth smaller than its width allows where its
  sections then fall better on the pages;
* a figure too wide for its text to be readable on either page, or too tall with nowhere to cut, is shown as large as it
  can be and the page says how small its text is.

The caption and the titles are wrapped to the width they have, by measurement. A plot whose picture is missing, cannot
be read or is blank gets its page too, with the reason in the picture's place.

No Qt and no app: a record, a path and a ``PdfPages``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from functools import lru_cache
from pathlib import Path

import numpy as np

from core.safe import swallow
from ui import theme
from widgets.rc_lock import rc_overrides

#: The smallest a figure's own text may be on the page, in points. Below it the page says what it is.
MIN_TEXT_PT = 5.0

_LETTER = (612.0, 792.0)                  # portrait, in points
_MARGIN = 43.2
_LEADING = 1.35
#: The most a small picture is enlarged: past this its text outgrows the page's own.
_MAX_SCALE = 1.5
#: How much larger a figure must come out sideways, up to its own size, before the page is turned.
_TURN_GAIN = 1.15
#: A cut needs this much empty height.
_MIN_GAP_PT = 4.0
#: How far under the scale its width allows a continued figure may go, and the step it is tried in.
_MOST_SHRUNK, _SCALE_STEP = 0.8, 0.01
#: What a way to continue a figure costs, against a page left wholly empty as 1: a page, a cut inside a section's frame,
#: and a cut in a gap the nearer it is to having no height. A page costs the square of the share it leaves empty besides, so two nearly full pages
#: come before a full one and a half empty one, and a scale costs the share it is smaller by.
_PAGE_COST, _INSIDE_COST, _NARROW_COST = 0.25, 0.4, 0.2
#: How far a section's tint may stand from the page's colour, of 255: more is a picture or a bar, not a ground.
_TINT = 30
#: A heading in a picture: at least this far below what it does not belong to, and lower than this share of a page. A gap
#: narrower than that is inside something, such as between an axis and its label or between two notes.
_HEADING_GAP_PT, _HEADING_SHARE = 10.0, 1 / 8
_MAX_TITLE_LINES = 5
_CAPTION_GAP = 12.0


@dataclass(frozen=True)
class Picture:
    """A plot's saved picture and how it reads: its size and its smallest text, in points as it was drawn."""

    pixels: np.ndarray
    width: float
    height: float
    text_pt: float
    text_known: bool                      # read from the vector twin rather than taken as the app's smallest


@dataclass(frozen=True)
class Layout:
    """Where a picture goes: the pages' orientation, its scale, and the pixel rows each page shows."""

    landscape: bool
    scale: float
    rows: tuple[tuple[int, int], ...]


@dataclass(frozen=True)
class ReportedPlot:
    """What the report says of one plot. *pages* are the PDF's own page numbers; *reason* is why it has no picture."""

    id: str
    title: str
    tab: str
    caption: str
    pages: tuple[int, ...] = ()
    reason: str = ""
    #: The figure's smallest text as printed, in points; ``None`` with no picture, or when the save kept no record of it.
    smallest_text_pt: float | None = None


# ── reading a saved picture ──────────────────────────────────────────────────

_FONT = re.compile(r"font(?:-size)?:[^;\"]*?([0-9.]+)px")


def _smallest_text(svg: Path | None) -> float | None:
    """The smallest text the vector twin holds, in points (Matplotlib writes a point as one unit)."""
    if svg is None or not Path(svg).is_file():
        return None
    with swallow("saved_plots: read a figure's text sizes"):
        sizes = [float(m) for m in _FONT.findall(Path(svg).read_text(encoding="utf-8", errors="replace"))]
        return min((s for s in sizes if s > 0), default=None)
    return None


def is_blank(pixels: np.ndarray) -> bool:
    """Whether the picture is one flat colour: a capture of a figure nothing was drawn in."""
    return bool(np.all(np.ptp(pixels.reshape(-1, pixels.shape[-1]), axis=0) <= 2))


def _pixels(source) -> tuple[np.ndarray, float]:
    """A PNG's pixels over white, and its dots per inch (300, the app's capture, when it does not say)."""
    from PIL import Image
    from PIL.PngImagePlugin import PngImageFile

    # The PNG class rather than ``Image.open``, whose size limit refuses a large figure (as Matplotlib's reader does).
    with PngImageFile(source) as image:
        dpi = float((image.info.get("dpi") or (300, 300))[0]) or 300.0
        rgba = image.convert("RGBA")
    flat = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
    flat.alpha_composite(rgba)
    return np.asarray(flat.convert("RGB")), dpi


def unreadable(png: bytes) -> str:
    """Why *png* is no picture to show, or ``""``: the check a redraw makes before it is listed as drawn."""
    import io

    try:
        pixels, _dpi = _pixels(io.BytesIO(png))
    except (OSError, SyntaxError, ValueError) as exc:
        return f"its picture could not be read ({exc})"
    return "its picture is blank: nothing was drawn in it" if is_blank(pixels) else ""


def read_picture(path: Path | None, svg: Path | None) -> tuple[Picture | None, str]:
    """The picture at *path*, or ``None`` and why there is none to show."""
    if path is None or not Path(path).is_file():
        return None, f"its picture is missing ({Path(path).name})" if path else "no picture of it was saved"
    try:
        pixels, dpi = _pixels(path)
    except (OSError, SyntaxError, ValueError) as exc:
        return None, f"its picture could not be read ({exc})"
    if is_blank(pixels):
        return None, "its picture is blank: nothing was drawn in it"
    text = _smallest_text(svg)
    height, width = (n * 72.0 / dpi for n in pixels.shape[:2])
    return Picture(pixels, width, height, text or float(theme.PlotType.micro), text is not None), ""


# ── deciding the pages ───────────────────────────────────────────────────────


def _runs(flags: np.ndarray, least: int) -> list[tuple[int, int]]:
    edges = np.flatnonzero(np.diff(np.concatenate(([0], flags.view(np.int8), [0]))))
    return [(int(a), int(b)) for a, b in zip(edges[::2], edges[1::2], strict=True) if b - a >= least]


def _flat_runs(pixels: np.ndarray, background: np.ndarray, left: int, right: int, least: int) -> list[tuple[int, int]]:
    """Runs of at least *least* rows that are one colour from *left* to *right*, the same colour throughout: the page
    between sections or the faint tint of a section. The line that frames one is a colour of its own, so it ends a run."""
    rows = [row[left:right].astype(np.int16) for row in pixels]
    flat = np.array([right > left and bool(np.all(np.abs(row - row[0]) <= 2) and np.all(np.abs(row[0] - background) <= _TINT))
                     for row in rows])
    same = np.array([flat[n] and flat[n - 1] and bool(np.all(np.abs(rows[n][0] - rows[n - 1][0]) <= 2))
                     for n in range(1, len(rows))], dtype=bool)
    # ``same`` holds between two rows, so a run of k rows is k - 1 of them.
    return [(a, b + 1) for a, b in _runs(same, max(1, least - 1))]


def empty_bands(pixels: np.ndarray, least: int) -> tuple[list[tuple[int, int]], list[tuple[int, int]]]:
    """Where the picture can be cut: the runs of at least *least* rows (first row, one past the last) holding nothing but
    its background, and those holding nothing else but the sides of a frame drawn round a section and the section's own
    tint. A frame's sides are the outermost ink of the picture, so an axis line inside it is never taken for one."""
    background = pixels[0, 0].astype(np.int16)
    # One row at a time: the whole picture as signed integers would be twice its size again.
    ink = np.stack([np.any(np.abs(row.astype(np.int16) - background) > 2, axis=1) for row in pixels])
    columns = np.flatnonzero(ink.any(axis=0))
    if not columns.size:
        return [(0, len(ink))], []
    side = max(2, pixels.shape[1] // 150)
    return _runs(~ink.any(axis=1), least), _flat_runs(pixels, background, columns[0] + side, columns[-1] + 1 - side, least)


def _not_under_a_heading(bands: list[tuple[int, int]], clear: float, tall: float) -> list[tuple[int, int]]:
    """*bands* without those just below a heading: up to *tall* rows of ink that stand *clear* of what is above them belong
    to what follows, so a page never ends in them. An axis label sits closer than that to its axis."""
    out, since = [], 0
    for a, b in bands:
        if a - since > tall:
            out.append((a, b))
        if b - a >= clear:
            since = b
    return out


def _cuts(bands, total: int, page_rows: float, last_rows: float, clear: float) -> tuple[float, tuple[tuple[int, int], ...]] | None:
    """The cheapest way to show *total* rows at *page_rows* a page: ``(its cost, the rows each page shows)``, or ``None``
    when a stretch longer than a page has no gap. *bands* are the gaps between sections, then those inside one as well;
    one of *clear* rows or more parts things that do not belong together. The caption takes a page more when the last part is longer than *last_rows*."""
    between, inside = (_not_under_a_heading(kind, clear, page_rows * _HEADING_SHARE) for kind in bands)
    within = [(a, b) for a, b in inside if not any(c < b and a < d for c, d in bands[0])]
    # A gap that reaches the picture's edge would make a page of nothing.
    gaps = {(a + b) // 2: extra + _NARROW_COST * max(0.0, 1 - (b - a) / clear)
            for extra, kind in ((0.0, between), (_INSIDE_COST, within)) for a, b in kind if 0 < a and b < total}
    #: By where a page can end: the cheapest cost of all up to there, and where that page starts.
    best: dict[int, tuple[float, int]] = {0: (0.0, 0)}
    for end in [*sorted(gaps), total]:
        ways = []
        for start, (cost, _before) in best.items():
            if end - start <= page_rows:
                over = _PAGE_COST * (end - start > last_rows) if end == total else (1 - (end - start) / page_rows) ** 2
                ways.append((cost + _PAGE_COST + gaps.get(end, 0.0) + over, start))
        if ways:
            best[end] = min(ways)
    if total not in best:
        return None
    rows, end = [], total
    while end:
        rows.append((best[end][1], end))
        end = best[end][1]
    return best[total][0], tuple(reversed(rows))


def plan(picture: Picture, room) -> Layout:
    """How to show *picture*. *room* is ``fn(landscape) -> (width, height beside the caption, height without it)``."""
    total = picture.pixels.shape[0]

    def whole(landscape: bool, height_index: int) -> Layout:
        space = room(landscape)
        return Layout(landscape, min(space[0] / picture.width, space[height_index] / picture.height, _MAX_SCALE), ((0, total),))

    def best(layouts) -> Layout:
        upright, turned = layouts
        return turned if min(1.0, turned.scale) > upright.scale * _TURN_GAIN else upright

    def readable(layout: Layout) -> bool:
        return picture.text_pt * layout.scale >= MIN_TEXT_PT - 1e-6

    single = [best([whole(turned, index) for turned in (False, True)]) for index in (1, 2)]
    for layout in single:
        if readable(layout):
            return layout
    # Over several pages the width sets the scale, unless a little smaller the sections fall better on the pages.
    per_pt = total / picture.height
    bands = empty_bands(picture.pixels, max(1, round(_MIN_GAP_PT * per_pt)))
    continued = []
    for landscape in (False, True):
        width, beside, height = room(landscape)
        widest = min(1.0, width / picture.width)
        least = min(widest, max(widest * _MOST_SHRUNK, MIN_TEXT_PT / picture.text_pt))
        tried = []
        for scale in np.linspace(widest, least, 1 + int(np.ceil((widest - least) / _SCALE_STEP))).tolist():
            cut = _cuts(bands, total, height / scale * per_pt, beside / scale * per_pt, _HEADING_GAP_PT * per_pt)
            if cut is not None:
                tried.append((cut[0] + 1 - scale / widest, Layout(landscape, scale, cut[1])))
        if tried:
            continued.append(min(tried, key=lambda way: way[0])[1])
    fits = [layout for layout in continued if readable(layout)]
    if fits:
        return fits[0]                    # upright first: it needs the fewest pages
    # Nothing is readable everywhere: the largest there is, and the page says so.
    return max([*continued, single[1]], key=lambda layout: layout.scale)


# ── text by measurement ──────────────────────────────────────────────────────


@lru_cache(maxsize=4096)
def _advance(text: str, size: float, bold: bool) -> float:
    from matplotlib.font_manager import FontProperties
    from matplotlib.textpath import TextToPath

    prop = FontProperties(size=size, weight="bold" if bold else "normal")
    return TextToPath().get_text_width_height_descent(text, prop, ismath=False)[0]


def wrapped(text: str, width: float, size: float, *, bold: bool = False, hanging: str = "") -> list[str]:
    """*text* broken to *width* points at spaces, and inside a word longer than a line. Continuations start with
    *hanging*."""
    lines, line = [], ""
    for word in text.split():
        trial = f"{line} {word}" if line.strip() else line + word
        if _advance(trial, size, bold) <= width:
            line = trial
            continue
        if line.strip():
            lines.append(line)
            line = hanging
        while _advance(line + word, size, bold) > width and len(word) > 1:
            keep = next(n for n in range(len(word) - 1, 0, -1) if n == 1 or _advance(line + word[:n], size, bold) <= width)
            lines.append(line + word[:keep])
            line, word = hanging, word[keep:]
        line += word
    return [*lines, line] if line.strip() or not lines else lines


class _Page:
    """One page and how far down it is filled, in points from the top."""

    def __init__(self, landscape: bool) -> None:
        from matplotlib.figure import Figure

        self.width, self.height = _LETTER[::-1] if landscape else _LETTER
        self.figure = Figure(figsize=(self.width / 72.0, self.height / 72.0), facecolor=theme.CPub.bg)
        self.y = _MARGIN

    def lines(self, lines: list[str], size: float, color: str, *, bold: bool = False) -> None:
        for line in lines:
            self.figure.text(_MARGIN / self.width, 1 - self.y / self.height, line, ha="left", va="top", fontsize=size,
                             fontweight="bold" if bold else "normal", color=color, parse_math=False)
            self.y += size * _LEADING

    def room(self) -> float:
        return self.height - _MARGIN - self.y


@dataclass
class PageWords:
    """The text around one plot's picture, wrapped for a page's width."""

    title: str
    stamp: str
    caption: str
    notes: list[str] = field(default_factory=list)

    def head(self, width: float, part: str = "") -> list[tuple[list[str], float, str, bool]]:
        size = theme.ReportType.heading
        title = wrapped(self.title, width, size, bold=True)
        if len(title) > _MAX_TITLE_LINES:
            title = [*title[:_MAX_TITLE_LINES - 1], title[_MAX_TITLE_LINES - 1][:-2].rstrip() + "…"]
        blocks = [(title, size, theme.CPub.text, True),
                  (wrapped(self.stamp + part, width, theme.PlotType.body), theme.PlotType.body, theme.CPub.text_muted, False)]
        if not part:
            blocks += [(wrapped(note, width, theme.PlotType.small, bold=True), theme.PlotType.small, theme.CPub.text, True)
                       for note in self.notes]
        return blocks

    def head_height(self, width: float, part: str = "") -> float:
        return sum(len(lines) * size * _LEADING for lines, size, _color, _bold in self.head(width, part)) + _CAPTION_GAP / 2

    def caption_lines(self, width: float) -> list[str]:
        return [part for line in self.caption.splitlines() if line.strip()
                for part in wrapped(line, width, theme.PlotType.small, hanging="    ")]

    def caption_height(self, width: float) -> float:
        lines = self.caption_lines(width)
        return len(lines) * theme.PlotType.small * _LEADING + _CAPTION_GAP if lines else 0.0


def _tallest_head(words: PageWords, width: float) -> float:
    """The tallest heading any of a figure's pages can have, so every page has the room it was planned for."""
    return max(words.head_height(width), words.head_height(width, " · continued, page 88 of 88"))


def _small_text_note(picture: Picture, layout: Layout) -> str:
    about = "" if picture.text_known else " or less"
    page_w = _LETTER[1] if layout.landscape else _LETTER[0]
    fills_width = picture.width * layout.scale >= page_w - 2 * _MARGIN - 1
    return (f"The smallest text in this figure prints at about {picture.text_pt * layout.scale:.1f} pt{about}, under the "
            f"{MIN_TEXT_PT:g} pt this report keeps to: the figure is {picture.width / 72:.1f} × {picture.height / 72:.1f} in. "
            + ("Save it again from a narrower window to print it larger." if fills_width
               else "Save its panels one at a time to print it larger."))


def draw_plot(pdf, words: PageWords, picture: Picture | None, reason: str) -> tuple[int, float | None]:
    """Write one plot's pages to *pdf*; how many it took, and its smallest text in points as printed."""
    if picture is None:
        page = _start(words, landscape=False)
        page.y += 60
        page.lines(wrapped(f"Not drawn: {reason}", page.width - 2 * _MARGIN, theme.PlotType.title), theme.PlotType.title,
                   theme.CPub.text_muted)
        page.y += 60
        return _finish(pdf, page, words), None

    def room(landscape: bool) -> tuple[float, float, float]:
        page_w, page_h = _LETTER[::-1] if landscape else _LETTER
        width = page_w - 2 * _MARGIN
        height = page_h - 2 * _MARGIN - _tallest_head(words, width)
        return width, max(1.0, height - words.caption_height(width)), height

    layout = plan(picture, room)
    printed = picture.text_pt * layout.scale
    if printed < MIN_TEXT_PT:
        notes = words.notes
        words = replace(words, notes=[*notes, _small_text_note(picture, layout)])
        layout = plan(picture, room)      # the note takes its room from the picture, so it is worded again
        words = replace(words, notes=[*notes, _small_text_note(picture, layout)])
    per_row = picture.height * layout.scale / picture.pixels.shape[0]
    for n, (top, bottom) in enumerate(layout.rows, start=1):
        part = f" · continued, page {n} of {len(layout.rows)}" if n > 1 else ""
        page = _start(words, layout.landscape, part)
        width, height = picture.width * layout.scale, (bottom - top) * per_row
        ax = page.figure.add_axes([(page.width - width) / 2 / page.width, 1 - (page.y + height) / page.height,
                                   width / page.width, height / page.height])
        ax.set_axis_off()
        # "none" embeds the capture's own pixels; any other choice resamples them to the page's.
        ax.imshow(picture.pixels[top:bottom], interpolation="none", aspect="auto")
        page.y += height
        if n < len(layout.rows):
            _save(pdf, page)
    pages = len(layout.rows) - 1 + _finish(pdf, page, words)
    return pages, round(picture.text_pt * layout.scale, 1) if picture.text_known else None


def _start(words: PageWords, landscape: bool, part: str = "") -> _Page:
    page = _Page(landscape)
    for lines, size, color, bold in words.head(page.width - 2 * _MARGIN, part):
        page.lines(lines, size, color, bold=bold)
    page.y += _CAPTION_GAP / 2
    return page


def _save(pdf, page: _Page) -> None:
    with rc_overrides():
        pdf.savefig(page.figure)


def _finish(pdf, page: _Page, words: PageWords) -> int:
    """The caption under the picture when it fits there, else on pages of its own; how many pages were written."""
    landscape, width = page.width > page.height, page.width - 2 * _MARGIN
    lines, step = words.caption_lines(width), theme.PlotType.small * _LEADING
    page.y += _CAPTION_GAP
    written = 1
    if len(lines) * step > page.room() + 0.5:
        _save(pdf, page)
        page = _start(words, landscape, " · settings")
        written += 1
    while lines:
        fits = max(1, int((page.room() + 0.5) // step))
        page.lines(lines[:fits], theme.PlotType.small, theme.CPub.text)
        lines = lines[fits:]
        if lines:
            _save(pdf, page)
            page = _start(words, landscape, " · settings, continued")
            written += 1
    _save(pdf, page)
    return written
