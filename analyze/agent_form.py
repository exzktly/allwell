"""The Analyze form without its window, for an agent's run: every control it has, and every check it makes.

:class:`WindowlessForm` is assembled from the form's own section mixins over the form's own typed state, so what stops a
run here is what stops it under the Run button, in the same words and order. Nothing is drawn: the mixins' validators
read the state and a few names this class gives them. :func:`settings_of` offers the form's controls to an agent through
``agent.settings``, read off the control specs of the form's sections (:func:`_specs`), so a control added to a section
reaches the agent with nothing to change here.

What is written here by hand is what no spec says: the controls the request has a field of its own for (:data:`FIELDS`),
the two an agent is not given (:data:`WITHHELD`), the ones no result depends on (:data:`CHANGES_NO_RESULT`), and why the
form does not show a control or a run does not read it (:meth:`WindowlessForm.unused`), because the form shows and hides
whole sections and pages. ``tests/test_agent_run_every_setting.py`` holds that last part to the real form.
"""

from __future__ import annotations

import copy
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

from agent.settings import Settings, Source
from analyze import advanced_controls, bg_map_controls, form_controls, qc_controls, z_stack_controls
from analyze.auto_threshold_section import AnalyzeAutoThresholdSectionMixin
from analyze.bg_map import AnalyzeBackgroundMapMixin
from analyze.channel_rows import AnalyzeChannelRowsMixin
from analyze.domain.form_shared import FormShared
from analyze.domain.run_options import run_options
from analyze.form_controls import AnalyzeFormStore
from analyze.form_state import AnalyzeFormState
from analyze.nanowell_hook import nanowell_modules, nanowell_section_mixin
from analyze.qc_section import AnalyzeQCSectionMixin
from analyze.run_problems import AnalyzeRunProblemsMixin
from analyze.seg_params import AnalyzeSegParamsMixin
from analyze.tracking_hook import tracking_controls_module, tracking_section_mixin
from analyze.well_scope import AnalyzeRunScopeMixin
from analyze.z_stack_section import ZStackSection
from ui.controls import spec as k
from ui.controls.spec import ControlSpec
from util.schema import parse_schema, validate_schema
from util.well_token import format_background_well_map, parse_background_well_map

#: ``{spec id: the field of the request that sets it}``.
FIELDS = {
    "analyze_plate_type": "plate", "analyze_nanowell_mode": "plate", "analyze_nanowell_format": "nanowell_format",
    "analyze_seg_method": "segmentation_method", "analyze_seg_channel": "segmentation_channel",
    "analyze_cytoplasm": "cytoplasm_channel", "analyze_min_nucleus_area": "min_nucleus_area_px",
    "analyze_expected_nucleus_um": "nucleus_diameter_um", "analyze_cellpose_diameter": "cell_diameter_px",
    "analyze_nanowell_cell_diameter_um": "cell_diameter_um", "analyze_only_wells": "wells",
    "analyze_z_handling": "z_handling", "analyze_nanowell_grid": "tile_grid", "analyze_nanowell_scan": "scan_order",
    "analyze_nanowell_overlap_percent": "tile_overlap_percent", "analyze_nanowell_pixel_size_um": "pixel_size_um",
    "analyze_filename_schema": "filename_schema", "analyze_run_on": "run_on"}
#: Controls an agent is not given, with the reason it is told.
WITHHELD = {
    "analyze_auto_detect": "a plan always reads the file names itself, so nothing is left to find out when the run starts.",
    "analyze_add_detected_channels": "a plan always reads which channels the images have and measures every one, unless "
                                     "channels names some.",
}
#: Settings that change how a run works and none of its numbers.
CHANGES_NO_RESULT = frozenset({
    "analyze_run_check", "analyze_phase_reference", "analyze_tophat_source_dtype", "analyze_tf_threads", "analyze_workers",
    "analyze_cpu_only", "analyze_allow_low_disk", "analyze_scratch_dir",
    "analyze_remote_batch_size", "analyze_remote_upload_ahead", "analyze_cleanup_remote", "analyze_dry_run_cleanup"})
