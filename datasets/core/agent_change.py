"""What an AI agent's Concatenate, Subset, Merge plates and Repair have in common.

``datasets/agent_change.py`` takes the request and hands it to the tool's own module (``concatenate/agent_concatenate.py``,
``subset/agent_subset.py``, ``merge_plates/agent_merge.py``, ``validate/agent_repair.py``), each a :class:`Change`: the
page's planner and executor without the page. Here is what none of them may differ in. Qt-free.

**What a plan stands for** is a record with the request itself in it, so a start names only the plan's id: the request is
worked out again from what was kept, against the disk as it is then, and once more by the job before it writes.

**Raw images are never written.** A copy goes into a folder of its own, which may not lie in a source nor hold one
(:func:`keep_apart`), and what the pages can do to raw archives in place is refused by name (:data:`IN_PLACE`).

**A copy that ends early leaves nothing that looks like a dataset.** The tools leave what they had copied, for a rerun to
clear; half a raw plate is then a folder of whole archives, which any reader takes for a small plate. So the job clears it
(:meth:`Copy.clean_up`). One that is killed cannot, and the tool's own marker is what ``agent/unfinished.py`` goes by.
"""

from __future__ import annotations

import dataclasses
import shutil
import zipfile
from abc import ABC, abstractmethod
from collections.abc import Callable
from pathlib import Path
from typing import Any, ClassVar

from agent import jobs, open_windows, plans
from agent.job_process import Failed, Job, Stopped
from agent.protocol import Refused
from agent.unfinished import refuse_unfinished_source
from datasets.core.agent_conversion import can_be_made, plain
from datasets.core.containers import clear_destination
from datasets.core.dataset_paths import (
    DatasetPaths,
    dataset_wells,
    in_containers,
    named_in_problem,
    refuse_unfinished_append,
    z_summary,
)
from util.acquisition_record import AcquisitionRecordError, dataset_pixel_size_um, read_record, scales_differ
from util.aw_safe import swallowed
from util.image_exts import is_run_input_member

#: The folders of ``out`` whose files the tools carry. The rest of its folders are caches and logs.
_CARRIED_FOLDERS = ("nanowells", "tracks")
_CARRIED_FILES = (".csv", ".zip", ".json")

IN_PLACE = ("{tool} in place is for the person, in All-Well itself: it {does}, and an agent never changes raw image files. "
            "Give a destination, to make a new dataset and leave the images as they are.")


def paths_of(root: Path) -> DatasetPaths:
    return DatasetPaths(root=root, in_dir=root / "in", out_dir=root / "out")


def files_of(root: Path) -> list[Path]:
    """Every file of a dataset that a tool may read, for a plan to know them again."""
    paths = paths_of(root)
    files = [p for p in paths.in_dir.rglob("*") if p.is_file()] if paths.in_dir.is_dir() else []
    if paths.out_dir.is_dir():
        files += [p for p in paths.out_dir.iterdir() if p.is_file() and p.suffix.lower() in _CARRIED_FILES]
        for name in _CARRIED_FOLDERS:
            files += [p for p in (paths.out_dir / name).rglob("*") if p.is_file()]
    return sorted(files)


def _with_parents(path: Path) -> set[tuple[int, int]]:
    """The disk's identities of what *path* really is and of every folder it lies in."""
    return {plans.file_id(p) for spelling in {path, path.resolve()} for p in (spelling, *spelling.parents) if p.exists()}


def keep_apart(dest: Path, sources: list[Path]) -> None:
    """Refuse a *dest* inside a source or around one, by the identity the disk gives each folder and not by its name.

    ``in`` and ``out`` are judged with the folder they belong to, on both sides, since either can be a link."""
    written = [dest, dest / "in", dest / "out"]
    for source in sources:
        read = [p for p in (source, source / "in", source / "out") if p.exists()]
        ids = {plans.file_id(p) for p in read}
        if any(ids & _with_parents(place) for place in written):
            raise Refused(f"The destination {dest} is the dataset {source}, or lies inside it. Choose a folder outside both "
                          "datasets.")
        # An archive can be a link by itself, and then the folder it really lies in is one that is read.
        read += {p.resolve().parent for p in (source / "in").glob("*") if p.is_symlink() and p.exists()}
        holders = set().union(*map(_with_parents, read))
        if any(p.exists() and plans.file_id(p) in holders for p in written):
            raise Refused(f"The destination {dest} holds the dataset {source}. Choose a folder outside both datasets.")


