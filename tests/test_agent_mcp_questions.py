"""The texts of :mod:`agent.mcp_server.questions`, which need no MCP and so are tested in the app's own environment.

What a client is sent of them, and the tools that ask with them, are tested in ``test_agent_mcp_server.py``, which takes
its plans from here."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from agent.mcp_server import questions
from agent.mcp_server.questions import (
    _ON_THE_FORM,
    FormTooLong,
    _QuestionsAsked,
    _quoting,
    _runs,
    approval_question,
    change_question,
    changed_question,
    counts_question,
    node_question,
    recipe_question,
    replace_question,
    run_lines,
    run_question,
    sample_question,
    step_question,
    storage_question,
    watch_question,
)

REPO = Path(__file__).resolve().parents[1]


def test_wells_are_written_as_runs_of_one_row_and_nothing_else_is():
    assert _runs(["B04", "A03", "A02", "A01", "C05", "AA06", "D01", "D02", "in/A01.zip"]) == [
        "A01 to A03", "B04", "C05", "D01", "D02", "AA06", "in/A01.zip"]


def _asked_node() -> dict:
    return json.loads(Path(__file__).with_name("_agent_node_asked.json").read_text())


def _asked_storage() -> dict:
    return json.loads(Path(__file__).with_name("_agent_storage_asked.json").read_text())


def _asked_counts() -> dict:
    return json.loads(Path(__file__).with_name("_agent_counts_asked.json").read_text())


@pytest.mark.parametrize("kind, called", [("czi", "CZI files"), ("nd2", "ND2 files"), ("ome_tiff", "OME-TIFF files"),
                                          ("loose_images", "loose images")])
def test_the_form_names_the_files_and_what_is_left_out(kind, called):
    plan = json.loads((REPO / "tests" / "_agent_plan.json").read_text())
    plan["source"]["format"] = kind
    plan["left_out"] = [{"what": "images whose names give no well", "count": 2, "names": ["over\nview.tif", "x.tif"]}]
    lines = approval_question(plan).split("\n")
    assert lines[0] == f"An AI agent asks to convert {called} into an All-Well dataset."
    assert lines[-1] == f"The {called} themselves are not changed."
    assert 'Left out, images whose names give no well: "over?view.tif", "x.tif".' in lines


GRID = {"grid_rows": 2, "grid_cols": 3, "origin": "B02", "direction": "row", "serpentine": True}


@pytest.mark.parametrize("settings, line", [
    (GRID, "Wells are laid out as: 2 row(s) by 3 column(s) from B02, along rows, every second line backwards."),
    ({**GRID, "well_source": "grid", "direction": "col", "serpentine": False},
     "Wells are laid out as: 2 row(s) by 3 column(s) from B02, down columns, every line the same way."),
    ({**GRID, "well_order": ["C03", "A01"]}, "Wells in the order they were imaged: C03, A01."),
    ({"filename_schema": "well:channel", "filename_separator": "-"},
     "File names are read as: well:channel, with '-' between the parts."),
    ({**GRID, "well_source": "file"}, None)])
def test_the_form_says_what_the_images_places_rest_on(settings, line):
    plan = json.loads((REPO / "tests" / "_agent_plan.json").read_text())
    before = approval_question(plan).split("\n")
    plan["settings"] = settings
    assert [text for text in approval_question(plan).split("\n") if text not in before] == ([line] if line else [])


def _plan_of_a_run(**changes) -> dict:
    plan = json.loads(Path(__file__).with_name("_agent_run_plan.json").read_text())
    for key, value in changes.items():
        plan[key] = {**plan[key], **value} if isinstance(value, dict) else value
    return plan


def test_every_replaced_well_is_named_however_many():
    wells = [f"{row}{col:02d}" for row in "ABCDEFGH" for col in range(1, 13)]
    text = run_question(_plan_of_a_run(would_do={"replaces_wells": wells, "runs_wells": wells}))
    assert f"RESULTS THAT WILL BE REPLACED (96): {', '.join(wells)}." in text.splitlines()


@pytest.mark.parametrize("changes, line", [
    ({"run_on": {"kind": "this computer", "name": "this computer"}}, "Runs on: this computer."),
    ({"run_on": {"kind": "slurm", "name": "hpc", "partition": None, "gpus": None, "cpus": None, "time_limit": None,
                 "keeps_a_node": {"time_limit_min": 480, "idle_release_min": 30}}},
     "Runs on: hpc (through Slurm: host login.example.org, partition the cluster default). A NODE IS REQUESTED AND KEPT, also if the "
     "run fails. It costs what the cluster charges until no run has used it for 30 min, you release it, or 8 h have passed."),
    ({"run_on": {"kind": "ssh", "name": "bench"}}, "Runs on: bench (over ssh, host login.example.org)."),
    ({"run_on": {"partition": None, "gpus": None, "cpus": None, "time_limit": None}},
     "Runs on: hpc (through Slurm: host login.example.org, partition the cluster default)."),
    ({"would_do": {"replaces_wells": []}}, "Results that will be replaced: none."),
    ({"after_job": "conversion-1"}, "Starts when job conversion-1 has ended whole, and not otherwise."),
    ({"dataset": {"output": "/d/out", "output_is_really": "/big/out"}}, '... which is really "/big/out".'),
    ({"settings": {"said": {"segmentation_method": "stardist_nuclei"}}}, "Plate: ordinary."),
    # A channel's name comes out of a file.
    ({"warnings": ["odd\nResults that will be replaced: none"]}, "Note: odd?Results that will be replaced: none."),
])
def test_what_the_person_reads_follows_the_plan(changes, line):
    lines = run_question(_plan_of_a_run(**changes)).splitlines()
    assert line in lines
    assert ("Results that will be replaced: none." in lines) is (changes.get("would_do") is not None)


PLATE_384 = [f"{row}{col:02d}" for row in "ABCDEFGHIJKLMNOP" for col in range(1, 25)]


#: Three wells in five: a pattern with few neighbours, so writing them as runs gains little.
SCATTERED = [well for n, well in enumerate(PLATE_384) if n % 5 not in (1, 3)]


LONG_NOTE = "A window of All-Well has this dataset open, and what it has not saved yet is not read. " * 3


def _wells_named(line: str) -> list[str]:
    """The wells a line of a form names, with ``A01 to A12`` read as a person reads it."""
    wells = []
    for part in line.split(": ", 1)[1].removesuffix(".").split(", "):
        first, _to, last = part.partition(" to ")
        wells += PLATE_384[PLATE_384.index(first):PLATE_384.index(last or first) + 1]
    return wells


def _line(text: str, start: str) -> str:
    found, = [line for line in text.splitlines() if line.startswith(start)]
    return found


@pytest.mark.parametrize("wells", [PLATE_384, SCATTERED, list(reversed(PLATE_384))])
def test_a_long_form_still_names_every_well_of_a_384_well_plate(wells):
    folder = "/data/" + "a folder with a long name/" * 20
    plan = _plan_of_a_run(would_do={"replaces_wells": wells, "runs_wells": wells}, found={"wells": PLATE_384},
                          dataset={"input": folder + "in", "output": folder + "out", "output_is_really": "/big" + folder},
                          warnings=[f"{n}. {LONG_NOTE}" for n in range(9)] + ["short"])
    text = run_question(plan)
    assert 3000 < len(text) <= 4000 < sum(map(len, plan["warnings"])) + 2000
    named = _wells_named(_line(text, f"RESULTS THAT WILL BE REPLACED ({len(wells)}): "))
    assert sorted(named) == sorted(wells)
    lines = text.splitlines()
    assert {f'Images: "{folder}in".', f'Results go to: "{folder}out".', f'... which is really "/big{folder}".'} <= set(lines)
    assert _line(text, "Runs on: hpc (through Slurm: host login.example.org") and lines[-1] == "The raw images are only read."
    notes = [line for line in lines if line.startswith("Note: ")]
    assert "Note: short." in notes, "the longest go first"
    assert lines[-3] == (f"NOT ON THIS FORM, which would be too long: 1 setting(s) that change no result, 2 line(s) on "
                         f"the settings, 1 setting(s) that change the results, {10 - len(notes)} note(s). The agent has the "
                         "plan: ask it.")


def test_a_changed_plan_of_a_384_well_plate_fits_and_names_what_is_lost_now():
    before = _plan_of_a_run(would_do={"replaces_wells": PLATE_384, "runs_wells": PLATE_384}, found={"wells": PLATE_384})
    now = _plan_of_a_run(would_do={"replaces_wells": SCATTERED, "runs_wells": SCATTERED}, found={"wells": PLATE_384},
                         warnings=[LONG_NOTE])
    asked_before = _QuestionsAsked()
    asked_before.question(run_lines, "plan", before, answering=False)
    text = asked_before.question(run_lines, "plan", now, answering=True)
    assert len(text) <= 4000 and text.startswith("You were asked about this a moment ago.")
    replaced = f"RESULTS THAT WILL BE REPLACED ({len(SCATTERED)}): "
    assert _wells_named(_line(text, replaced)) == SCATTERED and _wells_named(_line(text, f"NEW: {replaced}")[5:]) == SCATTERED
    assert "NO LONGER SO: RESULTS" not in text, "what was said before goes first, the longest first"
    assert "too long: 2 line(s) on what is no longer so. The agent" in _line(text, "NOT ON THIS FORM")
    assert asked_before.question(run_lines, "plan", now, answering=True) == text, "the same plan must give the same words"


def test_an_answer_to_a_question_of_another_server_is_asked_as_new():
    """One that was started again since holds nothing of what was asked."""
    assert _QuestionsAsked().question(run_lines, "plan", _plan_of_a_run(), answering=True) == run_question(_plan_of_a_run())


def test_a_changed_form_lets_go_of_what_it_says_twice_before_a_note():
    notes = [f"{n}. {LONG_NOTE}" for n in range(7)]
    asked_before = _QuestionsAsked()
    asked_before.question(run_lines, "plan", _plan_of_a_run(), answering=False)
    text = asked_before.question(run_lines, "plan", _plan_of_a_run(run_on={"kind": "this computer"}, warnings=notes), answering=True)
    lines = text.splitlines()
    assert len(text) <= 4000 and {f"Note: {note.strip()}" for note in notes} <= set(lines) and "Runs on: this computer." in lines
    assert "NEW: Runs on: this computer." in lines, "the longest go first"
    assert re.search(r"\d line\(s\) that say again what is new\. The agent", _line(text, "NOT ON THIS FORM"))


def test_every_well_a_conversion_writes_over_is_named():
    plan = json.loads(Path(__file__).with_name("_agent_plan.json").read_text())
    plan["would_write"]["replaces_wells"] = PLATE_384
    assert f"WILL BE WRITTEN OVER: {', '.join(PLATE_384)}." in approval_question(plan).splitlines()


def _change(kind: str) -> dict:
    return json.loads(Path(__file__).with_name("_agent_change_plans.json").read_text())[kind]


def test_what_all_well_does_not_name_of_what_is_deleted_is_counted_with_its_place():
    plan = _change("copy")
    names = [f"in/{well}.zip" for well in PLATE_384[:100]]
    plan["would_write"]["clears_leftovers"] = {"count": 250, "names": names}
    line = _line(change_question(plan), "WILL BE DELETED")
    assert line == ("WILL BE DELETED, left by an earlier attempt that did not finish: " + ", ".join(f'"{name}"' for name in names)
                    + " and 150 more, all in its folders in and out.")


def test_a_loss_that_cannot_be_named_whole_is_said_to_be_so():
    """File names have no shorter spelling. The settings and notes go first, and then the form counts what it does not name."""
    plan = _change("repair")
    names = [f"out/__aw_tmp_{'x' * 40}_{n}.zip.pid1" for n in range(200)]
    plan["repairs"][-1]["writes"], plan["warnings"] = names, ["a note"]
    text = change_question(plan)
    line = [line for line in text.splitlines() if line.startswith("  WRITES OVER: ")][-1]
    shown = line.removeprefix("  WRITES OVER: ").split(" and ")[0].split(", ")
    assert 3900 < len(text) <= 4000 and shown == [f'"{name}"' for name in names[:len(shown)]]
    assert line.endswith(f" and {200 - len(shown)} more, which this form has no room to name.")
    assert '  WRITES OVER: "out/pipeline_info.json".' in text.splitlines(), "a loss that fits keeps its name"
    assert "Note: a note" not in text and "too long: 1 note(s)." in text


@pytest.mark.parametrize("gone", [PLATE_384[:300], [well for n, well in enumerate(PLATE_384) if n % 32 < 25]])
def test_a_cut_of_300_of_384_wells_names_every_well_and_the_images_that_go(gone):
    """What is said to explain, and the notes, go first. What is deleted, what stays, and the first and last sentence do not."""
    plan, stay = _change("cut"), [well for well in PLATE_384 if well not in gone]
    plan["told"][1] = "WILL BE DELETED FOR GOOD: 28800 of 36864 image(s), about 241 GB"
    plan["deletes"][0] = {"what": "whole wells", "count": 300, "names": gone}
    plan["named"] = [{"what": "What stays: 8064 image(s), in wells", "count": 84, "names": stay}]
    plan["explains"], plan["warnings"] = [f"explained at length {'x' * 900}"], [f"{n}. {LONG_NOTE}" for n in range(12)]
    text = change_question(plan)
    lines = text.splitlines()
    assert 3000 < len(text) <= 4000 and len(gone) == 300
    assert _wells_named(_line(text, "WILL BE DELETED FOR GOOD, whole wells (300): ")) == gone
    assert _wells_named(_line(text, "What stays: 8064 image(s), in wells (84)").removeprefix("What stays: ")) == stay
    assert plan["told"][1] + "." in lines and _line(text, "WILL BE DELETED FOR GOOD, timepoints (2): 6h, 9h")
    assert lines[0] == plan["asks"] and lines[-1] == plan["last"]
    assert "too long: 1 line(s) that explain it, " in _line(text, "NOT ON THIS FORM") and "explained at length" not in text


def test_a_recipe_and_a_watch_over_a_whole_plate_fit_and_name_what_is_lost():
    conversion = json.loads(Path(__file__).with_name("_agent_plan.json").read_text())
    conversion["would_write"]["replaces_wells"] = PLATE_384
    run = _plan_of_a_run(would_do={"replaces_wells": SCATTERED, "runs_wells": PLATE_384}, found={"wells": PLATE_384},
                         after_job="conversion-1", warnings=[LONG_NOTE] * 9)
    text = recipe_question({"saved_by": "the person", "recipe": "mine", "source": "/d", "steps": [
        {"job_id": "conversion-1", "method": "plan_conversion", "plan": conversion},
        {"job_id": "run-2", "method": "plan_run", "plan": run}]})
    assert len(text) <= 4000 and _wells_named(_line(text, "WILL BE WRITTEN OVER: ")) == PLATE_384
    assert _wells_named(_line(text, f"RESULTS THAT WILL BE REPLACED ({len(SCATTERED)}): ")) == SCATTERED
    assert "Starts when step 1 has ended whole, and not otherwise." in text and _line(text, "STEP 2 OF 2. An AI agent asks to run")
    text = watch_question({
        "waits_for_new_files": True, "folder": "/inbox", "settled_after_quiet_minutes": 5, "gives_up_after_hours": None,
        "recipe": None, "must_stay_running": "This computer has to stay on.", "warnings": [LONG_NOTE] * 20,
        "folders": {"reads": ["/inbox"], "writes": ["/made"]},
        "steps": [{"does": "Analyse", "on": "/made", "settings": [f"wells: {', '.join(PLATE_384)}"], "writes": "/made/out",
                   "runs_on": {"kind": "this computer"}}]})
    assert len(text) <= 4000 and {'Folder watched: "/inbox".', 'Writes: "/made/out".',
                                  'May write, and only where nothing is yet: "/made".', "The files in the folder are only read."} <= set(text.splitlines())
    assert "1 line(s) on the settings" in _line(text, "NOT ON THIS FORM") and "YOU WILL NOT BE ASKED AGAIN" in text


#: A folder whose name holds what ends a sentence, a list and a quotation.
ODD = '/data/Plates, all. "New" /p1.'


def _every_form() -> dict[str, tuple[dict, str]]:
    """``{which: (what it is made of, the form)}``, each with every folder in it called :data:`ODD`."""
    conversion = json.loads(Path(__file__).with_name("_agent_plan.json").read_text())
    conversion["source"]["path"], conversion["destination"]["path"] = ODD, ODD + "/new"
    conversion["left_out"] = [{"what": "images whose names give no well", "count": 30, "names": ["over view.tif", "x"]}]
    conversion["warnings"] += [f"{ODD} is on a slow disk", f"There is room at {ODD}/new!"]
    new = json.loads(json.dumps(conversion))
    new["destination"]["exists"], new["would_write"]["keeps_wells"], new["would_write"]["replaces_wells"] = False, [], []
    runs = {name: _plan_of_a_run(dataset={"input": ODD + "/in", "output": ODD + "/out", "output_is_really": "/big" + ODD}, **more)
            for name, more in {"run": {}, "run after": {"after_job": "conversion-1", "warnings": [f"See {ODD}/out/x.csv"]},
                               "run here": {"run_on": {"kind": "this computer"}, "would_do": {"replaces_wells": []}},
                               "run by ssh": {"run_on": {"kind": "ssh", "name": "bench"}}}.items()}
    changes = {name: json.loads(json.dumps(_change(name)).replace("/data/p1", json.dumps(ODD)[1:-1])
                                .replace("/data/rep", json.dumps(ODD)[1:-1])) for name in ("copy", "repair", "cut", "add", "undo")}
    replaced = {"would_replace": {"path": ODD + "/r.pdf", "written_at": "2026-05-01 10:00:00", "bytes": 10},
                "plots": [{"title": "Dose"}]}
    recipe = {"saved_by": "the person", "recipe": "mine", "source": ODD, "steps": [
        {"job_id": "conversion-1", "method": "plan_conversion", "plan": conversion},
        {"job_id": "concatenate-2", "method": "plan_concatenate", "plan": changes["copy"]},
        {"job_id": "run-3", "method": "plan_run", "plan": runs["run after"]}]}
    watch = {"waits_for_new_files": False, "folder": ODD, "settled_after_quiet_minutes": 5, "gives_up_after_hours": 3,
             "recipe": "mine", "must_stay_running": "This computer has to stay on", "warnings": ["It is not there"],
             "folders": {"reads": [ODD, "/other"], "writes": [ODD + "/made"]},
             "steps": [{"does": "Analyse", "on": ODD + "/made", "settings": [f"model: {ODD}/m", "flatfield: /flat, field/one", "channels: GFP, DAPI"],
                        "writes": ODD + "/made/out", "runs_on": {"kind": "ssh", "name": "bench", "host": "h"}}]}
    sample = _sample(ODD + "/new", kept_in=ODD)
    before = run_lines(runs["run"])
    stops = {**recipe, "steps": [recipe["steps"][0], {"job_id": "subset-2", "method": "plan_subset", "plan": {
        "not_asked_yet": True, "in_place": True, "dataset": ODD, "asks": "It is to DELETE raw images from a dataset for good, without a copy.",
        "told": ["Wells kept (1): A01"], "warnings": []}}]}
    step = {"recipe": "mine", "source": ODD, "step": 2, "steps_in_all": 3, "plan": changes["cut"], "then": [], "stops_again_before": 3}
    odd_storage = _asked_storage()
    odd_storage["folders"][0]["local_output"] = ODD
    counts = {**_asked_counts(), "folder": ODD}
    return {"conversion": (conversion, approval_question(conversion)), "conversion, new": (new, approval_question(new)),
            **{name: (plan, run_question(plan)) for name, plan in runs.items()},
            **{name: (plan, change_question(plan)) for name, plan in changes.items()},
            "report": (replaced, replace_question(replaced)), "recipe": (recipe, recipe_question(recipe)),
            "recipe that stops": (stops, recipe_question(stops)), "step of a recipe": (step, step_question(step)),
            "watch": (watch, watch_question(watch)), "sample": (sample, sample_question(sample)),
            "node": (_asked_node(), node_question(_asked_node())),
            "storage": (odd_storage, storage_question(odd_storage)),
            "counts": (counts, counts_question(counts)),
            "changed": (runs["run here"], changed_question(before, run_lines(runs["run here"])))}


def test_every_form_reads_as_statements_when_its_lines_run_together():
    """Claude's chat shows a form as one paragraph. No line may read as part of the one before, and no folder as part of a line."""
    forms = _every_form()
    asked_with = {name for name in vars(questions) if name.endswith("_question")}
    assert asked_with == {"approval_question", "run_question", "change_question", "replace_question", "recipe_question",
                          "step_question", "watch_question", "changed_question", "sample_question", "node_question", "storage_question", "counts_question"}, "a new form belongs in this test"
    quoted = ODD.replace('"', '\\"')
    for which, (_plan, form) in forms.items():
        lines = [line for line in form.splitlines() if line]
        assert len(lines) > 3 and all(re.search(r"""[.!?]\)?$""", line) for line in lines), (which, lines)
        # Every folder is in quotes, whole, and what ends the statement is outside them.
        paragraph = " ".join(lines)
        assert ODD not in paragraph and (which == "node" or paragraph.count(quoted) >= 1), which
        for found in re.finditer(re.escape(quoted), paragraph):
            before, after = paragraph[:found.start()], paragraph[found.end():]
            assert re.search(r'(^|[ (])"(/big)?$', before) and re.match(r'(/[\w./]*)?"[ .,!?)]', after), (which, before[-30:], after[:30])
        assert not re.search(r"""[^"]\.\.""", paragraph.replace("... which", "")), (which, "two stops")
    assert f'... which is really "/big{quoted}".' in forms["run"][1]
    assert f'model: "{quoted}/m".' in forms["watch"][1] and 'flatfield: "/flat, field/one".' in forms["watch"][1], (
        "a setting of a step is a folder too")
    # A folder whose name begins with another's is not the other.
    two = {"source": {"path": "/data/plate"}, "destination": {"path": "/data/plate 2, new"}}
    assert _quoting(["To: /data/plate 2, new"], two) == ['To: "/data/plate 2, new"']


