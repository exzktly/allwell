"""A module belongs to the narrowest scope that contains every one of its users.

This is the rule the last three structural defects in this repository all broke,
and it is the rule that makes the others decidable. `theme.py` sat at the root
while only widgets read it. Five infrastructure modules sat inside the Review
pane while all three panes read them. What is left after those two sweeps is the
same shape once more: modules inside one pane that another pane imports.

Stated as a measurement rather than a taste: **if a module inside pane P is
imported from outside P, it is not P's module.** Either it is shared — in which
case it belongs in a root-level package, where the arrow runs one way from panes
into shared code — or the importer should not have reached for it. Both readings
are worth a decision; neither is served by leaving it where it is.

Nothing enforces this by accident. An import resolves identically wherever the
file sits, so a misplaced module costs nothing until someone has to work out who
owns what, and by then a dozen call sites have made the placement look
deliberate. That is why the drift is one-way and why this is a test.

The roster below is the exemption list, and an entry is a *decision with a
reason*, never an absence. A module left inside a pane on purpose and one nobody
got round to moving are indistinguishable in a directory listing six months
later; the reason is the only thing that tells them apart.
"""
from __future__ import annotations

import ast
from collections import defaultdict

from tests._repo_scan import REPO_ROOT, parse_source, python_sources

#: The three panes. A module under one of these is that pane's unless the
#: roster below says why it is not.
PANES = ("review", "analyze", "datasets")

#: Each pane's entry point — the one module `allwell.py` is entitled to import
#: in order to build the window. The shell has to reach *something* in each pane;
#: naming which module keeps that from becoming a licence to reach anything.
#:
#: Everything else the shell touches is a crossing like any other and needs a
#: reason in ALLOWED below, which is what makes the shell's remaining reaches
#: into pane internals visible as the debt they are rather than as plumbing.
PANE_ENTRY_POINTS = {
    "review/__init__.py": "ReviewApp, via the package's lazy __getattr__",
    "analyze/tab.py": "AnalyzeTab",
    "datasets/tab.py": "DatasetsTab",
}

