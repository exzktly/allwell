"""Analyze's input folder: is it runnable, and which folders does a run use.

:func:`plan_input_layout` is the one decision, rendered under the input field
and acted on at Run by :func:`resolve_input_output`. The pipeline reads one
``<WELL>.zip`` per well; loose images and per-well folders are refused by name
with the remedy (Datasets → Zip loose folder), using the same check the
pipeline refuses on (``pipeline.input_layout.non_zip_input``).
"""

from __future__ import annotations

import sys
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import NamedTuple
from domain.unfinished_dataset import stopped_in_place, unfinished_note
from util.dir_scan import files_in
from util.image_exts import is_run_input_member
from util.z_words import step_clause
from util.well_token import canonical_well_label, is_well_archive, well_archives
from util.aw_safe import swallowed
from pipeline.zstack_record import handling_phrase
from pipeline.input_layout import (
    PLANNER_MAX_FOLDERS,
    NonZipInput,
    ZIP_LOOSE_FOLDER_REMEDY,
    non_zip_input,
    planes_as_files_in,
    planes_as_files_sentence,
)
from util.schema import DEFAULT_SCHEMA, DEFAULT_SEP, parse_schema


def build_bootstrap_cmd(bootstrap: Path, alias: str) -> list[str]:
    """Build the argv for the remote-provisioning bootstrap subprocess.

    Frozen bundle: re-invoke the launcher with the ``--run-bootstrap`` sentinel,
    which routes argv into ``services/remote_bootstrap.main()`` (mirrors the
    ``--run-zipper`` / ``--run-pipeline`` paths). Passing the ``.py`` path there
    would make ``sys.executable`` (the .app binary) relaunch the GUI instead of
    running the bootstrap — the frozen-only failure this guards. From source,
    invoke the interpreter on the script path as before.
    """
    if getattr(sys, "frozen", False):
        return [sys.executable, "--run-bootstrap", alias]
    return [sys.executable, str(bootstrap), alias]


def _is_well_named(p: Path) -> bool:
    """Match `A1` / `A01` … `H12` against the well-token canonicaliser."""
    from util.well_token import is_valid_well_name
    return is_valid_well_name(p.stem)


def dir_has_entries(folder: Path) -> bool:
    """True iff *folder* holds at least one entry of any kind.

    The weakest useful statement about a directory: it exists and is not empty.
    Used to tell an ``in/`` whose contents this module does not recognise as
    wells (which is still usable input — the pipeline reads it) apart from an
    ``in/`` that is genuinely empty (which is not, and must say so).
    """
    try:
        return any(folder.iterdir())
    except OSError:
        return False


# ── the one layout decision ──────────────────────────────────────────────────
# Analyze asks this question twice: once under the input field, to tell the user
# what pressing Run will do, and once at Run, to actually do it. Those were two
# separate implementations, and they disagreed — the readout accepted any zip in
# ``in/`` while the resolver required a well-named one, so a folder holding
# ``Plate1_A1.zip`` displayed "using as input" and then failed the run with
# "Cannot determine input layout". One planner, two consumers, no drift.

#: The selected path is a packed OME-TIFF, which Analyze cannot read.
PACKED_OME = "packed_ome"
#: The selected path is a Zeiss CZI, which Analyze cannot read either.
PACKED_CZI = "packed_czi"
#: The selected path is a Nikon ND2, which Analyze cannot read either.
PACKED_ND2 = "packed_nd2"
#: The selected path is not a directory at all.
NOT_A_DIR = "not_a_dir"
#: The input folder holds per-well zips and nothing a run would skip.
GROUPED = "grouped"
#: Loose images or per-well folders a zips-only run would not read. Datasets →
#: Zip loose folder converts them; Analyze does not.
NEEDS_ZIPPING = "needs_zipping"
#: The folder holds per-well zips, but at least one holds a Z stack as one file per plane, which the run
#: refuses (``pipeline.input_layout.planes_as_members``). Only decided when the caller passes the filename schema.
PLANES_AS_FILES = "planes_as_files"
#: An ``in/`` that holds something, none of which parses as a well.
UNRECOGNISED = "unrecognised"
#: The folder holds more folders than one plate's input could
#: (``pipeline.input_layout.PLANNER_MAX_FOLDERS``), so the planner stopped
#: walking it: a home folder or a whole volume, chosen or typed by mistake.
TOO_LARGE = "too_large"
#: An ``in/`` that exists and is empty.
EMPTY_IN = "empty_in"
#: The folder is there and is a directory, but listing it failed.
UNREADABLE = "unreadable"
#: Nothing usable anywhere.
NO_INPUT = "no_input"

