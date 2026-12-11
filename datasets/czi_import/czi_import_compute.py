"""Qt-free planning + validation for the CZI converter.

Reads a CZI's layout (via :mod:`pipeline.czi_read`) and resolves the user's
settings into a :class:`ConversionPlan` — the same mapping arithmetic the
explode performs, surfaced ahead of the run so the page can show a live readout
and refuse an inconsistent request before a single archive is written.

The one thing this page decides that the OME-TIFF page does not is **where the
well labels come from**. A CZI plate scan normally names each scene after the
well it was taken from, so the default is to read the mapping out of the file;
the grid is the fallback for a file that does not name its scenes. Which of the
two produced the answer is carried on the plan rather than inferred from the
settings, because the counts in the readout are identical either way and only
one of them is a mapping the user is entitled to trust without checking.

No Qt and no file writing beyond the resume marker, so all of it is unit-
testable without an event loop and the page/worker layer stays a thin shell on
top (CLAUDE.md §3/§5).
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from pathlib import Path

from datasets.core import convert_marker as marker
from datasets.core.convert_marker import ResumeState  # noqa: F401 (re-export)
from pipeline.czi_explode import WELL_SOURCES, plan_planes, resolve_well_map
from pipeline.czi_read import CziReadError
from pipeline.explode_common import (
    resolve_z_import,
    plan_z_phrase,
    timepoint_plan,
    uneven_fields_note,
    wells_to_convert,
)
from pipeline.czi_set import (
    CziSet,
    PlatePeek,
    discover_czi_files,
    peek_wells,
    read_czi_set_safely,
    read_timepoint_tokens,
    siblings_of,
)
from util.channel_roles import (  # noqa: F401 (re-export for the view)
    CHANNEL_ROLES,
    channel_tokens_from_roles,
    default_channel_roles,
)

_CZI_SUFFIXES = (".czi",)

#: Written into the destination while a conversion is running and removed when
#: it finishes. Its own name, not the OME converter's: a folder holding the
#: other converter's leftovers is not this one's run to finish.
IN_PROGRESS_MARKER = ".aw_czi_in_progress"

#: The settings that decide which image lands under which filename. Two runs
#: agreeing on every one of these produce the same dataset, so the second may
#: finish the first; two that differ on any of them produce *identically named*
#: files from different images, which is the one thing a resume must never
#: stitch together. ``workers`` is deliberately absent — it changes how fast the
#: conversion goes and nothing about what it writes.
_MAPPING_FIELDS = ("well_source", "use_folder", "grid_rows", "grid_cols",
                   "origin", "direction", "serpentine", "fovs_per_well",
                   "experiment", "timepoint_stride",
                   "timepoint_subset", "z_import", "z_plane_stride", "z_plane_indices")


class CziImportError(Exception):
    """A user-facing reason the CZI can't be converted with these settings.

    A refusal of the timepoint selection carries the source's own tokens, so the page can list them and mark a
    ticked one the source lacks: no plan is made for that selection, which is where the page reads them otherwise."""

    def __init__(self, message: str, *, source_timepoint_tokens=()) -> None:
        super().__init__(message)
        self.source_timepoint_tokens = tuple(source_timepoint_tokens)


@dataclass(frozen=True)
class ConversionParams:
    """The user's conversion settings from the CZI converter page."""

    #: ``"file"`` reads the well of each scene from the CZI's own metadata;
    #: ``"grid"`` ignores those names and lays the acquisition order over a
    #: rectangular block of the plate, as the OME-TIFF converter does.
    well_source: str = "file"
    grid_rows: int = 0
    grid_cols: int = 0
    origin: str = "A01"
    direction: str = "row"
    # False rasters the grid: every line swept the same way, the stage flying
    # back between them. A raster read as a snake mislabels every second line
    # backwards, with the well count still correct — so it is an input, not an
    # assumption.
    serpentine: bool = True
    fovs_per_well: int | None = None      # None = take it from the file
    #: Convert every N-th timepoint instead of all of them, counting from the
    #: first. 1 — the default — converts the whole timelapse. Part of the
    #: mapping signature above and not merely a speed setting: a well left
    #: alone by a resume because a previous run at stride 1 already filled it
    #: would hold every timepoint while the wells beside it held a third of
    #: them, and ``well_is_complete`` tests a *subset*, so nothing downstream
    #: would notice the plate had gone ragged.
    timepoint_stride: int = 1
    #: Convert only these timepoints, named by the source's own tokens as the
    #: page lists them (``t0``, ``24h``); empty converts every one. The stride
    #: above then thins *the selection*, counting from its first member.
    #:
    #: **Part of the resume signature, unlike the well subset.** A well's
    #: archive holds one image per kept timepoint, so two selections write
    #: different archives for the same well — and ``well_is_complete`` tests a
    #: *subset*, so a resume onto a well filled under a wider selection would
    #: leave it holding more timepoints than the wells converted beside it.
    #: Written into the marker only when set (``convert_marker``), so a folder
    #: converted before the field existed still matches a run that leaves it
    #: empty.
    timepoint_subset: tuple[str, ...] = ()
    #: What to do with a Z stack: ``"kept"`` writes every plane of each image as one
    #: multi-page member, ``"max_projection"`` writes one projected plane, ``None`` means
    #: the source has one plane or nobody was asked (the form sets it only when the scan
    #: found more than one plane). Part of the resume signature, because the two choices
    #: write different archives under the same filenames; left out of the marker at
    #: ``None`` and ``"max_projection"``, which is what every marker written before stacks
    #: could be kept means (``convert_marker.OMITTED_AT``).
    z_import: str | None = None
    #: Keep every N-th Z-plane of each stack, counting from the first plane kept (``pipeline.explode_common.plane_plan``);
    #: 1 keeps every plane. In the resume signature, left out of the marker at 1 (``convert_marker.OMITTED_AT``),
    #: which is what every earlier marker meant.
    z_plane_stride: int = 1
    #: Keep only these Z-planes, by 0-based index in the source's own order; empty keeps every plane. The stride
    #: then thins *the selection*. In the resume signature, left out at ``()``.
    z_plane_indices: tuple[int, ...] = ()
    experiment: str = ""                  # blank = derive from the filename
    #: Convert only these wells, leaving the rest of the plate alone; empty
    #: converts all of them. Canonical labels (``A01``), matched case- and
    #: padding-insensitively against the mapping the other settings resolve.
    #:
    #: **Deliberately not part of the resume signature below.** A well's
    #: archive holds exactly the same images whether or not the wells beside
    #: it were converted in the same run, so the selection changes nothing
    #: about which image lands under which filename — the one question that
    #: signature answers. Keying on it would refuse the workflow a subset
    #: exists for: convert six wells today, the rest next week, one dataset.
    well_subset: tuple[str, ...] = ()
    workers: int = 0                      # 0 = auto (per-well thread pool)
    #: Convert every ``.czi`` beside the selected one as a single plate. This
    #: is ZEN's *Split Scenes* export: one file per well, with nothing inside
    #: any of them saying it is part of a plate. Off for a lone file, so
    #: picking one file and converting its neighbours is never a surprise; the
    #: page turns it on when the folder really does look like one plate, and
    #: says so where the user can see it. Irrelevant when the selected path is
    #: itself a folder, which *is* the set.
    use_folder: bool = False


