"""A recipe with a step in place: it stops before that step until the person approves it (``agent/recipe_runs.py``).

The images are the person's only copy, so each test compares every image's bytes, which name the dataset, well, channel, field
and timepoint they were written for, after whatever was or was not agreed to. The jobs are real processes."""

from __future__ import annotations

import io
import json
import re
import shutil
import threading
import zipfile

import numpy as np
import pytest
import tifffile

from agent import app_jobs, jobs, links, recipe_runs, recipes, turns, watches
from agent import protocol as P
from agent.persons_files import APP_FOLDER_ENV
from allwell_agent import STATE_SUBDIR
from datasets import agent_change as A
from services import job_recipes as store
from services.job_queue import ChainLink, JobSpec
from tests._standin_remote import _blobs_tif
from tests.test_agent_chains import SETTINGS, _all_ended, _hashes, _measured, czi, worker  # noqa: F401 (a fixture)
from tests.test_agent_change import _analysed, _bytes, _members, _raw, own_state  # noqa: F401 (an autouse fixture)
from tests.test_agent_in_place import ONE, _ended, _images, _kept
from tests.test_agent_recipes import ANALYSE, CONVERT, persons

COPY = ("subset", {"source": "S", "destination": "S_copy", "wells": ["A01", "B02"]})
CUT = ("subset", {"source": "S_copy", "destination": "", "timepoint_labels": ["0h", "24h"], "channels": ["GFP"], "in_place": True})
LAST = ("subset", {"source": "S_copy", "destination": "S_last", "wells": ["A01"]})


@pytest.fixture(autouse=True)
def app_folder(tmp_path, monkeypatch, own_state):  # noqa: F811
    """The folders as the worker has them, so that what one process keeps the other finds."""
    (tmp_path / "state" / STATE_SUBDIR).mkdir(parents=True)
    (tmp_path / "app").symlink_to(tmp_path / "state")
    monkeypatch.setenv("ALLWELL_STATE_DIR", str(tmp_path / "state" / STATE_SUBDIR))
    monkeypatch.setenv(APP_FOLDER_ENV, str(tmp_path / "app"))
    monkeypatch.setenv("ALLWELL_REMOTES", str(tmp_path / "remotes.toml"))


def _planned(tmp_path, *chain, **how) -> dict:
    persons(tmp_path, *(chain or (COPY, CUT, LAST)), **how)
    if not (tmp_path / "run8").exists():
        _raw(tmp_path / "run8", **ONE)
    return recipes.plan(P.PlanRecipe("mine", str(tmp_path / "run8")))


def _started(tmp_path, *chain, **how) -> str:
    """The run of an approved recipe that has come to its step in place."""
    begun = recipes.start(P.StartRecipe(_planned(tmp_path, *chain, **how)["plan_id"], approved=True))
    for job in begun["started"]:
        assert _ended(job["job_id"])["state"] == "done"
    return begun["run_id"]


def _asked(run_id) -> dict:
    return recipe_runs.go_on(P.ContinueRecipe(run_id))


def _yes(run_id, plan_id=None) -> dict:
    return recipe_runs.go_on(P.ContinueRecipe(run_id, plan_id or _asked(run_id)["plan_id"], approved=True))


def _all_done(run_id) -> dict:
    for step in recipe_runs.status(run_id)["steps"]:
        if step["job_id"]:
            _ended(step["job_id"])
    return recipe_runs.status(run_id)


def _refused(run_id, says, **how) -> P.Refused:
    """Neither the question nor an approval gets anywhere, and nothing is begun."""
    before = jobs.every()
    for request in (P.ContinueRecipe(run_id), P.ContinueRecipe(run_id, how.get("plan_id", "x"), approved=True)):
        with pytest.raises(P.Refused, match=says) as said:
            recipe_runs.go_on(request)
    assert jobs.every() == before
    return said.value


# ── from beginning to end ───────────────────────────────────────────────────

