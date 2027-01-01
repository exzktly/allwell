"""The Analyze form's controls that are specs (``ui.controls``), on :class:`~analyze.form_state.AnalyzeFormState`.

One binder (``tab._form_binder``) keeps them on the state; :class:`FormStore` is the store. *Data* is the first card:
*Browse…* beside the input folder; *Channels*: *Add channel*; *Segmentation*: the method. The folder itself is a read-only display the form fills from a pick, a preset, a
sidecar or a queued job, and shows in full (a ``PathField`` shows the folder's name and a hint, which is a different
control); the state follows it. Each spec says what it is and when it is offered.
"""

from __future__ import annotations

import weakref
from collections.abc import Callable
from typing import Any

from ui import theme
from services.remote_config import UNCHOSEN
from ui.controls import spec as k
from ui.controls.spec import ControlSpec, Option
from core.profile import active_profile



class AnalyzeFormStore:
    """The form's state as ``"analyze.<field>"`` paths (``analyze.nanowell.<key>`` for the Nanowells section's values,
    ``analyze.channel.<uid>.<field>`` for a channel row's), and the named intents its action specs raise."""

    def __init__(self, state, *, intents: dict[str, Callable[[], object]] | None = None) -> None:
        #: The form's typed state (``AnalyzeFormState``) — not the application's ``AppState``.
        self.form = state
        self._intents = intents or {}

    @staticmethod
    def _name(path: str) -> str:
        prefix, _dot, name = path.partition(".")
        if prefix != "analyze" or not name:
            raise KeyError(path)
        return name

    def _channel(self, name: str):
        """``(the row, its field)`` for ``channel.<uid>.<field>``; the row is ``None`` once it has been removed."""
        _word, uid, field = name.split(".")
        return next((c for c in self.form.channels if c.uid == int(uid)), None), field

    def read(self, path: str) -> Any | None:
        name = self._name(path)
        if name.startswith("nanowell."):
            return self.form.nanowell.get(name.partition(".")[2])
        if name.startswith("channel."):
            row, field = self._channel(name)
            return getattr(row, field) if row is not None else None
        return getattr(self.form, name)

    def write(self, path: str, value) -> None:
        name = self._name(path)
        if name.startswith("nanowell."):
            self.form.nanowell[name.partition(".")[2]] = value
            return
        if name.startswith("channel."):
            row, field = self._channel(name)
            if row is not None:
                setattr(row, field, value)
            return
        setattr(self.form, name, value)

    def press(self, name: str) -> None:
        self._intents[name]()


INPUT_BROWSE = ControlSpec(
    id="analyze_input_browse", kind=k.ACTION, label="Browse…", button=k.DEFAULT, place=k.card("Data"),
    on_press=lambda store: store.press("browse_input"))

#: Segmentation routines: (CLI value, friendly label). The combo stores the value so the label can read naturally
#: without changing argv.
SEG_METHODS = (
    ("stardist_nuclei", "StarDist — nuclei"),
    ("stardist_seeded_watershed_cell", "StarDist + watershed — cell"),
    ("cellpose", "Cellpose (general)"),
    ("cellpose_labelfree", "Label-free (Cellpose, brightfield)"),
    ("classical_threshold", "Classical (threshold + watershed)"),
)

METHOD_LOCKED = "Nanowell arrays are segmented label-free, so the method is fixed."


def seg_method_options(_store) -> list[Option]:
    """The methods this build can run. Cellpose is a removable, torch-backed segmenter (profiles/full.toml): a
    profile that does not list it ships no torch or cellpose, so its methods are dropped from the picker rather
    than offered and failed at pipeline start."""
    profile = active_profile()
    cellpose_ok = profile.features is None or "Cellpose" in profile.features
    return [Option(value, label) for value, label in SEG_METHODS
            if cellpose_ok or not value.startswith("cellpose")]


SEG_METHOD = ControlSpec(
    id="analyze_seg_method", kind=k.CHOICE, label="Method", place=k.card("Segmentation"), bind="analyze.seg_method",
    options=seg_method_options, tooltip=lambda store: dict(SEG_METHODS).get(store.read("analyze.seg_method"), ""),
    disabled=lambda store: METHOD_LOCKED if store.read("analyze.method_locked") else None)

