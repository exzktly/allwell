"""``agent.save_spot_counts``: the smFISH page's *Apply global threshold*, for an agent.

It is the page's own worker (``worker.apply_global_threshold_async``): every field of every well is counted, and the counts are
written into the run's own table of each well, over the counts that are there. The threshold is then saved as the page saves it.
Without the person's approval it writes nothing and answers what it would write (:func:`_planned`).

The worker holds the dataset's files closed, so exactly those tables and the sidecar are let through.

The counting may take longer than a request can wait. It is then given up before anything is written, and never after: a table
half done, or wells counted at two thresholds, is not left behind by a clock (:class:`_Clock`).
"""

from __future__ import annotations

import csv
import threading
import time
from pathlib import Path

from agent import open_windows, plans
from agent.protocol import Refused, SaveSpotCounts, jsonable
from review.data import mask_source
from review.data.dataset_dims import dataset_is_volume
from review.persistence import smfish as saved
from review.persistence._io import writes_allowed
from util.csv_gz import is_gz_csv_name, open_csv_text

from . import tab_view
from ._agent_page import AskedPage
from .worker import apply_global_threshold_async

#: How long the counting may take. A client waits 180 s for an answer, and the tables are written after it.
COUNT_S = 90.0
#: The most bytes of tables written in one request: 154 MB took 9 s to read and write. A compressed table counts as three times its size.
MAX_TABLE_BYTES = 400_000_000
_ON_THE_PAGE = "The person can do it on the smFISH page in All-Well: Apply global threshold."


class _Clock:
    """The worker's cancel event and progress callback in one. It is set once the time has passed, unless the writing has begun."""

    def __init__(self, seconds: float) -> None:
        self._until, self._lock = time.monotonic() + seconds, threading.Lock()
        self._writing = self.gave_up = False
        self._starts = 0
        self.counted = 0

    def progress(self, done: int, _total: int) -> None:
        """The worker starts from 0 twice: for the counting, then for the writing."""
        with self._lock:
            self._starts += done == 0
            if self._starts < 2:
                self.counted = done
            elif not self.gave_up:
                self._writing = True

    def is_set(self) -> bool:
        with self._lock:
            if not self._writing and time.monotonic() >= self._until:
                self.gave_up = True
            return self.gave_up

    def left(self) -> float:
        return max(0.0, self._until - time.monotonic())


