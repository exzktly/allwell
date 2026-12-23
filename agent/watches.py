"""Watch folder for an AI agent: wait until a folder stops changing, then do what the person approved beforehand, once.

The page's rule for when a folder has settled (``datasets/watch_folder/watch_folder_compute.py``), in a job of the agent's.
Nobody is there when it has, so the approval is given at setup and names everything: the folder, each step with its
settings, the folders that are read and written, and the place each analysis runs. :func:`run` plans the steps when the files
are there and starts them only if they stay inside that:

* no step has an open question, and none is refused;
* every new dataset goes into a folder that is still empty, and no result is replaced;
* everything read or written really lies in the approved folders, links followed, the watched files themselves included;
* an analysis runs where it would have run when it was approved.

Anything else ends the watch with the reason, and nothing is started. The watch is a process on this computer: it needs the
computer on and awake, and neither All-Well's window nor the agent.
"""

from __future__ import annotations

import dataclasses
import time
from pathlib import Path

from agent import app_jobs, jobs, plans, recipes, steps
from agent.job_process import Failed, Job, Stopped
from agent.protocol import PlanConversion, PlanRun, PlanWatch, Refused, StartWatch, read_params
from services.job_lanes import WATCH
from services.job_recipes import Recipe

_WORK = "watch"
MOST_QUIET_MINUTES = 24 * 60.0
KEEP_ON = ("This computer has to stay on and awake until the folder has settled and the work has ended. If it sleeps, the watch "
           "waits with it; if it is switched off or restarted, the watch is over, starts nothing, and has to be set up again. "
           "All-Well's window and this conversation can be closed.")
_IF_IT_STOPS = ("Nothing the watch was to start was started, unless the result names it. The files in the folder are as they were. "
                "Plan the steps for the folder now (plan_conversion, plan_run, plan_recipe), or set the watch up again with "
                "plan_watch.")


# ── what is to be done ──────────────────────────────────────────────────────

def _of_the_recipe(name: str, recipe: Recipe, folder: str) -> tuple[dict[str, app_jobs.Step], dict]:
    """The recipe's steps on *folder*, without the watch it may begin with, and how that one watches."""
    entries = recipes.chain(recipe, folder)
    how = {}
    if recipe.root_kind == "watch_folder":
        (first, _none), entries = entries[0], entries[1:]
        how = first.spec
        # What followed the watch reads the folder itself, and its settings name it already.
        entries = [(spec, [link for link in linked if link.source != first.id]) for spec, linked in entries]
    if not entries:
        raise Refused(f"The recipe {name!r} only watches: it has no step to do when the folder has settled.")
    return steps.requests_of(entries), how


def _as_asked(request: PlanWatch, folder: str) -> dict[str, app_jobs.Step]:
    if request.destination is None:
        raise Refused("Give a destination, the folder of the dataset to make, or a recipe.")
    convert = jobs.new_id("conversion")
    out = {convert: app_jobs.Step("plan_conversion", PlanConversion(folder, request.destination, request.convert))}
    if request.analyse is not None:
        out[jobs.new_id("run")] = app_jobs.Step(
            "plan_run", PlanRun(after_job=convert, settings=request.analyse, run_on=request.run_on))
    return out


def _places(asked: dict[str, app_jobs.Step]) -> tuple[list[Path], list[Path], list[Path]]:
    """``(read, written, new)``: every folder the steps name. *new* are those of the datasets they make."""
    read, written, new = [], [], []
    for step in asked.values():
        request = step.request
        if step.method == "plan_run":
            if request.path is not None:
                at = plans.absolute(request.path, "path")
                read.append(at)
                written.append((at.parent if at.name == "in" else at) / "out")
            continue
        read += [plans.absolute(getattr(request, name), name) for name in ("source", "dataset1", "dataset2")
                 if getattr(request, name, None)]
        if not request.destination:
            raise Refused("A step names no destination.")
        new.append(plans.absolute(request.destination, "destination"))
    return [p for p in read if p not in new], [*written, *new], new


def _really(folder: Path) -> list[Path]:
    """Where a dataset's folder, and the two in it, really are."""
    return [p.resolve() for p in (folder, folder / "in", folder / "out")]


