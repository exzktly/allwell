"""Which plane of a Z-stack Review shows: what the user chose, and the concrete read it resolves to.

Two types, because they answer different questions.

:class:`ZView` is what the user chose: the frame **as measured** (the default), one plane, or a maximum or a
mean over the file's planes. ``measured`` names no plane at all; which plane a field was measured on is a fact
about that field (a best-focus run picked a different plane in each), so it cannot be stored in the choice.

:class:`ZRead` is the concrete, hashable read the decode door performs: one plane, or a maximum or a mean over
an explicit set of planes (``None`` meaning every plane in the member). It is also the Z element of the decoded
-frame cache's key, so two reads of one member never collide.

:func:`resolve` is the one place a pipeline ``z`` block, a field's quality record and a phase flag become a
:class:`ZRead`. Nothing else in Review reads a ``plane_indices`` list or a best-focus index to decide a plane.

Qt-free; ``review/data`` calls it, so it must import nothing above ``domain``.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import ClassVar, Literal

from pipeline.zstack import middle_plane
from util.z_words import lower_first as _lower_first
from util.z_words import plane_list, z_step_not_recorded

#: The field-record key holding the plane a best-focus run chose for the segmentation channel, and the one reading of
#: it (a boolean is not a plane): both are ``pipeline/field_quality_record.py``'s, re-exported here for the viewers that name them.
from pipeline.field_quality_record import FOCUS_PLANE_KEY, recorded_focus_plane  # noqa: F401
#: The field-record key holding the plane a phase channel took under a reduction.
PHASE_PLANE_KEY = "phase_plane_index"

def is_volume_block(z_block) -> bool:
    """Whether a ``pipeline_info.json`` ``z`` block says the run measured whole volumes (``handling == "volume"``): the one
    reading of that fact for the places that count or label a volume run's cells. ``None`` and a malformed block are not."""
    return isinstance(z_block, dict) and z_block.get("handling") == "volume"


NO_FOCUS_RECORD = "No best-focus plane is recorded for this field."
#: The tail of the chip on a well kept from an earlier version, which measured it at page 0 of its stack.
OLD_WELL_TAIL = "measured by an earlier version"
#: The tail of the chip on a whole-volume run, for a plane and for a projection alike.
VOLUME_TAIL = "measured as a whole volume"
#: Why *As measured* is not a choice of *Show* for a whole volume: its entry is left out and its tooltip says so.
NO_MEASURED_IMAGE = "A whole-volume run has no single measured image; choose a plane or a projection."
#: The sentence under a cell surface's count on a whole-volume dataset, where a tile is the plane its cell is centred on.
VOLUME_TILES_NOTE = "Tiles show each cell's centre plane."


@dataclass(frozen=True)
class ZView:
    """What the user chose to look at along Z. ``ZView.MEASURED`` is the default."""

    kind: Literal["measured", "plane", "max", "mean"]
    plane_index: int | None = None

    MEASURED: ClassVar[ZView]

    def __post_init__(self) -> None:
        if self.kind not in ("measured", "plane", "max", "mean"):
            raise ValueError(f"Unknown Z view {self.kind!r}.")
        if self.kind == "plane":
            if self.plane_index is None:
                raise ValueError("The Z view 'plane' needs a plane index.")
            if self.plane_index < 0:
                raise ValueError(f"A plane index starts at 0, not {self.plane_index}.")
        elif self.plane_index is not None:
            raise ValueError(f"The Z view {self.kind!r} takes no plane index.")


ZView.MEASURED = ZView("measured")


@dataclass(frozen=True)
class ZRead:
    """One concrete read of a member: a plane, or a ``max`` / ``mean`` over ``planes`` (``None``: every plane)."""

    kind: Literal["plane", "max", "mean"]
    plane_index: int | None = None
    planes: tuple[int, ...] | None = None
    #: The indices are the acquisition's (what the run recorded), not pages of the file; the decode door finds each page
    #: through the member's own ``plane_indices``, else *kept* (the dataset's ``z_plane_indices_kept``). A read of a page the
    #: user picked leaves both unset.
    acquisition: bool = False
    kept: tuple[int, ...] | None = None

    def __post_init__(self) -> None:
        if self.kind not in ("plane", "max", "mean"):
            raise ValueError(f"Unknown Z read {self.kind!r}.")
        if self.kind == "plane":
            if self.plane_index is None or self.plane_index < 0:
                raise ValueError("A plane read needs a plane index of 0 or more.")
            if self.planes is not None:
                raise ValueError("A plane read takes no plane set.")
        elif self.plane_index is not None:
            raise ValueError(f"A {self.kind} read takes no plane index.")
        elif self.planes is not None:
            object.__setattr__(self, "planes", tuple(int(p) for p in self.planes))
            if not self.planes:
                raise ValueError(f"A {self.kind} read over no planes reads nothing.")


def needs_field_record(view: ZView, *, z_block: dict, phase: bool) -> bool:
    """Whether :func:`resolve` will read the field's record for this view, so a caller fetches it only then."""
    if view.kind != "measured":
        return False
    handling = (z_block or {}).get("handling")
    return handling == "best_focus" or (phase and handling in ("max", "mean"))


def resolve(view: ZView, *, z_block: dict, field_record: dict | None, phase: bool, well: str) -> ZRead | None:
    """The read that ``view`` means for one field of ``well``, or ``None`` when it cannot be told.

    ``None`` is returned only for a ``measured`` view of a best-focus field that has no record (or a phase
    channel whose record lacks its plane): the caller says so, because falling back to page 0 would show a plane
    the run did not measure and read as the run's own picture.
    """
    if view.kind == "plane":
        return ZRead("plane", view.plane_index)
    if view.kind in ("max", "mean"):
        return ZRead(view.kind)
    block = z_block or {}
    handling = block.get("handling")
    if handling is None or well in (block.get("page0_wells") or []):
        return ZRead("plane", 0)
    if handling == "volume":
        raise NotImplementedError("Review does not yet show a whole-volume run's frame (whole-volume Review is not built yet).")
    record = field_record or {}
    if handling == "plane":
        if block.get("plane_index") is None:
            raise ValueError("The dataset's z block says plane but records no plane_index.")
        return ZRead("plane", int(block["plane_index"]))
    if handling == "best_focus":
        index = record.get(PHASE_PLANE_KEY) if phase else recorded_focus_plane(record)
        return None if index is None else ZRead("plane", int(index))
    if handling in ("max", "mean"):
        if phase:
            index = record.get(PHASE_PLANE_KEY)
            return None if index is None else ZRead("plane", int(index))
        planes = block.get("plane_indices")
        if not planes:
            raise ValueError(f"The dataset's z block says {handling} but records no plane_indices.")
        return ZRead(handling, planes=tuple(int(i) for i in planes))
    raise ValueError(f"Unknown Z handling {handling!r} in the dataset's z block.")


