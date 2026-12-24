"""The command (``allwell_check.py``): what was asked for, one process a section, and the files at the end.

A section runs in a process of its own, so that one which hangs or crashes is ended and reported and the rest go on. It writes
what it has found after each item, scrubbed, so what an ended one had done is kept. ``check.json`` is written again after every
section, and Ctrl+C ends the section that is running and leaves the file as it then is.

Nothing of the person's is written to. The output folder is new, may not lie in what is looked at, and holds everything the
check makes, the app's own state and caches for the while included.
"""

from __future__ import annotations

import argparse
import contextlib
import dataclasses
import json
import os
import re
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

from agent.check import pictures
from agent.check.report import NOT_CHECKED, PROBLEM, Section, clock, lasted, worst, write_small
from agent.check.scrub import Plain, Scrubber
from agent.check.sections import SECTIONS, Given, hide_host
from services.subprocess_kill import child_kwargs, kill_tree
from util.aw_safe import swallow
from util.json_write import write_json_atomic
from util.safe_delete import safe_rmtree

REPO = Path(__file__).resolve().parents[2]
RESULT = "check.json"
#: Inside the output folder: what is not for sending. Emptied at the end but for the trial run's dataset.
WORK = "not for sending"
STATE = "state"
TRIAL = "trial run"
TITLES = {"computer": "The computer", "images": "CZI files", "dataset": "The analysed dataset", "fiducials": "The central squares",
          "plate_map": "The plate map", "remote": "The remote"}
#: How often a section that has not ended is said to be still going.
_STILL_S = float(os.environ.get("ALLWELL_CHECK_STILL_S", 300))
#: How long each section may take, in minutes, and one with a trial run.
MINUTES = {"computer": 15, "images": 15, "dataset": 60, "fiducials": 30, "plate_map": 5, "remote": 5}
TRIAL_MINUTES = 120
#: How long after its time a section has to end by itself, since it looks at the clock only between two items.
_GRACE_S = 120.0
_COMMAND = "allwell_check.py"


class CannotCheck(Exception):
    """Why nothing was looked at, in words for the person."""


# ── what was asked for ───────────────────────────────────────────────────────
def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog=f"python {_COMMAND}", description="Check how well All-Well works on this computer and on your own files, and write what "
        "was found to files you can send. None of your files is changed, and nothing is sent anywhere. Folder, file, user, computer "
        "and group names are left out of the result.")
    ap.add_argument("--dataset", metavar="FOLDER", help="an analysed dataset: the folder that holds in and out")
    ap.add_argument("--czi", metavar="FOLDER", help="a folder of CZI files")
    ap.add_argument("--plate-map", metavar="FILE", help="a plate map, as Excel or text")
    ap.add_argument("--remote", metavar="NAME", help="a saved connection to try to sign in to; no job is started")
    ap.add_argument("--try-run", action="store_true", help="with --czi: also convert one well at one timepoint and analyse it. "
                    "This can take long without a graphics card, and downloads the segmentation model where it is not here yet")
    ap.add_argument("--nanowells", choices=("100um", "50um"), help="with --try-run: the plate is a nanowell plate of this size")
    ap.add_argument("--setting", action="append", default=[], metavar="NAME=VALUE",
                    help="an answer to something the conversion or the trial run asks; may be given again")
    ap.add_argument("--pictures", action="store_true", help="also write pictures: parts of your images, and the plots")
    ap.add_argument("--names", action="store_true", help="keep the names of groups, treatments and variables")
    ap.add_argument("--minutes", type=float, metavar="N", help="the most each section may take, in place of its own limit")
    ap.add_argument("--output", metavar="FOLDER", help="a new folder for the result (default: allwell-check-<date and time> here)")
    ap.add_argument("--section", choices=SECTIONS, help=argparse.SUPPRESS)      # this command's own child
    return ap


def _setting(text: str) -> tuple[str, object]:
    name, sign, value = text.partition("=")
    if not sign or not name.strip():
        raise CannotCheck(f"--setting takes a name and a value, as in --setting z_import=max_projection, not {text!r}.")
    try:
        return name.strip(), json.loads(value)
    except ValueError:
        return name.strip(), value


