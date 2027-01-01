"""Pure preview scanner for the Import Loose Folder feature.

Mirrors ``well_plate_zipper._extract_well_from_filename``'s rule exactly —
schema-position lookup, ``canonical_well_label``, and ``os.path.isfile`` to
drop dangling symlinks the way ``os.walk`` lists them — so this preview and
the executor (which shells out to ``pipeline/well_plate_zipper.py`` for the in-place
mode, or writes zips directly for the new-destination mode) can never
disagree about what counts as a match. It deliberately does **not** call
``well_plate_zipper.group_by_well`` directly: that function ``print()``s
unconditionally (a scan banner, a per-5000-files progress line, a completion
line) to give the Analyze log something to show during a long directory
walk, and calling it in-process here would pollute this app's own captured
output stream with lines meant for a subprocess's stdout.
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from functools import lru_cache
from pathlib import Path

import tifffile

from datasets.import_loose import archived, resume
from pipeline.czi_set import natural_key
from pipeline.zstack import open_stack, page_count
from domain.unfinished_dataset import in_place_run, stopped_in_place, well_folders
from util.aw_safe import swallow
from util.image_exts import is_run_input_member
from util.schema import parse_schema
from util.well_token import canonical_well_label
from util.z_words import depth_range, planes_phrase

_IMAGE_SUFFIXES = (".tif", ".tiff")

#: How many of the matched files the preview opens to ask whether they hold several pages. The count says which
#: kind of folder this is, and a handful of files, spread through the sorted list, answers that as well as all of
#: them would; opening every file of a plate on the GUI thread (on a network share a round trip each) is the cost
#: ``tests/test_import_loose_scan_cost.py`` exists to keep out of the preview.
_MULTIPAGE_PROBE_CAP = 16

_NUMBER = re.compile(r"\d+")


def _well_index(schema: list[str]) -> int | None:
    try:
        return schema.index("well")
    except ValueError:
        return None


def _field_index(schema: list[str], field_name: str) -> int | None:
    try:
        return schema.index(field_name)
    except ValueError:
        return None


def z_number(token: str) -> int | None:
    """The plane number a ``z`` slot's token carries (``z03`` -> 3, ``Z10`` -> 10), or ``None`` for a token with no
    digits in it (empty, ``zA``): that file is not a plane of anything."""
    found = _NUMBER.search(token)
    return int(found.group()) if found else None


def _z_token(name: str, z_idx: int, sep: str) -> int | None:
    """The plane number in file *name*'s ``z`` slot, or ``None`` when the name has no such slot or it has no digits."""
    parts = os.path.splitext(name)[0].split(sep)
    return z_number(parts[z_idx]) if z_idx < len(parts) else None


def plane_groups(
    paths, schema: list[str], sep: str,
) -> tuple[dict[str, list[Path]], list[Path]]:
    """Group per-plane files into the stacks they make, and say which files are not planes of any stack.

    The first value is ``member name -> its plane files, in plane order``: the member name is the file name with the
    ``z`` slot and its separator removed (``exp_GFP_A01_f0_t0_z03.tif`` -> ``exp_GFP_A01_f0_t0.tif``), and the order
    is the *numeric* order of the ``z`` tokens, so ``z2`` comes before ``z10``. The second is every file left out of
    every group: one whose ``z`` slot is missing or has no digits, and the later of two files that name the same
    plane (``z3`` and ``z03``), which cannot both be that plane. Nothing is guessed into a stack.

    A schema with no ``z`` slot has nothing to stack: every file is a group of one under its own name.
    """
    z_idx = _field_index(schema, "z")
    if z_idx is None:
        return {Path(p).name: [Path(p)] for p in paths}, []
    members: dict[str, list[Path]] = {}
    left_out: list[Path] = []
    for raw in paths:
        path = Path(raw)
        stem, suffix = os.path.splitext(path.name)
        parts = stem.split(sep)
        if z_idx >= len(parts) or z_number(parts[z_idx]) is None:
            left_out.append(path)
            continue
        member = sep.join(parts[:z_idx] + parts[z_idx + 1:]) + suffix
        members.setdefault(member, []).append(path)
    groups: dict[str, list[Path]] = {}
    for member, files in members.items():
        # Both files of a duplicated plane stay in the group: which one is plane 3 is not for this function to guess,
        # and :func:`plane_conflicts` names them so the run is refused.
        groups[member] = sorted(files, key=lambda p: (_z_token(p.name, z_idx, sep), p.name))
    return groups, left_out


def stack_groups(paths, schema: list[str], sep: str) -> dict[str, list[Path]]:
    """``member name -> plane files in plane order`` — the first half of :func:`plane_groups`."""
    return plane_groups(paths, schema, sep)[0]