@dataclass
class ConversionPlan:
    """The resolved shape of a conversion, for the readout and a sanity gate."""

    n_scenes: int
    #: Timepoints a run would *write* — after the stride, not before it.
    n_timepoints: int
    fovs_per_well: int
    #: Timepoints the source holds. Equal to ``n_timepoints`` unless a stride
    #: is dropping some, and kept apart from it so the readout can say which
    #: of the two a number is.
    n_source_timepoints: int = 0
    #: The kept timepoints' own tokens, in order — never renumbered. Elapsed
    #: hours (``0h``, ``4h``, …) when the CZI's acquisition stamps supported
    #: them, positional (``t0``, ``t1``, …) otherwise.
    timepoint_tokens: list[str] = field(default_factory=list)
    #: Every timepoint the source holds, by its own token, whether or not this
    #: run keeps it — what the page's timepoint picker lists.
    source_timepoint_tokens: list[str] = field(default_factory=list)
    #: Why those tokens are positional, where something readable was expected.
    #: Surfaced so a plate that lost its elapsed times says so before the run
    #: rather than only in the log afterwards.
    timepoint_note: str = ""
    #: What the source is short of the rectangle its axes imply, or ``""``.
    #: Surfaced beside the timepoint note and for the same reason: a plate
    #: that will come out short says so **before** the run, while the source
    #: can still be re-exported, rather than at the end of one.
    shortfall_note: str = ""
    #: How many ``.czi`` files this conversion reads. More than one is a
    #: split-scene export, and the readout says so — the same well count from
    #: one file and from ninety-six is two very different things to check.
    n_files: int = 1
    well_labels: list[str] = field(default_factory=list)
    channels: list[str] = field(default_factory=list)
    #: The wells this run will actually write, when a subset was chosen; empty
    #: means the whole mapping. Kept beside ``well_labels`` rather than
    #: replacing it, because the readout has to state both: which wells the
    #: *source* holds, and which of them this run covers.
    selected_wells: list[str] = field(default_factory=list)
    #: True when ``well_labels`` came from the file's own scene names.
    from_file: bool = False
    #: Fields per well, one entry per ``well_labels`` entry. A CZI plate names
    #: one scene per imaged position, so a well's fields are however many
    #: scenes name it and an acquisition need not visit every well the same
    #: number of times. ``fovs_per_well`` is the largest of these; this is what
    #: lets the readout say so rather than describe the plate by its biggest
    #: well and leave it there.
    field_counts: list[int] = field(default_factory=list)
    #: Planes in the deepest (and shallowest) file's stacks, and the Z choice (resolved) the run will make with them: what the
    #: readout's cost sentence is made from. ``z_planes`` of 0 or 1 says nothing.
    z_planes: int = 0
    z_planes_shallowest: int = 0
    z_import: str | None = None
    #: The Z-plane cut the run makes (tracker I10b): the original indices kept (``None``: every plane), the
    #: stride and the number of planes picked that chose them, and the source's own spacing between adjacent
    #: planes (``None`` when it states none). The readout states them so a run that keeps part of a stack never
    #: reads like one that keeps all of it.
    z_kept: "list[int] | None" = None
    z_plane_stride: int = 1
    z_picked: int = 0
    z_acquired_step_um: float | None = None
    #: Channels that hold one plane in a source whose other channels are stacks (a brightfield beside a
    #: fluorescence stack). A cut leaves them whole, so the readout says so: the run log said it alone, and a
    #: plate whose brightfield was never thinned is not one the user can tell from the readout.
    z_flat_channels: list[str] = field(default_factory=list)

    @property
    def n_wells(self) -> int:
        return len(self.well_labels)

    @property
    def uneven_note(self) -> str:
        """The wells imaged at fewer positions than the plate's nominal, or ``""``."""
        return uneven_fields_note(self.well_labels, self.field_counts,
                                  self.fovs_per_well)

    def summary(self) -> str:
        """A one-line description of what a run would produce.

        Names the wells at both ends of the mapping, not only how many there
        are: a count alone reads the same whether the mapping starts where the
        user meant it to or one well earlier, which is exactly the mistake a
        grid can make. And it says which source produced it, because that is
        the difference between a mapping to check and a mapping to trust.
        """
        channels = ", ".join(self.channels) if self.channels else "?"
        span = ""
        if self.well_labels:
            first, last = self.well_labels[0], self.well_labels[-1]
            span = f" {first}" if first == last else f" {first}→{last}"
        source = ("named by the file" if self.from_file else "from the plate grid")
        held = f" across {self.n_files} file(s)" if self.n_files > 1 else ""
        # Counted over the wells this run writes. Denominating by the whole
        # mapping described a subset conversion as the plate it was taken from,
        # on the surface the user reads before pressing Convert.
        n_writing = len(self.selected_wells) or self.n_wells
        writing = set(self.selected_wells) if self.selected_wells else None
        # Counted from each well's own field count, so an uneven plate's total
        # is the number of images the run writes rather than the number a
        # rectangular plate of the same size would have written.
        fields = sum(count for well, count
                     in zip(self.well_labels, self.field_counts)
                     if writing is None or well in writing)
        images = fields * self.n_timepoints * max(1, len(self.channels))
        wells_phrase = (f"{self.n_wells} well(s){span}" if not self.selected_wells
                        else f"{n_writing} of {self.n_wells} well(s){span}, "
                             f"selected")
        uneven = self.uneven_note
        fov_phrase = (f"{self.fovs_per_well} FOV(s)" if not uneven
                      else f"up to {self.fovs_per_well} FOV(s)")
        tail = f" {uneven}" if uneven else ""
        z_phrase = plan_z_phrase(self, shallowest=self.z_planes_shallowest)
        z_tail = f" {z_phrase}" if z_phrase else ""
        if z_phrase and self.z_flat_channels:
            names = ", ".join(self.z_flat_channels)
            one = len(self.z_flat_channels) == 1
            z_tail += (f"; {names} {'has' if one else 'have'} one plane and "
                       f"{'is' if one else 'are'} kept whole")
        return (
            f"{wells_phrase} ({source}){held} × "
            f"{fov_phrase} × {self.timepoint_phrase} × "
            f"{len(self.channels)} channel(s) ({channels}) — {images} image(s)."
            f"{tail}{z_tail}"
        )

    @property
    def timepoint_phrase(self) -> str:
        """``"12 timepoint(s)"``, or ``"4 of 12 timepoint(s) (t0, t3, t6, t9)"``.

        A stride makes the plain count a half-truth: the run writes a complete
        dataset that silently holds a third of the acquisition, and the number
        it would otherwise print is indistinguishable from a plate that only
        ever had four timepoints. So when some are being dropped the readout
        names both counts and the tokens it kept (CLAUDE.md §7).
        """
        if (not self.n_source_timepoints
                or self.n_timepoints >= self.n_source_timepoints):
            return f"{self.n_timepoints} timepoint(s)"
        shown = ", ".join(self.timepoint_tokens[:4])
        if len(self.timepoint_tokens) > 4:
            shown += f", … {self.timepoint_tokens[-1]}"
        return (f"{self.n_timepoints} of {self.n_source_timepoints} "
                f"timepoint(s) ({shown})")

    @property
    def timepoint_warning(self) -> str:
        """The sentence the page shows about how the timepoints were named.

        Said *before* the run rather than only in the log afterwards. A plate
        whose timepoints lost their hours is a dataset with no time axis in
        Review, and the moment to find that out is while the source can still
        be re-exported; an unevenly-spaced one is fine but worth knowing about
        before the filenames are read as a regular series.
        """
        return self.timepoint_note

    @property
    def shortfall_warning(self) -> str:
        """The sentence the page shows about images the source does not hold.

        Separate from :attr:`timepoint_warning` because they are different
        news and a reader should be able to tell which they are reading: one
        is about what the timepoints will be *called*, the other about images
        that will not be there at all.
        """
        return self.shortfall_note