def measured_read(read: ZRead, kept: tuple[int, ...] | None) -> ZRead:
    """*read*, a plane or projection the run recorded, marked as the acquisition's own: every index the run records is an
    acquisition index, so the decode door finds the page holding it (a file a converter cut holds only some planes), through
    the member's own plane list, else *kept*, the dataset's kept planes (``dataset_z(record)["kept"]``). Plane 0 of the
    acquisition is not page 0 of a cut file. The one place a measured read is made: the Review frame, the
    Nanowells tiles and the reference reads all mark theirs here. It lives beside ``ZRead`` so the domain's own
    ``reference_read`` can use it; ``review.data.frame_load`` re-exports it for the viewers."""
    return replace(read, acquisition=True, kept=kept)


def reference_read(z_block: dict | None, depth: int, *, blank: bool, phase: bool,
                   kept: tuple[int, ...] | None = None) -> ZRead | None:
    """The read of one *reference* frame (a blank well's frame, or a plate frame a flat-field is estimated from), made the way
    ``pipeline.io.load_2d_reduced`` reduces it for the run, for a member of *depth* pages.

    *blank* is an empty-well frame, which has no nuclei to be sharp on (``load_2d_reduced(..., blank=True)``); *phase* is the
    phase or brightfield channel's. *kept* is the dataset's kept planes (``dataset_dims.source_planes``), the acquisition's
    index of each page of a cut member. The planes considered are the run's own ``ZSpec(...).planes(depth)``, never a second
    reading of the block, so the two cannot come to disagree. What the run does, and so what this returns:

    * no handling, or a member of one page: page 0;
    * ``plane``: the named plane, for every channel;
    * ``max`` / ``mean`` on a non-phase channel: that reduction over the considered planes;
    * ``volume`` (a whole-volume run) as ``mean``: the run divides every plane by one 2-D field per channel and timepoint, and
      reduces the frames it estimates that field from by the mean of the considered planes, a phase channel by its own sharpest
      plane (``pipeline.empty_well._load_image_source``);
    * ``best_focus`` on a non-phase blank: the middle considered plane (the upper middle when their number is even);
    * everything else is the member's **own sharpest plane**, which no read can name without pixels, so ``None``: a phase
      channel under ``max`` / ``mean`` / ``best_focus``, and a non-blank frame under ``best_focus``. The run chooses
      that plane on the frame's own stack, not the plane it recorded for the field (that was chosen on the segmentation
      channel): ``frame_load.reference_array`` chooses it the same way.

    Raises ``ValueError`` for a request the member cannot meet (a plane or a range past its depth), as the run's own reduction
    does.
    """
    from pipeline.zstack import ZSpec

    block = z_block or {}
    handling = block.get("handling")
    if handling is None:
        return ZRead("plane", 0)
    if depth <= 1:  # one page: there is nothing to choose between, as the run's own read of the member finds
        return ZRead("plane", 0)
    if handling == "volume":
        # A whole-volume run divides every plane by one 2-D field per channel and timepoint, so its reference frames are
        # reduced as ``mean`` reduces them (a phase channel taking its own sharpest plane): pipeline.empty_well._load_image_source.
        block, handling = {**block, "handling": "mean"}, "mean"
    if handling == "plane":
        if block.get("plane_index") is None:
            raise ValueError("The dataset's z block says plane but records no plane_index.")
        return measured_read(ZRead("plane", int(block["plane_index"])), kept)
    if handling not in ("max", "mean", "best_focus"):
        raise ValueError(f"Unknown Z handling {handling!r} in the dataset's z block.")
    if phase or (handling == "best_focus" and not blank):
        return None
    planes = ZSpec.from_block(block).with_kept(kept).planes(depth)
    if not planes:
        raise ValueError("No planes are left to read.")
    if handling == "best_focus":
        return measured_read(ZRead("plane", middle_plane(planes)), kept)
    return measured_read(ZRead(handling, planes=tuple(planes)), kept)


def ragged_text(number: int, channel: str, depth: int) -> str:
    """The placeholder a viewer draws in place of a frame when the shown channel has no plane *number* (1-based, the
    number a person reads): ``(no plane 9 · GFP has 7)``. Channels of one dataset may hold different numbers of planes."""
    return f"(no plane {number} · {channel} has {depth})"


def _subset_text(handling: str, indices: list[int] | None, total: int | None, numbers: tuple[int, ...] | None = None) -> str:
    """``max of 11 planes``, or ``max of planes 3 to 9 of 11`` (1-based) when the run used a run of the stack's planes.
    *indices* are the run's recorded plane indices, which are the acquisition's already (the cut file's pages are found through
    its kept list when the frame is read), so *numbers* does not touch them."""
    if not indices:
        return f"{handling} of {total} planes" if total else handling
    planes = sorted(int(i) for i in indices)
    if total is not None and planes == list(range(int(total))):
        return f"{handling} of {len(planes)} planes"
    first, last = planes[0], planes[-1]
    if planes == list(range(first, last + 1)):
        return f"{handling} of {plane_list(p + 1 for p in planes)}" + (f" of {total}" if total else "")
    return f"{handling} of {len(planes)} of {total} planes" if total else f"{handling} of {len(planes)} planes"


def tiles_note(z_block: dict | None, kept=None, acquired: int | None = None, *, wells) -> str:
    """The sentence under a cell surface's count saying its tiles are the measured image; ``""`` for a 2-D dataset.

    Cell tiles are always as measured (the outline and the measurement belong to that image), so the sentence
    names what the run measured: ``max of 11 planes`` (``max of planes 3 to 9 of 11`` for a subset), each field's
    best-focus plane, or one plane. Wells a run kept from an earlier version (``page0_wells``) were measured on
    plane 1, and the sentence says so: alone for a dataset with no handling, after the handling sentence as
    ``; N wells on plane 1 (earlier version)`` otherwise. A dataset written before the ``z`` block existed gives ``""``, and a whole-volume run says
    :data:`VOLUME_TILES_NOTE` (a tile is the cell's own centre plane). The recorded indices are the acquisition's, so on a dataset a
    converter cut (*kept*, the acquisition index of each page, and *acquired*, its plane count) the planes read against the
    planes acquired: ``max of planes 3 to 9 of 11``, ``plane 5 of 11``. *wells* is the wells with results: only those are
    counted in ``N wells on plane 1`` (:func:`wells_at_page0`), as everywhere else that says it.
    """
    block = z_block or {}
    handling = block.get("handling")
    page0 = len(wells_at_page0(block, wells))
    if handling is None:
        return "Tiles show plane 1 of each stack (measured by an earlier version)." if page0 else ""
    if handling == "volume":
        return VOLUME_TILES_NOTE
    if handling not in ("max", "mean", "best_focus", "plane"):
        return ""
    total = block.get("planes_total")
    if total:
        total = _total_against(int(total), kept, acquired)
    if handling in ("max", "mean"):
        if not block.get("plane_indices") and not total:
            text = "Tiles show the measured image"          # no count recorded: say no more than is known
        else:
            text = f"Tiles show the measured image ({_subset_text(handling, block.get('plane_indices'), total)})"
    elif handling == "best_focus":
        text = "Tiles show the measured image (each field's best-focus plane)"
    else:
        index = block.get("plane_index")
        held = block.get("planes_total")
        text = ("Tiles show the measured image" if index is None or not held
                else f"Tiles show the measured image (plane {int(index) + 1}{f' of {int(total)}' if total else ''})")
    if page0:
        text += f"; {page0_clause(page0)}"
    return text + "."


