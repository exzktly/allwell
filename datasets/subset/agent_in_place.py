"""Cutting a dataset in place for an AI agent: what is not kept is deleted from the dataset's own raw archives for good.

The page's planner and executor do it, as they do for a person. The executor writes the edit down first and strikes it out
last (``subset_compute.IN_PLACE_MARKER``). Between the two, archives are replaced one by one, each by a file that is whole
before it takes the old one's place, so an edit that ends early has only deleted what it was to delete. It cannot be undone,
only finished, and only as it was written down: that is what a plan with nothing chosen does then.
"""

from __future__ import annotations

import dataclasses
import shutil
import threading
from typing import Any

from agent.job_process import Job
from agent.protocol import Refused
from agent.unfinished import unfinished_addition
from datasets.core.agent_change import images_in, paths_of
from datasets.core.agent_in_place import InPlace, named, size_words
from datasets.core.dataset_paths import in_containers
from datasets.core.raw_dataset import raw_paths
from datasets.subset.agent_subset import AXES, Subset
from datasets.subset.apply import execute_plan
from datasets.subset.raw_compute import RawSource, resolve_raw_source
from datasets.subset.subset_compute import (
    IN_PLACE_MARKER,
    SubsetFilter,
    SubsetPlan,
    build_subset_plan,
    describe_in_place_marker,
    read_in_place_marker,
)
from domain.image_identity import normalize_fov

_FINISH = ("Nothing else can be done with it until this same edit is finished: call plan_subset with in_place and nothing chosen, "
           "or the person can press \"Finish the interrupted edit\" on All-Well's Subset / Split page.")


