"""What an AI agent's three ways of changing a dataset's own raw archives have in common.

Subset in place deletes images for good, Concatenate in place adds some, and an addition that a crash cut short is undone
(``subset/agent_in_place.py``, ``concatenate/agent_in_place.py``). Each calls the page's own code, whose order of writing is
what protects the only copy of the images. Here is what keeps the person's approval true until the first byte is written:

* it is one approval for one change. No watch can hold it, and nothing can be chained to it but by a recipe, which stops
  before it: the change is planned and asked about only when the steps before it have ended (``agent/recipe_runs.py``).
  Until then it is looked at from afar (:meth:`InPlace.answer_ahead`), so that the steps after it can be planned;
* it never waits in the queue. While another job has still to end the start is refused, before the person is asked, so that
  nothing comes between their answer and the work but the job's own second look at every file;
* nobody else may be at the dataset: no window that has it open, no analysis, no job of the person's own queue;
* the archives are the dataset's own files. A link is refused, since what it leads to is something else's.

Qt-free.
"""

from __future__ import annotations

from abc import abstractmethod
from pathlib import Path
from typing import Any, ClassVar

from agent import links, open_windows, turns
from agent.job_process import Failed, Job, Stopped
from agent.protocol import Refused
from agent.unfinished import refuse_unfinished_source, unfinished_addition
from core.open_datasets import windows_with
from datasets.core.agent_change import Change, Copy, files_of, listed
from datasets.core.cancellation import is_cancelled
from pipeline.suspend import live_pipeline_pid
from util.aw_safe import swallowed
from util.well_token import canonical_well_label

NOT_SEEN = "A window of another user or on another computer that has this dataset open cannot be seen from here."


def size_words(size: int) -> str:
    amount, unit = float(size), "bytes"
    for unit in ("bytes", "KB", "MB", "GB", "TB"):
        if amount < 1000 or unit == "TB":
            break
        amount /= 1000
    return f"{amount:.0f} {unit}" if unit == "bytes" or amount >= 100 else f"{amount:.1f} {unit}"


def named(what: str, names: list[str]) -> dict:
    """Something that is deleted, changed or kept. Every name is given: the person agrees to nothing that is not on their form."""
    return {"what": what, "count": len(names), "names": names}


