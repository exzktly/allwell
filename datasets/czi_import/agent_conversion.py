"""Convert CZI, asked for by an AI agent: what a conversion would do, starting one, and the job that does it.

The converter page's own planning and executor (``czi_import_compute``, ``apply``) behind three questions of the agent
worker (``allwell_agent.py``). Qt-free, so none of them builds the window. It is in this package because it is this tool's
half of the agent, as ``review/features/agent/`` is Review's; the half that knows nothing of CZI is ``agent/jobs.py``.

What differs from the page is who is asking. A person sees the form's starting values and the plate drawn from them, and
corrects what is wrong. An agent would carry a starting value through without anyone having seen it, so whatever decides
where an image goes or what is kept of it, and was not said, comes back under ``needs_an_answer``.

**A plan's id** is a digest of everything that decides what would be written: the settings as resolved against the files,
the destination, each source file's path, size and modification time, and the wells already converted that would be
written over. Starting works all of it out again, and the job does once more before it writes, so what runs is what was
approved. What each id stood for is kept in the worker's state folder, to be able to say what changed.

**Raw files are never written** (:func:`_keep_off_the_raw_files`), whoever approved what.
"""

from __future__ import annotations

import dataclasses
import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from agent import jobs, open_windows, plans
from agent.job_process import Job, Stopped
from agent.protocol import ConversionSettings, PlanConversion, Refused, StartConversion, read_params
from datasets.core.convert_marker import read_gap_notes, read_gap_record, read_gap_unreadable, refusal_before_reading
from datasets.czi_import.apply import convert_with_result
from datasets.czi_import.czi_import_compute import (
    IN_PROGRESS_MARKER,
    ConversionParams,
    ConversionPlan,
    CziImportError,
    RawFields,
    converted_wells,
    destination_problem,
    plan_conversion,
    read_source,
    resolved_params,
    resume_state,
    source_files,
)
from datasets.czi_import.metadata_readout import source_metadata_summary
from pipeline.czi_explode import CziExplodeCancelled
from pipeline.czi_set import CziSet, siblings_of
from pipeline.explode_common import planes_kept

#: The settings that say how a grid was walked. Only the person knows them, and a wrong one puts images in wrong wells
#: with every count still right.
GRID_SETTINGS = ("grid_rows", "grid_cols", "origin", "direction", "serpentine")


@dataclass
class _Worked:
    """A request worked out against the disk as it is now."""

    source: Path
    dest: Path
    params: ConversionParams
    files: list[Path]
    czi: CziSet
    questions: list[dict]
    #: ``None`` while a question is open that the plan depends on.
    plan: ConversionPlan | None = None
    writes: list[str] = field(default_factory=list)
    kept: list[str] = field(default_factory=list)
    replaced: list[str] = field(default_factory=list)
    resume_hint: str = ""

    def record(self) -> dict:
        """What the plan's id is a digest of."""
        return {"work": "conversion", "settings": _plain(self.params), "destination": str(self.dest),
                "files": plans.identities(self.files), "replaces": self.replaced}

    @property
    def id(self) -> str:
        return plans.plan_id(self.record())


def _plain(params: ConversionParams) -> dict:
    return {k: list(v) if isinstance(v, tuple) else v for k, v in dataclasses.asdict(params).items()}


# ── working a request out ───────────────────────────────────────────────────

def _params(settings: ConversionSettings) -> ConversionParams:
    """The converter's own settings, with its default wherever nothing was said."""
    said = {k: tuple(v) if isinstance(v, list) else v for k, v in dataclasses.asdict(settings).items() if v is not None}
    return ConversionParams(**said)


