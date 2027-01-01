"""The headless worker an AI agent works through: it opens a dataset and answers questions about it.

    python allwell_agent.py            the packaged app: AllWell --run-agent-worker

It reads one request per line on standard input and writes one reply per line on standard output (``agent/protocol.py``),
until the input ends or it is asked to shut down. A person's MCP configuration names it; the MCP server
(``agent/mcp_server``) starts it. It is an entry point beside ``allwell_report.py`` for the same reason: it constructs
the Review pane, which nothing inside ``review/`` may do.

**Adding a method** is one line in :data:`METHODS_HERE`. A question about the open dataset names its ``agent.*`` service
(``features/registry.py``); anything else is a function here. One that needs no dataset never touches ``Worker.app``, so
the window is not built for it. A service this build does not have is left out of ``hello``
and refused by name.

**Standard output belongs to the protocol.** :func:`claim_streams` runs before the app is imported: it keeps the real
output for replies and points descriptor 1 at standard error, so nothing printed from Python or C++ can land inside a
reply. Standard input is kept the same way, so a program the app starts cannot swallow a request. The packaged app on
Windows has no console, and Python then leaves ``sys.stdin``, ``sys.stdout`` and ``sys.stderr`` as ``None`` while the
client's pipes are there, so the descriptors are used and never those objects.

**The dataset is changed only by the requests that say so.** A write suspension over it
(``allwell_report.suspended_roots``) is held from before the load until another dataset is open. ``WritesSuspended`` meets
every save of analysis state; only the ``.aw_parquet`` read cache is added. ``save_groups``,
``save_cell_rules``, ``save_ratios``, ``save_triage``, ``save_spot_counts``, ``save_cell_list``, ``save_plot``, ``batch_export`` into Saved Plots, ``remove_saved_plot`` and ``save_nanowell_settings`` each let their own blocks
through it (``review/persistence/checked_update.py``; ``save_spot_counts`` the tables of its wells), and are refused while a window on this computer has the dataset open (``agent/open_windows.py``).

**Work that takes long is not done here.** The MCP server kills this process whenever a request overruns, so converting
files or analysing a plate is a job in a process of its own (``agent/jobs.py``), which this one starts, reads about and stops.

**The person's running app is not disturbed.** The worker keeps its own state folder inside the app's
(:func:`use_own_state_folder`): sharing it would truncate the boot log of a window that is open, and would put every
dataset an agent looks at into the person's recent list. Only the windows' records of what they have open are read there
(``core/open_datasets.py``); the worker records nothing itself.

**No dialog can hold it up.** Offscreen, a message box waits for a click that never comes. Every call that would open one
raises :class:`DialogRefused` instead, carrying what the dialog says, so opening the wrong folder answers in the app's
own words.

**A load is finished before it is answered.** This loop blocks on its input, so Qt's event loop does not run between
requests. A load that has gates to apply hands them to a thread and returns: measured on the mini dataset with a slow
pass, the rows were still ungated then (18 of 18 cells against 12 once applied) and every plot was held until the
thread's last signal was delivered. ``review/core/headless_session.settle`` runs the event loop until nothing is owed.
"""

from __future__ import annotations

import faulthandler
import json
import logging
import os
import sys
import traceback
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING
import shutil

from agent import preferences, run_windows
from agent.mcp_server.installing import missing
from agent.picture_size import fit_pictures
from agent.protocol import FAILED, REFUSED, Refused, decode_request, encode_error, encode_result, hello, need, request_id
from util.state_dir import AGENT_SUBDIR

if TYPE_CHECKING:
    from ui.job_window import JobWindow

_logger = logging.getLogger("allwell.agent")

