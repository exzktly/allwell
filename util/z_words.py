"""The words the Z-stack work puts on a plane count, a plane list and a stride: written once, here.

Standard library only, and numbers in, text out. Every surface that states "11 Z-planes", "planes 3 to 9" or "every 2nd"
(the converters' readouts and run logs, Analyze, Subset, Validate, Merge Plates, Review) calls these, so one count or one
list is worded one way wherever it is read. A plane here is always a plane *number* (1-based, as a person reads it);
``pipeline.zstack.plane_number`` turns an index into one.

``util/`` is uploaded to a remote worker, which is why these live here and not beside ``pipeline.zstack``: the converters
that log a depth and the code that describes a record both reach them without importing the imaging stack.
"""

from __future__ import annotations

from collections.abc import Iterable


def lower_first(text: str) -> str:
    """*text* with its first letter lower-cased, to continue a sentence (``Plane 6 of 11`` -> ``plane 6 of 11``,
    ``Whole volume (3-D)`` -> ``whole volume (3-D)``: only the first letter moves)."""
    return text[:1].lower() + text[1:]


def ordinal(n: int) -> str:
    """*n* as ``1st``, ``2nd``, ``3rd``, ``4th``, ``11th``, ``21st``: the teens take ``th`` whatever their last digit."""
    suffix = "th" if n % 100 in (11, 12, 13) else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def depth_range(count: int, shallowest: int | None = None) -> str:
    """``11``, or ``9 to 11`` when *shallowest* is given and is not *count* (positions of different depth: *count* is the
    deepest): a depth as a number, for the sentences that carry their own noun."""
    return f"{shallowest} to {count}" if shallowest and shallowest != count else f"{count}"


def planes_phrase(count: int, shallowest: int | None = None) -> str:
    """``11 Z-planes``, ``1 Z-plane``; ``9 to 11 Z-planes`` when *shallowest* is given and is not *count*. The one wording
    for a depth, shared by every tool that states one."""
    if shallowest and shallowest != count:
        return f"{depth_range(count, shallowest)} Z-planes"
    return f"{count} Z-plane" + ("" if count == 1 else "s")


def z_log_note(deepest: int, shallowest: int, keep_planes: bool, depth_text: str | None = None) -> str:
    """The Z clause every converter's run log and readout carries, leading comma included: ``", 11 Z-planes kept"``,
    ``", 3 to 5 Z-planes max-projected"`` (a range when *shallowest* is not *deepest*), or ``""`` for a source of one plane.

    *depth_text* replaces the depth words when the caller states the depths another way (a CZI whose channels differ:
    ``"GFP 11 Z-planes, BF 1"``). It lives here, beside :func:`planes_phrase`, because the CZI reader that writes one
    of its three callers may not import numpy, which ``pipeline.explode_common`` does."""
    if deepest <= 1:
        return ""
    depth = depth_text or planes_phrase(deepest, shallowest)
    return f", {depth}, {'kept' if keep_planes else 'max-projected'}"


def planes_range(first: int, last: int) -> str:
    """``planes 3 to 9`` for the plane numbers *first* to *last*."""
    return f"planes {first} to {last}"


def plane_list(numbers: Iterable[int]) -> str:
    """The plane numbers *numbers* as a person reads them: ``plane 4``, ``planes 3 to 5`` for a run, else ``planes 3, 5, 7``.

    Sorted first, so the words do not depend on the order the numbers came in. A pair that is a run reads ``planes 3 to 4``."""
    ordered = sorted(int(n) for n in numbers)
    if len(ordered) == 1:
        return f"plane {ordered[0]}"
    if ordered == list(range(ordered[0], ordered[-1] + 1)):
        return planes_range(ordered[0], ordered[-1])
    return "planes " + ", ".join(str(n) for n in ordered)