def _refuse_nonsense(settings: ConversionSettings, params: ConversionParams) -> None:
    given = [n for n in GRID_SETTINGS if getattr(settings, n) is not None]
    if settings.well_source == "file" and given:
        raise Refused(f"{', '.join(given)} are used only with well_source \"grid\". With \"file\" the wells come from the "
                      "files' own names.")
    # The page's own check of its boxes, given what the boxes would hold. A grid not yet described is a question.
    unsaid = [n for n in ("grid_rows", "grid_cols") if getattr(settings, n) is None]
    raw = RawFields(
        well_source="file" if unsaid else params.well_source, rows=str(params.grid_rows), cols=str(params.grid_cols),
        fovs="" if params.fovs_per_well is None else str(params.fovs_per_well),
        workers=str(params.workers) if params.workers else "", timepoint_stride=str(params.timepoint_stride),
        z_import=params.z_import or "kept", z_plane_stride=str(params.z_plane_stride))
    problems = raw.problems()
    if problems:
        raise Refused(" ".join(problems))


def _keep_off_the_raw_files(dest: Path, files: list[Path]) -> None:
    """Refuse a *dest* that is a source file, lies inside one, or is a folder that holds any, however it is spelled.

    By the identity the disk gives each folder and not by its name, because a link, a second mount and a disk that
    ignores case all give one folder two names. Both ``dest`` and the ``in`` folder inside it are judged, since the
    archives go into the second and it can be a link. A new folder beside the source files is allowed, as it is in the
    app: nothing written there can fall on one of them.
    """
    raw, holders = set(), set()
    for file in files:
        raw.add(plans.file_id(file))
        for spelling in {file, file.resolve()}:
            holders |= {plans.file_id(folder) for folder in spelling.parents}
    for place in (dest, (dest / "in").resolve()):
        if place.exists() and plans.file_id(place) in holders:
            raise Refused(f"{place} holds the source files. Raw files are never written over, so choose a new folder "
                          "for the dataset.")
        if any(p.exists() and plans.file_id(p) in raw for p in (place, *place.parents)):
            raise Refused(f"{place} is a source file, or inside one. Raw files are never written over, so choose a new "
                          "folder for the dataset.")


def _can_be_made(dest: Path) -> None:
    there = next(p for p in (dest, *dest.parents) if p.exists())
    if not there.is_dir():
        raise Refused(f"{dest} cannot be made: {there} is a file.")
    if not os.access(there, os.W_OK):
        raise Refused(f"{dest} cannot be written: this computer does not let All-Well write in {there}.")


def _disagreement(worked: _Worked) -> dict | None:
    """The question that settles files which cannot be one plate, or ``None`` when the fault is in a file itself."""
    czi = worked.czi
    if len(czi.layouts) < 2 or any(lay.validation_report(p.name) for p, lay in zip(czi.files, czi.layouts)):
        return None
    projected = dataclasses.replace(worked.params, z_import="max_projection")
    if not read_source(worked.source, projected).problem:
        return plans.question(["z_import"], czi.problem, ["max_projection"])
    return plans.question(["source"], czi.problem + " To convert one of them, or a folder holding only files that agree, "
                                                    "give that as the source.")


def _which_file(worked: _Worked) -> str:
    """The file a problem is about, when there are several and it does not say. The sound ones are remembered by now."""
    if len(worked.files) < 2 or any(p.name in worked.czi.problem for p in worked.files):
        return ""
    alone = dataclasses.replace(worked.params, use_folder=False)
    return next((f"{p.name}: " for p in worked.files if read_source(p, alone).problem), "")


def _wells_question(settings: ConversionSettings, czi: CziSet, params: ConversionParams) -> dict | None:
    if settings.well_source == "file":
        if czi.scene_well_groups():
            return None
        try:
            plan_conversion(czi, params)
        except CziImportError as exc:
            return plans.question(["well_source", *GRID_SETTINGS], str(exc))
    unsaid = [n for n in GRID_SETTINGS if getattr(settings, n) is None]
    if not unsaid:
        return None
    return plans.question(unsaid, (
        "The images are laid over a grid of wells in the order they were taken. Ask the person how the plate was scanned: "
        "how many rows and columns of wells, which well it began at (origin), whether it went along rows or down columns "
        "(direction), and whether every second line ran backwards (serpentine)."))