#: The image stages of the Segmentation page, by the value ``ReviewImageState.image_source`` holds. The Stage control's
#: options and the chip's ``Raw ·`` prefix both read it, so the two cannot name a stage differently.
STAGE_NAMES = {"raw": "Raw", "flatfield": "Flat-field", "corrected": "Corrected"}
#: The stage that needs no mention on the chip: the saved final image a run measured.
DEFAULT_STAGE = "corrected"
#: Why Flat-field and Corrected cannot be chosen while a viewer shows anything but the measured image.
STAGE_LOOK_ONLY_TIP = "Corrected images exist only as measured."
#: Why a control that acts on the measured image is greyed while the view is a plane or a projection.
EDIT_LOOK_ONLY = "Switch Show to As measured to edit."
#: Why the cell tools are greyed under a projection of a whole-volume dataset, where *As measured* does not exist.
EDIT_PROJECTION = "Switch Show to Plane to edit."
BINARY_LOOK_ONLY = "Switch Show to As measured to use the binary mask."
THRESHOLD_LOOK_ONLY = "Switch Show to As measured to set the threshold."


#: What the three look-only reasons say in a whole-volume dataset, where *As measured* does not exist: a plane is the thing to
#: switch to.
_VOLUME_REASONS = {
    EDIT_LOOK_ONLY: EDIT_PROJECTION,
    BINARY_LOOK_ONLY: "Switch Show to Plane to use the binary mask.",
    THRESHOLD_LOOK_ONLY: "Switch Show to Plane to set the threshold.",
}


def look_only_reason(reason: str, *, volume: bool = False) -> str:
    """*reason*, one of the three look-only sentences, as it reads in this dataset: in a whole-volume dataset a projection is
    left by switching to a plane, not to *As measured*, which that dataset has none of."""
    return _VOLUME_REASONS.get(reason, reason) if volume else reason


def is_look_only(view: ZView, *, volume: bool = False) -> bool:
    """Whether *view* is something other than the image the run measured: a plane, or a maximum or a mean, which the
    outlines, the cell values and the editing tools do not belong to.

    In a whole-volume dataset (*volume*) a plane **is** the measured data (the object's slice, solid
    outlines, editable) and only a projection is look-only; there is no *As measured* there."""
    if volume:
        return view.kind in ("max", "mean")
    return view.kind != "measured"


#: The words on the chip, and after a plane's label in a plane list, for a plane the run did not measure.
NOT_MEASURED = "not measured"
NOT_MEASURED_SUFFIX = f" ({NOT_MEASURED})"


def measured_planes(z_block: dict | None, *, field_record: dict | None = None, well: str | None = None) -> frozenset[int] | None:
    """The 0-based indices of the planes (of the file the run read) that the run measured, or ``None`` when the block
    cannot say.

    A ``plane`` run measured its ``plane_index``; a ``max`` or ``mean`` run measured exactly its ``plane_indices`` (the
    planes its range and stride left, not the planes in between); a ``best_focus`` run measured, in each field, the one plane
    that field's record names. With no *field_record* the block cannot say which plane that was, but a best-focus run that
    was given a range or a stride (``plane_indices``) searched only those planes, so for every field the planes outside the list
    were not measured: the set returned is then ``plane_indices`` (the planes the field *could* have been measured on), and ``None``
    when the block lists no planes either. A dataset from before the ``z`` block, and a well
    the run kept from an earlier version (``page0_wells``), were measured on the first page only. ``None`` is "cannot say", never
    "none": a caller that cannot tell must not call a plane unmeasured (§7: undefined is not zero).
    """
    block = z_block or {}
    handling = block.get("handling")
    if handling is None or (well is not None and well in (block.get("page0_wells") or [])):
        return frozenset({0})
    if handling == "plane":
        index = block.get("plane_index")
        return None if index is None else frozenset({int(index)})
    if handling in ("max", "mean"):
        planes = block.get("plane_indices")
        return frozenset(int(i) for i in planes) if planes else None
    if handling == "best_focus":
        index = recorded_focus_plane(field_record)
        if index is not None:
            return frozenset({int(index)})
        planes = block.get("plane_indices")
        return frozenset(int(i) for i in planes) if planes else None
    if handling == "volume":
        planes = block.get("plane_indices")      # the planes the run's range and stride left, every one measured as one object
        return frozenset(int(i) for i in planes) if planes else None
    return None


def volume_default_plane(z_block: dict | None) -> int | None:
    """The plane a whole-volume dataset opens on: the middle of the planes the run measured (the upper middle
    when their number is even, as a blank's is chosen), as an acquisition index; ``None`` when the block lists no
    planes, in which case the viewer opens on its first. Never restored from disk: a plane means nothing on another dataset."""

    block = z_block or {}
    planes = [int(i) for i in block.get("plane_indices") or ()]
    if not planes and block.get("planes_total"):
        planes = list(range(int(block["planes_total"])))
    return middle_plane(planes)


def is_measured_plane(index: int, z_block: dict | None, *, field_record: dict | None = None, well: str | None = None,
                      numbers: tuple[int, ...] | None = None) -> bool:
    """Whether plane *index* (0-based, a page of the file) is one the run measured. The run records the acquisition's
    indices, so a cut file's page is first turned into its acquisition index through *numbers*. ``True`` when the block cannot
    say (:func:`measured_planes`): a plane is called unmeasured only when the run's own record says it was not."""
    planes = measured_planes(z_block, field_record=field_record, well=well)
    if planes is None:
        return True
    from pipeline.zstack import plane_index

    acquisition = plane_index(numbers[int(index)]) if numbers is not None and 0 <= int(index) < len(numbers) else int(index)
    return acquisition in planes


def _refuse_volume() -> None:
    """The one refusal for a whole-volume run, whose Show has three values (whole-volume Review is not built yet)."""
    raise NotImplementedError("Review does not yet say what a whole-volume run measured (whole-volume Review is not built yet).")


def _handling_phrase(handling: str) -> str:
    """A handling's name in the middle of a sentence (``max projection``, ``best-focus plane``): the Analyze card's own words,
    lower-cased at the first letter (``pipeline.zstack_record.handling_phrase``), so a sentence here cannot name a handling
    differently from the card."""
    from pipeline.zstack_record import handling_phrase
    return handling_phrase(handling)


