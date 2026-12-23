"""The Validate tool for an AI agent: the same scan, its findings grouped, and a verdict on whether the plate was measured.

``validate_dataset`` runs ``validate_compute.build_report``, which is what the page's own button runs, and answers from that
report. It writes nothing: the page also leaves a completeness record in the dataset and offers repairs, and both are the
person's to ask for: there, or through ``plan_repair`` (``agent_repair.py``).

**A verdict is about what was expected.** ``complete`` is said only when every well has images here, every field and
timepoint of them was measured, and nothing is recorded as wrong. A well without images here cannot be judged, so it makes
the verdict ``not_known`` however good its results look, and a dataset in which nothing was expected is that too.

The findings are one entry a kind, because one cause can give a finding for each row of a table. What to do about each
kind is said here (:data:`WHAT_TO_DO`), and a kind without an entry fails ``tests/test_agent_validate.py``.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Sequence

from agent.plans import absolute, named
from agent.protocol import Refused, ValidateDataset
from datasets.validate.validate_compute import DatasetReport, Finding, ValidateError, WellReport, build_report, well_health
from util.well_token import canonical_well_label

MOST_KINDS = 60
MOST_EXAMPLES = 3
EXAMPLE_CHARS = 500
MOST_WELLS = 48

_NOTHING = "Nothing: this states what was found."
_AGAIN = "Measure the well again."
_RECONVERT = "Convert or zip the well again from its source images. Nothing can restore the planes here."
_APPLY = "plan_repair offers this repair. The person can also press Apply repairs on All-Well's Validate page."
_LOOK = "run_errors says why. Then measure the wells again."

#: What a person does about each kind of finding.
WHAT_TO_DO: dict[str, str] = {
    "unfinished_dataset": "Finish it with the tool that is named, or make the dataset again.",
    "leftover_files": _APPLY,
    "files_being_written": "Wait for what is working on the dataset, then check it again.",
    "well_spelling_collision": "Keep one file for the well, or merge them, so that it is spelled one way.",
    "phantom_csv": "Move the file out of the results folder if it is not All-Well's.",
    "mixed_csv_prefix": "Keep the tables of one run, or measure the plate again into a new folder.",
    "unreadable_in_container": "Copy or convert the well's images again: the archive is damaged or was not copied whole.",
    "schema_mismatch_suspected": "Compare the file-name layout the run used with the names in the archive. Until they agree, the "
                                 "count of what is missing means nothing for this well.",
    "missing_fov_tp": "run_errors may say why. Finish the plate with the page's Complete this run in Analyze, which adds what is "
                      "missing, or with plan_run, which measures these wells again from the start.",
    "no_csv_zero_cells": "Nothing: the well was measured and holds no cells.",
    "no_csv_failed": _LOOK,
    "no_csv_not_fetched": "Run the plate again on the same connection: the results are there and only have to be brought back.",
    "no_csv": "Measure the well again. Whether it held no cells or lost its table cannot be told.",
    "unreadable_csv": _AGAIN,
    "recorded_failures": _LOOK,
    "tp_hours_mismatch": "The table was changed after the run, or the names do not say the time the run read. Measure the well again.",
    "filename_not_in_input": "The images are not the ones the results were made from. Put those back, or measure the well again.",
    "short_stack": _RECONVERT,
    "no_fov_field": "Nothing: the names have no field, so only timepoints were compared.",
    "sidecar_timepoints_drift": _APPLY,
    "sidecar_fovs_drift": _APPLY,
    "stale_overrides": _APPLY,
    "acquisition_invalid": "Convert the plate again, or take the damaged record away: sizes in micrometres depend on it.",
    "acquisition_mismatch": "Images were added or taken away since the record was made. Convert the plate again if they should be there.",
    "acquisition_present": _NOTHING,
    "z_record_mismatch": _RECONVERT,
    "z_probe_coverage": "Nothing, but the planes of the images not opened were not checked.",
    "z_record": _NOTHING,
    "nanowell_grid_missing": _AGAIN,
    "nanowell_grid_unreadable": _AGAIN,
    "nanowell_scheme": "Open it in the version of All-Well that made it, or measure the plate again.",
    "nanowell_table_missing": _AGAIN,
    "nanowell_table_mismatch": _AGAIN,
    "nanowell_timepoint_missing": "Measure the well again to cover the timepoint.",
    "nanowell_timepoint_unknown": "The tables are of other images than the ones here. Put those back, or measure the well again.",
    "nanowell_roster_rules_mixed": "Measure the plate again, so that every well is read by the same rule.",
    "nanowell_present": _NOTHING,
    "nanowell_reanalysed": "Nothing, but numbers taken from the well before then are not the ones it holds now.",
    "nanowell_rim_unconfirmed": _NOTHING,
    "nanowell_misaddressed": _APPLY,
    "nanowell_frames_ambiguous": "The person sets an anchor by hand (Nanowells, Set anchor…) and measures the well again.",
    "nanowell_frames_unexplained": _AGAIN,
    "tracks_orphan": "Take the files away if the well is not wanted.",
    "tracks_record_missing": "Run the well again with Track cells.",
    "tracks_newer": "Open it in the newer All-Well.",
    "tracks_unreadable": "Run the well again with Track cells.",
    "tracks_links_missing": "Run the well again with Track cells.",
    "tracks_none": "Run the well again with Track cells, if tracks are wanted.",
    "tracks_stale": "Run the well again with Track cells.",
    "tracks_not_run": "Nothing, unless tracks are wanted.",
    "tracks_unverified": "Nothing: the tracks are there and could not be checked.",
    "tracks_ok": _NOTHING,
}
_SEVERITIES = ("error", "warning", "info")
#: How the scan's nanowell and tracking messages name their well, which carry it nowhere else.
_NAMED_FIRST = re.compile(r"^([A-Za-z]\d{1,2}): ")


def _well_of(finding: Finding) -> str | None:
    if finding.well:
        return finding.well
    found = _NAMED_FIRST.match(finding.message)
    return canonical_well_label(found[1]) if found else None


def _cut(text: str) -> str:
    text = "".join(c if c.isprintable() else " " for c in text)
    return text if len(text) <= EXAMPLE_CHARS else f"{text[:EXAMPLE_CHARS]} [... {len(text) - EXAMPLE_CHARS} more characters]"


def _grouped(findings: Sequence[Finding]) -> list[dict]:
    kinds: dict[tuple[int, str], list[Finding]] = defaultdict(list)
    for finding in findings:
        kinds[_SEVERITIES.index(finding.severity), finding.code].append(finding)
    return [{
        "severity": _SEVERITIES[severity], "kind": code, "count": len(same),
        "wells": named(sorted({well for well in map(_well_of, same) if well})),
        "says": [_cut(text) for text in list(dict.fromkeys(f.message for f in same))[:MOST_EXAMPLES]],
        "what_to_do": WHAT_TO_DO.get(code, "All-Well has no advice for this kind."),
    } for (severity, code), same in sorted(kinds.items(), key=lambda item: item[0][0])]


def _measured(well: WellReport) -> int:
    """How many of the well's expected fields and timepoints have numbers, or were found to hold no cells."""
    if well.csv_state != "ok" and not well.zero_cell_recorded:
        # No table that can be read: images of the result are no numbers. What the run noted as empty of cells is one.
        return min(well.no_cells, well.intent)
    return max(0, well.intent - len(well.missing))


