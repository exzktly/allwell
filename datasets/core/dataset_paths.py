"""Shared dataset-folder helpers for the Datasets-pane features.

Lifted verbatim from ``datasets.concatenate.concatenate_compute`` (the first
feature to need them) so every Datasets utility that reads an ``in``/``out``
dataset folder — Concatenate, Validate, Subset, Import loose, Merge plates —
shares one implementation instead of five drifting copies.

Qt-free and ``review``-free: only ``util.aw_safe`` and
``util.well_token``, so this module can be imported from ``services/`` without
pulling Qt or the Review pane in.

The destination-state predicates (``destination_has_marker`` and the two that
depend on it) take the in-progress marker filename as a parameter, because
each feature owns its own marker (``.aw_concat_in_progress``,
``.aw_subset_in_progress``, ``.aw_merge_in_progress``)
— a marker from one feature must never be mistaken for another's.
"""

from __future__ import annotations

import json
import re
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from domain.unfinished_dataset import refusal_as_source
from pipeline.zstack import plane_number
from pipeline.zstack_record import first_member_depth, handling_phrase
from util.acquisition_record import dataset_z, read_record
from util.aw_safe import swallow
from util.csv_gz import csv_stem, glob_csvs
from util.dir_scan import zip_files_in
from util.image_exts import is_run_input_member
from util.well_token import canonical_well_label
from util.z_words import planes_phrase, step_clause
from util.zip_append import pending_journals
from types import SimpleNamespace


class DatasetPathsError(Exception):
    """A dataset folder or destination can't be resolved. The message is
    user-facing (shown in a feature's status window)."""


@dataclass(frozen=True)
class DatasetPaths:
    """A dataset root and its ``in``/``out`` children."""

    root: Path
    in_dir: Path
    out_dir: Path


# A trailing 96-well token in a filename stem, e.g. "measurements_B10" -> B10.
_TRAILING_WELL_RE = re.compile(r"([A-Ha-h])(\d{1,2})$")


def named_in_problem(root: Path | str) -> str:
    """``""`` unless *root* is itself named ``in``, else a short reason.

    Every tool that writes a dataset writes ``<root>/in/<WELL>.zip``. A
    destination already named ``in`` therefore produces ``in/in/``, and Analyze
    — which treats a folder named ``in`` as the input itself
    (``services.input_resolution_service.plan_input_layout``) — then finds no
    per-well zips in it and refuses the run. The comparison ignores case for
    the same reason the planner's does.
    """
    if Path(root).name.lower() != "in":
        return ""
    return ("Named “in” — the tool writes an in/ folder inside the one you "
            "choose, so this would make in/in/ and Analyze would find no "
            "wells. Choose the folder above it.")


def split_stem_well(stem: str) -> tuple[str, str] | None:
    """Split a stem into ``(prefix, canonical_well)``, or ``None``.

    ``measurements_b10`` -> ``("measurements", "B10")``. The prefix is taken
    from the actual filename rather than reconstructed from the canonical
    label, since the two differ whenever the file was written unpadded.

    This is deliberately *not* ``util.well_token.canonical_well_label``, which
    judges a whole token: here the well is a suffix on a longer name. It is
    equally deliberately the only place that judgement is made — the same
    regex and the same zero-padding lived in three modules, which is the shape
    §15 warns about, where two components come to disagree about what counts
    as a well.
    """
    match = _TRAILING_WELL_RE.search(stem)
    if not match:
        return None
    # The regex finds *where* the token starts; `canonical_well_label` decides
    # whether what it found is a well and what to call it. Padding here instead
    # made this a second definition of the rule inside the module whose
    # docstring claims to be the only one: `measurements_a13` came back as
    # "A13" and `measurements_a0` as "A00", neither of which is a plate
    # position, while `in_containers` / `out_zips` / `out_folders` a few lines
    # below rejected both. `dataset_wells` unions all four, so the two
    # definitions met.
    well = canonical_well_label(match.group(0))
    if well is None:
        return None
    return stem[: match.start()].rstrip("_-"), well


def well_from_stem(stem: str) -> str | None:
    """Canonical well from a trailing token, e.g. ``measurements_a1`` -> A01."""
    split = split_stem_well(stem)
    return split[1] if split else None