NO_DATASET = "No dataset is open. Call open_dataset first."
#: The services that also answer with no dataset open, given ``None`` for its context.
WITHOUT_A_DATASET = {"agent.plate_briefing", "agent.read_plate_map", "agent.list_files"}
#: The services that work on an image file named in the request with no dataset open, on the app as it starts.
ON_AN_IMAGE_ALONE = {"agent.try_segmentation"}
#: Those that need neither a dataset nor the app when every panel is a file.
OF_IMAGE_FILES = {"agent.edit_image", "agent.save_image"}
#: The worker's folder inside the app's state folder.
STATE_SUBDIR = AGENT_SUBDIR


class DialogRefused(Refused):
    """The app wanted to ask or tell a person something, and there is nobody to answer."""


# ── the process ──────────────────────────────────────────────────────────────
def claim_streams() -> tuple:
    """``(requests, replies)`` over the real standard input and output, which nothing else in this process then holds.

    Raises ``OSError`` when there is no input or no output, as when a person starts the packaged app this way by hand."""
    # start-up: deferred so that the program starts sooner
    from util.frozen_io import ensure_std_streams, speak_utf8

    if sys.stdout is not None:
        sys.stdout.flush()
    try:
        os.fstat(2)
    except OSError:
        # Nobody listens to standard error. Filled before anything is duplicated: the copy of the requests or of the
        # replies would otherwise be given the free number 2, and take in all that is printed.
        silence = os.open(os.devnull, os.O_WRONLY)
        os.dup2(silence, 2)
        if silence != 2:
            os.close(silence)
        os.set_inheritable(2, True)
    requests = open(os.dup(0), encoding="utf-8", errors="replace")
    replies = open(os.dup(1), "w", encoding="utf-8", newline="\n")
    nothing = os.open(os.devnull, os.O_RDONLY)
    os.dup2(nothing, 0)
    os.close(nothing)
    os.dup2(2, 1)
    _tell_windows()
    ensure_std_streams()
    speak_utf8()
    return requests, replies


def _tell_windows() -> None:
    """Point Windows' own standard handles at what descriptors 0 to 2 are now.

    Its C library does that itself for a console program and not for a windowed one, where they would go on naming the
    two that were just closed; ``subprocess`` reads them for whatever it is not told, and fails on a closed one."""
    if sys.platform != "win32":
        return
    import ctypes
    import msvcrt

    set_handle = ctypes.windll.kernel32.SetStdHandle
    set_handle.argtypes = [ctypes.c_uint32, ctypes.c_void_p]
    for descriptor, which in enumerate((-10, -11, -12)):        # STD_INPUT_HANDLE, STD_OUTPUT_HANDLE, STD_ERROR_HANDLE
        set_handle(which & 0xFFFFFFFF, msvcrt.get_osfhandle(descriptor))


def use_own_state_folder(own: Path | None = None) -> None:
    """Keep this process's logs, settings and caches in a folder of its own (*own*, else the worker's inside the app's),
    starting from the person's settings."""
    # start-up: deferred so that the program starts sooner
    from agent.persons_files import APP_FOLDER_ENV
    from core.open_datasets import RECORDS_DIR_ENV, records_dir
    from services.remote_config import CONFIG_ENV, default_config_path
    from util.aw_safe import swallow
    from util.state_dir import DESKTOP_ENV, SETTINGS_NAME, STATE_DIR_ENV, gui_state_dir

    # The person's connections stay where they saved them, whatever folder this process then calls its own.
    os.environ[CONFIG_ENV] = str(default_config_path())
    # So do the records of the windows that are open, which this process reads and never adds to.
    os.environ[RECORDS_DIR_ENV] = str(records_dir())
    shared = gui_state_dir()
    # ... and the person's own queue and recipes, which are told of and never written.
    os.environ[APP_FOLDER_ENV] = str(shared)
    own = own or shared / STATE_SUBDIR
    own.mkdir(parents=True, exist_ok=True)
    if (shared / SETTINGS_NAME).is_file():
        with swallow("copying the app's settings for the agent worker"):
            shutil.copyfile(shared / SETTINGS_NAME, own / SETTINGS_NAME)
    os.environ[STATE_DIR_ENV] = str(own)
    # This is a person's computer and not a remote host, so the pipeline's caches belong in that folder too.
    os.environ[DESKTOP_ENV] = "1"


