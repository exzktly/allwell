"""The argv the app builds for a sample's suggested settings.  Test support for the Sample datasets tests.

The preset goes through the shell's own Datasets-to-Analyze hand-off onto a real ``AnalyzeTab``, the folder's Z scan
is waited for, and Run is ``AnalyzeTab.start_run``: the runner's real ``start`` and its worker thread
(``PipelineRunner._run_pipeline_thread``) resolve the folders, apply the run scope, build the argv and check local
tracking exactly as a run does.  Only the launch, ``_run_pipeline_subprocess``, is replaced, by a recorder of its
argv, so nothing runs.  A tracked preset needs a tracking interpreter, which this container has not got: the check of
that interpreter (``services.tracking_env.check_local_tracking``) is answered "ready"; the refusal has its own test.
"""
from __future__ import annotations

import queue
import sys
from pathlib import Path


class _Notebook:
    def setCurrentIndex(self, index) -> None:
        self.index = index


def handed_off_form(qtbot, monkeypatch, dataset: Path, preset: dict, before=None):
    """A real ``AnalyzeTab`` after the hand-off of *preset* for *dataset*; *before*, called with the form, sets what it held first."""
    import analyze.run_footer
    from allwell import AllWellApp
    from analyze.tab import AnalyzeTab

    monkeypatch.setattr(analyze.run_footer, "load_remotes", lambda: {})
    form = AnalyzeTab()
    qtbot.addWidget(form)
    if before:
        before(form)
    shell = type("_Shell", (), {})()
    shell._analyze, shell._nb = form, _Notebook()
    for name in ("_open_dataset_in_analyze", "_announce_analyze_handoff"):
        setattr(shell, name, getattr(AllWellApp, name).__get__(shell))
    shell._open_dataset_in_analyze(dataset, preset, settings_source="the sample")
    # The Z probe answers for the folder the planner resolves (``<dataset>/in``), off the GUI thread.
    qtbot.waitUntil(lambda: form._z_probe is not None and Path(form._z_probe_folder).is_relative_to(dataset),
                    timeout=10000)
    return form


class _ReadyTracking:
    """``tracking_env.check_local_tracking``'s answer for an interpreter that can track with every model."""

    ok, problem = True, None

    def problem_for(self, *_args, **_kwargs):
        return None


def app_argv(form, monkeypatch) -> list[str]:
    """What pressing Run would launch: ``[python, process_microscopy.py, ...]``, with ``--track_python`` for a tracked
    run, as the runner hands it to ``_run_pipeline_subprocess``."""
    from services import tracking_env

    launched: list[list[str]] = []
    monkeypatch.setattr(form, "_local_tracking_python", lambda: sys.executable)
    monkeypatch.setattr(tracking_env, "check_local_tracking", lambda *_a, **_k: _ReadyTracking())
    monkeypatch.setattr(form._runner, "_run_pipeline_subprocess", lambda args: launched.append(list(args)))
    refused = form.start_run(form._collect_run_spec())
    assert refused is None, refused
    form._runner._thread.join(timeout=60)
    assert not form._runner._thread.is_alive(), "the runner's worker thread did not end"
    if not launched:
        said = []
        while True:
            try:
                said.append(form._runner.log_q.get_nowait())
            except queue.Empty:
                break
        raise AssertionError(f"the runner launched nothing: {said}")
    return launched[0]
