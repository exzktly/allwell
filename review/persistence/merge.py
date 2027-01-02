"""Saving the files two windows on one dataset can both write: ``persistence.json`` by section, ``cell_overrides.json``
and ``cell_sets.json`` whole. Each section, and each cell file, is a *unit*.

A save only says what the session now holds for a unit (``Ledger.wanted``). What the file gets is decided where it is
written, which may be the background writer long after, from the bytes on the disk at that moment:

* A unit the session has not changed since it was loaded, or since its own save of it landed, is left as the file has it.
* One it has changed replaces the file's. When the file no longer holds what the session last read or wrote there,
  somebody else changed it too, and the file is copied first; a unit they removed has nothing to copy and is said.
* ``Ledger.base`` and ``Ledger.disk`` move only when a load has read or a write has landed, never when a save is asked
  for. So a write that fails, or that another window's overtakes, is still owed, and the next save of the file makes it.

The question is always what the file holds against what the session last saw there, never whether the session once had
that content: another window putting a value back is a change like any other. The comparison and the ``os.replace`` are
two steps, so a writer in the instant between them is not seen.
"""

from __future__ import annotations

import hashlib
import json
import logging
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

from review.domain.dataset_name import dataset_display_name
from review.persistence import keep_copy
from review.persistence._io import atomic_write_json, content_mark, defer_io, is_suspended, on_gui_thread

_logger = logging.getLogger("review")

#: How often a write starts again because the file changed while it was being prepared.
_ATTEMPTS = 4


def mark(value: object) -> str:
    """What a value parsed from JSON is known by: the same value, the same mark."""
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def overrides_mark(payload: object) -> str:
    """The include-map of a ``cell_overrides.json`` payload, apart from the fingerprints a save stamps its rows with."""
    rows = payload.get("overrides") if isinstance(payload, dict) else None
    return mark(sorted([str(row.get(key)) for key in ("well", "fov", "tp", "nucleus_id", "included")]
                       for row in (rows if isinstance(rows, list) else []) if isinstance(row, dict)))


def sets_mark(payload: object) -> str:
    """The saved cells of a ``cell_sets.json`` payload, and which is highlighted and which left out."""
    held = payload if isinstance(payload, dict) else {}
    return mark([held.get("sets") or [], held.get("highlight"), held.get("exclude")])


#: How the value of a unit is marked; a section of ``persistence.json`` is marked as it is.
_MARKS = {"cell_overrides.json": overrides_mark, "cell_sets.json": sets_mark}


def _mark_of(unit: str, value: object) -> str:
    return _MARKS.get(unit, mark)(value)


# ── what the session has seen ────────────────────────────────────────────────

def loaded(ledger, unit: str, mine: str, on_disk: str | None = None) -> None:
    """The session's copy of *unit* was just taken from its file: *mine* marks it, *on_disk* what the file held when that
    is not the same. A save still owed keeps the marks it was made against."""
    with ledger.lock:
        if unit not in ledger.wanted:
            ledger.base[unit], ledger.disk[unit] = mine, on_disk or mine


def written_outside(ledger, unit: str, value: object) -> None:
    """Another writer of this session put *value* in the file for *unit* (``checked_update``)."""
    with ledger.lock:
        ledger.wanted.pop(unit, None)
        ledger.base[unit] = ledger.disk[unit] = _mark_of(unit, value)
        ledger.landed.add(unit)
        held = ledger.held.get("persistence.json")
        if held is not None and unit not in _MARKS:
            units = {**held[1], unit: value}
            if value is None:
                del units[unit]
            ledger.held["persistence.json"] = (None, units)


@contextmanager
def explicit(ctx) -> Iterator[None]:
    """Saves made within this block are a person's edit (a reset, a setup copied in): they reach the file also where they
    hold what was read at the start."""
    ds = ctx.state.dataset
    before, ds.editing = ds.editing, True
    try:
        yield
    finally:
        ds.editing = before


