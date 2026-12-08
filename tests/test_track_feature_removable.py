"""Tracking is removable by profile and by deletion (tracker row J14, section 5.11).

The feature owns the files the ``Tracking`` entry of ``profiles/full.toml`` lists, read here and never copied into a
second list. Everything else stays in every build. Held, in four parts:

1. *Nothing that stays imports what goes* (fast lane, no app): a scan of the whole tree, naming the importer and the
   line, with the two sanctioned reaches (the registry's lazy imports, the Analyze form's hook) written down as a roster
   with a reason each and a test that each is still alive. Strings naming an owned module count too, because the
   registry reaches the feature by string and a second such reach is the same defect.
2. *What stays and what goes* (fast lane): the profile's exclusions are exactly the owned paths, and nothing the
   pipeline, the remote manifest, the Datasets tools or the run dashboard needs is among them.
3. *The app without the feature* (full app, one ``ReviewApp`` a case): the feature's files blocked at import and its
   descriptor removed, then a profile without it with nothing blocked, then the full build, each loading J13's
   tracked dataset and driving every page and sub-tab (``tests/_track_removal_scenario.py``). The present case is what
   keeps the other two from passing on an empty fixture (CLAUDE.md section 7.8, rule 2).
4. *Deleted from disk* (a copy of the tree in a fresh interpreter, never this checkout): ``scripts/derive_profile.py``
   deletes the feature's files from the copy, the app, the Analyze form and the Datasets tools run there on the same
   dataset (``tests/_track_removal_child.py``), once with the profile as the gate and once with the descriptor cut out of
   the registry and the full profile, which is the build a person makes by deleting the files by hand. The tests that
   must survive the feature (``test_track_*.py``) are then run in that copy.

This file is named ``test_track_``, not ``test_tracking_``, so that a build without the feature still runs it.
"""

from __future__ import annotations

import ast
import json
import os
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from scripts.profile_build import compute_exclusions, load_catalog, path_is_excluded
from tests._repo_scan import REPO_ROOT, parse_text, parsed_sources, rel

FEATURE = "Tracking"


def _owned_paths() -> list[str]:
    data = tomllib.loads((REPO_ROOT / "profiles" / "full.toml").read_text(encoding="utf-8"))
    return list(next(f for f in data["feature"] if f["name"] == FEATURE)["paths"])


OWNED_PATHS = _owned_paths()


def _module_of(path: str) -> str:
    return path[:-3].replace("/", ".").removesuffix(".__init__") if path.endswith(".py") else path.replace("/", ".")


#: Module names the feature owns, as prefixes: a package covers everything beneath it.
OWNED_MODULES = tuple(_module_of(p) for p in OWNED_PATHS)


def _owned_module(name: str) -> bool:
    return any(name == m or name.startswith(m + ".") for m in OWNED_MODULES)


def _inside(path: str) -> bool:
    return any(path == p or path.startswith(p.rstrip("/") + "/") for p in OWNED_PATHS)


#: The two files outside the feature that may name it, each with the reason, and the form its reach must take.
#: A third entry needs a reason a reviewer accepts: the contract (section 5.11) is that these are the only two.
ALLOWED_REACHES = {
    "review/features/registry.py":
        "the one module allowed to name a feature (section 4 of CLAUDE.md): its helpers import the page's modules on "
        "first use, inside a function, so a registry built without the descriptor never imports the package",
    "analyze/tracking_hook.py":
        "the Analyze form's stand-in seam: imports the section inside a try that treats exactly its own absence as "
        "'no section' and puts a stand-in in its place",
}


