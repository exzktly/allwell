"""The argv the app builds for a sample's suggested settings.  Test support for the Sample datasets tests.

The preset goes through the shell's own Datasets-to-Analyze hand-off onto a real ``AnalyzeTab``, the folder's Z scan
is waited for, and Run is ``AnalyzeTab.start_run`` with the runner's ``start`` recorded: the argv is then built from
what the runner was given, by the calls the runner makes (``resolve_dirs``, ``build_pipeline_args``).  Nothing runs.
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


def app_argv(form, monkeypatch) -> list[str]:
    """What pressing Run would start: ``[python, process_microscopy.py, ...]``."""
    from services.pipeline_service import build_pipeline_args

    started = {}
    # Stands in for an installed Trackastra, so a tracked preset is not refused here; the refusal has its own test.
    monkeypatch.setattr(form, "_local_tracking_python", lambda: sys.executable)
    monkeypatch.setattr(form._runner, "start", lambda pipeline, opts, **kw: started.update(
        pipeline=pipeline, opts=opts, resolve_dirs=kw["resolve_dirs"]))
    refused = form.start_run(form._collect_run_spec())
    assert refused is None, refused
    opts = started["opts"]
    input_dir, output_dir = started["resolve_dirs"](opts, queue.Queue())
    return build_pipeline_args(started["pipeline"], input_dir, output_dir, opts)
