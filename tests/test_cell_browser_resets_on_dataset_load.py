"""Row R32: a dataset load gives the Cell Browser a fresh page.

``CellBrowserState`` is built once with the tab. Without a reset, a second load left the first dataset's cells,
count, ``generated`` flag and the filters of its last Generate standing, and an editor landing in the new dataset
(``redraw_outlines``, which collects again with those stored filters once ``generated`` is set) filled the gallery
unasked. The test runs the real page (``tests/_minimal_shell.build_page`` through the registry's builder), presses
the real Generate path, then fires the registry's ``on_dataset_loaded`` hooks the way ``load_controller`` does.
The wrong implementation it rules out: a reset that empties ``cells`` and the grid but leaves ``generated`` (and the
stored filters) set, which looks right on screen until the next edit lands.
"""

from __future__ import annotations

import pytest

pytest.importorskip("pyarrow.parquet")
pytest.importorskip("tifffile")

from review.features.image_browser.cell_browser import controller as C  # noqa: E402
from review.features.image_browser.cell_browser.collect import CellDescriptor, Criterion  # noqa: E402
from tests._minimal_shell import build_page, load_dataset  # noqa: E402
from tests.test_tracking_edited_cells_are_stated_on_image_pages import _page, world  # noqa: E402,F401
from tests.test_tracking_mask_projector import WELL  # noqa: E402


def _fire_dataset_loaded(ctx) -> None:
    """The fan-out ``review.core.load_controller`` runs after a load (its loop over the registry's hooks)."""
    for descriptor in ctx.features.with_hook("on_dataset_loaded"):
        descriptor.on_dataset_loaded(ctx)


def _cell() -> CellDescriptor:
    return CellDescriptor(well=WELL, fov="001", tp_token="00h00m", timepoint_h=0.0, filename="f",
                          nucleus_id="2", row_idx=0, centroid_row=None, centroid_col=None)


def test_a_second_load_leaves_an_empty_gallery_that_an_editor_landing_does_not_fill(qtbot, world, monkeypatch):
    ctx = _page(qtbot, world, "Cell Browser")
    cb = ctx.runtime.cell_browser
    st = cb.state
    collected: list[tuple] = []

    def fake_collect(_ctx, criteria, *_a, **_k):
        collected.append(tuple(criteria))
        return [_cell()]

    monkeypatch.setattr(C, "collect_cells", fake_collect)
    monkeypatch.setattr(C, "read_criteria", lambda _ctx: [Criterion(column="area", lo=1.0, hi=None)])
    ctx.state.channel.fluor_channels = ctx.state.channel.fluor_channels or ["GFP"]
    C.apply_filters(ctx)                                  # Generate on dataset A
    qtbot.waitUntil(lambda: not st.loading_page, timeout=10000)
    assert st.generated and len(st.cells) == 1 and cb.grid.count() == 1
    assert st.criteria, "the Generate must have stored its filters, or the test measures nothing"

    load_dataset(ctx, world.ds.out_dir)                   # dataset B
    _fire_dataset_loaded(ctx)

    new = cb.state
    assert new.cells == [] and new.n_matched == 0 and new.loaded == 0
    assert new.generated is False and new.generated_wells == set()
    assert new.criteria == [] and new.sort_keys == [] and new.saved_cells is None and not new.scatter_gate_mode
    assert cb.grid.count() == 0
    assert ctx.widgets.get("_cell_browser_count_label").text() == "Showing 0 / 0 cells"
    gen_btn = cb.generate_btn
    assert gen_btn.isEnabled() and gen_btn.text() == "Generate"
    assert C.count_text(new) == "Showing 0 / 0 cells"

    n_collected = len(collected)
    C.redraw_outlines(ctx, WELL)                          # the track editor saves an edit in the new dataset
    assert len(collected) == n_collected, "an edit landing re-collected with the previous dataset's filters"
    assert cb.state.cells == [] and cb.grid.count() == 0

    C.apply_filters(ctx)                                  # Generate is what fills it again
    qtbot.waitUntil(lambda: not cb.state.loading_page, timeout=10000)
    assert len(cb.state.cells) == 1


def test_a_load_keeps_what_the_user_staged_on_the_display_controls(qtbot, world):
    ctx = _page(qtbot, world, "Cell Browser")
    st = ctx.runtime.cell_browser.state
    st.want_page_size, st.want_tophat = 12, True
    _fire_dataset_loaded(ctx)
    assert (ctx.runtime.cell_browser.state.want_page_size, ctx.runtime.cell_browser.state.want_tophat) == (12, True)


