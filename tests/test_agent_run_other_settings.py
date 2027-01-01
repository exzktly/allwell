"""What the settings of an agent's run do to a plate and its results (``analyze/agent_run.py``, AG28).

That each setting gives the form's own command is ``tests/test_agent_run_every_setting.py``. Here a plate with two measured
wells and one that is not is planned and run: which wells are replaced, added to or left out, what is refused, and what the
plan, the list and the job say.
"""

from __future__ import annotations

import dataclasses
import json
import shutil
import zipfile

import pytest

from agent import protocol as P
from agent.job_process import Job
from analyze import agent_run as R
from services import pipeline_runner
from tests import test_agent_run as T
from tests._standin_remote import _blobs_tif

own_state, measured, plate, begun, converting = T.own_state, T.measured, T.plate, T.begun, T.converting
FILL_IN = {"analyze_existing_output": "incremental"}


def _would(folder, **how) -> dict:
    return T._plan(folder, **how)["would_do"]


def _wells(would: dict) -> tuple:
    return tuple(would[f"{what}_wells"] for what in ("runs", "keeps", "replaces")) + (would["adds_to_wells"],)


# ── which wells ─────────────────────────────────────────────────────────────

def test_a_forced_well_is_named_as_replaced_and_is_the_only_one(plate, tmp_path):
    other = {"analyze_force_wells": "a1"}
    assert _wells(_would(plate, other=other)) == (["A01", "B01"], ["A02"], ["A01"], [])
    old = {w: T._csv(plate, w).stat().st_mtime_ns for w in ("A01", "A02")}
    result = T._run(plate, Job(tmp_path), other=other)
    assert sorted(result["wells_measured"]) == ["A01", "A02", "B01"]
    assert T._csv(plate, "A01").stat().st_mtime_ns > old["A01"] and T._csv(plate, "A02").stat().st_mtime_ns == old["A02"]


def test_a_forced_well_stays_forced_beside_one_whose_results_are_not_whole(plate):
    from pipeline.run_report import withdraw_seal

    withdraw_seal(plate / "out", "A02")
    how = {"other": {"analyze_force_wells": "A01"}}
    planned = T._plan(plate, **how)
    assert planned["would_do"]["replaces_wells"] == ["A01", "A02"]
    assert R._checked(T._request(plate, planned["plan_id"], **how)).spec.opts["force_wells"] == ["A01", "A02"]
    how = {"other": {"analyze_force_wells": "A01, B01"}}        # B01 has no results yet, and stays as the form has it
    assert R._checked(T._request(plate, T._plan(plate, **how)["plan_id"], **how)).spec.opts["force_wells"] == ["A01", "A02", "B01"]


def test_the_plan_files_each_option_under_who_chose_it(plate):
    settings = T._plan(plate, other={"analyze_background": "top_hat"})["settings"]
    assert settings["said"]["background"] == "top_hat" and "background" not in settings["app_defaults"]
    assert "background" in T._plan(plate)["settings"]["app_defaults"]


@pytest.mark.parametrize("other, wells", [
    ({"analyze_skip_wells": "A01"}, (["B01"], ["A02"], [], [])),
    ({"analyze_skip_wells": "A02, B1", "analyze_force_wells": "A01"}, (["A01"], [], ["A01"], [])),
])
def test_a_well_left_out_is_in_no_list(plate, other, wells):
    assert _wells(_would(plate, other=other)) == wells


@pytest.mark.parametrize("how, says", [
    ({"other": {"analyze_force_wells": "A01, C07"}}, "The plate has no C07. Its wells are A01, A02, B01"),
    ({"other": {"analyze_skip_wells": "C07"}}, "The plate has no C07"),
    ({"other": {"analyze_skip_wells": "A01, A02, B01"}}, "covers every well in the input"),
    ({"other": {"analyze_force_wells": "A01"}, "wells": ["A02", "B01"]}, "analyze_force_wells names A01, which this run leaves"),
    ({"other": {"analyze_force_wells": "A01, A02, B01", **FILL_IN}}, "nothing is left to fill in"),
    ({"other": {"analyze_force_wells": "A01", **FILL_IN}, "wells": ["A01"]}, "nothing is left to fill in"),
    ({"other": FILL_IN}, "nothing is left to fill in"),
])
def test_wells_that_make_no_sense_together_are_refused(plate, how, says):
    with pytest.raises(P.Refused, match=says):
        T._plan(plate, **how)


def _add_a_timepoint(folder, well: str) -> None:
    with zipfile.ZipFile(folder / "in" / f"{well}.zip", "a") as zf:
        for n, channel in enumerate(("NIR", "GFP")):
            zf.writestr(f"exp_{channel}_{well}_1_T02.tif", _blobs_tif(n))


