"""An agent's run settings: what the person said, on a form nobody has touched, with what is left to ask.

:func:`settle` fills an ``AnalyzeFormState`` the way a person fills the form and hands it to the form's own
``analyze.domain.run_options``, so an agent's run and a person's with the same values are the same command. It never
reads a form that is open, a preset, a sidecar or ``QSettings``: the state starts from :func:`fresh_state`, and each
option that then differs has an origin, which is one of the three below. What decides which images are measured and how,
and is neither said nor written in the dataset, is a question and never a default.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from agent import plans
from agent.protocol import Refused, RunSettings, need
from analyze.advanced_controls import EXISTING_OUTPUT_OPTIONS
from analyze.domain.fields import _numeric_option_errors
from analyze.domain.run_options import run_options
from analyze.form_controls import (
    CELLPOSE_MODEL_OPTIONS,
    CLASSICAL_FOREGROUND_OPTIONS,
    CLASSICAL_SEEDS_OPTIONS,
    AnalyzeFormStore,
    seg_method_options,
)
from analyze.form_state import AnalyzeFormState, ChannelState
from analyze.nanowell_hook import nanowells_in_build
from analyze.tracking_hook import tracking_in_build
from analyze.z_stack_controls import option_values as z_option_values
from pipeline.zstack_record import handling_phrase
from services.remote_batch_step import UPLOAD_AHEAD_CHOICES
from services.run_detect import channel_option_errors
from util.channel_roles import LABELFREE_METHODS, guess_channel_role
from util.well_token import canonical_well_label

#: The three origins a setting can have, by the name the answer lists it under.
SAID, READ, DEFAULT = "said", "read_from_the_dataset", "app_defaults"

LABELFREE = LABELFREE_METHODS[0]
WATERSHED = "stardist_seeded_watershed_cell"
#: The shape metrics a fresh form ticks.
SHAPE_DEFAULTS = ("area", "eccentricity", "solidity", "perimeter")
#: The four settings that place a nanowell plate's tiles, by the form's option key.
GRID = {"tile_grid": "nanowell_grid", "scan_order": "nanowell_scan", "tile_overlap_percent": "nanowell_overlap_percent",
        "pixel_size_um": "nanowell_pixel_size_um"}


@dataclass
class Dataset:
    """What is known of the images to be analysed, read from them or promised by the conversion that is making them."""

    schema: str
    separator: str
    channels: list[str]
    #: Fields of view per well.
    wells: dict[str, int]
    timepoints: list[str]
    z_planes: int
    pixel_size_um: float | None
    #: A nanowell run has to be told how a well's tiles lie.
    tiles_need_describing: bool
    shortfall: str = ""


@dataclass
class Settled:
    """The run's options, where each came from, and what is still to be asked. ``opts`` means little until nothing is."""

    opts: dict
    origin: dict[str, str]
    questions: list[dict]
    warnings: list[str] = field(default_factory=list)


def fresh_state() -> AnalyzeFormState:
    """The state of an Analyze form just built: its fields' defaults, and the first choice of each pop-up that a widget
    would have put there. ``tests/test_agent_run_settings.py`` holds it to a real form's."""
    from analyze.qc_controls import shape_options

    state = AnalyzeFormState(
        existing_output=EXISTING_OUTPUT_OPTIONS[0][0], remote_upload_ahead=UPLOAD_AHEAD_CHOICES[0][0],
        cellpose_model=CELLPOSE_MODEL_OPTIONS[0][0], classical_foreground=CLASSICAL_FOREGROUND_OPTIONS[0][0],
        classical_seeds=CLASSICAL_SEEDS_OPTIONS[0][0])
    state.shape_features = [o.value for o in shape_options(None) if o.value in SHAPE_DEFAULTS]
    if nanowells_in_build():
        from analyze.nanowell_controls import default_values

        state.nanowell = default_values()
    return state