def save_spot_counts(ctx, params: SaveSpotCounts) -> dict:
    """Count every well at the threshold and save it, or :class:`Refused` with nothing changed. Unapproved: what would be written."""
    page = AskedPage(ctx)
    channel = page.choose_channel(params.channel).lower()
    sm, own = page.state.smfish, page.runtime.smfish
    sm.threshold = f"{params.threshold:.12g}"
    threshold, before = tab_view._smfish_get_threshold(page), page.saved_threshold()
    tables = {well: Path(path) for well, path in ctx.state.dataset.well_paths.items()}
    wells = sorted(set(own.well_to_zip) & set(tables))
    _refuse_first(ctx, page, tables, wells)
    open_windows.refuse_if_open(Path(ctx.state.dataset.data_dir))
    stamps = {w: _stamp(tables[w]) for w in wells}
    column = f"{channel}_smfish_count"
    had = [w for w in wells if column in _header(tables[w])]
    also = f"{channel}_smfish_spots3d" if dataset_is_volume(page) else None
    planned = _planned({
        "folder": str(ctx.state.dataset.data_dir), "channel": channel, "threshold": threshold, "threshold_before": before,
        "column": column, "also": also, "wells_to_write": wells, "wells_with_counts": had,
        "wells_without_images": sorted(set(tables) - set(wells)), "undo": _undo(channel, before, had)}, tables, stamps)
    if not params.approved:
        return planned
    if planned["plan_id"] != params.plan_id:
        raise Refused("What would be written is not what the person approved: the threshold, the tables or the counts in them have "
                      "changed since. Nothing was written. Call save_spot_counts again, so that they are asked about it as it is now.")
    sidecar = saved._resolve_pipeline_info_path(Path(ctx.state.dataset.data_dir))
    clock, told, written = _Clock(COUNT_S), [], []
    ctx.persistence.flush_all()         # a save still waiting meets the closed files, not the opening below
    open_windows.refuse_if_open(Path(ctx.state.dataset.data_dir))
    with writes_allowed(sidecar, *(tables[w] for w in wells)):
        thread = apply_global_threshold_async(
            out_dir=own.out_dir, well_to_zip={w: own.well_to_zip[w] for w in wells}, channel=channel, threshold=threshold,
            classifier=own.classifier, fov_tp_extractor=own.fov_tp_extractor, status_cb=lambda _text: None, done_cb=told.append,
            progress_cb=clock.progress, cancel_event=clock, expected_data_dir=own.out_dir, well_to_csv=tables,
            volume=dataset_is_volume(page))
        thread.join(clock.left())
        if clock.is_set():
            raise Refused(f"Counting {len(wells)} wells takes longer than one request can wait: {clock.counted} were done after "
                          f"{COUNT_S:g} s. Nothing was written. {_ON_THE_PAGE}")
        thread.join()
        written = [w for w in wells if _stamp(tables[w]) != stamps[w]]
        if written:
            saved.save_threshold(ctx, channel, threshold)
    if not written:
        raise Refused(f"No table was written, so nothing changed. All-Well says: {' '.join(told)}")
    tab_view._smfish_refresh_app_cache(ctx)
    return jsonable({
        "channel": channel, "threshold": threshold, "threshold_before": before, "column": column,
        "also": also, "wells_written": written,
        "wells_not_written": [w for w in wells if w not in written],
        "wells_without_images": planned["wells_without_images"],
        "all_well_says": told[-1] if told else "", "undo": planned["undo"], "windows": open_windows.SAVED})


def _planned(asked: dict, tables: dict[str, Path], stamps: dict[str, tuple[int, int]]) -> dict:
    """*asked* with the ``plan_id`` it is approved by: of all the form shows, and of each table as it is now."""
    held = {w: [str(tables[w]), *stamp] for w, stamp in stamps.items()}
    return jsonable({**asked, "plan_id": plans.plan_id({"work": "save_spot_counts", "tables": held, **jsonable(asked)})})


def _refuse_first(ctx, page: AskedPage, tables: dict[str, Path], wells: list[str]) -> None:
    """Everything that would keep the request from ending in time or from being right, before a file is touched."""
    if not wells:
        raise Refused("No well of this dataset has both a table and saved images, so there is nothing to count.")
    for well in wells:
        page.state.selection.selected_wells = {well}
        page.refuse_another_channels_image()
    edited = mask_source.edited_wells(ctx, wells)
    if edited:
        raise Refused(f"Cells of {', '.join(edited)} were corrected by hand, and their spots are counted again from the raw images, "
                      f"which one request cannot wait for. Nothing was changed. {_ON_THE_PAGE}")
    size = sum(tables[w].stat().st_size * (3 if is_gz_csv_name(tables[w].name) else 1) for w in wells)
    if size > MAX_TABLE_BYTES:
        raise Refused(f"The tables of this dataset hold {size / 1e6:,.0f} MB, and writing more than {MAX_TABLE_BYTES / 1e6:,.0f} MB "
                      f"takes longer than one request can wait. Nothing was changed. {_ON_THE_PAGE}")


def _header(path: Path) -> list[str]:
    with open_csv_text(path) as table:
        return [name.lower() for name in next(csv.reader(table), [])]


def _stamp(path: Path) -> tuple[int, int]:
    held = path.stat()
    return held.st_ino, held.st_mtime_ns


def _undo(channel: str, before: float | None, had: list[str]) -> str:
    if not had:
        return f"There were no spot counts of {channel}. These columns stay: no request takes them out again."
    if before is None:
        return "The counts there before were made with a threshold the dataset does not record, so they cannot be brought back."
    return f"save_spot_counts with the threshold {before:g} counts every well again as it was."
