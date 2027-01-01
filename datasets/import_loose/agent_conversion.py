"""Zip a folder of loose images into a dataset, asked for by an AI agent: the page's scan and executor behind the agent's
questions.

What holds for every format is ``datasets/core/agent_conversion.py``. Here the file names are all there is to say what an
image is of, so what each part of a name means is always asked, with what All-Well makes of the names as a suggestion.
The page takes a folder as it is and tells the person how many files fit; an agent is held to every file being accounted
for: one that fits no well, two that are the same image spelled twice and one that is damaged each stop the plan, by name.

**Only a new destination is offered.** The page can also group the images where they lie, which deletes the originals.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable
from pathlib import Path

from agent import links, plans
from agent.job_process import Failed, Job, Stopped
from agent.protocol import Refused
from datasets.core.agent_conversion import Conversion, ending, entries, no_path
from datasets.core.convert_marker import converted_wells
from datasets.core.dataset_paths import (
    DatasetPaths,
    destination_has_content,
    destination_is_complete_dataset,
    named_in_problem,
)
from datasets.import_loose import resume
from datasets.import_loose.apply import archive_falls_short, convert_to_new_destination
from datasets.import_loose.controls import build_specs
from datasets.import_loose.import_loose_compute import (
    ImageHeader,
    ImportPreview,
    group_files_by_well_counting,
    missing_planes,
    multipage_refusal,
    pictures_in,
    plane_groups,
    read_header,
    same_image_sentence,
    same_image_twice,
    scan_folder,
    some as _some,
)
from pipeline.czi_set import natural_key
from ui.controls.spec import ControlSpec
from domain.unfinished_dataset import stopped_in_place
from util.schema import SCHEMA_FIELDS, parse_schema, unknown_words, validate_schema
from util.schema_infer import infer_schema, sample_names


_TIFF = (".tif", ".tiff")
#: The parts of a name that say which image it is, besides the well.
_PLACE = ("channel", "fov", "timepoint")


@dataclasses.dataclass(frozen=True)
class LooseParams:
    filename_schema: str = ""
    filename_separator: str = ""
    leave_out_unmatched: bool = False
    workers: int = 0


class LooseConversion(Conversion):
    FORMAT, NOUN = "loose_images", "a folder of loose images"
    SETTINGS = frozenset({"filename_schema", "filename_separator", "leave_out_unmatched", "workers"})

    def work_out(self) -> None:
        settings, source = self.settings, self.source
        self.preview: ImportPreview | None = None
        self.by_well: dict[str, list[Path]] = {}
        self.images: dict[Path, ImageHeader] = {}
        self.uneven, self.short = "", 0
        if settings.workers < 0:
            raise Refused("workers must be 0 (automatic) or more.")
        self.files = ending(source, _TIFF)
        self.keep_clear()
        self._check_the_destination()
        broken = [p.name for p in entries(source) if p.name.lower().endswith(_TIFF) and p.is_symlink() and not p.exists()]
        if broken:
            raise Refused(f"{_some(broken)}: a link that leads nowhere, so the image is not there to read.")
        self.leave_out_the_rest(source)
        if self._ask_about_names():
            return
        self.params = LooseParams(settings.filename_schema, settings.filename_separator,
                                  bool(settings.leave_out_unmatched), settings.workers)
        self._read_the_names()
        self._look_for_an_interrupted_run()
        self._look_at_the_images()

    def page(self) -> dict[str, ControlSpec]:
        return build_specs(destination_rule=no_path)

    def no_use(self, name: str) -> str:
        if name == "leave_out_unmatched" and self.preview is not None and not self.preview.unparsed_files:
            return "every image's name gives a well."
        return ""

    def keep_clear(self) -> None:
        super().keep_clear()
        if self.dest is None:
            return
        if any(p.exists() and plans.file_id(p) == plans.file_id(self.source) for p in self.dest.parents):
            raise Refused(f"{self.dest} lies inside the folder of source images. Choose a new folder outside it for the "
                          "dataset.")

    def _check_the_destination(self) -> None:
        if self.dest is None:
            return
        problem = named_in_problem(self.dest)
        if problem:
            raise Refused(f"{self.dest}: {problem}")
        # What an interrupted conversion left is judged once the names are read (:meth:`_look_for_an_interrupted_run`).
        if not resume.interrupted(self.dest):
            self._refuse_what_it_holds()

    def _refuse_what_it_holds(self) -> None:
        dest = DatasetPaths(root=self.dest, in_dir=self.dest / "in", out_dir=self.dest / "out")
        if destination_is_complete_dataset(dest):
            raise Refused(f"{self.dest}: Already holds a finished dataset. Choose an empty folder.")
        if destination_has_content(dest):
            raise Refused(f"{self.dest}: Already has files under 'in' or 'out', and this conversion adds to nothing that is "
                          "there. Choose a new, empty folder.")

    def _look_for_an_interrupted_run(self) -> None:
        """Keep the wells an interrupted run of this same conversion made; refuse those of another."""
        if self.dest is None:
            return
        this_run = resume.signature(self.source, self.params.filename_schema, self.params.filename_separator, self.by_well)
        problem = resume.refusal(self.dest, this_run)
        if problem:
            raise Refused(f"{self.dest}: {problem}")
        found = resume.state(self.dest, this_run)
        if not found.resumable:
            self._refuse_what_it_holds()
            return
        there = set(converted_wells(self.dest))
        self.kept = [well for well in self.writes if well in there]
        self.resume_hint = found.hint() if self.kept else ""

    # ── the names ───────────────────────────────────────────────────────────

    def _ask_about_names(self) -> bool:
        settings = self.settings
        unsaid = [n for n in ("filename_schema", "filename_separator") if getattr(settings, n) is None]
        if not unsaid:
            return False
        names = [p.name for p in self.files]
        guess = infer_schema(sample_names([p.stem for p in self.files]))
        usable = guess is not None and {"well", "channel"} <= set(guess.fields)
        ask = (
            f"The names of the {len(names)} images say what each one is of, and what each part of a name means is not certain. "
            f"The names look like {_some(names, 3)}. Give filename_schema, the parts in order with a colon between them, each "
            f"one of {', '.join(SCHEMA_FIELDS)}, and filename_separator, what stands between the parts in a name. "
            "\"well\" and \"channel\" are needed; a part that means nothing is \"ignore\".")
        if guess is not None:
            ask += f" All-Well's own reading of the names: {guess.summary()} {guess.shortfall()}".rstrip()
        ask += (" That is under suggested: show it to the person beside a few names and give it only if they agree." if usable
                else " All-Well finds no layout in them that has both, so ask the person how the files are named.")
        asked = plans.question(unsaid, ask)
        if usable:
            asked["suggested"] = {"filename_schema": guess.schema_str, "filename_separator": guess.separator}
        self.questions.append(asked)
        return True

    def _read_the_names(self) -> None:
        given, sep = self.params.filename_schema, self.params.filename_separator
        if not sep:
            raise Refused("filename_separator is empty. Give the character or text that stands between the parts of a name.")
        # ``parse_schema`` takes a word it does not know for "ignore", so a misspelt one would silently lose its meaning.
        unknown = unknown_words(given) + [word for word in given.strip().split(":") if not word]
        if unknown:
            raise Refused(f"filename_schema has {', '.join(map(repr, unknown))}, which is none of {', '.join(SCHEMA_FIELDS)}.")
        self.schema = schema = parse_schema(given)
        twice = [f"\"{n}\" may appear at most once in the schema." for n in ("fov", "timepoint") if schema.count(n) > 1]
        errors = [*validate_schema(schema), *twice]
        if errors:
            raise Refused(" ".join(errors))
        if stopped_in_place(self.source):
            raise Refused(resume.STOPPED_COPY)
        self.preview = scan_folder(self.source, filename_schema=given, filename_sep=sep)
        self.by_well, _links = group_files_by_well_counting(self.source, filename_schema=given, filename_sep=sep)
        if not self.by_well:
            raise Refused(f"{self.preview.summary()} The names look like {_some([p.name for p in self.files], 3)}, and "
                          f"the schema given is {given!r} with the separator {sep!r}.")
        self.files = sorted(p for files in self.by_well.values() for p in files)
        self._ask_about_unmatched(sorted(Path(p) for p in self.preview.unparsed_files))
        self._refuse_ill_fitting()
        self._refuse_two_for_one_place()
        if self.preview.problem():
            raise Refused(self.preview.problem())
        slots = {name: schema.index(name) for name in ("fov", "timepoint") if name in schema}
        self.fields = {well: len({self._part(p, "fov") for p in files}) if "fov" in slots else 1
                       for well, files in sorted(self.by_well.items())}
        self.writes = list(self.fields)
        self._count_what_is_missing()

    def _ask_about_unmatched(self, unmatched: list[Path]) -> None:
        self.beside = unmatched
        if not unmatched:
            return
        names = [p.name for p in unmatched]
        says = (f"{len(names)} of the {self.preview.examined} images have a name in which the schema finds no well"
                f"{' or no plane number' if 'z' in self.schema else ''}: {_some(names)}.")
        if self.settings.leave_out_unmatched is None:
            self.questions.append(plans.question(["leave_out_unmatched"], (
                f"{says} Go on without them (true)? If they belong to the plate, the schema is wrong or the files must be "
                "renamed by the person first."), [True]))
        elif not self.settings.leave_out_unmatched:
            raise Refused(f"{says} They cannot be placed. Give a schema that fits them, or have the person rename them.")
        self.leave_out("images whose names give no well", names)

    def _parts(self, path: Path) -> list[str]:
        return path.stem.split(self.params.filename_separator)

    def _part(self, path: Path, name: str) -> str:
        return self._parts(path)[self.schema.index(name)] if name in self.schema else ""

    def _refuse_ill_fitting(self) -> None:
        """A name with a part too many or too few is read all the same, with every part after it taken for another."""
        n = len(self.schema)
        other = [p.name for p in self.files if len(self._parts(p)) != n]
        if other:
            raise Refused(f"{len(other)} image(s) have a well where the schema says, but not the {n} parts it names: "
                          f"{_some(other)}. Their other parts would be read wrongly. Give a schema that fits every image, or "
                          "have the person rename these or take them out of the folder.")
        for name in _PLACE:
            empty = [p.name for p in self.files if name in self.schema and not self._part(p, name).strip()]
            if empty:
                raise Refused(f"The {name} is empty in the name of {_some(empty)}.")

    def _refuse_two_for_one_place(self) -> None:
        twice = same_image_twice(self.by_well, self.schema, self.params.filename_separator)
        if twice:
            raise Refused(f"{same_image_sentence(*twice[0])} All-Well does not choose between them. If another part of the "
                          "names tells them apart, the schema is wrong; otherwise have the person take one out.")

    def _count_what_is_missing(self) -> None:
        """Images some fields of the plate have and others lack: read as a whole plate, it would hide them."""
        held = {(well, self._part(p, "fov"), self._part(p, "timepoint"), self._part(p, "channel"))
                for well, files in self.by_well.items() for p in files}
        fields = {(well, fov) for well, fov, _tp, _channel in held}
        lacking = sorted({f"{well} {fov} {tp} {channel}".replace("  ", " ") for well, fov in fields
                          for tp in {h[2] for h in held} for channel in {h[3] for h in held}
                          if (well, fov, tp, channel) not in held}, key=natural_key)
        if lacking:
            self.uneven = (f"{len(lacking)} image(s) that other fields of the plate have are not in the folder: "
                           f"{_some(lacking)}. The dataset will lack them too.")

    # ── the images ──────────────────────────────────────────────────────────

    def _look_at_the_images(self) -> None:
        bad = []
        for path in self.files:
            try:
                self.images[path] = read_header(path)
            except Exception as exc:  # whatever a damaged file makes its reader raise, it is that file's name that helps
                bad.append(f"{path.name} ({exc})")
        if bad:
            raise Refused(f"{len(bad)} image(s) cannot be read: {_some(bad)}. Have the person copy them again or take them out "
                          "of the folder.")
        self.groups: dict[str, dict[str, list[Path]]] = {}
        if "z" not in self.schema:
            return
        for path, image in self.images.items():
            pictures = max(image.pages, pictures_in(path))
            if pictures > 1:
                raise Refused(multipage_refusal(path.name, pictures))
            if image.color:
                raise Refused(f"{path.name} is a color image, and a plane of a stack holds one channel.")
        together: dict[str, list[Path]] = {}
        for well, files in self.by_well.items():
            self.groups[well] = plane_groups(files, self.schema, self.params.filename_separator)[0]
            together.update(self.groups[well])
        for files in together.values():
            first = self.images[files[0]]
            for path in files[1:]:
                if self.images[path] != first:
                    raise Refused(f"{files[0].name} and {path.name} are planes of one image and differ in size or kind.")
        self.short = len(missing_planes(together, self.schema, self.params.filename_separator))

    def _depth(self) -> int:
        if "z" in self.schema:
            return max(len(files) for groups in self.groups.values() for files in groups.values())
        return max(image.pages for image in self.images.values())

    # ── the answer ──────────────────────────────────────────────────────────

    def record(self) -> dict:
        return {**super().record(), "files": plans.identities(sorted({*self.files, *self.beside}))}

    def _named(self, name: str) -> list[str]:
        return sorted({self._part(p, name) for p in self.files} - {""}, key=natural_key)

    def found(self) -> dict | None:
        if not self.images:
            return None
        first = next(iter(self.images.values()))
        return {
            "wells": self.writes, "wells_named_by": "the file names", "fields_per_well": self.fields,
            "channels": self._named("channel"), "timepoints": self._named("timepoint"), "z_planes": self._depth(),
            "image_px": [first.width, first.height],
            "metadata": "Pixel size, Z step and times are not read from loose images. The analysis asks for what it needs."}

    def summary(self) -> str:
        return self.preview.summary()

    def timepoints(self) -> list[str]:
        return self._named("timepoint")

    def size_of(self, wells: list[str]) -> tuple[int, int]:
        files = [p for well in wells for p in self.by_well[well]]
        images = sum(len(self.groups[well]) for well in wells) if self.groups else len(files)
        return images, sum(p.stat().st_size for p in files)

    def notes(self) -> list[str]:
        if not self.images:
            return []
        said = [self.uneven]
        if len(set(self.fields.values())) > 1:
            said.append("The wells hold different numbers of fields: "
                        f"{_some([f'{well} {count}' for well, count in self.fields.items()], 12)}.")
        kinds = sorted({f"{i.width} x {i.height} {i.dtype}" for i in self.images.values()})
        if len(kinds) > 1:
            said.append(f"The images are not all of one size and kind: {_some(kinds)}.")
        depths = sorted({i.pages for i in self.images.values()})
        if len(depths) > 1:
            said.append(f"The files hold different numbers of planes: {_some([str(d) for d in depths])}.")
        color = [p.name for p, i in self.images.items() if i.color]
        if color:
            said.append(f"{len(color)} file(s) are color images ({_some(color, 3)}). The analysis reads one only when its "
                        "colors are all the same grey.")
        if self.short:
            said.append(f"{self.short} image(s) have fewer Z planes than others of their channel. They are stacked from the "
                        "planes they have.")
        return said

    def not_offered(self) -> list[str]:
        return ["All-Well's own page can also group the images in the folder they are in, which deletes the originals. That is "
                "not done for an agent: raw files are only read."]

    def makes(self) -> dict:
        return links.makes(
            self.dest, wells=self.fields, channels=self._named("channel"), timepoints=self._named("timepoint"),
            z_planes=self._depth(), pixel_size_um=None, schema=":".join(f for f in self.schema if f != "z"),
            separator=self.params.filename_separator, recorded=False)

    # ── the job ─────────────────────────────────────────────────────────────

    def convert(self, job: Job, on_well: Callable[[str, int, int], None]) -> dict:
        params = self.params
        job.progress(stage="Writing the wells")
        try:
            summary = convert_to_new_destination(
                self.source, self.dest, filename_schema=params.filename_schema, filename_sep=params.filename_separator,
                workers=params.workers, log=job.log, is_cancelled=job.stop_asked,
                progress=lambda well, stage: on_well(well, stage == "done", 1))
        except ValueError as exc:
            if job.stop_asked():
                raise Stopped from exc
            raise Refused(str(exc)) from exc
        job.progress(stage="Checking what was written against the images")
        for well, files in self.by_well.items():
            lacks = archive_falls_short(self.dest / "in" / f"{well}.zip", files, groups=self.groups.get(well))
            if lacks:
                raise Failed(f"The archive of well {well} is not what its images are: {lacks}.")
        job.log(summary)
        return {"summary": summary, "folder_to_analyse": str(self.dest), "channel_tokens": self._named("channel"),
                "timepoints": self._named("timepoint"), "wells": self.writes, "wells_kept": self.kept,
                "images_written": self.size_of(self.writes)[0],
                "shortfall": {"images_missing": {}, "of_those_unreadable": {}, "stacks_short_of_planes": self.short,
                              "details": plans.named(self._short_stacks())} if self.short else None}

    def _short_stacks(self) -> list[str]:
        together = {member: files for groups in self.groups.values() for member, files in groups.items()}
        lacking = missing_planes(together, self.schema, self.params.filename_separator)
        return [f"{member}: without plane {', '.join(map(str, gone))}" for member, gone in sorted(lacking.items())]
