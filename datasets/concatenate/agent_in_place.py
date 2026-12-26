"""Adding to a dataset in place for an AI agent, and undoing such an addition that a crash cut short.

Both are the page's own code (``in_place.py``, ``util/zip_append.py``). An addition is all or nothing: every archive is noted
down before it is written, and a failure or a stop puts each one back byte for byte. Only a process that was killed leaves
that to be done. The page's worker then undoes it before it plans. An agent's request does not, because that rewrites raw
archives too: it is refused, and :class:`UndoAddition` is planned and approved by itself.
"""

from __future__ import annotations

import shutil
import threading
import zipfile
from pathlib import Path

from agent import plans
from agent.job_process import Job, Stopped
from agent.protocol import PlanConcatenate, PlanUndoAddition, Refused
from datasets.concatenate.agent_concatenate import Concatenate
from datasets.concatenate.concatenate_compute import MergePlan
from datasets.concatenate.in_place import append_in_place, build_append_plan, plan_wells
from datasets.core.agent_change import images_in, listed
from datasets.core.agent_in_place import InPlace, named, size_words
from datasets.core.track_files import wells_with_track_files
from util.image_exts import is_run_input_member
from util.zip_append import AppendJournalError, Pending, pending_addition, pending_journals, recover

_UNDO = "plan_undo_addition says whether there is anything to undo, and works out how."


class ConcatenateInPlace(InPlace, Concatenate):
    ASKS = "An AI agent asks to ADD images to a dataset's own raw archives. The images that are in them stay."
    ASKS_LATER = "It is to ADD images to a dataset's own raw archives, for good."
    LAST = ("Every image dataset 1 holds now stays as it is. If the work fails or is stopped, its archives are put back exactly as "
            "they were. Once it has finished there is no undo.")
    IF_IT_STOPS = ("A failure or a stop puts every archive back as it was. A process that was killed cannot: dataset 1 may then hold "
                   f"part of the addition, and is refused everywhere until that is undone. {_UNDO} After that plan the addition "
                   "again. If that plan says the files are already in dataset 1, the addition had finished.")
    #: An archive is written into, not replaced, so a second name of the same file would change with it.
    SHARES_FILES = False

    def __init__(self, request: PlanConcatenate) -> None:
        super().__init__(request)
        self.root = self.dest = self.writes = self.reads[0]

    def _ask_the_planner(self, gap_hours: float | None) -> MergePlan:
        return build_append_plan(*map(self.at, self.reads), gap_hours=gap_hours)

    def make_the_plan(self) -> None:
        super().make_the_plan()
        if self.plan is not None:
            self.items = plan_wells(self.plan)      # refuses what is in dataset 1 already

    def details(self) -> dict:
        first, second = self.sources
        images = sum(is_run_input_member(dest) for item in self.items for _name, dest in item.members)
        size = sum(images_in(item.source)[1] for item in self.items)
        added_to = [item.well for item in self.items if not item.creates]
        new = [item.well for item in self.items if item.creates]
        labels = [label for label in self._new_labels() if label not in first.timepoints]

        def whose(source) -> str:
            return f"{source.root} ({len(source.wells)} well(s), {len(source.timepoints)} timepoint(s), {source.images} image(s))"

        told = [f"Dataset 1, which is changed: {whose(first)}", f"Dataset 2, which is only read: {whose(second)}",
                *self.told()[:2], f"ADDED: {images} image(s), about {size_words(size)}, at {listed(labels) or 'no new timepoint'}"]
        tracked = sorted(set(wells_with_track_files(self.root / "out")) & {item.well for item in self.items})
        return {"summary": f"adds {images} image(s) to {len(self.items)} well(s)", "told": told, "differences": self.differ,
                "deletes": [named("cell tracks, which would no longer fit, of wells", tracked)] if tracked else [],
                "named": [named(what, wells) for what, wells in (("Archives that are added to, of wells", added_to),
                                                                 ("Archives that are new, of wells", new)) if wells],
                "explains": ["Dataset 1's results stay as they are. They hold nothing of the added images until those are "
                             "measured."] if first.analysed else [],
                "sources": [source.answer() for source in self.sources], "adds_images": images, "adds_about_bytes": size,
                "adds_timepoints": labels}

    def _tracks(self) -> list[str]:
        return []           # what of them is lost is said by name

    def notes(self) -> list[str]:
        said = [*super().notes(), *self.differ]
        unshifted = [name for item in self.items for name in item.unshifted]
        if unshifted:
            said.append(f"{len(unshifted)} image(s) of dataset 2 have no timepoint in their names and are added as they are: "
                        f"{listed(unshifted)}.")
        if sum(images_in(item.source)[1] for item in self.items) > shutil.disk_usage(self.at(self.root) / "in").free:
            said.append("There is not enough free space for this.")
        return said

    def next_step(self) -> str:
        return super().next_step() if self.sources[0].analysed else "Dataset 1 holds images only. Measure it with plan_run."

    def do(self, job: Job) -> dict:
        ended: list[str] = []
        job.progress(stage="Adding the images", done=0, total=len(self.items), unit="wells")

        job.show("plate", {"tool": "concatenate", "wells": [[item.well for item in self.items]]})

        one_at_a_time = threading.Lock()        # wells may end together, and a count told late would undo a later one

        def on_well(well: str, stage: str) -> None:
            with one_at_a_time:
                job.event("well", [well, stage])
                if stage == "merged":
                    ended.append(well)
                    job.progress(done=len(ended))

        summary = append_in_place(self.plan, job.log, job.stop_asked, progress=on_well)
        job.log(summary)
        return {"summary": summary, "added_to": {"count": len(self.items), "names": [item.well for item in self.items]},
                "next": self.next_step()}

    def left(self, *, stopped: bool) -> dict:
        unfinished = bool(pending_journals(self.root / "in"))
        added = not unfinished and all(_holds(item.target, {dest for _name, dest in item.members}) for item in self.items)
        return {"dataset": str(self.root), "unfinished": unfinished, "added": added, "says": (
            f"Not every archive of {self.root} could be put back, so it may hold part of the addition. Do not analyse it. {_UNDO}"
            if unfinished else
            f"The images had all been added to {self.root} and checked before that. Do not add them again." if added else
            f"{self.root} is as it was before.")}


