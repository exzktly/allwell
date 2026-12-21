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
try:
    from tests.test_tracking_edited_cells_are_stated_on_image_pages import _page, world  # noqa: E402,F401
    from tests.test_tracking_mask_projector import WELL  # noqa: E402
except ImportError:
    # The Cell Browser page fixture and the well id live with the Tracking feature's tests, which a build without that
    # feature deletes (tests/test_track_feature_removable.py runs this file in such a build): the whole file then skips,
    # as tests/test_zstack_cell_tiles.py's page tests do.
    pytest.skip("the Tracking feature is not in this build: the Cell Browser page fixture is one of its tests",
                allow_module_level=True)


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


def test_a_load_clears_the_criteria_and_sort_rows_silently(qtbot, world):
    """F3 / user rulings Q185 and Q189: rows described the old dataset, so a load removes them, criteria and sort rows
    alike, and says nothing (the removal sentences are for a column that is gone, which these are not). The fixture
    keeps the rows on columns the new dataset *has*, so the gone-column removal cannot be what empties the list; the
    wrong implementations it rules out: no reset at all (the rows survive, on the right columns), and a reset that
    goes through the gone-column path (a "Criterion on" / "Sort on" sentence)."""
    from review.features.image_browser.cell_browser import criteria_view as V
    from review.features.image_browser.cell_browser.sort_view import add_sort_row

    ctx = _page(qtbot, world, "Cell Browser")
    cb = ctx.runtime.cell_browser
    key = V.page_properties(ctx)[1][0]
    V._add_row(ctx, key)
    cb.criteria_rows[0][1].setText("100")
    add_sort_row(ctx, key)
    assert cb.criteria_rows[0][0].currentData() == key and cb.sort_rows[0][0].currentData() == key
    said: list[str] = []
    ctx.notify.set_status = said.append

    load_dataset(ctx, world.ds.out_dir)                   # the same files again: every column is still there
    assert key in {c for c, _l in V.page_properties(ctx)}
    _fire_dataset_loaded(ctx)
    V.cell_browser_sidebar_refresh(ctx)
    assert cb.criteria_rows == [] and cb.sort_rows == []
    assert cb.criteria_host.count() == 1, "the row's widget is still in the layout (only the trailing stretch remains)"
    assert cb.sort_host.count() == 1, "the sort row's widget is still in the layout"
    assert not any("Criterion on" in m or "Sort on" in m for m in said), said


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
    key = next(c for c, _l in V.page_properties(ctx) if c.startswith("ratio"))
    label = dict(V.page_properties(ctx))[key]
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
    props = dict(V.page_properties(ctx))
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


# -- Round 5/6: which wells decide that a column exists, and what that costs --------------------------------------
#
# Two loaded wells, A1 without ``shape_solidity`` and B1 with it. A column is gone only when no loaded well has it
# (user ruling Q190), so a row on Solidity is kept whatever the groups or the selection show; the picker still
# describes the gallery's wells (``_probe_wells``). Each fixture is built so a well set other than "every loaded well"
# gives a different answer.


def _plate(ctx, monkeypatch, *, selected, groups, b1_extra=None):
    """Two wells; *groups* ``None`` means no sample-definition groups, else the wells the visible groups hold."""
    from types import SimpleNamespace

    import pandas as pd

    from review.data import narrow_rows
    from review.features.image_browser.cell_browser import collect as K

    frames = {"A1": pd.DataFrame({"shape_area": [1.0]}),
              "B1": pd.DataFrame({"shape_area": [1.0], "shape_solidity": [0.5], **(b1_extra or {})})}
    read: list[str] = []
    monkeypatch.setattr(ctx.state.dataset, "well_paths", {"A1": "a", "B1": "b"})
    monkeypatch.setattr(ctx.state.selection, "selected_wells", list(selected))
    monkeypatch.setattr(ctx.state.selection, "selections", {"g": object()} if groups is not None else {})
    monkeypatch.setattr(K, "plot_replicate_sets", lambda _c: [SimpleNamespace(wells=list(groups or []))])
    from review.features.image_browser.cell_browser import criteria_view as V

    monkeypatch.setattr(K, "get_rows", lambda _c, w: frames[w])
    monkeypatch.setattr(V, "get_rows", lambda _c, w: frames[w])     # the FOV list later in the same refresh
    monkeypatch.setattr(narrow_rows, "well_column_names", lambda _c, w: read.append(w) or set(frames[w].columns))
    return read


