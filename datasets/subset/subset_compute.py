"""Pure planning for the Subset / Split Dataset feature.

Copies a filtered slice of a dataset — a set of wells, timepoints, and/or
FOVs — into a fresh destination folder, leaving the source untouched.
Deliberately **keeps every kept row's original timepoint hours** (no
re-basing): a subset of 24h–72h stays labelled 24h–72h. That single decision
is what keeps this feature small — the four coupled timepoint-derived values
ARCHITECTURE §6b documents for Concatenate (the `timepoint` label, the
numeric `timepoint_hours` column, the `filename` column, and the zip member's
own name) never diverge here because **nothing about a kept row or member is
rewritten at all**. Filtering is a pure predicate over what's already there.
"""

from __future__ import annotations

import json
import os
import socket
import zipfile
from collections.abc import Collection
from dataclasses import dataclass, field
from pathlib import Path

from util.image_exts import is_run_input_member
from util.process_identity import process_started, still_running
from util.timepoint import parse_hours
from util.well_token import canonical_well_label
from domain.image_identity import (
    PipelineSchema,
    load_schema,
    normalize_fov,
)
from domain.tp_match import tp_close
from domain.unfinished_dataset import refusal_as_source
from datasets.core.dataset_paths import (
    page0_wells_clause,
    make_dataset_api,
    DatasetPaths,
    dataset_wells,
    describe_well_collisions,
    well_spelling_collisions,
    destination_is_complete_dataset,
    has_folder_mode_output,
    in_containers,
    out_csvs,
    out_zips,
)
from datasets.core.containers import (
    FILENAME_COLUMN,
    TIMEPOINT_COLUMN,
    TIMEPOINT_HOURS_COLUMN,
)
from datasets.core.member_names import discover_parsed_member
from datasets.core.nanowell_tables import carried_nanowell_block, has_nanowell_tables, refuse_unusable_tables
from datasets.core.dataset_paths import destination_clash, known_channel_tokens, refuse_unfinished_append
from datasets.core.raw_dataset import is_raw_dataset, raw_paths
from datasets.subset.archive_checks import ArchiveProblem, refuse_ambiguous_archives, refuse_empty_stacks
from datasets.subset.raw_compute import (
    RawSchemaError,
    RawSource,
    refuse_unheld_planes,
    require_axes,
    resolve_raw_source,
)
from pipeline.field_quality_record import FIELD_QUALITY_BLOCK, dataset_name, narrow_block, shortfall_warning
from pipeline.plate_sources import plate_sources, set_plate_sources, sources_held
from pipeline.sidecar import without_per_run_blocks
from pipeline.zstack import plane_number, plane_words
from pipeline.zstack_record import handling_phrase
from util.schema import DEFAULT_SEP
from util.z_words import ordinal, plane_list, planes_range

IN_PROGRESS_MARKER = ".aw_subset_in_progress"

#: Written at an in-only dataset's root while Subset edits it in place, holding the schema and the filter the
#: edit is applying. Each well archive is replaced atomically, so an interrupted edit leaves every archive either
#: as it was or as filtered; the marker is what lets the next run finish it with the same schema, since by then
#: the archives no longer match the acquisition record the schema was checked against.
IN_PLACE_MARKER = ".aw_subset_in_place"


class SubsetError(Exception):
    """A subset can't proceed. The message is user-facing."""


# The five dataset entry points, bound to this tool's error class and its
# own in-progress marker. See ``core.dataset_paths.make_dataset_api``
# for why they are generated rather than written out: three tools carried
# the same five wrappers, differing only in these two choices.
_api = make_dataset_api(SubsetError, IN_PROGRESS_MARKER)
resolve_dataset = _api.resolve_dataset
read_info = _api.read_info
destination_has_marker = _api.destination_has_marker
destination_is_failed_run = _api.destination_is_failed_run
destination_has_unrecognized_content = _api.destination_has_unrecognized_content

