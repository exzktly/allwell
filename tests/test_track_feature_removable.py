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
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from scripts.profile_build import compute_exclusions, load_catalog, path_is_excluded
from tests._repo_scan import REPO_ROOT, parse_text, parsed_sources, rel
from tests._track_build import in_this_build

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


#: Where outside the feature it may be named, each with the reason: ``(file, outermost function or "<module>", kind)``.
#: ``kind`` is ``"import"`` (only ever inside a function: an import that runs when the module is imported would load
#: the feature in every build) or ``"string"`` (a name the registry resolves on first use). Allowed by the function that
#: holds the reach, never the file, so a second reach added to the same file is a failure of its own.
ALLOWED_REACHES = {
    ("review/features/registry.py", "<module>", "string"):
        "``_lazy_build`` / ``_lazy_state`` / ``_lazy_hook`` resolve these names on first use; nothing imports them here",
    ("review/features/registry.py", "_features", "string"):
        "the descriptor's ``style_facets`` is the same kind of lazy name, written where the descriptor is",
    ("review/features/registry.py", "_redraw_tracking", "import"):
        "the descriptor's redraw hook, imported when it is first called, which only a built page does",
    ("review/features/registry.py", "_tracking_view_state_io", "import"):
        "the page's Saved Plot snapshot and apply pair, imported when a Saved Plot is first made or applied",
    ("review/features/registry.py", "_svc_tracking", "import"):
        "the page's two services, resolved by ``FeatureRegistry.service`` and so only when the descriptor is present",
    ("review/features/registry.py", "_register_cache_projectors", "string"):
        "the track join's projector, registered only when the registry has the Tracking descriptor (section 5.11 point 2)",
    ("review/features/registry.py", "_register_mask_source", "string"):
        "the mask source the image pages draw edited outlines through (``review.data.mask_source``), registered only "
        "when the registry has the Tracking descriptor and resolving its module on first call",
    ("analyze/tracking_hook.py", "tracking_section_mixin", "import"):
        "the Analyze form's stand-in seam: imports the section inside a try that treats exactly its own absence as "
        "'no section'",
    ("analyze/tracking_hook.py", "tracking_controls_module", "import"):
        "the same seam for an agent's run, which has no form: the section's controls, imported inside a try that treats "
        "exactly its own absence as 'no controls'",
    ("analyze/tracking_hook.py", "tracking_controls_module", "string"):
        "the name that try compares a ``ModuleNotFoundError`` against",
    ("analyze/tracking_hook.py", "local_tracking_module", "import"):
        "the same seam for whether this computer can track, inside a try of the same kind",
    ("analyze/tracking_hook.py", "local_tracking_module", "string"):
        "the name that try compares a ``ModuleNotFoundError`` against",
    ("analyze/tracking_hook.py", "<module>", "string"):
        "``SECTION_MODULE``, the name the hook compares a ``ModuleNotFoundError`` against",
}


def _package_of(file: str) -> list[str]:
    """The package a repository file's relative imports are resolved against."""
    parts = file[:-3].split("/")
    return parts[:-1]