def _row_on(ctx, column: str, label: str):
    from review.features.image_browser.cell_browser import criteria_view as V

    V._add_row(ctx, "shape_area")
    combo = ctx.runtime.cell_browser.criteria_rows[-1][0]
    if combo.findData(column) < 0:
        combo.addItem(label, userData=column)
    combo.setCurrentIndex(combo.findData(column))
    return combo


def _sort_on(ctx, field: str, label: str):
    from review.features.image_browser.cell_browser.sort_view import add_sort_row

    add_sort_row(ctx, "well")
    combo = ctx.runtime.cell_browser.sort_rows[-1][0]
    if combo.findData(field) < 0:
        combo.addItem(label, userData=field)
    combo.setCurrentIndex(combo.findData(field))
    return combo


def _refresh(ctx) -> list[str]:
    from review.features.image_browser.cell_browser import criteria_view as V

    said: list[str] = []
    ctx.notify.set_status = said.append
    V.cell_browser_sidebar_refresh(ctx)
    return said


@pytest.mark.parametrize("selected, groups", [
    pytest.param(["A1"], ["B1"], id="groups-with-a-stale-selection"),
    pytest.param([], None, id="no-selection"),
    pytest.param(["A1"], [], id="every-group-hidden"),
    pytest.param(["B1"], ["A1"], id="the-group-holding-it-hidden"),
    pytest.param(["A1"], None, id="a-selection-without-it"),
])
def test_a_column_any_loaded_well_has_keeps_its_rows(qtbot, world, monkeypatch, selected, groups):
    """User ruling Q190: hiding groups or narrowing the selection never removes a row. A criteria row and a sort row on
    ``shape_solidity`` (B1 only) are kept in every case, B1 shown or not. The wrong implementation: judging the column
    on the gallery's wells, which removes both rows in the last two cases."""
    ctx = _page(qtbot, world, "Cell Browser")
    _plate(ctx, monkeypatch, selected=selected, groups=groups)
    _row_on(ctx, "shape_solidity", "Solidity")
    _sort_on(ctx, "shape_solidity", "Solidity")
    said = _refresh(ctx)
    cb = ctx.runtime.cell_browser
    assert [r[0].currentData() for r in cb.criteria_rows] == ["shape_solidity"]
    assert [r[0].currentData() for r in cb.sort_rows] == ["shape_solidity"] and said == []


def test_a_column_no_loaded_well_has_is_removed_and_said_in_one_line(qtbot, world, monkeypatch):
    """Rulings Q187/Q189: a criteria row and a sort row on a column no well of the dataset has are removed, and one
    status line carries both sentences, criteria first. The wrong implementations: keeping either row (re-targeted
    to the first entry), or one status call per row (only the last stays on screen)."""
    ctx = _page(qtbot, world, "Cell Browser")
    _plate(ctx, monkeypatch, selected=["A1", "B1"], groups=None)
    _row_on(ctx, "shape_eccentricity", "Eccentricity")
    _sort_on(ctx, "shape_extent", "Extent")
    said = _refresh(ctx)
    cb = ctx.runtime.cell_browser
    assert cb.criteria_rows == [] and cb.sort_rows == []
    assert cb.sort_host.count() == 1, "the sort row's widget is still in the layout"
    assert said == ["Criterion on Eccentricity removed: that column no longer exists. "
                    "Sort on Extent removed: that column no longer exists."]