def _work_out(request: PlanConversion | StartConversion) -> _Worked:
    settings = request.settings
    source, dest = plans.absolute(request.source, "source"), plans.absolute(request.destination, "destination")
    params = _params(settings)
    _refuse_nonsense(settings, params)
    files = source_files(source, params)
    if not files:
        raise Refused(f"{source} is not a .czi file, nor a folder with any in it."
                      if source.exists() else f"{source} does not exist.")
    # Every .czi beside a chosen file too: raw files are protected whether or not this conversion reads them.
    _keep_off_the_raw_files(dest, sorted({*files, *siblings_of(source)}))
    _can_be_made(dest)

    worked = _Worked(source, dest, params, files, read_source(source, params), [])
    beside = [] if source.is_dir() else siblings_of(source)
    if settings.use_folder is None and len(beside) > 1:
        worked.questions.append(plans.question(
            ["use_folder"], f"{len(beside)} .czi files are in this file's folder. The microscope software can write one "
            "plate as one file per well. Convert them all as one plate (true), or only this file (false)?", [True, False]))
    czi = worked.czi
    if czi.problem:
        disagreement = _disagreement(worked)
        if disagreement is None:
            raise Refused(_which_file(worked) + czi.problem)
        worked.questions.append(disagreement)
    else:
        wells = _wells_question(settings, czi, params)
        if wells:
            worked.questions.append(wells)
        depth = max(lay.size_z for lay in czi.layouts)
        if depth <= 1 and (params.z_plane_stride > 1 or params.z_plane_indices):
            raise Refused("z_plane_stride and z_plane_indices choose among Z planes, and these files hold one plane.")
        if depth > 1 and settings.z_import is None:
            worked.questions.append(plans.question(["z_import"], (
                f"The files hold stacks of {depth} Z planes. Keep every plane (\"kept\", about {depth} times the size), or "
                "one image per stack, the brightest value at each pixel (\"max_projection\")?"),
                ["kept", "max_projection"]))
        worked.params = resolved_params(params, czi)
        if not wells:
            try:
                worked.plan = plan_conversion(czi, worked.params)
            except CziImportError as exc:
                raise Refused(str(exc)) from exc
    _look_at_the_destination(worked)
    return worked


def _look_at_the_destination(worked: _Worked) -> None:
    dest, source, params = worked.dest, worked.source, worked.params
    if worked.questions:
        # An earlier conversion there is recognised by its settings, which are not settled yet.
        problem = refusal_before_reading(dest, IN_PROGRESS_MARKER)
    else:
        problem = destination_problem(dest, source, params)
    if problem:
        raise Refused(f"{dest}: {problem}")
    if worked.plan is None:
        return
    worked.writes = worked.plan.selected_wells or worked.plan.well_labels
    there = set(converted_wells(dest)).intersection(worked.writes)
    if worked.questions or not there:
        return
    state = resume_state(dest, source, params)
    worked.resume_hint = state.hint()
    already = [well for well in worked.writes if well in there]
    if state.resumable:
        worked.kept = already
    else:
        worked.replaced = already


# ── the answer ──────────────────────────────────────────────────────────────

def _image_bytes(czi: CziSet, params: ConversionParams) -> int:
    """The bytes of one field at one timepoint: one image per channel, stored as it is, uncompressed."""
    layout = czi.layout
    planes = 0
    for index in range(layout.size_c):
        depth = layout.z_planes_by_channel.get(index, 1)
        if params.z_import == "max_projection" or depth <= 1:
            planes += 1
        else:
            kept = planes_kept(max(lay.size_z for lay in czi.layouts), params.z_plane_stride, params.z_plane_indices)
            planes += depth if kept is None else sum(i < depth for i in kept)
    return planes * layout.width * layout.height * np.dtype(layout.dtype).itemsize


