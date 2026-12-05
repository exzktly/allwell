"""The Image Table picker's count line names the wells the table is built from.

An empty pick makes the layout draw every well in the dataset, so the line must not
read "No wells selected" beside a table built from all of them.
"""
from __future__ import annotations

from types import SimpleNamespace

from review.features.image_browser.image_table import grid_layout
from review.features.image_browser.image_table.grid_layout import count_text as image_table_count_text


def test_an_empty_pick_names_every_well_the_layout_draws():
    ctx = SimpleNamespace(state=SimpleNamespace(
        image_table=SimpleNamespace(active_wells=set()),
        dataset=SimpleNamespace(well_paths={"A01": "x", "B02": "y"})))
    drawn = grid_layout._selected_wells(ctx)
    assert len(drawn) == 2                                   # the fallback this label must describe
    assert image_table_count_text(0, len(drawn)) == "All 2 wells (none picked)"


def test_a_pick_and_an_empty_dataset_keep_their_wording():
    assert image_table_count_text(1, 4) == "1 well selected"
    assert image_table_count_text(3, 4) == "3 wells selected"
    assert image_table_count_text(0, 1) == "All 1 well (none picked)"
    assert image_table_count_text(0, 0) == "No wells selected"