@dataclass(frozen=True)
class SubsetFilter:
    """``None`` on any field means "keep everything" for that axis.

    ``timepoint_labels`` are the raw ``available_timepoints`` strings the UI
    lets the user check — resolved to hours (via :func:`util.timepoint.parse_hours`)
    once here, so every downstream comparison is numeric and tolerant of
    floating-point drift the way ``domain.tp_match.tp_close``
    already is everywhere else in the app. ``fovs`` are likewise the raw
    ``available_fovs`` strings the UI checkboxes carry — resolved to
    :func:`~domain.image_identity.normalize_fov` tokens once here
    (:attr:`fov_tokens`) rather than at each comparison site, since every row/
    member's own FOV is read through the same normalizer (a purely-numeric
    label like ``"001"`` normalizes to ``"1"``; comparing that against a raw,
    unnormalized ``fovs`` set silently matched nothing).

    Both resolved sets are computed **once**, at construction, into fields the
    comparison sites read straight off. They used to be properties, which put a
    ``parse_hours`` / ``normalize_fov`` pass over the whole label set on every
    read — and :func:`member_matches` reads them up to four times for every
    member of every archive on the plate, so that pass ran hundreds of
    thousands of times a run to answer a question whose answer never changes.
    """

    wells: frozenset[str] | None = None
    timepoint_labels: frozenset[str] | None = None
    fovs: frozenset[str] | None = None
    #: The channel tokens to keep, as the member names spell them. Only an in-only dataset can be cut by
    #: channel: an analysed one has per-channel measurement columns and QC images a member filter cannot
    #: narrow (:func:`build_subset_plan` refuses it there).
    channels: frozenset[str] | None = None
    #: The Z-planes to keep, as original 0-based plane indices (never renumbered: a plane is the same plane
    #: after any earlier cut). Unlike every other axis this one decides what a kept member
    #: *holds*, not which members are kept: a cut rewrites each stack member to the planes named. The
    #: raw path (:func:`_build_raw_plan`) is what acts on it; what an analysed dataset does with a plane cut is
    #: decided where its plan is built, not by this field.
    plane_indices: frozenset[int] | None = None
    # Derived, not passed in: kept out of init/repr/eq so the filter's identity
    # and equality stay exactly what its three real fields say.
    timepoint_hours: frozenset[float] | None = field(
        init=False, repr=False, compare=False, default=None,
    )
    fov_tokens: frozenset[str] | None = field(
        init=False, repr=False, compare=False, default=None,
    )
    channel_tokens: frozenset[str] | None = field(
        init=False, repr=False, compare=False, default=None,
    )

    def __post_init__(self) -> None:
        hours = None
        if self.timepoint_labels is not None:
            parsed = {parse_hours(t) for t in self.timepoint_labels}
            hours = frozenset(h for h in parsed if h is not None)
        object.__setattr__(self, "timepoint_hours", hours)

        tokens = None
        if self.fovs is not None:
            tokens = frozenset(normalize_fov(f) for f in self.fovs)
        object.__setattr__(self, "fov_tokens", tokens)
        object.__setattr__(self, "channel_tokens", None if self.channels is None
                           else frozenset(c.strip().lower() for c in self.channels))

    @property
    def axes(self) -> set[str]:
        """The axes beyond wells this filter cuts by — the schema fields it needs."""
        return {axis for axis, value in (("timepoint", self.timepoint_labels), ("fov", self.fovs),
                                         ("channel", self.channels)) if value is not None}

    @property
    def cuts_planes(self) -> bool:
        """Whether this filter rewrites stack members to some of their planes."""
        return self.plane_indices is not None

    def as_json(self) -> dict:
        """The filter as plain lists, for the in-place marker (``None`` stays "keep everything").

        ``plane_indices`` is written only when the filter cuts planes, so the marker of every other edit is
        the four-key object it has always been, and one written before planes existed still reads.
        """
        out = {name: None if value is None else sorted(value)
               for name, value in (("wells", self.wells), ("timepoints", self.timepoint_labels),
                                   ("fovs", self.fovs), ("channels", self.channels))}
        if self.plane_indices is not None:
            out["plane_indices"] = sorted(self.plane_indices)
        return out

    @classmethod
    def from_json(cls, data) -> SubsetFilter | None:
        """The filter :meth:`as_json` wrote, or ``None`` when *data* is not one (an unreadable in-place marker).

        Exact, not lenient: the filter an interrupted in-place edit is finished with decides which images are
        deleted, so a key missing, an unknown key, or a value that is not a list of strings refuses the whole
        thing rather than reading as "keep everything" on that axis.
        """
        names = ("wells", "timepoints", "fovs", "channels")
        if not isinstance(data, dict) or set(data) not in (set(names), {*names, "plane_indices"}):
            return None
        planes = None
        if "plane_indices" in data:
            raw = data["plane_indices"]
            if not (isinstance(raw, list) and raw and all(type(i) is int and i >= 0 for i in raw)):
                return None
            planes = frozenset(raw)
        values = {}
        for name in names:
            value = data[name]
            if value is not None and not (isinstance(value, list) and all(isinstance(v, str) for v in value)):
                return None
            values[name] = None if value is None else frozenset(value)
        return cls(wells=values["wells"], timepoint_labels=values["timepoints"], fovs=values["fovs"],
                   channels=values["channels"], plane_indices=planes)


