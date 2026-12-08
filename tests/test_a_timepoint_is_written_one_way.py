"""Every timepoint the interface writes is written one way: ``"24 h"`` (UX review U10, the user's choice).

Pages wrote the same timepoint ``"0 h"``, ``"0"``, ``"0h"`` and ``"0.0"``, each formatting it where it drew it: an
Image Table facet ``"T:0h"``, a Scatter legend ``"t=24h"``, a Cell Browser tooltip ``"t=24h"``, a list of keys as the
bare keys. ``util.timepoint.hours_label`` / ``label`` are the one spelling, and this guard finds the hand-written
forms: an f-string that puts an ``h`` straight after a value (``f"{t:g}h"``, ``f"{t} h"``) or a ``T:`` / ``t=`` /
``t = `` straight before one, and the same prefix joined to a value with ``+``. An axis titled *Time (h)* keeps bare numbers on its ticks, so tick labels are not words here.

A site that writes something other than a timepoint this way (a duration, ``"3 h 05 m"``) is exempt by name below,
with its reason.
"""

from __future__ import annotations

import ast
import re

from tests._design_scan import count_sites
from tests._repo_scan import python_sources, rel

#: The value-then-``h`` and ``T:`` / ``t=``-then-value shapes.
_AFTER = re.compile(r"^ ?h\b")
_BEFORE = re.compile(r"(?:\bT:|\bt ?= ?)$")

#: Where timepoints are shown: Review, and the Datasets tools' own lines. Analyze, ``services/`` and the pipeline
#: write durations ("3 h 05 m", "time limit 4 h") and the filename tokens a timepoint is stored as ("24h"), neither
#: of which is a timepoint written for a reader.
ROOTS = ("review/", "datasets/")

#: ``path::function`` → why that site's ``…h`` is not a timepoint written for a reader.
from tests._track_build import keep  # noqa: E402

EXEMPT = {
    "review/features/home/collect.py::_duration": "a run's duration (\"3 h 05 m\"), not a timepoint",
    "review/features/export/service.py::export_heatmap_data": "a filename's tag (\"_t24h\"), not text",
    "review/features/export/service.py::export_distribution_data": "a filename's tag (\"_t24h\"), not text",
    "review/features/export/controls.py::time_summary": "a rate, hours per timepoint (\"4h/tp\"), not a timepoint",
    "review/features/nanowell/summary_compute.py::names_its_hours":
        "compares a run's own timepoint name against the forms it may take, to decide whether to add the hours",
    "datasets/concatenate/concatenate_compute.py::render_timepoint":
        "writes the filename token a timepoint is stored under, in the dataset's own format",
    "datasets/concatenate/concatenate_compute.py::format_gap": "a gap between datasets, a duration (\"2h 30m\")",
    "datasets/watch_folder/worker.py::_watch": "how long the watch waited, a duration",
    "review/features/tracking/caption_compute.py::length_text":
        "the shortest track's length, a duration (\"2.0 h\"), not a timepoint",
    "review/features/stats/_report.py::dunnett_lines": "a t-test's statistic (\"t = 2.1043\"), not a timepoint",
}

EXEMPT = keep(EXEMPT, tracking=lambda site: site.startswith("review/features/tracking/"))   # row J14


def _function_of(tree: ast.Module) -> dict[int, str]:
    owner: dict[int, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for inner in ast.walk(node):
                owner.setdefault(id(inner), node.name)
    return owner


def _written_by_hand(fstring: ast.JoinedStr) -> bool:
    parts = fstring.values
    for i, part in enumerate(parts):
        if not isinstance(part, ast.FormattedValue):
            continue
        after = parts[i + 1] if i + 1 < len(parts) else None
        before = parts[i - 1] if i > 0 else None
        if isinstance(after, ast.Constant) and isinstance(after.value, str) and _AFTER.match(after.value):
            return True
        if isinstance(before, ast.Constant) and isinstance(before.value, str) and _BEFORE.search(before.value):
            return True
    return False


def _joined_by_hand(node: ast.BinOp) -> bool:
    """``" t=" + ", ".join(…)``: the same shape built with ``+`` rather than inside an f-string."""
    left = node.left
    return (isinstance(node.op, ast.Add) and isinstance(left, ast.Constant) and isinstance(left.value, str)
            and bool(_BEFORE.search(left.value)))


def find(path: str, tree: ast.Module):
    if not any(f"/{root}" in f"/{path}" for root in ROOTS):
        return
    owner = _function_of(tree)
    for node in ast.walk(tree):
        if (isinstance(node, ast.JoinedStr) and _written_by_hand(node)) or (
                isinstance(node, ast.BinOp) and _joined_by_hand(node)):
            if f"{path}::{owner.get(id(node), '')}" in EXEMPT:
                continue
            yield node


def _seen():
    return count_sites(find, list(python_sources()), rel)


def test_a_timepoint_is_written_by_util_timepoint():
    seen = _seen()
    assert not seen, ('write a timepoint with util.timepoint.hours_label / label ("24 h"), not by hand:\n  '
                      + "\n  ".join(f"{path}: {n}" for path, n in sorted(seen.items())))


def test_the_exemptions_name_real_sites():
    from tests._repo_scan import REPO_ROOT, parse_source

    for site in EXEMPT:
        path, function = site.split("::")
        tree = parse_source(REPO_ROOT / path)
        assert any(isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == function
                   for n in ast.walk(tree)), f"{site} is exempt but no such function exists"


def test_the_shapes_it_reads():
    def flagged(src: str) -> bool:
        return any((isinstance(n, ast.JoinedStr) and _written_by_hand(n)) or (isinstance(n, ast.BinOp)
                   and _joined_by_hand(n)) for n in ast.walk(ast.parse(src)))

    assert flagged('f"{t:g}h"') and flagged('f"{t:g} h"') and flagged('f"T:{tp}"') and flagged('f"(t={tp}h)"')
    # The two that slipped past the first version: spaces round the "=", and the clause built with "+".
    assert flagged('f"{name} — t = {when}"') and flagged('" t=" + ", ".join(ts)')
    assert not flagged('f"{a} = {b}"') and not flagged('"count=" + str(n)')
    assert not flagged('f"{n} hits"') and not flagged('f"{w} has"') and not flagged('f"FOV:{fov}"')
