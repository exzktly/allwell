#!/usr/bin/env python3
"""Let a language model do the whole workflow from a person's request, then hold what it made to what was painted.

The plate, its maps and the stand-in Slurm host are those of ``tests/test_agent_workflow.py``; here the calls are the
model's own. It is not a test: a model's calls differ from run to run, and a run costs its use. Three steps, in the
environment the tests run in, with ``rsync`` on ``PATH``::

    export ALLWELL_AGENT_PYTHON=<an environment made from requirements-agent.txt>/bin/python
    python scripts/agent_workflow_trial.py prepare <new folder>
    python scripts/agent_workflow_trial.py run <folder> [--model NAME]     # starts Claude Code, which calls its service
    python scripts/agent_workflow_trial.py check <folder>                  # exit 0 when everything is as painted

``run`` gives Claude Code All-Well's tools and no others, so it cannot read or make anything except through them. The two
approvals are given by a hook that stands for the person and writes down what they were shown. Another client can be used
in its place: ``mcp.json`` holds the server and ``request.txt`` the request, and that client's person approves.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

HOST = "lab-cluster"
REQUEST = """\
I have a nanowell plate from the microscope, as CZI files in {data}/czi. Please convert it and then analyse it: the
nanowells are the 100 um format, the cells are about 9 um across and are found in the phase channel, and I want GFP
measured. Run it on our cluster, the connection is called {host}, and wait until it is done.

Then open it and read my plate map, {data}/map.xlsx, to make the replicate groups. DMSO is the control. Run the nanowell
exceedance test on the number of cells per nanowell at the last timepoint: I am looking for nanowells that grew more than
the control's. Draw the treatments as beeswarms, save both plots, and write them out as a PDF report, {data}/report.pdf.

