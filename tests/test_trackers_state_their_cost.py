"""A remediation tracker says what it will cost before the work starts (CLAUDE.md §6.1).

A feature once ran for over twelve hours with a tracker that offered no smaller version, no estimate and no longest
chain of dependent rows, so nothing put the cost in front of the person paying it. Every
``_Docs/Markdowns/*_TRACKER.md`` written since holds:

* a ``## Scope`` section with a ``Smallest:`` line and a ``Full:`` line, each with a wall-time estimate, and a
  ``Choice:`` line recording what the user chose;
* an ``Estimate:`` line with the expected wall time;
* rows in a table whose first column is the row id and which has a ``Depends`` column, and a ``Critical path:`` line
  naming a longest chain of dependent rows (``A1 -> A2 -> A4``), computed here from that column;
* for a row whose Item or What cell mentions a dataset, sample, archive or fixture, a ``Data checked:`` note in the
  row once it has left ``open``, saying what was measured in the data and on which date. A sample dataset was once
  downloaded, converted, given a preset and wired to a page before anyone measured that it held no nuclei to count.
"""
from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

_PREDATES = "predates the rule"

#: Trackers written before the rule, one per file with why. Delete an entry with its tracker.
EXEMPT: dict[str, str] = {
    "CELL_TRACKING_TRACKER.md": _PREDATES,
    "DESIGN_CRITIQUE_TRACKER.md": _PREDATES,
    "GRANTED_NODE_TRACKER.md": _PREDATES,
    "INFERENCE_SUBSYSTEMS_TRACKER.md": _PREDATES,
    "LOCAL_TRACKING_TRACKER.md": _PREDATES,
    "NANOWELL_IDENTITY_TRACKER.md": _PREDATES,
    "NANOWELL_TRACKER.md": _PREDATES,
    "REREAD_TRACKER.md": _PREDATES,
    "UX_REVIEW_TRACKER.md": _PREDATES,
    "WEEKLY_REVIEW_TRACKER.md": _PREDATES,
    "Z_STACK_TRACKER.md": _PREDATES,
}

_DURATION = re.compile(r"\d+(\.\d+)?\s*(minutes?|mins?|hours?|hrs?|h|days?)\b")
_ID = re.compile(r"\b[A-Z]{1,3}\d+[a-z]?\b")
_RANGE = re.compile(r"\b[A-Z]{1,3}\d+[a-z]?\s*(?:to|–|—|-|\.\.)\s*[A-Z]{1,3}\d+[a-z]?\b")


def tracker_files() -> list[Path]:
    return sorted((REPO_ROOT / "_Docs" / "Markdowns").glob("*_TRACKER.md"))


def _labelled(text: str, label: str) -> str | None:
    """The rest of the first line that starts with ``label:``, under any list marker or bold."""
    found = re.search(rf"^[ \t]*(?:[-*]\s+)?\**{label}\b[^:\n]*:\**[ \t]*(.*)$", text, re.M)
    return found[1].strip() if found else None


#: What makes a row one about data, and the note such a row carries once work on it starts.
_DATA = re.compile(r"\b(?:datasets?|samples?|archives?|fixtures?)\b", re.I)
_DATA_CHECKED = re.compile(r"\bData checked\b\**:\**\s*(?P<note>[^|]*)")
_DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
#: The first word of a State cell whose row nobody has started, or never will.
_NOT_STARTED = frozenset({"open", "todo", "declined", "removed"})


def _table(text: str) -> dict[str, dict[str, str]]:
    """``{row id: {column: cell}}`` from every table that has a ``Depends`` column."""
    rows: dict[str, dict[str, str]] = {}
    header: list[str] | None = None
    for line in text.splitlines():
        if not line.lstrip().startswith("|"):
            header = None
            continue
        cells = [c.strip() for c in re.split(r"(?<!\\)\|", line.strip().strip("|"))]
        if header is None:
            header = cells
        elif "Depends" in header and not set(cells[0]) <= set("-: ") and len(cells) > header.index("Depends"):
            rows[cells[0].strip("*` ")] = dict(zip(header, cells))
    return rows


def _rows(text: str) -> dict[str, str]:
    """``{row id: its Depends cell}``."""
    return {row: cells["Depends"] for row, cells in _table(text).items()}


