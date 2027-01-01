"""Every setting of the Analyze form, set by an AI agent, is the run a person's own form would start (AG28).

``analyze/agent_form.py`` is the form without its window. The two tests on a real ``AnalyzeTab`` are what holds it to the
form: a control that is on screen and enabled there is one an agent can set, and each one set gives the same command. A new
control has no entry in :data:`VALUES` and fails :func:`test_every_setting_has_a_value_here`.
"""

from __future__ import annotations

import re
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from agent import protocol as P
from analyze import agent_run_settings as S
from analyze.agent_form import CHANGES_NO_RESULT, WITHHELD, WindowlessForm, role_name, settings_of
from analyze.qc_controls import MESH_HINT
from services.pipeline_service import build_pipeline_args
from services.run_spec import RunSpec

pytest.importorskip("analyze.tracking_controls", reason="the Tracking feature is not in this build")

SCHEMA = "experiment:channel:well:fov:timepoint"
PLAIN, PHASED = ("DAPI", "GFP", "Cy5"), ("PHASE", "GFP", "DAPI", "Cy5")
RECORD = {"timepoints": {"0h": {"z_step_um": 2.0, "pixel_size_um": {"x": 0.65, "y": 0.65}, "z_planes": 5}}}

#: ``(what the request says, the channels, the planes, the connection)``.
STATES = {
    "ordinary": ({}, PLAIN, 1, None),
    "phase": ({"segmentation_channel": "DAPI"}, PHASED, 1, None),
    "watershed": ({"segmentation_method": S.WATERSHED, "cytoplasm_channel": "GFP"}, PLAIN, 1, None),
    "cellpose": ({"segmentation_method": "cellpose", "segmentation_channel": "GFP"}, PLAIN, 1, None),
    "labelfree": ({"segmentation_method": "cellpose_labelfree"}, PHASED, 1, None),
    "classical": ({"segmentation_method": "classical_threshold"}, PLAIN, 1, None),
    "nanowell": ({"plate": "nanowell", "nanowell_format": "50um"}, PHASED, 1, None),
    "custom nanowell": ({"plate": "nanowell", "nanowell_format": "custom"}, PHASED, 1, None),
    "stack": ({"z_handling": "mean"}, PLAIN, 5, None),
    "one plane": ({"z_handling": "plane"}, PLAIN, 5, None),
    "volume": ({"z_handling": "volume", "segmentation_method": "classical_threshold"}, PLAIN, 5, None),
    "nanowell stack": ({"plate": "nanowell", "nanowell_format": "50um", "z_handling": "mean"}, PHASED, 5, None),
    "cluster": ({}, PLAIN, 1, "hpc"),
}
#: The same plates sent to a saved connection, where the form offers and hands on other things.
STATES |= {f"{name} on hpc": (*state[:3], "hpc") for name, state in STATES.items() if name not in ("ordinary", "cluster")}
CUSTOM = {"analyze_nanowell_diameter_um": "80", "analyze_nanowell_pitch_um": "110"}
BLANK = {"analyze_background": "empty_well", "analyze_background_well": "B02"}
CONTROLS = {"analyze_auto_threshold_method": "controls", "analyze_pos_control_well": "A01", "analyze_neg_control_well": "B02"}
TRACK = {"analyze_track_on": True}
DEBRIS = {"analyze_qc_remove_debris": True}
#: ``{setting: (the state it is set in, its value, the other settings it needs)}``, none at its default.
VALUES: dict[str, tuple] = {
    "analyze_channel_DAPI_role": ("labelfree", "smfish", {}), "analyze_channel_GFP_role": ("ordinary", "smfish", {}),
    "analyze_channel_Cy5_role": ("ordinary", "phase", {}), "analyze_channel_PHASE_role": ("phase", "quantify", {}),
    "analyze_cellpose_nuclei_channel": ("cellpose", "DAPI", {}), "analyze_cellpose_flow": ("labelfree", "0.6", {}),
    "analyze_cellpose_cellprob": ("cellpose", "-1.5", {}), "analyze_stardist_prob": ("watershed", "0.35", {}),
    "analyze_stardist_nms": ("ordinary", "0.4", {}), "analyze_cellpose_model": ("cellpose", "cyto3", {}),
    "analyze_classical_foreground": ("classical", "li", {}), "analyze_classical_seeds": ("classical", "spacing", {}),
    "analyze_flatfield": ("ordinary", "basic", {}), "analyze_background": ("ordinary", "top_hat", {}),
    "analyze_tophat_radius_nir": ("ordinary", "44", {}), "analyze_no_tophat_nir": ("ordinary", True, {}),
    "analyze_tophat_radius_fluor": ("ordinary", "45", {}), "analyze_no_tophat_fluor": ("ordinary", True, {}),
    "analyze_fft_small_nir": ("ordinary", "4", {"analyze_background": "fft_bandpass"}),
    "analyze_fft_small_fluor": ("ordinary", "5", {"analyze_background": "fft_bandpass"}),
    "analyze_mesh_ratio": ("ordinary", "5.5", {}), "analyze_mesh_sigma": ("ordinary", "2.5", {}),
    "analyze_background_well": ("ordinary", "B02", BLANK),
    "bg_map_pair": ("ordinary", "B02=A01", BLANK),
    "analyze_shape_metrics": ("ordinary", ["area", "perimeter"], {}),
    "analyze_qc_remove_debris": ("ordinary", True, {}), "analyze_qc_min_area": ("ordinary", "30", DEBRIS),
    "analyze_qc_max_area": ("ordinary", "3000", DEBRIS), "analyze_qc_min_solidity": ("ordinary", "0.7", DEBRIS),
    "analyze_measure_focus": ("ordinary", False, {}), "analyze_focus_min": ("ordinary", "0.3", {}),
    "analyze_csv_prefix": ("nanowell", "day3", {}), "analyze_run_check": ("nanowell", False, {}),
    "analyze_phase_reference": ("phase", False, {}), "analyze_tophat_source_dtype": ("ordinary", False, {}),
    "analyze_tf_threads": ("nanowell", "3", {}), "analyze_workers": ("nanowell", "2", {}),
    "analyze_stardist_tile_px": ("watershed", "512", {}), "analyze_cpu_only": ("nanowell", True, {}),
    "analyze_allow_low_disk": ("cluster", True, {}), "analyze_scratch_dir": ("nanowell", "/scratch/here", {}),
    "analyze_existing_output": ("ordinary", "incremental", {}), "analyze_skip_wells": ("cluster", "A01", {}),
    "analyze_force_wells": ("cluster", "A01", {}), "analyze_auto_threshold": ("nanowell", False, {}),
    "analyze_auto_threshold_method": ("ordinary", "controls", CONTROLS),
    "analyze_pos_control_well": ("ordinary", "A01", CONTROLS), "analyze_neg_control_well": ("ordinary", "B02", CONTROLS),
    "analyze_remote_batch_size": ("cluster", "3", {}), "analyze_remote_upload_ahead": ("cluster", "none", {}),
    "analyze_cleanup_remote": ("cluster", False, {}), "analyze_dry_run_cleanup": ("cluster", True, {}),
    "analyze_z_plane": ("one plane", "3", {}), "analyze_z_range": ("stack", [2, 4], {}),
    "analyze_z_step_every": ("nanowell stack", "2", {}), "analyze_z_step_um": ("volume", "1.5", {}),
    "analyze_pixel_size_um": ("volume", "0.5", {}), "analyze_z_volume_method": ("volume", "linked", {}),
    "analyze_smfish_filter_z": ("volume", "per_plane", {"analyze_channel_GFP_role": "smfish"}),
    "analyze_nanowell_geometry": ("nanowell", "infer", {}), "analyze_nanowell_model": ("nanowell", "cyto3", {}),
    "analyze_nanowell_segment_on": ("nanowell", "raw", {}), "analyze_nanowell_segment_scope": ("nanowell", "tile", {}),
    "analyze_nanowell_resize": ("nanowell", "none", {}), "analyze_nanowell_fluor_background": ("nanowell", "empty_well", {"analyze_nanowell_empty_well": "B02"}),
    "analyze_nanowell_flow_threshold": ("nanowell", "0.6", {}), "analyze_nanowell_cellprob_threshold": ("nanowell", "-1", {}),
    "analyze_nanowell_margin_um": ("nanowell", "3", {}), "analyze_nanowell_square_edge_deg": ("nanowell", "20", {}),
    "analyze_nanowell_occluded_below": ("nanowell", "0.4", {}), "analyze_nanowell_clipped_below": ("nanowell", "0.8", {}),
    "analyze_nanowell_empty_well": ("nanowell", "B02", {}),
    "analyze_nanowell_diameter_um": ("custom nanowell", "80", CUSTOM), "analyze_nanowell_pitch_um": ("custom nanowell", "110", CUSTOM),
    "analyze_nanowell_registration": ("nanowell", "/plates/earlier", {}),
    "analyze_track_on": ("cluster", True, {}), "analyze_track_mode": ("ordinary", "ilp", TRACK),
    "analyze_track_model": ("ordinary", "ctc", TRACK), "analyze_track_drift": ("ordinary", False, TRACK),
    "analyze_track_division_filter": ("ordinary", False, TRACK),
    "analyze_track_interval": ("cluster", "15", TRACK),
}

