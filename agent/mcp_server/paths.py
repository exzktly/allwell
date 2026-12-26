"""Which folders a tool may be pointed at.

The check is on the path a tool is *given*: it is resolved, symlinks included, and must lie in an allowed folder. A link
found deeper inside a dataset (raw images kept on another drive, say) is followed by the worker like any other file.
"""

from __future__ import annotations

from pathlib import Path

from agent.protocol import Refused


class Allowed:
    """The folders the person named. Each must exist and be absolute, so a mistyped one is found at start."""

    def __init__(self, folders) -> None:
        self.folders: list[Path] = []
        for given in folders:
            folder = Path(given).expanduser()
            # Path("") is the current folder, which nobody meant to allow.
            if not folder.is_absolute():
                raise ValueError(f"{given!r} is not an absolute path.")
            if not folder.is_dir():
                raise ValueError(f"{given} is not a folder that exists.")
            self.folders.append(folder.resolve())
        if not self.folders:
            raise ValueError("At least one folder must be allowed.")

    def check(self, given: str) -> str:
        """*given*, which must exist, with its links resolved; or :class:`Refused`.

        A path outside is refused before its existence is looked at, so the answer says nothing about what is there.
        """
        path = self.check_new(given)
        if not Path(path).exists():
            raise Refused(f"{given} does not exist.")
        return path

    def check_new(self, given: str) -> str:
        """The same for a folder that may not exist yet, because something is to be written there.

        Every link on the way is followed, one that leads to nothing included, and ``..`` is taken after the link before
        it as the system takes it, so the answer is where the writing would really land.
        """
        names = [str(f) for f in self.folders]
        try:
            path = Path(given).expanduser()
            if not path.is_absolute():
                raise Refused(f"{given!r} is not an absolute path. Allowed folders: {', '.join(names)}.")
            path = path.resolve()
        except (OSError, RuntimeError, ValueError) as exc:      # a loop of links, an unknown ~user, a null byte
            raise Refused(f"{given!r} is not a usable path: {exc}") from exc
        if not any(path == f or f in path.parents for f in self.folders):
            raise Refused(f"{given} is outside the folders this server may use: {', '.join(names)}. "
                          "Only the person can allow another, with --allow in the server's configuration.")
        return str(path)