def test_a_load_with_the_page_never_built_does_nothing(qtbot, world):
    ctx = build_page(qtbot, "Segmentation", world.ds.out_dir)[0]
    assert ctx.runtime.cell_browser.state is None
    _fire_dataset_loaded(ctx)                             # must not raise, nor invent a state
    assert ctx.runtime.cell_browser.state is None


# -- Round 2 ------------------------------------------------------------------------------------------------------


def _choose_source(ctx, data: str) -> None:
    cb = ctx.runtime.cell_browser.source_cb
    cb.setCurrentIndex(cb.findData(data))


def test_a_saved_set_source_that_is_gone_after_a_load_does_not_generate(qtbot, world, monkeypatch):
    """F1. The real sequence of ``load_controller``: the saved sets are re-read (the set is gone), the hooks fire, the
    active tab's sidebar refreshes. The Source fell back to Criteria through ``_on_source_changed``, which Generated
    unasked. The wrong implementation: a fallback that always re-collects."""
    from review.core import cell_sets
    from review.features.image_browser.cell_browser.criteria_view import cell_browser_sidebar_refresh
    from review.persistence import cell_sets as cell_sets_file

    ctx = _page(qtbot, world, "Cell Browser")
    cb = ctx.runtime.cell_browser
    collected: list = []
    monkeypatch.setattr(C, "collect_cells", lambda _c, criteria, *_a, **_k: collected.append(1) or [_cell()])
    monkeypatch.setattr(C, "read_criteria", lambda _ctx: [])
    saved = cell_sets.add_set(ctx, [(WELL, "001", "00h00m", "2")], name="mine")
    assert saved is not None
    assert cb.source_cb.findData("set:mine") >= 0
    _choose_source(ctx, "set:mine")                       # Generate on the set (a user's choice)
    qtbot.waitUntil(lambda: not cb.state.loading_page, timeout=10000)
    assert cb.state.generated and collected

    n = len(collected)
    cell_sets_file.load_from_data_dir(ctx)                # the new dataset has no saved sets
    assert cell_sets.find(ctx, "mine") is None
    _fire_dataset_loaded(ctx)
    cell_browser_sidebar_refresh(ctx)                     # on_tab_change -> the active leaf's refresh
    assert len(collected) == n, "the Source fell back after the load and Generated unasked"
    assert cb.source_cb.currentData() == "criteria"
    assert cb.state.generated is False and cb.state.cells == [] and cb.grid.count() == 0


def test_a_fallback_with_nothing_generated_does_not_generate(qtbot, world, monkeypatch):
    """F1, the guard alone: even when the hook has not reset the Source, a vanished set with no gallery showing falls
    back without collecting."""
    from review.core import cell_sets
    from review.features.image_browser.cell_browser.criteria_view import _refresh_source_items

    ctx = _page(qtbot, world, "Cell Browser")
    cb = ctx.runtime.cell_browser
    collected: list = []
    monkeypatch.setattr(C, "collect_cells", lambda *_a, **_k: collected.append(1) or [])
    saved = cell_sets.add_set(ctx, [(WELL, "001", "00h00m", "2")], name="mine")
    assert saved is not None
    cb.source_cb.blockSignals(True)
    cb.source_cb.setCurrentIndex(cb.source_cb.findData("set:mine"))
    cb.source_cb.blockSignals(False)
    ctx.state.cell_sets.sets = []
    assert cb.state.generated is False
    _refresh_source_items(ctx)
    assert collected == [] and cb.source_cb.currentData() == "criteria"


def test_a_load_arriving_mid_page_compose_drops_the_page(qtbot, world, monkeypatch):
    """F2. A tile is being composed when the dataset load lands. Deleting the generation bump lets that tile into the
    new gallery; deleting ``loader.cancel()`` lets the thread go on composing the rest of the page."""
    import threading

    from review.features.image_browser.cell_browser import worker as W

    ctx = _page(qtbot, world, "Cell Browser")
    cb = ctx.runtime.cell_browser
    entered, release = threading.Event(), threading.Event()
    composed: list[int] = []

    def slow_compose(*_a, **_k):
        composed.append(1)
        entered.set()
        assert release.wait(10)
        return None

    monkeypatch.setattr(W, "compose_cell_rgb", slow_compose)
    monkeypatch.setattr(C, "collect_cells", lambda *_a, **_k: [_cell(), _cell()])
    monkeypatch.setattr(C, "read_criteria", lambda _ctx: [])
    ctx.state.channel.fluor_channels = ctx.state.channel.fluor_channels or ["GFP"]
    C.apply_filters(ctx)
    assert entered.wait(10), "the loader never started composing"

    _fire_dataset_loaded(ctx)                             # the load lands with the first tile mid-compose
    release.set()
    qtbot.wait(500)                                       # let the thread finish and its queued signals be delivered
    assert len(composed) == 1, "the superseded loader went on composing the rest of the page"
    assert cb.grid.count() == 0, "a tile composed for the previous dataset reached the new gallery"
    assert cb.state.cells == [] and cb.state.loading_page is False