@dataclass(frozen=True)
class SubsetPlan:
    src: DatasetPaths
    dest: DatasetPaths
    schema: PipelineSchema
    channels: tuple[str, ...]
    filt: SubsetFilter
    wells_kept: tuple[str, ...]
    merged_info: dict
    dest_is_restart: bool = False
    #: The source has only ``in/`` (:func:`datasets.core.raw_dataset.is_raw_dataset`); *raw_source* says how
    #: its filenames were read, and the destination is written as a raw dataset too — ``in/`` and no ``out/``.
    raw_source: RawSource | None = None
    #: Edit the source's own archives instead of copying (in-only sources only); *dest* is then *src*.
    in_place: bool = False
    #: An earlier in-place edit of this source with this filter was interrupted; this run finishes it.
    in_place_resume: bool = False
    #: What the subset's field-quality record says beyond a clean plate's (frames not corrected, a well measured in
    #: part, a note), shown as a note and in the run's summary.
    field_quality_warning: str | None = None

    @property
    def raw(self) -> bool:
        return self.raw_source is not None


def _refuse_well_collisions(paths: DatasetPaths, label: str) -> None:
    """Refuse *paths* when two files claim one well under different
    spellings.

    Every well this tool copies is found through ``in_containers`` /
    ``out_zips`` / ``out_csvs``, each of which maps a canonical well to one
    path — so an ``A1.zip`` sitting beside an ``A01.zip`` is simply not in
    the map the copy walks, and a whole well's images leave no trace in the
    destination or in the summary. The map cannot say that happened, so the
    folder is asked directly, once, before anything is written.
    """
    message = describe_well_collisions(well_spelling_collisions(paths))
    if message:
        raise SubsetError(f"{label} can't be copied. {message}")


def _check_destination(src: DatasetPaths, dest_root: Path | str) -> tuple[DatasetPaths, bool]:
    """The destination of a copy, and whether it holds this tool's own failed attempt to clear."""
    if not str(dest_root or "").strip():
        # ``Path("")`` is the working directory, which no one chose.
        raise SubsetError("Choose a destination folder for the subset.")
    dest_root = Path(dest_root)
    dest = DatasetPaths(root=dest_root, in_dir=dest_root / "in", out_dir=dest_root / "out")

    if dest.root == src.root:
        raise SubsetError(
            "The destination must be a different folder from the source dataset."
        )
    clash = destination_clash(dest.root, src.root)
    if clash:
        raise SubsetError(clash)
    if destination_is_complete_dataset(dest):
        raise SubsetError(
            f"The destination ({dest.root}) already holds a finished dataset "
            "(out/pipeline_info.json exists there) — choose a new, empty folder."
        )
    if destination_has_unrecognized_content(dest):
        raise SubsetError(
            f"The destination ({dest.root}) already has files that weren't "
            "created by a previous subset attempt — choose an empty folder."
        )
    return dest, destination_is_failed_run(dest)


def analysed_plane_refusal(info: dict) -> str:
    """The sentence that refuses a Z-plane cut on an analysed dataset, naming how its results were measured.

    The measurement tables were computed from the planes the run's ``z`` block records (a projection of a range,
    one plane, the whole volume), so removing planes from the input stacks would leave tables describing images
    the dataset no longer holds. A dataset with no ``z`` block, or one whose handling is ``None``, was analysed
    on page 0 of each stack or on 2-D images: it is refused too, since its tables describe a plane the cut might
    remove. Planes are written as numbers (``plane_number``), never as 0-based indices.
    """
    z = info.get("z") if isinstance(info.get("z"), dict) else {}
    handling = z.get("handling")
    if handling is None:
        what = ("on the first plane of each stack (earlier version)" if z.get("page0_wells")
                else "on one plane per image")
    elif handling == "volume":
        what = "as a whole volume"
    elif handling == "plane":
        index = z.get("plane_index")
        what = "on one plane" if not isinstance(index, int) else f"on plane {plane_number(index)}"
    else:
        rng = z.get("range_index")
        total = z.get("planes_total")
        if isinstance(rng, (list, tuple)) and len(rng) == 2:
            span = planes_range(plane_number(int(rng[0])), plane_number(int(rng[1])))
        elif isinstance(total, int) and total > 0:
            span = planes_range(1, total)
        else:
            span = "all planes"
        step = z.get("step_every")
        if isinstance(step, int) and step > 1:
            span += f", every {ordinal(step)}"
        kinds = {"max": f"a {handling_phrase('max')} of", "mean": f"a {handling_phrase('mean')} of",
                 "best_focus": f"the {handling_phrase('best_focus')} of"}
        if handling in kinds:
            what = f"on {kinds[handling]} {span}"
        else:
            what = "on a Z setting this version does not name"
        page0 = [str(w) for w in (z.get("page0_wells") or [])]
        if page0 and handling in kinds:
            what += f", {page0_wells_clause(page0)}"
    return (f"These results were measured {what}. Planes cannot be removed from under them. "
            "Subset the unanalysed dataset, or re-run after cutting.")


