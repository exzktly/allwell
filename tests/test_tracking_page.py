"""Row J1: the Tracking page exists. The descriptor, the page shell, its state, its empty states and its hooks.

Every test that needs the page builds it through ``tests/_minimal_shell.py::build_page``, which calls the registry's own
``build(ctx, frame)`` for the ``Tracking`` descriptor, on J13's tracked dataset (``tests/fixtures/tracked_dataset.py``).
What a view draws is the views' rows (J4 to J9); this file holds what exists without them.

**Two things the row asks for that this file does differently, and why.** The row says a *dataset load* calls
``load_well_tracks`` for no well. The cache projector (row C3), which the Tracking descriptor registers, joins tracks
onto every frame the loader reads, so a plate that fits the row-cache budget is opened with its rows read and each well's
tracks loaded by the projector on the loader's own thread. What the page adds is asserted: ``tr_on_dataset_loaded`` and
building the page read no well's tracks, and a plate opened over the row-cache budget (the loader's other path, run through ``_open_wells``) reads
none for a well whose rows were not read. And the row's drawn-line assertion (a line with ``gid`` ``track:A01:1``) needs the
Traces view, which row J4 builds, so it is written there.
"""

from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest

from tests._minimal_shell import build_page, load_dataset
from tests.fixtures.tracked_dataset import SCHEMA, SEPARATOR, build_tracked_dataset

pytest.importorskip("tifffile")

VIEW_TEXTS = ["Traces", "Cells", "Lineage", "Divisions", "Motility", "Table"]
STALE_TEXT = "Tracks: 1 well(s) have fields whose tracks are out of date and are not shown (A01)."


@pytest.fixture(autouse=False)
def clean_memo():
    from review.data import track_store

    track_store.clear_memo()
    yield track_store
    track_store.clear_memo()


def _build(tmp_path, **kwargs):
    kwargs.setdefault("wells", ("A01",))
    kwargs.setdefault("fovs", ("001",))
    kwargs.setdefault("gap_fov", None)
    return build_tracked_dataset(tmp_path / "ds", **kwargs)


def _spy_loads(monkeypatch) -> list[str]:
    """Every well ``review.data.track_store.load_well_tracks`` is asked for from now on."""
    from review.data import track_store

    calls: list[str] = []
    real = track_store.load_well_tracks

    def spy(out_dir, well, **kw):
        calls.append(well)
        return real(out_dir, well, **kw)

    monkeypatch.setattr(track_store, "load_well_tracks", spy)
    return calls


def _select(ctx, *wells):
    from review.features.tracking import controller

    ctx.state.selection.selected_wells = set(wells)
    controller.tr_on_selection_changed(ctx)


def _collected(qtbot, ctx):
    """Wait for the collection in flight (if any) to land, and return what it collected."""
    st = ctx.state.feature_slice("tracking")
    qtbot.waitUntil(lambda: st.bridge is None and st.data is not None, timeout=10000)
    return st.data


def _open_over_budget(ctx, path: Path, monkeypatch) -> None:
    """The loader's own ``_open_wells`` over a row-cache budget of a kilobyte (``RowCache.set_budget``): the first well's rows are read, the
    cache evicts, and every later well is registered with no rows read. This is the path a plate too big for memory takes."""
    from review.core import load_controller
    from review.core.load_controller import _looks_like_well_measurement_csv, _open_wells, _resolve_fov_tp_extractor
    from review.domain.viewer_state import read_pipeline_info
    from util.csv_gz import glob_csvs

    # the opening dialog's progress bar is chrome of the full window, which this shell does not have
    monkeypatch.setattr(load_controller, "_step_progress", lambda *a, **k: None)
    monkeypatch.setattr(load_controller, "_opening_set_phase", lambda *a, **k: None)
    ds = ctx.state.dataset
    extractor, _fluor, smfish, info = read_pipeline_info(path, logger=None, check_parent=True)
    ds.fov_tp_extractor = _resolve_fov_tp_extractor(extractor, info)
    ds.pipeline_info = info
    ctx.state.channel.smfish_channels = smfish
    ds.begin_load(path)
    ds.cache.set_budget(1024)
    csvs = [c for c in glob_csvs(path) if not c.name.startswith(".") and _looks_like_well_measurement_csv(c)]
    from types import SimpleNamespace

    from review.data.data_loading import extract_well_token

    _open_wells(ctx, SimpleNamespace(_extract_well_token=extract_well_token), csvs)


# ── the descriptor ───────────────────────────────────────────────────────────────────────────────────────