def test_raw_files_are_converted_cut_in_place_and_measured_by_the_real_worker(worker, tmp_path):  # noqa: F811
    persons(tmp_path, CONVERT, ("subset", {"source": "S_dataset", "destination": "", "wells": ["B02"], "in_place": True}), ANALYSE)
    source, dataset = czi(tmp_path / "run8"), tmp_path / "run8_dataset"
    raw = _hashes(source)
    planned = worker("plan_recipe", name="mine", source=str(source))
    assert planned["stops_before"] == [2] and planned["steps"][1]["plan"]["not_asked_yet"] and not dataset.exists()
    assert planned["steps"][2]["plan"]["found"]["wells"] == ["B02"], "the last step is planned on what the cut leaves"
    begun = worker("start_recipe", plan_id=planned["plan_id"], approved=True)
    run_id = begun["run_id"]
    assert [j["job_id"] for j in begun["started"]] == [planned["steps"][0]["job_id"]]
    assert "has not ended" in worker.refused("continue_recipe", run_id=run_id, plan_id="x", approved=True)["message"] or (
        worker("job_status", job_id=begun["started"][0]["job_id"])["state"] == "done")
    _all_ended(worker, [begun["started"][0]["job_id"]])

    status = worker("job_status", job_id=run_id)
    assert status["state"] == "needs_approval" and "Step 2 of 3 waits for the person's approval" in status["progress"]["stage"]
    assert "Step 2 of 3 waits" in worker("job_status", job_id=begun["started"][0]["job_id"])["recipe"]["says"]
    assert [j["job_id"] for j in worker("list_jobs")["jobs"]] == [run_id] == [worker("job_status")["jobs"][0]["job_id"]]
    whole = _images(dataset)
    assert {name.split("_")[2] for name in whole} == {"A01", "B02"} and len(whole) == 8

    asked = worker("continue_recipe", run_id=run_id)
    assert asked["plan"]["deletes_images"] == 4 and asked["plan"]["deletes"][0] == {"what": "whole wells", "count": 1, "names": ["A01"]}
    assert _images(dataset) == whole and len(worker("job_status")["jobs"]) == 2, "asked, and nothing done"
    done = worker("continue_recipe", run_id=run_id, plan_id=asked["plan_id"], approved=True)
    assert done["not_started"] is None
    assert "may be called otherwise" not in json.dumps(done["started"]), "the timepoints have their names by now"
    ended = _all_ended(worker, [j["job_id"] for j in done["started"]])
    assert [e["state"] for e in ended] == ["done", "done"], [e["error"] for e in ended]

    kept = _images(dataset)
    assert kept == {name: data for name, data in whole.items() if "_B02_" in name} and len(kept) == 4
    assert _hashes(source) == raw
    # Each image that stayed holds the pixels of the one plane of the file that it is named for.
    names = [name.removesuffix(".tif").split("_") for name in kept]
    times = sorted({part for name in names for part in name if part.endswith("h") or re.fullmatch(r"t\d+", part)}, key=lambda t: float(t.strip("th")))
    assert len(times) == 2, names
    for parts, data in zip(names, kept.values(), strict=True):
        t, = (n for n, time in enumerate(times) if time in parts)
        c, = (n for n, channel in enumerate(("DAPI", "GFP")) if channel in parts)
        assert np.array_equal(tifffile.imread(io.BytesIO(data)), tifffile.imread(io.BytesIO(_blobs_tif(8 + t * 2 + c)))), parts
    assert len(_measured(dataset, "B02")) == 6 and not list((dataset / "out").glob("*A01*"))
    assert worker("job_status", job_id=run_id)["state"] == "done"
    assert "nothing to go on with" in worker.refused("continue_recipe", run_id=run_id)["message"]


def test_timepoints_that_were_only_counted_on_the_first_form_hold_nothing_back(tmp_path):
    """A conversion names them once it has read the images. The recipe's plan says how many there are, and the later copies
    are held to that, also behind a second edit. The person is not told any more that the names are open."""
    names = [("subset", {"source": "S_dataset", "destination": "", "wells": ["B02"], "in_place": True}),
             ("subset", {"source": "S_dataset", "destination": "", "channels": ["GFP"], "in_place": True}),
             ("subset", {"source": "S_dataset", "destination": "S_one", "wells": ["B02"]}),
             ("subset", {"source": "S_one", "destination": "S_two", "wells": ["B02"]})]
    czi(tmp_path / "run8")
    run_id = _started(tmp_path, CONVERT, *names)
    dataset = tmp_path / "run8_dataset"
    whole = _images(dataset)
    _yes(run_id)
    assert _all_done(run_id)["state"] == "needs_approval"
    begun = _yes(run_id)
    assert begun["not_started"] is None and "may be called otherwise" not in json.dumps(begun)
    assert _all_done(run_id)["state"] == "done"
    with pytest.raises(P.Refused, match="started before, as recipe-"):      # and not that its folders are taken
        recipes.start(P.StartRecipe(recipe_runs._find(run_id)["run_id"].removeprefix("recipe-"), approved=True))
    kept = {name: data for name, data in whole.items() if "_B02_" in name and "GFP" in name}
    assert len(kept) == 2 and kept == _images(dataset) == _images(tmp_path / "run8_one") == _images(tmp_path / "run8_two")