def images_in(container: Path, keep: Callable[[str], bool] = lambda _name: True, *,
              counts: Callable[[str], bool] = is_run_input_member) -> tuple[int, int]:
    """How many images of *container*, an archive or a folder, *keep* takes, and the bytes of all it takes."""
    if container.is_dir():
        members = [(p.relative_to(container).as_posix(), p.stat().st_size) for p in container.rglob("*") if p.is_file()]
    else:
        try:
            with zipfile.ZipFile(container) as archive:
                members = [(i.filename, i.compress_size) for i in archive.infolist() if not i.is_dir()]
        except (OSError, zipfile.BadZipFile) as exc:
            raise Refused(f"{container} cannot be read: {exc}") from exc
    kept = [(name, size) for name, size in members if keep(name)]
    return sum(counts(name) for name, _size in kept), sum(size for _name, size in kept)


def pixel_size_um(root: Path) -> float | None:
    """The one pixel size the dataset's acquisition record states, if it states one."""
    try:
        record = read_record(root)
    except (AcquisitionRecordError, OSError):
        return None         # the tool's own planning says what is wrong with it
    return dataset_pixel_size_um(record)["x"] if record else None


def listed(names) -> str:
    names = list(names)
    return ", ".join(names[:12]) + (f" and {len(names) - 12} more" if len(names) > 12 else "")


@dataclasses.dataclass
class Source:
    """One dataset that is read, as an answer describes it."""

    called: str
    root: Path
    info: dict
    analysed: bool

    def __post_init__(self) -> None:
        containers = in_containers(paths_of(self.root))
        self.wells = sorted(dataset_wells(paths_of(self.root)))
        self.timepoints = [str(t).strip() for t in self.info.get("available_timepoints") or [] if str(t).strip()]
        tokens = [self.info.get("nuclear_token"), *(self.info.get("fluor_tokens") or []), *(self.info.get("smfish_tokens") or [])]
        self.channels = list(dict.fromkeys(str(t).lower() for t in tokens if t))
        self.images = sum(images_in(c)[0] for c in containers.values())
        self.pixel_size_um = pixel_size_um(self.root)

    def answer(self) -> dict:
        return {"called": self.called, "path": str(self.root), "analysed": self.analysed, "wells": plans.named(self.wells),
                "timepoints": plans.named(self.timepoints), "channels": self.channels, "images": self.images,
                "pixel_size_um": self.pixel_size_um, "z": z_summary(paths_of(self.root), self.info) or None}


def differences(first: Source, second: Source, *axes: str) -> list[str]:
    """What the two do not have in common, of *axes* (``wells``, ``timepoints``, ``channels``) and in pixel size."""
    said = []
    for axis in axes:
        one, two = getattr(first, axis), getattr(second, axis)
        said += [f"{axis.capitalize()} only in {side.called}: {listed(n for n in mine if n not in other)}."
                 for side, mine, other in ((first, one, two), (second, two, one)) if set(mine) - set(other)]
    sizes = first.pixel_size_um, second.pixel_size_um
    if scales_differ(*sizes):
        said.append(f"Pixel size: {sizes[0]:g} µm in {first.called} and {sizes[1]:g} µm in {second.called}. Areas, distances and "
                    "intensities of the two may not be comparable.")
    elif None in sizes:
        silent = " and ".join(s.called for s in (first, second) if s.pixel_size_um is None)
        said.append(f"Pixel size: not recorded, or not one size, in {silent}, so it was not compared.")
    return said


# ── one change ──────────────────────────────────────────────────────────────

class Change(ABC):
    """A request worked out against the disk as it is now."""

    #: What a request is recorded under, and what a sentence calls the tool.
    TOOL: ClassVar[str]
    NAME: ClassVar[str]
    PLAN_METHOD: ClassVar[str]
    IF_IT_STOPS: ClassVar[str]

    def __init__(self, request: Any) -> None:
        self.request = request
        self.questions: list[dict] = []
        #: The dataset folders that are read, and the one that is written.
        self.reads: list[Path] = []
        self.writes: Path

    @abstractmethod
    def work_out(self, *, running: bool) -> None:
        """Fill in what the answer and the record need, or refuse. *running* is the job itself asking."""

    @abstractmethod
    def record(self) -> dict:
        """What the plan's id is a digest of: with :meth:`identity`, everything that decides what would be written."""

    @abstractmethod
    def answer(self) -> dict: ...

    @abstractmethod
    def title(self) -> str: ...

    @abstractmethod
    def carry_out(self, job: Job) -> dict: ...

    def identity(self, files: list[Path], settings: dict) -> dict:
        return {"work": "dataset change", "tool": self.TOOL, "request": plain(self.request), "settings": settings,
                "files": plans.identities(files)}

    def plan_id(self) -> str | None:
        return None if self.questions else plans.plan_id(self.record())

    def folders(self) -> dict:
        """Where everything really lies, for a server that may use only some folders."""
        return {"reads": sorted({str(p.resolve()) for root in self.reads for p in (root, root / "in", root / "out")}),
                "writes": sorted({str(p.resolve()) for p in (self.writes, self.writes / "in", self.writes / "out")})}

    def before_starting(self) -> None:
        """Refused now and not in the plan, because it can change by itself."""

    @staticmethod
    def refuse_if_written(folder: Path) -> None:
        writer = jobs.writing_in(folder)
        if writer:
            raise Refused(f"Job {writer} is writing in {folder} now. Wait until it has ended (job_status).", [writer])


