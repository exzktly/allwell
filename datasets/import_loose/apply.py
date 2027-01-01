"""Qt-free (mostly) execution of an Import Loose Folder conversion.

Two modes, one code path each:

* **New destination** (default) — group matched files by well
  (:func:`~datasets.import_loose.import_loose_compute.group_files_by_well`,
  the same walk the preview uses) and write `<dest>/in/<WELL>.zip` directly
  via :func:`util.zip_write.atomic_zip`, never publishing a member-less
  archive. The source folder is untouched. Wells are converted in
  parallel — each one is an independent file with its own `atomic_zip`
  handle and no shared state, the same disjoint-ownership shape
  `pipeline.ome_explode.explode_ome_tiff` uses for its own per-well thread
  pool. A marker in the destination says the run is not finished
  (:mod:`~datasets.import_loose.resume`); a run stopped midway is finished by
  starting it again.
* **In-place** (opt-in, destructive) — shells out through
  :func:`datasets.import_loose.zipper.run_zipper` (which invokes
  ``pipeline/well_plate_zipper.py`` as a subprocess). ``run_zipper`` produces
  per-well *folders* (`pipeline/well_plate_zipper.py` never zips anything itself); this
  module's own :func:`_zip_well_folders` then converts every one of them to
  ``<well>.zip``, and :func:`_move_archives_into_in` moves the archives into
  ``in/`` so the folder ends up in the same ready-to-run layout as the
  new-destination mode — the layout Analyze reads.

  Its scope is therefore **every** well folder under the source, not only the
  wells grouped out of the loose TIFs: a folder a user (or an earlier tool)
  organised by hand is zipped and has its TIFs deleted too. That is deliberate —
  it is what leaves the folder in one uniform, ready-to-run layout, and it is
  what lets an interrupted run resume, since a crashed attempt's already-grouped
  wells have no loose TIFs left to find. It is also invisible to the preview,
  which is loose-TIF-only and non-recursive, so
  :func:`~datasets.import_loose.import_loose_compute.existing_well_folders`
  measures it with the same walk and both the page and the run's own summary
  name those folders before and after acting on them.

Both modes report per-well progress through the same ``(well, "writing" |
"done")`` callback shape, so :mod:`~datasets.import_loose.dashboard`'s
:class:`~datasets.import_loose.dashboard.ImportLooseDashboard` — a per-well
plate map in the same style Analyze's own ``RunDashboard`` uses — can drive
off one signal regardless of which mode is running.
"""

from __future__ import annotations

import io
import zipfile

import os
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import numpy as np

from datasets.core.cancellation import CancelledText
from pipeline.zstack import read_stack, write_stack
from util.aw_safe import swallow
from util.schema import parse_schema
from util.well_token import canonical_well_label
from util.z_words import planes_phrase
from util.zip_write import atomic_zip, replace_folder_with_archive
from datasets.core.concurrency import pick_workers
from datasets.core.containers import WellFraction
from datasets.core.convert_marker import converted_wells
from datasets.core.dataset_paths import DatasetPaths, destination_has_content
from datasets.import_loose import leftovers, resume
from datasets.import_loose.archived import well_archives
from domain.unfinished_dataset import stopped_in_place
from datasets.import_loose.import_loose_compute import (
    existing_well_folders,
    scan_folder,
    group_files_by_well_counting,
    images_of_folder,
    missing_planes,
    multipage_refusal,
    pictures_in,
    plane_base,
    plane_groups,
    plane_indices,
    some,
    stack_problem,
)


def _null_log(_message: str) -> None:
    return None


def _null_cancelled() -> bool:
    return False


def _null_progress(_well: str, _stage: str) -> None:
    return None


def _null_sub_progress(_well: str, _done: int, _total: int) -> None:
    return None


# Unlike the copy tools, a well here is written in exactly one pass — its
# loose files go straight into one archive — so its dial needs only a single
# :class:`WellFraction` slice. The class is still used rather than raw file
# counts so the two conversion modes report on the same scale as each other
# and as the other Datasets tools, and so a well holding thousands of files
# reports a bounded number of updates instead of one per file.
_SLICES_PER_WELL = 1


def _check_new_destination(dest_root: Path | str) -> None:
    """Refuse a destination that already has any file under ``in``/``out``.

    Unlike Concatenate/Subset/Merge Plates, this mode writes directly via
    ``atomic_zip`` with no destination-state check at all — ``atomic_zip``
    publishes onto ``<dest>/in/<WELL>.zip`` unconditionally on success, so
    pointing this mode at an *existing analyzed dataset* silently overwrote
    that well's raw-input archive with the loose folder's (likely unrelated)
    images, while ``out/`` — its CSVs, QC zips, ``pipeline_info.json`` — was
    left untouched: a dataset whose measurements no longer correspond to its
    inputs, with the run still reporting success.
    """
    dest = Path(dest_root)
    paths = DatasetPaths(root=dest, in_dir=dest / "in", out_dir=dest / "out")
    if destination_has_content(paths):
        raise ValueError(
            f"The destination ({dest}) already has files under 'in' or "
            "'out' — choose a new, empty folder."
        )


