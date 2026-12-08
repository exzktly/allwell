"""A batched run's launch script lives in the run directory, not on the ssh command line.

The command a batched run launches with is the conda guard, the ``srun`` retry wrapper and the driver loop, and it
grows with every earlier attempt the journal names (each is a path of incompressible hex) and with every flag the run
carries. Packed (:func:`services.remote_transport.pack_for_login_shell`) it measured 7,864 characters at the most
attempts the journal keeps, 7,956 with the tracking flags, and about 8,500 with the tracking guard: past
:data:`services.remote_transport.MAX_COMMAND_LINE`, where the pack refuses and the launch used to raise
``CommandTooLong`` on every OS.

So the composed command is written, byte for byte, to ``<run directory>/launch.sh`` over one ssh whose stdin carries it
(stdin has no length limit), and the launch is a short command that checks the file is the one written (its ``cksum``)
and sources it in the login shell. Sourcing is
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

__all__ = ["LAUNCH_SCRIPT_STALE_MESSAGE", "cksum", "LAUNCH_SCRIPT_MISSING_EXIT", "LaunchScriptError", "launch_command", "launch_script_path",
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
    """The remote command that stores its stdin at *path*.

    The text goes to ``<path>.tmp`` and is renamed into place only after ``cat`` has returned success, and ``set -e``
    ends the command, non-zero, the moment a step fails. So a ``cat`` that dies part-way leaves a partial ``.tmp``
    and an unchanged *path* (the previous launch's file, or none), and ssh reports the failure."""
    path_q, tmp_q = _remote_quote(path), _remote_quote(f"{path}.tmp")
    return f"set -e; mkdir -p {_remote_quote(posixpath.dirname(path))}; cat > {tmp_q}; mv -f {tmp_q} {path_q}"


def cksum(data: bytes) -> str:
    """What the POSIX ``cksum`` utility prints for *data* on stdin: ``<crc> <byte count>``."""
    crc = 0
    for b in data + _length_bytes(len(data)):
        crc ^= b << 24
        for _ in range(8):
            crc = ((crc << 1) ^ 0x04C11DB7) & 0xFFFFFFFF if crc & 0x80000000 else (crc << 1) & 0xFFFFFFFF
    return f"{~crc & 0xFFFFFFFF} {len(data)}"


def _length_bytes(n: int) -> bytes:
    out = bytearray()
    while n:
        out.append(n & 0xFF)
        n >>= 8
    return bytes(out)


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


#: Said, with exit 98, when the file on the login node is not the one this launch wrote.
LAUNCH_SCRIPT_STALE_MESSAGE = ("[remote] ERROR the launch script in the run directory is not the one written for "
                               "this launch (an earlier run's, a cut copy, or cksum is missing); nothing was started")


def launch_command(path: str, script: str) -> str:
    """The short command the login shell runs: source the script if it is byte-for-byte *script*, else say so and exit.

    The write goes over the shared connection and the launch over a fresh one, which a round-robin login alias can
    send to another login node; a resume or restart reuses the run directory, so an attribute-cached network
    filesystem can show that node the previous launch's file. The command carries the ``cksum`` of what was written
    (the utility is POSIX; :func:`cksum` computes the same figures) and sources nothing that does not match. The
    figures are digits, so the command's length varies by a few characters and not with the script's size."""
    path_q = _remote_quote(path)
    want = cksum(script.encode("utf-8"))
    return pack_for_login_shell(
        f'if [ -r {path_q} ] && [ "$(cksum < {path_q})" = "{want}" ]; then . {path_q}; else '
        f'if [ -r {path_q} ]; then echo "{LAUNCH_SCRIPT_STALE_MESSAGE}"; else '
        'echo "[remote] ERROR the launch script is not in the run directory; nothing was started"; fi; '
        f"exit {LAUNCH_SCRIPT_MISSING_EXIT}; fi")
