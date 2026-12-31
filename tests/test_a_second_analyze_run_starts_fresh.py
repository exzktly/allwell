"""Each Analyze run draws from a ``RunProgress`` of its own, and a run window writes no journal of its own."""
from __future__ import annotations

import dataclasses

from analyze.domain.run_progress import RunProgress


def test_a_second_run_leaves_nothing_of_the_first_but_the_ready_count(qtbot):
    from analyze.tab import AnalyzeTab

    tab = AnalyzeTab()
    qtbot.addWidget(tab)
    last = tab._run_progress
    for number, field in enumerate(dataclasses.fields(last), start=2):
        setattr(last, field.name, "left over" if field.name in ("phase", "error", "silence_status") else number)

    tab._set_running_ui_state()

    now = dataclasses.asdict(tab._run_progress)
    assert now.pop("pipeline_started_at") is not None
    expected = dataclasses.asdict(RunProgress(zipper_done=last.zipper_done))
    expected.pop("pipeline_started_at")
    assert now == expected


def test_the_run_window_has_no_output_folder_to_journal_into(tmp_path, qtbot, monkeypatch):
    from analyze.run_window import RunWindow
    from services import run_journal

    written = []
    monkeypatch.setattr(run_journal, "record_well", lambda *a, **k: written.append(a), raising=True)
    window = RunWindow(tmp_path)
    qtbot.addWidget(window)
    window.draw("begin", {"remote": False, "tracking": False})
    window.draw("well_stage", ["A01", "process", "analysed"])

    runner = window._runner
    assert (runner.last_output_dir, runner.journal_token, runner.was_stopped) == (None, None, False)
    assert written == []
