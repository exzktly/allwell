"""What a section of the check found: its items, each with a verdict, written as it goes so that nothing done is lost."""

from __future__ import annotations

import time
import traceback
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from agent.check.scrub import Plain, Scrubber
from agent.protocol import Refused, jsonable
from util.json_write import write_json_atomic

OK, PROBLEM, NOT_CHECKED = "OK", "PROBLEM", "NOT CHECKED"
#: What check.json may weigh, so that it can be attached to a message and read whole.
MAX_BYTES = 200_000
#: How many entries of a list are kept, the first of these that makes the file small enough.
_KEEPS = (60, 30, 15, 8, 4, 2)
_TEXT = 700


@dataclass
class Item:
    """One thing looked at. It is NOT CHECKED until the code that looks says otherwise."""

    check: str
    verdict: str = NOT_CHECKED
    says: str = "It was not reached."
    numbers: dict = field(default_factory=dict)
    seconds: float | None = None

    def ok(self, says: str, **numbers) -> None:
        self._is(OK, says, numbers)

    def problem(self, says: str, **numbers) -> None:
        self._is(PROBLEM, says, numbers)

    def not_checked(self, says: str, **numbers) -> None:
        self._is(NOT_CHECKED, says, numbers)

    def judge(self, bad: bool, says: str, **numbers) -> None:
        self._is(PROBLEM if bad else OK, says, numbers)

    def _is(self, verdict: str, says: str, numbers: dict) -> None:
        self.verdict, self.says = verdict, says
        self.numbers.update(numbers)


class Section:
    """The items of one section, kept in *path* and scrubbed by *scrub* before anything of them is written."""

    def __init__(self, path: Path, scrub: Scrubber, limit_s: float) -> None:
        self.path, self.scrub, self.items = path, scrub, []
        self.ends = time.monotonic() + limit_s

    def left(self) -> float:
        """The seconds this section still has."""
        return self.ends - time.monotonic()

    def expect(self, *checks: str) -> None:
        """Name *checks* now, so that one never reached is in the result as not checked."""
        self.items += [Item(Plain(check)) for check in checks if all(i.check != check for i in self.items)]
        self.save()

    def look(self, check: str, at: Callable, *args) -> None:
        """Look at one thing: ``at(item, *args)`` says what it is. What goes wrong is this item's verdict and ends no other."""
        self.expect(check)
        item = next(i for i in self.items if i.check == check)
        if self.left() <= 0:
            item.says = "The section's time was up before it was reached."
            self.save()
            return
        print(f"  {clock()}  {check} …", flush=True)
        item.says = "It was begun and did not end."
        self.save()
        began = time.monotonic()
        try:
            at(item, *args)
        except Refused as why:
            item.not_checked(str(why))
        except Exception as exc:
            item.problem(f"All-Well failed here: {type(exc).__name__}: {exc}", traceback=frames_of(exc))
        item.seconds = round(time.monotonic() - began, 1)
        self.save()
        print(f"         {item.verdict}, after {lasted(item.seconds)}", flush=True)

    def save(self) -> None:
        write_json_atomic(self.path, self.scrub(jsonable([vars(item) for item in self.items])))


def clock() -> str:
    """The time of day beside each line a person watches, so that they can tell how long it has been there."""
    return f"{datetime.now():%H:%M}"


def lasted(seconds: float) -> str:
    return f"{seconds:.0f} s" if seconds < 90 else f"{seconds / 60:.0f} min"


def frames_of(exc: BaseException) -> list[str]:
    """Where *exc* was raised, by file name and line, with nothing of what the code held."""
    return [f"{Path(f.filename).parent.name}/{Path(f.filename).name}:{f.lineno} {f.name}"
            for f in traceback.extract_tb(exc.__traceback__)][-12:]


def worst(verdicts) -> str:
    """A section's verdict: a problem if it has one, OK if something in it was found so. What was not checked is counted beside it."""
    verdicts = list(verdicts)
    return PROBLEM if PROBLEM in verdicts else OK if OK in verdicts else NOT_CHECKED


def capped(value, keep: int):
    """*value* with every long list cut to *keep* entries, and the number left out in the place of the rest."""
    if isinstance(value, dict):
        return {key: capped(held, keep) for key, held in value.items()}
    if isinstance(value, list):
        cut = [capped(held, keep) for held in value[:keep]]
        return cut if len(value) <= keep else [*cut, {"left_out_of_this_list": len(value) - keep}]
    if isinstance(value, str) and len(value) > _TEXT:
        return f"{value[:_TEXT]} [{len(value) - _TEXT} more characters]"
    return value


def write_small(path: Path, whole: dict) -> None:
    """Write *whole*, its long lists cut as far as :data:`MAX_BYTES` asks."""
    for keep in _KEEPS:
        cut = capped(whole, keep)
        cut["lists_hold_at_most"] = keep
        write_json_atomic(path, cut)
        if path.stat().st_size <= MAX_BYTES:
            break