def plane_base(paths, schema: list[str], sep: str) -> int:
    """The number the first plane carries: 0 when a channel that has a stack names plane 0 (``z00``), else 1.

    A channel whose files carry one plane number only (a brightfield image taken once, named ``z1``) has no stack and
    does not vote (:func:`channel_bases`); a run with no stack at all falls back to asking every file. Plane indices
    are 0-based in the original acquisition order, so a plane's index is its number minus this.
    It is asked of *every* file of the run, not of one well, so a well that happens to lack plane 0 is not numbered
    one off from its neighbours.
    """
    z_idx = _field_index(schema, "z")
    if z_idx is None:
        return 1
    voting = channel_bases(paths, schema, sep)
    if voting:
        return 0 if 0 in voting.values() else 1
    for raw in paths:
        if _z_token(Path(raw).name, z_idx, sep) == 0:
            return 0
    return 1


def plane_indices(files, schema: list[str], sep: str, base: int) -> list[int]:
    """The original 0-based plane indices of *files* (one group of :func:`stack_groups`), in the order given."""
    z_idx = _field_index(schema, "z")
    return [_z_token(Path(f).name, z_idx, sep) - base for f in files]


def missing_planes(
    groups: dict[str, list[Path]], schema: list[str], sep: str,
) -> dict[str, tuple[int, ...]]:
    """Which stacks hold fewer planes than the others of their channel, and which plane numbers each lacks.

    A channel's depth is the union of the plane numbers its groups carry, because channels differ in depth on an
    ordinary acquisition (a fluorescence channel of 11 planes beside one brightfield plane) and only a plane that
    *some* image of the same channel has makes another image short. Keys are the member names.
    """
    z_idx = _field_index(schema, "z")
    channel_idx = _field_index(schema, "channel")
    if z_idx is None:
        return {}

    def channel_of(files) -> str:
        parts = os.path.splitext(files[0].name)[0].split(sep)
        return parts[channel_idx] if channel_idx is not None and channel_idx < len(parts) else ""

    numbers = {m: {_z_token(f.name, z_idx, sep) for f in files} for m, files in groups.items()}
    wanted: dict[str, set[int]] = {}
    for member, files in groups.items():
        wanted.setdefault(channel_of(files), set()).update(numbers[member])
    lacking: dict[str, tuple[int, ...]] = {}
    for member, files in groups.items():
        gone = wanted[channel_of(files)] - numbers[member]
        if gone:
            lacking[member] = tuple(sorted(gone))
    return lacking


def plane_conflicts(groups: dict[str, list[Path]], schema: list[str], sep: str) -> list[str]:
    """One sentence per plane that two or more files claim (``z3`` and ``z03`` of one image): neither can be chosen."""
    z_idx = _field_index(schema, "z")
    found: list[str] = []
    if z_idx is None:
        return found
    for member, files in groups.items():
        by_number: dict[int, list[Path]] = {}
        for f in files:
            by_number.setdefault(_z_token(f.name, z_idx, sep), []).append(f)
        for number, claimants in sorted(by_number.items()):
            if len(claimants) > 1:
                found.append(
                    f"{claimants[0].name} and {claimants[1].name} both hold plane {number} of {member}. "
                    "Remove or rename one so that each plane appears once.")
    return found


def channel_bases(paths, schema: list[str], sep: str) -> dict[str, int]:
    """``channel -> the number its first plane carries`` (0 when it has a plane numbered 0, else 1), for the channels
    that have a stack. A channel whose files carry a single plane number has no stack, so its numbering is moot and
    it is left out: its files are written as they are."""
    z_idx = _field_index(schema, "z")
    channel_idx = _field_index(schema, "channel")
    lowest: dict[str, int] = {}
    seen: dict[str, set[int]] = {}
    if z_idx is None:
        return {}
    for raw in paths:
        parts = os.path.splitext(Path(raw).name)[0].split(sep)
        number = z_number(parts[z_idx]) if z_idx < len(parts) else None
        if number is None:
            continue
        channel = parts[channel_idx] if channel_idx is not None and channel_idx < len(parts) else ""
        lowest[channel] = min(number, lowest.get(channel, number))
        seen.setdefault(channel, set()).add(number)
    return {c: 0 if n == 0 else 1 for c, n in lowest.items() if len(seen[c]) > 1}


def base_conflict(paths, schema: list[str], sep: str) -> str:
    """A sentence when two channels of one run number their planes differently (one from 0, one from 1), else ``""``.
    Shifting one of them to agree would be a guess about which plane is which."""
    bases = channel_bases(paths, schema, sep)
    zero = sorted(c for c, b in bases.items() if b == 0)
    one = sorted(c for c, b in bases.items() if b == 1)
    if zero and one:
        return (f"Channel {', '.join(zero)} numbers its planes from 0 but {', '.join(one)} from 1. "
                "Rename the files so that one run numbers its planes one way.")
    return ""


def stack_problem(paths, schema: list[str], sep: str) -> str:
    """Why *paths* cannot be stacked (a duplicated plane, or channels numbered differently), or ``""``."""
    if "z" not in schema:
        return ""
    groups, _left_out = plane_groups(paths, schema, sep)
    conflicts = plane_conflicts(groups, schema, sep)
    return conflicts[0] if conflicts else base_conflict(paths, schema, sep)


def multipage_refusal(name: str, planes: int) -> str:
    """The sentence for a multi-page file met under a schema that names ``z``: a stack of stacks has no meaning."""
    return (f"{name} already holds {planes} planes, and the schema names a z slot. "
            "Remove z from the schema to keep these files as they are.")