def parse_count(text: object) -> tuple[int | None, bool]:
    """``(value, ok)`` for a small positive integer typed into a field.

    Blank is ``(None, True)`` — a field left empty means "take it from the
    file", which is a valid answer and not an error. Anything else that is not
    a positive whole number is ``(None, False)``, so a caller can tell "not set"
    from "set to nonsense" rather than treating both as a default.
    """
    raw = str(text or "").strip()
    if not raw:
        return None, True
    try:
        value = int(raw)
    except ValueError:
        return None, False
    return (value, True) if value > 0 else (None, False)


@dataclass(frozen=True)
class RawFields:
    """The page's fields exactly as typed, before any of them is trusted.

    Kept as strings so the readout can distinguish "not filled in yet" from
    "filled in wrongly" — the same split ``datasets.ome_import`` makes, and for
    the same reason: a page that treats an empty field as a zero tells the user
    their grid is invalid before they have finished typing it.
    """

    well_source: str = "file"
    use_folder: bool = False
    rows: str = ""
    cols: str = ""
    fovs: str = ""
    origin: str = ""
    workers: str = ""
    timepoint_stride: str = ""
    #: Source tokens ticked in the page's timepoint picker; empty converts every
    #: timepoint. Validated against the source by ``plan_conversion``, which
    #: is where the source's real tokens are known.
    timepoint_subset: tuple[str, ...] = ()
    #: False when the picker has every timepoint unticked — refused here rather
    #: than read as "all", which an empty subset otherwise means.
    timepoints_ticked: bool = True
    direction: str = "row"
    serpentine: bool = True
    experiment: str = ""
    #: Wells the user picked on the plate; empty converts all of them. Kept as
    #: given rather than validated here — a well the source does not hold is
    #: refused by `explode_common.wells_to_convert` with a message naming it,
    #: which is where the plate's real labels are known.
    well_subset: tuple[str, ...] = ()
    #: The Z choice the form made: ``"kept"`` or ``"max_projection"``, or ``None`` when the source holds one plane
    #: (the form is not offered the choice) — what keeps a two-dimensional source's run marker free of a key no
    #: earlier marker had.
    z_import: str | None = None
    #: The Z-plane stride as typed (blank keeps every plane), the planes ticked in the page's Z picker (empty keeps
    #: every one) and whether any is ticked. Checked only when the source holds a stack (``z_import`` is not
    #: ``None``): a source of one plane offers none of them.
    z_plane_stride: str = ""
    z_plane_indices: tuple[int, ...] = ()
    z_planes_ticked: bool = True

    def problems(self) -> list[str]:
        """Everything wrong with the fields as they stand, in reading order."""
        out: list[str] = []
        if self.well_source not in WELL_SOURCES:
            out.append(f"Unknown well source {self.well_source!r}.")
        if self.well_source == "grid":
            rows, rows_ok = parse_count(self.rows)
            cols, cols_ok = parse_count(self.cols)
            if not rows_ok or not cols_ok:
                out.append("Grid rows and columns must be positive whole numbers.")
            elif rows is None or cols is None:
                out.append("Enter the imaged well-grid rows and columns.")
        if not parse_count(self.fovs)[1]:
            out.append("FOVs per well must be a positive whole number, or blank "
                       "to take it from the file.")
        if not parse_count(self.workers)[1]:
            out.append("Worker threads must be a positive whole number, or "
                       "blank for automatic.")
        if not parse_count(self.timepoint_stride)[1]:
            out.append("Keep every nth timepoint must be a positive whole "
                       "number, or blank to convert every timepoint.")
        if not self.timepoints_ticked:
            out.append("Tick at least one timepoint to convert.")
        if self.z_import is not None:
            if not parse_count(self.z_plane_stride)[1]:
                out.append("Keep every nth Z-plane must be a positive whole number, or blank to keep every plane.")
            if not self.z_planes_ticked:
                out.append("Tick at least one Z-plane to convert.")
        return out

    def to_params(self) -> ConversionParams:
        """These fields as a :class:`ConversionParams`, defaults filled in."""
        rows, _ = parse_count(self.rows)
        cols, _ = parse_count(self.cols)
        fovs, _ = parse_count(self.fovs)
        workers, _ = parse_count(self.workers)
        stride, _ = parse_count(self.timepoint_stride)
        plane_stride, _ = parse_count(self.z_plane_stride)
        return ConversionParams(
            well_source=self.well_source,
            use_folder=self.use_folder,
            grid_rows=rows or 0,
            grid_cols=cols or 0,
            origin=(self.origin or "A01").strip() or "A01",
            direction=self.direction,
            serpentine=self.serpentine,
            fovs_per_well=fovs,
            experiment=self.experiment.strip(),
            well_subset=tuple(self.well_subset),
            timepoint_subset=tuple(self.timepoint_subset),
            timepoint_stride=stride or 1,
            z_import=self.z_import,
            z_plane_stride=plane_stride or 1,
            z_plane_indices=tuple(self.z_plane_indices),
            workers=workers or 0,
        )