# ── dataset resolution + sidecar IO ──────────────────────────────────────────
def resolve_dataset(root: Path | str, *, label: str, whole: bool = True) -> DatasetPaths:
    """Resolve *root* to a :class:`DatasetPaths`, or raise
    :class:`DatasetPathsError`.

    A dataset that a tool has not finished writing is refused (:mod:`domain.unfinished_dataset`), because a copy of it
    would be short of wells without a word. Validate passes ``whole=False``: it reports on such a dataset.

    A dataset is a folder holding both an ``in`` and an ``out`` subfolder — the
    same layout Review detects in ``load_controller.load_path``.
    """
    root = Path(root)
    in_dir = root / "in"
    out_dir = root / "out"
    if not in_dir.is_dir() or not out_dir.is_dir():
        raise DatasetPathsError(
            f"{label} ({root}) is not a dataset — it needs both an 'in' and an "
            "'out' folder."
        )
    refuse_unfinished_append(in_dir, label=label, error_cls=DatasetPathsError)
    unfinished = refusal_as_source(root) if whole else ""
    if unfinished:
        raise DatasetPathsError(f"{label} ({root}) can't be used. {unfinished}")
    return DatasetPaths(root=root, in_dir=in_dir, out_dir=out_dir)


def destination_clash(dest: Path | str, *sources: Path | str) -> str:
    """Why *dest* cannot be written while *sources* are read, or ``""``.

    A destination that is a source, or lies in a source's ``in`` or ``out``, would put a second dataset among the images or
    the results of the first. The folders are compared by what they are on the disk, so another spelling of the same place,
    or a link to it, is seen as well. *dest* need not exist.
    """
    dest = Path(dest)
    above = [p for p in dict.fromkeys((dest, *dest.parents, *dest.resolve().parents)) if p.is_dir()]
    for source in map(Path, sources):
        if dest == source or (dest.is_dir() and source.is_dir() and dest.samefile(source)):
            return f"The destination must be a different folder from {source.name}, which is read."
        for name in ("in", "out"):
            held = source / name
            if held.is_dir() and any(p.samefile(held) for p in above):
                return f"The destination lies inside the '{name}' folder of {source.name}. Choose a folder outside it."
    return ""


def refuse_unfinished_append(in_dir: Path, *, label: str, error_cls: type[Exception]) -> None:
    """Raise *error_cls* while *in_dir* holds an in-place append's journals.

    Every Datasets tool that opens an existing dataset comes through
    :func:`resolve_dataset`, and a journal there means an append into its
    archives may not have committed: Subset or Merge Plates would copy a
    partial timepoint into a new dataset, and Validate would report on it.
    Read-only on purpose — this runs from page previews on the GUI thread too —
    so it names the journals and the places that undo them
    (:func:`util.zip_append.recover`) rather than undoing anything itself.
    """
    pending = pending_journals(in_dir)
    if pending:
        raise error_cls(
            f"{label} ({in_dir.parent}) holds an unfinished in-place addition "
            f"({', '.join(p.name for p in pending[:3])}). Open it in Review, run Analyze on it, "
            "or use Concatenate's \"Undo the unfinished addition\" to undo it first.")


def read_info(paths: DatasetPaths, *, label: str) -> dict:
    """Read a dataset's ``out/pipeline_info.json`` as a raw dict."""
    info_path = paths.out_dir / "pipeline_info.json"
    if not info_path.exists():
        raise DatasetPathsError(f"{label}: no pipeline_info.json in its 'out' folder.")
    try:
        data = json.loads(info_path.read_text())
    except (OSError, json.JSONDecodeError) as exc:
        raise DatasetPathsError(f"{label}: could not read pipeline_info.json ({exc}).") from exc
    if not isinstance(data, dict):
        raise DatasetPathsError(f"{label}: pipeline_info.json is not a JSON object.")
    return data


def has_folder_mode_output(paths: DatasetPaths) -> bool:
    """True if *paths* holds per-well QC output as ``out/<WELL>/`` folders
    (``compressed_output=False``) rather than ``<WELL>_out.zip`` archives —
    a layout most Datasets utilities don't merge/copy member-by-member."""
    with swallow("scan out/ for folder-mode wells"):
        for entry in paths.out_dir.iterdir():
            if entry.is_dir() and canonical_well_label(entry.name):
                return True
    return False


# ── destination state (crash/restart detection) ──────────────────────────────
def destination_has_content(dest: DatasetPaths) -> bool:
    """True if *dest*'s ``in`` or ``out`` folder exists and holds any file other than operating-system debris
    (``member_names.is_os_junk_member``): a fresh destination someone opened in Finder holds a ``.DS_Store``, and
    is still empty."""
    from datasets.core.member_names import is_os_junk_member

    def _has(folder: Path) -> bool:
        return folder.is_dir() and any(not is_os_junk_member(entry.name) for entry in folder.iterdir())

    return _has(dest.in_dir) or _has(dest.out_dir)


