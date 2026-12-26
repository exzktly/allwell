"""An agent's run for new nanowell anchors: what *Re-run anchored wells…* sets up on the Analyze page, without the page.

That button opens Analyze on the dataset's own last settings (``review/core/analyze_handoff``), limited to the wells whose
results were made under other anchors than the ones set now, each forced and none filled in. :func:`settle_rerun` puts the same
recorded options (``pipeline_info.json``'s ``execution_options``) on a form without a window and scopes it to the same wells.
The masks of the last run are used again by the pipeline itself, as for the button, because the settings are the same.

The form is the judge of whether they are: what it collects is read back as the pipeline reads it and compared with the record
(``util.settings_digest.settings_difference``). A setting that would not be in force again is a refusal that names it, never a
run under other settings.
"""

from __future__ import annotations

from dataclasses import fields

from agent.protocol import Refused, RunSettings
from analyze.agent_form import WindowlessForm
from analyze.agent_run_settings import LABELFREE, READ, Dataset, Settled, _not_default, fresh_state
from analyze.form_state import AnalyzeFormState, ChannelState
from analyze.nanowell_hook import nanowell_modules
from analyze.pinfo import hosts_own_cpu_only, recorded_elsewhere
from pipeline.cli_args import run_options_from_argv
from pipeline.output_policy import PHASE_OUTPUT_COPY, TOPHAT_DTYPE_FLOAT32
from util.nanowell_anchors import AnchorsFileError, anchors_path, read_anchors, wells_with_unused_anchors
from util.settings_digest import difference_phrases, radius_was_scaled, settings_difference

#: What a run is told once and the page does not restore from a record (``pinfo._apply_pipeline_info``), and what
#: :func:`settle_rerun` sets itself.
_NOT_RESTORED = {"input_dir", "allow_low_disk", "only_wells", "skip_wells", "force_wells", "scratch_dir", "existing_output",
                 "remote_name", "z_range"}
#: Recorded under another name than the form's own.
_SPELLED = {"min_nucleus_area_px": "min_nucleus_area", "segmentation_method": "seg_method"}
#: Recorded as a negative.
_INVERTED = {"no_auto_threshold": "auto_threshold", "no_run_check": "run_check", "no_focus_metric": "measure_focus"}
#: Where a blank box is recorded as a number below zero.
_BLANK_BELOW_ZERO = ("stardist_prob_thresh", "stardist_nms_thresh")
REGISTRATION = "nanowell_registration_from"


def settle_rerun(said: RunSettings, info: dict | None, data: Dataset, folder: str, input_dir, output_dir, *, remote: str | None,
                 command) -> Settled:
    """The run for the anchors no run has used yet, under the settings *info* records. *command* turns run options into the
    pipeline's arguments, for the comparison."""
    if said != RunSettings():
        raise Refused("rerun_for_anchors takes the wells and every setting from the last run, so it goes with no settings. To run "
                      "under others, plan a run without it: a run always uses the anchors that are set.")
    recorded = (info or {}).get("execution_options")
    if not isinstance(recorded, dict) or not recorded.get("nanowell_format"):
        raise Refused("rerun_for_anchors is for a nanowell plate All-Well has analysed, and this folder records no such run.")
    try:
        read_anchors(anchors_path(input_dir))
    except AnchorsFileError as exc:
        raise Refused(f"The dataset's anchors cannot be used: {exc}") from exc
    wells = wells_with_unused_anchors(input_dir, output_dir)
    if not wells:
        raise Refused("No anchor was set, moved or cleared since the last run, so there is nothing to run again. "
                      "nanowell_problems lists what is in doubt, and set_nanowell_anchor sets an anchor.")
    recorded = {**recorded, "background_radius": info.get("background_radius") or recorded.get("background_radius")}
    foreign, warnings = recorded_elsewhere(recorded, output_dir / "pipeline_info.json"), []
    if foreign:
        recorded.pop("no_run_check", None)      # what every remote launch is given, since the check is made here afterwards
        if hosts_own_cpu_only(recorded, foreign):
            recorded.pop("cpu_only", None)
        if recorded.get("no_auto_threshold"):
            warnings.append("Automatic ON/OFF cutoffs are recorded as off, as a run in batches on a remote host records them. The "
                            "cutoffs saved now stay as they are, and the cells and their measurements do not depend on them.")
    state = _state_of(recorded, data)
    state.input_dir, state.remote_name = folder, remote
    state.only_wells = state.force_wells = ", ".join(wells)
    if state.nanowell.get(REGISTRATION) and (recorded.get("nanowell_registration_carried")
                                             or recorded.get("nanowell_registration_identity")):
        state.nanowell[REGISTRATION] = ""            # a remote host's own copy, which is no folder here (_restorable_registration)
        warnings.append("Reuse registration from is left empty, as on the Analyze page: the last run names a remote host's folder.")
    form = WindowlessForm(state)
    if problems := form.problems():
        raise Refused(" ".join(problems))
    opts = form._collect_run_options()
    _refuse_other_settings(recorded, opts, command, registration_left_out=bool(warnings))
    origin = dict.fromkeys(opts, READ)
    in_force = [{**one, "from": "the last run of this dataset"} for one in _not_default(form, said, origin)
                if one["name"] not in ("analyze_only_wells", "analyze_force_wells")]        # the plan names the wells itself
    return Settled(opts, origin, [], [*warnings, *form.said], form, in_force)