@pytest.mark.parametrize("b1_extra, kept", [
    pytest.param({"fov": ["001"]}, True, id="another-well-has-fov"),
    pytest.param({}, False, id="no-well-has-fov"),
])
def test_a_sort_on_an_image_dimension_is_judged_by_its_column(qtbot, world, monkeypatch, b1_extra, kept):
    """``fov`` is a sort field with no column of that name in the picker's well; it exists while any loaded well has
    an ``fov`` column. The wrong implementations: treating an intrinsic field as always present (never removed) or as
    a measured column the picker must offer (removed although B1 has it)."""
    ctx = _page(qtbot, world, "Cell Browser")
    _plate(ctx, monkeypatch, selected=["A1"], groups=None, b1_extra=b1_extra)
    _sort_on(ctx, "fov", "FOV")
    said = _refresh(ctx)
    rows = ctx.runtime.cell_browser.sort_rows
    if kept:
        assert [r[0].currentData() for r in rows] == ["fov"] and said == []
    else:
        assert rows == [] and said == ["Sort on FOV removed: that column no longer exists."]


def test_the_property_picker_describes_the_gallery_s_wells_not_a_stale_selection(qtbot, world, monkeypatch):
    """``_sample_df`` probes the gallery's wells: with groups showing B1 and a stale selection naming A1, the picker
    offers B1's Solidity. The wrong implementation: ``_sample_df`` probing ``selected_wells`` first."""
    from review.features.image_browser.cell_browser.collect import enumerate_properties

    ctx = _page(qtbot, world, "Cell Browser")
    _plate(ctx, monkeypatch, selected=["A1"], groups=["B1"])
    assert "shape_solidity" in dict(enumerate_properties(ctx))


def test_a_kept_column_is_offered_by_every_picker(qtbot, world, monkeypatch):
    """Two criteria rows, the first on Area, the second on Solidity (kept because B1 has it; the picker probes A1).
    Solidity is then offered in the first row's menu, in a criteria row added afterwards, and in the sort picker. The
    wrong implementations: rebuilding each menu inside the loop that discovers the extra column; offering it only in
    the refreshed rows' menus (``collect.page_properties`` not used by ``_add_row`` or ``sort_field_options``)."""
    from review.features.image_browser.cell_browser import criteria_view as V
    from review.features.image_browser.cell_browser.sort_view import add_sort_row

    ctx = _page(qtbot, world, "Cell Browser")
    _plate(ctx, monkeypatch, selected=["A1"], groups=None)
    first = _row_on(ctx, "shape_area", "Area")
    _row_on(ctx, "shape_solidity", "Solidity")
    assert _refresh(ctx) == []
    assert first.findData("shape_solidity") >= 0 and first.currentData() == "shape_area"
    V._add_row(ctx, "shape_solidity")
    assert ctx.runtime.cell_browser.criteria_rows[-1][0].currentData() == "shape_solidity"
    add_sort_row(ctx, "shape_solidity")
    assert ctx.runtime.cell_browser.sort_rows[-1][0].currentData() == "shape_solidity"


def test_a_load_forgets_the_kept_columns(qtbot, world, monkeypatch):
    """A column kept for a row of the old dataset is not offered in the new one before the page refreshes (a criterion
    added in between would otherwise be offered a column the new dataset may not have). The wrong implementation: a
    reset that clears the rows and leaves ``kept_fields``."""
    from review.features.image_browser.cell_browser import criteria_view as V

    ctx = _page(qtbot, world, "Cell Browser")
    _plate(ctx, monkeypatch, selected=["A1"], groups=None)
    _row_on(ctx, "shape_solidity", "Solidity")
    _refresh(ctx)
    assert "shape_solidity" in dict(V.page_properties(ctx))
    V.reset_for_dataset(ctx)
    assert "shape_solidity" not in dict(V.page_properties(ctx))


def test_the_whole_dataset_is_asked_only_when_a_row_is_off_the_picker(qtbot, world, monkeypatch):
    """The dataset-wide column read runs only for a row the picker does not offer. The wrong implementation: asking
    every well on every refresh."""
    ctx = _page(qtbot, world, "Cell Browser")
    read = _plate(ctx, monkeypatch, selected=["A1"], groups=None)
    _row_on(ctx, "shape_area", "Area")
    _refresh(ctx)
    assert read == []
    _row_on(ctx, "shape_solidity", "Solidity")
    _refresh(ctx)
    assert sorted(read) == ["A1", "B1"]


