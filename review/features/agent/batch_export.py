"""Make many figures of the open dataset in one go for an agent (service ``agent.batch_export``).

The figures are Batch Export's: each kind on each channel is one run of the page's own panel (``_batch_page``), into a new
folder of its own, so the files are the ones a person's export writes. A run is kept whole or not at all, as on the page; a
group with nothing to draw is left out and named.

Without a destination the figures go into Saved Plots alone: the run is then made in a temporary folder, because its tables say
which groups have no value. A figure is filed there as its picture. The gallery redraws a record as the plotting page's figure,
which for a batch's is another arrangement of the same numbers (``save_plot`` has the rule).

**Nothing is written over.** The destination is a new folder, or one with no file in it and none of the folders this request
makes. Every name, setting and check of the page is gone through for every run before the first file is written.

**A request ends before a client gives up on it.** Claude Desktop waits three minutes. A figure takes from a third of a
second to one and a half, so a request is refused above :data:`MAX_FIGURES` (fewer with a deck or Saved Plots), no run is
started after :data:`NO_NEW_RUN_S`, and one that is still going at :data:`STOP_S` is stopped. What was not made is listed so
that it can be asked for again, into the same destination. A job would need a second process with the dataset open again, which takes longer than most batches.
"""

from __future__ import annotations

import csv
import os
import re
import tempfile
import time
from pathlib import Path
from threading import Timer

from agent import open_windows
from agent.protocol import BatchExport, NanowellRules, Refused, jsonable, need
from domain.tp_match import tp_close
from review.core.lazy import lazy
from review.core.timepoint_sync import plottable_timepoints
from review.data.frame_load import phase_channel
from review.domain.plot_members import plot_replicate_sets_loaded
from review.domain.fold_change import fold_change_suffix_for
from review.domain.gating_state import CUT_SYMBOL
from review.domain.time_rescale import figure_timepoints_label, rescale_for, stated, why_not_a_filename_hour
from util.state_dir import gui_temp_dir

from ._batch_page import (
    MODES,
    BatchPage,
    Wanted,
    _channel_labels,
    batch_page,
    cut_where_the_page_does,
    groups_of_the_page,
    need_every_cutoff_used,
    need_kind,
)
from ._cell_rules import for_this_request
from ._cutoffs import own_cutoff, starting_cutoff
from ._draw_filters import NONE_SAVED, in_force
from ._draw_params import Offered, _check_groups, named_timepoints
from ._draw_values import _means
from .draw import _saved_gates, groups_of
from .export_report import refuse_among_raw_images
from .save_plot import file_figures, need_a_place

_numeric_variables = lazy("review.features.response.controller", "numeric_variables")
_needs_channel = lazy("review.features.nanowell._agent_batch", "needs_channel")

#: The most figures of one request: at a second each, two minutes. A deck or Saved Plots draws each twice more, and the slides are
#: made after the last figure, half a second each, in one piece that nothing can stop.
MAX_FIGURES, MAX_FIGURES_TWICE = 120, 60
#: Seconds after which no further run is started, and after which the one going is stopped before its next figure.
NO_NEW_RUN_S, STOP_S, STOP_BEFORE_A_DECK_S = 90.0, 140.0, 120.0
#: The one figure of a kind that draws every group together, when the request names none.
TOGETHER = "All groups"
#: Files a folder has without anybody having put them there.
_NOBODYS = {".DS_Store", "Thumbs.db", "desktop.ini"}


