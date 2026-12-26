"""Why wells failed, for an AI agent: what a dataset's own records say went wrong, one entry a cause.

``run_errors`` reads what the pipeline, and a download from a remote host, left in ``out/errors``
(``pipeline.error_records``), and sets beside it the wells the dataset's completeness record and its run journal call
short. It writes nothing and opens no window.

**A record belongs to a run, and that is said of every one.** A dataset can hold the tracebacks of a run from last month
beside results from today. ``belongs_to`` says which it is, judged by the time the record was written and the run it
names, against the last run this dataset knows of; where that cannot be told, it says so.

**What is quoted is quoted.** A message can hold any name or path the person's files have. Folders that name the person
or their computer are shortened, everything has a bounded length, and the answer says what was shortened and how much was
left out.
"""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from agent import jobs
from agent.plans import absolute, named
from agent.protocol import Refused, RunErrors
from pipeline.completeness import epoch_of, utc_iso, whole_since
from pipeline.error_records import (
    SUPERSEDED_DIRNAME, ErrorRecord, current_records, errors_dir, read_record, record_text, standing_records,
)
from services.run_journal import RunJournal, read_journal
from util.csv_gz import csv_stem, glob_csvs
from util.well_token import canonical_well_label

#: The most entries one answer holds, whatever ``limit`` asks: together with the lengths below, what bounds an answer.
MOST_ENTRIES = 40
MOST_FIELDS = 12
MOST_SHORT_WELLS = 48
MESSAGE_CHARS = 400
TRACEBACK_LINES = 12
TRACEBACK_CHARS = 1400

#: What ``belongs_to`` can say, in the order the entries are listed, with what each means.
LATEST, DOWNLOAD, UNKNOWN, EARLIER, RESOLVED = "the latest run", "a download", "not known", "an earlier run", "resolved"
MEANINGS = {
    LATEST: "Written by the last run this dataset knows of.",
    DOWNLOAD: "Written when results were brought back from a remote host, not by a run: results of the well were lost on the "
              "way, and only measuring the well again from the start restores them.",
    UNKNOWN: "The dataset does not say when its last run began, so this may be that run's or an earlier one's.",
    EARLIER: "Written by a run before the last one. It is not a failure of the last run, but the well has not been found "
             "measured whole since.",
    RESOLVED: "The well was measured whole after this was written, so it no longer stands.",
}

_CHAINED = re.compile(r"\n\n(?:The above exception was the direct cause of the following exception"
                      r"|During handling of the above exception, another exception occurred):\n")
#: A word, and what makes one a file's name. Two steps, because one pattern for both takes the square of a long word's length.
_WORD, _FILE = re.compile(r"[^\s'\"]+"), re.compile(r"[\\/]|\.(?:tiff?|zip|csv|json|npy|gz)\b")
_FRAME = re.compile(r'^  File "([^"\n]*)", line (\d+), in (.+)$', re.MULTILINE)


# ── the text of a record ────────────────────────────────────────────────────

@dataclass
class _Shortener:
    """Takes out of a quoted text what names the person's folders, and remembers what it took."""

    dataset: list[str]
    host: list[str]
    did: dict[str, None] = field(default_factory=dict)

    def __call__(self, text: str) -> str:
        text = "".join(c if c.isprintable() or c == "\n" else " " if c == "\t" else "?" for c in text)
        for place in self.dataset:
            text = self._put(text, re.compile(re.escape(place)), "<dataset>", "the dataset's folder is written <dataset>")
        for place in self.host:
            text = self._put(text, re.compile(re.escape(place)), "<host folder>",
                             "the run's folder on the remote host is written <host folder>")
        text = self._put(text, re.compile(r'(?<=^  File ")(?:[^"\n]*[\\/])(?=[^"\\/\n]+[\\/][^"\\/\n]+")', re.MULTILINE), ".../",
                         "program files are named by their last folder")
        return self._put(text, re.compile(r"(?:/home|/Users)/[^/\s\"':]+|/root(?=/)|[A-Za-z]:\\+Users\\+[^\\\"'\n]+(?=\\)"), "~",
                         "home folders are written ~")

    def _put(self, text: str, what: re.Pattern, by: str, note: str) -> str:
        text, times = what.subn(lambda _found: by, text)
        if times:
            self.did[note] = None
        return text


