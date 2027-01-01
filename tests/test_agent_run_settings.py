"""The settings of a run an AI agent asks for (``analyze/agent_run_settings.py``): the form's own, their origins, and
what is asked of the person."""

from __future__ import annotations


import pytest

from agent import protocol as P
from analyze import agent_run_settings as S
from services.pipeline_service import build_pipeline_args
from services.run_spec import RunSpec

SCHEMA = "experiment:channel:well:fov:timepoint"


def _data(channels=("DAPI", "GFP", "Cy5"), **what) -> S.Dataset:
    return S.Dataset(**{"schema": SCHEMA, "separator": "_", "channels": list(channels), "wells": {"A01": 2, "B02": 2},
                        "timepoints": ["0h"], "z_planes": 1, "pixel_size_um": 0.65, "tiles_need_describing": False, **what})


def _settle(data=None, **said) -> S.Settled:
    return S.settle(P.RunSettings(**{"plate": "ordinary", **said}), data or _data(), "/plate")


# ── the same run as the form's ──────────────────────────────────────────────

ORDINARY = {"plate": "ordinary", "segmentation_method": "classical_threshold", "nucleus_diameter_um": 7.5, "wells": ["B2"],
            "channels": ["Cy5"]}
WATERSHED = {"plate": "ordinary", "segmentation_method": S.WATERSHED, "cytoplasm_channel": "GFP", "min_nucleus_area_px": 80}
NANOWELL = {"plate": "nanowell", "nanowell_format": "50um", "cell_diameter_um": 12.0}
STACK = {"plate": "ordinary", "z_handling": "mean", "segmentation_method": "cellpose", "segmentation_channel": "GFP",
         "cell_diameter_px": 31.0}


def _fill(form, said, channels) -> None:
    """What a person does on the page for the same answers, through its own controls where it has one."""
    state = form._form_state
    state.filename_schema, state.filename_sep = SCHEMA, "_"
    if said["plate"] == "nanowell":
        form._nanowell_cb.setChecked(True)
        state.nanowell["nanowell_format"] = said["nanowell_format"]
        state.nanowell["nanowell_cell_diameter_um"] = "12"
        form._set_fluor_rows(channels, smfish=[], phase="PHASE")
        state.nuclear_token = "PHASE"
        return
    state.seg_method = said["segmentation_method"]
    state.nuclear_token = said.get("segmentation_channel", "DAPI")
    form._set_fluor_rows([c for c in said.get("channels", channels) if c != state.nuclear_token], smfish=[], phase="")
    state.only_wells = "B02" if "wells" in said else ""
    state.expected_nucleus_um = "7.5" if "nucleus_diameter_um" in said else state.expected_nucleus_um
    state.cytoplasm_token = said.get("cytoplasm_channel", "")
    state.min_nucleus_area = str(said.get("min_nucleus_area_px", 50))
    state.cellpose_diameter = "31" if "cell_diameter_px" in said else "0"
    state.z_handling = said.get("z_handling", "max")


@pytest.mark.parametrize("said, channels, planes", [
    (ORDINARY, ["DAPI", "GFP", "Cy5"], 1), (WATERSHED, ["DAPI", "GFP", "Cy5"], 1),
    (NANOWELL, ["PHASE", "GFP", "DAPI", "Cy5"], 1), (STACK, ["DAPI", "GFP", "Cy5"], 5),
], ids=["ordinary", "watershed", "nanowell", "stack"])
def test_an_agents_run_is_the_command_the_forms_own_run_is(qapp, tmp_path, said, channels, planes):
    from pathlib import Path

    from analyze.tab import AnalyzeTab

    form = AnalyzeTab()
    try:
        form._form_state.input_dir = "/plate"
        _fill(form, said, channels)
        form._form_state.z_stacks = planes
        theirs = form._collect_run_spec()
    finally:
        form.deleteLater()
    ours = RunSpec(opts=S.settle(P.RunSettings(**said), _data(channels, z_planes=planes), "/plate").opts, cleanup_remote="all")
    assert ours.to_json() == theirs.to_json()
    argv = [build_pipeline_args(Path("/p.py"), Path("/plate/in"), Path("/plate/out"), spec.runner_opts())
            for spec in (ours, theirs)]
    assert argv[0] == argv[1]
    for word in {"nanowell": ["--nanowell_format", "50um", "--phase_token", "PHASE"], "stack": ["--z_handling", "mean"],
                 "ordinary": ["--only_wells", "--expected_nucleus_um", "7.5"], "watershed": ["--cytoplasm_token", "80"]}[
                     "stack" if planes > 1 else "watershed" if said is WATERSHED else said["plate"]]:
        assert word in argv[0]


