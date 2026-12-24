"""Recipes for an AI agent: the app's own (``services/job_recipes.py``), listed, read, saved and run.

The person's recipes are read from the app's folder. An open window keeps those in memory and writes the file whole, so what
an agent saves goes to a file of the agent's own, in the same format. A recipe that an agent runs is no job in the person's
queue: each step becomes the request the agent would have made, all of them are planned before the person is asked once about
the whole, and each is then a job of the agent's (``agent/steps.py``). A step in place is not approved with the rest: the
recipe stops before it (``agent/recipe_runs.py``).
"""

from __future__ import annotations

import dataclasses
import json
import os
from pathlib import Path

from agent import app_jobs, jobs, plans, recipe_runs, steps
from agent.persons_files import app_folder
from agent.protocol import PlanRecipe, Refused, StartRecipe
from services import job_recipes as store
from services.job_kinds import CHAIN_KIND, planned_output
from services.job_queue import ChainLink, JobSpec
from services.job_recipes import Recipe, RecipeError
from util.state_dir import gui_state_dir

_WORK = "recipe"
PERSON, AGENT = "the person", "an agent"
_KEPT_WHERE = ("It is kept with the agent's own recipes, which All-Well's Job Queue page does not show. The person's own recipes are "
               "never changed.")


# ── the two stores ──────────────────────────────────────────────────────────

def _unread(folder: Path, found: list[Recipe]) -> str | None:
    """What to say of a recipe file that is there and of which not everything could be read."""
    path = store.recipes_path(folder)
    if not path.is_file():
        return None
    try:
        there = len(json.loads(path.read_text(encoding="utf-8"))["recipes"])
    except (OSError, ValueError, KeyError, TypeError):
        return f"{path} could not be read, so the recipes in it are not listed."
    return f"{there - len(found)} recipe(s) in {path} are damaged and not listed." if there != len(found) else None


def _all() -> tuple[dict[str, tuple[Recipe, str]], list[str]]:
    """Every recipe by the name to call it by, with who saved it. The person's keep their names; one of the agent's that has
    the name of one the person saved later is told apart by who saved it."""
    persons, own = store.load_recipes(app_folder()), store.load_recipes(gui_state_dir())
    found = {r.name: (r, PERSON) for r in persons}
    for recipe in own:
        found[f"{recipe.name} (agent)" if recipe.name in found else recipe.name] = (recipe, AGENT)
    return found, [note for note in (_unread(app_folder(), persons), _unread(gui_state_dir(), own)) if note]


def named(name: str) -> tuple[Recipe, str]:
    found, notes = _all()
    if name not in found:
        raise Refused(" ".join([f"There is no recipe {name!r}.", *notes]), sorted(found))
    return found[name]


def listed() -> dict:
    found, notes = _all()
    return {"recipes": [{"name": name, "saved_by": by, "steps": recipe.summary(), "starts_from": _wants(recipe)}
                        for name, (recipe, by) in found.items()], "notes": notes}


def _wants(recipe: Recipe) -> str:
    if recipe.root_kind == "watch_folder":
        return "a folder to watch"
    return "a file" if recipe.wants_file() else "a folder"


def _paths_in(value: object) -> list[str]:
    """The absolute paths a recipe names, which stay the same whatever it is applied to."""
    if isinstance(value, dict):
        return [p for v in value.values() for p in _paths_in(v)]
    if isinstance(value, list):
        return [p for v in value for p in _paths_in(v)]
    return [value] if isinstance(value, str) and Path(value).is_absolute() else []


def read(name: str) -> dict:
    """A recipe with every setting of every step. ``fixed_paths`` are the places it names whatever it is applied to."""
    recipe, by = named(name)
    return {"name": name, "saved_by": by, "steps": recipe.summary(), "starts_from": _wants(recipe), "notes": recipe.notes,
            "each_step": [{"does": steps.label(step.kind), "settings": step.spec,
                           "takes_from": {link.target: f"step {link.step + 1}" for link in step.links}}
                          for step in recipe.steps],
            "fixed_paths": sorted({p for step in recipe.steps for p in _paths_in(step.spec)}),
            "what_stands_for_the_input": f"{store.SOURCE} is the file or folder the recipe is applied to, {store.SOURCE_PARENT} the "
                                         f"folder it lies in, {store.SOURCE_NAME} its name."}


