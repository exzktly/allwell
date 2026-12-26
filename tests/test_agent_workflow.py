"""The whole workflow an agent is asked for, from CZI files to a PDF, in one client session (tracker row AG20).

A real MCP client, the real server and the real worker (``tests/_real_agent.py``). The run goes to a stand-in Slurm host
(``tests/_standin_remote.py``), which runs the real pipeline with a stand-in for Cellpose, and is fetched from it. The
plate is painted (``tests/_nanowell_czi_plate.py``), so each step is held to what is in the images, and every argument
comes from the plate's paths, from what a person would say, or from an earlier answer.

It needs a second Python, so it skips without ``ALLWELL_AGENT_PYTHON``. By itself, in about two minutes::

    ALLWELL_AGENT_PYTHON=<agent env>/bin/python scripts/test.sh tests/test_agent_workflow.py
"""

from __future__ import annotations

import csv
import hashlib
import json
import os
import signal
import statistics
import time
from contextlib import contextmanager
from pathlib import Path

import pytest

from tests._real_agent import RealAgent, agent_python, says_yes
from tests._standin_remote import StandinCluster, remote_output_wells, standin_env_ok

pytestmark = pytest.mark.skipif(not standin_env_ok(), reason="needs bash and rsync")

pytest.importorskip("PySide6")
pytest.importorskip("openpyxl")

from tests import _nanowell_czi_plate as painted  # noqa: E402

#: What the person says about the plate. The channel cells are found in is not among it: the agent's tools must find it.
SAID = {"plate": "nanowell", "nanowell_format": "100um", "cell_diameter_um": 9.0}
HOST = "lab-cluster"


@pytest.fixture
def cluster(tmp_path, monkeypatch):
    from services.remote_config import write_remote

    agent_python()                  # before anything is built, since most environments have none
    host = StandinCluster(tmp_path / "remote", monkeypatch)
    host.answer_every_process(monkeypatch)
    host.segment_nanowells_with_a_stand_in(monkeypatch, **painted.SEGMENTER)
    write_remote(host.host(name=HOST), path=tmp_path / "state" / "remotes.toml")
    yield host
    host.reap()


def _hashes(files) -> dict[str, str]:
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in files}


def _wells(groups: list[dict]) -> dict[str, list[str]]:
    return {g["name"]: sorted(g["wells"]) for g in groups}


def _read_the_maps(agent, folder: Path) -> dict:
    """Both files say the same groups. The delimited one numbers its replicates, which the answer says to leave out."""
    book = agent.do("read_plate_map", path=str(folder / "map.xlsx"))
    text = agent.do("read_plate_map", path=str(folder / "map.tsv"))
    assert (book["layout"], text["layout"]) == ("grid", "list")
    assert "the sheet is named 'Treatment'" in book["notes"][0], "the title above the grid is the plate's"
    assert {g["wells"] for g in text["group_sizes"]} == {1} and "leave_out" in " ".join(text["notes"])
    text = agent.do("read_plate_map", path=str(folder / "map.tsv"), leave_out=["Replicate"])
    given = {painted.VEHICLE: painted.CONTROL, painted.DRUG: sorted([*painted.TREATED, painted.ONLY_IN_MAP])}
    assert _wells(book["proposal"]["groups"]) == _wells(text["proposal"]["groups"]) == given
    assert [c["group"] for c in book["likely_controls"]] == [painted.VEHICLE]
    return given


def _convert(agent, plate, folder: Path) -> tuple[str, Path]:
    looked = agent.do("inspect_input", path=str(plate.folder))
    assert looked["way_on"]["tool"] == "plan_conversion"
    ask = {"source": looked["way_on"]["source"], "destination": str(folder / "plate")}
    planned = agent.do("plan_conversion", **ask)
    assert planned["needs_an_answer"] == [] and not (folder / "plate").exists()
    found = planned["found"]
    assert (found["wells"], found["timepoints"], found["channels"]) == (painted.WELLS, painted.TIMEPOINTS, painted.CHANNELS)
    assert planned["would_write"]["images"] == len(painted.WELLS) * 4 * 2 * 2
    begun = agent.do("start_conversion", **ask, plan_id=planned["plan_id"])
    (question,) = agent.asked
    assert f'From: "{plate.folder}"' in question and f'To: "{folder / "plate"}"' in question
    return begun["job_id"], folder / "plate"