def destination_is_complete_dataset(dest: DatasetPaths) -> bool:
    """True if *dest* already holds a finished dataset.

    Every feature's ``apply.execute_plan`` writes ``out/pipeline_info.json``
    last, only after every well has been copied and verified — so its
    presence means either a prior run into this folder completed, or the
    folder is an unrelated, already-analyzed dataset. Either way it must not
    be silently overwritten.
    """
    return (dest.out_dir / "pipeline_info.json").exists()


def destination_has_marker(dest: DatasetPaths, marker_name: str) -> bool:
    """True if a prior run into *dest* started and never finished.

    A feature's ``apply.execute_plan`` writes its own marker (*marker_name*)
    as its first action and removes it as its last (after the merged sidecar
    is written) — this is the **only** signal that leftover content under
    ``in``/``out`` came from an interrupted attempt. Content without the
    marker is never assumed to be a failed run (it could be a zipped-but-
    unanalyzed plate) and is refused instead — see
    :func:`destination_has_unrecognized_content`.
    """
    return (dest.root / marker_name).exists()


def destination_is_failed_run(dest: DatasetPaths, marker_name: str) -> bool:
    """True if *dest* holds leftovers from a run that never finished — safe
    to clear and rebuild. See :func:`destination_has_marker`."""
    return destination_has_marker(dest, marker_name) and not destination_is_complete_dataset(dest)


def destination_has_unrecognized_content(dest: DatasetPaths, marker_name: str) -> bool:
    """True if *dest* has files under ``in``/``out`` that are neither a
    finished dataset nor a marked in-progress attempt — e.g. a plate that's
    been zipped but not yet analyzed. Never auto-cleared; the destination
    field requires an empty folder."""
    return (
        destination_has_content(dest)
        and not destination_has_marker(dest, marker_name)
        and not destination_is_complete_dataset(dest)
    )


# ── well enumeration ─────────────────────────────────────────────────────────
def in_containers(paths: DatasetPaths) -> dict[str, Path]:
    """Map each well to its raw-input container (``<WELL>.zip`` or ``<WELL>/``).

    Keys are canonical wells (``A01``); a zip wins over a same-well folder. This
    is what lets a caller find a container from a canonical well even when the
    file on disk is unpadded (``A1.zip``).

    One well, one container: a dataset holding **both** ``in/A1.zip`` and
    ``in/A01.zip`` canonicalises them to the same key and one of them is simply
    not in the result, so a copy tool trusting this map writes a destination
    that is quietly missing a whole well's images. The map cannot represent that
    state, so it does not try to; what it does instead is pick the survivor
    deterministically — sorted order, and the spelling that already *is* the
    canonical label wins — so the outcome no longer depends on the order the
    filesystem returned. Naming the state is :func:`well_spelling_collisions`,
    and every tool that copies a dataset asks it before starting.

    A zip beside a same-well *folder* is not that state and is not reported:
    the pipeline ignores well folders whenever any zip is present, so the two
    layouts have a settled precedence and this map follows it.
    """
    containers: dict[str, Path] = {}
    for zip_path in zip_files_in(paths.in_dir):
        well = canonical_well_label(zip_path.stem)
        if well and (well not in containers or zip_path.stem == well):
            containers[well] = zip_path
    with swallow("enumerate in/ well folders"):
        for entry in sorted(paths.in_dir.iterdir()):
            if entry.is_dir():
                well = canonical_well_label(entry.name)
                if well:
                    containers.setdefault(well, entry)
    return containers


def _by_well(pairs) -> dict[str, list[Path]]:
    """Group ``(well, path)`` pairs into ``well -> [paths]``, sorted."""
    grouped: dict[str, list[Path]] = {}
    for well, path in pairs:
        grouped.setdefault(well, []).append(path)
    return {well: sorted(paths) for well, paths in grouped.items()}


