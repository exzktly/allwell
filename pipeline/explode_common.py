"""What every packed-container importer does the same way.

Two importers now turn one packed acquisition file into the per-well ``.zip``
archives the pipeline reads — :mod:`pipeline.ome_explode` for a packed
OME-TIFF and :mod:`pipeline.czi_explode` for a Zeiss CZI. They differ entirely
in how they *read* their source and not at all in what they produce: the same
member names, the same atomic per-well archive, the same rule for deciding
whether a well an interrupted run left behind is finished, the same worker-count
policy, the same in-memory TIFF encode.

Those pieces live here rather than in either importer, because when they lived
in ``ome_explode`` the second importer's only choices were to import a private
name from the first or to write a second definition of each rule. Two
definitions of "which members does a finished well hold?" is not a style
problem: the two would answer differently the day one of them changed, and a
resume that consults the wrong one either rewrites a finished plate or accepts
a half-finished well as complete.
"""

from __future__ import annotations

import io
import os
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import tifffile

from pipeline import zstack

# Re-exported: the timepoint naming lives in its own module so that a
# header scan can import it without pulling numpy into the process, and
# every existing importer of this one keeps working unchanged.
from pipeline.timepoints import (  # noqa: F401
    ElapsedTokens,
    TimeScan,
    elapsed_hour_tokens,
    hours_token,
    regularise_hours,
)
from util.well_token import canonical_well_label


def publishing_total(images_per_well: int) -> int:
    """The denominator a well's progress is reported against: its images + 1.

    One unit is one image written as a member of the archive, however many Z planes that
    member holds, so a kept stack counts once, like a projected plane.

    The extra step is the archive being *published* — closed, fsynced,
    re-read and verified, and renamed from its staging name onto
    ``<WELL>.zip`` by :func:`util.zip_write.atomic_zip`. That happens after the
    last image is written, and on a large well it is seconds of work. Reporting
    the last image as ``images / images`` told the page the well was finished
    while its archive still sat under a staging name, so the plate drew a
    green ✓ on a well that did not yet exist on disk — and that a cancel or a
    failed verify at that moment would then leave missing. Every image is
    therefore reported out of ``images + 1``, and only the exit of the
    ``atomic_zip`` block reports the final step.
    """
    return max(1, int(images_per_well)) + 1


class ExplodeCancelled(Exception):
    """Raised when a ``should_abort`` callback stops an explode mid-run."""


@dataclass
class ExplodeResult:
    """A summary of an explode run, for logging and a pre-run preview."""

    wells: list[str] = field(default_factory=list)
    channels: list[str] = field(default_factory=list)
    timepoints: list[str] = field(default_factory=list)
    fovs_per_well: int = 0
    images_written: int = 0
    # Wells a resumed run found already complete and did not rewrite. Reported
    # rather than merely skipped: a run that converted a tenth of a plate and
    # one that converted all of it otherwise print the same closing line.
    wells_resumed: list[str] = field(default_factory=list)
    #: ``{well: images the source held no data for}``, for the wells that had
    #: any. A gap is skipped rather than written as a blank — a zero-filled
    #: image is indistinguishable from a real dark field — and is carried here
    #: so the run log, the closing summary and the dataset's own marker can
    #: each say which wells came out short. A well that is short and looks
    #: complete is CLAUDE.md §7's cardinal failure, so this travels with the
    #: result rather than being logged once and forgotten.
    images_missing: dict = field(default_factory=dict)
    #: Planes per stored member, the deepest channel's; 1 when every member is one 2-D plane.
    z_planes: int = 1
    #: ``{channel: planes}``, filled only when channels differ in depth (I3).
    z_planes_by_channel: dict = field(default_factory=dict)
    #: ``{well: coordinates written with fewer planes than their own channel holds elsewhere}``,
    #: for the wells that had any (I3). Such a stack is kept as it is, with the plane indices it
    #: has, and never padded; it is carried here, beside ``images_missing``, so the run log and
    #: the closing summary can say which wells hold a short stack.
    z_short: dict = field(default_factory=dict)
    #: ``{well: ["GFP, field 0, 0h: planes 1, 2, 4 of 4", ...]}``: one line per member that came
    #: out short or was skipped, with the reason, planes numbered as a person reads them (CZI).
    #: Recorded beside the dataset (``INCOMPLETE_WELLS.txt``) so the shortfall is in the artifact.
    gap_notes: dict = field(default_factory=dict)
    #: ``{well: images skipped for a reason other than the source holding no plane}``: a subset
    #: of ``images_missing`` (CZI), kept so the summary does not call a failed read "no data".
    images_unreadable: dict = field(default_factory=dict)