def _would_write(worked: _Worked) -> dict:
    plan = worked.plan
    writing = [well for well in worked.writes if well not in worked.kept]
    fields = sum(n for well, n in zip(plan.well_labels, plan.field_counts) if well in writing)
    there = next(p for p in (worked.dest, *worked.dest.parents) if p.exists())
    return {"wells": writing, "images": fields * plan.n_timepoints * len(plan.channels),
            "about_bytes": fields * plan.n_timepoints * _image_bytes(worked.czi, worked.params),
            "free_bytes": shutil.disk_usage(there).free, "keeps_wells": worked.kept, "replaces_wells": worked.replaced}


def _holds(dest: Path) -> dict:
    names = sorted(p.name for p in dest.iterdir()) if dest.is_dir() else []
    return {"path": str(dest), "exists": dest.exists(), "holds": plans.named(names),
            "converted_wells": converted_wells(dest)}


def _warnings(worked: _Worked, would: dict | None) -> list[str]:
    czi, plan = worked.czi, worked.plan
    said = [czi.timepoint_note, czi.shortfall_note, plan.uneven_note if plan else "", worked.resume_hint,
            *open_windows.warnings(worked.dest, worked.dest / "out")]
    short = sum(lay.short_stacks for lay in czi.layouts)
    if short:
        said.append(f"{short} stack(s) hold fewer Z planes than their channel does elsewhere. They are converted from the "
                    "planes they have.")
    if would and would["about_bytes"] > would["free_bytes"]:
        said.append("There is not enough free space at the destination for this conversion.")
    if worked.replaced:
        said.append(f"{len(worked.replaced)} well(s) this conversion made before are written again: "
                    f"{', '.join(worked.replaced)}.")
    return [text for text in said if text]


def _answer(worked: _Worked) -> dict:
    czi, plan = worked.czi, worked.plan
    readable = not czi.problem
    # What a run would do is stated only once nothing is open: worked out from a starting value, it would read as decided.
    settled = None if worked.questions else plan
    would = _would_write(worked) if settled else None
    return {
        "plan_id": None if worked.questions else worked.id,
        "needs_an_answer": worked.questions,
        "source": {"path": str(worked.source), "files": plans.named([p.name for p in czi.files]),
                   "bytes": sum(p.stat().st_size for p in czi.files)},
        "found": {
            "wells": plan.well_labels if plan else czi.wells_from_files(),
            "wells_named_by": None if plan is None else "the files" if plan.from_file else "the grid",
            "fields_per_well": dict(zip(plan.well_labels, plan.field_counts)) if plan else {},
            "channels": list(czi.layout.channel_names), "timepoints": list(czi.timepoint_tokens),
            "z_planes": max(lay.size_z for lay in czi.layouts), "image_px": [czi.layout.width, czi.layout.height],
            "metadata": source_metadata_summary(czi)} if readable else None,
        "settings": _plain(worked.params) if settled else None,
        "summary": plan.summary() if settled else None,
        "timepoints_kept": plan.timepoint_tokens if settled else None,
        "destination": _holds(worked.dest),
        "would_write": would,
        "warnings": _warnings(worked, would),
    }


def _what_changed(was: dict, now: dict) -> str:
    """Why a start's own record is not the planned one, by name."""
    said = plans.settings_changed(was["settings"], now["settings"])
    if was["destination"] != now["destination"]:
        said.append(f"the destination was {was['destination']} and is {now['destination']}")
    said += plans.files_changed(was["files"], now["files"])
    if was["replaces"] != now["replaces"]:
        said.append("the converted wells it would write over were "
                    f"{', '.join(was['replaces']) or 'none'} and are {', '.join(now['replaces']) or 'none'}")
    return f"What would be converted is not what was planned: {'; '.join(said)}."


# ── the three questions ─────────────────────────────────────────────────────

def plan(request: PlanConversion) -> dict:
    """What *request* would do. Nothing is written but the note of what this plan's id stands for."""
    worked = _work_out(request)
    if not worked.questions:
        plans.remember(worked.record())
    return _answer(worked)