def _given(args: argparse.Namespace, out: Path) -> Given:
    def there(text: str | None, what: str, folder: bool) -> Path | None:
        if text is None:
            return None
        path = Path(text).expanduser().resolve()
        if not (path.is_dir() if folder else path.is_file()):
            raise CannotCheck(f"{what}: {path} is not a {'folder' if folder else 'file'}. Put quotes round a path that has spaces.")
        return path

    settings = dict(_setting(text) for text in args.setting)
    if args.nanowells:
        settings |= {"plate": "nanowell", "nanowell_format": args.nanowells}
    if args.try_run and not args.czi:
        raise CannotCheck("--try-run converts and analyses CZI files, so it needs --czi.")
    return Given(work=out / WORK, dataset=there(args.dataset, "--dataset", True), czi=there(args.czi, "--czi", True),
                 plate_map=there(args.plate_map, "--plate-map", False), remote=args.remote, trial=args.try_run,
                 pictures=args.pictures, settings=settings)


def output_folder(asked: str | None, looked_at: list[Path]) -> Path:
    """The new folder for the result, which may not lie in anything the check looks at."""
    out = (Path(asked).expanduser() if asked else Path.cwd() / f"allwell-check-{datetime.now():%Y%m%d-%H%M%S}").resolve()
    for folder in looked_at:
        if out == folder or folder in out.parents:
            raise CannotCheck(f"The result would lie in {folder}, which is only looked at. Give another place with --output, or run "
                              "this from another folder.")
    if out.exists() and (not out.is_dir() or any(out.iterdir())):
        raise CannotCheck(f"{out} is there already. Give a new folder with --output.")
    return out


# ── one section, in its own process ─────────────────────────────────────────
def scrubber(given: Given, out: Path, names: bool) -> Scrubber:
    scrub = Scrubber(names=names)
    scrub.hide(str(out), "<result>")
    if given.dataset:
        _hide_dataset(scrub, given.dataset)
    if given.czi:
        scrub.hide_path(given.czi, "<CZI folder>")
    if given.plate_map:
        scrub.hide_path(given.plate_map, "<plate map>")
    scrub.hide(str(REPO), "<All-Well>")
    with swallow("reading the saved connections to leave their names out"):
        from services.remote_config import load_remotes

        for host in load_remotes().values():
            hide_host(scrub, host)
    if given.remote:
        scrub.hide(given.remote, "<the remote>")
    return scrub


def _hide_dataset(scrub: Scrubber, folder: Path) -> None:
    """The dataset's folder and name, and the ones its run recorded: where the images came from is somebody's folder too."""
    whole = folder.parent if folder.name in ("out", "in") else folder
    scrub.hide_path(whole, "<dataset>")
    with swallow("reading the run's record to leave its names out"):
        info = next((p for p in (folder / "pipeline_info.json", whole / "out" / "pipeline_info.json") if p.is_file()), None)
        if info is not None:
            for text in _paths_in(json.loads(info.read_text(encoding="utf-8"))):
                scrub.hide(text, "<path>")


def _paths_in(value) -> list[str]:
    if isinstance(value, dict):
        return [text for held in value.values() for text in _paths_in(held)]
    if isinstance(value, list):
        return [text for held in value for text in _paths_in(held)]
    return [value] if isinstance(value, str) and re.search(r"[\\/]", value) and len(value) > 3 else []


def _result(work: Path, section: str) -> Path:
    return work / f"{section}.json"


def run_section(name: str, work: Path) -> int:
    """The child: look at one section and write what it finds. Its own process, state folder and caches."""
    asked = json.loads((work / "asked.json").read_text(encoding="utf-8"))
    given = Given(**{f.name: _back(f.name, asked["given"][f.name]) for f in dataclasses.fields(Given)})
    from allwell_agent import use_own_state_folder
    from util.state_dir import SCRATCH_FALLBACK_ENV

    use_own_state_folder(work / STATE)
    os.environ[SCRATCH_FALLBACK_ENV] = str(work / "scratch")
    look = Section(_result(work, name), scrubber(given, work.parent, asked["names"]), asked["minutes"][name] * 60)
    look.save()
    SECTIONS[name](look, given)
    return 0


def _back(name: str, value):
    return Path(value) if value is not None and name in ("work", "dataset", "czi", "plate_map") else value


# ── the command ──────────────────────────────────────────────────────────────
def _sections(given: Given) -> list[str]:
    asked = {"computer": True, "images": given.czi, "dataset": given.dataset, "fiducials": given.dataset, "plate_map": given.plate_map,
             "remote": given.remote}
    return [name for name in SECTIONS if asked[name]]


_NOT_GIVEN = {"images": "No folder of CZI files was given (--czi).", "dataset": "No analysed dataset was given (--dataset).",
              "fiducials": "No analysed dataset was given (--dataset).", "plate_map": "No plate map was given (--plate-map).",
              "remote": "No connection was named (--remote)."}