def _dialog(title: object, text: object) -> DialogRefused:
    words = [" ".join(str(part).split()) for part in (title, text) if part]
    return DialogRefused(": ".join(words) or "All-Well asked a question only a person can answer.")


def refuse_dialogs() -> None:
    """Make every call that would wait for a person raise :class:`DialogRefused` with what it was about to show.

    ``QMenu.exec`` cannot be replaced from Python; every menu goes through ``widgets.menu_exec``, which can. A dialog run
    through ``open`` or ``show`` does not wait, and is left alone.
    """
    from PySide6.QtWidgets import QColorDialog, QDialog, QFileDialog, QFontDialog, QInputDialog, QMessageBox

    # start-up: deferred so that the program starts sooner
    from widgets import menu_exec

    def said(_parent=None, title="", text="", *_args, **_kwargs):
        raise _dialog(title, text)

    def asked(*args, **_kwargs):
        # A picker's title is its first text argument, wherever the call puts it; a dialog object carries its own.
        own = args[0] if args and isinstance(args[0], QDialog) else None
        if own is not None:
            raise _dialog(own.windowTitle(), own.text() if isinstance(own, QMessageBox) else "")
        raise _dialog(next((a for a in args if isinstance(a, str)), ""), "")

    for name in ("question", "warning", "information", "critical", "about", "aboutQt"):
        setattr(QMessageBox, name, staticmethod(said))
    for cls, names in ((QInputDialog, ("getText", "getInt", "getDouble", "getItem", "getMultiLineText")),
                       (QFileDialog, ("getOpenFileName", "getOpenFileNames", "getSaveFileName", "getExistingDirectory")),
                       (QColorDialog, ("getColor",)), (QFontDialog, ("getFont",))):
        for name in names:
            setattr(cls, name, staticmethod(asked))
    QDialog.exec = QDialog.exec_ = asked
    menu_exec.exec_menu = asked


def build_app():
    """The Review pane, offscreen, drawing with the fonts, sizes and palette the desktop app draws with."""
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    # start-up: deferred so that the program starts sooner
    from startup import mpl_bootstrap, mpl_rc

    mpl_bootstrap.configure()
    mpl_rc.pin()
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    # start-up: deferred so that the program starts sooner
    from ui.palette_setting import apply_startup_palette

    apply_startup_palette()
    refuse_dialogs()
    # start-up: deferred so that the program starts sooner
    from review.runtime_app import ReviewApp

    return ReviewApp()