def _data_problems(table: dict[str, dict[str, str]]) -> list[str]:
    """The started rows about data that do not say what was measured in it, and when."""
    problems = []
    for row, cells in table.items():
        about = " ".join(cell for column, cell in cells.items() if column.startswith(("Item", "What")))
        state = (re.findall(r"[a-z]+", cells.get("State", "").lower()) or [""])[0]
        if state in _NOT_STARTED or not _DATA.search(about):
            continue
        note = _DATA_CHECKED.search(" | ".join(cells.values()))
        if note is None:
            problems.append(f"row {row} is about data and has left 'open' with no 'Data checked:' note")
        elif not _DATE.search(note["note"]) or not re.search(r"[A-Za-z]{3}", note["note"]):
            problems.append(f"row {row}: its 'Data checked:' note must say what was measured and the date (YYYY-MM-DD)")
    return problems


def _chain_problems(rows: dict[str, str], stated: str) -> list[str]:
    problems: list[str] = []
    needs: dict[str, list[str]] = {}
    for row, cell in rows.items():
        if _RANGE.search(cell):
            problems.append(f"row {row}: its Depends cell has a range ({cell!r}); name each row id")
        needs[row] = _ID.findall(cell)
        problems += [f"row {row} depends on {d}, which is no row" for d in needs[row] if d not in rows]
    if problems:
        return problems
    longest: dict[str, list[str]] = {}

    def chain(row: str, seen: tuple[str, ...]) -> list[str]:
        if row in seen:
            raise ValueError(" -> ".join((*seen[seen.index(row):], row)))
        if row not in longest:
            longest[row] = max((chain(d, (*seen, row)) for d in needs[row]), key=len, default=[]) + [row]
        return longest[row]

    try:
        best = max((chain(row, ()) for row in rows), key=len)
    except ValueError as cycle:
        return [f"the Depends column has a cycle: {cycle}"]
    named = _ID.findall(stated)
    broken = any(a not in needs.get(b, []) for a, b in zip(named, named[1:]))
    if broken or len(named) != len(best) or any(n not in rows for n in named):
        problems.append(f"the Critical path: line says {' -> '.join(named) or 'nothing'}, but the longest chain the "
                        f"Depends column gives is {' -> '.join(best)}")
    return problems


def problems_of(text: str) -> list[str]:
    """What a tracker's *text* lacks or states wrongly; empty when it is complete."""
    problems: list[str] = []
    scope = re.search(r"^## (?:\d+[a-z]?\. )?Scope\b[^\n]*\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    if scope is None:
        problems.append("no '## Scope' section")
    else:
        for label, what in (("Smallest", "the smallest workable version"), ("Full", "the full version")):
            line = _labelled(scope[1], label)
            if line is None:
                problems.append(f"## Scope has no '{label}:' line naming {what}")
            elif not _DURATION.search(line):
                problems.append(f"## Scope's '{label}:' line has no wall-time estimate (such as '3 h')")
        if not _labelled(scope[1], "Choice"):
            problems.append("## Scope has no 'Choice:' line recording the user's choice")
    estimate = _labelled(text, "Estimate")
    if estimate is None:
        problems.append("no 'Estimate:' line")
    elif not _DURATION.search(estimate):
        problems.append("the 'Estimate:' line has no wall time (such as '6 h')")
    rows = _rows(text)
    stated = _labelled(text, "Critical path")
    if not rows:
        problems.append("no rows table with a 'Depends' column")
    if stated is None:
        problems.append("no 'Critical path:' line")
    elif rows:
        problems += _chain_problems(rows, stated)
    return problems + _data_problems(_table(text))


def test_every_tracker_states_its_cost():
    failures = [f"{path.name}: {problem}" for path in tracker_files() if path.name not in EXEMPT
                for problem in problems_of(path.read_text(encoding="utf-8"))]
    assert not failures, "trackers must state their scope and cost (CLAUDE.md §6.1):\n" + "\n".join(failures)


def test_every_exempt_tracker_still_exists():
    stale = sorted(set(EXEMPT) - {path.name for path in tracker_files()})
    assert not stale, f"delete these from EXEMPT, their trackers are gone: {', '.join(stale)}"
    assert all(EXEMPT.values()), "every exemption needs a reason"