def strip_czi_suffix(name: str) -> str:
    """``"Plate7.czi"`` → ``"Plate7"``, in any case; any other extension is dropped too (``"Plate7.tif"`` →
    ``"Plate7"``), because :func:`default_dest` names the destination with this and an unchanged name would be the
    source file itself. A name with no extension is returned unchanged."""
    lowered = (name or "").lower()
    for suffix in _CZI_SUFFIXES:
        if lowered.endswith(suffix):
            return name[: -len(suffix)]
    return Path(name).stem or name


def default_dest(src: Path | str, params: ConversionParams | None = None) -> Path:
    """The folder a conversion of *src* writes into unless the user says otherwise.

    Beside the source and named after it, which is what makes the destination
    field a confirmation rather than a second thing to go and find. A single
    file drops its ``.czi``, which is what keeps it beside rather than on top
    of itself.

    For a **set** the source is the folder, which has no extension to drop —
    so it takes the folder's name plus ``_dataset``. Naming it after whichever
    member sorted first would bury a whole plate under one scene's name, and
    the folder's bare name *is the folder*: this returned the source folder
    itself, which would have written ``in/`` in among the very ``.czi`` files
    the plate was being read from.
    """
    src = Path(src)
    if src.is_dir():
        return src.parent / f"{src.name}_dataset"
    if params is not None and params.use_folder and len(source_files(src, params)) > 1:
        folder = src.parent
        return folder.parent / f"{folder.name}_dataset"
    return src.parent / strip_czi_suffix(src.name)