def build_subset_plan(
    src_root: Path | str, dest_root: Path | str, filt: SubsetFilter, *,
    schema: str = "", separator: str = DEFAULT_SEP, in_place: bool = False,
) -> SubsetPlan:
    """Validate a source dataset and destination, and produce a
    :class:`SubsetPlan`. Raises :class:`SubsetError` on any incompatibility.
    Read-only — the destination is not created or cleared here.

    An in-only source (no ``out/``) goes through :func:`_build_raw_plan`, which is the only path that takes
    *schema* / *separator* (a filename schema the user typed), a channel filter, or *in_place*; an analysed
    source's schema is the one its own ``pipeline_info.json`` states.
    """
    if is_raw_dataset(src_root):
        return _build_raw_plan(Path(src_root), dest_root, filt, schema=schema, separator=separator,
                               in_place=in_place)
    if in_place:
        raise SubsetError(
            "Editing in place is only for a dataset that has not been analysed (an 'in' folder only). This one "
            "has analysis results in 'out', which would go on describing the images removed. Subset it into a "
            "new folder instead.")
    if filt.channels is not None:
        raise SubsetError(
            "Choosing channels is only for a dataset that has not been analysed (an 'in' folder only). This "
            "one's measurement tables and QC images are per channel, and Subset does not rewrite them.")
    src = resolve_dataset(src_root, label="source dataset")
    if filt.cuts_planes:
        raise SubsetError(analysed_plane_refusal(read_info(src, label="source dataset")))
    dest, dest_is_restart = _check_destination(src, dest_root)

    _refuse_well_collisions(src, "The source dataset")
    if has_nanowell_tables(src) and filt.fovs is not None:
        raise SubsetError(
            "The source dataset holds nanowell results, which are per well and measured over all of the "
            "well's tiles together, so they cannot be cut to a set of fields: the destination would hold "
            "tables measured from tiles it does not have. Subset by wells and timepoints instead (the "
            "nanowell tables are carried for those), or choose a dataset without nanowell results.")
    refuse_unusable_tables(src, "The source dataset", SubsetError)

    if has_folder_mode_output(src):
        raise SubsetError(
            "The source dataset stores its QC images as per-well folders "
            "(out/<WELL>/) instead of <WELL>_out.zip archives — Subset only "
            "supports the zipped output layout. Re-run the pipeline with "
            "compressed output, or zip the folders manually, then try again."
        )

    info = read_info(src, label="source dataset")
    schema = load_schema(info)
    channels = known_channel_tokens(info)

    all_wells = dataset_wells(src)
    wells_kept = tuple(sorted(all_wells if filt.wells is None else (all_wells & filt.wells)))
    if not wells_kept:
        raise SubsetError("No wells match the requested filter.")
    _check_archives(src, wells_kept, filt, schema, channels, in_place=False)

    # ``run_report`` and ``run_check`` describe what one run made of the source's whole input — which wells and
    # which FOV-groups or timepoints it failed. Carried, a subset that left out a damaged last frame went on
    # reporting that frame's failure (Review's load warning, Home's record, Validate's evidence), and one that kept
    # a few wells reported the plate's totals. Neither can be narrowed from its own contents: a failed group is
    # named by a nuclear file name or a timepoint token, and the counts beside it are of the source's input. So
    # neither is carried (``pipeline.sidecar.PER_RUN_BLOCKS``): Home then says the subset has no completeness
    # record, and Validate writes one from what the subset holds.
    merged_info = without_per_run_blocks(info)
    if "nanowell" in merged_info:
        merged_info["nanowell"] = carried_nanowell_block(merged_info["nanowell"])
    if filt.timepoint_labels is not None:
        kept_hours = filt.timepoint_hours or frozenset()
        merged_info["available_timepoints"] = [
            t for t in (info.get("available_timepoints", []) or [])
            if parse_hours(str(t)) in kept_hours
        ]
    if filt.fovs is not None:
        merged_info["available_fovs"] = [
            f for f in (info.get("available_fovs", []) or [])
            if normalize_fov(str(f)) in filt.fov_tokens
        ]

    if plate_sources(info):
        set_plate_sources(merged_info, sources_held(info, wells_kept, merged_info.get("available_timepoints") or ()))
    quality_warning = _narrow_field_quality(merged_info, info, src, dest, wells_kept, filt, schema, channels)

    return SubsetPlan(
        src=src, dest=dest, schema=schema, channels=channels, filt=filt,
        wells_kept=wells_kept, merged_info=merged_info, dest_is_restart=dest_is_restart,
        field_quality_warning=quality_warning,
    )


