"""One plan answers every gate, and a later question at the same commits reads it instead of computing it again.

``scripts/lane_needed.py`` answers one gate at a time, and ``scripts/preflight.sh`` asks it once per gate: each
question built the same import graph. A *plan* is every gate's answer (``tests/_lanes.py::GATES`` and the fast lane),
computed together with that graph built once, and stored as one JSON file under
``${TMPDIR:-/tmp}/allwell-lane-plans/``::

    {"key": {...}, "gates": {gate: {"files": [...], "whole": reason or null, "why": {file: reason}}}}

``lane_needed.py``'s command line reads a plan whose key matches, and otherwise computes and stores one.
``lane_needed.select`` itself reads nothing from the temp directory: the plan is a layer above it.

**The key holds everything that can change an answer**, since a stale plan silently skips tests: the repository's
path; the base commit; the head commit (``base...HEAD`` and the merge base follow from it, and a change committed and
then reverted on disk is still a change to the selector); a hash of the tree as it is on disk, uncommitted and
untracked files included, written through a copy of the index so the index itself is never touched; a hash of the
selector's own sources (:data:`SOURCES`), which are not the analysed tree's when the two differ; and the Python
version, whose parser decides what can be narrowed. A key that cannot be made (no git, an unknown base) means no plan.

A plan is stored only when every gate was decided and the key is the same after computing as before. It is written to a
name of its own and renamed into place, so two runs starting together never read half a file. A file that cannot be
read as a plan for its key is computed again and replaced. ``ALLWELL_LANE_PLAN=0`` neither reads nor writes.

    python scripts/lane_plan.py [--base REF] [--json]   # every gate's answer, one line a gate; exit 0
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HOME = Path(__file__).resolve().parent.parent

#: The files whose own text can change what a plan says.
SOURCES = ("scripts/lane_needed.py", "scripts/lane_plan.py", "scripts/change_scope.py", "tests/_lanes.py")


def enabled() -> bool:
    return os.environ.get("ALLWELL_LANE_PLAN") != "0"


def _selector():
    """``scripts/lane_needed.py``; a caller that is that script passes itself instead, so it is not loaded twice."""
    sys.path.insert(0, str(HOME / "scripts"))
    import lane_needed

    return lane_needed


def _git(root: Path, *args: str, env: dict | None = None) -> str:
    return subprocess.run(["git", *args], cwd=root, env=env, capture_output=True, text=True, encoding="utf-8",
                          check=True).stdout.strip()


def _disk_tree(root: Path) -> str:
    """The git tree of *root*'s files as they are on disk: tracked and untracked, ignored ones left out."""
    with tempfile.TemporaryDirectory(prefix="allwell-lane-index-") as scratch:
        index = Path(scratch) / "index"
        real = root / _git(root, "rev-parse", "--git-path", "index")
        if real.is_file():
            # copy2, to keep the index's own modification time: git compares it with a file's to notice one that was
            # rewritten in the same instant as the index, and a newer copy would hide that rewrite.
            shutil.copy2(real, index)
        env = {**os.environ, "GIT_INDEX_FILE": str(index)}
        _git(root, "add", "-A", env=env)
        return _git(root, "write-tree", env=env)


def key_of(base: str, root: Path = HOME) -> dict[str, str] | None:
    """What a plan for *base* at *root* is filed under, or ``None`` when that cannot be told."""
    try:
        sources = hashlib.sha256()
        for name in SOURCES:
            sources.update(f"{name}\0".encode() + (HOME / name).read_bytes() + b"\0")
        return {"root": str(Path(root).resolve()),
                "base": _git(root, "rev-parse", "--verify", f"{base}^{{commit}}"),
                "head": _git(root, "rev-parse", "--verify", "HEAD"),
                "tree": _disk_tree(Path(root)),
                "selector": sources.hexdigest(),
                "python": platform.python_version()}
    except (OSError, subprocess.CalledProcessError):
        return None


