"""The Datasets tools that work on datasets, asked for by an AI agent: Concatenate, Subset, Merge plates, and Repair. The
first two can also change a dataset in place, and what an addition in place left half done can be undone.

Each has a plan request of its own, because they share no settings: one request for all would have a dozen fields of which
most are wrong for any one tool. They share one start, which takes the plan's id and nothing else. The id stands for the
whole request (``core/agent_change.py``), so what starts cannot differ from what was planned by a field left out.
"""

from __future__ import annotations

from typing import Any

from agent import app_jobs, jobs, links, plans
from agent.job_process import Job
from agent.protocol import (
    METHODS,
    PlanConcatenate,
    PlanMergePlates,
    PlanRepair,
    PlanSubset,
    PlanUndoAddition,
    Refused,
    StartDatasetChange,
    read_params,
)
from datasets.concatenate.agent_concatenate import Concatenate
from datasets.concatenate.agent_in_place import ConcatenateInPlace, UndoAddition
from datasets.core.agent_change import Change
from datasets.merge_plates.agent_merge import MergePlates
from datasets.subset.agent_in_place import SubsetInPlace
from datasets.subset.agent_subset import Subset
from datasets.validate.agent_repair import Repair

CHANGES: dict[str, type[Change]] = {c.TOOL: c for c in (Concatenate, Subset, MergePlates, Repair, UndoAddition)}
#: The same tool where it changes the dataset itself.
IN_PLACE: dict[str, type[Change]] = {c.TOOL: c for c in (ConcatenateInPlace, SubsetInPlace)}
#: The tool each plan request is for.
CHANGE_OF = {METHODS[c.PLAN_METHOD]: name for name, c in CHANGES.items()}
AnyPlan = PlanConcatenate | PlanSubset | PlanMergePlates | PlanRepair | PlanUndoAddition
_WORK = "dataset change"


def _work_out(tool: str, request: Any, *, running: bool = False) -> Change:
    worked = (IN_PLACE if getattr(request, "in_place", False) else CHANGES)[tool](request)
    worked.work_out(running=running)
    return worked


def plan_with_promise(request: AnyPlan) -> tuple[dict, dict | None]:
    """What *request* would do, and what the dataset will hold for a step that follows. Nothing is written but the note of
    what this plan's id stands for."""
    worked = _work_out(CHANGE_OF[type(request)], request)
    answer = worked.answer()
    if answer["plan_id"] is None:
        return answer, None
    plans.remember(worked.record())
    return answer, worked.promise()


def look_ahead(request: PlanConcatenate | PlanSubset) -> tuple[dict, dict | None]:
    """What a change in place would do, as a step that is not asked about yet, and what the dataset will hold after it. The
    steps before it need not be done, or even begun."""
    worked = _work_out(CHANGE_OF[type(request)], request)
    if worked.questions:
        return worked.answer_ahead(), None
    plans.remember(worked.record())
    return worked.answer_ahead(), worked.leaves()


def _leaves(worked: Change, step_after: list[str]) -> dict | None:
    """What the dataset will hold after a change in place that follows the jobs *step_after*. Where those could not name the
    timepoints beforehand, the person approved a plan of the later steps that only counts them, so it is held to no more."""
    found = worked.leaves()
    before = [makes for makes in (jobs.asked(job_id).get("makes") for job_id in step_after) if makes]
    named = links.named_as_the_least_known(before)
    return found and {**found, "names_timepoints": True if named is True else links.NAMED_SINCE}


def plan_the_edit(request: PlanConcatenate | PlanSubset, step_after: list[str]) -> tuple[dict, dict | None]:
    """The plan of a change in place that is a recipe's next step, from the files there are, with every check its start makes,
    and what the dataset will hold after it. *step_after* are the jobs it follows, which have ended."""
    worked = _work_out(CHANGE_OF[type(request)], request)
    if not worked.questions:
        worked.before_starting()
        plans.remember(worked.record())
    return worked.answer(), None if worked.questions else _leaves(worked, step_after)


def plan(request: AnyPlan) -> dict:
    """What *request* would do."""
    return plan_with_promise(request)[0]


def _what_changed(was: dict, now: dict) -> str:
    said = plans.settings_changed(was["settings"], now["settings"]) + plans.files_changed(was["files"], now["files"])
    cleared = plans.files_changed(was.get("clears", {}), now.get("clears", {}))
    said += plans.settings_changed(was.get("found", {}), now.get("found", {}))
    said += [f"All-Well now says what the person was not shown: {text}" for text in now.get("said", [])
             if text not in was.get("said", [])]
    return "; ".join([*said, *(f"in the destination, {line}" for line in cleared)])


def look_again(plan_id: str, *, running: bool = False) -> tuple[Change, str]:
    """What *plan_id* stood for, worked out again as things are now, and what is otherwise than it was, ``""`` for nothing."""
    was = plans.recall(plan_id, _WORK)
    method = CHANGES[was["tool"]].PLAN_METHOD
    worked = _work_out(was["tool"], read_params(METHODS[method], was["request"]), running=running)
    # What settled a question before, such as an acquisition record, can be gone since.
    if worked.questions:
        changed = "it now needs an answer from the person"
    else:
        now = worked.record()
        if "said" in was and set(now["said"]) <= set(was["said"]):
            now["said"] = was["said"]       # a warning that has gone by itself changes nothing the person agreed to
        changed = "" if plans.plan_id(now) == plan_id else _what_changed(was, now)
    return worked, changed


def _again(plan_id: str, *, running: bool = False) -> Change:
    worked, changed = look_again(plan_id, running=running)
    if changed:
        raise Refused(f"What would be done is not what was planned: {changed}. Call {worked.PLAN_METHOD} again and show the "
                      "person the new plan.")
    return worked


def start(request: StartDatasetChange, job_id: str | None = None, step_after: list[str] | None = None) -> dict:
    """Begin what the plan says, as a job, which may have to be *job_id*. Without the person's approval, the checked plan and
    no job. *step_after* is for a change in place that is a step of a recipe: the steps it follows, all of which have ended. The
    steps after it are then told what it leaves."""
    worked = _again(request.plan_id)
    worked.before_starting()
    if not request.approved:
        return worked.answer()
    after, makes = (worked.after, worked.promise()) if step_after is None else (step_after, _leaves(worked, step_after))
    return jobs.start("dataset-change", {"plan_id": request.plan_id}, title=worked.title(), writes=worked.writes,
                      reads=worked.reads, after=after, makes=makes, if_it_stops=worked.IF_IT_STOPS,
                      app_job=app_jobs.of_change(worked.TOOL, worked.request), job_id=job_id)


def run(instructions: dict, job: Job) -> dict:
    job.progress(stage="Reading the datasets")
    worked = _again(instructions["plan_id"], running=True)
    worked.before_starting()
    return worked.carry_out(job)