def well_spelling_collisions(paths: DatasetPaths) -> dict[str, list[Path]]:
    """Every well that more than one file (or folder) in this dataset claims.

    ``in_containers`` / ``out_zips`` / ``out_csvs`` / ``out_folders`` each map a
    canonical well to exactly one path, so two spellings of the same position —
    ``A1.zip`` beside ``A01.zip``, the state a plate exported by a scope that
    does not zero-pad and later topped up by a run that does is left in — silently
    collapse to one. Nothing about the surviving map says a well's other archive
    exists, and every Datasets copy tool reads the map rather than the folder, so
    the images in the loser vanish from the copy and the run reports success with
    a well count that never mentions them.

    Returns ``{well: [every path claiming it]}`` for the wells where that is
    true, and ``{}`` for a healthy dataset. Only genuine same-role duplicates
    count:

    * two raw-input zips, or two raw-input folders, for one well;
    * two ``<WELL>_out.zip`` QC archives, or two ``out/<WELL>/`` folders;
    * two measurements CSVs for one well **under the same ``--csv_prefix``**.
      Two CSVs with *different* prefixes is the mixed-prefix state Validate
      already reports and names a cause for; it is a different question from
      one plate position being spelled two ways, and answering both here would
      make every copy tool refuse a dataset Validate merely comments on.
    """
    collisions: dict[str, list[Path]] = {}

    def _collect(pairs) -> None:
        for well, group in _by_well(pairs).items():
            if len(group) > 1:
                collisions.setdefault(well, [])
                collisions[well] = sorted(set(collisions[well]) | set(group))

    _collect(
        (canonical_well_label(z.stem), z)
        for z in zip_files_in(paths.in_dir) if canonical_well_label(z.stem)
    )
    _collect(
        (canonical_well_label(z.stem[:-4]), z)
        for z in paths.out_dir.glob("*_out.zip")
        if z.stem.endswith("_out") and canonical_well_label(z.stem[:-4])
    )
    with swallow("scan in/ and out/ for duplicate well folders"):
        for folder in (paths.in_dir, paths.out_dir):
            _collect(
                (canonical_well_label(e.name), e)
                for e in folder.iterdir()
                if e.is_dir() and canonical_well_label(e.name)
            )
    # Keyed on (prefix, well) so only the same-prefix duplicate counts.
    prefixed: dict[tuple[str, str], list[Path]] = {}
    for csv_path in glob_csvs(paths.out_dir):
        split = split_stem_well(csv_stem(csv_path.name))
        if split is not None:
            prefixed.setdefault(split, []).append(csv_path)
    _collect(
        (well, path)
        for (_prefix, well), group in prefixed.items() if len(group) > 1
        for path in group
    )
    return collisions


def describe_well_collisions(collisions: dict[str, list[Path]]) -> str:
    """The user-facing sentence a copy tool refuses with. ``""`` for none.

    One line per well, naming every file that claims it, so the user can see
    which two spellings to reconcile without going to look.
    """
    if not collisions:
        return ""
    lines = [
        f"  \u2022 {well}: " + ", ".join(path.name for path in paths)
        for well, paths in sorted(collisions.items())
    ]
    listing = "\n".join(lines)
    return (
        f"{len(collisions)} well(s) in this dataset are claimed by more than "
        "one file, under different spellings of the same plate position:\n"
        f"{listing}\n\n"
        "Only one of each pair would be copied and the rest would be lost "
        "without a word, so this is refused. Rename or merge them so each "
        "well has exactly one raw-input archive, one QC archive and one "
        "measurements CSV, then try again."
    )


def out_csvs(paths: DatasetPaths) -> dict[str, Path]:
    """Map each well to its ``<prefix>_<WELL>.csv`` measurements file.

    A duplicate well key (two CSVs from two different ``--csv_prefix`` runs
    both ending in the same well token) is resolved by plain dict overwrite —
    last one globbed wins, in filesystem glob order. Callers that need to
    notice a mixed-prefix ``out/`` folder (Validate does) must glob
    ``out/*.csv`` themselves rather than trust this map for that purpose.
    """
    csvs: dict[str, Path] = {}
    for csv_path in glob_csvs(paths.out_dir):
        well = well_from_stem(csv_stem(csv_path.name))
        if well:
            csvs[well] = csv_path
    return csvs


def out_zips(paths: DatasetPaths) -> dict[str, Path]:
    """Map each well to its ``<WELL>_out.zip`` QC-image archive."""
    zips: dict[str, Path] = {}
    for zip_path in paths.out_dir.glob("*_out.zip"):
        stem = zip_path.stem
        well = canonical_well_label(stem[:-4]) if stem.endswith("_out") else None
        if well:
            zips[well] = zip_path
    return zips


def out_folders(paths: DatasetPaths) -> dict[str, Path]:
    """Map each well to its ``out/<WELL>/`` folder-mode QC-image folder
    (``compressed_output=False`` — see :func:`has_folder_mode_output`).
    Disjoint from :func:`out_zips` in practice (a dataset is written either
    zipped or folder-mode, never both), but a caller that needs "done" image
    evidence regardless of which mode produced it should check both."""
    folders: dict[str, Path] = {}
    with swallow("scan out/ for folder-mode wells"):
        for entry in paths.out_dir.iterdir():
            well = canonical_well_label(entry.name) if entry.is_dir() else None
            if well:
                folders[well] = entry
    return folders