def test_a_deleted_ratio_reads_no_well(qtbot, world, monkeypatch):
    """A ratio is a definition, not a column of any well, so judging a deleted one reads nothing: on a large plate
    with nothing selected a scan reloads every well on the UI thread. The wrong implementation: sending a ratio key
    that is no longer defined to the well scan, which removes it too, but only after reading the plate."""
    from review.core.channel_state_controller import set_ratio_metrics
    from review.features.image_browser.cell_browser import criteria_view as V
    from review.features.registry import _activate_cell_browser

    ctx = _page(qtbot, world, "Cell Browser")
    _two_ratios(ctx)
    _activate_cell_browser(ctx)
    for key in [k for k, _l in V.page_properties(ctx) if k.startswith("ratio")]:
        V._add_row(ctx, key)
    assert len(ctx.runtime.cell_browser.criteria_rows) == 2
    scanned: list = []
    monkeypatch.setattr(V, "dataset_columns", lambda c: scanned.append(1) or set())
    set_ratio_metrics(ctx, [])
    said = _refresh(ctx)
    assert ctx.runtime.cell_browser.criteria_rows == [] and len(said) == 1
    assert scanned == [], "a deleted ratio was judged by scanning the wells"


def test_well_column_names_reads_the_schema_not_the_rows(qtbot, world, monkeypatch):
    """A well not in the row cache is answered from its Parquet cache's schema: no ``get_rows``, nothing put back in
    the row cache. The wrong implementation: reading the whole frame to learn its column names."""
    from review.data import data_loading
    from review.data.narrow_rows import well_column_names
    from tests.test_tracking_mask_projector import WELL

    ctx = _page(qtbot, world, "Cell Browser")
    cache = ctx.state.dataset.cache
    held = {str(c) for c in cache[WELL].columns}
    assert well_column_names(ctx, WELL) == held                     # held: the frame's own columns
    del cache[WELL]
    read: list = []
    monkeypatch.setattr(data_loading, "get_rows", lambda *_a, **_k: read.append(1))
    names = well_column_names(ctx, WELL)
    assert read == [] and WELL not in cache
    from pathlib import Path

    parsed = {str(c) for c in data_loading.load_well_csv(Path(ctx.state.dataset.well_paths[WELL])).columns}
    assert names == parsed, "the names must be the CSV's own columns (the held frame's, less the verdicts)"
    assert names < held


# -- Round 6: Split View ----------------------------------------------------------------------------------------------


def test_a_split_view_selection_change_removes_a_criterion_on_a_deleted_ratio(qtbot, world, monkeypatch):
    """User ruling Q191. In Split View a well-selection change re-collects without the page's refresh. A criterion on a
    ratio deleted since (the Ratios editor does not refresh the Cell Browser) was applied to values that are all
    missing, so the gallery went empty with nothing said. The real collect runs: the gallery with no criterion and the
    gallery after the deletion must hold the same cells, and the page says the criterion went. The wrong
    implementation (no check before the re-collect) leaves an empty gallery."""
    from review.core.channel_state_controller import set_ratio_metrics
    from review.domain.ratio_models import RatioMetric
    from review.features.image_browser.cell_browser import criteria_view as V
    from review.features.registry import _activate_cell_browser, _sel_cell_browser

    ctx = _page(qtbot, world, "Cell Browser")
    cb = ctx.runtime.cell_browser
    monkeypatch.setattr(ctx.runtime.split, "active", True, raising=False)
    ctx.runtime.split.active = True

    def selection_changed() -> int:
        _sel_cell_browser(ctx)
        qtbot.waitUntil(lambda: not cb.state.loading_page, timeout=10000)
        return cb.state.n_matched

    baseline = selection_changed()
    assert baseline > 0, "the fixture must have cells, or an empty gallery proves nothing"
    chan = list(ctx.state.channel.fluor_channels or ["GFP"])[0]
    set_ratio_metrics(ctx, [RatioMetric(name="R", numerator_channel=chan, numerator_metric="mean_intensity",
                                        denominator_channel=chan, denominator_metric="mean_intensity")])
    _activate_cell_browser(ctx)
    key = next(c for c, _l in V.page_properties(ctx) if c.startswith("ratio"))
    label = dict(V.page_properties(ctx))[key]
    V._add_row(ctx, key)
    cb.criteria_rows[0][1].setText("0.5")                # a channel over itself is 1: every cell passes
    assert selection_changed() == baseline

    said: list[str] = []
    ctx.notify.set_status = said.append
    set_ratio_metrics(ctx, [])                            # deleted in the Ratios editor; no page refresh follows
    assert selection_changed() == baseline, "the deleted ratio's criterion emptied the gallery"
    assert cb.criteria_rows == []
    # The finished page's count must not replace the sentence: the last line says both, once.
    st = cb.state
    assert label == "R (ratio)"
    assert said[-1] == (f"Showing {st.loaded} / {len(st.cells)} cells. "
                        "Criterion on R (ratio) removed: that column no longer exists.")
    assert st.pending_note == ""