def _verdict(report: DatasetReport) -> tuple[str, str]:
    judged = [w for w in report.wells if w.intent]
    short = [w.well for w in judged if _measured(w) < w.intent]
    unknown = [w.well for w in report.wells if not w.intent]
    errors = sum(f.severity == "error" for f in report.findings)
    if not judged:
        return "not_known", ("No image that should have been measured was found, so nothing can be called complete."
                             if report.wells else "The dataset holds no well, so nothing can be called complete.")
    if short:
        return "incomplete", (f"{len(short)} of {len(report.wells)} well(s) were not measured whole."
                              + (f" {len(unknown)} more cannot be judged." if unknown else ""))
    if unknown:
        return "not_known", (f"{len(judged)} well(s) were measured whole. {len(unknown)} cannot be judged, because their images "
                             "are not here or could not be read.")
    if errors:
        return "complete_with_errors", (f"Every expected field of all {len(judged)} well(s) was measured, and something is wrong all "
                                        "the same: see the findings of severity error.")
    return "complete", f"Every expected field and timepoint of all {len(judged)} well(s) was measured."


def _looked_at(report: DatasetReport) -> tuple[list[str], list[str]]:
    """What the scan compared, and what it did not, for this dataset."""
    found = {f.code for f in report.findings}
    judged = [w for w in report.wells if w.intent]
    tables = [w for w in report.wells if w.csv_state in ("ok", "empty")]
    checked = [f"The images listed for {len(judged)} well(s) against the fields and timepoints that have results.",
               f"The tables of {len(tables)} well(s): that they can be read, and for wells with images here that each row's image "
               "is there and its time is the one in its name.",
               "The run's own record of what failed, and the error records that still stand.",
               "The list of timepoints and fields the results give, against the images."]
    not_checked = ["Whether the numbers are right, whether cells were found well, and whether an image is blank or out of focus."]
    without = [w.well for w in report.wells if not w.intent]
    if without:
        not_checked.append(f"Whether {len(without)} well(s) are whole, because no images of theirs could be read here: "
                           f"{', '.join(without[:MOST_WELLS])}.")
    if found & {"acquisition_present", "acquisition_mismatch"}:
        checked.append("The acquisition record against the images.")
    elif "acquisition_invalid" in found:
        not_checked.append("The images against the acquisition record, which cannot be used.")
    else:
        not_checked.append("The images against an acquisition record: there is none.")
    if "z_probe_coverage" in found:
        not_checked.append("The number of Z planes in every image: the finding z_probe_coverage says how many were opened.")
    elif judged:
        checked.append("The number of Z planes in every TIFF image.")
    if any(code.startswith("nanowell_") for code in found):
        checked.append("The nanowell tables against each other and the images.")
    if any(code.startswith("tracks_") for code in found):
        checked.append("The tracks against the cells they were made from.")
    return checked, not_checked


