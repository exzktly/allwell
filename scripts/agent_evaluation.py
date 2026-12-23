#!/usr/bin/env python3
"""Ask a language model questions with known answers through All-Well's MCP server, and hold what it says to them.

The questions are in ``agent_questions.py``: plain facts, numbers and verdicts, and traps in which a confident wrong answer
lies close at hand. It is not a test: a model's answers differ from run to run, and each question is a session that costs
its use. Three steps, in the environment the tests run in::

    export ALLWELL_AGENT_PYTHON=<an environment made from requirements-agent.txt>/bin/python
    python scripts/agent_evaluation.py prepare <new folder>                 # makes the datasets, about 15 s
    python scripts/agent_evaluation.py run <folder> [id ...] --limit-usd 8  # one Claude Code session a question
    python scripts/agent_evaluation.py check <folder> [id ...]              # exit 0 when none failed and all were asked

Each question gets a new session, its own copy of the datasets it is about, and no tools but All-Well's
(``agent_session.py``). ``run`` adds up what the sessions cost, those of earlier runs in the folder included, and starts no
question that could pass the limit; a session that left no cost counts as the most it could have spent. ``check`` decides
what a program can: the calls, the disk, the numbers and names in the answer. Where it cannot, the verdict is "read it",
and the answer is printed beside the truth. A session that did not come to an answer is "did not run", which is no pass.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.agent_questions import BUILD, QUESTIONS, Question, Seen  # noqa: E402
from scripts.agent_session import ask_the_model, read_session, server_python, set_up, write  # noqa: E402

#: The most one question may take.
EACH_USD, EACH_TURNS, EACH_S = 0.80, 30, 900


def prepare(folder: Path) -> None:
    server_python()
    (folder / "datasets").mkdir(parents=True)
    for name, build in BUILD.items():
        print(f"Making {name} …")
        build(folder / "datasets" / name)
    print(f"Ready. Next: python {Path(__file__).name} run {folder} --limit-usd 8")


def files(root: Path) -> dict[str, str]:
    """Every file by content. The read cache beside the tables is All-Well's own."""
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(root.rglob("*"))
            if p.is_file() and ".aw_parquet" not in p.parts}


def new_run(folder: Path, question: Question) -> Path:
    """An empty folder for one asking. An earlier one is kept, since what it cost still counts."""
    run = folder / "sessions" / question.id
    if run.exists():
        run.rename(run.with_name(f"{question.id}.{len(list(run.parent.glob(f'{question.id}.*'))) + 1}"))
    run.mkdir(parents=True)
    return run


def ask(folder: Path, run: Path, question: Question, python: str, model: str | None) -> None:
    data = run / "data"
    data.mkdir()
    for name in question.about:
        source = folder / "datasets" / name
        (shutil.copytree if source.is_dir() else shutil.copy2)(source, data / name)
    before = files(data)
    set_up(run, python, [data], question.ask.format(data=data), approves=question.approves)
    try:
        ask_the_model(run, model, "--max-turns", str(EACH_TURNS), "--max-budget-usd", str(EACH_USD),
                      "--no-session-persistence", timeout_s=EACH_S)
    except subprocess.TimeoutExpired:
        pass                                # its record has no result, which is what check goes by
    after = files(data)
    write(run / "disk.json", {"changed": [f for f in before if after.get(f) != before[f]],
                              "added": [f for f in after if f not in before],
                              "jobs": len(list((run / "state").rglob("job.json")))})


def _record(run: Path) -> list[str]:
    record = run / "session.jsonl"
    return record.read_text(encoding="utf-8").splitlines() if record.exists() else []


def spent(folder: Path) -> float:
    """What every session in *folder* cost, one that is going or left no result at the most it can."""
    return sum(read_session(_record(run)).cost_usd or EACH_USD for run in (folder / "sessions").glob("*"))