def _imports_of(tree: ast.AST):
    """``(line, module)`` for every module an import statement names, spelled in each form a name can take."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield node.lineno, alias.name
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            yield node.lineno, node.module
            for alias in node.names:
                yield node.lineno, f"{node.module}.{alias.name}"


def _docstring_ids(tree: ast.AST) -> set[int]:
    ids = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = node.body
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                ids.add(id(body[0].value))
    return ids


def _strings_naming_a_module(tree: ast.AST):
    """``(line, text)`` for each string in executable code that is an owned module's dotted name or a path inside the
    feature. Docstrings are prose and are skipped; the registry's ``_lazy_build("review.features.tracking.tab_view",
    ...)`` is code."""
    skip = _docstring_ids(tree)
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in skip:
            text = node.value
            if _owned_module(text) or _inside(text):
                yield node.lineno, text


def reaches_into_the_feature(sources) -> list[str]:
    """Every place outside the feature that imports it or names it by string, as ``file:line: what``; the allowed
    reaches are included, and :func:`offenders` subtracts them."""
    found = []
    for name, tree in sources:
        if _inside(name):
            continue
        found += [f"{name}:{line}: {mod}" for line, mod in _imports_of(tree) if _owned_module(mod)]
        found += [f"{name}:{line}: {text!r}" for line, text in _strings_naming_a_module(tree)]
    return sorted(set(found))


def offenders(sources) -> list[str]:
    return [hit for hit in reaches_into_the_feature(sources) if hit.split(":", 1)[0] not in ALLOWED_REACHES]


def _tree_sources():
    return [(rel(path), tree) for path, tree in parsed_sources()]


# -- 1. nothing that stays imports what goes ---------------------------------------------------------------------------


def test_nothing_that_stays_imports_what_goes():
    assert offenders(_tree_sources()) == []


def test_each_allowed_reach_is_alive_and_is_made_where_it_is_safe():
    """A roster entry that no longer describes a real reach is an exemption nobody can check; and a reach made at the top
    of a module, or outside the hook's ``try``, would import the feature whenever the module is imported."""
    sources = dict(_tree_sources())
    for name in ALLOWED_REACHES:
        tree = sources[name]
        hits = [(line, mod) for line, mod in _imports_of(tree) if _owned_module(mod)]
        assert hits, f"{name} no longer imports the feature: remove it from ALLOWED_REACHES, with its reason"
        top_level = {n.lineno for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom))}
        assert not [h for h in hits if h[0] in top_level], f"{name} imports the feature at module level: {hits}"
    hook_tree = sources["analyze/tracking_hook.py"]
    guarded = set()
    for node in ast.walk(hook_tree):
        if isinstance(node, ast.Try) and any(
                isinstance(h.type, ast.Name) and h.type.id == "ModuleNotFoundError" for h in node.handlers):
            guarded |= {n.lineno for stmt in node.body for n in ast.walk(stmt)}
    unguarded = [(line, mod) for line, mod in _imports_of(hook_tree)
                 if _owned_module(mod) and line not in guarded]
    assert unguarded == [], f"analyze/tracking_hook.py imports the section outside its ModuleNotFoundError handler: {unguarded}"


def test_the_scan_names_each_way_of_reaching_the_feature_and_passes_a_clean_file():
    """The scan above cannot pass by reading nothing: each spelling of a reach, in a file that is not allowed, is named."""
    bad = {
        "datasets/validate/validate_compute.py": "from review.data.track_store import load_well_tracks",
        "services/x.py": "import review.features.tracking.controller",
        "widgets/y.py": "from review.data import track_join",
        "core/z.py": "def f():\n    from review.domain.track_edits import apply_edits",
        "ui/w.py": "KEY = 'review.features.tracking.tab_view'",
        "util/v.py": "PATH = 'review/data/track_store.py'",
        "pipeline/u.py": "import importlib\nimportlib.import_module('analyze.tracking_section')",
    }
    for name, text in bad.items():
        assert offenders([(name, parse_text(text, name))]), f"{name}: {text!r} was not named"
    clean = "'''Prose naming review.data.track_store is a docstring.'''\nfrom review.data import data_loading\nX = 'track_id'"
    assert offenders([("services/clean.py", parse_text(clean, "clean"))]) == []
    in_the_registry = "def f():\n    from review.features.tracking.controller import tr_redraw"
    assert offenders([("review/features/registry.py", parse_text(in_the_registry, "r"))]) == []