def _refuse_a_taken_place(new: list[Path], written: list[Path], read: list[Path]) -> None:
    from datasets.core.agent_conversion import can_be_made

    for dest in new:
        if new.count(dest) > 1:
            raise Refused(f"Two steps would write {dest}.")
        for source in read:
            if dest == source or source in dest.parents or dest in source.parents:
                raise Refused(f"The destination {dest} and the folder {source}, which is read, lie in one another. A watch "
                              "writes outside every folder it reads.")
        can_be_made(dest)
    for place in [*new, *written]:
        if place.is_dir() and any(place.iterdir()):
            raise Refused(f"{place} is not empty. A watch writes only into new or empty folders, since nobody sees what is there "
                          "when it begins.")


def _in_advance(asked: dict[str, app_jobs.Step]) -> tuple[dict[str, dict], list[dict]]:
    """Where each analysis will run, by its job's id, and what has to be asked now, because nobody is there later."""
    from analyze.agent_run import before_the_images

    where, questions = {}, []
    for job_id, step in asked.items():
        if step.method == "plan_run":
            where[job_id], found = before_the_images(step.request.settings, step.request.run_on)
            questions += found
    return where, questions


def _doing(asked: dict[str, app_jobs.Step], where: dict[str, dict]) -> list[dict]:
    """The steps in words, for the person."""
    labels = {"plan_conversion": "Convert the files into a dataset", "plan_run": "Analyse", "plan_subset": "Copy part of a dataset",
              "plan_concatenate": "Join two datasets in time", "plan_merge_plates": "Put two datasets on one plate"}
    makes = {job_id: plans.absolute(step.request.destination, "destination") for job_id, step in asked.items()
             if step.method != "plan_run"}
    out = []
    for job_id, step in asked.items():
        said = steps.in_words(job_id, step, labels[step.method])
        if step.method == "plan_run":
            at = next((makes[name] for name in said["after_jobs"] if name in makes), None) or step.request.path
            if at is None:      # it follows another analysis, of the dataset that one followed
                at = next(d["on"] for d in out if d["job_id"] in said["after_jobs"])
            said |= {"on": str(at), "writes": str(Path(at) / "out"), "runs_on": where[job_id]}
        else:
            said |= {"on": None, "writes": str(makes[job_id]), "runs_on": None}
        out.append(said)
    return out


# ── setting one up ──────────────────────────────────────────────────────────

def _number(given: float | None, otherwise: float, what: str, *, least: float, most: float) -> float:
    value = otherwise if given is None else float(given)
    if not least <= value <= most:
        raise Refused(f"{what} must be between {least:g} and {most:g}.")
    return value


def _work_out(request: PlanWatch, was: dict | None = None) -> tuple[dict, dict]:
    """``(the record, the answer)`` of a watch as things are now. *was* is the plan it is checked against."""
    from datasets.watch_folder.watch_folder_compute import DEFAULT_QUIET_MINUTES, snapshot

    folder = plans.absolute(request.folder, "folder")
    if folder.exists() and not folder.is_dir():
        raise Refused(f"{folder} is a file. A watch waits for a folder.")
    how: dict = {}
    if request.recipe is not None:
        if request.destination is not None or request.analyse is not None or request.convert != type(request.convert)():
            raise Refused("Give a recipe, or a destination with convert and analyse, and not both: a recipe says all of that.")
        stored = Recipe.from_json(was["recipe"]) if was else recipes.named(request.recipe)[0]
        asked, how = _of_the_recipe(request.recipe, stored, str(folder))
    else:
        stored, asked = None, _as_asked(request, str(folder))
    if was:
        asked = recipes.with_the_ids(asked, was["jobs"])
    read, written, new = _places(asked)
    _refuse_a_taken_place(new, written, [folder, *read])
    where, questions = _in_advance(asked)
    quiet = _number(request.quiet_minutes, float(how.get("quiet_minutes", DEFAULT_QUIET_MINUTES)), "quiet_minutes",
                    least=0.1, most=MOST_QUIET_MINUTES)
    change = bool(how.get("require_change", True)) if request.require_change is None else request.require_change
    hours = _number(request.give_up_hours, float(how.get("give_up_hours") or 0.0), "give_up_hours", least=0.0, most=24 * 60.0)
    doing = _doing(asked, where) if not questions else []
    record = {
        "work": _WORK, "request": dataclasses.asdict(request), "recipe": stored.to_json() if stored else None, "jobs": list(asked),
        "watch_job": was["watch_job"] if was else jobs.new_id("watch"), "folder": str(folder), "quiet_minutes": quiet,
        "require_change": change, "give_up_hours": hours, "doing": doing,
        "reads": sorted({str(p) for place in {folder, *read} for p in _really(place)}),
        "writes": sorted({str(p) for place in written for p in _really(place)})}
    there = snapshot(folder)
    answer = {
        "plan_id": None if questions else plans.plan_id(record), "needs_an_answer": questions, "folder": str(folder),
        "files_there_now": None if there is None else len(there), "recipe": request.recipe,
        "settled_after_quiet_minutes": quiet, "waits_for_new_files": change, "gives_up_after_hours": hours or None,
        "steps": doing, "folders": {"reads": record["reads"], "writes": record["writes"]}, "must_stay_running": KEEP_ON,
        "warnings": _warnings(folder, there, change)}
    return record, answer