#: What is set in place of the setting where its state cannot do without one.
_WITHOUT = {"analyze_nanowell_diameter_um": {**CUSTOM, "analyze_nanowell_diameter_um": "90"},
            "analyze_nanowell_pitch_um": {**CUSTOM, "analyze_nanowell_pitch_um": "120"}, "analyze_auto_threshold_method": {},
            "analyze_pos_control_well": {**CONTROLS, "analyze_pos_control_well": "B02", "analyze_neg_control_well": "A01"},
            "analyze_neg_control_well": {**CONTROLS, "analyze_pos_control_well": "B02", "analyze_neg_control_well": "A01"},
            "analyze_background_well": {"analyze_background": "empty_well", "analyze_background_well": "A01"},
            "analyze_z_plane": {"analyze_z_plane": "2"}}


def _data(channels, planes, **what) -> S.Dataset:
    z = {"z_record": RECORD} if planes > 1 else {}
    return S.Dataset(**{"schema": SCHEMA, "separator": "_", "channels": list(channels), "wells": {"A01": 2, "B02": 2},
                        "timepoints": ["0h"], "z_planes": planes, "pixel_size_um": 0.65, "tiles_need_describing": False,
                        "z": z, **what})


def _settled(state: str, other: dict | None = None, **how) -> S.Settled:
    said, channels, planes, remote = STATES[state]
    return S.settle(P.RunSettings(**{"plate": "ordinary", **said}, other=other or {}), _data(channels, planes), str(PLATE),
                    remote=remote, **how)