def _number(index, numbers: tuple[int, ...] | None = None) -> int:
    """The number a person reads for 0-based page *index*: the acquisition's own for a file holding only some of the
    acquired planes (*numbers*, ``ZFrame.numbers``), else the file's own from 1."""
    index = int(index)
    if numbers is not None and 0 <= index < len(numbers):
        return int(numbers[index])
    return index + 1


def _block_facts(block: dict | None, well: str | None) -> tuple[str | None, int | None, bool]:
    """``(handling, planes_total, kept_from_page0)`` of a dataset's ``z`` block for one well."""
    block = block or {}
    total = block.get("planes_total")
    page0 = bool(well is not None and well in (block.get("page0_wells") or []))
    return block.get("handling"), (int(total) if total else None), page0


def _planes_total(source_total: int | None, numbers: tuple[int, ...] | None, held_total: int | None, depth: int | None) -> int | None:
    """The plane count a chip, a tuning sentence or a label may print after a plane number.

    The acquired stack's count (*source_total*) when the record states one. When the file's pages are numbered from the
    acquisition (*numbers*) but no acquired count is known (``dataset_dims.source_planes``: timepoints that agree on the kept
    planes and state different depths), ``None``: the run block's count or the page count is the planes *held*, and a plane
    number printed over it (``Plane 7 of 3``) is a false total. Without *numbers* the file's own numbering stands, and the
    run block's count, then the page count, is the total."""
    if source_total:
        return source_total
    if numbers is not None:
        return None
    return held_total or depth


def _total_against(held: int | None, kept, acquired: int | None) -> int | None:
    """The plane count a sentence about a file of *held* planes counts against: *held* when the file is the whole stack, the
    *acquired* count when the file is a cut (*kept*, the acquisition's index of each page, has one per held plane), and
    ``None`` for a cut whose acquired count is unknown (:func:`_planes_total`'s rule, for the surfaces that are not given
    page numbers)."""
    cut = bool(kept) and held is not None and len(kept) == held
    return _planes_total(acquired, tuple(kept) if cut else None, held, None)


def acquired_total(held: int | None, kept, acquired: int | None) -> int | None:
    """The plane count a sentence about a dataset's planes counts against, the Z bar's rule made public for a surface that is
    given no frame: *held* is the planes the dataset's files hold (the run block's ``planes_total``), *kept* and *acquired* the
    acquisition record's kept planes and acquired count (``dataset_dims.source_planes``). The acquired count of a cut, *held*
    for a dataset no cut touched, ``None`` for a cut whose acquired count is unknown: ``plane 10 of 5`` is a false total."""
    return _total_against(held, kept, acquired)


def _of(total: int | None) -> str:
    return f" of {total}" if total else ""


def _plane_index(block: dict) -> int:
    """The plane a ``plane`` run measured; a block that says ``plane`` and records none is malformed, and says so as
    :func:`resolve` does (the chip and the frame must agree: neither guesses a plane)."""
    if block.get("plane_index") is None:
        raise ValueError("The dataset's z block says plane but records no plane_index.")
    return int(block["plane_index"])


def _phase_plane(handling: str | None, record: dict | None) -> int | None:
    return (record or {}).get(PHASE_PLANE_KEY)


def _measured_as(handling: str | None, block: dict, record: dict | None, total: int | None, page0: bool,
                 numbers: tuple[int, ...] | None = None) -> str:
    """What the run measured, as the tail of ``As measured · …``: ``max of 11 planes``, ``best-focus plane 4 of 11``,
    ``plane 6 of 11`` (a ``plane`` run). A well kept from an earlier version never reaches here: :func:`chip_text` words it itself."""
    if handling == "volume":
        _refuse_volume()
    if handling in ("max", "mean"):
        return _subset_text(handling, block.get("plane_indices"), total, numbers)
    if handling == "best_focus":
        index = recorded_focus_plane(record)
        name = _handling_phrase("best_focus")
        return f"{name} not recorded" if index is None else f"{name} {int(index) + 1}{_of(total)}"
    return f"plane {_plane_index(block) + 1}{_of(total)}"


def _measured_on(handling: str | None, block: dict, record: dict | None, page0: bool,
                 numbers: tuple[int, ...] | None = None) -> str:
    """The tail of ``… · measured on …``: ``max projection``, ``mean projection``, ``best-focus plane 4``, ``plane 6``.
    A dataset from before the ``z`` block (``handling`` ``None``) was measured on its first plane, as a kept well was."""
    if page0 or handling is None:
        return f"plane {_number(0, numbers)}"
    if handling == "volume":
        return "a whole volume"
    if handling in ("max", "mean"):
        return _handling_phrase(handling)
    if handling == "best_focus":
        index = recorded_focus_plane(record)
        name = _handling_phrase("best_focus")
        return name if index is None else f"{name} {int(index) + 1}"
    return f"plane {_plane_index(block) + 1}"


def _shown(view: ZView, total: int | None, numbers: tuple[int, ...] | None = None) -> str:
    """What a display view shows, as the head of the chip: ``Plane 6 of 11``, ``Max of 11 planes``, ``Mean of 11 planes``."""
    if view.kind == "plane":
        return f"Plane {_number(view.plane_index, numbers)}{_of(total)}"
    word = "Max" if view.kind == "max" else "Mean"
    return f"{word} of {total} planes" if total else f"{word} projection"


def _where_measured(handling: str | None, block: dict, record: dict | None, numbers: tuple[int, ...] | None) -> str:
    """`` (measured on plane 2)`` / `` (measured on best-focus plane 4)`` after ``not measured`` on a ``plane`` or a
    ``best_focus`` run, which measured one plane and can say which; ``""`` for any other run (a ``max`` or ``mean`` run's cells
    belong to the projection, and a dataset from before the ``z`` block has no handling to name), and for a best-focus field with
    no record, whose plane is not known."""
    if handling == "volume" and block.get("plane_indices"):
        return f" (run used {plane_list(int(i) + 1 for i in block['plane_indices'])})"
    if handling == "plane" and block.get("plane_index") is not None:
        return f" (measured on plane {int(block['plane_index']) + 1})"
    if handling == "best_focus":
        index = recorded_focus_plane(record)
        if index is not None:
            return f" (measured on {_handling_phrase('best_focus')} {int(index) + 1})"
    return ""