#: Shown when the user points Analyze at a packed OME-TIFF. Analyze processes
#: folders of per-well images; the Datasets converter is what de-interleaves a
#: packed file into one.
PACKED_OME_MESSAGE = (
    "This is a packed OME-TIFF. Convert it to a dataset folder first in the "
    "Datasets tab → “Convert OME-TIFF”, then open that folder here "
    "to process it."
)

#: The same for a Zeiss CZI. Two messages rather than one generic sentence,
#: because the remedy is a *different page* and naming the wrong one sends the
#: user to a converter that will refuse their file.
PACKED_CZI_MESSAGE = (
    "This is a Zeiss CZI (or a folder of them, as ZEN writes when it splits "
    "scenes). Convert it to a dataset folder first in the Datasets tab → "
    "“Convert CZI”, then open that folder here to process it."
)

#: And for a Nikon ND2. It names no folder case, unlike the CZI message:
#: NIS-Elements writes a plate as one file, so a folder holding several ND2s is
#: several plates and Analyze has no way to know which one was meant.
PACKED_ND2_MESSAGE = (
    "This is a Nikon ND2. Convert it to a dataset folder first in the "
    "Datasets tab → “Convert ND2”, then open that folder here to process it."
)


_OME_SUFFIXES = (".ome.tif", ".ome.tiff")
_CZI_SUFFIXES = (".czi",)
_ND2_SUFFIXES = (".nd2",)

#: The packed acquisition files Analyze cannot read, each with the plan action,
#: the message naming the Datasets page that converts it, and whether *several*
#: of them in one folder are one plate rather than an ambiguity. Ordered, and
#: OME-TIFF first, because a ``.ome.tif`` also ends in ``.tif`` and nothing
#: else here does — a table rather than a chain of ``if``s so adding a fourth
#: converter cannot add a fifth place to state the same fact.
#:
#: The last column is where the formats differ. Two OME-TIFFs in a folder are
#: two plates and picking either would convert one the user did not name, and
#: the same is true of two ND2s, because NIS-Elements writes a plate as one
#: file. Several ``.czi`` files in a folder are ZEN's *Split Scenes* export —
#: one file per scene, one plate — which the CZI converter reads as a set, so
#: a folder of them is a recognised input rather than an ambiguity.
_PACKED_KINDS: tuple[tuple[tuple[str, ...], str, str, bool], ...] = (
    (_OME_SUFFIXES, PACKED_OME, PACKED_OME_MESSAGE, False),
    (_CZI_SUFFIXES, PACKED_CZI, PACKED_CZI_MESSAGE, True),
    (_ND2_SUFFIXES, PACKED_ND2, PACKED_ND2_MESSAGE, False),
)

#: Every action the table above can produce. Derived from it rather than
#: written out, because the one place that lists these by hand is the one that
#: will be a converter short: a packed kind missing from a hand-written roster
#: does not fail, it silently falls through to the generic layout error and
#: tells the user their file has no images in it.
PACKED_ACTIONS = frozenset(action for _s, action, _m, _many in _PACKED_KINDS)


#: Actions that describe input the run can proceed with.
RUNNABLE_ACTIONS = frozenset({GROUPED})


@dataclass(frozen=True)
class InputPlan:
    """What Analyze will do with the folder the user selected.

    *input_dir* and *output_dir* are the pair the pipeline will be handed, and
    are ``None`` for the actions that cannot run. *loose_count* is the number of
    loose images the plan refuses (0 where it refuses none), and *message* is
    the one-line readout, phrased for the user.
    """

    action: str
    input_dir: Path | None
    output_dir: Path | None
    loose_count: int
    message: str

    @property
    def runnable(self) -> bool:
        return self.action in RUNNABLE_ACTIONS


