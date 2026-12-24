"""The check a person runs on their own files (``allwell_check.py``): what it says of good and of broken input, that no name of
the person's is in what it writes, and that nothing of theirs is changed. The nanowell half, with a trial run and the pictures of
the central squares, is ``tests/test_allwell_check_nanowells.py``.
"""

from __future__ import annotations

import re
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest
from PIL import Image

from agent.check import run
from agent.check.report import NOT_CHECKED, OK, PROBLEM, Section, write_small
from agent.check.scrub import UNKNOWN, Plain, Scrubber
from agent.check.sections import Given
from agent.protocol import Refused
from pipeline import error_records
from tests._czi_fixture import plate_metadata_xml, plate_tiles, write_czi
from tests._repo_scan import REPO_ROOT
from tests.fixtures.mini_dataset import WELLS, build_mini_dataset

#: Words that stand in every place a person's name can, none of them a word of All-Well's source.
SECRETS = {"home": "Quaggaheim", "user": "zorbina", "folder": "Mxyzptlk", "dataset": "Brobdingnag", "czi": "Vlissingerduin",
           "file": "Wombatzilla", "map": "Tlaloquito", "host": "gribblecluster", "login": "fnordling", "group": "Smurfozumab",
           "variable": "Xylophagin", "error": "Jabberwockium", "scene": "Kvetchington"}


def _command(tmp_path: Path, *args, **env) -> subprocess.CompletedProcess:
    home = tmp_path / SECRETS["home"]
    home.mkdir(exist_ok=True)
    (tmp_path / "remotes.toml").write_text(
        f'[remote.{SECRETS["host"]}]\nssh_alias = "{SECRETS["login"]}@{SECRETS["host"]}.edu"\n', encoding="utf-8")
    return subprocess.run(
        [sys.executable, str(REPO_ROOT / "allwell_check.py"), *map(str, args)], cwd=tmp_path, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        encoding="utf-8", env={**os.environ, "HOME": str(home), "USERPROFILE": str(home), "USER": SECRETS["user"],
                               "USERNAME": SECRETS["user"], "ALLWELL_STATE_DIR": str(home / "state"),
                               "ALLWELL_REMOTES": str(tmp_path / "remotes.toml"), "QT_QPA_PLATFORM": "offscreen", **env})


def _state_of(folder: Path) -> dict:
    return {str(p.relative_to(folder)): (p.stat().st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else "")
            for p in sorted(folder.rglob("*"))}


def _items(result: dict, section: str) -> dict:
    return {item["check"]: item for item in result["sections"][section]["items"]}


def _czi_xml(wells: dict[int, str]) -> str:
    scaling = "".join(f'<Distance Id="{axis}"><Value>6.5e-07</Value></Distance>' for axis in "XY")
    return plate_metadata_xml(scene_wells=wells, channels=["GFP", "PHASE"]).replace(
        "</Metadata>", f"<Scaling><Items>{scaling}</Items></Scaling></Metadata>")


def _dataset(folder: Path) -> Path:
    (folder / "in").mkdir(parents=True)
    out = build_mini_dataset(folder / "out")
    info = json.loads((out / "pipeline_info.json").read_text())
    names = [SECRETS["group"], "control"]
    info |= {"input_dir": f"/data/{SECRETS['folder']}/raw", "sample_definitions": {"selections": [
        {"id": name, "name": name, "wells": [well], "color": "#2244CC", "hidden": False, "replicates": None, "source": "user"}
        for name, well in zip(names, WELLS)]}}
    (out / "pipeline_info.json").write_text(json.dumps(info))
    for fov in ("1", "2"):
        try:
            raise ValueError(f"cannot read /srv/{SECRETS['folder']}/x.tif, says {SECRETS['error']} of {SECRETS['user']}@lab.org")
        except ValueError as exc:
            error_records.write_fov_failure(out, WELLS[0], f"exp_GFP_{WELLS[0]}_{fov}_T01", exc)
    return folder