def dataset_wells(paths: DatasetPaths) -> set[str]:
    """Every 96-well position present in a dataset's ``in`` or ``out``."""
    return (
        set(in_containers(paths)) | set(out_csvs(paths))
        | set(out_zips(paths)) | set(out_folders(paths))
    )


def preview_wells(root: Path | str) -> list[str]:
    """Best-effort ``dataset_wells`` for a GUI status preview — sorted, and
    ``[]`` for anything that isn't (yet) a real dataset folder, rather than
    raising. Deliberately not :func:`resolve_dataset`: a page calls this on
    every keystroke/field change while the user is still typing a path, and
    "not a valid path yet" is the normal, expected state through most of
    that, not an error to report."""
    root = Path(root)
    if not root.is_dir():
        return []
    paths = DatasetPaths(root=root, in_dir=root / "in", out_dir=root / "out")
    with swallow("preview dataset wells"):
        return sorted(dataset_wells(paths))
    return []


def shorten_headline(text: str, *full_paths: str) -> str:
    """Replace every occurrence of each of *full_paths* in *text* with its
    basename.

    A ``execute_plan``/``apply`` success summary is built by formatting a
    full destination (or source) path into a sentence — right for the log
    line, unreadable as a dashboard headline, where it pushed the actual
    "N well(s)" result off to the side or off-screen. The caller keeps the
    original *text* for the log and passes it again as the dashboard's
    tooltip, so nothing is actually lost — only the headline itself is
    shortened. Skips any path that is empty (the in-place Import Loose
    case, whose ``dest_root`` is ``""``) — ``"".replace`` would otherwise
    insert its basename between every character of *text*.
    """
    shortened = text
    for full_path in full_paths:
        if full_path:
            shortened = shortened.replace(full_path, Path(full_path).name)
    return shortened


# ── input-side availability scan ─────────────────────────────────────────────
# Mirrors process_microscopy._collect_image_stems / _collect_available_schema_
# values, generalised so a Datasets feature can ask "what timepoints/FOVs does
# the raw input actually cover" independent of what pipeline_info.json claims
# — the question Validate needs to answer, and the pipeline's own answer at
# write_pipeline_info time, so a rebuilt sidecar can't disagree with a fresh
# run's. Deliberately not imported from process_microscopy itself: that would
# drag the whole pipeline import graph into a Datasets compute module.
def collect_input_image_stems(
    in_dir: Path, *, known_zip_members: dict[Path, set[str]] | None = None,
) -> set[str]:
    """Every image filename stem findable under *in_dir* — loose top-level
    images, one level of well subfolders, or well zips' image members.

    *known_zip_members* maps a zip path to member names a caller has **already**
    listed, so that zip is not opened again here. Validate reads every well's
    input archive during its per-well scan and then needs this same answer for
    its sidecar-drift check; without the passthrough it re-opened and re-listed
    every archive in the folder, serially, after the scan had finished with them.
    A path absent from the map (or mapped to nothing) is read normally, so the
    result is identical either way.

    Every candidate goes through :func:`util.image_exts.is_run_input_member`,
    the predicate ``process_microscopy._collect_image_stems`` (which this
    mirrors) already applies. A bare suffix test reads an AppleDouble twin
    (``__MACOSX/._E_GFP_A01_f0_0h.tif``, one per image in an archive packed on
    a Mac) as an image, and its stem splits into a different set of fields:
    a raw plate then listed ``f0`` and ``f1`` as timepoints, which made
    Concatenate's default gap one hour and refused the recorded one.
    """
    stems: set[str] = set()

    def _add_files(folder: Path) -> None:
        with swallow(f"list images under {folder}"):
            for p in folder.iterdir():
                if p.is_file() and is_run_input_member(p.name):
                    stems.add(p.stem)

    _add_files(in_dir)
    with swallow(f"list well subfolders under {in_dir}"):
        for entry in in_dir.iterdir():
            if entry.is_dir():
                _add_files(entry)

    def _add_member_stems(names) -> None:
        for member in names:
            if is_run_input_member(member):
                stems.add(Path(member.rsplit("/", 1)[-1]).stem)

    for zip_path in zip_files_in(in_dir):
        known = (known_zip_members or {}).get(zip_path)
        if known:
            _add_member_stems(known)
            continue
        with swallow(f"scan {zip_path} for image stems"):
            with zipfile.ZipFile(zip_path, "r") as zf:
                _add_member_stems(zf.namelist())
    return stems


def collect_available_schema_values(
    in_dir: Path,
    *,
    schema_fields,
    sep: str,
    field_name: str,
    sort_key: Callable,
) -> list[str]:
    """Every distinct value of *field_name* found across ``in_dir``'s images,
    sorted by *sort_key*. Returns ``[]`` if *field_name* isn't in the schema."""
    return schema_values_from_stems(
        collect_input_image_stems(in_dir), schema_fields=schema_fields,
        sep=sep, field_name=field_name, sort_key=sort_key)