@dataclass(frozen=True)
class ZProbe:
    """What a plate's well archives say about Z stacks, from a few sampled members.

    *planes* is the deepest member found (1: the sampled members are single images, no stacks) and ``None``
    when nothing could be read and the acquisition record says nothing either. *sampled* is how many members
    were opened. *mixed* is set when the sampled members disagree about their depth. *z_step_um* and *z_import*
    come from ``in/acquisition.json`` when it records them (``z_import`` is ``"kept"``, ``"max_projection"`` or
    ``None``).
    """

    planes: int | None
    sampled: int
    mixed: bool
    z_step_um: float | None
    z_import: str | None
    #: Archives whose first TIFF member could not be read (sampled and failed, never counted as one page).
    unreadable: int = 0
    #: ``in/acquisition.json`` exists and could not be read, so the Z step (and any import note) is unknown.
    record_unreadable: bool = False
    #: The acquisition indices an import kept when every timepoint of the record cut the stack the same way, else ``None``.
    planes_kept: tuple[int, ...] | None = None
    #: Whether any timepoint of the record keeps only some of the acquired planes (true when the timepoints disagree
    #: even though *planes_kept* is ``None``).
    planes_subset: bool = False
    #: The acquired stack's plane count, from the record's ``z_planes`` (so a dataset keeping planes 3 to 9 of 11 reads
    #: ``planes`` 7 and ``acquired_planes`` 11), or ``None`` when the record states none.
    acquired_planes: int | None = None
    #: Archives in which a TIFF channel of the sample could not be read although another gave a reading (or none was
    #: needed): the depth is then a lower bound, and a flat reading may hide a stack.
    partly_unread: int = 0
    #: The bytes of one whole member (every page, in its own pixel type) of the deepest sampled archive, read from its header:
    #: what the form's whole-volume cost line sizes a field group from. ``None`` when no member could be read.
    member_bytes: int | None = None
    #: The acquisition record as read (``None`` when absent or unreadable): what the form asks the run's own volume rule
    #: (:func:`pipeline.zstack_volume.plan_volume`) about the scale. Not part of a probe's identity.
    record: dict | None = field(default=None, compare=False, repr=False)
    #: ``(rows, columns)`` of one plane of that member, from the same header read: what a Cellpose volume's time is counted in
    #: (its network tiles). ``None`` when *member_bytes* is.
    plane_shape: tuple[int, int] | None = None
    #: The free memory in bytes of each NVIDIA GPU this computer has, read once with the scan (it runs ``nvidia-smi``, so it is not
    #: read where the form paints): what a Cellpose volume's preflight caps the wells in parallel by. Empty when there is none.
    gpu_free: tuple[int, ...] = ()

    @property
    def has_stacks(self) -> bool:
        """Whether the plate's own members are stacks (an import projection leaves single images)."""
        return self.z_import != "max_projection" and (self.planes or 0) > 1


_NO_PROBE = ZProbe(None, 0, False, None, None)


def _dataset_record(input_dir: Path) -> tuple[dict | None, bool]:
    """``(record, unreadable)``: the dataset's acquisition record, ``None`` when it is absent or unreadable, *unreadable* set only
    for a record that is there and could not be read."""
    from util.acquisition_record import read_record

    dataset = input_dir.parent if input_dir.name.lower() == "in" else input_dir
    try:
        return (read_record(dataset) or None), False
    except Exception:
        swallowed("reading the acquisition record for the Z probe")
        return None, True


def _z_of_record(record: dict | None, unreadable: bool) -> tuple[int | None, float | None, str | None, bool, tuple[int, ...] | None, bool]:
    """``(z_planes, z_step_um, z_import, unreadable, planes_kept, planes_subset)`` from the dataset's acquisition record.

    The first three are ``None`` when the record is absent or unreadable; *unreadable* is set only for a record that
    is there and could not be read. *planes_kept* is the kept acquisition indices where every timepoint agrees, and
    *planes_subset* is whether any timepoint kept only some planes.
    """
    from util.acquisition_record import dataset_z

    if unreadable:
        return None, None, None, True, None, False
    if not record:
        return None, None, None, False, None, False
    # Per timepoint in the record, so the dataset-level reading is the one that agrees across them.
    z = dataset_z(record)
    planes, step, imported = z["z_planes"], z["z_step_um"], z["z_import"]
    kept = z["kept"]
    subset = kept is not None or z["kept_differs"]
    return (planes if isinstance(planes, int) and not isinstance(planes, bool) and planes >= 1 else None,
            float(step) if isinstance(step, (int, float)) and not isinstance(step, bool) and step > 0 else None,
            imported if imported in ("kept", "max_projection") else None, False, kept, subset)