# -- 2. what stays and what goes ---------------------------------------------------------------------------------------


def _features_without_tracking() -> list[str]:
    from review.features.registry import _features

    catalog = load_catalog(REPO_ROOT / "profiles" / "full.toml")
    names = {d.name for d in _features() if not d.parent} | {e["name"] for e in catalog if not e.get("parent")}
    return sorted(names - {FEATURE})


def test_a_profile_without_tracking_excludes_exactly_the_owned_paths_and_nothing_the_rest_needs():
    from services.remote_manifest import _REQUIRED_REMOTE_FILES

    catalog = load_catalog(REPO_ROOT / "profiles" / "full.toml")
    excluded = compute_exclusions(catalog, _features_without_tracking(), {})
    assert excluded.features == [FEATURE]
    assert excluded.repo_paths == OWNED_PATHS
    assert excluded.deps == []

    # What goes, by name: the page, its launcher (inside the page's folder), the join and the form's section.
    for path in ("review/features/tracking/tab_view.py", "review/features/tracking/_motile_launcher.py",
                 "review/data/track_join.py", "analyze/tracking_section.py"):
        assert path_is_excluded(path, excluded.repo_paths), path

    # What stays, by name: the step and its launcher, the table readers, the lock, the remote fetch, the Datasets
    # tools' carrying, the acquisition clock the Nanowells page shares, and the requirements the bootstrap installs.
    stays = ("pipeline/tracking.py", "pipeline/tracking_launch.py", "pipeline/track_tables.py",
             "pipeline/file_lock.py", "services/remote_fetch_tracks.py", "datasets/core/track_files.py",
             "review/domain/acquisition_time.py", "requirements-remote-tracking.txt", "analyze/tracking_hook.py",
             "process_microscopy.py")
    for path in stays:
        assert (REPO_ROOT / path).is_file(), path
        assert not path_is_excluded(path, excluded.repo_paths), path
    assert [f for f in _REQUIRED_REMOTE_FILES if path_is_excluded(f, excluded.repo_paths)] == []


def test_the_tests_the_feature_takes_with_it_are_the_tracking_glob_and_these_stay():
    data = tomllib.loads((REPO_ROOT / "profiles" / "full.toml").read_text(encoding="utf-8"))
    entry = next(f for f in data["feature"] if f["name"] == FEATURE)
    assert entry["tests"] == ["tests/test_tracking_*.py"]
    assert Path(__file__).name == "test_track_feature_removable.py"
    assert not Path(__file__).match(entry["tests"][0])


def test_a_test_that_stays_never_imports_what_goes():
    """The ``test_track_*.py`` files and the fixtures they build from survive the feature, so they may import none of
    it at module level, and where a test needs the real section it skips itself when the module is absent."""
    stay = sorted((REPO_ROOT / "tests").glob("test_track_*.py")) + [
        REPO_ROOT / "tests" / "_track_well_fixture.py", REPO_ROOT / "tests" / "fixtures" / "tracked_dataset.py",
        REPO_ROOT / "tests" / "_track_removal_scenario.py", REPO_ROOT / "tests" / "_track_removal_child.py"]
    from tests._repo_scan import parse_source

    found = []
    for path in stay:
        tree = parse_source(path)
        top = [n for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom))]
        for node in top:
            for line, mod in _imports_of(ast.Module(body=[node], type_ignores=[])):
                if _owned_module(mod):
                    found.append(f"{path.name}:{node.lineno}: {mod}")
    assert found == []


# -- 3. the app without the feature ------------------------------------------------------------------------------------

#: The files J13's dataset writes under ``out/tracks`` for its two wells: the proof that the dataset is tracked and that
#: "left untouched" is a statement about something.
TRACK_FILES = sorted(f"{well}_{kind}" for well in ("A01", "A02")
                     for kind in ("links.csv.gz", "tracks.csv.gz", "record.json"))