def _once_ended(agent, job: str) -> bool:
    deadline = time.monotonic() + 120
    while not (ended := (agent.state / "agent" / "jobs" / job / "result.json").exists()) and time.monotonic() < deadline:
        time.sleep(0.1)
    return ended


@contextmanager
def _held(agent, job: str):
    """*job* stopped where it is. Its plate is small, and on a busy computer it ended before the run after it was planned."""
    process = agent.state / "agent" / "jobs" / job / "process.json"
    deadline = time.monotonic() + 60
    while not process.exists() and time.monotonic() < deadline:        # the job's own first act
        time.sleep(0.01)
    group = json.loads(process.read_text())["pid"]
    os.killpg(group, signal.SIGSTOP)
    try:
        yield
    finally:
        os.killpg(group, signal.SIGCONT)


def _run_after(agent, conversion: str) -> str:
    ask = {"after_job": conversion, "settings": SAID, "run_on": HOST}
    with _held(agent, conversion):
        open_questions = agent.do("plan_run", after_job=conversion, settings={"plate": "nanowell"})
        planned = agent.do("plan_run", **ask)
    assert [q["settings"] for q in open_questions["needs_an_answer"]] == [["nanowell_format"]]
    assert open_questions["plan_id"] is None
    assert planned["needs_an_answer"] == [] and planned["would_do"]["runs_wells"] == painted.WELLS
    settings = planned["settings"]
    assert settings["read_from_the_dataset"]["nuclear_token"] == "PHASE", "the phase channel is the second of the files"
    assert "GFP" in settings["read_from_the_dataset"]["fluor_tokens"]
    # The form is open until the conversion has ended. The images then have notes of their own, the run is the same, and the
    # person is asked once; the notes come with the answer.
    agent.person = lambda form: _once_ended(agent, conversion) and says_yes(form)
    begun = agent.do("start_run", **ask, plan_id=planned["plan_id"])
    assert any("still being made" in text for text in planned["warnings"])
    assert not any("still being made" in text for text in begun["warnings"])
    assert any(text.startswith("Overlap: A01 at 0h, A01 at 24h, ") for text in begun["warnings"]), begun["warnings"]
    question, = agent.asked[1:]
    assert "run All-Well's analysis on a plate" in question
    assert f"Runs on: {HOST} (through Slurm: host standin, partition cpu, time limit 01:00:00). A NODE IS REQUESTED AND KEPT" in question
    assert "Cells are found in PHASE" in question and f"Starts when job {conversion} has ended whole" in question
    return begun["job_id"]


def _it_was_measured_through_slurm(agent, cluster, job: str) -> None:
    ended = agent.follow(job, limit_s=600)
    assert ended["state"] == "done", ended
    result = ended["result"]
    assert (result["wells_measured"], result["shortfall"], result["error_records"]) == (painted.WELLS, None, 0)
    assert "xfer" not in ended["progress"]["stage"], "a line of the app's own, not words"
    assert any("srun -p cpu" in line for line in cluster.ssh_scripts())
    assert {f"{w}.zip" for w in painted.WELLS} <= set(cluster.uploaded())
    assert cluster.jobs() == [] and remote_output_wells(cluster) == set()


def _the_counts_are_the_painted_ones(plate, out: Path) -> dict:
    measured = {}
    for well in painted.WELLS:
        with (out / "nanowells" / f"{well}.csv").open() as table:
            for row in csv.DictReader(table):
                at = measured.setdefault((well, int(row["nw_q"]), int(row["nw_r"])), {})
                at[row["timepoint"]] = int(row["n_cells"])
    assert {at: [n[t] for t in painted.TIMEPOINTS] for at, n in measured.items()} == plate.cells
    return measured


def _open(agent, plate, folder: str) -> dict:
    checked = agent.do("validate_dataset", path=folder)
    assert (checked["verdict"], checked["measured"]) == ("complete", len(painted.WELLS) * len(painted.TIMEPOINTS))
    opened = agent.do("open_dataset", path=folder)
    assert (opened["wells"], opened["timepoints_h"], opened["complete"]) == (painted.WELLS, [0.0, 24.0], True)
    assert {c["name"]: c["kind"] for c in opened["channels"]} == {"gfp": "fluorescence", "phase": "phase"}
    assert opened["cells"] == sum(map(sum, plate.cells.values()))
    assert opened["nanowells"] is not None and opened["groups"] == opened["saved_plots"] == []
    return opened