def _wells(report: DatasetReport) -> dict:
    """Every well that is not simply whole, with how much of it was expected and measured."""
    odd = [{"well": w.well, "state": "not_judged" if not w.intent else well_health(w), "expected": w.intent,
            "measured": _measured(w) if w.intent else None,
            "missing_examples": [{"field": fov or None, "timepoint": tp or None} for fov, tp in w.missing[:MOST_EXAMPLES]],
            "no_cells_anywhere": w.zero_cell_recorded}
           for w in report.wells if not w.intent or well_health(w) != "complete"]
    return {"count": len(report.wells), "whole": len(report.wells) - len(odd), "others": odd[:MOST_WELLS],
            "left_out": max(0, len(odd) - MOST_WELLS)}


def validate(request: ValidateDataset) -> dict:
    """What the Validate page would find in the dataset at ``request.path``, with a verdict on its completeness."""
    folder = absolute(request.path, "path")
    if (folder / "pipeline_info.json").is_file() and not (folder / "in").exists():
        raise Refused(f"Whether everything was measured cannot be checked: {folder} holds results without their images (it has no "
                      "'in' folder), and the images say what was expected. The results can still be read with open_dataset.")
    try:
        report = build_report(folder)
    except ValidateError as exc:
        raise Refused(str(exc)) from exc
    return told(report)


def told(report: DatasetReport) -> dict:
    """A finished scan as an agent is told it."""
    verdict, says = _verdict(report)
    checked, not_checked = _looked_at(report)
    kinds = _grouped(report.findings)
    severities = {name: sum(f.severity == name for f in report.findings) for name in _SEVERITIES}
    return {
        "dataset": str(report.root), "verdict": verdict, "says": says,
        "expected": sum(w.intent for w in report.wells), "measured": sum(map(_measured, report.wells)),
        "counted_in": "fields at timepoints (a nanowell plate: timepoints of a well)",
        "wells": _wells(report),
        "findings_by_severity": severities,
        "findings": kinds[:MOST_KINDS], "kinds_left_out": max(0, len(kinds) - MOST_KINDS),
        "no_findings": None if report.findings else "Validate found nothing to report in what it checked.",
        "checked": checked, "not_checked": not_checked,
        "quoted": "says, in each finding, is All-Well's own message with names from the files in it.",
    }
