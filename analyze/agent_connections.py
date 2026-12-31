"""The saved connections to servers, for an AI agent: what the connection form of Manage Remotes shows of each one.

They are read from ``remotes.toml`` as the window reads them (``services.remote_config.load_remotes``). The file holds no
password and no key, only the path of a key: the key file is never opened, and only the form's fields are answered, so
nothing else written in the file is passed on.
"""

from __future__ import annotations

from analyze.agent_run import _saved
from analyze.connection_profiles import matching_profile, read_profiles
from core import app_settings
from services.remote_config import RemoteHost


def record(host: RemoteHost) -> dict:
    """What the form shows of *host*, each under its name in ``analyze.dialog_controls.RemoteFormState``, and under
    ``profile`` the fetched compute profile its scheduler command is (``None`` for none). The default paths are spelled out."""
    profiles = read_profiles(app_settings.app_settings(), host.name)
    at = matching_profile(profiles, host.compute_launcher)
    return {
        "name": host.name,
        "ssh_alias": host.ssh_alias,
        "ssh_key_path": host.ssh_key_path,
        "compute_loc": "scheduled" if host.compute_launcher.strip() else "local",
        "compute_launcher": host.compute_launcher,
        "profile": None if at is None else profiles[at][0],
        "exclusive_node": host.exclusive_node,
        "jupyterhub_config_path": host.jupyterhub_config_path,
        "queue_wait_timeout_min": host.queue_wait_timeout_min,
        "keep_node": host.keep_node,
        "granted_time_limit_h": host.granted_time_limit_h,
        "granted_idle_release_min": host.granted_idle_release_min,
        "cache_budget_gb": host.cache_budget_gb,
        "extra_args": list(host.extra_args),
        "cpu_only": host.cpu_only,
        "remote_project_dir": host.remote_project_dir,
        "remote_staging_dir": host.remote_staging_dir,
        "remote_scratch_dir": host.remote_scratch_dir,
        "remote_python": host.remote_python,
    }


def list_connections() -> dict:
    """Every saved connection, in the file's order. A file that cannot be read is refused with why."""
    return {"connections": [record(host) for host in _saved().values()]}
