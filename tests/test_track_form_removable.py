"""The Analyze form's tracking section is part of the removable Tracking feature (tracker row E3).

``profiles/full.toml`` lists the section's files under Tracking, so a profile without it builds without them and a
build may delete them. The form reaches the section only through ``analyze.tracking_hook``: the real mixin, or a
stand-in that is nothing. Held here: the stand-in offers exactly the eight methods the form calls, with the real
section's signatures; nothing under ``analyze/`` but the hook imports the section's modules; the hook picks the
stand-in for a profile without Tracking and for deleted files; and the real ``AnalyzeTab``, built that way in a
fresh interpreter, opens, collects a run spec for a remote target and builds an argument list with no ``--track``
flag.

The signatures are held against the reference class below; the
real section (``analyze/tracking_section.py``) is held to the same ones.
"""

from __future__ import annotations

import inspect
import os
import subprocess
import sys
import textwrap

import pytest

import analyze as analyze_package
from analyze import tracking_hook
from tests._repo_scan import REPO_ROOT
from tests._track_section import require_section

#: The methods of the section the rest of the form calls.
_INTERFACE = ("_build_tracking_section", "_tracking_option_values", "_tracking_validation_error",
              "_apply_tracking_settings", "_local_tracking_python", "open_local_tracking_setup",
              "_recheck_local_tracking", "_refuse_local_tracking")


class _ReferenceSection:
    """The interface the form calls, as the real section must offer it."""

    def _build_tracking_section(self, parent) -> None: ...
    def _tracking_option_values(self) -> dict: ...
    def _tracking_validation_error(self, *, check_input: bool, for_run: bool = True) -> str | None: ...
    def _apply_tracking_settings(self, d: dict) -> None: ...
    def _local_tracking_python(self) -> str: ...
    def open_local_tracking_setup(self) -> None: ...
    def _recheck_local_tracking(self) -> None: ...
    def _refuse_local_tracking(self, problem) -> str: ...


def _shape(cls, name):
    """Names, kinds and defaults of a method's parameters: a rename, a dropped default or a keyword-only turned
    positional all differ."""
    return [(p.name, p.kind, p.default) for p in inspect.signature(getattr(cls, name)).parameters.values()]


@pytest.mark.parametrize("name", _INTERFACE)
def test_the_stand_in_offers_what_the_form_calls_with_the_real_signatures(name):
    assert _shape(tracking_hook.NoTrackingSection, name) == _shape(_ReferenceSection, name)


@pytest.mark.parametrize("name", _INTERFACE)
def test_the_real_section_keeps_the_same_signatures(name):
    # The section ships with the Tracking feature; in a build that deleted its files there is nothing to compare (row J14).
    require_section()
    from analyze.tracking_section import AnalyzeTrackingSectionMixin

    assert _shape(AnalyzeTrackingSectionMixin, name) == _shape(_ReferenceSection, name)


def test_the_stand_in_does_nothing_and_says_so():
    stand_in = tracking_hook.NoTrackingSection()
    assert stand_in._build_tracking_section(object()) is None
    assert stand_in._tracking_option_values() == {}
    assert stand_in._tracking_validation_error(check_input=True) is None
    assert stand_in._tracking_validation_error(check_input=True, for_run=False) is None
    assert stand_in._apply_tracking_settings({"track": "greedy"}) is None
    assert stand_in._local_tracking_python() == ""
    assert stand_in.open_local_tracking_setup() is None
    assert stand_in._recheck_local_tracking() is None
    assert stand_in._refuse_local_tracking(object()) == NOT_IN_BUILD


NOT_IN_BUILD = "This build of All-Well cannot track cells on this computer. Choose a remote host."

#: A queued and a resumed tracked job in a build without the feature, through the real hook, form and start seam. The
#: runner is never reached, so it fails the run if it is.
_STRIPPED_REFUSALS = textwrap.dedent("""
    import sys, time
    from pathlib import Path

    from PySide6.QtWidgets import QApplication
    app = QApplication([])
    import analyze.run_footer
    analyze.run_footer.load_remotes = lambda: {}
    import analyze.suspend
    from analyze.tab import AnalyzeTab
    from analyze.tracking_hook import NoTrackingSection
    from services.suspend_record import SuspendedRun, load_all, save

    plate = Path(sys.argv[1])
    (plate / "in").mkdir(parents=True)
    (plate / "in" / "A01.zip").write_bytes(b"")
    tab = AnalyzeTab(parent=None)
    assert isinstance(tab, NoTrackingSection), [c.__name__ for c in type(tab).__mro__]
    tab._runner.start = lambda *a, **k: sys.exit("the runner was started")
    tab._input_edit.setText(str(plate / "in"))
    # A job saved by a build that has the feature.
    job = tab.collect_spec()
    job["opts"]["track"] = "greedy"

    finished = []
    tab.jobFinished.connect(lambda *a: finished.append(a))
    tab.start_from_queue(job)
    print("QUEUED", finished)

    said = []
    analyze.suspend.QMessageBox.critical = lambda _p, title, text: said.append((title, text))
    save(SuspendedRun(spec=job, input_dir=str(plate / "in"), output_dir=str(plate / "out"),
                      suspended_at=time.time()))
    tab._resume_suspended()
    print("RESUMED", said, len(load_all()))
""")