#: The log line every stacking run carries: a file name holds no Z step.
_NO_Z_STEP = ("  The Z step is not in the file names, so these stacks record none; "
              "enter it where the analysis asks for it.\n")


def _archive_schema(schema: list[str]) -> str:
    """The schema the archives follow: the one the files were named by, less its ``z`` slot, which is now inside
    each file."""
    return ":".join(f for f in schema if f != "z")


def _short_label(member: str, files, schema: list[str], sep: str) -> str:
    """``A01 GFP f0 t0`` — which image a short stack is, from the first of its plane files' names."""
    parts = os.path.splitext(files[0].name)[0].split(sep)
    pick = [parts[schema.index(f)] for f in ("well", "channel", "fov", "timepoint")
            if f in schema and schema.index(f) < len(parts)]
    return " ".join(pick) or member


def _read_planes(member: str, files) -> np.ndarray:
    """The ``ZYX`` stack the plane *files* make. Refuses a file that already holds several pages (a stack of stacks has
    no meaning), a colour image, and planes that differ in size or type."""
    planes = []
    for path in files:
        try:
            arr = read_stack(path)
        except ValueError as exc:
            raise ValueError(f"{path.name}: {exc}") from exc
        if arr.ndim == 3:
            if arr.shape[0] > 1:
                raise ValueError(multipage_refusal(path.name, arr.shape[0]))
            arr = arr[0]
        planes.append(arr)
    first = planes[0]
    for path, arr in zip(files, planes):
        if arr.shape != first.shape or arr.dtype != first.dtype:
            raise ValueError(
                f"{member}: {path.name} is {arr.shape[1]} x {arr.shape[0]} ({arr.dtype}) but {files[0].name} is "
                f"{first.shape[1]} x {first.shape[0]} ({first.dtype}); the planes of one image must match.")
    return np.stack(planes)


#: Why a folder whose archives hold stacks is not finished, or added to, with images taken one by one.
_STACKS_THERE = ("The zips already in this folder hold Z stacks, and this schema has no z position, so the rest would be packed as "
                 "single planes. Add z to the schema where the plane number stands in the names, and run again.")


def _pages_of(path: Path) -> int:
    """How many pictures *path* holds (:func:`pictures_in`); 1 for a file that does not open as a TIFF, which is copied as
    it is."""
    with swallow(f"read the page count of {path.name}"):
        return pictures_in(path)
    return 1


def _write_member(zf: zipfile.ZipFile, member: str, files, indices: list[int]) -> None:
    """Write one archive member: a lone file byte for byte, several plane files as one stored multi-page TIFF."""
    if len(files) == 1:
        pages = _pages_of(files[0])
        if pages > 1:
            raise ValueError(multipage_refusal(files[0].name, pages))
        zf.write(files[0], arcname=member)
        return
    buffer = io.BytesIO()
    write_stack(buffer, _read_planes(member, files), z_step_um=None, plane_indices=indices)
    # Stored, not deflated: a stack member's page is reached by seeking inside it, which a deflated member cannot do.
    zf.writestr(member, buffer.getvalue(), compress_type=zipfile.ZIP_STORED)


#: The archive comment a stacking run writes, so a run resumed after a crash numbers the planes of the wells it
#: still has to zip the way the wells already zipped were numbered. The indices inside a stack cannot say it: plane
#: ``z0`` and plane ``z1`` of a 1-based plate are both index 0.
_BASE_TAG = "allwell-z-planes-numbered-from:"


def _recorded_base(archives) -> int | None:
    """The numbering an earlier attempt recorded in the archives it wrote (0 if any says 0), or ``None``."""
    found: set[int] = set()
    for path in archives:
        with swallow(f"read the archive comment of {path.name}"):
            with zipfile.ZipFile(path) as zf:
                comment = zf.comment.decode("ascii", "replace")
            if comment.startswith(_BASE_TAG):
                found.add(int(comment[len(_BASE_TAG):]))
    return min(found) if found else None


def _refuse_unstackable(files, schema: list[str], sep: str) -> None:
    """Raise, before anything is written or deleted, when *files* cannot be stacked: two files claiming one plane,
    channels numbered from 0 and from 1, or any file (every one, not a sample) that already holds several pages."""
    problem = stack_problem(files, schema, sep)
    if problem:
        raise ValueError(problem)
    for path in files:
        pages = _pages_of(path)
        if pages > 1:
            raise ValueError(multipage_refusal(path.name, pages))


