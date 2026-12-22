"""Compare a run's per-cell CSVs with a sample dataset's answer key (``demo.json``).  Qt-free.

The answer key sits at the root of a sample dataset.  Its ``expected`` member is ``null`` for a sample that has no
known answer; otherwise it lists, per well, field and timepoint, where each nucleus is and what its mean intensity
in one channel must be::

    {"format_version": 1, "sample": "synthetic", "renderer_version": 1, "note": "",
     "expected": {"csv_prefix": "measurements", "match_radius_px": 3, "mean_channel": "GFP", "mean_rtol": 1e-6,
                  "fields": [{"well": "A01", "field": "f0", "timepoint": "t0",
                              "nuclei": [{"y": 24, "x": 24, "mean": 28007}, ...]}, ...]}}

:func:`check_result` never reports a pass for a run that did not finish or lost part of the plate, and never
reports one for a sample that has nothing to check against.
"""
from __future__ import annotations

import csv
import json
import math
from dataclasses import dataclass
from pathlib import Path

from util.csv_gz import GZ_READ_ERRORS, existing_csv, glob_csvs, open_csv_text
from util.json_write import write_json_atomic

ANSWER_KEY_NAME = "demo.json"
FORMAT_VERSION = 1

#: The outcomes of a check.  Only ``PASSED`` is a pass.
PASSED, FAILED, PARTIAL, NOT_CHECKED, NOT_RUN = "passed", "failed", "partial", "not_checked", "not_run"


@dataclass(frozen=True)
class CheckReport:
    state: str
    message: str
    details: tuple[str, ...] = ()
    found: int | None = None
    expected: int | None = None

    @property
    def passed(self) -> bool:
        return self.state == PASSED


def write_answer_key(dataset_root: str | Path, *, sample: str, expected: dict | None, note: str = "",
                     renderer_version: int | None = None) -> Path:
    """Write ``<dataset_root>/demo.json``; *expected* is ``None`` for a sample with no known answer."""
    path = Path(dataset_root) / ANSWER_KEY_NAME
    write_json_atomic(path, {"format_version": FORMAT_VERSION, "sample": sample,
                             "renderer_version": renderer_version, "note": note, "expected": expected})
    return path


def check_result(dataset_root: str | Path, output_dir: str | Path | None = None) -> CheckReport:
    """What the run in *output_dir* (default ``<dataset_root>/out``) found, against *dataset_root*'s answer key."""
    root = Path(dataset_root)
    out = Path(output_dir) if output_dir is not None else root / "out"
    key_path = root / ANSWER_KEY_NAME
    if not key_path.is_file():
        return _without_key(out, "measurements", "this sample has no answer key")
    try:
        key = json.loads(key_path.read_text(encoding="utf-8"))
        if key["format_version"] != FORMAT_VERSION:
            raise ValueError(f"format {key['format_version']!r}")
        expected = key["expected"]
        note = str(key.get("note") or "")
        if expected is None:
            return _without_key(out, "measurements", "this sample has no answer key", note)
        answers = _parse_expected(expected)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return _without_key(out, "measurements", f"the answer key could not be read ({type(exc).__name__}: {exc})")
    return _compare(out, expected, answers)


def _parse_expected(expected: dict) -> dict:
    """``{(well, field, timepoint): [(y, x, mean), ...]}``; raises on a key that states nothing to check."""
    answers = {(f["well"], f["field"], f["timepoint"]):
               [(float(n["y"]), float(n["x"]), float(n["mean"])) for n in f["nuclei"]]
               for f in expected["fields"]}
    if not any(answers.values()):
        raise ValueError("it lists no nuclei")
    float(expected["match_radius_px"]), float(expected["mean_rtol"]), str(expected["mean_channel"])
    return answers


def _run_info(out: Path) -> dict | None:
    """``pipeline_info.json``: ``None`` when there is none, ``{}`` when it cannot be read."""
    path = out / "pipeline_info.json"
    if not path.is_file():
        return None
    try:
        info = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return info if isinstance(info, dict) else {}


