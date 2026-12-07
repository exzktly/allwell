"""A batched run's launch script lives in the run directory, not on the ssh command line.

The command a batched run launches with is the conda guard, the ``srun`` retry wrapper and the driver loop, and it
grows with every earlier attempt the journal names (each is a path of incompressible hex) and with every flag the run
carries. Packed (:func:`services.remote_transport.pack_for_login_shell`) it measured 7,864 characters at the most
attempts the journal keeps, 7,956 with the tracking flags, and about 8,500 with the tracking guard: past
:data:`services.remote_transport.MAX_COMMAND_LINE`, where the pack refuses and the launch used to raise
``CommandTooLong`` on every OS.

So the composed command is written, byte for byte, to ``<run directory>/launch.sh`` over one ssh whose stdin carries it
(stdin has no length limit), and the launch is a short fixed command that sources it in the login shell. Sourcing is
what the packed command did (it ``eval``'d in the login shell): ``$$`` is still the login shell's PID, ``exec`` still
replaces it, ``exit`` still ends it, so the pidfile, the ``srun`` wrapper and the exit code mean what they meant.

The file is read **only on the login node**, by the shell the launch starts; the allocation gets its text inline
(``srun … bash -lc <inner>``), so it need not be on a filesystem the compute node sees. It sits in the run directory,
which is also where the ``.slurm`` sidecar the compute node writes goes, so a run's whole state is in one place and is
removed with it.

The early-reservation hand-over (``services.remote_reservation``) already writes its command file the same way: its
script goes through :func:`services.remote_transport.ssh_control`, which sends one too long to pack as a script on
stdin. It needs nothing from here, and ``tests/test_launch_script.py`` holds that for the longest driver.
"""

from __future__ import annotations

import posixpath

from services.remote_transport import _remote_quote, pack_for_login_shell, ssh_control

__all__ = ["LAUNCH_SCRIPT_MISSING_EXIT", "LaunchScriptError", "launch_command", "launch_script_path",
           "write_launch_script", "write_command"]

LAUNCH_SCRIPT_NAME = "launch.sh"

#: What the short launch command exits with when the script is not there: nothing was started.
LAUNCH_SCRIPT_MISSING_EXIT = 98

#: The write is a handful of file operations; this bounds a dead connection, not a slow transfer.
WRITE_TIMEOUT_S = 120.0


class LaunchScriptError(RuntimeError):
    """The launch script could not be written to the run directory, so nothing was launched."""


def launch_script_path(remote_pidfile: str) -> str:
    """The script's path: ``launch.sh`` beside the run's pidfile, which is in the run directory."""
    return posixpath.join(posixpath.dirname(remote_pidfile), LAUNCH_SCRIPT_NAME)


def write_command(path: str) -> str:
    """The remote command that stores its stdin at *path*: written beside the name and renamed into place, so a
    launch never sources half of it."""
    path_q, tmp_q = _remote_quote(path), _remote_quote(f"{path}.tmp")
    return f"set -e; mkdir -p {_remote_quote(posixpath.dirname(path))}; cat > {tmp_q}; mv -f {tmp_q} {path_q}"


def write_launch_script(host, remote_pidfile: str, script: str) -> str:
    """Write *script* (exactly) to the run directory over one ssh with it on stdin; the path written.

    Raises :class:`LaunchScriptError`, naming the path and what ssh said, when it could not be stored.
    """
    path = launch_script_path(remote_pidfile)
    try:
        ssh_control(host, [write_command(path)], check=True, timeout_s=WRITE_TIMEOUT_S,
                    stdin=script.encode("utf-8"), what=f"write {path}")
    except Exception as exc:
        alias = getattr(host, "ssh_alias", "the host")
        raise LaunchScriptError(f"could not write the launch script {path} on {alias} ({exc}); "
                                "nothing was launched") from exc
    return path


def launch_command(path: str) -> str:
    """The short, fixed command the login shell runs: source the script, or say it is missing and exit."""
    path_q = _remote_quote(path)
    return pack_for_login_shell(
        f"if [ -r {path_q} ]; then . {path_q}; else "
        'echo "[remote] ERROR the launch script is not in the run directory; nothing was started"; '
        f"exit {LAUNCH_SCRIPT_MISSING_EXIT}; fi")