@pytest.fixture(scope="module")
def looked(tmp_path_factory):
    """One run over a dataset, a set of CZI files and a plate map, with a name in every place that has one."""
    tmp_path = tmp_path_factory.mktemp("check")
    theirs = tmp_path / SECRETS["folder"]
    dataset = _dataset(theirs / SECRETS["dataset"])
    czi = theirs / SECRETS["czi"]
    czi.mkdir()
    xml = _czi_xml({0: "A01", 1: "A02"}).replace(
        "<Information>", f"<Information><User><DisplayName>{SECRETS['scene']}</DisplayName></User>", 1)
    tiles = plate_tiles(timepoints=2)
    for tile in tiles:
        tile.acquired = f"2026-03-0{1 + tile.t}T09:00:00Z"
    write_czi(czi / f"{SECRETS['file']}.czi", tiles, xml=xml)
    plate_map = theirs / f"{SECRETS['map']}.csv"
    plate_map.write_text(f"Well,{SECRETS['variable']}\nA01,{SECRETS['group']}\nA02,control\n", encoding="utf-8")
    before = _state_of(theirs)
    said = _command(tmp_path, "--dataset", dataset, "--czi", czi, "--plate-map", plate_map, "--pictures", "--output", tmp_path / "result")
    assert said.returncode == 0, said.stdout
    return {"said": said.stdout, "out": tmp_path / "result", "theirs": theirs, "before": before, "root": tmp_path,
            "result": json.loads((tmp_path / "result" / "check.json").read_text(encoding="utf-8"))}


pytestmark = pytest.mark.timeout(300)


def test_every_section_says_what_it_found(looked):
    result = looked["result"]
    files = _items(result, "images")["Read the CZI files"]
    assert (files["verdict"], files["numbers"]["wells"], files["numbers"]["channels"], len(files["numbers"]["timepoints"])) == (
        OK, ["A01", "A02"], ["GFP", "PHASE"], 2), files
    assert _items(result, "images")["Convert and analyse a part"]["verdict"] == NOT_CHECKED
    of = _items(result, "dataset")
    assert of["Open it"]["numbers"]["groups"] == [{"name": "group 1", "wells": 1, "hidden": False}, {"name": "group 2", "wells": 1, "hidden": False}]
    for plot in ("Bar Plots", "Line Graphs", "Distribution", "Scatter Plot"):
        assert of[f"{plot}: is Claude's the app's"]["verdict"] == OK, of
        assert of[f"{plot}: is Claude's the app's"]["numbers"]["values_compared"] >= 2
    assert of["KS test (2 wells only): is Claude's the app's"]["verdict"] == OK
    welch = of["t-test (Welch, unequal var): is Claude's the app's"]
    assert welch["verdict"] == NOT_CHECKED and "at least 2 replicates" in welch["says"]
    square = _items(result, "fiducials")["Squares set by hand"]
    assert (square["verdict"], square["says"]) == (NOT_CHECKED, "This is no nanowell dataset.")
    plate_map = _items(result, "plate_map")["Read the plate map"]
    assert plate_map["verdict"] == OK and plate_map["numbers"]["wells"] == 2
    assert plate_map["numbers"]["variables"] == [{"name": "variable 1", "kind": "text", "values": 2, "wells": 2}]
    assert result["sections"]["remote"] == {"verdict": NOT_CHECKED, "says": "No connection was named (--remote).", "items": []}
    assert _items(result, "computer")["The app and its packages"]["verdict"] == OK


def test_a_failure_of_the_run_is_one_cause_with_its_count(looked):
    failed = _items(looked["result"], "dataset")["What failed"]
    assert failed["verdict"] == PROBLEM
    (cause,) = failed["numbers"]["causes"]
    assert (cause["error"], cause["records"]) == ("ValueError", 2)
    assert "cannot read <path>" in cause["message"] and f"says {UNKNOWN} of <address>" in cause["message"], cause


def test_no_name_of_the_persons_is_in_anything_it_writes(looked):
    written = [p for p in looked["out"].rglob("*") if p.is_file()]
    assert {p.name for p in written} == {"check.json", "plots_1.png"}
    for path in written:
        held = path.read_bytes().lower()
        found = [name for name in (*SECRETS.values(), looked["root"].name) if name.lower().encode() in held]
        assert not found, (path.name, found)
    with Image.open(looked["out"] / "plots_1.png") as picture:
        assert picture.info == {} and max(picture.size) <= 1500


def test_nothing_of_the_persons_is_changed(looked):
    assert _state_of(looked["theirs"]) == looked["before"]


def test_the_terminal_names_the_files_to_send(looked):
    assert "check.json" in looked["said"].split("Send these:")[1] and "plots_1.png" in looked["said"].split("Send these:")[1]
    assert "PROBLEM     The analysed dataset" in looked["said"]


def test_a_person_watching_sees_when_each_part_and_step_began_and_how_long_it_took(looked):
    said = looked["said"]
    assert re.search(r"^Started at \d\d:\d\d\. The result goes to ", said, re.M)
    assert re.search(r"^\d\d:\d\d  The analysed dataset \(it may take up to [\d.]+ minutes, and is ended then\)$", said, re.M)
    assert re.search(r"^  \d\d:\d\d  Open it …\n +(OK|PROBLEM), after \d+ (s|min)$", said, re.M)