# ── saving ──────────────────────────────────────────────────────────────────

def _chain_of(job_id: str) -> list[JobSpec]:
    """An agent's jobs as the app's queue would hold them, oldest first, linked as they are."""
    begun = {name: jobs.asked(name) for name in reversed(jobs.every())}
    specs = [JobSpec(id=name, kind=(job["app_job"] or {}).get("kind", ""), label=job["title"],
                     spec=(job["app_job"] or {}).get("spec", {})) for name, job in begun.items()]
    for spec in specs:
        links = []
        for source in begun[spec.id]["after"]:
            if begun[spec.id]["app_job"] is None:       # no recipe can hold it, which is said below if it belongs to this chain
                links.append(ChainLink(source, "", CHAIN_KIND))
                continue
            made = begun[source]["makes"]["folder"] if source in begun else None
            keys = app_jobs.READS.get(spec.kind, ())
            # Which of its inputs that is: an analysis has one, and a tool names two datasets.
            target = next((key for key in keys if len(keys) == 1 or spec.spec[key] == made), None)
            if made is None or target is None:
                raise Refused(f"Job {source}, which {spec.id} followed, is not on record any more, so the chain is not whole.")
            links.append(ChainLink(source, target, CHAIN_KIND))
        spec.set_links(links)
    _link_the_edits(specs)
    for name in store.connected(specs, job_id):
        if begun[name]["app_job"] is None:
            raise Refused(f"Job {name} ({begun[name]['title']}) is no step a recipe can hold. A recipe is made of conversions, "
                          "Concatenate, Subset, Merge plates and analyses, and not of a sample dataset or its own settings.")
    return specs


def _link_the_edits(specs: list[JobSpec]) -> None:
    """Join a change in place to the jobs before and after it on the same dataset. Approved by itself it names none of them,
    since it began only when they had ended."""
    last: dict[str, JobSpec] = {}
    for spec in specs:
        links, edits = spec.links(), app_jobs.in_place_folder(spec.kind, spec.spec)
        for key, folder in app_jobs.reads_of(spec.kind, spec.spec).items():
            before = last.get(folder)
            if before is not None and key not in {link.target for link in links} and (
                    folder == edits or app_jobs.in_place_folder(before.kind, before.spec)):
                links.append(ChainLink(before.id, key, CHAIN_KIND))
        spec.set_links(links)
        written = planned_output(spec.kind, spec.spec)
        if written:
            last[os.path.normpath(written)] = spec


def save(name: str, job_id: str) -> dict:
    """Keep the chain *job_id* belongs to, without what was only about that one acquisition."""
    jobs.asked(job_id)
    name = name.strip()
    if name in {r.name for r in store.load_recipes(app_folder())}:
        raise Refused(f"The person has a recipe called {name!r}. Choose another name.")
    try:
        recipe = store.recipe_from_chain(name, _chain_of(job_id), job_id)
    except RecipeError as exc:
        raise Refused(str(exc)) from exc
    for step in recipe.steps:
        app_jobs.refuse_in_place(step.kind, step.spec, asks_again=True)
    own = store.load_recipes(gui_state_dir())
    unread = _unread(gui_state_dir(), own)
    if unread:
        raise Refused(f"{unread} Saving now would lose them, so nothing was saved.")
    store.save_recipes(store.with_recipe(own, recipe), gui_state_dir())
    return {"saved": read(name), "replaced_one_of_that_name": name in {r.name for r in own}, "note": _KEPT_WHERE}


# ── running ─────────────────────────────────────────────────────────────────

