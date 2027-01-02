"""Replace named blocks of one of the dataset's JSON files, unless somebody else has written them since they were read.

The app's autosaves write what is in memory over what is in the file, which is right for the one window a person works in.
A process that opened the dataset to look at it (``allwell_agent.py``) is not that window: another may have the same
dataset open, so what it saves must rest on what the file says now. :func:`replace_blocks` therefore changes only the keys
it is given, in the file as it stands, and raises :class:`ChangedUnderneath` when one of them no longer holds what the
caller read.

It is also the one write that passes a suspension held over the dataset (``_io.writes_allowed``), and passes it for the
one file. The app's own writer does the rest: atomic replace, the comparison just before it, and the provenance log.

What this cannot see is another process that has read the block and not written it yet, as a window with the dataset open
has: it would write its own copy of a block over this one. The callers therefore ask first whether a window on this
computer has the dataset open, and refuse (``agent/open_windows.py``).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from review.domain.viewer_state import PIPELINE_INFO_FILENAME
from review.persistence import _doc, as_read, keep_copy
from review.persistence._io import update_json_atomic, writes_allowed

#: A key the file does not have, which is not the same as one holding ``null``.
ABSENT = object()


class ChangedUnderneath(Exception):
    """*blocks* of *path* are no longer what the caller read."""

    def __init__(self, path: Path, blocks: list[str]) -> None:
        super().__init__(f"{', '.join(blocks)} in {path} changed since the dataset was opened")
        self.path, self.blocks = path, blocks


def replace_blocks(ctx, path: Path, new: dict[str, Any], read: dict[str, Any], *, create_missing: bool = False) -> None:
    """Set each key of *new* in *path* (:data:`ABSENT` removes it), if every key of *read* still holds what *read* says.

    Raises :class:`ChangedUnderneath`, or ``OSError`` when the file could not be written. Nothing is written then.
    """
    changed: list[str] = []

    def differing(doc: dict) -> list[str]:
        return [key for key, was in read.items() if doc.get(key, ABSENT) != was]

    def mutate(doc: dict) -> dict | None:
        changed[:] = differing(doc)
        if changed:
            return None
        for key, block in new.items():
            if block is ABSENT:
                doc.pop(key, None)
            else:
                doc[key] = block
        return doc

    # A save still pending, or one the background writer has not done yet, may be aimed at this very file, and has to meet
    # the suspension.
    ctx.persistence.flush_all()
    # Asked here too, so that a save about to be refused leaves no copy behind.
    if path.exists() and (now := _doc.parsed(path.read_bytes(), path)) is not None and (changed := differing(now)):
        raise ChangedUnderneath(path, changed)
    keep_copy.before_replacing(ctx, path, new, ABSENT)
    # A file of its own has just been kept, or is this session's. ``persistence.json`` may hold blocks nobody here has read,
    # which this write carries on, so what it writes is not all this session's.
    if path.name == PIPELINE_INFO_FILENAME:
        record = keep_copy.record_of(ctx, *new)
    else:
        record = as_read.Recorder(ctx.state.dataset, path.name) if path.name in keep_copy.OWN_FILES.values() else None
    with writes_allowed(path):
        written = update_json_atomic(path, mutate, create_missing=create_missing, record=record)
    if changed:
        raise ChangedUnderneath(path, changed)
    if not written:
        raise OSError(f"{path} could not be read or written; the log says which.")
    if path.name == _doc.PERSISTENCE_FILENAME:
        ctx.state.dataset.wrote.update(keep_copy.section_mark(key, block) for key, block in new.items()
                                       if block is not ABSENT)