def test_filling_in_names_the_well_it_adds_to_and_keeps_its_rows(plate, tmp_path):
    """A timepoint was added to A02 since it was measured."""
    import pandas as pd

    _add_a_timepoint(plate, "A02")
    raw, before = T._hashes(plate / "in"), pd.read_csv(T._csv(plate, "A02"))
    old = T._csv(plate, "A01").stat().st_mtime_ns
    assert _would(plate)["replaces_wells"] == ["A02"], "without the setting the whole well is measured again"
    assert _wells(_would(plate, other=FILL_IN)) == (["A02", "B01"], ["A01"], [], ["A02"])
    result = T._run(plate, Job(tmp_path), other=FILL_IN)
    after = pd.read_csv(T._csv(plate, "A02"))
    assert sorted(result["wells_measured"]) == ["A01", "A02", "B01"] and result["shortfall"] is None
    assert len(after) > len(before) and after["timepoint"].nunique() == 2 and before["timepoint"].nunique() == 1
    assert T._csv(plate, "A01").stat().st_mtime_ns == old and T._hashes(plate / "in") == raw


def test_a_well_of_other_settings_is_not_added_to(plate):
    _add_a_timepoint(plate, "A02")
    how = {"other": {**FILL_IN, "analyze_background": "top_hat"}}
    with pytest.raises(P.Refused, match="A01"):
        T._plan(plate, **how)
    how["other"]["analyze_force_wells"] = "A01, A02"
    with pytest.raises(P.Refused, match="nothing is left to fill in"):
        T._plan(plate, **how)
    del how["other"]["analyze_existing_output"]
    assert _wells(_would(plate, **how)) == (["A01", "A02", "B01"], [], ["A01", "A02"], [])


def test_a_start_says_when_the_wells_it_would_add_to_are_others(plate, begun):
    _add_a_timepoint(plate, "A02")
    how = {"other": FILL_IN}
    plan_id = T._plan(plate, **how)["plan_id"]
    _add_a_timepoint(plate, "A01")
    with pytest.raises(P.Refused, match="the wells whose results it would add to were A02 and are A01, A02"):
        R.start(T._request(plate, plan_id, **how))
    assert begun == []


def test_results_from_before_a_conversion_are_not_added_to_but_can_be_forced(converting, plate):
    dest, job_id, _end = converting
    dest.mkdir()
    shutil.copytree(plate / "out", dest / "out")
    with pytest.raises(P.Refused, match="holds results of A01, A02 already, .* can only replace them"):
        T._plan(dest, after_job=job_id, other=FILL_IN)
    with pytest.raises(P.Refused, match="holds results of A02 already"):
        T._plan(dest, after_job=job_id, other={"analyze_force_wells": "A01"})
    assert _would(dest, after_job=job_id, other={"analyze_force_wells": "A01, A02"})["replaces_wells"] == ["A01", "A02"]


# ── folders and names ───────────────────────────────────────────────────────

@pytest.mark.parametrize("where, says", [
    *((w, "the scratch folder must be a place of its own") for w in ("in", "in/new", ".")),
    ("in/A01.zip/x", "cannot be the scratch folder: .*A01.zip is a file")])
def test_temporary_files_never_go_among_the_raw_images(plate, where, says):
    raw = T._hashes(plate / "in")
    with pytest.raises(P.Refused, match=says):
        T._plan(plate, other={"analyze_scratch_dir": str(plate / where)})
    assert T._hashes(plate / "in") == raw


def test_the_folders_settings_name_are_told_for_the_server_to_check(plate, tmp_path):
    assert T._plan(plate)["folders"] == {}
    got = T._plan(plate, other={"analyze_scratch_dir": str(tmp_path / "fast")})
    assert got["folders"] == {"writes": str(tmp_path / "fast")}
    listed = R.list_settings(P.ListRunSettings(path=str(plate), settings=P.RunSettings(
        **T.SETTINGS, other={"analyze_scratch_dir": str(tmp_path / "fast")})))
    assert listed["folders"] == got["folders"] and listed["dataset"] == got["dataset"]


def test_file_names_read_as_the_person_said(plate):
    """The names here are ``exp_NIR_A01_1_T01``: read the other way round, the channel is the field's name."""
    said = {"filename_schema": "experiment:channel:well:fov:timepoint", "filename_separator": "_"}
    assert T._plan(plate, **said)["settings"]["said"]["filename_schema"] == said["filename_schema"]
    for change, says in (({"filename_separator": None}, "go together"), ({"filename_schema": None}, "go together"),
                         ({"filename_schema": "channel:dish:well"}, "filename_schema has 'dish', which is none of"),
                         ({"filename_schema": "well:fov:timepoint"}, "\"channel\" must appear exactly once in the schema"),
                         ({"filename_schema": "experiment:channel:well:well:timepoint"}, "\"well\" must appear exactly once")):
        with pytest.raises(P.Refused, match=says):
            T._plan(plate, **{**said, **change})