#: What a control is called where its label says it only beside the card or the box it stands in.
CALLED = {
    "analyze_no_tophat_nir": "No background subtraction in the image segmentation runs on",
    "analyze_no_tophat_fluor": "No background subtraction in the saved and measured images (every channel)",
    "analyze_tophat_radius_nir": "Background radius, segmentation channel (px)",
    "analyze_tophat_radius_fluor": "Background radius, saved and measured images, every channel (px)",
    "analyze_fft_small_nir": "Small-structure cutoff, segmentation channel (px)",
    "analyze_fft_small_fluor": "Small-structure cutoff, saved and measured images, every channel (px)",
    "analyze_qc_min_area": "Smallest cell kept (px)", "analyze_qc_max_area": "Largest cell kept (px)",
    "analyze_qc_min_solidity": "Lowest solidity kept (0-1)", "analyze_stardist_tile_px": "Largest StarDist tile (px)",
    "analyze_cellpose_model": "Cellpose model", "analyze_track_model": "Tracking model",
    "analyze_classical_foreground": "How cells are told from the background",
    "analyze_auto_threshold": "Auto-threshold", "analyze_auto_threshold_method": "Auto-threshold method",
    "analyze_z_plane": "Plane that is measured", "analyze_z_range": "Planes that are used",
    "analyze_track_mode": "Linking of tracks", "analyze_nanowell_segment_on": "Images nanowell cells are found on",
    "analyze_nanowell_segment_scope": "Part of the image nanowell cells are found in",
    "analyze_nanowell_model": "Cellpose model for nanowell cells",
    "analyze_nanowell_flow_threshold": "Flow threshold for nanowell cells",
    "analyze_nanowell_cellprob_threshold": "Cell-prob threshold for nanowell cells",
    "analyze_nanowell_resize": "Resize of nanowell images", "analyze_remote_batch_size": "Batch size of a remote run",
    "analyze_remote_upload_ahead": "Batches uploaded ahead"}
#: Settings that name a folder: what the run does there.
FOLDERS = {"analyze_scratch_dir": "writes", "analyze_nanowell_registration": "reads"}

_STARDIST = ("stardist_nuclei", "stardist_seeded_watershed_cell")
_CELLPOSE = ("cellpose", "cellpose_labelfree")
#: The methods each of the form's per-method controls belongs to (the pages of ``analyze.seg_params``).
_METHODS = {
    "analyze_stardist_prob": _STARDIST, "analyze_stardist_nms": _STARDIST, "analyze_stardist_tile_px": _STARDIST,
    "analyze_cytoplasm": _STARDIST[1:], "analyze_min_nucleus_area": _STARDIST[1:],
    "analyze_cellpose_model": _CELLPOSE[:1], "analyze_cellpose_nuclei_channel": _CELLPOSE[:1],
    "analyze_cellpose_diameter": _CELLPOSE, "analyze_cellpose_flow": _CELLPOSE, "analyze_cellpose_cellprob": _CELLPOSE,
    "analyze_classical_foreground": ("classical_threshold",), "analyze_classical_seeds": ("classical_threshold",),
    "analyze_expected_nucleus_um": ("classical_threshold",)}
_CUSTOM_ONLY = ("analyze_nanowell_diameter_um", "analyze_nanowell_pitch_um")
#: What a nanowell run does in place of each of the form's sections it does not read.
_NANOWELL_HAS_ITS_OWN = {
    "Image correction": "a nanowell run applies no flat-field or background correction. What its fluorescence is measured "
                        "above is analyze_nanowell_fluor_background.",
    "Segmentation": "a nanowell run counts cells with settings of its own, which are in the group Nanowell array.",
    "Measurements & filters": "a nanowell run does not read it. It measures nanowells, not single cells' shapes, and "
                              "always measures the focus of each nanowell's rim.",
}


def _names_a_folder(text: str) -> str:
    return "" if not text or Path(text).is_absolute() else "give the whole path of the folder, from the root of the disk."


def _names_a_file(text: str) -> str:
    return "it begins the names of the result files, so it cannot hold / or \\." if "/" in text or "\\" in text else ""


def _reads_as_a_map(text: str) -> str:
    try:
        parse_background_well_map(text)
    except ValueError as exc:
        return str(exc)
    return ""


_PROBLEMS = {"analyze_csv_prefix": _names_a_file, **dict.fromkeys(FOLDERS, _names_a_folder)}
#: The pairing the form's *Pair blanks…* window makes, as the text the command line and the run's record write it in.
_PAIRS = ControlSpec(
    id=bg_map_controls.PAIR_BLANKS.id, kind=k.TEXT, label="Blanks paired with their wells", place=bg_map_controls.PAIR_BLANKS.place,
    bind="analyze.background_map", tooltip=bg_map_controls.PAIR_BLANKS.tooltip, visible=bg_map_controls.PAIR_BLANKS.visible,
    help="Written as each blank and the wells it corrects: H12=A01:H06; G12=A07:H11.",
    from_text=parse_background_well_map, to_text=format_background_well_map, extra={"problem": _reads_as_a_map})


def _modules() -> list[ModuleType]:
    """The modules that describe the form's controls, those of a feature only where the build has it."""
    found = [form_controls, qc_controls, advanced_controls, z_stack_controls, bg_map_controls]
    nanowells = nanowell_modules()
    return [*found, *(nanowells or ())[:1], *filter(None, [tracking_controls_module()])]


