"""An agent's run settings: what the person said, on a form nobody has touched, with what is left to ask.

:func:`settle` fills an ``AnalyzeFormState`` the way a person fills the form and hands it to the form without its window
(``analyze.agent_form``), so an agent's run and a person's with the same values are the same command, stopped by the same
checks. What the request has a field for is put there first; every other setting is then set by the control's own name. It never
reads a form that is open, a preset, a sidecar or ``QSettings``: the state starts from :func:`fresh_state`, and each
option that then differs has an origin, which is one of the three below. What decides which images are measured and how,
and is neither said nor written in the dataset, is a question and never a default.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from agent import plans
from agent.protocol import Refused, RunSettings, need
from agent.settings import Setting
from analyze.advanced_controls import EXISTING_OUTPUT_OPTIONS
from analyze.agent_form import CHANGES_NO_RESULT, FIELDS, WindowlessForm, role_name, settings_of
from analyze.form_controls import (
    CELLPOSE_MODEL_OPTIONS,
    CLASSICAL_FOREGROUND_OPTIONS,
    CLASSICAL_SEEDS_OPTIONS,
    seg_method_options,
)
from analyze.form_state import AnalyzeFormState, ChannelState
from analyze.nanowell_hook import nanowell_modules
from analyze.tracking_hook import tracking_in_build
from pipeline.zstack_record import handling_phrase
from services.remote_batch_step import UPLOAD_AHEAD_CHOICES
from services.run_detect import channel_option_errors
from util.channel_roles import LABELFREE_METHODS, guess_channel_role
from util.well_token import blank_wells_for_run, canonical_well_label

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
    #: What the scan of the images says of their stacks (``analyze.z_stack_controls.scan_facts``).
    z: dict = field(default_factory=dict)
    #: Whether the images are still being made, so that nothing can be asked of them.
    waiting: bool = False


@dataclass
class Settled:
    """The run's options, where each came from, and what is still to be asked. ``opts`` means little until nothing is."""

    opts: dict
    origin: dict[str, str]
    questions: list[dict]
    warnings: list[str] = field(default_factory=list)
    #: The form these options were collected from.
    form: WindowlessForm | None = None
    #: Each setting that is not All-Well's default, with where it came from (:func:`_not_default`).
    in_force: list[dict] = field(default_factory=list)


def fresh_state() -> AnalyzeFormState:
    """The state of an Analyze form just built: its fields' defaults, and the first choice of each pop-up that a widget
    would have put there. ``tests/test_agent_run_settings.py`` holds it to a real form's."""
    from analyze.qc_controls import shape_options

    state = AnalyzeFormState(
        existing_output=EXISTING_OUTPUT_OPTIONS[0][0], remote_upload_ahead=UPLOAD_AHEAD_CHOICES[0][0],
        cellpose_model=CELLPOSE_MODEL_OPTIONS[0][0], classical_foreground=CLASSICAL_FOREGROUND_OPTIONS[0][0],
        classical_seeds=CLASSICAL_SEEDS_OPTIONS[0][0])
    state.shape_features = [o.value for o in shape_options(None) if o.value in SHAPE_DEFAULTS]
    nanowells = nanowell_modules()
    if nanowells is not None:
        state.nanowell = nanowells[0].default_values()
    return state