def test_a_part_that_takes_long_says_it_is_still_going(tmp_path):
    said = _command(tmp_path, "--output", tmp_path / "result", ALLWELL_CHECK_STILL_S="0.5").stdout
    assert re.search(r"^  \d\d:\d\d  still working, \d+ s into this part$", said, re.M), said


def test_names_stay_only_when_the_person_says_so(tmp_path):
    plate_map = tmp_path / "map.csv"
    plate_map.write_text(f"Well,{SECRETS['variable']}\nA01,{SECRETS['group']}\nA02,control\n", encoding="utf-8")
    assert _command(tmp_path, "--plate-map", plate_map, "--names", "--output", tmp_path / "r").returncode == 0
    result = json.loads((tmp_path / "r" / "check.json").read_text(encoding="utf-8"))
    numbers = _items(result, "plate_map")["Read the plate map"]["numbers"]
    assert numbers["variables"][0]["name"] == SECRETS["variable"]
    assert {g["name"] for g in numbers["groups"]} == {SECRETS["group"], "control"}
    # One input: every other section is there and says why it was not looked at.
    assert [result["verdicts"][run.TITLES[s]] for s in ("images", "dataset", "fiducials", "remote")] == [NOT_CHECKED] * 4


def test_broken_input_is_a_problem_of_its_own_section_only(tmp_path):
    czi = tmp_path / "czi"
    czi.mkdir()
    write_czi(czi / "a.czi", plate_tiles(wells=1), xml=_czi_xml({0: "A01"}))
    (czi / "b.czi").write_bytes(b"not a scan" * 40)
    plate_map = tmp_path / "map.csv"
    plate_map.write_text("Well,Drug\nA01,one\nQ99,two\nA03,three\n", encoding="utf-8")
    empty = tmp_path / "empty"
    empty.mkdir()
    assert _command(tmp_path, "--czi", czi, "--plate-map", plate_map, "--dataset", empty, "--output", tmp_path / "r").returncode == 0
    result = json.loads((tmp_path / "r" / "check.json").read_text(encoding="utf-8"))
    files = _items(result, "images")["Read the CZI files"]
    assert files["verdict"] == PROBLEM
    assert [f["read"] for f in files["numbers"]["each_alone"]] == [True, False], files
    opened = _items(result, "dataset")["Open it"]
    assert opened["verdict"] == PROBLEM and "does not open it" in opened["says"], opened
    used = _items(result, "plate_map")["Read the plate map"]
    assert used["verdict"] == PROBLEM and used["numbers"]["wells"] == 2 and used["numbers"]["not_used"], used


# ── the command, with its sections stood in for ──────────────────────────────
@pytest.fixture
def standing_in(tmp_path, monkeypatch):
    """A program in the place of the command's own child, which does what *body* says."""
    def put(body: str) -> None:
        (tmp_path / "child.py").write_text(
            "import json, sys, time, pathlib\nname, work = sys.argv[2], pathlib.Path(sys.argv[4])\n"
            "def said(*verdicts): (work / f'{name}.json').write_text(json.dumps([{'check': str(i), 'verdict': v, 'says': 'x', "
            "'numbers': {}, 'seconds': 1} for i, v in enumerate(verdicts)]))\n" + body, encoding="utf-8")
        monkeypatch.setattr(run, "_COMMAND", "child.py")
        monkeypatch.setattr(run, "REPO", tmp_path)
    monkeypatch.setattr(run, "_GRACE_S", 0.0)
    return put


def _result(out: Path) -> dict:
    return json.loads((out / "check.json").read_text(encoding="utf-8"))


def test_a_section_that_crashes_ends_no_other(tmp_path, standing_in, capfd):
    standing_in(f"said('OK')\nif name == 'computer':\n    print('Fatal {SECRETS['error']} in 0x3f', file=sys.stderr)\n    sys.exit(3)\n")
    (tmp_path / "map.csv").write_text("Well,x\n")
    assert run.main(["--plate-map", str(tmp_path / "map.csv"), "--output", str(tmp_path / "r")]) == 0
    sections = _result(tmp_path / "r")["sections"]
    assert sections["computer"]["verdict"] == PROBLEM and "code 3" in sections["computer"]["says"]
    assert "Fatal" in sections["computer"]["last_words"][-1] and UNKNOWN in sections["computer"]["last_words"][-1]
    assert sections["plate_map"]["verdict"] == OK
    assert "code 3" in capfd.readouterr().out
    assert sorted(p.name for p in (tmp_path / "r").iterdir()) == ["check.json"]


