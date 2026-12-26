"""An agent's worker and a real All-Well window on one dataset at the same time, each in its own process. Slow lane."""

from __future__ import annotations

import json
import os
import signal

import pytest

from agent import open_windows
from core.open_datasets import RECORDS_DIR_ENV, windows_with
from tests._agent_worker import AgentProcess
from tests._app_window import WindowProcess
from tests.fixtures.mini_dataset import build_mini_dataset
from tests.test_agent_worker_app import _configured, _snapshot

pytestmark = [pytest.mark.slow, pytest.mark.timeout(400)]

SEEN = {"open": True, "note": open_windows.OPEN}
NOT_SEEN = {"open": False, "note": open_windows.NOT_OPEN}


def _saved_groups(out) -> list[str]:
    return [g["name"] for g in json.loads((out / "pipeline_info.json").read_text())["sample_definitions"]["selections"]]


def test_saves_are_refused_until_the_window_has_moved_on(tmp_path, monkeypatch):
    root, other = _configured(tmp_path / "exp1"), build_mini_dataset(tmp_path / "other")
    out = root / "out"
    (tmp_path / "shortcut").symlink_to(root)
    monkeypatch.setenv(RECORDS_DIR_ENV, str(tmp_path / "state" / "open-datasets"))
    add = {"add": [{"name": "Early", "wells": ["A01"]}]}
    with WindowProcess(tmp_path) as window, AgentProcess(tmp_path) as worker:
        # The window has it by its root through a link, the agent by the folder the results are in.
        assert window.load(tmp_path / "shortcut")["open"] == str(tmp_path / "shortcut" / "out")
        opened = worker.ask("open_dataset", path=str(out))["result"]
        assert opened["open_in_a_window"] == SEEN and opened["cells"] == 144
        figure = worker.ask("draw_plot", kind="Bar Plots", channel="mcherry", timepoints_h=[24.0])["result"]["figure_id"]
        before = _snapshot(root)
        rules = {"cells": {"on_cutoffs": {"mcherry": 40}}}
        for method, params in (("save_groups", add), ("save_cell_rules", rules), ("save_plot", {"figure_id": figure, "title": "t"}),
                               ("remove_saved_plot", {"plot_id": "p1"})):
            error = worker.ask(method, **params)["error"]
            # A person's own plot is refused for being theirs before anything else.
            assert error["kind"] == "refused" and (error["message"] == open_windows.REFUSED or "by a person" in error["message"])
        assert _snapshot(root) == before

        window.load(other)
        assert worker.ask("describe_dataset")["result"]["open_in_a_window"] == NOT_SEEN
        saved = worker.ask("save_groups", **add)["result"]
        assert saved["changes"]["groups_added"] == ["Early"] and saved["note"] == open_windows.SAVED
        kept = worker.ask("save_cell_rules", **rules)["result"]
        assert {"channel": "mcherry", "on_above": 40.0} in kept["now"]["cutoffs"] and kept["note"] == open_windows.SAVED
        plot = worker.ask("save_plot", figure_id=figure, title="t")["result"]
        assert plot["note"] == open_windows.SAVED and _saved_groups(out) == ["Treated", "Early"]

        # The window reads what was saved when it opens the dataset again, and what it then saves keeps it.
        window.load(root)
        error = worker.ask("remove_saved_plot", plot_id=plot["plot_id"])["error"]
        assert error["message"] == open_windows.REFUSED
        window.close()
        assert json.loads((out / "pipeline_info.json").read_text())["cell_gating"]["thresh_frac_on"]["mcherry"] == 40
        assert windows_with(out) == 0 and list((tmp_path / "state" / "open-datasets").iterdir()) == []
        assert _saved_groups(out) == ["Treated", "Early"]
        # Written by the window as it closed, so the list this worker read is still the file's or it is told to look again.
        assert worker.ask("open_dataset", path=str(out))["result"]["open_in_a_window"] == NOT_SEEN
        assert worker.ask("remove_saved_plot", plot_id=plot["plot_id"])["result"]["removed"] is True


def test_a_window_that_was_killed_stops_nothing_and_the_worker_is_none(tmp_path, monkeypatch):
    root = _configured(tmp_path / "exp1")
    monkeypatch.setenv(RECORDS_DIR_ENV, str(tmp_path / "state" / "open-datasets"))
    with AgentProcess(tmp_path) as worker, WindowProcess(tmp_path) as window:
        assert worker.ask("open_dataset", path=str(root))["result"]["open_in_a_window"] == NOT_SEEN
        assert windows_with(root / "out") == 0
        window.load(root)
        assert worker.ask("describe_dataset")["result"]["open_in_a_window"] == SEEN
        os.kill(window.pid, signal.SIGKILL)
        window.proc.wait(60)
        assert len(list((tmp_path / "state" / "open-datasets").iterdir())) == 1
        assert worker.ask("save_groups", remove=["Treated"])["result"]["changes"]["groups_removed"] == ["Treated"]


def test_a_dataset_is_recorded_before_it_is_read_and_the_old_one_until_it_is_saved(viewer_app, tmp_path):
    """An agent's save that sees no window is then always one the window reads."""
    from core.open_datasets import WindowRecord

    first, second = build_mini_dataset(tmp_path / "first"), build_mini_dataset(tmp_path / "second")
    dataset, looks = viewer_app._app_state.dataset, []
    dataset.window_record = WindowRecord()
    viewer_app._load_path(first)
    assert (windows_with(first), windows_with(second)) == (1, 0)
    read, flush = viewer_app._read_pipeline_info, viewer_app._persistence.flush_all

    def look(what, call):
        def looked(*args, **kwargs):
            looks.append((what, windows_with(first), windows_with(second)))
            return call(*args, **kwargs)
        return looked

    viewer_app._read_pipeline_info = look("read", read)
    viewer_app._persistence.flush_all = look("saved", flush)
    viewer_app._load_path(second)
    assert ("read", 1, 1) in looks and ("saved", 1, 1) in looks and {row[1:] for row in looks} == {(1, 1)}
    assert (windows_with(first), windows_with(second)) == (0, 1)
    dataset.window_record.close()