def test_a_load_clears_the_criteria_rows_rather_than_retargeting_them(qtbot, world, monkeypatch):
    """F3 (user ruling): rows described the old dataset, so a load removes them. The wrong implementation keeps the
    row and re-targets its combo to the new dataset's first property, keeping the bounds ("area >= 100" becoming
    "<first property> >= 100")."""
    from review.features.image_browser.cell_browser import criteria_view as V

    ctx = _page(qtbot, world, "Cell Browser")
    cb = ctx.runtime.cell_browser
    props = V.enumerate_properties(ctx)
    assert len(props) >= 2
    monkeypatch.setattr(V, "enumerate_properties", lambda _c: [("area", "area"), ("other", "other")])
    V._add_row(ctx, "area")
    combo, lo, _hi = cb.criteria_rows[0]
    lo.setText("100")
    assert combo.currentData() == "area"
    monkeypatch.setattr(V, "enumerate_properties", lambda _c: [("RFP_mean", "RFP_mean")])   # the new dataset lacks area

    _fire_dataset_loaded(ctx)
    V.cell_browser_sidebar_refresh(ctx)
    assert cb.criteria_rows == []
    assert cb.criteria_host.count() == 1, "the row's widget is still in the layout (only the trailing stretch remains)"


# -- Round 3 ------------------------------------------------------------------------------------------------------


def test_a_load_resets_a_gates_source_to_criteria(qtbot, world):
    """Scatter gates never falls back by itself (``_refresh_source_items`` finds it in the menu), so only the load's
    reset can put it back. The wrong implementation: no reset, which leaves the gate picker and Source on the old
    dataset's choice."""
    from review.features.image_browser.cell_browser.criteria_view import cell_browser_sidebar_refresh

    ctx = _page(qtbot, world, "Cell Browser")
    cb = ctx.runtime.cell_browser
    cb.source_cb.blockSignals(True)
    cb.source_cb.setCurrentIndex(cb.source_cb.findData("gates"))
    cb.source_cb.blockSignals(False)
    assert cb.source_cb.currentData() == "gates"
    _fire_dataset_loaded(ctx)
    cell_browser_sidebar_refresh(ctx)
    assert cb.source_cb.currentData() == "criteria"


def test_a_deleted_saved_set_with_a_gallery_showing_re_collects_once_on_criteria(qtbot, world, monkeypatch):
    """The fallback's re-collect branch: the gallery would otherwise go on showing the set that is gone. The wrong
    implementation: a fallback that never re-collects (the guard's other half, ``generated`` false, is the test above)."""
    from review.core import cell_sets

    ctx = _page(qtbot, world, "Cell Browser")
    cb = ctx.runtime.cell_browser
    collected: list = []
    monkeypatch.setattr(C, "collect_cells", lambda _c, criteria, *_a, **_k: collected.append(1) or [_cell()])
    monkeypatch.setattr(C, "read_criteria", lambda _ctx: [])
    assert cell_sets.add_set(ctx, [(WELL, "001", "00h00m", "2")], name="mine") is not None
    _choose_source(ctx, "set:mine")
    qtbot.waitUntil(lambda: not cb.state.loading_page, timeout=10000)
    assert cb.state.generated and len(collected) == 1
    cell_sets.delete_set(ctx, "mine")
    qtbot.waitUntil(lambda: not cb.state.loading_page, timeout=10000)
    assert cell_sets.find(ctx, "mine") is None
    assert len(collected) == 2, "exactly one re-collect"
    assert cb.source_cb.currentData() == "criteria"