def test_nothing_the_person_last_used_reaches_the_settings(qapp):
    """The form opens on the folder and the focus cut last used. The agent's run starts from neither."""
    from analyze.tab import AnalyzeTab
    from core.app_settings import app_settings

    app_settings().setValue("analyze/focus_min", "0.37")
    form = AnalyzeTab()
    try:
        assert form._form_state.focus_min == "0.37", "the form no longer remembers it, so this measures nothing"
        assert _settle().opts["focus_min"] == ""
    finally:
        form.deleteLater()
        app_settings().remove("analyze/focus_min")


# ── where each came from ────────────────────────────────────────────────────

def test_every_setting_says_where_it_came_from():
    data = _data(("PHASE", "GFP", "DAPI", "Cy5"))
    got = S.by_origin(S.settle(P.RunSettings(plate="nanowell", nanowell_format="100um", wells=["b2"]), data, "/plate"), data,
                      remote=False)
    assert got["said"] == {"segmentation_method": "cellpose_labelfree", "nanowell_format": "100um", "only_wells": ["B02"]}
    # Cells on phase, every fluorescence channel measured, the size of a pixel from the record.
    assert got["read_from_the_dataset"] == {
        "filename_schema": SCHEMA, "filename_sep": "_", "nuclear_token": "PHASE", "phase_token": "PHASE",
        "fluor_tokens": ["PHASE", "GFP", "DAPI", "Cy5"], "pixel_size_um": 0.65}
    assert got["app_defaults"]["nanowell_cell_diameter_um"] == "19.5"
    idle = [k for k in got["app_defaults"] if k.startswith(("remote_", "stardist_", "cellpose_", "classical_", "mesh_"))]
    assert idle == [], "settings of no effect on this run are listed as if they had one"


def test_a_channel_the_person_named_is_said_and_not_read():
    data = _data()
    settled = _settle(data, segmentation_channel="Cy5", channels=["GFP"])
    got = S.by_origin(settled, data, remote=True)
    assert got["said"] == {"nuclear_token": "Cy5", "fluor_tokens": ["GFP"]}
    assert got["app_defaults"]["remote_batch_size"] == "0" and "stardist_prob_thresh" in got["app_defaults"]
    assert "phase_token" not in got["read_from_the_dataset"]


@pytest.mark.parametrize("pixel, listed", [(0.65, True), (None, False)])
def test_a_size_in_micrometres_is_listed_only_where_a_pixel_has_one(pixel, listed):
    data = _data(pixel_size_um=pixel)
    got = S.by_origin(_settle(data, segmentation_method="classical_threshold"), data, remote=False)
    assert ("expected_nucleus_um" in got["app_defaults"]) is listed


def test_an_ordinary_plates_phase_image_is_measured_as_one():
    settled = _settle(_data(("DAPI", "Phase", "GFP")))
    assert (settled.opts["nuclear_token"], settled.opts["phase_token"]) == ("DAPI", "Phase")
    assert settled.opts["fluor_tokens"] == ["Phase", "GFP"]


# ── what is asked and not guessed ───────────────────────────────────────────

@pytest.mark.parametrize("channels, said, asked", [
    (("DAPI", "GFP"), {"plate": None}, ["plate"]),
    (("PHASE", "GFP"), {"plate": "nanowell"}, ["nanowell_format"]),
    # No channel, or two, named like the one cells are found in.
    (("C1", "C2"), {}, ["segmentation_channel"]),
    (("DAPI", "Hoechst", "GFP"), {}, ["segmentation_channel"]),
    (("C1", "GFP"), {"plate": "nanowell", "nanowell_format": "50um"}, ["segmentation_channel"]),
    # A nuclear stain is there, and this method segments whatever it is given as whole cells.
    (("DAPI", "GFP"), {"segmentation_method": "cellpose"}, ["segmentation_channel"]),
    (("DAPI", "GFP"), {"segmentation_method": S.WATERSHED}, ["cytoplasm_channel"]),
])
def test_what_only_the_person_knows_is_asked(channels, said, asked):
    settled = _settle(_data(channels), **said)
    assert [q["settings"] for q in settled.questions] == [asked]
    options = settled.questions[0].get("options")
    if asked == ["segmentation_channel"]:
        assert options == list(channels)
    if asked == ["cytoplasm_channel"]:
        assert options == ["GFP"]


