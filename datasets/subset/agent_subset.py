"""Subset / Split for an AI agent: the page's planner and executor (``subset_compute``, ``apply``) without the page.

The page offers what the source holds, so a person cannot tick a well that is not there. An agent can name one, and the
planner would keep what is left: every name is therefore looked up first (``missing_from_source``, as the job queue does).

Cutting the source in place, which deletes images from its raw archives, is ``agent_in_place.py``.
"""

from __future__ import annotations

from typing import Any

from agent import plans
from agent.protocol import PlanSubset, Refused
from datasets.core.agent_change import Copy, Source, images_in, listed, paths_of
from datasets.core.dataset_paths import DatasetPathsError, in_containers, out_csvs, out_zips, read_info, resolve_dataset
from datasets.core.raw_dataset import is_raw_dataset, raw_paths, unusable_reason
from datasets.core.track_files import wells_with_track_files
from datasets.subset.apply import execute_plan
from datasets.subset.raw_compute import RawSchemaError, RawSource, resolve_raw_source
from datasets.subset.subset_compute import (
    IN_PROGRESS_MARKER,
    SubsetError,
    SubsetFilter,
    SubsetPlan,
    build_subset_plan,
    member_matches,
    missing_from_source,
    timepoint_kept,
)
from domain.image_identity import normalize_fov
from util.acquisition_record import AcquisitionRecordError
from util.image_exts import is_run_input_member
from util.schema import DEFAULT_SEP
from util.well_token import canonical_well_label

AXES = ("wells", "timepoints", "fovs", "channels", "z_plane_indices")