# ── what would be packed and should not be, unseen ───────────────────────────
#
# An agent's plan refuses these. The page says them and leaves it to the person.

#: The parts of a name that say which image it is, besides the well and the plane.
_PLACE = ("channel", "fov", "timepoint")


@dataclass(frozen=True)
class ImageHeader:
    """What a file's headers say of the image in it."""

    width: int
    height: int
    dtype: str
    pages: int
    color: bool


def read_header(path: Path) -> ImageHeader:
    """Read *path*'s headers, no pixel. Raises for a file that is no whole TIFF image."""
    size = path.stat().st_size
    if not size:
        raise ValueError("it is empty")
    with open_stack(path) as stack:
        rows, columns, dtype, depth = stack.header()
        color = stack.kind == "colour"
    with tifffile.TiffFile(path) as tif:
        ends = max((at + count for page in tif.pages for at, count in zip(page.dataoffsets, page.databytecounts)), default=0)
    if ends > size:
        raise ValueError(f"its images need {ends} bytes and it holds {size}, so it was not copied whole")
    return ImageHeader(columns, rows, str(dtype), depth, color)


def unreadable_images(
    paths: Iterable[Path], *, stop: Callable[[], bool] = lambda: False, known: dict | None = None,
) -> list[tuple[str, str]]:
    """``(file name, what is wrong)`` for each of *paths* that is no whole TIFF image. It opens every file, so it is not
    for the UI thread. *stop* ends it early. *known* keeps the answers between calls, by path, size and time."""
    known = {} if known is None else known
    bad = []
    for path in paths:
        if stop():
            break
        try:
            stat = path.stat()
            key = (str(path), stat.st_size, stat.st_mtime_ns)
            if key not in known:
                known[key] = _what_is_wrong(path)
            wrong = known[key]
        except OSError as exc:
            wrong = str(exc)
        if wrong:
            bad.append((path.name, wrong))
    return sorted(bad)


def _what_is_wrong(path: Path) -> str:
    try:
        read_header(path)
    except Exception as exc:  # whatever a damaged file makes its reader raise, it is that file's name that helps
        return str(exc) or type(exc).__name__
    return ""


def some(names: list[str], most: int = 5) -> str:
    return ", ".join(names[:most]) + (f" and {len(names) - most} more" if len(names) > most else "")


def unreadable_sentence(bad: list[tuple[str, str]], schema: Iterable[str], *, done: bool = False) -> str:
    """What the page says of *bad* (:func:`unreadable_images`) before a run, or, when *done*, after it; or ``""``."""
    if not bad:
        return ""
    what = ("were packed as they are" if done else
            "a stack that needs one of them cannot be made" if "z" in schema else "would be packed as they are")
    joined = "," if "z" in schema and not done else ""
    return f"{len(bad)} image(s) cannot be read{joined} and {what}: {some([f'{name} ({why})' for name, why in bad])}."


@lru_cache(maxsize=4096)
def _plain(text: str) -> str:
    """*text* as it reads whatever its case and however its numbers are padded: ``F01`` and ``f1`` are one field."""
    return _NUMBER.sub(lambda digits: str(int(digits.group())), text.casefold())


def same_image_twice(by_well: dict[str, list[Path]], schema: list[str], sep: str) -> list[tuple[Path, Path]]:
    """Files that by *schema* are the same image as one before them, each with that one. From the names alone."""
    slots = [i for i in (_field_index(schema, name) for name in _PLACE) if i is not None]
    z_idx = _field_index(schema, "z")
    twice = []

    def place(path: Path) -> tuple:
        parts = path.name.rpartition(".")[0].split(sep)
        n = len(parts)
        where = [_plain(parts[i]) if i < n else "" for i in slots]
        if z_idx is not None:
            where.append(z_number(parts[z_idx]) if z_idx < n else None)
        return tuple(where)

    for _well, files in sorted(by_well.items()):
        # This runs over every name of a plate at each keystroke in the schema, so the files are put in order, which
        # costs more than the rest, only where there is something to name.
        if len({place(path) for path in files}) == len(files):
            continue
        taken: dict[tuple, Path] = {}
        for path in sorted(files):
            first = taken.setdefault(place(path), path)
            if first is not path:
                twice.append((first, path))
    return twice


def same_image_sentence(first: Path, second: Path) -> str:
    return (f"{first.name} and {second.name} are the same image by this schema: one well, channel, field, timepoint and "
            "plane.")