@pytest.mark.parametrize("folder", ["plate", "a plate"])
def test_a_queued_or_resumed_tracked_job_is_told_what_this_build_can_do(tmp_path, folder):
    env = dict(os.environ, ALLWELL_PROFILE="thin", QT_QPA_PLATFORM="offscreen", PYTHONPATH=str(REPO_ROOT),
               HOME=str(tmp_path / "home"), ALLWELL_STATE_DIR=str(tmp_path / "state"))
    script = tmp_path / "stripped_refusals.py"
    script.write_text(_STRIPPED_REFUSALS)
    done = subprocess.run([sys.executable, str(script), str(tmp_path / folder)], cwd=REPO_ROOT, env=env,
                          capture_output=True, text=True, timeout=120)
    said = done.stdout.splitlines()
    assert f"QUEUED {[(False, NOT_IN_BUILD, '')]}" in said, done.stdout[-2000:] + done.stderr[-4000:]
    assert f"RESUMED {[('Could not resume', NOT_IN_BUILD)]} 1" in said, done.stdout[-2000:] + done.stderr[-4000:]


#: The section's modules, which ship with the feature (``profiles/full.toml``).
_REMOVABLE = ("analyze.tracking_section", "analyze.tracking_controls", "analyze.tracking_local",
              "analyze.tracking_env_dialog", "analyze.tracking_env_controls")
#: Who may import them: the hook, which stands in nothing when they are gone.
_ALLOWED_IMPORTERS = {"analyze/tracking_hook.py"}


def _imported_modules(tree) -> set[str]:
    import ast

    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            found.add(node.module)
            found |= {f"{node.module}.{alias.name}" for alias in node.names}
    return found


def test_the_form_reaches_the_section_only_through_the_hook():
    """A direct import anywhere else would break a build that deleted the files."""
    from tests._repo_scan import parsed_sources, rel

    offenders = []
    for path, tree in parsed_sources():
        name = rel(path)
        if name in _ALLOWED_IMPORTERS or name[:-3].replace("/", ".") in _REMOVABLE:
            continue
        offenders += [f"{name}: {mod}" for mod in sorted(_imported_modules(tree) & set(_REMOVABLE))]
    assert offenders == []


def test_the_scan_sees_an_import_of_the_section():
    """The scan above names an import in each spelling, so it cannot pass by reading nothing."""
    import ast

    assert _imported_modules(ast.parse("from analyze.tracking_section import X")) & set(_REMOVABLE)
    assert _imported_modules(ast.parse("import analyze.tracking_controls")) & set(_REMOVABLE)
    assert _imported_modules(ast.parse("from analyze import tracking_section")) & set(_REMOVABLE)


@pytest.mark.parametrize("profile, blocked, expected", [
    ("full", False, "AnalyzeTrackingSectionMixin"),
    ("thin", False, "NoTrackingSection"),           # a profile without Tracking
    ("full", True, "NoTrackingSection"),            # the files deleted from a build
])
def test_the_hook_picks_the_section_by_profile_and_presence(monkeypatch, profile, blocked, expected):
    if expected == "AnalyzeTrackingSectionMixin":
        require_section()      # a build that deleted the file cannot pick it (row J14)
    monkeypatch.setenv("ALLWELL_PROFILE", profile)
    if blocked:
        _block(monkeypatch, "analyze.tracking_section")
    assert tracking_hook.tracking_section_mixin().__name__ == expected


