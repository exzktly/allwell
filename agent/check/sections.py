"""What each section of the check looks at. Every question goes to the app through the request an agent would make.

A section is a function of ``(look, given)``: *look* is the :class:`~agent.check.report.Section` it says things to, and
*given* what the person named on the command line. Each runs in a process of its own (``agent/check/run.py``).
"""

from __future__ import annotations

import contextlib
import dataclasses
import json
import os
import platform
import subprocess
import sys
import time
from collections.abc import Callable
from importlib import metadata
from pathlib import Path

from agent.check import pictures
from agent.check.report import Item, Section
from agent.check.scrub import Plain, words_of_the_source
from agent.protocol import (
    ConversionSettings, JobStatus, NanowellAnchorView, OpenDataset, PlanConversion, PlanRun, ReadPlateMap, Refused,
    RunErrors, RunSettings, StartConversion, StartRun, StopJob, TestConnection, ValidateDataset, jsonable, need)
from util.bounded_run import run_bounded
from util.foreign_python import no_window_kwargs

REPO = Path(__file__).resolve().parents[2]
#: The packages whose versions decide what a run or a figure gives.
PACKAGES = ("numpy", "pandas", "scipy", "scikit-image", "tifffile", "pyarrow", "matplotlib", "PySide6", "openpyxl", "torch", "cellpose",
            "tensorflow", "stardist", "csbdeep")
_TORCH = """
import json
import cellpose, torch
there = torch.cuda.is_available()
print(json.dumps({"gpu": torch.cuda.get_device_name(0) if there else None, "cuda": torch.version.cuda,
                  "gpu_memory_gb": round(torch.cuda.get_device_properties(0).total_memory / 1e9, 1) if there else None,
                  "mps": bool(getattr(torch.backends, "mps", None) and torch.backends.mps.is_available())}))
"""
_STARDIST = """
import json
import stardist.models, tensorflow
print(json.dumps({"gpus": len(tensorflow.config.list_physical_devices("GPU"))}))
"""
#: How long importing a segmenter may take, the first time from a cold disk.
_IMPORT_S = 240.0
#: The trial run's share of a plate.
TRIAL_WELLS, TRIAL_TIMEPOINTS = 1, 1
_LOOK_EVERY_S = 1.0
#: The most CZI files looked at one by one when the set was refused.
_ALONE = 50


@dataclasses.dataclass
class Given:
    """What the person named. *work* is the check's own folder, the only place any section writes in."""

    work: Path
    dataset: Path | None = None
    czi: Path | None = None
    plate_map: Path | None = None
    remote: str | None = None
    trial: bool = False
    pictures: bool = False
    #: ``--setting name=value``: answers to what a conversion or a run asks.
    settings: dict = dataclasses.field(default_factory=dict)


def _app():
    """The agent's worker, imported here: it is an entry point, and loads the app only when it is asked something."""
    import allwell_agent

    return allwell_agent


def _ask(worker, method: str, params) -> dict:
    how = _app().METHODS_HERE[method]
    return how(worker, params) if callable(how) else worker.ask(how, params)


# ── 1. the computer ──────────────────────────────────────────────────────────
def computer(look: Section, given: Given) -> None:
    look.expect("The app and its packages", "Cellpose and the graphics card", "StarDist", "Memory and disk", "Claude's connector")
    look.look("The app and its packages", _versions)
    look.look("Cellpose and the graphics card", _cellpose)
    look.look("StarDist", _stardist)
    look.look("Memory and disk", _room, given)
    look.look("Claude's connector", _connector, given, look)