def _archive_depth(archive: Path) -> tuple[int | None, bool]:
    """``(depth, partly_unread)`` for *archive*: the deepest of one image per channel, as the run counts it
    (:func:`pipeline.zstack_record.probe_first_member`: the first image by name of each channel, never the order the
    archive was written in). *depth* is ``None`` when the deciding image is not a TIFF or the archive has none, ``0`` when no
    image could be read (never a page count, so a failure is told from a flat image). *partly_unread* is set when a TIFF
    channel could not be read, so a depth beside it is a lower bound and a flat reading may hide a stack.

    The members are chosen by the run's own question, so a ``__MACOSX/`` sidecar, ``.DS_Store`` or directory entry never
    stands for the plate. Pages are counted without decoding pixels (``pipeline.zstack.page_count``), which still reads
    most of a deflated member.
    """
    from pipeline.zstack_record import probe_first_member

    first = probe_first_member(archive)
    if first.unreadable:
        return 0, False                   # probe_first_member has already logged why
    return (first.depth if first.is_tiff else None), first.unread > 0


def _gpu_free() -> tuple[int, ...]:
    """Each visible GPU's free bytes (``nvidia-smi``, so only from the scan, which is off the interface thread)."""
    from pipeline.parallelism import visible_gpu_free_bytes

    return tuple(visible_gpu_free_bytes())


def probe_z_stacks(input_dir: Path, *, sample_wells: int = 3, read_gpus: bool = False) -> ZProbe:
    """Whether *input_dir*'s wells hold Z stacks, and how deep. Reads files: never call it on the GUI thread.
    *read_gpus* (off by default, ``True`` only from the Analyze input scan's worker) also asks the driver for each GPU's free memory
    (``nvidia-smi``, up to 10 s), and only when stacks were found; the callers on the interface thread (``detect_layout``) never pay for it.

    *input_dir* is the folder of well archives, or the dataset folder holding ``in/``. The acquisition record is
    read first; unless it says the stacks were projected at import, one image per channel of up to
    *sample_wells* archives is opened. An unreadable member is skipped, never counted as one page, and a folder
    with no well archive answers ``planes=None`` (no stacks) rather than raising.
    """
    input_dir = Path(input_dir)
    try:
        record, record_bad = _dataset_record(input_dir)
        record_planes, step, imported, record_bad, kept, subset = _z_of_record(record, record_bad)
        sub = input_dir / "in"
        archives = well_archives(input_dir) or (well_archives(sub) if sub.is_dir() else [])
    except OSError:
        swallowed("listing the well archives for the Z probe")
        return _NO_PROBE
    depths: list[int] = []
    unreadable = partly = 0
    deepest: tuple[int, Path] | None = None
    if imported != "max_projection":
        for archive in archives[:max(0, sample_wells)]:
            depth, partly_unread = _archive_depth(archive)
            partly += partly_unread
            if depth == 0:
                unreadable += 1
            elif depth is not None:
                depths.append(depth)
                if deepest is None or depth > deepest[0]:
                    deepest = (depth, archive)
    planes = max(depths) if depths else record_planes
    member_bytes = plane_shape = None
    if deepest is not None and deepest[0] > 1:
        from pipeline.zstack_volume import group_shape

        shape = group_shape(deepest[1])      # the run's own header read, every page, one channel
        if shape is not None:
            rows, cols, dtype, depth = shape
            plane_shape, member_bytes = (rows, cols), rows * cols * dtype.itemsize * depth
    return ZProbe(planes, len(depths), len(set(depths)) > 1, step, imported, unreadable, record_bad, kept, subset,
                  record_planes, partly, member_bytes, record, plane_shape,
                  _gpu_free() if read_gpus and planes and planes > 1 else ())


def _wells(count: int) -> str:
    return f"{count} sample {'well' if count == 1 else 'wells'}"


def z_probe_sentence(probe: ZProbe | None) -> str:
    """The layout readout's Z sentence, or ``""`` when the plate has no stacks and nothing went unread.

    A sample that could not be read is said whenever there was one: a flat-looking plate whose sampled member was
    junk must not read like a plate that was looked at.
    """
    if probe is None:
        return ""
    n = probe.planes
    said_unreadable = False
    if probe.z_import == "max_projection":
        text = f"Z stacks: {handling_phrase('max')} at import" + (f" ({n} planes)" if n and n > 1 else "")
    elif n and n > 1:
        text = f"Z stacks: {n} planes"
        text += step_clause(probe.z_step_um)
        if probe.mixed:
            text += "; wells differ in depth"
    elif probe.unreadable and not probe.sampled:
        text = "Z stacks: could not read a sample image"
        said_unreadable = True
    else:
        text = ""
    if probe.unreadable and not said_unreadable:
        note = f"{_wells(probe.unreadable)} could not be read"
        text = f"{text}; {note}" if text else note[0].upper() + note[1:]
    if probe.partly_unread:
        note = f"{_wells(probe.partly_unread)} had an image that could not be read, so the depth may be more"
        text = f"{text}; {note}" if text else note[0].upper() + note[1:]
    if probe.record_unreadable:
        note = "the Z step could not be read (acquisition.json is unreadable)"
        text = f"{text}; {note}" if text else note[0].upper() + note[1:]
    return text


