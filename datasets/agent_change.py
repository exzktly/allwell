"""The Datasets tools that work on datasets, asked for by an AI agent: Concatenate, Subset, Merge plates, and Repair. The
first two can also change a dataset in place, and what an addition in place left half done can be undone.

Each has a plan request of its own, because they share no settings: one request for all would have a dozen fields of which
most are wrong for any one tool. They share one start, which takes the plan's id and nothing else. The id stands for the
whole request (``core/agent_change.py``), so what starts cannot differ from what was planned by a field left out.
"""

from __future__ import annotations

from typing import Any

from agent import app_jobs, jobs, plans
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
AnyPlan = PlanConcatenate | PlanSubset | PlanMergePlates | PlanRepair | PlanUndoAddition
_WORK = "dataset change"


def _work_out(tool: str, request: Any, *, running: bool = False) -> Change:
    worked = (IN_PLACE if getattr(request, "in_place", False) else CHANGES)[tool](request)
    worked.work_out(running=running)
    return worked


def plan_with_promise(request: AnyPlan) -> tuple[dict, dict | None]:
    """What *request* would do, and what the dataset will hold for a step that follows. Nothing is written but the note of
    what this plan's id stands for."""
    (tool,) = (name for name, c in CHANGES.items() if METHODS[c.PLAN_METHOD] is type(request))
    worked = _work_out(tool, request)
    answer = worked.answer()
    if answer["plan_id"] is None:
        return answer, None
    plans.remember(worked.record())
    return answer, worked.promise()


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


def _again(plan_id: str, *, running: bool = False) -> Change:
    """What *plan_id* stood for, worked out again as things are now."""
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
    if changed:
        raise Refused(f"What would be done is not what was planned: {changed}. Call {method} again and show the person the "
                      "new plan.")
    return worked


def start(request: StartDatasetChange, job_id: str | None = None) -> dict:
    """Begin what the plan says, as a job, which may have to be *job_id*. Without the person's approval, the checked plan and
    no job."""
    worked = _again(request.plan_id)
    worked.before_starting()
    if not request.approved:
        return worked.answer()
    return jobs.start("dataset-change", {"plan_id": request.plan_id}, title=worked.title(), writes=worked.writes,
                      reads=worked.reads, after=worked.after, makes=worked.promise(), if_it_stops=worked.IF_IT_STOPS,
                      app_job=app_jobs.of_change(worked.TOOL, worked.request), job_id=job_id)


def run(instructions: dict, job: Job) -> dict:
    job.progress(stage="Reading the datasets")
    worked = _again(instructions["plan_id"], running=True)
    worked.before_starting()
    return worked.carry_out(job)