def options_of(state: AnalyzeFormState, z_planes: int) -> dict:
    """The run options the form would collect from *state*."""
    nanowell: dict = {}
    tracking: dict = {}
    if nanowells_in_build():
        from analyze.nanowell_controls import option_values

        nanowell = option_values(state)
    if tracking_in_build():
        from analyze.tracking_controls import option_values as tracking_values

        tracking = tracking_values(state)
    return run_options(state, background_map="", nanowell=nanowell, tracking=tracking,
                       z=z_option_values(AnalyzeFormStore(state), z_planes))


class _Filling:
    """One request being turned into a form state."""

    def __init__(self, said: RunSettings, data: Dataset, folder: str) -> None:
        self.said, self.data = said, data
        self.state = fresh_state()
        self.state.input_dir = folder
        self.origin = {"filename_schema": READ, "filename_sep": READ}
        self.questions: list[dict] = []
        self.warnings: list[str] = []

    def ask(self, settings: list[str], text: str, options: list | None = None) -> None:
        self.questions.append(plans.question(settings, text, options))

    def put(self, field_name: str, option: str, value) -> None:
        """Type *value*, which the person said, into a box of the form. Nothing said leaves the form's own."""
        if value is None:
            return
        text = f"{value:g}" if isinstance(value, float) else str(value)
        if field_name.startswith("nanowell_"):
            self.state.nanowell[field_name] = text
        else:
            setattr(self.state, field_name, text)
        self.origin[option] = SAID

    # ── each part of the form ──

    def plate(self) -> None:
        said = self.said
        if said.plate is None:
            self.ask(["plate"], "Is this an ordinary plate, or does every well hold an array of nanowells whose cells are to "
                                "be counted? The images do not say.", ["ordinary", "nanowell"])
            return
        if said.plate == "ordinary":
            return
        if not nanowells_in_build() or LABELFREE not in [o.value for o in seg_method_options(None)]:
            raise Refused("This build of All-Well has no nanowell analysis.")
        self.state.nanowell_on, self.state.method_locked, self.state.seg_method = True, True, LABELFREE
        self.origin["segmentation_method"] = SAID
        if said.nanowell_format is None:
            self.ask(["nanowell_format"], "Which nanowells does the plate have: 100 µm or 50 µm? The acquisition record does "
                                          "not say, and a wrong size counts the wrong places.", ["100um", "50um"])
        self.put("nanowell_format", "nanowell_format", said.nanowell_format)
        self.put("nanowell_cell_diameter_um", "nanowell_cell_diameter_um", said.cell_diameter_um)
        self._tiles()

    def _tiles(self) -> None:
        said = {name: getattr(self.said, name) for name in GRID}
        if not self.data.tiles_need_describing:
            given = [name for name, value in said.items() if value is not None]
            if given:
                raise Refused(f"{', '.join(given)} would not be used: the acquisition record already says where every tile "
                              "lies and how large a pixel is.")
            return
        unsaid = [name for name, value in said.items() if value is None]
        if unsaid:
            from analyze.domain.nanowell_fields import SCAN_CHOICES

            self.ask(unsaid, "The acquisition record does not say where each image lies in its well, or how large a pixel is. "
                             "Ask the person how each well was tiled: rows by columns of images (tile_grid, for example "
                             "\"5x5\"), the order they were taken in (scan_order, one of: " + ", ".join(SCAN_CHOICES) + "), how "
                             "much neighbours overlap (tile_overlap_percent), and the width of a pixel (pixel_size_um).")
        for name, option in GRID.items():
            self.put(option, option, said[name])

    def method(self) -> None:
        said, state = self.said, self.state
        if state.nanowell_on:
            return
        if said.segmentation_method is not None:
            need(said.segmentation_method, [o.value for o in seg_method_options(None)], "segmentation_method in this build")
            state.seg_method = said.segmentation_method
            self.origin["segmentation_method"] = SAID
        self.put("expected_nucleus_um", "expected_nucleus_um", said.nucleus_diameter_um)
        self.put("cellpose_diameter", "cellpose_diameter", said.cell_diameter_px)
        self.put("min_nucleus_area", "min_nucleus_area_px", said.min_nucleus_area_px)

    def channels(self) -> None:
        said, state, names = self.said, self.state, self.data.channels
        for token in [said.segmentation_channel, said.cytoplasm_channel, *(said.channels or [])]:
            if token is not None:
                need(token, names, "channel")
        roles = {name: guess_channel_role(name) for name in names}
        labelfree = state.seg_method in LABELFREE_METHODS
        segment = said.segmentation_channel or self._segmentation_channel(roles, labelfree)
        if state.seg_method == WATERSHED and said.cytoplasm_channel is None:
            self.ask(["cytoplasm_channel"], "This method finds each cell's body in a second channel. Which one is it?",
                     [n for n in names if n != segment])
        self.put("cytoplasm_token", "cytoplasm_token", said.cytoplasm_channel)
        if segment is None:
            return
        self.origin["nuclear_token"] = SAID if said.segmentation_channel else READ
        measured = [n for n in names if said.channels is None or n in said.channels]
        if labelfree:
            # The phase image is measured too, as the form lists it, and is the one channel marked Phase.
            measured, phase = [n for n in names if n in measured or n == segment], segment
        else:
            if segment in (said.channels or []):
                raise Refused(f"{segment} is the segmentation channel, where cells are found, and cannot also be one of the "
                              "channels measured. Leave it out of channels.")
            measured = [n for n in measured if n != segment]
            phase = next((n for n in measured if roles[n] == "phase"), "")
        if not [n for n in measured if n != phase]:
            raise Refused(f"There is no channel to measure besides {segment}. The images carry {', '.join(names)}.")
        state.nuclear_token = segment
        state.channels = [ChannelState(name=n, phase=n == phase) for n in measured]
        self.origin["fluor_tokens"] = READ if said.channels is None else SAID
        if phase:
            self.origin["phase_token"] = self.origin["nuclear_token"] if labelfree else READ

    def _segmentation_channel(self, roles: dict[str, str], labelfree: bool) -> str | None:
        wanted = "phase" if labelfree else "nuclear"
        fit = [name for name, role in roles.items() if role == wanted]
        if len(fit) == 1 and self.state.seg_method != "cellpose":
            return fit[0]
        if self.said.plate is None:
            return None             # which kind of channel is wanted waits for that answer
        what = ("the phase or brightfield image, in which the cells are found" if labelfree
                else "the stain that fills whole cells" if self.state.seg_method == "cellpose"
                else "the nuclear stain, in which the cells are found")
        found = f"{len(fit)} channels are named like one" if fit else "No channel is named like one"
        why = "This method can be given any stain" if self.state.seg_method == "cellpose" else found
        self.ask(["segmentation_channel"], f"Which channel is {what}? {why}.", list(roles))
        return None

    def wells(self) -> None:
        if self.said.wells is None:
            return
        known = {canonical_well_label(well) or well: well for well in self.data.wells}
        for well in self.said.wells:
            need(canonical_well_label(well), known, "well")
        if not self.said.wells:
            raise Refused("wells is empty. Leave it out to analyse every well.")
        self.state.only_wells = ", ".join(w for w in known if w in {canonical_well_label(w) for w in self.said.wells})
        self.origin["only_wells"] = SAID

    def z(self) -> None:
        if self.said.z_handling is not None and self.data.z_planes <= 1:
            raise Refused("z_handling chooses how Z stacks are measured, and these images hold one plane each.")
        self.put("z_handling", "z_handling", self.said.z_handling)
        if self.data.z_planes > 1 and self.said.z_handling is None:
            self.warnings.append(f"The images are stacks of {self.data.z_planes} planes. Nobody chose how to measure them, so "
                                 f"All-Well's default applies: the {handling_phrase(self.state.z_handling)}.")

    def refuse_what_would_not_be_used(self) -> None:
        """A setting this run has no use for is refused by name: dropped, it would read as in force."""
        said, method, nanowell = self.said, self.state.seg_method, self.state.nanowell_on
        unused = {
            "nanowell_format": not nanowell, "cell_diameter_um": not nanowell,
            **dict.fromkeys(GRID, not nanowell),
            "segmentation_method": nanowell and said.segmentation_method != LABELFREE,
            "cytoplasm_channel": method != WATERSHED, "min_nucleus_area_px": method != WATERSHED,
            "nucleus_diameter_um": method != "classical_threshold",
            "cell_diameter_px": nanowell or not method.startswith("cellpose")}
        named = [name for name, idle in unused.items() if idle and getattr(said, name) is not None]
        if named and said.plate is not None:
            raise Refused(f"{', '.join(named)} would not be used: this is a{' nanowell' if nanowell else 'n ordinary'} plate "
                          f"with the method {method}.")
        if said.nucleus_diameter_um is not None and self.data.pixel_size_um is None:
            raise Refused("nucleus_diameter_um would not be used: these images have no recorded pixel size, so a size in "
                          "micrometres has no meaning for them.")


