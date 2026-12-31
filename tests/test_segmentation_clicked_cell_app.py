"""*Show in Review CSV* from Segmentation's clicked cell, in the whole application (tracker T15): the row it promises is on
screen with no well selected on the plate."""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from tests.fixtures.field_image_dataset import build_field_image_dataset  # noqa: E402


def test_the_row_is_shown_with_no_well_selected_on_the_plate(viewer_app, tmp_path, qtbot):
    from review.core.selection_controller import set_selected_wells
    from review.core.tab_controller import current_centre_tab
    from review.features.image_browser.controller import show_image_browser_subtab
    from review.features.image_browser.review_image.controller import select_review_csv_row_for_cell
    from review.features.image_browser.review_image.display_view import update_preview_ctx

    app = viewer_app
    app._load_path(build_field_image_dataset(tmp_path / "plate"))
    app.resize(1400, 900)
    app.show()
    ctx = app._ctx
    set_selected_wells(ctx, set())
    show_image_browser_subtab(ctx, "Segmentation")
    ctx.state.preview.selected_well = "A01"
    update_preview_ctx(ctx, "A01")
    fov = ctx.widgets.get("_review_image_fov_menu").currentText()
    tp = ctx.widgets.get("_review_image_tp_menu").currentText()
    set_selected_wells(ctx, set())
    ctx.window._notebook.setCurrentByName("Review CSV")           # built while nothing is selected
    qtbot.wait(100)
    show_image_browser_subtab(ctx, "Segmentation")
    import logging

    select_review_csv_row_for_cell(ctx, fov, tp, "4", logging.getLogger("review"))
    qtbot.wait(100)
    assert current_centre_tab(ctx) == "Review CSV"
    table = ctx.widgets.get("_review_csv_table")
    assert table.isVisible() and table.rowCount() > 0 and table.selectionModel().hasSelection()
