"""This computer's part of the Track cells section: the chosen Python's saved path, and what a check of it says.

The path is a setting of the computer (``core.app_settings``, key ``tracking/local_python``). It never enters the run
options, a ``RunSpec``, the form's state, a preset or a queued job. The module ships with the Tracking feature
(``profiles/full.toml``); only ``analyze.tracking_section`` imports it.
"""

from __future__ import annotations

from services.tracking_env import LocalTracking

SETTING = "tracking/local_python"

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