def settle(said: RunSettings, data: Dataset, folder: str) -> Settled:
    """The run options for *said* over *data*, the dataset in *folder*."""
    form = _Filling(said, data, folder)
    form.state.filename_schema, form.state.filename_sep = data.schema, data.separator
    form.plate()
    form.method()
    form.refuse_what_would_not_be_used()
    form.channels()
    form.wells()
    form.z()
    opts = options_of(form.state, data.z_planes)
    if "z_handling" not in form.origin and opts["z_handling"]:
        form.origin["z_handling"] = DEFAULT
    if not form.questions:
        problems = [*_numeric_option_errors(opts), *channel_option_errors(opts)]
        if problems:
            raise Refused(" ".join(problems))
    if data.pixel_size_um is None and not form.state.nanowell_on:
        form.warnings.append("No pixel size is recorded for these images, so whatever All-Well would size in micrometres, "
                             "such as the background radius, keeps its default in pixels.")
    if data.shortfall:
        form.warnings.append(data.shortfall)
    return Settled(opts, form.origin, form.questions, form.warnings)


def _in_use(name: str, opts: dict, data: Dataset, remote: bool) -> bool:
    """Whether an option has any effect on the run *opts* describes. The form sends them all, whatever the method."""
    method, nanowell = opts["segmentation_method"], bool(opts.get("nanowell_format"))
    groups = {
        "stardist_": method.startswith("stardist"), "min_nucleus_": method == WATERSHED,
        "classical_": method == "classical_threshold",
        "expected_nucleus_": method == "classical_threshold" and data.pixel_size_um is not None,
        "cellpose_": method.startswith("cellpose") and not nanowell, "nanowell_scan": bool(opts.get("nanowell_grid")),
        "nanowell_": nanowell, "track_": bool(opts.get("track")), "remote_": remote,
        **dict.fromkeys(("tophat_radius_", "no_tophat_", "fft_", "mesh_"), opts["background"] != "none")}
    return next((used for prefix, used in groups.items() if name.startswith(prefix)), True)


#: Not settings of a run: where it reads, what the form no longer offers, and what the plan states elsewhere.
_NOT_SETTINGS = frozenset({"raw", "force_wells", "compress_input_well_folders", "compress_output_well_folders"})


def by_origin(settled: Settled, data: Dataset, *, remote: bool) -> dict:
    """The options in force, by where each came from. One that is blank is left out: the pipeline's own default applies."""
    out: dict = {SAID: {}, READ: {}, DEFAULT: {}}
    for name, value in settled.opts.items():
        if name not in _NOT_SETTINGS and value not in ("", None, []) and _in_use(name, settled.opts, data, remote):
            out[settled.origin.get(name, DEFAULT)][name] = value
    if data.pixel_size_um is not None:
        out[READ]["pixel_size_um"] = data.pixel_size_um
    return out