class InPlace(Change):
    """A change of the dataset at :attr:`root` itself. A subclass that also is a ``Copy`` has its settings and its reading of
    the datasets, and none of its writing."""

    ERRORS: ClassVar[tuple[type[Exception], ...]]
    #: The first and the last thing the person reads.
    ASKS: ClassVar[str]
    #: What it is to do, on the form of a recipe that is to stop before it.
    ASKS_LATER: ClassVar[str] = ""
    LAST: ClassVar[str] = ""
    #: What to do about archives with a second name on the disk: an addition writes into the file, so into both.
    SHARES_FILES: ClassVar[bool] = True

    root: Path
    running = False
    #: The page's own plan. ``None`` while a question is open.
    plan: Any

    # A tool also has ``make_the_plan``, ``settings``, ``notes`` and ``not_offered``, as a ``Copy`` has them. They are not declared here, where they
    # would come before those of the ``Copy`` beside this class.

    # what a tool says of itself

    @abstractmethod
    def details(self) -> dict:
        """The parts of the answer that are this tool's own, ``told`` and ``deletes`` among them, once there is no question.
        ``named`` lists what else is changed or stays, as ``deletes`` does. ``explains`` is what the form can do without when it
        would be too long for a client to show."""

    @abstractmethod
    def do(self, job: Job) -> dict:
        """The work, by the page's code, and what is there now."""

    @abstractmethod
    def left(self, *, stopped: bool) -> dict:
        """What there is after it did not get to its end, with ``says``."""

    def refuse_unfinished(self, root: Path) -> None:
        refuse_unfinished_source(root)
        pending = unfinished_addition(root / "in")
        if pending:
            raise Refused(pending)

    # what is the same for all of them

    def work_out(self, *, running: bool) -> None:
        self.running, request = running, self.request
        after = getattr(request, "after_jobs", None) or []
        if not all(map(links.only_planned, after)):
            raise Refused(f"{self.NAME} in place cannot wait for a job: it changes raw image files, and what it would change is "
                          "not there to be seen and approved yet. Wait until the job has ended (job_status), and ask then.")
        if getattr(request, "destination", None) is not None:
            raise Refused(f"{self.NAME} in place has no destination: it changes {self.root} itself. Leave destination out, or "
                          "leave in_place out to make a new dataset and keep this one as it is.")
        if after:
            self._follow_the_jobs()
        for root in self.reads:
            if after and root in self.waiting:
                continue
            if not root.is_dir():
                raise Refused(f"{root} is not a folder.")
            if not running:             # the job itself is the one that is writing
                self.refuse_if_written(root)
            self.refuse_unfinished(root)
        self._refuse_what_is_elsewhere()
        try:
            self.make_the_plan()
        except (*self.ERRORS, Refused) as exc:
            raise Refused(self._by_its_name(str(exc)) if after else str(exc)) from exc

    def _refuse_what_is_elsewhere(self) -> None:
        archives = [p for p in (self.root / "in").glob("*") if canonical_well_label(p.name.partition(".")[0])]
        links = sorted(p.name for p in archives if p.is_symlink())
        if links:
            raise Refused(f"{listed(links)} in {self.root / 'in'}: only a link to a file that is elsewhere. Work in place changes "
                          "the dataset's own files and no others. Make a new dataset with a destination instead.")
        shared = sorted(p.name for p in archives if p.is_file() and p.stat().st_nlink > 1)
        if shared and not self.SHARES_FILES:
            raise Refused(f"{listed(shared)} in {self.root / 'in'}: the same file has a second name elsewhere on this disk, as "
                          "some backups have. It would be changed there too. Make a new dataset with a destination instead.")

    def before_starting(self) -> None:
        if windows_with(self.root, self.root / "out"):
            raise Refused(f"An All-Well window on this computer has {self.root} open, so nothing was changed. Ask the person to "
                          "close that window, or to open another dataset in it, and then try again.")
        pid = live_pipeline_pid(self.root / "out")
        if pid is not None:
            raise Refused(f"All-Well is analysing {self.root} now (process {pid}), so nothing was changed. Wait until that has "
                          "ended.")
        reads, writes = {str(p) for p in self.reads}, {str(self.root)}
        theirs = turns.persons_job_at(reads, writes)
        if theirs:
            raise Refused(f"A job of the person's own Job Queue is at work on this dataset now: {theirs}. Nothing was changed. Wait "
                          "until it has ended.")
        if not self.running:            # its turn has come, so nothing else runs beside it
            other = turns.would_wait_for(reads, writes)
            if other:
                raise Refused(f"Job {other} has not ended. Work in place never waits in the queue, because the dataset could change "
                              "between the person's approval and the start. Ask again when that job has ended (job_status).")

    def record(self) -> dict:
        if self.after:
            return {**Copy.record(self), "in_place": True}
        return {**self.identity(self.files(), self.settings()), "in_place": True}

    def promise(self) -> None:
        return None

    def leaves(self) -> dict | None:
        """What the dataset will hold after it, for the steps of a recipe that come next. ``None`` where the dataset has results:
        they stay as they are, and which of its images they are of is then for the tools that read them to say."""
        if self.sources[0].analysed:
            return None
        found = Copy.promise(self)
        return found and {**found, "analysed": [], "info": {}}

    def answer_ahead(self) -> dict:
        """The step in words, before the person is asked about it: what it keeps or adds, and no numbers of images, which
        nobody can know yet."""
        settled = self.plan is not None
        return {"plan_id": self.plan_id(), "needs_an_answer": self.questions, "tool": self.TOOL, "in_place": True,
                "not_asked_yet": True, "dataset": str(self.root), "asks": self.ASKS_LATER,
                "settings": self.settings() if settled else None,
                "told": [self._by_its_name(text) for text in self.told()] if settled else [],
                "folders": self.folders(), "warnings": [self._by_its_name(text) for text in self.differ]}

    def title(self) -> str:
        return f"{self.NAME}, in place: {self.root.name}"

    def answer(self) -> dict:
        settled = self.plan is not None
        said = [*(self.notes() if settled else []), *open_windows.warnings(self.root, self.root / "out")]
        if windows_with(self.root, self.root / "out"):
            said.append("start_dataset_change is refused until that window is closed or shows another dataset.")
        return {"plan_id": self.plan_id(), "needs_an_answer": self.questions, "tool": self.TOOL, "in_place": True,
                "dataset": str(self.root), "asks": self.ASKS, "last": self.LAST,
                "settings": self.settings() if settled else None, "told": [], "deletes": [], "named": [], "explains": [],
                **(self.details() if settled else {}), "not_offered": self.not_offered(), "folders": self.folders(),
                "warnings": [text for text in [*said, NOT_SEEN] if text]}

    def carry_out(self, job: Job) -> dict:
        try:
            done = self.do(job)
        except self.ERRORS as exc:
            asked = job.stop_asked() and is_cancelled(exc)
            left = self.left(stopped=asked)
            if asked:
                raise Stopped("It was stopped before it had finished. " + left["says"], left) from exc
            raise Failed(f"{exc} {left['says']}", left) from exc
        except Exception as exc:
            swallowed(f"{self.TOOL} in place for an agent")
            left = self.left(stopped=False)
            raise Failed(f"{type(exc).__name__}: {exc}. {left['says']}", left) from exc
        return {"dataset": str(self.root), "shortfall": None, **done}

    def files(self) -> list[Path]:
        return [p for root in self.reads for p in files_of(root)]