#: The auto-threshold methods, ``{value: label}``, in the order the form's picker lists them.
AUTO_THRESHOLD_METHODS = {"otsu": "Otsu (whole dataset)", "controls": "Positive / negative controls"}


def options(pairs) -> tuple[Option, ...]:
    """``(value, label)`` pairs as a spec's options."""
    return tuple(Option(value, label) for value, label in pairs)


def _only(**given) -> dict:
    """The keyword arguments a spec factory was given a value for, so the spec's own defaults stand for the rest."""
    return {name: value for name, value in given.items() if value is not None}


def row_text(spec_id: str, label: str, bind: str, place, *, width: int = 0, tooltip="", placeholder: str = "",
             visible=None, disabled=None, hidden: str = "the row's own label names it") -> ControlSpec:
    """A text box in one of the form's rows: its state follows every change, typed or set from code (a restore), and
    its width, when it has one, is fixed (the form's width pass reads it)."""
    return ControlSpec(
        id=spec_id, kind=k.TEXT, label=label, place=place, bind=bind, commit="set", placeholder=placeholder,
        tooltip=tooltip, label_hidden=hidden, extra={"fixed_width": width} if width else {},
        **_only(visible=visible, disabled=disabled))


def row_check(spec_id: str, label: str, bind: str, place, *, tooltip="", visible=None, disabled=None) -> ControlSpec:
    """A check box in one of the form's rows (it labels itself)."""
    return ControlSpec(id=spec_id, kind=k.CHECKBOX, label=label, place=place, bind=bind, tooltip=tooltip,
                       **_only(visible=visible, disabled=disabled))


def row_choice(spec_id: str, label: str, bind: str, place, choices, *, tooltip="", visible=None, disabled=None,
               hidden: str = "the row's own label names it") -> ControlSpec:
    """A pop-up in one of the form's rows, over *choices* (options)."""
    return ControlSpec(id=spec_id, kind=k.CHOICE, label=label, place=place, bind=bind, options=choices,
                       tooltip=tooltip, label_hidden=hidden, **_only(visible=visible, disabled=disabled))


def remote_options(store) -> list[Option]:
    """*Run on*: Local first, then the configured remotes, as the form state holds them. A chosen one that is not among them
    (it cannot be used now) is listed too, so the pop-up goes on showing the choice, and "Not chosen" while there is
    none."""
    names, chosen = list(store.read("analyze.remotes") or ()), store.read("analyze.remote_name")
    unchosen = [Option(UNCHOSEN, "Not chosen")] if chosen == UNCHOSEN else []
    if chosen and chosen not in names:
        names.append(chosen)
    return [*unchosen, Option(None, "Local"), *(Option(name, name) for name in names)]


RUN_ON = ControlSpec(
    id="analyze_run_on", kind=k.CHOICE, label="Run on", place=k.card("Run"), bind="analyze.remote_name",
    options=remote_options, label_hidden="the footer's own label beside it names it")

COPY_FROM_RUN = ControlSpec(
    id="analyze_copy_from_run", kind=k.ACTION, label="Copy from a run…", button=k.QUIET, place=k.card("New run"),
    on_press=lambda store: store.press("copy_from_run"),
    tooltip="Open a run's pipeline_info.json and fill the whole form from it, input folder included.")

MANAGE_REMOTES = ControlSpec(
    id="analyze_manage_remotes", kind=k.ACTION, label="Manage…", button=k.QUIET, place=k.card("Run"),
    on_press=lambda store: store.press("manage_remotes"),
    tooltip="Add, edit, delete, test, or bootstrap remote-execution hosts.")

def make_form_binder(page):
    """The one binder that keeps the form's spec-rendered controls on ``page._form_state``; its intents call the page's
    own commands when pressed."""
    # heavy: would load PySide6
    from ui.controls.binding import Binder

    # The page holds its binder, so the binder holds the page only weakly (a strong reference back would keep the page's
    # Python wrapper alive after Qt has deleted it).
    ref = weakref.ref(page)

    def call(name: str):
        def press() -> None:
            owner = ref()
            if owner is not None:
                getattr(owner, name)()
        return press

    return Binder(AnalyzeFormStore(page._form_state, intents={
        "browse_input": call("_browse_input"), "add_channel": call("_fluor_add_row"),
        "copy_from_run": call("_open_pipeline_info"), "manage_remotes": call("open_manage_remotes"),
        "queue": call("_on_queue_requested"), "suspend": call("_suspend"), "stop": call("_stop"),
        "run": call("_run"), "pair_blanks": call("_open_background_map_editor"),
        "browse_scratch": call("_browse_scratch"),
        "browse_nanowell_registration": call("_browse_nanowell_registration"),
        "nanowell_preview": call("_on_nanowell_preview"),
        "set_up_local_tracking": call("open_local_tracking_setup")}))