def _windowless(state: str) -> WindowlessForm:
    """The form in *state* before anything is refused for being incomplete (a custom format without its size)."""
    said, channels, planes, remote = STATES[state]
    filling = S._Filling(P.RunSettings(**{"plate": "ordinary", **said}), _data(channels, planes), str(PLATE), remote)
    filling.form_state.filename_schema, filling.form_state.filename_sep = SCHEMA, "_"
    for part in ("plate", "method", "channels", "wells", "z"):
        getattr(filling, part)()
    return WindowlessForm(filling.form_state)


#: A plate on disk with wells A01 and B02, for the checks that read the names of the images.
PLATE = Path("/plate")


@pytest.fixture(scope="module", autouse=True)
def plate(tmp_path_factory):
    global PLATE
    PLATE = tmp_path_factory.mktemp("plate")
    (PLATE / "in").mkdir()
    (PLATE / "nanowells").mkdir()           # an earlier nanowell run's, for its registration to be reused
    for well in ("A01", "B02"):
        with zipfile.ZipFile(PLATE / "in" / f"{well}.zip", "w") as archive:
            for channel in PLAIN:
                archive.writestr(f"EXP_{channel}_{well}_1_0h.tif", b"")
    return PLATE


@pytest.fixture(autouse=True)
def tracks_here(monkeypatch):
    """This computer can track, as its own check would find."""
    pytest.importorskip("analyze.tracking_local", reason="the Tracking feature is not in this build")
    from services.tracking_env import LocalTracking

    ready = LocalTracking("/env/bin/python", None)
    monkeypatch.setattr("analyze.tracking_local.saved_python", lambda: "/env/bin/python")
    monkeypatch.setattr("services.tracking_env.static_problem", lambda _path: None)
    monkeypatch.setattr("services.tracking_env.check_local_tracking", lambda _path, **_how: ready)
    monkeypatch.setattr(LocalTracking, "problem_for", lambda *_a, **_k: None)
    return ready


