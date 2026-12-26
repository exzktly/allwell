"""Convert ND2, asked for by an AI agent: the converter page's planning and executor behind the agent's questions.

What holds for every format is ``datasets/core/agent_conversion.py``. An ND2 file is a whole acquisition, so one file is
converted into one dataset: a folder that holds several is a question, and the others are named as left out.
"""

from __future__ import annotations

from collections.abc import Callable

import numpy as np

from agent.job_process import Job
from agent.protocol import Refused
from datasets.core.agent_conversion import HOW_IT_WAS_SCANNED, PackedConversion, ending, no_path, one_file
from datasets.nd2_import import nd2_import_compute
from datasets.nd2_import.apply import convert_with_result
from datasets.nd2_import.controls import build_specs
from datasets.nd2_import.nd2_import_compute import Nd2ImportError, read_source, resolved_params
from pipeline.nd2_explode import timepoint_tokens
from pipeline.nd2_read import Nd2Reader, Nd2ReadError, read_stage_calibration
from ui.controls.spec import ControlSpec


class Nd2Conversion(PackedConversion):
    FORMAT, NOUN = "nd2", "an ND2 file"
    TOOL, ERRORS = nd2_import_compute, (Nd2ImportError, Nd2ReadError)

    def work_out(self) -> None:
        self.refuse_nonsense()
        folder = self.source if self.source.is_dir() else self.source.parent
        self.beside = ending(folder, (".nd2",))
        self.layout, which = None, None
        given = self.source
        if given.is_dir():
            self.source, which = one_file(self.source, self.beside, "ND2")
        self.files = self.beside if which else [self.source]
        self.keep_clear()
        if which:
            self.questions.append(which)
        else:
            if given.is_dir():
                self.leave_out_the_rest(given)
            else:
                self.leave_out("other ND2 files beside it, each a plate of its own",
                               [p.name for p in self.beside if p != self.source])
            self._read()
        self.look_at_the_destination()

    def _read(self) -> None:
        self.layout = layout = read_source(self.source)
        if layout.warnings and not layout.n_positions:
            raise Refused(f"{self.source.name}: {layout.warnings[0]}")
        unsound = layout.validation_report(self.source.name)
        if unsound:
            raise Refused(unsound)
        problem = layout.well_mapping_problem()
        open_wells = self.ask_about_wells(problem and (
            f"The file does not say which well each position is in: {problem} The plate grid is well_source \"grid\". "
            f"{HOW_IT_WAS_SCANNED}"))
        self.ask_about_planes(layout.size_z, "this file holds")
        self.params = resolved_params(self.params, layout)
        if not open_wells:
            self.make_the_plan(layout)
            self.fields = dict.fromkeys(self.plan.well_labels, self.plan.fovs_per_well)
            self.writes = self.plan.selected_wells or self.plan.well_labels

    def page(self) -> dict[str, ControlSpec]:
        return build_specs(pick_source=no_path, source_rule=no_path, pick_dest=no_path, dest_rule=no_path)

    def found(self) -> dict | None:
        layout, plan = self.layout, self.plan
        if layout is None:
            return None
        _stages, pixel, step = read_stage_calibration(self.source)
        metadata = f"Pixel size: {f'{pixel[0]:g} x {pixel[1]:g} um' if pixel else 'not calibrated in the file'}."
        if layout.size_z > 1:
            metadata += f" Z step: {f'{step:g} um' if step else 'not stated'}."
        return {
            "wells": plan.well_labels if plan else [],
            "wells_named_by": None if plan is None else "the file" if plan.from_file else "the grid",
            "fields_per_well": self.fields, "channels": list(layout.channel_names),
            "timepoints": timepoint_tokens(layout)[0], "z_planes": layout.size_z,
            "image_px": [layout.width, layout.height], "metadata": metadata}

    def size_of(self, wells: list[str]) -> tuple[int, int]:
        layout = self.layout
        images = sum(self.fields[well] for well in wells) * self.plan.n_timepoints * len(self.plan.channels)
        return images, (images * self.planes(layout.size_z) * layout.width * layout.height
                        * np.dtype(layout.dtype).itemsize)

    def notes(self) -> list[str]:
        if self.layout is None:
            return []
        return [timepoint_tokens(self.layout)[1], *self.layout.warnings, self._end_of_the_file()]

    def _end_of_the_file(self) -> str:
        """An acquisition that was broken off, or a copy that was, lacks its last images and states them all the same."""
        layout = self.layout
        try:
            with Nd2Reader(self.source, layout) as reader:
                reader.read_projection(layout.n_positions - 1, layout.size_t - 1, 0, [layout.size_z - 1])
        except (Nd2ReadError, OSError) as exc:
            return (f"The last image the file names cannot be read, so the file is cut short or the scan was broken off: {exc} "
                    "A conversion stops at the first image it cannot read.")
        return ""

    def makes(self) -> dict:
        pixel = read_stage_calibration(self.source)[1]
        return self.promise(self.planes(self.layout.size_z), pixel[0] if pixel else None)

    def convert(self, job: Job, on_well: Callable[[str, int, int], None]) -> dict:
        summary, result = self.through(convert_with_result, job, on_well)
        # An image that cannot be read ends the conversion, so one that ends well is whole.
        return self.made(summary, result, None)