@dataclass(frozen=True)
class ImportPreview:
    """What a loose-TIF folder will convert into, without writing anything."""

    wells: tuple[str, ...] = ()
    fovs: tuple[str, ...] = ()
    timepoints: tuple[str, ...] = ()
    channels: tuple[str, ...] = ()
    examined: int = 0
    matched: int = 0
    unparsed_files: tuple[str, ...] = field(default_factory=tuple)
    #: Images found *below* the top level when the top level held none. Only
    #: counted in that case — it is the difference between "your schema is
    #: wrong" and "your images are one folder further down", and nothing else
    #: on the page can tell those apart.
    nested_count: int = 0
    #: The parsed schema this preview was taken with, so the summary can leave
    #: out the fields the schema never mentioned instead of reporting a count
    #: for them.
    schema_fields: tuple[str, ...] = field(default_factory=tuple)
    #: Well-named subfolders already sitting at the top level that hold TIFs.
    #: The in-place mode converts **every** well folder it finds — including
    #: ones it did not create — because that is what leaves the folder in a
    #: uniform, ready-to-run layout and what lets an interrupted run resume.
    #: The preview otherwise never mentions them: it is loose-TIF-only and
    #: non-recursive, so a user reading "2 well(s)" had no way to know four
    #: more folders would be zipped and have their TIFs deleted. This is that
    #: scope, measured with the same walk, so what the page promises and what
    #: the run does are the same list.
    existing_well_folders: tuple[str, ...] = field(default_factory=tuple)
    #: An in-place run was stopped here, and this preview is of what running it again would take up.
    stopped: bool = False
    #: Whether that run recorded its schema and separator, and they are these (``resume.other_settings``).
    settings_recorded: bool = False
    #: With *stopped*: each image that would not be packed because its place is taken, with why.
    left_out: tuple[tuple[str, str], ...] = field(default_factory=tuple)
    #: With *stopped*: each image whose name, or whose stack, is in a zip or a well folder already. Only the run, which compares
    #: them, can say whether it is the same.
    beside: tuple[str, ...] = field(default_factory=tuple)
    #: With *stopped*: how many of ``unparsed_files`` match the schema and are in the folder of another well.
    misplaced: int = 0
    #: With *stopped*: each ``(archive, well folder)`` of which the archive cannot be read, so the folder would not be packed.
    damaged: tuple[tuple[str, str], ...] = field(default_factory=tuple)
    #: When the schema names ``z``: the distinct numbers of planes the stacks will hold, sorted. Empty otherwise.
    z_planes: tuple[int, ...] = field(default_factory=tuple)
    #: When the schema names ``z``: how many stacks hold fewer planes than the others of their channel.
    short_stacks: int = 0
    #: How many of the files the preview opened hold several pages (``_MULTIPAGE_PROBE_CAP`` files are opened,
    #: header only), and the distinct numbers of pages they hold, sorted.
    multipage_files: int = 0
    multipage_planes: tuple[int, ...] = field(default_factory=tuple)
    #: The same schema with its ``z`` slot taken out — what the archives follow after stacking — or ``""`` when the
    #: schema has none.
    schema_without_z: str = ""
    #: The sentence refusing a run, when the schema names ``z`` and a multi-page file was found; otherwise ``""``.
    multipage_refusal: str = ""
    #: The number the first plane carries across the run (0 or 1), or ``None`` when the schema names no ``z``.
    plane_base: int | None = None
    #: The sentence refusing a run whose planes cannot be stacked: two files claiming one plane, or channels numbered
    #: from 0 and from 1. ``""`` otherwise.
    stack_conflict: str = ""
    #: The matched files, well by well.
    files: tuple[Path, ...] = field(default_factory=tuple, repr=False)
    #: Files that are the same image as another by the schema, each with that other (:func:`same_image_twice`).
    twice: tuple[tuple[Path, Path], ...] = field(default_factory=tuple, repr=False)

    def twice_note(self, *, done: bool = False) -> str:
        """What the page says of images that are there twice before a run, or, when *done*, after it; or ``""``."""
        if not self.twice:
            return ""
        rest = len(self.twice) - 1
        more = f", and so {'were' if done else 'would'} {rest} more such pair(s)" if rest else ""
        if done:
            return f"{same_image_sentence(*self.twice[0])} Both were packed{more}."
        return (f"{same_image_sentence(*self.twice[0])} Both would be packed{more}. If another part of the names tells them "
                "apart, the schema is wrong; otherwise take one out of the folder.")

    def problem(self) -> str:
        """Why a run cannot start from this folder, or ``""``: a multi-page file under a schema that names ``z``, two
        files claiming one plane, or channels whose planes are numbered differently."""
        return self.multipage_refusal or self.stack_conflict

    def can_run(self) -> bool:
        """Whether there is something for a run to do: images to zip, or an earlier in-place run to finish."""
        return bool(self.wells) or self._only_to_finish()

    def _only_to_finish(self) -> bool:
        """Whether every image is in an archive and the stopped run has only the rest to do. That no image is left that the
        schema matches says so only for the schema that run had, or for one that matches some image."""
        return self.stopped and not self.wells and (
            self.settings_recorded or not self.examined or len(self.unparsed_files) < self.examined)

    def not_packed_notes(self) -> list[str]:
        """What a run that finishes a stopped one would leave out, and what to do about it first."""
        notes = []
        if self.left_out:
            name, why = self.left_out[0]
            rest = len(self.left_out) - 1
            more = f" The same is true of {rest} more image(s)." if rest else ""
            notes.append(f"{name} will not be packed, because {why}.{more} Take it out of the folder first, or "
                         "the folder stays unfinished.")
        if self.beside:
            notes.append(f"{len(self.beside)} image(s) have the name, or belong to the stack, of an image that is already in a zip or a "
                         f"well folder: {some(list(self.beside))}. The run compares them. Those that are the same are deleted; any "
                         "other stays where it is, and the folder stays unfinished.")
        notes += [f"{archive} is damaged, so {folder}/ will not be packed. Move {archive} out of the folder first, and {folder}/ "
                  "is zipped with the rest." for archive, folder in self.damaged]
        return notes

    def summary(self) -> str:
        """One line describing what this folder will become — or, when that is
        nothing, *which* of the three reasons applies.

        A single "No files matched the schema." covered all three, and two of
        them are not about the schema at all: a folder whose images are one
        level down (this tool reads only the top level) and a folder with no
        images in it. Both sent the user off to rebuild a schema that was never
        the problem.
        """
        if self.stopped:
            head = "Zip Loose Folder was stopped while zipping this folder. Run it again to finish."
            if self._only_to_finish():
                if self.left_out or self.damaged or self.beside:
                    return head
                return f"{head} Every image {'that matches the schema ' if self.unparsed_files else ''}is already in an archive."
            return f"{head} {replace(self, stopped=False).summary()}"
        if not self.examined:
            if self.nested_count:
                return (
                    "No images directly in this folder — "
                    f"{self.nested_count} found in subfolders, and this tool "
                    "reads only the top level."
                )
            return "No .tif/.tiff files in this folder."
        if not self.matched:
            return (
                f"None of the {self.examined} image(s) here match the schema — "
                "check the separator and the field positions."
            )
        parts = [f"{len(self.wells)} well(s)"]
        # Only report a dimension the schema actually names. Reporting "1 FOV(s)
        # × 0 timepoint(s)" for a schema holding neither invents one number and
        # states the other as a measurement.
        if "fov" in self.schema_fields:
            parts.append(f"{len(self.fovs)} FOV(s)")
        if "timepoint" in self.schema_fields:
            parts.append(f"{len(self.timepoints)} timepoint(s)")
        line = " × ".join(parts)
        if "channel" in self.schema_fields:
            line += f" · channels: {', '.join(self.channels) or '(none)'}"
        if "z" in self.schema_fields and self.z_planes:
            line += f" · {planes_phrase(self.z_planes[-1], self.z_planes[0])} per image, stacked into one file each"
            if self.plane_base is not None:
                line += f", planes numbered from {self.plane_base}"
            if self.short_stacks:
                line += f" ({self.short_stacks} short of planes)"
        if self.multipage_files:
            line += f". Multi-page TIFs: {depth_range(self.multipage_planes[-1], self.multipage_planes[0])} planes each"
        return line

    def existing_folder_note(self) -> str:
        """A sentence naming the well folders already in this folder that an
        in-place run will also zip, or ``""``.

        The in-place mode's scope is every well folder under the source, not
        only the wells it groups from the loose TIFs, and those folders have
        their TIFs deleted too. Nothing on the page said so, which made the
        preview an understatement of a destructive operation rather than a
        description of it.
        """
        if not self.existing_well_folders:
            return ""
        names = ", ".join(self.existing_well_folders[:6])
        more = "" if len(self.existing_well_folders) <= 6 else ", …"
        return (
            f"{len(self.existing_well_folders)} well folder(s) already in this "
            f"folder ({names}{more}) will also be zipped, and their TIFs "
            "deleted, by an in-place run."
        )


