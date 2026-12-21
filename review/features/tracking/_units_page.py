"""What the page's wells are shown in, decided once for every view: hours or frames, micrometres or pixels.

Qt-free. A figure or a table has one label for a quantity, so a unit is the page's only when it is true of every well the
view draws: **hours only when every usable well has hours, and micrometres only when every usable well has a pixel
size**. One well without an interval puts the whole view in frames, and one without a pixel size puts it in pixels; never
"any". The Traces and Divisions captions (``controller._hours_known``), the Motility and Table views (:func:`page_units`)
and the boxes' labels (``_page_reads.TrackingReads.interval_hours``) all ask here, so they cannot disagree about a mixed
selection.
"""

from __future__ import annotations

from dataclasses import replace


def _usable(wells) -> list:
    return [w for w in wells if w.status.kind == "usable"]


def hours_known(wells) -> bool:
    """Whether every usable well of *wells* (an iterable of ``WellData``) has hours; true when none is usable."""
    return all(w.hours is not None for w in _usable(wells))


def um_known(wells) -> bool:
    """Whether there is a usable well among *wells* and every usable well has a pixel size."""
    usable = _usable(wells)
    return bool(usable) and all(w.units.um_per_px is not None for w in usable)


def page_notes(wells) -> tuple[str, ...]:
    """What the page says of its usable *wells* (an iterable of ``WellData``) because they are whole-volume runs: each well's
    ``Units.z_notes``, each sentence once, in the order the wells come. Empty for a 2-D dataset, whose page says nothing more."""
    return tuple(dict.fromkeys(note for w in _usable(wells) for note in w.units.z_notes))


def page_units(wells: dict, *, in_hours: bool | None = None) -> dict:
    """``{well: Units}`` for *wells* (``{well: WellData}``) as one view shows them.

    Each well keeps its own pixel size and interval where the page is in micrometres and hours, and loses it where the
    page is in pixels and frames, so the label over a column is true of every value under it. *in_hours* is
    :func:`hours_known` of *wells* unless the caller has already decided.
    """
    hours = hours_known(wells.values()) if in_hours is None else in_hours
    use_um = um_known(wells.values())
    out = {}
    for well, wd in wells.items():
        u = wd.units
        per_frame = u.hours_per_frame if hours else None
        out[well] = replace(u, um_per_px=u.um_per_px if use_um else None, hours_per_frame=per_frame,
                            um_per_plane_index=u.um_per_plane_index if use_um else None,
                            length="µm" if use_um else "px", time="h" if per_frame is not None else "frame")
    return out
