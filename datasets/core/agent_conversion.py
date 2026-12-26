"""What every conversion an AI agent asks for has in common, whatever the files are.

``datasets/agent_conversion.py`` finds out what a source is and hands it to that converter's own module
(``czi_import/agent_conversion.py``, ``nd2_import/…``, ``ome_import/…``, ``import_loose/…``), each a
:class:`Conversion`: the converter page's planning and executor without the page. Here is what none of them may differ
in: raw files are never written over, what a plan's id stands for, what an answer holds, and when a start is refused.
Qt-free, so none of it builds the window.

What differs from the page is who is asking. A person sees the form's starting values and the plate drawn from them, and
corrects what is wrong. An agent would carry a starting value through without anyone having seen it, so whatever decides
where an image goes or what is kept of it, and was not said, comes back under ``needs_an_answer``.

**A plan's id** is a digest of everything that decides what would be written: the settings as resolved against the files,
the destination, each source file's path, size and modification time, and the wells already converted that would be
written over. Starting works all of it out again, and the job does once more before it writes, so what runs is what was
approved. What each id stood for is kept in the worker's state folder, to be able to say what changed.

**Raw files are never written** (:func:`keep_off_the_raw_files`), whoever approved what.
"""

from __future__ import annotations

import dataclasses
import os
import shutil
from abc import ABC, abstractmethod
from collections.abc import Callable
from functools import cached_property
from pathlib import Path
from typing import Any, ClassVar

from agent import links, open_windows, plans
from agent.job_process import Job, Stopped
from agent.protocol import ConversionSettings, Refused
from datasets.core.agent_settings import in_force
from datasets.core.convert_marker import converted_wells, refusal_before_reading
from datasets.core.watched_source import is_ignored
from pipeline.explode_common import ExplodeCancelled, planes_kept
from ui.controls.spec import ControlSpec
from util.schema import DEFAULT_SCHEMA, DEFAULT_SEP

#: The settings that say how a grid was walked. Only the person knows them, and a wrong one puts images in wrong wells
#: with every count still right.
GRID_SETTINGS = ("grid_rows", "grid_cols", "origin", "direction", "serpentine")
#: What the three converters of packed files share.
PACKED_SETTINGS = frozenset({
    "well_source", *GRID_SETTINGS, "fovs_per_well", "timepoint_stride", "timepoint_subset", "z_import", "z_plane_stride",
    "z_plane_indices", "experiment", "well_subset", "workers"})
HOW_IT_WAS_SCANNED = (
    "The images are laid over a grid of wells in the order they were taken. Ask the person how the plate was scanned: "
    "how many rows and columns of wells, which well it began at (origin), whether it went along rows or down columns "
    "(direction), and whether every second line ran backwards (serpentine).")


def no_path(*_args: Any) -> str:
    """Stands in for what a page's path boxes ask of its window, where only what its controls are is wanted."""
    return ""


def plain(params: Any) -> dict:
    return {k: list(v) if isinstance(v, tuple) else v for k, v in dataclasses.asdict(params).items()}


# ── the files and the folder ────────────────────────────────────────────────

def keep_off_the_raw_files(dest: Path, files: list[Path]) -> None:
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


def can_be_made(dest: Path) -> None:
    there = next(p for p in (dest, *dest.parents) if p.exists())
    if not there.is_dir():
        raise Refused(f"{dest} cannot be made: {there} is a file.")
    if not os.access(there, os.W_OK):
        raise Refused(f"{dest} cannot be written: this computer does not let All-Well write in {there}.")


def entries(folder: Path) -> list[Path]:
    """What lies directly in *folder*, without what an operating system leaves there."""
    return sorted(p for p in folder.iterdir() if not is_ignored(p.name) and not p.name.startswith("."))


def ending(folder: Path, suffixes: tuple[str, ...]) -> list[Path]:
    """The files directly in *folder* whose names end in one of *suffixes*."""
    return [p for p in entries(folder) if p.name.lower().endswith(suffixes) and p.is_file()]


def one_file(source: Path, files: list[Path], what: str) -> tuple[Path, dict | None]:
    """The one of a folder's *files* a converter of single files reads, and the question when there are several."""
    if len(files) == 1:
        return files[0], None
    return source, plans.question(["source"], (
        f"{source} holds {len(files)} {what} files. Each is converted by itself, into a dataset of its own. Which one is it? "
        "Give that file as the source."), [str(p) for p in files[:plans.MOST_NAMES]])


# ── one conversion ──────────────────────────────────────────────────────────