def check(args: argparse.Namespace) -> int:
    looked_at = [Path(p).expanduser().resolve() for p in (args.dataset, args.czi) if p]
    looked_at = [p.parent if p.name in ("out", "in") else p for p in looked_at]
    out = output_folder(args.output, looked_at)
    given = _given(args, out)
    minutes = {name: args.minutes or (TRIAL_MINUTES if name == "images" and given.trial else MINUTES[name]) for name in SECTIONS}
    work = given.work
    (work / "out").mkdir(parents=True)
    write_json_atomic(work / "asked.json", {
        "given": {k: str(v) if isinstance(v, Path) else v for k, v in dataclasses.asdict(given).items()}, "names": args.names,
        "minutes": minutes})
    scrub, began = scrubber(given, out, args.names), time.monotonic()
    found = {name: {"verdict": NOT_CHECKED, "says": _NOT_GIVEN.get(name, "It was not reached."), "items": []} for name in SECTIONS}
    todo, stopped = _sections(given), False
    for name in todo:
        found[name]["says"] = "It was not reached."

    def keep() -> None:
        _write(out, given, args, scrub, found, stopped, time.monotonic() - began)

    print(f"Started at {clock()}. The result goes to {out}\nNothing of yours is changed. Ctrl+C stops early and keeps what is done.", flush=True)
    keep()
    try:
        for name in todo:
            print(f"\n{clock()}  {TITLES[name]} (it may take up to {minutes[name]:g} minutes, and is ended then)", flush=True)
            found[name] = _run(name, work, minutes[name] * 60, scrub)
            keep()
    except KeyboardInterrupt:
        stopped = True
        print("\nStopping. What is done is kept.", flush=True)
        name = next((n for n in todo if found[n]["items"] == [] and found[n]["says"] == "It was not reached."), None)
        if name is not None and _result(work, name).is_file():
            found[name] = _read(work, name, "You stopped it here.")
    _tidy(work, given)
    for made in sorted((work / "out").iterdir()):
        os.replace(made, out / made.name)
    keep()
    safe_rmtree(work / "out", inside=work)
    if not any(work.iterdir()):
        work.rmdir()
    _say(out, found, args, work)
    return 130 if stopped else 0


def _run(name: str, work: Path, limit_s: float, scrub: Scrubber) -> dict:
    """One section's process, to its end or its time's."""
    with open(work / f"{name}.log", "wb") as log:
        process = subprocess.Popen(
            [sys.executable, "-u", str(REPO / _COMMAND), "--section", name, "--output", str(work)], cwd=REPO, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=log, encoding="utf-8", errors="replace", env={**os.environ, "PYTHONIOENCODING": "utf-8"},
            **child_kwargs())
    # Passed on by a thread: on Windows the child has no console to write to, and a pipe nobody reads fills up.
    telling = threading.Thread(target=_pass_on, args=(process.stdout,), daemon=True)
    telling.start()
    began = told = time.monotonic()
    late, until = False, began + limit_s + _GRACE_S
    try:
        # In short waits, since Windows gives Ctrl+C to this process only between two of them.
        while process.poll() is None and not late:
            with contextlib.suppress(subprocess.TimeoutExpired):
                process.wait(0.3)
            now = time.monotonic()
            late = now > until and process.poll() is None
            if now - told >= _STILL_S:
                told = now
                print(f"  {clock()}  still working, {lasted(now - began)} into this part", flush=True)
    finally:
        if process.poll() is None:
            kill_tree(process)
        _stop_jobs(work)
    telling.join(2.0)
    code = process.returncode
    if late:
        return _read(work, name, f"It was ended after {limit_s / 60:g} minutes. --minutes gives it longer.")
    if code:
        said = (work / f"{name}.log").read_text(encoding="utf-8", errors="replace").strip().splitlines()[-25:]
        return _read(work, name, f"Its process ended with code {code} before it was through.", scrub(said))
    return _read(work, name, "")


def _pass_on(lines) -> None:
    for line in lines:
        print(line, end="", flush=True)


def _stop_jobs(work: Path) -> None:
    """End what a trial run started, which is in a process of its own and would go on."""
    from agent import jobs
    from util.state_dir import STATE_DIR_ENV

    before = os.environ.get(STATE_DIR_ENV)
    os.environ[STATE_DIR_ENV] = str(work / STATE)
    try:
        if (folder := jobs.jobs_dir()).is_dir():
            for each in folder.iterdir():
                with swallow("stopping what the check started"):
                    jobs.stop(each.name, force=True)
    finally:
        if before is None:
            del os.environ[STATE_DIR_ENV]
        else:
            os.environ[STATE_DIR_ENV] = before


