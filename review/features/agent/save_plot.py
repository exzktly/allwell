"""File a figure an agent drew in Saved Plots, and take one of its own out again (``agent.save_plot``,
``agent.remove_saved_plot``).

A saved plot is redrawn from its record by the gallery's *Restore*, the PowerPoint deck and the headless report, so a
record that draws another figure is worse than none. Before a figure is filed with its record, the record is therefore
replayed from the dataset as it is, and both the picture and the values read back from it have to be the ones that were
drawn. When they are not, or the figure never had a record, it is filed as its picture (``SavedPlot.panel_only``), which
is only ever shown as saved, and the answer says so.

The title is the agent's; the description is made from what was read off the figure. ``SavedPlot.saved_by`` marks the
plot as an agent's, and only a plot with that mark can be removed here.

One block of ``persistence.json`` is written, ``saved_plots``, as the file has it plus or minus this record
(``review/persistence/checked_update.py``), and the record's own two files.
"""

from __future__ import annotations

from agent import open_windows
from agent.protocol import Refused, RemoveSavedPlot, SavePlot
from review.core.lazy import lazy, lazy_names
from review.persistence import _doc
from review.persistence.checked_update import ABSENT, ChangedUnderneath, replace_blocks

from . import _figures
from ._draw_state import held_view

_save_figure = lazy("review.features.saved_plots.controller", "save_figure_to_gallery")
_store, _record = lazy_names("review.features.saved_plots.state", "get_store", "SavedPlot")

BLOCK = "saved_plots"
AGENT = "agent"


def save_plot(ctx, params: SavePlot) -> dict:
    title = params.title.strip()
    if not title:
        raise Refused("A saved plot needs a title: it is what the person sees it by.")
    figure = _figures.find(ctx, params.figure_id)
    _need_a_gallery(ctx)
    # Before the replay, which takes seconds, and again when it is written.
    open_windows.refuse_if_open(ctx.state.dataset.data_dir)
    why_a_picture = _why_not_redrawn(ctx, figure)
    as_picture = bool(why_a_picture)
    store = _store(ctx)
    (record,) = file_figures(ctx, [{
        "tab": figure.tab, "title": title, "png_bytes": figure.png, "svg_bytes": figure.svg,
        "params": {} if as_picture else figure.params, "thresholds": {} if as_picture else figure.thresholds,
        "panel_only": as_picture, "summary": figure.caption}])
    return {"plot_id": record.id, "title": title, "kind": figure.tab, "description": figure.caption,
            "saved_as": "picture" if as_picture else "plot", "saved_as_picture_because": why_a_picture,
            "files": [str(p) for p in (store.image_path(ctx, record), store.vector_path(ctx, record)) if p is not None],
            "note": open_windows.SAVED}


def file_figures(ctx, figures: list[dict]) -> list:
    """The records of *figures* (the arguments of ``save_figure_to_gallery``), filed as an agent's: all of them, or none."""
    was, store = _section(ctx), _store(ctx)
    store.ensure_loaded(ctx)
    before = list(store.records)
    try:
        for figure in figures:
            held = len(store.records)
            said = _save_figure(ctx, **figure, saved_by=AGENT, persist=False, refresh=False)
            if len(store.records) == held:
                raise Refused(f"The figure could not be saved: {said}.")
        new = store.records[len(before):]
        _write(ctx, was, [*(was or []), *(record.to_dict() for record in new)])
    except Refused:
        for record in store.records[len(before):]:
            store._discard_files(ctx, record)
        store.records[:] = before
        raise
    return new


def need_a_place(ctx) -> None:
    """Refuse, before any figure is drawn, what :func:`file_figures` would refuse after it."""
    _need_a_gallery(ctx)
    open_windows.refuse_if_open(ctx.state.dataset.data_dir)
    _section(ctx)


def remove_saved_plot(ctx, params: RemoveSavedPlot) -> dict:
    _need_a_gallery(ctx)
    was = _section(ctx)
    store = _store(ctx)
    store.ensure_loaded(ctx)
    record = store.get(params.plot_id)
    own = [r.id for r in store.records if r.saved_by == AGENT]
    if record is None:
        raise Refused(f"There is no saved plot {params.plot_id!r}. Saved by an agent: {', '.join(own) or 'none'}.", own)
    if record.saved_by != AGENT:
        raise Refused(f"{record.title!r} was saved by a person, and only they can remove it, in All-Well. Saved by an "
                      f"agent: {', '.join(own) or 'none'}.", own)
    _write(ctx, was, [entry for entry in was or [] if not (isinstance(entry, dict) and entry.get("id") == record.id)])
    store._discard_files(ctx, record)
    store.records.remove(record)
    return {"plot_id": record.id, "title": record.title, "removed": True, "note": open_windows.SAVED}


def _need_a_gallery(ctx) -> None:
    if ctx.features.service("saved_plots.render") is None:
        raise Refused("This build of All-Well has no Saved Plots.")


def _why_not_redrawn(ctx, figure) -> str:
    """``""`` when *figure*'s record draws it, else why it does not."""
    if figure.draws_the_same is None:
        return f"All-Well cannot redraw this kind of {figure.tab} figure from its settings."
    record = _record(id="agent-replay", created_at="", tab=figure.tab, title="", png_filename="", params=figure.params,
                     thresholds=figure.thresholds, panel_only=False)
    with held_view(ctx, figure.tab):
        return figure.draws_the_same(ctx, record)


# ── the file ───────────────────────────────────────────────────────────────

def _section(ctx) -> list | None:
    """The ``saved_plots`` block as this process read it, ``None`` for none."""
    doc, dataset = _doc.read(ctx.state), ctx.state.dataset
    if dataset.persistence_doc_foreign or dataset.persistence_doc_degraded:
        raise Refused("This dataset's persistence.json cannot be read by this version of All-Well, so nothing can be saved "
                      "in it.")
    return doc.get(BLOCK)


def _write(ctx, was: list | None, section: list) -> None:
    open_windows.refuse_if_open(ctx.state.dataset.data_dir)
    path = _doc.path_for(ctx.state)
    new = {BLOCK: section}
    if not path.exists():
        new = {"schema_version": _doc.SCHEMA_VERSION, **new}
    try:
        replace_blocks(ctx, path, new, {BLOCK: ABSENT if was is None else was}, create_missing=True)
    except ChangedUnderneath as exc:
        raise Refused("The dataset's saved plots were changed by another program since it was opened here, so nothing was "
                      "saved or removed. Open the dataset again first.") from exc
    except OSError as exc:
        raise Refused(f"persistence.json could not be written, so nothing was saved or removed: {exc}") from exc
    # What this process read stays what the file says; the rest of its copy is as it was.
    _doc.read(ctx.state)[BLOCK] = section