# ── the requests ─────────────────────────────────────────────────────────────
class Worker:
    """The app, once it is needed, and the one dataset it has open."""

    def __init__(self, build: Callable = build_app) -> None:
        self._build = build
        self._app = None
        #: The write suspensions held: the open dataset's, and during an open the incoming one's as well.
        self._suspensions: list = []
        self.is_open = False
        self.stopping = False

    @property
    def app(self):
        if self._app is None:
            self._app = self._build()
        return self._app

    def ask(self, service: str, params) -> dict:
        """What the ``agent.*`` *service* answers about the open dataset, or without one if it can (no app is built)."""
        alone = service in ON_AN_IMAGE_ALONE and params.image is not None
        if not self.is_open and alone and self.app._ctx.state.dataset.data_dir is not None:
            raise Refused("The last dataset could not be opened, and All-Well may still hold a part of it. Open a dataset, and "
                          "then ask about the image again.")
        if not self.is_open and not alone:
            of_files = service in OF_IMAGE_FILES and all(p.file is not None for p in params.panels)
            if service not in WITHOUT_A_DATASET and not of_files:
                raise Refused(NO_DATASET)
            # start-up: deferred so that the program starts sooner
            from review.features.registry import build_feature_registry

            return build_feature_registry().query(service, None, params)
        # start-up: deferred so that the program starts sooner
        from review.core.headless_session import settle

        ctx = self.app._ctx
        settle(ctx)
        try:
            result = ctx.features.query(service, ctx, params)
            if kept := self.kept_copies():
                result = {**result, "kept_copies": kept}
            return result
        finally:
            ctx.persistence.flush_all()

    def kept_copies(self) -> list[str]:
        """What has been said since the last answer about files copied aside before a save wrote over them."""
        said = self._app._ctx.state.dataset.kept_said
        taken = list(said)
        said.clear()
        return taken

    def open_dataset(self, params) -> dict:
        """Open ``params.path`` in place of whatever is open, and describe it."""
        # Whatever happens from here, the previous dataset is not the answer to a later question.
        self.is_open = False
        if METHODS_HERE["describe_dataset"] not in available_methods().values():
            # start-up: deferred so that the program starts sooner
            from core.profile import active_profile
            raise Refused(f"This build of All-Well (\"{active_profile().name}\") cannot open a dataset for an agent: it has "
                          "only some of the app's features. Install the full app.")
        path = Path(params.path).expanduser().resolve()
        if not path.is_dir():
            raise Refused(f"{path} is not a folder.")
        # start-up: deferred so that the program starts sooner
        from review.data.dataset_layout import resolve

        # start-up: deferred so that the program starts sooner
        from agent.unfinished import refuse_unfinished_copy, unfinished_addition

        refuse_unfinished_copy(path)
        refuse_unfinished_copy(path.parent)     # the folder of results can be given in place of the dataset's
        layout = resolve(path)
        # The load would undo an addition a crash left half done, which rewrites the person's image archives.
        for folder in {layout.in_dir, path / "in"} - {None}:
            pending = unfinished_addition(folder)
            if pending:
                raise Refused(pending)
        self._load(path, layout.out_dir)
        self.is_open = True
        return self.ask("agent.describe", params)

    def _load(self, path: Path, data_dir: Path) -> None:
        # start-up: deferred so that the program starts sooner
        from allwell_report import suspended_roots
        from review.core.headless_session import forget_view, settle

        ctx = self.app._ctx
        suspension = ctx.persistence.writes_suspended(*suspended_roots(path))
        suspension.__enter__()
        # The outgoing dataset's stays too: the load saves that dataset's view on the way out. After a load that failed,
        # both do, since what is still in the app's memory may belong to either.
        self._suspensions.append(suspension)
        before = ctx.runtime.cell_gating.worker
        try:
            if ctx.state.dataset.data_dir is not None:
                forget_view(ctx)
            self.app._load_path(path)
            loaded = ctx.state.dataset
            if not loaded.well_paths or Path(loaded.data_dir).resolve() != data_dir.resolve():
                raise Refused(f"No wells could be loaded from {path}.")
            settle(ctx)
        finally:
            ctx.persistence.flush_all()
        gating = ctx.runtime.cell_gating.worker
        if gating is not None and gating is not before and gating.error:
            raise RuntimeError(f"the dataset's saved gates could not be applied: {gating.error}")
        while len(self._suspensions) > 1:
            self._suspensions.pop(0).__exit__(None, None, None)

    def shutdown(self, _params) -> dict:
        self.stopping = True
        return {}


def _validate_dataset(_worker: Worker, params) -> dict:
    # start-up: deferred so that the program starts sooner
    from datasets.validate.agent_validate import validate

    return validate(params)


def _show_pictures(_worker: Worker, params) -> dict:
    # start-up: deferred so that the program starts sooner
    from agent import pictures

    return pictures.show(params)


def _lab_notes(_worker: Worker, params) -> dict:
    # start-up: deferred so that the program starts sooner
    from agent import lab_notes

    return lab_notes.read(params)


def _save_lab_note(_worker: Worker, params) -> dict:
    # start-up: deferred so that the program starts sooner
    from agent import lab_notes

    return lab_notes.save(params)