def _stacking_summary(schema: list[str], short: int, base: int) -> str:
    """The closing sentences of a run that stacked planes: which stacks fell short, how the planes are numbered, and
    the schema the archives now follow."""
    text = ""
    if short:
        text += f" {short} stack(s) hold fewer Z-planes than the others of their channel; none was padded."
    return text + (f" Planes numbered from {base}. Archives follow {_archive_schema(schema)} "
                   "(the z slot is now inside each file).")


def convert_to_new_destination(
    search_dir: Path | str,
    dest_root: Path | str,
    *,
    filename_schema: str,
    filename_sep: str,
    recursive: bool = False,
    workers: int = 0,
    log: Callable[[str], None] | None = None,
    is_cancelled: Callable[[], bool] | None = None,
    progress: Callable[[str, str], None] | None = None,
    sub_progress: Callable[[str, int, int], None] | None = None,
) -> str:
    """Write ``<dest_root>/in/<WELL>.zip`` for every well matched under
    *search_dir*, leaving *search_dir* untouched. Returns a summary line.

    *workers* threads convert wells in parallel (0 = auto — see
    :func:`_pick_workers`). ``log``/``progress`` are called under a lock so
    two wells' events are never interleaved or racing — a caller's own
    closure (e.g. ``ImportLooseWorker``'s ``done`` counter) can keep
    mutating a plain, un-locked variable across calls exactly as it does
    today, since only one well's callback runs at a time.

    ``sub_progress`` reports ``(well, done, total)`` as that well's files go
    into its archive, so a dashboard can draw the well as a filling dial
    instead of a binary writing/done state. It is deliberately *outside* the
    callback lock: every call names its own well, so interleaving is
    harmless, and taking the lock once per file would serialise the parallel
    conversion it is reporting on.
    """
    emit = log or _null_log
    cancelled = is_cancelled or _null_cancelled
    report = progress or _null_progress
    report_fraction = sub_progress or _null_sub_progress

    if stopped_in_place(search_dir):
        raise ValueError(resume.STOPPED_COPY)
    if not resume.interrupted(dest_root):
        _check_new_destination(dest_root)

    by_well, unreadable = group_files_by_well_counting(
        search_dir, filename_schema=filename_schema, filename_sep=filename_sep,
        recursive=recursive,
    )
    if unreadable:
        # The preview does not check each file, so this is where a broken
        # symlink is first reported.
        emit(f"  {unreadable} unreadable file(s) (broken symlinks) skipped.\n")
    if not by_well:
        raise ValueError(
            "No files matched the filename schema — check the schema and "
            "separator against the actual filenames."
        )

    # An archive is there only once it is whole, so a run that stopped is finished by writing the others: but only the
    # same run, as another schema or a replaced image gives archives of the same names with something else in them.
    this_run = resume.signature(search_dir, filename_schema, filename_sep, by_well)
    problem = resume.refusal(dest_root, this_run)
    if problem:
        raise ValueError(f"{dest_root}: {problem}")
    kept: list[str] = []
    if resume.state(dest_root, this_run).resumable:
        kept = [well for well in converted_wells(dest_root) if well in by_well]
    else:
        _check_new_destination(dest_root)

    dest_in = Path(dest_root) / "in"
    dest_in.mkdir(parents=True, exist_ok=True)

    schema = parse_schema(filename_schema)
    stacking = "z" in schema
    # With a ``z`` slot each well's files are stacked into one member per image. The plan is made over every well at
    # once, so a plane numbered 0 anywhere means 0-based everywhere and a channel's depth is the whole plate's.
    plan: dict[str, dict[str, list[Path]]] = {}
    lacking: dict[str, tuple[int, ...]] = {}
    base = 1
    if stacking:
        # Well order, then name: the order the preview probes in, so both name the same file.
        every = [p for _w, files in sorted(by_well.items()) for p in sorted(files)]
        _refuse_unstackable(every, schema, filename_sep)
        base = plane_base(every, schema, filename_sep)
        merged: dict[str, list[Path]] = {}
        for well, files in by_well.items():
            plan[well], _left_out = plane_groups(files, schema, filename_sep)
            merged.update(plan[well])
        lacking = missing_planes(merged, schema, filename_sep)
        emit(_NO_Z_STEP)

    resume.begin(dest_root, this_run)
    callback_lock = threading.Lock()

    def _write_well(well: str) -> None:
        if cancelled():
            raise ValueError(CancelledText("Cancelled."))
        paths = by_well[well]
        # (member name, its files). A list, not a dict: with no ``z`` slot two files of one name, from two folders
        # of a recursive scan, each become a member, as they always did.
        groups = list(plan[well].items()) if stacking else [(path.name, [path]) for path in paths]
        with callback_lock:
            report(well, "writing")
            emit(f"  {well}: {len(paths)} file(s)"
                 + (f" -> {len(groups)} stack(s)" if stacking else ""))
        fraction = WellFraction(report_fraction, well, _SLICES_PER_WELL)
        on_file = fraction.slice_progress()
        target = dest_in / f"{well}.zip"
        done = 0
        with atomic_zip(target) as zf:
            if stacking:
                zf.comment = f"{_BASE_TAG}{base}".encode("ascii")
            for member, files in groups:
                if stacking and member in lacking:
                    with callback_lock:
                        emit(f"  {_short_label(member, files, schema, filename_sep)}: "
                             f"{len(files)} of {planes_phrase(len(files) + len(lacking[member]))}\n")
                if stacking:
                    _write_member(zf, member, files, plane_indices(files, schema, filename_sep, base))
                else:
                    zf.write(files[0], arcname=member)
                done += len(files)
                on_file(done, len(paths))
        fraction.finish()
        with callback_lock:
            report(well, "done")

    for well in kept:
        emit(f"  {well}: already converted by the interrupted run, kept")
        report(well, "done")
    wells = [well for well in sorted(by_well) if well not in kept]
    with ThreadPoolExecutor(max_workers=pick_workers(workers, len(wells))) as ex:
        futures = [ex.submit(_write_well, well) for well in wells]
        for fut in as_completed(futures):
            fut.result()  # re-raises the first well's exception, incl. Cancelled
    resume.finish(dest_root)

    carried_on = f" ({len(kept)} kept from an interrupted run)" if kept else ""
    summary = f"Wrote {len(by_well)} well(s){carried_on} into {dest_in}."
    if stacking:
        summary += _stacking_summary(schema, len(lacking), base)
    return summary