def test_the_descriptor_is_the_one_the_row_lists():
    from review.features.registry import build_feature_registry

    registry = build_feature_registry()
    d = registry.get("Tracking")
    assert (d.name, d.group, d.icon, d.on_phone, d.lazy_only, d.removable) == ("Tracking", "Assays", "move", True,
                                                                              True, True)
    assert d.per_well_selection is True
    assert sorted(d.services) == ["agent.draw_tracks", "agent.list_tracks", "agent.track_images", "agent.tracking_settings",
                                  "agent.tracks_described", "tracking.show_track", "tracking.track_frames", "tracking.track_of"]
    assert [s.key for s in d.rail_sections] == ["_sidebar_main_frame"]
    assert [s.attr for s in d.states] == ["tracking"]
    # none of the keywords the row says it passes no value for is given: each is the descriptor's own default
    import dataclasses

    defaults = {f.name: (f.default if f.default is not dataclasses.MISSING else f.default_factory())
                for f in dataclasses.fields(type(d))
                if f.default is not dataclasses.MISSING or f.default_factory is not dataclasses.MISSING}
    for name in ("persistence", "parent", "plate_drag_source", "fold_change_scope_factory", "plot_card_decorator",
                 "observations", "single_well_selection", "subtab_inset", "sheet"):
        assert getattr(d, name) == defaults[name], name
    # the page's place in the rail: after Nanowells, before smFISH
    names = [x.name for x in registry.all()]
    assert names.index("Nanowells") < names.index("Tracking") < names.index("smFISH")


def test_the_registry_imports_nothing_of_the_package_at_module_scope_and_its_factories_resolve_lazily():
    import review.features.registry as registry_module
    from review.features.tracking import controller
    from tests._repo_scan import parse_source

    tree = parse_source(registry_module.__file__)
    top_level = [n for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom))]
    named = [getattr(n, "module", None) or n.names[0].name for n in top_level]
    assert not [m for m in named if "features.tracking" in m]
    assert registry_module._redraw_tracking() is controller.tr_redraw
    snapshot, apply = registry_module._tracking_view_state_io()
    assert (snapshot.__name__, apply.__name__) == ("snapshot_tracking", "apply_tracking")
    assert registry_module._svc_tracking("tr_redraw")() is controller.tr_redraw


# ── the page, built by the registry's own builder ────────────────────────────────────────────────────────


def test_the_page_is_built_by_the_registry_and_registers_what_the_row_names(qtbot, tmp_path, clean_memo):
    from PySide6.QtWidgets import QStackedWidget, QTabBar, QToolButton

    ds = _build(tmp_path)
    ctx, _window, _frame, _bands = build_page(qtbot, "Tracking", ds.out_dir)
    w = ctx.widgets
    for key in ("_tr_view_bar", "_tr_binder", "_tr_card", "_tr_fig", "_tr_canvas", "_tr_table", "_tr_status",
                "_tr_notice", "_tr_refresh_controls", "_tr_page_visible"):
        assert w.get_or_none(key) is not None, key
    bar = w.get("_tr_view_bar")
    assert isinstance(bar, QTabBar) and bar.objectName() == "PlottingSubTabs"
    assert [bar.tabText(i) for i in range(bar.count())] == VIEW_TEXTS
    assert [bar.tabData(i) for i in range(bar.count())] == ["traces", "cells", "lineage", "divisions", "motility", "table"]
    assert w.get("_tr_fig") is w.get("_tr_card").figure and w.get("_tr_canvas") is w.get("_tr_card").canvas
    assert w.get("_tr_notice").isHidden()
    assert w.get("_tr_status").property("textRole") == "help"
    assert w.get("_tr_page_visible")() is True
    # the figure, in its scroll area, and the table share one stack, which is what the empty-state wrapper wraps
    scroll = w.get("_tr_card_scroll")
    assert scroll.widget() is w.get("_tr_card")
    stack = scroll.parentWidget()
    assert isinstance(stack, QStackedWidget) and w.get("_tr_table").parentWidget() is stack
    assert w.get("_tr_cells_host").parentWidget() is stack
    assert w.get_or_none("_tr_editor") is None             # the Cells view's body is built when the view is first shown
    assert stack.currentWidget() is scroll
    from review.features.tracking.state import TrackingState

    assert type(ctx.state.feature_slice("tracking")) is TrackingState
    # the band's fixed actions are the Share, Display and Style buttons the row lists (Share first)
    texts = [b.text() for b in _window.findChildren(QToolButton)]
    assert "Display" in texts and "Style" in texts and "Share ▾" in texts


def test_choosing_a_view_tab_writes_the_view_and_shows_the_table_or_the_card(qtbot, tmp_path, clean_memo):
    ds = _build(tmp_path)
    ctx, _window, _frame, _bands = build_page(qtbot, "Tracking", ds.out_dir)
    bar, st = ctx.widgets.get("_tr_view_bar"), ctx.state.feature_slice("tracking")
    stack = ctx.widgets.get("_tr_card_scroll").parentWidget()
    bar.setCurrentIndex(5)
    assert st.view == "table" and stack.currentWidget() is ctx.widgets.get("_tr_table")
    bar.setCurrentIndex(2)
    assert st.view == "lineage" and stack.currentWidget() is ctx.widgets.get("_tr_card_scroll")
    bar.setCurrentIndex(1)
    assert st.view == "cells" and stack.currentWidget() is ctx.widgets.get("_tr_cells_host")
    assert ctx.widgets.get("_tr_editor").parentWidget() is ctx.widgets.get("_tr_cells_host")
    # a state change made elsewhere moves the tab, through the band's refresh, without writing the view back
    st.view = "motility"
    ctx.widgets.get("_tr_refresh_controls")()
    assert bar.currentIndex() == 4 and st.view == "motility"


# ── tracks are read per well, when the page first needs them ─────────────────────────────────────────────