def _run_errors(_worker: Worker, params) -> dict:
    # start-up: deferred so that the program starts sooner
    from agent.run_errors import run_errors

    return run_errors(params)


def _inspect_input(_worker: Worker, params) -> dict:
    # start-up: deferred so that the program starts sooner
    from analyze.agent_inspect import inspect_input

    return inspect_input(params)


def _list_conversion_settings(_worker: Worker, params) -> dict:
    # start-up: deferred so that the program starts sooner
    from datasets.agent_conversion import list_settings

    return list_settings(params)


def _plan_conversion(_worker: Worker, params) -> dict:
    # start-up: deferred so that the program starts sooner
    from datasets.agent_conversion import plan

    return plan(params)


def _start_conversion(_worker: Worker, params) -> dict:
    # start-up: deferred so that the program starts sooner
    from datasets.agent_conversion import start

    begun = start(params)
    if not params.approved:
        return begun
    return {**begun, "progress_window": run_windows.open_for(begun["job_id"])}


def _plan_dataset_change(_worker: Worker, params) -> dict:
    # start-up: deferred so that the program starts sooner
    from datasets.agent_change import plan

    return plan(params)


def _start_dataset_change(_worker: Worker, params) -> dict:
    # start-up: deferred so that the program starts sooner
    from datasets.agent_change import start

    return start(params)


def _list_run_targets(_worker: Worker, _params) -> dict:
    # start-up: deferred so that the program starts sooner
    from analyze.agent_run import targets

    return targets()


def _list_run_settings(_worker: Worker, params) -> dict:
    # start-up: deferred so that the program starts sooner
    from analyze.agent_run import list_settings

    return list_settings(params)


def _plan_run(_worker: Worker, params) -> dict:
    # start-up: deferred so that the program starts sooner
    from analyze.agent_run import plan

    return plan(params)


def _start_run(_worker: Worker, params) -> dict:
    # start-up: deferred so that the program starts sooner
    from analyze.agent_run import start

    begun = start(params)
    if not params.approved:
        return begun
    return {**begun, "progress_window": run_windows.open_for(begun["job_id"])}


def _nanowell_test_design(_worker: Worker, params) -> dict:
    # start-up: deferred so that the program starts sooner
    from review.features.registry import build_feature_registry

    design = build_feature_registry().service("nanowell.test_design")
    if design is None:
        raise Refused("This build of All-Well cannot test nanowells: it has no Nanowells page.")
    return design(params)


def _job_status(_worker: Worker, params) -> dict:
    # start-up: deferred so that the program starts sooner
    from agent import jobs, recipe_runs

    if params.job_id is None:
        return {"jobs": [*recipe_runs.waiting(), *jobs.listing()["jobs"]]}
    if params.show_window:
        return {**jobs.status(params.job_id), "progress_window": run_windows.open_for(params.job_id)}
    if recipe_runs.is_run(params.job_id):
        return recipe_runs.status(params.job_id)
    return {**jobs.status(params.job_id), **recipe_runs.note_of(params.job_id)}


def _stop_job(_worker: Worker, params) -> dict:
    # start-up: deferred so that the program starts sooner
    from agent import jobs, recipe_runs

    if recipe_runs.is_run(params.job_id):
        return recipe_runs.give_up(params.job_id)
    if jobs.asked(params.job_id)["kind"] == "node":     # with a run on it, ending the job would end the run
        # start-up: deferred so that the program starts sooner
        from analyze.agent_node import release

        return release(params.job_id, params.force)
    return jobs.stop(params.job_id, params.force)


def _suspend_job(_worker: Worker, params) -> dict:
    # start-up: deferred so that the program starts sooner
    from agent import jobs

    return jobs.suspend(params.job_id)


def _plan_resume(_worker: Worker, params) -> dict:
    # start-up: deferred so that the program starts sooner
    from analyze.agent_resume import plan

    return plan(params)