class Conversion(ABC):
    """A request worked out against the disk as it is now, by one converter's own code."""

    #: What a request's ``format`` and an answer's call it, and what a sentence does.
    FORMAT: ClassVar[str]
    NOUN: ClassVar[str]
    #: The request's settings this converter has a use for.
    SETTINGS: ClassVar[frozenset[str]]
    IF_IT_STOPS: ClassVar[str] = (
        "The wells already converted are whole and are kept. Call plan_conversion with the same settings and "
        "destination and start again: it converts the rest.")

    def __init__(self, source: Path, dest: Path | None, settings: ConversionSettings) -> None:
        #: No *dest* is for looking at the source alone, which is all that listing the settings needs.
        self.source, self.dest, self.settings = source, dest, settings
        self.params: Any = None
        #: Every file that is read, and with them those that are only protected.
        self.files: list[Path] = []
        self.beside: list[Path] = []
        self.questions: list[dict] = []
        #: The fields of every well the settings make of the files, in order. Empty while that is not settled.
        self.fields: dict[str, int] = {}
        self.writes: list[str] = []
        self.kept: list[str] = []
        self.replaced: list[str] = []
        self.left_out: list[dict] = []
        self.resume_hint = ""

    # what a converter says of itself

    @abstractmethod
    def work_out(self) -> None:
        """Fill in all of the above, or refuse."""

    @abstractmethod
    def found(self) -> dict | None:
        """The answer's ``found``, or ``None`` when the files could not be read."""

    @abstractmethod
    def summary(self) -> str: ...

    @abstractmethod
    def timepoints(self) -> list[str]:
        """The timepoints that are kept."""

    @abstractmethod
    def size_of(self, wells: list[str]) -> tuple[int, int]:
        """The images *wells* get, and about how many bytes they take."""

    @abstractmethod
    def notes(self) -> list[str]:
        """What the page would tell a person who looks at this plan."""

    @abstractmethod
    def makes(self) -> dict:
        """What the dataset will hold, for a step planned before it is there (``agent/links.py``)."""

    @abstractmethod
    def convert(self, job: Job, on_well: Callable[[str, int, int], None]) -> dict:
        """Do it, and answer with what was made and what is short."""

    @abstractmethod
    def page(self) -> dict[str, ControlSpec]:
        """The control specs of the converter's page."""

    def choices(self, name: str) -> list:
        """What the files offer for the setting *name*, where it is a list of what they hold."""
        of = {"timepoint_subset": "timepoints", "well_subset": "wells"}.get(name)
        return list(self.seen.get(of, ())) if of else []

    @cached_property
    def seen(self) -> dict:
        """:meth:`found`, read once the request was worked out."""
        return self.found() or {}

    def no_use(self, name: str) -> str:
        """Why the setting *name* would change nothing for these files, or ``""``."""
        return ""

    def not_offered(self) -> list[str]:
        """What the page can do with such files and an agent may not."""
        return []

    # what is the same for all of them

    def refuse_other_settings(self) -> None:
        given = [f.name for f in dataclasses.fields(self.settings)
                 if f.name not in self.SETTINGS and f.name != "format"
                 and getattr(self.settings, f.name) != getattr(ConversionSettings(), f.name)]
        if given:
            raise Refused(f"{', '.join(given)} cannot be used here: this source is {self.NOUN}, and converting that has no "
                          "such setting. Leave it out.")

    def refuse_idle_settings(self) -> None:
        """A setting these files have no use for is refused by name: accepted, it would read as in force."""
        for one in in_force(self):
            if why := self.no_use(one["name"]):
                raise Refused(f"{one['name']} ({one['label']}) would change nothing here: {why} Leave it out.")

    def keep_clear(self) -> None:
        """The destination's own checks, made before anything is asked."""
        if self.dest is None:
            return
        keep_off_the_raw_files(self.dest, sorted({*self.files, *self.beside}))
        can_be_made(self.dest)

    def leave_out(self, what: str, names: list[str]) -> None:
        if names:
            self.left_out.append({"what": what, **plans.named(sorted(names))})

    def leave_out_the_rest(self, folder: Path) -> None:
        """Say what else is in a source folder, so that a file that is not read is not taken for one that was."""
        rest = [p for p in entries(folder) if p not in self.files and p.resolve() != self.dest]
        self.leave_out("other files in the source folder, which this conversion does not read",
                       [p.name for p in rest if not p.is_dir()])
        self.leave_out("folders in the source folder, which are not looked into", [p.name for p in rest if p.is_dir()])

    def record(self) -> dict:
        """What the plan's id is a digest of."""
        return {"work": "conversion", "settings": {"format": self.FORMAT, **plain(self.params)},
                "destination": str(self.dest), "files": plans.identities(self.files), "replaces": self.replaced}

    @property
    def id(self) -> str:
        return plans.plan_id(self.record())

    def _would_write(self) -> dict:
        writing = [well for well in self.writes if well not in self.kept]
        images, size = self.size_of(writing)
        there = next(p for p in (self.dest, *self.dest.parents) if p.exists())
        return {"wells": writing, "images": images, "about_bytes": size, "free_bytes": shutil.disk_usage(there).free,
                "keeps_wells": self.kept, "replaces_wells": self.replaced}

    def _warnings(self, would: dict | None) -> list[str]:
        said = [*self.notes(), self.resume_hint, *open_windows.warnings(self.dest, self.dest / "out")]
        if would and would["about_bytes"] > would["free_bytes"]:
            said.append("There is not enough free space at the destination for this conversion.")
        if self.replaced:
            said.append(f"{len(self.replaced)} well(s) this conversion made before are written again: "
                        f"{', '.join(self.replaced)}.")
        return [text for text in said if text]

    def answer(self) -> dict:
        # What a run would do is stated only once nothing is open: worked out from a starting value, it would read as
        # decided.
        settled = not self.questions
        would = self._would_write() if settled else None
        names = sorted(p.name for p in self.dest.iterdir()) if self.dest.is_dir() else []
        return {
            "plan_id": self.id if settled else None,
            "needs_an_answer": self.questions,
            "source": {"path": str(self.source), "format": self.FORMAT,
                       "files": plans.named([p.name for p in self.files]),
                       "bytes": sum(p.stat().st_size for p in self.files)},
            "found": self.found(),
            "left_out": self.left_out,
            "not_offered": self.not_offered(),
            "settings": plain(self.params) if settled else None,
            "settings_in_force": in_force(self) if settled else None,
            "summary": self.summary() if settled else None,
            "timepoints_kept": self.timepoints() if settled else None,
            "destination": {"path": str(self.dest), "exists": self.dest.exists(), "holds": plans.named(names),
                            "converted_wells": converted_wells(self.dest)},
            "would_write": would,
            "warnings": self._warnings(would),
        }