def chip_text(view: ZView, *, z_block: dict | None, field_record: dict | None, stage: str | None = None,
              well: str | None = None, phase: bool = False, numbers: tuple[int, ...] | None = None,
              source_total: int | None = None, depth: int | None = None, centre: bool = False) -> str:
    """The words of the chip on a viewer's image: what is shown, and what the run measured.

    ``As measured · max of 11 planes``, ``As measured · best-focus plane 4 of 11``, ``As measured · plane 6 of 11``;
    for a plane or a projection the user chose, ``Plane 6 of 11 · measured on max projection`` and ``Mean of 11 planes ·
    measured on max projection``. A plane the run did not measure reads ``Plane 6 of 11 · not measured``, and on a ``plane``
    or ``best_focus`` run names where its cells are: ``Plane 6 of 11 · not measured (measured on best-focus plane 4)``. *stage*
    is the Stage's name when it is not the default (``Raw``); it leads the chip (``Raw · plane 6 of 11 · measured on max
    projection``). A dataset with no Z handling that is not a stack (2-D) has no chip: ``""``; one from before the work that
    is a stack (*depth* planes in the shown channel) was measured on plane 1, so it reads ``As measured · plane 1 of 11`` and
    ``Plane 6 of 11 · not measured``. *well* names a well the run kept from an earlier version, which was measured on plane 1
    (``page0_wells``). Plane numbers are 1-based, as a person reads them.

    *numbers* and *source_total* are the acquisition's number of each page of a file holding only some of the acquired
    planes, and the acquired stack's plane count (``ZFrame.numbers`` / ``ZFrame.total``), so the chip reads the same planes the
    bar's readout does; without them the pages are numbered from 1 and the total is the block's ``planes_total``.

    *phase* is for a phase channel: under *As measured* of a ``max``, ``mean`` or ``best_focus`` run it was drawn on one
    plane (``phase_plane_index``), which the chip names as ``Plane 4 of 11 \u00b7 phase channel's best-focus plane``; a
    plane or projection the user chose is the same on every channel.

    A plane or a projection of a whole-volume run is answered (``Plane 3 of 5 · measured as a whole volume``; *centre* marks the
    plane as the one a cell's tile is centred on, ``Centre plane 3 of 5 · measured as a whole volume``); only *As measured*
    raises ``NotImplementedError`` for one, as :func:`resolve` does (a volume has no single measured image), and ``ValueError``
    for a block :func:`resolve` refuses (a ``plane`` run with no ``plane_index``).
    """
    handling, total, page0 = _block_facts(z_block, well)
    total = _planes_total(source_total, numbers, total, int(depth) if depth and handling is None else None)
    block = z_block or {}
    unmeasured = (view.kind == "plane" and not is_measured_plane(view.plane_index, block, field_record=field_record, well=well,
                                                                numbers=numbers))
    stacked_legacy = handling is None and not page0 and (depth or 0) > 1       # measured on its first page, whatever Show says
    if handling is None and not page0 and not stacked_legacy and not unmeasured:
        return ""
    if unmeasured:
        text = f"{_shown(view, total, numbers)} \u00b7 {NOT_MEASURED}{_where_measured(handling, block, field_record, numbers)}"
    elif handling == "volume" and view.kind != "measured":
        head = _shown(view, total, numbers)
        if centre and view.kind == "plane":
            head = f"Centre {_lower_first(head)}"
        text = f"{head} \u00b7 {VOLUME_TAIL}"        # a plane is the measured data; a projection is its look
    elif page0 and not is_look_only(view):
        text = f"Plane {_number(0, numbers)}{_of(total)} \u00b7 {OLD_WELL_TAIL}"       # kept from an earlier version, which read page 0
    elif stacked_legacy and not is_look_only(view):
        text = f"As measured \u00b7 plane {_number(0, numbers)}{_of(total)}"       # its plane 1 is the only plane it measured
    elif phase and not is_look_only(view) and handling in ("max", "mean", "best_focus"):
        index = _phase_plane(handling, field_record)
        text = ("Phase channel's plane not recorded" if index is None
                else f"Plane {int(index) + 1}{_of(total)} \u00b7 phase channel's best-focus plane")
    elif is_look_only(view):
        text = f"{_shown(view, total, numbers)} \u00b7 measured on {_measured_on(handling, block, field_record, page0, numbers)}"
    else:
        text = f"As measured \u00b7 {_measured_as(handling, block, field_record, total, page0, numbers)}"
    if stage:
        text = f"{stage} \u00b7 {_lower_first(text)}"
    return text


def tuning_text(view: ZView, *, z_block: dict | None, field_record: dict | None, well: str | None = None,
                numbers: tuple[int, ...] | None = None, source_total: int | None = None, depth: int | None = None) -> str:
    """The Playground's statement that its live correction and segmentation run on a frame the run did not measure:
    ``Tuning on plane 6 of 11; the run measured on max projection.``. ``""`` under *As measured*,
    where the Playground tunes on what the run measured, and for a dataset with no Z handling that is not a stack (2-D),
    which has nothing to say. The arguments are :func:`chip_text`'s, and the two sentences name the same planes."""
    if not is_look_only(view):
        return ""
    handling, total, page0 = _block_facts(z_block, well)
    if handling is None and not page0 and (depth or 0) <= 1:
        return ""
    total = _planes_total(source_total, numbers, total, int(depth) if depth and handling is None else None)
    shown = _shown(view, total, numbers)
    return f"Tuning on {_lower_first(shown)}; the run measured on {_measured_on(handling, z_block or {}, field_record, page0, numbers)}."


def loose_chip_text(view: ZView, depth: int) -> str:
    """The chip on a loose stack file, which has no run: ``Max of 11 planes · loose file, not measured``. A loose file opens as its
    max projection whatever *view* says (*As measured* does not exist for it), so *As measured* reads as the max."""
    shown = ZView("max") if view.kind == "measured" else view
    return f"{_shown(shown, depth)} \u00b7 loose file, not measured"


def loose_tuning_text(view: ZView, depth: int) -> str:
    """The Playground's status sentence for a plane or projection of a loose stack: ``Tuning on plane 6 of 11; a loose file has
    no run.`` ``""`` for a file's default view (its max projection), which is what it opens as."""
    if view.kind in ("measured", "max"):
        return ""
    shown = _shown(view, depth)
    return f"Tuning on {_lower_first(shown)}; a loose file has no run."