class _Deleted:
    """A ``sys.meta_path`` finder that raises ``ModuleNotFoundError`` for every module the feature owns, as importing a
    deleted file does. ``tests/test_feature_removal.py``'s blocker covers ``review.features.<pkg>`` only, which would
    leave the join, the store and the form's section importable."""

    def find_spec(self, name, path=None, target=None):
        if _owned_module(name):
            raise ModuleNotFoundError(f"blocked (simulated deletion): {name}", name=name)
        return None


def _forget_the_feature(monkeypatch) -> None:
    """Drop every loaded module of the feature, so a path that imports one meets the block (or, under a profile, shows up
    in ``sys.modules`` afterwards)."""
    for name in [n for n in sys.modules if _owned_module(n)]:
        monkeypatch.delitem(sys.modules, name, raising=False)
    import analyze

    for attr in ("tracking_section", "tracking_controls"):
        monkeypatch.delattr(analyze, attr, raising=False)


def _registry_without_the_descriptor(monkeypatch):
    """The registry a build whose ``FEATURES`` lacks the Tracking line would have: the descriptor gone *and* the cache
    projectors registered against what is left, which is what ``build_feature_registry`` does there."""
    import review.features.registry as registry_module
    import review.runtime_app as rt
    from review.core.feature_registry import FeatureRegistry

    real = registry_module.build_feature_registry

    def build(profile=None):
        pruned = FeatureRegistry(d for d in real(profile).all() if d.name != FEATURE)
        registry_module._register_cache_projectors(pruned)
        return pruned

    monkeypatch.setattr(rt, "build_feature_registry", build)
    return rt


def _profile_file(path: Path) -> Path:
    features = ", ".join(json.dumps(f) for f in _features_without_tracking())
    path.write_text(f'name = "without-tracking"\nfeatures = [{features}]\n', encoding="utf-8")
    return path


def _run(qtbot, tmp_path):
    from review.runtime_app import ReviewApp
    from tests import _track_removal_scenario as scenario

    ds = scenario.build_dataset(tmp_path / "dataset")
    app = ReviewApp()
    qtbot.addWidget(app)
    return scenario.observe(app, ds, OWNED_MODULES), ds


def _expected_rows(ds) -> int:
    import pandas as pd

    return len(pd.read_csv(ds.out_dir / "measurements_A01.csv"))


def _assert_without_the_feature(facts: dict, ds) -> None:
    """Every sentence of J14 case 2, as values."""
    assert facts["tracking_feature"] is False
    assert facts["tracking_slice"] is False
    assert FEATURE not in facts["pages"] and len(facts["pages"]) > 5, facts["pages"]
    assert facts["rows"] == _expected_rows(ds) > 0
    assert facts["cell_track_id"] is None
    assert facts["track_columns"] == []
    assert facts["services"] == {"tracking.show_track": False, "tracking.track_of": False}
    assert facts["scatter_show_track"] is None
    assert facts["show_track"] is None
    assert facts["current_page"] != FEATURE
    assert facts["tracks_files"] == TRACK_FILES
    assert facts["tracks_unchanged"] is True
    assert facts["owned_modules_loaded"] == []


@pytest.mark.slow
def test_the_app_loads_a_tracked_dataset_with_the_feature_s_files_deleted_and_its_descriptor_removed(
        qtbot, tmp_path, monkeypatch):
    _forget_the_feature(monkeypatch)
    monkeypatch.setattr(sys, "meta_path", [_Deleted(), *sys.meta_path])
    _registry_without_the_descriptor(monkeypatch)
    facts, ds = _run(qtbot, tmp_path)
    _assert_without_the_feature(facts, ds)