@pytest.fixture(autouse=True)
def hpc_is_saved(tmp_path, monkeypatch):
    """``hpc`` is in ``remotes.toml``: a server the file does not hold is refused under *Run on*."""
    (tmp_path / "remotes.toml").write_text('[remote.hpc]\nssh_alias = "login"\n', encoding="utf-8")
    monkeypatch.setenv("ALLWELL_REMOTES", str(tmp_path / "remotes.toml"))


@pytest.fixture
def forms(qapp, tracks_here):
    """Real Analyze forms, each filled as the person of a state fills it."""
    from analyze.tab import AnalyzeTab

    made = []

    def form(state: str) -> AnalyzeTab:
        page = AnalyzeTab()
        made.append(page)
        ours = _windowless(state)._form_state
        said, channels, planes, remote = STATES[state]
        theirs = page._form_state
        theirs.remotes = ["hpc"]
        theirs.input_dir, theirs.filename_schema, theirs.filename_sep, theirs.remote_name = str(PLATE), SCHEMA, "_", remote
        if ours.nanowell_on:
            page._nanowell_cb.setChecked(True)
            theirs.nanowell["nanowell_format"] = said["nanowell_format"]
        else:
            theirs.seg_method = ours.seg_method
        page._set_fluor_rows([c.name for c in ours.channels], smfish=[], phase=ours.phase_token())
        theirs.nuclear_token, theirs.cytoplasm_token = ours.nuclear_token, ours.cytoplasm_token
        theirs.track_local, theirs.track_local_result = "ready", tracks_here
        page._z_probe = SimpleNamespace(planes=planes, has_stacks=planes > 1)
        theirs.z_handling, theirs.z_stacks, theirs.z_record = ours.z_handling, planes, ours.z_record
        page._refresh_remote_controls()
        return page

    yield form
    for page in made:
        page.deleteLater()


def _bound(form, name: str):
    """The form's own control of a setting; a channel's row is found by its channel."""
    row = next((c for c in form._form_state.channels if role_name(c.name) == name), None)
    return form._form_binder.bound(f"analyze_channel_{row.uid}_role" if row else name)


# ── the form's own controls ─────────────────────────────────────────────────

def test_every_setting_has_a_value_here():
    offered = set().union(*(settings_of(_windowless(state)).offered() for state in STATES))
    assert offered == set(VALUES)


def test_every_value_control_of_the_form_is_a_setting_a_field_or_withheld(forms):
    """Read off the real page: a control its sections build and :func:`_specs` does not find would be missing in silence."""
    form = forms("ordinary")
    ours = {*settings_of(WindowlessForm(form._form_state), whole=True).every(), *WITHHELD}
    names = {f"analyze_channel_{c.uid}_role": role_name(c.name) for c in form._form_state.channels}
    theirs = {names.get(b.spec.id, b.spec.id) for b in form._form_binder.controls() if b.spec.valued}
    typed = {f"analyze_channel_{c.uid}_name" for c in form._form_state.channels}         # the request's channels
    assert theirs - ours == typed


#: Controls the form leaves on screen in a state in which no run reads them.
SHOWN_AND_UNREAD = {
    "nanowell": {"analyze_shape_metrics", "analyze_qc_remove_debris", "analyze_measure_focus", "analyze_focus_min",
                 "analyze_phase_reference", "analyze_tophat_source_dtype", "analyze_stardist_tile_px"},
}
SHOWN_AND_UNREAD |= dict.fromkeys(("cellpose", "labelfree", "classical", "volume"), {"analyze_stardist_tile_px"})
SHOWN_AND_UNREAD["custom nanowell"] = SHOWN_AND_UNREAD["nanowell stack"] = SHOWN_AND_UNREAD["nanowell"]
SHOWN_AND_UNREAD |= {f"{name} on hpc": unread for name, unread in SHOWN_AND_UNREAD.items()}


