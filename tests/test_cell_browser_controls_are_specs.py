"""Image Browser › Cell Browser's display controls are rendered from specs
(``review/features/image_browser/cell_browser/controls.py``), driven through the real tab builder in the minimal shell
(CLAUDE.md §7.8 rule 3).

They are *staged*: a control changes the state it is bound to, and nothing on screen, until Generate applies it. What is
asserted is that — a staged setting reaches the loader only after Generate — and that Load next is greyed saying why.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")


@pytest.fixture
def tab(qtbot, mini_dataset, monkeypatch):
    from PySide6.QtWidgets import QHBoxLayout, QWidget

    from review.features.image_browser.cell_browser import controller as ctl
    from review.features.image_browser.cell_browser.tab_view import build_cell_browser_tab
    from tests._minimal_shell import load_dataset, minimal_shell

    ctx, window = minimal_shell(qtbot)
    window._ctx, window._app_state, window._features = ctx, ctx.state, ctx.features
    load_dataset(ctx, mini_dataset)
    frame = QWidget()
    QHBoxLayout(frame)
    window.setCentralWidget(frame)
    build_cell_browser_tab(ctx, frame)
    loads: list[dict] = []
    ctx.runtime.cell_browser.loader.load_page = (
        lambda page, start, channels, boundaries, gen, use_tophat=False, tile_mode="centre", fit_px=0, flat=None: loads.append(
            {"n": len(page), "boundaries": boundaries, "tophat": use_tophat}))
    monkeypatch.setattr(ctl, "collect_cells", lambda *a, **k: list(range(120)))
    for name in ("read_criteria", "read_timepoints", "read_fovs", "read_sort_keys"):
        monkeypatch.setattr(ctl, name, lambda _ctx: [])
    monkeypatch.setattr(ctl, "read_channels", lambda _ctx: ["gfp"])
    return ctx, loads, frame, window


def test_staged_display_settings_reach_the_loader_only_after_generate(tab):
    from review.features.image_browser.cell_browser import controller as ctl

    ctx, loads, _frame, _window = tab
    st = ctx.runtime.cell_browser.state
    ctx.widgets.get("_cell_browser_boundary_cb").setChecked(False)
    ctx.widgets.get("_cell_browser_source_seg").setCurrentByData("corrected")
    assert (st.want_boundaries, st.want_tophat) == (False, True)
    assert (st.show_boundaries, st.use_tophat) == (True, False), "a staged setting reached the gallery unapplied"
    ctl.apply_filters(ctx)
    assert (st.show_boundaries, st.use_tophat) == (False, True)
    assert loads == [{"n": 50, "boundaries": False, "tophat": True}]


def test_spot_counts_are_staged_and_applied_by_generate(tab):
    from review.features.image_browser.cell_browser import controller as ctl

    ctx, _loads, _frame, _window = tab
    st = ctx.runtime.cell_browser.state
    ctx.widgets.get("_cell_browser_label_spot_cb").setChecked(True)
    assert st.want_spot_counts and not st.label_spot_count
    ctl.apply_filters(ctx)
    assert st.label_spot_count


def test_per_page_is_a_number_that_survives_garbage(tab):
    from review.features.image_browser.cell_browser import controller as ctl

    ctx, loads, _frame, _window = tab
    edit = ctx.widgets.get("_cell_browser_pagesize_edit")
    edit.setText("7")
    edit.editingFinished.emit()
    assert ctx.runtime.cell_browser.state.want_page_size == 7
    edit.setText("abc")
    edit.editingFinished.emit()
    assert ctx.runtime.cell_browser.state.want_page_size == 7 and edit.text() == "7"
    ctl.apply_filters(ctx)
    assert loads[-1]["n"] == 7


def test_load_next_is_greyed_with_its_reason_and_loads_the_next_page(tab):
    from review.features.image_browser.cell_browser import controller as ctl
    from review.features.image_browser.cell_browser.controls import LOADING, NOTHING_MORE

    ctx, loads, _frame, _window = tab
    btn = ctx.widgets.get("_cell_browser_load_more_btn")
    assert not btn.isEnabled() and btn.toolTip().endswith(NOTHING_MORE)
    ctl.apply_filters(ctx)                                  # 120 cells, 50 a page: the first page is being composed
    assert not btn.isEnabled() and btn.toolTip().endswith(LOADING)
    ctl.on_page_finished(ctx, {"gen": ctx.runtime.cell_browser.gen})
    assert btn.isEnabled()
    btn.click()
    assert [load["n"] for load in loads] == [50, 50]
    ctl.on_page_finished(ctx, {"gen": ctx.runtime.cell_browser.gen})
    btn.click()
    assert [load["n"] for load in loads] == [50, 50, 20]
    ctl.on_page_finished(ctx, {"gen": ctx.runtime.cell_browser.gen})
    assert not btn.isEnabled() and btn.toolTip().endswith(NOTHING_MORE)