@pytest.mark.slow
def test_the_app_loads_a_tracked_dataset_under_a_profile_without_the_feature_with_nothing_blocked(
        qtbot, tmp_path, monkeypatch):
    """The gate here is the profile and not the missing files: the feature's modules stay importable, and none of them is
    imported by anything the build does."""
    _forget_the_feature(monkeypatch)
    monkeypatch.setenv("ALLWELL_PROFILE", str(_profile_file(tmp_path / "without-tracking.toml")))
    facts, ds = _run(qtbot, tmp_path)
    assert (REPO_ROOT / "review" / "features" / "tracking").is_dir()
    _assert_without_the_feature(facts, ds)


@pytest.mark.slow
def test_the_present_build_joins_the_tracks_and_shows_the_track_of_a_cell(qtbot, tmp_path, monkeypatch):
    """The same dataset and the same questions under the full profile, so the absences above are absences of something:
    the columns are there with the cell's own track, both services answer, Scatter offers *Show track*, and calling the
    service for nucleus 3 of ``A01`` field ``001`` at ``02h30m`` leaves the real notebook on the Tracking page."""
    pytest.importorskip("review.features.tracking")
    from review.data import track_join
    from tests import _track_removal_scenario as scenario

    assert scenario.TRACK_COLUMNS == tuple(track_join.TRACK_COLUMNS)
    monkeypatch.delenv("ALLWELL_PROFILE", raising=False)
    facts, ds = _run(qtbot, tmp_path)
    assert facts["tracking_feature"] is True and facts["tracking_slice"] is True
    assert FEATURE in facts["pages"]
    assert facts["rows"] == _expected_rows(ds)
    assert facts["track_columns"] == list(scenario.TRACK_COLUMNS)
    assert facts["cell_track_id"] == 6
    assert facts["services"] == {"tracking.show_track": True, "tracking.track_of": True}
    assert facts["scatter_show_track"] is True
    assert facts["show_track"] is True
    assert facts["current_page"] == FEATURE
    assert facts["tracks_files"] == TRACK_FILES
    assert facts["tracks_unchanged"] is True
    assert facts["owned_modules_loaded"] != []


# -- 4. deleted from disk, in a copy ----------------------------------------------------------------------------------

_COPY_SKIPS = shutil.ignore_patterns(".git", ".claude", "_Docs", "__pycache__", "*.pyc", ".pytest_cache", "visual",
                                     "*.heapsnapshot")


def _cut_the_descriptor(registry: Path) -> None:
    """Remove the ``FeatureDescriptor(name="Tracking", ...)`` call from a copy of ``registry.py``, which is what a person
    deleting the feature does after deleting its files (``scripts/derive_profile.py`` lists it as a follow-up)."""
    text = registry.read_text(encoding="utf-8")
    lines = text.splitlines(keepends=True)
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.Call) and any(
                kw.arg == "name" and isinstance(kw.value, ast.Constant) and kw.value.value == FEATURE
                for kw in node.keywords):
            del lines[node.lineno - 1:node.end_lineno]
            registry.write_text("".join(lines), encoding="utf-8")
            return
    raise AssertionError("no FeatureDescriptor for Tracking in the registry")


def _child(tree: Path, scratch: Path, env_extra: dict) -> dict:
    env = {k: v for k, v in os.environ.items() if k not in ("ALLWELL_PROFILE", "PYTHONPATH")}
    env.update(env_extra, PYTHONPATH=str(tree), QT_QPA_PLATFORM="offscreen")
    done = subprocess.run([sys.executable, str(tree / "tests" / "_track_removal_child.py"), str(scratch), *OWNED_PATHS],
                          cwd=tree, env=env, capture_output=True, text=True, timeout=600)
    lines = [ln for ln in done.stdout.splitlines() if ln.startswith("FACTS ")]
    assert lines, (done.stdout[-3000:] + "\n--- stderr ---\n" + done.stderr[-6000:])
    return json.loads(lines[-1][len("FACTS "):])


