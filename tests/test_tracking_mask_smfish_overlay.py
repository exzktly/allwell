"""Row M9: smFISH spot counts inside edited outlines are an overlay, and the run's CSV keeps the original counts.

*Apply global threshold* counts, inside each nucleus label of the run's label archive, the pixels of the smFISH image above
one threshold and writes the counts into the run's per-well CSV, recording the threshold in the sidecar. An edited cell has a
different outline, and the CSV is never rewritten for an edit (decision D5), so the Tracking feature's mask-edit projector
counts the reshaped and created cells in the **effective** outline at the saved threshold and carries the counts onto every
page. The dataset is ``test_tracking_mask_projector``'s (nucleus 2 is a 5 x 5 square, rows 22 to 26, columns 10 to 14, whose
CSV count is ``3``) with an smFISH image added to the archive, so every expected number is counted by hand:

======================  =====  =====  ==========================================================
pixel (row, column)     value  where
======================  =====  =====  ==========================================================
(22, 10)                9000   nucleus 2, inside the 3 x 3 redraw (rows 22-24, columns 10-12)
(23, 11)                6000   nucleus 2, inside the redraw
(26, 14)                9000   nucleus 2, outside the redraw (in the old outline only)
(8, 8)                  9000   nucleus 1 (a neighbour no edit touches)
(50, 50)                9000   empty ground, inside the drawn cell (rows 50-55, columns 50-55)
(52, 53)                6000   inside the drawn cell
(56, 56)                9000   empty ground, outside the drawn cell
======================  =====  =====  ==========================================================

At threshold 5000 the redraw holds 2 spots (the old outline held 3) and the drawn cell 2; at 7000 each holds 1.
Every expectation names the wrong implementation it excludes (CLAUDE.md section 7.8).
"""

from __future__ import annotations

import io
import json
import os
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("pyarrow.parquet")
pytest.importorskip("tifffile")

import tifffile  # noqa: E402

from review.data import data_loading as dl  # noqa: E402
from review.data.smfish_frames import spot_counts  # noqa: E402
from review.features.tracking import _mask_projector as projector  # noqa: E402
from review.persistence import smfish as smfish_persist  # noqa: E402
from tests.test_tracking_mask_projector import (  # noqa: E402
    EMPTY_GROUND,
    FIRST,
    INSIDE_NUCLEUS_2,
    WELL,
    World,
    _build,
    _cell,
)

COLUMN = "w3cy5_smfish_count"
CHANNEL = "w3cy5"
MEMBER = f"exp_W3CY5_{WELL}_001_{FIRST}_smfish.tif"
SPOTS = {(22, 10): 9000, (23, 11): 6000, (26, 14): 9000, (8, 8): 9000, (50, 50): 9000, (52, 53): 6000, (56, 56): 9000}
LOW, HIGH = 5000.0, 7000.0


def _smfish_image() -> np.ndarray:
    image = np.zeros((64, 64), dtype=np.float32)
    for (row, col), value in SPOTS.items():
        image[row, col] = value
    return image


def _add_smfish_image(world: World) -> None:
    buf = io.BytesIO()
    tifffile.imwrite(buf, _smfish_image())
    with zipfile.ZipFile(world.out_dir / f"{WELL}_out.zip", "a") as archive:
        archive.writestr(MEMBER, buf.getvalue())


def _apply(world: World, threshold: float) -> None:
    """What the end of *Apply global threshold* leaves: the threshold recorded in the sidecar (the real writer)."""
    smfish_persist.save_threshold(world.ctx, CHANNEL, threshold)


@pytest.fixture
def world(tmp_path) -> World:
    built = _build(tmp_path)
    _add_smfish_image(built)
    yield built
    projector.forget()


def _csv_bytes(world: World) -> bytes:
    return world.csv.read_bytes()


def test_a_redrawn_cell_shows_the_count_in_its_new_outline_and_the_csv_keeps_the_run_s(world):
    _apply(world, LOW)
    before_csv = _csv_bytes(world)
    assert _cell(world.rows(), 2)[COLUMN] == 3, "the run's count, before any edit"
    world.write(world.op("redraw", label=2, polygon=INSIDE_NUCLEUS_2))
    frame = world.reload()
    cell = _cell(frame, 2)
    # a page that keeps the old value reads 3 (the CSV); one that leaves the column blank reads NaN; counting in the old
    # outline gives 3 as well; the new outline holds the spots at (22, 10) and (23, 11) only
    assert cell[COLUMN] == 2
    assert cell["mask_edited"] == 1
    assert _csv_bytes(world) == before_csv, "an edit never rewrites the run's CSV (decision D5)"
    assert pd.read_csv(world.csv)[COLUMN].tolist() == [3] * len(pd.read_csv(world.csv))


def test_a_collector_reads_the_count_too(world):
    _apply(world, LOW)
    world.write(world.op("redraw", label=2, polygon=INSIDE_NUCLEUS_2))
    frame = world.reload()
    values = dl._all_fluor_values_filtered(frame, val_col=COLUMN)
    # the page's own collector: two cells in the first frame are NaN-free now, and the redrawn one contributes its own 2
    assert not np.isnan(values).any()
    assert (values == 2).sum() == 1 and (values == 3).sum() == len(values) - 1


