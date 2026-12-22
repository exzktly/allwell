"""``tracking.track_frames``: the frames a track has, a missing timepoint a step of its own (CLAUDE.md §7 #3: not a skipped one)."""

from __future__ import annotations

from types import SimpleNamespace

import pandas as pd
import pytest

# The tracking feature is removable (``tests/test_track_feature_removable.py``): without it this file has nothing to test.
collect = pytest.importorskip("review.features.tracking.collect", reason="the Tracking feature is not in this build")
controller = pytest.importorskip("review.features.tracking.controller", reason="the Tracking feature is not in this build")


def _cells(rows):
    return pd.DataFrame([{"track_id": 5, "index": i, "fov": f, "timepoint": t, "nucleus_id": n, "shape_centroid_row": 1.0,
                          "shape_centroid_col": 2.0, "area_px": 9.0} for i, f, t, n in rows])


def _service(monkeypatch, cells, kind="usable", timepoints=("0", "1", "2", "3", "4")):
    data = SimpleNamespace(status=SimpleNamespace(kind=kind), cells=cells, timepoints=timepoints)
    monkeypatch.setattr(collect, "collect_wells", lambda ctx, wells, column: {"A01": data})
    monkeypatch.setattr(controller, "chosen", lambda ctx: SimpleNamespace(column="x"))
    return lambda track=5: controller.track_frames(None, "A01", track)


def test_a_timepoint_the_track_has_no_cell_at_is_a_step_with_no_nucleus_and_the_field_it_fell_in(monkeypatch):
    frames, ends_early = _service(monkeypatch, _cells([(1, "F002", "1", 14), (3, "F002", "3", 15), (4, "F003", "4", 16)]))()
    # index 2 has no cell: a step of its own at that timepoint, in the field of the frame before it (rules out dropping it)
    assert frames == [("F002", "1", 14), ("F002", "2", None), ("F002", "3", 15), ("F003", "4", 16)]
    assert ends_early is False                                  # its last frame is the movie's last timepoint: it has not ended


def test_a_track_whose_last_frame_is_before_the_movie_s_last_timepoint_ends_early(monkeypatch):
    frames, ends_early = _service(monkeypatch, _cells([(0, "F1", "0", 3), (1, "F1", "1", 3), (2, "F1", "2", 4)]))()
    assert [f[1] for f in frames] == ["0", "1", "2"] and ends_early is True       # the movie runs to index 4


def test_a_well_without_usable_tracks_and_a_track_that_is_not_there_have_no_frames(monkeypatch):
    assert _service(monkeypatch, _cells([(1, "F1", "1", 1)]), kind="none")() is None
    assert _service(monkeypatch, _cells([(1, "F1", "1", 1)]))(track=99) is None
