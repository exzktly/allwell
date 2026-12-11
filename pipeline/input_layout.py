"""The pipeline's one input layout — per-well ``<WELL>.zip`` archives — and the
refusal of every other.

A run reads one archive per well, named by its plate position (``A01.zip``).
Loose images and per-well folders are not input: **Datasets → Zip loose folder**
converts them, and both the Analyze pane and remote staging refuse them before
the pipeline starts. This module is the pipeline's own copy of that refusal, for
the CLI and for any caller that reaches the pipeline without either.

The rule the refusal holds: **a file the run would silently skip stops the run.**
Ignoring a layout is not the same as not supporting it — a loose image beside
the archives, or a folder for a well that has no archive, would be left out of
the results while the run reported success, and the output would be
indistinguishable from a whole plate's. So each is named, by file and by well,
with the remedy.

A per-well folder *beside its own well's archive* is the one non-zip entry that
does not stop the run. Earlier versions left such folders behind on purpose
(their archiver keeps a ``.jpg``, a zero-byte frame or scratch it declined to
pack), and refusing them would refuse every plate those versions produced. The
archive is what the run reads; a folder image the archive does not carry is
logged as not analysed.

Every file question goes through ``util.image_exts.is_run_input_member`` rather
than a suffix test of its own: a plate carries AppleDouble sidecars,
``__MACOSX/`` members and dotfiles that have an image suffix and are not the
user's data.
"""

from __future__ import annotations

import logging
import zipfile
from pathlib import Path
from typing import NamedTuple

from util.aw_safe import swallow
from util.dir_scan import files_and_subdirs, files_in, subdirs_in
from util.image_exts import is_run_input_member
from util.schema import DEFAULT_SCHEMA, DEFAULT_SEP, channel_slot, parse_schema
from util.schema_infer import _Z_RE
from util.well_token import canonical_well_label as _canonical_well_label, is_well_archive

log = logging.getLogger(__name__)

__all__ = [
    "ZIP_LOOSE_FOLDER_REMEDY",
    "PLANES_AS_FILES_TAIL",
    "NonZipInput",
    "PlaneFiles",
    "find_well_zips",
    "non_zip_input",
    "planes_as_files_in",
    "planes_as_files_sentence",
    "planes_as_members",
    "refuse_non_zip_input",
]

#: The remedy every refusal of non-zip input names. One sentence, shared by the
#: pipeline, the Analyze pane and remote staging, so the three cannot send the
#: user to different places.
ZIP_LOOSE_FOLDER_REMEDY = (
    "Analysis reads one <WELL>.zip archive per well. Convert loose images and "
    "per-well folders first with Datasets → Zip loose folder, then run on the "
    "folder it produces."
)


def find_well_zips(input_dir: Path) -> list[tuple[str, Path]]:
    """
    Scan *input_dir* (non-recursively) for .zip files whose stem matches a
    96-well plate position.

    Returns a list of (well_label, zip_path) sorted by well_label.
    Zips with non-plate names are logged as warnings and skipped.
    """
    found: list[tuple[str, Path]] = []
    skipped: list[Path] = []

    # An archive is a file: a *directory* named ``A01.zip`` matched the glob this
    # replaced, and was then handed on as a well whose every image group failed
    # to open. The Analyze planner already says such a thing is
    # not a well archive, and the two have to agree — the planner is what decides
    # whether a run may start at all. One enumeration, no stat per entry.
    for p in files_in(input_dir):
        if p.suffix.lower() != ".zip":
            continue
        if p.name.startswith("."):
            log.debug("Skipping hidden file: %s", p.name)
            continue
        # The shared rule (util.well_token.is_well_archive), so the run and every check of its input agree.
        # Canonicalises to upper-case, zero-padded column (a1 → A01).
        if is_well_archive(p):
            found.append((_canonical_well_label(p.stem), p))
        else:
            skipped.append(p)

    if skipped:
        log.warning(
            "%d zip file(s) skipped (name not a valid 96-well position):",
            len(skipped),
        )
        for p in skipped:
            log.warning("  %s", p.name)

    log.info("Found %d well zip file(s) in %s", len(found), input_dir)
    return found


#: How many folder levels below a subfolder of the input are searched for images. A plate exported as
#: ``TimePoint_1/`` or ``A01/TimePoint_1/`` puts them one level down; the bound keeps a mistaken root (a home
#: folder) from being walked whole while the readout updates.
NESTED_DEPTH = 4


