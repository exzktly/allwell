"""One plan answers every gate, and a later question at the same commits reads it instead of computing it again.

``scripts/lane_needed.py`` answers one gate at a time, and ``scripts/preflight.sh`` asks it once per gate: each
question built the same import graph. A *plan* is every gate's answer (``tests/_lanes.py::GATES`` and the fast lane),
computed together with that graph built once, and stored as one JSON file under
``${TMPDIR:-/tmp}/allwell-lane-plans/``::

    {"key": {...}, "gates": {gate: {"files": [...], "whole": reason or null, "why": {file: reason}}}}

``lane_needed.py``'s command line reads a plan whose key matches, and otherwise computes and stores one.
``lane_needed.select`` itself reads nothing from the temp directory: the plan is a layer above it.

**The key**, since a stale plan silently skips tests: the repository's path; the base commit; the head commit
(``base...HEAD`` and the merge base follow from it, and a change committed and then reverted on disk is still a change
to the selector); a hash of the tree as it is on disk, uncommitted and untracked files included, written through a copy
of the index into an object directory of its own, so that neither the index nor the repository's objects are touched; a
hash of git's listing of the tracked and untracked files and of which of them are there (a file removed from the index
and put back leaves the tree alone); a hash of the ``tests/test_*.py`` names, ignored ones included, which are the fast
lane's roster; a hash of the selector's own sources (:data:`SOURCES`), which are not the analysed tree's when the two
differ; and the Python version, whose parser decides what can be narrowed. A key that cannot be made (no git, an unknown
base) means no plan.

**The key does not see everything.** The content of a file marked assume-unchanged or skip-worktree, of an ignored
file, or of the target of a symlink that points outside the tree can change without changing it. ``ALLWELL_LANE_PLAN=0``
computes from the files as they are. The selector's sources are hashed when the key is made, not when they were
imported: one edited in between files the old code's answer under the new hash.

A plan is stored only when every gate was decided, the key is the same after computing as before, and no listed file was
written and nothing was created, removed or renamed in a directory holding one meanwhile (a change undone before the
end leaves the key as it was). It is written to a name of its own and
renamed into place, so two runs starting together never read half a file. A file that cannot be read as a plan for its
key is computed again and replaced. The newest :data:`KEEP` plans are kept, and any younger than an hour.
``ALLWELL_LANE_PLAN=0`` neither reads nor writes. When the plan directory cannot be written, the command answers the one
gate asked for.

    python scripts/lane_plan.py [--base REF] [--json]   # every gate's answer, one line a gate; exit 0
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HOME = Path(__file__).resolve().parent.parent

#: The files whose own text can change what a plan says.
SOURCES = ("scripts/lane_needed.py", "scripts/lane_plan.py", "scripts/change_scope.py", "tests/_lanes.py")


#: How many plans a save leaves, newest first; a younger one than :data:`KEEP_SECONDS` stays beyond that.
KEEP = 50
KEEP_SECONDS = 3600
_PLAN_NAME = re.compile(r"[0-9a-f]{64}\.json")
_PART_NAME = re.compile(r"plan-\w+\.part")                # what a save writes before it renames it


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
        # What ``git add`` writes goes to a directory that is thrown away, with the repository's objects behind it:
        # otherwise every question would leave the content of each new and edited file in them.
        objects = Path(scratch) / "objects"
        objects.mkdir()
        env = {**os.environ, "GIT_INDEX_FILE": str(index), "GIT_OBJECT_DIRECTORY": str(objects),
               "GIT_ALTERNATE_OBJECT_DIRECTORIES": str(root / _git(root, "rev-parse", "--git-path", "objects"))}
        _git(root, "add", "-A", env=env)
        return _git(root, "write-tree", env=env)


def _listing(root: Path) -> list[str]:
    """Git's listing of the tracked and untracked files. ``-z``, so that no name is quoted."""
    out = _git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard")
    return sorted({path for path in out.split("\0") if path})


def _roster(root: Path) -> list[str]:
    """The test files the fast lane's roster is made from: what is in ``tests/``, ignored or not."""
    return sorted(f"tests/{path.name}" for path in (root / "tests").glob("test_*.py"))


