"""Converting files into a dataset, asked for by an AI agent: which converter a source is for, and plan, start and run.

One pair of requests serves every format, because the person says "convert this folder" and not which of the pane's pages
does it. What the source is comes from its files; where they leave a choice (a folder of two formats, a TIFF that may be
one image or a whole packed scan) that is a question like any other, answered with ``format``. The converters' own halves
are ``<tool>/agent_conversion.py`` and what they share is ``core/agent_conversion.py``.

The Datasets tools an agent is not offered are listed, each with its reason, in ``tests/test_agent_dataset_tools.py``.
"""

from __future__ import annotations

import dataclasses
import threading
from pathlib import Path

from agent import app_jobs, jobs, plans
from agent.job_process import Job
from agent.protocol import ConversionSettings, ListConversionSettings, PlanConversion, Refused, StartConversion, read_params
from datasets.core.agent_conversion import Conversion, ending, keep_off_the_raw_files
from datasets.core.agent_settings import in_force, settings_of
from datasets.czi_import.agent_conversion import CziConversion
from datasets.import_loose.agent_conversion import LooseConversion
from datasets.nd2_import.agent_conversion import Nd2Conversion
from datasets.ome_import.agent_conversion import OmeConversion

CONVERTERS: dict[str, type[Conversion]] = {
    c.FORMAT: c for c in (CziConversion, Nd2Conversion, OmeConversion, LooseConversion)}
_OME_SUFFIXES = (".ome.tif", ".ome.tiff")
_SUFFIXES = {"czi": (".czi",), "nd2": (".nd2",), "ome_tiff": _OME_SUFFIXES, "loose_images": (".tif", ".tiff")}
_CALLED = {"czi": "CZI", "nd2": "ND2", "ome_tiff": "OME-TIFF", "loose_images": "TIFF"}


# ── what the source is ──────────────────────────────────────────────────────

def _of_name(name: str) -> str | None:
    """The format a file's name says it is. An OME-TIFF's ends as any TIFF's does, so it is asked after first."""
    return next((kind for kind, suffixes in _SUFFIXES.items() if name.lower().endswith(suffixes)), None)


def _of_file(source: Path, said: str | None) -> tuple[str | None, dict | None]:
    kind = _of_name(source.name)
    if kind is None:
        raise Refused(f"{source} is not a file All-Well converts: it reads CZI, ND2 and OME-TIFF files, and folders of TIFF "
                      "images.")
    if said == "loose_images":
        raise Refused("Loose images are converted by the folder: give the folder that holds them as the source.")
    if kind != "loose_images":
        if said not in (None, kind):
            raise Refused(f"{source.name} is a file of the format \"{kind}\", not \"{said}\".")
        return kind, None
    if said not in (None, "ome_tiff"):
        raise Refused(f"{source.name} is a TIFF file, so its format is \"ome_tiff\", not \"{said}\".")
    beside = len(ending(source.parent, _SUFFIXES["loose_images"]))
    if said is None and beside > 1:
        return None, plans.question(["source", "format"], (
            f"{source.name} is one of {beside} TIFF files in its folder. If each of them is one image of a plate, give the "
            "folder as the source. If this file alone holds a whole scan, give format \"ome_tiff\"."), ["ome_tiff"])
    return "ome_tiff", None


def _of_folder(source: Path, said: str | None) -> tuple[str | None, dict | None]:
    kinds: dict[str, int] = {}
    for path in ending(source, sum(_SUFFIXES.values(), ())):
        kind = _of_name(path.name)
        kinds[kind] = kinds.get(kind, 0) + 1
    if said:
        fits = {"ome_tiff", "loose_images"} & set(kinds) if said in ("ome_tiff", "loose_images") else {said} & set(kinds)
        if not fits:
            raise Refused(f"{source} holds no {_CALLED[said]} file directly in it.")
        return said, None
    if not kinds:
        if any(source.iterdir()):
            raise Refused(f"{source} holds nothing All-Well converts: no CZI, ND2 or TIFF file lies directly in it. Folders "
                          "inside it are not looked into; give the one that holds the images.")
        raise Refused(f"{source} is empty.")
    holds = " and ".join(f"{count} {_CALLED[kind]} file(s)" for kind, count in kinds.items())
    if len(kinds) > 1:
        return None, plans.question(["format"], (
            f"{source} holds {holds}, and a conversion reads one kind. Which are the images of this plate? The others are "
            "left out." + (" \"loose_images\" takes every TIFF file as one image each, the OME-TIFF files too."
                           if {"ome_tiff", "loose_images"} <= set(kinds) else "")), list(kinds))
    (kind, count), = kinds.items()
    if kind == "ome_tiff" and count > 1:
        return None, plans.question(["source", "format"], (
            f"{source} holds {count} OME-TIFF files. If one of them holds the scan, or they are one set of files, give that "
            "file (of a set, any one) as the source. If each is one image, named by its well, give format "
            "\"loose_images\"."), ["loose_images"])
    if kind == "loose_images" and count == 1:
        return None, plans.question(["format"], (
            f"{source} holds one TIFF file. Does it hold a whole scan (\"ome_tiff\"), or is it one image named by its well "
            "(\"loose_images\")?"), ["ome_tiff", "loose_images"])
    return kind, None