def _versions(item: Item) -> None:
    from version import __version__

    found = {}
    for name in PACKAGES:
        try:
            found[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            found[name] = None
    commit = run_bounded(["git", "-C", str(REPO), "log", "-1", "--format=%H %cs"], capture_output=True, text=True, encoding="utf-8",
                         errors="replace", timeout=30, **no_window_kwargs()) if (REPO / ".git").exists() else None
    changed = commit is not None and bool(run_bounded(
        ["git", "-C", str(REPO), "status", "--porcelain", "--untracked-files=no"], capture_output=True, text=True, encoding="utf-8",
        errors="replace", timeout=60, **no_window_kwargs()).stdout.strip())
    missing = [name for name in PACKAGES[:9] if found[name] is None]
    item.judge(bool(missing), f"Not installed: {', '.join(missing)}." if missing else "All that the app itself needs is installed.",
               allwell=Plain(__version__), commit=Plain(commit.stdout.strip()) if commit and commit.returncode == 0 else None,
               source_changed_by_hand=changed, system=Plain(f"{platform.system()} {platform.release()} {platform.version()}"),
               machine=Plain(platform.machine()), python=Plain(platform.python_version()),
               packages=[{"package": Plain(name), "version": None if v is None else Plain(v)} for name, v in found.items()])


def _in_python(code: str) -> tuple[dict | None, str]:
    """What *code* prints as JSON in a Python of its own, so that a library that crashes takes nothing with it; or why not."""
    try:
        done = run_bounded([sys.executable, "-c", code], capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=_IMPORT_S, stdin=subprocess.DEVNULL, **no_window_kwargs())
    except subprocess.TimeoutExpired:
        return None, f"It had not loaded after {_IMPORT_S:g} s."
    if done.returncode == 0:
        return json.loads(done.stdout.strip().splitlines()[-1]), ""
    said = [line for line in done.stderr.strip().splitlines() if line.strip()]
    return None, said[-1] if said else f"Python ended with code {done.returncode} and said nothing."


def _cellpose(item: Item) -> None:
    found, why = _in_python(_TORCH)
    if found is None:
        return item.problem(f"Cellpose or Torch cannot be loaded: {why}")
    card = Plain(found["gpu"]) if found["gpu"] else None
    on = "on the graphics card" if card else "on Apple's graphics" if found["mps"] else "on the processor only, which is slow"
    item.ok(f"Cellpose loads and runs {on}.", gpu=card, cuda=found["cuda"] and Plain(found["cuda"]),
            gpu_memory_gb=found["gpu_memory_gb"], apple_gpu=found["mps"])


def _stardist(item: Item) -> None:
    found, why = _in_python(_STARDIST)
    if found is None:
        return item.problem(f"StarDist or TensorFlow cannot be loaded: {why}")
    item.ok("StarDist loads.", gpus_tensorflow_sees=found["gpus"])


def _room(item: Item, given: Given) -> None:
    from review.features.registry import build_feature_registry
    from util.disk_space import free_bytes

    def gb(n):
        return None if n is None else round(n / 1e9, 1)

    memory = build_feature_registry().query("agent.memory", None)
    free, room = gb(free_bytes(given.work)), gb(memory["available_bytes"])
    # Below these a run on a real plate is refused or killed.
    short = [what for what, n, least in (("free disk space", free, 10), ("free memory", room, 4)) if n is not None and n < least]
    item.judge(bool(short), f"Little {' and little '.join(short)}." if short else "There is room.", free_disk_gb=free,
               free_memory_gb=room, memory_gb=gb(memory["bytes"]), processors=os.cpu_count())


def _connector(item: Item, given: Given, look: Section) -> None:
    from agent.persons_files import app_folder
    from agent import connecting
    from util.state_dir import STATE_DIR_ENV

    # The person's own folder, not the one this process keeps its state in.
    python = connecting.python_in(app_folder() / "agent-env")
    if not python.is_file():
        return item.not_checked("The connector was not set up from this source: scripts/connect_claude.py makes its environment. "
                                "This is no fault if you do not use Claude with All-Well.")
    folder = given.work / "connector" / "allowed"
    folder.mkdir(parents=True, exist_ok=True)
    entry = connecting.entry_for(python, sys.executable, [folder])
    entry["env"][STATE_DIR_ENV] = str(given.work / "connector" / "state")
    try:
        tools = connecting.try_it(python, entry)
    except connecting.CannotConnect as why:
        return item.problem(str(why))
    item.ok(f"A client started the server, and it offers {tools} tools.", tools=tools)


# ── 2. CZI files ─────────────────────────────────────────────────────────────
def images(look: Section, given: Given) -> None:
    look.expect("Read the CZI files", *(["Convert one well", "Analyse it", "What the trial run found"] if given.trial else []))
    worker, kept = _app().Worker(), {}
    look.look("Read the CZI files", _plan, given, look, kept)
    if not given.trial:
        look.look("Convert and analyse a part", lambda item: item.not_checked("Asked for with --try-run."))
        return
    if "plan" not in kept:
        for name in ("Convert one well", "Analyse it", "What the trial run found"):
            look.look(name, lambda item: item.not_checked("The files could not be planned, so nothing was converted."))
        return
    look.look("Convert one well", _convert, worker, given, look, kept)
    look.look("Analyse it", _analyse, worker, given, look, kept)
    if "analysed" not in kept:
        look.look("What the trial run found", lambda item: item.not_checked("The trial run left no results to look at."))
        return
    look.look("What the trial run found", _complete, worker, kept["analysed"])
    opened = {}
    look.look("Open the trial run's results", _open, worker, kept["analysed"], look, opened)
    if (opened.get("dataset") or {}).get("nanowells"):
        look.look("The trial run's nanowell arrays", _arrays, worker)


def _settings_for(kind, given: Given, **more):
    """The settings of *kind* that the person gave with ``--setting``, and *more* in place of those the check decides."""
    names = {f.name for f in dataclasses.fields(kind)}
    return kind(**{**{k: v for k, v in given.settings.items() if k in names}, **more})


def _plan(item: Item, given: Given, look: Section, kept: dict) -> None:
    files = sorted(p for p in given.czi.iterdir() if p.suffix.lower() == ".czi")
    for n, path in enumerate(files, 1):
        look.scrub.hide_path(path, f"<CZI file {n}>")
    if not files:
        return item.problem("The folder holds no CZI file directly in it.")
    sizes = {"files": len(files), "gb": round(sum(p.stat().st_size for p in files) / 1e9, 2)}
    settings = _settings_for(ConversionSettings, given)
    dest = given.work / "plan only"
    try:
        answer = _app().METHODS_HERE["plan_conversion"](None, PlanConversion(str(given.czi), str(dest), settings))
    except Refused as why:
        return item.problem(f"The files cannot be converted together: {why}", **sizes, each_alone=_each_alone(files, dest, settings))
    found, kept["plan"] = answer["found"] or {}, answer
    look.scrub.may_say(*found.get("channels", ()))
    fields = found.get("fields_per_well") or {}
    numbers = {**sizes, "wells": found.get("wells"), "wells_named_by": found.get("wells_named_by"), "channels": found.get("channels"),
               "timepoints": found.get("timepoints"), "tiles_per_well": sorted(set(fields.values())), "z_planes": found.get("z_planes"),
               "image_px": found.get("image_px"), "metadata": found.get("metadata"), "warnings": answer["warnings"],
               "left_out": answer["left_out"], "would_write": answer.get("would_write") and {
                   k: answer["would_write"][k] for k in ("images", "about_bytes")}}
    if answer["needs_an_answer"]:
        kept.pop("plan")
        return item.not_checked("A person must say: " + _questions(answer), **numbers)
    item.judge(bool(answer["warnings"]), f"{len(files)} file(s) read as one plate of {len(found['wells'])} well(s)"
               + (", with warnings." if answer["warnings"] else "."), **numbers)


def _questions(answer: dict) -> str:
    return " ".join(f"{q['question']} (--setting {q['settings'][0]}=…, one of: {', '.join(map(str, q.get('options') or ['a value']))})"
                    for q in answer["needs_an_answer"])


def _each_alone(files: list[Path], dest: Path, settings: ConversionSettings) -> list[dict]:
    """Of a set that was refused, what each file is by itself."""
    out, alone = [], dataclasses.replace(settings, use_folder=False)
    for n, path in enumerate(files[:_ALONE], 1):
        try:
            found = _app().METHODS_HERE["plan_conversion"](None, PlanConversion(str(path), str(dest), alone))["found"] or {}
            out.append({"file": n, "read": True, **{k: found.get(k) for k in ("wells", "channels", "timepoints", "z_planes", "image_px")}})
        except Exception as why:
            out.append({"file": n, "read": False, "why": str(why)})
    return out + ([{"files_not_looked_at_alone": len(files) - _ALONE}] if len(files) > _ALONE else [])


def _follow(worker, look: Section, job_id: str) -> dict:
    """The job's status once it has ended, or once the section's time is up and it has been stopped."""
    said = None
    while (now := _ask(worker, "job_status", JobStatus(job_id)))["state"] in _live():
        if look.left() <= 30:
            _ask(worker, "stop_job", StopJob(job_id, force=True))
            raise TimeoutError("It had not ended when the section's time was up, and was stopped. --minutes gives it longer.")
        stage = (now["progress"] or {}).get("stage")
        if stage and stage != said:
            said = stage
            print(f"      {stage}", flush=True)
        time.sleep(_LOOK_EVERY_S)
    return now


def _live():
    from agent.jobs import LIVE

    return LIVE


def _convert(item: Item, worker, given: Given, look: Section, kept: dict) -> None:
    plan = kept["plan"]
    settings = _settings_for(ConversionSettings, given, well_subset=plan["found"]["wells"][:TRIAL_WELLS],
                             timepoint_subset=plan["found"]["timepoints"][:TRIAL_TIMEPOINTS])
    ask = {"source": str(given.czi), "destination": str(given.work / "trial run"), "settings": settings}
    planned = _ask(worker, "plan_conversion", PlanConversion(**ask))
    began = time.monotonic()
    ended = _follow(worker, look, _ask(worker, "start_conversion", StartConversion(
        **ask, plan_id=planned["plan_id"], approved=True))["job_id"])
    made = ended["result"] or {}
    if not made.get("folder_to_analyse"):
        return item.problem(f"The conversion ended as {ended['state']}: {ended['error']}")
    kept["converted"] = Path(made["folder_to_analyse"])
    item.judge(ended["state"] != "done" or bool(made["shortfall"]), f"It ended as {ended['state']}.",
               wells=made["wells"], timepoints=len(made["timepoints"]), images=made["images_written"], shortfall=made["shortfall"],
               took_s=round(time.monotonic() - began, 1))


def _analyse(item: Item, worker, given: Given, look: Section, kept: dict) -> None:
    if "converted" not in kept:
        return item.not_checked("There is no converted well to analyse.")
    here = _ask(worker, "list_run_targets", None)["targets"][0]["name"]
    settings = _settings_for(RunSettings, given)
    form = {k: v for k, v in given.settings.items() if k not in _names_of(ConversionSettings) | _names_of(RunSettings)}
    settings = dataclasses.replace(settings, other=form)
    ask = {"path": str(kept["converted"]), "settings": settings, "run_on": here}
    planned = _ask(worker, "plan_run", PlanRun(**ask))
    if planned["needs_an_answer"]:
        return item.not_checked("A person must say: " + _questions(planned))
    began = time.monotonic()
    ended = _follow(worker, look, _ask(worker, "start_run", StartRun(**ask, plan_id=planned["plan_id"], approved=True))["job_id"])
    made, took = ended["result"] or {}, round(time.monotonic() - began, 1)
    if made.get("wells_measured") or made.get("partial_wells"):
        kept["analysed"] = kept["converted"]
    item.judge(ended["state"] != "done", f"The analysis ended as {ended['state']} after {took:g} s."
               + (f" {ended['error']}" if ended["error"] else ""), took_s=took, wells_measured=made.get("wells_measured"),
               partial_wells=made.get("partial_wells"), failed_wells=made.get("failed_wells"), warnings=planned["warnings"],
               settings_in_force=[{"setting": s["name"], "value": s["value"], "from": s["from"]} for s in planned["settings_in_force"]],
               log_end=[] if ended["state"] == "done" else ended["log"][-15:])


def _names_of(kind) -> set[str]:
    return {f.name for f in dataclasses.fields(kind)}


# ── 3. an analysed dataset ───────────────────────────────────────────────────
def dataset(look: Section, given: Given) -> None:
    look.expect("Everything was measured", "What failed", "Open it")
    worker, kept = _app().Worker(), {}
    look.look("Everything was measured", _complete, worker, given.dataset)
    look.look("What failed", _failures, worker, given.dataset, look)
    look.look("Open it", _open, worker, given.dataset, look, kept)
    if "dataset" not in kept:
        return
    if kept["dataset"]["nanowells"]:
        look.look("Nanowell arrays", _arrays, worker)
    ctx = worker.app._ctx
    offered = ctx.features.query("agent.what_to_compare", ctx)
    plots = {kind: f"{kind}: is Claude's the app's" for kind in offered["plots"]}
    tests = {label: f"{label}: is Claude's the app's" for label in offered["tests"]}
    nano = {}
    if kept["dataset"]["nanowells"]:
        nano = {("view", v): f"Nanowells, {v}: is Claude's the app's" for v in offered["nanowell_views"]}
        nano |= {("test", t): f"Nanowells, test {t}: is Claude's the app's" for t in offered["nanowell_tests"]}
    look.expect("Groups to compare", *plots.values(), *tests.values(), *nano.values())
    look.look("Groups to compare", _groups, worker, look, kept)
    drawn: dict[str, bytes] = {}
    for kind, name in plots.items():
        look.look(name, _same, worker, _on_the_page, {
            "plot": kind, "anonymous": look.scrub.text if given.pictures else None}, drawn)
    channel = next((c["name"] for c in kept["dataset"]["channels"] if c["kind"] == "fluorescence"), None)
    for label, name in tests.items():
        if channel is None:
            look.look(name, lambda item: item.not_checked("The dataset has no fluorescence channel to test."))
        else:
            look.look(name, _same, worker, _on_the_page, {
                "test": label, "channel": channel, "timepoint_h": kept["dataset"]["timepoints_h"][-1]}, drawn)
    for (what, value), name in nano.items():
        look.look(name, _same, worker, _on_the_nanowells_page, {what: value}, drawn)
    if given.pictures:
        look.look("The picture of the plots", _plot_sheet, given, drawn)


def _complete(item: Item, worker, folder: Path) -> None:
    told = _ask(worker, "validate_dataset", ValidateDataset(str(folder)))
    item.judge(told["verdict"] != "complete", told["says"], app_calls_it=told["verdict"], expected=told["expected"],
               measured=told["measured"], counted_in=told["counted_in"], wells=told["wells"]["count"], wells_whole=told["wells"]["whole"],
               wells_not_whole=told["wells"]["others"], findings=[
                   {k: f[k] for k in ("severity", "kind", "count", "says")} for f in told["findings"]], not_checked=told["not_checked"])


def _failures(item: Item, worker, folder: Path, look: Section) -> None:
    told = _ask(worker, "run_errors", RunErrors(str(folder)))
    now = [e for e in told["errors"] if e["belongs_to"] not in ("resolved", "an earlier run")]
    causes = [{"error": e["exception_type"], "message": e["message"], "raised_in": e["raised_in"], "records": e["records"],
               "wells": e["wells"], "belongs_to": e["belongs_to"], "traceback_end": e["traceback_end"].splitlines()[-8:]} for e in told["errors"]]
    latest = {k: told["latest_run"].get(k) for k in ("ended", "known_from", "stopped_with")}
    item.judge(bool(now), f"{len(now)} cause(s) of failure still stand, over {sum(e['records'] for e in now)} record(s)." if now
               else told["errors_folder"]["says"], latest_run=latest, records=told["records"], causes=causes, left_out=told["left_out"])


def _open(item: Item, worker, folder: Path, look: Section, kept: dict) -> None:
    from review.data.dataset_layout import resolve
    from review.features.registry import build_feature_registry

    # The app keeps fast copies of the tables beside them. For the check they go into its own state folder.
    build_feature_registry().query("agent.keep_caches_away", None, resolve(folder).out_dir)
    try:
        told = kept["dataset"] = _ask(worker, "open_dataset", OpenDataset(str(folder)))
    except Refused as why:
        return item.problem(f"All-Well does not open it: {why}")
    look.scrub.may_say(*(c["name"] for c in told["channels"]), *(c["label"] for c in told["channels"]))
    look.scrub.number((g["name"] for g in told["groups"]), "group")
    look.scrub.number((v["name"] for v in told["variables"]), "variable")
    look.scrub.number((value.get("label") for v in told["variables"] for value in v.get("values") or () if isinstance(value, dict)), "value")
    look.scrub.number([*(p.get("title") or p.get("name") for p in told["saved_plots"] if isinstance(p, dict)),
                       *(told["nanowells"] or {}).get("saved_subsets", ()), *_gates_named(told["gates"])], "saved name")
    fields = [len(v) for v in told["fields_per_well"].values()]
    item.judge(told["complete"] is False, f"It opens: {told['cells']} cell(s) in {len(told['wells'])} well(s). {told['complete_note']}",
               cells=told["cells"], wells=len(told["wells"]), channels=told["channels"], timepoints_h=told["timepoints_h"],
               fields_per_well={"least": min(fields, default=0), "most": max(fields, default=0)},
               groups=[{"name": g["name"], "wells": len(g["wells"]), "hidden": bool(g.get("hidden"))} for g in told["groups"]],
               variables=len(told["variables"]), gates=len(told["gates"]), gates_not_used=len(told["gates_not_used"]),
               cutoffs=told["cutoffs"], quality_filters=told["quality_filters"], replicate_unit=told["replicate_unit"],
               nanowells=told["nanowells"], tracked_wells=len(told["tracks"]["wells"]), notices=told["notices"],
               memory_mb=_memory_mb())


def _gates_named(gates) -> list[str]:
    return [g.get("name") for g in gates if isinstance(g, dict)]


def _memory_mb() -> int | None:
    with contextlib.suppress(OSError, ValueError, StopIteration):
        line = next(x for x in Path("/proc/self/status").read_text().splitlines() if x.startswith("VmRSS"))
        return int(line.split()[1]) // 1024
    return None


def _quality(worker) -> dict:
    ctx = worker.app._ctx
    return ctx.features.query("agent.nanowell_quality", ctx)


def _arrays(item: Item, worker) -> None:
    told = _quality(worker)
    needing, doubted = told["needing_a_look"], next(c for c in told["classes"] if c["class"] == "sources_disagree")
    item.judge(needing > 0, f"{needing} of {told['timepoints']} timepoints need a look, {doubted['timepoints']} of them "
               f"({doubted['share']:.1%} of all) because the evidence of the central square disagreed.",
               **{k: v for k, v in told.items() if k != "good"}, good=len(told["good"]))


def _groups(item: Item, worker, look: Section, kept: dict) -> None:
    told = worker.app._ctx.features.query("agent.groups_to_compare", worker.app._ctx)
    look.scrub.number((g["name"] for g in told["groups"] if not told["made"]), "group")
    item.ok("The dataset has no group, so two were made in memory, of its first and its last wells."
            if told["made"] else f"{len(told['groups'])} group(s) of the dataset.",
            groups=[{"name": g["name"], "wells": len(g["wells"])} for g in told["groups"]])


def _on_the_page(ctx, params: dict) -> dict:
    return ctx.features.query("agent.same_as_page", ctx, params)


def _on_the_nanowells_page(ctx, params: dict) -> dict:
    return ctx.features.query("agent.nanowells_same_as_page", ctx, params)


def _same(item: Item, worker, compare: Callable, params: dict, drawn: dict) -> None:
    told = compare(worker.app._ctx, params)
    if (png := told.pop("png", None)) is not None:
        drawn[params["plot"]] = png
    same, says = told.pop("same"), told.pop("says")
    if same is None:
        return item.not_checked(says, **told)
    item.judge(not same, says if same else f"They differ. {says}", **told)


def _plot_sheet(item: Item, given: Given, drawn: dict[str, bytes]) -> None:
    if not drawn:
        return item.not_checked("No plot could be drawn.")
    pictures.plots(given.work / "out", drawn)
    item.ok(f"{len(drawn)} plot(s), with every name on them taken out.")


# ── 4. the central squares ───────────────────────────────────────────────────
def fiducials(look: Section, given: Given) -> None:
    look.expect("Open it")
    worker, kept = _app().Worker(), {}
    look.look("Open it", _open, worker, given.dataset, look, kept)
    if "dataset" not in kept:
        return
    if not kept["dataset"]["nanowells"]:
        look.look("Squares set by hand", lambda item: item.not_checked("This is no nanowell dataset."))
        return
    look.look("Squares set by hand", _by_hand, worker, kept)
    if given.pictures and "quality" in kept:
        look.look("Pictures of the squares", _squares, worker, given, look, kept)


def _by_hand(item: Item, worker, kept: dict) -> None:
    told = kept["quality"] = _quality(worker)
    anchors = [a for a in told["anchors"] if a["set_by"] == "person"]
    measured = [a for a in anchors if a.get("runs_square_off_by") is not None]
    numbers = {"anchors": told["anchors"], "square_score": told["square_score"], "next_best_score": told["next_best_score"],
               "square_to_outline_nanowells": told["square_to_outline_nanowells"],
               "addresses_counted_from": told["addresses_counted_from"], "evidence": told["evidence"]}
    if not measured:
        return item.not_checked("No square was set by hand at a timepoint where the run had a square of its own, so there is no truth "
                                "to measure the run against." + (f" {told['anchors_problem']}" if told["anchors_problem"] else ""), **numbers)
    wrong = [a for a in measured if a["runs_square_off_by"] >= 0.5]
    item.judge(bool(wrong), f"The run's own square was the one set by hand at {len(measured) - len(wrong)} of {len(measured)} timepoints. "
               "People set anchors where the run looked wrong, so this is no rate for the plate.",
               set_by_hand=len(anchors), run_had_the_same=len(measured) - len(wrong), run_had_another=len(wrong), **numbers)


def _squares(item: Item, worker, given: Given, look: Section, kept: dict) -> None:
    chosen = pictures.sample(kept["quality"])
    panels, failed = [], []
    for one in chosen:
        if look.left() < 60:
            break
        try:
            told = _ask(worker, "nanowell_anchor_view", NanowellAnchorView(well=one["well"], timepoint_h=one["timepoint_h"],
                                                                           across=pictures.ACROSS))
        except Refused as why:
            failed.append({"well": one["well"], "timepoint_h": one["timepoint_h"], "why": str(why)})
            continue
        panels.append((one, told))
    if not panels:
        return item.not_checked("No stitched image could be shown.", not_shown=failed)
    ctx = worker.app._ctx
    places = ctx.features.query("agent.nanowell_places", ctx, [{k: one[k] for k in ("well", "timepoint_h")} for one, _told in panels])
    sheets = pictures.squares(given.work / "out", panels, places, look.scrub)
    item.ok(f"{len(panels)} timepoint(s) on {sheets} sheet(s), numbered. What each one is stands in {pictures.ANSWERS}.",
            shown=len(panels), wanted=len(chosen), not_shown=failed)


# ── 5. the plate map ─────────────────────────────────────────────────────────
def plate_map(look: Section, given: Given) -> None:
    look.look("Read the plate map", _map, given, look)


def _map(item: Item, given: Given, look: Section) -> None:
    try:
        told = jsonable(_ask(_app().Worker(), "read_plate_map", ReadPlateMap(str(given.plate_map))))
    except Refused as why:
        return item.problem(f"All-Well does not read it: {why}")
    variables = told["proposal"]["variables"]
    if not told["wells"]:
        return item.problem("Nothing in the file could be read as a plate map.", notes=told["notes"], not_used=told["not_used"])
    look.scrub.number((g["name"] for g in told["proposal"]["groups"]), "group")
    look.scrub.number((v["name"] for v in variables), "variable")
    look.scrub.number((value["label"] for v in variables for value in v["values"]), "value")
    item.judge(bool(told["not_used"]), f"{len(told['wells'])} well(s) and {len(variables)} variable(s) were read"
               + (f"; {len(told['not_used'])} part(s) of the file were not used." if told["not_used"] else ", and nothing was left over."),
               file=told["file"], layout=told["layout"], wells=len(told["wells"]),
               variables=[{"name": v["name"], "kind": v["kind"], "values": len(v["values"]), "wells": len({
                   w for value in v["values"] for w in value["wells"]})} for v in variables],
               groups=[{"name": g["name"], "wells": len(g["wells"])} for g in told["proposal"]["groups"]],
               not_used=told["not_used"], notes=told["notes"], likely_controls=len(told["likely_controls"]))


# ── 6. a remote ──────────────────────────────────────────────────────────────
def remote(look: Section, given: Given) -> None:
    look.look("Sign in to the remote", _sign_in, given)


def _sign_in(item: Item, given: Given) -> None:
    from services.remote_config import left_out_remotes, load_remotes

    # A left-out one passes on to the test, which refuses it and says why.
    need(given.remote, [*load_remotes(), *left_out_remotes()], "saved connection")
    told = _ask(None, "test_connection", TestConnection(run_on=given.remote, test="ssh"))
    kind = told["run_on"]["kind"]
    item.judge(not told["passed"], ("The remote let All-Well in." if told["passed"] else "The remote did not let All-Well in.")
               + (" Its scheduler was not tried, which would be a job." if kind == "slurm" else ""), kind=kind, said=told["said"])


def hide_host(scrub, host) -> None:
    """Everything a saved connection holds that says whose it is or where."""
    for value in dataclasses.asdict(host).values():
        for text in value if isinstance(value, (list, tuple)) else [value]:
            if isinstance(text, str) and text.lower() not in words_of_the_source():
                scrub.hide(text, "<the remote>")
    for text in (host.name, host.ssh_alias, *host.ssh_alias.replace("@", " ").replace(".", " ").split()):
        scrub.hide(text, "<the remote>")


SECTIONS = {"computer": computer, "images": images, "dataset": dataset, "fiducials": fiducials, "plate_map": plate_map, "remote": remote}