@pytest.mark.parametrize("state", STATES)
def test_an_agent_can_set_what_is_on_the_persons_screen_and_nothing_else(forms, state):
    form = forms(state)
    for section in form._section_widgets:
        form.reveal_section(section)
    settable = {}
    for name in settings_of(_windowless(state)).offered():
        if name == "bg_map_pair":
            continue                # the form's button, whose rule is the same spec's
        widget = _bound(form, name).widget
        settable[name] = widget.isVisibleTo(form) and widget.isEnabled()
    windowless = _windowless(state)
    windowless._form_state.track_local = "ready"
    ours = {name: not setting.why_not() for name, setting in settings_of(windowless).offered().items() if name in settable}
    unread = SHOWN_AND_UNREAD.get(state, set())
    assert {n for n in ours if ours[n] != settable[n]} == unread
    assert not any(ours[name] for name in unread)


@pytest.mark.parametrize("there", [False, True], ids=["here", "on hpc"])
@pytest.mark.parametrize("name", VALUES)
def test_each_setting_gives_the_command_the_form_gives(forms, name, there):
    state, value, needs = VALUES[name]
    if there:
        state = {"ordinary": "cluster", "cluster": "cluster"}.get(state, f"{state} on hpc")
    other = {**needs, name: str(PLATE) if value == "/plates/earlier" else value}
    settled = _settled(state, other)
    form = forms(state)
    settings = settings_of(settled.form)
    for one, given in other.items():
        spec = settings.every()[one].spec
        said = settings.every()[one].read_given(given)
        if one == "bg_map_pair":
            form._background_map = said
        else:
            form._form_binder.write(_bound(form, one).spec.bind, said)
        assert spec.bind.startswith("analyze.")
    theirs = form._collect_run_spec()
    ours = _spec_of(settled)
    assert ours.to_json() == theirs.to_json()
    assert _argv(ours) == _argv(theirs)
    plain = _spec_of(_settled(state, _WITHOUT.get(name, needs)))
    assert plain.to_json() != ours.to_json(), "the setting changed nothing, so this measures nothing"


def _spec_of(settled) -> RunSpec:
    """As ``analyze.agent_run._Worked.spec`` makes it."""
    from analyze.agent_run import _Worked

    host = SimpleNamespace(name=settled.form._form_state.remote_name) if settled.form._form_state.remote_name else None
    return _Worked(Path("/plate"), Path("/plate/in"), Path("/plate/out"), None, settled, host, []).spec


def _argv(spec: RunSpec) -> list[str]:
    return build_pipeline_args(Path("/p.py"), Path("/plate/in"), Path("/plate/out"), spec.runner_opts())


# ── what is refused, and never taken and ignored ────────────────────────────

