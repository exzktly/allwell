"""Wires the Import Loose Folder page to its background worker.

Same shape as ``datasets.ome_import.controller.OmeImportController``.
"""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QObject, QTimer
from PySide6.QtWidgets import QMessageBox

from util.aw_safe import swallowed
from datasets.core.dataset_paths import shorten_headline
from datasets.import_loose.view import ImportLoosePage
from datasets.import_loose.import_loose_compute import unreadable_sentence
from datasets.import_loose.worker import ImageCheck, ImportLooseWorker
from datasets.core.tool_controller import DatasetToolController


#: How long the folder and the schema must have been still before the images are opened: a schema is typed.
_SETTLE_MS = 400


class ImportLooseController(DatasetToolController):
    """Behaviour for the Import Loose Folder feature."""

    _shutdown_label = "import-loose"
    _check_timer: QTimer | None = None      # none until the page is built

    def _request_worker_stop(self, worker) -> None:
        """This worker blocks inside the zipper subprocess's stdout read
        loop and never polls the interruption flag, so Qt's cooperative
        request is a no-op here; ``request_stop`` also signals the tracked
        child, which would otherwise outlive the app."""
        worker.request_stop()

    def __init__(
        self,
        *,
        on_open_in_analyze: Callable[[str], None] | None = None,
        on_add_to_queue: Callable[[str, dict], None] | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._on_open_in_analyze = on_open_in_analyze
        self._on_add_to_queue = on_add_to_queue
        self._worker: ImportLooseWorker | None = None
        self._last_result: tuple[bool, str, str] = (False, "", "")
        self._launch_source_root = ""

        self._image_check: ImageCheck | None = None
        self._check_due = False
        self._images: tuple = ()
        #: What was found of each image, by path, size and time, so that a changed schema opens none of them again.
        self._known_images: dict = {}
        self._check_timer = QTimer(self)
        self._check_timer.setSingleShot(True)
        self._check_timer.setInterval(_SETTLE_MS)
        self._check_timer.timeout.connect(self._check_images)

        self.page = ImportLoosePage()
        self.page.imagesFound.connect(self._on_images_found)
        self.page.runRequested.connect(self._on_run)
        self.page.queueRequested.connect(self._on_queue_requested)
        self.page.openInAnalyzeRequested.connect(self._on_open_in_analyze_requested)

    # ── the images, before a run ─────────────────────────────────────────────
    def _on_images_found(self, files: tuple) -> None:
        """Have *files* looked at: a damaged one is packed like any other, so the page says it while there is a choice."""
        self._stop_image_check()
        self._images = files
        if files:
            self.page.show_image_note(files, f"Checking that the {len(files)} image(s) can be read…")
            self._check_timer.start()

    def _check_images(self) -> None:
        self._check_due = True
        if self._image_check is not None:
            return      # one at a time: the end of the one that was stopped starts this one
        self._check_due = False
        check = self._image_check = ImageCheck(self._images, self._known_images, self)
        check.checked.connect(self._on_images_checked)
        check.finished.connect(self._on_check_finished)
        check.start()

    def _on_images_checked(self, files: tuple, bad: list) -> None:
        if not self.is_busy():     # drawing the readout would arm the buttons a run has locked
            self.page.show_image_note(files, unreadable_sentence(bad, self.page.filename_schema().split(":")))

    def _on_check_finished(self) -> None:
        check, self._image_check = self._image_check, None
        if check is not None:
            check.deleteLater()
        if self._check_due:
            self._check_images()

    def _stop_image_check(self) -> None:
        self._check_timer.stop()
        self._check_due = False
        if self._image_check is not None:
            self._image_check.requestInterruption()

    def _teardown(self) -> None:
        if self._check_timer is None:
            return      # the page was never built, so no image was looked at
        self._stop_image_check()
        if self._image_check is not None:
            self._image_check.wait(2000)

    def _on_run(self) -> None:
        if self.page.in_place() and not self._confirm_in_place():
            return
        self._launch()

    def _launch(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        # The run looks at the images itself.
        self._stop_image_check()
        self.page.show_image_note(self._images, "")
        self.page.clear_log()
        self.page.dashboard.reset()
        # The worker walks the folder itself before it reports its wells, which
        # on a large plate on a share is minutes of an empty grid under a
        # progress bar. The page has already scanned this folder with these
        # settings (a queued job's ``show_job`` does on the way in), so draw
        # those wells pending now; ``_on_wells_planned`` replaces them with the
        # run's own once the worker has them.
        seeded = self.page.scanned_wells()
        if seeded:
            self.page.dashboard.set_wells(seeded)
        self.page.dashboard.set_headline("Scanning…")
        self.page.dashboard.setVisible(True)
        self.page.set_running(True)
        # Captured at launch, not re-read from the page afterward — the
        # source field is locked for the run's duration (ImportLoosePage.set_running),
        # but _on_succeeded still needs the root this specific run actually
        # converted, not whatever the (now-unlocked) field holds once it fires.
        self._launch_source_root = self.page.source_path()

        worker = ImportLooseWorker(
            self._launch_source_root, self.page.destination_path(),
            filename_schema=self.page.filename_schema(),
            filename_sep=self.page.filename_sep(),
            in_place=self.page.in_place(),
            move_source_tifs=self.page.in_place(),
        )
        worker.logLine.connect(self.page.append_log)
        worker.wellsPlanned.connect(self._on_wells_planned)
        worker.wellStage.connect(self.page.dashboard.set_well_stage)
        worker.wellFraction.connect(self.page.dashboard.set_well_progress)
        worker.succeeded.connect(self._on_succeeded)
        worker.failed.connect(self._on_failed)
        worker.finished.connect(self._on_finished)
        self._start_worker(worker)

    # ── job queue ────────────────────────────────────────────────────────────
    def collect_spec(self) -> dict:
        return {
            "source": self.page.source_path(),
            "destination": self.page.destination_path(),
            "in_place": self.page.in_place(),
            "filename_schema": self.page.filename_schema(),
            "filename_sep": self.page.filename_sep(),
        }

    def _on_queue_requested(self) -> None:
        if self._on_add_to_queue is not None:
            self._on_add_to_queue("import_loose", self.collect_spec())

    def show_job(self, spec: dict) -> None:
        self.page.set_source_path(spec.get("source", ""))
        self.page.set_destination_path(spec.get("destination", ""))
        self.page.set_in_place(bool(spec.get("in_place", False)))
        self.page.set_filename_schema(spec.get("filename_schema", ""))
        self.page.set_filename_sep(spec.get("filename_sep", ""))

    def start_from_queue(self, spec: dict) -> None:
        """A queued in-place import proceeds without the interactive
        "this deletes your loose TIFs" confirmation — unattended by
        definition, same trade-off as the other tools' restart confirms."""
        self.show_job(spec)
        self._launch()

    def _on_wells_planned(self, wells: list) -> None:
        # Reset first: the plate may be holding the page's pre-run guess, and a
        # well only the guess had must not stay drawn. No well has reported
        # progress yet -- the worker plans before it writes anything.
        self.page.dashboard.reset()
        self.page.dashboard.set_wells(wells)
        self.page.dashboard.set_headline(f"Zipping {len(wells)} well(s)…")

    def _on_succeeded(self, dest_root: str, summary: str) -> None:
        self.page.append_log(f"✓ {summary}")
        # In-place mode's dest_root is "" (worker.py) -- shorten_headline
        # skips empty paths, so the launched source root covers that case's
        # own embedded path ("Grouped loose TIFs in <source> into...").
        self.page.dashboard.set_done(
            shorten_headline(summary, dest_root, self._launch_source_root), tooltip=summary)
        produced = dest_root
        if dest_root:
            self.page.show_open_in_analyze(dest_root)
        elif self.page.in_place():
            produced = self._launch_source_root
            self.page.show_open_in_analyze(produced)
            # The loose images in that folder are archives now, so there is
            # nothing left for a second run to group. Tell the page, or the
            # button stays armed and the next click trades this result for a
            # failure.
            self.page.mark_in_place_done()
        self._last_result = (True, summary, produced)

    def _on_failed(self, message: str) -> None:
        self.page.append_log(f"✗ {message}")
        if message.startswith("Cancelled"):
            self.page.dashboard.set_cancelled(message)
        else:
            self.page.dashboard.set_failed(message)
        self._last_result = (False, message, "")

    def _on_finished(self) -> None:
        self.page.set_running(False)
        ok, message, dataset_root = self._last_result
        self.page.revalidate_fields(ok=ok)
        self.page.refresh_readout()
        try:
            self.jobFinished.emit(ok, message, dataset_root)
        except Exception:
            swallowed()

    def _on_open_in_analyze_requested(self, dataset_root: str) -> None:
        if self._on_open_in_analyze is not None and dataset_root:
            self._on_open_in_analyze(dataset_root)

    def _confirm_in_place(self) -> bool:
        """Ask before the one action on this page that destroys anything.

        The page scanned this folder moments ago, so the dialog can say what it
        is about to act on rather than describing the operation in the
        abstract — the counts are the whole difference between "yes, that is my
        plate" and "wait, that is the wrong folder". The path goes on its own
        line (the house shape, ``core/tool_controller.py``) instead of being
        interpolated mid-sentence with ``!r``, where a long path made one very
        wide line wrapped in quotes.

        The left-alone note matters at exactly this moment: the readout says
        non-matching files are left where they are, and a user consenting to a
        delete should not have to remember that from another part of the page.
        """
        tail = ["The loose originals are deleted once each well is safely "
                "zipped. This can't be undone."]
        tail = [*self.page.image_notes(), *tail]
        note = self.page.unmatched_note()
        if note:
            tail.insert(0, note)
        folders = self.page.existing_folder_note()
        if folders:
            # The scope beyond the loose files. It goes first: it is the part
            # of the operation the counts above do not cover, and the part a
            # user reading "N file(s) into M well archive(s)" has no other way
            # to learn about before consenting to a delete.
            tail.insert(0, folders)
        answer = QMessageBox.question(
            self.page,
            "Group in place?",
            f"{self.page.confirm_counts()}directly in:\n\n"
            f"{self.page.source_path()}\n\n"
            + " ".join(tail),
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        return answer == QMessageBox.Yes