def test_a_plate_opened_without_its_rows_reads_no_well_s_tracks_and_neither_does_the_hook(
        qtbot, tmp_path, monkeypatch, clean_memo):
    from review.data import track_join
    from review.features.tracking import controller

    ds = _build(tmp_path, wells=("A01", "A02", "B01"))
    ctx, _window, _frame, _bands = build_page(qtbot, "Tracking")
    calls = _spy_loads(monkeypatch)
    joined: list[str] = []
    real_load_for = track_join.load_for
    monkeypatch.setattr(track_join, "load_for", lambda c, w: (joined.append(w), real_load_for(c, w))[1])
    _open_over_budget(ctx, ds.out_dir, monkeypatch)
    dataset = ctx.state.dataset
    assert sorted(dataset.well_paths) == ["A01", "A02", "B01"]
    # the loader read the first wells' rows, met the budget, and registered the rest without rows; the cache projector
    # read tracks for the wells whose rows were read and for no other
    # the track join and the mask-edit projector each ask the store's memo once per well they project
    assert joined == ["A01", "A02"] and calls == ["A01", "A01", "A02", "A02"]
    assert "B01" not in dataset.cache
    before = (list(joined), list(calls))
    controller.tr_on_dataset_loaded(ctx)
    assert (joined, calls) == before                     # the hook reads no well: 96 wells would be 3 s
    st = ctx.state.feature_slice("tracking")
    assert st.data == {}                                 # nothing is selected, so nothing is read
    # the page reads the wells it is about, and only those, when it is first asked to
    unread = "B01"
    _select(ctx, unread)
    data = _collected(qtbot, ctx)
    assert sorted(data) == [unread] and data[unread].status.kind == "usable"
    assert calls[-1] == unread and joined[-1] == unread


def test_building_the_page_and_the_dataset_hook_add_no_read_to_an_eagerly_opened_plate(
        qtbot, tmp_path, monkeypatch, clean_memo):
    from review.features.tracking import controller

    ds = _build(tmp_path, wells=("A01", "B01"))
    ctx, _window, _frame, _bands = build_page(qtbot, "Tracking", ds.out_dir)
    # the projector has joined each well while the loader read it; that is the memo the hook finds, not a new read
    from review.data import track_store

    assert {k[1] for k in track_store._MEMO} == {"A01", "B01"}
    calls = _spy_loads(monkeypatch)
    controller.tr_on_dataset_loaded(ctx)
    assert calls == []


# ── the dataset hook ─────────────────────────────────────────────────────────────────────────────────────


def test_a_dataset_load_starts_the_settings_again_and_keeps_the_slice_object(qtbot, tmp_path, clean_memo):
    from review.features.tracking import controller

    ds = _build(tmp_path)
    ctx, _window, _frame, _bands = build_page(qtbot, "Tracking", ds.out_dir)
    st = ctx.state.feature_slice("tracking")
    ctx.widgets.register("_tr_page_visible", lambda: False)         # a hidden page collects when it is next shown
    st.view, st.channel, st.metric, st.tracks, st.min_steps = "table", "GFP", "Mean Intensity", "born", 7
    st.focus, st.frame, st.lineage, st.table_search = ("A01", 6), "02h00m", ("A01", 2), "x"
    st.data, st.hits, st.bridge, before = {"A01": object()}, [1], object(), st.request
    controller.tr_on_dataset_loaded(ctx)
    assert ctx.state.feature_slice("tracking") is st
    assert st.to_config() == type(st)().to_config()
    assert (st.data, st.hits, st.bridge) == (None, [], None)
    assert st.request > before
    assert ctx.widgets.get("_tr_view_bar").currentIndex() == 0      # the band follows the state it was reset to


def test_a_collection_started_for_the_old_dataset_is_dropped_when_it_lands(qtbot, tmp_path, monkeypatch, clean_memo):
    import core.worker_bridge as bridge

    from review.features.tracking import controller

    ds = _build(tmp_path)
    ctx, _window, _frame, _bands = build_page(qtbot, "Tracking", ds.out_dir)
    landing = {}
    monkeypatch.setattr(bridge, "run_off_thread",
                        lambda fn, *, on_done, on_failed=None, **kw: landing.update(done=on_done, job=fn) or object())
    ctx.state.selection.selected_wells = {"A01"}
    controller.tr_recompute(ctx)
    assert "done" in landing
    old_done, result = landing["done"], landing["job"]()   # what the worker returns, for the dataset about to go
    shown = ctx.widgets.get("_tr_page_visible")
    ctx.widgets.register("_tr_page_visible", lambda: False)   # hidden, so the hook starts no collection of its own
    controller.tr_on_dataset_loaded(ctx)
    ctx.widgets.register("_tr_page_visible", shown)
    old_done(result)
    assert ctx.state.feature_slice("tracking").data is None
    # while a collection nobody replaced does land
    landing.clear()
    controller.tr_recompute(ctx)
    landing["done"](landing["job"]())
    assert sorted(ctx.state.feature_slice("tracking").data) == ["A01"]