def test_the_steps_after_it_work_on_what_it_left(tmp_path):
    """The last step's stored link names the job that made the dataset. It still waits for the cut."""
    persons(tmp_path, COPY, CUT, LAST)
    recipe = store.load_recipes(tmp_path / "app")[0]
    recipe.steps[2].links[0].step = 0
    store.save_recipes([recipe], tmp_path / "app")
    source = _raw(tmp_path / "run8", **ONE)
    before = _bytes(source)
    planned = recipes.plan(P.PlanRecipe("mine", str(source)))
    ids = [step["job_id"] for step in planned["steps"]]
    assert planned["steps"][2]["after_jobs"] == [ids[1]]
    assert planned["steps"][2]["plan"]["would_write"]["timepoints"]["names"] == ["0h", "24h"]
    run_id = recipes.start(P.StartRecipe(planned["plan_id"], approved=True))["run_id"]
    _ended(ids[0])
    images = _images(tmp_path / "run8_copy")
    assert images == {n: d for n, d in _images(source).items() if "_C03_" not in n}
    done = _yes(run_id)
    assert [j["job_id"] for j in done["started"]] == ids[1:]
    assert _all_done(run_id)["state"] == "done"
    kept = _kept(_images(source))
    assert _images(tmp_path / "run8_copy") == kept and len(kept) == 8
    assert _images(tmp_path / "run8_last") == {n: d for n, d in kept.items() if "_A01_" in n}
    assert _bytes(source) == before
    assert jobs.asked(ids[1])["after"] == [ids[0]] and jobs.asked(ids[2])["after"] == [ids[1]]


def test_an_addition_in_place_stops_too_and_each_stop_asks_for_itself(tmp_path):
    other = _raw(tmp_path / "later", wells=("A01", "B02"), timepoints=("0h", "3h"), pixel=0.5)
    add = ("concatenate", {"dataset1": "S_copy", "dataset2": str(other), "destination": "", "gap": "6h", "in_place": True})
    # Both channels stay: of one alone the names no longer say which part is the channel, and Concatenate asks for a schema.
    cut = ("subset", {k: v for k, v in CUT[1].items() if k != "channels"})
    planned = _planned(tmp_path, COPY, cut, add, LAST)
    assert planned["stops_before"] == [2, 3]
    told = planned["steps"][2]["plan"]["told"]
    assert any("0h -> 30h, 3h -> 33h" in text for text in told) and "aw_planned" not in json.dumps(planned)
    run_id = recipes.start(P.StartRecipe(planned["plan_id"], approved=True))["run_id"]
    _ended(planned["steps"][0]["job_id"])
    asked = _asked(run_id)
    assert (asked["step"], asked["then"], asked["stops_again_before"]) == (2, [], 3)
    assert len(_yes(run_id)["started"]) == 1
    assert _all_done(run_id)["state"] == "needs_approval"
    kept = _images(tmp_path / "run8_copy")
    assert kept == {n: d for n, d in _images(tmp_path / "run8").items() if "_6h" not in n and "_C03_" not in n}, "the cut alone"
    asked = _asked(run_id)
    assert (asked["step"], asked["then"], asked["stops_again_before"]) == (3, [{"step": 4, "does": "Subset"}], None)
    assert asked["plan"]["adds_images"] == 16
    _yes(run_id)
    assert _all_done(run_id)["state"] == "done"
    added = {n.replace("_0h", "_30h").replace("_3h", "_33h"): d for n, d in _images(other).items()}
    assert _images(tmp_path / "run8_copy") == {**kept, **added}
    assert _images(tmp_path / "run8_last") == {n: d for n, d in {**kept, **added}.items() if "_A01_" in n}


def test_a_recipe_can_begin_with_a_step_in_place(tmp_path):
    cut, last = (kind_spec(step, source="S") for step in (CUT, LAST))
    source = _raw(tmp_path / "run8", **ONE)
    before = _bytes(source)
    planned = _planned(tmp_path, cut, last)
    begun = recipes.start(P.StartRecipe(planned["plan_id"], approved=True))
    assert begun["started"] == [] and begun["recipe"]["state"] == "needs_approval" and _bytes(source) == before
    assert "Nothing was done before it" in begun["recipe"]["progress"]["stage"]
    with pytest.raises(P.Refused, match="started before, as recipe-"):
        recipes.start(P.StartRecipe(planned["plan_id"], approved=True))
    images = _images(source)
    _yes(begun["run_id"])
    assert _all_done(begun["run_id"])["state"] == "done" and _images(source) == {
        n: d for n, d in images.items() if n.startswith("E_GFP_") and "_6h" not in n}