def _cut(text: str, chars: int) -> str:
    return text if len(text) <= chars else f"{text[:chars]} [... {len(text) - chars} more characters]"


def _said(block: str) -> str:
    """What one traceback says at its end: the exception's line and any that follow, after the last frame."""
    frames = list(_FRAME.finditer(block))
    if not frames:
        return block.strip()
    lines = block[frames[-1].end():].split("\n")[1:]
    while lines and lines[0].startswith("    "):       # the source line, and the marks under it
        lines.pop(0)
    return "\n".join(lines).strip()


@dataclass
class _Read:
    """One record with its text taken apart."""

    record: ErrorRecord
    belongs_to: str
    when: float
    message: str
    came_from: list[str]
    raised_in: str | None
    text: str
    field: str | None = None
    timepoint: str | None = None

    @property
    def cause(self) -> tuple:
        """What makes two records one cause: the same exception, raised in the same line, saying the same thing but for
        the names and numbers in it."""
        words = _WORD.sub(lambda word: "<file>" if _FILE.search(word[0]) else word[0], self.message)
        for name in filter(None, (self.record.fov_group, self.record.path.stem)):
            words = words.replace(name, "<file>")
        words = re.sub(r"0x[0-9a-fA-F]+|\b[A-Pa-p]\d{1,2}\b|\d+(?:\.\d+)?", "#", words)
        return self.belongs_to, self.record.exception_type, self.raised_in, words


def _read(record: ErrorRecord, belongs_to: str, shorten: _Shortener, names: tuple[list[str], str]) -> _Read:
    text = shorten(record_text(record)).strip()
    blocks = _CHAINED.split(text)
    frames = list(_FRAME.finditer(blocks[-1]))
    kind = record.exception_type

    def bare(said: str) -> str:
        head, colon, rest = said.partition(":")
        return rest.strip() if colon and kind and head.rsplit(".", 1)[-1] == kind else "" if said == kind else said

    read = _Read(record, belongs_to, _when(record), bare(_said(blocks[-1])), [_said(b) for b in blocks[:-1]],
                 f"{frames[-1][1]}, line {frames[-1][2]}, in {frames[-1][3]}" if frames else None, text)
    keys, separator = names
    parts = record.fov_group.split(separator) if separator else []
    if keys and len(parts) == len(keys):
        slots = dict(zip(keys, parts))
        read.field, read.timepoint = slots.get("fov"), slots.get("timepoint")
    return read


def _when(record: ErrorRecord) -> float:
    written = epoch_of(record.written)
    return record.mtime if written is None else written


# ── which run ───────────────────────────────────────────────────────────────

@dataclass
class _LastRun:
    """The last run the dataset knows of, and where that is known from."""

    started: float | None
    finished: float | None
    known_from: str
    ended: str
    journal: RunJournal | None = None

    @property
    def said(self) -> str:
        """What the app was told when the run failed: all there is when it failed before any well did."""
        return self.journal.message if self.journal is not None and self.journal.outcome == "error" else ""

    def answer(self) -> dict:
        return {"started_at": utc_iso(self.started) or None, "finished_at": utc_iso(self.finished) or None,
                "ended": self.ended, "known_from": self.known_from}


def _ended_as_the_journal_says(journal: RunJournal) -> str:
    if journal.is_open:
        return "its journal was never closed: the run is still going, or it was killed"
    return {"ok": "to its end", "error": "with an error", "stopped": "stopped by the person",
            "suspended": "suspended by the person"}.get(journal.outcome or "", "not recorded")


