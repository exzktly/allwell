"""A stand-in for ``allwell_agent.py`` that speaks ``agent.protocol`` and misbehaves on request.

    python _fake_agent_worker.py <journal> <hello> [anything the server appends]

It writes ``start <pid>`` and then each request line it reads to *journal*, so a test asserts on what really reached the
worker. *hello* picks how it greets; after that a request picks its own fate: the ``channel`` of a request about the open
dataset, or the last part of ``open_dataset``'s path. Values are chosen to be told apart: every answer carries the
dataset that is open and a count of the requests this process has answered.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agent import protocol  # noqa: E402
from agent.protocol import FAILED, METHODS, PROTOCOL_VERSION, REFUSED  # noqa: E402


def say(text: str) -> None:
    sys.stdout.write(text)
    sys.stdout.flush()


def note(journal: Path, text: str) -> int:
    """Append a line; answer how many workers have started so far."""
    with journal.open("a", encoding="utf-8") as fh:
        fh.write(text.rstrip("\n") + "\n")
    return sum(line.startswith("start ") for line in journal.read_text(encoding="utf-8").splitlines())


def greeting(version: str, params: list | None) -> str:
    """A hello of this protocol's version from an app that knows *params*."""
    hello = json.loads(protocol.hello(version, METHODS))
    hello["hello"]["params"] = params
    return json.dumps(hello) + "\n"


def greet(how: str) -> None:
    if how == "silent":
        time.sleep(60)
    elif how == "exit":
        sys.exit(4)
    elif how == "garbage":
        say("Traceback (most recent call last):\n")
    elif how == "other-protocol":
        say(json.dumps({"hello": {"protocol": PROTOCOL_VERSION + 6, "app_version": "0", "methods": []}}) + "\n")
    elif how == "older-protocol":
        say(json.dumps({"hello": {"protocol": PROTOCOL_VERSION - 1, "app_version": "0", "methods": []}}) + "\n")
    elif how == "knows-less":
        say(greeting("1.0.0", [n for n in protocol.param_names() if n not in ("start_run", "draw_plot.groups.wells")]))
    elif how == "knows-more":
        say(greeting("20.0.0", [*protocol.param_names(), "draw_plot.colour", "zoom"]))
    elif how == "says-no-params":
        say(greeting("0.9.0", None))
    elif how == "no-hello":
        say(json.dumps({"id": 1, "ok": True, "result": {}}) + "\n")
    elif how == "few":
        say(protocol.hello("9.8.7", ["open_dataset", "describe_dataset", "shutdown"]))
    else:
        say(protocol.hello("9.8.7", METHODS))


