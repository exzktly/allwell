"""Several steps of work planned as one and started as one: what a recipe and a watch have in common.

A step comes as the app's own queue entry (``services/job_recipes.instantiate``) and is turned into the request an agent
would have made for it (``agent/app_jobs.py``). Each is planned by that request's own planner, in order, a later one on what
an earlier one promises (``agent/links.py``), so whatever would refuse the request refuses the step. The jobs get their ids
when they are planned: the links between them are then part of what is approved, and starting a plan a second time meets the
job that is already there (:func:`agent.jobs.start`).
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Iterator
from typing import Any

from agent import app_jobs, jobs, links, plans
from agent import protocol as P
from agent.protocol import Refused
from services.job_kinds import KIND_LABEL
from services.job_queue import ChainLink, JobSpec

#: What the job of a step is called, by the method that plans it.
_JOB_KIND = {"plan_conversion": "conversion", "plan_run": "run"}


@dataclasses.dataclass(frozen=True)
class Planned:
    """One step, worked out against the disk and against what the steps before it promise."""

    job_id: str
    step: app_jobs.Step
    #: The planner's own answer.
    answer: dict

    def told(self) -> dict:
        return {"job_id": self.job_id, "method": self.step.method, "after_jobs": after(self.step), "plan": self.answer}


def after(step: app_jobs.Step) -> list[str]:
    request = step.request
    job_id = getattr(request, "after_job", None)
    return [job_id] if job_id else list(getattr(request, "after_jobs", ()))


def _after_the_edits(chain: list[tuple[JobSpec, list[ChainLink]]]) -> Iterator[tuple[JobSpec, list[str]]]:
    """Each entry with the entries it follows. One that reads a dataset which an earlier entry changes in place follows that
    entry, whichever its link names: linked to the one that made the dataset, it would be planned on what is there no more."""
    edited: dict[str, str] = {}
    for spec, linked in chain:
        sources = {link.target: link.source for link in linked}
        sources |= {key: edited[folder] for key, folder in app_jobs.reads_of(spec.kind, spec.spec).items() if folder in edited}
        yield spec, list(dict.fromkeys(sources.values()))
        changed = app_jobs.in_place_folder(spec.kind, spec.spec)
        if changed:
            edited[changed] = spec.id


def requests_of(chain: list[tuple[JobSpec, list[ChainLink]]], *, asks_again: bool = False) -> dict[str, app_jobs.Step]:
    """Each entry's request, by the id its job will have. The entries' own ids are only names for the links. A step in place is
    refused unless what runs the chain stops there and *asks_again*."""
    ids: dict[str, str] = {}
    steps = {}
    for spec, sources in _after_the_edits(chain):
        try:
            step = app_jobs.request_of(spec.kind, spec.spec, [ids[source] for source in sources], asks_again=asks_again)
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            raise Refused(f"The step \"{label(spec.kind)}\" of this recipe is damaged or not complete ({type(exc).__name__}: {exc}), "
                          "so it cannot be done.") from exc
        ids[spec.id] = jobs.new_id(_JOB_KIND.get(step.method, "dataset-change"))
        steps[ids[spec.id]] = step
    return steps


def _planner(method: str) -> Callable[[Any], tuple[dict, dict | None]]:
    if method == "plan_conversion":
        # heavy: would load numpy, tifffile
        from datasets.agent_conversion import plan_with_promise
    elif method == "plan_run":
        # heavy: would load PySide6, numpy, tifffile
        from analyze.agent_run import plan_with_promise
    else:
        # heavy: would load numpy, pandas, tifffile
        from datasets.agent_change import plan_with_promise
    return plan_with_promise


def in_place(step: app_jobs.Step) -> bool:
    """Whether *step* changes a dataset's own raw archives, and so has to be approved by itself."""
    return bool(getattr(step.request, "in_place", False))


def plan_one(step: app_jobs.Step) -> tuple[dict, dict | None]:
    """The answer of *step*'s own planner, and what it promises. One in place is only looked at from afar: what it deletes or
    adds is worked out when the steps before it have ended."""
    if in_place(step):
        # heavy: would load numpy, pandas, tifffile
        from datasets.agent_change import look_ahead

        return look_ahead(step.request)
    answer, promise = _planner(step.method)(step.request)
    if answer["plan_id"] and step.method == "plan_run":
        app_jobs.refuse_other_options(step.opts, plans.recall(answer["plan_id"], "run")["settings"])
    return answer, promise