def source_files(src: Path | str, params: ConversionParams) -> list[Path]:
    """Exactly the ``.czi`` files a run with these settings converts.

    One definition, consulted by the page's readout, by the executor and by the
    resume marker — because a run that converts a different set of files from
    the one the readout described, or resumes against a set the marker never
    saw, is the same defect wearing three hats.
    """
    src = Path(src)
    if src.is_dir():
        # A folder *is* the set; the tick-box only ever widens a lone file.
        return discover_czi_files(src)
    if not src.is_file():
        return []
    return siblings_of(src) if params.use_folder else [src]


def peek_source(src: Path | str, params: ConversionParams,
                report=None) -> PlatePeek:
    """The wells *params*'s files claim, from their headers alone.

    What the page draws its plate from while the full read is still running.
    A few hundred bytes to a few kilobytes per file against the ~1 MB of
    subblock directory a full read walks, and no pixels either way — which on a
    plate held on a network share is the difference between a plate map
    appearing at once and one appearing after every file has been round-tripped.
    Provisional by construction; see :class:`~pipeline.czi_set.PlatePeek`.
    """
    return peek_wells(src, files=source_files(src, params), report=report)


def source_timepoint_tokens(src: Path | str, params: ConversionParams) -> list[str]:
    """The timepoints :func:`read_source` will list, from the one file it takes them from.

    For the page to list them while the rest of a split plate is still being read
    (:func:`pipeline.czi_set.read_timepoint_tokens`). Raises what reading that file raises.
    """
    return read_timepoint_tokens(src, files=source_files(src, params))[0]