def test_a_second_dataset_frees_the_first_one_s_tracks_but_keeps_its_own(qtbot, tmp_path, clean_memo):
    """Row C3, assertion (12): after loading a second dataset and calling ``tr_on_dataset_loaded`` the memo holds no
    entry for the first folder and still holds the second's."""
    from review.features.tracking import controller

    first = build_tracked_dataset(tmp_path / "one", wells=("A01",), fovs=("001",), gap_fov=None)
    second = build_tracked_dataset(tmp_path / "two", wells=("A01",), fovs=("001",), gap_fov=None)
    ctx, _window, _frame, _bands = build_page(qtbot, "Tracking", first.out_dir)
    assert {k[0] for k in clean_memo._MEMO} == {str(first.out_dir.resolve())}
    load_dataset(ctx, second.out_dir)
    assert {k[0] for k in clean_memo._MEMO} == {str(first.out_dir.resolve()), str(second.out_dir.resolve())}
    controller.tr_on_dataset_loaded(ctx)
    assert {k[0] for k in clean_memo._MEMO} == {str(second.out_dir.resolve())}


def test_the_hook_says_which_wells_are_out_of_date_once_and_on_the_window_thread(
        qtbot, tmp_path, monkeypatch, clean_memo):
    from review.features.tracking import controller

    ds = _build(tmp_path, wells=("A01", "B01"), stale=("A01",))
    toasts, statuses = [], []
    ctx, _window, _frame, _bands = build_page(qtbot, "Tracking")
    monkeypatch.setattr(ctx.notify, "toast", lambda text, **kw: toasts.append(text))
    monkeypatch.setattr(ctx.notify, "set_status", lambda text, *a, **kw: statuses.append(text))
    load_dataset(ctx, ds.out_dir)
    assert toasts == []                                # the projector, which may run on a worker, says nothing
    controller.tr_on_dataset_loaded(ctx)
    assert toasts == [STALE_TEXT] and statuses == [STALE_TEXT]
    controller.tr_on_dataset_loaded(ctx)               # the memo entry was spoken for
    assert toasts == [STALE_TEXT]


# ── the hooks ────────────────────────────────────────────────────────────────────────────────────────────


def test_activating_collects_the_selected_wells_even_before_the_page_looks_shown_and_a_selection_on_a_hidden_page_collects_nothing(
        qtbot, tmp_path, monkeypatch, clean_memo):
    from review.features.tracking import controller

    ds = _build(tmp_path, wells=("A01", "B01"))
    ctx, _window, _frame, _bands = build_page(qtbot, "Tracking", ds.out_dir)
    st = ctx.state.feature_slice("tracking")
    ctx.state.selection.selected_wells = {"A01", "B01"}
    shown = ctx.widgets.get("_tr_page_visible")
    ctx.widgets.register("_tr_page_visible", lambda: False)
    controller.tr_on_selection_changed(ctx)
    assert st.data is None and st.request == 0 and st.bridge is None
    # Choosing the page is what makes it shown, and on a first visit the lazy builder's frame is shown after the hook
    # has run, so the page does not yet look shown: the activation collects all the same.
    controller.tr_on_activate(ctx)
    assert sorted(_collected(qtbot, ctx)) == ["A01", "B01"]
    ctx.widgets.register("_tr_page_visible", shown)
    # a second activation with the same wells draws from what was collected
    calls = _spy_loads(monkeypatch)
    request = st.request
    controller.tr_on_activate(ctx)
    assert st.request == request and calls == []
    # a selection that changes the wells collects again
    _select(ctx, "B01")
    qtbot.waitUntil(lambda: sorted(st.data) == ["B01"], timeout=10000)


def test_a_selection_clears_the_focus_only_when_the_focused_well_leaves_the_page(qtbot, tmp_path, clean_memo):
    ds = _build(tmp_path, wells=("A01", "B01"))
    ctx, _window, _frame, _bands = build_page(qtbot, "Tracking", ds.out_dir)
    st = ctx.state.feature_slice("tracking")
    st.focus = ("A01", 6)
    _select(ctx, "A01", "B01")
    assert st.focus == ("A01", 6)
    _select(ctx, "B01")
    assert st.focus is None


def test_a_channel_change_collects_again(qtbot, tmp_path, monkeypatch, clean_memo):
    from review.features.tracking import controller

    ds = _build(tmp_path)
    ctx, _window, _frame, _bands = build_page(qtbot, "Tracking", ds.out_dir)
    ctx.state.selection.selected_wells = {"A01"}
    st = ctx.state.feature_slice("tracking")
    controller.tr_on_channel_changed(ctx)
    assert st.request == 1
    _collected(qtbot, ctx)


# ── the empty states ─────────────────────────────────────────────────────────────────────────────────────


def _reason(ctx):
    from review.features.tracking.controller import tracking_empty_reason

    r = tracking_empty_reason(ctx)
    return None if r is None else (r.title, r.hint, r.busy)