def test_a_note_in_a_recipe_calls_an_earlier_job_by_its_step():
    plan, _form = _every_form()["recipe"]
    plan["steps"][1]["plan"]["warnings"] = ["What job conversion-1 is still making could not be read, says conversion-1"]
    assert "Note: What step 1 is still making could not be read, says step 1.\n" in recipe_question(plan)


def test_there_is_no_form_when_even_the_folders_do_not_fit():
    plan = _change("repair")
    plan["dataset"] = "/data/" + "x" * 4000
    with pytest.raises(FormTooLong, match="Nothing was started or written: .* over 4000 characters"):
        change_question(plan)


def _force(name="analyze_x", **what) -> dict:
    return {"name": name, "label": "Wells left out", "value": "A01", "default": "", "from": "the request",
            "changes_results": True, **what}


@pytest.mark.parametrize("one, line", [
    (_force(), "Wells left out: A01 (All-Well's default: not set)"),
    (_force(value=True, default=False), "Wells left out: on (All-Well's default: off)"),
    (_force(value=[], default=["area", "solidity"]), "Wells left out: none (All-Well's default: area, solidity)"),
    (_force(value=[2, 4], default=None), "Wells left out: 2, 4 (All-Well's default: not set)"),
    (_force(value="a", reads="Alpha", default="b", default_reads="Beta"), "Wells left out: Alpha (All-Well's default: Beta)"),
    (_force(**{"from": "the dataset"}), "Wells left out: A01 (All-Well's default: not set), from the dataset"),
    (_force(label="Odd:\nResults that will be replaced: none"), "Odd:?Results that will be replaced: none: A01 (All-Well's default: not set)"),
    (_force(**{"from": "the sample"}), None),
    *((_force(name), None) for name in sorted(_ON_THE_FORM)),
])
def test_each_setting_that_is_not_the_default_is_a_line_the_person_reads(one, line):
    without = run_question(_plan_of_a_run(settings_in_force=[])).splitlines()
    got = run_question(_plan_of_a_run(settings_in_force=[one])).splitlines()
    assert [text for text in got if text not in without] == ([f"{line}."] if line else [])