def _narrow_field_quality(merged_info: dict, info: dict, src: DatasetPaths, dest: DatasetPaths,
                          wells_kept: tuple[str, ...], filt: SubsetFilter, schema: PipelineSchema,
                          channels: tuple[str, ...]) -> str | None:
    """Cut *merged_info*'s field-quality block to what the subset keeps; the warning when the result says more than a
    clean plate's."""
    source = info.get(FIELD_QUALITY_BLOCK)
    if source is None:
        return None
    kept = {canonical_well_label(w) or w for w in wells_kept}
    times = [str(t).strip() for t in merged_info.get("available_timepoints", []) or [] if str(t).strip()]
    cuts = filt.timepoint_hours is not None or filt.fovs is not None

    def keep_time(token: str) -> bool:
        return timepoint_kept(token, filt)

    def keep_fov(token) -> bool:
        return filt.fov_tokens is None or normalize_fov(token) in filt.fov_tokens

    def keep_field(entry: dict) -> bool:
        return keep_time(str(entry.get("timepoint", ""))) and keep_fov(entry.get("fov", ""))

    def lacking(label: str, record: dict) -> int | None:
        """The fields the subset's images of *label* show and *record* has no entry for; ``None`` if unreadable."""
        present = _image_fields(src, canonical_well_label(label) or label, schema, channels, filt)
        if not present:
            return None
        entries = {(normalize_fov(f.get("fov", "")), parse_hours(str(f.get("timepoint", ""))))
                   for f in record["fields"]}
        return len(present - entries)

    block = narrow_block(
        source, keep_well=lambda w: (canonical_well_label(w) or w) in kept,
        keep_field=keep_field if cuts else None, keep_timepoint=keep_time if filt.timepoint_hours is not None else None,
        keep_fov=keep_fov, lacking=lacking, holds={w: times for w in wells_kept},
        name=dataset_name(dest.root, None, info))
    if block is None:
        merged_info.pop(FIELD_QUALITY_BLOCK)
        return None
    merged_info[FIELD_QUALITY_BLOCK] = block
    return shortfall_warning(block)


def _image_fields(src: DatasetPaths, well: str, schema: PipelineSchema, channels: tuple[str, ...],
                  filt: SubsetFilter) -> set:
    """``(fov, hours)`` of every field the kept input images of *well* show; empty when they cannot be listed."""
    container = in_containers(src).get(well)
    if container is None:
        return set()
    try:
        if container.is_file():
            with zipfile.ZipFile(container) as archive:
                names = archive.namelist()
        else:
            names = [p.name for p in container.iterdir()]
    except (OSError, zipfile.BadZipFile):
        return set()
    fields = set()
    for name in names:
        if not is_run_input_member(name) or not member_matches(name, schema=schema, channels=channels, filt=filt):
            continue
        parsed, _channel = discover_parsed_member(name, schema, channels)
        if len(parsed.stem.split(schema.sep)) == len(schema.fields):
            fields.add((parsed.fov, parse_hours(parsed.fields.get("timepoint", ""))))
    return fields


def read_in_place_marker(root: Path | str) -> dict | None:
    """The interrupted in-place edit recorded at *root*, or ``None``. An unreadable marker is an empty dict:
    something was interrupted there, and what it was cannot be said."""
    path = Path(root) / IN_PLACE_MARKER
    if not path.is_file():
        return None
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return loaded if isinstance(loaded, dict) else {}


def this_process() -> dict:
    """What an in-place edit's marker says of the process at it, for another one to see that it is still going."""
    return {"pid": os.getpid(), "started": process_started(os.getpid()), "host": socket.gethostname()}


def _edited_by_another(marker: dict) -> int | None:
    """The process of this computer that is at the edit *marker* records now, or ``None``: it ended, it is this one, or the
    marker names none that can be asked (another computer's, or one written without it)."""
    process = marker.get("process")
    if not isinstance(process, dict) or process.get("host") != socket.gethostname():
        return None
    pid, started = process.get("pid"), process.get("started")
    return pid if isinstance(pid, int) and pid != os.getpid() and still_running(pid, started) else None


def _check_archives(src: DatasetPaths, wells: tuple[str, ...], filt: SubsetFilter, schema: PipelineSchema,
                    channels: tuple[str, ...], *, in_place: bool, resume: bool = False) -> None:
    """Refuse archives of *wells* that the filter cannot be carried out on whole: see :mod:`datasets.subset.archive_checks`."""
    def keeps(name: str) -> bool:
        return member_matches(name, schema=schema, channels=channels, filt=filt)

    inputs = in_containers(src)
    results = {} if is_raw_dataset(src.root) else out_zips(src)
    archives = [(well, held[well]) for held in (inputs, results) for well in wells if well in held and held[well].is_file()]
    try:
        refuse_ambiguous_archives(archives, keeps, in_place=in_place, cuts_planes=filt.cuts_planes)
        if filt.cuts_planes and not resume:     # what an interrupted edit has already cut holds what it is to hold
            refuse_empty_stacks(archives, keeps, filt.plane_indices, in_place=in_place)
    except ArchiveProblem as exc:
        raise SubsetError(str(exc)) from exc


