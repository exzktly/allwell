"""A worker thread changes no widget, and the controls show what its pass left.

A gating pass drops the cached statistics on its own thread
(``selection_controller.drop_cached_statistics``); the controls are refreshed on the interface thread when the pass
reports its end (``refresh_inclusion_controls``), and a pass whose end signal is dropped is followed by one that does.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6 import QtCore

from review.core import selection_controller as selection
from review.core.stats_cache_state import StatsCacheState

# The child's whole run is the first test's setup.
pytestmark = pytest.mark.timeout(660)

_CHILD = Path(__file__).with_name("_gating_thread_case.py")
_GATING = ("plain", "with_curation", "replaced", "replaced_by_a_failing_pass", "failed",
           "recomputed_over_a_running_pass", "recompute_fails", "behind_the_popup")
_OTHERS = ("auto_threshold", "optimizer", "quality_parameters", "fields_of_view")


@pytest.fixture(scope="module")
def passes(tmp_path_factory):
    folder = tmp_path_factory.mktemp("gating_threads")
    out = folder / "results.json"
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", HOME=str(folder), XDG_CONFIG_HOME=str(folder),
               ALLWELL_SCRATCH_DIR=str(folder / "scratch"))
    run = subprocess.run([sys.executable, str(_CHILD), str(out)], env=env, capture_output=True, text=True,
                         timeout=600)
    assert run.returncode == 0 and out.exists(), run.stdout[-4000:] + run.stderr[-4000:]
    return json.loads(out.read_text())


@pytest.mark.parametrize("name", (*_GATING, *_OTHERS, "dataset_switched"))
def test_no_widget_is_changed_off_the_interface_thread(passes, name):
    assert passes[name]["off_thread"] == []


@pytest.mark.parametrize("name, worker", [
    ("auto_threshold", "_AutoThresholdWorker"), ("optimizer", "_JobThread"), ("quality_parameters", "_JobThread"),
    ("fields_of_view", "_JobThread")])
def test_the_other_workers_did_run(passes, name, worker):
    assert worker in passes[name]["started"]


# The other workers' passes refresh these switches only when they change them, so only a gating pass is asked.
@pytest.mark.parametrize("name", (*_GATING, "dataset_switched"))
def test_the_statistics_switches_show_the_state_the_pass_left(passes, name):
    result = passes[name]
    assert result["shown"]
    assert result["shown"] == [result["state"]] * len(result["shown"])


@pytest.mark.parametrize("name", _GATING)
def test_a_gating_pass_cues_the_image_table_on_the_interface_thread(passes, name):
    assert passes[name]["cues_on_gui_thread"] and all(passes[name]["cues_on_gui_thread"])
    assert passes[name]["bar_visible"] is False


@pytest.mark.parametrize("name, errors, cancelled", [
    ("plain", [""], [False]),
    ("with_curation", [""], [False]),
    ("replaced", ["", ""], [True, False]),
    ("replaced_by_a_failing_pass", ["", "planted failure"], [True, False]),
    ("failed", ["planted failure"], [False]),
    ("recomputed_over_a_running_pass", [""], [True]),
    ("behind_the_popup", [""], [False]),
    ("dataset_switched", [""], [True]),
])
def test_each_pass_ends_as_it_was_meant_to(passes, name, errors, cancelled):
    assert (passes[name]["errors"], passes[name]["cancelled"]) == (errors, cancelled)


@pytest.mark.parametrize("end", ["ended", "cancelled"])
def test_the_pass_s_own_thread_drops_the_cached_statistics(passes, end):
    assert passes["unheard"][end] == [False, 1]


@pytest.mark.parametrize("name, expected", [
    ("invalidate_stats_cache", ["drop", "controls", ("cue", 5)]),
    ("invalidate_threshold_results", ["drop, populations kept", "controls", ("cue", 4)]),
])
def test_on_the_interface_thread_the_two_halves_keep_their_order(monkeypatch, name, expected):
    did: list = []
    image = SimpleNamespace(override_version=4)
    stats = SimpleNamespace(invalidate=lambda keep_populations=False: did.append(
        "drop, populations kept" if keep_populations else "drop"))
    ctx = SimpleNamespace(
        state=SimpleNamespace(stats_cache=stats, feature_slice=lambda _name: image),
        runtime=SimpleNamespace(image_table=SimpleNamespace(
            inclusion_changed_cb=lambda: did.append(("cue", image.override_version)))))
    monkeypatch.setattr(selection, "note_group_visibility_changed", lambda _ctx: did.append("controls"))

    getattr(selection, name)(ctx)

    assert did == expected


def _ctx():
    stats = StatsCacheState()
    stats.cache["kept"] = 1
    image = SimpleNamespace(override_version=4)
    return SimpleNamespace(state=SimpleNamespace(stats_cache=stats, feature_slice=lambda name: image)), image


def _on_a_thread(call):
    raised: list = []

    def run():
        try:
            call()
        except Exception as exc:      # noqa: BLE001 - handed back to the test
            raised.append(exc)

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    thread.join(30)
    assert not thread.is_alive()
    return raised


def test_the_worker_s_half_drops_the_statistics_from_any_thread(qapp):
    ctx, image = _ctx()
    assert _on_a_thread(lambda: selection.drop_cached_statistics(ctx)) == []
    assert (ctx.state.stats_cache.cache, image.override_version) == ({}, 5)


def test_with_no_application_there_is_no_interface_thread_to_ask_for(monkeypatch):
    monkeypatch.setattr(QtCore.QCoreApplication, "instance", lambda: None)
    assert _on_a_thread(selection._require_interface_thread) == []


@pytest.mark.parametrize("name", ["invalidate_stats_cache", "refresh_inclusion_controls",
                                  "note_group_visibility_changed", "invalidate_threshold_results"])
def test_refreshing_controls_off_the_interface_thread_raises(qapp, name):
    ctx, _image = _ctx()
    raised = _on_a_thread(lambda: getattr(selection, name)(ctx))
    assert [type(exc) for exc in raised] == [RuntimeError]
    assert "off the interface thread" in str(raised[0])