def _read(work: Path, name: str, cut_short: str, log: list | None = None) -> dict:
    path = _result(work, name)
    items = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else []
    verdict = worst(item["verdict"] for item in items)
    bad = [item for item in items if item["verdict"] == PROBLEM]
    unseen = [item for item in items if item["verdict"] == NOT_CHECKED]
    if cut_short and log is not None:
        verdict = PROBLEM
    says = (f"{len(items) - len(bad) - len(unseen)} OK, {len(bad)} with a problem, {len(unseen)} not checked."
            + (f" {cut_short}" if cut_short else ""))
    return {"verdict": verdict, "says": says, "items": items, **({"last_words": log} if log else {})}


def _write(out: Path, given: Given, args, scrub: Scrubber, found: dict, stopped: bool, took: float) -> None:
    write_small(out / RESULT, {
        "about": "What All-Well's own check found on one computer and its files. OK, PROBLEM, or NOT CHECKED with the reason. Names of "
                 "folders, files, people, computers" + ("" if args.names else ", groups and treatments") + " were taken out: <…> is what "
                 "stood there, and […] a word All-Well does not know.",
        "ended": "stopped by the person" if stopped else "see the sections", "minutes_taken": round(took / 60, 1),
        "written": Plain(f"{datetime.now():%Y-%m-%d}"),
        "asked_for": {"dataset": given.dataset is not None, "czi": given.czi is not None, "plate_map": given.plate_map is not None,
                      "remote": given.remote is not None, "try_run": given.trial, "pictures": given.pictures, "names": args.names,
                      "settings": scrub([f"{k}={v}" for k, v in given.settings.items()])},
        "verdicts": {TITLES[name]: found[name]["verdict"] for name in SECTIONS},
        "sections": {name: found[name] for name in SECTIONS},
        **({"send_later": f"{pictures.ANSWERS} says what is on the pictures of the squares. Send it only after they were judged."}
           if (out / pictures.ANSWERS).is_file() else {})})


def _tidy(work: Path, given: Given) -> None:
    """Take away what only the check needed. A trial run's dataset stays, to be opened in All-Well."""
    for path in list(work.iterdir()):
        if path.name in ("out", TRIAL):
            continue
        with swallow("clearing the check's own files"):       # one still held open on Windows stays, in the folder not for sending
            if path.is_dir():
                safe_rmtree(path, inside=work)
            else:
                path.unlink()


# ── what the person reads ────────────────────────────────────────────────────
def _say(out: Path, found: dict, args, work: Path) -> None:
    print("\n" + "\n".join(table(found)))
    held = {RESULT: "every verdict with its reasons and numbers"}
    for path in sorted(out.glob("*.png")):
        held[path.name] = ("the plots, without names" if not args.names else "the plots") if path.name.startswith("plots") else \
            "numbered pictures of the middle of your arrays"
    print(f"\n{out}\nSend these:")
    for name, holds in held.items():
        print(f"  {name:<16}{_size(out / name):>8}   {holds}")
    if (out / pictures.ANSWERS).is_file():
        print(f"Send this only after the pictures have been judged, since it says what is on them:\n  {pictures.ANSWERS}  "
              f"{_size(out / pictures.ANSWERS)}")
    of_theirs = (out / pictures.ANSWERS).is_file()
    print("Names of folders, files, people, computers" + ("" if args.names else ", groups and treatments") + " were left out. "
          + ("The pictures of the squares are parts of your images." if of_theirs else "No image of yours is in it.") + " All of it is plain text and "
          "pictures: look through it before you send it.")
    if (work / TRIAL).is_dir():
        print(f"The trial run's own dataset is in {work / TRIAL}. It is not for sending; delete it when you like.")


def _size(path: Path) -> str:
    return f"{max(path.stat().st_size // 1024, 1):,} KB"


def table(found: dict) -> list[str]:
    """Every item's verdict, one a line, under its section's."""
    lines = []
    for name, section in found.items():
        lines.append(f"{section['verdict']:<12}{TITLES[name]}" + (f" ({section['says']})" if section["items"] else f": {section['says']}"))
        for item in section["items"]:
            says = " ".join(str(item["says"]).split())
            lines.append(f"  {item['verdict']:<12}{item['check']}: {says[:160]}{'…' if len(says) > 160 else ''}")
    return lines


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    if args.section:
        return run_section(args.section, Path(args.output))
    try:
        return check(args)
    except CannotCheck as why:
        print(f"Nothing was checked. {why}", file=sys.stderr)
        return 2