def _test_connection(_worker: Worker, params) -> dict:
    # start-up: deferred so that the program starts sooner
    from analyze.agent_connection import test

    return test(params)


def _list_host_storage(_worker: Worker, params) -> dict:
    # start-up: deferred so that the program starts sooner
    from analyze.agent_storage import show

    return show(params)


def _delete_host_storage(_worker: Worker, params) -> dict:
    # start-up: deferred so that the program starts sooner
    from analyze.agent_storage import delete

    return delete(params)


def _node_status(_worker: Worker, params) -> dict:
    # start-up: deferred so that the program starts sooner
    from analyze.agent_node import status

    return status(params)


def _request_node(_worker: Worker, params) -> dict:
    # start-up: deferred so that the program starts sooner
    from analyze.agent_node import request

    return request(params)


def _release_node(_worker: Worker, params) -> dict:
    # start-up: deferred so that the program starts sooner
    from analyze.agent_node import release

    return release(params.job_id)


def _list_jobs(_worker: Worker, _params) -> dict:
    # start-up: deferred so that the program starts sooner
    from agent import turns

    return turns.listed()


def _move_job(_worker: Worker, params) -> dict:
    # start-up: deferred so that the program starts sooner
    from agent import turns

    return turns.move(params.job_id, params.before)


def _list_recipes(_worker: Worker, _params) -> dict:
    # start-up: deferred so that the program starts sooner
    from agent import recipes

    return recipes.listed()


def _read_recipe(_worker: Worker, params) -> dict:
    # start-up: deferred so that the program starts sooner
    from agent import recipes

    return recipes.read(params.name)


def _save_recipe(_worker: Worker, params) -> dict:
    # start-up: deferred so that the program starts sooner
    from agent import recipes

    return recipes.save(params.name, params.job_id)


def _plan_recipe(_worker: Worker, params) -> dict:
    # start-up: deferred so that the program starts sooner
    from agent import recipes

    return recipes.plan(params)


def _start_recipe(_worker: Worker, params) -> dict:
    # start-up: deferred so that the program starts sooner
    from agent import recipes

    return recipes.start(params)


def _continue_recipe(_worker: Worker, params) -> dict:
    # start-up: deferred so that the program starts sooner
    from agent import recipe_runs

    return recipe_runs.go_on(params)


def _plan_watch(_worker: Worker, params) -> dict:
    # start-up: deferred so that the program starts sooner
    from agent import watches

    return watches.plan(params)


def _start_watch(_worker: Worker, params) -> dict:
    # start-up: deferred so that the program starts sooner
    from agent import watches

    return watches.start(params)


def _list_samples(_worker: Worker, _params) -> dict:
    # start-up: deferred so that the program starts sooner
    from datasets.agent_sample import listing

    return listing()


def _plan_sample(_worker: Worker, params) -> dict:
    # start-up: deferred so that the program starts sooner
    from datasets.agent_sample import plan

    return plan(params)


def _start_sample(_worker: Worker, params) -> dict:
    # start-up: deferred so that the program starts sooner
    from datasets.agent_sample import start

    return start(params)