def archive_falls_short(archive: Path, tifs, *, groups: dict[str, list[Path]] | None = None) -> str:
    """What the written *archive* lacks of *tifs*, or ``""`` when it holds every one of them, at its size, with data
    that reads back intact (``ZipFile.testzip``: every member's CRC). The check made before originals are deleted.

    With *groups* (``member name -> plane files``, what the stacking writers made), *tifs* is not consulted and each
    member is checked against the files it was made from instead. A lone file is checked by size, as before. A stack
    is read back out of the archive and every one of its planes is compared, pixel for pixel, with its source file,
    and its page count with the group's length: a name and a size cannot tell a stack with two planes swapped, or
    one plane written twice, from the right one.
    """
    try:
        with zipfile.ZipFile(archive) as zf:
            bad = zf.testzip()
            sizes = {i.filename: i.file_size for i in zf.infolist()}
            if bad is None and groups is not None:
                return _stacks_fall_short(zf, sizes, groups)
    except leftovers.UNREADABLE as exc:
        return f"could not be read back ({exc})"
    if bad is not None:
        return f"its member {bad} does not read back intact"
    for t in tifs:
        if t.name not in sizes:
            return f"it does not hold {t.name}"
        if sizes[t.name] != t.stat().st_size:
            return f"its {t.name} is {sizes[t.name]:,} bytes, not {t.stat().st_size:,}"
    return ""


def _stacks_fall_short(zf: zipfile.ZipFile, sizes: dict[str, int], groups: dict[str, list[Path]]) -> str:
    """The part of :func:`archive_falls_short` that checks each member of *groups* against its source files."""
    for member, files in groups.items():
        if member not in sizes:
            return f"it does not hold {member}"
        if len(files) == 1:
            if sizes[member] != files[0].stat().st_size:
                return f"its {member} is {sizes[member]:,} bytes, not {files[0].stat().st_size:,}"
            continue
        try:
            written = read_stack(zf.read(member))
            if written.ndim != 3 or written.shape[0] != len(files):
                pages = written.shape[0] if written.ndim == 3 else 1
                return f"its {member} holds {pages} page(s), not {len(files)}"
            for k, source in enumerate(files):
                plane = read_stack(source)
                if plane.ndim == 3:
                    plane = plane[0]
                if not leftovers.same_values(written[k], plane):
                    return f"page {k + 1} of its {member} does not match {source.name}"
        except (OSError, ValueError) as exc:
            return f"its {member} could not be checked against its planes ({exc})"
    return ""