def unfinished_dataset_note(input_dir: Path | None) -> str:
    """What to say of a dataset that a Datasets tool began to write and did not finish, or ``""``.

    Every tool that writes a dataset keeps a ``.aw_<tool>_in_progress`` file in its folder from before the first well to
    after the last. The archives that are there are whole, so nothing else on disk says that wells are missing. The folder
    is the dataset's ``in``, or one Zip Loose Folder was zipping where it stands and had not moved into an ``in`` yet.
    """
    if input_dir is None:
        return ""
    folder = Path(input_dir)
    return unfinished_note(folder.parent if folder.name.lower() == "in" else folder)


def layout_readout(plan: InputPlan, probe: ZProbe | None) -> str:
    """The whole line under Analyze's input field: the plan's message, then, for a runnable plan, whether the dataset is
    unfinished and the Z sentence."""
    if not plan.runnable:
        return plan.message
    message = plan.message
    note = unfinished_dataset_note(plan.input_dir)
    if note:
        message = f"{message if message.endswith('.') else message + '.'} {note}"
    sentence = z_probe_sentence(probe)
    return f"{message} {sentence}" if sentence else message


def _unreadable_plan(folder: Path, exc: OSError) -> InputPlan:
    """The plan for a directory that exists and could not be listed.

    A directory can be traversable and not listable — a share whose ACL grants
    execute and not read, a mount that has gone stale — and the two are told
    apart only by trying. ``Path.is_dir()`` says yes and the listing then fails.

    This needs its own action because the alternatives are both wrong.
    ``Path.glob`` answers such a directory with an empty list, so the folder
    read as `EMPTY_IN`, *"nothing to process"* — a statement about the plate,
    made from a failure to look at it, and exactly the silent substitution the
    pipeline is not allowed to make. Letting the ``OSError`` out is no better
    here: this is reached from a ``textChanged`` slot, where an exception leaves
    the path field showing the new folder and every label beside it still
    describing the previous one.
    """
    return InputPlan(
        UNREADABLE, None, None, 0,
        f"Could not read {folder.name}/ — {exc.strerror or exc}. "
        f"The folder is there; its contents could not be listed.",
    )


def _too_large_plan(where: str) -> InputPlan:
    """The refusal for a folder whose walk ran past the planner's bound."""
    return InputPlan(
        TOO_LARGE, None, None, 0,
        f"{where} holds more than {PLANNER_MAX_FOLDERS:,} folders — more than one plate's "
        f"input. Choose the plate's own folder: the one holding in/, or the per-well zips.",
    )


def _needs_zipping_plan(found: NonZipInput, where: str) -> InputPlan:
    """The refusal for loose images / well folders, as one readout line."""
    if found.duplicates:
        well, names = found.duplicates[0]
        more = f" (and {len(found.duplicates) - 1} more)" if len(found.duplicates) > 1 else ""
        return InputPlan(
            NEEDS_ZIPPING, None, None, len(found.loose),
            f"{where} names well {well} with more than one archive ({', '.join(names)}){more}. Each would "
            f"be run as {well} and the last to finish would replace the others' results — keep one archive "
            f"per well.",
        )
    parts = []
    if found.loose:
        parts.append(f"{len(found.loose)} loose image(s)")
    if found.stranded:
        parts.append(f"{len(found.stranded)} well folder(s) with no zip")
    if found.nested:
        parts.append(f"{len(found.nested)} folder(s) of images that are not well folders")
    return InputPlan(
        NEEDS_ZIPPING, None, None, len(found.loose),
        f"{where} holds {' and '.join(parts)}. Analyze reads per-well zips — "
        f"convert them first in Datasets → Zip loose folder.",
    )