def describe_in_place_marker(marker: dict) -> str:
    """What an interrupted in-place edit keeps, as the page and the refusals say it."""
    parts = []
    for key, word in (("wells", "wells"), ("timepoints", "timepoints"), ("fovs", "FOVs"),
                      ("channels", "channels")):
        value = (marker.get("filter") or {}).get(key)
        if value is not None:
            parts.append(f"{word} {', '.join(map(str, value))}")
    planes = (marker.get("filter") or {}).get("plane_indices")
    if isinstance(planes, list) and all(type(i) is int for i in planes):
        parts.append("Z-planes " + plane_list((plane_number(i) for i in planes), words=False))
    return "; ".join(parts) or "everything"


def _kept_values(available: list[str], keep) -> list[str]:
    return [value for value in available if keep(value)]


def _build_raw_plan(src_root: Path, dest_root: Path | str, filt: SubsetFilter, *, schema: str,
                    separator: str, in_place: bool) -> SubsetPlan:
    """:func:`build_subset_plan` for a source holding only ``in/`` (see :mod:`datasets.subset.raw_compute`).

    The values each axis keeps are checked against what the archives hold before anything is written, so a
    filter that would keep no timepoint (or FOV, or channel) is refused here rather than emptying every well.
    In place, a filter that keeps everything is refused too: it would rewrite nothing and say it had.
    """
    src = raw_paths(src_root)
    unfinished = refusal_as_source(src.root, but_not=IN_PLACE_MARKER)
    if unfinished:
        raise SubsetError(f"The source dataset ({src.root}) can't be used. {unfinished}")
    refuse_unfinished_append(src.in_dir, label="The source dataset", error_cls=SubsetError)
    _refuse_well_collisions(src, "The source dataset")
    marker = read_in_place_marker(src.root)
    resume = False
    if marker is not None:
        if not in_place:
            raise SubsetError(
                f"The source dataset ({src.root}) holds an interrupted in-place edit "
                f"({describe_in_place_marker(marker)}), so some of its archives are already cut and others are not. "
                "Run the same in-place edit again to finish it before copying from it.")
        if marker.get("filter") != filt.as_json():
            raise SubsetError(
                f"This dataset holds an interrupted in-place edit that kept {describe_in_place_marker(marker)}. Run "
                "that same edit again to finish it first; until then its archives are partly cut.")
        busy = _edited_by_another(marker)
        if busy is not None:
            raise SubsetError(f"All-Well is editing this dataset in place now, in another process ({busy}). Wait until that has "
                              "ended.")
        schema, separator, resume = str(marker.get("schema") or ""), str(marker.get("separator") or ""), True
    try:
        source = resolve_raw_source(src, typed_schema=schema, typed_sep=separator,
                                    record_override={} if resume else None)
        require_axes(source, filt.axes)
    except RawSchemaError as exc:
        raise SubsetError(str(exc)) from exc

    info = source.info
    for axis, available, keep in (
        ("timepoint", info["available_timepoints"], lambda t: timepoint_kept(t, filt)),
        ("FOV", info["available_fovs"], lambda f: filt.fov_tokens is None or normalize_fov(f) in filt.fov_tokens),
        ("channel", info["available_channels"],
         lambda c: filt.channel_tokens is None or c.lower() in filt.channel_tokens),
    ):
        if available and not _kept_values(available, keep):
            raise SubsetError(f"No {axis} the archives hold matches the requested filter.")

    if filt.cuts_planes and not resume:
        # Not on a resume: an interrupted edit has already cut some archives, so what the source holds is no
        # longer what it was asked about, and the cut it finishes was checked when it began.
        try:
            refuse_unheld_planes(info, filt.plane_indices)
        except RawSchemaError as exc:
            raise SubsetError(str(exc)) from exc

    all_wells = set(in_containers(src))
    wells_kept = tuple(sorted(all_wells if filt.wells is None else (all_wells & filt.wells)))
    if not wells_kept:
        raise SubsetError("No wells match the requested filter.")

    if in_place:
        folders = sorted(w for w, c in in_containers(src).items() if not c.is_file())
        if folders:
            raise SubsetError(
                "Editing in place rewrites each well's zip archive, and this dataset keeps "
                f"{len(folders)} well(s) as folders ({', '.join(folders[:3])}). Subset it into a new folder "
                "instead.")
        if not resume and len(wells_kept) == len(all_wells) and not filt.axes and not filt.cuts_planes:
            raise SubsetError("Nothing to remove: every well is chosen. Untick what the edit should delete.")
        dest, dest_is_restart = src, False
    else:
        dest, dest_is_restart = _check_destination(src, dest_root)

    layout = load_schema(info) if source.fields else PipelineSchema()
    channels = tuple(info.get("fluor_tokens") or ())
    _check_archives(src, wells_kept, filt, layout, channels, in_place=in_place, resume=resume)
    return SubsetPlan(
        src=src, dest=dest, schema=layout, channels=channels, filt=filt, wells_kept=wells_kept, merged_info={},
        dest_is_restart=dest_is_restart, raw_source=source, in_place=in_place, in_place_resume=resume,
    )