class _Filling:
    """One request being turned into a form state."""

    def __init__(self, said: RunSettings, data: Dataset, folder: str, remote: str | None) -> None:
        self.said, self.data = said, data
        self.form_state = fresh_state()
        self.form_state.input_dir, self.form_state.remote_name = folder, remote
        for name, value in {"z_stacks": data.z_planes, **data.z}.items():
            setattr(self.form_state, name, value)
        self.origin = dict.fromkeys(("filename_schema", "filename_sep"), READ if said.filename_schema is None else SAID)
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
            self.form_state.nanowell[field_name] = text
        else:
            setattr(self.form_state, field_name, text)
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
        if nanowell_modules() is None or LABELFREE not in [o.value for o in seg_method_options(None)]:
            raise Refused("This build of All-Well has no nanowell analysis.")
        self.form_state.nanowell_on, self.form_state.method_locked, self.form_state.seg_method = True, True, LABELFREE
        self.origin["segmentation_method"] = SAID
        if said.nanowell_format is None:
            self.ask(["nanowell_format"], "Which nanowells does the plate have: 100 µm or 50 µm, or another size (custom, "
                                          "with its diameter and pitch in other)? The acquisition record does not say, and a "
                                          "wrong size counts the wrong places.", ["100um", "50um", "custom"])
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
            scans = ", ".join(nanowell_modules()[0].SCAN_CHOICES)
            self.ask(unsaid, "The acquisition record does not say where each image lies in its well, or how large a pixel is. "
                             "Ask the person how each well was tiled: rows by columns of images (tile_grid, for example "
                             "\"5x5\"), the order they were taken in (scan_order, one of: " + scans + "), how "
                             "much neighbours overlap (tile_overlap_percent), and the width of a pixel (pixel_size_um).")
        for name, option in GRID.items():
            self.put(option, option, said[name])

    def method(self) -> None:
        said, state = self.said, self.form_state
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
        said, state, names = self.said, self.form_state, self.data.channels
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
        if len(fit) == 1 and self.form_state.seg_method != "cellpose":
            return fit[0]
        if self.said.plate is None:
            return None             # which kind of channel is wanted waits for that answer
        what = ("the phase or brightfield image, in which the cells are found" if labelfree
                else "the stain that fills whole cells" if self.form_state.seg_method == "cellpose"
                else "the nuclear stain, in which the cells are found")
        found = f"{len(fit)} channels are named like one" if fit else "No channel is named like one"
        why = "This method can be given any stain" if self.form_state.seg_method == "cellpose" else found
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
        self.form_state.only_wells = ", ".join(w for w in known if w in {canonical_well_label(w) for w in self.said.wells})
        self.origin["only_wells"] = SAID

    def z(self) -> None:
        if self.said.z_handling is not None and self.data.z_planes <= 1:
            raise Refused("z_handling chooses how Z stacks are measured, and these images hold one plane each.")
        if self.data.waiting and self.said.z_handling in ("plane", "volume"):
            raise Refused(f"z_handling {self.said.z_handling} rests on which planes the images hold and how far apart they are, "
                          "which is known once the conversion has ended. Plan the run then.")
        self.put("z_handling", "z_handling", self.said.z_handling)
        if self.data.z_planes > 1 and self.said.z_handling is None:
            self.warnings.append(f"The images are stacks of {self.data.z_planes} planes. Nobody chose how to measure them, so "
                                 f"All-Well's default applies: the {handling_phrase(self.form_state.z_handling)}.")

    def refuse_what_would_not_be_used(self) -> None:
        """A setting this run has no use for is refused by name: dropped, it would read as in force."""
        said, method, nanowell = self.said, self.form_state.seg_method, self.form_state.nanowell_on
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


def settle(said: RunSettings, data: Dataset, folder: str, *, remote: str | None = None, replace: bool = False) -> Settled:
    """The run options for *said* over *data*, the dataset in *folder*, on the connection *remote* or this computer."""
    filling = _Filling(said, data, folder, remote)
    filling.form_state.filename_schema, filling.form_state.filename_sep = data.schema, data.separator
    filling.plate()
    filling.method()
    filling.refuse_what_would_not_be_used()
    filling.channels()
    filling.wells()
    filling.z()
    form = WindowlessForm(filling.form_state, waiting=data.waiting)
    form.replacing = replace
    opts = form._collect_run_options()
    if "z_handling" not in filling.origin and opts["z_handling"]:
        filling.origin["z_handling"] = DEFAULT
    in_force: list[dict] = []
    if filling.questions:
        # What a setting can be depends on the answers. Only a name that is none is refused before they are there.
        rows = [role_name(channel) for channel in data.channels]
        settings_of(form).need_offered({name: value for name, value in said.other.items() if name not in rows})
    else:
        _track_here(form, asked=said.other.get("analyze_track_on") is True)
        _take(form, said.other)
        if data.waiting:
            _refuse_wells_not_promised(said.other, data.wells)
        now = form._collect_run_options()
        filling.origin |= {name: SAID for name, value in now.items() if name not in opts or value != opts[name]}
        opts = now
        filling.warnings += form.said
        in_force = _not_default(form, said, filling.origin)
    if data.pixel_size_um is None and not filling.form_state.nanowell_on:
        filling.warnings.append("No pixel size is recorded for these images, so whatever All-Well would size in micrometres, "
                                "such as the background radius, keeps its default in pixels.")
    if data.shortfall:
        filling.warnings.append(data.shortfall)
    return Settled(opts, filling.origin, filling.questions, filling.warnings, form, in_force)