@dataclass(frozen=True)
class _WalkResult:
    by_well: dict           # well -> list[Path], matched + readable
    fovs: set
    timepoints: set
    channels: set
    examined: int
    unreadable_count: int
    unparsed_files: list


def _iter_files(top: str, recursive: bool, classify: bool = True):
    """Every non-directory entry under *top*, top-down, as a ``DirEntry``.

    The listing ``os.walk`` would produce (a symlink to a directory counts as a
    directory and is not descended into; an unreadable directory is skipped),
    but yielding the ``DirEntry`` itself so a caller can ask it about the file
    without a second ``stat``.

    ``classify=False`` (top level only) yields every entry without asking
    whether it is a directory. On a filesystem that does not report entry types
    that question is a ``stat`` per entry, and the one caller that passes it --
    the preview -- only looks at names.
    """
    if not classify and not recursive:
        try:
            with os.scandir(top) as flat:
                yield from flat
        except OSError:
            return
        return
    try:
        it = os.scandir(top)
    except OSError:
        return
    subdirs: list[str] = []
    with it:
        for entry in it:
            try:
                is_dir = entry.is_dir()
            except OSError:
                is_dir = False
            if is_dir:
                if recursive and not entry.is_symlink():
                    subdirs.append(entry.path)
            else:
                yield entry
    for sub in subdirs:
        yield from _iter_files(sub, recursive)