def missing_from_source(
    *,
    wells: list[str] | None,
    timepoints: list[str] | None,
    fovs: list[str] | None,
    source_wells: list[str],
    source_timepoints: list[str],
    source_fovs: list[str],
    channels: list[str] | None = None,
    source_channels: list[str] = (),
    plane_indices: list[int] | None = None,
    source_plane_indices: Collection[int] | None = None,
) -> list[str]:
    """What a queued Subset names that its source does not hold, as phrases.

    A Subset set up against a queued job's output picked its wells,
    timepoints and FOVs from what that job was *expected* to write. When the
    real output turns out not to hold one of them, the filter would quietly
    keep less than was asked for — :func:`build_subset_plan` intersects the
    wells, and the page has no checkbox to tick for a timepoint that is not
    there — and the result would look like a complete subset. The queue
    refuses the job instead, naming what is missing.

    ``None`` for a choice means "all", which nothing can be missing from. A
    dimension the source does not list (an empty *source_…*) cannot be
    judged and is skipped; the run reports on it as it always has.

    Z-planes are the exception to that last rule: *plane_indices* are original 0-based indices and *source_plane_indices*
    the ones the source holds (``None`` for a source that cannot be judged, such as an analysed one, which the
    caller refuses with :func:`analysed_plane_refusal`). A source holding none at all is named too, because a job
    that cuts planes from a source with no stacks would otherwise run as a copy that cuts nothing.
    """
    out: list[str] = []

    def check(word: str, wanted, have, norm) -> None:
        if not wanted or not have:
            return
        have_set = {norm(str(h)) for h in have}
        gone = [str(w) for w in wanted if norm(str(w)) not in have_set]
        if gone:
            out.append(f"{word} {', '.join(gone)}")

    check("wells", wells, source_wells,
          lambda w: canonical_well_label(w) or w.strip().upper())
    check("timepoints", timepoints, source_timepoints, lambda t: t.strip())
    check("FOVs", fovs, source_fovs, lambda f: normalize_fov(f.strip()))
    check("channels", channels, source_channels, lambda c: c.strip().lower())
    if plane_indices and source_plane_indices is not None:
        held = set(source_plane_indices)
        gone = sorted(set(plane_indices) - held)
        if gone:
            numbers = plane_list((plane_number(i) for i in gone), words=False)
            has = plane_words(held) if held else "no Z-planes listed"
            out.append(f"Z-planes {numbers} (the source has {has})")
    return out


# ── member/row filter predicates ─────────────────────────────────────────────
def member_matches(
    name: str, *, schema: PipelineSchema, channels: tuple[str, ...], filt: SubsetFilter,
) -> bool:
    """Whether a zip member's schema-parsed fields satisfy *filt*.

    Resolves the member through :func:`~datasets.core.member_names.discover_parsed_member`
    rather than a bare ``parse_image_filename`` — a channel-scoped role suffix
    (``_tophat_gfp``, ``_smfish_nir``) doesn't resolve without trying each
    known channel token as the role-suffix discriminator, and without that a
    filtered-out timepoint's role-suffixed image falls through the
    unparseable-member fallback below and leaks into the destination.

    A member the schema can't parse at all (a non-conformant name — the same
    gate ``rewrite_member_field`` applies) is **kept** rather than dropped:
    since nothing here rewrites anything, an unparseable member is exactly the
    kind of "not this dataset's business" file Concatenate also passes
    through untouched, not a reason to lose data silently.
    """
    if filt.fovs is None and filt.timepoint_hours is None and filt.channel_tokens is None:
        return True
    parsed, _discovered_channel = discover_parsed_member(name, schema, channels)
    parts = parsed.stem.split(schema.sep)
    if len(parts) != len(schema.fields):
        return True
    if filt.fovs is not None and parsed.fov not in filt.fov_tokens:
        return False
    if (filt.channel_tokens is not None
            and str(parsed.fields.get("channel", "")).strip().lower() not in filt.channel_tokens):
        return False
    return timepoint_kept(parsed.fields.get("timepoint", ""), filt)


def timepoint_kept(token: str, filt: SubsetFilter) -> bool:
    """Whether the timepoint *token* (as a member name spells it) survives *filt*'s timepoint axis — the one
    test the images and the nanowell tables are both cut by, so a kept table never names a timepoint whose
    images were left behind."""
    if filt.timepoint_hours is None:
        return True
    # The exact token first: a raw dataset's picker offers the tokens its member names spell, and one that does
    # not read as hours (``t01``) is still the timepoint the user ticked.
    if filt.timepoint_labels is not None and (token or "").strip() in filt.timepoint_labels:
        return True
    hours = parse_hours(token or "")
    return hours is not None and any(tp_close(hours, h) for h in filt.timepoint_hours)