#: Every method this worker answers: a function of ``(worker, params)``, or the service that answers for the open dataset.
METHODS_HERE: dict[str, Callable | str] = {
    "open_dataset": Worker.open_dataset,
    "describe_dataset": "agent.describe",
    "plate_briefing": "agent.plate_briefing",
    "explain_value": "agent.explain_value",
    "show_pictures": _show_pictures,
    "lab_notes": _lab_notes,
    "save_lab_note": _save_lab_note,
    "validate_dataset": _validate_dataset,
    "run_errors": _run_errors,
    "inspect_input": _inspect_input,
    "draw_plot": "agent.draw_plot",
    "draw_multivariate": "agent.draw_multivariate",
    "draw_spatial": "agent.draw_spatial",
    "list_settings": "agent.list_settings",
    "compare_groups": "agent.compare_groups",
    "suggest_cutoff": "agent.suggest_cutoff",
    "field_image": "agent.field_image",
    "smfish_image": "agent.smfish_image",
    "volume_image": "agent.volume_image",
    "image_grid": "agent.image_grid",
    "image_movie": "agent.image_movie",
    "cell_images": "agent.cell_images",
    "read_cells": "agent.read_cells",
    "cell_lists": "agent.cell_lists",
    "save_cell_list": "agent.save_cell_list",
    "try_segmentation": "agent.try_segmentation",
    "draw_nanowells": "agent.draw_nanowells",
    "draw_tracks": "agent.draw_tracks",
    "list_tracks": "agent.list_tracks",
    "track_images": "agent.track_images",
    "test_nanowells": "agent.test_nanowells",
    "nanowell_image": "agent.nanowell_image",
    "nanowell_view": "agent.nanowell_view",
    "save_nanowell_settings": "agent.save_nanowell_settings",
    "set_nanowell_anchor": "agent.set_nanowell_anchor",
    "nanowell_test_design": _nanowell_test_design,
    "list_files": "agent.list_files",
    "edit_image": "agent.edit_image",
    "save_image": "agent.save_image",
    "qc_triage": "agent.qc_triage",
    "run_record": "agent.run_record",
    "nanowell_fiducials": "agent.nanowell_fiducials",
    "nanowell_problems": "agent.nanowell_problems",
    "nanowell_anchor_view": "agent.nanowell_anchor_view",
    "list_conversion_settings": _list_conversion_settings,
    "plan_conversion": _plan_conversion,
    "start_conversion": _start_conversion,
    "plan_concatenate": _plan_dataset_change,
    "plan_subset": _plan_dataset_change,
    "plan_undo_addition": _plan_dataset_change,
    "plan_merge_plates": _plan_dataset_change,
    "plan_repair": _plan_dataset_change,
    "start_dataset_change": _start_dataset_change,
    "list_run_targets": _list_run_targets,
    "list_run_settings": _list_run_settings,
    "plan_run": _plan_run,
    "start_run": _start_run,
    "job_status": _job_status,
    "stop_job": _stop_job,
    "suspend_job": _suspend_job,
    "plan_resume": _plan_resume,
    "test_connection": _test_connection,
    "list_host_storage": _list_host_storage,
    "delete_host_storage": _delete_host_storage,
    "node_status": _node_status,
    "request_node": _request_node,
    "release_node": _release_node,
    "list_jobs": _list_jobs,
    "move_job": _move_job,
    "list_recipes": _list_recipes,
    "read_recipe": _read_recipe,
    "save_recipe": _save_recipe,
    "plan_recipe": _plan_recipe,
    "start_recipe": _start_recipe,
    "continue_recipe": _continue_recipe,
    "plan_watch": _plan_watch,
    "start_watch": _start_watch,
    "list_samples": _list_samples,
    "plan_sample": _plan_sample,
    "start_sample": _start_sample,
    "read_plate_map": "agent.read_plate_map",
    "export_report": "agent.export_report",
    "batch_export": "agent.batch_export",
    "save_groups": "agent.save_groups",
    "save_cell_rules": "agent.save_cell_rules",
    "save_ratios": "agent.save_ratios",
    "save_spot_counts": "agent.save_spot_counts",
    "save_triage": "agent.save_triage",
    "save_plot": "agent.save_plot",
    "remove_saved_plot": "agent.remove_saved_plot",
    "shutdown": Worker.shutdown,
}


def available_methods() -> dict[str, Callable | str]:
    """:data:`METHODS_HERE` without the services this build lacks, read from the feature registry, which needs no Qt."""
    # start-up: deferred so that the program starts sooner
    from review.features.registry import build_feature_registry

    services = set(build_feature_registry().service_keys())
    return {name: how for name, how in METHODS_HERE.items() if callable(how) or how in services}