PENDING_INPUT = ("The input folder is the output of a queued job that hasn't run yet — add this to the queue to run it "
                 "after that job.")
NO_RUN = "No run is going."


def _run_reason(store) -> str | None:
    if store.read("analyze.running"):
        return "A run is going."
    return PENDING_INPUT if store.read("analyze.input_pending") else None


def _while_running(store) -> str | None:
    return None if store.read("analyze.running") else NO_RUN


_RUN_ROW = k.Placement(k.DIALOG_FOOT)
RUN_QUEUE = ControlSpec(
    id="analyze_queue", kind=k.ACTION, label="Add to queue", button=k.DEFAULT, place=_RUN_ROW,
    on_press=lambda store: store.press("queue"),
    tooltip="Add this run to the Job Queue instead of running it now. It waits its turn in Datasets → Job Queue, which "
            "runs one job at a time.")
RUN_SUSPEND = ControlSpec(
    id="analyze_suspend", kind=k.ACTION, label="Suspend", button=k.DEFAULT, place=_RUN_ROW, disabled=_while_running,
    on_press=lambda store: store.press("suspend"),
    tooltip="Wind the run down at the next field boundary and remember where it got to. Every well that has done any "
            "work keeps its results, and All-Well offers to carry on — after a restart if you like. Stop, by contrast, "
            "discards whatever is in flight.")
RUN_STOP = ControlSpec(id="analyze_stop", kind=k.ACTION, label="Stop", button=k.DESTRUCTIVE, place=_RUN_ROW,
                       disabled=_while_running, on_press=lambda store: store.press("stop"))
RUN_PIPELINE = ControlSpec(id="analyze_run", kind=k.ACTION, label="Run pipeline", button=k.PRIMARY, place=_RUN_ROW,
                           disabled=_run_reason, on_press=lambda store: store.press("run"))

SCHEMA_DETECTED = "The schema is read from the input's filenames when the run starts."

SCHEMA = ControlSpec(
    id="analyze_filename_schema", kind=k.TEXT, label="Filename schema", place=k.card("Filename schema"),
    bind="analyze.filename_schema", commit="change",
    disabled=lambda store: SCHEMA_DETECTED if store.read("analyze.auto_detect") else None,
    label_hidden="the picker draws its own labels for the separator, the positions and the string")
SEG_CHANNEL = ControlSpec(
    id="analyze_seg_channel", kind=k.TEXT, label="Segmentation channel", place=k.card("Segmentation"),
    bind="analyze.nuclear_token", commit="change", label_hidden="the row's own label names it",
    tooltip=("The channel the cells are found in. Type its name as it appears in the filenames, or pick one of the "
             "channels listed above. A name that is not listed above is a separate channel, used only to find the "
             "cells."))

#: General-Cellpose models, ``(--cellpose_model value, label)``. The label says which Cellpose each model needs, which the
#: old bare list left to a tooltip: the app installs Cellpose 4, and a run refuses the Cellpose 3 models by name.
CELLPOSE_MODEL_OPTIONS = (
    ("cpsam", "cpsam (Cellpose-SAM)"),
    ("cyto3", "cyto3 (needs Cellpose 3)"),
    ("cyto2", "cyto2 (needs Cellpose 3)"),
    ("cyto", "cyto (needs Cellpose 3)"),
    ("nuclei", "nuclei (needs Cellpose 3)"),
)

#: The classical segmenter's foreground methods, ``(--classical_foreground value, label)``, the default first. The values are the keys
#: of ``pipeline.classical_segment.FOREGROUND_METHODS`` (not imported: that module pulls scipy and scikit-image into the form's
#: import cost), which ``tests/test_classical_foreground_registry.py`` holds them to, in both directions, so a method added to the
#: registry fails there until it has a label here.
CLASSICAL_FOREGROUND_OPTIONS = (
    ("li_otsu_switch", "Li, Otsu on sparse fields (default)"),
    ("li", "Li (minimum cross-entropy)"),
    ("otsu", "Otsu"),
)

