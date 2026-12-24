"""Taking a person's names out of everything the check writes.

The result is made to be sent, perhaps to a public place. So a text is let through by what may be in it, not cleaned of what
is known to be private: each word of it must be one that All-Well's own source uses, a name this section was told may be
said (a channel, a package), a well or a number. Any other word is written :data:`UNKNOWN`. An error's text can quote
anything, a file's operator or a folder nobody listed, and such a word is stopped without having been foreseen.

A name can also be a word the source uses (a group called *control*, a user called *rose*). Those are known, so they are given
to the scrubber with the role they have, and the role is written in their place, before the words are looked at.
"""

from __future__ import annotations

import getpass
import os
import re
import socket
from collections.abc import Iterable
from functools import lru_cache
from pathlib import Path

from util.well_token import canonical_well_label

UNKNOWN = "[…]"
_REPO = Path(__file__).resolve().parents[2]
#: Not a source of words: tests and trackers name made-up people, and what a person installs beside the source is not ours.
_NOT_OURS = {"tests", "_Docs", "__pycache__", "build", "dist", "node_modules"}
_WORD = re.compile(r"[^\W\d_]+")
#: Anything that looks like a path is one, whoever's it is: a drive, a share, a home or two folders below the root.
_PATHS = re.compile(r"""(?:file:/+)?(?:[A-Za-z]:[\\/]+|\\\\+[^\s\\/"'<>|]+[\\/]+|~[\\/]|(?<![\w.<>\])])/(?=[^\s/"']+/))[^\s"'<>|:*?,;)]*""")
_MAIL = re.compile(r"[^\s@\"'<>]+@[^\s@\"'<>]+")
#: A role written by the scrubber itself, which a second pass leaves as it is.
_ROLE = re.compile(r"<[^<>]{1,40}>|\[…\]|\b(?:group|value|variable|saved name) \d+\b")


class Plain(str):
    """A text the check itself vouches for (a version, a graphics card's model), written as it is."""


@lru_cache(maxsize=1)
def words_of_the_source() -> frozenset[str]:
    """Every word All-Well's own source uses, in lower case."""
    found: set[str] = set()
    for folder, below, names in os.walk(_REPO):
        below[:] = [name for name in below if name not in _NOT_OURS and not name.startswith(".")
                    and not os.path.exists(os.path.join(folder, name, "pyvenv.cfg"))]
        for name in names:
            if name.endswith(".py"):
                text = (Path(folder) / name).read_text(encoding="utf-8", errors="replace")
                found.update(word.lower() for word in _WORD.findall(text))
    return frozenset(found)