def _specs() -> Iterator[ControlSpec]:
    """Every control of the form's sections that is bound to its state, once each."""
    from util.state_dir import gui_state_dir

    scratch = str(gui_state_dir())
    seen = set()
    for module in _modules():
        row_help = {**getattr(module, "ROW_HELP", {}),
                    "analyze_scratch_dir": advanced_controls.SCRATCH_HELP.format(default=scratch)}
        held = [v for value in vars(module).values() for v in
                (value.values() if isinstance(value, dict) else value if isinstance(value, tuple) else (value,))]
        if module is advanced_controls:
            held.append(advanced_controls.scratch_spec(scratch))
        if module is bg_map_controls:
            held.append(_PAIRS)
        for spec in held:
            if not isinstance(spec, ControlSpec) or not str(spec.bind or "").startswith("analyze.") or spec.id in seen:
                continue
            seen.add(spec.id)
            problem = {"problem": _PROBLEMS[spec.id]} if spec.id in _PROBLEMS else {}
            yield replace(spec, label=CALLED.get(spec.id, spec.label), help=spec.help or row_help.get(spec.id, ""),
                          extra={**spec.extra, **problem})


def role_name(channel: str) -> str:
    """What the *Role* of the channel's row is called: the form's own rows are numbered, which says nothing."""
    return f"analyze_channel_{channel}_role"


class _Store(AnalyzeFormStore):
    """The form's store, with the pairing of blanks the form keeps beside its state and the one rule of its channel rows."""

    def __init__(self, form: WindowlessForm) -> None:
        super().__init__(form._form_state)
        self._page = form

    def read(self, path: str) -> Any | None:
        return self._page._background_map if path == _PAIRS.bind else super().read(path)

    def write(self, path: str, value) -> None:
        if path == _PAIRS.bind:
            self._page._background_map = value
            return
        super().write(path, value)
        if path.endswith(".role") and value == "phase":
            for row in self.form.channels:          # one channel at most is the phase image (``analyze.channel_rows``)
                row.phase = row.phase and path == f"analyze.channel.{row.uid}.role"


class _Checks(AnalyzeRunProblemsMixin, AnalyzeSegParamsMixin, AnalyzeBackgroundMapMixin, AnalyzeAutoThresholdSectionMixin,
              ZStackSection, AnalyzeRunScopeMixin, AnalyzeQCSectionMixin, AnalyzeChannelRowsMixin):
    """The checks of the sections every build has."""