#: The classical segmenter's seed rules, ``(--classical_seeds value, label)``, the default first. The default's value is ``""``,
#: which the run sends as no flag (``services.pipeline_service._emit_classical_flags``): "the default" is a rule that depends on
#: whether the pixel size is known (``pipeline.classical_segment.DEFAULT_SEEDS``), not a rule the form can name. The other values are
#: the keys of ``pipeline.classical_segment.SEED_METHODS`` (held to it by ``tests/test_classical_foreground_registry.py``).
CLASSICAL_SEEDS_OPTIONS = (
    ("", "By depth of the dip (default)"),
    ("spacing", "By minimum spacing (8 µm)"),
)

_PARAM_CAPTION = "the row's own caption names it"
_SEG = k.card("Segmentation")


def _param(spec_id: str, label: str, bind: str, width: int, *, tooltip="", placeholder: str = "") -> ControlSpec:
    """A parameter page's text box: its state follows every change (typed or set by a restore), its width is fixed."""
    return ControlSpec(id=spec_id, kind=k.TEXT, label=label, place=_SEG, bind=bind, commit="set",
                       placeholder=placeholder, tooltip=tooltip, label_hidden=_PARAM_CAPTION,
                       extra={"fixed_width": width})


def _stardist_help(which: int):
    def text(_store) -> str:
        # Read from the pipeline's single definition, when the page is built: importing it at module scope would pull
        # scipy and scikit-image into the form's import cost.
        # heavy: would load numpy
        from pipeline.stardist import NMS_THRESH_HELP, PROB_THRESH_HELP
        return (PROB_THRESH_HELP, NMS_THRESH_HELP)[which]
    return text


MIN_NUCLEUS_AREA = _param("analyze_min_nucleus_area", "Min nucleus area", "analyze.min_nucleus_area", 60)
CELLPOSE_NUCLEI_CHANNEL = _param("analyze_cellpose_nuclei_channel", "Nucleus channel (optional)",
                                 "analyze.cellpose_nuclei_channel", 80)
CELLPOSE_DIAMETER = _param(
    "analyze_cellpose_diameter", "Cell diameter", "analyze.cellpose_diameter", 70,
    tooltip=("Typical cell diameter in pixels. Cellpose resizes each image so cells this size become the 30 px its "
             "model was trained on, so smaller values are slower (15 px: about 4x) and larger ones faster. 0 skips the "
             "resize and segments as if cells were 30 px."))
CELLPOSE_FLOW = _param(
    "analyze_cellpose_flow", "Flow threshold", "analyze.cellpose_flow_threshold", 70,
    tooltip=("How far a mask's shape may disagree with the flows Cellpose predicted before the mask is thrown away. "
             "Higher keeps more, and more irregular, cells. Cellpose's default is 0.4."))
CELLPOSE_CELLPROB = _param(
    "analyze_cellpose_cellprob", "Cell-prob threshold", "analyze.cellpose_cellprob_threshold", 70,
    tooltip=("The cell-probability floor for calling a pixel part of a cell. Lower (-1, -2) finds faint or "
             "low-contrast cells the default misses, at the risk of more background objects. Cellpose's default is 0."))
STARDIST_PROB = _param("analyze_stardist_prob", "Nucleus probability", "analyze.stardist_prob_thresh", 70,
                       tooltip=_stardist_help(0), placeholder="auto")
STARDIST_NMS = _param("analyze_stardist_nms", "Overlap (NMS)", "analyze.stardist_nms_thresh", 70,
                      tooltip=_stardist_help(1), placeholder="auto")
CYTOPLASM = ControlSpec(
    id="analyze_cytoplasm", kind=k.TEXT, label="Cytoplasm channel", place=_SEG, bind="analyze.cytoplasm_token",
    commit="set", label_hidden=_PARAM_CAPTION,
    tooltip="The cytoplasm stain as it appears in the filenames: type it, or pick one of the channels listed above.")