def _block(monkeypatch, module: str) -> None:
    """Make importing *module* fail as it does when its file is gone: a ``ModuleNotFoundError`` that names it."""
    class _Blocker:
        def find_spec(self, name, path=None, target=None):
            if name == module:
                raise ModuleNotFoundError(f"blocked (simulated deletion): {name}", name=name)
            return None

    # The section and what it imports are re-imported fresh, so the block is what the import meets.
    for loaded in _REMOVABLE:
        monkeypatch.delitem(sys.modules, loaded, raising=False)
        monkeypatch.delattr(analyze_package, loaded.rpartition(".")[2], raising=False)   # `from analyze import x`
    monkeypatch.setattr(sys, "meta_path", [_Blocker(), *sys.meta_path])


def test_a_module_the_section_needs_going_missing_is_not_read_as_no_section(monkeypatch):
    """Only the section itself being absent is a deleted feature. The section imports ``analyze.tracking_controls``;
    when that one is missing the import fails inside the section, and swallowing it would open a form that silently
    lacks tracking in a build that ships it."""
    require_section()          # a build that deleted the section has no import to break (row J14)
    monkeypatch.setenv("ALLWELL_PROFILE", "full")
    _block(monkeypatch, "analyze.tracking_controls")
    # `from analyze import tracking_controls` reports a missing submodule as an ImportError, which the hook never catches.
    with pytest.raises(ImportError, match="tracking_controls"):
        tracking_hook.tracking_section_mixin()


def test_a_missing_third_party_package_inside_the_section_is_not_read_as_no_section(monkeypatch):
    """The section's own body importing a package that is not installed is a broken build, not a deleted feature."""
    import importlib.abc
    import importlib.util

    class _Loader(importlib.abc.Loader):
        def create_module(self, spec):
            return None

        def exec_module(self, module):
            import not_a_real_tracking_dependency  # noqa: F401

    class _Finder:
        def find_spec(self, name, path=None, target=None):
            return importlib.util.spec_from_loader(name, _Loader()) if name == "analyze.tracking_section" else None

    monkeypatch.setenv("ALLWELL_PROFILE", "full")
    monkeypatch.delitem(sys.modules, "analyze.tracking_section", raising=False)
    monkeypatch.setattr(sys, "meta_path", [_Finder(), *sys.meta_path])
    with pytest.raises(ModuleNotFoundError) as raised:
        tracking_hook.tracking_section_mixin()
    assert raised.value.name == "not_a_real_tracking_dependency"


_STRIPPED_FORM = textwrap.dedent("""
    import sys
    from pathlib import Path

    REMOVED = ("analyze.tracking_section", "analyze.tracking_controls", "analyze.tracking_local",
               "analyze.tracking_env_dialog", "analyze.tracking_env_controls", "review.features.tracking")

    class Blocker:
        def find_spec(self, name, path=None, target=None):
            if any(name == m or name.startswith(m + ".") for m in REMOVED):
                raise ModuleNotFoundError("deleted: " + name, name=name)
            return None

    sys.meta_path.insert(0, Blocker())
    from PySide6.QtWidgets import QApplication
    app = QApplication([])
    import analyze.run_footer
    analyze.run_footer.load_remotes = lambda: {}
    from analyze.tab import AnalyzeTab
    from analyze.tracking_hook import NoTrackingSection
    from services.pipeline_service import build_pipeline_args

    tab = AnalyzeTab(parent=None)
    assert isinstance(tab, NoTrackingSection), [c.__name__ for c in type(tab).__mro__]
    tab._form_state.remote_name = "cluster"
    spec = tab._collect_run_spec()
    assert spec.remote_name == "cluster", spec.remote_name
    assert not any(k.startswith("track") for k in spec.opts), sorted(spec.opts)
    argv = build_pipeline_args(Path("pm.py"), Path("in"), Path("out"), spec.opts)
    assert not any(a.startswith("--track") for a in argv), argv
    tab._apply_pipeline_info({"execution_options": {"track": "greedy", "segmentation_method": "cellpose"}})
    assert not any(m.startswith(REMOVED) for m in sys.modules), [m for m in sys.modules if m.startswith(REMOVED)]
    print("STRIPPED FORM OK")
""")


def test_the_analyze_form_opens_and_runs_without_the_section(tmp_path):
    env = dict(os.environ, ALLWELL_PROFILE="thin", QT_QPA_PLATFORM="offscreen", PYTHONPATH=str(REPO_ROOT))
    script = tmp_path / "stripped_form.py"
    script.write_text(_STRIPPED_FORM)
    done = subprocess.run([sys.executable, str(script)], cwd=REPO_ROOT, env=env, capture_output=True, text=True,
                          timeout=120)
    assert "STRIPPED FORM OK" in done.stdout, done.stdout[-2000:] + done.stderr[-4000:]