def _digest(value: object) -> str:
    return hashlib.sha256(json.dumps(value).encode()).hexdigest()


def _stamps(root: Path) -> list | None:
    """Each listed file with when it was written and how long it is, and each directory above one with when an entry in
    it last came or went; ``None`` when the files cannot be listed. Two that are equal say that nothing was written,
    moved or briefly added in between."""
    try:
        paths = sorted({*_listing(root), *_roster(root)})
    except (OSError, subprocess.CalledProcessError):
        return None
    stamps = []
    for path in paths:
        try:
            found = os.stat(root / path)
        except OSError:
            stamps.append((path, None))
        else:
            stamps.append((path, found.st_mtime_ns, found.st_ctime_ns, found.st_size))
    for folder in sorted({parent.as_posix() for path in paths for parent in Path(path).parents}):
        try:
            stamps.append((f"{folder}/", os.stat(root / folder).st_mtime_ns))
        except OSError:
            stamps.append((f"{folder}/", None))
    return stamps


def key_of(base: str, root: Path = HOME) -> dict[str, str] | None:
    """What a plan for *base* at *root* is filed under, or ``None`` when that cannot be told."""
    try:
        sources = hashlib.sha256()
        for name in SOURCES:
            sources.update(f"{name}\0".encode() + (HOME / name).read_bytes() + b"\0")
        listed = _listing(Path(root))
        return {"root": str(Path(root).resolve()),
                "base": _git(root, "rev-parse", "--verify", f"{base}^{{commit}}"),
                "head": _git(root, "rev-parse", "--verify", "HEAD"),
                "tree": _disk_tree(Path(root)),
                "listing": _digest([listed, [path for path in listed if (Path(root) / path).is_file()]]),
                "roster": _digest(_roster(Path(root))),
                "selector": sources.hexdigest(),
                "python": platform.python_version()}
    except (OSError, subprocess.CalledProcessError):
        return None


def _directory() -> Path:
    return Path(os.environ.get("TMPDIR") or "/tmp") / "allwell-lane-plans"


def _path(key: dict[str, str]) -> Path:
    name = hashlib.sha256(json.dumps(key, sort_keys=True).encode()).hexdigest()
    return _directory() / f"{name}.json"


def _can_store() -> bool:
    """Whether a file can be written in the plan directory, asked before computing the other gates' answers."""
    try:
        _directory().mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryFile(dir=_directory()):
            return True
    except OSError as exc:
        print(f"lane plan: not stored ({exc})", file=sys.stderr)
        return False


def _prune(directory: Path) -> None:
    """Remove the plans beyond the newest :data:`KEEP` that are older than :data:`KEEP_SECONDS`, and the part files of
    that age, which a save cut off left behind; no other file."""
    plans = []
    for path in directory.iterdir():
        if _PLAN_NAME.fullmatch(path.name):
            with contextlib.suppress(FileNotFoundError):         # another run pruned it first
                plans.append((path.stat().st_mtime, path))
        elif _PART_NAME.fullmatch(path.name):
            with contextlib.suppress(FileNotFoundError):
                if time.time() - path.stat().st_mtime > KEEP_SECONDS:
                    path.unlink()
    for written, path in sorted(plans, reverse=True)[KEEP:]:
        if time.time() - written > KEEP_SECONDS:
            path.unlink(missing_ok=True)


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
    part = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, prefix="plan-", suffix=".part",
                                         delete=False) as out:
            part = Path(out.name)
            json.dump(plan, out)
        os.replace(part, path)
        _prune(path.parent)
    except OSError as exc:
        if part is not None:
            part.unlink(missing_ok=True)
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
    """The plan for *base* at *root*, read or computed and stored; ``None`` when there is no key to file one under, or
    nowhere to store what would be computed for the gates not asked for."""
    key = key_of(base, root)
    if key is None:
        return None
    plan = load(base, root, key)
    if plan is None:
        if not _can_store():
            return None
        before = _stamps(Path(root))
        plan = build(base, root, selector, key)
        # A file edited while the plan was computed may or may not be in it: such a plan answers only this question.
        if (not any(entry.get("error") for entry in plan["gates"].values()) and key_of(base, root) == key
                and before is not None and _stamps(Path(root)) == before):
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
