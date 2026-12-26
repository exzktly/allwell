"""Write the open dataset's saved plots to one PDF for an agent (service ``agent.export_report``).

The same report the gallery's Export menu writes, from the same stored pictures, so each plot is as it was when it was
saved. Only the PDF is written: the dataset, its saved plots and its state are not.

A new file is written when it is asked for. A file that is there is only ever an earlier report of All-Well's, replaced
when the request says so and the MCP server says the person agreed. A request to replace without that word is answered
with what would be replaced, and nothing is written (``agent/protocol.py::ExportReport``).
"""

from __future__ import annotations

from collections import Counter
from datetime import datetime
from pathlib import Path

from agent.protocol import Refused, need

from ._new_file import destination, write_whole

#: Beyond this a heading is no title, and would not fit the cover.
_LONGEST_TITLE = 200


def export_report(ctx, params) -> dict:
    records = _chosen(ctx, params.plots)
    title = " ".join(params.title.split())
    if len(title) > _LONGEST_TITLE:
        raise Refused(f"The title has {len(title)} characters. Keep it to {_LONGEST_TITLE}.")
    dest = destination(params.destination, [".pdf"], "The report is one PDF file.", "PDF")
    there = _what_is_there(ctx, dest, params.replace)
    if params.replace and not params.approved:
        return {"would_replace": there, "plots": [{"id": r.id, "title": r.title} for r in records]}
    built = _write(ctx, records, dest, title)
    drawn = [p for p in built.plots if not p.reason]
    return {
        "path": str(dest),
        "replaced_an_earlier_report": there is not None,
        "title": built.title,
        "pages": built.pages,
        "plots": [{"id": p.id, "title": p.title, "kind": p.tab, "pages": list(p.pages), "drawn": not p.reason,
                   "reason": p.reason or None, "caption": p.caption, "smallest_text_pt": p.smallest_text_pt}
                  for p in built.plots],
        "all_drawn": len(drawn) == len(built.plots),
        "not_drawn": [f"{p.title} (page {min(p.pages)}): {p.reason}" for p in built.not_drawn()],
        "note": "Each plot is the picture stored when it was saved, not drawn again from today's data. A plot that could "
                "not be drawn has a page saying why. smallest_text_pt is null when the save did not record it.",
    }


def _chosen(ctx, ids: list[str]) -> list:
    """The saved plots asked for, in the order asked, or all in the gallery's order."""
    records = list(ctx.features.query("saved_plots.gallery", ctx, default=None) or [])
    if not records:
        raise Refused("This dataset has no saved plots, so there is nothing to put in a report.")
    by_id = {r.id: r for r in records}
    for plot in ids:
        need(plot, by_id, "saved plot")
    twice = [plot for plot, n in Counter(ids).items() if n > 1]
    if twice:
        raise Refused(f"Saved plot {twice[0]!r} is listed more than once.")
    return [by_id[plot] for plot in ids] or records


def _what_is_there(ctx, dest: Path, replace: bool) -> dict | None:
    """The earlier report *dest* already is, or ``None`` when nothing is there. Anything else there is refused."""
    if not dest.exists():
        return None
    if not dest.is_file() or not ctx.features.query("saved_plots.is_a_report", dest):
        raise Refused(f"{dest} is already there and is not a report All-Well wrote, so it is not written over. "
                      "Choose another name.")
    if not replace:
        raise Refused(f"{dest} is already there: an earlier report. Choose another name, or set replace if the person "
                      "wants that one written over.")
    stat = dest.stat()
    return {"path": str(dest), "bytes": stat.st_size,
            "written_at": datetime.fromtimestamp(stat.st_mtime).isoformat(sep=" ", timespec="seconds")}


def _write(ctx, records, dest: Path, title: str):
    return write_whole(dest, lambda part: ctx.features.query("saved_plots.stored_report", ctx, records, part, title=title), over=True)