def _plan_well_folders(
    entries: list[Path], zipped_wells: set[str], schema: list[str], sep: str, recorded_base: int | None = None,
    *, images_in: Callable[[Path], list[Path]] | None = None,
) -> tuple[dict[Path, tuple[dict[str, list[Path]], list[Path]]], dict[str, tuple[int, ...]], int]:
    """The stacking plan of every well folder still to be zipped: ``folder -> (groups, files left out)``, which stacks
    are short, and the number plane 0 carries (:func:`plane_base`).

    Made over every folder before the first is written, so a plane numbered 0 anywhere means 0-based everywhere and a
    channel's depth is the whole plate's, not one well's. *recorded_base* is the numbering the wells an earlier
    attempt already zipped were written with: a resumed run keeps it, and refuses files that contradict it. It
    raises, before anything is written, for what :func:`_refuse_unstackable` refuses. *images_in* gives the images of a
    folder (default :func:`_tifs_in`).
    """
    plans: dict[Path, tuple[dict[str, list[Path]], list[Path]]] = {}
    merged: dict[str, list[Path]] = {}
    every: list[Path] = []
    for p in sorted(entries):
        well = canonical_well_label(p.name) if p.is_dir() else None
        if not well or well in zipped_wells:
            continue
        found = (images_in or _tifs_in)(p)
        plans[p] = plane_groups(found, schema, sep)
        merged.update(plans[p][0])
        every += found
    _refuse_unstackable(every, schema, sep)
    base = plane_base(every, schema, sep)
    if recorded_base is not None and recorded_base != base:
        if base == 0:
            raise ValueError(
                "The wells already zipped number their planes from 1, but the files still to zip carry a plane "
                "numbered 0. Rename the files so that one run numbers its planes one way.")
        base = recorded_base       # the earlier wells had a plane 0 that these lack
    return plans, missing_planes(merged, schema, sep), base


def _tifs_in(folder: Path) -> list[Path]:
    """The TIFs directly in the well folder *folder*."""
    return sorted(f for f in folder.iterdir() if f.is_file() and f.suffix.lower() in (".tif", ".tiff"))


def _stop_if_asked(is_cancelled: Callable[[], bool] | None) -> None:
    """Raise the cancellation of an in-place run, between two wells, when it has been asked to stop."""
    if (is_cancelled or _null_cancelled)():
        raise ValueError(CancelledText("Cancelled — the wells not yet zipped were left as they are; run Zip Loose "
                                       "Folder on this folder again to finish."))