def label_token(view: ZView, *, z_block: dict | None, field_record: dict | None, well: str | None = None,
                phase: bool = False, numbers: tuple[int, ...] | None = None, source_total: int | None = None,
                depth: int | None = None, centre: bool = False) -> str:
    """The token an image's identity label ends with: ``Z:max``, ``Z:mean``, ``Z:6/11``, ``Z:focus 4/11``.

    Under *As measured* it is the run's handling (``Z:focus 4/11`` for a best-focus run, the plane that field was
    measured on); under a plane or a projection it is that view. ``""`` for a dataset with no Z handling that is not a stack,
    so an unmarked image only ever means no stack. A stack from before the ``z`` block (no handling, *depth* planes in the
    shown channel, more than one) was measured on its first plane, so it is labelled as a stack: ``Z:1/11`` under *As
    measured*, ``Z:6/11`` for plane 6, ``Z:max`` for a projection, as :func:`chip_text` reads ``As measured · plane 1 of 11``.
    Raises ``NotImplementedError`` for a whole-volume run. *numbers* and *source_total* are the acquisition's numbering of a
    cut file, as for :func:`chip_text`: the first page of source planes 3 to 9 of 11 is ``Z:3/11``, and with no acquired
    total known the token carries no total (``Z:3``). *centre* marks a plane view as the plane a cell tile is centred on (a
    whole-volume tile): ``Z:center 6/11``."""
    handling, total, page0 = _block_facts(z_block, well)
    stacked_legacy = handling is None and not page0 and (depth or 0) > 1
    total = _planes_total(source_total, numbers, total, int(depth) if stacked_legacy else None)
    if handling is None and not page0 and not stacked_legacy:
        return ""
    block = z_block or {}
    if view.kind == "plane":
        return f"Z:{'center ' if centre else ''}{_number(view.plane_index, numbers)}{'/' + str(total) if total else ''}"
    if view.kind in ("max", "mean"):
        return f"Z:{view.kind}"
    if page0 or stacked_legacy:
        return f"Z:{_number(0, numbers)}{'/' + str(total) if total else ''}"
    if phase and handling in ("max", "mean", "best_focus"):
        index = _phase_plane(handling, field_record)       # one plane was drawn: the token names it, never "Z:max"
        # No plane recorded for this phase field: "Z:focus", as its segmentation-channel twin reads without a record.
        return "Z:focus" if index is None else f"Z:{int(index) + 1}{'/' + str(total) if total else ''}"
    if handling == "volume":
        raise NotImplementedError("Review does not yet label a whole-volume run's frame (whole-volume Review is not built yet).")
    if handling in ("max", "mean"):
        return f"Z:{handling}"
    if handling == "best_focus":
        index = recorded_focus_plane(field_record)
        return "Z:focus" if index is None else f"Z:focus {int(index) + 1}{'/' + str(total) if total else ''}"
    return f"Z:{_plane_index(block) + 1}{'/' + str(total) if total else ''}"


def nanowell_z_sentence(z_block: dict | None, channel: str, acquisition: dict | None = None, *, wells) -> str:
    """What a Nanowells image or figure is of along Z: where the wells were located and what *channel* was measured on, e.g.
    ``Wells located on each tile's best-focus phase plane; GFP measured on max projection (11 planes).``; ``""`` for a 2-D
    dataset and one written before the ``z`` block.

    The measured clause is the plot line's (:func:`measured_on_sentence`, which is Pipeline info's ``Measured on`` row with
    its plane count), given *acquisition* (the dataset's acquisition record) so a dataset a converter cut counts against
    the planes acquired; the located clause is Pipeline info's (:data:`LOCATED_ON_WORDS`), the rule of every handling. With
    no *channel* (the phase image) the sentence says only where the wells were located. Wells a run kept from an earlier
    version (``page0_wells``) were located and measured on plane 1, which is said after the sentence as :func:`tiles_note`
    says it, ``; 2 wells on plane 1 (earlier version)`` (the wells with results, *wells*); a dataset with no handling and such wells says only that.
    """
    block = z_block if isinstance(z_block, dict) else {}
    handling = block.get("handling")
    page0 = len(wells_at_page0(block, wells))
    if handling is None:
        return "Wells shown on plane 1 of each stack (measured by an earlier version)." if page0 else ""
    located = f"Wells located on {LOCATED_ON_WORDS}"
    if channel:
        measured = measured_on_sentence(block, acquisition).removeprefix("Measured on: ")
        text = f"{located}; {channel} measured on {measured}" if measured else located
    else:
        text = located
    if page0:
        text += f"; {page0_clause(page0)}"
    return text + "."


#: The chip's first half on the Nanowells page: what the wells were located on, whatever the page shows.
NANOWELL_LOCATED_CHIP = "Located on phase, best-focus plane"


def nanowell_chip_text(view: ZView, z_block: dict | None, channel: str, *, numbers: tuple[int, ...] | None = None,
                       source_total: int | None = None, depth: int | None = None) -> str:
    """The chip over the Nanowells page's full-resolution image: what the wells were located on, and what the page shows.

    ``Located on phase, best-focus plane · showing GFP, plane 6 of 11`` for a plane the user chose, and
    ``Located on phase, best-focus plane · showing GFP, max of 11 planes`` for a projection;
    ``Located on phase, best-focus plane · showing GFP as measured (max of 11 planes)`` under *As measured*, where the words
    in brackets are what the run measured the channel on (:func:`_measured_as`'s, except a best-focus run's ``each tile's
    best-focus plane``). The phase image is ``phase``, and as measured it is the plane each tile was located on
    (``as measured (best-focus plane)``).

    A dataset with no Z handling is a stack only when its tiles are (*depth* pages): it was measured on its first plane, so
    the chip is :func:`chip_text`'s (``As measured · plane 1 of 11``), with no ``Located on`` words, which would be untrue
    of it. With none of those it is ``""``, so a 2-D dataset has no chip.

    *numbers* and *source_total* are the acquisition's number of each page of a file a converter cut and the acquired
    stack's plane count, as for :func:`chip_text`, so a plane reads the number the bar's readout reads. Raises
    ``NotImplementedError`` for *As measured* of a whole-volume run only, as :func:`chip_text` does (a volume has no single
    measured image, and the page never holds that view there), and ``ValueError`` for a ``plane`` run with no ``plane_index``.
    A plane or a projection of a whole-volume run is a look of the measured volume and ends in :func:`chip_text`'s own words
    (``Located on phase, best-focus plane · showing GFP, plane 3 of 5 · measured as a whole volume``)."""
    block = z_block if isinstance(z_block, dict) else {}
    handling, total, _page0 = _block_facts(block, None)
    total = _planes_total(source_total, numbers, total, None)      # a cut file of unknown acquired depth has no total
    if handling is None:
        if (depth or 0) <= 1:
            return ""
        return chip_text(view, z_block=block, field_record=None, numbers=numbers, source_total=source_total, depth=depth)
    if handling == "volume" and view.kind == "measured":
        _refuse_volume()
    shown_channel = channel or "phase"
    if handling == "volume":
        volume_chip = chip_text(view, z_block=block, field_record=None, numbers=numbers, source_total=source_total, depth=depth)
        showing = f"{shown_channel}, {_lower_first(volume_chip)}"
    elif view.kind != "measured":
        showing = f"{shown_channel}, {_lower_first(_shown(view, total, numbers))}"
    elif not channel:
        showing = f"{shown_channel} as measured (best-focus plane)"
    elif handling == "best_focus":
        showing = f"{shown_channel} as measured (each tile's best-focus plane)"
    else:
        showing = f"{shown_channel} as measured ({_measured_as(handling, block, None, total, False, numbers)})"
    return f"{NANOWELL_LOCATED_CHIP} \u00b7 showing {showing}"


def page0_clause(n: int) -> str:
    """``1 well on plane 1 (earlier version)`` / ``12 wells on plane 1 (earlier version)``: the one wording of the clause that
    says how many wells an earlier version measured at page 0. The count is :func:`wells_at_page0` everywhere: the wells with
    results the block lists (Pipeline info, the Plotting band, the plot note, the tiles note and the Nanowells sentence)."""
    return f"{n} {'well' if n == 1 else 'wells'} on plane 1 (earlier version)"