def test_tiles_the_record_does_not_place_are_asked_for_and_then_described():
    data, said = _data(("PHASE", "GFP"), tiles_need_describing=True, pixel_size_um=None), {
        "plate": "nanowell", "nanowell_format": "50um"}
    assert _settle(data, **said).questions[0]["settings"] == list(S.GRID)
    assert _settle(data, **said, tile_grid="2x2", pixel_size_um=0.5).questions[0]["settings"] == [
        "scan_order", "tile_overlap_percent"]
    settled = _settle(data, **said, tile_grid="2x3", scan_order="top-left-row", tile_overlap_percent=10.0, pixel_size_um=0.5)
    assert not settled.questions
    assert [settled.opts[k] for k in S.GRID.values()] == ["2x3", "top-left-row", "10", "0.5"]
    assert {settled.origin[k] for k in S.GRID.values()} == {S.SAID}


# ── what is refused ─────────────────────────────────────────────────────────

@pytest.mark.parametrize("said, data, says", [
    ({"segmentation_channel": "RFP"}, {}, "Unknown channel 'RFP'"),
    ({"channels": ["gfp"]}, {}, "Unknown channel 'gfp'"),
    ({"channels": ["DAPI", "GFP"]}, {}, "DAPI is the segmentation channel"),
    ({"wells": ["H12"]}, {}, "Unknown well"),
    ({"wells": []}, {}, "wells is empty"),
    ({"z_handling": "max"}, {}, "hold one plane"),
    ({"nanowell_format": "50um"}, {}, "nanowell_format would not be used"),
    ({"cytoplasm_channel": "GFP"}, {}, "cytoplasm_channel would not be used"),
    ({"cell_diameter_px": 9.0}, {}, "cell_diameter_px would not be used"),
    ({"nucleus_diameter_um": 9.0}, {}, "nucleus_diameter_um would not be used"),
    ({"segmentation_method": "classical_threshold", "nucleus_diameter_um": 9.0}, {"pixel_size_um": None},
     "nucleus_diameter_um would not be used: these images have no recorded pixel size"),
    ({"plate": "nanowell", "nanowell_format": "50um", "segmentation_method": "stardist_nuclei"},
     {"channels": ["PHASE", "GFP"]}, "segmentation_method would not be used"),
    ({"plate": "nanowell", "nanowell_format": "50um", "pixel_size_um": 1.0}, {"channels": ["PHASE", "GFP"]},
     "the acquisition record already says"),
    ({"plate": "nanowell", "nanowell_format": "50um", "cell_diameter_um": -1.0}, {"channels": ["PHASE", "GFP"]},
     "Cell diameter"),
    ({"segmentation_method": S.WATERSHED, "cytoplasm_channel": "DAPI"}, {}, "cytoplasm"),
    ({}, {"channels": ["DAPI"]}, "no channel to measure"),
    ({"plate": "nanowell", "nanowell_format": "50um"}, {"channels": ["PHASE"]}, "no channel to measure besides PHASE"),
])
def test_what_cannot_be_is_refused_by_name(said, data, says):
    with pytest.raises(P.Refused, match=says):
        _settle(_data(**data), **said)


def test_a_build_without_the_feature_says_so(monkeypatch):
    monkeypatch.setattr("analyze.nanowell_hook.nanowells_in_build", lambda: False)
    monkeypatch.setattr("analyze.tracking_hook.tracking_in_build", lambda: False)
    with pytest.raises(P.Refused, match="no nanowell analysis"):
        _settle(_data(("PHASE", "GFP")), plate="nanowell")
    assert not [k for k in _settle().opts if k.startswith(("nanowell_", "track"))]


