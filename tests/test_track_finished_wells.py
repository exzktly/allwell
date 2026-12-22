"""Finished wells without tracks: which they are, and that a run on this computer says how many.

A tracked run skips a well that is already finished, and the tracking step, which follows a well's analysis, never
sees it. ``pipeline.tracking_launch.wells_without_tracks`` answers which of those wells have no usable tracks, and the
real well pool logs the count once. ``tests/test_track_finished_note.py`` holds the remote run's own sentence.
"""

from __future__ import annotations

import json
import logging

import pytest

import pipeline.tracking_launch as tl
import process_microscopy as pm
from pipeline.tracking_launch import wells_without_tracks
from tests._pipeline_plate import _plate, run_main, stubbed_segmenter  # noqa: F401 — a fixture, used by name
from tests.test_track_launch import make_stub

_SENTENCE = ("Tracking: {n} well(s) are already analysed and will not be tracked. To track them, choose Redo it under "
             "If a well already has output, or name them under Force these wells.")


@pytest.fixture(autouse=True)
def _a_node_local_folder_of_its_own(tmp_path, monkeypatch):
    monkeypatch.setattr(tl, "_node_local_folder", lambda: tmp_path / "node-local")
    (tmp_path / "node-local").mkdir()


def _record(out, well, content) -> None:
    (out / "tracks").mkdir(parents=True, exist_ok=True)
    (out / "tracks" / f"{well}_record.json").write_text(content if isinstance(content, str) else json.dumps(content))


def _fields(*statuses) -> dict:
    return {"well": "x", "fields": {str(i): {"status": s} for i, s in enumerate(statuses, 1)}}


def test_only_a_record_with_a_tracked_field_counts(tmp_path):
    _record(tmp_path, "A01", _fields("failed", "tracked"))
    _record(tmp_path, "B02", {**_fields("tracked"), "not_tracked": {"status": "skipped", "reason": "no"}})
    _record(tmp_path, "C03", _fields("failed", "skipped"))
    assert wells_without_tracks(tmp_path, ["A01", "B02", "C03", "D04"]) == ["B02", "C03", "D04"]


@pytest.mark.parametrize("content", ["{ not json", "[1]", '"tracked"', {"fields": []}, {"fields": {"1": "tracked"}}, {}])
def test_a_record_that_cannot_say_a_field_was_tracked_means_no_tracks(tmp_path, content):
    _record(tmp_path, "A01", content)
    assert wells_without_tracks(tmp_path, ["A01"]) == ["A01"]


def test_labels_are_compared_canonically_and_kept_as_given(tmp_path):
    _record(tmp_path, "A1", _fields("tracked"))
    _record(tmp_path, "B02", _fields("tracked"))
    assert wells_without_tracks(tmp_path, ["C3", "A01", "B2"]) == ["C3"]


def test_with_no_tracks_folder_every_well_is_without_and_no_well_gives_none(tmp_path):
    assert wells_without_tracks(tmp_path / "out with spaces", ["B02", "A01"]) == ["B02", "A01"]
    assert wells_without_tracks(tmp_path, []) == []


def test_a_local_rerun_says_which_finished_wells_are_not_tracked(tmp_path, monkeypatch, stubbed_segmenter, caplog):
    """The skip is the real pool's, so the second run keeps it: every well is skipped and no worker is started."""
    plate = _plate(tmp_path)
    run_main(monkeypatch, plate, extra=("--track", "greedy", "--track_python", "/nowhere"))
    with caplog.at_level(logging.INFO):
        run_main(monkeypatch, plate, serial_pool=False,
                 extra=("--track", "greedy", "--track_python", str(make_stub(tmp_path))))
    said = [r for r in caplog.records if r.getMessage().startswith("Tracking:")]
    assert [(r.getMessage(), r.levelno) for r in said] == [(_SENTENCE.format(n=1), logging.INFO)]


def test_an_untracked_rerun_says_nothing(tmp_path, monkeypatch, stubbed_segmenter, caplog):
    plate = _plate(tmp_path)
    run_main(monkeypatch, plate)
    with caplog.at_level(logging.INFO):
        run_main(monkeypatch, plate, serial_pool=False)
    assert any(r.getMessage().startswith("SKIP well C01") for r in caplog.records), "the well was not skipped"
    assert [r.getMessage() for r in caplog.records if r.getMessage().startswith("Tracking:")] == []


def test_a_rerun_whose_finished_wells_all_have_tracks_says_nothing(tmp_path, monkeypatch, stubbed_segmenter, caplog):
    plate = _plate(tmp_path)
    run_main(monkeypatch, plate)
    _record(plate / "out", "C01", _fields("tracked"))
    with caplog.at_level(logging.INFO):
        run_main(monkeypatch, plate, serial_pool=False,
                 extra=("--track", "greedy", "--track_python", "/nowhere"))
    assert [r.getMessage() for r in caplog.records if r.getMessage().startswith("Tracking:")] == []


def test_the_pool_gives_the_skipped_wells_once_even_when_it_has_nothing_else_to_do(tmp_path):
    called: list[list[str]] = []

    def pool(items, finished):
        pm._run_well_worker_pool(
            items=[(w, tmp_path / f"{w}.zip") for w in items], output_dir=tmp_path / "out", workers=1, force=False,
            incremental=False, force_cpu=True, threads_per_worker=1, shared_kwargs_template={}, mode_label="Zip",
            stale_sweep=lambda out: None, output_exists=lambda w: w in finished, submit_task=None,
            on_skipped=called.append)

    pool(["A01", "B02", "C03"], {"A01", "B02", "C03"})
    assert called == [["A01", "B02", "C03"]]
    called.clear()
    pool([], set())
    assert called == []


def test_the_pool_gives_only_the_skipped_wells_when_others_are_processed(tmp_path, monkeypatch):
    from tests.test_well_worker_pool import _FakeFuture, _patch

    _patch(monkeypatch)
    called: list[list[str]] = []
    pm._run_well_worker_pool(
        items=[(w, tmp_path / f"{w}.zip") for w in ("A01", "B02", "C03")], output_dir=tmp_path / "out", workers=1,
        force=False, incremental=False, force_cpu=True, threads_per_worker=1, shared_kwargs_template={},
        mode_label="Zip", stale_sweep=lambda out: None, output_exists=lambda w: w != "B02",
        submit_task=lambda executor, well, path: _FakeFuture(([], [])), on_skipped=called.append)
    assert called == [["A01", "C03"]]