def _path(key: dict[str, str]) -> Path:
    name = hashlib.sha256(json.dumps(key, sort_keys=True).encode()).hexdigest()
    return Path(os.environ.get("TMPDIR") or "/tmp") / "allwell-lane-plans" / f"{name}.json"


def _is_plan(plan: object, key: dict[str, str]) -> bool:
    if not isinstance(plan, dict) or plan.get("key") != key or not isinstance(plan.get("gates"), dict):
        return False
    return all(isinstance(entry, dict) and isinstance(entry.get("why"), dict)
               and isinstance(entry.get("files"), list) and "whole" in entry for entry in plan["gates"].values())


def load(base: str, root: Path = HOME, key: dict[str, str] | None = None) -> dict | None:
    """The stored plan for *base* at *root* as it is now, or ``None``."""
    key = key or key_of(base, root)
    if key is None:
        return None
    try:
        plan = json.loads(_path(key).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return plan if _is_plan(plan, key) else None


def save(plan: dict) -> None:
    """Store *plan* under its own key. A temp directory that cannot be written costs the next question its answer,
    and nothing else."""
    path = _path(plan["key"])
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, suffix=".part", delete=False) as out:
            json.dump(plan, out)
        os.replace(out.name, path)
    except OSError as exc:
        print(f"lane plan: not stored ({exc})", file=sys.stderr)


def _entry(chosen: dict[str, str], everything: str) -> dict:
    whole = chosen.get(everything)
    why = {} if whole is not None else dict(sorted(chosen.items()))
    return {"files": list(why), "whole": whole, "why": why}


def build(base: str, root: Path = HOME, selector=None, key: dict[str, str] | None = None) -> dict:
    """Every gate's answer, with the changed paths and the import graph computed once. A gate that cannot be decided
    runs whole, and its entry carries ``"error": true``, which keeps the plan from being stored."""
    selector = selector or _selector()
    shared: dict = {}
    gates = {}
    for gate in sorted(selector.GATES):
        error = False
        try:
            chosen = selector.select(gate, base, root, shared=shared)
        except Exception as exc:  # noqa: BLE001 — an error must never be read as "skip"
            chosen = {selector.ALL: f"could not decide ({type(exc).__name__}: {exc}), so the whole lane runs"}
            error = True
        gates[gate] = _entry(chosen, selector.ALL)
        if error or shared.get("paths", []) is None:        # git could not say what changed: ask again next time
            gates[gate]["error"] = True
    return {"key": key or key_of(base, root), "gates": gates}


def plan_for(base: str, root: Path = HOME, selector=None) -> dict | None:
    """The plan for *base* at *root*, read or computed and stored; ``None`` when there is no key to file one under."""
    key = key_of(base, root)
    if key is None:
        return None
    plan = load(base, root, key)
    if plan is None:
        plan = build(base, root, selector, key)
        # A file edited while the plan was computed may or may not be in it: such a plan answers only this question.
        if not any(entry.get("error") for entry in plan["gates"].values()) and key_of(base, root) == key:
            save(plan)
    return plan


def answer(selector, gate: str, base: str, root: Path = HOME) -> dict[str, str] | None:
    """What ``selector.select(gate, base, root)`` says, from the plan; ``None`` when there is no plan to ask."""
    plan = plan_for(base, root, selector)
    if plan is None or gate not in plan["gates"]:
        return None
    entry = plan["gates"][gate]
    return {selector.ALL: entry["whole"]} if entry["whole"] is not None else dict(entry["why"])


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base", default=os.environ.get("ALLWELL_SCOPE_BASE") or "origin/main")
    parser.add_argument("--json", action="store_true", help="print the plan as JSON")
    args = parser.parse_args(argv)
    selector = _selector()
    plan = plan_for(args.base, HOME, selector) if enabled() else None
    plan = plan or build(args.base, HOME, selector)
    if args.json:
        print(json.dumps(plan))
        return 0
    for gate, entry in plan["gates"].items():
        if entry["whole"] is not None:
            print(f"{gate}: whole — {entry['whole']}")
        elif entry["files"]:
            print(f"{gate}: {len(entry['files'])} test files")
        else:
            print(f"{gate}: not needed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
