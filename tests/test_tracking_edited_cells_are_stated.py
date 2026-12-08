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


def test_without_the_feature_registered_no_notice_is_drawn(world):
    from review.data import mask_source

    world.rows()
    world.write(world.op("delete", label=1))
    world.reload()
    mask_source.clear_mask_source()
    assert _drawn(world) == []