def _warnings(folder: Path, there: dict | None, change: bool) -> list[str]:
    said = []
    if there is None:
        said.append(f"{folder} does not exist yet. The watch waits for it to be made.")
    elif there and change:
        said.append(f"The folder holds {len(there)} file(s) now. The watch waits for something to change, and then takes every file "
                    "that is there, these too.")
    return said


def plan(request: PlanWatch) -> dict:
    """What the watch would wait for and then do. Nothing is written but the note of what this plan's id stands for."""
    record, answer = _work_out(request)
    if not answer["needs_an_answer"]:
        plans.remember(record)
    return answer


def _again(plan_id: str) -> tuple[dict, dict]:
    was = plans.recall(plan_id, _WORK)
    now, answer = _work_out(read_params(PlanWatch, was["request"]), was)
    if plans.plan_id(now) != plan_id:
        changed = plans.settings_changed({k: v for k, v in was.items() if k != "request"},
                                         {k: v for k, v in now.items() if k != "request"})
        raise Refused(f"What the watch would do is not what was planned: {'; '.join(changed)}. Call plan_watch again and show the "
                      "person the new plan.")
    return now, answer


def start(request: StartWatch) -> dict:
    """Begin to watch. The approval covers what the watch will start, so without it there is the checked plan and no job."""
    if request.approved:
        jobs.refuse_if_started(plans.recall(request.plan_id, _WORK)["watch_job"])
    record, answer = _again(request.plan_id)
    if not request.approved:
        return answer
    folder = Path(record["folder"])
    begun = jobs.start("watch", {"plan_id": request.plan_id}, title=f"Watch {folder.name}, then {_then(record)}", writes=None,
                       reads=[folder], lane=WATCH, if_it_stops=_IF_IT_STOPS, job_id=record["watch_job"])
    return {**begun, "must_stay_running": KEEP_ON}


def _then(record: dict) -> str:
    return ", then ".join(step["does"][0].lower() + step["does"][1:] for step in record["doing"])


# ── the job ─────────────────────────────────────────────────────────────────

def _until_settled(record: dict, job: Job, since: float) -> str:
    from datasets.watch_folder.watch_folder_compute import (
        DEFAULT_POLL_SECONDS,
        SETTLED,
        SettleTracker,
        poll_interval,
        snapshot,
    )

    tracker = SettleTracker(record["quiet_minutes"] * 60.0, require_change=record["require_change"], armed_at=since)
    began, said = time.monotonic(), None
    while True:
        scanned = time.monotonic()
        snap = snapshot(record["folder"])
        now = time.monotonic()
        status = tracker.observe(snap, now)
        job.progress(stage=status.sentence())
        if status.phase != said:
            said = status.phase
            job.log(status.sentence())
        if status.phase == SETTLED:
            return status.sentence()
        limit = record["give_up_hours"] * 3600.0
        if limit and now - began >= limit:
            raise Failed(f"It gave up after {record['give_up_hours']:g} hours without the folder settling, and nothing was started. "
                         f"{status.sentence()}")
        until = time.monotonic() + poll_interval(min(DEFAULT_POLL_SECONDS, record["quiet_minutes"] * 20.0), now - scanned)
        while time.monotonic() < until:
            if job.stop_asked():
                raise Stopped("The watch was stopped before the folder had settled, and nothing was started.")
            time.sleep(0.1)