def schema_values_from_stems(
    stems,
    *,
    schema_fields,
    sep: str,
    field_name: str,
    sort_key: Callable,
) -> list[str]:
    """:func:`collect_available_schema_values` for stems already in hand.

    A caller asking about two fields (Validate wants both ``timepoint`` and
    ``fov``) would otherwise walk the whole input folder once per field, since
    the walk is by far the expensive half and the token extraction is trivial.
    """
    fields = [str(f).strip().lower() for f in schema_fields]
    if field_name not in fields:
        return []
    field_idx = fields.index(field_name)
    values: set[str] = set()
    for stem in stems:
        parts = stem.split(sep)
        if 0 <= field_idx < len(parts):
            tok = str(parts[field_idx]).strip()
            if tok:
                values.add(tok)
    return sorted(values, key=sort_key)


# ── sidecar comparison, shared by more than one tool ─────────────────────────
# These read a dataset's ``pipeline_info.json`` rather than its folders, but
# they live here because this module is already the one that produces those
# dicts (:func:`read_info`) and because ARCHITECTURE §6b requires anything more
# than one tool needs to sit in ``core`` — Concatenate owned both of these,
# and Subset and Merge Plates reached across into it, which is precisely the
# import that stops a feature being independently deletable.

#: Sidecar fields that must agree before two datasets can be combined. A
#: difference in any of them means the two plates were not analysed the same
#: way, so their measurements are not comparable.
COMPAT_KEYS = (
    "schema",
    "separator",
    "schema_fields",
    "well_index",
    "channel_index",
    "fov_index",
    "tp_index",
    "nuclear_token",
    "segmentation_method",
)


def z_measurement(info: dict) -> tuple:
    """What a result was measured on in Z: the key two analysed datasets must share to be combined.

    Derived from the sidecar's ``z`` block, not the block itself, and not added to :data:`COMPAT_KEYS`: the block
    also holds what only narrows a measurement (the planes' range, the stride, the depth, the Z step), and two
    plates measured on the max projection of planes 1 to 11 and of planes 1 to 9 are measured the same way. Those
    differences are warned about where the datasets are joined, never refused here.

    ``("none",)`` for a dataset with no ``z`` block, or one with no handling and no page-0 wells (a 2-D plate, or
    one analysed before Z handling was recorded); ``("max",)``, ``("mean",)`` or ``("best_focus",)``;
    ``("plane", plane_index)``, because plane 3 and plane 4 are different measurements; ``("volume",
    volume_method)``. Wells kept from a run that read the first page of a stack (``page0_wells``) are a different
    measurement from the rest of the plate, so a plate holding some is keyed ``("page0",)`` followed by the key of
    its own handling (``("page0", "max")``): it joins only a plate with the same handling and the same kind of
    leftover. ``("page0",)`` alone is a plate with no handling at all, every well of it read at page 0.
    """
    block = info.get("z") if isinstance(info, dict) else None
    if not isinstance(block, dict):
        return ("none",)
    handling = block.get("handling")
    if handling is None:
        base: tuple = ()
    elif handling == "plane":
        base = ("plane", block.get("plane_index"))
    elif handling == "volume":
        base = ("volume", block.get("volume_method"))
    else:
        base = (str(handling),)
    if block.get("page0_wells"):
        return ("page0", *base)
    return base or ("none",)


def z_measurement_phrase(key: tuple) -> str:
    """:func:`z_measurement`'s key in the words a person reads, with plane numbers (never indices)."""
    if key[0] == "page0" and len(key) > 1:
        return f"{z_measurement_phrase(key[1:])}, with some wells still measured on the first plane of each stack"
    kind = key[0]
    if kind == "plane":
        return "one plane" if key[1] is None else f"plane {plane_number(int(key[1]))}"
    if kind == "volume":
        return {"3d": handling_phrase("volume"), "linked": "whole volume (linked planes)"}.get(key[1], "whole volume")
    fixed = {"none": "one plane per image", "page0": "the first plane of each stack (earlier version)"}
    return fixed.get(kind) or handling_phrase(kind)


def z_measurement_description(info: dict, *, planes: str = "") -> str:
    """What this dataset was measured on, for a person: :func:`z_measurement_phrase`, naming the page-0 wells of a mixed plate.

    *planes* (``"planes 1 to 11"``) is put after the handling and before the page-0 clause. At most
    :data:`PAGE0_WELLS_NAMED` wells are named, then "and N more", so a full plate stays one readable sentence.
    """
    key = z_measurement(info)
    suffix = f" of {planes}" if planes else ""
    if key[0] != "page0" or len(key) == 1:
        return z_measurement_phrase(key) + suffix
    return f"{z_measurement_phrase(key[1:])}{suffix}, {page0_wells_clause(info['z']['page0_wells'])}"


