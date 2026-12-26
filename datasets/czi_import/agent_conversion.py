"""Convert CZI, asked for by an AI agent: the converter page's planning and executor behind the agent's questions.

What holds for every format is ``datasets/core/agent_conversion.py``, which says how a plan, a start and the job hang
together. It is in this package because it is this tool's half of the agent, as ``review/features/agent/`` is Review's.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable
from pathlib import Path

import numpy as np

from agent import plans
from agent.job_process import Job
from agent.protocol import Refused
from datasets.core.agent_conversion import PACKED_SETTINGS, PackedConversion, no_path
from datasets.core.convert_marker import read_gap_notes, read_gap_record, read_gap_unreadable
from datasets.czi_import import czi_import_compute
from datasets.czi_import.apply import convert_with_result
from datasets.czi_import.czi_import_compute import CziImportError, plan_conversion, read_source, resolved_params, source_files
from datasets.czi_import.controls import build_specs
from datasets.czi_import.metadata_readout import source_metadata_summary
from pipeline.czi_set import siblings_of
from pipeline.explode_common import planes_kept
from ui.controls.spec import ControlSpec


class CziConversion(PackedConversion):
    FORMAT, NOUN = "czi", "CZI files"
    SETTINGS = PACKED_SETTINGS | {"use_folder"}
    TOOL, ERRORS = czi_import_compute, (CziImportError,)

    def work_out(self) -> None:
        source, settings, params = self.source, self.settings, self.params
        self.refuse_nonsense()
        self.files = source_files(source, params)
        # Every .czi beside a chosen file too: raw files are protected whether or not this conversion reads them.
        self.beside = siblings_of(source)
        self.keep_clear()
        self.czi = czi = read_source(source, params)
        if not source.is_dir():
            if settings.use_folder is None and len(self.beside) > 1:
                self.questions.append(plans.question(
                    ["use_folder"], f"{len(self.beside)} .czi files are in this file's folder. The microscope software can "
                    "write one plate as one file per well. Convert them all as one plate (true), or only this file "
                    "(false)?", [True, False]))
            self.leave_out("other CZI files beside it", [p.name for p in self.beside if p not in self.files])
        else:
            self.leave_out_the_rest(source)
        if czi.problem:
            disagreement = self._disagreement()
            if disagreement is None:
                raise Refused(self._which_file() + czi.problem)
            self.questions.append(disagreement)
        else:
            open_wells = self.ask_about_wells(self._unnamed_wells())
            self.ask_about_planes(self._depth(), "these files hold")
            self.params = resolved_params(params, czi)
            if not open_wells:
                self.make_the_plan(czi)
                self.fields = dict(zip(self.plan.well_labels, self.plan.field_counts))
                self.writes = self.plan.selected_wells or self.plan.well_labels
        self.look_at_the_destination()

    def page(self) -> dict[str, ControlSpec]:
        return build_specs(pick_source=no_path, source_rule=no_path, pick_dest=no_path, dest_rule=no_path)

    def no_use(self, name: str) -> str:
        if name == "use_folder":
            if self.source.is_dir():
                return "the source is a folder, and every CZI file in it is read."
            if len(self.beside) < 2:
                return "no other CZI file is beside this one."
        return super().no_use(name)

    def _depth(self) -> int:
        return max(lay.size_z for lay in self.czi.layouts)

    def _disagreement(self) -> dict | None:
        """The question that settles files which cannot be one plate, or ``None`` when the fault is in a file itself."""
        czi = self.czi
        if len(czi.layouts) < 2 or any(lay.validation_report(p.name) for p, lay in zip(czi.files, czi.layouts)):
            return None
        projected = dataclasses.replace(self.params, z_import="max_projection")
        if not read_source(self.source, projected).problem:
            return plans.question(["z_import"], czi.problem, ["max_projection"])
        return plans.question(["source"], czi.problem + " To convert one of them, or a folder holding only files that agree, "
                                                        "give that as the source.")

    def _which_file(self) -> str:
        """The file a problem is about, when there are several and it does not say. The sound ones are remembered by now."""
        if len(self.files) < 2 or any(p.name in self.czi.problem for p in self.files):
            return ""
        alone = dataclasses.replace(self.params, use_folder=False)
        return next((f"{p.name}: " for p in self.files if read_source(p, alone).problem), "")

    def _unnamed_wells(self) -> str:
        if self.settings.well_source == "file" and not self.czi.scene_well_groups():
            try:
                plan_conversion(self.czi, self.params)
            except CziImportError as exc:
                return str(exc)
        return ""

    def found(self) -> dict | None:
        czi, plan = self.czi, self.plan
        if czi.problem:
            return None
        return {
            "wells": plan.well_labels if plan else czi.wells_from_files(),
            "wells_named_by": None if plan is None else "the files" if plan.from_file else "the grid",
            "fields_per_well": self.fields, "channels": list(czi.layout.channel_names),
            "timepoints": list(czi.timepoint_tokens), "z_planes": self._depth(),
            "image_px": [czi.layout.width, czi.layout.height], "metadata": source_metadata_summary(czi)}

    def size_of(self, wells: list[str]) -> tuple[int, int]:
        fields = sum(self.fields[well] for well in wells)
        return (fields * self.plan.n_timepoints * len(self.plan.channels),
                fields * self.plan.n_timepoints * self._image_bytes())

    def _image_bytes(self) -> int:
        """The bytes of one field at one timepoint: one image per channel, stored as it is, uncompressed."""
        layout, params = self.czi.layout, self.params
        planes = 0
        for index in range(layout.size_c):
            depth = layout.z_planes_by_channel.get(index, 1)
            if params.z_import == "max_projection" or depth <= 1:
                planes += 1
            else:
                kept = planes_kept(self._depth(), params.z_plane_stride, params.z_plane_indices)
                planes += depth if kept is None else sum(i < depth for i in kept)
        return planes * layout.width * layout.height * np.dtype(layout.dtype).itemsize

    def notes(self) -> list[str]:
        czi, plan = self.czi, self.plan
        said = [czi.timepoint_note, czi.shortfall_note, plan.uneven_note if plan else ""]
        short = sum(lay.short_stacks for lay in czi.layouts)
        if short:
            said.append(f"{short} stack(s) hold fewer Z planes than their channel does elsewhere. They are converted from "
                        "the planes they have.")
        return said

    def makes(self) -> dict:
        sizes = {lay.pixel_size_um["x"] for lay in self.czi.layouts}
        # The files are published under names worked out from the times of every image (``shared_timepoint_tokens``), and the
        # plan has read one file's. One timepoint alone is called 0h by rule.
        names = {"timepoints": ["0h"]} if len(self.timepoints()) == 1 else {"names_timepoints": False}
        return self.promise(self.planes(self._depth()), sizes.pop() if len(sizes) == 1 else None, **names)

    def convert(self, job: Job, on_well: Callable[[str, int, int], None]) -> dict:
        summary, result = self.through(convert_with_result, job, on_well, status=lambda text: job.progress(stage=text))
        return self.made(summary, result, _shortfall(self.dest, result))


def _shortfall(dest: Path, result) -> dict | None:
    """What the dataset is short of, wells an earlier run converted included, or ``None`` when it is whole."""
    missing = {**read_gap_record(dest), **result.images_missing}
    # A stack short of planes has a line here as well.
    notes = {**read_gap_notes(dest), **result.gap_notes}
    if not (missing or notes):
        return None
    lines = [f"{well}: {line}" for well in sorted(notes) for line in notes[well]]
    return {"images_missing": missing, "of_those_unreadable": {**read_gap_unreadable(dest), **result.images_unreadable},
            "stacks_short_of_planes": result.z_short, "details": plans.named(lines)}