def _last_run(check: dict, journal: RunJournal | None) -> _LastRun:
    """From the completeness record the pipeline writes at a run's end, and the journal the app opens at its start.

    The journal is the later of the two after a run that was killed or never got going, since the run's own start takes the
    previous completeness record away. A record Validate made describes the folder and no run.
    """
    by_a_run = check.get("source") == "run" and not check.get("skipped")
    started = epoch_of(check.get("started_at")) if by_a_run else None
    finished = epoch_of(check.get("finished_at")) if by_a_run else None
    opened = journal.opened_at if journal is not None and journal.opened_at else None
    if opened is not None and (finished is None or opened > finished + 1):
        return _LastRun(opened, journal.closed_at, "the run journal", _ended_as_the_journal_says(journal), journal)
    if finished is None:
        return _LastRun(None, None, "nothing: the dataset holds no record of a run's start or end", "not recorded")
    ended = ("suspended by the person" if check.get("suspended") else "before it reached its end"
             if check.get("ended_early") else "to its end")
    same = journal is not None and (journal.closed_at is None or started is None or journal.closed_at >= started)
    if started is None and same:
        # A run on a remote host is recorded here, afterwards, by a check that did not see it start.
        started = opened
    return _LastRun(started, finished, "the completeness record", ended, journal if same else None)


def _belonging(out: Path, last: _LastRun, check: dict) -> tuple[list[tuple[ErrorRecord, str]], list[str]]:
    """Every record with the run it belongs to, and the files that could not be read as one."""
    folder = errors_dir(out)
    standing = standing_records(out)
    stands = {r.path for r in current_records(out, whole_since=whole_since(check))}
    archive = sorted(p for p in (folder / SUPERSEDED_DIRNAME).glob("*.txt") if not p.name.startswith("."))
    archived = [r for r in map(read_record, archive) if r is not None]
    # To the second, as a record's own time is. A run's records share its name, so one that is dated a little before the
    # start, by a host whose clock is behind, is that run's when another of the same name is after it.
    since = None if last.started is None else int(last.started)
    runs = {r.run for r in standing if r.run and since is not None and _when(r) >= since}

    def of(record: ErrorRecord) -> str:
        if record.path not in stands:
            return RESOLVED
        if not record.run and record.needs_force:
            return DOWNLOAD
        if since is None:
            return UNKNOWN
        return LATEST if record.run in runs or _when(record) >= since else EARLIER

    readable = {r.path for r in (*standing, *archived)}
    files = [p for p in (*sorted(folder.glob("*.txt")), *archive) if not p.name.startswith(".")]
    return ([(r, of(r)) for r in standing] + [(r, RESOLVED) for r in archived],
            [str(p.relative_to(folder)) for p in files if p not in readable])


# ── the answer ──────────────────────────────────────────────────────────────