class SubsetInPlace(InPlace, Subset):
    ASKS = ("An AI agent asks to DELETE raw images from a dataset for good. No copy of them is kept, and nothing can bring them "
            "back.")
    LAST = ("If the work is stopped part-way, some wells are cut and others are not, and this same edit has to be finished. No image "
            "that was to stay is lost.")
    ASKS_LATER = "It is to DELETE raw images from a dataset for good, without a copy."
    IF_IT_STOPS = ("If it had begun, some wells are cut and others are not yet. Every image that was to stay is there. " + _FINISH
                   + " That says so when there is no edit to finish.")

    def __init__(self, request: Any) -> None:
        super().__init__(request)
        self.root = self.dest = self.writes = self.source
        self.marker: dict | None = None

    # reading

    def refuse_unfinished(self, root) -> None:
        self.marker = read_in_place_marker(root)
        if self.marker is None:
            super().refuse_unfinished(root)
        elif unfinished_addition(root / "in"):
            raise Refused(unfinished_addition(root / "in"))

    def make_the_plan(self) -> None:
        if self.marker is not None:
            self._go_on()
        elif all(getattr(self.request, name) is None for name in AXES):
            raise Refused(f"Say what to keep. {self.root} holds no edit in place that was interrupted, and with nothing chosen "
                          "there is nothing to delete.")
        super().make_the_plan()

    def _go_on(self) -> None:
        """Take what the interrupted edit keeps, when nothing was chosen. Anything else chosen is the planner's to refuse."""
        begun = SubsetFilter.from_json(self.marker.get("filter"))
        if begun is None:
            raise Refused(f"{self.root} holds an interrupted in-place edit whose record ({IN_PLACE_MARKER}) can't be read, so what "
                          "it was keeping is not known. Some archives may already be cut. The person has to settle that by hand.")
        if all(getattr(self.request, name) is None for name in AXES):
            kept = zip(AXES, (begun.wells, begun.timepoint_labels, begun.fovs, begun.channels, begun.plane_indices), strict=True)
            self.request = dataclasses.replace(
                self.request, **{name: None if value is None else sorted(value) for name, value in kept})

    def _read_the_names(self) -> RawSource:
        if self.marker is None:
            return super()._read_the_names()
        # Some archives are cut already, so they no longer match the acquisition record: the edit wrote down how it read them.
        return resolve_raw_source(raw_paths(self.here), typed_schema=str(self.marker.get("schema") or ""),
                                  typed_sep=str(self.marker.get("separator") or ""), record_override={})

    def _ask_the_planner(self) -> SubsetPlan:
        return build_subset_plan(self.here, self.here, self.filter, schema=self.schema, separator=self.separator, in_place=True)

    # what is told

    def settings(self) -> dict:
        return {**super().settings(), "finishes_an_interrupted_edit": self.plan.in_place_resume}

    def details(self) -> dict:
        source, held = self.sources[0], self.info.get("available_plane_indices") or []
        had = {well: images_in(archive) for well, archive in in_containers(paths_of(self.root)).items()}
        keeps = {well: self._images(well) if well in self.plan.wells_kept else (0, 0) for well in had}
        planes = sorted(self.filter.plane_indices or held)
        if held and self.filter.plane_indices:
            keeps = {well: (count, size * len(set(planes) & set(held)) // len(held)) for well, (count, size) in keeps.items()}
        stay = [well for well, (count, _size) in keeps.items() if count]
        images, kept = sum(n for n, _size in had.values()), sum(n for n, _size in keeps.values())
        size = sum(s for _n, s in had.values()) - sum(keeps[well][1] for well in stay)
        _wells, times = self.makes()
        tokens = self.filter.fov_tokens
        channels = self.filter.channel_tokens
        gone = {"whole wells": [w for w in had if w not in stay],
                "timepoints": [t for t in source.timepoints if t not in times],
                "fields": [str(f) for f in self.info.get("available_fovs") or [] if tokens and normalize_fov(f) not in tokens],
                "channels": [c for c in self.info.get("available_channels") or [] if channels and c.lower() not in channels],
                "Z planes, counted from 0": [str(p) for p in held if p not in planes]}
        told = [f"Dataset: {self.root} ({len(had)} well(s), {len(source.timepoints)} timepoint(s), {images} image(s))",
                f"WILL BE DELETED FOR GOOD: {images - kept} of {images} image(s), about {size_words(size)}"]
        if gone["Z planes, counted from 0"]:
            told.append(f"Every Z stack that stays is cut to {len(planes)} of its {len(held)} planes")
        if self.plan.in_place_resume:
            told.insert(0, f"This finishes an edit that was interrupted, and keeps {describe_in_place_marker(self.marker)}.")
        return {"summary": f"deletes {images - kept} of {images} image(s)", "told": told,
                "deletes": [named(what, sorted(names) if what == "whole wells" else names) for what, names in gone.items() if names],
                "deletes_images": images - kept, "deletes_about_bytes": size, "keeps_images": kept,
                "named": [named(f"What stays: {kept} image(s), in wells", sorted(stay))],
                "explains": [self.raw.describe()] if self.plan.filt.axes else []}

    def notes(self) -> list[str]:
        said = self._unread_names()
        paths = paths_of(self.here)
        archives = sorted((p.stat().st_size for p in in_containers(paths).values()), reverse=True)
        if archives and archives[0] > shutil.disk_usage(paths.in_dir).free:
            said.append("There may not be enough free space: a well's archive is written anew beside the old one before it takes "
                        "its place.")
        if self.plan.filt.axes or self.plan.filt.cuts_planes:
            said.append("The conversion that made this dataset can no longer add wells to it.")
        return said

    def next_step(self) -> str:
        return "The dataset holds images only. Measure it with plan_run."

    # doing it

    def do(self, job: Job) -> dict:
        wells, ended = list(self.plan.wells_kept), []
        job.progress(stage="Cutting the archives", done=0, total=len(wells), unit="wells")

        job.show("plate", {"tool": "subset", "wells": [wells]})

        one_at_a_time = threading.Lock()        # wells may end together, and a count told late would undo a later one

        def on_well(well: str, stage: str) -> None:
            with one_at_a_time:
                job.event("well", [well, stage])
                if stage in ("done", "empty"):
                    ended.append(well)
                    job.progress(done=len(ended))

        summary = execute_plan(self.plan, log=job.log, is_cancelled=job.stop_asked, progress=on_well)
        job.log(summary)
        there = in_containers(paths_of(self.root))
        return {"summary": summary, "wells": {"count": len(there), "names": sorted(there)},
                "images": sum(images_in(c)[0] for c in there.values()), "next": self.next_step()}

    def left(self, *, stopped: bool) -> dict:
        begun = read_in_place_marker(self.root) is not None
        there = sorted(in_containers(paths_of(self.root)))
        return {"dataset": str(self.root), "cut_in_part": begun, "wells": {"count": len(there), "names": there},
                "says": (f"{self.root} is cut in part: some wells hold only what is kept, and others still hold everything. Every "
                         f"image that was to stay is there. {_FINISH}" if begun else f"Nothing in {self.root} was changed.")}