class Scrubber:
    """Writes texts without a person's names. *names* says group and treatment names may stay (``--names``)."""

    def __init__(self, *, names: bool = False) -> None:
        self.names = names
        self._roles: dict[str, str] = {}
        self._may: set[str] = set()
        self._patterns: dict[bool, re.Pattern] | None = None
        self._counts: dict[str, int] = {}
        for name in _of_the_person():
            self.hide(name, "<user>")
        self.hide(str(Path.home()), "<home>")
        host = socket.gethostname()
        self.hide(host, "<this computer>")
        self.hide(host.split(".")[0], "<this computer>")

    def hide(self, name: object, role: str) -> None:
        """Write *role* wherever *name* stands. A number, a well or a single letter names nobody and is left."""
        text = str(name or "").strip()
        if len(text) < 2 or not _WORD.search(text) or canonical_well_label(text) is not None or text.lower() in self._may:
            return
        for form in {text, text.replace("\\", "/"), text.replace("/", "\\"), text.replace("\\", "\\\\")}:
            self._roles.setdefault(form.lower(), role)
        self._patterns = None

    def hide_path(self, path: Path | str, role: str) -> None:
        """Hide a file or folder of the person's: where it is, and what it is called."""
        path = Path(path).expanduser()
        for whole in {str(path), str(path.absolute()), str(path.resolve())}:
            self.hide(whole, role)
        for name in {path.name, path.stem}:
            # A folder called "plate" says nothing of anybody, and hiding the word would take it out of every sentence.
            if any(word.lower() not in words_of_the_source() for word in _WORD.findall(name)) or len(_WORD.findall(name)) > 1:
                self.hide(name, role)
        for parent in path.absolute().parents:
            if parent.name and parent.name.lower() not in words_of_the_source():
                self.hide(parent.name, "<folder>")

    def number(self, names: Iterable[object], what: str) -> None:
        """Call *names* "*what* 1", "*what* 2", … in the order given, unless the person said that names may stay."""
        for name in names:
            text = str(name or "").strip()
            if self.names:
                self.may_say(text)
            elif text and text.lower() not in self._roles:
                self._counts[what] = self._counts.get(what, 0) + 1
                self.hide(text, f"{what} {self._counts[what]}")

    def may_say(self, *names: object) -> None:
        """Let *names* (channels, packages) stand."""
        for name in names:
            self._may.update(word.lower() for word in _WORD.findall(str(name)))
            self._may.add(str(name).lower())

    # ── writing ─────────────────────────────────────────────────────────────
    def __call__(self, value):
        """*value*, whatever it is made of, with every text in it scrubbed."""
        if isinstance(value, dict):
            return {self._key(key): self(held) for key, held in value.items()}
        if isinstance(value, (list, tuple, set, frozenset)):
            return [self(held) for held in value]
        if isinstance(value, Plain):
            return str(value)
        return self.text(value) if isinstance(value, str) else value

    def _key(self, key) -> str:
        key = str(key)
        # The check's own keys are its code's; a key that is data (a well, a channel) is never one of these.
        return key if re.fullmatch(r"[a-z][a-z_]*", key) else self.text(key)

    def text(self, text: str) -> str:
        # Folders that are known first, then whatever else is a path or an address, and names last: a name taken out of the middle
        # of a path would leave the rest of it standing.
        text = _MAIL.sub("<address>", _PATHS.sub("<path>", self._known(paths=True).sub(self._role, text)))
        text = self._known(paths=False).sub(self._role, text)
        done, at = [], 0
        for role in _ROLE.finditer(text):
            done += [self._words(text[at:role.start()]), role.group()]
            at = role.end()
        return "".join([*done, self._words(text[at:])])

    def _role(self, found: re.Match) -> str:
        return self._roles[found.group().lower()]

    def _known(self, *, paths: bool) -> re.Pattern:
        if self._patterns is None:
            # A long name is found inside another word too; a short one ("ab") only as a word of its own.
            forms: dict[bool, list[str]] = {True: [], False: []}
            for name in sorted(self._roles, key=len, reverse=True):
                forms["/" in name or "\\" in name].append(
                    re.escape(name) if len(name) > 5 else rf"(?<![^\W_]){re.escape(name)}(?![^\W_])")
            # With no name, a pattern that nothing matches.
            self._patterns = {which: re.compile("|".join(of) or r"(?!)", re.IGNORECASE) for which, of in forms.items()}
        return self._patterns[paths]

    def _words(self, text: str) -> str:
        allowed = words_of_the_source()

        def one(found: re.Match) -> str:
            word = found.group().lower()
            return found.group() if len(word) == 1 or word in allowed or word in self._may else UNKNOWN

        return re.sub(rf"(?:{re.escape(UNKNOWN)}[\W_]*){{2,}}", UNKNOWN + " ", _WORD.sub(one, text))


def _of_the_person() -> set[str]:
    names = {os.environ.get(name, "") for name in ("USER", "USERNAME", "LOGNAME", "USERDOMAIN", "COMPUTERNAME")}
    names.add(Path.home().name)
    try:
        names.add(getpass.getuser())
        import pwd

        full = pwd.getpwuid(os.getuid()).pw_gecos.split(",")[0]
        names |= {full, *full.split()}
    except (ImportError, KeyError, OSError):
        pass        # Windows has no such record, and a container may have none of this user
    return {name for name in names if len(name) > 1}
