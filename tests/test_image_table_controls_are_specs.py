"""Image Browser › Image Table's style page is rendered from specs
(``review/features/image_browser/image_table/controls.py``), built through the page's own builder
(``tab_view._build_style_panel``) in the minimal shell (CLAUDE.md §7.8 rule 3): a control writes its state through the
controller's clamping setters and re-renders a table that exists, and a state written elsewhere (a restored view)
reaches the control.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")


@pytest.fixture
def page(qtbot, monkeypatch):
    from PySide6.QtWidgets import QVBoxLayout, QWidget

    from review.features.image_browser.image_table import controller as ctl
    from review.features.image_browser.image_table.tab_view import _build_style_panel
    from tests._minimal_shell import minimal_shell

    ctx, window = minimal_shell(qtbot)
    panel = QWidget()
    layout = QVBoxLayout(panel)
    window.setCentralWidget(panel)
    renders: list[int] = []
    monkeypatch.setattr(ctl, "image_table_generate", lambda c, **k: renders.append(1))
    ctx.runtime.image_table.cells = [[{}]]            # a table exists, so a change re-renders it
    _build_style_panel(ctx, panel, layout)
    return ctx, renders, panel, window


def _by_id(ctx, spec_id):
    return ctx.widgets.get("_image_table_binder").widget(spec_id)


def test_a_spacing_number_is_clamped_by_the_controller_and_rerenders(page):
    ctx, renders, _panel, _window = page
    gap = _by_id(ctx, "cell_gap")
    assert gap.value() == ctx.state.image_table.cell_gap == 2
    gap.setValue(12)
    assert ctx.state.image_table.cell_gap == 12 and renders == [1]
    font = _by_id(ctx, "label_font_pt")
    font.setValue(font.minimum())
    assert ctx.state.image_table.label_font_pt == 6


def test_a_decimal_number_and_a_pick_reach_the_state(page):
    ctx, renders, _panel, _window = page
    _by_id(ctx, "pixel_size_um").setValue(0.65)
    assert ctx.state.image_table.pixel_size_um == 0.65
    color = _by_id(ctx, "scale_bar_color")
    color.setCurrentIndex(color.findData("black"))
    corner = _by_id(ctx, "label_img_corner")
    corner.setCurrentIndex(corner.findData("br"))
    assert (ctx.state.image_table.scale_bar_color, ctx.state.image_table.label_img_corner) == ("black", "br")
    assert len(renders) == 3


def test_the_switches_write_their_own_field(page):
    ctx, _renders, _panel, _window = page
    st = ctx.state.image_table
    before = (st.scale_bar_show, st.scale_bar_label, st.label_bg)
    _by_id(ctx, "scale_bar_show").setChecked(not before[0])
    assert (st.scale_bar_show, st.scale_bar_label, st.label_bg) == (not before[0], before[1], before[2])


def test_the_export_options_write_the_exporters_own_dict(page):
    from review.features.image_browser.image_table import export as E

    ctx, _renders, _panel, _window = page
    quality = ctx.widgets.get("_image_table_export_quality")
    other = next(i for i in range(quality.count()) if quality.itemData(i) != E._export_opts(ctx)["gallery_quality"])
    quality.setCurrentIndex(other)
    assert E.gallery_quality_px(ctx) == E.GALLERY_QUALITY_PRESETS[quality.itemData(other)]
    ctx.widgets.get("_image_table_export_dpi").setValue(450)
    ctx.widgets.get("_image_table_export_transparent").setChecked(False)
    opts = E._export_opts(ctx)
    assert opts["dpi"] == 450 and opts["transparent_bg"] is False


def test_a_restored_view_reaches_the_page(page):
    from review.features.image_browser.image_table import view_state_io as io

    ctx, _renders, _panel, _window = page
    io._restore_spacing(ctx, {"cell_gap": 9})
    ctx.state.image_table.label_mode = "identity"
    ctx.widgets.get("_image_table_binder").refresh()
    assert _by_id(ctx, "cell_gap").value() == 9
    assert _by_id(ctx, "label_mode").currentData() == "identity"
