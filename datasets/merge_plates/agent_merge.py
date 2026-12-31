"""Merge plates for an AI agent: the page's planner and executor (``merge_plates_compute``, ``apply``) without the page.

Two plates that use the same wells are different samples in this tool, so where dataset 2's go is asked and never chosen.
"""

from __future__ import annotations

from typing import Any

from agent import plans
from agent.protocol import PlanMergePlates
from datasets.core.agent_change import Copy, Source, differences, listed
from datasets.core.dataset_paths import DatasetPathsError, read_info, resolve_dataset
from datasets.merge_plates.apply import execute_plan
from datasets.merge_plates.merge_plates_compute import (
    IN_PROGRESS_MARKER,
    MergePlatesError,
    block_shift_well_map,
    build_plate_merge_plan,
)
from util.acquisition_record import AcquisitionRecordError

_PLATE = [f"{row}{col:02d}" for row in "ABCDEFGH" for col in range(1, 13)]


def free_places(wells: list[str], taken: set[str]) -> list[str]:
    """Where the top left corner of the block *wells* can go without any of them leaving the plate or meeting *taken*."""
    found = []
    for origin in _PLATE:
        try:
            moved = block_shift_well_map(wells, target_origin=origin)
        except MergePlatesError:
            continue
        if not taken & set(moved.values()):
            found.append(origin)
    return found


class MergePlates(Copy):
    TOOL, NAME, PLAN_METHOD = "merge_plates", "Merge plates", "plan_merge_plates"
    ERRORS, MARKER = (MergePlatesError, DatasetPathsError, AcquisitionRecordError), IN_PROGRESS_MARKER

    def __init__(self, request: PlanMergePlates) -> None:
        super().__init__(request)
        self.reads = [plans.absolute(request.dataset1, "dataset1"), plans.absolute(request.dataset2, "dataset2")]

    def make_the_plan(self) -> None:
        roots = [self.at(root) for root in self.reads]
        paths = [resolve_dataset(root, label=name) for root, name in zip(roots, ("dataset 1", "dataset 2"), strict=True)]
        self.sources = [Source(f"dataset {n}", ds.root, read_info(ds, label=f"dataset {n}"), True) for n, ds in enumerate(paths, 1)]
        self.differ = differences(*self.sources, "timepoints", "channels")
        first, second = self.sources
        origin = self.request.dataset2_first_well
        if origin is None and set(first.wells) & set(second.wells):
            free = free_places(second.wells, set(first.wells))
            both = sorted(set(first.wells) & set(second.wells))
            if not free:
                # The tool's own refusal: it names the wells.
                build_plate_merge_plan(*roots, self.dest, {})
            self.questions.append(plans.question(["dataset2_first_well"], (
                f"Both plates have {len(both)} well(s) of the same name ({listed(both)}), and one plate cannot hold both. Where "
                f"should dataset 2's wells go? They move together, and the answer is the well its top left corner "
                f"({min(w[0] for w in second.wells)}{min(w[1:] for w in second.wells)}) goes to."), free))
            # Whatever else stands between the two plates is refused before the person is asked.
            build_plate_merge_plan(*roots, self.dest, block_shift_well_map(second.wells, target_origin=free[0]))
            return
        moved = block_shift_well_map(second.wells, target_origin=origin) if origin is not None else {}
        self.plan = build_plate_merge_plan(*roots, self.dest, moved)

    def _moves(self) -> dict[str, str]:
        return {well: self.plan.well_map.get(well, well) for well in self.sources[1].wells}

    def settings(self) -> dict:
        return {"dataset2_wells_become": self._moves()}

    def told(self) -> list[str]:
        moves = self._moves()
        if all(old == new for old, new in moves.items()):
            return ["Every well keeps its place"]
        return [f"Dataset 2's wells become ({len(moves)}): {listed(f'{old} -> {new}' for old, new in moves.items())}"]

    def makes(self) -> tuple[list[str], list[str]]:
        return sorted({*self.plan.wells_ds1, *self.plan.wells_ds2}), list(self.plan.merged_info["available_timepoints"])

    def plate(self, wells: list[str]) -> list[list[str]]:
        return [sorted(self.plan.wells_ds1), sorted(self.plan.wells_ds2)]

    def fields_of(self, well: str) -> set[str]:
        came_from = {new: old for old, new in self._moves().items()}
        source, name = (self.sources[1], came_from[well]) if well in came_from else (self.sources[0], well)
        return source.named("fov").get(name, set())

    def size(self) -> tuple[int, int]:
        return sum(s.images for s in self.sources), self.bytes_read()

    def notes(self) -> list[str]:
        return [self.plan.timepoint_warning, self.plan.scale_warning, self.plan.z_warning, self.plan.blocks_warning,
                self.plan.field_quality_warning]

    def execute(self, **how: Any) -> str:
        return execute_plan(self.plan, **how)