def test_how_file_names_read_is_not_said_of_a_conversion(converting):
    dest, job_id, _end = converting
    with pytest.raises(P.Refused, match="filename_schema is not for after_job"):
        T._plan(dest, after_job=job_id, filename_schema="channel:well", filename_separator="_")


# ── the list, the plan and the start ────────────────────────────────────────

def _listed(folder, group=None, **said) -> dict:
    return R.list_settings(P.ListRunSettings(path=str(folder), group=group, settings=P.RunSettings(**{**T.SETTINGS, **said})))


def test_the_list_names_every_setting_and_tells_all_of_one_group(plate):
    named = _listed(plate, other={"analyze_background": "top_hat"})
    groups = {one["group"]: [s["name"] for s in one["settings"]] for one in named["groups"]}
    assert {"Image correction", "Measurements & filters", "Run scope"} <= set(groups)
    assert named["set_by_a_field"]["analyze_seg_method"] == "segmentation_method"
    assert {one["name"] for one in named["settings_in_force"] if one["from"] == "the request"} == {
        "analyze_background", "analyze_seg_method"}
    group = _listed(plate, "Image correction", other={"analyze_background": "top_hat"})
    by_name = {one["name"]: one for one in group["settings"]}
    assert set(by_name) == set(groups["Image correction"]) and "groups" not in group
    background = by_name["analyze_background"]
    assert (background["value"], background["default"]) == ("top_hat", "robust_mesh")
    assert "none" in {c["value"] if isinstance(c, dict) else c for c in background["choices"]}
    assert "top_hat" in by_name["analyze_mesh_ratio"]["not_now"] and "not_now" not in by_name["analyze_tophat_radius_nir"]
    with pytest.raises(P.Refused, match="Unknown group of the Analyze form settings 'Colours'"):
        _listed(plate, "Colours")


def test_the_list_is_there_before_everything_is_answered_and_for_a_plate_with_nothing_to_run(plate, tmp_path):
    open_ = _listed(plate, plate=None)
    assert open_["needs_an_answer"][0]["settings"] == ["plate"] and open_["settings_in_force"] is None
    T._run(plate, Job(tmp_path))
    with pytest.raises(P.Refused, match="nothing to run"):
        T._plan(plate)
    assert _listed(plate)["groups"]


def test_a_changed_setting_is_another_run(plate, begun):
    planned = T._plan(plate, other={"analyze_mesh_ratio": "5"})
    with pytest.raises(P.Refused, match="bg_mesh_ratio was|mesh_ratio was"):
        R.start(T._request(plate, planned["plan_id"], other={"analyze_mesh_ratio": "6"}))
    assert begun == []
    R.start(T._request(plate, planned["plan_id"], other={"analyze_mesh_ratio": "5"}))
    assert len(begun) == 1


def test_one_requests_settings_are_not_the_next_ones(plate):
    """Nor another dataset's: an open window's form, and what it keeps, are never read."""
    before = T._plan(plate)
    T._plan(plate, other={"analyze_mesh_ratio": "5", "analyze_shape_metrics": ["area"], "analyze_skip_wells": "A01"})
    after = T._plan(plate)
    assert (after["plan_id"], after["settings"], after["settings_in_force"]) == (
        before["plan_id"], before["settings"], before["settings_in_force"])


def test_the_run_that_starts_has_every_setting_the_form_would_hand_the_runner(plate, tmp_path, monkeypatch):
    """At the one call both make: ``AnalyzeTab.start_run`` and ``analyze.agent_run.run``."""
    handed = {}

    class Began(Exception):
        pass

    def start(_self, _script, opts, **how):
        handed.update(opts=opts, **how)
        raise Began

    monkeypatch.setattr(pipeline_runner.PipelineRunner, "start", start)
    pytest.importorskip("analyze.tracking_local", reason="the Tracking feature is not in this build")
    monkeypatch.setattr("analyze.tracking_local.saved_python", lambda: "/env/bin/python")
    how = {"other": {"analyze_background": "top_hat", "analyze_skip_wells": "A01", "analyze_scratch_dir": str(tmp_path / "s")}}
    plan_id = T._plan(plate, **how)["plan_id"]
    with pytest.raises(Began):
        R.run(dataclasses.asdict(T._request(plate, plan_id, **how)), Job(tmp_path))
    assert (handed["opts"]["background"], handed["opts"]["skip_wells"], handed["opts"]["scratch_dir"]) == (
        "top_hat", ["A01"], str(tmp_path / "s"))
    assert handed["local_track_python"] == "/env/bin/python" and handed["remote"] is None
    assert handed["journal_spec"]["opts"]["background"] == "top_hat"


def test_a_plan_can_be_written_down_whole(plate):
    """It goes over a pipe as JSON, and so do the instructions of its job."""
    got = T._plan(plate, other={"analyze_shape_metrics": ["area", "extent"], "analyze_flatfield": "basic"})
    assert json.loads(json.dumps(got)) == got