CELLPOSE_MODEL = ControlSpec(
    id="analyze_cellpose_model", kind=k.CHOICE, label="Model", place=_SEG, bind="analyze.cellpose_model",
    options=tuple(Option(v, label) for v, label in CELLPOSE_MODEL_OPTIONS), label_hidden=_PARAM_CAPTION,
    tooltip=("cpsam: Cellpose-SAM, Cellpose 4's model, which the app installs. cyto3, cyto2, cyto and nuclei are "
             "Cellpose 3's and run only where Cellpose 3 is installed; on Cellpose 4 a run refuses them by name."))

CLASSICAL_FOREGROUND = ControlSpec(
    id="analyze_classical_foreground", kind=k.CHOICE, label="Foreground", place=_SEG, bind="analyze.classical_foreground",
    options=tuple(Option(v, label) for v, label in CLASSICAL_FOREGROUND_OPTIONS), label_hidden=_PARAM_CAPTION,
    max_width=theme.Metrics.form_column_w,
    tooltip=("How the classical segmenter decides which pixels are objects. Li's minimum cross-entropy threshold keeps dim "
             "and fading nuclei, which Otsu's loses, but where Li's cut would cover more than a fifth of the image the "
             "default uses Otsu's instead: that catches a sparse field Li floods with background noise, and also a field "
             "crowded with nuclei, where Otsu loses dim ones; choose Li for crowded fields."))

CLASSICAL_SEEDS = ControlSpec(
    id="analyze_classical_seeds", kind=k.CHOICE, label="Split touching nuclei", place=_SEG, bind="analyze.classical_seeds",
    options=tuple(Option(v, label) for v, label in CLASSICAL_SEEDS_OPTIONS), label_hidden=_PARAM_CAPTION,
    max_width=theme.Metrics.form_column_w,
    tooltip=("How the classical segmenter decides that two touching bright regions are two nuclei. By depth of the dip: "
             "they are two when the waist between them is at least a fifth of the nucleus diameter (set below) narrower "
             "than the nuclei; nuclei much smaller than that diameter may stay joined. It needs the pixel size, and a run without one splits by minimum "
             "spacing instead and says so in the log. By minimum spacing: only one nucleus is allowed within 8 µm, which "
             "merges touching nuclei closer than that."))

CLASSICAL_NUCLEUS = _param(
    "analyze_expected_nucleus_um", "Nucleus diameter (µm)", "analyze.expected_nucleus_um", 70,
    tooltip=("The diameter of the smallest nuclei you need told apart. The split by depth of the dip separates two touching nuclei when the waist "
             "between them is at least a fifth of this narrower than a nucleus; set it smaller for small nuclei (5 µm: 16 "
             "of 18 touching pairs split, against 6 at the default)."), placeholder="10")

#: A channel's roles, ``(value, label)``.
CHANNEL_ROLES = (
    ("quantify", "Quantify"),
    ("smfish", "smFISH"),
    ("phase", "Phase"),
)

ROLE_TIP = (
    "Quantify: measure the channel's intensities (every channel is measured).\n"
    "smFISH: also count spots in it.\n"
    "Phase: the brightfield / phase-contrast image. It skips all background "
    "correction, and the Label-free method segments it. At most one channel.")


def channel_specs(uid: int) -> tuple[ControlSpec, ControlSpec]:
    """The name box and the Role dropdown of channel row *uid*, over ``AnalyzeFormState.channels``."""
    where = k.card("Channels")
    name = ControlSpec(
        id=f"analyze_channel_{uid}_name", kind=k.TEXT, label="Channel name", place=where,
        bind=f"analyze.channel.{uid}.name", commit="set", placeholder="channel name",
        label_hidden="a channel row has no caption: its name box and Role dropdown are the row")
    role = ControlSpec(
        id=f"analyze_channel_{uid}_role", kind=k.CHOICE, label="Channel role", place=where,
        bind=f"analyze.channel.{uid}.role", options=tuple(Option(v, label) for v, label in CHANNEL_ROLES),
        tooltip=ROLE_TIP, label_hidden="a channel row has no caption: its name box and Role dropdown are the row")
    return name, role


ADD_CHANNEL = ControlSpec(
    id="analyze_add_channel", kind=k.ACTION, label="Add channel", button=k.DEFAULT, place=k.card("Channels"),
    on_press=lambda store: store.press("add_channel"))

SPECS: tuple[ControlSpec, ...] = (INPUT_BROWSE, ADD_CHANNEL, SEG_METHOD, COPY_FROM_RUN, MANAGE_REMOTES)
