"""Convert OME-TIFF, asked for by an AI agent: the converter page's planning and executor behind the agent's questions.

What holds for every format is ``datasets/core/agent_conversion.py``. An OME-TIFF states positions, and hardly ever wells,
so where they lie is always asked. What the page would fill in from the file's stage coordinates goes with the question as
``suggested``: settings to show the person, and never applied by themselves, because the coordinates give the shape of the
scan and not the well it began in.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import tifffile

from agent import plans
from agent.job_process import Job
from agent.protocol import Refused
from datasets.core.agent_conversion import GRID_SETTINGS, HOW_IT_WAS_SCANNED, PACKED_SETTINGS, PackedConversion, ending, no_path, one_file
from datasets.ome_import import ome_import_compute
from datasets.ome_import.apply import convert_with_result
from datasets.ome_import.controls import build_specs
from datasets.ome_import.ome_import_compute import (
    LayoutSuggestion,
    OmeImportError,
    infer_layout,
    oriented,
    read_layout,
    resolved_params,
    suggest_layout,
)
from pipeline.ome_acquisition import ome_tile_sources
from pipeline.ome_explode import companion_files, read_end_image
from ui.controls.spec import ControlSpec

_TIFF = (".tif", ".tiff")


class OmeConversion(PackedConversion):
    FORMAT, NOUN = "ome_tiff", "an OME-TIFF file"
    SETTINGS = PACKED_SETTINGS | {"frame_order", "well_order", "flip_x", "flip_y"}
    TOOL, ERRORS = ome_import_compute, (OmeImportError,)

    def work_out(self) -> None:
        self.refuse_nonsense()
        folder = self.source if self.source.is_dir() else self.source.parent
        self.beside = ending(folder, _TIFF)
        self.layout, which = None, None
        given = self.source
        if given.is_dir():
            named = ending(folder, (".ome.tif", ".ome.tiff")) or self.beside
            self.source, which = one_file(self.source, named, "OME-TIFF")
            self.files = named
        if not which:
            self.files = [self.source]
        self.keep_clear()
        if which:
            self.questions.append(which)
        else:
            self._read()
            if given.is_dir():
                self.leave_out_the_rest(given)
            else:
                self.leave_out("other TIFF files beside it", [p.name for p in self.beside if p not in self.files])
        self.look_at_the_destination()

    def read_settings(self) -> Any:
        settings = self.settings
        # The converter has no default for the grid. It is not read before it was given: until then it is a question.
        return super().read_settings(grid_rows=settings.grid_rows or 1, grid_cols=settings.grid_cols or 1)

    def refuse_nonsense(self) -> None:
        settings, params = self.settings, self.params
        given = [n for n in GRID_SETTINGS if getattr(settings, n) is not None]
        if settings.well_order and given:
            raise Refused(f"well_order names every well in the order it was imaged, so {', '.join(given)} cannot be given "
                          "beside it. Give one or the other.")
        self.refuse_problems(self.TOOL.RawFields(
            rows="" if settings.grid_rows is None else str(settings.grid_rows),
            cols="" if settings.grid_cols is None else str(settings.grid_cols), well_order=params.well_order,
            **{**self.boxes(), "workers": "" if not params.workers else str(params.workers)}))

    # ── the file ────────────────────────────────────────────────────────────

    def _read(self) -> None:
        source, settings = self.source, self.settings
        try:
            self.layout = layout = read_layout(source)
        except OmeImportError as exc:
            raise Refused(str(exc) if source.name in str(exc) else f"{source.name} cannot be read: {exc}") from exc
        others = companion_files(source)
        away = [p for p in others if p.parent.resolve() != source.parent.resolve()]
        if away:
            raise Refused(f"{source.name} names images in files of another folder ({away[0]}), which are not read. Put the "
                          "files of the set in one folder.")
        unsound = layout.validation_report(source.name)
        if unsound:
            raise Refused(unsound)
        self.files = [source, *sorted(p for p in others if p.is_file())]
        self._look_at_the_images()
        if not layout.single_image and settings.frame_order:
            raise Refused("frame_order is for a file that is one long sequence of frames. This one holds each position as an "
                          "image of its own, with its timepoints in it.")
        open_wells = self._ask_about_the_layout()
        self.ask_about_planes(layout.z_depths()[1], "this file holds")
        self.params = resolved_params(self.params, layout)
        if not open_wells:
            self.make_the_plan(layout)
            self.fields = dict.fromkeys(self.plan.well_labels, self.plan.fovs_per_well)
            self.writes = self.plan.selected_wells or self.plan.well_labels

    def _look_at_the_images(self) -> None:
        """The size and kind of an image, and whether this installation can decode one: the first, then the last."""
        try:
            first = read_end_image(self.source, last=False)
        except Exception as exc:
            raise Refused(f"The images of {self.source.name} cannot be read here: {exc}") from exc
        self.height, self.width, self.dtype = *first.shape, first.dtype
        self.end = ""
        try:
            read_end_image(self.source, last=True)
        except Exception as exc:
            self.end = (f"The last image of the file cannot be read, so the file is cut short: {exc} A conversion stops at "
                        "the first image it cannot read.")
        with tifffile.TiffFile(str(self.source)) as tf:
            sources = ome_tile_sources(tf.ome_metadata)
        sizes = {tile.pixel_size_um[0] if tile.pixel_size_um else None for tile in sources.values()}
        self.pixel_size_um = sizes.pop() if len(sizes) == 1 else None

    # ── what is asked ───────────────────────────────────────────────────────

    def _suggestion(self) -> LayoutSuggestion | None:
        """What the page would fill in from the file's own coordinates, at the origin given or the file's own."""
        layout = oriented(self.layout, flip_x=self.settings.flip_x, flip_y=self.settings.flip_y)
        inferred, origin = infer_layout(layout), self.settings.origin
        found = suggest_layout(layout, origin or "A01", inferred=inferred)
        if found and found.origin and origin is None:
            found = suggest_layout(layout, found.origin, inferred=inferred) or found
        return found

    def _suggested(self, found: LayoutSuggestion) -> dict:
        given: dict = {"fovs_per_well": found.fovs_per_well}
        if self.layout.single_image and found.frame_order:
            given["frame_order"] = found.frame_order
        if found.well_order:
            return {**given, "well_order": list(found.well_order)}
        given.update(grid_rows=found.rows, grid_cols=found.cols, direction=found.direction, serpentine=found.serpentine)
        origin = self.settings.origin or found.origin
        return {**given, "origin": origin} if origin else given

    def _ask_about_the_layout(self) -> bool:
        settings, layout, asked = self.settings, self.layout, []
        unsaid = [] if settings.well_order else [n for n in GRID_SETTINGS if getattr(settings, n) is None]
        if unsaid:
            whole = len(unsaid) == len(GRID_SETTINGS)
            asked.append(plans.question([*unsaid, *(["well_order"] if whole else [])], (
                f"The file holds {self._holds()} and does not say with certainty which wells they are of. {HOW_IT_WAS_SCANNED}"
                + (" A scan that is no full rectangle is given by well_order instead: its wells, in the order they were "
                   "imaged." if whole else ""))))
        if layout.single_image and layout.n_frames > 1 and settings.frame_order is None:
            asked.append(plans.question(["frame_order"], (
                f"The file is one sequence of {layout.n_frames} frames. Is every frame another place, with no time in it "
                "(\"single\"); or were all places imaged once, then all again at the next timepoint (\"pos_in_time\"); or was "
                "each place imaged through all its timepoints before the next (\"time_in_pos\")?"),
                ["single", "pos_in_time", "time_in_pos"]))
        elif settings.frame_order in ("pos_in_time", "time_in_pos") and settings.fovs_per_well is None:
            asked.append(plans.question(["fovs_per_well"], "How many fields of view were imaged in each well? The frames "
                                                           "cannot be divided into places and timepoints without it."))
        if asked:
            found = self._suggestion()
            if found:
                asked[0]["suggested"] = self._suggested(found)
                asked[0]["question"] += (
                    f" The positions recorded in the file describe {found.describe()}. That is under suggested: show it to "
                    "the person and give it as settings only if they agree. If the picture is mirrored, plan again with "
                    "flip_x or flip_y."
                    + ("" if self.settings.origin or found.origin else " The file does not say which well the scan began in: "
                       + ("the wells suggested are counted from A01. If it began elsewhere, give origin alone and plan again."
                          if found.well_order else "ask for the origin.")))
        self.questions += asked
        return bool(asked)

    def _holds(self) -> str:
        layout = self.layout
        return f"{layout.n_frames} frame(s) in one sequence" if layout.single_image else f"{layout.n_positions} position(s)"

    def page(self) -> dict[str, ControlSpec]:
        return build_specs(pick_source=no_path, pick_dest=no_path, dest_rule=no_path)

    def no_use(self, name: str) -> str:
        if name == "frame_order" and self.layout is not None and not self.layout.single_image:
            return "it is for a file that is one long sequence of frames, and this one holds each position as an image."
        if name in GRID_SETTINGS:
            return "well_order names every well already." if self.settings.well_order else ""
        if name == "well_source":
            return "an OME-TIFF file names no wells, so they always come from the grid or from well_order."
        return super().no_use(name)

    # ── the answer ──────────────────────────────────────────────────────────

    def found(self) -> dict | None:
        layout, plan = self.layout, self.plan
        if layout is None:
            return None
        pixel = f"{self.pixel_size_um:g} um" if self.pixel_size_um else "not stated in the file"
        return {
            "wells": plan.well_labels if plan else [],
            "wells_named_by": None if plan is None else "the order given" if plan.hand_drawn else "the grid",
            "fields_per_well": self.fields, "channels": list(layout.channel_names),
            "timepoints": plan.source_timepoint_tokens if plan else [] if layout.single_image else list(layout.timepoint_tokens),
            "z_planes": layout.z_depths()[1], "image_px": [self.width, self.height],
            "metadata": f"Pixel size: {pixel}. The file holds {self._holds()}, {len(layout.stage_positions)} with a recorded "
                        "stage position."}

    def summary(self) -> str:
        whole = self.plan.summary()
        if len(self.writes) == len(self.plan.well_labels):
            return whole
        return f"{len(self.writes)} of these wells ({', '.join(self.writes)}): {whole}"

    def size_of(self, wells: list[str]) -> tuple[int, int]:
        plan, labels = self.plan, self.plan.well_labels
        positions = [labels.index(well) * plan.fovs_per_well + n for well in wells for n in range(plan.fovs_per_well)]
        each = plan.n_timepoints * len(plan.channels)
        planes = sum(self.planes(self.layout.depth_at(p)) for p in positions)
        return len(positions) * each, planes * each * self.width * self.height * self.dtype.itemsize

    def notes(self) -> list[str]:
        if self.layout is None:
            return []
        shallowest, deepest = self.layout.z_depths()
        settled = not self.questions
        return [self.plan.timepoint_warning if self.plan else self.layout.timepoint_note, self.end,
                f"The positions differ in depth, from {shallowest} to {deepest} Z planes." if shallowest != deepest else "",
                "flip_x and flip_y change only the layout that is suggested. The wells used are the ones given."
                if settled and (self.settings.flip_x or self.settings.flip_y) else ""]

    def makes(self) -> dict:
        return self.promise(self.planes(self.layout.z_depths()[1]), self.pixel_size_um)

    def convert(self, job: Job, on_well: Callable[[str, int, int], None]) -> dict:
        summary, result = self.through(convert_with_result, job, on_well)
        # The reader refuses a file that declares images it does not hold, so what ends well is whole.
        return self.made(summary, result, None)