def _holds(archive: Path, names: set[str]) -> bool:
    if not archive.is_file():
        return False
    with zipfile.ZipFile(archive) as held:
        return names <= set(held.namelist())


class UndoAddition(InPlace):
    TOOL, NAME, PLAN_METHOD = "undo_addition", "Undo an unfinished addition", "plan_undo_addition"
    ERRORS = (AppendJournalError, OSError)
    ASKS = "An AI agent asks to undo an addition to a dataset's own raw archives that was cut short."
    LAST = ("Every image the dataset held before the addition stays. The dataset the images were added from is not touched.")
    IF_IT_STOPS = ("What was not undone yet is still noted down in the dataset, which is refused everywhere until it is. Plan it "
                   "again with plan_undo_addition.")

    def __init__(self, request: PlanUndoAddition) -> None:
        super().__init__(request)
        self.root = self.writes = plans.absolute(request.path, "path")
        self.reads = [self.root]
        self.plan: Pending | None = None

    def refuse_unfinished(self, root: Path) -> None:
        """What did not finish is what this is for."""

    def make_the_plan(self) -> None:
        self.plan = pending_addition(self.root / "in")
        if self.plan is None:
            raise Refused(f"{self.root} holds no addition in place that was cut short, so there is nothing to undo.")
        if self.plan.blocked:
            raise Refused(f"{self.plan.blocked} An agent cannot undo it then. The person can, on All-Well's Concatenate page, which "
                          "asks before it goes further.")

    def settings(self) -> dict:
        return {"puts_back": self.plan.restores, "deletes": self.plan.removes, "only_notes": self.plan.committed}

    def details(self) -> dict:
        plan = self.plan
        told = [f"Dataset: {self.root}"]
        if plan.committed:
            told.append("The addition had finished, so its images stay. Only the notes it left behind are taken away.")
        else:
            if not plan.restores:
                told.append("No archive that was there before it had been changed")
            if plan.preserved:
                told.append(f"Also put back: {listed(plan.preserved)}")
        back, begun = ([Path(name).stem for name in names] for names in (plan.restores, plan.removes))
        return {"summary": "takes away leftover notes" if plan.committed else f"puts {len(plan.restores)} archive(s) back",
                "told": told, "deletes": [] if plan.committed or not plan.removes else [
                    named("archives the addition had begun to make, of wells", begun)],
                "named": [named("Archives put back as they were before it, of wells", back)] if back and not plan.committed else []}

    def notes(self) -> list[str]:
        return []

    def not_offered(self) -> list[str]:
        return ["Undoing it while it is not known whether the program that was adding is still at work, and giving up the undo to "
                "keep the archives as they are: the person decides both, on All-Well's Concatenate page."]

    def do(self, job: Job) -> dict:
        if job.stop_asked():
            raise Stopped("It was stopped before it changed anything.")
        job.progress(stage="Putting the archives back")
        done = recover(self.root / "in")
        for line in done.lines:
            job.log(line)
        if done.blocked:
            raise Refused(done.blocked)
        return {"summary": " ".join(done.lines), "next": (
            "The addition had finished, so its images are in the dataset." if self.plan.committed else
            "Nothing of the addition is left. To add the images after all, plan it again with plan_concatenate.")}

    def left(self, *, stopped: bool) -> dict:
        return {"dataset": str(self.root), "unfinished": bool(pending_journals(self.root / "in")),
                "says": f"The addition to {self.root} is not undone. The person can look at it on All-Well's Concatenate page."}