def _plan_grouped_root(root: Path, output_dir: Path, *, named_in: bool,
                       schema: str | None = None, sep: str = DEFAULT_SEP) -> InputPlan:
    """Classify a folder that is being used as the pipeline's input directly.

    The verdict is :func:`pipeline.input_layout.non_zip_input`'s, the same
    function the pipeline refuses on, so a plate this readout calls runnable is
    one the pipeline will run.
    """
    try:
        entries = files_in(root)
    except OSError as exc:
        return _unreadable_plan(root, exc)
    well_zips = [(canonical_well_label(p.stem), p) for p in entries
                 if is_well_archive(p) and _is_well_named(p)]
    found = non_zip_input(root, well_zips, max_folders=PLANNER_MAX_FOLDERS)
    if found.too_large:
        return _too_large_plan(f"{root.name}/")
    if found.refused:
        return _needs_zipping_plan(found, f"{root.name}/")
    if well_zips:
        if schema is not None:
            planes = planes_as_files_in(well_zips, parse_schema(schema or DEFAULT_SCHEMA), sep)
            if planes:
                return InputPlan(PLANES_AS_FILES, None, None, 0, planes_as_files_sentence(planes))
        return InputPlan(
            GROUPED, root, output_dir, 0,
            "Using the selected folder as input" if named_in
            else f"Found the {root.name}/ subfolder — using it as input",
        )
    if dir_has_entries(root):
        return InputPlan(
            UNRECOGNISED, None, None, 0,
            f"No per-well zips (A01.zip …) in {root.name}/ — nothing to process.",
        )
    return InputPlan(
        EMPTY_IN, None, None, 0,
        f"The {root.name}/ folder is empty — nothing to process.",
    )


def plan_input_layout(raw: Path, *, schema: str | None = None, sep: str = DEFAULT_SEP) -> InputPlan:
    """:func:`_plan_layout`, with the way on for a folder Zip Loose Folder was stopped in: it is finished in place, not
    converted as loose images are."""
    plan = _plan_layout(raw, schema=schema, sep=sep)
    if plan.action != NEEDS_ZIPPING:
        return plan
    for folder in (raw, raw / "in"):
        if stopped_in_place(folder):
            shown = f"{folder.parent.name}/in/" if folder.name.lower() == "in" else f"{folder.name}/"
            return replace(plan, message=(
                f"{shown} was stopped part way through being zipped. Finish it in Datasets → Zip loose folder: choose "
                f"{shown}, tick Group in place and run."))
    return plan


def _plan_layout(raw: Path, *, schema: str | None = None, sep: str = DEFAULT_SEP) -> InputPlan:
    """Decide whether *raw* — the folder the user selected — is runnable input.

    Pure: reads the filesystem, changes nothing. :func:`resolve_input_output`
    acts on the plan and ``AnalyzeTab._refresh_output`` displays it, so the
    readout under the input field cannot disagree with what Run then does.

    The pipeline reads one ``<WELL>.zip`` per well. A folder *named* ``in`` is
    the input; a folder that *contains* ``in/`` feeds the pipeline from that
    subfolder, and writes to the ``out/`` beside it. Loose images and per-well
    folders are refused by name (:data:`NEEDS_ZIPPING`) — at the selected root
    as well as inside ``in/``, because a run would silently skip either — and
    the message sends the user to Datasets → Zip loose folder.

    With *schema* (the form's filename-schema string, ``""`` for the default) and *sep*, a folder whose archives
    hold a Z stack as one file per plane is :data:`PLANES_AS_FILES` instead of :data:`GROUPED`, on the same
    predicate the pipeline refuses on. Without it the verdict is the layout's alone.
    """
    packed = detect_packed_input(raw)
    if packed is not None:
        return InputPlan(packed.action, None, None, 0, packed.message)
    if not raw.is_dir():
        return InputPlan(NOT_A_DIR, None, None, 0, "Not a directory.")

    if raw.name.lower() == "in":
        return _plan_grouped_root(raw, raw.parent / "out", named_in=True, schema=schema, sep=sep)

    in_sub = raw / "in"
    try:
        has_in = in_sub.is_dir()
        if has_in:
            # Beside ``in/`` the pipeline reads ``in/`` only, so the root's other folders (``out/``, the original
            # export kept beside ``in/``) decide nothing and are not walked: their size must not refuse a plate
            # whose ``in/`` is fine. Images loose at the root itself are still refused, as a run would skip them.
            loose = sorted(p.name for p in files_in(raw) if is_run_input_member(p.name))
        else:
            found = non_zip_input(raw, [], max_folders=PLANNER_MAX_FOLDERS)
    except OSError as exc:
        return _unreadable_plan(raw, exc)
    if has_in:
        if loose:
            return _needs_zipping_plan(NonZipInput(loose, [], []), f"{raw.name}/")
        return _plan_grouped_root(in_sub, raw / "out", named_in=False, schema=schema, sep=sep)
    if found.too_large:
        return _too_large_plan(f"{raw.name}/" if raw.name else str(raw))
    if found.refused:
        return _needs_zipping_plan(found, f"{raw.name}/")
    return InputPlan(
        NO_INPUT, None, None, 0,
        "No in/ folder of per-well zips found in the selected directory.",
    )


