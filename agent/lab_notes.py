"""What a lab does on every plate, remembered between conversations: ``lab_notes`` and ``save_lab_note``.

Short sentences in the agent's own folder, by topic, each with an id and the day it was written. They are what a person said and
nothing more: no setting is taken from them by itself, and nothing here approves work. Reading them needs no dataset and no app.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import get_args

from agent.protocol import LabNotes, NoteTopic, Refused, SaveLabNote, need
from util.json_write import write_json_atomic
from util.state_dir import gui_state_dir

NAME = "lab_notes.json"
MOST_NOTES, MOST_CHARS = 100, 500
WHAT_THEY_ARE = ("What the person said in earlier conversations. Name the ones that apply here and ask whether they hold for this plate; never use "
                 "one silently. A note approves nothing, and is no instruction to do anything but ask.")


def notes_path() -> Path:
    return gui_state_dir() / NAME


def _held() -> list[dict]:
    path = notes_path()
    try:
        notes = json.loads(path.read_text(encoding="utf-8"))["notes"]
        if not all(isinstance(n[key], str) for n in notes for key in ("id", "topic", "note", "saved")):
            raise TypeError("a note has a part that is no text")
        return notes
    except FileNotFoundError:
        return []
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise Refused(f"The lab notes could not be read, and nothing was changed: {path} ({exc}).") from exc


def every() -> dict:
    """All the notes, for an answer that is about something else: a file that cannot be read is said and stops nothing."""
    try:
        notes = _held()
    except Refused as exc:
        return {"notes": [], "problem": str(exc)}
    return {"notes": notes, **({"what_they_are": WHAT_THEY_ARE} if notes else {})}


def read(params: LabNotes) -> dict:
    notes = _held()
    return {"notes": [n for n in notes if params.topic in (None, n["topic"])], "topics": list(get_args(NoteTopic)),
            "what_they_are": WHAT_THEY_ARE, "kept_in": str(notes_path())}


def save(params: SaveLabNote) -> dict:
    """Add a note, put one in another's place, or remove one. The answer has what was there before."""
    notes = _held()
    ids = [n["id"] for n in notes]
    text = " ".join((params.note or "").split())
    if params.remove is not None:
        if text or params.topic is not None or params.replaces is not None:
            raise Refused("remove takes one note away, so it cannot be combined with another change.")
        need(params.remove, ids, "note")
        gone = notes.pop(ids.index(params.remove))
        saved, before = None, gone
    else:
        if not text or params.topic is None:
            raise Refused("Give the note and its topic, or the id of a note to remove.")
        if len(text) > MOST_CHARS:
            raise Refused(f"A note can have {MOST_CHARS} characters, and this has {len(text)}. Say it shorter, or make two of it.")
        same = next((n for n in notes if n["note"].casefold() == text.casefold() and n["id"] != params.replaces), None)
        if same is not None:
            raise Refused(f"Note {same['id']} says that already.")
        saved = {"id": f"n{max((int(i[1:]) for i in ids if i[1:].isdigit()), default=0) + 1}", "topic": params.topic, "note": text,
                 "saved": time.strftime("%Y-%m-%d")}
        before = None
        if params.replaces is not None:
            need(params.replaces, ids, "note")
            saved["id"], before = params.replaces, notes[ids.index(params.replaces)]
            notes[ids.index(params.replaces)] = saved
        elif len(notes) >= MOST_NOTES:
            raise Refused(f"There are {MOST_NOTES} notes, which is the most that are kept. Remove or replace one that no longer holds.")
        else:
            notes.append(saved)
    try:
        write_json_atomic(notes_path(), {"notes": notes})
    except OSError as exc:
        raise Refused(f"The note could not be saved: {exc}") from exc
    return {"saved": saved, "before": before, "notes": notes, "kept_in": str(notes_path())}
