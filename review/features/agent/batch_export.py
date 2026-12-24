"""Make many figures of the open dataset in one go for an agent (service ``agent.batch_export``).

The figures are Batch Export's: each kind on each channel is one run of the page's own panel (``_batch_page``), into a new
folder of its own, so the files are the ones a person's export writes. A run is kept whole or not at all, as on the page; a
group with nothing to draw is left out and named.

**Nothing is written over.** The destination is a new folder, or one with no file in it and none of the folders this request
makes. Every name, setting and check of the page is gone through for every run before the first file is written.

**A request ends before a client gives up on it.** Claude Desktop waits three minutes. A figure takes from a third of a
second to a few, so a request is refused above :data:`MAX_FIGURES`, no run is started after :data:`NO_NEW_RUN_S`, and one
that is still going at :data:`STOP_S` is stopped. What was not made is listed so that it can be asked for again, into the same
destination. A job would need a second process with the dataset open again, which takes longer than most batches.
"""

from __future__ import annotations

import csv
import os
import re
import time
from pathlib import Path
from threading import Timer

from agent import open_windows
from agent.protocol import BatchExport, Refused, jsonable, need
from review.core.timepoint_sync import plottable_timepoints
from review.domain.time_rescale import figure_timepoints_label, rescale_for, stated, why_not_a_filename_hour

from ._batch_page import MODES, BatchPage, Wanted, _channel_labels, batch_page, need_every_cutoff_used
from ._cell_rules import for_this_request
from ._cutoffs import with_given_cutoffs
from ._draw_filters import in_force
from ._draw_params import Offered, _check_groups, named_timepoints
from ._draw_values import _means
from .draw import _saved_gates, groups_of
from .export_report import refuse_among_raw_images

#: The most figures of one request: at a second each, two minutes.
MAX_FIGURES = 120
#: Seconds after which no further run is started, and after which the one going is stopped before its next figure.
NO_NEW_RUN_S, STOP_S = 90.0, 140.0
#: Files a folder has without anybody having put them there.
_NOBODYS = {".DS_Store", "Thumbs.db", "desktop.ini"}


def batch_export(ctx, params: BatchExport) -> dict:
    started = time.monotonic()
    _check_shape(ctx, params)
    destination = _destination(ctx, params.destination)
    wanted = _wanted(ctx, params)
    channels = list(dict.fromkeys(c for w in wanted for c in (w.channel, w.channel_y) if c))
    with for_this_request(ctx, params.cells, channels):
        cells = {c: in_force(ctx, with_given_cutoffs(ctx, _saved_gates(ctx)), c) for c in channels}
        folders = _folders(destination, wanted)
        _check_every_run(ctx, params, wanted, destination)
        there = destination.exists()
        try:
            runs, not_made, left = _make(ctx, wanted, folders, started)
        finally:
            _remove_if_empty(destination, there)
    if not runs and not left:
        raise Refused(f"No figure could be made, and nothing was written. {_first(not_made)}.")
    return jsonable(_answer(ctx, params, destination, wanted, cells, runs, not_made, left))


# ── the request ────────────────────────────────────────────────────────────

def _check_shape(ctx, params: BatchExport) -> None:
    if ctx.features.get("Batch Export") is None:
        raise Refused("This build of All-Well has no Batch Export.")
    if not params.kinds:
        raise Refused(f"kinds is empty. Available: {', '.join(MODES)}.", list(MODES))
    for what, given in (("kinds", params.kinds), ("channels", params.channels), ("figures", [f.name for f in params.figures])):
        if twice := next((v for v in given if given.count(v) > 1), None):
            raise Refused(f"{what} has {twice!r} more than once.")
    modes = {kind: MODES[kind] for kind in params.kinds}
    apart = " Ask for it in a request of its own." if len(modes) > 1 else ""
    for kind, mode in modes.items():
        if params.timepoints_h and mode.no_timepoints:
            raise Refused(f"{kind} does not use timepoints_h: {mode.no_timepoints}. Leave it out.{apart}")
        if params.replicate_unit is not None and mode.no_replicate_unit:
            raise Refused(f"{kind} does not use replicate_unit: {mode.no_replicate_unit}. Leave it out.{apart}")
        if mode.two_channels and params.channel_y is None:
            raise Refused(f"{kind} needs channel_y, the channel on its y axis.")
    if params.channel_y is not None and not any(m.two_channels for m in modes.values()):
        raise Refused(f"{' and '.join(modes)} {'does' if len(modes) == 1 else 'do'} not use channel_y: each figure is of one "
                      "channel. Leave it out.")
    _check_groups(params.groups)


