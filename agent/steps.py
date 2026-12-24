"""Several steps of work planned as one and started as one: what a recipe and a watch have in common.

A step comes as the app's own queue entry (``services/job_recipes.instantiate``) and is turned into the request an agent
would have made for it (``agent/app_jobs.py``). Each is planned by that request's own planner, in order, a later one on what
an earlier one promises (``agent/links.py``), so whatever would refuse the request refuses the step. The jobs get their ids
when they are planned: the links between them are then part of what is approved, and starting a plan a second time meets the
job that is already there (:func:`agent.jobs.start`).
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable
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


def requests_of(chain: list[tuple[JobSpec, list[ChainLink]]]) -> dict[str, app_jobs.Step]:
    """Each entry's request, by the id its job will have. The entries' own ids are only names for the links."""
    ids: dict[str, str] = {}
    steps = {}
    for spec, linked in chain:
        try:
            step = app_jobs.request_of(spec.kind, spec.spec, list(dict.fromkeys(ids[link.source] for link in linked)))
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            raise Refused(f"The step \"{label(spec.kind)}\" of this recipe is damaged or not complete ({type(exc).__name__}: {exc}), "
                          "so it cannot be done.") from exc
        ids[spec.id] = jobs.new_id(_JOB_KIND.get(step.method, "dataset-change"))
        steps[ids[spec.id]] = step
    return steps


def _planner(method: str) -> Callable[[Any], tuple[dict, dict | None]]:
    if method == "plan_conversion":
        from datasets.agent_conversion import plan_with_promise
    elif method == "plan_run":
        from analyze.agent_run import plan_with_promise
    else:
        from datasets.agent_change import plan_with_promise
    return plan_with_promise


def plan(steps: dict[str, app_jobs.Step]) -> list[Planned]:
    """Every step worked out, in order. A refusal says which step it is of."""
    done = []
    with links.planned() as promised:
        for number, (job_id, step) in enumerate(steps.items(), 1):
            try:
                if step.method == "plan_conversion":
                    from datasets.agent_conversion import without_idle

                    step = dataclasses.replace(step, request=without_idle(step.request))
                answer, promise = _planner(step.method)(step.request)
                if answer["plan_id"] and step.method == "plan_run":
                    app_jobs.refuse_other_options(step.opts, plans.recall(answer["plan_id"], "run")["settings"])
            except Refused as exc:
                raise Refused(f"Step {number} of {len(steps)}: {exc}", exc.available) from exc
            done.append(Planned(job_id, step, answer))
            if answer["plan_id"] is None:
                break           # what follows cannot be worked out before this is answered
            if promise is not None:
                promised[job_id] = promise
    return done


def questions(done: list[Planned]) -> list[dict]:
    return [q for planned in done for q in planned.answer["needs_an_answer"]]


def _start_one(planned: Planned) -> dict:
    plan_id, request = planned.answer["plan_id"], planned.step.request
    if planned.step.method == "plan_conversion":
        from datasets.agent_conversion import start

        started = P.StartConversion(request.source, request.destination, plan_id, request.settings, approved=True)
    elif planned.step.method == "plan_run":
        from analyze.agent_run import start

        started = P.StartRun(plan_id=plan_id, approved=True, **{f.name: getattr(request, f.name)
                                                                for f in dataclasses.fields(request)})
    else:
        from datasets.agent_change import start

        started = P.StartDatasetChange(plan_id, approved=True)
    return start(started, job_id=planned.job_id)


def start(done: list[Planned]) -> list[dict]:
    """Begin every step as the person approved it. When one cannot begin, those that did are stopped, and that is said."""
    begun: list[dict] = []
    for number, planned in enumerate(done, 1):
        try:
            begun.append(_start_one(planned))
        except Exception as exc:
            for job in reversed(begun):
                jobs.stop(job["job_id"])
            if not isinstance(exc, Refused):
                raise
            names = ", ".join(job["job_id"] for job in begun)
            raise Refused(f"Step {number} of {len(done)} could not be started: {exc}" + (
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
