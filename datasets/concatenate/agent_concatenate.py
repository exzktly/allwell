"""Concatenate for an AI agent: the page's planner and executor (``concatenate_compute``, ``apply``) without the page.

The page fills in the gap between the two datasets and the person can correct it. What the acquisition records say is
taken here too, and said. Dataset 1's usual interval is only a guess, so an agent is asked for the gap instead: a wrong one
puts every later timepoint at a wrong time with nothing else amiss.

Not offered, and refused by name: adding dataset 2 to dataset 1's own archives, and undoing such an addition that did not
finish, which the page's worker does by itself before it plans. Both rewrite raw archives.
"""

from __future__ import annotations

from typing import Any

from agent import plans
from agent.protocol import PlanConcatenate
from datasets.concatenate.apply import execute_plan
from datasets.concatenate.concatenate_compute import (
    GAP_ENTERED,
    GAP_RECORDED,
    IN_PROGRESS_MARKER,
    KIND_ANALYSED,
    KIND_ANALYSED_RAW,
    ConcatError,
    build_merge_plan,
    default_gap,
    format_gap,
    open_pair,
    parse_gap_hours,
    remap_timepoint_label,
)
from datasets.core.agent_change import Copy, Source, differences, listed
from datasets.core.dataset_paths import DatasetPathsError
from datasets.core.track_files import TRACKS_NOT_CARRIED, wells_with_track_files
from util.timepoint import sort_key

_FROM = {GAP_ENTERED: "as given", GAP_RECORDED: "as the two acquisition records say"}


class Concatenate(Copy):
    TOOL, NAME, PLAN_METHOD = "concatenate", "Concatenate", "plan_concatenate"
    ERRORS, MARKER = (ConcatError, DatasetPathsError), IN_PROGRESS_MARKER
    IN_PLACE_DOES = "adds dataset 2's images to dataset 1's own raw archives"

    def __init__(self, request: PlanConcatenate) -> None:
        super().__init__(request)
        self.reads = [plans.absolute(request.dataset1, "dataset1"), plans.absolute(request.dataset2, "dataset2")]

    def make_the_plan(self) -> None:
        first, second = map(self.at, self.reads)
        gap = parse_gap_hours(self.request.gap) if self.request.gap is not None else None
        ds1, ds2, info1, info2, kind = open_pair(first, second)
        self.sources = [Source("dataset 1", first, info1, kind in (KIND_ANALYSED, KIND_ANALYSED_RAW)),
                        Source("dataset 2", second, info2, kind == KIND_ANALYSED)]
        self.differ = differences(*self.sources, "wells", "channels")
        # Planned with any gap first, so that what cannot be joined at all is refused before the person is asked about it.
        plan = build_merge_plan(first, second, self.dest, gap_hours=1.0 if gap is None else gap)
        if gap is None:
            default = default_gap(ds1, ds2, info1, info2)
            if default.source != GAP_RECORDED:
                usual = f" Dataset 1's own timepoints are usually {format_gap(default.hours)} apart." if default.hours else ""
                self.questions.append(plans.question(["gap"], (
                    f"How long after dataset 1's last timepoint ({format_gap(plan.ds1_last_hours)}) was dataset 2's first "
                    f"image taken? The files do not say.{usual} Give it like 24h, 90m or 1d 6h.")))
                return
            plan = build_merge_plan(first, second, self.dest)
        self.plan = plan

    def _new_labels(self) -> list[str]:
        return [remap_timepoint_label(t, self.plan.offset_hours, self.plan.tp_format) for t in self.sources[1].timepoints]

    def settings(self) -> dict:
        return {"gap": format_gap(self.plan.gap_hours), "gap_source": self.plan.gap_source,
                "dataset2_timepoints_become": dict(zip(self.sources[1].timepoints, self._new_labels(), strict=True))}

    def told(self) -> list[str]:
        plan, old = self.plan, self.sources[1].timepoints
        return [f"Dataset 2 begins {format_gap(plan.gap_hours)} after dataset 1's last timepoint "
                f"({format_gap(plan.ds1_last_hours)}), {_FROM[plan.gap_source]}",
                f"Dataset 2's timepoints become: {listed(f'{a} -> {b}' for a, b in zip(old, self._new_labels(), strict=True))}",
                f"Wells in both, joined in time ({len(plan.wells_both)}): {listed(plan.wells_both) or 'none'}"]

    def makes(self) -> tuple[list[str], list[str]]:
        plan = self.plan
        times = dict.fromkeys([*self.sources[0].timepoints, *self._new_labels()])
        return sorted({*plan.wells_ds1_only, *plan.wells_ds2_only, *plan.wells_both}), sorted(times, key=sort_key)

    def fields_of(self, well: str) -> set[str]:
        return set().union(*(source.named("fov").get(well, ()) for source in self.sources))

    def size(self) -> tuple[int, int]:
        return sum(s.images for s in self.sources), self.bytes_read()

    def notes(self) -> list[str]:
        plan = self.plan
        said = [plan.gap_warning, plan.scale_warning, *plan.z_warnings, plan.format_warning, *plan.column_warnings]
        if plan.ds2_blocks_dropped:
            said.append(f"Dataset 2's {', '.join(plan.ds2_blocks_dropped)} are not carried over: dataset 1's are used for the "
                        "whole new dataset.")
        if not plan.raw and (plan.merged_info.get("cell_gating") or plan.merged_info.get("sample_definitions")):
            said.append("Dataset 1's gates and sample definitions apply to dataset 2's cells too.")
        tracked = sorted({w for s in self.sources for w in wells_with_track_files(s.root / "out")})
        if tracked:
            said.append(f"{listed(tracked)}: {TRACKS_NOT_CARRIED}")
        if plan.nanowell_link is not None:
            said += plan.nanowell_link.summary()
        return said

    def not_offered(self) -> list[str]:
        return ["Adding dataset 2 to dataset 1 in place, and undoing such an addition that did not finish: both change raw "
                "image archives, so they are for the person, on All-Well's Concatenate page."]

    def next_step(self) -> str:
        if self.plan.raw:
            return "The new dataset holds images only. Measure it with plan_run."
        if self.plan.ds2_raw:
            return ("Dataset 1's results are there and dataset 2's images are not measured yet. plan_run measures every well that "
                    "got new images again from the start. To measure only what is new, the person can use \"Fill in what's "
                    "missing\" on All-Well's Analyze page.")
        if self.plan.nanowell_link is not None and self.plan.nanowell_link.set_aside:
            return ("The timepoints that the warnings name are in the images and not in the results. plan_run measures their wells "
                    "again from the start. To measure only what is missing, the person can use \"Fill in what's missing\" on "
                    "All-Well's Analyze page.")
        return super().next_step()

    def execute(self, **how: Any) -> str:
        return execute_plan(self.plan, **how)