def test_a_created_cell_gets_the_count_inside_its_outline(world):
    _apply(world, LOW)
    label = world.next_label()
    world.write(world.op("add", label=label, polygon=EMPTY_GROUND))
    frame = world.reload()
    cell = _cell(frame, label)
    # NaN is what a created cell showed before; (56, 56) lies outside the 6 x 6 outline and must not be counted
    assert cell[COLUMN] == 2
    assert cell["mask_created"] == 1


def test_the_cells_beside_an_edit_keep_the_run_s_count(world):
    _apply(world, LOW)
    world.write(world.op("redraw", label=2, polygon=INSIDE_NUCLEUS_2))
    frame = world.reload()
    # an overlay that recounted everything in the field-frame, or that overwrote them with NaN, changes nucleus 1
    assert _cell(frame, 1)[COLUMN] == 3
    assert _cell(frame, 1)["mask_edited"] == 0


def test_a_cell_s_count_reads_only_its_own_pixels(world):
    """The premise the overlay rests on: counting a cell no edit touched gives the same number in the original and the
    edited label image, so leaving the neighbours to the CSV is exact."""
    from review.data import effective_mask

    archive = world.out_dir / f"{WELL}_out.zip"
    member = next(m for m in zipfile.ZipFile(archive).namelist() if m.endswith("_labels.tif") and FIRST in m)
    original = effective_mask.read_label_frame(archive, member)
    edited = original.copy()
    edited[original == 2] = 0
    edited[22:25, 10:13] = 2                      # nucleus 2 redrawn as the 3 x 3 square
    edited[50:56, 50:56] = 99                     # and a created cell on empty ground
    image = _smfish_image()
    before, after = spot_counts(image, original, LOW), spot_counts(image, edited, LOW)
    for untouched in (1, 3, 4, 7, 8):
        assert before.get(untouched) == after.get(untouched), untouched
    assert before[1] == 1                         # nucleus 1's own spot, counted in both
    assert before[2] == 3 and after[2] == 2       # the cell the edit reshaped does change
    assert after[99] == 2


def test_a_changed_threshold_counts_again(world):
    _apply(world, LOW)
    world.write(world.op("redraw", label=2, polygon=INSIDE_NUCLEUS_2),
                world.op("add", label=world.next_label(), polygon=EMPTY_GROUND))
    first = world.reload()
    assert _cell(first, 2)[COLUMN] == 2
    _apply(world, HIGH)
    second = world.reload()
    # a page that keeps the counts made at 5000 reads 2 again; at 7000 only the 9000-valued spots are above threshold
    assert _cell(second, 2)[COLUMN] == 1
    created = second[second["mask_created"] == 1].iloc[0]
    assert created[COLUMN] == 1


