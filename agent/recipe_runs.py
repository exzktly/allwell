"""A recipe with a step in place, from the person's first yes to its end: it stops before each such step and asks again.

Approving a recipe does not approve what Subset or Concatenate in place would do to raw archives, since nobody can know that
before the steps ahead of it are done. So the recipe starts the steps before the first one in place, and that is all. No
process waits for a person. What is kept is one file, ``recipe_runs/<run id>.json`` in the state folder: the approved record
of the recipe, whose jobs' ids were fixed when it was planned, and whether the person gave it up. How far it is, is worked out
from those jobs (:func:`_where`), so it is the same after a restart and cannot disagree with them.

:func:`go_on` is the one way past the stop. When all earlier steps have ended whole it plans the step in place from the disk,
as the same request by itself would be planned, and holds the steps after it, up to the next one in place, to what was
approved. Only with the id of that plan and the person's approval of it are they started. Every job has its fixed id, which
starts at most one job ever, and one call at a time looks and starts, so an edit in place cannot begin twice.
"""

from __future__ import annotations

import contextlib
import dataclasses
import time
from collections.abc import Iterator
from pathlib import Path

from agent import app_jobs, jobs, links, steps, turns
from agent import protocol as P
from agent.protocol import Refused
from pipeline.file_lock import exclusive_file_lock
from services.job_recipes import Recipe
from util.json_write import write_json_atomic
from util.state_dir import gui_state_dir

RUNS_SUBDIR = "recipe_runs"
#: Runs that are over and are still kept, with their jobs. One that is not over is kept however long the person takes.
KEEP = 20
#: What a run waits for that no job can give it.
NEEDS_APPROVAL = "needs_approval"

_NEXT = ("Call continue_recipe with this run's id when the person wants to go on: they are shown that step by itself, with all it "
         "would do. To give the recipe up, call stop_job with the run's id. Nothing goes on by itself.")


@dataclasses.dataclass(frozen=True)
class _Where:
    """How far a run is: its state, and the step that decides it, counted from 1."""

    state: str
    step: int
    #: Why it is over and not done.
    error: str | None = None


def _dir() -> Path:
    return gui_state_dir() / RUNS_SUBDIR


def run_id_of(plan_id: str) -> str:
    return f"recipe-{plan_id}"


def _every() -> list[dict]:
    """The runs on record, newest first."""
    found = [run for run in map(jobs.read, _dir().glob("*.json")) if run is not None]
    return sorted(found, key=lambda run: run["created"], reverse=True)


def _find(run_id: str) -> dict:
    found = {run["run_id"]: run for run in _every()}
    if run_id not in found:
        raise Refused(f"There is no recipe under way with the id {run_id!r}.", list(found))
    return found[run_id]


def is_run(run_id: str) -> bool:
    return any(run["run_id"] == run_id for run in _every())


def kept_jobs() -> set[str]:
    """The jobs a run still has to be told from."""
    return {job_id for run in _every() for job_id in run["recipe"]["jobs"]}


@contextlib.contextmanager
def _alone(run_id: str) -> Iterator[None]:
    """One at a time looks at a run and starts what is next. Another waits until the first has done so."""
    _dir().mkdir(parents=True, exist_ok=True)
    with exclusive_file_lock(_dir() / f"{run_id}.lock"):
        yield


# ── how far it is ───────────────────────────────────────────────────────────

def _steps(run: dict) -> list:
    return Recipe.from_json(run["recipe"]["recipe"]).steps


def _in_place(step) -> bool:
    return app_jobs.in_place_folder(step.kind, step.spec) is not None


def _begun(job_id: str) -> bool:
    return (jobs.jobs_dir() / job_id / "job.json").exists()


def _being_started(run: dict) -> bool:
    """Whether another call is between the start of one step and the next."""
    looks = iter((False, True))         # tried once
    with exclusive_file_lock(_dir() / f"{run['run_id']}.lock", give_up=lambda: next(looks, True)) as lock:
        return not lock.held


def _where(run: dict, *, alone: bool = False) -> _Where:
    """*alone*: the caller is the one who may start steps now."""
    ids, kinds = run["recipe"]["jobs"], _steps(run)
    begun = [job_id for job_id in ids if _begun(job_id)]
    for job_id in begun:
        if jobs.state(job_id) in jobs.LIVE:
            return _Where(jobs.RUNNING, ids.index(job_id) + 1)
    for number, (job_id, step) in enumerate(zip(ids, kinds, strict=True), 1):
        if job_id in begun:
            try:
                turns.refuse_unless_whole(job_id)
            except Refused as exc:
                return _Where(jobs.FAILED, number, f"The recipe ended at step {number}. {exc}")
        elif run["given_up"]:
            return _Where(jobs.STOPPED, number, f"The recipe was given up before step {number}. {_before(number)} Neither that step "
                                                "nor any after it was started.")
        elif _in_place(step):
            return _Where(NEEDS_APPROVAL, number)
        elif not alone and _being_started(run):
            return _Where(jobs.RUNNING, number)
        else:
            # Its start was approved with that of the step before it, so it was cut short between the two.
            return _Where(jobs.FAILED, number, f"The recipe ended before step {number}, which could not be started or was not when "
                                               f"All-Well ended. {_before(number)} What is left can be planned by itself.")
    return _Where(jobs.DONE, len(ids))


