"""Row M3: a page showing edited cells says so, and says why a cell has no numbers (decisions D10, D11).

The Tracking feature registers a notice source (``review/data/mask_source.py``) and every plot's redraw ends with
``plot_style.apply_export_style_to_current``, which draws it on the figure. The tests drive that real call with the real
registry, state and row cache of ``test_tracking_mask_projector.py`` (nothing stubbed), and read the text on the
figure. Expectations are literal sentences, so a notice that says something else fails.
"""

from __future__ import annotations

import pytest

pytest.importorskip("pyarrow.parquet")
pytest.importorskip("tifffile")
pytest.importorskip("matplotlib")

import matplotlib  # noqa: E402

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

from review.core.plot_style import _NOTICE_TAG, apply_export_style_to_current  # noqa: E402
from tests.test_tracking_mask_projector import (  # noqa: E402, F401
    EMPTY_GROUND, INSIDE_NUCLEUS_2, WELL, world,
)


def _drawn(world) -> list[str]:
    """What a redraw leaves on a figure: the real final step of every plot."""
    fig = plt.figure()
    try:
        apply_export_style_to_current(world.ctx, fig)
        return [t.get_text() for t in fig.texts if getattr(t, _NOTICE_TAG, False)]
    finally:
        plt.close(fig)


def test_a_figure_of_an_unedited_dataset_carries_no_edit_notice(world):
    world.rows()
    assert _drawn(world) == []


def test_a_figure_of_an_edited_well_says_which_cells_were_edited(world):
    world.rows()
    world.write(world.op("delete", label=1), world.op("redraw", label=2, polygon=INSIDE_NUCLEUS_2),
                world.op("add", label=world.next_label(), polygon=EMPTY_GROUND))
    world.reload()
    assert _drawn(world) == ["Includes cells edited in the track editor (1 removed, 1 reshaped, 1 created; well A01)."]


def test_with_the_raw_frames_gone_the_figure_says_why_the_edited_cells_are_nan(world):
    world.rows()
    world.write(world.op("redraw", label=2, polygon=INSIDE_NUCLEUS_2), world.op("add", label=world.next_label(),
                                                                                  polygon=EMPTY_GROUND))
    (world.ds.in_dir / f"{WELL}.zip").unlink()
    after = world.reload()
    assert after["area_px"].isna().sum() == 2, "the two edited cells are NaN, not stale and not zero"
    text = _drawn(world)
    assert len(text) == 1
    first, second = text[0].split("\n")
    assert first == "Includes cells edited in the track editor (1 reshaped, 1 created; well A01)."
    assert second.startswith("Edited cells are NaN, not zero, where they could not be measured. "
                             "2 edited cell(s) of A01 have no measurements: ")
    assert "in/A01.zip" in second and second.endswith(".")


def test_withdrawing_the_edit_clears_the_notice(world):
    from review.persistence import mask_edits as mask_file

    world.rows()
    world.write(world.op("delete", label=1))
    world.reload()
    assert _drawn(world) != []
    mask_file.mask_edits_path(world.out_dir, WELL).unlink()
    world.reload()
    assert _drawn(world) == []


def test_deleting_the_corrections_file_and_reading_the_well_again_leaves_no_notice_on_the_plot(world):
    """The reviewer's sequence (row F3): D5's way back is to delete the file, and the well is then evicted and read
    again, not refreshed. A plan memoised for the deleted edits must not be described: the frame has no ``MaskEdit_Pass``
    and the original values, so a sentence saying cells were removed would be false."""
    from review.data import data_loading as dl
    from review.persistence import mask_edits as mask_file

    world.rows()
    world.write(world.op("delete", label=2))
    world.reload()
    assert _drawn(world) == ["Includes cells edited in the track editor (1 removed; well A01)."]
    mask_file.mask_edits_path(world.out_dir, WELL).unlink()
    del world.ctx.state.dataset.cache[WELL]
    frame = dl.get_rows(world.ctx, WELL)
    assert "MaskEdit_Pass" not in frame.columns, "the re-read frame carries no edit"
    assert _drawn(world) == []


def test_a_notice_is_not_drawn_from_a_plan_whose_file_has_gone_even_before_the_well_is_read_again(world):
    """``built_plan`` is the page's own question and never reads an image: it compares the plan's files with the files
    now, so a deleted corrections file is seen at the next redraw, not at the next read of the well."""
    from review.persistence import mask_edits as mask_file

    world.rows()
    world.write(world.op("delete", label=2))
    world.reload()
    assert _drawn(world) != []
    mask_file.mask_edits_path(world.out_dir, WELL).unlink()
    assert _drawn(world) == []


def test_without_the_feature_registered_no_notice_is_drawn(world):
    from review.data import mask_source

    world.rows()
    world.write(world.op("delete", label=1))
    world.reload()
    mask_source.clear_mask_source()
    assert _drawn(world) == []