class PackedConversion(Conversion):
    """The converters of packed files (CZI, ND2, OME-TIFF), which plan, mark and resume in one way."""

    SETTINGS = PACKED_SETTINGS
    #: The converter's own ``*_compute`` module: they name the same things alike.
    TOOL: ClassVar[Any]
    #: ... and the exceptions it refuses with.
    ERRORS: ClassVar[tuple[type[Exception], ...]]

    def __init__(self, source: Path, dest: Path, settings: ConversionSettings) -> None:
        super().__init__(source, dest, settings)
        #: The converter's plan. ``None`` while a question is open that it depends on.
        self.plan: Any = None
        self.params = self.read_settings()

    def read_settings(self, **known_as: Any) -> Any:
        """The converter's own settings, with its default, or what *known_as* gives, wherever nothing was said."""
        known = {f.name for f in dataclasses.fields(self.TOOL.ConversionParams)}
        return self.TOOL.ConversionParams(**{**known_as, **{
            k: tuple(v) if isinstance(v, list) else v for k, v in dataclasses.asdict(self.settings).items()
            if k in known and v is not None}})

    def refuse_nonsense(self) -> None:
        """The page's own check of its boxes, given what the boxes would hold. A grid not yet described is a question."""
        settings, params = self.settings, self.params
        given = [n for n in GRID_SETTINGS if getattr(settings, n) is not None]
        if settings.well_source == "file" and given:
            raise Refused(f"{', '.join(given)} are used only with well_source \"grid\". With \"file\" the wells come from "
                          "the files' own names.")
        unsaid = [n for n in ("grid_rows", "grid_cols") if getattr(settings, n) is None]
        self.refuse_problems(self.TOOL.RawFields(
            well_source="file" if unsaid else params.well_source, rows=str(params.grid_rows), cols=str(params.grid_cols),
            **self.boxes()))

    def boxes(self) -> dict:
        params = self.params
        return {"fovs": "" if params.fovs_per_well is None else str(params.fovs_per_well),
                "workers": str(params.workers) if params.workers else "", "timepoint_stride": str(params.timepoint_stride),
                "z_import": params.z_import or "kept", "z_plane_stride": str(params.z_plane_stride)}

    @staticmethod
    def refuse_problems(boxes: Any) -> None:
        problems = boxes.problems()
        if problems:
            raise Refused(" ".join(problems))

    #: The Z planes of the deepest stack, once the files were read.
    depth: int | None = None

    def no_use(self, name: str) -> str:
        if name in GRID_SETTINGS and "well_source" in self.SETTINGS and self.settings.well_source == "file":
            return "it is for well_source \"grid\", and the wells come from the files' own names."
        if name in ("z_import", "z_plane_stride", "z_plane_indices") and self.depth is not None and self.depth <= 1:
            return "the files hold one Z plane."
        if name == "timepoint_stride" and len(self.seen.get("timepoints", ())) == 1:
            return "the files hold one timepoint."
        return ""

    def ask_about_wells(self, unnamed: str) -> bool:
        """Ask what only the person knows of where the wells lie; *unnamed* is why the files do not say it."""
        settings = self.settings
        if settings.well_source == "file":
            if unnamed:
                self.questions.append(plans.question(["well_source", *GRID_SETTINGS], unnamed))
            return bool(unnamed)
        unsaid = [n for n in GRID_SETTINGS if getattr(settings, n) is None]
        if unsaid:
            self.questions.append(plans.question(unsaid, HOW_IT_WAS_SCANNED))
        return bool(unsaid)

    def ask_about_planes(self, depth: int, these: str) -> None:
        params, self.depth = self.params, depth
        if depth <= 1 and (params.z_plane_stride > 1 or params.z_plane_indices):
            raise Refused(f"z_plane_stride and z_plane_indices choose among Z planes, and {these} one plane.")
        if depth > 1 and self.settings.z_import is None:
            self.questions.append(plans.question(["z_import"], (
                f"The files hold stacks of {depth} Z planes. Keep every plane (\"kept\", about {depth} times the size), or "
                "one image per stack, the brightest value at each pixel (\"max_projection\")?"),
                ["kept", "max_projection"]))

    def make_the_plan(self, source: Any) -> None:
        try:
            self.plan = self.TOOL.plan_conversion(source, self.params)
        except self.ERRORS as exc:
            raise Refused(str(exc)) from exc

    def look_at_the_destination(self) -> None:
        if self.dest is None:
            return
        dest, source, params, tool = self.dest, self.source, self.params, self.TOOL
        if self.questions:
            # An earlier conversion there is recognised by its settings, which are not settled yet.
            problem = refusal_before_reading(dest, tool.IN_PROGRESS_MARKER)
        else:
            problem = tool.destination_problem(dest, source, params)
        if problem:
            raise Refused(f"{dest}: {problem}")
        there = set(converted_wells(dest)).intersection(self.writes)
        if self.questions or not there:
            return
        state = tool.resume_state(dest, source, params)
        self.resume_hint = state.hint()
        already = [well for well in self.writes if well in there]
        if state.resumable:
            self.kept = already
        else:
            self.replaced = already

    def planes(self, depth: int) -> int:
        """How many of a stack's *depth* planes are stored."""
        params = self.params
        if params.z_import == "max_projection" or depth <= 1:
            return 1
        kept = planes_kept(depth, params.z_plane_stride, params.z_plane_indices)
        return depth if kept is None else len(kept)

    def summary(self) -> str:
        return self.plan.summary()

    def timepoints(self) -> list[str]:
        return self.plan.timepoint_tokens

    def promise(self, z_planes: int, pixel_size_um: float | None, **names: Any) -> dict:
        return links.makes(
            self.dest, wells={well: self.fields[well] for well in self.writes}, channels=list(self.plan.channels),
            z_planes=z_planes, pixel_size_um=pixel_size_um, schema=DEFAULT_SCHEMA, separator=DEFAULT_SEP, recorded=True,
            **{"timepoints": list(self.plan.timepoint_tokens), **names})

    def through(self, execute: Callable, job: Job, on_well: Callable[[str, int, int], None], **more: Any) -> tuple:
        """Run the converter's executor, with its log, progress and refusals passed on."""
        try:
            summary, result = execute(
                self.source, self.dest, self.params, log=job.log, is_cancelled=job.stop_asked,
                progress=lambda done, total: job.progress(stage=f"{done} of {total} images"), well_progress=on_well, **more)
        except ExplodeCancelled as exc:
            raise Stopped from exc
        except (*self.ERRORS, ValueError) as exc:
            # What the page shows as an answer and not as a crash (its ``ConverterSpec.refusals``).
            raise Refused(str(exc)) from exc
        job.log(summary)
        return summary, result

    def made(self, summary: str, result: Any, shortfall: dict | None) -> dict:
        return {"summary": summary, "folder_to_analyse": str(self.dest), "channel_tokens": result.channels,
                "timepoints": result.timepoints, "wells": result.wells, "wells_kept": result.wells_resumed,
                "images_written": result.images_written, "shortfall": shortfall}