def _before(number: int) -> str:
    return "Every step before it has ended whole." if number > 1 else "Nothing was done before it."


def _waits(run: dict, number: int) -> str:
    """What to say of a run that has stopped before step *number*."""
    kind = _steps(run)[number - 1].kind
    later = len(run["recipe"]["jobs"]) - number
    return (f"Step {number} of {len(run['recipe']['jobs'])} waits for the person's approval: {steps.label(kind)}, in place, which "
            f"changes raw image files. {_before(number)} This step has changed nothing yet. " + (
                f"The {later} step(s) after it have not started." if later else "It is the last step."))


def _folder(run: dict, number: int) -> str:
    """The dataset of a run's step: what an edit in place would change, or what the step's job writes."""
    job_id = run["recipe"]["jobs"][number - 1]
    if _begun(job_id):
        begun = jobs.asked(job_id)
        return begun["writes"] or begun["reads"][0]
    return run["folders"][number - 1]


def status(run_id: str) -> dict:
    """What a job's status says, of a run: ``state`` is ``needs_approval`` while it waits for the person."""
    run = _find(run_id)
    where, ids = _where(run), run["recipe"]["jobs"]
    waits = _waits(run, where.step) if where.state == NEEDS_APPROVAL else None
    told = [{"step": n, "does": steps.label(step.kind) + (", in place" if _in_place(step) else ""),
             "job_id": job_id if _begun(job_id) else None, "state": jobs.state(job_id) if _begun(job_id) else "not started"}
            for n, (job_id, step) in enumerate(zip(ids, _steps(run), strict=True), 1)]
    answer = {"job_id": run_id, "kind": "recipe", "title": f"Recipe {run['recipe']['name']} on {run['recipe']['source']}",
              "state": where.state, "folder": _folder(run, where.step), "after": [], "started_at": run["started_at"],
              "ended_at": None, "progress": {"stage": waits or f"Step {where.step} of {len(ids)}"}, "steps": told,
              "result": None, "error": where.error}
    if waits:
        answer["what_next"] = _NEXT
    return answer


def waiting() -> list[dict]:
    """The runs that wait for the person, as the list of jobs has them."""
    found = [status(run["run_id"]) for run in _every() if _where(run).state == NEEDS_APPROVAL]
    return [{**{key: told[key] for key in ("job_id", "kind", "title", "state", "folder", "started_at", "ended_at", "after", "error")},
             "stage": f"{told['progress']['stage']} {told['what_next']}"} for told in found]


def note_of(job_id: str) -> dict:
    """What the status of a step's job says of the recipe it belongs to, and nothing for any other job."""
    for run in _every():
        if job_id in run["recipe"]["jobs"]:
            where = _where(run)
            says = (f"{_waits(run, where.step)} {_NEXT}" if where.state == NEEDS_APPROVAL else
                    where.error or f"Step {where.step} of {len(run['recipe']['jobs'])} is \"{where.state}\".")
            return {"recipe": {"run_id": run["run_id"], "name": run["recipe"]["name"], "state": where.state, "says": says}}
    return {}


# ── from step to step ───────────────────────────────────────────────────────

def refuse_if_begun(plan_id: str) -> None:
    run_id = run_id_of(plan_id)
    if is_run(run_id):
        raise Refused(f"This was started before, as {run_id}. Look at it with job_status. To do it again, plan it again.", [run_id])


def _forget_old() -> None:
    over = [run for run in _every() if _where(run).state not in (jobs.RUNNING, NEEDS_APPROVAL)]
    for run in over[KEEP:]:
        for name in ("json", "lock"):
            (_dir() / f"{run['run_id']}.{name}").unlink(missing_ok=True)


def _segment(done: list, first: int) -> int:
    """The index after the last step that can be started with the one at index *first*: the next in place, or the end."""
    return next((n for n in range(first + 1, len(done)) if steps.in_place(done[n].step)), len(done))


def begin(plan_id: str, record: dict, done: list[steps.Planned]) -> dict:
    """Start the steps before the first one in place, under the person's approval of the recipe."""
    _forget_old()
    run_id = run_id_of(plan_id)
    with _alone(run_id):
        refuse_if_begun(plan_id)
        path = _dir() / f"{run_id}.json"
        write_json_atomic(path, {
            "run_id": run_id, "created": time.time(), "started_at": jobs.now(), "recipe": record, "given_up": None,
            "folders": [_written(planned) for planned in done]}, durable=True)
        before = done[:next(n for n, planned in enumerate(done) if steps.in_place(planned.step))]
        try:
            started = steps.start(before)
        except BaseException:
            if not any(map(_begun, record["jobs"])):
                path.unlink()       # nothing was begun, so the same plan can still be
            raise
    return {"run_id": run_id, "started": started, "recipe": status(run_id)}


def _written(planned: steps.Planned) -> str:
    answer = planned.answer
    if steps.in_place(planned.step):
        return answer["dataset"]
    return answer["dataset"]["output"] if planned.step.method == "plan_run" else answer["destination"]["path"]