def kind_spec(step, **changes):
    kind, spec = step
    return kind, {**spec, **changes}


# ── no, no answer, too early, twice ─────────────────────────────────────────

def test_without_a_yes_nothing_changes_and_nothing_follows(tmp_path):
    run_id = _started(tmp_path)
    copy = _bytes(tmp_path / "run8_copy")
    asked = _asked(run_id)
    for _again in range(2):         # a no and no answer both end here: only the question was asked
        assert _asked(run_id)["plan_id"] == asked["plan_id"]
    with pytest.raises(P.Refused, match="has to name the plan that the person was shown"):
        recipe_runs.go_on(P.ContinueRecipe(run_id, approved=True))
    assert _bytes(tmp_path / "run8_copy") == copy and not (tmp_path / "run8_last").exists()
    assert len(jobs.every()) == 1 and recipe_runs.status(run_id)["state"] == "needs_approval"
    assert _all_done(_yes(run_id)["run_id"])["state"] == "done", "asked again by a new call, it can still go on"


def test_it_does_not_go_on_before_the_steps_ahead_have_ended(tmp_path, monkeypatch):
    planned = _planned(tmp_path)
    with monkeypatch.context() as m:
        m.setattr(jobs, "_launch", lambda _folder: type("Silent", (), {"poll": staticmethod(lambda: 0)})())
        run_id = recipes.start(P.StartRecipe(planned["plan_id"], approved=True))["run_id"]
    assert recipe_runs.status(run_id)["state"] == "running" and turns.listed()["jobs"][0]["state"] == "starting"
    refused = _refused(run_id, "step 1 of this recipe, job dataset-change-.*, has not ended")
    assert refused.available == [planned["steps"][0]["job_id"]]


def test_a_yes_counts_once(tmp_path):
    run_id = _started(tmp_path)
    plan_id = _asked(run_id)["plan_id"]
    said: list = []

    def answer():
        try:
            said.append(recipe_runs.go_on(P.ContinueRecipe(run_id, plan_id, approved=True)))
        except P.Refused as exc:
            said.append(exc)

    both = [threading.Thread(target=answer) for _n in range(2)]
    for one in both:
        one.start()
    for one in both:
        one.join(60)
    refused, = (s for s in said if isinstance(s, P.Refused))
    assert "Nothing was started" in str(refused) and len(said) == 2 and len(jobs.every()) == 3
    assert _all_done(run_id)["state"] == "done"
    _refused(run_id, "every step of this recipe is done", plan_id=plan_id)
    assert _images(tmp_path / "run8_copy") == _kept(_images(tmp_path / "run8"))


def test_the_other_waits_until_the_first_call_has_started_its_steps(tmp_path):
    run_id = _started(tmp_path)
    said = []
    late = threading.Thread(target=lambda: said.append(_asked(run_id)))
    with recipe_runs._alone(run_id):
        late.start()
        late.join(1.5)
        assert late.is_alive() and said == []
    late.join(30)
    assert said[0]["step"] == 2


# ── what has changed ────────────────────────────────────────────────────────

def test_an_image_that_came_after_the_form_was_shown_is_not_covered_by_the_answer(tmp_path):
    run_id = _started(tmp_path)
    plan_id = _asked(run_id)["plan_id"]
    archive = tmp_path / "run8_copy" / "in" / "A01.zip"
    with zipfile.ZipFile(archive, "a") as held:
        held.writestr("E_GFP_A01_f0_0h_note.txt", "new")
    before = _bytes(tmp_path / "run8_copy")
    with pytest.raises(P.Refused, match="step 2 would not do what the person was shown: A01.zip was changed. Call continue_recipe again"):
        _yes(run_id, plan_id)
    assert _bytes(tmp_path / "run8_copy") == before and len(jobs.every()) == 1
    assert recipe_runs.status(run_id)["state"] == "needs_approval" and _asked(run_id)["plan_id"] != plan_id