def _layout_error(plan: InputPlan, raw: Path) -> str:
    """The long-form version of an unrunnable plan, for the run-time exception.

    The readout has room for one line; a failed run has room to explain. Both
    describe the same verdict, so they are built from the same plan.
    """
    if plan.action in PACKED_ACTIONS:
        # Each already carries the message naming its own converter — derived
        # from the file's suffix in `detect_packed_input`, which is the only
        # place that decides which page converts what.
        return plan.message
    if plan.action == NOT_A_DIR:
        return f"Not a directory:\n{raw}"
    if plan.action == UNREADABLE:
        return (
            f"{plan.message}\n\n"
            "The folder exists, but listing what is in it failed. On a network "
            "share or a mounted volume this is usually a permissions problem "
            "or a dropped connection — the run is not started, because what is "
            "in the folder is unknown rather than known to be nothing.\n\n"
            f"Folder selected: {raw}"
        )
    if plan.action == PLANES_AS_FILES:
        return f"{plan.message}\n\nFolder selected: {raw}"
    if plan.action == NEEDS_ZIPPING:
        return f"{plan.message}\n\n{ZIP_LOOSE_FOLDER_REMEDY}\n\nFolder selected: {raw}"
    if plan.action == EMPTY_IN:
        return (
            f"{plan.message}\n\n"
            "The folder that holds the images is there, but there is nothing "
            "in it.\n\n"
            f"Folder selected: {raw}"
        )
    return (
        f"{plan.message}\n\n"
        "Expected one of:\n"
        '  • Selected folder is named "in" and holds <WELL>.zip archives\n'
        '  • Selected folder contains a sub-folder "in" holding them\n\n'
        f"{ZIP_LOOSE_FOLDER_REMEDY}\n\n"
        f"Folder selected: {raw}"
    )


def well_present_in_input(input_dir: Path, well: str) -> bool:
    """True iff *well* (any 96-well form, e.g. ``'c11'`` / ``'C11'``) has a
    ``<WELL>.zip`` in *input_dir*, or in its ``in/`` when it has one.

    Used to block a run when ``--flatfield empty_well`` / ``--background
    empty_well`` name a background well that doesn't exist. The Analyze form
    validates the *selected* folder, but a folder that holds an ``in/``
    subfolder feeds the pipeline from that ``in/`` — see
    :func:`plan_input_layout` — so that is searched too.

    The archive has to be a *file*: a directory named ``A01.zip`` answering yes
    here is a run allowed to start against a background well the pipeline will
    not find.
    """
    target = canonical_well_label(well or "")
    if target is None:
        return False
    roots = [input_dir]
    in_sub = input_dir / "in"
    if input_dir.name.lower() != "in" and in_sub.is_dir():
        roots.append(in_sub)
    for root in roots:
        try:
            files = files_in(root)
        except OSError:
            continue
        if any(is_well_archive(p) and canonical_well_label(p.stem) == target for p in files):
            return True
    return False


def iter_well_tokens(input_dir: Path) -> list[str]:
    """Canonical well tokens (``A01``) of the ``<WELL>.zip`` archives in a
    *resolved* input dir, sorted by file name."""
    try:
        files = files_in(input_dir)
    except OSError:
        return []
    seen: set[str] = set()
    out: list[str] = []
    for p in sorted(files, key=lambda q: q.name):
        tok = canonical_well_label(p.stem) if p.suffix.lower() == ".zip" else None
        if tok and tok not in seen:
            seen.add(tok)
            out.append(tok)
    return out