def _checked(request: StartConversion) -> _Worked:
    worked = _work_out(request)
    plans.refuse_open_questions(worked.questions, "conversion", "plan_conversion")
    if worked.id != request.plan_id:
        changed = _what_changed(plans.recall(request.plan_id, "conversion"), worked.record())
        raise Refused(f"{changed} Call plan_conversion again and show the person the new plan.")
    return worked


def start(request: StartConversion) -> dict:
    """Begin the conversion *request* names, as a job. Without the person's approval, the checked plan and no job."""
    worked = _checked(request)
    if not request.approved:
        return _answer(worked)
    n = len(worked.writes)
    return jobs.start(
        "conversion", dataclasses.asdict(request), writes=worked.dest, makes=_makes(worked),
        title=f"Convert {n} well{'' if n == 1 else 's'} from {worked.source.name} into {worked.dest.name}",
        if_it_stops="The wells already converted are whole and are kept. Call plan_conversion with the same settings and "
                    "destination and start again: it converts the rest.")


def _makes(worked: _Worked) -> dict:
    """What the dataset will hold, for an analysis planned before it is there (``analyze/agent_run.py``)."""
    plan, layouts = worked.plan, worked.czi.layouts
    sizes = {lay.pixel_size_um["x"] for lay in layouts}
    planes = max(lay.size_z for lay in layouts)
    if worked.params.z_import == "max_projection":
        planes = 1
    elif planes > 1:
        kept = planes_kept(planes, worked.params.z_plane_stride, worked.params.z_plane_indices)
        planes = planes if kept is None else len(kept)
    fields = dict(zip(plan.well_labels, plan.field_counts))
    return {"wells": {well: fields[well] for well in worked.writes}, "channels": list(plan.channels),
            "timepoints": list(plan.timepoint_tokens), "z_planes": planes,
            "pixel_size_um": sizes.pop() if len(sizes) == 1 else None}


def run(instructions: dict, job: Job) -> dict:
    """The job: convert, and answer with what was made and what is short."""
    job.progress(stage="Reading the source files")
    worked = _checked(read_params(StartConversion, instructions))
    finished = set(worked.kept)
    job.progress(done=len(finished), total=len(worked.writes), unit="wells")

    def well_progress(well: str, done: int, total: int) -> None:
        if done >= total and well not in finished:
            finished.add(well)
            job.progress(done=len(finished))

    try:
        summary, result = convert_with_result(
            worked.source, worked.dest, worked.params, log=job.log, is_cancelled=job.stop_asked,
            progress=lambda done, total: job.progress(stage=f"{done} of {total} images"), well_progress=well_progress,
            status=lambda text: job.progress(stage=text))
    except CziExplodeCancelled as exc:
        raise Stopped from exc
    except (CziImportError, ValueError) as exc:
        # What the page shows as an answer and not as a crash (``controller.CZI_CONVERTER.refusals``).
        raise Refused(str(exc)) from exc
    job.log(summary)
    return {
        "summary": summary, "folder_to_analyse": str(worked.dest), "channel_tokens": result.channels,
        "timepoints": result.timepoints, "wells": result.wells, "wells_kept": result.wells_resumed,
        "images_written": result.images_written, "shortfall": _shortfall(worked.dest, result)}


def _shortfall(dest: Path, result) -> dict | None:
    """What the dataset is short of, wells an earlier run converted included, or ``None`` when it is whole."""
    missing = {**read_gap_record(dest), **result.images_missing}
    # A stack short of planes has a line here as well.
    notes = {**read_gap_notes(dest), **result.gap_notes}
    if not (missing or notes):
        return None
    lines = [f"{well}: {line}" for well in sorted(notes) for line in notes[well]]
    return {"images_missing": missing, "of_those_unreadable": {**read_gap_unreadable(dest), **result.images_unreadable},
            "stacks_short_of_planes": result.z_short, "details": plans.named(lines)}
