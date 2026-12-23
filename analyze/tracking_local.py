"""This computer's part of the Track cells section: the chosen Python's saved path, what a check of it says, what the
card's status line and button show for it, and the check run off the UI thread.

The path is a setting of the computer (``core.app_settings``, key ``tracking/local_python``). It never enters the run
options, a ``RunSpec``, the form's state, a preset or a queued job. The module ships with the Tracking feature
(``profiles/full.toml``); only ``analyze.tracking_section``, ``analyze.tracking_controls`` and, once a run is one that tracks,
``analyze.agent_run`` import it.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass

from core.worker_bridge import run_off_thread
from services import tracking_env
from services.tracking_env import LocalTracking, Problem, fact
from ui.text_roles import ATTENTION, FAILURE

SETTING = "tracking/local_python"

#: The status line under the *Track cells* box, by situation.
NANOWELL_LINE = "Nanowell runs are not tracked."
UNSET_LINE = ("Not set up on this computer. Set it up once to track cells here, or choose a remote host under Run on.")
CHECKING_LINE = "Checking local tracking…"
READY_LINE = ("Ready on this computer. Linking can be slow without an NVIDIA graphics card, so time one well before a "
              "whole plate.")
UNTESTED_LINE = ("Ready on this computer, but not tested since it was installed. Open the settings and press Download "
                 "and test.")
INTEL_LINE = "Tracking cannot run on an Intel Mac. Choose a remote host under Run on."

#: The setup button's labels and its tooltip.
SETUP_BUTTON = "Set up local tracking…"
SETTINGS_BUTTON = "Local tracking settings…"
FIX_BUTTON = "Fix local tracking…"
BUTTON_TIP = "Install, choose and test the software that links cells on this computer."

#: Base problem codes that are a state of their own; any other means a Python was chosen and is not working.
_STATE_OF_CODE = {"unsupported": "unsupported", "unset": "unset"}


def saved_python() -> str:
    """The interpreter chosen for local tracking on this computer, or ``""``."""
    # Imported here: tests patch ``core.app_settings.app_settings``, and a name bound at the top would miss the patch.
    from core.app_settings import app_settings

    return str(app_settings().value(SETTING, "") or "")


def save_python(path: str) -> None:
    """Remember *path* as this computer's tracking interpreter; an empty one forgets it."""
    from core.app_settings import app_settings

    settings = app_settings()
    if path:
        settings.setValue(SETTING, path)
    else:
        settings.remove(SETTING)


def state_of(result: LocalTracking) -> str:
    """The form's ``track_local`` state for a check's *result*."""
    if result.problem is None:
        return "ready"
    return _STATE_OF_CODE.get(result.problem.code, "not_ready")


@dataclass(frozen=True)
class LocalRow:
    """What the status line and the setup button show: an empty *line* or *button* is hidden."""

    line: str = ""
    tone: str | None = None
    button: str = ""
    tip: str = ""           # the line's tooltip: a package's own import error


def _import_error(result: LocalTracking, problem: Problem) -> str:
    """The import error behind *problem*, as the check heard it, or ``""``."""
    package = "motile" if problem.code == "ilp_failed" else problem.values.get("package", "")
    return result.broken.get(package, "")


def local_row(form) -> LocalRow:
    """The line and button for the Analyze form's state *form*: nanowell mode first, then a chosen remote, then this
    computer's state, then (ready, with the box ticked) what is wrong with the chosen linking or model."""
    if form.nanowell_on:
        return LocalRow(NANOWELL_LINE)
    if form.remote_name is not None:
        return LocalRow()
    state, result = form.track_local, form.track_local_result
    if state == "unset":
        return LocalRow(UNSET_LINE, button=SETUP_BUTTON)
    if state == "checking":
        return LocalRow(CHECKING_LINE, button=SETTINGS_BUTTON)
    if state == "unsupported":
        return LocalRow(INTEL_LINE)
    if state == "not_ready":
        return LocalRow(fact(result.problem), FAILURE, FIX_BUTTON, _import_error(result, result.problem))
    if form.track_on:
        # ``z_stacks`` of 1 is an input the scan found to hold no stacks, so it links no volume.
        volume = form.z_handling == "volume" and form.z_stacks != 1
        found = result.problem_for(form.track_mode, form.track_model, volume=volume)
        if found is not None:
            return LocalRow(fact(found), ATTENTION, FIX_BUTTON, _import_error(result, found))
    return LocalRow(READY_LINE if result.self_test == "passed" else UNTESTED_LINE, button=SETTINGS_BUTTON)


class LocalTrackingCheck:
    """``check_local_tracking`` off the UI thread, one request at a time: only the newest request's result reaches
    *deliver* (on the UI thread), and a superseded or dropped check is told to end its child processes."""

    def __init__(self, deliver: Callable[[LocalTracking], None]) -> None:
        self._deliver = deliver
        self._request = 0
        self._cancel: threading.Event | None = None
        self._bridge = None

    @property
    def running(self) -> bool:
        return self._cancel is not None

    def drop(self, *_args) -> None:
        """Forget the check that is running, if one is: its answer is not wanted."""
        self._request += 1
        if self._cancel is not None:
            self._cancel.set()
            self._cancel = None

    def start(self, path: str) -> None:
        self.drop()
        request, cancel = self._request, threading.Event()
        self._cancel = cancel

        def done(result: LocalTracking) -> None:
            if request != self._request:
                return
            self._cancel = self._bridge = None
            self._deliver(result)

        def failed(message: str) -> None:
            done(LocalTracking(path, Problem("check_failed", {"path": path, "reason": message})))

        # The bridge is kept: a collected one never delivers.
        self._bridge = run_off_thread(lambda: tracking_env.check_local_tracking(path, cancel=cancel),
                                      on_done=done, on_failed=failed)