def wells_at_page0(z_block: dict | None, wells_with_results) -> tuple[str, ...]:
    """The wells with results that the ``z`` block lists in ``page0_wells``, sorted: the one count of the wells an earlier
    version measured at page 0. A name left in the list for a well that is not loaded is not a well the user can see, so it
    is not counted; ``()`` when the wells are not known."""
    loaded = {str(w) for w in wells_with_results or ()}
    listed = {str(w) for w in ((z_block or {}).get("page0_wells") or ())}
    return tuple(sorted(loaded & listed))


def mixed_wells(z_block: dict | None, wells_with_results) -> tuple[str, ...]:
    """The wells an earlier version measured at page 0, when the dataset also holds wells it did not.

    A well counts only when it has results (a name left in ``page0_wells`` for a well that is not loaded is not a well
    the user can see), and the dataset is *mixed* only when at least one other well with results is not page-0.
    ``()`` for an all-page-0 dataset, a dataset with none, one with no ``z`` block, and one whose ``handling`` is ``None`` (the
    rest of its wells were page 0 too, so there are not two ways). Sorted.
    """
    if not (z_block or {}).get("handling"):
        return ()        # a run with no handling measured every well at page 0: nothing to tell apart
    loaded = {str(w) for w in wells_with_results or ()}
    old = wells_at_page0(z_block, loaded)
    return old if old and (loaded - set(old)) else ()


def mixed_sentence(n_old: int, n_total: int, handling_words: str) -> str:
    """The notice on Home for a mixed dataset, ``handling_words`` being what the rest were measured on."""
    return (f"{n_old} of {n_total} wells were measured on plane 1 by an earlier version; the rest on {handling_words}. "
            "To re-measure them, run again with Redo it.")


def rest_handling_words(z_block: dict | None) -> str:
    """What the dataset's other wells were measured on, lower-cased for the middle of a sentence (``max projection``)."""
    from pipeline.zstack_record import setting_words, z_setting
    return _lower_first(setting_words(z_setting(block=z_block or {})))


def measured_on_sentence(z_block: dict | None, acquisition: dict | None, wells=None) -> str:
    """``Measured on: max projection (11 planes)`` — what a plot says about the Z handling of the data it draws; ``""`` for a
    2-D dataset, a legacy one and any whose handling is not recorded (nothing is said rather than a guess).

    The words are Pipeline info's ``Measured on`` row (:func:`pipeline_info_z_rows`, lower-cased for the middle of a
    sentence), so the two surfaces cannot name a handling differently; the count of planes follows in brackets:
    ``(11 planes)`` for every plane (``(1 plane)`` for a stack of one), ``(planes 3, 5, 7 of 11)`` for a subset
    (``(plane 4 of 11)`` for a subset of one; a best-focus run over part of the stack reads the same way), ``plane 6 of 11`` for one plane, and
    ``best-focus plane of each field (11 planes)`` for a best-focus run. A value that already carries its own bracket
    (``max projection at import (11 planes)``, ``Plane 1 (earlier version)``) gets no second one. Every surface that states
    it (the Plotting band, the note saved with a plot) calls this one function, so a clause appended to the sentence
    appears on all of them at once.
    """
    block = z_block if isinstance(z_block, dict) else {}
    rows = dict(pipeline_info_z_rows(block, acquisition, wells=wells))
    value = rows.get("Measured on")
    if not value:
        return ""
    from pipeline.zstack import plane_number
    from pipeline.zstack_record import HANDLING_WORDS
    from util.acquisition_record import dataset_z
    imported = dataset_z(acquisition)
    words, sep, mixed = str(value).partition(MIXED_CLAUSE_SEP)    # a mixed dataset's clause is appended after the count
    words = words.partition(" \u00b7 ")[0]       # the sentence counts its planes itself, so the row's range and stride are not said twice
    handling = block.get("handling")
    if handling == "plane" and words.startswith(HANDLING_WORDS["plane"]) and block.get("plane_index") is not None:
        words = f"plane {plane_number(block['plane_index'])}"       # the sentence's own form: ``plane 6 of 11``
    words = words[0].lower() + words[1:]
    total = rows.get("Z planes")
    if isinstance(total, str):          # a cut dataset's "7 of 11": the planes acquired are what the sentence counts against
        total = int(total.rsplit(" ", 1)[-1])
    elif total:
        total = _total_against(int(total), imported["kept"], None)     # a cut of unknown acquired depth: no total
    used = _planes_used(block, handling, _all_page0(block, wells), imported["kept"], imported.get("z_planes"))
    if handling == "plane" and total and "(" not in words:
        words = f"{words} of {int(total)}"
    elif handling == "best_focus":
        words += " of each field"
    if "(" in words or (handling == "plane" and total):
        pass
    elif used and str(used).startswith("all ") and " of " in str(used):
        words += f" ({str(used)[4:]} planes)"     # a cut dataset: every plane the file holds, counted against the acquisition's
    elif used and not str(used).startswith("all"):
        # A run over part of the stack: its plane numbers, ``planes 3, 4, 5 of 11`` (``plane 4 of 11`` for one).
        words += f" ({'plane' if len(block.get('plane_indices') or ()) == 1 else 'planes'} {used})"
    elif total:
        words += f" ({int(total)} {'plane' if int(total) == 1 else 'planes'})"
    return f"Measured on: {words}{sep}{mixed}"


# ── Home ▸ Pipeline info: the Z rows ──────────────────────────────────────────────────────────────────────────────
#: What the Pipeline info row ``Nanowells located on`` says when the grid record carries the phase best-focus rule.
LOCATED_ON_WORDS = "each tile's best-focus phase plane"


def _all_page0(block: dict, wells) -> bool:
    """Whether every well with results was kept at page 0 of its stack (``page0_wells`` covers ``wells``).

    ``False`` when the wells are not known or none has results: coverage cannot be decided against nothing."""
    loaded = {str(w) for w in wells or ()}
    listed = {str(w) for w in (block.get("page0_wells") or ())}
    return bool(loaded) and loaded <= listed