def _folded(node):
    """The text of a string constant, or of ``'a' + 'b'`` of constants; ``None`` for anything else. A name built by an
    f-string, a join, a format or a variable is not decided here: nothing short of running the code decides it, and the
    removal tests that run the app are what catch one."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left, right = _folded(node.left), _folded(node.right)
        return None if left is None or right is None else left + right
    return None


def _names_the_feature(text: str) -> bool:
    """Whether a string is an owned module (``a.b``, ``a.b:attr``) or a path inside the feature (``a/b.py``, ``a/b``,
    ``a\\b``, ``a/b/``), the rest of a sentence excluded."""
    text = text.strip().replace("\\", "/")
    if not text or " " in text:
        return False
    head = text.split(":", 1)[0].removesuffix("/")
    dotted = head.removesuffix(".py").replace("/", ".") if "/" in head else head.removesuffix(".py")
    return _owned_module(dotted) or _inside(head)


class _Reach:
    """One place a file names the feature: where, how (``import`` / ``string`` / ``attribute``), and whether the import
    runs only when a function is called."""

    def __init__(self, file, line, function, kind, text, lazy):
        self.file, self.line, self.function, self.kind, self.text, self.lazy = file, line, function, kind, text, lazy

    def __repr__(self):
        return f"{self.file}:{self.line}: {self.text} ({self.kind} in {self.function}{'' if self.lazy else ', at import'})"


class _Reaches(ast.NodeVisitor):
    """Every import (relative ones resolved against the file's package), string, dotted attribute chain and
    ``import_module`` call in a file that names the feature. A class body and a ``try`` or ``if`` at the top of a module
    run at import, so only a function or a lambda makes a reach lazy."""

    def __init__(self, file: str, tree: ast.AST):
        self.file, self.package, self.found = file, _package_of(file), []
        self.outer: str | None = None
        self.skip = _docstring_ids(tree)
        self.visit(tree)

    def _note(self, node, kind, text):
        self.found.append(_Reach(self.file, node.lineno, self.outer or "<module>", kind, text, self.outer is not None))

    def _function(self, node, name):
        if self.outer is not None:
            return self.generic_visit(node)
        self.outer = name
        self.generic_visit(node)
        self.outer = None

    def visit_FunctionDef(self, node):
        self._function(node, node.name)

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_Lambda(self, node):
        self._function(node, "<lambda>")

    def visit_Import(self, node):
        for alias in node.names:
            if _owned_module(alias.name):
                self._note(node, "import", alias.name)

    def visit_ImportFrom(self, node):
        if node.level:
            keep = len(self.package) - (node.level - 1)
            if keep < 0:
                return
            base = ".".join([*self.package[:keep], *([node.module] if node.module else [])])
        else:
            base = node.module or ""
        for name in [base, *(f"{base}.{alias.name}" for alias in node.names)]:
            if name and _owned_module(name):
                self._note(node, "import", name)

    def visit_Attribute(self, node):
        chain, root = [], node
        while isinstance(root, ast.Attribute):
            chain.append(root.attr)
            root = root.value
        if isinstance(root, ast.Name):
            dotted = ".".join([root.id, *reversed(chain)])
            if _owned_module(dotted):
                self._note(node, "attribute", dotted)
            return
        self.generic_visit(node)

    def visit_Call(self, node):
        func = node.func
        called = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
        if called == "import_module" and len(node.args) >= 2:
            name, package = _folded(node.args[0]), _folded(node.args[1])
            if name and package and name.startswith("."):
                dots = len(name) - len(name.lstrip("."))
                parts = package.split(".")
                resolved = ".".join(parts[: len(parts) - (dots - 1)] + [name.lstrip(".")])
                if _owned_module(resolved):
                    self._note(node, "import", resolved)
        self.generic_visit(node)

    def visit_BinOp(self, node):
        text = _folded(node)
        if text is not None:
            if _names_the_feature(text):
                self._note(node, "string", text)
            return
        self.generic_visit(node)

    def visit_Constant(self, node):
        if isinstance(node.value, str) and id(node) not in self.skip and _names_the_feature(node.value):
            self._note(node, "string", node.value)


def _docstring_ids(tree: ast.AST) -> set[int]:
    ids = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = node.body
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                ids.add(id(body[0].value))
    return ids


def reaches_into_the_feature(sources) -> list[_Reach]:
    """Every reach into the feature from a file that is not part of it, allowed ones included."""
    found = []
    for name, tree in sources:
        if not _inside(name):
            found += _Reaches(name, tree).found
    return found


def offenders(sources) -> list[str]:
    """The reaches that are not on the roster, and the roster's imports that run when their module is imported."""
    bad = []
    for reach in reaches_into_the_feature(sources):
        allowed = (reach.file, reach.function, reach.kind) in ALLOWED_REACHES
        if not allowed or (reach.kind == "import" and not reach.lazy):
            bad.append(repr(reach))
    return sorted(bad)


def _tree_sources():
    return [(rel(path), tree) for path, tree in parsed_sources()]


# -- 1. nothing that stays imports what goes ---------------------------------------------------------------------------


def test_nothing_that_stays_imports_what_goes():
    assert offenders(_tree_sources()) == []


def test_each_allowed_reach_is_alive_and_the_hook_s_import_is_guarded():
    """A roster entry that no longer describes a real reach is an exemption nobody can check; and the hook's import, which
    is the one whose failure is read as 'the feature is gone', must sit inside the handler that says so."""
    seen = {(r.file, r.function, r.kind) for r in reaches_into_the_feature(_tree_sources())}
    if in_this_build():       # a tree that deleted the feature has cut the registry's lines too: its entries are meant to go
        assert sorted(set(ALLOWED_REACHES) - seen) == [], "entries that describe no reach: remove them, with their reasons"
    hook_tree = dict(_tree_sources())["analyze/tracking_hook.py"]
    guarded = set()
    for node in ast.walk(hook_tree):
        if isinstance(node, ast.Try) and any(
                isinstance(h.type, ast.Name) and h.type.id == "ModuleNotFoundError" for h in node.handlers):
            guarded |= {n.lineno for stmt in node.body for n in ast.walk(stmt)}
    unguarded = [r for r in _Reaches("analyze/tracking_hook.py", hook_tree).found
                 if r.kind == "import" and r.line not in guarded]
    assert unguarded == [], f"the hook imports the section outside its ModuleNotFoundError handler: {unguarded}"


def test_the_scan_names_each_way_of_reaching_the_feature_and_passes_a_clean_file():
    """The scan above cannot pass by reading nothing: each spelling of a reach, in a file that is not allowed, is named.
    ``tests/test_guards_bite.py`` holds the further shapes that once slipped past it."""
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


# -- 2. what stays and what goes ---------------------------------------------------------------------------------------


#: Modules outside the feature whose every importer in the app is inside it, each with the reason it stays.
USED_ONLY_BY_THE_FEATURE_BUT_STAYS: set[str] = set()


def _first_party_importers(sources) -> dict[str, set[str]]:
    """Each first-party module, by path, mapped to the app modules (tests excluded) that import it by name."""
    modules = {name[:-3].replace("/", ".").removesuffix(".__init__"): name for name, _ in sources}
    importers: dict[str, set[str]] = {name: set() for name in modules.values()}
    for name, tree in sources:
        if name.startswith("tests/"):
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                targets = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                targets = [node.module] + [f"{node.module}.{alias.name}" for alias in node.names]
            else:
                continue
            for target in targets:
                if target in modules and modules[target] != name:
                    importers[modules[target]].add(name)
    return importers


def stranded_by_the_removal(sources) -> list[str]:
    """Modules that stay when the feature goes although only the feature imports them: dead code in a build without
    it, and almost always a module the profile's ``paths`` forgot to list."""
    return sorted(
        module for module, importers in _first_party_importers(sources).items()
        if not _inside(module) and not module.startswith("tests/") and importers
        and all(_inside(i) for i in importers) and module not in USED_ONLY_BY_THE_FEATURE_BUT_STAYS)


def test_no_module_that_only_the_feature_uses_is_left_out_of_its_paths():
    """``paths`` in ``profiles/full.toml`` lists what goes with the feature. A module only the feature imports but the
    list omits survives every removal check above, because nothing that stays reaches it: it is simply left behind."""
    if not in_this_build():
        pytest.skip("no Tracking feature, so there is no module it alone imports to strand")
    sources = _tree_sources()
    assert stranded_by_the_removal(sources) == []
    importers = _first_party_importers(sources)
    for module in USED_ONLY_BY_THE_FEATURE_BUT_STAYS:     # each exemption still describes a module only the feature imports
        assert importers.get(module) and all(_inside(i) for i in importers[module]), module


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


#: Tests and test helpers that stay in a build without the feature and still name it, each with how it copes when the
#: feature is gone. Nothing else under ``tests/`` may name it: a new entry needs a reason a reviewer accepts, and the
#: deleted-copy test below runs every file here (or, for a helper, the tests that import it) in a tree without the files.
TESTS_THAT_NAME_THE_FEATURE = {
    "tests/test_code_run_without_the_whole_repository_imports.py": "its roster names the editor's launcher as a path; the "
                                                                   "case skips itself when the feature's folder is absent",
    "tests/test_brightness_row.py": "the one test of the track viewer's brightness row ``pytest.importorskip``s "
                                    "``review.features.tracking.controller``; the row's own tests need no Tracking",
    "tests/test_agent_field_image.py": "the two tests that save mask corrections skip themselves (``importorskip`` of "
                                       "``review.persistence.mask_edits``) when the feature is not in the build",
    "tests/test_agent_settings_cover_the_app.py": "takes the Tracking page's settings from its own module only when "
                                                  "``find_spec`` finds that module, and skips the test of them otherwise; "
                                                  "``_track_build.keep`` drops the Tracking page from its ``PAGES``",
    "tests/test_agent_cell_images.py": "the test that follows a cell along its track ``importorskip``s "
                                       "``review.features.tracking``; the test of what a build without it says takes the "
                                       "services away by name, which holds just the same when they are not there",
    "tests/test_scatter_cell_popup.py": "the two tests of Show track's place ``importorskip`` ``review.features.tracking``; "
                                        "the phone test offers the button only when ``_track_build.in_this_build()``",
    "tests/test_inspector_tab_notes.py": "the one test of the track viewer's notes ``importorskip``s "
                                         "``review.features.tracking``",
    "tests/test_inspector_detail_hint.py": "drops the Tracking page from its parametrised pages when "
                                           "``_track_build.in_this_build()`` is false, and its two tracked-page tests "
                                           "``importorskip`` ``review.features.tracking`` first",
    "tests/test_agent_run_settings.py": "names the form's tracking controls only to take them out of ``sys.modules``, which "
                                        "holds just the same when they are not there",
    "tests/test_agent_run_every_setting.py": "``pytest.importorskip(\"analyze.tracking_controls\")`` at the top skips the whole "
                                             "file when the feature is absent; its table holds a value for each tracking setting",
    "tests/test_agent_run_other_settings.py": "the one test that names the tracking install skips itself (``importorskip``) "
                                              "when ``analyze.tracking_local`` is absent",
    "tests/test_agent_samples.py": "the tests of the tracked CHO sample's settings reach ``analyze.tracking_section`` through "
                                   "``pytest.importorskip``, which skips them when the feature is absent; the hook's test takes "
                                   "``analyze.tracking_local`` out of ``sys.modules``, which holds just the same without it",
    "tests/test_demo_handoff.py": "reaches ``analyze.tracking_section`` in its one tracking test through "
                                  "``pytest.importorskip``, which skips that test when the feature is absent",
    "tests/test_demo_public_2d.py": "the tracked HeLa and GOWT1 samples' test reaches ``analyze.tracking_section`` "
                                    "through ``pytest.importorskip``, which skips it when the feature is absent",
    "tests/test_demo_public.py": "the tracked CHO sample's test reaches ``analyze.tracking_section`` through "
                                 "``pytest.importorskip``, which skips it when the feature is absent",
    "tests/test_demo_presets.py": "the tests of the tracked CHO preset reach ``analyze.tracking_section`` through "
                                  "``pytest.importorskip``, which skips them when the feature is absent; the form is "
                                  "dirtied through its tracking controls only where it has them",
    "tests/test_cell_inspector_track.py": "reaches the tracking feature's ``collect`` and ``controller`` only through "
                                          "module-level ``pytest.importorskip``, which skips the whole file when the feature is absent",
    "tests/test_image_channels_are_one_list.py": "imports the track viewer's ``popup_channels`` inside one parametrised case, "
                                                 "which skips with \"the Tracking feature is not in this build\" when the "
                                                 "import fails",
    "tests/test_zstack_volume_review_load.py": "reaches ``review.data.effective_mask`` through a module-level "
                                               "``pytest.importorskip``, which skips the file when the feature is absent",
    "tests/_page_tour.py": "names the Tracking film's Z bar only under ``in_this_build()`` and steps the film only on the "
                           "``tracked-volume`` dataset's Tracking pages, which exist only when the feature is built",
    "tests/test_zstack_volume_fits_the_page.py": "reaches the Tracking controls through ``pytest.importorskip`` and reads "
                                                 "``viewer_view.py`` only when the file exists, skipping either test otherwise",
    "tests/test_zstack_volume_outputs.py": "imports the tracking feature's ``label_frames`` inside its one test, through "
                                           "``pytest.importorskip``, which skips that test when the feature is absent",
    "tests/test_zstack_mask_planes.py": "reaches the mask-edit modules (``review.domain.mask_edits``, ``review.persistence.mask_edits``, "
                                        "``review.data.effective_mask``) only through ``pytest.importorskip`` in three helpers "
                                        "the tests that address edits by plane call first, which skip those tests when the feature "
                                        "is absent; the loader, signature and page tests do not name it",
    "tests/test_track_end_to_end.py": "reaches the tracking feature's ``collect`` only through a module-level "
                                      "``pytest.importorskip``, which skips the whole file when the feature is absent",
    "tests/test_zstack_tracking_film_side_views.py": "the film's side views: a module-level ``pytest.importorskip`` of "
                                                     "``review.features.tracking`` comes before every import that names the "
                                                     "feature, so the whole file skips when the feature is absent",
    "tests/_design_rosters.py": "a table of file paths and counts, read as data; a path with no file is never opened",
    "tests/_track_build.py": "names the page's package only to ask whether it is on disk (``find_spec``), which is how "
                             "a roster drops its Tracking entries",
    "tests/_track_section.py": "names the section's module only to ask whether its file exists, which is how a test "
                               "decides to skip itself",
    "tests/_page_datasets.py": "offers the ``tracked`` dataset only when ``_track_build.in_this_build()``; the branch that "
                               "imports the Tracking controller runs only for a ``Tracking/`` page, which such a build has none of",
    "tests/_agent_settings_roster.py": "a table of modules, read as data; the Tracking entries are dropped when "
                                       "``review.features.tracking`` is absent",
    "tests/_agent_inputs_roster.py": "a table of modules, read as data; the Tracking entries are dropped when the module "
                                     "of each is absent",
    "tests/_spec_pages.py": "``_drop_the_entries_of_a_feature_that_is_not_in_the_build`` removes the Tracking entries "
                            "when ``review.features.tracking`` is absent",
    "tests/test_a_timepoint_is_written_one_way.py": "a table of ``file::function`` sites, read as data",
    "tests/test_every_recursive_delete_goes_through_the_layer.py": "a table of ``(file, function)`` sites, read as data",
    "tests/test_guards_bite.py": "names feature paths only inside synthetic sources handed to this file's scans as "
                                 "text; nothing there is imported or opened",
    "tests/test_one_image_reader.py": "its roster ``ALLOWED`` is a table of ``file::function`` sites, read as data; "
                                      "the liveness test skips an entry whose file is not on disk",
    "tests/test_export_menu_acts_on_its_own_card.py": "a list of page files; one that is not on disk is skipped",
    "tests/test_nothing_is_reachable_by_gesture_alone.py": "``test_gestures_describes_only_real_sites`` lets off a "
                                                           "Tracking entry only when ``_track_build.in_this_build()`` is false",
    "tests/test_pixel_constants_only_move_down.py": "a table of file paths and counts, read as data",
    "tests/test_row_cache_writers.py": "``test_the_roster_describes_real_sites`` lets off a Tracking entry only when "
                                       "``_track_build.in_this_build()`` is false (the whole feature is absent, never one file)",
    "tests/test_row_cache_readers.py": "``test_the_roster_describes_real_sites`` lets off a Tracking entry only when "
                                       "``_track_build.in_this_build()`` is false (the whole feature is absent, never one file)",
    "tests/test_no_widget_lives_in_a_menu.py": "its roster is a table of ``(file, function)`` sites, read as data; "
                                               "``test_widget_actions_describes_only_real_sites`` lets off an entry whose "
                                               "file is not on disk",
    "tests/test_text_has_a_role.py": "its exemptions are a table of ``(file, function)`` sites, read as data; a file that "
                                     "is not on disk is never opened (the staleness check skips it)",
    "tests/test_track_finished_note.py": "the one test that reads the section's note skips itself when "
                                         "``analyze.tracking_section`` is absent",
    "tests/test_frame_load_decode_failure.py": "the one test that drives the tracking viewer skips itself (``importorskip``) "
                                              "when ``review.features.tracking`` is absent",
    "tests/test_zstack_focus_column.py": "the one test that reads the track inspector skips itself (``importorskip``) when "
                                         "``review.features.tracking`` is absent",
    "tests/test_zstack_frame_reads_name_a_view.py": "its ``ALLOWED`` roster names ``tracking/_smfish_overlay.py::Overlay.count`` as "
                                                    "data; ``test_the_allowed_roster_is_live`` drops the Tracking entries when ``_track_build.in_this_build()`` is "
                                                    "false, and ``test_every_feature_package_is_named_by_the_registry`` lets the registry name ``tracking`` "
                                                    "then",
    "tests/test_zstack_shared_helpers.py": "the two tests that import ``tracking.z_note_compute`` and "
                                           "``tracking._remeasure_reads`` skip themselves (``importorskip``) when "
                                           "``review.features.tracking`` is absent",
    "tests/test_zstack_tracking_motile.py": "``pytest.importorskip(\"review.features.tracking.roundtrip_compute\")`` at the top skips the "
                                            "whole file when ``review.features.tracking`` is absent; the round trip it drives is the feature's",
    "tests/test_zstack_tracking_motile_apply.py": "``pytest.importorskip(\"review.features.tracking.roundtrip_compute\")`` at the top skips the "
                                                  "whole file when ``review.features.tracking`` is absent; the page it drives is the feature's",
    "tests/test_zstack_tracking_review.py": "``pytest.importorskip(\"review.features.tracking._remeasure_reads\")`` at the top skips the "
                                            "whole file when ``review.features.tracking`` is absent; the reader it drives is the feature's",
    "tests/test_zstack_tracking_units.py": "the one test that compares the Tracking page's pixel size with the step's reaches "
                                           "``review.features.tracking.units_compute`` through ``pytest.importorskip``, which "
                                           "skips it when the feature is absent",
    "tests/test_zstack_volume_card.py": "the one test of the Analyze Tracking section's whole-volume note calls "
                                        "``pytest.importorskip(\"review.features.tracking\")`` first, which skips it when the "
                                        "feature is absent",
    "tests/test_zstack_tracking_volume.py": "the one test that reads the Tracking page's well status reaches "
                                            "``review.features.tracking.collect`` through ``pytest.importorskip``, which skips "
                                            "that test when the feature is absent",
    "tests/test_zstack_tracking_review_store.py": "``pytest.importorskip(\"review.features.tracking.units_compute\")`` at the top skips the "
                                                  "whole file when ``review.features.tracking`` is absent; the store, page and inspector it drives are the feature's",
    "tests/test_zstack_tracking_film.py": "``pytest.importorskip(\"review.features.tracking\", reason=\"the Tracking feature is not in this build\")`` at the top "
                                          "skips the whole file when the feature is absent; the film, the page and the Z bar it drives are the feature's",
    "tests/test_zstack_tracking_app.py": "``pytest.importorskip(\"review.features.tracking\", reason=\"the Tracking feature is not in this build\")`` at the top "
                                         "skips the whole file when the feature is absent; the page, film, Z bar and editor inspector it drives are the feature's",
    "tests/test_review_image_outlines_a_created_cell.py": "``pytest.importorskip(\"review.features.tracking\", reason=\"the Tracking feature is not in this build\")`` at the top "
                                                          "skips the whole file when the feature is absent; the cell it outlines is made in the feature's track editor",
    "tests/test_zstack_tracking_edit.py": "``pytest.importorskip(\"review.features.tracking\", reason=\"the Tracking feature is not in this build\")`` at the top "
                                          "skips the whole file when the feature is absent; the mask editor it drives is the feature's",
    "tests/test_zstack_tracking_phone.py": "``pytest.importorskip(\"review.features.tracking\", reason=\"the Tracking feature is not in this build\")`` at the top "
                                           "skips the whole file when the feature is absent; the page it builds at phone size is the feature's",
    "tests/test_demo_entry_points.py": "the test of the strip's tracking note and the test of the CHO card's note reach "
    "the real section through ``pytest.importorskip(\"analyze.tracking_section\")`` and skip when Tracking is not in the "
    "build; the others read only form-state fields every build has",
    "tests/test_track_form_removable.py": "the tests that read the real section skip themselves when "
                                          "``analyze.tracking_section`` is absent",
}


def _surviving_test_sources():
    """``(path, tree)`` for every Python file under ``tests/`` that stays in a build without the feature, this file and
    the removal helpers that only name modules through the profile excluded."""
    from tests._repo_scan import parse_source_transient

    for path in sorted((REPO_ROOT / "tests").rglob("*.py")):
        name = path.relative_to(REPO_ROOT).as_posix()
        if path.name.startswith("test_tracking_") or name == "tests/test_track_feature_removable.py":
            continue
        # One tree at a time, none kept: every file under tests/ is 22 MB of text, and the shared cache would hold
        # ~860 MB of syntax trees in this worker for every file that runs after this one.
        yield name, parse_source_transient(path)


def test_a_test_that_stays_names_the_feature_only_where_the_roster_says_how_it_copes():
    named = {name for name, tree in _surviving_test_sources() if _Reaches(name, tree).found}
    assert sorted(named - set(TESTS_THAT_NAME_THE_FEATURE)) == [], (
        "these tests and helpers stay when the feature is deleted and name it; make them cope with its absence "
        "and add them to TESTS_THAT_NAME_THE_FEATURE with how")
    assert sorted(set(TESTS_THAT_NAME_THE_FEATURE) - named) == [], "roster entries that no longer name the feature"


# -- 3. the app without the feature ------------------------------------------------------------------------------------

#: The files J13's dataset writes under ``out/tracks`` for its two wells: the proof that the dataset is tracked and that
#: "left untouched" is a statement about something.
TRACK_FILES = sorted(f"{well}_{kind}" for well in ("A01", "A02")
                     for kind in ("links.csv.gz", "tracks.csv.gz", "record.json"))


#: The notebook's pages in a build without Tracking, in order; the full build has Tracking between Nanowells and smFISH.
PAGES_WITHOUT_TRACKING = ["Home", "Plotting", "Statistics", "Multivariate", "Spatial", "Nanowells", "smFISH", "Image Browser",
                         "Review CSV", "Saved Cells", "Saved Plots", "Batch Export"]
TRACKING_AT = 6


class _Deleted:
    """A ``sys.meta_path`` finder that raises ``ModuleNotFoundError`` for every module the feature owns, as importing a
    deleted file does, and records each lookup in ``tried``. ``tests/test_feature_removal.py``'s blocker covers
    ``review.features.<pkg>`` only, which would leave the join, the store and the form's section importable."""

    def __init__(self) -> None:
        self.tried: list[str] = []

    def find_spec(self, name, path=None, target=None):
        if _owned_module(name):
            self.tried.append(name)
            raise ModuleNotFoundError(f"blocked (simulated deletion): {name}", name=name)
        return None


def _owned_module_names() -> list[str]:
    """Every module on disk that the feature owns, by name."""
    names = []
    for path in OWNED_PATHS:
        target = REPO_ROOT / path
        for file in [target] if target.is_file() else sorted(target.rglob("*.py")):
            names.append(_module_of(file.relative_to(REPO_ROOT).as_posix()))
    return names


def _forget_the_feature(monkeypatch) -> None:
    """Make an import of any module the feature owns a real lookup: out of ``sys.modules`` *and* off its parent package.
    ``from review.data import track_join`` is answered from the attribute the first import left on ``review.data``
    without asking the finder, so a blocker over ``sys.modules`` alone is bypassed by whichever test imported the module
    first, and the result would depend on test order."""
    for name in [n for n in sys.modules if _owned_module(n)]:
        monkeypatch.delitem(sys.modules, name, raising=False)
    for name in _owned_module_names():
        parent, _, leaf = name.rpartition(".")
        package = sys.modules.get(parent)
        if package is not None and hasattr(package, leaf):
            monkeypatch.delattr(package, leaf)


def test_the_blocker_is_not_bypassed_by_a_module_an_earlier_test_imported(monkeypatch):
    """``from review.data import track_join`` is answered from the attribute the first import left on ``review.data``
    without asking any finder, so whichever test imported the module first would decide whether the removal tests below
    measure anything. After :func:`_forget_the_feature` each spelling of an import is a real lookup, and is recorded."""
    if not in_this_build():
        pytest.skip("this build has no Tracking feature, so there is no module an earlier test could have left bound")
    import review.data  # noqa: F401
    import review.data.track_join  # noqa: F401  (left bound on its parent, as an earlier test leaves it)
    import review.features.tracking  # noqa: F401

    _forget_the_feature(monkeypatch)
    blocker = _Deleted()
    monkeypatch.setattr(sys, "meta_path", [blocker, *sys.meta_path])
    outcomes = {}
    for statement in ("from review.data import track_join", "from review.features import tracking"):
        try:
            exec(statement, {})
        except ImportError:                  # ModuleNotFoundError, or "cannot import name" once the finder said no
            outcomes[statement] = "blocked"
        else:
            outcomes[statement] = "answered from the parent's attribute"
    assert outcomes == {"from review.data import track_join": "blocked",
                        "from review.features import tracking": "blocked"}
    assert blocker.tried == ["review.data.track_join", "review.features.tracking"]


def _registry_without_the_descriptor(monkeypatch):
    """The registry a build whose ``FEATURES`` lacks the Tracking line would have: the descriptor gone *and* every
    registry-derived hook (the cache projectors, the image pages' mask source) registered against what is left, which
    is what ``build_feature_registry`` does there through ``register_hooks``."""
    import review.features.registry as registry_module
    import review.runtime_app as rt
    from review.core.feature_registry import FeatureRegistry

    real = registry_module.build_feature_registry

    def build(profile=None):
        pruned = FeatureRegistry(d for d in real(profile).all() if d.name != FEATURE)
        registry_module.register_hooks(pruned)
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
    assert facts["pages"] == PAGES_WITHOUT_TRACKING
    assert facts["rows"] == _expected_rows(ds) > 0
    assert facts["track_columns"] == []
    assert facts["services"] == {"tracking.show_track": False, "tracking.track_of": False}
    assert facts["scatter_show_track"] is None
    assert facts["show_track"] is None
    assert facts["current_page"] == facts["page_before"]       # the call that found no service changed nothing
    assert facts["tracks_files"] == TRACK_FILES
    assert facts["tracks_unchanged"] is True
    assert facts["owned_modules_loaded"] == []


@pytest.mark.slow
def test_the_app_loads_a_tracked_dataset_with_the_feature_s_files_deleted_and_its_descriptor_removed(
        qtbot, tmp_path, monkeypatch):
    _forget_the_feature(monkeypatch)
    blocker = _Deleted()
    monkeypatch.setattr(sys, "meta_path", [blocker, *sys.meta_path])
    _registry_without_the_descriptor(monkeypatch)
    facts, ds = _run(qtbot, tmp_path)
    _assert_without_the_feature(facts, ds)
    # What the app tried to import is the evidence, not whether something swallowed the failure: a projector the loader
    # could not import is logged and skipped, and the dataset would load without it.
    assert blocker.tried == []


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
    assert facts["pages"] == [*PAGES_WITHOUT_TRACKING[:TRACKING_AT], FEATURE, *PAGES_WITHOUT_TRACKING[TRACKING_AT:]]
    # The Analyze form, built in this process (it chose its section when it was first imported, with the feature there):
    # the real section, and a tracked run carries the flags the absent builds never emit.
    import analyze.run_footer

    monkeypatch.setattr(analyze.run_footer, "load_remotes", lambda: {})
    form = scenario.form_facts()
    assert form["form_has_the_stand_in"] is False
    assert form["track_options"] == ["track", "track_interval_min", "track_model", "track_no_division_filter",
                                     "track_no_drift"]
    assert form["track_flags"] == ["--track", "--track_model"]


# -- 4. deleted from disk, in a copy ----------------------------------------------------------------------------------

_COPY_SKIPS = shutil.ignore_patterns(".git", ".claude", "__pycache__", "*.pyc", ".pytest_cache", "visual",
                                     "*.heapsnapshot", "dist", "build")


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


#: What this process's pytest (and xdist worker) put in the environment, and the profile and path a child must choose
#: for itself: a child that inherited ``PYTEST_CURRENT_TEST`` or a worker id would behave as part of this session.
_PYTEST_ENV = ("ALLWELL_PROFILE", "PYTHONPATH", "PYTEST_XDIST_WORKER", "PYTEST_XDIST_WORKER_COUNT",
               "PYTEST_CURRENT_TEST", "PYTEST_XDIST_TESTRUNUID")


def _child(tree: Path, scratch: Path, env_extra: dict) -> dict:
    env = {k: v for k, v in os.environ.items() if k not in _PYTEST_ENV}
    env.update(env_extra, PYTHONPATH=str(tree), QT_QPA_PLATFORM="offscreen")
    done = subprocess.run([sys.executable, str(tree / "tests" / "_track_removal_child.py"), str(scratch), *OWNED_PATHS],
                          cwd=tree, env=env, capture_output=True, text=True, timeout=600)
    lines = [ln for ln in done.stdout.splitlines() if ln.startswith("FACTS ")]
    assert lines, (done.stdout[-3000:] + "\n--- stderr ---\n" + done.stderr[-6000:])
    return json.loads(lines[-1][len("FACTS "):])


def _assert_a_deleted_build_works(facts: dict, ds_expected_rows: int) -> None:
    assert facts["tracking_feature"] is False and facts["tracking_slice"] is False
    assert facts["pages"] == PAGES_WITHOUT_TRACKING
    assert facts["rows"] == ds_expected_rows > 0
    assert facts["track_columns"] == []
    assert facts["services"] == {"tracking.show_track": False, "tracking.track_of": False}
    assert facts["scatter_show_track"] is None and facts["show_track"] is None
    assert facts["tracks_files"] == TRACK_FILES and facts["tracks_unchanged"] is True
    assert facts["owned_modules_loaded"] == []
    # The Analyze form, after the tracked settings were applied to it: the stand-in section, no `track*` option, no
    # `--track` flag; the present build's control is in the full-profile test above.
    assert facts["form_has_the_stand_in"] is True
    assert facts["track_options"] == [] and facts["track_flags"] == []
    # What stays: the Datasets tools carry and check the files, the remote lists agree with the pipeline's.
    assert facts["carried_wells"] == ["A01"]
    assert facts["carried_bytes_equal"] is True
    assert facts["carried_files"] == sorted(f for f in TRACK_FILES if f.startswith("A01_"))
    assert [code for code, _msg in facts["validate_tracks_findings"]] == ["tracks_ok", "tracks_ok"]
    assert facts["remote_names"] == ["A01_links.csv.gz", "A01_tracks.csv.gz", "A01_exchange.zip", "A01_record.json"]
    assert facts["remote_names_are_the_pipelines"] is True


#: The guards that read the whole tree or hold a roster against it, run in the deleted copy whether or not their text
#: names the feature: a roster entry for a file that is gone is exactly what they exist to name.
_GUARDS_RUN_IN_THE_COPY = (
    "test_optional_returns_declared", "test_no_unbound_names", "test_no_silent_except", "test_safe_helpers_used_right",
    "test_architecture_contracts", "test_layering", "test_guardrails", "test_complexity_ratchet",
    "test_monolith_budgets", "test_stale_app_attrs", "test_ctx_app_burndown", "test_deferred_imports",
    "test_first_party_imports_resolve", "test_a_module_lives_at_its_widest_use", "test_scan_surface_is_complete",
    "test_root_holds_only_entry_points", "test_guards_bite", "test_every_spec_module_is_walked",
    "test_every_spec_shows_its_state", "test_every_band_spec_shows_its_state_in_the_phone_sheet",
    "test_row_cache_readers", "test_feature_profile", "test_profile_build",
)
_NAMES_THE_FEATURE = re.compile(r"track_(?:store|join|edits|time)|tracking|tracked_dataset", re.IGNORECASE)


#: The skips a deleted build may show. The section's own tests skip for the missing section; a test that needs a package this
#: container does not install (torch, geff, stardist, Trackastra) skips whatever the build, and so does a page with no spec-built band control.
#: A surviving test may also cope by ``importorskip`` with the reason "the Tracking feature is not in this build" (the roster's
#: entries below say which do). The F821 cases in ``tests/test_guards_bite.py`` skip with "no ruff binary" wherever ``ruff`` is
#: not on ``PATH`` (the slow lane's job installs the test stack without it; lint is its own job), which has nothing to do with
#: the build under test. ``tests/test_zstack_public_tracking.py`` skips with "no tracking interpreter" wherever no interpreter
#: with Torch and Trackastra is found (``ALLWELL_TRACK_PYTHON``), which is the same missing package in another wording and
#: holds in every build, and so does a test that reads a commit from git, which the copy (made without .git) cannot (tests/test_guards_bite.py's "is not in this clone's history"); the wordings of ``tests/_track_real.py`` (a package, the weights, the interpreter or the install not usable,
#: for the tests marked ``real_linker``) are the same absence and are listed beside it. A test of the agent's own server skips wherever no Python made from ``requirements-agent.txt``
#: is named (``ALLWELL_AGENT_PYTHON``), in every build. Any other skip, such as one that names a module of the feature, is a surviving test coping by skipping.
_EXPECTED_SKIP = re.compile(r"the Tracking feature is not in this build|no Tracking section|no Tracking feature, so there is no module|could not import '(?:torch|geff|stardist)'|no band control of this page|Trackastra is not installed here|(?:torch|trackastra|motile) is not installed here; this test has not been run|the (?:general_2d|ctc) weights are not on this host|ALLWELL_TRACK_PYTHON=.* is not a file|this host's tracking install is not usable|no ruff binary \(CI runs it as its own job\)|no tracking interpreter|needs ALLWELL_AGENT_PYTHON|is not in this clone's history")


def _surviving_tests_in(tree: Path, env: dict) -> dict:
    """Run, in the deleted copy, every surviving fast test file that could reference the feature: each whose text mentions
    it, and the guards that read the whole tree. The summary is parsed, never trusted by exit code alone."""
    files = {f"tests/{name}.py" for name in _GUARDS_RUN_IN_THE_COPY}
    files |= {path.relative_to(tree).as_posix() for path in (tree / "tests").glob("test_*.py")
              if _NAMES_THE_FEATURE.search(path.read_text(encoding="utf-8", errors="replace"))}
    files = sorted(f for f in files if (tree / f).is_file())
    assert len(files) > 60, files
    base = [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "-m", "not slow"]
    env = {k: v for k, v in env.items() if k not in _PYTEST_ENV}
    env.update(PYTHONPATH=str(tree), QT_QPA_PLATFORM="offscreen", ALLWELL_MEMORY_FLOOR_MB="0")
    counted = subprocess.run([*base, "--collect-only", "-q", "-rs", *files], cwd=tree, env=env, capture_output=True,
                             text=True, timeout=600)
    selected = re.search(r"(\d+)(?:/\d+)? tests? collected", counted.stdout)
    assert selected, counted.stdout[-2000:] + counted.stderr[-2000:]
    # A module that skips itself at import (``pytest.importorskip`` of the deleted feature) collects no test, yet the run
    # reports it as one skipped; count those so the run's total can be held to the selection.
    module_skips = sum(int(n) for n in re.findall(r"^SKIPPED \[(\d+)\] ", counted.stdout, re.MULTILINE))
    done = subprocess.run([*base, "-q", "-rsfE", "-n", "2", "--dist", "loadfile", *files], cwd=tree, env=env,
                          capture_output=True, text=True, timeout=1300)

    def count(word):
        found = re.search(rf"(\d+) {word}", done.stdout.splitlines()[-1] if done.stdout else "")
        return int(found.group(1)) if found else 0

    return {"selected": int(selected.group(1)) + module_skips, "passed": count("passed"), "skipped": count("skipped"),
            "failed": count("failed"), "errors": count("error"),
            "skip_reasons": [reason for n, reason in re.findall(r"^SKIPPED \[(\d+)\] [^:]+:\d+: (.*)$", done.stdout,
                                                              re.MULTILINE) for _ in range(int(n))],
            "tail": done.stdout[-5000:] + done.stderr[-2000:]}


@pytest.mark.slow
@pytest.mark.timeout(1800)
def test_a_tree_with_the_feature_deleted_runs_the_app_the_form_the_tools_and_every_surviving_test_that_could_name_it(
        tmp_path):
    if not (REPO_ROOT / "review" / "features" / "tracking").is_dir():
        pytest.skip("this build has no Tracking feature to delete")
    tree = tmp_path / "tree"
    shutil.copytree(REPO_ROOT, tree, ignore=_COPY_SKIPS)
    # .claude is skipped for its agent worktrees, but its session hook is part of the repository and a surviving test
    # (tests/test_zstack_codecs.py) reads it.
    shutil.copytree(REPO_ROOT / ".claude" / "hooks", tree / ".claude" / "hooks")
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

    # Tests that must survive the feature, run in the copy.
    run = _surviving_tests_in(tree, env)
    assert run["failed"] == run["errors"] == 0, run["tail"]
    assert run["passed"] + run["skipped"] == run["selected"], run["tail"]
    assert run["passed"] > 300, run["tail"]               # not an empty selection
    stray = [reason for reason in run["skip_reasons"] if not _EXPECTED_SKIP.search(reason)]
    assert stray == [], f"a surviving test skipped for a reason other than the missing section: {stray}\n" + run["tail"]
    assert run["skipped"] == len(run["skip_reasons"]) > 0, "the section's tests must have skipped, not run"
