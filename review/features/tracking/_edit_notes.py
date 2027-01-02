"""What a saved mask edit says beyond its own words: what it took out of the tracks, and, once it has been re-measured,
which cells of a whole-volume run it reshaped or merged."""

from __future__ import annotations

from domain.image_identity import normalize_fov
from pipeline.zstack import plane_number
from review.data import track_join, track_store
from review.domain.z_view import merged_notice, reshaped_notice
from review.features.tracking import _mask_projector


def tracks(ctx, well: str):
    """The well's tracks as they stand: read before an edit is saved, to say afterwards only what that edit did."""
    return track_join.load_for(ctx, well)


def removed(ctx, well: str, before, *, parent_gone: bool = False) -> str:
    """``track_store.removal_notes`` for the edit saved since *before*, each sentence after a space."""
    notes = track_store.removal_notes(track_join.load_for(ctx, well), before, parent_gone=parent_gone)
    return "".join(f" {note}" for note in notes)


def reshaped(ops: list[dict], report, *, volume: bool) -> list[tuple[str, str, str, int, int | None]]:
    """``(operation id, field, timepoint, label, plane number)`` of each cell of a whole volume that drawing on a plane
    reshapes (*report* is the edit's preview; an operation names a plane only when it was drawn on one), and with *volume* of
    each cell a merge keeps, whose plane number is ``None``."""
    drawn = [op for op in ops if op.get("plane_index") is not None]
    merged = [op for op in ops if volume and op["op"] == "merge"]
    return ([(op["id"], op["fov"], op["timepoint"], int(label), plane_number(int(op["plane_index"])))
             for op in drawn for label in sorted(report.reshaped)]
            + [(op["id"], op["fov"], op["timepoint"], int(op["into"]), None) for op in merged])


def measured(ctx, well: str, cells) -> list[str]:
    """The sentence (``z_view.reshaped_notice`` or ``merged_notice``) of each of *cells* (:func:`reshaped`) that the plan built
    for *well* has measured."""
    plan = _mask_projector.built_plan(ctx, well)
    done = plan.measured if plan is not None else {}
    once = dict.fromkeys(cell[1:] for cell in cells)        # two edits of one cell on one plane say it once
    return [merged_notice(label) if number is None else reshaped_notice(label, number)
            for fov, timepoint, label, number in once if (normalize_fov(fov), timepoint, label) in done]