class _Undecided(Conversion):
    """A source whose format is a question. Nothing in it is read, and the destination is judged all the same."""

    FORMAT, NOUN, SETTINGS = None, "files of a kind not settled yet", frozenset(
        f.name for f in dataclasses.fields(ConversionSettings))

    def __init__(self, source: Path, dest: Path, settings: ConversionSettings, question: dict) -> None:
        super().__init__(source, dest, settings)
        self.questions = [question]

    def work_out(self) -> None:
        folder = self.source if self.source.is_dir() else self.source.parent
        every = ending(folder, sum(_SUFFIXES.values(), ()))
        self.files = every if self.source.is_dir() else [self.source]
        self.beside = every
        self.keep_clear()

    def found(self) -> None:
        return None

    def notes(self) -> list[str]:
        return []

    def page(self) -> dict:
        return {}               # which page's controls these are is what is asked

    # Asked of a plan with nothing open, which this never is.
    summary = timepoints = size_of = makes = convert = None


def _read(request: PlanConversion | StartConversion | ListConversionSettings) -> Conversion:
    settings = request.settings
    source = plans.absolute(request.source, "source")
    # Listing the settings looks at the source alone.
    dest = None if isinstance(request, ListConversionSettings) else plans.absolute(request.destination, "destination")
    if not source.exists():
        raise Refused(f"{source} does not exist.")
    if dest is not None and not source.is_dir():
        # Before its name is even looked at: a destination inside a file is the same mistake whatever the file is.
        keep_off_the_raw_files(dest, [source])
    kind, question = (_of_folder if source.is_dir() else _of_file)(source, settings.format)
    worked = _Undecided(source, dest, settings, question) if kind is None else CONVERTERS[kind](source, dest, settings)
    worked.refuse_other_settings()
    worked.work_out()
    return worked


def _work_out(request: PlanConversion | StartConversion | ListConversionSettings) -> Conversion:
    worked = _read(request)
    worked.refuse_idle_settings()
    return worked


def without_idle(request: PlanConversion) -> PlanConversion:
    """*request* less what these files have no use for. A saved step holds whatever its form held, and nobody is there to
    take one out; what an agent asks for itself is refused instead."""
    worked = _read(request)
    names = [one["name"] for one in in_force(worked)]
    idle = {name: getattr(ConversionSettings(), name) for name in names if worked.no_use(name)}
    return dataclasses.replace(request, settings=dataclasses.replace(request.settings, **idle))


# ── the questions, and the job ──────────────────────────────────────────────

def plan_with_promise(request: PlanConversion) -> tuple[dict, dict | None]:
    """What *request* would do, and what its dataset will hold for a step that follows. Nothing is written but the note of
    what this plan's id stands for."""
    worked = _work_out(request)
    if worked.questions:
        return worked.answer(), None
    plans.remember(worked.record())
    return worked.answer(), worked.makes()


def plan(request: PlanConversion) -> dict:
    """What *request* would do."""
    return plan_with_promise(request)[0]


def list_settings(request: ListConversionSettings) -> dict:
    """Every setting a conversion of these files has, with what it holds, its choices, and why it cannot be used."""
    worked = _work_out(request)
    return {"source": {"path": str(worked.source), "format": worked.FORMAT}, "needs_an_answer": worked.questions,
            "settings": list(settings_of(worked)) if worked.FORMAT else []}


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


def _checked(request: StartConversion) -> Conversion:
    worked = _work_out(request)
    plans.refuse_open_questions(worked.questions, "conversion", "plan_conversion")
    if worked.id != request.plan_id:
        changed = _what_changed(plans.recall(request.plan_id, "conversion"), worked.record())
        raise Refused(f"{changed} Call plan_conversion again and show the person the new plan.")
    return worked


def start(request: StartConversion, job_id: str | None = None) -> dict:
    """Begin the conversion *request* names, as a job, which may have to be *job_id*. Without the person's approval, the checked
    plan and no job."""
    worked = _checked(request)
    if not request.approved:
        return worked.answer()
    n = len(worked.writes)
    return jobs.start(
        "conversion", dataclasses.asdict(request), writes=worked.dest, reads=[worked.source],
        makes=worked.makes(), app_job=app_jobs.of_conversion(worked.FORMAT, worked.source, worked.dest, worked.params),
        job_id=job_id,
        title=f"Convert {n} well{'' if n == 1 else 's'} from {worked.source.name} into {worked.dest.name}",
        if_it_stops=worked.IF_IT_STOPS)


def run(instructions: dict, job: Job) -> dict:
    """The job: convert, and answer with what was made and what is short."""
    job.progress(stage="Reading the source files")
    worked = _checked(read_params(StartConversion, instructions))
    finished = set(worked.kept)
    job.progress(done=len(finished), total=len(worked.writes), unit="wells")

    job.show("plate", {"tool": "conversion", "wells": [sorted({*worked.writes, *finished})]})
    drawn = {}
    for well in finished:
        job.event("well", [well, [1, 1]])

    one_at_a_time = threading.Lock()                # wells are written side by side, and a count told late would undo a later one

    def on_well(well: str, done: int, total: int) -> None:
        share = done * 50 // max(total, 1)          # an image at a time is more than a dial can show
        with one_at_a_time:
            if drawn.get(well) != share:
                drawn[well] = share
                job.event("well", [well, [done, total]])
            if done >= total and well not in finished:
                finished.add(well)
                job.progress(done=len(finished))

    return worked.convert(job, on_well)