def test_a_dataset_with_no_record_has_no_tracks_and_says_how_they_are_made(qtbot, tmp_path, clean_memo):
    ds = _build(tmp_path, wells=("A01", "A02"), untracked=("A01", "A02"))
    ctx, _window, _frame, _bands = build_page(qtbot, "Tracking", ds.out_dir)
    _select(ctx, "A01")
    assert _reason(ctx) == (
        "This dataset has no tracks",
        "Tracks are made by a run with Track cells ticked on the Analyze form, on this computer or on a remote host. "
        "Nanowell runs are not tracked.", False)
    # the stack the wrapper makes shows that placeholder, and not the figure
    stack = ctx.window._plot_empty_stacks[-1]
    assert stack.currentIndex() == 0


def test_before_a_collection_has_landed_the_page_is_reading(qtbot, tmp_path, clean_memo):
    ds = _build(tmp_path)
    ctx, _window, _frame, _bands = build_page(qtbot, "Tracking", ds.out_dir)
    assert ctx.state.feature_slice("tracking").data is None
    assert _reason(ctx) == ("Reading tracks…", "", True)


def test_with_nothing_selected_the_page_asks_for_wells(qtbot, tmp_path, clean_memo):
    ds = _build(tmp_path)
    ctx, _window, _frame, _bands = build_page(qtbot, "Tracking", ds.out_dir)
    _select(ctx)
    _collected(qtbot, ctx)
    assert _reason(ctx) == ("No wells selected", "Select wells on the plate to see their tracks.", False)


def test_a_well_whose_tracks_are_stale_gets_the_out_of_date_state_and_no_figure(qtbot, tmp_path, clean_memo):
    ds = _build(tmp_path, stale=("A01",))
    ctx, _window, _frame, _bands = build_page(qtbot, "Tracking", ds.out_dir)
    _select(ctx, "A01")
    _collected(qtbot, ctx)
    assert _reason(ctx) == (
        "The tracks are out of date",
        "These tracks were made from earlier segmentation masks, so they no longer describe the plate's cells. "
        "Run the plate again with Track cells ticked to draw this page.", False)


def test_a_stale_well_beside_an_untracked_one_is_not_the_out_of_date_state(qtbot, tmp_path, clean_memo):
    ds = _build(tmp_path, wells=("A01", "A02", "B01"), stale=("A01",), untracked=("A02",))
    ctx, _window, _frame, _bands = build_page(qtbot, "Tracking", ds.out_dir)
    _select(ctx, "A01", "A02")
    _collected(qtbot, ctx)
    assert _reason(ctx) == (
        "None of the selected wells has tracks",
        "Tracked wells in this dataset: A01, B01. A01: tracks are out of date. A02: not tracked in this run.", False)


def test_no_selected_well_usable_names_the_tracked_wells_and_each_selected_one_s_reason(qtbot, tmp_path, clean_memo):
    ds = _build(tmp_path, wells=("A01", "A02", "B01"), untracked=("A01",))
    ctx, _window, _frame, _bands = build_page(qtbot, "Tracking", ds.out_dir)
    _select(ctx, "A01")
    _collected(qtbot, ctx)
    assert _reason(ctx) == (
        "None of the selected wells has tracks", "Tracked wells in this dataset: A02, B01. A01: not tracked in this run.",
        False)


def test_the_hint_spells_out_three_selected_wells_and_counts_the_rest(qtbot, tmp_path, clean_memo):
    wells = ("A01", "B01", "C01", "D01", "E01")
    ds = _build(tmp_path, wells=wells, failed=wells)
    ctx, _window, _frame, _bands = build_page(qtbot, "Tracking", ds.out_dir)
    _select(ctx, *wells)
    _collected(qtbot, ctx)
    assert _reason(ctx) == (
        "None of the selected wells has tracks",
        "Tracked wells in this dataset: A01, B01, C01, D01, E01. A01: tracking failed (out of memory). "
        "B01: tracking failed (out of memory). C01: tracking failed (out of memory). And 2 more.", False)


def test_the_tracked_wells_are_cut_after_twelve():
    from review.features.tracking.controller import _names

    thirteen = [f"{r}{c:02d}" for r in "AB" for c in range(1, 8)][:13]
    assert _names(thirteen) == ", ".join(thirteen[:12]) + " and 1 more"
    assert _names(thirteen[:12]) == ", ".join(thirteen[:12])


def test_a_usable_well_means_the_page_draws(qtbot, tmp_path, clean_memo):
    ds = _build(tmp_path, wells=("A01", "B01"), untracked=("B01",))
    ctx, _window, _frame, _bands = build_page(qtbot, "Tracking", ds.out_dir)
    _select(ctx, "A01", "B01")
    _collected(qtbot, ctx)
    assert _reason(ctx) is None                       # one usable well is enough; the untracked one is named later (J3)
    stack = ctx.window._plot_empty_stacks[-1]
    assert stack.currentIndex() == 1


def test_a_well_selected_after_the_collection_is_being_read_and_not_judged(qtbot, tmp_path, clean_memo):
    # A01 is out of date, so judged on the wells held alone the page would say so; B01 has not been read, which it says
    ds = _build(tmp_path, wells=("A01", "B01"), stale=("A01",))
    ctx, _window, _frame, _bands = build_page(qtbot, "Tracking", ds.out_dir)
    _select(ctx, "A01")
    _collected(qtbot, ctx)
    assert _reason(ctx)[0] == "The tracks are out of date"
    ctx.state.selection.selected_wells = {"A01", "B01"}         # B01 is selected and its tracks are not yet read
    assert _reason(ctx) == ("Reading tracks…", "", True)