@pytest.mark.parametrize("state, other, says", [
    ("ordinary", {"analyze_mesh_ration": "5"}, "Unknown setting of the Analyze form 'analyze_mesh_ration'.*analyze_mesh_ratio"),
    ("ordinary", {"analyze_seg_method": "cellpose"}, "set by the request's own segmentation_method"),
    ("ordinary", {"analyze_auto_detect": True}, "a plan always reads the file names itself"),
    ("ordinary", {"analyze_add_detected_channels": True}, "measures every one, unless channels names some"),
    ("ordinary", {"analyze_mesh_ratio": "lots"}, "Mesh.*number"),
    ("ordinary", {"analyze_background": "polynomial"}, "Unknown choice of analyze_background"),
    ("ordinary", {"analyze_mesh_ratio": "5", "analyze_background": "none"}, "does not show it while background is 'none'"),
    ("ordinary", {"analyze_tophat_radius_nir": "44", "analyze_no_tophat_nir": True}, "turns the background subtraction of the segm"),
    ("ordinary", {"analyze_tophat_radius_fluor": "44", "analyze_no_tophat_fluor": True}, "subtraction of the channels measured off"),
    ("ordinary", {"analyze_qc_min_area": "30"}, "qc_remove_debris is False"),
    ("ordinary", {"analyze_cellpose_flow": "0.6"}, "it is for cellpose and cellpose_labelfree, and segmentation_method is st"),
    ("ordinary", {"analyze_nanowell_margin_um": "3"}, "plate does not say that this is one"),
    ("ordinary", {"analyze_z_step_every": "2"}, "these images hold one plane each"),
    ("ordinary", {"analyze_cleanup_remote": False}, "it is for a run on a saved connection, and run_on is this computer"),
    ("ordinary", {"analyze_phase_reference": False}, "no channel is the phase image"),
    ("ordinary", {"analyze_track_drift": False}, "Tick Track cells first"),
    ("ordinary", {"analyze_existing_output": "force"}, "the request's own replace does that"),
    ("ordinary", {"analyze_existing_output": "incremental", **TRACK}, "track"),
    ("cluster", {"analyze_existing_output": "incremental", **TRACK}, "A run that fills in what is missing is not tracked"),
    ("nanowell on hpc", {"analyze_existing_output": "incremental"}, "cannot run a nanowell plate on a remote host"),
    ("ordinary", {"analyze_force_wells": "Z99"}, "Z99"),
    ("ordinary", {"analyze_csv_prefix": "../other"}, "it begins the names of the result files"),
    ("ordinary", {"analyze_csv_prefix": "a\\b"}, "it begins the names of the result files"),
    ("ordinary", {"analyze_scratch_dir": "tmp"}, "give the whole path of the folder"),
    ("ordinary", {**BLANK, "bg_map_pair": "B02 A01"}, "bg_map_pair cannot be 'B02 A01'"),
    ("ordinary", {**BLANK, "bg_map_pair": "A01=B02"}, "names B02, which .* does not use as a blank"),
    ("nanowell", {"analyze_background": "none"}, "a nanowell run applies no flat-field or background correction"),
    ("nanowell", {"analyze_cellpose_flow": "0.6"}, "settings of its own, which are in the group Nanowell array"),
    ("nanowell", {"analyze_shape_metrics": ["area"]}, "a nanowell run does not read it"),
    ("nanowell", {"analyze_stardist_tile_px": "512"}, "does not use StarDist"),
    ("nanowell", {"analyze_channel_GFP_role": "smfish"}, "a nanowell run counts no spots"),
    ("nanowell", {"analyze_nanowell_pitch_um": "110"}, "It is for nanowell_format custom"),
    ("nanowell", {**TRACK}, "Nanowell runs are not tracked"),
    ("custom nanowell", {}, "diameter"),
    ("labelfree", {"analyze_channel_PHASE_role": "quantify"}, "'Phase'"),
    ("labelfree", {"analyze_channel_RFP_role": "smfish"}, "Unknown setting"),
    ("watershed", {"analyze_stardist_prob": "1.5"}, "StarDist"),
    ("stack", {"analyze_z_range": [2, 9]}, "between 1 and 5, not .2, 9."),
    ("stack", {"analyze_z_range": [4, 2]}, "between 1 and 5"),
    ("stack", {"analyze_z_range": [2.5, 4]}, "two whole numbers"),
    ("stack", {"analyze_z_plane": "2"}, "z_handling is 'mean'"),
    ("one plane", {"analyze_z_plane": "7"}, "Plane must be a whole number from 1 to 5"),
])
def test_what_this_run_would_not_use_is_refused_with_the_reason(state, other, says):
    with pytest.raises(P.Refused, match=says) as refused:
        _settled(state, other)
    sentences = [s for s in re.split(r"(?<=\.) ", str(refused.value)) if len(s) > 12]
    assert len(sentences) == len(set(sentences)), "a sentence is said twice"


def test_what_no_reason_was_written_for_is_refused_all_the_same_when_it_changes_nothing(monkeypatch):
    """The command line is what tells: a control that no rule knows to be idle still leaves it as it was."""
    monkeypatch.setattr(WindowlessForm, "unused", lambda _self, _spec: "")
    for beside in ({}, {**BLANK, "bg_map_pair": "B02=A01"}):
        with pytest.raises(P.Refused, match="analyze_stardist_tile_px .* would change nothing in this run"):
            _settled("classical", {"analyze_stardist_tile_px": "512", **beside})