def _subfolders(input_dir: Path) -> list[Path]:
    """The subdirectories of *input_dir* a person put there: hidden ones (``.git``) and ``_``-prefixed ones
    (``__MACOSX``, scratch) left out, as every other check of the input leaves them out."""
    try:
        entries = subdirs_in(input_dir)
    except OSError:
        return []
    return [p for p in entries if not p.name.startswith((".", "_"))]


class _FolderBudget:
    """How many more folders a walk may list before it stops. Shared by every subfolder of one
    :func:`non_zip_input` call, so the bound is on the whole walk rather than on each branch of it."""

    def __init__(self, folders: int) -> None:
        self.left = folders
        self.spent = False

    def take(self) -> bool:
        if self.left <= 0:
            self.spent = True
            return False
        self.left -= 1
        return True


def _images_in(folder: Path, depth: int = NESTED_DEPTH, budget: _FolderBudget | None = None) -> list[str]:
    """The run-input images in *folder* and in its subfolders down to *depth* levels, as paths relative to
    *folder*, sorted. One enumeration per folder (``files_and_subdirs``), no stat per image. With a *budget*,
    each folder listed spends one, and once it is spent the walk stops and ``budget.spent`` says so."""
    found: list[str] = []
    if budget is not None and not budget.take():
        return found
    try:
        files, dirs = files_and_subdirs(folder)
    except OSError:
        return found
    found += [p.name for p in files if is_run_input_member(p.name)]
    if depth > 0:
        for sub in dirs:
            if budget is not None and budget.spent:
                break
            if not sub.name.startswith((".", "_")):
                found += [f"{sub.name}/{name}" for name in _images_in(sub, depth - 1, budget)]
    return sorted(found)


def _note_folder_beside_archive(well: str, folder: Path, archive: Path, images: list[str]) -> None:
    """Log the images in *folder* that *archive* — what the run reads — lacks."""
    held: set[str] = set()
    readable = False
    with swallow(f"reading {archive.name} to compare with {folder.name}"):
        with zipfile.ZipFile(archive) as zf:
            # Case-folded: on a case-insensitive volume the archive can hold
            # `IMG.TIF` where the folder holds `img.tif`, and they are the same file.
            held = {Path(n).name.lower() for n in zf.namelist()}
        images = [Path(n).name for n in images]           # a nested image is compared by its own name
        readable = True
    if not readable:
        # An unreadable archive is a corrupt archive, not a stranded folder;
        # the well's own task reports it when it fails to open.
        log.warning("Input warning: %s could not be read, so %s's folder could "
                    "not be compared against it.", archive.name, well)
        return
    missing = [n for n in images if n.lower() not in held]
    if missing:
        log.warning(
            "Input note: %s holds %d file(s) its archive does not carry (%s). "
            "They stay on disk and are not analysed; %s.zip is what this run reads.",
            folder.name, len(missing), ", ".join(missing[:4]), well)


def _names(items: list[str]) -> str:
    return ", ".join(items[:4]) + ("…" if len(items) > 4 else "")


class NonZipInput(NamedTuple):
    """What a folder holds that a zips-only run would not read.

    *loose* is the input images directly inside it; *stranded* is its
    well-named folders that hold images (directly or in subfolders) and have no
    ``<WELL>.zip`` beside them, each as ``(folder_name, image_count)``; *twins*
    is the well-named folders that sit beside their own well's archive, as
    ``(well, folder, archive)``; *nested* is its other folders that hold images
    (a ``TimePoint_1/`` export, say), each as ``(folder_name, image_count)``.
    """

    loose: list[str]
    stranded: list[tuple[str, int]]
    twins: list[tuple[str, Path, Path]]
    nested: list[tuple[str, int]] = []
    #: The folder budget :func:`non_zip_input` was given ran out before the walk finished, so the lists above
    #: describe only the part it reached. No plate's input holds that many folders; a walk that hits the bound
    #: is a mistaken root (a home folder, a whole volume), and it is refused rather than reported as partial.
    too_large: bool = False
    #: Wells that more than one archive names, as ``(well, [archive names])``: ``A1.zip`` beside ``A01.zip``.
    #: Each archive is run as that well and each run writes the well's one CSV, so the last to finish replaces
    #: the others' rows while the report counts the well complete — which half survives depends on the worker
    #: count. Refused rather than merged: nothing says the two hold the same acquisition.
    duplicates: list[tuple[str, list[str]]] = []

    @property
    def refused(self) -> bool:
        return bool(self.loose or self.stranded or self.nested or self.too_large or self.duplicates)

    def problems(self) -> list[str]:
        """One line per refused kind, naming the files."""
        out = []
        if self.too_large:
            out.append("more folders below it than one plate's input holds, so it was not walked to the end")
        if self.duplicates:
            wells = [f"{well} ({', '.join(names)})" for well, names in self.duplicates]
            out.append(f"{len(self.duplicates)} well(s) named by more than one archive: {_names(wells)} — each "
                       "would be run as that well and the last to finish would replace the others' results; "
                       "keep one archive per well")
        if self.loose:
            out.append(f"{len(self.loose)} loose image(s) at the top level: {_names(self.loose)}")
        if self.stranded:
            folders = [f"{name}/ ({n} image(s))" for name, n in self.stranded]
            out.append(f"{len(self.stranded)} well folder(s) with no <WELL>.zip: {_names(folders)}")
        if self.nested:
            folders = [f"{name}/ ({n} image(s))" for name, n in self.nested]
            out.append(f"{len(self.nested)} folder(s) of images that are not well folders: {_names(folders)}")
        return out