def _zip_well_folders(
    folder: Path,
    *,
    filename_schema: str | None = None,
    filename_sep: str = "_",
    log_fn: Callable[[str], None] | None = None,
    progress: Callable[[str, str], None] | None = None,
    sub_progress: Callable[[str, int, int], None] | None = None,
    stats: dict | None = None,
    is_cancelled: Callable[[], bool] | None = None,
    finishing: bool = False,
) -> int:
    """Convert every ``<well>/`` subfolder of *folder* into ``<well>.zip``,
    removing the folder once packed. Returns the count zipped.

    It always converts every well folder it finds. A well that already has a zip is left alone, unless this run
    wrote the zip from another folder of the well. *finishing* is for a folder that an earlier in-place run was stopped in:
    only the images that run may have put into a well folder are taken (:func:`images_of_folder`), and
    those beside a zip are brought into it (:func:`leftovers.settle`). A well folder with no TIFs in it is
    skipped rather than publishing a member-less archive. ``progress``, when
    given, fires ``(well, "done")`` once that well's zip lands on disk —
    the same "done" stage :func:`convert_to_new_destination` reports, so one
    dashboard callback works for both conversion modes. ``sub_progress``
    likewise fires ``(well, done, total)`` as that well's TIFs go into its
    archive, matching the other mode's per-well dial. A well that an earlier
    attempt already zipped reports a full dial in one call, unless an image
    beside its archive is not in it.

    Given a *filename_schema* that names ``z``, the files of a well folder are grouped by
    :func:`~datasets.import_loose.import_loose_compute.plane_groups` and each group is written as one stored
    multi-page member, exactly as :func:`convert_to_new_destination` does; the archive is then checked plane by plane
    against the files it was made from before any of them is deleted. A file that is not a plane of any stack is not
    archived, so it is not deleted either, and the folder is kept holding it. *stats*, when given, is filled with
    ``short`` (stacks written with fewer planes than the rest of their channel), ``base`` (the number plane 0
    carries), ``added`` (``well -> images`` put into an archive that was there) and ``problems`` (a sentence for each well of
    which an image is in no archive), for the caller's closing summary.
    """
    emit = log_fn or _null_log
    report = progress or _null_progress
    report_fraction = sub_progress or _null_sub_progress
    try:
        entries = list(folder.iterdir())
    except OSError:
        return 0
    # Archives an earlier run already moved into ``in/`` count as zipped too
    # (see `_move_archives_into_in`), or a re-run would zip those wells again
    # and then refuse to overwrite them.
    archives = well_archives(folder)
    schema = parse_schema(filename_schema) if filename_schema else []
    stacking = "z" in schema

    def images_in(well_folder: Path) -> list[Path]:
        return images_of_folder(well_folder, schema, filename_sep)[0] if finishing else _tifs_in(well_folder)

    plans: dict[Path, tuple[dict[str, list[Path]], list[Path]]] = {}
    lacking: dict[str, tuple[int, ...]] = {}
    base = 1
    if stacking:
        plans, lacking, base = _plan_well_folders(
            entries, set(archives), schema, filename_sep, _recorded_base(archives.values()), images_in=images_in)
        if plans:
            emit(_NO_Z_STEP)
    zipped = 0
    short = 0
    problems: list[str] = []
    added: dict[str, int] = {}
    made: set[str] = set()
    alone = resume.packed_alone(folder)
    for p in sorted(entries):
        if not p.is_dir():
            continue
        well = canonical_well_label(p.name)
        if not well:
            continue
        if well not in archives:
            _stop_if_asked(is_cancelled)
        tifs = images_in(p)
        if well in archives:
            # Zipped before. The well is "done", or the dashboard would leave one that the scan had planned at "writing". What
            # is beside the archive is brought into it only when the run that this one finishes put it there, or this run wrote
            # the archive, from another folder of the well; in any other folder it is the person's, and is left as it is.
            if tifs and (finishing or well in made):
                _stop_if_asked(is_cancelled)
                if not _settle(well, archives[well], tifs, schema, filename_sep, base, loose=False, emit=emit,
                               problems=problems, added=added, alone=alone):
                    continue
            WellFraction(report_fraction, well, _SLICES_PER_WELL).finish()
            report(well, "done")
            continue
        if not tifs:
            emit(f"  {well}: folder holds no TIFs — left as-is (no zip written)\n")
            continue
        groups: dict[str, list[Path]] | None = None
        archived = tifs
        if stacking:
            groups, left_out = plans[p]
            archived = [f for files in groups.values() for f in files]
            if left_out:
                emit(f"  {well}: {len(left_out)} file(s) have no plane number in the z position and were left as "
                     f"they are: "
                     f"{', '.join(f.name for f in left_out[:3])}{', …' if len(left_out) > 3 else ''}\n")
            if not groups:
                emit(f"  {well}: no file is a plane of a stack — left as-is (no zip written)\n")
                continue
            resume.pack_alone(folder, [files[0] for files in groups.values() if len(files) == 1], alone)
        target = folder / f"{well}.zip"
        fraction = WellFraction(report_fraction, well, _SLICES_PER_WELL)
        on_file = fraction.slice_progress()
        with atomic_zip(target) as zf:
            if stacking:
                zf.comment = f"{_BASE_TAG}{base}".encode("ascii")
            if groups is None:
                for done, t in enumerate(tifs, start=1):
                    zf.write(t, arcname=t.name)
                    on_file(done, len(tifs))
            else:
                done = 0
                for member, files in groups.items():
                    if member in lacking:
                        short += 1
                        emit(f"  {_short_label(member, files, schema, filename_sep)}: "
                             f"{len(files)} of {planes_phrase(len(files) + len(lacking[member]))}\n")
                    _write_member(zf, member, files, plane_indices(files, schema, filename_sep, base))
                    done += len(files)
                    on_file(done, len(archived))
        fraction.finish()
        # The originals are the user's only copy: the archive is read back and checked -- every TIF in it, at its
        # size, its data intact -- before one is removed. A failure keeps them all and stops the run.
        problem = archive_falls_short(target, archived, groups=groups)
        if problem:
            raise ValueError(f"{well}: the archive {target.name} was written but {problem}; "
                             f"its {len(archived)} original TIF(s) were kept.")
        # Only the TIFs the archive holds are dropped. This runs against the
        # user's own dataset folder, and the archive takes ``.tif``/``.tiff``
        # only — removing the folder as a unit took every companion file,
        # acquisition log and mask subdirectory with it.
        outcome = replace_folder_with_archive(p, archived)
        zipped += 1
        archives[well] = target
        made.add(well)                  # a second folder of this well (``a1`` beside ``A01``) is brought into it
        tail = (
            ""
            if outcome.folder_removed
            else (f" — folder kept, {len(outcome.kept)} file(s) not archived: "
                  f"{', '.join(outcome.kept)}")
        )
        emit(f"  {well}: folder → {well}.zip ({len(archived)} file(s)){tail}\n")
        report(well, "done")
    if short:
        emit(f"  {short} stack(s) hold fewer Z-planes than the others of their channel; none was padded.\n")
    if stats is not None:
        stats.update(short=short, base=base, problems=problems, added=added)
    return zipped