def read_source(src: Path | str, params: ConversionParams,
                report=None) -> CziSet:
    """Read the files *params* selects as one plate.

    Never raises for a source that cannot be used — the page calls this on
    every keystroke, and a traceback in a readout helps nobody. An unreadable
    or mismatched set comes back with :attr:`~pipeline.czi_set.CziSet.problem`
    set; :func:`plan_conversion` is what turns that into a
    :class:`CziImportError` at the point a caller is entitled to one.
    """
    try:
        return read_czi_set_safely(src, files=source_files(src, params),
                                   report=report, z_import=params.z_import)
    except (CziReadError, OSError) as exc:      # pragma: no cover — defensive
        return CziSet(problem=str(exc))


def plan_conversion(source: CziSet, params: ConversionParams) -> ConversionPlan:
    """Resolve *params* against *source* into a :class:`ConversionPlan`.

    Raises :class:`CziImportError` when a file is unsound, when two files of a
    set disagree about something the filenames depend on, when the well source
    cannot produce a mapping, or when the grid and the files disagree about how
    many positions there are. Soundness comes first: no grid can make an
    incomplete file convertible, so the readout should say *that* rather than a
    divisibility error derived from it.
    """
    if source.problem:
        raise CziImportError(source.problem)
    try:
        well_map = resolve_well_map(
            source,
            well_source=params.well_source,
            grid_rows=params.grid_rows,
            grid_cols=params.grid_cols,
            origin=params.origin or "A01",
            direction=params.direction,
            serpentine=params.serpentine,
            fovs_per_well=params.fovs_per_well,
        )
    except ValueError as exc:
        raise CziImportError(str(exc)) from exc
    # Resolved here rather than at run time so a well the source does not hold
    # is refused on the page, where the plate showing the real labels is two
    # inches away — not after the run has started.
    try:
        chosen = wells_to_convert(well_map.wells, params.well_subset)
    except ValueError as exc:
        raise CziImportError(str(exc)) from exc
    selected_labels = ([] if not params.well_subset
                       else [well_map.wells[i] for i in chosen])
    try:
        kept = timepoint_plan(source.timepoint_tokens,
                              params.timepoint_stride,
                              params.timepoint_subset)
    except ValueError as exc:
        raise CziImportError(str(exc), source_timepoint_tokens=source.timepoint_tokens) from exc
    # Every file's depth, not the first file's: a split set can join files of different depth when projected.
    depths = [lay.size_z for lay in source.layouts] or [source.layout.size_z]
    z_kept = None
    z_flat: list[str] = []
    if max(depths) > 1:
        try:
            cut = plan_planes(source, params.z_plane_stride, params.z_plane_indices)
        except ValueError as exc:
            raise CziImportError(str(exc)) from exc
        z_kept = None if len(cut) >= max(depths) else cut
        layout = source.layout
        z_flat = [name for index, name in enumerate(layout.channel_names)
                  if layout.z_planes_by_channel.get(index, 1) <= 1]
    # Agreed over the stacked files only: a file of one plane has no spacing to state.
    steps = {lay.z_step_um for lay in (source.layouts or [source.layout]) if lay.size_z > 1}
    acquired = next(iter(steps)) if len(steps) == 1 else None
    return ConversionPlan(
        n_scenes=source.n_scenes,
        field_counts=[len(block) for block in well_map.positions],
        n_timepoints=len(kept),
        n_source_timepoints=source.layout.size_t,
        timepoint_tokens=[token for _index, token in kept],
        source_timepoint_tokens=list(source.timepoint_tokens),
        timepoint_note=source.timepoint_note,
        shortfall_note=source.shortfall_note,
        fovs_per_well=well_map.fovs_per_well,
        n_files=source.n_files,
        well_labels=list(well_map.wells),
        channels=list(source.layout.channel_names),
        selected_wells=selected_labels,
        from_file=well_map.from_file,
        z_planes=max(depths),
        z_planes_shallowest=min(depths),
        z_import=resolve_z_import(params.z_import, max(depths)),
        z_kept=z_kept,
        z_plane_stride=params.z_plane_stride,
        z_picked=len(params.z_plane_indices) if max(depths) > 1 else 0,
        z_acquired_step_um=acquired,
        z_flat_channels=z_flat if z_kept is not None else [],
    )