def batch_export(ctx, params: BatchExport) -> dict:
    started = time.monotonic()
    _check_shape(ctx, params)
    destination = _destination(ctx, params.destination) if params.destination is not None else None
    if params.saved_plots:
        need_a_place(ctx)
    wanted = _wanted(ctx, params)
    # Of the kinds that count cells: the others say what they are of in their own words.
    channels = list(dict.fromkeys(c for w in wanted if not w.mode.no_cells for c in (w.channel, w.channel_y) if c))
    lifted = [c for c, value in (params.cells.on_cutoffs if params.cells else {}).items() if value is None]
    with for_this_request(ctx, params.cells, channels), cut_where_the_page_does(ctx, lifted):
        cells = {c: _counted(ctx, c, c in lifted) for c in channels}
        batch = _Batch(ctx, params, wanted, cells, started)
        if destination is None:
            with tempfile.TemporaryDirectory(prefix="allwell_batch_", dir=str(gui_temp_dir())) as scratch:
                _check_every_run(ctx, params, wanted, Path(scratch))
                batch.make(_folders(Path(scratch), wanted))
        else:
            folders = _folders(destination, wanted)
            _check_every_run(ctx, params, wanted, destination)
            there = destination.exists()
            try:
                batch.make(folders)
            finally:
                _remove_if_empty(destination, there)
        runs, not_made, left = batch.runs, batch.not_made, batch.left
    if not runs and not left:
        raise Refused(f"No figure could be made, and nothing was written. {_first(not_made)}.")
    return jsonable(_answer(ctx, params, destination, wanted, cells, runs, not_made, left))


def _counted(ctx, channel: str, lifted: bool) -> dict:
    """The gates and cutoffs in force for *channel*. With none saved the page cuts it at the value All-Well starts it at."""
    said = in_force(ctx, _saved_gates(ctx), channel)
    starts_at = starting_cutoff(ctx, channel)
    # A start at 0 cuts nothing, and the page draws no share of it.
    if lifted or not starts_at or ctx.state.cell_gating.use_scatter_thresh or own_cutoff(ctx, channel) is not None:
        return said
    none = (NONE_SAVED, f"This dataset has no ON cutoff saved for {channel}, so none was applied.", f"No ON cutoff was applied for {channel}.")
    words = [w for w in said["in_words"] if w not in none]
    return {**said, "on_cutoff": starts_at, "on_cutoff_is_the_starting_one": True, "in_words": [
        *words, f"A cell is ON when its {channel} is {CUT_SYMBOL} {starts_at:g}, where All-Well starts: no ON cutoff is saved for {channel}."]}


# ── the request ────────────────────────────────────────────────────────────

def _check_shape(ctx, params: BatchExport) -> None:
    if ctx.features.get("Batch Export") is None:
        raise Refused("This build of All-Well has no Batch Export.")
    if not params.kinds:
        raise Refused(f"kinds is empty. Available: {', '.join(MODES)}.", list(MODES))
    for what, given in (("kinds", params.kinds), ("channels", params.channels), ("figures", [f.name for f in params.figures])):
        if twice := next((v for v in given if given.count(v) > 1), None):
            raise Refused(f"{what} has {twice!r} more than once.")
    if params.destination is None and not params.saved_plots:
        raise Refused("Say where the figures go: give destination, a folder, or saved_plots true.")
    if params.deck and params.destination is None:
        raise Refused("A deck is a file, so it needs destination.")
    modes = {kind: MODES[kind] for kind in params.kinds}
    for kind in modes:
        need_kind(ctx, kind)
    apart = " Ask for it in a request of its own." if len(modes) > 1 else ""
    for kind, mode in modes.items():
        if params.timepoints_h and mode.no_timepoints:
            raise Refused(f"{kind} does not use timepoints_h: {mode.no_timepoints}. Leave it out.{apart}")
        if params.replicate_unit is not None and mode.no_replicate_unit:
            raise Refused(f"{kind} does not use replicate_unit: {mode.no_replicate_unit}. Leave it out.{apart}")
        if params.cells is not None and mode.no_cells:
            raise Refused(f"{kind} does not use cells: {mode.no_cells}. Leave it out.{apart}")
        if mode.no_saving and (params.deck or params.saved_plots):
            raise Refused(f"{kind} goes into no deck and not into Saved Plots: {mode.no_saving}.{apart}")
        if mode.needs_variable and params.variable is None:
            raise Refused(f"{kind} needs variable, the numeric sample variable on its x axis.")
    if params.variable is not None and not any(m.needs_variable for m in modes.values()):
        raise Refused("Only Response Curves uses variable, a sample variable on its x axis. Leave it out.")
    if params.rules is not None and "Nanowells" not in modes:
        raise Refused("Only Nanowells uses rules, which say which nanowells are used. Leave them out.")
    if params.channel_y is not None and not any(m.two_channels for m in modes.values()):
        raise Refused(f"{' and '.join(modes)} {'does' if len(modes) == 1 else 'do'} not use channel_y: each figure is of one "
                      "channel. Leave it out.")
    _check_groups(params.groups)


