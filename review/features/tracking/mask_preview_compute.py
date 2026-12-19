"""What a list of mask operations would do, judged frame by frame, with no file and no widget.

``review.domain.mask_edits.apply_mask_edits`` judges the operations of **one** field-frame against that frame's label
image. An editor (and the controller's ``preview_mask_ops``) holds a list that may name several frames, so this module
groups the list by ``(field, timepoint)``, runs the domain function on each group against the frame as it stands now,
and joins the reports into one :class:`~review.domain.mask_edits.MaskEditReport` in the list's order.

An operation is never judged here that the writer (``review.persistence.mask_edits.op_problem``) would refuse: it is
reported ``not_applicable`` with the writer's own sentence, so a preview and a save agree. A frame whose label image is
not there declines every operation naming it, with :data:`REASON_NO_FRAME`; a refused operation changes nothing and the
frames of the others are judged as if it were not in the list. An operation with no ``id`` is reported as
``"#<its index in the list>"``, as the track preview does.

``created``, ``reshaped`` and ``removed`` of the joined report are the union of each frame's net change. Labels are only
meaningful inside one frame, so they are read as a set for one field-frame, which is what an editor submits.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence

import numpy as np

from review.domain.mask_edits import MaskEditReport, apply_mask_edits

REASON_NO_FRAME = "the frame's label image cannot be read here"


def own_id(op: object, index: int) -> str:
    """The id a preview reports *op* under: its own when it is a non-empty string, else ``#<index>``."""
    op_id = op.get("id") if isinstance(op, dict) else None
    return op_id if isinstance(op_id, str) and op_id else f"#{index}"


def preview(
    ops: Sequence[dict],
    mask_of: Callable[[str, str], np.ndarray | None],
    checksum_of: Callable[[str, str], str | None],
    problem_of: Callable[[object], str | None],
    planes_of: Callable[[str, str], Sequence[int] | None] | None = None,
) -> MaskEditReport:
    """The joined report of applying *ops*, each frame's operations against ``mask_of(fov, timepoint)``.

    *checksum_of* gives the archive's checksum of a frame (``None`` when it cannot be checked, which stales nothing) and
    *problem_of* the writer's reason to refuse an operation (``None`` when it would accept it). A whole-volume run's frame is
    a ``ZYX`` stack, and *planes_of* gives the acquisition plane of each of its pages (``None``: ``0 .. n-1``), which each pixel
    operation's ``plane_index`` is placed by, so a stack with a cut or strided set of planes is judged as the writer will apply it.
    """
    refused: list[tuple[int, str, str]] = []
    groups: dict[tuple[str, str], list[tuple[int, dict]]] = {}
    no_frame: list[str] = []
    for index, op in enumerate(ops):
        problem = problem_of(op)
        if problem is not None:
            refused.append((index, own_id(op, index), problem))
            continue
        fov, timepoint = op.get("fov"), op.get("timepoint")
        if not (isinstance(fov, str) and isinstance(timepoint, str)):
            no_frame.append(own_id(op, index))             # a kind this version does not know, with no frame to judge
            continue
        groups.setdefault((fov, timepoint), []).append((index, {**op, "id": own_id(op, index)}))
    order: dict[str, int] = {own_id(op, i): i for i, op in enumerate(ops)}
    applied, stale, unknown, effects, emptied = [], [], list(no_frame), [], []
    not_applicable = [(op_id, why) for _i, op_id, why in refused]
    created: set[int] = set()
    reshaped: set[int] = set()
    detached: set[int] = set()
    removed: set[int] = set()
    for (fov, timepoint), members in groups.items():
        mask = mask_of(fov, timepoint)
        if mask is None:
            not_applicable.extend((op["id"], REASON_NO_FRAME) for _i, op in members)
            continue
        _after, report = apply_mask_edits(mask, [op for _i, op in members], checksum_of(fov, timepoint),
                                         plane_indices=None if planes_of is None else planes_of(fov, timepoint))
        applied += report.applied
        stale += report.stale
        unknown += report.unknown
        not_applicable += report.not_applicable
        effects += report.effects
        emptied += report.emptied
        created |= report.created
        reshaped |= report.reshaped
        detached |= report.detached
        removed |= report.removed

    def at(op_id: str) -> int:
        return order.get(op_id, len(order))

    return MaskEditReport(
        applied=tuple(sorted(applied, key=at)),
        not_applicable=tuple(sorted(not_applicable, key=lambda pair: at(pair[0]))),
        stale=tuple(sorted(stale, key=at)),
        unknown=tuple(sorted(unknown, key=at)),
        effects=tuple(sorted(effects, key=lambda e: at(e.op_id))),
        emptied=tuple(sorted(emptied, key=lambda pair: at(pair[1]))),
        created=frozenset(created),
        reshaped=frozenset(reshaped),
        removed=frozenset(removed),
        detached=frozenset(detached),
    )