def _walk(
    search_dir: Path, *, schema: list[str], sep: str, recursive: bool,
    check_readable: bool = True,
) -> _WalkResult:
    """The one directory walk both :func:`scan_folder` and
    :func:`group_files_by_well` build on, so the preview and the executor
    match the same names.

    *check_readable* is whether each matched entry is asked if it is a real
    file, which is what drops a dangling symlink (and a directory named like an
    image). The executor needs that; the preview does not and leaves it out,
    because on a filesystem that reports no entry types it is a ``stat`` per
    file, on the GUI thread, before the user has pressed anything.
    """
    well_idx = _well_index(schema)
    fov_idx = _field_index(schema, "fov")
    tp_idx = _field_index(schema, "timepoint")
    channel_idx = _field_index(schema, "channel")
    z_idx = _field_index(schema, "z")

    by_well: dict[str, list[Path]] = {}
    fovs: set[str] = set()
    timepoints: set[str] = set()
    channels: set[str] = set()
    examined = 0
    unreadable = 0
    unparsed: list[str] = []

    for entry in _iter_files(str(search_dir), recursive, classify=check_readable):
        fname = entry.name
        # ``is_run_input_member`` leaves out the hidden twin (``._x.tif``) macOS writes beside every image on a USB
        # stick or a network share: the zipper skips it, and it is no TIFF whatever its name ends in.
        if not (is_run_input_member(fname) and fname.lower().endswith(_IMAGE_SUFFIXES)):
            continue
        examined += 1
        stem = os.path.splitext(fname)[0]
        parts = stem.split(sep)
        well = None
        if well_idx is not None and well_idx < len(parts):
            well = canonical_well_label(parts[well_idx])
        if well is None:
            unparsed.append(entry.path)
            continue
        # A file the schema says is a plane of a stack but whose ``z`` slot is empty or has no digits is no plane of
        # anything, and is reported with the files the schema did not match rather than guessed into a stack.
        if z_idx is not None and (z_idx >= len(parts) or z_number(parts[z_idx]) is None):
            unparsed.append(entry.path)
            continue
        # ``DirEntry.is_file`` answers from the type the directory listing
        # already carried where the filesystem reports one; otherwise it is a
        # ``stat`` per file, which is why the preview does not ask.
        if check_readable and not entry.is_file():
            unreadable += 1
            continue
        by_well.setdefault(well, []).append(Path(entry.path))
        if fov_idx is not None and fov_idx < len(parts):
            fovs.add(parts[fov_idx])
        if tp_idx is not None and tp_idx < len(parts):
            timepoints.add(parts[tp_idx])
        if channel_idx is not None and channel_idx < len(parts):
            channels.add(parts[channel_idx])

    # A file system lists a folder in an order of its own, and the first image of an archive decides which channel the Analyze form
    # names first. By name, so that one folder makes the same archives on every computer.
    by_well = {well: sorted(by_well[well], key=lambda p: natural_key(str(p))) for well in sorted(by_well, key=natural_key)}
    return _WalkResult(
        by_well=by_well, fovs=fovs, timepoints=timepoints, channels=channels,
        examined=examined, unreadable_count=unreadable, unparsed_files=unparsed,
    )


def _merged(results: list[_WalkResult]) -> _WalkResult:
    """Several folders' walks as one, each well's files in the order :func:`_walk` gives them."""
    by_well: dict[str, list[Path]] = {}
    for one in results:
        for well, files in one.by_well.items():
            by_well.setdefault(well, []).extend(files)
    return _WalkResult(
        by_well={well: sorted(by_well[well], key=lambda p: natural_key(p.name)) for well in sorted(by_well, key=natural_key)},
        fovs=set().union(*(r.fovs for r in results)), timepoints=set().union(*(r.timepoints for r in results)),
        channels=set().union(*(r.channels for r in results)), examined=sum(r.examined for r in results),
        unreadable_count=sum(r.unreadable_count for r in results),
        unparsed_files=[f for r in results for f in r.unparsed_files])


def images_of_folder(folder: Path, schema: list[str], sep: str, *, check_readable: bool = True) -> tuple[list[Path], list[Path]]:
    """The images in the well folder *folder* that an in-place run may have moved there, which are those the schema matches and
    gives that well, and the other images in it, which it never moves."""
    return _split(_walk(folder, schema=schema, sep=sep, recursive=False, check_readable=check_readable), folder)


def _split(walk: _WalkResult, folder: Path) -> tuple[list[Path], list[Path]]:
    own = canonical_well_label(folder.name)
    misplaced = [path for well, files in walk.by_well.items() if well != own for path in files]
    return walk.by_well.get(own, []), [*misplaced, *map(Path, walk.unparsed_files)]


def existing_well_folders(search_dir: Path) -> tuple[str, ...]:
    """Canonical wells of the top-level ``<well>/`` subfolders that already hold
    TIFs — the extra scope an in-place run takes on beyond the loose files.

    Deliberately the same shape :func:`datasets.import_loose.apply._zip_well_folders`
    walks (top level only, a directory whose name canonicalises to a well, at
    least one ``.tif``/``.tiff`` directly inside it), so the number the page
    shows is the number the run acts on rather than a second, nearby estimate.
    """
    return tuple(canonical_well_label(p.name) for p in well_folders(search_dir))


#: Stop counting nested images once the answer is "plenty". The count exists to
#: say *which* problem this is, and any number past this reads the same.
_NESTED_PROBE_CAP = 500