def test_the_answer_to_another_plan_starts_neither(tmp_path):
    run_id = _started(tmp_path)
    other = _raw(tmp_path / "other", **ONE)
    before = _bytes(other), _bytes(tmp_path / "run8_copy")
    plan = A.plan(P.PlanSubset(str(other), in_place=True, wells=["A01"]))
    with pytest.raises(P.Refused, match="that was another plan"):
        _yes(run_id, plan["plan_id"])
    assert (_bytes(other), _bytes(tmp_path / "run8_copy")) == before and len(jobs.every()) == 1


def test_a_step_in_place_that_cannot_be_done_any_more_is_refused(tmp_path):
    run_id = _started(tmp_path)
    copy = tmp_path / "run8_copy"
    (copy / "in").rename(tmp_path / "aside")
    _refused(run_id, "Step 2 of 3 cannot be done as things are, and nothing was started")
    (tmp_path / "aside").rename(copy / "in")
    shutil.copy(copy / "in" / "A01.zip", tmp_path / "A01.zip")
    (copy / "in" / "A01.zip").unlink()
    (copy / "in" / "A01.zip").symlink_to(tmp_path / "A01.zip")
    _refused(run_id, "only a link to a file that is elsewhere")
    assert _members(tmp_path / "A01.zip")


def test_an_open_window_refuses_the_question_as_for_any_edit_in_place(tmp_path, monkeypatch):
    run_id = _started(tmp_path)
    monkeypatch.setattr("datasets.core.agent_in_place.windows_with", lambda *_a: ["a window"])
    _refused(run_id, "has .*run8_copy open, so nothing was changed")
    assert recipe_runs.status(run_id)["state"] == "needs_approval"


def test_another_job_at_work_refuses_the_question(tmp_path, monkeypatch):
    run_id = _started(tmp_path)
    monkeypatch.setattr(turns, "would_wait_for", lambda *_a: "run-9 (Analyse)")
    _refused(run_id, "Job run-9 .Analyse. has not ended")


def test_a_later_step_that_would_differ_holds_the_edit_back(tmp_path):
    """Its folder is taken meanwhile. The edit cannot be undone, so it is not begun for a recipe that cannot go on."""
    run_id = _started(tmp_path)
    before = _bytes(tmp_path / "run8_copy")
    (tmp_path / "run8_last").mkdir()
    (tmp_path / "run8_last" / "mine.txt").touch()
    _refused(run_id, "step 3 of 3, which is to follow, would not be what the person approved: .*is not empty.*give the recipe up")
    assert _bytes(tmp_path / "run8_copy") == before and len(jobs.every()) == 1


def test_a_follower_whose_fields_would_be_others_is_refused(tmp_path):
    """Another well was put into the dataset. The cut can be made, and asked about; the copy after it would be of three wells
    where the person approved two."""
    plain = {**ONE, "pixel": None}          # without an acquisition record, which would refuse the well by itself
    _raw(tmp_path / "run8", **plain)
    run_id = _started(tmp_path, COPY, CUT, kind_spec(LAST, wells=None))
    before = _bytes(tmp_path / "run8_copy")
    another = tmp_path / "run8_copy" / "in" / "D04.zip"
    another.write_bytes(next((_raw(tmp_path / "other", **{**plain, "wells": ("D04",)}) / "in").glob("*.zip")).read_bytes())
    said = _refused(run_id, "step 3 of 3, which is to follow, would not be what the person approved: What would be done is not what")
    assert "D04" in str(said)
    another.unlink()
    assert _bytes(tmp_path / "run8_copy") == before
    _yes(run_id)
    assert _all_done(run_id)["state"] == "done"


def test_an_edit_that_now_needs_an_answer_is_not_asked_about(tmp_path, monkeypatch):
    run_id = _started(tmp_path)
    open_ = {"plan_id": None, "needs_an_answer": [{"settings": ["filename_schema"], "question": "Which part is the well?"}]}
    monkeypatch.setattr(A, "plan_the_edit", lambda *_a: (open_, None))
    _refused(run_id, "needs an answer now that a recipe cannot be given: Which part is the well")


def test_a_run_of_which_a_step_was_begun_stays_on_record(tmp_path, monkeypatch):
    """The second of two steps ahead of the edit could not be started. The first has run, so the same plan cannot begin anew."""
    from agent import steps

    planned = _planned(tmp_path, COPY, kind_spec(COPY, destination="S_more"), CUT)
    real, asked = steps._start_one, P.StartRecipe(planned["plan_id"], approved=True)

    def one(step, **how):
        if step.job_id == planned["steps"][1]["job_id"]:
            raise P.Refused("No.")
        return real(step, **how)

    monkeypatch.setattr(steps, "_start_one", one)
    with pytest.raises(P.Refused, match="Step 2 of 2 could not be started: No"):
        recipes.start(asked)
    monkeypatch.setattr(steps, "_start_one", real)
    _ended(planned["steps"][0]["job_id"])
    assert recipe_runs.status(recipe_runs.run_id_of(planned["plan_id"]))["state"] in ("stopped", "failed")
    with pytest.raises(P.Refused, match="started before, as recipe-"):
        recipes.start(asked)


