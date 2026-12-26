"""Validate's repairs for an AI agent: what they are here, the approved repair, and the scan after it.

``apply.apply_repairs`` is what the page's *Apply repairs* runs, and it applies whatever its report flags. What each of its
steps writes decides what an agent may ask for:

* the lists of timepoints and fields in ``out/pipeline_info.json``, set to what the images say;
* ``out/cell_overrides.json``, from which exclusions made on an earlier segmentation are dropped;
* the nanowell and cell tables of ``out``, in which a timepoint's nanowell addresses are renamed. The originals are kept;
* leftover ``__aw_tmp_*`` files, removed from ``out`` and from ``in``. None is an image, but ``in`` is the folder of raw
  images, so an agent's repair leaves those of ``in`` where they are (``raw_folder=False``) and names them.

No step writes to a raw archive or renames an image. All of them write what an All-Well window keeps its own copy of, so
like the other saves a repair is refused while one has the dataset open.
"""

from __future__ import annotations

from agent import open_windows, plans
from agent.job_process import Failed, Job, Stopped
from agent.protocol import PlanRepair, Refused
from agent.unfinished import refuse_unfinished_copy
from datasets.core.agent_change import Change, files_of, listed
from datasets.validate.agent_validate import told
from datasets.validate.apply import apply_repairs
from datasets.validate.nanowell_relabel import BACKUP_DIRNAME
from datasets.validate.record import write_record
from datasets.validate.validate_compute import DatasetReport, ValidateError, build_report
from util.aw_safe import swallowed


def _repair(name: str, writes: list[str], does: str) -> dict:
    return {"repair": name, "writes": writes, "does": does}


def _repairs(report: DatasetReport) -> list[dict]:
    """What would be applied, each with the files it writes."""
    found = []
    for word, stale, missing in (
            ("timepoints", report.stale_available_timepoints, report.missing_available_timepoints),
            ("fields", report.stale_available_fovs, report.missing_available_fovs)):
        if stale or missing:
            changes = [f"{verb} {listed(names)}" for verb, names in (("takes out", stale), ("adds", missing)) if names]
            found.append(_repair(f"list_of_{word}", ["out/pipeline_info.json"], (
                f"Sets the dataset's list of {word} to what its images hold: {' and '.join(changes)}.")))
    if report.stale_override_count:
        found.append(_repair("stale_exclusions", ["out/cell_overrides.json"], (
            f"Drops {report.stale_override_count} saved inclusion or exclusion(s) of cells that were made on an earlier "
            "segmentation. All-Well no longer applies them. This cannot be undone.")))
    if report.misaddressed_nanowell_wells:
        wells = report.misaddressed_nanowell_wells
        found.append(_repair("nanowell_addresses", ["out/nanowells/", f"the measurement tables of {', '.join(wells)}"], (
            f"Renames the nanowells of timepoints that were addressed in another frame, in {len(wells)} well(s): "
            f"{listed(wells)}. No measured value changes. The originals are kept in out/nanowells/{BACKUP_DIRNAME}/.")))
    return found


class Repair(Change):
    TOOL, NAME, PLAN_METHOD = "repair", "Validate & Repair", "plan_repair"
    IF_IT_STOPS = ("The raw images are as they were, and each file is replaced whole or not at all. validate_dataset says how the "
                   "dataset is now. Then plan the repair again: it does what is left to do.")

    def __init__(self, request: PlanRepair) -> None:
        super().__init__(request)
        self.dataset = self.writes = plans.absolute(request.path, "path")
        self.reads = [self.dataset]

    def work_out(self, *, running: bool) -> None:
        if not running:             # the job itself is the one that is writing
            self.refuse_if_written(self.dataset)
        refuse_unfinished_copy(self.dataset)
        self.report = self._scan()
        self.repairs = _repairs(self.report)
        results = [name for name in self.report.leftover_files if name.startswith("out/")]
        self.left_alone = [name.partition("/")[2] for name in self.report.leftover_files if name not in results]
        if results:
            self.repairs.append(_repair("leftover_files", results, (
                f"Removes {len(results)} unfinished file(s) that a killed process left in out: "
                f"{listed(name.partition('/')[2] for name in results)}.")))

    def _scan(self) -> DatasetReport:
        try:
            return build_report(self.dataset)
        except ValidateError as exc:
            raise Refused(str(exc)) from exc

    def record(self) -> dict:
        return self.identity(files_of(self.dataset), {r["repair"]: r["does"] for r in self.repairs})

    def before_starting(self) -> None:
        open_windows.refuse_if_open(self.dataset)

    def title(self) -> str:
        return f"Repair the records of {self.dataset.name}"

    def answer(self) -> dict:
        found = told(self.report)
        warnings = open_windows.warnings(self.dataset, self.dataset / "out")
        if warnings:
            warnings.append("start_dataset_change is refused until that window is closed or shows another dataset.")
        not_offered = ["Measuring what is missing: that is plan_run and start_run, or \"Complete this run in Analyze\" on the "
                       "Validate page."]
        if self.left_alone:
            not_offered.append(f"Removing {len(self.left_alone)} unfinished file(s) from the folder of raw images, in: "
                               f"{listed(self.left_alone)}. The person's own Apply repairs removes them.")
        return {"plan_id": self.plan_id() if self.repairs else None, "needs_an_answer": [], "tool": self.TOOL,
                "dataset": str(self.dataset), "summary": f"{len(self.repairs)} repair(s)" if self.repairs else "nothing to repair",
                "repairs": self.repairs, "found": found, "not_offered": not_offered, "folders": self.folders(),
                "warnings": warnings}

    def carry_out(self, job: Job) -> dict:
        if job.stop_asked():
            raise Stopped("It was stopped before it changed anything.")
        before = plans.identities(files_of(self.dataset))
        job.progress(stage="Repairing")
        try:
            done = apply_repairs(self.dataset, self.report, job.log, raw_folder=False)
            job.progress(stage="Scanning the dataset again")
            after = self._scan()
            write_record(after)
        except (Refused, OSError, ValueError) as exc:
            swallowed("repair for an agent")
            changed = plans.files_changed(before, plans.identities(files_of(self.dataset)))
            raise Failed(f"The repair did not finish: {exc}", {"dataset": str(self.dataset), "changed_files": changed}) from exc
        left = _repairs(after)
        return {"summary": done.summary, "dataset": str(self.dataset),
                "changed_files": plans.files_changed(before, plans.identities(files_of(self.dataset))),
                "found_now": told(after), "next": "Open the dataset again with open_dataset to work with it as it is now.",
                "shortfall": " ".join(f"Still to be repaired: {r['does']}" for r in left) or None}