def _wanted(ctx, params: BatchExport) -> list[Wanted]:
    """Every run of the request, in the order asked, with its names settled."""
    offered = list(_channel_labels(ctx))
    for channel in params.channels:
        need(channel, offered, "channel")
    if params.channel_y is not None:
        need(params.channel_y, offered, "channel_y")
    wells = sorted(ctx.state.dataset.well_paths or {})
    for group in params.groups:
        for well in group.wells:
            need(well, wells, f"well in group {group.name!r}")
    groups = dict(groups_of(ctx, params.groups, "Bar Plots"))
    figures = {name: [name] for name in groups}
    if params.figures:
        figures = {f.name: list(f.groups) for f in params.figures}
        for name, on_it in figures.items():
            if not name.strip() or not on_it:
                raise Refused(f"A figure needs a name and at least one group; {name!r} has {len(on_it)}.")
            for group in on_it:
                need(group, groups, f"group in figure {name!r}")
            if len(set(on_it)) < len(on_it):
                raise Refused(f"Figure {name!r} names a group more than once.")
    timepoints = every = plottable_timepoints(ctx)
    if params.timepoints_h:
        timepoints = named_timepoints(params.timepoints_h, Offered(
            channels=[], wells=[], timepoints=every, variables=[],
            known_hour=lambda h: why_not_a_filename_hour(h, every, rescale_for(ctx.state.plot))))
    channels = params.channels or list(ctx.state.channel.fluor_channels)
    out = []
    for kind in params.kinds:
        two = MODES[kind].two_channels
        # With no channel named, each of the others is drawn against the y axis's.
        for channel in [c for c in channels if params.channels or not two or c != params.channel_y]:
            out.append(Wanted(kind, figures, groups, list(timepoints), channel, params.channel_y if two else None,
                              params.replicate_unit, dict(params.settings)))
    if not out:
        raise Refused(f"There is no channel to draw against {params.channel_y}. Name channels.")
    return out


# ── where it goes ──────────────────────────────────────────────────────────

def _destination(ctx, given: str) -> Path:
    path = Path(given).expanduser()
    if not path.is_absolute():
        raise Refused(f"{given!r} is not an absolute path.")
    path = path.resolve()
    if path.exists():
        if not path.is_dir():
            raise Refused(f"{path} is a file. Give a folder.")
        files = sorted(name for name in os.listdir(path) if name not in _NOBODYS and not (path / name).is_dir())
        if files:
            raise Refused(f"{path} already holds files ({', '.join(files[:3])}{', …' if len(files) > 3 else ''}), and nothing is "
                          "written among them. Give a new folder.")
    elif not path.parent.is_dir():
        raise Refused(f"The folder {path.parent} does not exist. The new folder is made only in one that does.")
    refuse_among_raw_images(path if path.exists() else path.parent)
    dataset = Path(ctx.state.dataset.data_dir).resolve()
    if any(folder in (path, *path.parents) for folder in {dataset, _root_of(dataset)}):
        open_windows.refuse_if_open(dataset)
    return path


def _root_of(results: Path) -> Path:
    """The dataset's folder, whose ``out`` the results are in, or the results' own."""
    return results.parent if results.name.lower() == "out" else results


def _folders(destination: Path, wanted: list[Wanted]) -> list[Path]:
    """A new folder for each run, named for its kind and channel: the page names a file for its group alone."""
    out, taken = [], set()
    for run in wanted:
        words = [run.mode.key, run.channel, *(["vs", run.channel_y] if run.channel_y else [])]
        name = stem = re.sub(r"[^A-Za-z0-9\-]+", "_", "_".join(words)).strip("_")
        n = 1
        while name.casefold() in taken:
            n += 1
            name = f"{stem}_{n}"
        taken.add(name.casefold())
        if (destination / name).exists():
            raise Refused(f"{destination / name} is already there, and nothing is written over. Give a new folder, or leave out "
                          f"{run.kind} of {run.channel}.")
        out.append(destination / name)
    return out