def test_a_section_that_hangs_is_ended_and_what_it_had_done_is_kept(tmp_path, standing_in):
    standing_in("said('OK', 'NOT CHECKED')\ntime.sleep(120)\n")
    began = time.monotonic()
    assert run.main(["--minutes", "0.05", "--output", str(tmp_path / "r")]) == 0
    assert time.monotonic() - began < 60
    computer = _result(tmp_path / "r")["sections"]["computer"]
    assert "ended after 0.05 minutes" in computer["says"] and len(computer["items"]) == 2


def test_ctrl_c_leaves_what_is_done(tmp_path, standing_in, monkeypatch):
    standing_in("said('OK')\n")
    real = run._run

    def stopped(name, work, *rest):
        if name == "plate_map":
            (work / "plate_map.json").write_text(json.dumps([{"check": "a", "verdict": "OK", "says": "", "numbers": {}, "seconds": 1}]))
            raise KeyboardInterrupt
        return real(name, work, *rest)

    monkeypatch.setattr(run, "_run", stopped)
    (tmp_path / "map.csv").write_text("Well,x\n")
    assert run.main(["--plate-map", str(tmp_path / "map.csv"), "--remote", "x", "--output", str(tmp_path / "r")]) == 130
    result = _result(tmp_path / "r")
    assert result["ended"] == "stopped by the person" and result["sections"]["computer"]["verdict"] == OK
    assert "You stopped it here." in result["sections"]["plate_map"]["says"] and len(result["sections"]["plate_map"]["items"]) == 1
    assert result["sections"]["remote"]["says"] == "It was not reached."


@pytest.mark.parametrize("where", ["theirs", "theirs/out", "theirs/in/deeper"])
def test_the_result_never_goes_into_what_is_looked_at(tmp_path, where, capsys):
    (tmp_path / "theirs" / "out").mkdir(parents=True)
    before = _state_of(tmp_path)
    # Given its out/ folder, the dataset is still the whole folder.
    assert run.main(["--dataset", str(tmp_path / "theirs" / "out"), "--output", str(tmp_path / where)]) == 2
    assert "only looked at" in capsys.readouterr().err
    assert _state_of(tmp_path) == before


def test_what_cannot_be_checked_is_refused_before_anything_is_made(tmp_path, capsys):
    (tmp_path / "used").mkdir()
    (tmp_path / "used" / "x").write_text("mine")
    for args, says in ((["--dataset", str(tmp_path / "nope")], "is not a folder"), (["--try-run"], "needs --czi"),
                       (["--setting", "z_import"], "a name and a value"), (["--output", str(tmp_path / "used")], "is there already")):
        assert run.main([*args, *(() if "--output" in args else ("--output", str(tmp_path / "r")))]) == 2
        assert says in capsys.readouterr().err
        assert not (tmp_path / "r").exists()


# ── the computer and the remote ──────────────────────────────────────────────
def _section(tmp_path, *hidden) -> Section:
    scrub = Scrubber()
    for name, role in hidden:
        scrub.hide(name, role)
    return Section(tmp_path / "s.json", scrub, 600)


def test_a_library_that_does_not_load_or_crashes_is_a_problem_and_a_card_is_named(tmp_path, monkeypatch):
    from agent.check import sections

    look = _section(tmp_path)
    monkeypatch.setattr(sections, "_STARDIST", "import os; os._exit(9)")
    look.look("StarDist", sections._stardist)
    monkeypatch.setattr(sections, "_TORCH", "print('{\"gpu\": \"Quadro ZX\", \"cuda\": \"12.1\", \"gpu_memory_gb\": 8, \"mps\": false}')")
    look.look("Cellpose", sections._cellpose)
    monkeypatch.setattr(sections, "_TORCH", "print('{\"gpu\": null, \"cuda\": null, \"gpu_memory_gb\": null, \"mps\": false}')")
    look.look("Without a card", sections._cellpose)
    star, card, slow = json.loads((tmp_path / "s.json").read_text(encoding="utf-8"))
    assert star["verdict"] == PROBLEM and "code 9" in star["says"]
    assert (card["verdict"], card["numbers"]["gpu"]) == (OK, "Quadro ZX") and "on the graphics card" in card["says"]
    assert "processor only" in slow["says"]


