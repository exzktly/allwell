"""The Analyze form's *Track cells* controls, as control specs on the typed state.

The section's boxes are specs over six plain fields of ``AnalyzeFormState`` (``track_on``, ``track_mode``,
``track_model``, ``track_drift``, ``track_division_filter`` and ``track_interval_min``, which stay in every build and are simply unused where the
Tracking feature is absent). They are rendered into the rows ``analyze.tracking_section`` builds, and the form's binder
keeps each on its state in both directions, so a run reads the state and a restore that sets a box from code reaches
the state through the same change signal a click does.

Tracking runs on a remote host, or on this computer once it has been set up there, and not in nanowell mode. Every
control of the section is greyed, with its reason, while the form is in nanowell mode or is local and this computer
cannot track (``track_local`` of the form's state), except the check itself once it is ticked: a ticked box always stays
enabled so that it can be unticked (a job restored with tracking on, or a switch of *Run on* after ticking it, must never
leave a run blocked by a box that cannot be cleared). The five controls under the check are also greyed while it is
unticked. The module ships with the Tracking feature (``profiles/full.toml``); the form reaches it only through
``analyze.tracking_hook``.
"""

from __future__ import annotations

from dataclasses import replace

from analyze.form_controls import options, row_check, row_choice, row_text
from analyze.tracking_local import BUTTON_TIP, SETUP_BUTTON, local_row
from util.track_models import MODEL_LABELS, MODELS
from ui import theme
from ui.controls import spec as k
from ui.controls.spec import ControlSpec

#: The linking modes, as ``(value of --track, label)``: the first is the default.
TRACK_MODES = (
    ("greedy", "Greedy"),
    ("greedy_nodiv", "Greedy, no divisions"),
    ("ilp", "Optimised (ILP)"),
)
#: The models, as ``(value of --track_model, label)``: the first is the default.
TRACK_MODELS = tuple((model, MODEL_LABELS[model]) for model in MODELS)

NANOWELL = "Nanowell runs are not tracked"
UNSET = "Local tracking is not set up"
NOT_READY = "Local tracking is not working"
INTEL = "Tracking cannot run on an Intel Mac"
TICK_FIRST = "Tick Track cells first"
#: The reason a local form cannot track, by this computer's state; ``checking`` and ``ready`` give none.
_LOCAL_REASONS = {"unset": UNSET, "not_ready": NOT_READY, "unsupported": INTEL}

_TRACK = k.card("Track cells")


def _unavailable(store) -> str | None:
    """Why tracking cannot be used on this form now, or ``None``. Nanowell mode first, then a chosen remote, which
    needs nothing of this computer, then this computer's state."""
    if store.read("analyze.nanowell_on"):
        return NANOWELL
    if store.read("analyze.remote_name") is not None:
        return None
    return _LOCAL_REASONS.get(store.read("analyze.track_local"))


def _off(store) -> str | None:
    """Greyed while tracking is unavailable, and while it is not ticked, with the reason."""
    reason = _unavailable(store)
    if reason is not None:
        return reason
    return None if store.read("analyze.track_on") else TICK_FIRST


def _unavailable_unless_ticked(store) -> str | None:
    """The check's own rule: disabled only while it is unticked and tracking cannot apply."""
    return None if store.read("analyze.track_on") else _unavailable(store)


TRACK_ON = row_check(
    "analyze_track_on", "Track cells", "analyze.track_on", _TRACK, disabled=_unavailable_unless_ticked,
    tooltip="Link each cell to the same cell at the next timepoint, after a well is analysed.")
LINKING = row_choice(
    "analyze_track_mode", "Linking", "analyze.track_mode", _TRACK, options(TRACK_MODES), disabled=_off,
    tooltip="Greedy links each cell to its best match and allows divisions. Greedy, no divisions never splits a "
            "track. Optimised (ILP) solves the whole well at once, which is slower.")
MODEL = row_choice(
    "analyze_track_model", "Model", "analyze.track_model", _TRACK, options(TRACK_MODELS), disabled=_off,
    tooltip="The pretrained model that scores how likely two cells in neighbouring timepoints are the same cell.")
DRIFT = row_check(
    "analyze_track_drift", "Correct stage drift", "analyze.track_drift", _TRACK, disabled=_off,
    tooltip="Estimate the shift of the whole field between timepoints and remove it before linking.")
DIVISIONS = row_check(
    "analyze_track_division_filter", "Drop doubtful divisions", "analyze.track_division_filter", _TRACK,
    disabled=_off,
    tooltip="Undo a division when a daughter is lost again within three frames, or is less than half the size of its "
            "sister: such a daughter is usually a fragment or a neighbour, not a new cell.")
#: A ceiling, not a fixed width: the field takes the room its placeholder needs at the theme's font and yields on a phone.
INTERVAL = replace(row_text(
    "analyze_track_interval", "Frame interval (min)", "analyze.track_interval_min", _TRACK,
    placeholder="from the data", disabled=_off,
    tooltip="Minutes between timepoints. Used only when the acquisition record and the timepoint labels give no "
            "time; blank leaves it to them, and without any, durations are in frames."),
    max_width=theme.Metrics.form_column_w)

#: Under the status line: opens the *Local tracking* dialog. Offered on *Local* wherever this computer could be set up.
LOCAL_SETUP = ControlSpec(
    id="analyze_track_local_setup", kind=k.ACTION, button=k.QUIET, place=_TRACK,
    label=lambda store: local_row(store.form).button or SETUP_BUTTON,
    visible=lambda store: bool(local_row(store.form).button), tooltip=BUTTON_TIP,
    on_press=lambda store: store.press("set_up_local_tracking"))

SPECS: tuple[ControlSpec, ...] = (TRACK_ON, LINKING, MODEL, DRIFT, DIVISIONS, INTERVAL, LOCAL_SETUP)


def option_values(state) -> dict:
    """The section's run options. ``track`` is the linking mode, or empty (tracking off) when the box is unticked or the
    form is in nanowell mode."""
    on = state.track_on and not state.nanowell_on
    return {"track": state.track_mode if on else "", "track_model": state.track_model,
            "track_no_drift": not state.track_drift, "track_no_division_filter": not state.track_division_filter,
            "track_interval_min": state.track_interval_min.strip()}