def _remove_if_empty(folder: Path, was_there: bool) -> None:
    if not was_there and folder.is_dir() and not os.listdir(folder):
        folder.rmdir()


# ── making them ────────────────────────────────────────────────────────────

def _check_every_run(ctx, params: BatchExport, wanted: list[Wanted], destination: Path) -> None:
    """Everything that can refuse a run, before the first file: the settings, the page's own checks, and how many figures."""
    figures, used = 0, set()
    for run in wanted:
        try:
            with batch_page(ctx, run) as page:
                # A folder that is there: the page makes the one it is given.
                page._write("batch.out_dir", str(destination if destination.exists() else destination.parent))
                figures += page.count()
                used |= page.cutoffs_used()
        except Refused as exc:
            apart = f" settings are for every kind asked for, and this is of {run.kind}." if len(params.kinds) > 1 else ""
            raise Refused(f"{exc}{apart}", exc.available) from exc
    if figures > MAX_FIGURES:
        raise Refused(f"This is {figures} figures, and one request makes at most {MAX_FIGURES}. Ask for it in parts, by kind, "
                      "channel or timepoint, into the same destination. Nothing was written.")
    need_every_cutoff_used(params.cells, used)


def _make(ctx, wanted: list[Wanted], folders: list[Path], started: float) -> tuple[list[dict], list[dict], list[dict]]:
    """``(what each run made, what could not be made, what was not made for want of time)``."""
    runs, not_made, left = [], [], []
    for run, folder in zip(wanted, folders, strict=True):
        name = _name(run)
        if time.monotonic() - started > NO_NEW_RUN_S:
            left.append(name)
            continue
        with batch_page(ctx, run) as page:
            timer = Timer(max(STOP_S - (time.monotonic() - started), 0.0), lambda: _stop(ctx))
            timer.daemon = True
            timer.start()
            try:
                ended = page.run(str(folder))
            finally:
                timer.cancel()
            outcome = ended.outcome
            _remove_if_empty(folder, was_there=False)
            if outcome.cancelled:
                left.append({**name, "stopped_after_figures": outcome.figures})
                continue
            not_made += [{**name, "reason": reason} for reason in [*outcome.skipped, *outcome.errors, *ended.notes]]
            if outcome.failure:
                not_made.append({**name, "reason": outcome.failure.strip().splitlines()[-1]})
            if outcome.committed:
                runs.append(_made(page, folder, ended.figures))
            elif outcome.errors or outcome.failure:
                not_made.append({**name, "reason": "The other figures of this kind and channel were not kept: All-Well keeps an "
                                                   "export whole or not at all."})
    return runs, not_made, left


def _stop(ctx) -> None:
    run = ctx.runtime.batch_export.active_run
    if run is not None:
        run.cancel()


def _name(run: Wanted) -> dict:
    return {"kind": run.kind, "channel": run.channel, **({"channel_y": run.channel_y} if run.channel_y else {})}


# ── saying what was made ───────────────────────────────────────────────────

def _made(page: BatchPage, folder: Path, figures: list[tuple[str, str, str]]) -> dict:
    """One run, read from its folder and from the page that made it."""
    files = set(os.listdir(folder))
    gone = [name for _group, _title, name in figures if name not in files]
    if gone:
        raise RuntimeError(f"{folder} lacks {', '.join(gone)}, which its run says it wrote")
    tables = {name for name in files if name.endswith(".csv") and not name.endswith("_cells.csv")}
    first = next((name for _g, _t, name in figures if Path(name).with_suffix(".csv").name in tables), "")
    metrics = page.metrics()
    out = {**_name(page.wanted), "property": metrics[0] if len(set(metrics)) == 1 else " against ".join(metrics),
           "value_is": _value_is(page), "folder": str(folder),
           "files": _files(figures),
           "table_columns": _columns(folder / Path(first).with_suffix(".csv")) if first else [],
           "settings_in_force": page.said(), "saved_view_settings_not_applied": page.taken_off}
    without = [name for _g, _t, name in figures if Path(name).with_suffix(".csv").name not in tables]
    if without:
        out["figures_without_a_table"] = without
    if cells := sum(name.endswith("_cells.csv") for name in files):
        out["tables_of_every_cell"] = cells
    absent = {name: gone for group, _title, name in figures if name not in without and (
        gone := _groups_without_a_value(folder / Path(name).with_suffix(".csv"), {
            g: page.wanted.groups[g] for g in page.wanted.figures[group]}))}
    if absent:
        out["groups_with_no_value"] = absent
    return out