def _wanted(ctx, params: BatchExport) -> list[Wanted]:
    """Every run of the request, in the order asked, with its names settled."""
    offered = list(_channel_labels(ctx))
    for kind in params.kinds:
        for channel in params.channels if kind != "Nanowells" else ():       # whose tables say what was measured
            need(channel, _image_channels(ctx) if kind == "Segmentation (side views)" else offered, f"channel for {kind}")
    if params.channel_y is not None:
        need(params.channel_y, offered, "channel_y")
    wells = sorted(ctx.state.dataset.well_paths or {})
    for group in params.groups:
        for well in group.wells:
            need(well, wells, f"well in group {group.name!r}")
    given = {f.name: list(f.groups) for f in params.figures}
    of_the_page, groups = groups_of_the_page(ctx) if not params.groups and not given else ({}, {})
    if not of_the_page:
        groups = dict(groups_of(ctx, params.groups, "Bar Plots"))
    own = {rs.name: list(rs.wells) for rs in plot_replicate_sets_loaded(ctx)}
    # The dataset's own groups, named or not, are drawn as they are there: their colours, and their control.
    new = bool(params.groups) and any(own.get(name) != wells for name, wells in groups.items())
    _check_figures(given, groups)
    timepoints = every = plottable_timepoints(ctx)
    if params.timepoints_h:
        timepoints = named_timepoints(params.timepoints_h, Offered(
            channels=[], wells=[], timepoints=every, variables=[],
            known_hour=lambda h: why_not_a_filename_hour(h, every, rescale_for(ctx.state.plot))))
    variable = ""
    if params.variable is not None:
        numeric = {v.name: v.id for v in _numeric_variables(ctx)}
        variable = numeric[need(params.variable, sorted(numeric), "numeric variable")]
    out, tables = [], {}
    for kind in params.kinds:
        figures = given or of_the_page or ({TOGETHER: list(groups)} if MODES[kind].together else {name: [name] for name in groups})
        channels = params.channels or [_channel_of_the_page(ctx, kind)]
        on_y = (params.channel_y or _second_channel(ctx)) if MODES[kind].two_channels else None
        for channel in _nanowell_channels(params, channels) if kind == "Nanowells" else channels:
            out.append(Wanted(kind, figures, groups, list(timepoints), channel, on_y,
                              params.replicate_unit, dict(params.settings), variable if MODES[kind].needs_variable else "",
                              params.rules or NanowellRules(), new, bool(of_the_page), tables))
    return out


def _check_figures(given: dict[str, list[str]], groups: dict[str, list[str]]) -> None:
    for name, on_it in given.items():
        if not name.strip() or not on_it:
            raise Refused(f"A figure needs a name and at least one group; {name!r} has {len(on_it)}.")
        for group in on_it:
            need(group, groups, f"group in figure {name!r}")
        if len(set(on_it)) < len(on_it):
            raise Refused(f"Figure {name!r} names a group more than once.")


def _channel_of_the_page(ctx, kind: str) -> str:
    """The channel the page's *kind* begins on: the app's own where the list has it, else the first of the list, which is
    also the x axis the scatter kinds begin on."""
    state = ctx.state.channel
    if kind == "Segmentation (side views)":
        names, own = {c: c for c in _image_channels(ctx)}, state.active_image_channel
    else:
        names, own = _channel_labels(ctx), state.active_channel
    first = next(iter(names))
    return first if MODES[kind].two_channels else next((name for name, label in names.items() if own in (name, label)), first)


def _second_channel(ctx) -> str:
    """The y axis the page's scatter kinds begin on: the second channel of their list, or the only one."""
    return list(_channel_labels(ctx))[:2][-1]


def _image_channels(ctx) -> list[str]:
    channel = ctx.state.channel
    return [c for c in dict.fromkeys((*channel.fluor_channels, *channel.smfish_channels,
                                      phase_channel(ctx.state.dataset.pipeline_info))) if c]