def _save_the_groups(agent, folder: Path, out: Path) -> list[dict]:
    """From the workbook, read again now that there are wells to set it beside."""
    read = agent.do("read_plate_map", path=str(folder / "map.xlsx"))
    assert read["dataset"]["wells_only_in_map"] == [painted.ONLY_IN_MAP] and read["dataset"]["wells_only_in_dataset"] == []
    saved = agent.do("save_groups", plate_map=read["proposal"])
    assert saved["wells_only_in_map"] == [painted.ONLY_IN_MAP]
    groups = agent.do("describe_dataset")["groups"]
    assert _wells(groups) == {painted.VEHICLE: painted.CONTROL, painted.DRUG: painted.TREATED}
    kept = json.loads((out / "pipeline_info.json").read_text())["sample_definitions"]
    assert painted.TREATED in [sorted(g["wells"]) for g in kept["selections"]], "saved where the app reads it"
    return groups


def _test_for_responders(agent, plate, counts: dict, groups: list[dict], hours: float) -> dict:
    answer = agent.call("test_nanowells", groups=groups, control=painted.VEHICLE, metric="n", direction="higher",
                        timepoint_h=hours)
    assert not answer.is_error, answer.text
    drawn = answer.data["drawn"]
    assert len(answer.pictures) == len(drawn["pictures"]) and all(p.startswith(b"\x89PNG") for p in answer.pictures)
    assert drawn["verdicts"] == [{"treatment": painted.DRUG, "verdict": "rare responders detected"}]
    (found,) = drawn["treatments"]
    assert {w["well"]: (w["past"], w["nanowells"]) for w in found["by_well"]} == {
        w: (len(plate.responders(w)), len(plate.used(w))) for w in painted.WELLS}
    # Which nanowells: those the answer's own cutoff takes from the measured table are the ones painted as responders.
    for well in painted.WELLS:
        past = [(q, r) for (w, q, r), n in counts.items() if w == well and n["0h"] > 5 and n["24h"] > found["cutoff"]["value"]]
        assert sorted(past) == plate.responders(well)
    named = found["nanowells_past_cutoff"]
    assert named["not_listed"] == 0 and {w: sorted((n["q"], n["r"]) for n in named["listed"] if n["well"] == w)
                                         for w in painted.WELLS} == {w: plate.responders(w) for w in painted.WELLS}
    _look_at_them(agent, plate, named["listed"])
    assert found["past_cutoff"] == {"treatment": {"past": 12, "nanowells": 102}, "control": {"past": 0, "nanowells": 136}}
    assert found["relabeling"]["p"] == pytest.approx(1 / 35)
    assert found["exceedance"]["p"] < 0.05
    return answer.data


def _look_at_them(agent, plate, flagged: list[dict]) -> None:
    """The first of them by the address the answer gave: both timepoints, each holding the cells painted there."""
    first = flagged[0]
    answer = agent.call("nanowell_image", nanowells=[{k: first[k] for k in ("well", "q", "r")}], channel="phase")
    assert not answer.is_error, answer.text
    (shown,) = answer.data["drawn"]["nanowells"]
    assert len(answer.pictures) == 1 and shown["name"] == first["name"] and shown["rules"]["passes_every_rule"] is True
    assert [t["cells_counted"] for t in shown["timepoints"]] == plate.cells[first["well"], first["q"], first["r"]]
    assert all(t["picture"]["cells_in_the_picture"]["outlined"] == t["cells_counted"] for t in shown["timepoints"])
    assert (shown["starting_cells"], shown["timepoints"][1]["tile"]) == (first["starting_cells"], first["tile"])


def _draw_the_beeswarms(agent, plate, groups: list[dict], hours: float) -> dict:
    answer = agent.do("draw_nanowells", groups=groups, metric="n", timepoint_h=hours, style="beeswarm")
    drawn = answer["drawn"]
    assert (drawn["style"], drawn["marks_drawn"], drawn["dots_not_shown"]) == ("beeswarm", ["beeswarm"], 0)
    assert [(r["group"], r["well"]) for r in drawn["values"]] == [(g["name"], w) for g in groups for w in g["wells"]]
    for row in drawn["values"]:
        late = [n[1] for n in plate.used(row["well"]).values()]
        assert (row["nanowells"], row["min"], row["median"], row["max"]) == (
            len(late), min(late), statistics.median(late), max(late)), row
    return answer