def _entry(reads: list[_Read], out: Path, results: dict[str, float]) -> dict:
    reads = sorted(reads, key=lambda r: (r.record.well, r.record.fov_group, r.record.path.name))
    first = reads[0]
    wells = list(dict.fromkeys(r.record.well for r in reads))
    where = list(dict.fromkeys((r.record.well, r.field, r.timepoint, r.record.fov_group) for r in reads if r.record.fov_group))
    messages = list(dict.fromkeys(r.message for r in reads))
    lines = first.text.split("\n")
    tail = "\n".join(lines[-TRACEBACK_LINES:])
    entry = {
        "belongs_to": first.belongs_to,
        "exception_type": first.record.exception_type or None,
        "message": _cut(first.message, MESSAGE_CHARS),
        "other_wordings": {"count": len(messages) - 1, "examples": [_cut(m, MESSAGE_CHARS // 2) for m in messages[1:3]]},
        "came_from": [_cut(text, MESSAGE_CHARS // 2) for text in first.came_from[:2]],
        "raised_in": first.raised_in,
        "records": len(reads),
        "wells": named(wells),
        # A record without an image is about the whole well.
        "whole_wells": named(list(dict.fromkeys(r.record.well for r in reads if not r.record.fov_group))),
        "fields": {"count": len(where), "examples": [
            {"well": well, "field": fov, "timepoint": timepoint, **({} if fov or timepoint else {"image": _cut(image, 200)})}
            for well, fov, timepoint, image in where[:MOST_FIELDS]]},
        "written": {"first": utc_iso(min(r.when for r in reads)), "last": utc_iso(max(r.when for r in reads))},
        "traceback_end": tail[-TRACEBACK_CHARS:],
        "traceback_left_out": {"lines": max(0, len(lines) - TRACEBACK_LINES), "characters": max(0, len(tail) - TRACEBACK_CHARS)},
        "file": str(first.record.path.relative_to(out)),
    }
    if first.belongs_to in (EARLIER, UNKNOWN):
        entry["results_written_since"] = named(
            [w for w in wells if results.get(w, 0.0) > max(r.when for r in reads if r.record.well == w)])
    return entry


def _result_times(out: Path) -> dict[str, float]:
    """When each well's measurements were last written."""
    times: dict[str, float] = {}
    for path in glob_csvs(out):
        well = canonical_well_label(csv_stem(path.name).rsplit("_", 1)[-1])
        if well:
            times[well] = max(times.get(well, 0.0), path.stat().st_mtime)
    return times


def _short_wells(info: dict, check: dict, recorded: set[str], shorten: _Shortener) -> dict:
    """The wells the completeness record calls less than whole; no count, and why, when there is no such record."""
    if not isinstance(check.get("wells"), dict) or check.get("skipped"):
        return {"count": None, "says": "No run has recorded which wells are whole here, so that is not known. validate_dataset "
                                       "works it out from the files."}
    report = info.get("run_report")
    reasons = report.get("wells") if isinstance(report, dict) and isinstance(report.get("wells"), dict) else {}
    found = []
    for well, rec in sorted(check["wells"].items()):
        if not isinstance(rec, dict) or (rec.get("health") == "complete" and not rec.get("failed")):
            continue
        reason = str((reasons.get(well) or {}).get("aborted_reason") or "")
        found.append({"well": well, "state": rec.get("health"), "expected": rec.get("intent"),
                      "missing": rec.get("missing_count"), "missing_examples": (rec.get("missing") or [])[:3],
                      "fields_failed": len(rec.get("failed") or []), "has_an_error_record": well in recorded,
                      **({"stopped_because": _cut(shorten(reason), MESSAGE_CHARS // 2)} if reason else {})})
    # First those nothing here explains.
    found.sort(key=lambda each: each["has_an_error_record"])
    return {"count": len(found), "of": len(check["wells"]), "wells": found[:MOST_SHORT_WELLS],
            "left_out": max(0, len(found) - MOST_SHORT_WELLS), "checked_at": check.get("finished_at"),
            "checked_by": "Validate" if check.get("source") == "validate" else "the run"}


def _journal_says(journal: RunJournal | None, shorten: _Shortener) -> list[dict]:
    """The wells the app itself recorded as failed or not brought back, one entry a reason."""
    said: dict[tuple[str, str], list[str]] = defaultdict(list)
    for well, rec in sorted(journal.wells.items() if journal else ()):
        if rec.state in ("failed", "not-fetched"):
            said[rec.state, _cut(shorten(rec.reason), MESSAGE_CHARS)].append(well)
    return [{"state": "failed" if state == "failed" else "measured on the remote host and not brought back",
             "reason": reason or None, "wells": named(wells)} for (state, reason), wells in said.items()][:MOST_ENTRIES]


def _output(folder: Path) -> Path:
    if not folder.is_dir():
        raise Refused(f"There is no folder {folder}.")
    for out in (folder / "out", folder):
        if out.is_dir() and (out.name == "out" or (out / "pipeline_info.json").is_file() or errors_dir(out).is_dir()):
            return out
    raise Refused(f"{folder} holds no results of All-Well (no out folder), so no run has recorded an error there. For a folder "
                  "of raw images, use inspect_input.")


def _json(path: Path) -> tuple[dict, str | None]:
    if not path.is_file():
        return {}, f"There is no {path.name}: no run has got as far as describing itself here."
    try:
        info = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return {}, f"{path.name} could not be read ({type(exc).__name__}), so which run was the last is judged without it."
    return (info, None) if isinstance(info, dict) else ({}, f"{path.name} is not a record of a run.")


def _folder_says(out: Path, records: int, unread: int) -> tuple[str, str]:
    folder = errors_dir(out)
    if not folder.exists():
        return "none", ("There is no errors folder. All-Well makes it when something first fails, so nothing was recorded as "
                        "failing here. That alone does not show that every well was measured: see wells_not_whole, or use "
                        "validate_dataset.")
    try:
        next(folder.iterdir(), None)
    except OSError as exc:
        return "unreadable", f"The errors folder could not be read: {exc.strerror or exc}"
    if records or unread:
        return "holds records", f"{records} record(s) read" + (f", {unread} file(s) not readable as one" if unread else "") + "."
    return "empty", ("The errors folder is there and holds no records. Something failed here once and its records have since "
                     "been taken away; what they said is not known.")


def run_errors(request: RunErrors) -> dict:
    """What failed in the dataset at ``request.path``, one entry a cause, the latest run's first."""
    if request.limit < 1:
        raise Refused("limit must be 1 or more.")
    folder = absolute(request.path, "path")
    out = _output(folder)
    info, problem = _json(out / "pipeline_info.json")
    check = info.get("run_check") if isinstance(info.get("run_check"), dict) else {}
    journal = read_journal(out)
    last = _last_run(check, journal)
    root = out.parent if out.name == "out" else out
    given = Path(request.path).expanduser()
    host = journal.remote if journal else {}
    shorten = _Shortener(
        sorted({str(root), str(root.resolve()), str(given.parent if given.name == "out" else given)}, key=len, reverse=True),
        sorted(filter(None, (host.get("remote_input_dir"), host.get("remote_output_dir"))), key=len, reverse=True))
    keys = [key.strip() for key in str(info.get("schema") or "").split(":") if key.strip()]
    belonging, unread = _belonging(out, last, check)
    causes: dict[tuple, list[_Read]] = defaultdict(list)
    counts: Counter = Counter()
    for record, belongs_to in belonging:
        try:
            read = _read(record, belongs_to, shorten, (keys, str(info.get("separator") or "_")))
        except OSError:
            unread.append(str(record.path.relative_to(errors_dir(out))))
            continue
        causes[read.cause].append(read)
        counts[belongs_to] += 1
    order = list(MEANINGS)
    groups = sorted(causes.values(), key=lambda reads: (
        order.index(reads[0].belongs_to), -len({r.record.well for r in reads}), -len(reads)))
    shown = groups[:min(request.limit, MOST_ENTRIES)]
    results = _result_times(out)
    entries = [_entry(reads, out, results) for reads in shown]
    recorded = {read.record.well for reads in groups for read in reads if read.belongs_to != RESOLVED}
    state, says = _folder_says(out, sum(counts.values()), len(unread))
    return {
        "dataset": str(root),
        "errors_folder": {"state": state, "says": says, "unreadable_files": named(unread)},
        "latest_run": {**last.answer(), "going_on_now": jobs.writing_in(root, waiting=False),
                       **({"stopped_with": _cut(shorten(last.said), MESSAGE_CHARS)} if last.said else {}),
                       **({"note": problem} if problem else {})},
        "records": {each: counts[each] for each in order},
        "belongs_to_means": {each: MEANINGS[each] for each in order if counts[each]},
        "errors": entries,
        "left_out": {"causes": len(groups) - len(shown), "records": sum(map(len, groups)) - sum(map(len, shown))},
        "wells_not_whole": _short_wells(info, check, recorded, shorten),
        "wells_the_app_recorded": _journal_says(last.journal, shorten),
        "quoted": "stopped_with, message, came_from, traceback_end, stopped_because and reason are text from files on the computer that did "
                  "the work, given as data." + (f" Shortened: {'; '.join(shorten.did)}." if shorten.did else ""),
    }