#: The most folders the Analyze pane's planner lists below a selected folder before it calls the folder too
#: large to be one plate's input (:attr:`NonZipInput.too_large`). The planner runs on the GUI thread, after
#: every settled edit of the input field, and the walk below a mistaken root has no other bound: depth alone
#: let a pause on ``/`` list 566,000 folders and hold the window for about fifteen seconds. A 384-well plate
#: exported as one folder per well with ten timepoint folders in each is about 4,200 folders, so this is
#: more than twice the largest plate layout the walk is for. Measured on a Linux container, ``/`` stops at the
#: bound in about 2 s; the Analyze pane only asks once the field has settled (``analyze.form``).
PLANNER_MAX_FOLDERS = 10_000


def non_zip_input(input_dir: Path, well_zips, *, max_folders: int | None = None) -> NonZipInput:
    """Classify what *input_dir* holds besides its well archives.

    Pure: reads the folder, changes nothing. The pipeline refuses on the answer
    (:func:`refuse_non_zip_input`) and the Analyze pane's planner shows the same
    answer under the input field before Run, so the two cannot disagree about
    which plate is runnable.

    *max_folders* bounds the walk below *input_dir*: once that many folders have
    been listed it stops, and the answer is ``too_large`` (refused) rather than
    a partial list presented as whole. The planner passes
    :data:`PLANNER_MAX_FOLDERS`; the pipeline passes nothing and walks it all.
    """
    budget = _FolderBudget(max_folders) if max_folders is not None else None
    well_zips = list(well_zips)
    zip_by_well = {str(w): Path(p) for w, p in well_zips}
    archives_of: dict[str, list[str]] = {}
    for w, p in well_zips:
        archives_of.setdefault(str(w), []).append(Path(p).name)
    duplicates = sorted((w, sorted(names)) for w, names in archives_of.items() if len(names) > 1)
    try:
        loose = sorted(p.name for p in files_in(input_dir) if is_run_input_member(p.name))
    except OSError:
        loose = []
    stranded: list[tuple[str, int]] = []
    twins: list[tuple[str, Path, Path]] = []
    nested: list[tuple[str, int]] = []
    for folder in _subfolders(input_dir):
        images = _images_in(folder, budget=budget)
        if budget is not None and budget.spent:
            break
        if not images:
            continue
        well = _canonical_well_label(folder.name)
        archive = zip_by_well.get(well) if well is not None else None
        if well is None:
            nested.append((folder.name, len(images)))
        elif archive is None:
            stranded.append((folder.name, len(images)))
        else:
            twins.append((well, folder, archive))
    twins.sort(key=lambda t: t[0])
    return NonZipInput(loose, stranded, twins, nested, too_large=budget is not None and budget.spent,
                       duplicates=duplicates)


#: What a refusal of per-plane files says after naming the wells. One sentence, shared by the pipeline, the
#: Analyze pane's planner and remote staging, so the three cannot send the user to different places.
PLANES_AS_FILES_TAIL = (
    "The pipeline reads one multi-page image per channel and field. Stack them with "
    "Datasets → Zip loose folder, then run on its output."
)

#: How many wells the refusal names before it counts the rest.
_PLANES_NAMED_WELLS = 3


class PlaneFiles(NamedTuple):
    """One well whose archive holds a Z stack as one file per plane."""

    well: str
    files: int
    channel: str
    fov: str


