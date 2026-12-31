"""The compute profiles last fetched from a saved connection's JupyterHub, as the connection form keeps them.

The form's *Fetch* reads them from the server and saves them in the app's settings, per connection, so that opening the
form again does not need another sign-in. An agent's ``list_connections`` names the profile a saved connection's scheduler
command is, from the same list.
"""

from __future__ import annotations

import json


def cache_key(name: str) -> str:
    """The settings key of *name*'s last-fetched profiles, ``""`` for a connection that has no name yet."""
    return f"remote_profiles/{name}" if name else ""


def read_profiles(settings, name: str) -> list[tuple[str, str]]:
    """``(profile name, scheduler command)`` as last fetched for *name*, from *settings* (a ``QSettings``)."""
    key = cache_key(name)
    raw = settings.value(key) if key else None
    if not raw:
        return []
    try:
        return [(str(n), str(launcher)) for n, launcher in json.loads(raw)]
    except (ValueError, TypeError):
        return []


def matching_profile(profiles: list[tuple[str, str]], launcher: str) -> int | None:
    """The index of the first profile whose command is *launcher*, ``None`` for none and for an empty command."""
    target = launcher.strip()
    return next((i for i, (_name, command) in enumerate(profiles) if target and command.strip() == target), None)
