"""The Sample Data page's controller: one sample's work at a time, each card's state, and the hand-off to Analyze.

The main button of a card does what its state says (``card_compute.card_state``): it downloads and prepares the
sample and then hands it to Analyze, or, once the sample is ready, hands it over at once. The hand-off is
``DatasetsTab._open_in_analyze(folder, preset, settings_source="the sample “<title>”")``, the same route every
Datasets tool uses, with the catalogue entry's ``preset`` (a ``pipeline_info``-shaped ``{"execution_options": …}``)
as the settings. A sample with no preset yet is handed over as a folder alone, and its button says *Open in Analyze*.

Where things are kept: each sample's dataset in ``<samples root>/<id>``, the downloaded archives in
``<samples root>/downloads`` (``$ALLWELL_PUBLIC_DATA_DIR`` when set, as ``util.public_data.cache_dir`` reads it), the
samples root being ``util.state_dir.gui_state_dir()/"samples"``. *Delete* removes the sample's folder, results and
all, and its downloaded files through ``util.public_data.remove``; it is refused, with the reason on the card, while
a pipeline is writing into the sample's results folder (``pipeline.suspend.live_pipeline_pid``), since an Analyze
run started from the hand-off is not this page's to stop.

The converters are passed in (``converters``) by ``datasets/tab.py``, because a Datasets tool imports no other tool
(ARCHITECTURE §6b): ``{"loose": convert_to_new_destination}``. A
sample whose converter is missing stays on the page, disabled, with the reason.

After a run the card shows the diagnostic of ``check_compute.check_result``, checked off the UI thread against the
folder Analyze writes the sample's results to (the input planner's output folder, ``<sample>/out``), whenever the
page is shown. Each check carries the sample's generation, which a new preparation and a delete move on, so a check
that was already running when the sample changed is dropped when it lands, as is any check landing after the page
was torn down. *tracking_problem* is Analyze's own answer to "what stops tracking on this computer" for a sample's own
settings (its ``execution_options``, never the form's), so a sample
whose settings track cells says so before anything runs (ruling S3).
"""
from __future__ import annotations

import copy
import logging
from collections.abc import Callable, Mapping
from pathlib import Path

from core.worker_bridge import run_off_thread
from datasets.core.tool_controller import DatasetToolController
from datasets.demo_data import card_compute, catalogue, check_compute, demo_data_compute, synthetic_compute
from datasets.demo_data.card_compute import FAILED, OFFLINE, sample_dir
from datasets.demo_data.view import SampleDataPage
from datasets.demo_data.worker import CANCELLED, SampleWorker
from util import public_data
from util.aw_safe import swallowed
from util.safe_delete import safe_rmtree

_logger = logging.getLogger("review")

SETTINGS_SOURCE = "the sample “{title}”"
DELETE_FAILED = "Could not delete it: {error}"
DELETE_RUNNING = ("Not deleted: a pipeline (process {pid}) is writing this sample's results. Stop the run or let it "
                  "finish, then delete it.")


def default_samples_root() -> Path:
    from util.state_dir import gui_state_dir
    return gui_state_dir() / "samples"


def results_dir(folder: Path) -> Path:
    """Where an Analyze run of the dataset *folder* writes, as the input planner says (``<folder>/out``)."""
    from services.input_resolution_service import plan_input_layout
    plan = plan_input_layout(Path(folder))
    return Path(plan.output_dir) if plan.output_dir is not None else Path(folder) / check_compute.RESULTS_DIR_NAME


def _check(folder: Path) -> check_compute.CheckReport:
    return check_compute.check_result(folder, results_dir(folder))