def plan(steps: dict[str, app_jobs.Step]) -> list[Planned]:
    """Every step worked out, in order. A refusal says which step it is of."""
    done = []
    with links.planned() as promised:
        for number, (job_id, step) in enumerate(steps.items(), 1):
            try:
                if step.method == "plan_conversion":
                    # heavy: would load numpy, tifffile
                    from datasets.agent_conversion import without_idle

                    step = dataclasses.replace(step, request=without_idle(step.request))
                answer, promise = plan_one(step)
            except Refused as exc:
                raise Refused(f"Step {number} of {len(steps)}: {exc}", exc.available) from exc
            done.append(Planned(job_id, step, answer))
            if answer["plan_id"] is None:
                break           # what follows cannot be worked out before this is answered
            promised[job_id] = promise
    return done


def questions(done: list[Planned]) -> list[dict]:
    return [q for planned in done for q in planned.answer["needs_an_answer"]]


def _start_one(planned: Planned, *, approved: bool = True) -> dict:
    """Begin a step, or without *approved* only see that it still is what its plan says."""
    plan_id, request = planned.answer["plan_id"], planned.step.request
    if planned.step.method == "plan_conversion":
        # name: start means something else in this module
        from datasets.agent_conversion import start

        started = P.StartConversion(request.source, request.destination, plan_id, request.settings, approved=approved)
    elif planned.step.method == "plan_run":
        # name: start means something else in this module
        from analyze.agent_run import start

        started = P.StartRun(plan_id=plan_id, approved=approved, **{f.name: getattr(request, f.name)
                                                                    for f in dataclasses.fields(request)})
    else:
        # name: start means something else in this module
        from datasets.agent_change import start

        started = P.StartDatasetChange(plan_id, approved=approved)
    return start(started, job_id=planned.job_id)


def as_approved(planned: Planned, plan_id: str) -> Planned:
    """*planned* under the id it was approved with, or a refusal that says what is otherwise. The ids also differ where a
    warning has gone by itself, which its own start lets pass."""
    if planned.answer["plan_id"] == plan_id:
        return planned
    was = dataclasses.replace(planned, answer={**planned.answer, "plan_id": plan_id})
    _start_one(was, approved=False)
    return was


def start(done: list[Planned], *, after: int = 0, of: int | None = None) -> list[dict]:
    """Begin every step as the person approved it. When one cannot begin, those that did are stopped, and that is said. They
    are the steps that come *after* so many others, *of* so many in all."""
    begun: list[dict] = []
    for number, planned in enumerate(done, after + 1):
        try:
            begun.append(_start_one(planned))
        except Exception as exc:
            for job in reversed(begun):
                jobs.stop(job["job_id"])
            if not isinstance(exc, Refused):
                raise
            names = ", ".join(job["job_id"] for job in begun)
            raise Refused(f"Step {number} of {of or len(done)} could not be started: {exc}" + (
                "" if after and not begun else
                f" The steps before it were asked to stop: {names}. Look at each with job_status." if begun else
                " Nothing was started."), exc.available) from exc
    return begun


# ── a step in words, before there is anything to plan it on ─────────────────

def _said(value: Any, prefix: str = "") -> list[str]:
    """Every setting of a request that is not at its default, by its name."""
    said = []
    for field in dataclasses.fields(value):
        given = getattr(value, field.name)
        default = (field.default_factory() if field.default_factory is not dataclasses.MISSING else field.default)
        if given == default:
            continue
        if dataclasses.is_dataclass(given):
            said += _said(given)
            continue
        # ``other`` of a run: the Analyze form's controls, by their own names.
        for name, one in given.items() if isinstance(given, dict) else [(field.name, given)]:
            shown = (", ".join(map(str, one)) if isinstance(one, list) else "yes" if one is True else "no" if one is False
                     else str(one))
            said.append(f"{prefix}{name.removeprefix('analyze_').replace('_', ' ')}: {shown}")
    return said


def in_words(job_id: str, step: app_jobs.Step, label: str) -> dict:
    """What a step does, from its request alone. The jobs it follows are left to the order the steps are named in."""
    return {"job_id": job_id, "does": label, "after_jobs": after(step),
            "settings": [line for line in _said(step.request) if not line.startswith(("after job", "destination:"))]}


def label(kind: str) -> str:
    return KIND_LABEL.get(kind, kind)