def _nanowell_channels(params: BatchExport, channels: list[str]) -> list[str]:
    """The channels to make the nanowells' metrics in, or one run of none for metrics that are measured in no channel."""
    metrics = params.settings.get("nw_metrics", ["n"])
    if any(_needs_channel(m) for m in (metrics if isinstance(metrics, list) else [metrics])):
        return channels
    if params.channels and len(params.kinds) == 1:
        raise Refused("None of these nanowell metrics is measured in a channel, so channels does not apply. Leave it out, or "
                      "give nw_metrics in settings one that is, such as signal.")
    return [""]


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
        words = [run.mode.key, *([run.channel] if run.channel else []), *(["vs", run.channel_y] if run.channel_y else [])]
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
    twice = params.deck or params.saved_plots
    most = MAX_FIGURES_TWICE if twice else MAX_FIGURES
    if figures > most:
        raise Refused(f"This is {figures} figures, and one request {'with a deck or Saved Plots ' if twice else ''}makes at most "
                      f"{most}. Ask for it in parts, by kind, channel or timepoint, into the same destination. Nothing was written.")
    need_every_cutoff_used(params.cells, used)


class _Batch:
    """The runs of a request, one after the other: what was made, what could not be, and what there was no time for."""

    def __init__(self, ctx, params: BatchExport, wanted: list[Wanted], cells: dict, started: float) -> None:
        self.ctx, self.params, self.wanted, self.cells, self.started = ctx, params, wanted, cells, started
        self.runs: list[dict] = []
        self.not_made: list[dict] = []
        self.left: list[dict] = []

    def make(self, folders: list[Path]) -> None:
        for run, folder in zip(self.wanted, folders, strict=True):
            if self._seconds() > NO_NEW_RUN_S:
                self.left.append(_name(run))
                continue
            try:
                with batch_page(self.ctx, run) as page:
                    self._make_one(page, folder)
            except Refused as exc:          # the others are made, so the answer has to be of them too
                self._not_made(run, str(exc))

    def _seconds(self) -> float:
        return time.monotonic() - self.started

    def _not_made(self, run: Wanted, *reasons: str) -> None:
        self.not_made += [{**_name(run), "reason": reason} for reason in reasons]

    def _make_one(self, page: BatchPage, folder: Path) -> None:
        run, captures = page.wanted, []
        timer = Timer(max((STOP_BEFORE_A_DECK_S if self.params.deck else STOP_S) - self._seconds(), 0.0), lambda: _stop(self.ctx))
        timer.daemon = True
        timer.start()
        try:
            ended = page.run(str(folder), deck=self.params.deck, describe=lambda figure: self._caption(page, figure),
                             take_captures=captures.extend if self.params.saved_plots else None)
        finally:
            timer.cancel()
            _remove_if_empty(folder, was_there=False)
        outcome = ended.outcome
        if outcome.cancelled:
            self.left.append({**_name(run), "stopped_after_figures": outcome.figures})
            return
        self._not_made(run, *outcome.skipped, *outcome.errors, *ended.notes)
        if outcome.failure:
            self._not_made(run, outcome.failure.strip().splitlines()[-1])
        if not outcome.committed:
            if outcome.errors or outcome.failure:
                self._not_made(run, "The other figures of this kind and channel were not kept: All-Well keeps an export whole or "
                                    "not at all.")
            return
        made = _made(page, folder, ended.figures, kept=self.params.destination is not None)
        if self.params.saved_plots:
            made["saved_plots"] = self._saved(page, made, ended.figures, captures)
        if made["saved_plots"] if self.params.destination is None else True:
            self.runs.append(made)

    def _saved(self, page: BatchPage, made: dict, figures: list[tuple[str, str, str]], captures: list) -> dict[str, dict]:
        """``{figure: {id of its saved plot: title}}``."""
        run = page.wanted
        if len(captures) != len(figures) or not all(png for _title, _said, png, _svg in captures):
            self._not_made(run, "Not every figure could be kept as a picture, so none of these was put in Saved Plots.")
            return {}
        try:
            records = file_figures(self.ctx, [
                {"tab": page.panel._SOURCE_TAB, "title": f"{title} — {made['property']} of {run.channel}" if run.channel else title,
                 "png_bytes": png, "svg_bytes": svg, "params": {}, "thresholds": {}, "panel_only": True,
                 "summary": said}
                for title, said, png, svg in captures])
        except Refused as exc:
            self._not_made(run, f"Not put in Saved Plots: {exc}")
            return {}
        out: dict[str, dict] = {}
        for (figure, _title, _name), record in zip(figures, records, strict=True):
            out.setdefault(figure, {})[record.id] = record.title
        return out

    def _caption(self, page: BatchPage, figure: str) -> str:
        """What stands beside *figure* on a slide and in Saved Plots: what it shows, and which cells are counted."""
        run = page.wanted
        of = " against ".join(c for c in (run.channel, run.channel_y) if c)
        said = [f"{run.kind}: {_property(page)}{f' of {of}' if of else ''}",
                "Groups " + "; ".join(f"{g} ({', '.join(run.groups[g])})" for g in run.figures[figure]),
                f"Shown: {_value_is(page)}"]
        for channel in (run.channel, run.channel_y):
            if channel in self.cells and not run.mode.no_cells:
                said += [words for words in self.cells[channel]["in_words"] if words not in said]
        if page.plate is not None:
            rules = page.plate.rules_said()
            said.append("Nanowells used: " + " and ".join(
                [text for kind in ("page", "request") if (rule := rules[kind]) and rule.get("applied", True)
                 for text in rule["conditions"]] + [text for rule in rules["saved"] for text in rule["conditions"]]))
        return " ".join(part if part.endswith(".") else f"{part}." for part in said)


