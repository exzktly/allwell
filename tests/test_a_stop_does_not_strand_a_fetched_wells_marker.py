"""A Stop that lands between a well's output arriving and its settings marker being pulled must not leave the well
marked as measured with unknown settings.

``test_a_stopped_batched_run_resumes_without_sending_the_plate_again`` failed one local run in three with "Fill in
what's missing cannot add to A01: it was measured with other settings": the Stop cancelled the small pull of A01's
``.aw_settings`` marker, ``pull_settings_marker`` recorded the sentinel ``unknown-fetch-failed``, the remote copy was
deleted, and the incremental resume refused the well. The fix pulls the bookkeeping files once more without the Stop
(``services.remote_finished_wells.pull_again_after_a_stop``); this drives the Fetcher's own method with a transport whose pull
fails exactly when the stop event is set.
"""

from __future__ import annotations

import json
import threading
from types import SimpleNamespace

from services import remote_fetch
from services.remote_finished_wells import UNKNOWN_SETTINGS


def _fetcher(tmp_path, *, stopped: bool):
    stop = threading.Event()
    if stopped:
        stop.set()
    run = SimpleNamespace(remote_output_dir="/r/out", local_output_dir=tmp_path,
                          merges_into_local=lambda well: False)
    return SimpleNamespace(host=object(), run=run, _stop=stop)


def _marker(tmp_path) -> str:
    return json.loads((tmp_path / ".aw_settings" / "A01.json").read_text())["digest"]


def _transport(monkeypatch, *, fails_when_stopped: bool, always_fails: bool = False):
    calls = []

    def pull(host, remote_path, dest, *, stop_event=None, timeout=60, what="a file"):
        calls.append((remote_path, stop_event is not None and stop_event.is_set()))
        if always_fails or (fails_when_stopped and stop_event is not None and stop_event.is_set()):
            return False
        if not remote_path.endswith("A01.json"):
            return False                      # the host holds no finished-groups record: not what this test is about
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(json.dumps({"well": "A01", "digest": "real-digest"}))
        return True

    monkeypatch.setattr(remote_fetch, "pull_small_file", pull)
    return calls


def test_a_marker_pull_the_stop_cut_is_made_again_and_the_real_digest_is_recorded(tmp_path, monkeypatch):
    calls = _transport(monkeypatch, fails_when_stopped=True)
    remote_fetch.Fetcher._pull_settings_marker(_fetcher(tmp_path, stopped=True), "A01")
    assert _marker(tmp_path) == "real-digest"
    assert ("/r/out/.aw_settings/A01.json", False) in calls, calls     # the second attempt ran without the stop


def test_a_marker_pull_that_fails_on_its_own_is_still_recorded_as_unknown(tmp_path, monkeypatch):
    _transport(monkeypatch, fails_when_stopped=False, always_fails=True)
    remote_fetch.Fetcher._pull_settings_marker(_fetcher(tmp_path, stopped=True), "A01")
    assert _marker(tmp_path) == UNKNOWN_SETTINGS


def test_without_a_stop_a_failed_pull_is_not_repeated(tmp_path, monkeypatch):
    calls = _transport(monkeypatch, fails_when_stopped=False, always_fails=True)
    remote_fetch.Fetcher._pull_settings_marker(_fetcher(tmp_path, stopped=False), "A01")
    assert [c for c in calls if c[0].endswith(".aw_settings/A01.json")] == [("/r/out/.aw_settings/A01.json", False)]
    assert _marker(tmp_path) == UNKNOWN_SETTINGS