def shortfall_summary(missing: dict, *,
                      reason: str = "had no data in the source and were skipped") -> str:
    """One line naming the wells a conversion could not fill, or ``""``.

    Wells and counts, which is the granularity asked for: enough to know which
    well to look at and how much of it is absent, without a per-plane list
    nobody reads. The wells are named in plate order rather than in whichever
    order the workers finished, so two runs of the same plate say the same
    thing.

    Shared by the run log, the page's closing summary and the dataset marker,
    because three spellings of one sentence is how the log and the artifact
    come to disagree about what happened.
    """
    if not missing:
        return ""
    named = ", ".join(f"{well} ({count})"
                      for well, count in sorted(missing.items()))
    total = sum(missing.values())
    return (f"{total} image(s) {reason}, in "
            f"{len(missing)} well(s): {named}. Those wells are in the dataset "
            f"and are not complete.")


def uneven_fields_note(wells, counts, nominal: int) -> str:
    """One line naming the wells imaged at fewer positions than the plate, or ``""``.

    A CZI plate scan names one scene per imaged position, so the fields of a
    well are however many scenes name it, and nothing obliges an acquisition to
    give every well the same number. The plate is then described by its largest
    well — anything else would report a whole plate by its worst corner — and
    this is what stops that description being a lie about the rest: a readout
    saying "96 well(s) × 7 FOV(s)" over a plate where four wells hold five is
    indistinguishable from one where all ninety-six hold seven, which is
    CLAUDE.md §7's cardinal failure.

    Wells and counts, in plate order rather than acquisition order, capped at
    six named with the remainder counted so that a wholly irregular plate
    produces a sentence rather than a paragraph.
    """
    short = sorted((well, count) for well, count in zip(wells, counts)
                   if count < nominal)
    if not short:
        return ""
    named = ", ".join(f"{well} ({count})" for well, count in short[:6])
    more = "" if len(short) <= 6 else f", and {len(short) - 6} more"
    return (f"{len(short)} well(s) hold fewer than {nominal} field(s): "
            f"{named}{more}.")


def resolve_positions(
    total: int, n_wells: int, fovs_per_well: int | None, *, what: str, name: str,
) -> int:
    """Return the validated FOVs-per-well for *total* positions/frames.

    ``None`` derives it (``total`` must be an exact multiple of *n_wells*); a
    given value is cross-checked against ``n_wells * fovs_per_well == total``.
    """
    if fovs_per_well is None:
        if total % n_wells != 0:
            raise ValueError(
                f"{name} has {total} {what}, which is not divisible by the "
                f"well grid ({n_wells} well(s)). Fields-of-view per well must be "
                f"a whole number — check the grid dimensions."
            )
        return total // n_wells
    if n_wells * fovs_per_well != total:
        raise ValueError(
            f"{name} has {total} {what}, but the {n_wells} well(s) × "
            f"{fovs_per_well} FOV(s) per well = {n_wells * fovs_per_well}. "
            f"Check the grid dimensions and the FOVs-per-well value."
        )
    return fovs_per_well




