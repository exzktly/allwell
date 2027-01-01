"""What a saved mask edit says beyond its own words: what it took out of the tracks, and, once it has been re-measured,
which cells of a whole-volume run it reshaped."""

from __future__ import annotations

from domain.image_identity import normalize_fov
from pipeline.zstack import plane_number
from review.data import track_join, track_store
from review.domain.z_view import reshaped_notice
from review.features.tracking import _mask_projector


def tracks(ctx, well: str):
    """The well's tracks as they stand: read before an edit is saved, to say afterwards only what that edit did."""
    return track_join.load_for(ctx, well)


def removed(ctx, well: str, before) -> str:
    """``track_store.removal_notes`` for the edit saved since *before*, each sentence after a space."""
    return "".join(f" {note}" for note in track_store.removal_notes(track_join.load_for(ctx, well), before))


def reshaped(ops: list[dict], report) -> list[tuple[str, str, str, int, int]]:
    """``(operation id, field, timepoint, label, plane number)`` of each cell that drawing on a plane of a whole volume reshapes
    (*report* is the edit's preview). An operation names a plane only when it was drawn on one."""
    drawn = [op for op in ops if op.get("plane_index") is not None]
    return [(op["id"], op["fov"], op["timepoint"], int(label), plane_number(int(op["plane_index"])))
            for op in drawn for label in sorted(report.reshaped)]


def measured(ctx, well: str, cells) -> list[str]:
    """``z_view.reshaped_notice`` for each of *cells* (:func:`reshaped`) that the plan built for *well* has measured."""
    plan = _mask_projector.built_plan(ctx, well)
    done = plan.measured if plan is not None else {}
    once = dict.fromkeys(cell[1:] for cell in cells)        # two edits of one cell on one plane say it once
    return [reshaped_notice(label, number) for fov, timepoint, label, number in once
            if (normalize_fov(fov), timepoint, label) in done]