#: What :func:`row_verdict` decided about one measurement row. ``UNJUDGEABLE``
#: is the state the row filter used to collapse into "no match": a row the
#: filter could not test at all is not a row the filter rejected, and the
#: difference is the whole of what ``apply._verify`` needs to name the real
#: cause instead of blaming the filter.
ROW_KEEP = "keep"
ROW_DROP = "drop"
ROW_UNJUDGEABLE = "unjudgeable"


def row_hours(
    row: dict, *, schema: PipelineSchema | None = None, channels: tuple[str, ...] = (),
) -> float | None:
    """A measurement row's timepoint in hours, or ``None`` if the row carries
    none this dataset's schema can resolve.

    :func:`member_matches` reads the *filename's* timepoint token; this used to
    read only the ``timepoint_hours`` **column**, and the two therefore answered
    the same question from different places. A legacy CSV — one written before
    the numeric column existed, or by a run whose parser left it blank — carries
    nothing there, so every row failed the timepoint test while every image
    passed it: the images copied, the measurements did not, and the
    verification error blamed the user's filter for a column the pipeline never
    filled.

    So the sources are tried in the order of how directly each states the
    answer: the numeric column, then the ``timepoint`` label column through
    :func:`~util.timepoint.parse_hours` (the same parse the member side does),
    then the ``filename`` column's own timepoint token — which is literally the
    value :func:`member_matches` reads, so the last fallback makes the two
    predicates read the identical token rather than merely a comparable one.
    """
    try:
        return float(row.get(TIMEPOINT_HOURS_COLUMN, ""))
    except (TypeError, ValueError):
        pass
    hours = parse_hours(str(row.get(TIMEPOINT_COLUMN, "") or ""))
    if hours is not None:
        return hours
    name = str(row.get(FILENAME_COLUMN, "") or "")
    if not name or schema is None:
        return None
    parsed, _discovered_channel = discover_parsed_member(name, schema, channels)
    parts = parsed.stem.split(schema.sep)
    if len(parts) != len(schema.fields):
        return None
    return parse_hours(parsed.fields.get("timepoint", ""))


def row_verdict(
    row: dict, filt: SubsetFilter, *,
    schema: PipelineSchema | None = None, channels: tuple[str, ...] = (),
) -> str:
    """Whether *row* survives *filt* — :data:`ROW_KEEP`, :data:`ROW_DROP`, or
    :data:`ROW_UNJUDGEABLE` when the row states no timepoint at all.

    The FOV axis has no unjudgeable state on purpose. A blank ``fov`` column
    normalizes to ``"1"`` app-wide (:func:`~domain.image_identity.normalize_fov`,
    and ``CellKey`` in the override reader) — on a single-FOV dataset that is
    the FOV, not a missing value — so reading it as undefined here would invent
    a second meaning for a blank the rest of the app has already settled.
    """
    if filt.fovs is not None and normalize_fov(row.get("fov", "")) not in filt.fov_tokens:
        return ROW_DROP
    if filt.timepoint_hours is not None:
        hours = row_hours(row, schema=schema, channels=channels)
        if hours is None:
            return ROW_UNJUDGEABLE
        if not any(tp_close(hours, h) for h in filt.timepoint_hours):
            return ROW_DROP
    return ROW_KEEP


def row_matches(
    row: dict, filt: SubsetFilter, *,
    schema: PipelineSchema | None = None, channels: tuple[str, ...] = (),
) -> bool:
    """Whether *row* survives *filt*. An unjudgeable row is not a match — it is
    dropped, exactly as before. A caller that has to tell "the filter rejected
    it" from "the filter could never test it" (``apply._verify``, which must not
    blame the filter for a CSV that states no timepoint) reads
    :func:`row_verdict` instead."""
    return row_verdict(row, filt, schema=schema, channels=channels) == ROW_KEEP


__all__ = [
    "IN_PLACE_MARKER",
    "IN_PROGRESS_MARKER",
    "SubsetError",
    "SubsetFilter",
    "SubsetPlan",
    "analysed_plane_refusal",
    "build_subset_plan",
    "describe_in_place_marker",
    "destination_has_marker",
    "destination_has_unrecognized_content",
    "destination_is_failed_run",
    "in_containers",
    "member_matches",
    "out_csvs",
    "out_zips",
    "read_in_place_marker",
    "this_process",
    "read_info",
    "resolve_dataset",
    "ROW_DROP",
    "ROW_KEEP",
    "ROW_UNJUDGEABLE",
    "row_hours",
    "row_matches",
    "row_verdict",
    "timepoint_kept",
]