# ── a well's status ──────────────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("kwargs, kind, reason", [
    ({}, "usable", ""),
    ({"stale": ("A01",)}, "stale", "tracks are out of date"),
    ({"untracked": ("A01",)}, "untracked", "not tracked in this run"),
    ({"failed": ("A01",)}, "failed", "tracking failed (out of memory)"),
])
def test_well_status_of_each_kind(tmp_path, clean_memo, kwargs, kind, reason):
    from review.features.tracking.collect import well_status

    ds = _build(tmp_path, **kwargs)
    tracks = clean_memo.load_well_tracks(ds.out_dir, "A01", schema=SCHEMA, sep=SEPARATOR)
    status = well_status(tracks)
    assert (status.kind, status.reason) == (kind, reason)


def test_a_well_with_one_tracked_field_and_one_stale_is_usable(tmp_path, clean_memo):
    import dataclasses

    from review.features.tracking.collect import well_status

    ds = _build(tmp_path, fovs=("001", "002"))
    tracks = clean_memo.load_well_tracks(ds.out_dir, "A01", schema=SCHEMA, sep=SEPARATOR)
    mixed = dataclasses.replace(tracks, field_states={"001": "tracked", "002": "stale"})
    assert (well_status(mixed).kind, well_status(mixed).reason) == ("usable", "")
    only_stale = dataclasses.replace(tracks, field_states={"001": "stale", "002": "stale"})
    assert well_status(only_stale).kind == "stale"


def test_a_launcher_that_declined_to_track_a_well_gives_its_own_reason(tmp_path, clean_memo):
    from review.features.tracking.collect import well_status

    ds = _build(tmp_path)
    record = ds.out_dir / "tracks" / "A01_record.json"
    body = json.loads(record.read_text())
    body["not_tracked"] = {"reason": "the well has one timepoint"}
    record.write_text(json.dumps(body))
    tracks = clean_memo.load_well_tracks(ds.out_dir, "A01", schema=SCHEMA, sep=SEPARATOR)
    status = well_status(tracks)
    assert (status.kind, status.reason) == ("untracked", "the well has one timepoint")


def test_a_failed_field_s_reason_is_its_first_line_cut_at_eighty_characters(tmp_path, clean_memo):
    from review.features.tracking.collect import well_status

    ds = _build(tmp_path, failed=("A01",))
    record = ds.out_dir / "tracks" / "A01_record.json"
    body = json.loads(record.read_text())
    body["fields"]["001"]["reason"] = "x" * 100 + "\nsecond line"
    record.write_text(json.dumps(body))
    tracks = clean_memo.load_well_tracks(ds.out_dir, "A01", schema=SCHEMA, sep=SEPARATOR)
    assert well_status(tracks).reason == "tracking failed (" + "x" * 80 + ")"


def test_record_wells_lists_the_directory_and_reads_nothing(tmp_path, monkeypatch, clean_memo):
    ds = _build(tmp_path, wells=("B01", "A01", "A02"), untracked=("A02",))
    calls = _spy_loads(monkeypatch)
    read: list[object] = []
    real_read_text = Path.read_text
    monkeypatch.setattr(Path, "read_text", lambda self, *a, **k: (read.append(self), real_read_text(self, *a, **k))[1])
    assert clean_memo.record_wells(ds.out_dir) == ["A01", "B01"]
    assert clean_memo.record_wells(tmp_path / "nowhere") == []
    assert calls == [] and read == [] and clean_memo._MEMO == {}


def test_record_wells_are_in_plate_order_with_a_name_it_cannot_read_last(tmp_path, clean_memo):
    tracks = tmp_path / "tracks"
    tracks.mkdir()
    for name in ("H01", "B12", "B02", "A10", "A9", "A_extra", "A01"):
        (tracks / f"{name}_record.json").write_text("{}")
    # A9 is the canonical A09; a name that is no well position follows every well
    assert clean_memo.record_wells(tmp_path) == ["A01", "A09", "A10", "B02", "B12", "H01", "A_extra"]


# ── the page's groups and the store ──────────────────────────────────────────────────────────────────────


def test_the_page_s_groups_are_the_selected_wells_each_on_its_own_with_the_plot_colours(qtbot, tmp_path, clean_memo):
    from review.data.data_loading import plot_group_color
    from review.features.tracking.collect import selection_groups

    ds = _build(tmp_path, wells=("A01", "B01"))
    ctx, _window, _frame, _bands = build_page(qtbot, "Tracking", ds.out_dir)
    assert selection_groups(ctx) == []
    ctx.state.selection.selected_wells = {"B01", "A01"}
    groups = selection_groups(ctx)
    assert [g.wells for g in groups] == [("A01",), ("B01",)]
    assert [g.name for g in groups] == ["A01", "B01"]
    assert [g.colour for g in groups] == [plot_group_color(ctx, "A01", None), plot_group_color(ctx, "B01", None)]
    assert groups[0].colour != groups[1].colour