def _count_images_below(search_dir: Path, cap: int = _NESTED_PROBE_CAP) -> int:
    """How many images sit below *search_dir*'s top level, up to *cap*."""
    found = 0
    for root, _dirs, files in os.walk(search_dir):
        if Path(root) == search_dir:
            continue                      # the top level is the level we know is empty
        for fname in files:
            if fname.lower().endswith(_IMAGE_SUFFIXES):
                found += 1
                if found >= cap:
                    return found
    return found


def pictures_in(path: Path) -> int:
    """How many pictures *path* holds, from its headers: its planes, or, where the file has more than its description or its
    first series tells of, its pages and the pictures filed under a page. A smaller copy that is marked as one is not counted.

    A plane is joined to a stack, and its file then deleted, only when this is 1."""
    def under(page) -> int:
        return sum((not sub.is_reduced) + under(sub) for sub in page.pages or ())

    with tifffile.TiffFile(path) as tif:
        pages = list(tif.pages)
        held = sum((i == 0 or not page.is_reduced) + under(page) for i, page in enumerate(pages))
    return max(held, page_count(path))


def _probe_pages(files: list[Path], count: Callable[[Path], int]) -> list[tuple[str, int]]:
    """``(file name, pages)`` for each file among up to ``_MULTIPAGE_PROBE_CAP`` of *files*, spread evenly through the
    list, that *count* finds several in. Reads each file's header only. A file that does not open as a TIFF is not
    counted."""
    if not files:
        return []
    step = max(1, -(-len(files) // _MULTIPAGE_PROBE_CAP))
    found: list[tuple[str, int]] = []
    for path in files[::step][:_MULTIPAGE_PROBE_CAP]:
        with swallow(f"read the page count of {path.name}"):
            pages = count(path)
            if pages > 1:
                found.append((path.name, pages))
    return found


def scan_folder(
    search_dir: Path | str, *, filename_schema: str, filename_sep: str,
    recursive: bool = False, probe_pages: bool = False, in_place: bool = False,
) -> ImportPreview:
    """Scan *search_dir* for loose TIFs and report how they'd split into
    wells/FOVs/timepoints/channels, without writing anything.

    The scan itself asks the disk nothing about any file: it reads names. *probe_pages* is the one exception, and it
    is opt-in: it opens up to ``_MULTIPAGE_PROBE_CAP`` of the matched files, header only, to fill the preview's
    ``multipage_*`` fields. The page and the worker ask for it; a caller that only wants the names does not pay.

    Non-recursive by default, matching ``well_plate_zipper``'s own default (a
    single ``os.walk`` level) — the in-place mode this preview describes only
    ever groups the folder it's pointed at, not its subfolders.

    With *in_place*, a folder that an earlier in-place run was stopped in (:attr:`ImportPreview.stopped`) is read with
    its well folders, where that run had already moved images, so that running it again takes them up.
    """
    schema = parse_schema(filename_schema)
    stopped = in_place and stopped_in_place(search_dir)

    def walk(folder: Path) -> _WalkResult:
        return _walk(folder, schema=schema, sep=filename_sep, recursive=recursive, check_readable=False)

    result = walk(Path(search_dir))
    packed = archived.Sorted()
    misplaced = 0
    if stopped:
        found = [result]
        for folder in well_folders(Path(search_dir)):
            one = walk(folder)
            mine, others = _split(one, folder)
            misplaced += len(others) - len(one.unparsed_files)
            found.append(replace(one, by_well={canonical_well_label(folder.name): mine} if mine else {},
                                 unparsed_files=[str(path) for path in others]))
        result = _merged(found)
        packed = archived.sort_out(
            result.by_well, Path(search_dir), lambda p: next(iter(stack_groups([p], schema, filename_sep)), p.name))
        result = replace(result, by_well=packed.to_zip)
    matched = sum(len(v) for v in result.by_well.values())
    # Only when the top level held nothing: look one level further and count, so
    # the page can say "they are in subfolders" instead of blaming the schema.
    # Bounded, and reached only in the already-empty case, so it costs nothing
    # on the path a real run takes.
    nested = 0
    if not result.examined and not recursive:
        nested = _count_images_below(Path(search_dir))
    z_planes: tuple[int, ...] = ()
    short = 0
    base = None
    conflict = ""
    if "z" in schema:
        every = [p for files in result.by_well.values() for p in files]
        groups = stack_groups(every, schema, filename_sep)
        base = plane_base(every, schema, filename_sep)
        conflict = stack_problem(every, schema, filename_sep)
        z_planes = tuple(sorted({len(files) for files in groups.values()}))
        short = len(missing_planes(groups, schema, filename_sep))
    pages = (_probe_pages([p for _w, files in sorted(result.by_well.items()) for p in sorted(files)],
                          pictures_in if "z" in schema else page_count)
             if probe_pages else [])
    refusal = ""
    if "z" in schema and pages:
        refusal = multipage_refusal(pages[0][0], pages[0][1])
    return ImportPreview(
        wells=tuple(sorted(result.by_well)),
        fovs=tuple(sorted(result.fovs)),
        timepoints=tuple(sorted(result.timepoints)),
        channels=tuple(sorted(result.channels)),
        examined=result.examined,
        matched=matched,
        unparsed_files=tuple(result.unparsed_files),
        nested_count=nested,
        schema_fields=tuple(schema),
        existing_well_folders=(
            tuple(sorted({canonical_well_label(p.parent.name) for files in result.by_well.values() for p in files
                          if p.parent != Path(search_dir)}, key=natural_key))
            if stopped else existing_well_folders(Path(search_dir))),
        stopped=stopped,
        settings_recorded=stopped and bool(in_place_run(search_dir)) and not resume.other_settings(
            search_dir, filename_schema, filename_sep),
        left_out=packed.left_out,
        damaged=packed.damaged,
        beside=packed.beside,
        misplaced=misplaced,
        z_planes=z_planes,
        short_stacks=short,
        multipage_files=len(pages),
        multipage_planes=tuple(sorted({n for _name, n in pages})),
        schema_without_z=":".join(f for f in schema if f != "z") if "z" in schema else "",
        multipage_refusal=refusal,
        plane_base=base,
        stack_conflict=conflict,
        files=tuple(p for files in result.by_well.values() for p in files),
        twice=tuple(same_image_twice(result.by_well, schema, filename_sep)),
    )


def group_files_by_well(
    search_dir: Path | str, *, filename_schema: str, filename_sep: str,
    recursive: bool = False,
) -> dict[str, list[Path]]:
    """Every matched file, grouped by canonical well — the input the
    new-destination executor writes per-well zips from."""
    return group_files_by_well_counting(
        search_dir, filename_schema=filename_schema, filename_sep=filename_sep,
        recursive=recursive)[0]


def group_files_by_well_counting(
    search_dir: Path | str, *, filename_schema: str, filename_sep: str,
    recursive: bool = False,
) -> tuple[dict[str, list[Path]], int]:
    """:func:`group_files_by_well` plus how many name-matched entries were
    skipped as not real files (dangling symlinks), so the run can say so --
    the preview no longer checks each file and cannot."""
    schema = parse_schema(filename_schema)
    result = _walk(Path(search_dir), schema=schema, sep=filename_sep, recursive=recursive)
    return result.by_well, result.unreadable_count


@dataclass(frozen=True)
class SchemaDetection:
    """What to do with a schema guess on this page, and what to say about it.

    Pure, so the rule can be tested without building the page. ``apply`` is
    whether the guess is good enough to write into the picker; ``message`` is
    the sentence shown beneath it; ``problem`` styles that sentence as a refusal
    rather than as a quieter success.
    """

    apply: bool
    message: str
    problem: bool

    #: Deliberately absent as a field. The Analyze host puts the guess's
    #: shortfall — which files will be skipped and why — in a second, louder
    #: register beneath the summary. This page must not: its own readout
    #: already ends with "N of M file(s) didn't match the schema and would be
    #: left alone (e.g. …)", two lines below, in the same size and colour. Two
    #: vocabularies for one count, stacked, is redundancy rather than emphasis
    #: — and the page's own line is the better written of the two, because it
    #: states the consequence rather than the mechanism.


def detection_for_grouping(guess) -> SchemaDetection:
    """Judge an inferred schema against what **this page** requires to run.

    The first version of this function reasoned from what grouping needs in
    principle — a well position and nothing else — and concluded that a
    single-channel plate, whose constant channel token means no channel slot
    can be placed, should be accepted here even though Analyze declines it.

    That was wrong, and wrong in the way :file:`CLAUDE.md` §7.3 #6 describes:
    it contradicted a comment six lines from the check that refutes it.
    :meth:`~datasets.import_loose.view.ImportLoosePage._can_run` blocks on
    ``SchemaPicker.errors()``, which validates against
    ``util.schema.PIPELINE_REQUIRED_FIELDS`` — ``("channel", "well")`` — and
    that comment already says why: *"a schema with no 'channel' produces
    archives Analyze cannot then read, which is the only reason to build
    them."* Applying a channel-less guess therefore turned a working page into
    a dead one on a single press, with Run and Queue dark and the explanation
    filed under success.

    So the test is both fields, the same pair the run requires — and the
    refusal says what is missing and what it costs, rather than declining
    silently.
    """
    if guess is None:
        return SchemaDetection(
            False,
            "No filename layout could be detected in that folder — the schema "
            "below is unchanged.",
            True,
        )
    fields = getattr(guess, "fields", [])
    missing = [f for f in ("well", "channel") if f not in fields]
    if not missing:
        return SchemaDetection(True, guess.summary(), False)
    if missing == ["channel"]:
        # Named separately because it is the case a reader will think should
        # have worked: the well is right there, and grouping by well is all
        # this page does. The archives are the part that cannot work.
        return SchemaDetection(
            False,
            f"{guess.summary()} No channel position was identified — every "
            f"sampled filename carries the same one, or none. The archives "
            f"this page writes are read by Analyze, which needs a channel, so "
            f"the schema below is unchanged: set the channel position by hand "
            f"if these files carry one.",
            True,
        )
    names = " or ".join(missing)
    return SchemaDetection(
        False,
        f"{guess.summary()} No {names} position was identified, so these files "
        f"cannot be grouped into archives Analyze can read and the schema "
        f"below is unchanged.",
        True,
    )
