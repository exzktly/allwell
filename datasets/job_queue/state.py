"""What the Job Queue pages show of their own, as typed objects.

The queue's jobs are the :class:`~services.job_queue.JobSpec` list the controller owns; these are the few facts the
pages' controls are drawn from, which they used to hold in widget flags (``setEnabled``, ``setVisible``). The controls
are specs (``datasets.job_queue.controls``) on one binder per page.
"""

from __future__ import annotations

from dataclasses import dataclass, field

#: The Runs filter's first entry: every recipe.
ALL_RECIPES = "All recipes"


@dataclass
class QueueViewState:
    """The Job Queue page's header."""

    #: The queue is started (the primary reads *Pause queue*).
    started: bool = False
    #: How many jobs are in flight (local, and a remote Analyze beside it).
    running_jobs: int = 0
    #: There is a job *Clear all* would remove: any that is not running.
    clearable: bool = False
    #: The queue holds a job. While it holds none the empty state carries the page's one *Add job*.
    has_jobs: bool = False


@dataclass
class RecipePageState:
    """The selected recipe's setting on the Recipes page."""

    #: Open the result in Review when the last Analyze step finishes.
    open_result: bool = False
    #: The selected recipe has an Analyze step, so there is a result to open.
    open_available: bool = False


@dataclass
class RunsPageState:
    """The Runs page's recipe filter."""

    #: The recipe names the filter offers after *All recipes*.
    names: list[str] = field(default_factory=list)
    #: The chosen entry (:data:`ALL_RECIPES`, or a recipe's name).
    filter: str = ALL_RECIPES