def _prefix(info: dict | None, fallback: str) -> str:
    """The CSV prefix the run was asked for, which a person may have changed from the sample's."""
    options = (info or {}).get("execution_options")
    return str((options or {}).get("csv_prefix") or fallback)


def _unfinished(info: dict | None) -> list[str]:
    """Why the run recorded in *info* is not a whole run, in words; empty when it is."""
    if info is None:
        return ["no run record was written"]
    block = info.get("run_check")
    if not isinstance(block, dict):
        return []
        return ["the run did not reach its end"]
    reasons = []
    if block.get("ended_early") or block.get("suspended"):
        reasons.append("the run stopped early")
    failed = {w for w, rec in ((info.get("run_report") or {}).get("wells") or {}).items() if rec.get("failed")}
    partial = {w for w, rec in (block.get("wells") or {}).items() if rec.get("health") not in (None, "complete")}
    if failed:
        reasons.append(f"some fields failed in {_join(sorted(failed))}")
    elif partial:
        reasons.append(f"{_join(sorted(partial))} did not finish")
    return reasons


def _without_key(out: Path, fallback_prefix: str, why: str, note: str = "") -> CheckReport:
    info = _run_info(out)
    if info is None and not glob_csvs(out, f"{_prefix(info, fallback_prefix)}_*"):
        return CheckReport(NOT_RUN, "Not checked: this sample has not been run yet.")
    reasons = _unfinished(info)
    if reasons:
        return CheckReport(PARTIAL, f"Ran, but not finished: {'; '.join(reasons)}.")
    if not glob_csvs(out, f"{_prefix(info, fallback_prefix)}_*"):
        return CheckReport(PARTIAL, "Ran, but not finished: the run wrote no measurements.")
    return CheckReport(NOT_CHECKED, f"Ran, but not checked: {why}.{' ' + note if note else ''}")


def _read_rows(path: Path) -> list[dict] | None:
    """The CSV's rows, or ``None`` when it cannot be read whole."""
    try:
        with open_csv_text(path) as handle:
            return list(csv.DictReader(handle))
    except (OSError, *GZ_READ_ERRORS, UnicodeDecodeError, csv.Error):
        return None


def _number(row: dict, column: str) -> float:
    try:
        return float(row.get(column) or "")
    except ValueError:
        return math.nan


def _match(nuclei: list, rows: list[dict], radius: float) -> dict[int, int]:
    """One-to-one ``{nucleus index: row index}``, the closest pairs first, none further than *radius*."""
    pairs = []
    for n, (y, x, _mean) in enumerate(nuclei):
        for r, row in enumerate(rows):
            d = math.hypot(_number(row, "shape_centroid_row") - y, _number(row, "shape_centroid_col") - x)
            if d <= radius:            # a missing centroid is NaN, which is never within reach
                pairs.append((d, n, r))
    matched: dict[int, int] = {}
    used: set[int] = set()
    for _d, n, r in sorted(pairs):
        if n not in matched and r not in used:
            matched[n] = r
            used.add(r)
    return matched