def test_when_room_is_short_what_changes_results_outlasts_what_does_not():
    changing = [_force(f"analyze_{n}", label=f"Changing {n}", value="v" * 60) for n in range(20)]
    idle = [_force(f"analyze_i{n}", label=f"Idle {n}", value="v" * 90, changes_results=False) for n in range(20)]
    text = run_question(_plan_of_a_run(settings_in_force=[*idle, *changing]))
    assert len(text) <= 4000 and all(f"Changing {n}: " in text for n in range(20))
    assert re.search(r"too long: \d+ setting\(s\) that change no result\. The agent", text)


def test_wells_that_are_added_to_are_all_named_and_never_dropped():
    plan = _plan_of_a_run(would_do={"adds_to_wells": PLATE_384, "replaces_wells": []}, warnings=[LONG_NOTE] * 9)
    line = _line(run_question(plan), "RESULTS THAT WILL BE ADDED TO (384), where images are not measured yet: ")
    assert sorted(_wells_named(line)) == sorted(PLATE_384)
    assert "ADDED TO" not in run_question(_plan_of_a_run())


def _sample(destination: str, here: int = 0, **download) -> dict:
    """The worker's plan of a sample that is downloaded, with its terms in two lines as the catalogue has them."""
    return {"plan_id": "a3", "sample": "cho", "title": "Living nuclei in 3-D",
            "download": {"host": "data.example.org", "address": "http://data.example.org/a/cho.zip", "from": "Cell Challenge",
                         "bytes": 98_000_000, "bytes_already_here": here, "kept_in": "/home/me/.allwell/samples/downloads", **download},
            "terms": "Free for research.\nCite the paper.", "credit": "Images by the lab", "destination": destination,
            "disk_needed": {"download_bytes": 108_000_000, "dataset_bytes": 9_500_000, "while_it_is_made_bytes": 19_100_000},
            "makes": {"wells": ["A01"], "fields": 2, "channels": ["nuc"], "timepoints": 10, "z_planes": 5},
            "unpacks_beside_it": True, "folders": {"reads": [], "writes": [destination, str(Path(destination).parent)]}}