def _track_here(form: WindowlessForm, *, asked: bool) -> None:
    """Put on the form what this computer can do about tracking, which the form's own check would. Asking the Python that
    tracks takes seconds, so it is done only for a run that would track here."""
    if not tracking_in_build():
        return
    try:
        from analyze import tracking_local
    except ImportError:         # a build may delete the feature's files
        return
    from services.tracking_env import LocalTracking, check_local_tracking, static_problem

    state, python = form._form_state, tracking_local.saved_python()
    result = LocalTracking(python, static_problem(python))
    if result.problem is None and not (asked and state.remote_name is None and not state.nanowell_on):
        state.track_local = "checking"
        return
    if result.problem is None:
        result = check_local_tracking(python)
    state.track_local, state.track_local_result = tracking_local.state_of(result), result


def _untouched(form: WindowlessForm) -> dict[str, Setting]:
    """Every control of a form of the same dataset, on the same connection, that nobody has touched."""
    state = form._form_state
    fresh = fresh_state()
    fresh.remote_name, fresh.z_stacks = state.remote_name, state.z_stacks
    fresh.channels = [ChannelState(name=row.name, phase=row.name == form.phase_as_read) for row in state.channels]
    return settings_of(WindowlessForm(fresh), whole=True).every()


def defaults_of(form: WindowlessForm) -> dict:
    """What every control of *form* reads before anything is said, as an agent gives it."""
    return {name: setting.said() for name, setting in _untouched(form).items()}


#: Settings that name wells whose images a run needs.
_NAME_WELLS = ("analyze_background_well", "analyze_pos_control_well", "analyze_neg_control_well", "analyze_nanowell_empty_well")


def _refuse_wells_not_promised(other: dict, wells: dict[str, int]) -> None:
    """The form asks the images which wells there are. Of a dataset still being made, the conversion's plan says it."""
    for name in _NAME_WELLS:
        missing = [w for w in blank_wells_for_run(str(other.get(name, "")), "") if canonical_well_label(w) not in wells]
        if missing:
            raise Refused(f"{name} names {', '.join(missing)}, and the conversion makes {', '.join(wells)}.")


def _take(form: WindowlessForm, other: dict) -> None:
    """Set the controls *other* names, and refuse what the form would not run or what would change nothing."""
    settings, untouched = settings_of(form), _untouched(form)
    settings.apply(other)
    problems = form.problems() or channel_option_errors(form._collect_run_options())
    if problems:
        raise Refused(" ".join(problems))
    for name, setting in settings.offered().items():
        if name in other and setting.said() != untouched[name].said() and form.changes_nothing(name, untouched[name].held()):
            raise Refused(f"{name} ({setting.label()}) would change nothing in this run, with the other settings as they are. "
                          "Leave it out.")


#: Said by another part of the plan: where the run goes, and what *Plate type* says already.
_STATED_ELSEWHERE = frozenset({"analyze_run_on", "analyze_nanowell_mode"})
#: The controls that hold what was read from the dataset, by the option whose origin says so.
_READ_INTO = {"analyze_filename_schema": "filename_schema", "analyze_seg_channel": "nuclear_token"}


def _not_default(form: WindowlessForm, said: RunSettings, origin: dict[str, str]) -> list[dict]:
    """Each setting that is not at All-Well's default, as ``agent.settings`` states one, and whether results depend on it."""
    settings, defaults = settings_of(form, whole=True), defaults_of(form)
    now = {name: setting.said() for name, setting in settings.every().items()}
    given = {name: now[name] for name, where in FIELDS.items() if name in now and getattr(said, where, None) is not None}
    before = {**defaults, **{name: now[name] for name, option in _READ_INTO.items() if origin.get(option) == READ}}
    def default_reads(name: str) -> dict:
        reads = settings.every()[name].reads(defaults[name])
        return {"default_reads": reads["reads"]} if reads else {}

    return [{**one, **default_reads(one["name"]), "changes_results": one["name"] not in CHANGES_NO_RESULT}
            for one in settings.not_default({**given, **said.other}, defaults, before) if one["name"] not in _STATED_ELSEWHERE]


def _in_use(name: str, opts: dict, data: Dataset, remote: bool) -> bool:
    """Whether an option has any effect on the run *opts* describes. The form sends them all, whatever the method."""
    method, nanowell = opts["segmentation_method"], bool(opts.get("nanowell_format"))
    groups = {
        "stardist_": method.startswith("stardist"), "min_nucleus_": method == WATERSHED,
        "classical_": method == "classical_threshold",
        "expected_nucleus_": method == "classical_threshold" and data.pixel_size_um is not None,
        "cellpose_": method.startswith("cellpose") and not nanowell, "nanowell_scan": bool(opts.get("nanowell_grid")),
        "nanowell_": nanowell,
        **dict.fromkeys(("shape_features", "qc_", "measure_focus", "focus_", "tophat_dtype", "phase_output"), not nanowell),
        "track_": bool(opts.get("track")), "remote_": remote,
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
