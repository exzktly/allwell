"""Runs an Import Loose Folder conversion off the UI thread.

Same shape as ``datasets.concatenate.worker.ConcatenateWorker`` /
``datasets.subset.worker.SubsetWorker`` — the wells the scan already found
(``import_loose_compute.scan_folder``, run up front for the preview) are
reported once via ``wellsPlanned`` and then tracked one at a time via
``wellStage``, driving a per-well plate map instead of a plain progress bar.
"""

from __future__ import annotations

import threading

from PySide6.QtCore import QThread, Signal

from services.subprocess_kill import signal_subprocess
from datasets.core.cancellation import CancelledText, failure_message
from domain.unfinished_dataset import stopped_in_place
from util.aw_safe import swallowed
from datasets.import_loose import resume
from datasets.import_loose.apply import convert_in_place, convert_to_new_destination
from datasets.import_loose.import_loose_compute import scan_folder, unreadable_images, unreadable_sentence


class ImageCheck(QThread):
    """Opens every image of a folder that was picked and names the ones that are no whole TIFF, for the page to say."""

    checked = Signal(object, object)  # (the files it was given, [(name, what is wrong)])

    def __init__(self, files: tuple, known: dict, parent=None) -> None:
        super().__init__(parent)
        self._files, self._known = files, known

    def run(self) -> None:  # noqa: D401 — QThread entry point
        bad = unreadable_images(self._files, stop=self.isInterruptionRequested, known=self._known)
        if not self.isInterruptionRequested():
            self.checked.emit(self._files, bad)


class ImportLooseWorker(QThread):
    """Scans + converts a loose-TIF folder, streaming progress to the UI."""

    logLine = Signal(str)
    wellsPlanned = Signal(list)   # the wells this conversion will actually touch
    wellStage = Signal(str, str)  # (well, "writing"|"done")
    # (well, done, total) — sub-progress *within* one well, so its plate cell
    # can render as a filling dial instead of a flat "writing" until the whole
    # well lands. See datasets.core.containers.WellFraction.
    wellFraction = Signal(str, int, int)
    succeeded = Signal(str, str)  # (destination root — "" for in-place, summary)
    failed = Signal(object)

    def __init__(
        self, search_dir: str, dest_root: str, *, filename_schema: str,
        filename_sep: str, in_place: bool, move_source_tifs: bool = False,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._search_dir = search_dir
        self._dest_root = dest_root
        self._filename_schema = filename_schema
        self._filename_sep = filename_sep
        self._in_place = in_place
        self._move_source_tifs = move_source_tifs
        self._proc = None
        self._proc_lock = threading.Lock()

    def _track_proc(self, proc) -> None:
        with self._proc_lock:
            self._proc = proc

    def request_stop(self) -> None:
        """Signals both the QThread interruption flag (polled between wells
        by convert_to_new_destination's is_cancelled) and the tracked
        pipeline/well_plate_zipper.py subprocess convert_in_place shells out to for its
        in-place mode -- requestInterruption() alone is a no-op while run()
        is blocked inside that subprocess's stdout read loop, since nothing
        in the in-place path ever polls the interruption flag."""
        self.requestInterruption()
        with self._proc_lock:
            proc = self._proc
        signal_subprocess(proc)

    def run(self) -> None:  # noqa: D401 — QThread entry point
        if not self._in_place and stopped_in_place(self._search_dir):
            self.failed.emit(resume.STOPPED_COPY)
            return
        try:
            preview = scan_folder(
                self._search_dir, filename_schema=self._filename_schema,
                filename_sep=self._filename_sep, probe_pages=True, in_place=self._in_place,
            )
        except Exception as exc:  # pragma: no cover — defensive
            swallowed("import-loose scan")
            self.failed.emit(f"Unexpected error while scanning: {exc}")
            return
        if not preview.matched and not preview.can_run():
            self.failed.emit(
                "No files matched the filename schema — check the schema and "
                "separator against the actual filenames."
            )
            return

        if preview.problem():
            self.failed.emit(preview.problem())
            return

        self.wellsPlanned.emit(list(preview.wells))

        # The page says these before a run is started, but a queued run has no page in front of it and a person can start
        # one before the check has ended. Looked at here before an in-place run removes the originals.
        bad = unreadable_images(preview.files, stop=self.isInterruptionRequested)
        after = " ".join(filter(None, (unreadable_sentence(bad, preview.schema_fields, done=True), preview.twice_note(done=True))))
        for name, why in bad:
            self.logLine.emit(f"  {name} cannot be read: {why}")

        try:
            if self._in_place:
                summary = convert_in_place(
                    self._search_dir, filename_schema=self._filename_schema,
                    filename_sep=self._filename_sep,
                    move_source_tifs=self._move_source_tifs,
                    log=self.logLine.emit, progress=self.wellStage.emit,
                    sub_progress=self.wellFraction.emit,
                    proc_hook=self._track_proc, is_cancelled=self.isInterruptionRequested,
                )
                dest = ""
            else:
                summary = convert_to_new_destination(
                    self._search_dir, self._dest_root,
                    filename_schema=self._filename_schema,
                    filename_sep=self._filename_sep,
                    log=self.logLine.emit, is_cancelled=self.isInterruptionRequested,
                    progress=self.wellStage.emit,
                    sub_progress=self.wellFraction.emit,
                )
                dest = self._dest_root
        except ValueError as exc:
            self.failed.emit(failure_message(exc))
        except RuntimeError as exc:
            # request_stop() killing the tracked zipper subprocess surfaces
            # here as a nonzero-exit RuntimeError, not a clean cancellation.
            # It is reported as a stop, so the queue does not mark the job
            # FAILED, which would refuse a "retry all failed".
            if self._in_place and self.isInterruptionRequested():
                self.failed.emit(CancelledText("Cancelled — the zipper subprocess was stopped."))
            else:
                self.failed.emit(str(exc))
        except Exception as exc:  # pragma: no cover — defensive
            swallowed("import-loose convert")
            self.failed.emit(f"Conversion failed: {exc}")
        else:
            self.succeeded.emit(dest, f"{summary} {after}" if after else summary)
