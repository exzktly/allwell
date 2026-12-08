"""Display units for the Tracking page (tracker H4): which unit a number is shown in, and what the label says."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from review.domain.track_time import Interval
from review.features.tracking.units_compute import (
    header_unit, lag_label, make_units, msd_label, pixel_size_um, scale_lag, scale_msd, to_display,
)

TPS = ["T0", "T1", "T2"]


def _record(*sizes):
    """A record with one ``{"x", "y"}`` pixel size per timepoint token, in order."""
    return {"timepoints": {tp: {"pixel_size_um": {"x": x, "y": y}} for tp, (x, y) in zip(TPS, sizes)}}


HALF_HOUR = Interval(0.5, "acquisition", False)


def _table():
    return pd.DataFrame({
        "track_id": [1, 2],
        "path_px": [100.0, 40.0], "net_px": [60.0, 20.0], "mean_step_px": [10.0, 4.0],
        "straightness": [0.6, 0.5], "span_frames": [4, 8], "cycle_frames": [3.0, np.nan],
    })


@pytest.mark.parametrize("pixel, pixel_why, interval, speed, label", [
    (0.5, "", HALF_HOUR, 10.0, "Speed (µm/h)"),                  # 10 px/frame * 0.5 µm/px / 0.5 h
    (None, "there is no acquisition record", HALF_HOUR, 20.0, "Speed (px/h)"),
    (0.5, "", None, 5.0, "Speed (µm/frame)"),
    (None, "there is no acquisition record", None, 10.0, "Speed (px/frame)"),
    (0.4, "", HALF_HOUR, 8.0, "Speed (µm/h)"),                  # a pixel size that is not the interval's twin
])
def test_speed_is_converted_by_whichever_of_the_two_are_known(pixel, pixel_why, interval, speed, label):
    shown, labels = to_display(_table(), make_units(pixel, pixel_why, interval))
    assert shown["speed"].tolist()[0] == pytest.approx(speed)
    assert labels["speed"] == label
    assert shown["speed"].tolist()[1] == pytest.approx(speed * 0.4)


def test_every_display_column_and_label_in_the_two_known_case():
    shown, labels = to_display(_table(), make_units(0.4, "", HALF_HOUR))
    assert shown["path"].tolist() == pytest.approx([40.0, 16.0])
    assert shown["net"].tolist() == pytest.approx([24.0, 8.0])
    assert shown["span"].tolist() == pytest.approx([2.0, 4.0])
    assert shown["cycle"].tolist()[0] == pytest.approx(1.5) and np.isnan(shown["cycle"].tolist()[1])
    assert shown["straightness"].tolist() == [0.6, 0.5]                  # a ratio is not converted
    assert labels == {"path": "Path (µm)", "net": "Net displacement (µm)", "speed": "Speed (µm/h)",
                      "span": "Track length (h)", "cycle": "Cell cycle (h)"}


def test_every_display_column_and_label_in_the_neither_known_case():
    shown, labels = to_display(_table(), make_units(None, "there is no acquisition record", None))
    assert shown["path"].tolist() == [100.0, 40.0]
    assert shown["span"].tolist() == [4.0, 8.0]
    assert labels == {"path": "Path (px)", "net": "Net displacement (px)", "speed": "Speed (px/frame)",
                      "span": "Track length (frames)", "cycle": "Cell cycle (frames)"}


def test_a_length_in_micrometres_with_durations_in_frames_and_the_reverse():
    _, um_frames = to_display(_table(), make_units(0.5, "", None))
    assert (um_frames["path"], um_frames["span"]) == ("Path (µm)", "Track length (frames)")
    shown, px_hours = to_display(_table(), make_units(None, "", HALF_HOUR))
    assert (px_hours["path"], px_hours["span"]) == ("Path (px)", "Track length (h)")
    assert shown["path"].tolist() == [100.0, 40.0] and shown["span"].tolist() == [2.0, 4.0]


def test_the_stored_columns_are_untouched_and_the_input_is_not_changed():
    table = _table()
    before = table.copy()
    shown, _ = to_display(table, make_units(0.4, "", HALF_HOUR))
    for column in ("path_px", "net_px", "mean_step_px", "span_frames", "cycle_frames", "straightness"):
        pd.testing.assert_series_equal(shown[column], before[column])
    pd.testing.assert_frame_equal(table, before)


def test_a_column_the_table_lacks_gives_no_display_column():
    shown, labels = to_display(_table()[["track_id", "path_px"]], make_units(0.5, "", HALF_HOUR))
    assert list(labels) == ["path"] and "speed" not in shown.columns


def test_header_unit_in_every_case():
    um_h = make_units(0.5, "", HALF_HOUR)
    px_h = make_units(None, "", HALF_HOUR)
    um_f = make_units(0.5, "", None)
    px_f = make_units(None, "", None)
    assert [header_unit(u, "speed") for u in (um_h, px_h, um_f, px_f)] == ["µm/h", "px/h", "µm/frame", "px/frame"]
    assert [header_unit(u, "time") for u in (um_h, px_f)] == ["h", "frame"]
    assert [header_unit(u, "length") for u in (um_h, px_f)] == ["µm", "px"]
    assert (um_h.length, um_h.time, px_f.length, px_f.time) == ("µm", "h", "px", "frame")
    with pytest.raises(ValueError):
        header_unit(um_h, "area")


def test_msd_and_lag_labels_and_scaling():
    um_h = make_units(0.5, "", HALF_HOUR)
    px_f = make_units(None, "", None)
    assert (msd_label(um_h), lag_label(um_h)) == ("MSD (µm²)", "Lag (h)")
    assert (msd_label(px_f), lag_label(px_f)) == ("MSD (px²)", "Lag (frames)")
    assert scale_msd([4.0, 8.0], um_h).tolist() == [1.0, 2.0]            # squared: 0.5 * 0.5, not 0.5
    assert scale_msd([4.0, 8.0], px_f).tolist() == [4.0, 8.0]
    assert scale_lag([1, 2, 4], um_h).tolist() == [0.5, 1.0, 2.0]
    assert scale_lag([1, 2, 4], px_f).tolist() == [1.0, 2.0, 4.0]


def test_pixel_size_for_an_agreeing_record():
    assert pixel_size_um(_record((0.5, 0.5), (0.5, 0.5), (0.5, 0.5)), TPS) == (0.5, "")
    assert pixel_size_um(_record((0.5, 0.5), (0.5002, 0.5), (0.5, 0.5002)), TPS) == (0.5, "")   # within 0.1%


@pytest.mark.parametrize("record, why", [
    (None, "there is no acquisition record"),
    (_record((0.5, 0.5), (0.5, 0.5), (0.5, 0.5)) | {"timepoints": {"T0": {"pixel_size_um": {"x": 0.5, "y": 0.5}},
                                                                  "T1": {"pixel_size_um": {"x": 0.5, "y": 0.5}}}},
     "the acquisition record has no pixel size for timepoint T2"),
    (_record((0.5, 0.5), (0.5, None), (0.5, 0.5)), "the acquisition record has no pixel size for timepoint T1"),
    (_record((0.5, 0.5), (0.5, 0.5), (0.0, 0.0)), "the acquisition record has no pixel size for timepoint T2"),
    (_record((0.5, 0.5), (float("nan"), 0.5), (0.5, 0.5)), "the acquisition record has no pixel size for timepoint T1"),
    (_record((0.5, 0.5), (0.65, 0.65), (0.5, 0.5)), "the pixel size changes between timepoints"),
    (_record((0.5, 0.5), (0.5, 0.65), (0.5, 0.5)), "the pixel size changes between timepoints"),
    (_record((0.5, 0.6), (0.5, 0.6), (0.5, 0.6)), "the pixels are not square"),
])
def test_pixel_size_refusals_name_their_reason(record, why):
    assert pixel_size_um(record, TPS) == (None, why)


def test_a_pixel_size_that_changes_is_not_called_non_square():
    # x differs from y here too, but the record disagrees with itself first
    assert pixel_size_um(_record((0.5, 0.6), (0.65, 0.7)), TPS[:2])[1] == "the pixel size changes between timepoints"


def test_the_notes_carry_the_pixel_reason_and_the_uneven_sentence():
    assert make_units(0.5, "", HALF_HOUR).notes == ()
    assert make_units(None, "there is no acquisition record", None).notes == ()      # nothing to explain
    note = make_units(None, "the pixels are not square", None).notes
    assert len(note) == 1 and "the pixels are not square" in note[0]
    uneven = make_units(0.5, "", Interval(0.5, "acquisition", True))
    assert uneven.notes == ("Frames are unevenly spaced; times use the median interval of 30 min.",)
    both = make_units(None, "the pixel size changes between timepoints", Interval(0.1, "timepoints", True))
    assert len(both.notes) == 2
    assert both.notes[1] == "Frames are unevenly spaced; times use the median interval of 6 min."
    assert make_units(0.5, "", HALF_HOUR).hours_per_frame == 0.5


@pytest.mark.parametrize("record", [
    _record((0.5, 0.6), (0.5, 0.6), (0.5, 0.6)),                 # not square
    _record((0.5, 0.5), (0.65, 0.65), (0.5, 0.5)),               # changes between timepoints
])
def test_a_record_that_exists_but_cannot_give_a_size_is_still_in_pixels(record):
    pixel, why = pixel_size_um(record, TPS)
    shown, labels = to_display(_table(), make_units(pixel, why, HALF_HOUR))
    assert labels["speed"] == "Speed (px/h)" and labels["path"] == "Path (px)"
    assert shown["speed"].tolist()[0] == pytest.approx(20.0)
    assert make_units(pixel, why, HALF_HOUR).um_per_px is None


def test_no_timepoints_says_so_and_not_that_the_pixel_size_is_missing():
    assert pixel_size_um(_record(), []) == (None, "there are no timepoints")


def test_an_unreadable_record_is_not_silent_and_a_missing_one_adds_no_note():
    why = "the acquisition record cannot be read (Cannot read /x/in/acquisition.json: boom)"
    pixel, reason = pixel_size_um(None, TPS, record_why=why)
    assert (pixel, reason) == (None, why)
    assert make_units(pixel, reason, None).notes == (
        "Lengths are in pixels: the acquisition record cannot be read (Cannot read /x/in/acquisition.json: boom).",)
    pixel, reason = pixel_size_um(None, TPS, record_why="there is no acquisition record")
    assert make_units(pixel, reason, None).notes == ()
    assert make_units(*pixel_size_um(None, TPS), None).notes == ()


def test_the_pixel_size_tolerance_is_a_tenth_of_a_percent_of_the_larger():
    inside = _record((0.5, 0.5), (0.5 * 1.0009, 0.5), (0.5, 0.5))
    outside = _record((0.5, 0.5), (0.5 * 1.0012, 0.5), (0.5, 0.5))
    assert pixel_size_um(inside, TPS) == (0.5, "")
    assert pixel_size_um(outside, TPS) == (None, "the pixel size changes between timepoints")
    # x against y obeys the same tolerance
    assert pixel_size_um(_record((0.5, 0.5 * 1.0009)), TPS[:1]) == (0.5, "")
    assert pixel_size_um(_record((0.5, 0.5 * 1.0012)), TPS[:1]) == (None, "the pixels are not square")


def test_the_uneven_tolerance_is_ten_percent_of_the_median_step():
    from review.domain.track_time import frame_interval

    tps = ["T0", "T1", "T2", "T3"]
    for last_step, uneven in ((1.09, False), (1.11, True)):                # median step 1.0; 9% in, 11% out
        got = frame_interval(tps, recorded=dict(zip(tps, (0.0, 1.0, 2.0, 2.0 + last_step))))
        assert (got.hours, got.uneven) == (1.0, uneven)