def test_the_store_reads_and_writes_the_state_and_collects_again(qtbot, tmp_path, monkeypatch, clean_memo):
    from review.features.tracking import controller
    from review.features.tracking.controls import TrackingStore

    ds = _build(tmp_path)
    ctx, _window, _frame, _bands = build_page(qtbot, "Tracking", ds.out_dir)
    store = TrackingStore(ctx)
    seen, drawn = [], []
    monkeypatch.setattr(controller, "tr_recompute", lambda c: seen.append(c))
    monkeypatch.setattr(controller, "tr_redraw", lambda c: drawn.append(c))
    store.write("channel", "GFP")                       # another column: the wells are read again
    assert ctx.state.feature_slice("tracking").channel == "GFP" and seen == [ctx] and drawn == []
    store.write("min_steps", 5)                         # a choice among what was collected: only the drawing
    assert ctx.state.feature_slice("tracking").min_steps == 5 and store.read("min_steps") == 5
    assert seen == [ctx] and drawn == [ctx]
    ctx.state.feature_slice("tracking").view = "nonsense"
    assert store.view == "traces"


def test_the_store_s_interval_is_the_median_of_the_usable_wells_and_none_when_one_of_them_has_no_hours():
    from types import SimpleNamespace

    from review.features.tracking.collect import WellData, WellStatus
    from review.features.tracking.controls import TrackingStore
    from review.features.tracking.state import TrackingState

    def well(kind, hours):
        return WellData(status=WellStatus(kind), hours=None if hours is None else (0.0, hours),
                        interval=None if hours is None else SimpleNamespace(hours=hours))

    st = TrackingState(data={"A01": well("usable", 0.5), "A02": well("usable", 1.5), "A03": well("usable", 2.0),
                             "B01": well("stale", 100.0)})
    store = TrackingStore(SimpleNamespace(state=SimpleNamespace(feature_slice=lambda name: st)))
    assert store.interval_hours == 1.5
    st.data = {**st.data, "B02": well("usable", None)}       # a figure of these wells is in frames, so the boxes are
    assert store.interval_hours is None
    st.data = {k: v for k, v in st.data.items() if k != "B02"}
    assert store.interval_hours == 1.5
    st.data = {"B01": well("stale", 100.0)}
    assert store.interval_hours is None
    st.data = None
    assert store.interval_hours is None


def test_the_channel_list_leaves_out_the_ratios(qtbot, tmp_path, clean_memo):
    from review.core.channel_state_controller import plot_channel_options
    from review.domain.ratio_models import RatioMetric
    from review.features.tracking.controls import channel_options

    ds = _build(tmp_path)
    ctx, _window, _frame, _bands = build_page(qtbot, "Tracking", ds.out_dir)
    ratio = RatioMetric(name="r", numerator_channel="gfp", numerator_metric="mean_intensity",
                        denominator_channel="dapi", denominator_metric="mean_intensity")
    ctx.state.channel.ratio_metrics = [ratio]
    ctx.state.channel.label_to_channel_key = {"DAPI": "dapi", "GFP": "gfp", "GFP/DAPI": ratio.key()}
    offered = [o.value for o in plot_channel_options(ctx)]
    assert offered[:3] == ["DAPI", "GFP", "GFP/DAPI"] and "header:Shape Features" in offered
    assert [o.value for o in channel_options(ctx)] == [v for v in offered if v != "GFP/DAPI"]
    assert [o.value for o in channel_options(ctx)][:2] == ["DAPI", "GFP"]


# ── the state ────────────────────────────────────────────────────────────────────────────────────────────


def test_the_state_round_trips_through_json_and_stores_exactly_the_settings():
    from review.features.tracking.state import TrackingState

    st = TrackingState(view="motility", channel="GFP", metric="Mean Intensity", x_mode="since_birth",
                       tracks="born", min_steps=3, panels="together", max_lines=0, show_tracks=False,
                       show_well_means=False, show_band=False, lineage=("A01", 2), colour_by="none",
                       min_cycle_steps=1, msd_min_steps=2, max_lag_steps=4, table_start="born", table_fate="lost",
                       table_search="a", focus=("B01", 9), frame="02h00m", lineage_show="field", lineage_dividing=False,
                       viewer_match_channel=True)
    st.data, st.hits, st.request, st.bridge, st.summary = {"A01": 1}, [1], 5, object(), "2 wells in 1 group"
    config = json.loads(json.dumps(st.to_config()))
    assert sorted(config) == sorted(f for f in TrackingState().__dataclass_fields__
                                    if f not in ("data", "hits", "drawn", "request", "bridge", "summary", "restored",
                                                 "refocus", "reveal_owed", "narrow_drawn", "mask_request", "mask_latest",
                                                 "mask_bridges",
                                                 # the film's Side views box and mode: the film opens without them
                                                 "film_side_views", "film_side_mode",
                                                 # which of the track viewer's sections are folded: for the session only
                                                 "film_folded",
                                                 "lineage_memo"))
    assert config["focus"] == ["B01", 9] and config["lineage"] == ["A01", 2]
    back = TrackingState.from_config(config)
    assert back.to_config() == st.to_config() and back.focus == ("B01", 9) and back.lineage == ("A01", 2)
    assert (back.data, back.hits, back.request, back.bridge) == (None, [], 0, None)


