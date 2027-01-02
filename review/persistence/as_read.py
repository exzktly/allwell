"""What each file of saved work held as this session read or wrote it.

Another window, or another program, may write a dataset's ``persistence.json``, ``cell_overrides.json`` or
``cell_sets.json`` while this session has it open. Two things tell a save what it may replace:

* ``DatasetState.seen``: the marks of each file's contents as this session read or wrote them, oldest first. A file that
  holds one of these holds nothing from anywhere else, and is written without being looked at further.
* ``DatasetState.read_as``: the mark of what this session's own copy of a section (of ``persistence.json``) or of a
  file (the two cell files) was read or last saved as. A save that holds the same has changed nothing, so what another
  writer put there stays; one that holds something else replaces it, and the file is copied first.

A mark kept here is for one load of one dataset: ``DatasetState.begin_load`` starts new ones.
"""

from __future__ import annotations

import hashlib
import json

#: How many earlier contents of one file are remembered: more than the background writer can have queued at once.
_REMEMBERED = 64


def state_mark(value: object) -> str:
    """What a value made of the session's state is known by: the same value, the same mark."""
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def put(ds, name: str, mark: str) -> None:
    """The file *name* was read holding the contents *mark* stands for, or is about to be written with them."""
    marks = ds.seen.setdefault(name, [])
    if not marks or marks[-1] != mark:
        marks.append(mark)
        del marks[:-_REMEMBERED]


def seen(ds, name: str, mark: str) -> bool:
    """Whether the contents *mark* stands for are this session's reading or writing of *name*.

    What came before them is forgotten: a file moves forward through a session's writes, so one found holding older
    contents later was put back by somebody else."""
    marks = ds.seen.get(name, [])
    if mark not in marks:
        return False
    del marks[:marks.index(mark)]
    return True


class Recorder:
    """Given to ``_io.atomic_write_json`` as its *record*: each content written is this session's, and *name* holds it
    next. Made on the thread that asks for the write, so a write that lands after another dataset has been opened is
    still filed with the load it belongs to.

    *copy* is the key of ``DatasetState.read_as`` for what this write saves, when it saves one: the file's name, or the
    section's. :meth:`failed` forgets it, so a save that did not land counts as a change still to be written."""

    def __init__(self, ds, name: str, copy: str | None = None) -> None:
        self._wrote, self._marks = ds.wrote, ds.seen.setdefault(name, [])
        self._read_as, self._copy = ds.read_as, copy

    def failed(self) -> None:
        if self._copy is not None:
            self._read_as.pop(self._copy, None)

    def add(self, mark: str) -> None:
        self._wrote.add(mark)
        if not self._marks or self._marks[-1] != mark:
            self._marks.append(mark)
            del self._marks[:-_REMEMBERED]