def _settle(well, archive, files, schema, sep, base, *, loose, emit, problems, added, alone: set[str]) -> bool:
    """:func:`leftovers.settle` for one well, noting what it did. Returns whether every image of *files* is in the archive."""
    zipping = files[0].parent if loose else files[0].parent.parent
    done = leftovers.settle(well, archive, files, loose=loose, schema=schema, sep=sep, base=base,
                            write_member=_write_member, alone=alone,
                            pack_alone=lambda planes: resume.pack_alone(zipping, planes, alone))
    if done.added:
        added[well] = added.get(well, 0) + done.added
        emit(f"  {well}: {done.added} image(s) added to {archive.name}\n")
    if done.problem:
        problems.append(done.problem)
        emit(f"  {done.problem}\n")
    return not done.problem


def _settle_loose(folder: Path, schema_text: str, sep: str, stats: dict, emit) -> None:
    """Images the grouping left loose, because their well's folder held one of the same name, against the archives now there."""
    still, _unreadable = group_files_by_well_counting(folder, filename_schema=schema_text, filename_sep=sep)
    archives, schema = well_archives(folder), parse_schema(schema_text)
    for well, files in still.items():
        if well in archives:
            _settle(well, archives[well], files, schema, sep, stats["base"], loose=True, emit=emit,
                    problems=stats["problems"], added=stats["added"], alone=resume.packed_alone(folder))
        else:
            stats["problems"].append(f"{well}: {some([p.name for p in files])} could not be moved into {well}/. Run again.")


def _move_archives_into_in(folder: Path, *, log_fn: Callable[[str], None]) -> Path:
    """Move every ``<well>.zip`` at *folder*'s top level into ``folder/in/``.

    Returns the folder the archives are now in. A no-op when *folder* is itself
    named ``in``. An archive whose name is already taken in ``in/`` stays where
    it is and the call raises ``ValueError`` naming it, after moving the rest:
    overwriting would replace one plate's well with another's.
    """
    if folder.name.lower() == "in":
        return folder
    target = folder / "in"
    archives = sorted(p for p in folder.iterdir()
                      if p.is_file() and p.suffix.lower() == ".zip"
                      and canonical_well_label(p.stem))
    if not archives:
        return target
    target.mkdir(exist_ok=True)
    taken: list[str] = []
    for archive in archives:
        dest = target / archive.name
        if dest.exists():
            taken.append(archive.name)
            continue
        os.replace(archive, dest)
    log_fn(f"  Moved {len(archives) - len(taken)} archive(s) into {target}\n")
    if taken:
        raise ValueError(
            f"{target} already holds {', '.join(taken)}; the new archive(s) with "
            f"those names were left in {folder} rather than overwrite them. Move "
            f"one set aside and run again.")
    return target