def answer(worker: Worker, methods: dict[str, Callable | str], line: str) -> str:
    """The reply to one request line. Never raises: whatever went wrong is the reply."""
    method = None
    try:
        request = decode_request(line)
        need(request.method, methods, "method")
        method, how = request.method, methods[request.method]
        preferences.refuse_a_change(method)
        result = how(worker, request.params) if callable(how) else worker.ask(how, request.params)
        if "png" in result:
            # start-up: deferred so that the program starts sooner
            from agent import pictures

            result = pictures.keep(request.method, fit_pictures(result))
        return encode_result(request.id, result)
    except Refused as exc:
        kind, message, available = REFUSED, str(exc), exc.available
    except Exception as exc:
        traceback.print_exc(file=sys.stderr)
        kind, message, available = FAILED, f"{type(exc).__name__}: {exc}", None
    if method == "open_dataset":
        message = message if message.endswith((".", "!", "?")) else message + "."
        message += " No dataset is open now."
    return encode_error(request_id(line), kind, message, available)


def serve(requests, replies, worker: Worker) -> None:
    # start-up: deferred so that the program starts sooner
    from version import __version__

    methods = available_methods()

    def say(line: str) -> None:
        replies.write(line)
        replies.flush()

    say(hello(__version__, methods))
    for line in requests:
        if line.strip():
            say(answer(worker, methods, line))
        if worker.stopping:
            break


def _window_of(folder: Path, kind: str) -> JobWindow:
    if kind == "run":
        # start-up: deferred so that the program starts sooner
        from analyze.run_window import RunWindow

        return RunWindow(folder)
    # start-up: deferred so that the program starts sooner
    from datasets.job_window import DatasetsWindow

    return DatasetsWindow(folder)


def show(folder: Path) -> int:
    """Show the window of the job in *folder* until the person closes it."""
    # start-up: deferred so that the program starts sooner
    from agent import jobs

    asked = jobs.read(folder / "job.json")
    if not run_windows.has_a_screen() or asked is None or asked["kind"] not in run_windows.SHOWN:
        return 3
    # start-up: deferred so that the program starts sooner
    from ui.approval_window import start_app
    from util.json_write import try_write_json_atomic
    from util.process_identity import process_started

    try_write_json_atomic(folder / run_windows.WINDOW, {"pid": os.getpid(), "started": process_started(os.getpid())}, what="a job's window",
                          durable=False)
    app = start_app()
    window = _window_of(folder, asked["kind"])
    window.show()
    window.raise_()
    return app.exec()


def main() -> int:
    if len(sys.argv) > 2 and sys.argv[-2] == run_windows.FLAG:
        return show(Path(sys.argv[-1]))
    try:
        requests, replies = claim_streams()
    except OSError:
        # To the descriptor, which is there by now. ``sys.stderr`` may be None, and print would then use standard output.
        os.write(2, b"This is the half of All-Well that an AI agent's MCP server starts. It does nothing by itself.\n")
        return 2
    # A crash in a library's own code runs no Python: this leaves its stack in the client's log of the server.
    faulthandler.enable(file=2)
    if not getattr(sys, "frozen", False) and (lacking := missing()):
        # Said before anything is imported that needs them. The server then offers to install them (agent.mcp_server.installing).
        replies.write(json.dumps({"hello": {"missing": lacking}}) + "\n")
        return 0
    use_own_state_folder()
    run_windows.tell_the_jobs()
    if sys.argv[-1] == "--ask-the-person":
        # start-up: deferred so that the program starts sooner
        from ui.approval_window import ask

        code = ask(requests, replies)
        # At once: a thread is still reading the input, and an ordinary end would wait for it to let go.
        os._exit(code)
    try:
        serve(requests, replies, Worker())
    except BrokenPipeError:
        # Whoever was asking has gone. Every save was flushed inside the suspension after its own request.
        _logger.info("the agent's side of the pipe closed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
