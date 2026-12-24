"""The Sample Data page for an AI agent: what there is, and plan, start and make one.

It is the page's own catalogue, downloader and preparers (``datasets/demo_data/``), with Zip Loose Folder's converter handed
in as ``datasets/tab.py`` hands it to the page. What differs is where the dataset goes. The page keeps its samples in the
app's own folder; an agent's go into a new folder the person names, so the page never clears or deletes one an agent works
with. The downloaded archive is the page's own, in the page's folder, so neither downloads what the other has.

A sample is whole once it has its answer key (``demo.json``), which the preparers write last. Its download carries on from
what an earlier one left; a folder that a killed job left half made is refused and named, since only the page may clear its
own.
"""

from __future__ import annotations

import dataclasses
import json
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from agent import jobs, links, plans
from agent.job_process import Failed, Job, Stopped
from agent.persons_files import app_folder
from agent.protocol import PlanSample, Refused, StartSample, need, read_params
from datasets.core.agent_conversion import can_be_made
from datasets.demo_data import card_compute, catalogue, make_compute
from datasets.demo_data.catalogue import SampleEntry
from datasets.demo_data.check_compute import ANSWER_KEY_NAME
from datasets.import_loose.apply import convert_to_new_destination
from util import public_data
from util.public_archives import ARCHIVES, PublicArchive
from util.schema import DEFAULT_SCHEMA, DEFAULT_SEP

#: The kind of job (``agent/job_process.py``), and of plan.
KIND = "sample"

_STAGES = {card_compute.DOWNLOADING: "Downloading", card_compute.CHECKING: "Checking the download",
           card_compute.CONVERTING: "Making the dataset", card_compute.MAKING: "Making the dataset"}


# ── what is here ────────────────────────────────────────────────────────────

def _samples_root() -> Path:
    """The page's own folder, which is the person's app's and not this worker's."""
    return app_folder() / "samples"


def _downloads() -> Path:
    return public_data.cache_dir(_samples_root() / "downloads")