def _planes_used(block: dict, handling: str | None, all_page0: bool = False, kept: list | None = None,
                 acquired: int | None = None) -> str | None:
    """``3, 5, 7, 9 of 11`` (plane numbers, never the 0-based indices the record stores), ``all 11`` when every plane,
    ``1 of 11`` when every well was kept at page 0 whatever the handling, ``None`` when the run took no handling or the
    block records no planes. The recorded indices are the acquisition's, so on a dataset a converter cut (*kept*, the
    acquisition's index of each page, and *acquired*, its plane count) they read against the planes acquired:
    ``4, 5, 6, 7, 8 of 11``, ``all 7 of 11`` for every plane the file holds."""
    from pipeline.zstack import plane_number
    total = block.get("planes_total")
    total = int(total) if total else None
    cut = bool(kept) and total is not None and len(kept) == total and bool(acquired)
    of = _total_against(total, kept, acquired)         # the acquired count of a cut, None when it is not known
    if all_page0:
        return f"1 of {of}" if of else "1"
    indices = block.get("plane_indices")
    if handling is None or not indices:
        return None
    planes = sorted(int(i) for i in indices)
    if cut and planes == sorted(int(i) for i in kept):
        return f"all {total} of {of}" if of else f"all {total}"
    if not cut and total is not None and planes == list(range(total)):
        return f"all {total}"
    shown = plane_list((plane_number(i) for i in planes), words=False)
    return f"{shown} of {of}" if of else shown


#: What joins the handling's words to the count of old wells in a mixed dataset's ``Measured on`` row.
MIXED_CLAUSE_SEP = "; "


def mixed_clause(z_block: dict | None, wells) -> str:
    """``12 wells on plane 1 (earlier version)`` for a dataset measured two ways (:func:`mixed_wells`), ``""`` otherwise.

    The one place the clause is worded: Pipeline info's ``Measured on`` row carries it after the handling, and the Plotting
    band's line and the saved-plot note, built from that row, carry it too."""
    n = len(mixed_wells(z_block, wells))
    return page0_clause(n) if n else ""


def pipeline_info_z_rows(z_block: dict | None, acquisition: dict | None, grids=None,
                         wells=None, execution: dict | None = None, engine: str | None = None) -> list[tuple[str, object]]:
    """The Z rows of Home's Pipeline info, ``(name, value)``, a ``None`` value being ``not recorded``.

    ``Z planes``, ``Measured on`` (the one line Home's run summary shows too, :func:`pipeline.zstack_record.measured_on_words`) and
    ``Z step`` always; ``Nanowells located on`` only when a grid block
    carries the rule that locates each tile on its phase best-focus plane. *z_block* is ``pipeline_info["z"]`` (``None``
    for a dataset written before the block existed, which reads ``Z planes: not recorded`` and never ``1``);
    *acquisition* is the dataset's acquisition record (the import's ``z_import`` and ``z_planes`` are per timepoint
    there; a dataset the converter projected, which has no ``z`` block, shows the acquired plane count from it);
    *grids* is an iterable of the nanowell grid records' timepoint blocks, read only until one carries the rule;
    *wells* is the wells with results, against which ``page0_wells`` is decided to cover the dataset or not; *execution* is the
    sidecar's ``execution_options``, which names the handling when the ``z`` block does not (as Home's receipt reads it).
    ``Z step`` is the run's own record only: a run that recorded none reads ``not recorded``, followed by the acquisition
    record's reason for a null step when it states one (``Not recorded (the source states no Z step)``). A projected
    stack states no reason (it stores one plane, so no spacing is owed) and reads plain ``not recorded``.
    Each of the run's ``fallbacks`` adds a ``Volume segmentation`` row holding the sentence the run's log said for it
    (:func:`pipeline.zstack_volume.fallback_sentence`, worded for *engine*, the sidecar's ``segmentation_method``), so a
    3-D run that fell back to linking the planes never reads like one that asked for it.
    """
    block = z_block if isinstance(z_block, dict) else {}
    handling = block.get("handling")
    from util.acquisition_record import dataset_z, dataset_z_step_reason
    imported = dataset_z(acquisition)
    total = block.get("planes_total")
    if total:
        planes = int(total)
    elif handling is None and imported.get("z_import") == "max_projection" and imported.get("z_planes"):
        planes = int(imported["z_planes"])        # the converter collapsed the stacks: the acquired count, not the 1 the run saw
    else:
        planes = None
    all_page0 = _all_page0(block, wells)
    step = block.get("z_step_um")
    kept = imported["kept"]
    cut = bool(kept) and planes is not None and len(kept) == planes and bool(imported.get("z_planes"))
    from pipeline.zstack_record import measured_on_words
    measured_on = measured_on_words(block, execution, import_state=imported, all_page0=all_page0)
    clause = mixed_clause(block, wells)
    if measured_on and clause:
        measured_on = f"{measured_on}{MIXED_CLAUSE_SEP}{clause}"
    rows: list[tuple[str, object]] = [
        ("Z planes", f"{planes} of {int(imported['z_planes'])}" if cut else planes),
        ("Measured on", measured_on),
        ("Z step", z_step_not_recorded(dataset_z_step_reason(acquisition)) if step is None else f"{float(step):g} µm"),
    ]
    if grids is not None:
        from pipeline.nanowell_tiles import GEOMETRY_IMAGE_KEY, GEOMETRY_PHASE_BEST_FOCUS
        if any(isinstance(g, dict) and g.get(GEOMETRY_IMAGE_KEY) == GEOMETRY_PHASE_BEST_FOCUS for g in grids):
            rows.append(("Nanowells located on", LOCATED_ON_WORDS))
    fallbacks = [f for f in (block.get("fallbacks") or []) if isinstance(f, dict)]
    if fallbacks:
        from pipeline.zstack_volume import fallback_sentence
        rows.extend(("Volume segmentation", fallback_sentence(f, engine)) for f in fallbacks)
    return rows


# ── the words of editing a whole-volume dataset's cells ────────────────────────────────────────

def edit_notice(plane: int, planes: int | None) -> str:
    """What Segmentation says while its cell tools are armed on plane number *plane* (1-based, as a person reads it) of a
    whole-volume dataset: ``Editing plane 6 of 11. A cell here is one object through its planes.`` *planes* is the acquired
    stack's plane count, ``None`` when the record states none (the sentence then drops its ``of``)."""
    return f"Editing plane {int(plane)}{_of(planes)}. A cell here is one object through its planes."


def delete_notice(first: int, last: int) -> str:
    """What deleting a cell of a whole-volume dataset says: ``Delete removes the cell from every plane (4 to 8).`` *first*
    and *last* are the plane **numbers** of the first and last plane the cell's voxels occupy, read from the label stack."""
    span = f"{int(first)}" if int(first) == int(last) else f"{int(first)} to {int(last)}"
    return f"Delete removes the cell from every plane ({span})."


def reshaped_notice(cell: int, plane: int) -> str:
    """What a pixel edit to a whole-volume dataset's cell says once it has landed: ``Cell 41 reshaped on plane 6. Volume and Z
    extent re-measured.`` (*plane* is a number). The re-measure it promises is the Tracking editor's, once volume and tracking
    can meet; until then nothing says this sentence."""
    return f"Cell {int(cell)} reshaped on plane {int(plane)}. Volume and Z extent re-measured."


def split_refusal(cell: int) -> str:
    """Why an erase that would cut a cell in two along Z is refused (``review.domain.mask_edits.split_check``)."""
    return f"This would split cell {int(cell)} into two objects. Erase it on every plane, or delete it."