def test_the_plan_is_keyed_on_the_threshold_itself_not_only_on_the_sidecar_s_size_and_time(world):
    """A threshold changed under a sidecar whose size and time did not move (a restored mtime, a coarse clock) must
    still re-count: the memoised plan names the threshold in its signature."""
    _apply(world, LOW)
    world.write(world.op("redraw", label=2, polygon=INSIDE_NUCLEUS_2))
    plan = projector.plan_for(world.ctx, WELL)
    cell = ("1", FIRST, 2)
    assert plan.measured[cell][COLUMN] == 2
    sidecar = world.out_dir / "pipeline_info.json"
    stat = sidecar.stat()
    text = sidecar.read_text()
    assert "5000.0" in text
    sidecar.write_text(text.replace("5000.0", "7000.0"))        # the same size
    os.utime(sidecar, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    assert (sidecar.stat().st_size, sidecar.stat().st_mtime_ns) == (stat.st_size, stat.st_mtime_ns)
    assert json.loads(sidecar.read_text())["smfish_thresholds"][CHANNEL] == 7000.0
    assert projector.plan_for(world.ctx, WELL).measured[cell][COLUMN] == 1


def test_deleting_the_corrections_file_returns_the_run_s_counts(world):
    _apply(world, LOW)
    world.write(world.op("redraw", label=2, polygon=INSIDE_NUCLEUS_2), world.op("add", label=world.next_label(),
                                                                               polygon=EMPTY_GROUND))
    assert _cell(world.reload(), 2)[COLUMN] == 2
    from review.persistence import mask_edits as mask_file

    mask_file.mask_edits_path(world.out_dir, WELL).unlink()
    frame = world.reload()
    # the overlay is only ever a projection: with the file gone the frame is the CSV's, whole
    assert _cell(frame, 2)[COLUMN] == 3
    assert "mask_edited" not in frame.columns
    assert frame[COLUMN].tolist() == pd.read_csv(world.csv)[COLUMN].tolist()


def test_no_applied_threshold_leaves_an_edited_cell_blank_as_before(world):
    world.write(world.op("redraw", label=2, polygon=INSIDE_NUCLEUS_2))
    frame = world.reload()
    # nothing was applied, so there is no threshold to count at: a count made at a guessed one would be invented
    assert np.isnan(_cell(frame, 2)[COLUMN])
    assert _cell(frame, 1)[COLUMN] == 3


def test_a_frame_with_no_smfish_image_is_blank_with_the_reason(tmp_path):
    bare = _build(tmp_path)                       # the archive holds no smFISH image at all
    try:
        _apply(bare, LOW)
        bare.write(bare.op("redraw", label=2, polygon=INSIDE_NUCLEUS_2))
        frame = bare.reload()
        # 0 is a measurement and 3 is the old outline's: neither may stand in for a count that could not be made
        assert np.isnan(_cell(frame, 2)[COLUMN])
        notes = projector.shortfall_notes(bare.ctx, WELL)
        # a blank that says nothing is the silent substitution CLAUDE.md section 7 rules out
        assert any(COLUMN in n and f"holds no {CHANNEL} smFISH image" in n for n in notes), notes
    finally:
        projector.forget()


def test_the_smfish_worker_counts_with_the_same_rule(world, tmp_path):
    """Apply-global and the overlay share ``spot_counts``: counting the original frame through the worker's own
    ``_process_well`` gives, for nucleus 2, the number the CSV rule gives (3), not an overlay-only answer."""
    from review.features.smfish import worker
    from review.features.smfish.controller import make_classifier

    counts = worker._process_well(well=WELL, zip_path=world.out_dir / f"{WELL}_out.zip", channel=CHANNEL,
                                  threshold=LOW, classifier=make_classifier("_"), fov_tp_extractor=None)
    by_nucleus = {k[3]: v for k, v in counts.items()}
    assert by_nucleus["2"] == 3 and by_nucleus["1"] == 1, by_nucleus


def test_the_edited_cell_counts_follow_apply_global_off_the_window_s_thread(world):
    """The seam the smFISH tab uses after it saves a threshold: ``mask_source.prepare_edits`` builds the plan (counts
    included) so the cache refresh that follows finds it done. Driven through the registered hook, not the projector."""
    from review.data import mask_source

    _apply(world, LOW)
    world.write(world.op("redraw", label=2, polygon=INSIDE_NUCLEUS_2))
    assert mask_source.edited_wells(world.ctx, [WELL, "B02"]) == [WELL]
    projector.forget()
    _apply(world, HIGH)
    assert mask_source.prepare_edits(world.ctx, [WELL]) == 1
    # the plan is held, built at the new threshold; a refresh that kept it (as the tab's does) re-measures nothing
    held = projector.built_plan(world.ctx, WELL)
    assert held is not None and held.measured[("1", FIRST, 2)][COLUMN] == 1
    assert Path(world.csv).exists()


def test_the_tab_prepares_edited_cells_on_a_worker_before_it_refreshes_on_the_window_s_thread(world, qtbot, monkeypatch):
    """The order the app runs: the tab's ``_after_csv`` saves the threshold, then ``_count_edited_cells_then`` builds the
    plan off the window's thread, and only then runs the cache refresh (here ``then``) on the window's thread."""
    import threading

    from review.data import mask_source
    from review.features.smfish.tab_view import _count_edited_cells_then

    _apply(world, LOW)
    world.write(world.op("redraw", label=2, polygon=INSIDE_NUCLEUS_2))
    projector.forget()
    _apply(world, HIGH)
    events: list[tuple[str, bool]] = []
    real = mask_source.prepare_edits

    def recording(ctx, wells):
        events.append(("prepare", threading.current_thread() is threading.main_thread()))
        return real(ctx, wells)

    monkeypatch.setattr(mask_source, "prepare_edits", recording)
    _count_edited_cells_then(world.ctx, lambda: events.append(("then", threading.current_thread() is threading.main_thread())))
    qtbot.waitUntil(lambda: len(events) == 2, timeout=20000)
    # preparing on the window's thread is the freeze this exists to avoid; refreshing before it is the stale count
    assert events == [("prepare", False), ("then", True)]
    assert projector.built_plan(world.ctx, WELL).measured[("1", FIRST, 2)][COLUMN] == 1


def test_with_no_edited_well_the_tab_refreshes_at_once(world):
    from review.features.smfish.tab_view import _count_edited_cells_then

    ran: list[int] = []
    _count_edited_cells_then(world.ctx, lambda: ran.append(1))
    assert ran == [1], "no corrections file: nothing to prepare, so nothing is deferred"


def test_a_saved_threshold_reaches_a_plan_that_was_already_held(world):
    """The path the tab takes (``refresh_well(keep_plan=True)`` keeps the plan): the plan held for the well is judged
    against the threshold on each ask, so a new one is never answered with the counts made at the old."""
    _apply(world, LOW)
    world.write(world.op("redraw", label=2, polygon=INSIDE_NUCLEUS_2))
    cell = ("1", FIRST, 2)
    assert projector.plan_for(world.ctx, WELL).measured[cell][COLUMN] == 2
    _apply(world, HIGH)
    assert projector.plan_for(world.ctx, WELL).measured[cell][COLUMN] == 1