def test_a_criterion_on_a_deleted_ratio_is_removed_and_the_page_says_so(qtbot, world):
    """User ruling Q187. The wrong implementation: the row is kept and its combo falls to index 0, so "ratio >= 1.5"
    reads "<first property> >= 1.5"."""
    from review.core.channel_state_controller import set_ratio_metrics
    from review.domain.ratio_models import RatioMetric
    from review.features.image_browser.cell_browser import criteria_view as V
    from review.features.image_browser.cell_browser.controller import read_criteria
    from review.features.registry import _activate_cell_browser

    ctx = _page(qtbot, world, "Cell Browser")
    cb = ctx.runtime.cell_browser
    chans = list(ctx.state.channel.fluor_channels or ["GFP"])
    ratio = RatioMetric(name="R", numerator_channel=chans[0], numerator_metric="mean_intensity",
                        denominator_channel=chans[0], denominator_metric="mean_intensity")
    set_ratio_metrics(ctx, [ratio])
    _activate_cell_browser(ctx)
    key = next(c for c, _l in V.enumerate_properties(ctx) if c.startswith("ratio"))
    label = dict(V.enumerate_properties(ctx))[key]
    V._add_row(ctx, key)
    cb.criteria_rows[0][1].setText("1.5")
    assert cb.criteria_rows[0][0].currentData() == key
    assert any(c.column == key for c in read_criteria(ctx))

    said: list[str] = []
    ctx.notify.set_status = said.append
    set_ratio_metrics(ctx, [])
    _activate_cell_browser(ctx)
    assert cb.criteria_rows == []
    assert cb.criteria_host.count() == 1, "the row's widget is still in the layout"
    assert said == [f"Criterion on {label} removed: that column no longer exists."]
    assert all(c.column != key for c in read_criteria(ctx))


# -- Round 4 ------------------------------------------------------------------------------------------------------


def _two_ratios(ctx):
    from review.core.channel_state_controller import set_ratio_metrics
    from review.domain.ratio_models import RatioMetric

    chan = list(ctx.state.channel.fluor_channels or ["GFP"])[0]
    made = [RatioMetric(name=n, numerator_channel=chan, numerator_metric="mean_intensity",
                        denominator_channel=chan, denominator_metric="mean_intensity") for n in ("R", "S")]
    set_ratio_metrics(ctx, made)


def test_two_removed_criteria_are_said_in_one_line(qtbot, world):
    """One ``set_status`` carrying both sentences. The wrong implementation: a call per row, of which only the last
    stays on screen."""
    from review.core.channel_state_controller import set_ratio_metrics
    from review.features.image_browser.cell_browser import criteria_view as V
    from review.features.registry import _activate_cell_browser

    ctx = _page(qtbot, world, "Cell Browser")
    cb = ctx.runtime.cell_browser
    _two_ratios(ctx)
    _activate_cell_browser(ctx)
    props = dict(V.enumerate_properties(ctx))
    keys = [k for k in props if k.startswith("ratio")]
    assert len(keys) == 2
    for k in keys:
        V._add_row(ctx, k)
    said: list[str] = []
    ctx.notify.set_status = said.append
    set_ratio_metrics(ctx, [])
    _activate_cell_browser(ctx)
    assert cb.criteria_rows == []
    assert said == [" ".join(f"Criterion on {props[k]} removed: that column no longer exists." for k in keys)]


def test_a_column_only_a_later_selected_well_has_keeps_its_row(qtbot, world, monkeypatch):
    """``enumerate_properties`` probes the first selected well only. The wrong implementation: removing the row
    because that first well lacks the column."""
    import pandas as pd

    from review.features.image_browser.cell_browser import collect as K
    from review.features.image_browser.cell_browser import criteria_view as V

    ctx = _page(qtbot, world, "Cell Browser")
    cb = ctx.runtime.cell_browser
    frames = {"A1": pd.DataFrame({"area": [1.0]}), "B1": pd.DataFrame({"area": [1.0], "solidity": [0.5]})}
    monkeypatch.setattr(ctx.state.dataset, "well_paths", {"A1": "a", "B1": "b"})
    monkeypatch.setattr(ctx.state.selection, "selected_wells", ["A1", "B1"])
    monkeypatch.setattr(K, "get_rows", lambda _c, w: frames[w])
    monkeypatch.setattr(V, "get_rows", lambda _c, w: frames[w])
    V._add_row(ctx, "area")
    combo = cb.criteria_rows[0][0]
    combo.addItem("solidity", userData="solidity")
    combo.setCurrentIndex(combo.findData("solidity"))
    said: list[str] = []
    ctx.notify.set_status = said.append
    monkeypatch.setattr(V, "enumerate_properties", lambda _c: [("area", "area")])    # the first well's picker
    V.cell_browser_sidebar_refresh(ctx)
    assert len(cb.criteria_rows) == 1 and cb.criteria_rows[0][0].currentData() == "solidity"
    assert said == []

    monkeypatch.setattr(ctx.state.selection, "selected_wells", ["A1"])               # now no selected well has it
    V.cell_browser_sidebar_refresh(ctx)
    assert cb.criteria_rows == [] and said == ["Criterion on solidity removed: that column no longer exists."]