# ── saving ───────────────────────────────────────────────────────────────────

def save(ctx, path: Path, unit: str, value: object, *, compose: Callable[[dict], object],
         parse: Callable[[bytes], dict | None]) -> bool:
    """Ask for *unit* of *path* to hold *value*, and write what the file is owed, here or on the background writer.

    *parse* turns the file's bytes into its units (``None`` when they cannot be), *compose* the units into what is
    written. ``True`` when it was written, or handed to the writer; ``False`` when it was not."""
    ds = ctx.state.dataset
    ledger = ds.ledger
    with ledger.lock:
        ledger.wanted[unit] = (path.name, json.dumps(value), ds.editing)
    if is_suspended(path):
        _logger.info("Not writing %s: writes are suspended under it.", path)
        return False
    # Taken now: the write may run after another dataset has been opened.
    job = _Write(ctx, ledger, path, unit, compose, parse, dict(ds.unread), ds.kept, ds.load_generation,
                 dataset_display_name(ds.data_dir))
    if defer_io(job.deferred):
        return True
    return job.run()[0]


class _Write:
    def __init__(self, ctx, ledger, path, saving, compose, parse, notes, kept, generation, name) -> None:
        self.ctx, self.ledger, self.path, self.saving = ctx, ledger, path, saving
        self.compose, self.parse, self.notes, self.kept = compose, parse, notes, kept
        self.generation, self.name = generation, name

    def deferred(self) -> tuple[bool, str]:
        saved, failure = self.run()
        return saved or not failure, failure

    def run(self) -> tuple[bool, str]:
        """``(saved, why not)``; the why is empty when it has been said already."""
        with self.ledger.writing:
            for _ in range(_ATTEMPTS):
                done = self._attempt()
                if done is not None:
                    return done
        return False, f"could not write {self.path.name}: another writer keeps rewriting it"

    def _read(self) -> bytes | None:
        return self.path.read_bytes() if self.path.exists() else None

    def _attempt(self) -> tuple[bool, str] | None:
        """One go at writing; ``None`` when the file changed meanwhile."""
        ledger, name = self.ledger, self.path.name
        with ledger.lock:
            wanted = {unit: entry for unit, entry in ledger.wanted.items() if entry[0] == name}
        owed: dict = {}
        try:
            raw = self._read()
            held_mark, held = ledger.held.get(name, (None, {}))
            raw_mark = None if raw is None else content_mark(raw)
            on_disk = None if raw is None else held if raw_mark == held_mark else self.parse(raw)
            changed, removed = self._judge(wanted, raw_mark, on_disk, owed)
            if not changed:
                self._settle(wanted, {})
                return True, ""
            out = dict(held if on_disk is None else on_disk)
            for unit, (value, _mine) in changed.items():
                if value is None:
                    out.pop(unit, None)
                else:
                    out[unit] = value
            if owed:
                why = next(iter(owed.values())).why
                alt = keep_copy._keep(self.kept, self.path, "replaced" if why == keep_copy.CHANGED else None)
                self._say(keep_copy.say_kept, keep_copy._what(self.path, [n.name for n in owed.values()]), why, alt.name)
            written: set = set()
            # Looked at again just before the replace: another writer's save made meanwhile is merged with, not over.
            if not atomic_write_json(self.path, self.compose(out), record=written,
                                     only_if=lambda: self._read() == raw):
                return None
        except OSError as exc:
            if owed:
                self._refused(owed, str(exc))
                return False, ""
            _logger.warning("Failed to write %s: %s", self.path, exc)
            return False, f"could not write {name}: {exc}"
        for unit in removed:
            self._say(keep_copy.say_removed, keep_copy._what(self.path, [keep_copy.unit_name(self.path, unit)]))
        ledger.held[name] = (written.pop(), out)
        self._settle(wanted, changed)
        return True, ""

    def _judge(self, wanted: dict, raw_mark: str | None, on_disk: dict | None, owed: dict) -> tuple[dict, list]:
        """The units of *wanted* the session has changed, as ``{unit: (value, mark)}``, and those of them somebody else
        has removed from the file. *owed* is given what is to be copied first."""
        ledger, name = self.ledger, self.path.name
        changed, removed = {}, []
        for unit, (_file, text, edit) in wanted.items():
            value = json.loads(text)
            mine = _mark_of(unit, value)
            whole = unit != name and name in self.notes        # noted whole: says so for each of its sections
            noted = self.notes.get(name if whole else unit)
            # A damaged cell file that was kept and has been put back is saved over again, changed or not.
            put_back = (unit == name and noted is not None and noted.why != keep_copy.ABSENT and raw_mark in self.kept)
            nothing = _mark_of(unit, None)
            # Only a file that can be read is left alone: over one that cannot, or none, every save is written.
            if not (edit or put_back) and on_disk is not None and mine == ledger.base.get(unit, nothing):
                continue
            changed[unit] = (value, mine)
            if raw_mark is None:
                continue
            other = keep_copy.Noted(keep_copy.CHANGED, keep_copy.unit_name(self.path, unit))
            if on_disk is None:
                # Nothing of it can be carried on, so all of it is copied.
                if not self._has_copy(raw_mark):
                    owed.update(self._noted_of_the_file(unit) or {unit: other})
                continue
            theirs = on_disk.get(unit)
            now = _mark_of(unit, theirs)
            if now == mine:
                continue
            if noted is not None and unit not in ledger.landed and theirs is not None:
                # Not read at the start, so there is nothing to have seen it by.
                if not (self._has_copy(raw_mark) or self._has_copy(keep_copy.section_mark(unit, theirs))):
                    owed[unit] = keep_copy.Noted(noted.why, other.name if whole else noted.name)
            elif now != ledger.disk.get(unit, nothing):
                empty = {_mark_of(unit, nothing_held) for nothing_held in (None, [], {})}
                if now in empty:
                    # Nothing to copy, and nothing to say if there was nothing there to remove.
                    if ledger.disk.get(unit, nothing) not in empty:
                        removed.append(unit)
                elif noted is None or not self._has_copy(keep_copy.section_mark(unit, theirs)):
                    owed[unit] = other
        return changed, removed

    def _noted_of_the_file(self, unit: str) -> dict:
        """What was not read of the file *unit* is in."""
        name = self.path.name
        if unit == name:
            return {name: self.notes[name]} if name in self.notes else {}
        return {key: noted for key, noted in self.notes.items()
                if key not in keep_copy.OWN_FILES.values() and not key.startswith(keep_copy._BLOCK)}

    def _has_copy(self, known: str) -> bool:
        return known in self.kept and self.kept[known].exists()

    def _settle(self, wanted: dict, landed: dict) -> None:
        """Forget what was asked for and is done with; move the marks of what landed."""
        with self.ledger.lock:
            for unit, (_value, mine) in landed.items():
                self.ledger.base[unit] = self.ledger.disk[unit] = mine
                self.ledger.landed.add(unit)
            for unit, entry in wanted.items():
                if self.ledger.wanted.get(unit) is entry:       # not asked for again meanwhile
                    del self.ledger.wanted[unit]

    def _say(self, say: Callable, *parts: str) -> None:
        ctx, generation, name, ds = self.ctx, self.generation, self.name, self.ctx.state.dataset
        on_gui_thread(lambda: say(ctx, *parts, dataset=None if generation == ds.load_generation else name))

    def _refused(self, owed: dict, error: str) -> None:
        names = [noted.name for noted in owed.values()]
        if self.saving not in owed and self.path.name not in owed:
            # What this save was for is not saved either.
            names += [keep_copy.unit_name(self.path, self.saving)] if self.saving != self.path.name else []
        self._say(keep_copy.say_refused, keep_copy._what(self.path, names), next(iter(owed.values())).why, error,
                  self.saving != "view_state" or set(owed) != {"view_state"})