def test_a_build_whose_nanowell_files_were_deleted_still_runs_ordinary_plates(monkeypatch):
    """Deleted as a build deletes them: every module of the section."""
    import sys

    import analyze

    for name in ("nanowell_controls", "nanowell_preflight", "nanowell_section"):
        monkeypatch.setitem(sys.modules, f"analyze.{name}", None)
        monkeypatch.delattr(analyze, name, raising=False)
    assert not [k for k in _settle().opts if k.startswith("nanowell_")]
    with pytest.raises(P.Refused, match="no nanowell analysis"):
        _settle(_data(("PHASE", "GFP")), plate="nanowell")


def test_a_build_whose_tracking_files_were_deleted_runs_without_them(monkeypatch):
    import sys

    import analyze

    for name in ("tracking_controls", "tracking_section", "tracking_local"):
        monkeypatch.setitem(sys.modules, f"analyze.{name}", None)
        monkeypatch.delattr(analyze, name, raising=False)
    assert not [k for k in _settle().opts if k.startswith("track")]


def test_a_tracking_module_that_cannot_find_what_it_needs_is_not_taken_for_a_deleted_one(monkeypatch):
    """A build with the feature's files and not what they import is broken, and says so instead of tracking nothing."""
    import builtins
    import sys

    pytest.importorskip("analyze.tracking_controls", reason="the Tracking feature is not in this build")
    from analyze import tracking_hook

    real = builtins.__import__

    def broken(name, *args, **how):
        if name.startswith("analyze.tracking_"):
            raise ModuleNotFoundError("No module named 'torch'", name="torch")
        return real(name, *args, **how)

    monkeypatch.setattr(builtins, "__import__", broken)
    for reach, module in ((tracking_hook.tracking_controls_module, "tracking_controls"),
                          (tracking_hook.local_tracking_module, "tracking_local")):
        monkeypatch.delitem(sys.modules, f"analyze.{module}", raising=False)
        with pytest.raises(ModuleNotFoundError, match="torch"):
            reach()


def test_a_default_that_changes_the_numbers_is_said_as_a_warning():
    assert _settle(_data(z_planes=7)).warnings[0].startswith("The images are stacks of 7 planes")
    assert "max projection" in _settle(_data(z_planes=7)).warnings[0]
    assert _settle(_data(z_planes=7), z_handling="best_focus").warnings == []
    assert _settle(_data(pixel_size_um=None)).warnings[0].startswith("No pixel size")
    assert _settle(_data(shortfall="3 names did not fit.")).warnings == ["3 names did not fit."]


def test_a_method_this_build_lacks_is_refused_with_the_ones_it_has(monkeypatch):
    from ui.controls.spec import Option

    monkeypatch.setattr(S, "seg_method_options", lambda _s: [Option("stardist_nuclei", "x")])
    with pytest.raises(P.Refused, match="Unknown segmentation_method in this build 'cellpose'.*stardist_nuclei"):
        _settle(segmentation_method="cellpose")


# ── what the record says of a nanowell plate's tiles ────────────────────────

@pytest.mark.parametrize("record, needed", [("whole", False), ("none", True), ("short", True), ("broken", False)])
def test_tiles_are_asked_about_only_when_the_record_cannot_place_them(tmp_path, record, needed):
    """A record that cannot be read is refused by the preflight, in its own words, and not asked around."""
    from analyze.nanowell_preflight import nanowell_input_report, tiles_need_describing
    from util.acquisition_record import new_record, new_timepoint, write_record_file

    folder = tmp_path / "in"
    folder.mkdir()
    (folder / "A01.zip").touch()
    made = new_record()
    made["timepoints"]["0h"] = {**new_timepoint(), "pixel_size_um": {"x": 1.3, "y": 1.3}, "tile_size_px": {"x": 9, "y": 9}}
    made["tiles"] = [{"well": "A01", "timepoint": "0h", "field": f, "stage_xy_um": None,
                      "mosaic_xy_px": [0.0, 0.0] if record == "whole" or f == "1" else None} for f in ("1", "2")]
    if record in ("whole", "short"):
        write_record_file(folder / "acquisition.json", made)
    elif record == "broken":
        (folder / "acquisition.json").write_text("{")
    assert tiles_need_describing(str(tmp_path)) is needed
    if record == "broken":
        assert nanowell_input_report(str(tmp_path), {"nanowell_format": "50um"})[0]
