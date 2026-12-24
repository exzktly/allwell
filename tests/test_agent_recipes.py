"""What an agent's recipe and watch refuse, and what they say (``agent/recipes.py``, ``agent/watches.py``, ``agent/app_jobs.py``).

The files are real and so are the planners. Only the jobs are not started: ``tests/test_agent_chains.py`` does all of it."""

from __future__ import annotations

import dataclasses
import json
import re
import shutil
import time
from types import SimpleNamespace

import pytest

from agent import app_jobs, jobs, recipes, steps, watches
from agent import protocol as P
from agent.job_process import Failed, Stopped
from agent.persons_files import APP_FOLDER_ENV
from services import job_recipes as store
from services.job_queue import ChainLink, JobSpec
from tests.test_agent_chains import SETTINGS, czi


@pytest.fixture(autouse=True)
def places(tmp_path, monkeypatch):
    monkeypatch.setenv("ALLWELL_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv(APP_FOLDER_ENV, str(tmp_path / "app"))
    monkeypatch.setenv("ALLWELL_REMOTES", str(tmp_path / "remotes.toml"))
    monkeypatch.setattr(jobs, "_launch", lambda _folder: SimpleNamespace(poll=lambda: 0))
    for name in ("state", "app"):
        (tmp_path / name).mkdir()


DAPI = P.RunSettings(**SETTINGS, segmentation_channel="DAPI")
CONVERT = ("czi_import", {"source": "S", "destination": "S_dataset", "params": {}})
SUBSET = ("subset", {"source": "S_dataset", "destination": "S_A01", "wells": ["A01"]})
ANALYSE = ("analyze", {"opts": {"raw": "S_dataset", "segmentation_method": "classical_threshold"}})


def persons(tmp_path, *chain, name="mine", source="run7"):
    """A recipe the person saved in the app from *chain*, each step taking what the one before it makes."""
    at = str(tmp_path / source)
    specs = []
    for n, (kind, spec) in enumerate(chain):
        spec = json.loads(json.dumps(spec).replace('"S', f'"{at}'))
        job = JobSpec(str(n), kind, kind, spec)
        if n:
            target = {"analyze": "opts.raw", "concatenate": "dataset1", "merge_plates": "dataset1"}.get(kind, "source")
            job.set_links([ChainLink(str(n - 1), target, "chain")])
        specs.append(job)
    store.save_recipes([*store.load_recipes(tmp_path / "app"), store.recipe_from_chain(name, specs, "0")], tmp_path / "app")


def plan(tmp_path, name="mine", source="run8"):
    return recipes.plan(P.PlanRecipe(name, str(tmp_path / source)))


# ── the two stores ──────────────────────────────────────────────────────────

def test_the_persons_recipe_is_used_and_never_written(tmp_path):
    persons(tmp_path, CONVERT, SUBSET)
    czi(tmp_path / "run8")
    file, = (tmp_path / "app").iterdir()
    before = file.read_bytes()
    assert [(r["name"], r["saved_by"]) for r in recipes.listed()["recipes"]] == [("mine", "the person")]
    planned = plan(tmp_path)
    assert [s["plan"]["destination"]["path"] for s in planned["steps"]] == [str(tmp_path / "run8_dataset"), str(tmp_path / "run8_A01")]
    first = recipes.start(P.StartRecipe(planned["plan_id"], approved=True))["started"][0]
    with pytest.raises(P.Refused, match="The person has a recipe called 'mine'"):
        recipes.save("mine ", first["job_id"])
    saved = recipes.save("other", first["job_id"])
    assert saved["saved"]["saved_by"] == "an agent" and saved["replaced_one_of_that_name"] is False
    assert recipes.save("other", first["job_id"])["replaced_one_of_that_name"] is True
    persons(tmp_path, CONVERT, name="other")
    assert [(r["name"], r["saved_by"]) for r in recipes.listed()["recipes"]] == [
        ("mine", "the person"), ("other", "the person"), ("other (agent)", "an agent")]
    assert recipes.read("other (agent)")["steps"] == "Convert CZI → Subset"
    assert before != file.read_bytes() and [p.name for p in (tmp_path / "app").iterdir()] == [file.name]
    with pytest.raises(P.Refused, match="There is no recipe 'x'") as said:
        plan(tmp_path, "x")
    assert said.value.available == ["mine", "other", "other (agent)"]


def test_a_damaged_file_is_said_and_never_written_over(tmp_path):
    persons(tmp_path, CONVERT)
    czi(tmp_path / "run8")
    job = recipes.start(P.StartRecipe(plan(tmp_path)["plan_id"], approved=True))["started"][0]["job_id"]
    for text, says in (("{", "could not be read"), ('{"recipes": [3]}', "1 recipe.s. in .* damaged")):
        own = store.recipes_path(tmp_path / "state")
        own.write_text(text)
        assert re.search(says, recipes.listed()["notes"][0])
        with pytest.raises(P.Refused, match="nothing was saved"):
            recipes.save("new", job)
        assert own.read_text() == text


# ── what a stored step may not carry in ─────────────────────────────────────

def _with(step, **changes):
    kind, spec = step
    return kind, {**spec, **changes}


@pytest.mark.parametrize("chain, says", [
    ((("import_loose", {"source": "S", "destination": "S_dataset", "in_place": True}),), "works in place, .* an agent never does that to loose images"),
    ((("validate", {"dataset": "S_dataset", "apply_repair": True}),), "repair what is found without anyone having seen it"),
    ((("validate", {"dataset": "S_dataset"}),), "validate_dataset makes the same check"),
    ((_with(CONVERT, params={"invented": 3}),), "it sets invented, which an agent's conversion cannot"),
    ((CONVERT, ("analyze", {"opts": {**ANALYSE[1]["opts"], "csv_prefix": "other"}})), "cannot give a run: csv_prefix 'other'"),
    ((CONVERT, _with(CONVERT, source="S_dataset", destination="S_again")), "converts what another step makes")])
def test_what_a_request_cannot_say_is_refused_by_name(tmp_path, chain, says):
    czi(tmp_path / "run8")
    persons(tmp_path, *chain)
    with pytest.raises(P.Refused, match=says):
        plan(tmp_path)
    assert not (tmp_path / "run8_dataset").exists()


@pytest.mark.parametrize("option", ["force", "incremental", "force_wells"])
def test_a_run_that_replaces_results_is_no_step(option):
    """The app leaves these out of a recipe it saves. A file written by hand can hold them."""
    with pytest.raises(P.Refused, match="changes results that are there already"):
        app_jobs.request_of("analyze", {"opts": {**ANALYSE[1]["opts"], option: ["A01"]}}, [])


def test_an_option_the_person_set_on_the_form_is_a_setting_of_the_run(tmp_path):
    persons(tmp_path, CONVERT, ("analyze", {"opts": {**ANALYSE[1]["opts"], "expected_nucleus_um": "10", "nuclear_token": "GFP"}}))
    czi(tmp_path / "run8")
    planned = plan(tmp_path)
    assert planned["steps"][1]["plan"]["settings"]["said"]["nuclear_token"] == "GFP"
    assert app_jobs.refuse_other_options({"a": "15", "b": "", "c": None}, {"a": 15.0, "b": False}) is None
    with pytest.raises(P.Refused, match="a '15' .it would be 16"):
        app_jobs.refuse_other_options({"a": "15"}, {"a": 16.0})


def test_channels_the_person_chose_are_kept_where_the_app_would_keep_them():
    spec = {"opts": {**ANALYSE[1]["opts"], "raw": "/d", "fluor_tokens": ["GFP"], "filename_schema": "well:fov"}}
    chosen, read = app_jobs.request_of("analyze", {**spec, "auto_detect": False}, []), app_jobs.request_of(
        "analyze", {**spec, "auto_detect": True}, [])
    assert chosen.request.settings.channels == ["GFP"] and chosen.opts["filename_schema"] == "well:fov"
    assert read.request.settings.channels is None and "filename_schema" not in read.opts


def test_what_the_form_keeps_but_does_not_use_is_left_out():
    """A run's host is the recipe's; Merge Plates' first well counts only with its switch on, a CZI grid only without a file."""
    run = app_jobs.request_of("analyze", {"opts": {**ANALYSE[1]["opts"], "raw": "/d"}, "remote_name": " cluster "}, [])
    here = app_jobs.request_of("analyze", {"opts": {**ANALYSE[1]["opts"], "raw": "/d"}}, [])
    assert (run.request.run_on, here.request.run_on) == ("cluster", "this computer")
    plates = {"dataset1": "/a", "dataset2": "/b", "destination": "/c", "remap_origin": "E01"}
    assert [app_jobs.request_of("merge_plates", {**plates, "remap_enabled": on}, []).request.dataset2_first_well
            for on in (True, False)] == ["E01", None]
    grid = {"grid_rows": 2, "grid_cols": 3}
    rows = [app_jobs.request_of("czi_import", {"source": "/a", "destination": "/c", "params": {**grid, "well_source": where}},
                                []).request.settings.grid_rows for where in ("grid", "file")]
    assert rows == [2, None]


@pytest.mark.parametrize("stored, says", [
    ([], "has no steps"), ([{"kind": "subset", "spec": {}}], "step \"Subset\" of this recipe is damaged or not complete .KeyError"),
    ([{"kind": "analyze", "spec": {"opts": {
        "raw": "{source}", "segmentation_method": "stardist_seeded_watershed_cell", "min_nucleus_area_px": "x"}}}], "ValueError")])
def test_a_recipe_file_written_by_hand_is_refused_and_does_not_end_the_worker(tmp_path, stored, says):
    store.recipes_path(tmp_path / "app").write_text(json.dumps({"recipes": [{"name": "mine", "steps": stored}]}))
    assert len(recipes.listed()["recipes"]) == 1 and recipes.read("mine")["name"] == "mine"
    with pytest.raises(P.Refused, match=says):
        plan(tmp_path)


# ── running one ─────────────────────────────────────────────────────────────

def test_a_recipe_that_needs_an_answer_is_not_run(tmp_path):
    from tests._czi_fixture import plate_tiles, write_czi

    persons(tmp_path, CONVERT, SUBSET)
    (tmp_path / "run8").mkdir()
    write_czi(tmp_path / "run8" / "run.czi", plate_tiles(wells=2, channels=1))      # its wells have no names
    planned = plan(tmp_path)
    assert planned["plan_id"] is None and planned["needs_an_answer"] and "cannot be given an answer" in planned["note"]
    assert len(planned["steps"]) == 1 and planned["steps_in_all"] == 2, "what follows cannot be worked out before that"


def test_what_was_planned_is_what_is_started(tmp_path):
    persons(tmp_path, CONVERT, SUBSET)
    source = czi(tmp_path / "run8")
    planned = plan(tmp_path)
    asked = P.StartRecipe(planned["plan_id"], approved=True)
    # The saved recipe is another now. The plan is not.
    store.save_recipes([], tmp_path / "app")
    persons(tmp_path, CONVERT)
    assert recipes.start(P.StartRecipe(planned["plan_id"]))["plan_id"] == planned["plan_id"] and jobs.every() == []
    czi(source, "more.czi")
    with pytest.raises(P.Refused, match="step 1.* would do something else now"):
        recipes.start(asked)
    (source / "more.czi").unlink()
    assert [job["job_id"] for job in recipes.start(asked)["started"]] == [step["job_id"] for step in planned["steps"]]
    # Said even when its own work has changed what it was planned on.
    czi(source, "more.czi")
    with pytest.raises(P.Refused, match="started before, as job conversion-"):
        recipes.start(asked)
    assert len(jobs.every()) == 2


def test_when_a_later_step_cannot_begin_the_earlier_ones_are_stopped(tmp_path, monkeypatch):
    persons(tmp_path, CONVERT, SUBSET)
    czi(tmp_path / "run8")
    planned, stopped, real = plan(tmp_path), [], steps._start_one

    def one(step):
        if step.step.method == "plan_subset":
            raise P.Refused("No.")
        return real(step)

    monkeypatch.setattr(steps, "_start_one", one)
    monkeypatch.setattr(jobs, "stop", stopped.append)
    with pytest.raises(P.Refused, match="Step 2 of 2 could not be started: No. The steps before it were asked to stop: conversion-"):
        recipes.start(P.StartRecipe(planned["plan_id"], approved=True))
    assert stopped == [planned["steps"][0]["job_id"]]


def test_loose_images_grouped_in_place_are_not_saved_as_a_step(tmp_path):
    """No job of an agent does it. A record that says so is not taken for one of the two changes in place a recipe can hold."""
    job = jobs.start("conversion", {}, title="Group", writes=tmp_path / "plate", if_it_stops=".", app_job={
        "kind": "import_loose", "spec": {"source": str(tmp_path / "plate"), "destination": "", "in_place": True}})["job_id"]
    with pytest.raises(P.Refused, match="never does that to loose images"):
        recipes.save("cut", job)
    assert recipes.listed()["recipes"] == []


@pytest.mark.parametrize("asked", [P.PlanSubset("/plate", in_place=True, after_jobs=["conversion-1"]),
                                   P.PlanConcatenate("/plate", "/more", in_place=True, after_jobs=["conversion-1"])])
def test_nothing_in_place_waits_for_a_job(asked):
    from datasets import agent_change

    with pytest.raises(P.Refused, match="in place cannot wait for a job"):
        agent_change.plan(asked)


def test_a_repair_is_no_step_of_a_recipe(tmp_path, monkeypatch):
    job = jobs.start("dataset-change", {}, title="Repair plate", writes=tmp_path / "plate", if_it_stops=".")["job_id"]
    with pytest.raises(P.Refused, match="is no step a recipe can hold"):
        recipes.save("r", job)


def test_a_chain_whose_first_job_was_forgotten_is_not_saved(tmp_path):
    first = jobs.start("dataset-change", {}, title="Join", writes=tmp_path / "joined", if_it_stops=".", makes={"folder": str(tmp_path / "joined")},
                       app_job={"kind": "concatenate", "spec": {"dataset1": "/a", "dataset2": "/b", "destination": str(tmp_path / "joined")}})
    later = jobs.start("dataset-change", {}, title="Join again", writes=tmp_path / "all", if_it_stops=".", after=[first["job_id"]],
                       makes={"folder": str(tmp_path / "all")},
                       app_job={"kind": "concatenate", "spec": {"dataset1": str(tmp_path / "joined"), "dataset2": "/c",
                                                                "destination": str(tmp_path / "all")}})
    shutil.rmtree(jobs.jobs_dir() / first["job_id"])
    with pytest.raises(P.Refused, match=f"Job {first['job_id']}, which {later['job_id']} followed, is not on record any more"):
        recipes.save("r", later["job_id"])


# ── a watch, when it is set up ──────────────────────────────────────────────

def watch(tmp_path, folder="inbox", **more):
    more = {"destination": str(tmp_path / "new"), **more}
    return watches.plan(P.PlanWatch(str(tmp_path / folder), **{k: v for k, v in more.items() if v is not None}))


@pytest.mark.parametrize("more, says", [
    ({"destination": None}, "Give a destination"), ({"recipe": "mine"}, "and not both"),
    ({"folder": "a_file"}, "is a file"), ({"destination": "inbox/new"}, "lie in one another"), ({"destination": "inbox"}, "lie in one another"),
    ({"folder": "deep/inbox", "destination": "deep"}, "lie in one another"), ({"destination": "full"}, "is not empty"),
    ({"quiet_minutes": 0.0}, "quiet_minutes must be between"), ({"give_up_hours": -1.0}, "give_up_hours must be between"),
    ({"recipe": "only", "destination": None}, "it has no step"), ({"recipe": "cuts", "destination": None}, "works in place"),
    ({"recipe": "over", "destination": None}, "is not empty"), ({"recipe": "nope", "destination": None}, "no recipe 'nope'")])
def test_a_watch_that_could_do_harm_is_not_set_up(tmp_path, more, says):
    (tmp_path / "a_file").touch()
    (tmp_path / "full").mkdir()
    (tmp_path / "full" / "x").touch()
    (tmp_path / "inbox_dataset").mkdir()
    (tmp_path / "inbox_dataset" / "x").touch()
    look = ("watch_folder", {"folder": "S", "quiet_minutes": 9})
    persons(tmp_path, look, name="only")
    persons(tmp_path, _with(SUBSET, source="S", in_place=True), name="cuts")
    persons(tmp_path, CONVERT, name="over")
    if more.get("destination"):
        more = more | {"destination": str(tmp_path / more["destination"])}
    with pytest.raises(P.Refused, match=says):
        watch(tmp_path, **more)


def test_what_the_person_must_say_is_asked_when_the_watch_is_set_up(tmp_path):
    planned = watch(tmp_path, analyse=P.RunSettings())
    assert planned["plan_id"] is None and [q["settings"] for q in planned["needs_an_answer"]] == [["plate"]]
    planned = watch(tmp_path, analyse=P.RunSettings(**SETTINGS))
    assert planned["needs_an_answer"] == [{"settings": ["segmentation_channel"], "options": [], "question": (
        "Which channel is the nuclear stain, in which the cells are found? There is no image yet to read it from.")}]
    (tmp_path / "remotes.toml").write_text('[remote.lab]\nssh_alias = "lab"\nworkdir = "/w"\n')
    asks = DAPI
    planned = watch(tmp_path, analyse=asks)
    assert [q["settings"] for q in planned["needs_an_answer"]] == [["run_on"]], "which computer is asked, as plan_run asks it"
    planned = watch(tmp_path, analyse=asks, run_on="lab")
    assert planned["plan_id"] and planned["steps"][1]["runs_on"]["name"] == "lab"


def test_what_a_saved_conversion_keeps_and_these_files_have_no_use_for_is_left_out(tmp_path):
    """The form keeps *Convert the whole folder* and *Max projection*; the recipe's source is a folder. Asked for itself it is refused."""
    from datasets import agent_conversion

    source, dest = czi(tmp_path / "run8"), str(tmp_path / "run8_dataset")
    persons(tmp_path, _with(CONVERT, params={"use_folder": True, "z_import": "max_projection", "well_subset": ["A01"]}))
    step, = plan(tmp_path)["steps"]
    assert {one["name"]: one["value"] for one in step["plan"]["settings_in_force"]} == {"format": "czi", "well_subset": ["A01"]}
    with pytest.raises(P.Refused, match="use_folder .* would change nothing here: the source is a folder"):
        agent_conversion.plan(P.PlanConversion(str(source), dest, P.ConversionSettings(use_folder=True)))


def test_a_watch_takes_the_forms_other_settings_and_tells_the_person_each(tmp_path):
    """No image is there yet, so a channel, a well or a stack that a setting names is taken at its word until there is."""
    other = {"analyze_background": "empty_well", "analyze_background_well": "H12", "analyze_channel_GFP_role": "smfish",
             "analyze_z_step_every": "2", "analyze_shape_metrics": ["area", "solidity"], "analyze_run_check": False}
    planned = watch(tmp_path, analyse=dataclasses.replace(DAPI, other=other))
    assert planned["plan_id"] and planned["steps"][1]["settings"][-6:] == [
        "background: empty_well", "background well: H12", "channel GFP role: smfish", "z step every: 2",
        "shape metrics: area, solidity", "run check: no"]
    for wrong, says in (({"analyze_mesh_ration": "5"}, "Unknown setting of the Analyze form"),
                        ({"analyze_mesh_ratio": "5", "analyze_background": "none"}, "does not show it while background is 'none'"),
                        ({"analyze_existing_output": "incremental"}, "begins where nothing is measured yet"),
                        ({"analyze_force_wells": "A01"}, "begins where nothing is measured yet"),
                        ({"analyze_scratch_dir": str(tmp_path / "s")}, "names a folder besides those the person is asked about")):
        with pytest.raises(P.Refused, match=says):
            watch(tmp_path, analyse=dataclasses.replace(DAPI, other=wrong))


def test_a_watch_the_recipe_begins_with_says_how_to_watch(tmp_path):
    persons(tmp_path, ("watch_folder", {"folder": "S", "quiet_minutes": 9, "give_up_hours": 2, "require_change": False}), CONVERT, SUBSET)
    with pytest.raises(P.Refused, match="begins by watching a folder. Set that up with plan_watch"):
        plan(tmp_path)
    planned = watch(tmp_path, recipe="mine", destination=None)
    assert [s["does"] for s in planned["steps"]] == ["Convert the files into a dataset", "Copy part of a dataset"]
    assert (planned["settled_after_quiet_minutes"], planned["gives_up_after_hours"], planned["waits_for_new_files"]) == (9, 2, False)
    assert watch(tmp_path, recipe="mine", destination=None, quiet_minutes=3)["settled_after_quiet_minutes"] == 3
    assert watch(tmp_path, recipe="mine", destination=None, require_change=True)["waits_for_new_files"] is True


def test_a_watch_starts_once_and_only_as_planned(tmp_path):
    planned = watch(tmp_path)
    asked = P.StartWatch(planned["plan_id"], approved=True)
    assert watches.start(P.StartWatch(planned["plan_id"]))["plan_id"] == planned["plan_id"] and jobs.every() == []
    (tmp_path / "new").mkdir()
    (tmp_path / "new" / "x").touch()
    with pytest.raises(P.Refused, match="is not empty"):
        watches.start(asked)
    (tmp_path / "new" / "x").unlink()
    begun = watches.start(asked)
    assert "switched off or restarted, the watch is over" in begun["must_stay_running"]
    (tmp_path / "new" / "x").touch()        # what its own work writes must not read as a changed plan
    with pytest.raises(P.Refused, match="started before"):
        watches.start(asked)
    assert len(jobs.every()) == 1


# ── a watch, when the folder has settled ────────────────────────────────────

class _Job:
    def __init__(self, stops=False):
        self.said, self._stops = [], stops

    def log(self, text):
        self.said.append(text)

    def progress(self, **_what):
        pass

    def stop_asked(self):
        return self._stops


def _settled(tmp_path, monkeypatch, meanwhile, **more):
    """What the watch does once the folder has settled, when *meanwhile* has happened since it was approved."""
    planned = watch(tmp_path, **more)
    watches.start(P.StartWatch(planned["plan_id"], approved=True))
    czi(tmp_path / "inbox")
    meanwhile(tmp_path)
    monkeypatch.setattr(watches, "_until_settled", lambda *_a: "Settled.")
    return watches.run({"plan_id": planned["plan_id"]}, _Job())


def _fill(tmp_path):
    (tmp_path / "new").mkdir()
    (tmp_path / "new" / "notes.txt").touch()


def _link_a_file(tmp_path):
    (tmp_path / "secret").mkdir()
    (tmp_path / "inbox" / "run.czi").rename(tmp_path / "secret" / "run.czi")
    (tmp_path / "inbox" / "run.czi").symlink_to(tmp_path / "secret" / "run.czi")


def _link_the_folder(tmp_path):
    (tmp_path / "inbox").rename(tmp_path / "secret")
    (tmp_path / "inbox").symlink_to(tmp_path / "secret")


def _link_the_destination(tmp_path):
    (tmp_path / "elsewhere").mkdir()
    (tmp_path / "new").symlink_to(tmp_path / "elsewhere")


def _unnamed_wells(tmp_path):
    from tests._czi_fixture import plate_tiles, write_czi

    write_czi(tmp_path / "inbox" / "run.czi", plate_tiles(wells=2, channels=1))


@pytest.mark.parametrize("meanwhile, more, says", [
    (_fill, {}, "is not empty"), (_link_a_file, {}, "really lies somewhere else"), (_link_the_folder, {}, "somewhere else|not what was planned"),
    (_link_the_destination, {}, "not what was planned.*writes"), (_unnamed_wells, {}, "needs an answer from the person"),
    (lambda p: (p / "inbox" / "run.czi").unlink(), {}, "Step 1 of 1|no "),
    (lambda _p: None, {"analyse": dataclasses.replace(DAPI, wells=["H12"])}, "H12"),
    (lambda _p: None, {"analyse": dataclasses.replace(DAPI, segmentation_channel="CY5")}, "CY5")])
def test_what_was_not_approved_is_not_done_and_says_why(tmp_path, monkeypatch, meanwhile, more, says):
    with pytest.raises(Failed, match=rf"^Settled. Nothing was done with it, .*({says})"):
        _settled(tmp_path, monkeypatch, meanwhile, **more)
    assert [jobs.asked(j)["kind"] for j in jobs.every()] == ["watch"]


def _planned(tmp_path, method, **answer):
    new = str(tmp_path / "new")
    whole = {"source": {"path": str(tmp_path / "inbox")}, "destination": {"path": new, "holds": {"count": 0}}, "would_write": {},
             "dataset": {"input": new + "/in", "output_is_really": new + "/out"}, "would_do": {}, "run_on": "here",
             "folders": {"reads": [new], "writes": [new]}, "needs_an_answer": []}
    return steps.Planned("j", app_jobs.Step(method, None), {**whole, **answer})


@pytest.mark.parametrize("method, answer, says", [
    ("plan_conversion", {"source": {"path": "/private"}}, "step 1 would use /private, which the person did not approve"),
    ("plan_conversion", {"destination": {"path": "/other", "holds": {"count": 0}}}, "step 1 would use /other, /other/in, /other/out,"),
    ("plan_run", {"dataset": {"input": "/x/in", "output_is_really": "/y/out"}}, "step 1 would use /x/in, /y/out,"),
    ("plan_subset", {"folders": {"reads": ["/x"], "writes": []}}, "step 1 would use /x,"),
    ("plan_run", {"would_do": {"replaces_wells": ["A01"]}}, "would write where something is already"),
    ("plan_run", {"would_do": {"keeps_wells": ["A01"]}}, "would write where something is already"),
    ("plan_subset", {"would_write": {"clears_leftovers": {"count": 1}}}, "would write where something is already"),
    ("plan_conversion", {"destination": {"path": "NEW", "holds": {"count": 3}}}, "would write where something is already"),
    ("plan_run", {"run_on": "elsewhere"}, "step 1 would run on elsewhere, and the person approved here")])
def test_the_last_look_before_a_watch_starts_anything(tmp_path, method, answer, says):
    """The planners refuse most of this first. What they would let pass is still held to what was approved."""
    (tmp_path / "inbox").mkdir()
    new = str(tmp_path / "new")
    if answer.get("destination", {}).get("path") == "NEW":
        answer = {"destination": {**answer["destination"], "path": new}}
    record = {"folder": str(tmp_path / "inbox"), "doing": [{"job_id": "j", "runs_on": "here"}],
              "reads": [str(tmp_path / "inbox")], "writes": [new, new + "/in", new + "/out"]}
    watches._refuse_what_was_not_approved(record, [_planned(tmp_path, method)])
    with pytest.raises(P.Refused, match=says):
        watches._refuse_what_was_not_approved(record, [_planned(tmp_path, method, **answer)])


def test_a_watched_folder_that_became_a_link_is_left_alone(tmp_path):
    (tmp_path / "secret").mkdir()
    (tmp_path / "inbox").symlink_to(tmp_path / "secret")
    with pytest.raises(P.Refused, match="really lies somewhere else: .*secret"):
        watches._refuse_what_was_not_approved({"folder": str(tmp_path / "inbox")}, [])


def test_a_run_that_would_go_elsewhere_than_approved_is_not_started(tmp_path, monkeypatch):
    remotes = tmp_path / "remotes.toml"
    remotes.write_text('[remote.lab]\nssh_alias = "lab"\nworkdir = "/w"\n')
    with pytest.raises(Failed, match="not what was planned"):
        _settled(tmp_path, monkeypatch, lambda _p: remotes.write_text('[remote.lab]\nssh_alias = "other"\nworkdir = "/w"\n'),
                 analyse=DAPI, run_on="lab")


def test_what_was_approved_is_started(tmp_path, monkeypatch):
    got = _settled(tmp_path, monkeypatch, lambda _p: None, analyse=DAPI)
    assert [jobs.asked(s["job_id"])["kind"] for s in got["started"]] == ["conversion", "run"]
    run = jobs.asked(got["started"][1]["job_id"])
    assert run["after"] == [got["started"][0]["job_id"]] and run["writes"] == str(tmp_path / "new" / "out")
    assert any("No pixel size" in text for text in got["warnings"])


def _record(tmp_path, **more):
    return {"folder": str(tmp_path / "inbox"), "quiet_minutes": 0.005, "require_change": True, "give_up_hours": 0.0, **more}


def test_a_watch_waits_for_quiet_and_can_be_stopped_or_give_up(tmp_path):
    with pytest.raises(Stopped, match="nothing was started"):
        watches._until_settled(_record(tmp_path), _Job(stops=True), time.time())
    with pytest.raises(Failed, match="gave up after .* hours .* nothing was started"):
        watches._until_settled(_record(tmp_path, give_up_hours=0.0001), _Job(), time.time())
    # Files that were there before it began are not what is waited for, unless that was said.
    (tmp_path / "inbox").mkdir()
    (tmp_path / "inbox" / "old.czi").touch()
    with pytest.raises(Failed, match="gave up"):
        watches._until_settled(_record(tmp_path, give_up_hours=0.0003), _Job(), time.time() + 60)
    job = _Job()
    assert "Settled" in watches._until_settled(_record(tmp_path, require_change=False), job, time.time() + 60) and job.said


# ── a promise that leaves the timepoints' names open ────────────────────────

def test_names_that_were_not_promised_are_not_held_to(tmp_path):
    from agent import links

    how = dict(wells={"A01": 1}, channels=["DAPI"], timepoints=["0h", "2h"], z_planes=1, pixel_size_um=None, schema="well:timepoint",
               separator="_", recorded=True)
    named, open_ = links.makes(tmp_path, **how), links.makes(tmp_path, **how, names_timepoints=False)
    assert links.held_to(named, ["2h", "0h"]) == ["0h", "2h"] and links.warning(named) == []
    assert links.held_to(open_, ["0h", "2.1h"]) == links.held_to(open_, ["0h", "2h"]) != links.held_to(open_, ["0h"])
    assert "may be called otherwise than here (0h, 2h" in links.warning(open_)[0]
    since = links.makes(tmp_path, **how, names_timepoints=links.NAMED_SINCE)
    assert links.held_to(since, ["0h", "2h"]) == links.held_to(open_, ["0h", "2h"]) and links.warning(since) == []
    assert [links.named_as_the_least_known(p) for p in ([], [named], [named, since], [since, open_])] == [
        True, True, links.NAMED_SINCE, False]


def test_two_steps_of_a_watch_do_not_write_one_folder_and_results_are_not_written_over(tmp_path):
    new, results = tmp_path / "new", tmp_path / "old" / "out"
    with pytest.raises(P.Refused, match="Two steps would write"):
        watches._refuse_a_taken_place([new, new], [], [])
    results.mkdir(parents=True)
    watches._refuse_a_taken_place([], [results], [])
    (results / "x").touch()
    with pytest.raises(P.Refused, match="old/out is not empty"):
        watches._refuse_a_taken_place([], [results], [])


def test_a_step_that_was_only_planned_is_no_job_to_follow_afterwards(tmp_path):
    from agent import links

    persons(tmp_path, CONVERT, SUBSET)
    czi(tmp_path / "run8")
    planned = plan(tmp_path)
    with pytest.raises(P.Refused, match="There is no job"):
        links.follow(planned["steps"][0]["job_id"])
