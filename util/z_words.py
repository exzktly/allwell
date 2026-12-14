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


def step_clause(step, *, sep: str = ", ", unset: str = "") -> str:
    """``, 0.5 µm apart`` for a Z step in micrometres; the *unset* words (after *sep*) when *step* is not a positive number
    (``""`` when none are given). The one wording of a stated Z step, shared by every readout that says one (the input scan, the
    dataset summary, Validate, the Analyze card's folded summary); each passes the separator its sentence needs and, where it
    says so, what it calls a step nobody stated."""
    ok = isinstance(step, (int, float)) and not isinstance(step, bool) and step > 0
    text = f"{step:g} µm apart" if ok else unset
    return f"{sep}{text}" if text else ""


def z_log_note(deepest: int, shallowest: int, keep_planes: bool, depth_text: str | None = None) -> str:
    """The Z clause every converter's run log and readout carries, leading comma included: ``", 11 Z-planes kept"``,
    ``", 3 to 5 Z-planes max-projected"`` (a range when *shallowest* is not *deepest*), or ``""`` for a source of one plane.

    *depth_text* replaces the depth words when the caller states the depths another way (a CZI whose channels differ:
    ``"GFP 11 Z-planes, BF 1"``). It lives here, beside :func:`planes_phrase`, because the CZI reader that writes one
    of its three callers may not import numpy, which ``pipeline.explode_common`` does."""
    if deepest <= 1:
        return ""
    depth = depth_text or planes_phrase(deepest, shallowest)
    return f", {depth} {'kept' if keep_planes else 'max-projected'}"


def z_step_not_recorded(reason: str | None) -> str | None:
    """Pipeline info's ``Z step`` value for a step that is null: ``Not recorded (the source states no Z step)`` when the
    acquisition record says why, ``None`` (the row's own ``not recorded``) when it does not. The reason is the record's
    ``z_step_reason`` word for word, so a person reading the row sees what the importer wrote."""
    return f"Not recorded ({reason})" if reason else None


def planes_range(first: int, last: int) -> str:
    """``planes 3 to 9`` for the plane numbers *first* to *last*."""
    return f"planes {first} to {last}"


#: How many runs and single planes :func:`plane_list` writes before it cuts the list with ``… (11 planes)``.
PLANE_LIST_MAX = 6


def plane_list(numbers: Iterable[int], *, words: bool = True) -> str:
    """The plane numbers *numbers* as a person reads them, by one rule everywhere a sentence lists planes.

    Consecutive planes are a run written with ``to`` and gaps are commas: ``plane 4``, ``planes 3 to 5``, ``planes 3 to 5, 7, 9``,
    ``planes 3, 5, 7``. A pair that is consecutive is a run (``planes 3 to 4``). Sorted first, so the words do not depend on
    the order the numbers came in. More than :data:`PLANE_LIST_MAX` runs and single planes is cut after that many and ends
    ``… (11 planes)``, the count being the planes listed. A plane given twice is listed once, and no planes is ``""`` (with
    or without the words), so a caller never gets a bare ``planes``. ``words=False`` leaves off the leading ``plane`` / ``planes``, for a
    sentence that puts its own noun in front (``6 of 11 planes: 1, 3, 5, 7, 9, 11``)."""
    ordered = sorted({int(n) for n in numbers})
    if not ordered:
        return ""
    items: list[str] = []
    start = previous = None
    for n in ordered + [None]:
        if start is not None and (n is None or n != previous + 1):
            items.append(str(start) if start == previous else f"{start} to {previous}")
            start = None
        if n is not None and start is None:
            start = n
        previous = n
    body = ", ".join(items)
    if len(items) > PLANE_LIST_MAX:
        body = ", ".join(items[:PLANE_LIST_MAX]) + f", \u2026 ({len(ordered)} planes)"
    if not words:
        return body
    return ("plane " if len(ordered) == 1 else "planes ") + body