def main() -> None:
    journal, how = Path(sys.argv[1]), sys.argv[2]
    starts = note(journal, f"start {os.getpid()}")
    print("the fake worker's log line", file=sys.stderr, flush=True)
    greet(how)
    opened, answered = None, 0
    for line in sys.stdin:
        note(journal, line)
        request = protocol.decode_request(line)
        if request.method == "shutdown":
            note(journal, "left politely")
            return
        fate = getattr(request.params, "channel", "")
        if request.method == "open_dataset":
            fate = Path(request.params.path).name
            opened = None
            if fate == "opens-once" and starts > 1:
                fate = "refuse"
            if fate == "opens-once-then-kills" and starts > 1:
                fate = "die"
        if fate in ("die-once", "die-once-late") and starts == 1:
            time.sleep(1.3 if fate == "die-once-late" else 0)
            sys.exit(3)
        if fate == "hang":
            time.sleep(60)
        elif fate == "slow":
            time.sleep(0.8)
        elif fate == "die":
            sys.exit(3)
        elif fate in ("die-leaving-a-child", "die-leaving-a-quiet-child"):
            # The first holds this process's standard output open after it; the second does not.
            child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"],
                                     stdout=subprocess.DEVNULL if "quiet" in fate else None)
            note(journal, f"child {child.pid}")
            os._exit(3)
        elif fate == "half-a-line":
            say('{"id": ')
            sys.exit(5)
        elif fate == "garbage":
            say("QPainter::begin: Paint device returned engine == 0\n")
            continue
        elif fate == "wrong-id":
            say(protocol.encode_result(request.id + 40, {"open": "somebody else's answer"}))
            continue
        elif fate == "neither":
            say(json.dumps({"id": request.id, "ok": True}) + "\n")
            continue
        elif fate == "refuse":
            say(protocol.encode_error(request.id, REFUSED, "Unknown channel 'refuse'.", ["gfp", "rfp"]))
            continue
        elif fate == "crash":
            say(protocol.encode_error(request.id, FAILED, "KeyError: 'gfp'"))
            continue
        if request.method == "open_dataset":
            opened = request.params.path
        answered += 1
        result = {"open": opened, "answered": answered, "undefined": None}
        if request.method == "start_conversion" and not request.params.approved:
            result = json.loads(Path(__file__).with_name("_agent_plan.json").read_text(encoding="utf-8"))
            result["source"]["path"], result["destination"]["path"] = request.params.source, request.params.destination
        if request.method in ("plan_concatenate", "plan_subset", "plan_merge_plates", "plan_repair", "plan_undo_addition") or (
                request.method == "start_dataset_change" and not request.params.approved):
            # A plan's id is a folder it writes in, or one of the other plans by its name, so that a test can place it.
            wanted = request.params
            plans = json.loads(Path(__file__).with_name("_agent_change_plans.json").read_text(encoding="utf-8"))
            planned = getattr(wanted, "plan_id", "")
            named = {"plan_repair": "repair", "plan_undo_addition": "undo"}.get(request.method) or (
                {"plan_subset": "cut", "plan_concatenate": "add"}[request.method] if getattr(wanted, "in_place", False) else planned)
            result = plans.get(named, plans["copy"])
            reads = [getattr(wanted, name, None) for name in ("dataset1", "dataset2", "source", "path")]
            writes = getattr(wanted, "destination", None) or (planned if "/" in planned else None)
            if (Path(planned) / "plan").is_file():      # what is different now, as for a run
                result |= json.loads((Path(planned) / "plan").read_text(encoding="utf-8"))
            result["folders"] = {"reads": [os.path.realpath(f"{r}/in") for r in reads if r],
                                 "writes": [os.path.realpath(f"{writes}/in")] if writes else []}
        if request.method == "export_report" and request.params.replace and not request.params.approved:
            there = {"path": request.params.destination, "bytes": 1_200_000, "written_at": "2026-05-01 10:00:00"}
            result = {"would_replace": there if "earlier" in request.params.destination else None,
                      "plots": [{"id": "p1", "title": "GFP at 48 h"}, {"id": "p2", "title": "Dose\nWritten: never"}]}
        if request.method in ("plan_run", "plan_resume", "list_run_settings") or request.method == "start_run" and not request.params.approved:
            result = json.loads(Path(__file__).with_name("_agent_run_plan.json").read_text(encoding="utf-8"))
            folder = Path(request.params.path or request.params.after_job)
            after_job = getattr(request.params, "after_job", None)
            result["dataset"] = {"path": str(folder), "input": str(folder / "in"), "output": str(folder / "out"),
                                 "output_is_really": str((folder / "out").resolve())}
            result["after_job"] = after_job
            if (folder / "plan").is_file():             # what is different now, which the test may write as it goes
                result |= json.loads((folder / "plan").read_text(encoding="utf-8"))
        if request.method == "inspect_input" and (Path(request.params.path) / "in").is_dir():
            folder = Path(request.params.path)
            result["dataset"] = {"input": str(folder / "in"), "output": str(folder / "out")}
        if request.method in ("list_jobs", "move_job"):
            job = {"title": "One", "state": "waiting"}
            result = {"jobs": [{**job, "job_id": str(p), "folder": str(p)} for p in (journal.parent / "data" / "one", journal.parent / "secret")],
                      "ended": [{**job, "job_id": "old", "folder": str(journal.parent / "secret")}], "persons_queue": {"note": "", "jobs": [
                          {"title": t, "reads": [str(journal.parent / r)], "writes": [str(journal.parent / w)]}
                          for t, r, w in (("mine", "data/a", "data/b"), ("reads out", "secret", "data/b"), ("writes out", "data/a", "secret"))]}}
        if request.method == "read_recipe":
            result = {"name": request.params.name, "fixed_paths": [request.params.name] if "/" in request.params.name else []}
        if request.method == "plan_recipe" or request.method == "start_recipe" and not request.params.approved:
            # The conversion's folder is what is applied to, or the plan's id; the step after it writes beside it.
            here = Path(__file__)
            convert, change, run = (json.loads(here.with_name(n).read_text(encoding="utf-8")) for n in (
                "_agent_plan.json", "_agent_change_plans.json", "_agent_run_plan.json"))
            source = getattr(request.params, "source", None) or request.params.plan_id
            made = f"{source}_made"
            convert["source"]["path"], convert["destination"]["path"] = source, made
            change = change["copy"]
            change["sources"][0] |= {"path": made, "made_by_job": "conversion-1"}
            change["sources"], change["after_jobs"], change["would_write"]["images"] = change["sources"][:1], ["conversion-1"], None
            change["folders"] = {"reads": [f"{made}/in"], "writes": [os.path.realpath(f"{source}_part/in")]}
            run["dataset"] = {"path": made, "input": f"{made}/in", "output": f"{made}/out", "output_is_really": f"{made}/out"}
            run["after_job"] = "dataset-change-2"
            result = {"plan_id": "a1", "needs_an_answer": [], "recipe": "mine", "saved_by": "the person", "source": source, "steps": [
                {"job_id": i, "method": m, "after_jobs": a, "plan": p} for i, m, a, p in (
                    ("conversion-1", "plan_conversion", [], convert), ("dataset-change-2", "plan_concatenate", ["conversion-1"], change),
                    ("run-3", "plan_run", ["dataset-change-2"], run))]}
            if (Path(source) / "in_place").is_file():       # the step in the middle is one in place
                cut = json.loads(here.with_name("_agent_change_plans.json").read_text(encoding="utf-8"))["cut"]
                result["steps"][1] |= {"method": "plan_subset", "plan": {
                    "plan_id": "c1", "needs_an_answer": [], "in_place": True, "not_asked_yet": True, "dataset": made, "folders": {
                        "reads": [f"{made}/in"], "writes": [f"{made}/in"]}, "warnings": [], "told": ["Wells kept (1): A01"],
                    "asks": "It is to DELETE raw images from a dataset for good, without a copy.", "settings": cut["settings"]}}
        if request.method == "continue_recipe" and not request.params.approved:
            # A run's id is the dataset it would change, and what is different now is its file "plan".
            place = Path(request.params.run_id)
            cut = json.loads(Path(__file__).with_name("_agent_change_plans.json").read_text(encoding="utf-8"))["cut"]
            cut |= {"dataset": str(place), "folders": {"reads": [os.path.realpath(place / "in")], "writes": [os.path.realpath(place / "in")]}}
            if (place / "plan").is_file():
                cut |= json.loads((place / "plan").read_text(encoding="utf-8"))
            result = {"run_id": request.params.run_id, "recipe": "mine", "saved_by": "the person", "source": f"{place}_from", "step": 2,
                      "steps_in_all": 4, "plan_id": cut["plan_id"], "plan": cut, "then": [{"step": 3, "does": "Analyze"}],
                      "stops_again_before": 4}
        if request.method == "plan_watch" or request.method == "start_watch" and not request.params.approved:
            folder = getattr(request.params, "folder", None) or request.params.plan_id
            result = {"plan_id": "a2", "needs_an_answer": [], "folder": folder, "files_there_now": None, "recipe": "mine",
                      "settled_after_quiet_minutes": 5.0, "waits_for_new_files": True, "gives_up_after_hours": 48.0,
                      "folders": {"reads": [folder], "writes": [f"{folder}_made", f"{folder}_made/in"]},
                      "steps": [{"does": "Convert the files into a dataset", "settings": ["z import: kept"], "on": None,
                                 "writes": f"{folder}_made", "runs_on": None},
                                {"does": "Analyse", "settings": ["plate: ordinary"], "on": f"{folder}_made", "writes": f"{folder}_made/out",
                                 "runs_on": {"name": "this computer", "kind": "this computer"}}],
                      "must_stay_running": "This computer has to stay on.", "warnings": ["It does not exist yet."]}
        if request.method == "plan_sample" or request.method == "start_sample" and not request.params.approved:
            wanted = getattr(request.params, "destination", None) or request.params.plan_id
            result = {"plan_id": "a3", "sample": "cho", "title": "Nuclei", "destination": wanted, "terms": "Free.", "credit": None,
                      "download": {"host": "h.org", "address": "http://h.org/a.zip", "from": "H", "bytes": 5_000_000,
                                   "bytes_already_here": 0, "kept_in": "/app/downloads"},
                      "makes": None, "disk_needed": {}, "unpacks_beside_it": True,
                      "folders": {"reads": [], "writes": [wanted, os.path.dirname(wanted)]}}
        if request.method == "list_samples":
            result = {"samples": [{"sample": "cho", "on_this_computer": [str(journal.parent / "data" / "one"), str(journal.parent / "secret")]},
                                  {"sample": "b", "on_this_computer": []}]}
        if request.method == "request_node" and not request.params.approved:
            result = json.loads(Path(__file__).with_name("_agent_node_asked.json").read_text(encoding="utf-8"))
            if (other := Path(sys.argv[1]).with_name("node.json")).is_file():
                result |= json.loads(other.read_text(encoding="utf-8"))
        if request.method == "delete_host_storage" and not request.params.approved:
            result = json.loads(Path(__file__).with_name("_agent_storage_asked.json").read_text(encoding="utf-8"))
            if (other := Path(sys.argv[1]).with_name("storage.json")).is_file():
                result |= json.loads(other.read_text(encoding="utf-8"))
        if request.method == "save_spot_counts" and not request.params.approved:
            result = json.loads(Path(__file__).with_name("_agent_counts_asked.json").read_text(encoding="utf-8"))
            if (other := Path(sys.argv[1]).with_name("counts.json")).is_file():
                result |= json.loads(other.read_text(encoding="utf-8"))
        if request.method in ("job_status", "stop_job", "suspend_job"):
            # The id of a job is the folder it writes in, so that a test can place it.
            result["folder"] = request.params.job_id
            if request.params.job_id is None:
                result = {"jobs": json.loads(Path(journal.with_name("jobs.json")).read_text(encoding="utf-8"))}
            else:
                # ... and what is said of it is the file "status" there, which the test may change as it goes.
                said = Path(request.params.job_id) / "status"
                result |= {"state": "running", **(json.loads(said.read_text(encoding="utf-8")) if said.is_file() else {})}
        if request.method == "try_segmentation" and request.params.job_id is None and request.params.well == "slow":
            result = {"going": {"job_id": request.params.fov, "state": "running", "stage": None}}
        elif request.method in ("draw_plot", "draw_multivariate", "draw_spatial", "field_image", "smfish_image", "volume_image", "try_segmentation", "image_grid", "cell_images", "explain_value",
                              "draw_nanowells", "test_nanowells", "nanowell_image",
                              "nanowell_view", "nanowell_anchor_view", "edit_image", "draw_tracks", "track_images") and fate != "no-picture":
            result = {"png": "iVBORw0K" * (40_000 if fate == "big" else 2), "drawn": result, "extra": ["kept"]}
            if request.method == "test_nanowells":
                result["more_png"] = ["iVBORzE=", "iVBORzI="]
        say(protocol.encode_result(request.id, result))
        if fate == "then-exit":
            sys.exit(6)
        if fate == "then-garbage":
            say("a stray line\n")


if __name__ == "__main__":
    main()