# -- Round 7: a kept criterion the selected wells all lack (user ruling Q195) -----------------------------------------

_NO_SOLIDITY = "No cells match: the selected wells have no Solidity column."


def _kept_criterion_on_solidity(ctx, monkeypatch, *, selected, bound="0.1"):
    """A1 lacks ``shape_solidity``, B1 has it; a criteria row on it, kept (B1 is loaded), with *bound* as its minimum.
    The collect is stubbed empty: what is measured is what the page says about it."""
    _plate(ctx, monkeypatch, selected=selected, groups=None)
    monkeypatch.setattr(C, "collect_cells", lambda *_a, **_k: [])
    _row_on(ctx, "shape_solidity", "Solidity")
    ctx.runtime.cell_browser.criteria_rows[-1][1].setText(bound)
    said: list[str] = []
    ctx.notify.set_status = said.append
    return said


def _split_selection_changed(ctx) -> None:
    from review.features.registry import _sel_cell_browser

    ctx.runtime.split.active = True
    _sel_cell_browser(ctx)


def test_a_split_view_selection_lacking_a_kept_column_says_why_the_gallery_is_empty(qtbot, world, monkeypatch):
    """Q195: the selected wells (A1) have no Solidity column, so the criterion matches nothing. The row is kept (B1 has
    the column) and the status line, last written, names the reason. The wrong implementations: removing the row (the
    Q190 rule judged on the selection), and the generic "No cells match the current filters" hint (no sentence, or a
    sentence set before the re-collect's hint replaces it)."""
    ctx = _page(qtbot, world, "Cell Browser")
    said = _kept_criterion_on_solidity(ctx, monkeypatch, selected=["A1"])
    _split_selection_changed(ctx)
    assert [r[0].currentData() for r in ctx.runtime.cell_browser.criteria_rows] == ["shape_solidity"]
    assert said and said[-1] == _NO_SOLIDITY


@pytest.mark.parametrize("selected, bound, source", [
    pytest.param(["A1", "B1"], "0.1", "criteria", id="a-selected-well-has-it"),
    pytest.param(["A1"], "", "criteria", id="the-row-sets-no-bound"),
    pytest.param(["A1"], "0.1", "gates", id="the-source-ignores-the-criteria"),
    pytest.param(["A1"], "0.1", "set:mine", id="a-saved-set-ignores-the-criteria"),
])
def test_the_reason_is_not_said_when_it_is_not_the_reason(qtbot, world, monkeypatch, selected, bound, source):
    """The sentence appears only when the column's absence is what empties the gallery. The wrong implementation: saying
    it for every kept criterion, whatever the selection, the bounds or the Source (a gate or a saved set ignores the
    criteria, so an empty gallery there says the Source's own hint)."""
    from review.core import cell_sets

    ctx = _page(qtbot, world, "Cell Browser")
    if source.startswith("set:"):
        assert cell_sets.add_set(ctx, [(WELL, "001", "00h00m", "2")], name=source[len("set:"):]) is not None
    said = _kept_criterion_on_solidity(ctx, monkeypatch, selected=selected, bound=bound)
    cb = ctx.runtime.cell_browser
    cb.source_cb.blockSignals(True)
    cb.source_cb.setCurrentIndex(cb.source_cb.findData(source))
    cb.source_cb.blockSignals(False)
    _split_selection_changed(ctx)
    said += _refresh(ctx)
    assert not any("selected wells have no" in m for m in said), said
    if source.startswith("set:"):
        assert ctx.runtime.cell_browser.state.saved_cells == "mine"
        assert any(m.startswith("None of the cells saved as") for m in said), said