#: How many page-0 wells a description names before it says "and N more".
PAGE0_WELLS_NAMED = 8


def page0_wells_clause(wells) -> str:
    """``with 2 wells (A01, B02) still measured on the first plane of each stack``: how a sentence about an analysed dataset
    names the wells an earlier version measured at page 0. At most :data:`PAGE0_WELLS_NAMED` are named, then "and N more".
    The one wording, for :func:`z_measurement_description` and Subset's refusal of a cut on analysed results."""
    names = [str(w) for w in wells]
    noun = "1 well" if len(names) == 1 else f"{len(names)} wells"
    named = ", ".join(names[:PAGE0_WELLS_NAMED])
    if len(names) > PAGE0_WELLS_NAMED:
        named += f" and {len(names) - PAGE0_WELLS_NAMED} more"
    return f"with {noun} ({named}) still measured on the first plane of each stack"


#: The ``z`` block's fields that describe one dataset's planes rather than how the plate was measured. The
#: measurement itself (handling, volume method, smFISH filter, plane, fallbacks) cannot differ between two datasets
#: that were allowed to join (:func:`check_compatible`).
Z_EXTENT_FIELDS = ("planes_total", "plane_indices", "range_index", "step_every", "z_step_um")


def merge_z_blocks(z1, z2, *, well_map: dict | None = None) -> dict | None:
    """The ``z`` block of a sidecar that joins two datasets (Concatenate, Merge Plates), or ``None`` for no change.

    The result is dataset 1's block with: each of :data:`Z_EXTENT_FIELDS` set to ``None`` where the two differ, or
    where dataset 2 has no ``z`` block at all (its planes are then unknown, and dataset 1's range must not be
    claimed for them); and ``page0_wells`` the sorted union of both datasets' (dataset 2's at their positions in
    *well_map*, when given), so the wells still measured on a stack's first plane stay marked. ``None`` when
    dataset 1 has no block: there is nothing of its to extend, and :func:`check_compatible` has already required
    the two to be measured the same way.
    """
    if not isinstance(z1, dict):
        return None
    merged = dict(z1)
    if isinstance(z2, dict):
        for field in Z_EXTENT_FIELDS:
            if z1.get(field) != z2.get(field):
                merged[field] = None
    else:
        for field in Z_EXTENT_FIELDS:
            merged[field] = None
    mapping = well_map or {}
    union = {str(w) for w in z1.get("page0_wells") or []}
    if isinstance(z2, dict):
        union |= {mapping.get(str(w), str(w)) for w in z2.get("page0_wells") or []}
    if union:
        merged["page0_wells"] = sorted(union)
    return merged


def dataset_depth(ds: DatasetPaths, *, read_images: bool = True) -> tuple[int | None, bool]:
    """How many Z-planes a dataset holds, and whether that was read from its images: ``(depth, from_images)``.

    Depth is what the dataset *holds*: the kept planes' count for a dataset a Subset cut, otherwise the acquired
    depth its acquisition record states (``dataset_z``). A dataset with no record, or whose timepoints state
    different depths, is read from the headers of one image per channel of the first well when *read_images* (no pixel decoded);
    ``(None, False)`` when that is declined or finds nothing. ``None`` is unknown, never a depth of its own.
    """
    with swallow(f"read {ds.root}'s acquisition record for its depth"):
        z = dataset_z(read_record(ds.root))
        depth = z["kept_depth"]
        if depth is not None:
            return int(depth), False
    if read_images:
        # The plate's depth as the run reads it (:func:`pipeline.zstack_record.first_member_depth`): the deepest of one image
        # per channel in the first well archive, or of the first well's loose images in ``in/``. ``None`` where there is nothing to read.
        zips = zip_files_in(ds.in_dir)
        if zips:
            return first_member_depth(zips[0]), True
        if ds.in_dir.is_dir() and any(ds.in_dir.rglob("*")):
            return first_member_depth(ds.in_dir), True
    return None, False