def test_what_a_setting_is_called_says_what_it_is_away_from_its_card():
    for state in STATES:
        there = settings_of(_windowless(state)).offered()
        called = [setting.label() for setting in there.values()]
        if "analyze_mesh_ratio" in there:       # its help stands above the row, not in the control
            assert MESH_HINT in there["analyze_mesh_ratio"].described(None)["help"]
        assert len(called) == len(set(called))
        assert not set(called) & {"On", "Off", "Disable", "Enable", "Model", "Method", "Mode", "Segment", "Plane", "Planes"}


def test_replace_leaves_no_use_for_the_wells_to_force_or_what_to_do_with_results():
    for other in ({"analyze_force_wells": "A01"}, {"analyze_existing_output": "incremental"}):
        with pytest.raises(P.Refused, match="replace already measures every well again"):
            _settled("ordinary", other, replace=True)
        assert _settled("ordinary", other)


def test_a_range_a_client_wrote_with_decimal_points_is_the_same_range():
    assert _settled("stack", {"analyze_z_range": [2.0, 4.0]}).opts["z_range_index"] == "1:3"


def test_a_plate_whose_stacks_were_cut_is_told_in_the_planes_own_numbers():
    said, channels, _planes, _remote = STATES["stack"]
    cut = _data(channels, 5, z={"z_kept": (3, 4, 5, 6, 7), "z_acquired": 11, "z_record": RECORD})
    got = S.settle(P.RunSettings(plate="ordinary", **said, other={"analyze_z_range": [4, 6]}), cut, str(PLATE))
    assert got.opts["z_range_index"] == "3:5"
    with pytest.raises(P.Refused, match="between 3 and 7"):
        S.settle(P.RunSettings(plate="ordinary", **said, other={"analyze_z_range": [1, 3]}), cut, str(PLATE))


@pytest.mark.parametrize("said, says", [
    ({"z_handling": "plane"}, "known once the job that makes them has ended"), ({"z_handling": "volume"}, "known once the job"),
    ({"other": {"analyze_z_range": [2, 3]}}, "is known once the job that makes them has ended"),
    ({"other": {"analyze_background": "empty_well", "analyze_background_well": "H12"}},
     "analyze_background_well names H12, and the job that makes the dataset makes A01, B02"),
    ({"other": {**CONTROLS, "analyze_pos_control_well": "C3"}}, "analyze_pos_control_well names C03"),
])
def test_what_only_the_finished_images_say_is_not_promised(said, says):
    waiting = _data(PLAIN, 5, waiting=True)
    with pytest.raises(P.Refused, match=says):
        S.settle(P.RunSettings(plate="ordinary", **said), waiting, "/not/there/yet")
    made = {**CONTROLS, **BLANK, "analyze_z_step_every": "2"}
    assert not S.settle(P.RunSettings(plate="ordinary", other=made), waiting, "/not/there/yet").questions


def test_while_something_is_still_asked_only_the_names_are_judged():
    """What a setting may be depends on the answers, and an open question hides nothing that is wrong for good."""
    other = {"analyze_channel_GFP_role": "smfish", "analyze_nanowell_margin_um": "3"}
    asked = S.settle(P.RunSettings(other=other), _data(PHASED, 1), str(PLATE))
    assert [q["settings"] for q in asked.questions] == [["plate"]] and asked.in_force == []
    with pytest.raises(P.Refused, match="Unknown setting"):
        S.settle(P.RunSettings(other={"analyze_channel_RFP_role": "smfish"}), _data(PHASED, 1), str(PLATE))


def test_tracking_is_asked_of_this_computer_only_for_a_run_that_tracks_here(monkeypatch, tracks_here):
    from services.tracking_env import LocalTracking, Problem

    asked = []
    monkeypatch.setattr("services.tracking_env.check_local_tracking", lambda path, **_how: asked.append(path) or tracks_here)
    _settled("ordinary")
    _settled("cluster", TRACK)
    assert asked == []
    _settled("ordinary", TRACK)
    assert asked == ["/env/bin/python"]
    monkeypatch.setattr("services.tracking_env.check_local_tracking",
                        lambda path, **_how: LocalTracking(path, Problem("timeout", {"path": path, "seconds": "120"})))
    with pytest.raises(P.Refused, match="Local tracking is not working"):
        _settled("ordinary", TRACK)
    monkeypatch.setattr("services.tracking_env.static_problem", lambda _path: Problem("unset"))
    with pytest.raises(P.Refused, match="Local tracking is not set up"):
        _settled("ordinary", TRACK)
    assert _settled("cluster", TRACK).opts["track"] == "greedy"