def plane_listing(source: CziSet) -> tuple[int, tuple[int, ...]]:
    """``(depth, partial)`` for the Z-plane picker: the deepest stack in the set, and the plane indices some
    channel or file lacks.

    A channel of one plane (a brightfield image beside a fluorescence stack) is kept whole whatever is picked, so
    it does not make the deeper planes "not in every channel"; only a channel that is itself a shorter stack does.
    """
    layouts = source.layouts or [source.layout]
    depth = max((lay.size_z for lay in layouts), default=1)
    stacked = []
    for lay in layouts:
        stacked.extend(d for d in (lay.z_planes_by_channel.values() or [lay.size_z]) if d > 1)
    if depth <= 1:
        return 0, ()
    return depth, tuple(range(min(stacked), depth)) if stacked else ()


def resolved_params(params: ConversionParams, source: CziSet) -> ConversionParams:
    """*params* with the Z choice a run on *source* will actually make.

    ``z_import=None`` resolves to ``"kept"`` on a stacked source and stays ``None`` on a
    2-D one (:func:`pipeline.explode_common.resolve_z_import`). A source of one plane has no
    planes to thin, so a stride or pick left over from another source is dropped here rather
    than written into the marker of a conversion it cannot affect. The run, the markers it
    writes and the page's resume hint all go through this one function, so none of them
    can disagree about whether one folder is a continuation of another.
    """
    resolved = replace(params, z_import=resolve_z_import(params.z_import, source.layout.size_z))
    if source.layout.size_z <= 1:
        resolved = replace(resolved, z_plane_stride=1, z_plane_indices=())
    return resolved


