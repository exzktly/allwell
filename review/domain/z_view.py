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

from dataclasses import dataclass
from typing import ClassVar, Literal

#: The field-record key holding the plane a best-focus run chose for the segmentation channel (§10.1).
#: Moves to ``pipeline/field_quality_record.py`` when row P3 lands; this module then imports it from there.
FOCUS_PLANE_KEY = "best_focus_plane_index"
#: The field-record key holding the plane a phase channel took under a reduction.
PHASE_PLANE_KEY = "phase_plane_index"

NO_FOCUS_RECORD = "No best-focus plane is recorded for this field."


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
        raise NotImplementedError("Review does not yet show a whole-volume run's frame (the V rows of the Z-stack tracker).")
    record = field_record or {}
    if handling == "plane":
        if block.get("plane_index") is None:
            raise ValueError("The dataset's z block says plane but records no plane_index.")
        return ZRead("plane", int(block["plane_index"]))
    if handling == "best_focus":
        index = record.get(PHASE_PLANE_KEY if phase else FOCUS_PLANE_KEY)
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


def ragged_text(number: int, channel: str, depth: int) -> str:
    """The placeholder a viewer draws in place of a frame when the shown channel has no plane *number* (1-based, the
    number a person reads): ``(no plane 9 · GFP has 7)``. Channels of one dataset may hold different numbers of planes."""
    return f"(no plane {number} · {channel} has {depth})"


def _subset_text(handling: str, indices: list[int] | None, total: int | None) -> str:
    """``max of 11 planes``, or ``max of planes 3–9 of 11`` (1-based) when the run used a run of the stack's planes."""
    if not indices:
        return f"{handling} of {total} planes" if total else handling
    planes = sorted(int(i) for i in indices)
    if total is not None and planes == list(range(int(total))):
        return f"{handling} of {len(planes)} planes"
    first, last = planes[0], planes[-1]
    if planes == list(range(first, last + 1)):
        span = f"plane {first + 1}" if first == last else f"planes {first + 1}\u2013{last + 1}"
        return f"{handling} of {span}" + (f" of {total}" if total else "")
    return f"{handling} of {len(planes)} of {total} planes" if total else f"{handling} of {len(planes)} planes"


def tiles_note(z_block: dict | None) -> str:
    """The sentence under a cell surface's count saying its tiles are the measured image; ``""`` for a 2-D dataset.

    Cell tiles are always as measured (the outline and the measurement belong to that image), so the sentence
    names what the run measured: ``max of 11 planes`` (``max of planes 3\u20139 of 11`` for a subset), each field's
    best-focus plane, or one plane. Wells a run kept from an earlier version (``page0_wells``) were measured on
    plane 1, and the sentence says so: alone for a dataset with no handling, after the handling sentence as
    ``; N wells on plane 1 (earlier version)`` otherwise. A dataset written before the ``z`` block existed and a
    whole-volume run (whose tiles are a later row's) give ``""``.
    """
    block = z_block or {}
    handling = block.get("handling")
    page0 = len(block.get("page0_wells") or [])
    if handling is None:
        return "Tiles show plane 1 of each stack (measured by an earlier version)." if page0 else ""
    if handling not in ("max", "mean", "best_focus", "plane"):
        return ""
    total = block.get("planes_total")
    if handling in ("max", "mean"):
        if not block.get("plane_indices") and not total:
            text = "Tiles show the measured image"          # no count recorded: say no more than is known
        else:
            text = f"Tiles show the measured image ({_subset_text(handling, block.get('plane_indices'), total)})"
    elif handling == "best_focus":
        text = "Tiles show the measured image (each field's best-focus plane)"
    else:
        index = block.get("plane_index")
        text = ("Tiles show the measured image" if index is None or not total
                else f"Tiles show the measured image (plane {int(index) + 1} of {int(total)})")
    if page0:
        text += f"; {page0} {'well' if page0 == 1 else 'wells'} on plane 1 (earlier version)"
    return text + "."