# ── when a step does not end whole ──────────────────────────────────────────

def test_after_a_step_that_failed_the_recipe_is_over(tmp_path, monkeypatch):
    planned = _planned(tmp_path)
    with monkeypatch.context() as m:
        m.setattr(jobs, "_launch", lambda _folder: type("Silent", (), {"poll": staticmethod(lambda: 0)})())
        run_id = recipes.start(P.StartRecipe(planned["plan_id"], approved=True))["run_id"]
    first = jobs.jobs_dir() / planned["steps"][0]["job_id"]
    for result, says in (({"state": "failed", "error": "The disk is full."}, "did not finish.*The disk is full"),
                         ({"state": "stopped", "error": "Stopped."}, "it is \"stopped\""),
                         ({"state": "done", "result": {"shortfall": "B02 is missing"}}, "ended short of what it was asked for")):
        (first / "result.json").write_text(json.dumps({"ended_at": "x", **result}))
        _refused(run_id, f"Nothing was started: The recipe ended at step 1.*{says}")
        assert recipe_runs.status(run_id)["state"] == "failed" and turns.listed()["jobs"] == []


def test_an_edit_that_failed_ends_the_recipe_and_is_not_begun_again(tmp_path, monkeypatch):
    run_id = _started(tmp_path)
    monkeypatch.setattr(jobs, "job_command", lambda _folder: ["false"])
    done = recipe_runs.go_on(P.ContinueRecipe(run_id, _asked(run_id)["plan_id"], approved=True))
    monkeypatch.setattr(jobs, "START_LIMIT_S", 0.0)
    assert len(done["started"]) >= 1 and _all_done(run_id)["state"] == "failed"
    _refused(run_id, "The recipe ended at step 2.*did not finish")
    assert not (tmp_path / "run8_last").exists()


def test_the_edit_goes_on_when_what_follows_it_could_not_be_started(tmp_path, monkeypatch):
    run_id = _started(tmp_path, COPY, CUT, LAST, kind_spec(LAST, destination="S_more"))
    from agent import steps

    real, stopped, ids = steps._start_one, [], recipe_runs._find(run_id)["recipe"]["jobs"]

    def one(planned, **how):
        if planned.job_id == ids[3]:
            raise P.Refused("No.")
        return real(planned, **how)

    monkeypatch.setattr(steps, "_start_one", one)
    monkeypatch.setattr(jobs, "stop", lambda job_id: stopped.append(job_id))
    done = _yes(run_id)
    assert "Step 2 is started and goes on. Step 4 of 4 could not be started: No." in done["not_started"]
    assert stopped == [ids[2]], "the edit itself is never stopped for it"
    # Nor does it say that nothing was started when the first of those that follow is refused.
    with pytest.raises(P.Refused) as said, monkeypatch.context() as m:
        m.setattr(steps, "_start_one", lambda *_a, **_k: (_ for _ in ()).throw(P.Refused("No.")))
        steps.start([steps.Planned("x", None, {})], after=2, of=4)
    assert str(said.value) == "Step 3 of 4 could not be started: No."
    assert _ended(ids[1])["state"] == "done" and _images(tmp_path / "run8_copy") == _kept(_images(tmp_path / "run8"))
    monkeypatch.setattr(jobs, "stop", None)
    _ended(ids[2])
    assert "ended before step 4" in recipe_runs.status(run_id)["error"]
    _refused(run_id, "The recipe ended before step 4")


def test_a_start_that_was_cut_short_is_said_and_never_repeated(tmp_path, monkeypatch):
    """All-Well ended after the first of two steps was begun. While they are being started, that is not taken for it."""
    more = kind_spec(COPY, destination="S_other")
    run_id = _started(tmp_path, COPY, kind_spec(more), CUT)
    lost = recipe_runs._find(run_id)["recipe"]["jobs"][1]
    shutil.rmtree(jobs.jobs_dir() / lost)
    with recipe_runs._alone(run_id):
        assert recipe_runs.status(run_id)["state"] == "running"
    assert recipe_runs.status(run_id)["state"] == "failed"
    _refused(run_id, "The recipe ended before step 2, which could not be started")


