"""Assemble a multi-page PDF report from saved plots.

Pure builder (no Qt, no app) so it's unit-testable: each saved plot gets a page,
or as many as its picture needs to stay readable (``_pages``) — its captured
high-res snapshot, under its title and above the settings that produced it —
preceded by a cover page. Uses matplotlib's ``PdfPages`` (no extra deps);
vector text around the embedded raster image.
"""

from __future__ import annotations

import textwrap
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from collections.abc import Callable, Iterable

from ui import theme
from widgets.rc_lock import rc_overrides

from ._pages import PageWords, ReportedPlot, draw_plot, read_picture, wrapped
from .state import undrawn_note

# Letter page in inches.
_PAGE_W, _PAGE_H = 8.5, 11.0
_MARGIN = 0.6

#: The report's heading when it is given none, and what every report's file says made it (:func:`is_a_saved_plots_report`).
REPORT_TITLE = "Saved Plots Report"
REPORT_CREATOR = "AllWell"


def _cover_page(pdf, *, title: str, dataset_name: str, count: int) -> None:
    from matplotlib.figure import Figure

    fig = Figure(figsize=(_PAGE_W, _PAGE_H), facecolor=theme.CPub.bg)
    lines = wrapped(title, (_PAGE_W - 2 * _MARGIN) * 72, theme.ReportType.cover, bold=True)
    fig.text(0.5, 0.60, "\n".join(lines), ha="center", va="bottom", parse_math=False,
             fontsize=theme.ReportType.cover, fontweight="bold", color=theme.CPub.text)
    sub = []
    if dataset_name:
        sub += wrapped(f"Dataset: {dataset_name}", (_PAGE_W - 2 * _MARGIN) * 72, theme.ReportType.subtitle)
    sub.append(f"{count} saved plot{'' if count == 1 else 's'}")
    sub.append("Generated " + datetime.now().strftime("%Y-%m-%d %H:%M"))
    fig.text(0.5, 0.55, "\n".join(sub), ha="center", va="top", parse_math=False, fontsize=theme.ReportType.subtitle,
             color=theme.CPub.text, linespacing=1.6)
    with rc_overrides():
        pdf.savefig(fig)


class _Flow:
    """Text laid down a page from the top, starting a new page when it runs out.

    The cover and the history are lists of headings, label/value rows and
    paragraphs whose length depends on the dataset, so they are flowed rather
    than placed: a long history or a long list of plots that could not be drawn
    continues on the next page instead of running off the bottom of this one.
    """

    _LINE = 0.0165          # one 9 pt line, as a fraction of the page height
    _LEFT = _MARGIN / _PAGE_W
    _VALUE_X = _LEFT + 0.27  # where a row's value starts
    _WRAP = 100              # characters across the full text width
    _VALUE_WRAP = 72         # characters across the value column

    def __init__(self, pdf, header: str) -> None:
        self.pdf = pdf
        self.header = header
        self.fig = None
        self.y = 0.0

    def _page(self) -> None:
        from matplotlib.figure import Figure

        self.close()
        self.fig = Figure(figsize=(_PAGE_W, _PAGE_H), facecolor=theme.CPub.bg)
        self.fig.text(self._LEFT, 0.955, self.header, ha="left", va="top",
                      fontsize=theme.PlotType.body, color=theme.CPub.text_muted)
        self.y = 0.925

    def _room(self, lines: int) -> None:
        if self.fig is None or self.y - lines * self._LINE < _MARGIN / _PAGE_H:
            self._page()

    def title(self, text: str, sub: str = "") -> None:
        self._room(4)
        self.fig.text(self._LEFT, self.y, text, ha="left", va="top", fontsize=theme.ReportType.section,
                      fontweight="bold", color=theme.CPub.text)
        self.y -= 0.045
        if sub:
            self.fig.text(self._LEFT, self.y, sub, ha="left", va="top", fontsize=theme.PlotType.emph,
                          color=theme.CPub.text_muted)
            self.y -= 0.03

    def heading(self, text: str) -> None:
        self._room(4)
        self.y -= 0.008
        self.fig.text(self._LEFT, self.y, text, ha="left", va="top", fontsize=theme.ReportType.body,
                      fontweight="bold", color=theme.CPub.text)
        self.y -= 0.026

    def row(self, label: str, value: str) -> None:
        lines = textwrap.wrap(str(value), self._VALUE_WRAP) or [""]
        self._room(len(lines))
        self.fig.text(self._LEFT, self.y, label, ha="left", va="top", fontsize=theme.PlotType.body,
                      color=theme.CPub.text_muted)
        self.fig.text(self._VALUE_X, self.y, "\n".join(lines), ha="left", va="top",
                      fontsize=theme.PlotType.body, color=theme.CPub.text, linespacing=1.35)
        self.y -= self._LINE * len(lines) + 0.004

    def paragraph(self, text: str, *, bold: bool = False, indent: str = "") -> None:
        lines = textwrap.wrap(str(text), self._WRAP, initial_indent=indent,
                              subsequent_indent=" " * len(indent)) or [""]
        self._room(len(lines))
        self.fig.text(self._LEFT, self.y, "\n".join(lines), ha="left", va="top",
                      fontsize=theme.PlotType.body, color=theme.CPub.text, linespacing=1.35,
                      fontweight="bold" if bold else "normal")
        self.y -= self._LINE * len(lines) + 0.004

    def close(self) -> None:
        if self.fig is not None:
            with rc_overrides():
                self.pdf.savefig(self.fig)
            self.fig = None