def _stop(ctx) -> None:
    run = ctx.runtime.batch_export.active_run
    if run is not None:
        run.cancel()


def _name(run: Wanted) -> dict:
    return {"kind": run.kind, "channel": run.channel or None, **({"channel_y": run.channel_y} if run.channel_y else {})}


# ── saying what was made ───────────────────────────────────────────────────

def _made(page: BatchPage, folder: Path, figures: list[tuple[str, str, str]], *, kept: bool) -> dict:
    """One run, read from its folder and from the page that made it. Of a folder that is not *kept* no file is named."""
    files, kind = sorted(os.listdir(folder)), page.wanted.kind
    gone = [name for _group, _title, name in figures if name not in files]
    if gone:
        raise RuntimeError(f"{folder} lacks {', '.join(gone)}, which its run says it wrote")
    tables = [name for name in files if name.endswith(".csv") and not name.endswith("_cells.csv")]
    beside = {name: table for _g, _t, name in figures if (table := Path(name).with_suffix(".csv").name) in tables}
    others = [name for name in tables if name not in beside.values()]           # of more than one figure each
    called = {name: name if kept else title for _g, title, name in figures}
    out = {**_name(page.wanted), "property": _property(page), "value_is": _value_is(page), "figures_made": len(figures),
           "settings_in_force": page.said(), "saved_view_in_force": page.in_force,
           "saved_view_not_in_a_batch": page.not_drawn, "saved_properties_in_force": page.style}
    if kept:
        out |= {"folder": str(folder), "files": _files(figures), "table_columns": _columns(folder / tables[0]) if tables else []}
        if others:
            out["tables"] = others
        if cells := sum(name.endswith("_cells.csv") for name in files):
            out["tables_of_every_cell"] = cells
        if decks := [name for name in files if name.endswith(".pptx")]:
            (out["deck"],) = decks
    if not others and (without := [called[name] for name in called if name not in beside]):
        out["figures_without_a_table"] = without
    absent, at_hours = {}, {}
    for group, _title, name in figures:
        if name not in beside:
            continue
        none, partly = _without_a_value(folder / beside[name], {g: page.wanted.groups[g] for g in page.wanted.figures[group]},
                                        page.wanted.timepoints, page.spans())
        absent |= {called[name]: none} if none else {}
        at_hours |= {called[name]: partly} if partly else {}
    if kind == "Nanowells":
        absent = _groups_without_a_nanowell(folder, others, page)
        out["nanowells"] = page.plate.said()
    if kind == "Segmentation (side views)":
        flat = [row for table in others for row in _rows(folder / table) if not row["file"]]
        if flat:
            out["fields_of_one_plane_not_drawn"] = len(flat)
    if absent:
        out["groups_with_no_value"] = absent
    if at_hours:
        out["timepoints_with_no_value"] = at_hours
    return out