def _groups_without_a_value(table: Path, groups: dict[str, list[str]]) -> list[str]:
    """The *groups* (``{name: wells}``) of a figure that it shows nothing of: no row of its table, or none with a value."""
    with open(table, newline="", encoding="utf-8") as fh:
        rows = csv.DictReader(fh)
        columns = rows.fieldnames or []
        value = next((c for c in columns if c == "x" or c.startswith("mean_")), "")
        valued = [r for r in rows if r.get(value)]
    # Aggregate's label is the group's name and its timepoint. With the replicates not pooled a member is a well.
    shown = {r["member"] if "member" in r else r["label"].rpartition(" (")[0] for r in valued}
    return [name for name, wells in groups.items() if name not in shown and not shown & set(wells)]


def _files(figures: list[tuple[str, str, str]]) -> dict[str, list[str]]:
    """``{figure: its files}``: many files are named once each, and by the figure they are of."""
    out: dict[str, list[str]] = {}
    for group, _title, name in figures:
        out.setdefault(group, []).append(name)
    return out


def _value_is(page: BatchPage) -> str:
    kind, ctx = page.wanted.kind, page.ctx
    if kind == "Scatter Plot (cells)":
        return "one point per cell"
    if kind == "Scatter Plot (aggregate)":
        said = [_means(ctx, "Scatter Plot", col)["value_is"] for col in page.columns()]
        return "one point per group and timepoint: " + (said[0] if len(set(said)) == 1 else f"x is {said[0]}. y is {said[1]}")
    return _means(ctx, kind, page.columns()[0])["value_is"]


def _columns(table: Path) -> list[str]:
    with open(table, newline="", encoding="utf-8") as fh:
        return next(csv.reader(fh), [])


def _first(not_made: list[dict]) -> str:
    said = [f"{row['kind']} of {row['channel']}: {row['reason']}" for row in not_made]
    return "; ".join(said[:5]) + (f"; and {len(said) - 5} more" if len(said) > 5 else "")


def _once(rows: list, what: str):
    """What every run says the same, once; or ``None`` when they differ and each keeps its own."""
    said = [row[what] for row in rows]
    if not said or any(s != said[0] for s in said):
        return None
    for row in rows:
        del row[what]
    return said[0]


def _answer(ctx, params: BatchExport, destination: Path, wanted: list[Wanted], cells: dict, runs: list[dict],
            not_made: list[dict], left: list[dict]) -> dict:
    timepoints, rescale = wanted[0].timepoints, rescale_for(ctx.state.plot)
    corrected = stated(timepoints, rescale)
    out = {
        "destination": str(destination) if runs else None,
        "figures_made": sum(len(names) for run in runs for names in run["files"].values()),
        "all_made": not not_made and not left,
        "not_made": not_made,
        "not_started_for_want_of_time": left,
        "runs": runs,
        "groups": [{"name": name, "wells": wells} for name, wells in wanted[0].groups.items()],
        "figures": [{"name": name, "groups": groups} for name, groups in wanted[0].figures.items()] if params.figures else None,
        "timepoints_h": timepoints,
        "time_correction": corrected and {**corrected, "words_for_a_person": figure_timepoints_label(timepoints, rescale),
                                          "figure_prints": "corrected_h", "tables_and_file_names_have": "timepoint_h"},
        "replicate_unit": params.replicate_unit or ("field" if ctx.state.plot.use_fov_replicates else "well"),
        "cells_counted": cells,
        "note": "files are by figure, in the order of timepoints_h; where a file is of one timepoint its name ends in it. The .csv of the same name beside each figure has the numbers drawn on it, read from the same cells. For a "
                "number in the conversation use draw_plot. An empty cell of a table was not computed; it is not zero.",
    }
    for what in ("settings_in_force", "saved_view_settings_not_applied"):
        if (said := _once(runs, what)) is not None:
            out[what] = said
    if left:
        out["to_make_the_rest"] = ("Ask again for only the kinds and channels in not_started_for_want_of_time, with the same "
                                   "destination. One with stopped_after_figures has to be asked for in smaller parts.")
    return out