def _outside(places: list[Path], approved: list[str]) -> list[str]:
    allowed = [Path(p) for p in approved]
    return [str(p) for p in places if not any(p == a or a in p.parents for a in allowed)]


def _touches(answer: dict, method: str) -> tuple[list[Path], list[Path]]:
    """Where a planned step really reads and writes."""
    if method == "plan_conversion":
        return [Path(answer["source"]["path"]).resolve()], _really(Path(answer["destination"]["path"]))
    if method == "plan_run":
        return [Path(answer["dataset"]["input"]).resolve()], [Path(answer["dataset"]["output_is_really"])]
    return [Path(p) for p in answer["folders"]["reads"]], [Path(p) for p in answer["folders"]["writes"]]


def _refuse_what_was_not_approved(record: dict, done: list[steps.Planned]) -> None:
    """The person's approval was for these places, for new folders, and for no question left open. Raises otherwise."""
    from datasets.watch_folder.watch_folder_compute import snapshot

    folder = Path(record["folder"])
    links = _outside([(folder / name).resolve() for name in snapshot(folder) or {}], [str(folder.resolve())])
    if folder.resolve() != folder or links:
        raise Refused(f"what is in {folder} really lies somewhere else: {', '.join(links[:3]) or folder.resolve()}")
    for question in steps.questions(done):
        raise Refused(f"All-Well needs an answer from the person: {question['question']}")
    runs_on = {step["job_id"]: step["runs_on"] for step in record["doing"]}
    for number, planned in enumerate(done, 1):
        answer, method = planned.answer, planned.step.method
        reads, writes = _touches(answer, method)
        # What an earlier step makes is read by a later one, so a place approved for writing is one for reading too.
        outside = [*_outside(reads, [*record["reads"], *record["writes"]]), *_outside(writes, record["writes"])]
        if outside:
            raise Refused(f"step {number} would use {', '.join(outside)}, which the person did not approve")
        would = answer["would_do"] if method == "plan_run" else answer["would_write"]
        if would.get("replaces_wells") or would.get("keeps_wells") or would.get("clears_leftovers", {}).get("count") or (
                method != "plan_run" and answer["destination"]["holds"]["count"]):
            raise Refused(f"step {number} would write where something is already, in {writes[0]}")
        if method == "plan_run" and answer["run_on"] != runs_on[planned.job_id]:
            raise Refused(f"step {number} would run on {answer['run_on']}, and the person approved {runs_on[planned.job_id]}")


def run(instructions: dict, job: Job) -> dict:
    """The job: watch, and then start what was approved."""
    record = plans.recall(instructions["plan_id"], _WORK)
    since = jobs.asked(record["watch_job"])["created"]
    settled = _until_settled(record, job, since)
    job.progress(stage="The folder has settled. Planning the steps")
    try:
        # Everything as the person approved it, worked out again: a destination may have been filled since, a connection changed.
        _again(instructions["plan_id"])
        done = steps.plan(_steps_of(record))
        _refuse_what_was_not_approved(record, done)
        begun = steps.start(done)
    except Refused as exc:
        raise Failed(f"{settled} Nothing was done with it, because this is not what the person approved or cannot be done: {exc}"
                     ) from exc
    for one in begun:
        job.log(f"Started {one['job_id']}: {one['title']}")
    return {"settled": settled, "started": [{"job_id": one["job_id"], "title": one["title"], "folder": one["folder"]} for one in begun],
            "warnings": sorted({text for planned in done for text in planned.answer["warnings"]}),
            "next": "Follow each job in started with job_status. Tell the person about the warnings: nobody has seen them yet.",
            "shortfall": None}


def _steps_of(record: dict) -> dict[str, app_jobs.Step]:
    request = read_params(PlanWatch, record["request"])
    asked = (_of_the_recipe(request.recipe, Recipe.from_json(record["recipe"]), record["folder"])[0] if record["recipe"]
             else _as_asked(request, record["folder"]))
    return recipes.with_the_ids(asked, record["jobs"])