def sample_of(folder: Path) -> str | None:
    """The catalogue's sample whose whole dataset is in *folder*, or ``None``."""
    try:
        said = json.loads((folder / ANSWER_KEY_NAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    name = said.get("sample") if isinstance(said, dict) else None
    return name if name in {sample.id for sample in catalogue.CATALOGUE} else None


def suggested_options(sample_id: str) -> dict | None:
    return (catalogue.entry(sample_id).preset or {}).get("execution_options")


def _places() -> dict[str, list[str]]:
    """Where each sample's whole dataset is: the page's own, and those made by an agent's jobs that are still on record."""
    made = [Path(jobs.asked(job_id)["writes"]) for job_id in jobs.every() if jobs.asked(job_id)["kind"] == KIND]
    found: dict[str, list[str]] = {sample.id: [] for sample in catalogue.CATALOGUE}
    for folder in dict.fromkeys([*(_samples_root() / sample.id for sample in catalogue.CATALOGUE), *made]):
        if (name := sample_of(folder)) is not None:
            found[name].append(str(folder))
    return found


def _archive(sample: SampleEntry) -> PublicArchive | None:
    return ARCHIVES[sample.archive] if sample.archive else None


def _bytes_here(sample: SampleEntry) -> int:
    """How much of the download is on this computer. A whole file is still checked before it is used."""
    whole, part = card_compute.archive_files(_downloads(), sample)
    archive = _archive(sample)
    return archive.size if whole.is_file() else min(part.stat().st_size, archive.size) if part.is_file() else 0


def _download(sample: SampleEntry) -> dict | None:
    """What is fetched for *sample*, from where, and what the page's own licence text and credit for it say."""
    archive = _archive(sample)
    if archive is None:
        return None
    return {"host": make_compute.host_of(sample), "address": archive.url, "from": sample.source_name,
            "bytes": archive.size, "bytes_already_here": _bytes_here(sample), "kept_in": str(_downloads())}


def _room(sample: SampleEntry) -> dict:
    """The disk the download still needs, as the downloader asks for it, and the dataset. ``None`` is not recorded."""
    archive, holds = _archive(sample), sample.holds
    left = 0 if archive is None else archive.size - _bytes_here(sample)
    return {"download_bytes": left + int(archive.size * public_data.SPACE_MARGIN) if left else 0,
            "dataset_bytes": holds and holds.dataset_bytes, "while_it_is_made_bytes": holds and holds.working_bytes}


def listing() -> dict:
    """The page's catalogue, in its order and words."""
    places = _places()
    return {"samples": [{
        "sample": sample.id, "title": sample.title, "shows": sample.exercises, "size": sample.size_text,
        "terms": sample.terms or None, "credit": sample.attribution or None, "links": [url for _label, url in sample.links],
        "download": _download(sample), "disk_needed": _room(sample), "on_this_computer": places[sample.id],
        "has_its_own_run_settings": sample.preset is not None, "they_track_cells": card_compute.tracks_cells(sample)}
        for sample in catalogue.CATALOGUE]}


# ── working a request out ───────────────────────────────────────────────────

@dataclass
class _Worked:
    sample: SampleEntry
    dest: Path
    prepare: Callable

    @property
    def beside(self) -> Path | None:
        """The folder a downloaded sample's images are unpacked in while its dataset is made: a new one of its own in it."""
        return self.dest.parent if self.sample.archive else None

    def record(self) -> dict:
        """What the plan's id is a digest of."""
        archive = _archive(self.sample)
        return {"work": KIND, "sample": self.sample.id, "destination": str(self.dest), "downloads": str(_downloads()),
                "archive": archive and dataclasses.asdict(archive), "terms": self.sample.terms}

    @property
    def id(self) -> str:
        return plans.plan_id(self.record())

    def makes(self) -> dict | None:
        holds = self.sample.holds
        if holds is None:
            return None
        return links.makes(
            self.dest, wells=dict(holds.wells), channels=list(holds.channels), timepoints=list(holds.timepoints),
            z_planes=holds.z_planes, pixel_size_um=holds.pixel_size_um, schema=DEFAULT_SCHEMA, separator=DEFAULT_SEP,
            recorded=True, sample=self.sample.id, z_step_um=holds.z_step_um)

    def answer(self) -> dict:
        sample, holds = self.sample, self.sample.holds
        return {
            "plan_id": self.id, "sample": sample.id, "title": sample.title, "shows": sample.exercises,
            "download": _download(sample), "terms": sample.terms or None, "credit": sample.attribution or None,
            "destination": str(self.dest), "disk_needed": _room(sample),
            "makes": holds and {"wells": list(holds.wells), "fields": sum(holds.wells.values()), "channels": list(holds.channels),
                                "timepoints": len(holds.timepoints), "z_planes": holds.z_planes},
            "unpacks_beside_it": self.beside is not None,
            "folders": {"reads": [], "writes": [str(p) for p in (self.dest, self.beside) if p is not None]},
            "next": "Call start_sample with this plan_id. " + _next(sample)}


def _next(sample: SampleEntry) -> str:
    """How the dataset is analysed, which is for ``plan_run``."""
    can_wait = "" if sample.holds is None else " Once start_sample has answered, it can be planned with after_job in place of path."
    if sample.preset is None:
        return "This sample has no run settings of its own: plan_run takes what the person says." + can_wait
    tracks = (" They track cells, which needs the tracking the person sets up in All-Well, or a remote host that has it: plan_run "
              "says so if it is missing.") if card_compute.tracks_cells(sample) else ""
    return ("To analyse it as All-Well suggests, call plan_run with settings {\"sample_settings\": true}: that is every setting."
            + tracks + can_wait)


def _refuse_what_is_there(sample: SampleEntry, dest: Path) -> None:
    """The preparers fill a new or an empty folder and nothing else."""
    if not dest.is_dir() or not any(dest.iterdir()):
        return
    held = sample_of(dest)
    if held == sample.id:
        raise Refused(f"{dest} already holds this sample, whole. Work with it as it is, or choose another folder for a second one.")
    left = next((job_id for job_id in jobs.every() if (begun := jobs.asked(job_id))["kind"] == KIND
                 and begun["writes"] == str(dest) and jobs.state(job_id) not in {jobs.DONE, *jobs.LIVE}), None)
    if held is None and left is not None:
        raise Refused(f"{dest} holds what job {left} left when it was ended in the middle. That is no whole dataset, and it is not "
                      "carried on from. Choose another folder; the person can delete this one.")
    raise Refused(f"{dest} already holds files. A sample is made in a new or an empty folder: choose another.")


def _refuse_without_room(sample: SampleEntry, dest: Path) -> None:
    need_of, wanted = _room(sample), {}
    for folder, n in ((_downloads(), need_of["download_bytes"]), (dest, need_of["while_it_is_made_bytes"] or 0)):
        there = next(p for p in (folder, *folder.parents) if p.exists())
        _first, asked = wanted.get(there.stat().st_dev, (there, 0))
        wanted[there.stat().st_dev] = there, asked + n
    for there, n in wanted.values():
        if (free := shutil.disk_usage(there).free) < n:
            raise Refused(f"There is not enough room for this sample: it needs {n:,} bytes on the disk of {there}, and {free:,} "
                          "are free.")


def _work_out(request: PlanSample) -> _Worked:
    need(request.sample, [sample.id for sample in catalogue.CATALOGUE], "sample")
    sample, dest = catalogue.entry(request.sample), plans.absolute(request.destination, "destination")
    prepare = make_compute.preparers(convert_to_new_destination).get(sample.id)
    if prepare is None:
        raise Refused(f"This build of All-Well cannot make the sample {sample.title!r}.")
    root = _samples_root().resolve()
    if dest == root or root in dest.parents:
        raise Refused(f"{dest} is in the folder the Sample Data page keeps its own samples in, which it clears and deletes. Choose "
                      "another folder.")
    can_be_made(dest)
    if sample.archive:
        can_be_made(dest.parent / "beside it")
    _refuse_what_is_there(sample, dest)
    _refuse_without_room(sample, dest)
    return _Worked(sample, dest, prepare)


# ── the questions, and the job ──────────────────────────────────────────────

def _refuse_if_being_made(dest: Path) -> None:
    other = jobs.writing_in(dest)
    if other:
        raise Refused(f"Job {other} is already writing to that folder. Follow it with job_status, or stop it with stop_job.", [other])


def plan(request: PlanSample) -> dict:
    """What *request* would do. Nothing is written but the note of what this plan's id stands for."""
    _refuse_if_being_made(plans.absolute(request.destination, "destination"))
    worked = _work_out(request)
    plans.remember(worked.record())
    return worked.answer()


def _checked(request: StartSample) -> _Worked:
    planned = plans.recall(request.plan_id, KIND)
    worked = _work_out(PlanSample(planned["sample"], planned["destination"]))
    if worked.id != request.plan_id:
        changed = "; ".join(plans.settings_changed(planned, worked.record()))
        raise Refused(f"What would be made is not what was planned: {changed}. Call plan_sample again and show the person the new "
                      "plan.")
    return worked


def start(request: StartSample) -> dict:
    """Begin making the sample *request* names, as a job. Without the person's approval, the checked plan and no job."""
    _refuse_if_being_made(Path(plans.recall(request.plan_id, KIND)["destination"]))
    worked = _checked(request)
    if not request.approved:
        return worked.answer()
    kept = "What had been downloaded is kept, and the same sample planned again carries on from there. " if worked.sample.archive else ""
    return jobs.start(
        KIND, dataclasses.asdict(request), writes=worked.dest, makes=worked.makes(),
        title=f"Make the sample dataset {worked.sample.title} in {worked.dest.name}",
        if_it_stops=f"There is no dataset. {kept}Call plan_sample again, with the same folder if it is still empty.")


def run(instructions: dict, job: Job) -> dict:
    """The job: download what is not here, check it, and make the dataset."""
    worked = _checked(read_params(StartSample, instructions))
    sample = worked.sample

    def stage(name: str) -> None:
        job.log(f"{_STAGES[name]}…")
        job.progress(stage=_STAGES[name], done=None, total=None, unit=None)

    try:
        make_compute.make(
            sample, dest=worked.dest, downloads=_downloads(), prepare=worked.prepare, stage=stage,
            progress=lambda done, total: job.progress(done=done, total=total, unit="bytes"), say=job.log,
            cancelled=job.stop_asked)
    except make_compute.NotMade as exc:
        raise (Stopped if exc.state == make_compute.CANCELLED else Failed)(str(exc)) from exc
    return {"summary": f"{sample.title} is a dataset now.", "folder_to_analyse": str(worked.dest), "sample": sample.id,
            "its_own_run_settings": suggested_options(sample.id), "credit": sample.attribution or None, "shortfall": None,
            "next": _next(dataclasses.replace(sample, holds=None))}
