"""What the plan-then-start methods share: how a question is put, how a plan is identified, and what each id stood for.

A plan's id is a digest of everything that decides what the work would do, so a start whose id no longer matches is not
the work that was planned. The record behind each id is kept in the worker's state folder, to be able to say what
changed. What goes in a record is its own module's business (``datasets/czi_import/agent_conversion.py``,
``analyze/agent_run.py``).
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from agent import jobs
from agent.protocol import Refused
from util.json_write import write_json_atomic
from util.state_dir import gui_state_dir

PLANS_SUBDIR = "plans"
#: Plans remembered; the oldest go when another is made.
KEEP_PLANS = 200
#: Names listed before the rest are counted.
MOST_NAMES = 100


def absolute(given: str, what: str) -> Path:
    path = Path(given).expanduser()
    if not path.is_absolute():
        raise Refused(f"The {what} {given!r} is not an absolute path.")
    try:
        return path.resolve()
    except (OSError, RuntimeError) as exc:
        raise Refused(f"The {what} {given!r} is not a usable path: {exc}") from exc


def file_id(path: Path) -> tuple[int, int]:
    """The disk's own identity of what is at *path*, links followed: two names of one folder give one id."""
    stat = path.stat()
    return stat.st_dev, stat.st_ino


def identities(files: list[Path]) -> dict:
    """What a plan remembers of each file, to tell later whether it is still the one that was planned."""
    out = {}
    for path in files:
        stat = path.stat()
        out[str(path)] = [str(path.resolve()), stat.st_size, stat.st_mtime_ns]
    return out


def question(settings: list[str], ask: str, options: list | None = None) -> dict:
    return {"settings": settings, "question": ask, **({"options": options} if options else {})}


def refuse_open_questions(questions: list[dict], what: str, plan_method: str) -> None:
    if questions:
        names = ", ".join(sorted({name for q in questions for name in q["settings"]}))
        raise Refused(f"This {what} still needs an answer about {names}. Call {plan_method} and settle what it lists "
                      "under needs_an_answer.")


def named(names: list[str]) -> dict:
    return {"count": len(names), "names": names[:MOST_NAMES]}


def plan_id(record: dict) -> str:
    return hashlib.sha256(json.dumps(record, sort_keys=True).encode()).hexdigest()[:16]


def plans_dir() -> Path:
    return gui_state_dir() / PLANS_SUBDIR


def remember(record: dict) -> None:
    folder = plans_dir()
    write_json_atomic(folder / f"{plan_id(record)}.json", record)
    for old in sorted(folder.glob("*.json"), key=lambda p: p.stat().st_mtime_ns, reverse=True)[KEEP_PLANS:]:
        old.unlink(missing_ok=True)


def recall(wanted: str, work: str) -> dict:
    """The record *wanted* stood for, of a plan of this kind of *work* (each record names its own)."""
    known = {path.stem: path for path in plans_dir().glob("*.json")}
    # Compared with the plans there are and never joined to a path first: an id is what somebody typed.
    record = jobs.read(known[wanted]) if wanted in known else None
    if record is None or record["work"] != work:
        raise Refused(f"There is no plan {wanted!r}.")
    return record


def settings_changed(was: dict, now: dict) -> list[str]:
    return [f"{name} was {was.get(name)!r} and is {now.get(name)!r}"
            for name in dict.fromkeys([*now, *was]) if was.get(name) != now.get(name)]


def files_changed(old: dict, new: dict) -> list[str]:
    said = []
    for word, paths in (("is new", new.keys() - old.keys()), ("is gone", old.keys() - new.keys()),
                        ("was changed", {p for p in old.keys() & new.keys() if old[p] != new[p]})):
        names = [Path(p).name for p in sorted(paths)]
        said += [f"{name} {word}" for name in names[:5]]
        if len(names) > 5:
            said.append(f"{len(names) - 5} more like it")
    return said
