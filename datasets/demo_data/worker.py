"""Fetch and prepare one sample dataset off the UI thread.

A thin ``QThread`` in the pane's usual shape (``datasets/validate/worker.py``) around ``make_compute.make``: everything the
page hears arrives through queued signals, and cancel is Qt's interruption flag, which the download looks at between network
reads and the prepare steps between files. Each way the work can end is named for the card: ``failed(state, reason)``.

A sample folder that is not ready (it has no ``demo.json``, which the prepare steps write last) is what a
preparation that never finished left behind: the app was closed or killed while it converted. It is the app's own,
so it is cleared before the next preparation rather than refused as a folder that already holds files.
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QThread, Signal

from datasets.demo_data import make_compute
from datasets.demo_data.catalogue import SampleEntry
from datasets.demo_data.make_compute import Prepare


class SampleWorker(QThread):
    """Downloads *sample*'s archive into *downloads* (when it has one), then calls *prepare* to make its dataset."""

    stage = Signal(str)
    progress = Signal(object, object)    # (bytes held, total bytes): Python ints, past 2**31
    logLine = Signal(str)
    succeeded = Signal(str)              # the sample's dataset folder
    failed = Signal(str, str)            # (FAILED, OFFLINE or CANCELLED, the reason in the card's words)

    def __init__(self, sample: SampleEntry, *, dest: Path, downloads: Path, prepare: Prepare,
                 samples_root: Path | None = None, parent=None) -> None:
        super().__init__(parent)
        self.sample = sample
        self._dest, self._downloads, self._prepare = Path(dest), Path(downloads), prepare
        #: The folder the samples live in: a not-ready sample folder inside it is cleared before preparing.
        self._root = Path(samples_root) if samples_root is not None else self._dest.parent
        self._last_mb = -1

    def _on_progress(self, done: int, total: int) -> None:
        mb = done // 1_000_000
        if mb != self._last_mb or done == total:   # a signal per megabyte, not per 64 KiB read
            self._last_mb = mb
            self.progress.emit(done, total)

    def run(self) -> None:  # noqa: D102 — QThread
        try:
            make_compute.make(
                self.sample, dest=self._dest, downloads=self._downloads, prepare=self._prepare, stage=self.stage.emit,
                progress=self._on_progress, say=self.logLine.emit, cancelled=self.isInterruptionRequested,
                samples_root=self._root)
        except make_compute.NotMade as exc:
            self.failed.emit(exc.state, str(exc))
        else:
            self.succeeded.emit(str(self._dest))