def _compare(out: Path, expected: dict, answers: dict) -> CheckReport:
    info = _run_info(out)
    prefix = _prefix(info, str(expected.get("csv_prefix") or "measurements"))
    wells = sorted({well for well, _f, _t in answers})
    total = sum(len(v) for v in answers.values())
    paths = {well: existing_csv(out / f"{prefix}_{well}.csv") for well in wells}
    if info is None and not any(paths.values()):
        return CheckReport(NOT_RUN, "Not checked: this sample has not been run yet.", expected=total)

    reasons = _unfinished(info)
    recorded = ((info or {}).get("run_check") or {}).get("wells") or {}
    rows_by_well: dict[str, list[dict]] = {}
    no_results, unreadable = [], []
    for well, path in paths.items():
        rows = _read_rows(path) if path is not None else []
        if rows is None:
            unreadable.append(well)
        elif path is None and not _ran_empty(recorded.get(well)):
            no_results.append(well)
        rows_by_well[well] = rows or []
    if no_results:
        reasons.append(f"no results for {_join(no_results)}")
    if unreadable:
        reasons.append(f"the results for {_join(unreadable)} cannot be read")

    radius, rtol = float(expected["match_radius_px"]), float(expected["mean_rtol"])
    column = f"{str(expected['mean_channel']).lower()}_mean_intensity"
    found = 0
    missed: dict[str, set[str]] = {}
    extra: dict[str, set[str]] = {}
    wrong: dict[str, set[str]] = {}
    n_extra = n_wrong = n_unmeasured = 0
    details: list[str] = []
    seen = {(well, fov, tp) for well, rows in rows_by_well.items()
            for row in rows for fov, tp in [(row.get("fov"), row.get("timepoint"))]}
    for well, fov, tp in sorted(set(answers) | seen, key=lambda k: tuple(str(p) for p in k)):
        nuclei = answers.get((well, fov, tp), [])
        rows = [r for r in rows_by_well[well] if r.get("fov") == fov and r.get("timepoint") == tp]
        matched = _match(nuclei, rows, radius)
        found += len(matched)
        where = f"{well} {fov} {tp}"
        if len(matched) < len(nuclei):
            missed.setdefault(well, set()).add(str(fov))
            details.append(f"{where}: {len(nuclei) - len(matched)} of {len(nuclei)} nuclei missed")
        if len(rows) > len(matched):
            extra.setdefault(well, set()).add(str(fov))
            n_extra += len(rows) - len(matched)
            details.append(f"{where}: {len(rows) - len(matched)} extra detection(s)")
        for n, r in matched.items():
            value = _number(rows[r], column)
            if math.isnan(value):
                n_unmeasured += 1
            elif not math.isclose(value, nuclei[n][2], rel_tol=rtol, abs_tol=0.0):
                n_wrong += 1
                wrong.setdefault(well, set()).add(str(fov))
                details.append(f"{where}: mean {value:g}, expected {nuclei[n][2]:g}")

    count = f"{found} of {total} nuclei found"
    misses = []
    if missed:
        misses.append(f"Missed in {_places(missed)}.")
    if n_extra:
        misses.append(f"{n_extra} extra detection(s) in {_places(extra)}.")
    if n_wrong:
        misses.append(f"{n_wrong} {expected['mean_channel']} mean(s) differ from the answer, in {_places(wrong)}.")
    if reasons:
        state, message = PARTIAL, f"Diagnostic not passed, the run is incomplete ({'; '.join(reasons)}): {count}."
    elif misses:
        state, message = FAILED, " ".join([f"Diagnostic failed: {count}.", *misses])
    elif n_unmeasured:
        state, message = NOT_CHECKED, (f"Ran, but not checked: {count}, but {expected['mean_channel']} was not "
                                       f"measured, so brightness could not be compared.")
    else:
        state, message = PASSED, f"Diagnostic passed: {count}."
        details = [f"A nucleus counts as found when one is detected within {radius:g} px of where it was drawn."]
    return CheckReport(state, message, tuple(details), found, total)


def _ran_empty(record) -> bool:
    """Whether the run's own record says it processed this well to the end and it simply held no cells."""
    return bool(record and record.get("no_cells") and not record.get("missing_count"))


def _join(names: list[str]) -> str:
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def _places(by_well: dict[str, set[str]]) -> str:
    """``B02 (fields 1, 3) and C04 (field 2)``: the field numbers as the filenames carry them."""
    parts = []
    for well in sorted(by_well):
        numbers = [f.lstrip("f") for f in sorted(by_well[well])]
        parts.append(f"{well} (field{'s' if len(numbers) > 1 else ''} {', '.join(numbers)})")
    return _join(parts)