#: Modules inside a pane that another part of the application imports anyway,
#: each with the measurement that justifies leaving it there.
#:
#: The test for an entry is not "is it used by two panes" — that is what puts it
#: on this list. The test is "what would moving it cost": a module that carries
#: its pane's internals with it cannot be lifted without lifting them too, and a
#: root package that reaches back down into a pane is worse than the misplacement
#: it was meant to fix.
ALLOWED: dict[str, str] = {
    "analyze/agent_inspect.py":
        "What the Analyze page would say of an input folder, told to an agent by `allwell_agent.py`. It holds the parts of "
        "the dataset `analyze/agent_run.py` plans a run from, and asks this pane's nanowell hook.",
    "analyze/agent_connection.py":
        "The tests of this pane's Manage Remotes, for the agent worker: `allwell_agent.py` calls it to begin one and "
        "`agent/job_process.py` to do one. It names and checks a saved connection by the functions of `analyze/agent_run.py`.",
    "analyze/agent_node.py":
        "Request a node of this pane's Manage Remotes, for the agent worker: `allwell_agent.py` calls it to ask for one and "
        "`agent/job_process.py` to keep it. It names and checks a saved connection by the functions of `analyze/agent_run.py`.",
    "analyze/agent_resume.py":
        "Resume of this pane, for the agent worker: `allwell_agent.py` calls it for the plan. It takes what the pane's own "
        "`AnalyzeSuspendMixin` offers and plans it with `analyze/agent_run.py`.",
    "analyze/agent_run.py":
        "The Analyze pane's half of the agent worker, for the same reason as the converter's below: `allwell_agent.py` calls "
        "it to plan and start a run and `agent/job_process.py` to do one, and it is made of this pane's own options, "
        "preflight and run spec.",
    "analyze/agent_storage.py":
        "The Storage window of this pane's Manage Remotes, for the agent worker: `allwell_agent.py` calls it to list and plan and "
        "`agent/job_process.py` to delete. Its words are the window's (`analyze/remote_storage_dialog.py`).",
    "analyze/run_window.py":
        "The window of a run an AI agent started, which `agent/job_window.py` opens in a process of its own. It is the Analyze page's own "
        "progress mixin over the run dashboard, so it can only be this pane's.",
    "datasets/job_window.py":
        "The window of a conversion or a change of datasets an AI agent started, which `agent/job_window.py` opens in a process of its own. "
        "It gives each tool the dashboard of its own page.",
    "analyze/agent_run_settings.py":
        "The settings an agent can give a run, as the Analyze form's options. `agent/app_jobs.py` reads the untouched form from "
        "it, to tell what a stored recipe's analysis changed. It is this form's own defaults and rules, so it cannot travel.",
    "datasets/core/agent_conversion.py":
        "What the converters' agent modules share. A watch (`agent/watches.py`) asks `can_be_made` whether its destination can be "
        "made, as the conversion it starts will. The rest is this pane's own import plans and markers.",
    "datasets/watch_folder/watch_folder_compute.py":
        "The Watch Folder page's rule for when a folder has settled. `agent/watches.py` waits by the same rule in a job of its "
        "own. It is that tool's logic, so removing the tool must take it along.",
    "datasets/agent_change.py":
        "The same half for the tools that work on datasets (Concatenate, Subset, Merge plates, Validate's repairs): "
        "`allwell_agent.py` calls it to plan and start one and `agent/job_process.py` to run it. Its imports are those tools' "
        "own planners and executors, by way of each tool's agent module, so in `agent/` it would reach into this pane for them.",
    "datasets/agent_sample.py":
        "The Sample Data page's half of the agent worker: `allwell_agent.py` calls it to list, plan and start a sample, "
        "`agent/job_process.py` to make one, and `agent/samples.py` asks it which sample a folder is. It is made of that page's "
        "catalogue, downloader and preparers and of Zip Loose Folder's converter, which are this pane's.",
    "datasets/agent_conversion.py":
        "The converters' half of the agent worker, as `review/features/agent/` is Review's. `allwell_agent.py` "
        "calls it to plan and start a conversion and `agent/job_process.py` to run one. It hands the work to each tool's "
        "own `agent_conversion.py`, made of that tool's planning, executor and markers, so in `agent/` it would reach into "
        "this pane for all of its imports.",
    "datasets/validate/agent_validate.py":
        "The Validate tool's half of the agent worker, as `agent_conversion.py` is the converter's: `allwell_agent.py` calls "
        "it, and it is that tool's own report with what to do about each kind of finding, so removing the tool must take it "
        "along.",
    "review/features/view_3d/_gl_probe.py":
        "The 3-D view's graphics check, run as a child process. A frozen app has no Python to run it with, so "
        "`all_well_launcher.py` dispatches `--run-gl-probe` to it, importing it only on that flag. It imports nothing "
        "first-party and is part of the feature: deleting `review/features/view_3d/` deletes it with the only caller "
        "that passes the flag, which a root package would not.",
    "review/features/view_3d/_gl_still.py":
        "One picture of the 3-D view for an AI agent, drawn in a child process. Run as the check above is, by path or by "
        "the launcher's `--run-gl-still`, for the same reasons, and drawn by the view's own canvas.",
    "review/core/tab_controller.py":
        "The title bar asks `current_centre_tab` which Review leaf is showing, "
        "to pick the help topic for it — a question only Review can answer "
        "about itself. The module reaches deep into Review's internals, the "
        "fold-change scopes and the persistence layer among them, so it cannot "
        "travel; the roster of panes that used to sit beside it did, to "
        "`core/panes.py`.",
    "review/core/inspector_service.py":
        "The window builds phone layout's shell, and the shell's Controls sheet is "
        "the phone host of Review's one inspector: the window hands the shell that "
        "inspector and registers the shell as its host (`inspector`, `fill`, "
        "`set_phone_host`). The service finds a page's panels through Review's "
        "tab controller and widget registry, so it cannot travel; `ui/` may not "
        "import a pane, which is why the window does the wiring.",
    "review/core/reset_scopes_view.py":
        "The title bar's two reset actions (`prompt_reset_view`, "
        "`prompt_reset_analysis`) live here because the scopes they reset are "
        "Review's, and the prompt is about Review's state. Reached from the "
        "shell rather than from another pane.",
    "review/core/recipe_view.py":
        "The title bar's copy-analysis action (`prompt_copy_analysis`) lives "
        "here for the reason the reset actions beside it do: what it copies is "
        "Review's analysis state, read and written through Review's persistence "
        "layer, and the dialog is about that state. Reached from the shell "
        "rather than from another pane.",
    "review/core/plot_card_actions.py":
        "The title bar reads `PLOT_CARD_ATTRS` to decide which menu entries to "
        "enable. Plotting is Review's subject outright, and the module reaches "
        "the plot orchestrator to do it.",
    "review/core/window_close.py":
        "The window calls `save_before_close` as it closes, to make the Review "
        "pane write what it holds unsaved: the shell asking a pane to do "
        "something. The viewer in a window of its own calls it too. It folds "
        "the pane's own half-typed edits into the pane's state and drains the "
        "pane's saves, so it cannot travel.",
    "review/features/home/controller.py":
        "The title bar asks `current_help_subject` which help topic the open "
        "Home page maps to — a question only Home can answer about itself.",
    "review/features/barplot/renderer.py":
        "Batch Export re-renders a bar plot off-screen through `redraw_bars`. "
        "The renderer is the one definition of what a bar plot looks like and "
        "belongs with the feature that owns it.",
    "review/runtime_app.py":
        "`teardown_review_pane` is the pane's own shutdown, called by the shell "
        "that built it.",
    "review/core/headless_session.py":
        "`allwell_agent.py` drives the Review pane with no event loop and no "
        "person, and this is the pane's half of that: finishing what a load "
        "started and resetting its view. It imports Review's background jobs "
        "and persistence, so it cannot travel.",
    "review/data/dataset_layout.py":
        "`allwell_agent.py` asks which folder a load will open, to check the "
        "load opened it. The layout rule is the Review loader's own.",
    "review/features/registry.py":
        "`allwell_agent.py` reads which `agent.*` services this build has "
        "before the app exists, for the list its first line gives. The "
        "registry is the sole assembly point for Review's features.",
}