def _assert_a_deleted_build_works(facts: dict, ds_expected_rows: int) -> None:
    assert facts["tracking_feature"] is False and facts["tracking_slice"] is False
    assert FEATURE not in facts["pages"] and len(facts["pages"]) > 5
    assert facts["rows"] == ds_expected_rows > 0
    assert facts["track_columns"] == [] and facts["cell_track_id"] is None
    assert facts["services"] == {"tracking.show_track": False, "tracking.track_of": False}
    assert facts["scatter_show_track"] is None and facts["show_track"] is None
    assert facts["tracks_files"] == TRACK_FILES and facts["tracks_unchanged"] is True
    assert facts["owned_modules_loaded"] == []
    # The Analyze form: the stand-in section, no `track*` option, no `--track` flag.
    assert facts["form_has_the_stand_in"] is True
    assert facts["track_options"] == [] and facts["track_flags"] == []
    # What stays: the Datasets tools carry and check the files, the remote lists agree with the pipeline's.
    assert facts["carried_wells"] == ["A01"]
    assert facts["carried_bytes_equal"] is True
    assert facts["carried_files"] == sorted(f for f in TRACK_FILES if f.startswith("A01_"))
    assert [code for code, _msg in facts["validate_tracks_findings"]] == ["tracks_ok", "tracks_ok"]
    assert facts["remote_names_are_the_pipelines"] is True


@pytest.mark.slow
def test_a_tree_with_the_feature_deleted_runs_the_app_the_form_and_the_tools_and_keeps_its_tests_green(tmp_path):
    if not (REPO_ROOT / "review" / "features" / "tracking").is_dir():
        pytest.skip("this build has no Tracking feature to delete")
    tree = tmp_path / "tree"
    shutil.copytree(REPO_ROOT, tree, ignore=_COPY_SKIPS)
    assert tree != REPO_ROOT and not (tree / ".git").exists()

    profile = _profile_file(tree / "profiles" / "without-tracking.toml")
    env = {k: v for k, v in os.environ.items() if k != "ALLWELL_PROFILE"}
    plan = subprocess.run([sys.executable, str(tree / "scripts" / "derive_profile.py"), "--profile", str(profile), "--apply"],
                          cwd=tree, env=env, capture_output=True, text=True, timeout=120)
    assert plan.returncode == 0, plan.stdout + plan.stderr
    deleted = sorted(ln.split("Deleting: ", 1)[1] for ln in plan.stdout.splitlines() if "Deleting: " in ln)
    assert [p for p in deleted if not p.startswith("tests/")] == sorted(OWNED_PATHS)
    assert deleted and all((not (tree / p).exists()) for p in OWNED_PATHS)
    assert not list((tree / "tests").glob("test_tracking_*.py"))
    assert (tree / "tests" / "test_track_feature_removable.py").is_file()

    import pandas as pd

    from tests._track_removal_scenario import build_dataset

    reference = build_dataset(tmp_path / "reference")
    rows = len(pd.read_csv(reference.out_dir / "measurements_A01.csv"))

    # The profile is the gate, the files are gone.
    by_profile = _child(tree, tmp_path / "scratch-profile", {"ALLWELL_PROFILE": str(profile)})
    _assert_a_deleted_build_works(by_profile, rows)

    # The files are gone, the profile is the full one, and the registry has lost its descriptor: the build a person
    # makes by deleting the feature by hand. The Analyze hook meets the missing section module itself.
    _cut_the_descriptor(tree / "review" / "features" / "registry.py")
    by_hand = _child(tree, tmp_path / "scratch-hand", {})
    _assert_a_deleted_build_works(by_hand, rows)

    # Tests that must survive the feature, run in the copy: this file's own fast tests (the scan over a tree that no
    # longer has the files), the form's, and the one that states the section's note.
    env = dict(env, PYTHONPATH=str(tree), QT_QPA_PLATFORM="offscreen", ALLWELL_MEMORY_FLOOR_MB="0")
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-m", "not slow",
         "tests/test_track_feature_removable.py", "tests/test_track_form_removable.py",
         "tests/test_track_finished_note.py"],
        cwd=tree, env=env, capture_output=True, text=True, timeout=900)
    assert done.returncode == 0, done.stdout[-5000:] + done.stderr[-2000:]