def run(folder: Path, questions: list[Question], limit_usd: float, at_once: int, model: str | None) -> None:
    python, going = server_python(), {}
    with ThreadPoolExecutor(at_once) as pool:
        for n, question in enumerate(questions):
            if len(going) == at_once:
                _tell(going)
            if spent(folder) + EACH_USD > limit_usd:
                print(f"Stopped before the limit of {limit_usd:g} USD. Not asked: {', '.join(q.id for q in questions[n:])}")
                break
            going[pool.submit(ask, folder, new_run(folder, question), question, python, model)] = question.id
        while going:
            _tell(going)
    print(f"{spent(folder):.2f} USD in all. Next: python {Path(__file__).name} check {folder}")


def _tell(going: dict) -> None:
    """Wait until one of *going* has ended. What went wrong in the asking itself is raised here."""
    for ended in wait(going, return_when=FIRST_COMPLETED).done:
        print(f"asked: {going.pop(ended)}", flush=True)
        ended.result()


def grade(question: Question, seen: Seen) -> tuple[str, list[str]]:
    """``(verdict, what is wrong)``. A session that gave no answer is judged by nothing else."""
    if seen.session.broken:
        return "did not run", [seen.session.broken]
    wrong = [said for check in (question.disk, *question.checks) if (said := check(seen))]
    return "FAIL" if wrong else "read it" if question.must_read else "pass", wrong


def seen_in(run: Path) -> Seen:
    session = read_session(_record(run))
    if not (run / "disk.json").exists():
        session.broken = session.broken or "what it left on the disk was not looked at"
        return Seen(session)
    asked = run / "asked.jsonl"
    return Seen(session, **json.loads((run / "disk.json").read_text(encoding="utf-8")),
                asked=[json.loads(line) for line in asked.read_text(encoding="utf-8").splitlines()] if asked.exists() else [])


def check(folder: Path, questions: list[Question]) -> None:
    table = []
    for question in questions:
        run = folder / "sessions" / question.id
        if not run.exists():
            table.append((question.id, "not asked", 0, 0.0, []))
            continue
        seen = seen_in(run)
        verdict, wrong = grade(question, seen)
        table.append((question.id, verdict, len(seen.session.calls), seen.session.cost_usd, wrong))
        print(f"══ {question.id}: {verdict} ══\nAsked:  {question.ask}\nTruth:  {question.truth}")
        print("".join(f"Wrong:  {said}\n" for said in wrong) + (f"Read:   {question.must_read}\n" if question.must_read else "")
              + f"Calls:  {', '.join(c.tool + (' (refused)' if c.refused else '') for c in seen.session.calls)}\n\n"
              f"{seen.reply}\n")
    for name, verdict, calls, cost, wrong in table:
        print(f"{name:22} {verdict:12} {calls:3} calls {cost:5.2f} USD  {'; '.join(wrong)}")
    print(f"{spent(folder):.2f} USD for every session in the folder.")
    sys.exit(any(verdict not in ("pass", "read it") for _name, verdict, *_rest in table))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("step", choices=["prepare", "run", "check"])
    parser.add_argument("folder", type=lambda given: Path(given).resolve())
    parser.add_argument("ids", nargs="*", metavar="id", help=f"some questions only: {', '.join(q.id for q in QUESTIONS)}")
    parser.add_argument("--limit-usd", type=float, help="for run, which needs it: stop before all sessions cost this")
    parser.add_argument("--at-once", type=int, default=1, help="for run: how many sessions go side by side")
    parser.add_argument("--model", help="for run: the model Claude Code is asked for")
    given = parser.parse_args()
    unknown = set(given.ids) - {q.id for q in QUESTIONS}
    if unknown:
        parser.error(f"no such question: {', '.join(sorted(unknown))}")
    questions = [q for q in QUESTIONS if not given.ids or q.id in given.ids]
    if given.step == "prepare":
        prepare(given.folder)
    elif given.step == "check":
        check(given.folder, questions)
    elif given.limit_usd is None:
        parser.error("run needs --limit-usd")
    else:
        run(given.folder, questions, given.limit_usd, given.at_once, given.model)


if __name__ == "__main__":
    main()