def _refuse_unless_it_waits(run: dict) -> int:
    """The step the run waits before, or a refusal that says how it stands."""
    where = _where(run, alone=True)
    if where.state == NEEDS_APPROVAL:
        return where.step
    if where.state == jobs.RUNNING:
        job_id = run["recipe"]["jobs"][where.step - 1]
        raise Refused(f"Nothing was started: step {where.step} of this recipe, job {job_id}, has not ended. Follow it with job_status. "
                      "The recipe can go on when it has.", [job_id])
    raise Refused("Nothing was started: " + (where.error or "every step of this recipe is done, so there is nothing to go on with."))


def _next(run: dict, number: int) -> tuple[steps.Planned, list[steps.Planned]]:
    """The step in place at *number*, planned from the disk as it is, and the steps that start with it. Refuses
    when one of those would not do what the person approved."""
    from agent.recipes import requests_of_record
    from datasets.agent_change import plan_the_edit

    record, ids = run["recipe"], run["recipe"]["jobs"]
    asked = list(requests_of_record(record).items())
    job_id, step = asked[number - 1]
    try:
        # The jobs it follows have ended, so it is planned as the same request by itself: from the files, and with every check.
        answer, leaves = plan_the_edit(dataclasses.replace(step.request, after_jobs=[]))
        if answer["plan_id"] is None:
            raise Refused("it needs an answer now that a recipe cannot be given: "
                          + " ".join(q["question"] for q in answer["needs_an_answer"]))
    except Refused as exc:
        raise Refused(f"Step {number} of {len(ids)} cannot be done as things are, and nothing was started: {exc}",
                      exc.available) from exc
    edit = steps.Planned(job_id, step, answer)
    follow = []
    with links.planned() as promised:
        promised[job_id] = leaves
        for n in range(number, len(ids)):
            name, later = asked[n]
            if steps.in_place(later):
                break
            try:
                planned_answer, promise = steps.plan_one(later)
                follow.append(steps.as_approved(steps.Planned(name, later, planned_answer), record["plans"][n]))
            except Refused as exc:
                raise Refused(f"Nothing was started, because step {n + 1} of {len(ids)}, which is to follow, would not be what the "
                              f"person approved: {exc} The dataset is as it is. If this cannot be put right, give the recipe up "
                              "(stop_job with its id) and plan what is left by itself.", exc.available) from exc
            promised[name] = promise
    return edit, follow


def go_on(request: P.ContinueRecipe) -> dict:
    """The step the recipe waits before, planned from the disk. With the person's approval of that plan, by its id, it is
    started and the steps after it, up to the next one in place."""
    from datasets.agent_change import look_again, start

    run_id = request.run_id
    _find(run_id)
    with _alone(run_id):
        run = _find(run_id)
        number = _refuse_unless_it_waits(run)
        edit, follow = _next(run, number)
        ids, kinds = run["recipe"]["jobs"], _steps(run)
        if not request.approved:
            return {"run_id": run_id, "recipe": run["recipe"]["name"], "saved_by": run["recipe"]["saved_by"],
                    "source": run["recipe"]["source"], "step": number, "steps_in_all": len(ids), "plan_id": edit.answer["plan_id"],
                    "plan": edit.answer,
                    "then": [{"step": number + n, "does": steps.label(kinds[number + n - 1].kind)} for n in range(1, len(follow) + 1)],
                    "stops_again_before": next((n for n in range(number + 1, len(ids) + 1) if _in_place(kinds[n - 1])), None)}
        if request.plan_id is None:
            raise Refused("Nothing was started: the approval has to name the plan that the person was shown.")
        if request.plan_id != edit.answer["plan_id"]:
            _worked, changed = look_again(request.plan_id)
            raise Refused(f"Nothing was started: step {number} would not do what the person was shown: "
                          f"{changed or 'that was another plan'}. Call continue_recipe again, so that they see it as it is now.")
        begun = [start(P.StartDatasetChange(request.plan_id, approved=True), job_id=edit.job_id,
                       step_after=steps.after(edit.step))]
        not_started = None
        try:
            # From here on the edit is under way. It is never stopped for what comes after it.
            begun += steps.start(follow, after=number, of=len(ids))
        except Refused as exc:
            not_started = f"Step {number} is started and goes on. {exc}"
    return {"run_id": run_id, "started": begun, "not_started": not_started, "recipe": status(run_id)}


def give_up(run_id: str) -> dict:
    """End a run that waits for the person. Nothing more of it starts, and what is there stays."""
    with _alone(run_id):
        run = _find(run_id)
        where = _where(run, alone=True)
        if where.state == jobs.RUNNING:
            job_id = run["recipe"]["jobs"][where.step - 1]
            raise Refused(f"Step {where.step} of this recipe is at work or waits for its turn, as job {job_id}. Stop that job: the "
                          "recipe then ends with it.", [job_id])
        if where.state == NEEDS_APPROVAL:
            write_json_atomic(_dir() / f"{run_id}.json", {**run, "given_up": jobs.now()}, durable=True)
    return status(run_id)