def unused_anchors_note(input_dir, output_dir) -> str:
    """What a run that is not for the anchors is told when some wait for one, or ``""``."""
    try:
        wells = wells_with_unused_anchors(input_dir, output_dir)
    except AnchorsFileError:
        return ""                            # the run itself says what is wrong with the file
    if not wells:
        return ""
    return (f"Anchors no run has used yet: {', '.join(wells)}. This is a run of its own, under the settings it names, for every well "
            "it lists. If it is meant only to put the anchors to use, plan it with rerun_for_anchors instead: that runs just those "
            "wells, under the last run's settings, and takes their cells from the last run without segmenting them again.")


def _state_of(recorded: dict, data: Dataset) -> AnalyzeFormState:
    """A form's state holding what *recorded* says, as ``_apply_pipeline_info`` leaves the page's."""
    modules = nanowell_modules()
    if modules is None:
        raise Refused("This build of All-Well has no nanowell analysis.")
    state = fresh_state()
    if str(recorded["nanowell_format"]) not in [value for value, *_rest in modules[0].PLATE_FORMAT_CHOICES]:
        raise Refused(f"The last run used the plate format {recorded['nanowell_format']!r}, which this version does not know.")
    held = {f.name for f in fields(state)} - _NOT_RESTORED
    for key, value in recorded.items():
        name = _SPELLED.get(key, key)
        if key in _INVERTED and value is not None:
            setattr(state, _INVERTED[key], not value)
        elif name in held and value is not None and isinstance(getattr(state, name), (str, bool, list, type(None))):
            now = getattr(state, name)
            setattr(state, name, bool(value) if isinstance(now, bool) else list(value) if isinstance(now, list) else _text(value))
    for name in _BLANK_BELOW_ZERO:
        if _below_zero(recorded.get(name)):
            setattr(state, name, "")
    for channel in ("nir", "fluor"):
        if radius_was_scaled(recorded.get("background_radius"), channel):
            setattr(state, f"tophat_radius_{channel}", "")
    if state.focus_min in ("0", "0.0"):
        state.focus_min = ""
    state.phase_reference = recorded.get("phase_output") != PHASE_OUTPUT_COPY
    state.tophat_source_dtype = recorded.get("tophat_dtype") != TOPHAT_DTYPE_FLOAT32
    state.nanowell_on, state.method_locked, state.seg_method = True, True, LABELFREE
    state.nanowell = modules[0].recorded_values(recorded)
    phase, spots = str(recorded.get("phase_token") or ""), {s.lower() for s in recorded.get("smfish_tokens") or []}
    tokens = list(recorded.get("fluor_tokens") or [])
    if phase and phase.lower() not in {t.lower() for t in tokens}:
        tokens.append(phase)                         # as the page gives it a row (domain/input._set_fluor_rows)
    state.channels = [ChannelState(name=t, phase=t.lower() == phase.lower(), smfish=t.lower() in spots) for t in tokens]
    state.z_record, state.z_stacks = data.record, data.z_planes
    for name, value in data.z.items():
        setattr(state, name, value)
    return state


def _text(value) -> str:
    return f"{value:.12g}" if isinstance(value, float) else str(value)


def _below_zero(value) -> bool:
    try:
        return float(value) < 0
    except (TypeError, ValueError):
        return False


def _refuse_other_settings(recorded: dict, opts: dict, command, *, registration_left_out: bool) -> None:
    argv = command(opts)
    now = run_options_from_argv(argv[argv.index("--input_dir"):])
    if now is None:
        raise Refused("The settings of the last run cannot be used again: the pipeline would refuse them now. Plan a run with "
                      "settings of your own, or have the person press Re-run anchored wells… on the Nanowells page.")
    now = vars(now)
    # A radius the last run scaled from the pixel size is scaled again by the run, which this comparison comes before.
    settled_later = {f"tophat_radius_{channel}" for channel in ("nir", "fluor")
                     if radius_was_scaled(recorded.get("background_radius"), channel) and not opts.get(f"tophat_radius_{channel}")}
    differs = [key for key in settings_difference(recorded, now)
               if key not in settled_later and not (registration_left_out and key == REGISTRATION)]
    if (recorded.get("csv_prefix") or "measurements") != opts["csv_prefix"]:
        differs.append("csv_prefix")
    if differs:
        raise Refused("The settings of the last run cannot be put back as they were. These would differ: "
                      f"{', '.join(difference_phrases(differs, recorded, now))}. Results made under other settings do not compare "
                      "with the rest of the plate, so nothing is run. Tell the person; they can look at the settings on the "
                      "Analyze page, which Re-run anchored wells… on the Nanowells page opens.")


def anchors_told(input_dir, wells: list[str]) -> list[dict]:
    """Each anchor of *wells* with where it is and whose it is, for the plan, its id and the form the person approves."""
    return [{"well": well, "timepoint": tp, "x_um": one.x_um, "y_um": one.y_um, "set_by": one.made_by or "person"}
            for (well, tp), one in sorted(read_anchors(anchors_path(input_dir)).items()) if well in wells]