def chain(recipe: Recipe, source: str) -> list[tuple[JobSpec, list[ChainLink]]]:
    """The recipe's entries for *source*."""
    if not recipe.steps:
        raise Refused(f"The recipe {recipe.name!r} has no steps, so there is nothing to do.")
    count = iter(range(len(recipe.steps)))
    try:
        return store.instantiate(recipe, source, lambda: f"step {next(count) + 1}")
    except (RecipeError, KeyError, TypeError, AttributeError) as exc:
        raise Refused(f"The recipe {recipe.name!r} cannot be used: {exc}") from exc


def _answer(record: dict, done: list[steps.Planned]) -> dict:
    asked = steps.questions(done)
    return {"plan_id": None if asked else plans.plan_id(record), "recipe": record["name"], "saved_by": record["saved_by"],
            "source": record["source"], "needs_an_answer": asked, "steps_in_all": len(record["jobs"]),
            "steps": [planned.told() for planned in done],
            "stops_before": [n for n, planned in enumerate(done, 1) if steps.in_place(planned.step)],
            "note": "A recipe cannot be given an answer: it runs as it was saved. Make each step's own plan instead (plan_conversion "
                    "and the others), with the person's answers." if asked else None}


def requests_of_record(record: dict) -> dict[str, app_jobs.Step]:
    """The requests of the recipe that *record* was made of, by their jobs' ids: those it names, or new ones."""
    asked = steps.requests_of(chain(Recipe.from_json(record["recipe"]), record["source"]), asks_again=True)
    return with_the_ids(asked, record["jobs"]) if record.get("jobs") else asked


def _work_out(record: dict) -> tuple[list[steps.Planned], dict]:
    """The steps of *record* as things are now, and the record that makes."""
    asked = requests_of_record(record)
    done = steps.plan(asked)
    return done, {**record, "jobs": list(asked), "plans": [planned.answer["plan_id"] for planned in done]}


def with_the_ids(asked: dict[str, app_jobs.Step], ids: list[str]) -> dict[str, app_jobs.Step]:
    """The same steps under the ids they were approved with."""
    new = dict(zip(asked, ids, strict=True))
    out = {}
    for job_id, step in asked.items():
        changes: dict = {}
        if getattr(step.request, "after_job", None):
            changes["after_job"] = new[step.request.after_job]
        if getattr(step.request, "after_jobs", None):
            changes["after_jobs"] = [new[name] for name in step.request.after_jobs]
        out[new[job_id]] = dataclasses.replace(step, request=dataclasses.replace(step.request, **changes)) if changes else step
    return out


def plan(request: PlanRecipe) -> dict:
    recipe, by = named(request.name)
    if recipe.root_kind == "watch_folder":
        raise Refused(f"The recipe {request.name!r} begins by watching a folder. Set that up with plan_watch, naming the recipe there.")
    source = str(plans.absolute(request.source, "source"))
    done, record = _work_out({"work": _WORK, "name": request.name, "saved_by": by, "recipe": recipe.to_json(), "source": source})
    if not steps.questions(done):
        plans.remember(record)
    return _answer(record, done)


def start(request: StartRecipe) -> dict:
    """Begin every step, or those before the first one in place. The recipe is the one that was planned, whatever has become
    of the saved one since."""
    was = plans.recall(request.plan_id, _WORK)
    if request.approved:
        recipe_runs.refuse_if_begun(request.plan_id)
        jobs.refuse_if_started(was["jobs"][0])
    done, now = _work_out(was)
    if plans.plan_id(now) != request.plan_id:
        differs = [str(n) for n, (a, b) in enumerate(zip(was["plans"], [*now["plans"], *[None] * len(was["plans"])], strict=False), 1)
                   if a != b]
        raise Refused(f"What the recipe would do is not what was planned: step {', '.join(differs)} would do something else now, "
                      "because a file, a folder or a setting has changed. Call plan_recipe again and show the person the new plan.")
    if not request.approved:
        return _answer(now, done)
    if any(steps.in_place(planned.step) for planned in done):
        return recipe_runs.begin(request.plan_id, now, done)
    return {"started": steps.start(done)}