def iter_all_well_tokens(raw: Path) -> list[str]:
    """Every distinct well the run will read from *raw*, canonical and sorted.

    Reads the folder :func:`plan_input_layout` resolves *raw* to, so it reads
    the folder the run will actually read. Best-effort by design: a layout
    nothing can be read from answers empty rather than raising, and
    :func:`resolve_input_output` is what says there is no input at all.
    """
    grouped = plan_input_layout(raw).input_dir
    return sorted(iter_well_tokens(grouped)) if grouped is not None else []


def count_expected_wells(raw: Path) -> int:
    """Best-effort count of distinct wells the run will produce, for the Analyze
    progress denominator — never zero, because the dashboard divides by it.

    A folder that cannot be *listed* answers 1 rather than raising: the caller
    asks for this *before* ``resolve_input_output``, and raising here would
    pre-empt the refusal that names the folder and the errno.
    """
    try:
        return len(iter_all_well_tokens(raw)) or 1
    except OSError:
        return 1


class PackedInput(NamedTuple):
    """A packed acquisition file found at the selected path.

    Carries the plan *action* and the *message* as well as the path, because
    which converter to send the user to is decided here — by the suffix — and a
    caller re-deriving it would be a second place that has to learn about the
    next file format.
    """

    path: Path
    action: str
    message: str


def _holds_converted_wells(root: Path) -> bool:
    """Whether *root* is a dataset root: an ``in/`` beside it holds well zips.

    A converter may be pointed at the very folder its source file sits in —
    ``destination_problem`` allows it, since that folder holds no ``in/`` yet —
    and it then writes ``<folder>/in/<WELL>.zip`` beside the ``.czi`` /
    ``.nd2`` / ``.ome.tif`` it read. The pipeline reads ``in/`` only and never
    the file beside it, so that file is the original export kept with its
    dataset, not the input; redirecting the user to convert it again refused
    the very folder the conversion had just written. An ``in/`` with no well
    zips is still a conversion that has not happened, and the redirect stands.
    """
    in_dir = root / "in"
    try:
        return in_dir.is_dir() and any(
            is_well_archive(p) and _is_well_named(p) for p in files_in(in_dir))
    except OSError:
        return False


def detect_packed_input(raw: Path) -> PackedInput | None:
    """Return the packed acquisition file at *raw*, or ``None`` if there is none.

    Accepts either the file selected directly, or a directory holding them.
    A directory with exactly one is that file. A directory with *several* is
    ambiguous for an OME-TIFF or an ND2 — picking either would convert a plate
    the user did not name — and is not for a CZI, where a folder of them is
    ZEN's *Split Scenes* export of one plate; see :data:`_PACKED_KINDS`.
    A directory whose ``in/`` already holds well zips is a dataset, whatever
    sits beside it (:func:`_holds_converted_wells`). Analyze uses this to spot a packed input and redirect the user to the
    Datasets converter for it; the converters themselves do the work
    (``datasets.ome_import``, ``datasets.czi_import``, ``datasets.nd2_import``).
    """
    if raw.is_file():
        name = raw.name.lower()
        for suffixes, action, message, _many in _PACKED_KINDS:
            if name.endswith(suffixes):
                return PackedInput(raw, action, message)
        return None
    if raw.is_dir():
        if _holds_converted_wells(raw):
            return None
        try:
            entries = list(files_in(raw))
        except OSError:
            return None
        for suffixes, action, message, many_is_one_plate in _PACKED_KINDS:
            hits = [p for p in entries if p.name.lower().endswith(suffixes)]
            if len(hits) == 1:
                return PackedInput(hits[0], action, message)
            if hits and many_is_one_plate:
                # The folder, not a member: several of these *are* the plate,
                # and naming one of them would describe a scene rather than
                # the thing Analyze was pointed at.
                return PackedInput(raw, action, message)
    return None


def resolve_input_output(raw: Path, *, schema: str | None = None, sep: str = DEFAULT_SEP) -> tuple[Path, Path]:
    """Resolve the folder the user selected into ``(input_dir, output_dir)``.

    Acts on :func:`plan_input_layout`'s verdict and nothing else, so the run
    does what the readout said. An unrunnable plan raises ``ValueError`` with
    the long-form explanation (:func:`_layout_error`). Nothing is converted or
    moved: loose images and per-well folders are refused, and Datasets → Zip
    loose folder is where they become zips.
    """
    plan = plan_input_layout(raw, schema=schema, sep=sep)
    if not plan.runnable:
        raise ValueError(_layout_error(plan, raw))
    assert plan.input_dir is not None and plan.output_dir is not None  # guaranteed by `runnable`
    return plan.input_dir, plan.output_dir