def convert_in_place(
    search_dir: Path | str,
    *,
    filename_schema: str,
    filename_sep: str,
    move_source_tifs: bool = False,
    log: Callable[[str], None] | None = None,
    progress: Callable[[str, str], None] | None = None,
    sub_progress: Callable[[str, int, int], None] | None = None,
    proc_hook=None,
    is_cancelled: Callable[[], bool] | None = None,
) -> str:
    """Group loose TIFs directly under *search_dir* into ``<well>.zip``
    archives in ``<search_dir>/in/``, deleting (or moving) the sources.

    The archives land in ``in/`` — or in *search_dir* itself when it is
    already named ``in`` — because that is the layout Analyze reads: a folder
    named ``in``, or one that contains ``in/``. Left beside the source, they
    made a folder Analyze refused, under an "Open in Analyze" button. An
    archive already in ``in/`` under the same name is never overwritten; the
    run fails naming it and leaves the new archive where it was written.

    *progress*, when given, reports the same ``(well, "writing"|"done")``
    stages :func:`convert_to_new_destination` does, so one dashboard callback
    drives both conversion modes. ``run_zipper``'s own ``progress_fn`` only
    reports a well once pipeline/well_plate_zipper.py finishes grouping its files into a
    folder — there is no earlier "started" signal from the subprocess — so
    that single event is reported as "writing" (grouped, awaiting its zip);
    :func:`_zip_well_folders` then reports "done" once that well's zip
    actually lands on disk.

    *sub_progress* is likewise the same ``(well, done, total)`` callback the
    other mode takes, but it only covers the zipping half: ``run_zipper``
    shells out to pipeline/well_plate_zipper.py, which reports nothing until a whole
    well has been grouped, so there is no per-file signal to forward from the
    grouping half at all. A well therefore sits at an empty dial while it is
    being grouped, then fills as it is zipped.
    """
    from datasets.import_loose.zipper import run_zipper
    from util.zip_append import pending_journals

    emit = log or _null_log
    report = progress or _null_progress
    # The zipper writes <well>.zip beside archives an in-place append may not
    # have committed; the next open of the dataset undoes that append first.
    pending = pending_journals(Path(search_dir))
    if pending:
        raise ValueError(
            f"{search_dir} holds an unfinished in-place addition "
            f"({', '.join(p.name for p in pending[:3])}). Open the dataset in Review or run "
            "Analyze on it to undo that first.")

    # Measured *before* run_zipper, because after it every grouped well is a
    # well folder too and the two are no longer distinguishable on disk. These
    # are the folders this run will convert on top of the loose TIFs it was
    # pointed at — the scope the preview's loose-TIF-only, non-recursive scan
    # cannot see, and which was previously acted on without ever being named.
    parsed_schema = parse_schema(filename_schema)
    if other := resume.other_settings(search_dir, filename_schema, filename_sep):
        raise ValueError(other)
    searched = Path(search_dir)
    resumed = stopped_in_place(searched)
    if resumed and "z" not in parsed_schema and _recorded_base(well_archives(Path(search_dir)).values()) is not None:
        raise ValueError(_STACKS_THERE)
    if "z" in parsed_schema:
        # Before the zipper moves or copies anything: what cannot be stacked is refused while every file is where the
        # user left it. (Files already in well folders are checked again, with the folders, before any archive is
        # written.)
        # A stopped run has moved some of each stack into its well folders already, so those are read with the rest.
        found = scan_folder(search_dir, filename_schema=filename_schema, filename_sep=filename_sep, in_place=True)
        _refuse_unstackable(sorted(found.files), parsed_schema, filename_sep)
    pre_existing = () if resumed else existing_well_folders(Path(search_dir))
    if pre_existing:
        emit(
            f"  Note: {len(pre_existing)} well folder(s) were already here and "
            f"will be zipped as well: {', '.join(pre_existing)}\n"
        )

    def _on_grouped(well: str) -> None:
        report(well, "writing")

    # A run that stops part way leaves a folder of some archives and some files still loose, which the archives alone do
    # not tell apart from a small plate.
    resume.clear_staging(searched)

    def held() -> list[str]:
        return sorted(e.name for e in searched.iterdir() if e.name != resume.IN_PROGRESS_MARKER)

    before = held()
    put_mark_back = resume.begin_in_place(searched, filename_schema, filename_sep)
    try:
        run_zipper(
            Path(search_dir), Path(search_dir),
            log_fn=emit, progress_fn=_on_grouped, filename_schema=filename_schema,
            filename_sep=filename_sep, proc_hook=proc_hook,
            move_source_tifs=move_source_tifs,
        )
        stats: dict = {}
        zipped = _zip_well_folders(
            Path(search_dir), filename_schema=filename_schema, filename_sep=filename_sep,
            log_fn=emit, progress=report, sub_progress=sub_progress, stats=stats,
            is_cancelled=is_cancelled, finishing=resumed,
        )
        if resumed and move_source_tifs:
            _settle_loose(searched, filename_schema, filename_sep, stats, emit)
        if stats["problems"]:       # before the archives move, so that what these sentences name is where they say
            raise leftovers.NotFinished(f"{searched} is not finished. {' '.join(stats['problems'])}")
        target = _move_archives_into_in(Path(search_dir), log_fn=emit)
        summary = f"Grouped loose TIFs in {search_dir} into {zipped} per-well zip(s) in {target}."
        if resumed:   # most of the wells may be the stopped run's, so what is there is counted, not what this one zipped
            there = sum(1 for p in target.glob("*.zip") if canonical_well_label(p.stem))
            summary = f"Finished zipping {search_dir}: {there} per-well zip(s) in {target}."
            if left := scan_folder(search_dir, filename_schema=filename_schema, filename_sep=filename_sep,
                                   in_place=True).unparsed_files:
                summary += (f" {len(left)} image(s) were left where they are, because their names do "
                            f"not fit the schema or the well folder they are in: {some([Path(p).name for p in left])}.")
        if stats["added"]:
            summary += (f" {sum(stats['added'].values())} image(s) were added to a zip that already held others of the well: "
                        f"{', '.join(sorted(stats['added']))}.")
        parsed = parse_schema(filename_schema)
        if "z" in parsed:
            summary += _stacking_summary(parsed, stats.get("short", 0), stats.get("base", 1))
        if pre_existing:
            # Folded into the summary, not left as a log line: the raw log is hidden
            # by default, so a run that also emptied folders the user never asked
            # about would say so only where nobody looks. The summary is what the
            # dashboard headline shows and what the Job Queue records for the run.
            summary = (
                f"{summary} {len(pre_existing)} of those well(s) came from folders "
                f"already in the source ({', '.join(pre_existing)}), not from loose "
                "TIFs."
            )
        resume.finish_in_place(searched)
        return summary
    except leftovers.NotFinished:
        raise
    except BaseException:
        if held() == before:      # stopped before it changed anything: the folder is as whole, or as unfinished, as it was
            put_mark_back()
        raise