# ── what is said of the settings in force ───────────────────────────────────

def _in_force(settled) -> dict:
    return {one["name"]: one for one in settled.in_force}


def test_each_setting_that_is_not_the_default_is_said_with_who_chose_it():
    got = _in_force(_settled("classical", {"analyze_background": "top_hat", "analyze_workers": "2", "analyze_qc_remove_debris": False}))
    assert got.pop("analyze_background") == {
        "name": "analyze_background", "label": "Background subtraction", "value": "top_hat", "reads": "Top-hat", "default": "robust_mesh",
        "default_reads": "Robust local mesh", "from": "the request", "changes_results": True}
    assert (got["analyze_workers"]["value"], got["analyze_workers"]["changes_results"]) == ("2", False)
    assert got["analyze_seg_method"]["from"] == "the request" and got["analyze_seg_channel"]["from"] == "the dataset"
    assert "analyze_qc_remove_debris" not in got, "given at its default, which changes nothing and says nothing"
    assert set(got) == {"analyze_workers", "analyze_seg_method", "analyze_seg_channel", "analyze_filename_schema"}
    named = _in_force(S.settle(P.RunSettings(plate="ordinary", segmentation_channel="Cy5"), _data(PLAIN, 1), str(PLATE)))
    assert named["analyze_seg_channel"]["from"] == "the request"


def test_a_role_is_said_against_the_one_all_well_read():
    got = _in_force(_settled("phase", {"analyze_channel_PHASE_role": "quantify", "analyze_channel_Cy5_role": "smfish"}))
    assert {n: (o["value"], o["default"], o["label"]) for n, o in got.items() if n.endswith("_role")} == {
        "analyze_channel_PHASE_role": ("quantify", "phase", "Role of PHASE"),
        "analyze_channel_Cy5_role": ("smfish", "quantify", "Role of Cy5")}


def test_a_nanowell_run_says_what_followed_from_the_plate():
    got = _in_force(_settled("nanowell"))
    assert got["analyze_plate_type"]["from"] == got["analyze_nanowell_format"]["from"] == "the request"
    assert "analyze_nanowell_mode" not in got and "analyze_seg_method" not in got, "what the plate decides, nobody set"


def test_the_settings_no_result_depends_on_are_settings_the_records_key_leaves_out(monkeypatch):
    """``pipeline``'s own key is what decides whether two runs measured alike, so it judges the list that says so."""
    from pipeline.cli_args import settings_key_from_argv

    def key(state, other):
        with monkeypatch.context() as patch:
            if state == "volume":           # the scale it reads from the images, which are not there, is the same on both sides
                patch.setattr("pipeline.zstack_volume.derive_run_settings", lambda *_a: None)
            found = settings_key_from_argv(_argv(_spec_of(_settled(state, other)))[2:])
        assert found, f"{state} {other}: these options have no key, so nothing can be told of them"
        return found

    beside = {"analyze_existing_output", "analyze_skip_wells", "analyze_force_wells", "analyze_csv_prefix", "analyze_run_check"}
    # Without a pixel size, which these images lack, spacing is the rule the default falls back to as well.
    beside.add("analyze_classical_seeds")
    # Recorded for Review, which leaves out the fields below it; the run itself never acts on it.
    beside.add("analyze_focus_min")
    # Tracking follows the measuring, so no measured value depends on them; its own tables do.
    beside |= {name for name in VALUES if name.startswith("analyze_track_")}
    wrong = []
    for name, (state, value, needs) in VALUES.items():
        value = str(PLATE) if value == "/plates/earlier" else value
        same = key(state, {**needs, name: value}) == key(state, _WITHOUT.get(name, needs))
        if same != (name in CHANGES_NO_RESULT) and name not in beside:
            wrong.append(name)
    assert wrong == [], "what the record's key holds and what is said to change results differ"