class Copy(Change):
    """The three tools that write a new dataset out of one or two others, which plan, mark, verify and clear in one way."""

    ERRORS: ClassVar[tuple[type[Exception], ...]]
    MARKER: ClassVar[str]
    IN_PLACE_DOES: ClassVar[str] = ""
    IF_IT_STOPS = ("The source datasets are as they were. Unless the result says otherwise, what had been copied was cleared "
                   "away. A process that was killed clears nothing: then the destination holds part of a copy, and it is not "
                   "a dataset. Either way, plan it again with the same datasets and destination and start it: it begins from "
                   "the beginning.")

    def __init__(self, request: Any) -> None:
        super().__init__(request)
        #: The tool's own plan. ``None`` while a question is open.
        self.plan: Any = None
        self.sources: list[Source] = []
        self.differ: list[str] = []
        self.leftovers: list[str] = []
        self.dest: Path

    # what a tool says of itself

    @abstractmethod
    def make_the_plan(self) -> None:
        """Set ``sources``, ``differ``, and ``plan`` or ``questions``."""

    @abstractmethod
    def settings(self) -> dict:
        """The settings in force, every one."""

    @abstractmethod
    def told(self) -> list[str]:
        """What the person must see of them before they agree."""

    @abstractmethod
    def makes(self) -> tuple[list[str], list[str]]:
        """The wells and the timepoints of the new dataset."""

    @abstractmethod
    def size(self) -> tuple[int, int]:
        """The images it gets, and about how many bytes it takes."""

    @abstractmethod
    def notes(self) -> list[str]:
        """What the page or its log would tell a person of this plan."""

    @abstractmethod
    def execute(self, **how: Any) -> str:
        """The tool's own executor."""

    def bytes_read(self) -> int:
        """What the sources take, which is about what a copy of all of both takes."""
        return sum(p.stat().st_size for root in self.reads for p in files_of(root))

    def left_out(self) -> list[dict]:
        return []

    def not_offered(self) -> list[str]:
        return []

    def next_step(self) -> str:
        return "Open the new dataset with open_dataset."

    # what is the same for all of them

    def work_out(self, *, running: bool) -> None:
        request = self.request
        if getattr(request, "in_place", False):
            raise Refused(IN_PLACE.format(tool=self.NAME, does=self.IN_PLACE_DOES))
        if request.destination is None:
            raise Refused("Give a destination: the folder of the new dataset.")
        self.dest = self.writes = plans.absolute(request.destination, "destination")
        for root in self.reads:
            if not root.is_dir():
                raise Refused(f"{root} is not a folder.")
            refuse_unfinished_source(root)
            refuse_unfinished_append(root / "in", label=root.name, error_cls=Refused)
            self.refuse_if_written(root)
        keep_apart(self.dest, self.reads)
        problem = named_in_problem(self.dest)
        if problem:
            raise Refused(f"{self.dest}: {problem}")
        can_be_made(self.dest)
        try:
            self.make_the_plan()
        except self.ERRORS as exc:
            raise Refused(str(exc)) from exc
        if self.plan is not None and self.plan.dest_is_restart:
            self.leftovers = sorted(str(p.relative_to(self.dest)) for name in ("in", "out")
                                    for p in (self.dest / name).rglob("*") if p.is_file())

    def record(self) -> dict:
        return {**self.identity([p for root in self.reads for p in files_of(root)], self.settings()),
                "destination": str(self.dest), "clears": plans.identities([self.dest / name for name in self.leftovers])}

    def title(self) -> str:
        return f"{self.NAME}: {' and '.join(r.name for r in self.reads)} into {self.dest.name}"

    def answer(self) -> dict:
        settled = self.plan is not None
        wells, timepoints = self.makes() if settled else ([], [])
        would, said = None, [*(self.notes() if settled else [])]
        if settled:
            images, size = self.size()
            free = shutil.disk_usage(next(p for p in (self.dest, *self.dest.parents) if p.exists())).free
            would = {"wells": plans.named(wells), "timepoints": plans.named(timepoints), "images": images, "about_bytes": size,
                     "free_bytes": free, "clears_leftovers": plans.named(self.leftovers), "keeps": [], "replaces": []}
            if size > free:
                said.append("There is not enough free space at the destination for this.")
        said += open_windows.warnings(self.dest, self.dest / "out")
        holds = sorted(p.name for p in self.dest.iterdir()) if self.dest.is_dir() else []
        return {
            "plan_id": self.plan_id(), "needs_an_answer": self.questions, "tool": self.TOOL,
            "sources": [s.answer() for s in self.sources], "differences": self.differ,
            "settings": self.settings() if settled else None, "told": self.told() if settled else [],
            "summary": f"{len(wells)} well(s) at {len(timepoints)} timepoint(s)" if settled else None,
            "left_out": self.left_out() if settled else [], "not_offered": self.not_offered(),
            "destination": {"path": str(self.dest), "exists": self.dest.exists(), "holds": plans.named(holds)},
            "would_write": would, "next": self.next_step() if settled else None, "folders": self.folders(),
            "warnings": [text for text in said if text]}

    def carry_out(self, job: Job) -> dict:
        wells, _timepoints = self.makes()
        there_before = self.dest.exists()
        planned = self.record()["files"]
        ended: dict[str, str] = {}
        job.progress(stage="Copying", done=0, total=len(wells), unit="wells")

        def on_well(well: str, stage: str) -> None:
            if stage in ("done", "empty", "merged", "warned") and well not in ended:
                ended[well] = stage
                job.progress(done=len(ended), stage="Checking the copy" if len(ended) == len(wells) else "Copying")

        try:
            summary = self.execute(log=job.log, is_cancelled=job.stop_asked, progress=on_well)
        except self.ERRORS as exc:
            asked = job.stop_asked() and str(exc).startswith("Cancelled")
            left = self.clean_up(there_before)
            if asked:
                raise Stopped("It was stopped before it had finished. " + left["says"], left) from exc
            raise Failed(f"{exc} {left['says']}", left) from exc
        except Exception as exc:
            swallowed(f"{self.TOOL} for an agent")
            left = self.clean_up(there_before)
            raise Failed(f"{type(exc).__name__}: {exc}. {left['says']}", left) from exc
        job.log(summary)
        return self.made(summary, ended, planned)

    def made(self, summary: str, ended: dict[str, str], planned: dict) -> dict:
        """What is there now, read from the new dataset and not from the plan."""
        paths = paths_of(self.dest)
        short = []
        for stage, words in (("warned", "have images without a measurement table, or files with one name and other contents"),
                             ("empty", "hold nothing of what was kept")):
            wells = sorted(w for w, s in ended.items() if s == stage)
            if wells:
                short.append(f"{len(wells)} well(s) {words}: {listed(wells)}. The log says which.")
        changed = plans.files_changed(planned, plans.identities([p for root in self.reads for p in files_of(root)]))
        if changed:
            short.append(f"A source changed while it was copied, so the copy may mix old and new: {'; '.join(changed)}.")
        return {"summary": summary, "dataset": str(self.dest), "wells": plans.named(sorted(dataset_wells(paths))),
                "images": sum(images_in(c)[0] for c in in_containers(paths).values()), "next": self.next_step(),
                "shortfall": " ".join(short) or None}

    def clean_up(self, there_before: bool) -> dict:
        """Take away what an unfinished copy left, if this tool's marker says that it is one, and say what is still there."""
        marker = self.dest / self.MARKER
        if marker.is_file():
            try:
                clear_destination(self.plan.dest, sources=[paths_of(root) for root in self.reads])
                marker.unlink()
                if not there_before:
                    self.dest.rmdir()
            except (OSError, ValueError):
                swallowed("clearing an unfinished copy")
        left = sorted(str(p.relative_to(self.dest)) for p in self.dest.rglob("*") if p.is_file()) if self.dest.is_dir() else []
        whole = not marker.is_file()
        says = (f"Nothing of the copy is left in {self.dest}." if whole and not left else
                f"{self.dest} holds {len(left)} file(s) that are not part of this copy." if whole else
                f"What it had copied could not all be cleared away, so {self.dest} is NOT a whole dataset. Do not analyse it.")
        return {"destination": str(self.dest), "left_behind": plans.named(left), "says": says}