def test_a_state_taken_from_a_saved_plot_owes_no_reveal():
    from review.features.tracking.state import TrackingState

    st = TrackingState(focus=("A01", 6), reveal_owed=True)
    st.adopt(TrackingState(focus=("B01", 9)))
    assert st.focus == ("B01", 9) and st.reveal_owed is False


def test_a_config_with_unknown_missing_or_mistyped_values_falls_back_to_the_defaults():
    from review.features.tracking.state import TrackingState

    fresh = TrackingState().to_config()
    assert TrackingState.from_config({}).to_config() == fresh
    assert TrackingState.from_config(None).to_config() == fresh
    bad = {"view": "pie", "x_mode": 3, "tracks": "some", "min_steps": -1, "max_lines": True, "show_band": "yes",
           "focus": ["A01"], "lineage": ["A01", "2"], "panels": None, "colour_by": "red", "lineage_show": "many", "lineage_dividing": 1, "frame": 4,
           "channel": 7, "viewer_match_channel": "yes", "future_key": 1}
    assert TrackingState.from_config(bad).to_config() == fresh
    assert TrackingState.from_config({"min_steps": 0, "max_lines": 0, "view": "table"}).min_steps == 0
    assert TrackingState.from_config({"min_steps": 0, "max_lines": 0}).max_lines == 0


def test_saving_and_restoring_a_page_puts_the_whole_configuration_back(qtbot, tmp_path, clean_memo):
    from review.features.tracking.view_state_io import apply_tracking, snapshot_tracking

    ds = _build(tmp_path)
    ctx, _window, _frame, _bands = build_page(qtbot, "Tracking", ds.out_dir)
    st = ctx.state.feature_slice("tracking")
    st.view, st.focus, st.min_steps = "lineage", ("A01", 6), 4
    block = json.loads(json.dumps(snapshot_tracking(ctx)))
    st.view, st.focus, st.min_steps = "traces", None, None
    apply_tracking(ctx, block)
    assert (st.view, st.focus, st.min_steps) == ("lineage", ("A01", 6), 4)
    assert ctx.widgets.get("_tr_view_bar").currentIndex() == 2
    apply_tracking(ctx, {})                              # an empty block restores nothing
    assert st.view == "lineage"


def test_the_page_draws_track_one_as_a_line_of_its_twelve_values(qtbot, tmp_path, clean_memo):
    """The test carried from row J1: the drawn line's ``gid`` and its y data, 101 to 211."""
    from review.data.metric_labels import METRIC_KEY_TO_LABEL
    from review.features.tracking import controller

    tracked = _build(tmp_path)
    ctx = build_page(qtbot, "Tracking", tracked.out_dir)[0]
    ctx.window.show()
    qtbot.waitExposed(ctx.window)
    st = ctx.state.feature_slice("tracking")
    st.channel, st.metric, st.min_steps = "GFP", METRIC_KEY_TO_LABEL["mean_intensity"], 0
    _select(ctx, "A01")
    _collected(qtbot, ctx)
    controller.tr_redraw(ctx)
    lines = {ln.get_gid(): ln for ax in ctx.widgets.get("_tr_fig").axes for ln in ax.get_lines()}
    assert "track:A01:1" in lines, sorted(g for g in lines if g)
    assert lines["track:A01:1"].get_ydata().tolist() == [101 + 10 * i for i in range(12)]


def test_a_tall_figure_scrolls_inside_the_page_rather_than_holding_the_window_to_it(qtbot, tmp_path, clean_memo):
    """A view's figure pins the card to its panels' height (Motility's six stacked panels are 2,289 px on a phone).
    Laid straight into the page, that pin was the page's least height and so the window's, and every screen, the
    desk's 980 px included, laid the page out under it (the every-page render test's ``under least`` on Traces,
    Lineage, Divisions and Motility). Wrong implementation: the card anywhere but in a scroll area of its own."""
    from PySide6.QtWidgets import QApplication

    from review.data.metric_labels import METRIC_KEY_TO_LABEL
    from review.features.tracking import controller
    from tests._layout_checks import _least_size

    ds = _build(tmp_path)
    ctx = build_page(qtbot, "Tracking", ds.out_dir)[0]
    ctx.window.show()
    qtbot.waitExposed(ctx.window)
    st = ctx.state.feature_slice("tracking")
    st.channel, st.metric, st.min_steps = "GFP", METRIC_KEY_TO_LABEL["mean_intensity"], 0
    ctx.state.selection.selected_wells = {"A01"}
    controller.tr_on_selection_changed(ctx)
    qtbot.waitUntil(lambda: st.bridge is None and st.data is not None and "A01" in st.data, timeout=10000)
    card = ctx.widgets.get("_tr_card")
    card.setMinimumHeight(2400)
    for _ in range(3):
        QApplication.processEvents()
    assert card.isVisible(), "the setup is not the figure on screen"
    # The stack the figure and the table share is what the page lays out; in the full app its least height reached
    # the window (here the minimal shell's frame does not carry it further, so the stack is where it is measured).
    stack = ctx.widgets.get("_tr_table").parentWidget()
    assert _least_size(stack)[1] < 1000, f"the figure's stack's least height is {_least_size(stack)[1]} px"