def test_a_recipe_whose_first_step_is_refused_can_be_started_again(tmp_path, monkeypatch):
    from agent import steps

    planned = _planned(tmp_path)
    asked = P.StartRecipe(planned["plan_id"], approved=True)
    with monkeypatch.context() as m:
        m.setattr(steps, "_start_one", lambda *_a, **_k: (_ for _ in ()).throw(P.Refused("No.")))
        with pytest.raises(P.Refused, match="Step 1 of 1 could not be started|Step 1 of 3 could not be started"):
            recipes.start(asked)
    assert recipe_runs.waiting() == [] and not recipe_runs.is_run(recipe_runs.run_id_of(planned["plan_id"]))
    assert recipes.start(asked)["started"]


# ── a restart, and giving up ────────────────────────────────────────────────

def test_a_run_waits_through_a_restart_and_any_number_of_other_jobs(worker, tmp_path, monkeypatch):  # noqa: F811
    """What one worker started, another that knows nothing but the files goes on with."""
    run_id = _started(tmp_path)
    monkeypatch.setattr(jobs, "KEEP", 0)
    quick = jobs.start("dataset-change", {"plan_id": "none"}, title="Another", writes=tmp_path / "x", if_it_stops=".")["job_id"]
    _ended(quick)
    jobs._forget_old()
    assert quick not in jobs.every() and len(jobs.every()) == 1, "only what a recipe still needs is kept"
    assert worker("job_status", job_id=run_id)["state"] == "needs_approval"
    asked = worker("continue_recipe", run_id=run_id)
    done = worker("continue_recipe", run_id=run_id, plan_id=asked["plan_id"], approved=True)
    _all_ended(worker, [j["job_id"] for j in done["started"]])
    assert worker("job_status", job_id=run_id)["state"] == "done"
    assert _images(tmp_path / "run8_copy") == _kept(_images(tmp_path / "run8"))


def test_giving_up_leaves_what_is_there(worker, tmp_path):  # noqa: F811
    run_id = _started(tmp_path)
    before = _bytes(tmp_path / "run8_copy")
    given_up = worker("stop_job", job_id=run_id)
    assert given_up["state"] == "stopped" and "given up before step 2. Every step before it has ended whole" in given_up["error"]
    assert worker("list_jobs")["jobs"] == [] and worker("stop_job", job_id=run_id)["state"] == "stopped"
    _refused(run_id, "was given up before step 2")
    assert _bytes(tmp_path / "run8_copy") == before and not (tmp_path / "run8_last").exists()


def test_a_run_at_work_is_stopped_by_its_job(tmp_path, monkeypatch):
    planned = _planned(tmp_path)
    monkeypatch.setattr(jobs, "_launch", lambda _folder: type("Silent", (), {"poll": staticmethod(lambda: 0)})())
    run_id = recipes.start(P.StartRecipe(planned["plan_id"], approved=True))["run_id"]
    with pytest.raises(P.Refused, match=f"as job {planned['steps'][0]['job_id']}. Stop that job"):
        recipe_runs.give_up(run_id)
    assert recipe_runs._find(run_id)["given_up"] is None


def test_only_runs_that_are_over_are_forgotten(tmp_path, monkeypatch):
    first = _started(tmp_path)
    recipe_runs.give_up(first)
    waits = recipes.start(P.StartRecipe(_planned_again(tmp_path, "a")["plan_id"], approved=True))["run_id"]
    monkeypatch.setattr(recipe_runs, "KEEP", 0)
    recipe_runs._forget_old()
    assert [run["run_id"] for run in recipe_runs._every()] == [waits]
    with pytest.raises(P.Refused, match="no recipe under way") as said:
        recipe_runs.status(first)
    assert said.value.available == [waits]


def _planned_again(tmp_path, name):
    """The recipe that begins in place, on another dataset."""
    persons(tmp_path, kind_spec(CUT, source="S"), kind_spec(LAST, source="S"), name="again")
    return recipes.plan(P.PlanRecipe("again", str(_raw(tmp_path / name, **ONE))))


# ── what stays refused, and what is saved ───────────────────────────────────

