"""The Job Queue pages' controls as specs (``ui.controls``).

* The queue's header: *Clear completed*, *Clear all*, *Add job* (once the queue holds a job), *Stop job* and the
  primary *Start queue*, and the empty state's own *Add job*, on :class:`~datasets.job_queue.state.QueueViewState`.
  Recipes are applied from *Add job*'s menu (its *From a recipe* section); the Recipes tab beside the queue manages
  them.
* The Recipes page's *Open the result in Review…* box, on :class:`~datasets.job_queue.state.RecipePageState`.
* The Runs page's recipe filter, on :class:`~datasets.job_queue.state.RunsPageState`.

What a control is and when it is offered is written here; each page renders the specs where its layout wants them and
keeps them on one binder. Hand-built, and why: a row's own buttons and its ⋯ menu (``datasets.job_queue.row``, one set
per job and rebuilt with the queue). *Start queue* / *Pause queue* and *Stop job* / *Stop both jobs* are labels read from
the state.
"""

from __future__ import annotations

from datasets.job_queue.state import ALL_RECIPES
from ui.controls import spec as k
from ui.controls.spec import ControlSpec, Option

NOTHING_TO_CLEAR = "Nothing to remove: a running job is left alone, so stop it first."
NO_ANALYZE_STEP = "This recipe has no Analyze step, so there is no result to open."

_HEADER = k.Placement(k.DIALOG_FOOT)


def _clear_all_reason(store) -> str | None:
    return None if store.read("queue.clearable") else NOTHING_TO_CLEAR


QUEUE_SPECS: dict[str, ControlSpec] = {s.id: s for s in (
    ControlSpec(id="queue_clear_completed", kind=k.ACTION, label="Clear completed", button=k.QUIET, place=_HEADER,
                on_press=lambda store: store.press("clear_completed"),
                tooltip=("Remove every finished job — succeeded, failed, cancelled or blocked. Pending and running "
                         "jobs are left alone.")),
    ControlSpec(id="queue_clear_all", kind=k.ACTION, label="Clear all", button=k.QUIET, place=_HEADER,
                disabled=_clear_all_reason, on_press=lambda store: store.press("clear_all"),
                tooltip=("Remove every job from the queue, waiting or finished, after asking. A job that is running "
                         "is left alone — stop it first.")),
    # The header's Add job only once the queue holds a job: while it is empty the empty state's own Add job is the one
    # on the page (design tracker P22), rather than the same button twice a few lines apart.
    ControlSpec(id="queue_add", kind=k.ACTION, label="Add job", button=k.DEFAULT, place=_HEADER,
                visible=lambda store: bool(store.read("queue.has_jobs")),
                on_press=lambda store: store.press("add"),
                tooltip=("Open a tool's page to set up a new queued job, or queue a saved recipe on a new folder or "
                         "file.")),
    # Only while a job runs (ARCHITECTURE.md §8, *The pages*).
    ControlSpec(id="queue_stop", kind=k.ACTION, label=lambda store: "Stop both jobs" if int(store.read("queue.running_jobs") or 0) > 1 else "Stop job",
                button=k.DESTRUCTIVE, place=_HEADER,
                visible=lambda store: int(store.read("queue.running_jobs") or 0) > 0,
                on_press=lambda store: store.press("stop"),
                tooltip=("Cancel the running job outright, discarding whatever it has in flight. Pause queue winds "
                         "it down instead, keeping its progress.")),
    ControlSpec(id="queue_start", kind=k.ACTION, label=lambda store: "Pause queue" if store.read("queue.started") else "Start queue",
                button=k.PRIMARY, place=_HEADER,
                on_press=lambda store: store.press("start")),
    ControlSpec(id="queue_add_empty", kind=k.ACTION, label="Add job", button=k.DEFAULT, place=_HEADER,
                on_press=lambda store: store.press("add_empty"),
                tooltip=("Open a tool's page to set up a new queued job, or queue a saved recipe on a new folder or "
                         "file.")),
)}


def _no_analyze_step(store) -> str | None:
    return None if store.read("recipe.open_available") else NO_ANALYZE_STEP


OPEN_RESULT = ControlSpec(
    id="recipe_open_result", kind=k.CHECKBOX, label="Open the result in Review when the last Analyze step finishes",
    place=k.card("Recipe"), bind="recipe.open_result", disabled=_no_analyze_step,
    tooltip=("Switches to Review only if nobody is using the app at that moment. If you are working in another pane, "
             "the result loads in Review behind you; if you are reading another dataset in Review, it is left alone "
             "and the run says the result is ready. Applies to runs applied from now on."))


def _filter_options(store) -> list[Option]:
    return [Option(name, name) for name in (ALL_RECIPES, *store.read("runs.names"))]


RUNS_FILTER = ControlSpec(
    id="runs_recipe_filter", kind=k.CHOICE, label="Recipe", place=k.card("Runs"), bind="runs.filter",
    options=_filter_options, label_hidden="the row's own caption reads “Recipe”")

__all__ = ["ALL_RECIPES", "NO_ANALYZE_STEP", "NOTHING_TO_CLEAR", "OPEN_RESULT", "QUEUE_SPECS", "RUNS_FILTER"]