def z_summary(ds: DatasetPaths, info: dict, *, read_images: bool = True) -> str:
    """One dataset's Z in a person's words, for a page before a run: ``11 Z-planes, 0.5 µm apart, measured on max
    projection``.

    Depth and step come from the acquisition record (``dataset_z``), the last clause from the sidecar's ``z``
    block and only for an analysed dataset (*info* has one). ``Z step not recorded`` when the step is ``None``; a
    depth read from the images (:func:`dataset_depth`) says ``(read from the images)``, and a dataset of one plane per
    image, whether its record or its images say so, says nothing. ``""`` for a dataset that states no depth, or that is not (yet) a readable
    dataset: a page calls this while a path is being picked, so it never raises.
    """
    depth, from_images = dataset_depth(ds, read_images=read_images)
    if depth is None or depth <= 1:
        return ""      # a flat plate (the converters record z_planes: 1) has no Z to state
    step = None
    with swallow(f"read {ds.root}'s Z step"):
        step = dataset_z(read_record(ds.root))["z_step_um"]
    line = planes_phrase(depth) + step_clause(step, unset="Z step not recorded")
    if from_images:
        line += " (read from the images)"
    if isinstance(info.get("z"), dict):
        line += f", measured on {z_measurement_phrase(z_measurement(info))}"
    return line


def check_compatible(info1: dict, info2: dict, *, error_cls: type[Exception]) -> None:
    """Raise *error_cls* if the two sidecars were not produced the same way.

    The exception type is the caller's, the same way the destination-state
    predicates above take the caller's own marker filename: each tool raises one
    error class so a caller can catch its whole surface, and that class is the
    tool's to name.
    """
    diffs = [
        f"  • {key}: dataset 1 = {info1.get(key)!r}, dataset 2 = {info2.get(key)!r}"
        for key in COMPAT_KEYS
        if info1.get(key) != info2.get(key)
    ]
    z_sentence = None
    if z_measurement(info1) != z_measurement(info2):
        z_sentence = (
            "These datasets were measured differently: "
            f"Dataset 1 on {z_measurement_description(info1)}, Dataset 2 on {z_measurement_description(info2)}. "
            "Re-run one so they match."
        )
    if diffs:
        raise error_cls(
            "The two datasets were not analysed the same way, so their "
            "measurements can't be concatenated:\n" + "\n".join(diffs)
            + (("\n" + z_sentence) if z_sentence else "")
        )
    if z_sentence:
        raise error_cls(z_sentence)


def known_channel_tokens(*infos: dict) -> tuple[str, ...]:
    """Every channel-scoped-role discriminator token the given sidecars declare.

    Used to disambiguate a channel-scoped role suffix (``_tophat_gfp``,
    ``_smfish_nir``) when rewriting a zip member's field — the role catalog
    cannot strip that suffix without knowing which tokens are valid channels for
    *these* datasets. Variadic because a tool comparing two datasets passes both
    and a tool working on one passes one; the result is order-preserving and
    de-duplicated either way.
    """
    tokens: list[str] = []
    for info in infos:
        for key in ("fluor_tokens", "smfish_tokens"):
            for tok in info.get(key, []) or []:
                tok = str(tok).strip().lower()
                if tok and tok not in tokens:
                    tokens.append(tok)
        phase = str(info.get("phase_token", "") or "").strip().lower()
        if phase and phase not in tokens:
            tokens.append(phase)
    return tuple(tokens)


# ── the per-tool wrapper set ─────────────────────────────────────────────────
def make_dataset_api(error_cls: type[Exception], marker_name: str):
    """Return this module's dataset entry points bound to one tool's choices.

    Three tools wrapped the same five functions identically, differing only in
    which exception they raise and which in-progress marker filename they own.
    The wrappers exist for a real reason — every raise inside a tool's compute
    module should carry that tool's error type, so a caller can catch its whole
    surface with one ``except`` — but writing them out per tool is how the five
    drift apart.

    Returns a namespace with ``resolve_dataset``, ``read_info``,
    ``destination_has_marker``, ``destination_is_failed_run`` and
    ``destination_has_unrecognized_content``; a tool binds them to module-level
    names so its own public API is unchanged.
    """
    def resolve(root: Path | str, *, label: str) -> DatasetPaths:
        try:
            return resolve_dataset(root, label=label)
        except DatasetPathsError as exc:
            raise error_cls(str(exc)) from exc

    def info(paths: DatasetPaths, *, label: str) -> dict:
        try:
            return read_info(paths, label=label)
        except DatasetPathsError as exc:
            raise error_cls(str(exc)) from exc

    return SimpleNamespace(
        resolve_dataset=resolve,
        read_info=info,
        destination_has_marker=lambda dest: destination_has_marker(dest, marker_name),
        destination_is_failed_run=lambda dest: destination_is_failed_run(dest, marker_name),
        destination_has_unrecognized_content=(
            lambda dest: destination_has_unrecognized_content(dest, marker_name)
        ),
    )