def _rows(table: Path) -> list[dict]:
    with open(table, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def _without_a_value(table: Path, groups: dict[str, list[str]], timepoints: list[float],
                     spans: bool) -> tuple[list[str], dict[str, list[float]]]:
    """Of the *groups* (``{name: wells}``) of a figure: those it shows nothing of, and ``{name: hours}`` for those it shows only
    at some of its timepoints: all of *timepoints* for one that *spans* them. Such a figure has no point there and does not say so."""
    rows = _rows(table)
    value = next((c for c in (rows[0] if rows else ()) if c in ("x", "y") or c.startswith("mean_")), "")
    time = next((c for c in (rows[0] if rows else ()) if c in ("timepoint_h", "timepoint")), "")
    shown: dict[str, set[float]] = {}
    for row in rows:
        if row.get(value):
            # Aggregate's label is the group's name and its timepoint. With the replicates not pooled a member is a well.
            who = row["member"] if "member" in row else row["label"].rpartition(" (")[0]
            shown.setdefault(who, set()).add(float(row[time]))
    hours = {float(row[time]) for row in rows if row.get(time)}
    if spans or len(hours) > 1:
        hours = set(timepoints)
    none, partly = [], {}
    for name, wells in groups.items():
        at = set().union(*(shown.get(who, ()) for who in (name, *wells)))
        if not at:
            none.append(name)
        elif missing := sorted(h for h in hours if not any(tp_close(h, t) for t in at)):
            partly[name] = missing
    return none, partly


def _groups_without_a_nanowell(folder: Path, tables: list[str], page: BatchPage) -> dict[str, list[str]]:
    """``{figure, metric: groups with no nanowell used in it}``, from the summary beside each figure's files. A metric none was
    used in has no row at all."""
    wanted = page.wanted
    used: dict[tuple[str, str], set[str]] = {}
    for row in (r for table in tables for r in _rows(folder / table)):
        if row.get("n_used") not in (None, "", "0"):
            used.setdefault((row["group"], row["requested_metric"]), set()).add(row["well"])
    return {f"{figure}, {metric}": none for figure, on_it in wanted.figures.items() for metric in page.metrics()
            if (none := [g for g in on_it if not used.get((figure, metric), set()) & set(wanted.groups[g])])}


def _files(figures: list[tuple[str, str, str]]) -> dict[str, list[str]]:
    """``{figure: its files}``: many files are named once each, and by the figure they are of."""
    out: dict[str, list[str]] = {}
    for group, _title, name in figures:
        out.setdefault(group, []).append(name)
    return out


def _property(page: BatchPage) -> str:
    metrics = page.metrics()
    if page.wanted.kind == "Nanowells":
        return ", ".join(metrics)
    return metrics[0] if len(set(metrics)) == 1 else " against ".join(metrics)


def _value_is(page: BatchPage) -> str:
    kind, ctx = page.wanted.kind, page.ctx
    if kind == "Nanowells":
        return "one value per nanowell; the table sums them up by well, which is the replicate"
    if kind == "Segmentation (side views)":
        return ("an image of one field, in the measured plane or the maximum over the planes, with the maximum over the field seen "
                "from two sides. All of one channel have one brightness window, which the table gives: the one saved on the Segmentation "
                "page, else the first field's own")
    if kind == "Scatter Plot (cells)":
        return "one point per cell"
    if kind == "Scatter Plot (aggregate)":
        said = [_means(ctx, "Scatter Plot", col)["value_is"] for col in page.columns()]
        return "one point per group and timepoint: " + (said[0] if len(set(said)) == 1 else f"x is {said[0]}. y is {said[1]}")
    # The page's bars have the error band that lines have, SEM or SD, whatever the Bar tab's own choice.
    said = _means(ctx, "Line Graphs" if kind == "Bar Plots" else kind, page.columns()[0])["value_is"]
    if kind == "Response Curves":
        return said + (f". The figure and its table both give them as {of}" if (of := fold_change_suffix_for(ctx, "response").strip()[1:-1]) else "")
    return said + (f". The figure shows them as a fold change {of}, which the table has in columns of its own"
                   if (of := _fold_change(page)) else "")


def _fold_change(page: BatchPage) -> str:
    """What the figures' values are divided by, or have taken off, or ``""``: the saved view's or the request's choice."""
    if page.wanted.kind not in ("Bar Plots", "Line Graphs"):
        return ""
    fold = page.panel._fc_state()
    against = [f"against {fold.control.display_name if not fold.per_member else 'a control for each group'}"] if fold.vs_control_on and (
        fold.per_member or fold.control is not None) else []
    return " and ".join([*against, *(["against the baseline timepoint"] if fold.vs_t0_on else [])])


def _columns(table: Path) -> list[str]:
    with open(table, newline="", encoding="utf-8") as fh:
        return next(csv.reader(fh), [])


def _first(not_made: list[dict]) -> str:
    said = [f"{row['kind']} of {row['channel']}: {row['reason']}" for row in not_made]
    return "; ".join(said[:5]) + (f"; and {len(said) - 5} more" if len(said) > 5 else "")


def _note(params: BatchExport, wanted: list[Wanted]) -> str:
    said = []
    if params.destination is not None:
        said.append("files are by figure; where a file is of one timepoint its name ends in it.")
        if any(not w.mode.no_cells for w in wanted):
            said.append("The .csv of the same name beside each figure has the numbers drawn on it, read from the same cells.")
        said.append("An empty cell of a table was not computed; it is not zero.")
    if params.saved_plots:
        said.append("In Saved Plots each figure is the picture made here, which its Restore does not draw again; draw_plot and "
                    f"save_plot save one that it does. {open_windows.SAVED}")
    return " ".join([*said, "For a number in the conversation use draw_plot."])


def _once(rows: list, what: str) -> dict | list | None:
    """What every run says the same, once; or ``None`` when they differ and each keeps its own."""
    said = [row[what] for row in rows]
    if not said or any(s != said[0] for s in said):
        return None
    for row in rows:
        del row[what]
    return said[0]


def _answer(ctx, params: BatchExport, destination: Path | None, wanted: list[Wanted], cells: dict, runs: list[dict],
            not_made: list[dict], left: list[dict]) -> dict:
    timepoints, rescale = wanted[0].timepoints, rescale_for(ctx.state.plot)
    corrected = stated(timepoints, rescale)
    out = {
        "destination": str(destination) if runs and destination is not None else None,
        "figures_made": sum(run["figures_made"] for run in runs),
        "all_made": not not_made and not left,
        "not_made": not_made,
        "not_started_for_want_of_time": left,
        "runs": runs,
        "groups": [{"name": name, "wells": wells} for name, wells in wanted[0].groups.items()],
        "figures": [{"name": name, "groups": groups} for name, groups in wanted[0].figures.items()]
        if params.figures or wanted[0].of_the_page else None,
        "figures_are": "the export groups saved on the Batch Export page" if wanted[0].of_the_page else None,
        "timepoints_h": timepoints if any(not w.mode.no_timepoints or w.kind == "Line Graphs" for w in wanted) else None,
        "time_correction": corrected and {**corrected, "words_for_a_person": figure_timepoints_label(timepoints, rescale),
                                          "figures_print": {w.kind: w.mode.prints for w in wanted},
                                          "tables_and_file_names_have": "timepoint_h"},
        "replicate_unit": None if all(w.mode.no_replicate_unit for w in wanted) else (
            params.replicate_unit or ("field" if ctx.state.plot.use_fov_replicates else "well")),
        "cells_counted": cells,
        "note": _note(params, wanted),
    }
    for what in ("settings_in_force", "saved_view_in_force", "saved_view_not_in_a_batch",
                 "saved_properties_in_force"):
        if (said := _once(runs, what)) is not None:
            out[what] = said
    plates = [run for run in runs if "nanowells" in run]
    if (said := _once(plates, "nanowells")) is not None:
        out["nanowells"] = said
    if left:
        out["to_make_the_rest"] = ("Ask again for only the kinds and channels in not_started_for_want_of_time, with the same "
                                   "destination. One with stopped_after_figures has to be asked for in smaller parts.")
    return out