def test_the_page_refresh_joins_the_reason_between_the_criteria_and_sort_removals(qtbot, world, monkeypatch):
    """Q195 on a page refresh after a Generate, with a removed criterion and a removed sort key beside it: one status
    line, criteria sentences first (the removal, then the reason), then the sort removal."""
    ctx = _page(qtbot, world, "Cell Browser")
    _kept_criterion_on_solidity(ctx, monkeypatch, selected=["A1"])
    C.apply_filters(ctx)                                  # a gallery was collected, and came up empty
    _row_on(ctx, "shape_eccentricity", "Eccentricity")
    _sort_on(ctx, "shape_extent", "Extent")
    said = _refresh(ctx)
    assert said == ["Criterion on Eccentricity removed: that column no longer exists. " + _NO_SOLIDITY
                    + " Sort on Extent removed: that column no longer exists."]


def test_generate_on_wells_lacking_a_kept_column_says_why(qtbot, world, monkeypatch):
    """Generate's empty gallery names the same reason ahead of the generic hint."""
    ctx = _page(qtbot, world, "Cell Browser")
    said = _kept_criterion_on_solidity(ctx, monkeypatch, selected=["A1"])
    C.apply_filters(ctx)
    assert said and said[-1] == _NO_SOLIDITY


# -- Round 8: a sentence a drawing page would overwrite, and Q195 only for a collected gallery -------------------------

_RATIO_GONE = "Criterion on R (ratio) removed: that column no longer exists."


def _criterion_on_a_deleted_ratio(ctx):
    from review.core.channel_state_controller import set_ratio_metrics
    from review.domain.ratio_models import RatioMetric
    from review.features.image_browser.cell_browser import criteria_view as V
    from review.features.registry import _activate_cell_browser

    chan = list(ctx.state.channel.fluor_channels or ["GFP"])[0]
    set_ratio_metrics(ctx, [RatioMetric(name="R", numerator_channel=chan, numerator_metric="mean_intensity",
                                        denominator_channel=chan, denominator_metric="mean_intensity")])
    _activate_cell_browser(ctx)
    V._add_row(ctx, "ratio:R")
    assert ctx.runtime.cell_browser.criteria_rows[0][0].currentData() == "ratio:R"
    set_ratio_metrics(ctx, [])


def test_a_refresh_while_a_page_draws_says_the_removal_after_the_count(qtbot, world, monkeypatch):
    """The page refresh removes a row while a page is still being composed: the finished page writes the count, which
    would replace the sentence, so it writes "<count>. <sentence>" once. The wrong implementation: saying the sentence
    only at the moment of the refresh."""
    from review.features.image_browser.cell_browser import criteria_view as V

    ctx = _page(qtbot, world, "Cell Browser")
    cb = ctx.runtime.cell_browser
    _criterion_on_a_deleted_ratio(ctx)
    cb.state.loading_page = True                          # a page is drawing
    said: list[str] = []
    ctx.notify.set_status = said.append
    V.cell_browser_sidebar_refresh(ctx)
    assert said == [_RATIO_GONE]
    C.on_page_finished(ctx, {"gen": cb.gen or 0})
    assert said[-1] == f"{C.count_text(cb.state)}. {_RATIO_GONE}"
    C.on_page_finished(ctx, {"gen": cb.gen or 0})         # the next page: the count alone
    assert said[-1] == f"{C.count_text(cb.state)}."