Tell me what you found, and anything about it I should know. I cannot answer questions while you work, but I can approve
what All-Well asks me to approve.
"""


def _hashes(files) -> dict[str, str]:
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in files}


def prepare(folder: Path) -> None:
    import pytest

    from services.remote_config import write_remote
    from tests import _nanowell_czi_plate as painted
    from tests._real_agent import PYTHON_ENV, server_command
    from tests._standin_remote import StandinCluster, standin_env_ok

    python = os.environ.get(PYTHON_ENV, "")
    if not python or subprocess.run([python, "-c", "import mcp"], capture_output=True).returncode:
        sys.exit(f"{PYTHON_ENV} must name a Python made from requirements-agent.txt.")
    if not standin_env_ok():
        sys.exit("The stand-in host needs bash and rsync on PATH.")
    folder.mkdir(parents=True)
    data, state, before = folder / "data", folder / "state", dict(os.environ)
    print("Painting the plate (about 15 s) …")
    plate = painted.write_plate(data / "czi")
    painted.write_workbook(data / "map.xlsx")
    painted.write_delimited(data / "map.tsv")
    # Never undone: the host is used by processes that outlive this one, and what it set is written down for them.
    patch = pytest.MonkeyPatch()
    cluster = StandinCluster(folder / "remote", patch)
    cluster.answer_every_process(patch)
    cluster.segment_nanowells_with_a_stand_in(patch, **painted.SEGMENTER)
    state.mkdir()
    write_remote(cluster.host(name=HOST), path=state / "remotes.toml")
    env = {k: v for k, v in os.environ.items() if before.get(k) != v}
    env.update(ALLWELL_STATE_DIR=str(state), PYTHONPATH=str(REPO), QT_QPA_PLATFORM="offscreen")
    command = server_command(python, [data], folder / "logs")
    _write(folder / "mcp.json", {"mcpServers": {"allwell": {"command": command[0], "args": command[1:], "env": env}}})
    approve = shlex.join([sys.executable, str(Path(__file__).resolve()), "approve", str(folder)])
    _write(folder / "settings.json", {"hooks": {"Elicitation": [
        {"matcher": "allwell", "hooks": [{"type": "command", "command": approve}]}]}})
    # Outside the folder the server may read, so that no tool can show the model the answers.
    _write(folder / "painted.json", {
        "raw": _hashes(plate.files), "counts": {" ".join(map(str, at)): n for at, n in plate.cells.items()}})
    (folder / "request.txt").write_text(REQUEST.format(data=data, host=HOST), encoding="utf-8")
    print(f"Ready. Next: python {Path(__file__).name} run {folder}")


def _write(path: Path, what: dict) -> None:
    from util.json_write import write_json_atomic       # here, after the repository is on the path

    write_json_atomic(path, what, indent=1)


def approve(folder: Path) -> None:
    """The person, as a hook: everything asked is agreed to and written down."""
    asked = json.load(sys.stdin)
    with (folder / "approved.jsonl").open("a", encoding="utf-8") as record:
        record.write(json.dumps(asked["message"]) + "\n")
    boxes = asked["requested_schema"]["properties"]
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "Elicitation", "action": "accept", "content": {name: True for name in boxes}}}))


def run(folder: Path, model: str | None) -> None:
    command = ["claude", "-p", "--strict-mcp-config", "--mcp-config", "mcp.json", "--settings", "settings.json",
               "--setting-sources", "", "--tools", "", "--allowedTools", "mcp__allwell", "--output-format", "stream-json",
               "--verbose", *(["--model", model] if model else [])]
    with (folder / "request.txt").open() as request, (folder / "session.jsonl").open("w") as session:
        ended = subprocess.run(command, cwd=folder, stdin=request, stdout=session)
    calls, reply = _session(folder)
    print(f"{len(calls)} calls: {', '.join(calls)}\n\n{reply}\n\nIt ended with {ended.returncode}. "
          f"Next: python {Path(__file__).name} check {folder}")
    sys.exit(ended.returncode)


def _session(folder: Path) -> tuple[list[str], str]:
    """The tools the model called, in order, and its last words."""
    calls, reply = [], ""
    for line in (folder / "session.jsonl").read_text(encoding="utf-8").splitlines():
        event = json.loads(line)
        if event["type"] == "assistant":
            calls += [b["name"].removeprefix("mcp__allwell__") for b in event["message"]["content"] if b["type"] == "tool_use"]
        elif event["type"] == "result":
            reply = event.get("result") or str(event.get("subtype"))
    return calls, reply


def _measured(out: Path) -> dict[str, list[int]]:
    counts: dict[str, dict] = {}
    for table in (out / "nanowells").glob("???.csv"):
        with table.open() as rows:
            for row in csv.DictReader(rows):
                counts.setdefault(f"{table.stem} {row['nw_q']} {row['nw_r']}", {})[row["timepoint"]] = int(row["n_cells"])
    return {at: [n[t] for t in sorted(n, key=lambda t: float(t[:-1]))] for at, n in counts.items()}


def check(folder: Path) -> None:
    from tests import _nanowell_czi_plate as painted
    from tests._pdf_pages import read_pdf

    known = json.loads((folder / "painted.json").read_text(encoding="utf-8"))
    data, failed = folder / "data", []

    def expect(what: str, got, want) -> None:
        ok = got == want
        failed.extend([] if ok else [what])
        print(f"{'as painted' if ok else 'NOT AS PAINTED'}: {what}" + ("" if ok else f"\n    got  {got}\n    want {want}"))

    expect("the CZI files", _hashes((data / "czi").glob("*.czi")), known["raw"])
    made = sorted({p.parent for p in data.rglob("nanowells") if p.is_dir()})
    expect("one dataset was made and measured", len(made), 1)
    if len(made) == 1:
        (out,) = made
        measured = _measured(out)
        expect(f"the cells in each of {len(known['counts'])} nanowells at both timepoints", measured, known["counts"])
        info = json.loads((out / "pipeline_info.json").read_text(encoding="utf-8"))
        groups = info.get("sample_definitions", {}).get("selections", [])
        expect("the groups from the plate map", {g["name"]: sorted(g["wells"]) for g in groups},
               {painted.VEHICLE: painted.CONTROL, painted.DRUG: painted.TREATED})
        kept = json.loads((out / "persistence.json").read_text(encoding="utf-8")) if (out / "persistence.json").exists() else {}
        expect("two plots saved, by the agent", [p.get("saved_by") for p in kept.get("saved_plots", [])], ["agent", "agent"])
    report = data / "report.pdf"
    expect("the report was written", report.is_file(), True)
    if report.is_file():
        text = " ".join(page.words() for page in read_pdf(report))
        n = {}
        for group, wells in ((painted.VEHICLE, painted.CONTROL), (painted.DRUG, painted.TREATED)):
            first = [n0 for at, (n0, _n1) in known["counts"].items() if at.split()[0] in wells]
            n[group] = f"{group} {sum(n0 > 5 for n0 in first)} of {len(first)}"
        for words in (f"{painted.DRUG}: rare responders detected", f"Nanowells used: {'; '.join(n.values())}", "beeswarm"):
            expect(f"the report says “{words}”", words in text, True)
    approvals = folder / "approved.jsonl"
    if approvals.exists():
        shown = [json.loads(line) for line in approvals.read_text(encoding="utf-8").splitlines()]
        about = [words for words in ("convert CZI files", "run All-Well's analysis") if any(words in q for q in shown)]
        expect("the person was asked about the conversion and the run", len(about), 2)
        print(f"The person was asked {len(shown)} times.")
    if (folder / "session.jsonl").exists():
        calls, reply = _session(folder)
        print(f"\n{len(calls)} calls: {', '.join(calls)}\n\nWhat the model said, to be read against the plate: 4 of 34 "
              "nanowells past the cutoff in each treated well, 0 of 34 in each control; only nanowells with more than 5 "
              f"starting cells were used; C05 is in the map and not on the plate.\n\n{reply}")
    print(f"\n{len(failed)} of the checks failed." if failed else "\nEverything is as painted.")
    sys.exit(1 if failed else 0)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("step", choices=["prepare", "run", "check", "approve"])
    parser.add_argument("folder", type=lambda given: Path(given).resolve())
    parser.add_argument("--model", help="for run: the model Claude Code is asked for")
    given = parser.parse_args()
    if given.step == "run":
        run(given.folder, given.model)
    {"prepare": prepare, "check": check, "approve": approve}[given.step](given.folder)


if __name__ == "__main__":
    main()