@pytest.mark.parametrize("passed", [True, False])
def test_a_remote_is_signed_in_to_and_never_named(tmp_path, monkeypatch, passed):
    import allwell_agent
    from agent.check import sections

    host, login = SECRETS["host"], SECRETS["login"]
    (tmp_path / "remotes.toml").write_text(f'[remote.{host}]\nssh_alias = "{login}@{host}.edu"\n')
    monkeypatch.setenv("ALLWELL_REMOTES", str(tmp_path / "remotes.toml"))
    asked = []

    def answered(_worker, params):
        asked.append(params)
        return {"passed": passed, "said": [f"{login}@{host}.edu: Permission denied"], "run_on": {"kind": "slurm"}}

    monkeypatch.setitem(allwell_agent.METHODS_HERE, "test_connection", answered)
    look = _section(tmp_path)
    sections.remote(look, Given(work=tmp_path, remote=host))
    text = (tmp_path / "s.json").read_text(encoding="utf-8")
    (item,) = json.loads(text)
    assert item["verdict"] == (OK if passed else PROBLEM) and "scheduler was not tried" in item["says"]
    assert [(p.run_on, p.test) for p in asked] == [(host, "ssh")]
    assert host not in text and login not in text and "Permission denied" in text
    sections.remote(other := _section(tmp_path), Given(work=tmp_path, remote="nope"))
    assert other.items[0].verdict == NOT_CHECKED


def test_a_connection_with_ordinary_words_for_names_is_hidden_too(tmp_path, monkeypatch):
    (tmp_path / "remotes.toml").write_text('[remote.cluster]\nssh_alias = "viewer@node.example.edu"\n')
    monkeypatch.setenv("ALLWELL_REMOTES", str(tmp_path / "remotes.toml"))
    scrub = run.scrubber(Given(work=tmp_path), tmp_path, names=False)
    assert scrub.text("viewer on node of cluster did not answer") == (
        "<the remote> on <the remote> of <the remote> did not answer")


# ── the scrubbing and the report ─────────────────────────────────────────────
def test_the_scrubber_writes_roles_and_stops_words_nobody_listed(monkeypatch):
    monkeypatch.setattr("agent.check.scrub.socket.gethostname", lambda: "warthog7.lab.org")
    scrub = Scrubber()
    scrub.hide_path("/data/Runs/Plate 7 Zed", "<dataset>")
    scrub.number(["control", "Drug X"], "group")
    scrub.may_say("mNeonGreen")
    assert scrub.text("control against DRUG X") == "group 1 against group 2"
    assert scrub.text(r"C:\Users\rose\x.czi and \\nas\share\x and /srv/a/b.tif and file:///srv/a/b") == (
        "<path> and <path> and <path> and <path>")
    assert scrub.text("read Plate 7 Zed at warthog7, mNeonGreen of A01, 24h, by Zorbina") == (
        f"read <dataset> at <this computer>, mNeonGreen of A01, 24h, by {UNKNOWN}")
    assert scrub({"a_key": Plain("Quadro"), "Zorbina": ["Zorbina", 3, None]}) == {"a_key": "Quadro", UNKNOWN: [UNKNOWN, 3, None]}


def test_a_folder_with_an_ordinary_name_takes_no_word_out_of_a_sentence(tmp_path):
    scrub = Scrubber()
    scrub.hide_path(tmp_path / "plate", "<dataset>")
    assert scrub.text("Read the plate map") == "Read the plate map"
    assert scrub.text(f"in {tmp_path / 'plate'}") == "in <dataset>"


def test_one_look_that_fails_or_is_refused_ends_no_other(tmp_path):
    def broken(_item):
        raise KeyError(SECRETS["error"])

    def refused(_item):
        raise Refused("There is no group.")

    look = _section(tmp_path)
    look.expect("last")
    look.look("a", broken)
    look.look("b", refused)
    look.look("c", lambda item: item.ok("Fine.", n=1))
    look.ends = 0
    look.look("d", broken)
    said = {i["check"]: (i["verdict"], i["says"]) for i in json.loads((tmp_path / "s.json").read_text(encoding="utf-8"))}
    assert said["a"] == (PROBLEM, f"All-Well failed here: KeyError: '{UNKNOWN}'")
    assert said["b"] == (NOT_CHECKED, "There is no group.") and said["c"] == (OK, "Fine.")
    assert said["d"] == (NOT_CHECKED, "The section's time was up before it was reached.") and said["last"][0] == NOT_CHECKED


def test_a_long_result_is_cut_and_says_by_how_much(tmp_path):
    # Eight lists, so that the first cut is not enough.
    rows = [{"well": "A01", "why": "x" * 600} for _ in range(5000)]
    write_small(tmp_path / "check.json", {f"rows_{k}": rows for k in range(8)})
    assert (tmp_path / "check.json").stat().st_size <= 200_000
    rows = json.loads((tmp_path / "check.json").read_text())["rows_7"]
    assert rows[-1] == {"left_out_of_this_list": 5000 - (len(rows) - 1)}