def _save_both(agent, figures: dict[str, dict]) -> dict[str, dict]:
    saved = {title: agent.do("save_plot", figure_id=figure["figure_id"], title=title) for title, figure in figures.items()}
    listed = {p["id"]: p["title"] for p in agent.do("describe_dataset")["saved_plots"]}
    assert listed == {plot["plot_id"]: title for title, plot in saved.items()}
    assert all(Path(f).stat().st_size for plot in saved.values() for f in plot["files"])
    return saved


def _write_the_report(agent, saved: dict[str, dict], dest: Path) -> None:
    from tests._pdf_pages import read_pdf

    said = agent.do("export_report", destination=str(dest), plots=[p["plot_id"] for p in saved.values()],
                    title="Killing assay")
    assert said["all_drawn"] and said["not_drawn"] == [] and [p["title"] for p in said["plots"]] == list(saved)
    pages = read_pdf(dest)
    assert len(pages) == said["pages"] and all(page.holds_everything() for page in pages)
    for plot, shows in zip(said["plots"], ("Rare responders: Cell count at 24 h, higher than DMSO",
                                           "Distribution: Cell count at 24 h, beeswarm, each nanowell on its own")):
        own = [pages[n - 1] for n in plot["pages"]]
        text = " ".join(page.words() for page in own)
        assert all(page.pictures for page in own) and plot["title"] in text
        assert "DMSO (A01, A03, B02, B04); Compound X (A02, B01, B03)" in text and shows in text
        assert "Nanowells used: DMSO 136 of 172; Compound X 102 of 129" in text
    assert "Compound X: rare responders detected" in " ".join(pages[n - 1].words() for n in said["plots"][0]["pages"])


@pytest.mark.timeout(900)
def test_from_czi_files_to_the_report_in_one_session(tmp_path, cluster):
    data = tmp_path / "data"
    plate = painted.write_plate(data / "czi")
    painted.write_workbook(data / "map.xlsx")
    painted.write_delimited(data / "map.tsv")
    raw = _hashes(plate.files)
    assert len(raw) == len(painted.WELLS)

    with RealAgent(tmp_path, [data]) as agent:
        given = _read_the_maps(agent, data)
        conversion, dest = _convert(agent, plate, data)
        run = _run_after(agent, conversion)
        asked = len(agent.asked)
        here = [w for w in given[painted.DRUG] if w in painted.WELLS]
        design = agent.do("nanowell_test_design", control_wells=len(given[painted.VEHICLE]), treatment_wells=[len(here)])
        assert design["treatments"][0]["possible"] is True

        # The run has a job of its own ask for a node to keep, as soon as it begins.
        listed = [j["job_id"] for j in agent.do("job_status")["jobs"]]
        assert [job for job in listed if not job.startswith("node-")] == [run, conversion]
        converted = agent.follow(conversion, limit_s=120)
        assert converted["state"] == "done" and converted["result"]["wells"] == painted.WELLS, converted
        assert converted["result"]["shortfall"] is None
        images = _hashes((dest / "in").glob("*.zip"))
        assert len(images) == len(painted.WELLS)
        _it_was_measured_through_slurm(agent, cluster, run)
        # This stand-in host has no sbatch, so no node can be kept: the run went on, and its answer says so.
        # What the person's window draws: the plate first, and every well to its end.
        for job_id, first in ((conversion, "plate"), (run, "begin")):
            drawn = [json.loads(line) for line in next(tmp_path.rglob(f"jobs/{job_id}/events.jsonl")).read_text().splitlines()]
            assert drawn[0][1] == first and len({what[0] for _at, kind, what in drawn if kind in ("well", "well_stage")}) == len(painted.WELLS)
        kept = agent.do("job_status", job_id=run)["result"]["node_kept"]
        assert kept["job_id"] is None and "did not get it to the scheduler" in kept["note"]
        counts = _the_counts_are_the_painted_ones(plate, dest / "out")

        opened = _open(agent, plate, agent.do("job_status", job_id=run)["result"]["folder_to_open"])
        groups = _save_the_groups(agent, data, dest / "out")
        last = opened["timepoints_h"][-1]
        saved = _save_both(agent, {"Exceedance test of Compound X": _test_for_responders(agent, plate, counts, groups, last),
                                   "Cells per nanowell at 24 h": _draw_the_beeswarms(agent, plate, groups, last)})
        _write_the_report(agent, saved, data / "report.pdf")
        assert len(agent.asked) == asked, "nothing after the two approvals needs the person"

    assert _hashes(plate.files) == raw and _hashes((dest / "in").glob("*.zip")) == images