def _internal_import_count(rel: str) -> int:
    """How many of its own pane's modules this file imports.

    The number that decides whether a module can travel or only its symbols
    can, reported at the moment someone needs it rather than typed into the
    roster — two of the counts written there by hand had drifted within a day
    of being written, because the symbol moves this branch made changed them.
    """
    pane = _pane_of(rel)
    if pane is None:
        return 0
    tree = parse_source(REPO_ROOT / rel)
    return sum(
        1 for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module
        and node.module.split(".")[0] == pane
    )


def _pane_of(rel: str) -> str | None:
    top = rel.split("/")[0]
    return top if top in PANES else None


def _imported_modules(tree: ast.Module) -> set[str]:
    """Every dotted module name this file imports, absolute forms only."""
    out: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module and not node.level:
            out.add(node.module)
        elif isinstance(node, ast.Import):
            out.update(a.name for a in node.names)
    return out


def _module_names_for(rel: str) -> tuple[str, ...]:
    """The dotted names that reach the file at repo-relative path *rel*."""
    dotted = rel[:-3].replace("/", ".")
    if dotted.endswith(".__init__"):
        dotted = dotted[: -len(".__init__")]
    return (dotted,)


def test_no_module_inside_a_pane_is_imported_from_outside_it():
    users: dict[str, set[str]] = defaultdict(set)

    # Map every dotted module name back to its repo-relative path, so an import
    # can be resolved to the file it reaches without importing anything.
    by_dotted: dict[str, str] = {}
    for path in python_sources():
        rel = str(path.relative_to(REPO_ROOT))
        if _pane_of(rel) is None:
            continue
        for dotted in _module_names_for(rel):
            by_dotted[dotted] = rel

    for path in python_sources():
        rel = str(path.relative_to(REPO_ROOT))
        importer_pane = _pane_of(rel)
        for dotted in _imported_modules(parse_source(path)):
            target = by_dotted.get(dotted)
            if target is None:
                continue
            target_pane = _pane_of(target)
            if target_pane is not None and target_pane != importer_pane:
                users[target].add(rel)

    # The shell may import each pane's declared entry point, and only that.
    for entry in PANE_ENTRY_POINTS:
        if users.get(entry) == {"allwell.py"}:
            users.pop(entry)

    offenders = sorted(set(users) - set(ALLOWED))
    lines = [
        f"{t}  ← imported by {', '.join(sorted(users[t]))}"
        f"  [it makes {_internal_import_count(t)} imports of its own pane]"
        for t in offenders
    ]
    assert not offenders, (
        "these modules sit inside one pane while something outside that pane "
        "imports them:\n  " + "\n  ".join(lines) + "\n\n"
        "A module belongs to the narrowest scope that holds all its users. Move "
        "each into the root-level package that fits what it is — `domain/` for "
        "Qt-free models and pure logic, `core/` for app infrastructure, `ui/` "
        "for shared UI, `widgets/` for a Qt widget with no All-Well knowledge — "
        "or, if it genuinely cannot travel, add it to ALLOWED above with the "
        "measurement that says why.")


def test_the_exemption_roster_names_nothing_that_has_gone():
    """An entry for a file that moved is a standing permission under a dead name."""
    stale = sorted(p for p in ALLOWED if not (REPO_ROOT / p).is_file())
    assert not stale, (
        "ALLOWED names files that are not there, so these entries permit "
        f"nothing and describe nothing: {', '.join(stale)}. Delete each one.")


def test_every_exemption_is_still_reached_from_outside_its_pane():
    """An exemption that no longer describes a real crossing is dead weight.

    Without this the roster only ever grows: an entry whose importer moved away
    stays as a silent permission, and the next module that lands at that path
    inherits it.
    """
    reached: set[str] = set()
    by_dotted = {}
    for path in python_sources():
        rel = str(path.relative_to(REPO_ROOT))
        if _pane_of(rel) is not None:
            by_dotted[_module_names_for(rel)[0]] = rel
    for path in python_sources():
        rel = str(path.relative_to(REPO_ROOT))
        for dotted in _imported_modules(parse_source(path)):
            target = by_dotted.get(dotted)
            if target and _pane_of(target) != _pane_of(rel):
                reached.add(target)

    for entry in PANE_ENTRY_POINTS:
        reached.discard(entry)

    unused = sorted(set(ALLOWED) - reached)
    assert not unused, (
        "these ALLOWED entries no longer describe a crossing — nothing outside "
        f"their pane imports them any more: {', '.join(unused)}. Delete each "
        "entry; the module is simply its pane's now.")


def test_every_declared_pane_entry_point_exists():
    """A roster entry naming a file that has gone is a permission for a dead name."""
    stale = sorted(p for p in PANE_ENTRY_POINTS if not (REPO_ROOT / p).is_file())
    assert not stale, (
        "PANE_ENTRY_POINTS names files that are not there: "
        f"{', '.join(stale)}. A pane's entry point moved and this roster did "
        "not follow, so the shell's import of it now reads as a violation "
        "while a departed path keeps a standing permission.")