def planes_as_members(
    names: list[str], schema: list[str], sep: str = DEFAULT_SEP,
) -> dict[tuple[str, str, str], list[str]]:
    """The (channel, fov, timepoint) keys of *names* that hold one file per Z-plane, with their member names.

    Pure, over a namelist: no archive is opened here and no image is decoded. The pipeline groups per nuclear file, so
    with every channel holding every plane each plane is measured as its own image under one field id (planes without a
    nuclear partner are dropped); either way the well reads as complete. Image members are grouped by
    (channel, fov, timepoint) as the pipeline groups them. A key with more than one member is returned only when
    its members differ in the schema's ``z`` slot, or in a slot whose values all look like a plane number
    (``z00``, ``Z3``): a member that differs only in, say, an ``ignore`` slot holding a date is today's
    first-one-wins behaviour and is not this refusal's to stop.
    """
    if not schema:
        schema = parse_schema(DEFAULT_SCHEMA)
    channel_i = channel_slot(schema)
    fov_i = schema.index("fov") if "fov" in schema else None
    tp_i = schema.index("timepoint") if "timepoint" in schema else None
    z_i = schema.index("z") if "z" in schema else None

    def token(parts: list[str], i: int | None) -> str:
        return parts[i] if i is not None and i < len(parts) else ""

    groups: dict[tuple[str, str, str], dict[str, list[str]]] = {}
    for name in names:
        if not is_run_input_member(name):
            continue
        base = name.rsplit("/", 1)[-1]
        parts = base.rsplit(".", 1)[0].split(sep)
        key = (token(parts, channel_i), token(parts, fov_i), token(parts, tp_i))
        groups.setdefault(key, {}).setdefault(base, parts)
    out: dict[tuple[str, str, str], list[str]] = {}
    for key, members in groups.items():
        if len(members) < 2:
            continue
        width = max(len(parts) for parts in members.values())
        for i in range(width):
            values = {token(parts, i) for parts in members.values()}
            if len(values) > 1 and (i == z_i or all(_Z_RE.match(v) for v in values)):
                out[key] = sorted(members)
                break
    return out


def planes_as_files_in(well_zips, schema: list[str], sep: str = DEFAULT_SEP) -> list[PlaneFiles]:
    """The wells of *well_zips* (``(well, path)`` pairs) that hold per-plane files, from their central directories.

    An archive that cannot be opened is not judged here: it fails where it is read, against its data.
    """
    found: list[PlaneFiles] = []
    for well, path in well_zips:
        try:
            with zipfile.ZipFile(path, "r") as zf:
                names = zf.namelist()
        except (OSError, zipfile.BadZipFile):
            continue
        stacks = planes_as_members(names, schema, sep)
        if stacks:
            (channel, fov, _tp), members = sorted(stacks.items())[0]
            found.append(PlaneFiles(str(well), len(members), channel, fov))
    return found


def planes_as_files_sentence(found: list[PlaneFiles]) -> str:
    """The refusal text for *found* (non-empty): the first wells by name, a count of the rest, then the remedy."""
    heads = [
        f"Well {f.well} holds one file per Z-plane ({f.files} files for {f.channel}, field {f.fov})."
        for f in found[:_PLANES_NAMED_WELLS]
    ]
    rest = len(found) - _PLANES_NAMED_WELLS
    if rest > 0:
        heads.append(f"{rest} more well(s) hold per-plane files too.")
    return " ".join(heads) + " " + PLANES_AS_FILES_TAIL


def refuse_non_zip_input(input_dir: Path, well_zips, *, schema: list[str] | None = None, sep: str = DEFAULT_SEP) -> None:
    """Stop a run whose input holds images it would not read.

    Refuses, naming each: loose images at the top level of *input_dir*; a
    well-named folder holding images for a well with no archive; and an input
    with no well archive at all. A folder beside its own well's archive is only
    logged — see the module docstring for why.

    With *schema*, an archive that holds a Z stack as one file per plane is refused too
    (:func:`planes_as_members`): its planes would collide on one (channel, field, timepoint)
    and all but one be dropped without a word.
    """
    found = non_zip_input(input_dir, well_zips)
    for well, folder, archive in found.twins:
        _note_folder_beside_archive(well, folder, archive, _images_in(folder))
    problems = found.problems()
    if not problems and not well_zips:
        problems.append("no per-well <WELL>.zip archives")
    if not problems:
        if schema is not None:
            planes = planes_as_files_in(well_zips, schema, sep)
            if planes:
                raise SystemExit(planes_as_files_sentence(planes))
        return
    raise SystemExit(
        f"Input error: {input_dir} holds input this run would not read —\n  "
        + "\n  ".join(problems)
        + f"\n\n{ZIP_LOOSE_FOLDER_REMEDY} Refusing rather than analysing part "
        "of the plate and reporting success."
    )
