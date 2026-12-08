"""What a page that shows the dataset's cells says about the saved mask edits (tracker row M3, decision D11).

Registered by ``review.features.registry._register_mask_source`` (only with the Tracking feature) as the notice
source of ``review.data.mask_source``; ``review.core.plot_style.apply_export_style_to_current``, which every plot's
redraw ends with, draws the sentence on the figure beside the Group-by notice. The edited cells reach every page
through the cache projector (``_mask_projector``), so the figure that counts them says so: a removed cell is not in
it, a reshaped cell's numbers were measured in its new outline, a created cell is a row. When the raw frames needed to
measure them are not on this machine (``in/<WELL>.zip`` absent) the edited cells' measurements are ``NaN``, and the
sentence says that and why, never leaving a figure that reads as complete.

The notice reads only plans the projector has already built (``built_plan``): it reads no image and starts no
measurement, so a redraw stays cheap. It speaks of every well of the dataset that has an applied edit, not only the
wells one figure draws: a figure does not tell this module which wells it holds, and a notice naming a well that is
not in the figure is a true statement about the dataset, where one that omitted a well that is in it would be a lie.
"""

from __future__ import annotations

from review.features.tracking import _mask_projector

__all__ = ["edit_notice"]


def edit_notice(ctx, wells=None) -> str:
    """The sentence(s) for the applied mask edits, one per line; ``""`` when no well has one.

    *wells* ``None`` is every well of the dataset (a figure); a page that shows particular wells passes them, and the
    sentence then counts and names only those (a well it does not show is not its business)."""
    if wells is None:
        wells = list(getattr(ctx.state.dataset, "well_paths", None) or {})
    else:
        wells = list(dict.fromkeys(str(w) for w in wells if w))
    removed = reshaped = created = 0
    edited: list[str] = []
    notes: list[str] = []
    for well in wells:
        plan = _mask_projector.built_plan(ctx, well)
        if plan is None or plan.empty:
            continue
        edited.append(well)
        removed += len(plan.removed)
        reshaped += len(plan.reshaped)
        created += len(plan.created)
        notes.extend(_mask_projector.notes_of(plan, well))
    if not edited:
        return ""
    parts = [f"{n} {what}" for n, what in ((removed, "removed"), (reshaped, "reshaped"), (created, "created")) if n]
    lines = [f"Includes cells edited in the track editor ({', '.join(parts)}; well {', '.join(sorted(edited))})."]
    if notes:
        lines.append("Edited cells are NaN, not zero, where they could not be measured. " + " ".join(notes))
    return "\n".join(lines)