class Subset(Copy):
    TOOL, NAME, PLAN_METHOD = "subset", "Subset / Split", "plan_subset"
    ERRORS, MARKER = (SubsetError, DatasetPathsError, RawSchemaError, AcquisitionRecordError), IN_PROGRESS_MARKER

    def __init__(self, request: PlanSubset) -> None:
        super().__init__(request)
        self.source = plans.absolute(request.source, "source")
        self.reads = [self.source]
        self.schema, self.separator = request.filename_schema or "", request.filename_separator or DEFAULT_SEP

    def make_the_plan(self) -> None:
        request, self.here = self.request, self.at(self.source)
        if self.waiting and request.fovs is not None:
            raise Refused("Which fields to keep can be chosen only once the dataset is there: until then only their number is "
                          "known. Leave fovs out, or wait until the job has ended.")
        for name in AXES:
            if getattr(request, name) == []:
                raise Refused(f"{name} is empty, which would keep nothing. Leave it out to keep all.")
        problem = unusable_reason(self.here, tool="Subset")
        if problem:
            raise Refused(f"{self.here}: {problem}")
        raw = is_raw_dataset(self.here)
        if raw:
            self.raw = self._read_the_names()
            info = self.raw.info
        else:
            if request.filename_schema or request.filename_separator:
                raise Refused("filename_schema and filename_separator are only for a dataset that is not analysed. This one "
                              "records how its files are named.")
            self.raw = None
            info = read_info(resolve_dataset(self.here, label="source dataset"), label="source dataset")
        self.info = info
        self.sources = [Source("the source", self.here, info, not raw)]
        if not self.sources[0].wells:
            raise Refused(f"{self.here} holds no well: there is no well archive in {self.here / 'in'}.")
        self.filter = SubsetFilter(
            wells=None if request.wells is None else frozenset(canonical_well_label(w) or w for w in request.wells),
            **{ours: None if given is None else frozenset(v.strip() if isinstance(v, str) else v for v in given)
               for ours, given in (("timepoint_labels", request.timepoints), ("fovs", request.fovs),
                                   ("channels", request.channels), ("plane_indices", request.z_plane_indices))})
        # First, because it says why a kind of choice is not possible here at all; what is missing is asked after.
        plan = self._ask_the_planner()
        missing = missing_from_source(
            wells=request.wells, timepoints=request.timepoints, fovs=request.fovs, channels=request.channels,
            source_wells=self.sources[0].wells, source_timepoints=self.sources[0].timepoints,
            source_fovs=[str(f) for f in info.get("available_fovs") or []],
            source_channels=info.get("available_channels") or [], plane_indices=request.z_plane_indices,
            source_plane_indices=info.get("available_plane_indices") or [])
        if missing and not plan.in_place_resume:        # an edit that goes on has taken some of it away already
            raise Refused(f"The source does not hold {'; '.join(missing)}. It holds wells {listed(self.sources[0].wells)}; "
                          f"timepoints {listed(self.sources[0].timepoints)}; fields {listed(info.get('available_fovs') or [])}.")
        self.plan = plan

    def _read_the_names(self) -> RawSource:
        link = self.links.get(self.source)
        if link and not self.schema and not link.makes["recorded"]:
            # Worked out from the names alone it could differ between the names that are promised and the real ones.
            self.schema, self.separator = link.makes["schema"], link.makes["separator"]
        return resolve_raw_source(raw_paths(self.here), typed_schema=self.schema, typed_sep=self.separator)

    def _ask_the_planner(self) -> SubsetPlan:
        return build_subset_plan(self.here, self.dest, self.filter, schema=self.schema, separator=self.separator)

    def settings(self) -> dict:
        kept = {name: getattr(self.request, name) for name in AXES}
        return {**{name: "all" if value is None else sorted(value) for name, value in kept.items()},
                "filename_schema": self.info.get("schema"), "filename_separator": self.info.get("separator")}

    def told(self) -> list[str]:
        words = {"wells": "Wells", "timepoints": "Timepoints", "fovs": "Fields", "channels": "Channels",
                 "z_plane_indices": "Z planes, counted from 0"}
        chosen = [f"{words[name]} kept ({len(value)}): {listed(map(str, value))}" for name, value in self.settings().items()
                  if name in words and value != "all"]
        return [*chosen, *([self.raw.describe()] if self.raw and self.plan.filt.axes else [])]

    def makes(self) -> tuple[list[str], list[str]]:
        return list(self.plan.wells_kept), [t for t in self.sources[0].timepoints if timepoint_kept(t, self.filter)]

    def fields_of(self, well: str) -> set[str]:
        fields = self.sources[0].named("fov").get(well, set())
        return fields if self.request.fovs is None else {f for f in fields if normalize_fov(f) in self.filter.fov_tokens}

    def kept_channels(self) -> list[str]:
        kept = {c.lower() for c in self.request.channels or []}
        return [c for c in super().kept_channels() if not kept or c.lower() in kept]

    def kept_planes(self) -> int:
        return len(self.request.z_plane_indices or []) or super().kept_planes()

    def _keeps(self, name: str) -> bool:
        return member_matches(name, schema=self.plan.schema, channels=self.plan.channels, filt=self.filter)

    def _images(self, well: str) -> tuple[int, int]:
        container = in_containers(paths_of(self.here)).get(well)
        return (0, 0) if container is None else images_in(container, self._keeps)

    def size(self) -> tuple[int, int]:
        paths = paths_of(self.here)
        tables, archives = out_csvs(paths), out_zips(paths)
        images = size = 0
        for well in self.plan.wells_kept:
            count, taken = self._images(well)
            images += count
            held = self.info.get("available_plane_indices")
            if self.filter.plane_indices and held:
                taken = taken * len(self.filter.plane_indices) // len(held)
            size += taken + (images_in(archives[well], self._keeps)[1] if well in archives else 0)
            size += tables[well].stat().st_size if well in tables else 0
        return images, size

    def left_out(self) -> list[dict]:
        wells, timepoints = self.makes()
        source = self.sources[0]
        rest = (("wells", [w for w in source.wells if w not in wells]),
                ("timepoints", [t for t in source.timepoints if t not in timepoints]))
        return [{"what": what, **plans.named(names)} for what, names in rest if names]

    def notes(self) -> list[str]:
        said = []
        if all(getattr(self.request, name) is None for name in AXES):
            said.append("Nothing was chosen, so this is a copy of the whole dataset.")
        containers = in_containers(paths_of(self.here))
        bare = [w for w in self.plan.wells_kept if w in containers and not self._images(w)[0]]
        if bare:
            said.append(f"{listed(bare)}: none of the well's images is among what is kept.")
        said += self._unread_names()
        if self.plan.field_quality_warning:
            said.append(self.plan.field_quality_warning)
        tracked = [w for w in wells_with_track_files(self.here / "out") if w in self.plan.wells_kept]
        if tracked and self.plan.filt.axes:
            said.append(f"The cell tracks of {listed(tracked)} are not carried, because the cut changes what they were made from.")
        return said

    def _unread_names(self) -> list[str]:
        containers = in_containers(paths_of(self.here))
        odd = sum(images_in(containers[w], self._unread)[0] for w in self.plan.wells_kept if w in containers) if (
            self.plan.filt.axes) else 0
        return [f"{odd} image(s) whose names cannot be read are kept, whatever timepoint or field they are of."] if odd else []

    def _unread(self, name: str) -> bool:
        stem = name.rsplit("/", 1)[-1].rpartition(".")[0]
        return is_run_input_member(name) and len(stem.split(self.plan.schema.sep)) != len(self.plan.schema.fields)

    def not_offered(self) -> list[str]:
        return []

    def next_step(self) -> str:
        return "The new dataset holds images only. Measure it with plan_run." if self.plan.raw else super().next_step()

    def execute(self, **how: Any) -> str:
        return execute_plan(self.plan, **how)