def test_a_load_drops_a_pending_sentence(qtbot, world):
    """A sentence held for a page of the previous dataset is not said in the new one. The wrong implementation: carrying
    it across the reset with the display preferences."""
    ctx = _page(qtbot, world, "Cell Browser")
    ctx.runtime.cell_browser.state.pending_note = _RATIO_GONE
    _fire_dataset_loaded(ctx)
    assert ctx.runtime.cell_browser.state.pending_note == ""


def test_opening_the_page_before_any_generate_does_not_say_why_a_gallery_is_empty(qtbot, world, monkeypatch):
    """Q195 explains an empty gallery; before a Generate there is none. The selected wells lack the kept criterion's
    column, the page is opened, nothing is said. The wrong implementation: saying it on every refresh."""
    ctx = _page(qtbot, world, "Cell Browser")
    said = _kept_criterion_on_solidity(ctx, monkeypatch, selected=["A1"])
    assert ctx.runtime.cell_browser.state.generated is False
    said += _refresh(ctx)
    assert not any("selected wells have no" in m for m in said), said
    assert [r[0].currentData() for r in ctx.runtime.cell_browser.criteria_rows] == ["shape_solidity"]


def test_an_edit_landing_that_empties_the_gallery_says_why(qtbot, world, monkeypatch):
    """``redraw_outlines`` re-collects a generated gallery; when that comes up empty because the selected wells lack a
    criterion's column, it names the reason, not the generic hint."""
    ctx = _page(qtbot, world, "Cell Browser")
    said = _kept_criterion_on_solidity(ctx, monkeypatch, selected=["A1"])
    C.apply_filters(ctx)
    said.clear()
    C.redraw_outlines(ctx, "A1")
    assert said and said[-1] == _NO_SOLIDITY


def test_a_gallery_showing_cells_is_not_called_empty(qtbot, world, monkeypatch):
    """Generate found cells (B1 has the column); the selection then narrows to A1 without a re-collect and the page is
    opened. The gallery still shows B1's cells, so "No cells match" would be false. The wrong implementation: judging
    the current selection whatever the gallery holds."""
    ctx = _page(qtbot, world, "Cell Browser")
    said = _kept_criterion_on_solidity(ctx, monkeypatch, selected=["A1", "B1"])
    monkeypatch.setattr(C, "collect_cells", lambda *_a, **_k: [_cell()])
    C.apply_filters(ctx)
    qtbot.waitUntil(lambda: not ctx.runtime.cell_browser.state.loading_page, timeout=10000)
    assert ctx.runtime.cell_browser.state.cells
    monkeypatch.setattr(ctx.state.selection, "selected_wells", ["A1"])
    said += _refresh(ctx)
    assert not any("selected wells have no" in m for m in said), said


def test_a_note_held_for_a_superseded_page_is_not_said_with_the_next_collect(qtbot, world, monkeypatch):
    """A refresh removes a row while a page draws, so its sentence is held for that page; a Generate then supersedes
    the page before it finishes. The new collect removed nothing, so its count is said alone. The wrong
    implementation: leaving the held note on the state, so the Generate's count carries a removal it did not make."""
    ctx = _page(qtbot, world, "Cell Browser")
    cb = ctx.runtime.cell_browser
    _criterion_on_a_deleted_ratio(ctx)
    cb.state.loading_page = True                          # a page is drawing
    said = _refresh(ctx)
    assert said == [_RATIO_GONE] and cb.state.pending_note == _RATIO_GONE
    monkeypatch.setattr(C, "collect_cells", lambda *_a, **_k: [_cell()])
    ctx.state.channel.fluor_channels = ctx.state.channel.fluor_channels or ["GFP"]
    cb.state.loading_page = False
    C.apply_filters(ctx)                                  # Generate: a new collect, the old page superseded
    qtbot.waitUntil(lambda: not cb.state.loading_page, timeout=10000)
    assert said[-1] == f"{C.count_text(cb.state)}."
    assert cb.state.pending_note == ""
