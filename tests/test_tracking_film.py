"""Row K1, the pure half: what the track viewer works out before it draws (``film_compute``).

The cells of track 6 on ``A01`` field ``001`` are read from J13's tracked dataset through the page's own collection
(``collect.collect_wells``); a track with a gap is a hand-built cell table, because no field of that dataset has a link
across a missing timepoint until a correction makes one. Every number is the fixture's script: track 6 is nucleus 3 at
timepoint indices 4 to 7 (``02h00m`` to ``03h30m``), centre ``(20, 12)``, a 5 x 5 square of 25 pixels.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from review.features.tracking import film_compute
from review.features.tracking.film_compute import Frame
from tests._minimal_shell import load_dataset, minimal_shell
from tests.fixtures.tracked_dataset import build_tracked_dataset

pytest.importorskip("tifffile")

TOKENS = tuple(f"{i // 2:02d}h{(i % 2) * 30:02d}m" for i in range(12))


def _cells(rows):
    """A per-cell table with the columns ``track_frames`` reads, from ``(track, index, nucleus, row, col, area)``."""
    return pd.DataFrame(
        [{"track_id": t, "index": i, "fov": "001", "nucleus_id": n, "shape_centroid_row": r, "shape_centroid_col": c,
          "area_px": a} for t, i, n, r, c, a in rows])


def test_track_frames_of_track_6_on_the_dataset(qtbot, tmp_path):
    from review.data import track_store
    from review.features.tracking import collect

    track_store.clear_memo()
    ds = build_tracked_dataset(tmp_path / "ds", wells=("A01",), fovs=("001",), gap_fov=None)
    ctx, _window = minimal_shell(qtbot)
    load_dataset(ctx, ds.out_dir)
    data = collect.collect_wells(ctx, ["A01"], "gfp_mean_intensity")["A01"]
    frames = film_compute.track_frames(data.cells, 6, data.timepoints)
    assert [f.timepoint for f in frames] == ["02h00m", "02h30m", "03h00m", "03h30m"]
    assert [f.index for f in frames] == [4, 5, 6, 7]
    # the per-cell table names the field as the loaded rows do, "1"; the viewer maps it back to the archives' "001"
    assert {(f.fov, f.nucleus_id, f.centre_rc, f.area_px) for f in frames} == {("1", 3, (20.0, 12.0), 25.0)}
    track_store.clear_memo()


def test_a_link_across_a_missing_timepoint_leaves_a_none_and_the_list_is_the_span():
    cells = _cells([(9, i, 1, 8.0, 8.0 + i, 25) for i in (4, 5, 7, 8)])      # index 6 has no cell
    frames = film_compute.track_frames(cells, 9, TOKENS)
    assert len(frames) == 5 and frames[2] is None
    assert [f.index for f in frames if f is not None] == [4, 5, 7, 8]
    assert film_compute.track_frames(cells, 77, TOKENS) == []


def test_window_side_is_twice_the_equivalent_diameter_plus_the_padding_made_odd():
    assert film_compute.window_side(25) == 49
    assert film_compute.window_side(0) == 37 and film_compute.window_side(float("nan")) == 37


def test_centred_crop_puts_the_centre_pixel_at_the_middle_and_fills_past_the_edge():
    image = np.arange(64 * 64, dtype=np.float32).reshape(64, 64)
    crop = film_compute.centred_crop(image, (20, 12), 49, fill=-1)
    assert crop.shape == (49, 49) and crop[24, 24] == image[20, 12]
    assert (crop[:4] == -1).all() and (crop[:, :12] == -1).all()           # the window leaves the image there
    assert crop[4, 12] == image[0, 0]                                      # and not one pixel sooner
    corner = film_compute.centred_crop(image, (0, 0), 49)
    assert corner[24, 24] == image[0, 0]                                   # the cell is never shifted to fit
    mask = film_compute.valid_mask(image.shape, (20, 12), 49)
    assert int(mask.sum()) == 45 * 37                                      # image rows 0-44 by columns 0-36
    assert not mask[:4].any() and not mask[:, :12].any() and mask[4, 12] and mask[24, 24]


def test_a_centre_off_the_image_entirely_has_no_valid_pixel():
    assert not film_compute.valid_mask((64, 64), (500.0, 500.0), 49).any()
    assert (film_compute.centred_crop(np.ones((64, 64)), (500, 500), 49, fill=7) == 7).all()


def test_track_window_is_one_pair_for_the_whole_track():
    a = np.arange(0, 1000, dtype=float).reshape(25, 40)
    b = np.arange(1000, 2000, dtype=float).reshape(25, 40)
    ones = np.ones_like(a, dtype=bool)
    lo, hi = film_compute.track_window([a, b], [ones, ones])
    assert (round(lo, 3), round(hi, 3)) == (19.99, 1997.001)
    # the second array's pixels are all fill: only the first array's own percentiles count
    lo, hi = film_compute.track_window([a, b], [ones, np.zeros_like(ones)])
    assert (round(lo, 3), round(hi, 3)) == (round(float(np.percentile(a, 1.0)), 3), round(float(np.percentile(a, 99.9)), 3))
    assert film_compute.track_window([], []) is None
    assert film_compute.track_window([None], [None]) is None


def test_load_order_goes_outward_from_the_frame_on_show_and_skips_what_it_is_told():
    assert film_compute.load_order(5, 2) == [2, 3, 1, 4, 0]
    assert film_compute.load_order(5, 0) == [0, 1, 2, 3, 4]
    assert film_compute.load_order(5, 4) == [4, 3, 2, 1, 0]
    assert film_compute.load_order(5, 2, skip={3, 0}) == [2, 1, 4]


def test_scale_bar_is_the_largest_round_length_within_a_third_of_the_window():
    assert film_compute.scale_bar(None, 49) is None
    assert film_compute.scale_bar(0.65, 49) == (10, 10 / 0.65)             # 16.3 px fits in a third of 49; 20 um does not
    assert film_compute.scale_bar(1.0, 2) is None                           # not even 1 um fits in a third of two pixels


def test_the_facts_line_names_the_start_the_fate_the_length_and_the_generation():
    hours = tuple(i * 0.5 for i in range(12))
    text = film_compute.facts_text(
        start="born", fate="divided", first_index=4, last_index=7, parent_id=2, n_frames=4, hours_per_frame=0.5,
        generation=1, hours=hours, n_timepoints=12, corrected=False)
    assert text == "Born 2 h from #2 · divided 3.5 h · 4 frames (2 h) · generation 1"
    assert film_compute.facts_text(
        start="first_frame", fate="present_at_end", first_index=0, last_index=11, parent_id=None, n_frames=12,
        hours_per_frame=None, generation=0, hours=None, n_timepoints=12,
        corrected=True) == "First frame · present at end · 12 frames · generation 0 · corrected"
    assert film_compute.start_phrase("after_gap", 6, None, None) == "After a gap at frame 7"
    assert film_compute.start_phrase("appeared", 3, None, hours) == "Appeared 1.5 h"
    assert film_compute.fate_phrase("before_gap", 5, hours, 12) == "before a gap at 3 h"
    assert film_compute.fate_phrase("left_field", 5, hours, 12) == "left the field 2.5 h"
    assert film_compute.fate_phrase("lost", 5, None, 12) == "lost after frame 6"


def test_a_frame_is_a_value():
    assert Frame("001", "02h00m", 4, 3, (20.0, 12.0), 25.0) == Frame("001", "02h00m", 4, 3, (20.0, 12.0), 25.0)


def test_a_fractional_centre_is_rounded_to_the_nearest_pixel_not_cut_off():
    import numpy as np

    image = np.arange(50 * 50).reshape(50, 50)
    crop = film_compute.centred_crop(image, (20.6, 12.6), 5)
    assert crop[2, 2] == image[21, 13]                                           # int() would have said image[20, 12]
    valid = film_compute.valid_mask(image.shape, (0.6, 0.6), 5)
    assert valid[1, 1] and not valid[0, 0]                                       # centre (1, 1): window pixel (1, 1) is image (0, 0)


# ── Row K2: relatives ─────────────────────────────────────────────────────────────────────────────────────────


def _tracks(rows):
    """A per-track table from ``(track_id, parent_track_id)``, the parent column nullable as ``collect`` writes it."""
    return pd.DataFrame({"track_id": [t for t, _p in rows],
                         "parent_track_id": pd.array([p for _t, p in rows], dtype="Int64")})


def test_relatives_are_the_parent_and_the_daughters_the_table_names_and_nothing_else():
    table = _tracks([(1, None), (2, None), (6, 2), (9, 6), (8, 6), (7, 2), (10, 99)])
    assert film_compute.relatives(table, 6) == film_compute.Relatives(2, (8, 9))      # the daughters ascending, not in row order
    assert film_compute.relatives(table, 2) == film_compute.Relatives(None, (6, 7))
    assert film_compute.relatives(table, 1) == film_compute.Relatives(None, ())
    assert not film_compute.relatives(table, 1) and film_compute.relatives(table, 8)
    # a deletion can leave a parent that is no track of the table, or an only child: the table is what is shown
    assert film_compute.relatives(table, 10) == film_compute.Relatives(99, ())
    assert film_compute.relatives(table, 7) == film_compute.Relatives(2, ())


def test_a_table_without_the_column_or_the_track_has_no_relatives():
    assert film_compute.relatives(pd.DataFrame({"track_id": [1, 2]}), 1) == film_compute.Relatives(None, ())
    assert film_compute.relatives(_tracks([(1, None)]), 5) == film_compute.Relatives(None, ())
    assert film_compute.relatives(None, 1) == film_compute.Relatives(None, ())