def test_a_watch_a_repair_and_loose_images_in_place_stay_refused(tmp_path):
    persons(tmp_path, CONVERT, kind_spec(CUT, source="S_dataset"), name="cuts")
    with pytest.raises(P.Refused, match="\"Subset\" of this recipe cannot be done by an agent: it works in place.*nobody is there"):
        watches.plan(P.PlanWatch(str(tmp_path / "inbox"), recipe="cuts"))
    persons(tmp_path, ("import_loose", {"source": "S", "destination": "", "in_place": True}), name="group")
    persons(tmp_path, ("validate", {"dataset": "S", "apply_repair": True}), name="repair")
    for name, says in (("group", "never does that to loose images"), ("repair", "repair what is found")):
        with pytest.raises(P.Refused, match=says):
            recipes.plan(P.PlanRecipe(name, str(_raw(tmp_path / name, **ONE))))


def test_work_done_in_place_is_saved_with_the_jobs_around_it(tmp_path):
    """Made one by one, an edit in place names no other job, since it began when they had ended."""
    source = _raw(tmp_path / "run7", **ONE)

    def did(request):
        job = A.start(P.StartDatasetChange(A.plan(request)["plan_id"], approved=True))["job_id"]
        assert _ended(job)["state"] == "done"
        return job

    copy = str(tmp_path / "run7_copy")
    did(P.PlanSubset(str(source), copy, wells=["A01", "B02"]))
    did(P.PlanSubset(str(source), str(tmp_path / "run7_unrelated"), wells=["C03"]))
    cut = did(P.PlanSubset(copy, in_place=True, timepoints=["0h", "24h"], channels=["GFP"]))
    did(P.PlanSubset(copy, str(tmp_path / "run7_last"), wells=["A01"]))
    saved = recipes.save("cuts", cut)["saved"]
    assert [step["takes_from"] for step in saved["each_step"]] == [{}, {"source": "step 1"}, {"source": "step 2"}]
    assert saved["fixed_paths"] == [] and saved["each_step"][1]["settings"]["in_place"] is True
    # The same with a run of it, whose edit does name the job before it.
    _raw(tmp_path / "run8", **ONE)
    planned = recipes.plan(P.PlanRecipe("cuts", str(tmp_path / "run8")))
    run_id = recipes.start(P.StartRecipe(planned["plan_id"], approved=True))["run_id"]
    _ended(planned["steps"][0]["job_id"])
    _yes(run_id)
    assert _all_done(run_id)["state"] == "done"
    assert recipes.save("again", planned["steps"][2]["job_id"])["saved"]["each_step"] == saved["each_step"]
    assert _images(tmp_path / "run8_last") == {
        n: d for n, d in _kept(_images(tmp_path / "run8")).items() if "_A01_" in n}


def test_a_dataset_with_results_promises_nothing_after_an_addition(tmp_path):
    first, other = _analysed(tmp_path / "run8"), _raw(tmp_path / "later", wells=("A01",), timepoints=("0h",))
    add = ("concatenate", {"dataset1": "S", "dataset2": str(other), "destination": "", "gap": "6h", "in_place": True})
    before = _bytes(first)
    with pytest.raises(P.Refused, match="Step 2 of 2: It takes a dataset of which an earlier step does not say beforehand"):
        _planned(tmp_path, add, kind_spec(LAST, source="S"))
    assert _bytes(first) == before


def test_a_change_in_place_by_itself_still_follows_nothing(tmp_path):
    """Only a recipe that is being planned may look ahead."""
    asked = P.PlanSubset("/plate", in_place=True, after_jobs=["x"], wells=["A01"])
    with pytest.raises(P.Refused, match="in place cannot wait for a job"):
        A.look_ahead(asked)
    with links.planned() as promised:
        promised["y"] = None
        with pytest.raises(P.Refused, match="in place cannot wait for a job"):
            A.look_ahead(asked)
        promised["x"] = None
        with pytest.raises(P.Refused, match="does not say beforehand"):
            A.look_ahead(asked)


def test_an_edit_is_linked_only_to_what_made_or_reads_its_dataset():
    chain = [(JobSpec("a", "subset", "", {"source": "/s", "destination": "/c"}), []),
             (JobSpec("b", "subset", "", {"source": "/c", "in_place": True}), [ChainLink("a", "source", "chain")]),
             (JobSpec("c", "merge_plates", "", {"dataset1": "/s", "dataset2": "/c/"}), [ChainLink("a", "dataset2", "chain")]),
             (JobSpec("d", "analyze", "", {"opts": {"raw": "/s"}}), [])]
    from agent.steps import _after_the_edits

    assert [sources for _spec, sources in _after_the_edits(chain)] == [[], ["a"], ["b"], []]
    assert app_jobs.in_place_folder("concatenate", {"dataset1": "/a/", "in_place": True}) == "/a"