class DemoDataController(DatasetToolController):
    """Owns the page, the one running :class:`SampleWorker`, and what each card last reported."""

    _shutdown_label = "sample data"

    def __init__(self, *, on_open_in_analyze: Callable[..., None] | None = None,
                 on_open_in_review: Callable[[str], None] | None = None,
                 converters: Mapping[str, Callable | None] | None = None,
                 tracking_problem: Callable[[Mapping], str | None] | None = None,
                 samples_root: Path | None = None) -> None:
        super().__init__()
        self._on_open_in_analyze = on_open_in_analyze
        self._on_open_in_review = on_open_in_review
        self._converters = dict(converters or {})
        self._tracking_problem = tracking_problem
        self._root = Path(samples_root) if samples_root is not None else default_samples_root()
        self._downloads = public_data.cache_dir(self._root / "downloads")
        self._samples = tuple(catalogue.CATALOGUE)
        self._by_id = {s.id: s for s in self._samples}
        self._worker: SampleWorker | None = None
        self._stage = ""
        #: Whether the running job hands its sample to Analyze when it succeeds.
        self._analyze_after = False
        #: The sample whose job succeeded and is handed to Analyze once its worker has finished.
        self._pending_hand_off = ""
        self._failures: dict[str, tuple[str, str]] = {}
        #: How each sample's last attempt ended when that was no failure (a cancel), shown on the card at rest.
        self._notices: dict[str, str] = {}
        self._checks: dict[str, check_compute.CheckReport] = {}
        #: Each sample's generation: moved on by a new preparation and by a delete, so a check of the sample as it
        #: was before is dropped when it lands.
        self._generation: dict[str, int] = {}
        #: The diagnostic checks in flight, by ``(sample id, generation)``, kept so their bridges are not collected
        #: before they deliver.
        self._bridges: dict[tuple[str, int], object] = {}
        #: Set by the app's teardown: a check landing after it touches no card.
        self._closed = False
        self.page = SampleDataPage(self._samples, str(self._root))
        self.page.actionPressed.connect(self._on_action)
        self.page.cancelPressed.connect(self._on_cancel)
        self.page.deletePressed.connect(self._on_delete_asked)
        self.page.deleteConfirmed.connect(self._on_delete)
        self.page.reviewPressed.connect(self._on_review)
        self.page.shown.connect(self.refresh_checks)
        self.refresh()

    # ── state ────────────────────────────────────────────────────────────────
    def samples_root(self) -> Path:
        return self._root

    def downloads(self) -> Path:
        return self._downloads

    def _preparers(self) -> dict[str, Callable | None]:
        """Each sample's prepare step, ``(archive, dest, *, log, cancelled)``, or ``None`` when its converter is
        missing from this build."""
        loose = self._converters.get("loose")

        def cho(archive, dest, *, log, cancelled):
            return demo_data_compute.prepare_cho(archive, dest, loose, log=log, cancelled=cancelled)

        def bbbc050(archive, dest, *, log, cancelled):
            return demo_data_compute.prepare_bbbc050(archive, dest, loose, log=log, cancelled=cancelled)

        return {"cho": cho if loose is not None else None,
                "bbbc050": bbbc050 if loose is not None else None,
                synthetic_compute.SAMPLE_ID: self._make_synthetic}

    def _make_synthetic(self, _archive, dest, *, log, cancelled):
        synthetic_compute.render_synthetic_plate(dest)
        if cancelled():   # drawing takes about a second and is not interrupted; a cancel during it still keeps nothing
            safe_rmtree(dest, inside=self._root)
            raise demo_data_compute.PrepareCancelled("Cancelled.")
        log(f"Drew the synthetic plate in {dest}")

    def _tracking(self, sample: catalogue.SampleEntry) -> tuple[str | None, bool]:
        """What stops *sample*'s settings tracking on this computer: Analyze is asked about the sample's own linking, model
        and Z handling, never the form's, which describe whatever run the form holds now."""
        if self._tracking_problem is None:
            return None, False
        options = (sample.preset or {}).get("execution_options") or {}
        try:
            return self._tracking_problem(options), True
        except Exception:
            swallowed("asking Analyze whether this computer can track", logger=_logger)
            return None, False

    def state_of(self, sample_id: str) -> card_compute.CardState:
        sample = self._by_id[sample_id]
        running = self._worker.sample.id if self.is_busy() else None
        problem, known = self._tracking(sample)
        return card_compute.card_state(
            sample, samples_root=self._root, downloads=self._downloads,
            working=self._stage if running == sample_id else None,
            busy_elsewhere=running is not None and running != sample_id,
            failure=self._failures.get(sample_id), check=self._checks.get(sample_id),
            converters=self._preparers(), tracking_problem=problem, tracking_known=known,
            notice=self._notices.get(sample_id, ""))

    def refresh(self) -> None:
        for sid, card in self.page.cards.items():
            card.show_state(self.state_of(sid))

    def refresh_checks(self) -> None:
        """Check each ready sample's run against its answer key, off the UI thread, then show what each found."""
        self.refresh()
        if self._closed:
            return
        for sample in self._samples:
            key = (sample.id, self._generation.get(sample.id, 0))
            if key in self._bridges or not card_compute.is_ready(self._root, sample):
                continue
            folder = sample_dir(self._root, sample)
            self._bridges[key] = run_off_thread(
                lambda f=folder: _check(f),
                on_done=lambda report, k=key: self._on_checked(k, report),
                on_failed=lambda message, k=key: self._on_check_failed(k, message))

    def _current(self, key: tuple[str, int]) -> bool:
        """Whether a check of *key* still describes the sample: the page is up and the sample has not changed."""
        self._bridges.pop(key, None)
        sample_id, generation = key
        return not self._closed and generation == self._generation.get(sample_id, 0)

    def _on_checked(self, key: tuple[str, int], report) -> None:
        if not self._current(key):
            return
        self._checks[key[0]] = report
        self.page.cards[key[0]].show_state(self.state_of(key[0]))

    def _on_check_failed(self, key: tuple[str, int], message: str) -> None:
        if self._current(key):
            _logger.warning("checking sample %s's run failed: %s", key[0], message)

    def _changed(self, sample_id: str) -> None:
        """The sample's folder is about to change: forget its check and drop any check still running."""
        self._generation[sample_id] = self._generation.get(sample_id, 0) + 1
        self._checks.pop(sample_id, None)

    def _teardown(self) -> None:
        """On app close: a diagnostic check landing after this touches no card, whose widgets are going."""
        self._closed = True

    # ── the buttons ──────────────────────────────────────────────────────────
    def _on_action(self, sample_id: str) -> None:
        state = self.state_of(sample_id)
        if not state.action_enabled or state.cancellable:
            return
        if state.state == card_compute.READY:
            self.hand_off(sample_id)
            return
        self._start(sample_id, analyze_after=True)

    def _start(self, sample_id: str, *, analyze_after: bool) -> None:
        prepare = self._preparers().get(sample_id)
        if prepare is None:
            return
        sample = self._by_id[sample_id]
        self._failures.pop(sample_id, None)
        self._notices.pop(sample_id, None)
        self._changed(sample_id)
        self._analyze_after = analyze_after
        self._stage = card_compute.DOWNLOADING if sample.archive else card_compute.MAKING
        worker = SampleWorker(sample, dest=sample_dir(self._root, sample), downloads=self._downloads,
                              prepare=prepare, samples_root=self._root, parent=self)
        worker.stage.connect(self._on_stage)
        worker.progress.connect(self._on_progress)
        worker.logLine.connect(lambda line: _logger.info("sample %s: %s", sample_id, line))
        worker.succeeded.connect(self._on_succeeded)
        worker.failed.connect(self._on_failed)
        worker.finished.connect(self._on_finished)
        self._worker = worker
        worker.start()   # not a queueable run: the Job Queue has nothing to wait for (NOT_A_RUN)
        self.refresh()
        self.page.cards[sample_id].show_progress(self._stage)

    def _on_stage(self, stage: str) -> None:
        self._stage = stage
        if self._worker is not None:
            card = self.page.cards[self._worker.sample.id]
            card.show_state(self.state_of(self._worker.sample.id))
            card.show_progress(stage)

    def _on_progress(self, done, total) -> None:
        if self._worker is not None:
            self.page.cards[self._worker.sample.id].show_progress(self._stage, int(done), int(total))

    def _on_succeeded(self, _folder: str) -> None:
        sample_id = self._worker.sample.id if self._worker is not None else ""
        if sample_id and self._analyze_after:
            self._pending_hand_off = sample_id

    def _on_failed(self, state: str, reason: str) -> None:
        if self._worker is None:
            return
        sample_id = self._worker.sample.id
        if state in (FAILED, OFFLINE):
            self._failures[sample_id] = (state, reason)
        elif state == CANCELLED:
            self._failures.pop(sample_id, None)
            self._notices[sample_id] = reason
            _logger.info("sample %s: %s", sample_id, reason)

    def _on_finished(self) -> None:
        worker, self._worker = self._worker, None
        self._stage = ""
        hand_off, self._pending_hand_off = self._pending_hand_off, ""
        if worker is not None:
            worker.deleteLater()
        self.refresh()
        if hand_off:
            self.hand_off(hand_off)

    def _on_cancel(self, sample_id: str) -> None:
        self.stop()
        card = self.page.cards.get(sample_id)
        if card is not None:
            card.cancel.setEnabled(False)   # heard; the worker stops at its next chunk or file

    def hand_off(self, sample_id: str) -> None:
        """Open the sample's dataset in Analyze with its suggested settings."""
        if self._on_open_in_analyze is None:
            return
        sample = self._by_id[sample_id]
        folder = str(sample_dir(self._root, sample))
        if sample.preset:
            self._on_open_in_analyze(folder, copy.deepcopy(sample.preset),
                                     settings_source=SETTINGS_SOURCE.format(title=sample.title))
        else:
            self._on_open_in_analyze(folder)

    def _on_review(self, sample_id: str) -> None:
        if self._on_open_in_review is not None:
            self._on_open_in_review(str(sample_dir(self._root, self._by_id[sample_id])))

    def _writer_of(self, sample_id: str) -> int | None:
        """The pid of a pipeline writing into the sample's results folder, or ``None``."""
        from pipeline.suspend import live_pipeline_pid
        folder = sample_dir(self._root, self._by_id[sample_id])
        if not folder.is_dir():
            return None
        try:
            return live_pipeline_pid(results_dir(folder))
        except Exception:
            swallowed(f"asking whether a pipeline writes into sample {sample_id}", logger=_logger)
            return None

    def _refused_delete(self, sample_id: str) -> bool:
        """Say on the card why Delete is refused, when a pipeline is writing into the sample; whether it was."""
        pid = self._writer_of(sample_id)
        if pid is None:
            return False
        card = self.page.cards[sample_id]
        card.close_confirm()
        card.say(DELETE_RUNNING.format(pid=pid))
        return True

    def _on_delete_asked(self, sample_id: str) -> None:
        if self._refused_delete(sample_id):
            return
        sample = self._by_id[sample_id]
        self.page.cards[sample_id].ask_delete(card_compute.held_bytes(self._root, self._downloads, sample))

    def _on_delete(self, sample_id: str) -> None:
        """Remove the sample's folder and its downloaded files. A few files, so it is done here; refused while the
        sample is being worked on."""
        if self.is_busy() and self._worker.sample.id == sample_id:
            return
        if self._refused_delete(sample_id):   # asked again: a run may have started since the confirmation opened
            return
        sample = self._by_id[sample_id]
        self._changed(sample_id)
        self._notices.pop(sample_id, None)
        try:
            safe_rmtree(sample_dir(self._root, sample), inside=self._root)
            if sample.archive:
                public_data.remove(sample.archive, dest_dir=self._downloads)
        except Exception as exc:
            swallowed(f"deleting sample {sample_id}", logger=_logger)
            self._failures[sample_id] = (FAILED, DELETE_FAILED.format(error=exc))
        else:
            self._failures.pop(sample_id, None)
        self.page.cards[sample_id].close_confirm()
        self.refresh()