def _rich_cover(pdf, cover, *, count: int) -> None:
    """The cover a report with a :class:`~._cover.ReportCover` opens with.

    Problems first, because a reader who stops after the first screen must not
    leave thinking the plate was whole; then what the data is, how it was made,
    what was edited, and what the report itself did; then the history.
    """
    from ._cover import MAX_HISTORY_ROWS_PRINTED

    flow = _Flow(pdf, f"{cover.dataset_name} · Saved Plots Report")
    version = f" · All-Well {cover.app_version}" if cover.app_version else ""
    flow.title("Saved Plots Report",
               f"{cover.dataset_name} · generated {cover.generated_at} "
               f"({cover.timezone}){version}")
    flow.row("Dataset folder", cover.dataset_path)
    flow.row("Plots in this PDF", str(count))
    if cover.warnings:
        flow.heading("Needs attention")
        for text in cover.warnings:
            flow.paragraph(text, indent="- ")
    for name, rows in (("Dataset", cover.dataset), ("Pipeline settings", cover.settings),
                       ("Last run", cover.last_run), ("Analysis state", cover.analysis),
                       ("Report", cover.report)):
        if not rows:
            continue
        flow.heading(name)
        for label, value in rows:
            flow.row(label, value)
    flow.heading("History")
    flow.paragraph(cover.history_status)
    shown = cover.history[:MAX_HISTORY_ROWS_PRINTED]
    for item in shown:
        version = f"  [v{item.app_version}]" if item.app_version else ""
        flow.row(f"{item.when or 'time unknown'}  {item.source}", item.what + version)
    if len(cover.history) > len(shown):
        flow.paragraph(f"{len(cover.history) - len(shown)} earlier row(s) are in "
                       f"manifest.json and the dataset's provenance.jsonl.")
    flow.close()


@dataclass(frozen=True)
class BuiltReport:
    """The PDF as written: its heading, how many pages it has, and each plot in order."""

    title: str
    pages: int
    plots: tuple[ReportedPlot, ...]

    def not_drawn(self) -> list[ReportedPlot]:
        return [plot for plot in self.plots if plot.reason]


def _write_plot(pdf, rec, *, image_path, svg_path, caption: str, since_saved: str) -> ReportedPlot:
    """One record's pages, starting at the PDF's next page."""
    title = getattr(rec, "title", "") or getattr(rec, "tab", "") or "Saved plot"
    tab = getattr(rec, "tab", "") or ""
    created = (getattr(rec, "created_at", "") or "").replace("T", " ")
    words = PageWords(title, " · ".join(part for part in (tab, f"saved {created}" if created else "") if part), caption,
                      [since_saved] if since_saved else [])
    picture, reason = read_picture(image_path, svg_path)
    if picture is None:
        # A plot copied from another dataset has no picture by design, and says so in the words every surface uses.
        reason = undrawn_note(rec) or reason
    first = pdf.get_pagecount() + 1
    count, smallest = draw_plot(pdf, words, picture, reason)
    return ReportedPlot(str(getattr(rec, "id", "")), title, tab, caption, tuple(range(first, first + count)),
                        reason if picture is None else "", smallest)


def build_saved_plots_report(
    records: Iterable,
    image_path_for: Callable[[object], Path | None],
    out_path: str | Path,
    *,
    dataset_name: str = "",
    summary_for: Callable[[object], str] | None = None,
    vector_path_for: Callable[[object], Path | None] | None = None,
    title: str = "",
    cover=None,
) -> BuiltReport:
    """Write a multi-page PDF report to *out_path*: a cover, then each record on its own page or pages, laid out so its
    text stays readable (``_pages``). Returns where each plot went and why any has no picture. Raises on I/O errors.

    *vector_path_for* gives a record's vector twin, which says how small the figure's text is. *title* replaces the
    cover's heading. *cover*, a :class:`~._cover.ReportCover`, replaces the one-line title page
    with the dataset's provenance, settings and completeness, and puts each
    plot's "changed since saved" sentence on its page. The headless report
    passes one; the gallery's own Export menu does not.
    """
    from matplotlib.backends.backend_pdf import PdfPages

    recs = list(records)
    summary_for = summary_for or (lambda r: getattr(r, "summary", "") or "")
    vector_path_for = vector_path_for or (lambda r: None)
    title = title.strip() or REPORT_TITLE

    # Type 42 keeps every letter a letter: as Type 3, an ellipsis or a ≤ is a drawing that cannot be searched or copied.
    # Held until the file is closed, which is when Matplotlib writes the fonts.
    with rc_overrides({"pdf.fonttype": 42}), PdfPages(str(out_path), metadata={"Title": title, "Creator": REPORT_CREATOR}) as pdf:
        if cover is None:
            _cover_page(pdf, title=title, dataset_name=dataset_name, count=len(recs))
        else:
            _rich_cover(pdf, cover, count=len(recs))
        since = getattr(cover, "since_saved", None) or {}
        plots = tuple(_write_plot(pdf, rec, image_path=image_path_for(rec), svg_path=vector_path_for(rec),
                                  caption=summary_for(rec), since_saved=since.get(getattr(rec, "id", ""), ""))
                      for rec in recs)
        return BuiltReport(title, pdf.get_pagecount(), plots)


def is_a_saved_plots_report(path: str | Path) -> bool:
    """Whether the PDF at *path* is one :func:`build_saved_plots_report` wrote, read from what it says made it."""
    data = Path(path).read_bytes()
    return data.startswith(b"%PDF-") and f"/Creator ({REPORT_CREATOR})".encode() in data