def test_the_form_of_a_sample_names_the_download_the_folders_and_the_terms():
    whole = sample_question(_sample("/data/cho"))
    assert whole.splitlines() == [
        "An AI agent asks to download one of All-Well's sample datasets.", "",
        "Sample: Living nuclei in 3-D.",
        "Download: 98 MB from data.example.org (Cell Challenge), the file http://data.example.org/a/cho.zip.",
        'The file is kept in "/home/me/.allwell/samples/downloads", All-Well\'s own folder for its samples.',
        "What is sent: a plain request for that file, with nothing about you or your data in it.",
        'The dataset is made in: "/data/cho".',
        "What it makes: 1 well(s), 2 field(s), channel(s) nuc, 10 timepoint(s), 5 Z plane(s), about 9.5 MB.",
        "While it works, the images it takes from the file are in a new folder beside the dataset's. It removes that at the end, "
        "and any such folder there that an earlier one was killed over.",
        "Free for research. Cite the paper.", "Images by the lab.", "", "None of your own files is read or changed."]
    part = sample_question(_sample("/data/cho", here=40_000_000))
    assert "Download: 58 MB from" in part and "Another 40 MB of it is on this computer already." in part
    here = sample_question(_sample("/data/cho", here=98_000_000))
    assert "Download: none. The file, 98 MB from data.example.org (Cell Challenge), is on this computer already." in here
    assert 'The file is in "/home/me' in here and "What is sent" not in here and "Another" not in here
    drawn = sample_question({**_sample("/data/s"), "download": None, "terms": None, "credit": None, "unpacks_beside_it": False,
                                    "makes": None})
    assert drawn.splitlines() == [
        "An AI agent asks to make one of All-Well's sample datasets.", "", "Sample: Living nuclei in 3-D.",
        "Download: none. It is drawn on this computer.", 'The dataset is made in: "/data/s".', "",
        "None of your own files is read or changed."]


def test_the_form_of_a_run_with_a_samples_settings_lists_them():
    plan = _plan_of_a_run()
    plan["settings"]["from_the_sample"] = {"track": "greedy", "fluor_tokens": ["nuc"], "background": "none"}
    form = run_question(plan)
    assert "The settings are those All-Well suggests for this sample: track greedy, fluor tokens nuc, background none." in form
    assert "Channels measured: nuc." in form and "suggests for this sample" not in run_question(_plan_of_a_run())


def test_the_form_about_counts_says_when_they_are_gone_for_good_and_when_there_are_none():
    form = counts_question({**_asked_counts(), "threshold_before": None, "also": "rfp_smfish_spots3d", "wells_without_images": []})
    assert "never recorded. THEY CANNOT BE BROUGHT BACK." in form and "brings them back" not in form
    assert "Columns written: rfp_smfish_count and rfp_smfish_spots3d." in form and "want of images" not in form
    # A recorded threshold with no counts there: the threshold is of no counts that could be lost.
    form = counts_question({**_asked_counts(), "wells_with_counts": []})
    assert "No well has counts of rfp yet, so none are lost." in form and "WRITTEN OVER" not in form and "12.25" not in form