def _ordinal_suffix(n: int) -> str:
    """``st``/``nd``/``rd``/``th`` for *n*.

    The teens are the whole reason this is a function: 11, 12 and 13 take
    ``th`` despite ending in 1, 2 and 3, and a table keyed on the last digit
    alone prints "every 21th".
    """
    if n % 100 in (11, 12, 13):
        return "th"
    return {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")


def stride_note(stride: int, size_t: int, kept_tokens: list[str]) -> str:
    """" (every 3rd of 12: t0, t3, t6, t9)" — or "" when nothing was dropped.

    Spelled out in the run log rather than left to arithmetic on the totals.
    A plate converted at a stride writes a complete-looking dataset holding a
    third of its timelapse, and the one place a reader would otherwise notice
    is a timepoint count they have no reason to be counting (CLAUDE.md §7).
    """
    if stride <= 1 or size_t <= 1:
        return ""
    shown = ", ".join(kept_tokens[:4])
    if len(kept_tokens) > 4:
        shown += f", ... {kept_tokens[-1]}"
    ordinal = f"{stride}{_ordinal_suffix(stride)}"
    return f" (every {ordinal} of {size_t}: {shown})"


def timepoint_plan(timepoints, stride: int = 1,
                   subset=()) -> list[tuple[int, str]]:
    """The timepoints a conversion keeps, as ``(source index, token)`` pairs.

    *subset*, when given, names the source tokens to convert and the rest are
    left out; empty converts the whole timelapse. The stride is then applied
    **within the selection**, counting from its first member, so "t0 to t11,
    every third" is a selection of twelve and a stride of three. Matching is
    by the source's own token, exactly as the page lists it; a token the
    source does not hold raises rather than converting fewer timepoints than
    were asked for, because a run that quietly drops part of a request looks
    exactly like one that was asked for less (CLAUDE.md §7).

    *stride* of 1 keeps everything, which is the default and the only value
    that produces a complete dataset. A larger one keeps every *stride*-th
    timepoint counting from the first: a twelve-point timelapse at stride 3
    converts four of them, the source's 0, 3, 6 and 9.

    **The tokens are the source's own, never renumbered.** Stride 3 over
    ``t0 … t11`` yields ``t0, t3, t6, t9`` and not ``t0, t1, t2, t3``, because
    :func:`util.timepoint.parse_hours` reads ``t3`` as three hours and a
    renumbered set would state a spacing the acquisition never had — the whole
    point of dropping timepoints is to convert fewer images, not to rewrite
    when they were taken. Review's *Interval per timepoint* then rescales a
    kept set as correctly as it rescales a complete one.

    **It always keeps the first.** On a treatment timecourse that is the
    pre-treatment reading every later point is normalised against, so it is
    the one timepoint no stride may drop.

    Index and token are returned together rather than separately because the
    caller needs both — the index to read the plane, the token to name it —
    and two lists that must stay in step are a desynchronisation waiting to
    happen.
    """
    tokens = list(timepoints)
    if stride < 1:
        raise ValueError(
            f"A timepoint stride must be 1 or more; got {stride}. Use 1 to "
            f"convert every timepoint."
        )
    indices = list(range(len(tokens)))
    wanted = [str(t).strip() for t in (subset or ()) if str(t).strip()]
    if wanted:
        held = set(tokens)
        missing = [t for t in dict.fromkeys(wanted) if t not in held]
        if missing:
            raise ValueError(
                f"The timepoints to convert include {', '.join(missing)}, "
                f"which this source does not hold. It has "
                f"{', '.join(tokens[:8])}{' …' if len(tokens) > 8 else ''}. "
                f"Clear the selection to convert every timepoint.")
        chosen = set(wanted)
        # Source order, not the order the selection was written in: the
        # archive members carry the tokens either way, but a plan out of
        # acquisition order would make every "first kept" statement false.
        indices = [i for i in indices if tokens[i] in chosen]
    return [(indices[k], tokens[indices[k]])
            for k in range(0, len(indices), stride)]


def kept_timepoints_note(stride: int, size_t: int, n_picked: int,
                         kept_tokens: list[str]) -> str:
    """The run log's parenthesis on which timepoints a conversion writes.

    :func:`stride_note` when every timepoint was in play, and otherwise a
    sentence stating the selection as well — ``" (5 of 12 picked: t0, t2,
    …)"`` or ``" (every 2nd of 5 picked of 12: t0, t4, t8)"``. Both numbers,
    always: a run over part of a timelapse writes a complete-looking dataset,
    and the count alone reads the same as a source that only ever had that
    many timepoints.
    """
    if n_picked <= 0 or n_picked >= size_t:
        return stride_note(stride, size_t, kept_tokens)
    shown = ", ".join(kept_tokens[:4])
    if len(kept_tokens) > 4:
        shown += f", ... {kept_tokens[-1]}"
    if stride > 1:
        ordinal = f"{stride}{_ordinal_suffix(stride)}"
        return f" (every {ordinal} of {n_picked} picked of {size_t}: {shown})"
    return f" ({n_picked} of {size_t} picked: {shown})"


def plane_plan(depth: int, stride: int = 1, subset=(), *, image: "str | list[str] | None" = None,
               deepest: "int | None" = None) -> list[int]:
    """The Z-plane indices a conversion keeps from a stack *depth* planes deep, ascending.

    The sibling of :func:`timepoint_plan` for Z, with the same rules. *subset*, when given, names the
    0-based indices to keep (empty keeps every plane) and is applied first; the *stride* is then applied
    **within the selection**, counting from its first member, so "planes 2 to 5, every 2nd" keeps planes 2 and
    4 and not whichever of 2 to 5 happen to be even. **The first is always kept**: it is the plane every later
    one is spaced from. The indices are the source's own and are never renumbered, because a kept plane's
    position in the acquisition is what the Z step and every later cut are measured from. A stride below 1
    raises, and so does an index the stack does not hold, naming **plane numbers** (``index + 1``, as a person
    counts them) rather than indices, because a run that quietly keeps fewer planes than were asked for looks
    exactly like one that was asked for fewer (CLAUDE.md section 7).

    *image* and *deepest* are for a source whose images differ in depth: the refusal then names the image
    that lacks the plane and the deepest image's depth, since "this source does not hold plane 5" is false of
    the image that does. *image* may be a list when several images share this depth, and the refusal names
    every one of them: naming only the first leaves the user to find the rest one refusal at a time.
    """
    depth = max(1, int(depth))
    if stride < 1:
        raise ValueError(
            f"A Z-plane stride must be 1 or more; got {stride}. Use 1 to keep every plane.")
    wanted = sorted({int(i) for i in (subset or ())})
    if wanted:
        bad = [i for i in wanted if i < 0 or i >= depth]
        if bad:
            numbers = ", ".join(str(i + 1) for i in bad)
            if image is not None:
                names = [image] if isinstance(image, str) else list(image)
                many = len(names) > 1
                who = (f"{', '.join(names[:-1])} and {names[-1]}" if many else names[0])
                raise ValueError(
                    f"The Z-planes to convert include {numbers}, which {who} {'do' if many else 'does'} not "
                    f"hold: {'they have' if many else 'it has'} planes 1 "
                    f"to {depth} (the deepest image has 1 to {deepest}). Clear the selection to convert every "
                    f"plane.")
            raise ValueError(
                f"The Z-planes to convert include {numbers}, which this source does "
                f"not hold. It has planes 1 to {depth}. Clear the selection to convert every plane.")
        indices = wanted
    else:
        indices = list(range(depth))
    return indices[::stride]


def planes_kept(depth: int, stride: int = 1, subset=()) -> "list[int] | None":
    """The Z indices a run keeps of a stack *depth* planes deep, or ``None`` for every plane (or no stack).

    ``None`` is what keeps a run that keeps everything writing the bytes it wrote before the plane plan existed,
    and what a record states as "every plane" (``z_plane_indices_kept``).
    """
    if depth <= 1:
        return None
    kept = plane_plan(depth, stride, subset)
    return None if len(kept) >= depth else kept


def stored_depth(depth: int, kept: "list[int] | None", keep_planes: bool) -> int:
    """Planes per stored member: one when projected, the planes kept when kept, the stack's depth otherwise."""
    if not keep_planes:
        return 1
    return depth if kept is None else len(kept)


def kept_planes_note(depth: int, stride: int, n_picked: int, kept: "list[int] | None") -> str:
    """The run log's parenthesis on which Z-planes a conversion writes, in plane numbers; ``""`` when all.

    ``" (every 2nd of 11: planes 1, 3, 5, … 11)"`` for a stride, ``" (4 of 11 picked: planes 2, 3, 4, 5)"``
    for a pick, and both together as ``" (every 2nd of 4 picked of 11: planes …)"``. Both numbers, always,
    for the reason :func:`kept_timepoints_note` gives: the dataset reads as complete either way.
    *kept* is ``None`` for every plane, as :func:`planes_kept` returns it.
    """
    if kept is None or depth <= 1 or len(kept) >= depth:
        return ""
    numbers = [str(i + 1) for i in kept]
    shown = ", ".join(numbers) if len(numbers) <= 4 else f"{', '.join(numbers[:3])}, … {numbers[-1]}"
    picked = 0 < n_picked < depth
    if stride > 1:
        ordinal = f"{stride}{_ordinal_suffix(stride)}"
        of = f"{n_picked} picked of {depth}" if picked else f"{depth}"
        return f" (every {ordinal} of {of}: planes {shown})"
    return f" ({n_picked} of {depth} picked: planes {shown})" if picked else f" (planes {shown})"


def expected_members(experiment: str, channels, well: str, fovs: int,
                     timepoints) -> set[str]:
    """Every member name a finished ``<well>.zip`` holds, for these settings.

    The exact set, not a count: an archive left by a run with a different grid
    holds the right *number* of images under the wrong names, and resuming onto
    it would leave a dataset stitched from two different well mappings.
    """
    return {
        f"{experiment}_{channel}_{well}_f{fov}_{tp}.tif"
        for channel in channels
        for fov in range(fovs)
        for tp in timepoints
    }


def well_is_complete(path: Path, expected: set[str]) -> bool:
    """True when *path* is a readable archive already holding *expected*.

    Reads the central directory only, so this costs a couple of seeks however
    large the archive is. An unreadable or truncated zip is treated as absent —
    ``atomic_zip`` cannot leave one, but a half-copied folder can.
    """
    if not path.is_file():
        return False
    try:
        with zipfile.ZipFile(path) as zf:
            return expected.issubset(set(zf.namelist()))
    except (OSError, zipfile.BadZipFile):
        return False


def pick_workers(workers: int, n_wells: int) -> int:
    """Resolve the worker-thread count (0 = auto), capped at the well count."""
    if n_wells <= 0:
        return 1
    if workers and workers > 0:
        return max(1, min(workers, n_wells))
    return max(1, min(8, os.cpu_count() or 4, n_wells))


def encode_tiff(plane: np.ndarray) -> bytes:
    """Encode a 2-D plane as a single-page TIFF in memory (no temp file)."""
    buf = io.BytesIO()
    tifffile.imwrite(buf, plane)
    return buf.getvalue()


#: The two answers a converter's Z choice can take once it is resolved: write every plane of
#: each image as one multi-page member, or write the one max-projected plane.
Z_IMPORT_CHOICES = ("kept", "max_projection")


def resolve_z_import(z_import: str | None, size_z: int) -> str | None:
    """The Z choice a conversion runs with, so the run marker carries what was done.

    ``None`` resolves to ``"kept"`` for a stacked source (``size_z > 1``): stacks are kept
    by default, and resolving before the marker is written is what makes a marker of a
    stacked source carry the key (``convert_marker.OMITTED_AT`` leaves it out only at the
    legacy values). For a source of one plane ``None`` stays ``None``: such a conversion
    writes no ``z_import`` key, so a marker written before stacks could be kept still
    matches it and an interrupted 2-D conversion resumes. An explicit choice is returned
    as given, and an unknown one raises.
    """
    if z_import is not None and z_import not in Z_IMPORT_CHOICES:
        raise ValueError(
            f"Unknown Z choice {z_import!r}; expected one of {', '.join(Z_IMPORT_CHOICES)}.")
    if z_import is None:
        return "kept" if size_z > 1 else None
    return z_import


def _step_text(step_um: float) -> str:
    return f"{step_um:g} \u00b5m"


def z_cut_step(acquired_um, kept) -> "tuple[float | None, str | None]":
    """``(step, words)`` for the readout of a cut stack: the effective step, or the sentence saying why none.

    The step comes from :func:`util.acquisition_record.effective_z_step`, the one rule the record uses.
    A source that states no step says ``"Z step not recorded in the source"``; a pick whose planes are not
    evenly spaced says so, since that is a different thing to fix.
    """
    from util.acquisition_record import effective_z_step
    if kept is not None and len(kept) <= 1:
        return None, ""             # one plane has no spacing, so there is nothing to state
    step, reason = effective_z_step(acquired_um, kept)
    if step is not None:
        return step, None
    if acquired_um is None:
        return None, "Z step not recorded in the source"
    return None, f"no single Z step: {reason}"


def _plane_cut_words(stride: int, n_picked: int) -> str:
    """``"every 2nd"``, ``"4 picked"`` or ``"4 picked, every 2nd"``: how a plane cut was chosen."""
    parts = []
    if n_picked > 0:
        parts.append(f"{n_picked} picked")
    if stride > 1:
        parts.append(f"every {stride}{_ordinal_suffix(stride)}")
    return ", ".join(parts)


def z_cost_phrase(z_planes: int, z_import: str | None, *, shallowest: int = 0, kept: "list[int] | None" = None,
                  stride: int = 1, n_picked: int = 0, step_um: float | None = None,
                  step_reason: str | None = None) -> str:
    """The readout's statement of what a stack costs, or ``""`` for a source of one plane.

    ``"11 Z-planes, kept \u00b7 about 11\u00d7 the size"`` when every plane is kept, ``"11 Z-planes, max
    projection"`` when one image per stack is. *z_import* is the resolved choice
    (:func:`resolve_z_import`); ``None`` on a stacked source reads as kept, as the run does.
    *shallowest* is set when positions differ in depth (``"3 to 5 Z-planes"``); the multiple
    is then the deepest stack's, the most a position can cost.

    *kept* is the original indices a stride or a pick keeps (:func:`planes_kept`; ``None``: every plane),
    with the *stride* and the number picked that chose them. The tail then says both counts, so that a run
    that keeps part of the stack never reads like one that keeps all of it (CLAUDE.md section 7):
    ``"11 Z-planes, every 2nd kept (6) \u00b7 about 6\u00d7 the size \u00b7 planes 1 \u00b5m apart"``,
    ``"11 Z-planes, 4 picked, kept \u00b7 about 4\u00d7 the size"`` and, projected,
    ``"11 Z-planes, max projection of 6 (every 2nd)"``. A kept cut also says the spacing between the planes
    it stores (*step_um*, already the effective step) or why there is none (*step_reason*, else that the
    source never stated one), since a kept stack at a step nobody can state is not measurable in 3-D.
    """
    if z_planes <= 1:
        return ""
    planes = (f"{z_planes} Z-planes" if not shallowest or shallowest == z_planes
              else f"{shallowest} to {z_planes} Z-planes")
    cut = kept is not None and 0 < len(kept) < z_planes
    how = _plane_cut_words(stride, n_picked)
    if z_import == "max_projection":
        if not cut:
            return f"{planes}, max projection"
        return f"{planes}, max projection of {len(kept)} ({how})"
    if not cut:
        tail = f"{planes}, kept \u00b7 about {z_planes}\u00d7 the size"
        return f"{tail} \u00b7 {step_reason}" if step_reason else tail
    if n_picked > 0 and stride > 1:
        head = f"{planes}, {n_picked} picked, every {stride}{_ordinal_suffix(stride)} kept ({len(kept)})"
    elif n_picked > 0:
        head = f"{planes}, {n_picked} picked, kept"
    else:
        head = f"{planes}, every {stride}{_ordinal_suffix(stride)} kept ({len(kept)})"
    tail = f"{head} \u00b7 about {len(kept)}\u00d7 the size"
    if step_um is not None:
        return f"{tail} \u00b7 planes {_step_text(step_um)} apart"
    if step_reason == "":
        return tail
    return f"{tail} \u00b7 {step_reason or 'Z step not recorded in the source'}"


def plan_z_phrase(plan, *, shallowest: int = 0) -> str:
    """The readout tail of a conversion plan, from the Z fields all three converters' plans carry.

    ``z_planes``, ``z_import``, ``z_kept`` (original indices, ``None`` for every plane), ``z_plane_stride``,
    ``z_picked`` and ``z_acquired_step_um``. The effective step is worked out here, at the one place the
    readout is made, so a plan cannot state a step its kept planes do not have.
    """
    kept = plan.z_kept
    cut = kept is not None and 0 < len(kept) < plan.z_planes
    if cut:
        step, words = z_cut_step(plan.z_acquired_step_um, kept)
    else:
        # Nothing cut: the step is the source's own and is not restated, but a stack kept whole whose source
        # states none says so, since a kept stack at an unstated step cannot be measured in 3-D.
        step = None
        words = ("Z step not recorded in the source"
                 if plan.z_acquired_step_um is None and plan.z_import != "max_projection" else None)
    return z_cost_phrase(plan.z_planes, plan.z_import, shallowest=shallowest, kept=kept,
                         stride=plan.z_plane_stride, n_picked=plan.z_picked, step_um=step, step_reason=words)


def encode_stack(stack: np.ndarray, *, z_step_um: float | None = None,
                 plane_indices: list[int] | None = None) -> bytes:
    """Encode a stack member in memory: the sibling of :func:`encode_tiff` for ``ZYX``.

    A 2-D array, or a 3-D array of one plane with no metadata asked for, returns the bytes
    :func:`encode_tiff` writes for that plane, so a projected or 2-D conversion's archives
    do not change by one byte (the done-marker top-up and Validate's size comparison read
    them). Anything deeper goes through ``pipeline.zstack.write_stack``.
    """
    arr = np.asarray(stack)
    if arr.ndim == 3 and arr.shape[0] == 1 and z_step_um is None and plane_indices is None:
        return encode_tiff(arr[0])
    if arr.ndim == 2:
        return encode_tiff(arr)
    buf = io.BytesIO()
    zstack.write_stack(buf, arr, z_step_um=z_step_um, plane_indices=plane_indices)
    return buf.getvalue()


def worker_groups(n_wells: "int | list[int]",
                  n_workers: int) -> list[list[int]]:
    """Split the wells to convert into *n_workers* disjoint, non-empty groups.

    Takes either a count — ``range(n_wells)``, the whole plate — or an explicit
    list of **well indices**, which is how a subset conversion is expressed.

    Strided rather than contiguous, so a plate whose later wells are heavier
    than its earlier ones does not leave one thread finishing alone. Each group
    is one thread's wells and no two groups share one, which is what lets each
    thread own its archive handles without a lock.
    """
    indices = (list(range(n_wells)) if isinstance(n_wells, int)
               else list(n_wells))
    if not indices or n_workers <= 0:
        return []
    return [g for g in ([indices[j] for j in range(i, len(indices), n_workers)]
                        for i in range(n_workers)) if g]


def subset_note(n_selected: int, n_wells: int) -> str:
    """``"3 of 96 well(s) (subset)"`` when a run covers part of the plate.

    A subset conversion writes a complete, correct dataset that holds a
    fraction of the acquisition, and a plain well count reads identically to a
    plate that only ever had that many wells (CLAUDE.md §7: degraded output
    must never be indistinguishable from good output). Both numbers, always,
    where a whole-plate run prints the count it always did.
    """
    if n_selected >= n_wells:
        return f"{n_wells} well(s)"
    return f"{n_selected} of {n_wells} well(s) (subset)"


def wells_to_convert(well_labels, subset) -> list[int]:
    """The **indices** of the wells a run should write, in plate order.

    Empty *subset* means the whole plate, which is the default and the case
    every caller had before subsets existed.

    Indices, deliberately, and this is the whole reason the helper exists.
    A well's index is what maps it back to its source: well ``i`` takes stage
    positions ``i * fovs`` onward in all three converters. Filtering the label
    *list* would renumber every well after the first one dropped, so a
    conversion of B01 alone would read A01's images and write them under B01's
    name — a complete, correctly named archive of the wrong well, which is the
    failure CLAUDE.md §7 is written against. The mapping therefore stays whole
    and only the set of indices walked changes, which is also why a subset
    cannot alter what any converted well contains.

    Matching is by canonical label, so ``a1`` and ``A01`` name the same well.
    A subset naming a well the plate does not have raises rather than silently
    converting fewer wells than asked for: a run that quietly drops half a
    request looks exactly like one that was asked for half.
    """
    labels = list(well_labels)
    if not subset:
        return list(range(len(labels)))
    wanted = {canonical_well_label(w) or str(w).strip().upper()
              for w in subset}
    wanted.discard("")
    index_of: dict[str, int] = {}
    for i, label in enumerate(labels):
        index_of.setdefault(canonical_well_label(label) or str(label), i)
    missing = sorted(w for w in wanted if w not in index_of)
    if missing:
        raise ValueError(
            f"The wells to convert include {', '.join(missing)}, which this "
            f"source does not hold. It has "
            f"{', '.join(labels[:8])}{' …' if len(labels) > 8 else ''}. "
            f"Clear the selection to convert the whole plate.")
    return sorted(index_of[w] for w in wanted)