# ── Resume marker (shared with the OME converter — datasets.core.convert_marker)

def _signature(src: Path | str, params: ConversionParams) -> dict:
    """The mapping signature, plus the identity of *every* file in the set.

    The shared helper fingerprints one source path, which is the whole story
    for a single-file conversion and only the first line of it for a
    split-scene one: a sibling added, removed or re-exported between two runs
    changes which images land in which wells while the selected file's own
    path, size and mtime are untouched. Resuming across that stitches one
    folder out of two acquisitions, which is exactly what the marker exists to
    refuse.
    """
    values = marker.mapping_signature(src, params, _MAPPING_FIELDS)
    fingerprints = []
    for path in source_files(src, params):
        try:
            stat = path.stat()
            fingerprints.append([path.name, stat.st_size, stat.st_mtime_ns])
        except OSError:
            fingerprints.append([path.name, None, None])
    values["source_set"] = fingerprints
    return values


def write_run_marker(dest: Path | str, src: Path | str,
                     params: ConversionParams) -> None:
    """Record that a conversion is under way in *dest*, and with what settings."""
    marker.write_run_marker(dest, IN_PROGRESS_MARKER, _signature(src, params))


def write_done_marker(dest: Path | str, src: Path | str,
                      params: ConversionParams) -> None:
    """Record the mapping this finished conversion used.

    What lets a later run add the wells this one did not convert: without it a
    top-up is indistinguishable from a stranger's plate pointed at the same
    folder, which the destination check refuses outright.
    """
    marker.write_done_marker(
        dest, marker.mapping_signature(src, params, _MAPPING_FIELDS))


def clear_run_marker(dest: Path | str) -> None:
    """Drop the marker — the run finished, so the folder is a dataset now."""
    marker.clear_run_marker(dest, IN_PROGRESS_MARKER, "czi-import")


def read_run_marker(dest: Path | str) -> dict | None:
    """The settings of the interrupted run in *dest*, or ``None`` if there is none."""
    return marker.read_run_marker(dest, IN_PROGRESS_MARKER)


def converted_wells(dest: Path | str) -> list[str]:
    """The well archives already sitting in ``<dest>/in``."""
    return marker.converted_wells(dest)


def _signature_if_resumable(dest: Path | str, src: Path | str,
                            params: ConversionParams | None, *,
                            include_done: bool = False) -> dict | None:
    """This run's signature, but only when *dest* holds a marker to compare it to.

    Building the signature stats **every file in the set**, which is the right
    cost when there is an interrupted run to match and pure waste when there is
    not. Both callers below run on the page's readout path, which fires on
    every keystroke, and a destination with no marker is the ordinary case —
    so on a 96-file plate held on a network share this was ninety-six round
    trips per character typed. The marker's own existence is one stat.

    *include_done* also accepts the marker a **completed** run leaves, which
    the destination check needs and a resume must not have: a finished dataset
    is something to add the skipped wells to, not an interrupted run to
    continue. Keeping the two apart here rather than at the call sites is what
    stops a completed conversion being reported as resumable.
    """
    if params is None:
        return None
    if marker.read_run_marker(dest, IN_PROGRESS_MARKER) is None and not (
            include_done and marker.read_done_marker(dest) is not None):
        return None
    return _signature(src or dest, params)


def resume_state(dest: Path | str, src: Path | str,
                 params: ConversionParams) -> ResumeState:
    """Read *dest* as a place to continue this conversion in."""
    signature = _signature_if_resumable(dest, src, params)
    if signature is None:
        return ResumeState()
    return marker.resume_state(dest, IN_PROGRESS_MARKER, signature)


def destination_problem(dest: Path | str, src: Path | str = "",
                        params: ConversionParams | None = None) -> str:
    """``""`` if *dest* is usable, else a short reason, for the field's hint."""
    return marker.destination_problem(
        dest, IN_PROGRESS_MARKER,
        _signature_if_resumable(dest, src, params, include_done=True))