class WindowlessForm:
    """The form's state, its store, its options and its problems."""

    def __new__(cls, *_args, **_how):
        # The two removable sections join when the form is made, as a build may lack either.
        whole = type("WindowlessForm", (cls, _Checks, nanowell_section_mixin(), tracking_section_mixin()), {})
        return object.__new__(whole)

    def __init__(self, state: AnalyzeFormState, *, waiting: bool = False, probe: Any = None) -> None:
        self._form_state = state
        self._shared = FormShared()
        self._background_map: dict = {}
        self._form_binder = SimpleNamespace(store=_Store(self))
        self._z_probe = probe or SimpleNamespace(planes=state.z_stacks or 1, has_stacks=(state.z_stacks or 1) > 1)
        self._only_wells_edit = self._skip_wells_edit = self._force_wells_edit = True
        self._waiting = waiting
        #: The request's own ``replace``, which is the form's *Redo it*.
        self.replacing = False
        self.said: list[str] = []
        #: The channel marked Phase before anything was said about the channels' roles.
        self.phase_as_read = state.phase_token()

    @property
    def store(self) -> _Store:
        return self._form_binder.store

    # ── what the form's checks ask of the page ──

    @property
    def _form_shared(self) -> FormShared:
        """A dataset still being converted is a queued job's output to the form: nothing is asked of its files.

        Set on each read, because the input folder is written after the form is made.
        """
        self._shared.pending_input = (self._form_state.input_dir.strip(), "") if self._waiting else None
        return self._shared

    def _seg_method(self) -> str:
        return self._form_state.seg_method

    def _auto_detect_on(self) -> bool:
        return False

    def _packed_input_hint(self) -> None:
        return None             # the dataset has been read by now

    def _schema_errors(self) -> list[str]:
        return validate_schema(parse_schema(self._form_state.filename_schema))

    def _nanowell_log_once(self, warning: str) -> None:
        if warning not in self.said:
            self.said.append(warning)

    def _nanowell_validation_error(self, *, check_input: bool, for_run: bool = True) -> str | None:
        # What the tiles themselves say is asked once, where the plan reads them (``analyze.agent_run._preflight``).
        return super()._nanowell_validation_error(check_input=False, for_run=for_run)

    def _collect_run_options(self) -> dict:
        return run_options(self._form_state, background_map=self._background_map_value(), nanowell=self._nanowell_option_values(),
                           tracking=self._tracking_option_values(), z=self._z_option_values())

    # ── what an agent asks of it ──

    def problems(self) -> list[str]:
        """Every reason the form would not run, as its Run button gives them."""
        return list(dict.fromkeys(" ".join(line.split()) for problem in self._run_problems()
                                  for line in problem.message.split("\n") if line.strip()))

    def asks_for(self) -> tuple[list[str], dict]:
        """What this form hands a run: its command line, on folders of no meaning, and what no command line carries."""
        from services.pipeline_service import build_pipeline_args

        opts = self._collect_run_options()
        beside = ("scratch_dir", "skip_wells", "remote_batch_size", "remote_upload_ahead", "allow_low_disk")
        return (build_pipeline_args(Path("pipeline"), Path("in"), Path("out"), opts),
                {**{name: opts[name] for name in beside}, "cleanup_remote": self._form_state.cleanup_remote,
                 "dry_run_cleanup": self._form_state.dry_run_cleanup})

    def changes_nothing(self, setting: str, default: Any) -> bool:
        """Whether a run of this form is the run it would be with *setting* put back to *default*."""
        other = WindowlessForm(copy.deepcopy(self._form_state), waiting=self._waiting, probe=self._z_probe)
        other._background_map = dict(self._background_map)
        spec = settings_of(other).every()[setting].spec
        other.store.write(spec.bind, default)
        return other.asks_for() == self.asks_for()

    def unused(self, spec: ControlSpec) -> str:
        """Why this run would not read *spec*, where the form hides its section or page or a tooltip says so, or ``""``."""
        state, name, section = self._form_state, spec.id, spec.place.section
        if section == "Z stack" and (state.z_stacks or 1) <= 1:
            return "these images hold one plane each."
        if state.nanowell_on:
            if section in _NANOWELL_HAS_ITS_OWN and name not in ("analyze_seg_method", "analyze_seg_channel"):
                return _NANOWELL_HAS_ITS_OWN[section]
            if name in ("analyze_tophat_source_dtype", "analyze_phase_reference", "analyze_stardist_tile_px"):
                return "a nanowell run stores no corrected images and does not use StarDist."
            if name == "analyze_nanowell_format":
                return ""
            if name in _CUSTOM_ONLY and state.nanowell.get("nanowell_format") != "custom":
                return "the size is that of nanowell_format. It is for nanowell_format custom."
        elif section == "Nanowell array":
            return "it is for a nanowell plate, and plate does not say that this is one."
        methods = _METHODS.get(name)
        if methods and state.seg_method not in methods:
            return f"it is for {' and '.join(methods)}, and segmentation_method is {state.seg_method}."
        channel = {"_nir": "segmentation channel", "_fluor": "channels measured"}
        for ending, whose in channel.items():
            if name.endswith(ending) and name != f"analyze_no_tophat{ending}" and getattr(state, f"no_tophat{ending}"):
                return f"analyze_no_tophat{ending} turns the background subtraction of the {whose} off."
        if name == "analyze_phase_reference" and not state.phase_token():
            return "no channel is the phase image."
        if section == "Remote options" and state.remote_name is None:
            return "it is for a run on a saved connection, and run_on is this computer."
        if name in ("analyze_z_plane", "analyze_z_range") and self._waiting:
            return ("which planes the images hold, and by what numbers, is known once the job that makes them has ended. Plan the run "
                    "then.")
        if name in ("analyze_force_wells", "analyze_existing_output") and self.replacing:
            return "replace already measures every well again, from nothing."
        return ""

    def refuses(self, spec: ControlSpec, value: Any) -> str:
        if spec.id == "analyze_existing_output" and value == "force":
            return "the request's own replace does that, and the plan then names every well whose results are lost."
        if spec.id.startswith("analyze_channel_") and value == "smfish" and self._form_state.nanowell_on:
            return "a nanowell run counts no spots."
        return ""


def settings_of(form: WindowlessForm, *, whole: bool = False) -> Settings:
    """The form's settings. *whole*: those the request's own fields set too, for saying what is in force."""
    store = form.store

    def sources() -> Iterator[Source]:
        rows = [replace(form_controls.channel_specs(row.uid)[1], id=role_name(row.name), label=f"Role of {row.name}")
                for row in form._form_state.channels]
        yield Source(lambda: [*rows, *_specs()], store, no_use=form.unused, refuses=form.refuses,
                     bounds=lambda _spec: z_stack_controls.z_bounds(store))

    return Settings("the Analyze form", sources, {} if whole else FIELDS, WITHHELD, where="on this run")
