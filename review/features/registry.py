"""The single assembly point for every Review-side feature descriptor.

This is the **only** module permitted to import ``review.features.*`` from
outside the features tree — the guardrail in
``tests/test_architecture_contracts.py`` enforces that core (``core/`` /
``data/`` / ``domain/`` / ``persistence/``) never does. Core reads features
exclusively through the ``FeatureRegistry`` this module builds.

Every callable here is a thin, *lazy* wrapper: it imports its feature module on
call, so importing this module (and building the registry at app startup) does
not eagerly pull heavy feature deps (TF / skimage / matplotlib-QtAgg). The hook
bodies are faithful relocations of the branches that previously lived in
``core/tab_controller.py``, ``core/selection_controller.py``, and
``core/channel_state_controller.py``.

To remove a feature: comment out its entry in ``FEATURES``. Its tab disappears
from the rail, its dispatch hooks stop firing, its persistence/fold-change
contributions drop out, and its ``AppState`` slice is no longer attached — with
no other edits and no startup error.
"""

from __future__ import annotations

# local imports: every first-party import inside a function here is deferred, so that importing this registry loads no
# page. A feature's modules, and the shared ones its descriptor calls, load when the descriptor first runs; a feature a
# build profile removes is therefore never named at module scope.

import importlib
import logging
from dataclasses import replace

from review.core.feature_registry import (
    MAIN_RAIL_SECTION,
    FeatureDescriptor,
    FeatureRegistry,
    RailSection,
    StateSpec,
)

#: The rail frames the pages declare (``FeatureDescriptor.rail_sections``).
#: Core shows a page's frames, and repaints the rail plate when the main frame
#: is among them, before the page's ``on_activate`` hook runs.
_MAIN = (MAIN_RAIL_SECTION,)
#: Segmentation's single-well picker and the preview beneath it.
_PREVIEW = (RailSection("_sidebar_preview_frame"),)
#: The Image Table's own multi-select picker, which ignores replicate sets.
_IMAGE_TABLE = (RailSection("_sidebar_image_table_frame"),)
#: Cell Browser's filters show *beside* the main frame, under the shared plate,
#: so they take none of the rail's slack.
_CELL_BROWSER = (MAIN_RAIL_SECTION, RailSection("_sidebar_cell_browser_frame", stretch=0))

_logger = logging.getLogger("review.runtime_app")


def _lazy_build(module_path: str, attr: str):
    """Return a ``build(ctx, frame)`` that imports *attr* from *module_path* on
    call and invokes ``attr(ctx, frame)`` (audit A15).

    Collapses the uniform tab-builder wrappers into declarative descriptors so
    the registry isn't 40+ near-identical ``def _build_x`` functions. The module
    path stays a greppable string literal and the import is still deferred to
    call time, so building the registry pulls no heavy feature deps.
    """
    def build(ctx, frame) -> None:
        getattr(importlib.import_module(module_path), attr)(ctx, frame)
    return build


def _lazy_hook(module_path: str, attr: str):
    """Return a ``hook(ctx)`` that imports *attr* on call.

    The same deferral :func:`_lazy_build` uses, for the lifecycle hooks a
    descriptor carries. Keeping them lazy is what lets a feature stay deletable:
    the registry names its module as a string and nothing is imported until the
    hook actually fires.
    """
    def hook(ctx) -> None:
        getattr(importlib.import_module(module_path), attr)(ctx)
    return hook


def _lazy_state(module_path: str, attr: str):
    """Return a no-arg factory that imports *attr* from *module_path* and
    constructs it — the uniform AppState-slice constructor shape (audit A15)."""
    def make():
        return getattr(importlib.import_module(module_path), attr)()
    return make


# ─────────────────────────────────────────────────────────────────────────────
# Tab builders — uniform ``build(ctx, frame)`` adapters over each feature's
# entry point (some take ``ctx``, some take the legacy ``app``; Review CSV is an
# app method). Mirrors the former ``_build_*`` closures in ``centre_view``.
# ─────────────────────────────────────────────────────────────────────────────

# Uniform ``build(ctx, frame)`` tab builders — declarative lazy descriptors (A15).
_build_lineplot = _lazy_build("review.features.lineplot.tab_view", "build_line_graphs_tab")
_build_barplot = _lazy_build("review.features.barplot.tab_view", "build_bar_plots_tab")
_build_scatter = _lazy_build("review.features.scatter.tab_view", "build_scatter_tab")
_build_distribution = _lazy_build("review.features.distribution.tab_view", "build_distribution_tab")
_build_heatmap = _lazy_build("review.features.heatmap.tab_view", "build_heatmap_tab")
_build_image_browser = _lazy_build("review.features.image_browser.tab_view", "build_image_browser_tab")


def _build_smfish(ctx, frame) -> None:
    from PySide6.QtWidgets import QVBoxLayout
    if frame.layout() is None:
        QVBoxLayout(frame).setContentsMargins(0, 0, 0, 0)
    try:
        # the feature can be removed: a build profile may leave it out
        from review.features.smfish.tab_view import build_smfish_tab
        build_smfish_tab(ctx, frame)
    except Exception:
        _logger.exception("Build for smFISH tab failed")


def _build_stats(ctx, frame) -> None:
    # the feature can be removed: a build profile may leave it out
    from review.features.stats.tab_view import build_stats_tab
    # One builder. The comparison-group editor is part of this page rather than
    # a rail section, so ``build_stats_tab`` builds it along with the rest and
    # there is no sidebar host frame to reach for.
    build_stats_tab(ctx, frame)


_build_multivariate = _lazy_build("review.features.multivariate.tab_view", "build_multivariate_tab")
_build_spatial = _lazy_build("review.features.spatial.tab_view", "build_spatial_tab")
_build_nanowell = _lazy_build("review.features.nanowell.tab_view", "build_nanowell_tab")
_build_saved_plots = _lazy_build("review.features.saved_plots.tab_view", "build_saved_plots_tab")
_build_batch_export = _lazy_build("review.features.batch_export.tab_view", "build_batch_export_tab")


# Review CSV's builder is ctx-native (``build_review_csv_tab(ctx, parent)``), so it
# is one of the uniform declarative lazy descriptors.
_build_review_csv = _lazy_build("review.features.review_csv.tab_view", "build_review_csv_tab")
_build_home = _lazy_build("review.features.home.tab_view", "build_home_tab")

_build_sample_map = _lazy_build("review.features.home.sample_map.tab_view",
                                "build_sample_map_subtab")
_build_response = _lazy_build("review.features.response.tab_view",
                              "build_response_tab")
_response_redraw = _lazy_hook("review.features.response.controller",
                              "redraw_response")
_build_pipeline_info = _lazy_build("review.features.home.pipeline_info.tab_view",
                                   "build_pipeline_info_subtab")
_build_triage = _lazy_build("review.features.home.triage.tab_view",
                            "build_triage_subtab")


def _build_cell_gating(ctx, frame) -> None:
    """Adapter: the Cell Gating builder takes no frame and finds its own.

    It has to. ``ensure_cell_gating_tab_built`` materializes this editor from
    the persistence hydrator, which has no sub-tab index to hand over, so the
    frame is passed through ``ctx.runtime.cell_gating`` instead of an argument.
    Stamping it here keeps that route working whichever way the build is reached.
    """
    # the feature can be removed: a build profile may leave it out
    from review.features.home.cell_gating.tab_view import build_cell_gating_subtab
    ctx.runtime.cell_gating.subtab_frame = frame
    build_cell_gating_subtab(ctx)


def _build_ratios(ctx, frame) -> None:
    """Adapter: the ratio editor is returned, not mounted.

    ``build_ratios_inline_panel`` parents the panel to *frame* but never adds it
    to a layout, so on its own it would paint at the origin at its size hint and
    never resize with the tab.
    """
    # the feature can be removed: a build profile may leave it out
    from review.features.home.ratios.tab_view import build_ratios_inline_panel
    layout = frame.layout()
    layout.addWidget(build_ratios_inline_panel(ctx, frame))
    layout.addStretch(1)



# ─────────────────────────────────────────────────────────────────────────────
# State factories — lazy constructors for each feature-owned ``AppState`` slice.
# ─────────────────────────────────────────────────────────────────────────────

# Uniform AppState-slice constructors — declarative lazy factories (A15).
_state_bar = _lazy_state("review.features.barplot.state", "BarPlotState")
_state_heatmap = _lazy_state("review.features.heatmap.state", "HeatmapState")
_state_distribution = _lazy_state("review.features.distribution.state", "DistributionState")
_state_scatter = _lazy_state("review.features.scatter.state", "ScatterState")
_state_smfish = _lazy_state("review.features.smfish.state", "SmfishState")
_state_stats = _lazy_state("review.features.stats.state", "StatsState")
_state_multivariate = _lazy_state("review.features.multivariate.state", "MultivariateState")
_state_spatial = _lazy_state("review.features.spatial.state", "SpatialState")
_state_view_3d = _lazy_state("review.features.view_3d.state", "View3dState")
_state_nanowell = _lazy_state("review.features.nanowell.state", "NanowellState")
_state_review_image = _lazy_state("review.features.image_browser.review_image.state", "ReviewImageState")
_state_preview = _lazy_state("review.features.image_browser.review_image.state", "PreviewState")
_state_image_table = _lazy_state("review.features.image_browser.image_table.state", "ImageTableState")
_state_playground = _lazy_state("review.features.image_browser.playground.state", "PlaygroundState")
_state_home = _lazy_state("review.features.home.state", "HomeState")
_state_response = _lazy_state("review.features.response.state", "ResponseState")


# ─────────────────────────────────────────────────────────────────────────────
# on_activate hooks — relocated from ``tab_controller.on_tab_change``. Each does
# the per-tab sidebar-visibility + refresh its branch did; the generic
# scaffolding (hide-all, post-dispatch drains) stays in ``on_tab_change``.
# ─────────────────────────────────────────────────────────────────────────────

# ─────────────────────────────────────────────────────────────────────────────
# Home. Its hooks go through lazy proxies for the same reason every other
# feature's do: `features/registry.py` is the only module allowed to name a
# feature package, and a descriptor hook is how core reaches one without an
# import of its own.
# ─────────────────────────────────────────────────────────────────────────────
_HOME = "review.features.home.controller"
_activate_home = _lazy_hook(_HOME, "activate_home")
_loaded_home = _lazy_hook(_HOME, "on_home_dataset_loaded")
_sel_home = _lazy_hook(_HOME, "on_home_selection_changed")


def _activate_segmentation(ctx) -> None:
    # the feature can be removed: a build profile may leave it out
    from review.features.preview.controller import (
        sync_preview_well_for_image_tabs,
    )
    from review.features.preview.preview_view import refresh_preview_picker
    from review.features.image_browser.review_image.display_view import (
        refresh_review_image_ctx, update_preview_ctx,
    )
    sync_preview_well_for_image_tabs(ctx)
    refresh_preview_picker(ctx)
    update_preview_ctx(ctx, ctx.state.preview.selected_well)
    refresh_review_image_ctx(ctx)


def _activate_image_table(ctx) -> None:
    # the feature can be removed: a build profile may leave it out
    from review.features.image_browser.image_table.builder_view import (
        builder_refresh,
    )
    from review.features.image_browser.image_table.controller import (
        image_table_refresh_empty_state, image_table_refresh_picker,
        image_table_repopulate_dropdowns,
    )
    from review.features.image_browser.image_table._outlines import (
        image_table_redraw_if_stale,
    )
    image_table_repopulate_dropdowns(ctx)
    image_table_refresh_picker(ctx)
    image_table_refresh_empty_state(ctx)
    image_table_redraw_if_stale(ctx)
    # Redraw the builder shelf (trees + channel tray) from current state so the
    # channel chips reflect the loaded dataset. builder_refresh reads
    # ctx.state.channel and no-ops before the shelf is built, so this is a safe
    # idempotent refresh on every activation — without it the channel chips only
    # appeared after the first drag onto a Rows/Cols zone.
    builder_refresh(ctx)


def _activate_statistics(ctx) -> None:
    # the feature can be removed: a build profile may leave it out
    from review.features.stats.controller import (
        refresh_stats_test_inputs, stats_sync_from_app, stats_update_tp_menu,
        stats_refresh_fov_indicator,
    )
    # No rail frame and no rail picker: the page has its own plate, which
    # paints wells into comparison groups, and the tests read the groups, never
    # the rail's selection. A second plate of the same size beside it, selecting
    # wells nothing on this page reads, left two identical instruments and
    # nothing to say which drove what (design tracker P7).
    # Auto-populate from rep-sets on first visit
    if not ctx.state.stats.groups and ctx.widgets.has("_stats_grp_inner"):
        stats_sync_from_app(ctx)
    if ctx.widgets.has("_stats_tp_cb"):
        stats_update_tp_menu(ctx)
    # Reflect the current FOV-replicate mode (may have been toggled on a plot tab).
    stats_refresh_fov_indicator(ctx)
    # The paired and two-way pickers list the plate's sample variables, which
    # are declared on a different page entirely. Arriving here is the moment
    # that list can have changed without this tab hearing about it — a variable
    # added on Home → Variables would otherwise never appear, and the test
    # could only ever decline.
    if ctx.widgets.has("_stats_test_cb"):
        refresh_stats_test_inputs(ctx)


def _activate_multivariate(ctx) -> None:
    # the feature can be removed: a build profile may leave it out
    from review.features.multivariate.controller import mv_on_activate
    mv_on_activate(ctx)


_NANOWELL = "review.features.nanowell.controller"


def _activate_nanowell(ctx) -> None:
    # Nanowells is a per-well page whose well comes from the rail plate; the
    # descriptor declares the main rail section, so the tab switch shows it.
    # the feature can be removed: a build profile may leave it out
    from review.features.nanowell.controller import nw_on_activate
    nw_on_activate(ctx)


_loaded_nanowell = _lazy_hook(_NANOWELL, "nw_on_dataset_loaded")
_sel_nanowell = _lazy_hook(_NANOWELL, "nw_on_selection_changed")
_channel_nanowell = _lazy_hook(_NANOWELL, "nw_on_channel_changed")


def _nanowell_view_state_io():
    """The Nanowells page's (snapshot, apply) view-state pair (lazy): its whole configuration, so a Saved
    Plot restores the same metric, axis, baseline and selected nanowells."""
    # the feature can be removed: a build profile may leave it out
    from review.features.nanowell.view_state_io import apply_nanowell, snapshot_nanowell
    return snapshot_nanowell, apply_nanowell


def _svc_nanowell_open_anchor():
    # the feature can be removed: a build profile may leave it out
    from review.features.nanowell.controller import open_for_anchor
    return open_for_anchor


def _svc_nanowell_segmentation_overlay():
    # Segmentation's points-and-rims overlay for a nanowell tile (nanowell/overlay_compute.py).
    # the feature can be removed: a build profile may leave it out
    from review.features.nanowell.overlay_compute import nanowell_overlay
    return nanowell_overlay


def _svc_nanowell_table_frame():
    # The Image Table's nanowell frames: a channel's montage and a metric map (nanowell/table_frame_compute.py).
    # the feature can be removed: a build profile may leave it out
    from review.features.nanowell.table_frame_compute import table_frame
    return table_frame


def _svc_nanowell_observations():
    # The plot tools' nanowell observations (review/domain/observation.py); a build without this feature has none.
    # the feature can be removed: a build profile may leave it out
    from review.features.nanowell.observation_compute import nanowell_observations
    return nanowell_observations


def _svc_nanowell_saved_subsets():
    # The page's saved subsets, as the Saved Cells page lists them.
    # the feature can be removed: a build profile may leave it out
    from review.features.nanowell._saved_subsets import saved_subset_rows
    return saved_subset_rows


def _svc_nanowell_use_saved_subset():
    # Saved Cells' *Use on Nanowells page*: make a saved subset the page's Subset and show the page.
    # the feature can be removed: a build profile may leave it out
    from review.features.nanowell._saved_subsets import use_saved_subset
    return use_saved_subset


def _svc_nanowell_plot_link(name: str):
    # The Scatter Plot's nanowell scatter reads and sets the page's Subset and Baseline, and shows a clicked
    # nanowell on the page (review/features/nanowell/_plot_links.py).
    def factory():
        # the feature can be removed: a build profile may leave it out
        from review.features.nanowell import _plot_links
        return getattr(_plot_links, name)
    return factory


def _svc_nanowell_metric_specs():
    # The same observations' metric names alone, read from the tables' header rows (review/domain/observation.py).
    # the feature can be removed: a build profile may leave it out
    from review.features.nanowell.observation_compute import nanowell_metric_specs
    return nanowell_metric_specs


def _svc_nanowell_follow_qc_params():
    # the feature can be removed: a build profile may leave it out
    from review.features.nanowell.controller import nw_on_qc_params_changed
    return nw_on_qc_params_changed


def _redraw_nanowell():
    # the feature can be removed: a build profile may leave it out
    from review.features.nanowell.controller import redraw
    return redraw


_build_tracking = _lazy_build("review.features.tracking.tab_view", "build_tracking_tab")
_state_agent = _lazy_state("review.features.agent.state", "AgentState")
_state_cell_inspector = _lazy_state("review.features.cell_inspector.state", "CellInspectorState")
_CELL_INSPECTOR = "review.features.cell_inspector.controller"
_state_tracking = _lazy_state("review.features.tracking.state", "TrackingState")
_TRACKING = "review.features.tracking.controller"
_activate_tracking = _lazy_hook(_TRACKING, "tr_on_activate")
_loaded_tracking = _lazy_hook(_TRACKING, "tr_on_dataset_loaded")
_sel_tracking = _lazy_hook(_TRACKING, "tr_on_selection_changed")
_channel_tracking = _lazy_hook(_TRACKING, "tr_on_channel_changed")


def _redraw_tracking():
    # the feature can be removed: a build profile may leave it out
    from review.features.tracking.controller import tr_redraw
    return tr_redraw


def _tracking_view_state_io():
    """The Tracking page's (snapshot, apply) view-state pair (lazy): its whole configuration, so a Saved Plot
    restores the same view, measurement, filters and focused track."""
    # the feature can be removed: a build profile may leave it out
    from review.features.tracking.view_state_io import apply_tracking, snapshot_tracking
    return snapshot_tracking, apply_tracking


def _svc_tracking(name: str):
    """A service of the Tracking page, resolved from its controller when first asked for."""
    def factory():
        # the feature can be removed: a build profile may leave it out
        from review.features.tracking import controller
        return getattr(controller, name)
    return factory


def _activate_spatial(ctx) -> None:
    # the feature can be removed: a build profile may leave it out
    from review.features.spatial.controller import sp_on_activate
    sp_on_activate(ctx)


def _activate_batch_export(ctx) -> None:
    state = ctx.runtime.batch_export.inline_state
    if state:
        # the feature can be removed: a build profile may leave it out
        from review.features.batch_export.tab_view import _show_batch_mode
        _show_batch_mode(ctx, state.get("mode", "line"))


def _activate_review_csv(ctx) -> None:
    # ``refresh_review_csv`` lives in ``image_browser.review_image``. Review CSV is
    # its own feature but borrows that hydration logic, so guard the cross-feature
    # call: when Image Browser has been removed the table just isn't hydrated
    # (removal contract — mirrors load_controller's guarded review_image import).
    try:
        # the feature can be removed: a build profile may leave it out
        from review.features.image_browser.review_image.controller import (
            refresh_review_csv,
        )
        refresh_review_csv(ctx)
    except Exception:
        # the feature can be removed: a build profile may leave it out
        from core.safe import swallowed
        swallowed("Review CSV: Image Browser removed; table not hydrated")


def _activate_smfish(ctx) -> None:
    # the feature can be removed: a build profile may leave it out
    from review.core.selection_controller import set_selected_wells
    from review.features.smfish.tab_view import smfish_sync_from_app
    sel = ctx.state.selection
    if len(sel.selected_wells) > 1:
        keep = (
            sel.last_sel
            if sel.last_sel in sel.selected_wells
            else next(iter(sel.selected_wells))
        )
        # Route through the central mutator so _prev_sel is snapshotted
        # properly -- bypassing it leaves the next selection diff
        # mis-attributing cross-tab additions / removals.
        set_selected_wells(ctx, {keep}, commit=False)
        # The tab switch repainted the plate before this hook narrowed the
        # selection to one well; repaint it for the narrowed one.
        ctx.coordinator.refresh_sidebar_map()
    smfish_sync_from_app(ctx)


def _activate_cell_browser(ctx) -> None:
    # The descriptor declares the main frame and Cell Browser's filter frame:
    # its gallery is scoped to the selected wells, so it needs the same well
    # picker every other tab has, with its filters compact beneath it.
    for _refresh in (ctx.runtime.cell_browser.refreshers or ()):
        _refresh(ctx)


def _activate_playground(ctx) -> None:
    # the feature can be removed: a build profile may leave it out
    from core.safe import swallowed
    from review.features.image_browser.playground.controller import (
        playground_activate,
    )
    # Playground is a single-well tab: it picks its channel/timepoint/FOV via
    # in-tab dropdowns, but its well comes from the ever-present sidebar plate.
    # The descriptor declares that plate's frame; this reconciles it with the
    # frame's single well and renders.
    try:
        playground_activate(ctx)
    except Exception:
        swallowed()


def _activate_saved_plots(ctx) -> None:
    # the feature can be removed: a build profile may leave it out
    from core.safe import swallowed
    # Gallery of previously saved plots — no plate selection needed; just
    # repaint from the (per-dataset) store on each visit.
    try:
        # the feature can be removed: a build profile may leave it out
        from review.features.saved_plots.controller import (
            refresh_saved_plots_gallery,
        )
        refresh_saved_plots_gallery(ctx)  # controller now takes ctx
    except Exception:
        swallowed()


def _activate_bar_plots(ctx) -> None:
    # the feature can be removed: a build profile may leave it out
    from review.features.barplot.controller import redraw_bars, update_bar_tp_menu
    update_bar_tp_menu(ctx)
    redraw_bars(ctx)


def _activate_scatter(ctx) -> None:
    # the feature can be removed: a build profile may leave it out
    from review.features.scatter.controller import update_scatter_menus
    from review.features.scatter.tab_view import scatter_redraw_active
    update_scatter_menus(ctx)
    scatter_redraw_active(ctx)


def _activate_heatmap(ctx) -> None:
    # the feature can be removed: a build profile may leave it out
    from review.core.plot_orchestrator import redraw_app
    # The timepoint menu is a plate scan (remembered per well); filled when the
    # tab is shown rather than on every channel change while it is hidden.
    _refresh_heatmap_timepoints(ctx, redraw=False)     # drawn below
    # The configurator's own refresh no-ops until it is built. An empty grid
    # leaves the page nothing to draw, so the editor is put in front of it —
    # but only when the Heat Map is the focused page. In Split View the tab
    # switch also runs this hook for the pane that is *not* focused, and the
    # inspector serves the focused page: pushing the Layout page from here
    # focused the Heat Map's pane again (``inspector_service.serve_widget``),
    # re-entering the tab switch, so clicking into the other pane bounced the
    # focus straight back and left both panes' well pickers on the rail.
    try:
        # the feature can be removed: a build profile may leave it out
        from review.core.tab_controller import current_centre_tab
        from review.features.heatmap.layout_view import (
            open_layout_panel_if_empty, refresh_heatmap_layout_panel,
        )
        refresh_heatmap_layout_panel(ctx)
        if current_centre_tab(ctx) == "Heat Map":
            open_layout_panel_if_empty(ctx)
    except Exception:
        _logger.exception("Heatmap layout editor refresh failed")
    redraw_app(ctx)


def _activate_distribution(ctx) -> None:
    """Fill the timepoint menu, then draw — the menu is not filled while the tab is hidden.

    The menu offers the timepoints that hold an included cell, which is a scan
    of the plate (remembered per well). ``_channel_distribution`` used to run it
    on every channel change and dataset load whether or not the tab was open;
    it is run here instead, when the tab is shown, and the scan's memo makes a
    second visit free.
    """
    _refresh_distribution_timepoints(ctx)
    _activate_default_plot(ctx)


def _activate_default_plot(ctx) -> None:
    # Line Graphs / Distribution — the generic redraw (the descriptor declares
    # the main rail section, which the tab switch shows).
    # the feature can be removed: a build profile may leave it out
    from review.core.plot_orchestrator import redraw_app
    redraw_app(ctx)


# ─────────────────────────────────────────────────────────────────────────────
# redraw hooks — a plot feature's figure-redraw callable, resolved by name from
# the registry so plot orchestration (redraw_app / tab activation) never imports
# the feature renderer (terminal-goal cond. 3). Lazy: ``() -> ((ctx) -> None)``.
# ─────────────────────────────────────────────────────────────────────────────

# ── Image Browser sub-tab builders ──────────────────────────────────────────
# Each builds its sub-tab body and, where it has one, the rail frame its
# descriptor declares. ``image_browser/controller.build_image_browser_subtab``
# calls the leaf's ``build`` as Home's container does, rather than branching on
# sub-tab names. Imports stay inside each builder so a profile that strips a
# sub-tab's module never imports it.

def _build_segmentation_subtab(ctx, frame) -> None:
    # The review-image build is a god-method reached through core's one bridge.
    # the feature can be removed: a build profile may leave it out
    from review.core.tab_controller import image_browser_subtab_app_bridge
    image_browser_subtab_app_bridge(ctx, segmentation_frame=frame)


def _build_image_table_subtab(ctx, frame) -> None:
    # the feature can be removed: a build profile may leave it out
    from review.features.image_browser.image_table.picker_view import build_image_table_picker
    from review.features.image_browser.image_table.tab_view import build_image_table_tab
    build_image_table_tab(ctx, frame)
    build_image_table_picker(ctx, ctx.widgets.get("_sidebar_image_table_frame"))


def _build_cell_browser_subtab(ctx, frame) -> None:
    # the feature can be removed: a build profile may leave it out
    from review.features.image_browser.cell_browser.tab_view import (
        build_cell_browser_sidebar, build_cell_browser_tab,
    )
    build_cell_browser_tab(ctx, frame)
    build_cell_browser_sidebar(ctx, ctx.widgets.get("_sidebar_cell_browser_frame"))


def _build_playground_subtab(ctx, frame) -> None:
    # No layout pre-set here: the builder lays the frame out through
    # ``widgets.page_body.build_page_body``, which owns the page's top edge (an
    # inset applied here is what used to push this sub-tab's content 12px below
    # every other page's).
    # the feature can be removed: a build profile may leave it out
    from review.features.image_browser.playground.tab_view import build_playground_tab
    build_playground_tab(ctx, frame)


def _svc_heatmap_refresh_layout_panel():
    # the feature can be removed: a build profile may leave it out
    from review.features.heatmap.layout_view import (
        refresh_heatmap_layout_panel,
    )
    return refresh_heatmap_layout_panel


def _svc_heatmap_well_dropped():
    # the feature can be removed: a build profile may leave it out
    from review.features.heatmap.layout_view import _on_drop_event
    return _on_drop_event




def _svc_saved_plots_gallery():
    # the feature can be removed: a build profile may leave it out
    from review.features.saved_plots._render import gallery
    return gallery


def _svc_saved_plots_report_pdf():
    # the feature can be removed: a build profile may leave it out
    from review.features.saved_plots._report import build_saved_plots_report
    return build_saved_plots_report


def _svc_saved_plots_report_cover():
    # the feature can be removed: a build profile may leave it out
    from review.features.saved_plots._cover import cover_for
    return cover_for


def _svc_saved_plots_save_figure():
    # the feature can be removed: a build profile may leave it out
    from review.features.saved_plots.controller import save_figure_to_gallery

    def save(ctx, *, tab: str, title: str, png: bytes, svg: bytes = b"", params: dict | None = None):
        """File an already-drawn figure with the parameters naming what it shows (service ``saved_plots.save_figure``); returns a
        ``widgets.outcome.Outcome``."""
        return save_figure_to_gallery(ctx, tab=tab, title=title, png_bytes=png, svg_bytes=svg, params=params or {},
                                      panel_only=False)
    return save


def _svc_saved_plots_render():
    # the feature can be removed: a build profile may leave it out
    from review.features.saved_plots._render import render_saved_plot
    return render_saved_plot


def _svc_image_browser_show_field():
    # the feature can be removed: a build profile may leave it out
    from review.features.image_browser.review_image._navigate import show_field
    return show_field


def _svc_image_browser_show_cell():
    # the feature can be removed: a build profile may leave it out
    from review.features.image_browser.review_image._navigate import show_cell
    return show_cell


def _svc_side_views(attr: str):
    """A lazy factory for one of the side views' stack functions (``_side_views_page``), which the 3-D view reads through."""
    def make():
        return _import_attr("review.features.image_browser.review_image._side_views_page", attr)
    return make


def _loaded_view_3d(ctx) -> None:
    # Only while its window is open: the controller (and its Qt window module) is imported on a load only then.
    state = getattr(ctx.state, "view_3d", None)
    if state is None or state.window is None:
        return
    _import_attr("review.features.view_3d.controller", "on_dataset_loaded")(ctx)


def _svc_view_3d(attr: str):
    def make():
        return _import_attr("review.features.view_3d.controller", attr)
    return make


def _svc_cell_browser_browse():
    # the feature can be removed: a build profile may leave it out
    from review.features.image_browser.cell_browser._browse import browse
    return browse


def _svc_cell_browser_refresh_count():
    # the feature can be removed: a build profile may leave it out
    from review.features.image_browser.cell_browser.controller import _update_count
    return _update_count


def _svc_cell_browser_redraw_outlines():
    # the feature can be removed: a build profile may leave it out
    from review.features.image_browser.cell_browser.controller import redraw_outlines
    return redraw_outlines


def _svc_image_table_refresh_outlines():
    # the feature can be removed: a build profile may leave it out
    from review.features.image_browser.image_table._outlines import (
        image_table_refresh_outlines,
    )
    return image_table_refresh_outlines


def _svc_cell_gating_show():
    def show(ctx) -> bool:
        # the feature can be removed: a build profile may leave it out
        from review.features.home.controller import show_home_subtab
        notebook = getattr(ctx.window, "_notebook", None)
        if notebook is None:
            return False
        notebook.setCurrentByName("Home")
        show_home_subtab(ctx, "Cell Gating")
        return True
    return show


def _activate_saved_cells(ctx) -> None:
    # the feature can be removed: a build profile may leave it out
    from review.features.saved_cells.controller import refresh
    refresh(ctx)


_build_saved_cells = _lazy_build("review.features.saved_cells.tab_view", "build_saved_cells_tab")


def _svc_preview_build_picker():
    # the feature can be removed: a build profile may leave it out
    from review.features.preview.preview_view import build_preview_picker
    return build_preview_picker


def _svc_cell_gating_load_cell_areas():
    # the feature can be removed: a build profile may leave it out
    from review.features.home.cell_gating.controller import (
        cell_gating_load_cell_areas,
    )
    return cell_gating_load_cell_areas


def _svc_cell_gating_load_threshold_count_on():
    # the feature can be removed: a build profile may leave it out
    from review.features.home.cell_gating.controller import (
        cell_gating_load_threshold_count_on,
    )
    return cell_gating_load_threshold_count_on


def _svc_cell_gating_load_threshold_spots3d_on():
    # the feature can be removed: a build profile may leave it out
    from review.features.home.cell_gating.controller import (
        cell_gating_load_threshold_spots3d_on,
    )
    return cell_gating_load_threshold_spots3d_on


def _svc_cell_gating_load_threshold_frac_on():
    # the feature can be removed: a build profile may leave it out
    from review.features.home.cell_gating.controller import (
        cell_gating_load_threshold_frac_on,
    )
    return cell_gating_load_threshold_frac_on


def _svc_cell_gating_build_subtab():
    # the feature can be removed: a build profile may leave it out
    from review.features.home.cell_gating.tab_view import build_cell_gating_subtab
    return build_cell_gating_subtab


def _svc_cell_gating_refresh_included_count():
    # the feature can be removed: a build profile may leave it out
    from review.features.home.cell_gating.controller import (
        cell_gating_refresh_included_count,
    )
    return cell_gating_refresh_included_count


def _svc_cell_gating_apply_persisted_state():
    # the feature can be removed: a build profile may leave it out
    from review.features.home.cell_gating.controller import (
        cell_gating_apply_persisted_state,
    )
    return cell_gating_apply_persisted_state


def _svc_cell_gating_start_worker():
    # the feature can be removed: a build profile may leave it out
    from review.features.home.cell_gating.controller import (
        cell_gating_start_gating_worker,
    )
    return cell_gating_start_gating_worker


def _svc_review_image_refresh():
    # the feature can be removed: a build profile may leave it out
    from review.features.image_browser.review_image.display_view import (
        refresh_review_image_ctx,
    )
    return refresh_review_image_ctx


def _svc_review_image_update_preview():
    # the feature can be removed: a build profile may leave it out
    from review.features.image_browser.review_image.display_view import (
        update_preview_ctx,
    )
    return update_preview_ctx


def _svc_cell_gating_threshold_count_on_changed():
    # the feature can be removed: a build profile may leave it out
    from review.features.home.cell_gating.controller import (
        cell_gating_on_threshold_count_on_change,
    )
    return cell_gating_on_threshold_count_on_change


def _svc_cell_gating_threshold_spots3d_on_changed():
    # the feature can be removed: a build profile may leave it out
    from review.features.home.cell_gating.controller import (
        cell_gating_on_threshold_spots3d_on_change,
    )
    return cell_gating_on_threshold_spots3d_on_change


def _svc_cell_gating_threshold_frac_on_changed():
    # the feature can be removed: a build profile may leave it out
    from review.features.home.cell_gating.controller import (
        cell_gating_on_threshold_frac_on_change,
    )
    return cell_gating_on_threshold_frac_on_change


def _svc_home_sync_sidebar():
    # the feature can be removed: a build profile may leave it out
    from review.features.home.controller import sync_home_sidebar
    return sync_home_sidebar


def _svc_home_refresh():
    # the feature can be removed: a build profile may leave it out
    from review.features.home.controller import refresh_home
    return refresh_home


def _svc_home_pay_cell_gating():
    # the feature can be removed: a build profile may leave it out
    from review.features.home.controller import pay_cell_gating_if_shown
    return pay_cell_gating_if_shown


def _svc_variables_refresh():
    # the feature can be removed: a build profile may leave it out
    from review.features.home.variables.controller import refresh_variables
    return refresh_variables


def _svc_labels_grid_refresh():
    # the feature can be removed: a build profile may leave it out
    from review.features.home.labels.tab_view import label_grid_refresh
    return label_grid_refresh


def _svc_groups_panel_refresh():
    # the feature can be removed: a build profile may leave it out
    from review.features.home.groups.selections_view import rep_panel_refresh
    return rep_panel_refresh


def _svc_groups_map_refresh():
    # the feature can be removed: a build profile may leave it out
    from review.features.home.groups.controller import rep_refresh_map
    return rep_refresh_map


def _redraw_bar_plots():
    # the feature can be removed: a build profile may leave it out
    from review.features.barplot.controller import redraw_bars
    return redraw_bars


def _redraw_line_graphs():
    """The Line Graphs hook, callable both ways the app calls it.

    ``FeatureRegistry.redraw`` calls every hook as ``hook(ctx)`` (a saved
    plot's restore, a view-state restore). The line plot's figure inputs come
    from the app's fan-out, so a bare call goes through ``redraw_app``, which
    resolves this same hook and calls it back with those inputs as keywords.
    """
    def _line_graphs(ctx, **inputs):
        if not inputs:
            # the feature can be removed: a build profile may leave it out
            from review.core.plot_orchestrator import redraw_app
            redraw_app(ctx)
            return
        # the feature can be removed: a build profile may leave it out
        from review.features.lineplot.controller import redraw_line_plots
        redraw_line_plots(ctx, **inputs)
    return _line_graphs


def _redraw_distribution():
    # the feature can be removed: a build profile may leave it out
    from review.features.distribution.controller import redraw_distribution
    return redraw_distribution


def _redraw_heatmap():
    # the feature can be removed: a build profile may leave it out
    from review.features.heatmap.controller import redraw_heatmap
    return redraw_heatmap


def _redraw_spatial():
    # the feature can be removed: a build profile may leave it out
    from review.features.spatial.renderer import render_spatial
    return render_spatial


def _redraw_multivariate():
    """Multivariate renders from its own cached result, exactly as Spatial
    does, so it is not reached by ``redraw_app``'s fan-out. Without a hook here
    the Properties sidebar's Reset-to-defaults had a Spatial branch and no
    Multivariate one, and repainted the wrong figure."""
    # the feature can be removed: a build profile may leave it out
    from review.features.multivariate.renderer import render_multivariate
    return render_multivariate


def _heatmap_view_state_io():
    """Heat Map's (snapshot, apply) view-state pair (lazy). ``view_state`` fans
    this out via the registry so it never names Heat Map — a profiled-out Heat Map
    isn't in the registry, so its ``view_state_io.py`` is never imported."""
    # the feature can be removed: a build profile may leave it out
    from review.features.heatmap.view_state_io import (
        apply_heatmap, snapshot_heatmap,
    )
    return snapshot_heatmap, apply_heatmap


def _redraw_scatter():
    # the feature can be removed: a build profile may leave it out
    from review.features.scatter.tab_view import scatter_redraw_active
    return scatter_redraw_active


def _redraw_response():
    """Response Curves' figure redraw — a factory, like every other leaf's.

    The descriptor field is a *lazy factory* (``() -> ((ctx) -> None)``), and
    what sat here was a ``_lazy_hook`` — a ``hook(ctx)``, one shape short.
    ``FeatureRegistry.redraw`` calls ``d.redraw()(ctx)``, so every dispatch
    through the registry raised ``TypeError: hook() missing 1 required
    positional argument`` before it reached the figure, and the guard that was
    meant to cover this asserted only that the field was not ``None`` — a
    property the wrong callable satisfies just as well. The dispatch hooks
    below still call ``_response_redraw(ctx)``, which is the hook shape *they*
    want; the two are separate names now precisely because they are separate
    shapes.
    """
    # the feature can be removed: a build profile may leave it out
    from review.features.response.controller import redraw_response
    return redraw_response


# ─────────────────────────────────────────────────────────────────────────────
# on_dataset_loaded hooks — a feature's post-load refresh, fanned out by
# ``load_controller`` from the registry so core never names the feature (nor
# imports its module when the feature is profiled out).
# ─────────────────────────────────────────────────────────────────────────────

def _loaded_image_table(ctx) -> None:
    # Only when the Image Table tab has actually been built (its picker widget
    # exists); on a lazy/unopened tab this is a no-op, matching the old guard.
    if not ctx.widgets.has("_image_table_refresh_picker") and not hasattr(
        ctx.window, "_image_table_refresh_picker"
    ):
        return
    # the feature can be removed: a build profile may leave it out
    from review.features.image_browser.image_table.build_layout import (
        image_table_reset_on_dataset_load,
    )
    from review.features.image_browser.image_table.controller import (
        image_table_refresh_empty_state, image_table_repopulate_dropdowns,
    )
    image_table_refresh_empty_state(ctx)
    # Refresh the dropdown options for the new dataset, then reset the grid to
    # fresh-tab defaults so a (re)load never inherits the previous dataset's grid.
    # This is also what makes the "Reset all saved state" trash-can reset the
    # Image Table: it deletes persistence.json then reloads, landing here with
    # nothing to restore. When there IS a saved grid, view_state.restore() (run
    # earlier in this same load, from load_controller.load_directory) may have
    # already force-built this tab and correctly re-applied it — in which case
    # ctx.runtime.image_table.restored_this_load is True and the reset below
    # must be skipped, or it would wipe out what was just restored.
    image_table_repopulate_dropdowns(ctx)
    if not ctx.runtime.image_table.restored_this_load:
        image_table_reset_on_dataset_load(ctx)


def _loaded_smfish(ctx) -> None:
    # Hydrate saved smFISH thresholds, then resync the tab's well→zip map /
    # channel list / extractor against the freshly loaded dataset.
    try:
        # the feature can be removed: a build profile may leave it out
        from review.persistence import smfish as _smfish_persist
        _smfish_persist.load_from_pipeline_info(ctx)
    except Exception:
        _logger.exception("Eager smFISH threshold load from pipeline_info failed")
    # the feature can be removed: a build profile may leave it out
    from review.features.smfish.tab_view import smfish_sync_from_app
    smfish_sync_from_app(ctx)


def _loaded_image_browser(ctx) -> None:
    # Drop the previous dataset's decoded-image caches so the Review Image /
    # Preview panels never show its pixels before the next redecode. The caches
    # live on the typed state slices (not the widgets), so this is valid even
    # when the tab was never built; feature_slice is None under a thin build.
    ri = ctx.state.feature_slice("review_image")
    if ri is not None:
        ri.clear_caches()
        # The armed drag-delete scope names wells from the *previous* plate, so
        # it is disarmed here rather than carried across the swap — and its
        # button relabelled, or the control row would still advertise a scope
        # that no longer exists.
        ri.reset_delete_scope()
        # the feature can be removed: a build profile may leave it out
        from review.features.preview.delete_scope_view import (
            refresh_delete_scope_button,
        )
        refresh_delete_scope_button(ctx)
    # The crop's scope is the other half of the same control. It is *not*
    # disarmed here — it is persisted with the crop region and hydrated from the
    # new dataset's persistence.json earlier in the load — but the button still
    # has to be relabelled, or it goes on advertising the previous plate's scope.
    # the feature can be removed: a build profile may leave it out
    from review.features.crop.controller import refresh_crop_scope_button
    refresh_crop_scope_button(ctx)
    pv = ctx.state.feature_slice("preview")
    if pv is not None:
        pv.clear_caches()


_loaded_cell_browser = _lazy_hook("review.features.image_browser.cell_browser.criteria_view", "reset_for_dataset")


def _loaded_playground(ctx) -> None:
    # Playground's per-frame + reference-field caches are keyed by well/channel,
    # not by data dir, so they must be dropped on a dataset swap.
    pg = ctx.state.feature_slice("playground")
    if pg is not None:
        pg.clear_caches()
        # the feature can be removed: a build profile may leave it out
        from review.features.image_browser.playground import controller

        controller.settle_default_radius(ctx)      # a new dataset may record another pixel size
        controller.refresh_controls(ctx)


# ─────────────────────────────────────────────────────────────────────────────
# on_selection_changed hooks — relocated from
# ``selection_controller._refresh_tab_view`` (the branches that ``return redrew``
# without a generic ``_redraw``). Tabs with no hook fall through to the generic
# ``app._redraw()`` in the controller.
# ─────────────────────────────────────────────────────────────────────────────

def _sel_bar_plots(ctx) -> None:
    app = ctx.window  # transitional bridge (A3)
    # the feature can be removed: a build profile may leave it out
    from review.features.barplot.controller import redraw_bars
    app._update_bar_tp_menu()
    redraw_bars(ctx)


def _sel_scatter(ctx) -> None:
    # the feature can be removed: a build profile may leave it out
    from review.features.scatter.controller import update_scatter_menus
    from review.features.scatter.tab_view import scatter_redraw_active
    update_scatter_menus(ctx)
    scatter_redraw_active(ctx)


def _sel_review_csv(ctx) -> None:
    app = ctx.window  # transitional bridge (A3)
    app._refresh_review_csv()


def _sel_multivariate(ctx) -> None:
    app = ctx.window  # transitional bridge (A3)
    # the feature can be removed: a build profile may leave it out
    from review.features.multivariate.controller import mv_recompute
    if hasattr(app, "_mv_canvas"):
        mv_recompute(ctx)


def _sel_spatial(ctx) -> None:
    app = ctx.window  # transitional bridge (A3)
    # the feature can be removed: a build profile may leave it out
    from review.features.spatial.controller import sp_on_selection_changed
    if hasattr(app, "_sp_canvas"):
        sp_on_selection_changed(ctx)


def _sel_smfish(ctx) -> None:
    # the feature can be removed: a build profile may leave it out
    from review.features.smfish.tab_view import smfish_sync_from_app
    smfish_sync_from_app(ctx)


def _sel_playground(ctx) -> None:
    # the feature can be removed: a build profile may leave it out
    from review.features.image_browser.playground.controller import (
        playground_sync_selected_well,
    )
    playground_sync_selected_well(ctx)


def _sel_cell_browser(ctx) -> None:
    # Keep the gallery in sync with the live well selection when both panes are
    # live in Split View — the user expects the Scatter and Cell Browser to track
    # each other. Outside split the gallery stays Generate-gated (deferred) so a
    # selection change doesn't trigger a heavy re-composite unprompted.
    if not ctx.runtime.split.active:
        return
    # the feature can be removed: a build profile may leave it out
    from review.features.image_browser.cell_browser.criteria_view import (
        apply_for_selection,
    )
    apply_for_selection(ctx)


# ─────────────────────────────────────────────────────────────────────────────
# on_channel_changed hooks — relocated from
# ``channel_state_controller.recalculate_threshold``'s per-feature refresh block.
# Each is ``hasattr``-guarded exactly as before, so it no-ops until the feature's
# widgets exist.
# ─────────────────────────────────────────────────────────────────────────────

def _channel_bar(ctx) -> None:
    # the feature can be removed: a build profile may leave it out
    from review.features.barplot.controller import update_bar_tp_menu
    if ctx.widgets.has("_bar_tp_cb"):
        update_bar_tp_menu(ctx)


def _channel_stats(ctx) -> None:
    if ctx.widgets.has("_stats_tp_cb"):
        # the feature can be removed: a build profile may leave it out
        from review.features.stats.controller import stats_update_tp_menu
        stats_update_tp_menu(ctx)


def _channel_distribution(ctx) -> None:
    """Refresh the timepoint menu only while the tab is on screen; it is refreshed on show."""
    # the feature can be removed: a build profile may leave it out
    from review.core.fold_change_scopes import known_visible_scopes
    visible = known_visible_scopes(ctx)
    if visible is not None and "distribution" not in visible:
        return
    _refresh_distribution_timepoints(ctx)


def _refresh_distribution_timepoints(ctx) -> None:
    if ctx.widgets.has("_distribution_tp_cb"):
        try:
            # the feature can be removed: a build profile may leave it out
            from review.features.distribution.tab_view import (
                refresh_distribution_timepoints,
            )
            refresh_distribution_timepoints(ctx)
        except Exception:
            _logger.exception("Distribution timepoint refresh failed")


def _channel_heatmap(ctx) -> None:
    """Refresh the timepoint menu only while the tab is on screen; it is refreshed on show."""
    # the feature can be removed: a build profile may leave it out
    from review.core.fold_change_scopes import known_visible_scopes
    visible = known_visible_scopes(ctx)
    if visible is not None and "heatmap" not in visible:
        return
    _refresh_heatmap_timepoints(ctx)


def _refresh_heatmap_timepoints(ctx, *, redraw: bool = True) -> None:
    if ctx.widgets.has("_heatmap_tp_cb"):
        try:
            # the feature can be removed: a build profile may leave it out
            from review.features.heatmap.tab_view import (
                refresh_heatmap_timepoints,
            )
            refresh_heatmap_timepoints(ctx, redraw=redraw)
        except Exception:
            _logger.exception("Heatmap timepoint refresh failed")


def _channel_multivariate(ctx) -> None:
    # the feature can be removed: a build profile may leave it out
    from review.features.multivariate.controller import mv_on_channel_changed
    if ctx.widgets.has("_mv_canvas"):
        mv_on_channel_changed(ctx)


def _channel_spatial(ctx) -> None:
    # the feature can be removed: a build profile may leave it out
    from review.features.spatial.controller import sp_on_channel_changed
    if ctx.widgets.has("_sp_canvas"):
        sp_on_channel_changed(ctx)


def _channel_scatter(ctx) -> None:
    if ctx.widgets.has("_scatter_canvas"):
        try:
            # the feature can be removed: a build profile may leave it out
            from review.features.scatter.controller import (
                redraw_scatter_agg_orchestrate,
                redraw_scatter_orchestrate,
                update_scatter_menus,
            )
            update_scatter_menus(ctx)
            # the feature can be removed: a build profile may leave it out
            from review.core.fold_change_scopes import plots_held
            if plots_held(ctx):
                # A load holds every plot (``core/plot_hold.py``) and draws the
                # visible tab once at its end; the menus above are still current.
                return
            redraw_scatter_orchestrate(ctx)
            redraw_scatter_agg_orchestrate(ctx)
        except Exception:
            _logger.exception("Scatter menu refresh failed")


# ─────────────────────────────────────────────────────────────────────────────
# Fold-change scope contributions (relocated from core/scope_registry.py).
# ─────────────────────────────────────────────────────────────────────────────

def _fold_change_scope_bar():
    # the feature can be removed: a build profile may leave it out
    from review.core.fold_change_scopes import FoldChangeScope
    from review.features.barplot.controller import redraw_bars
    return FoldChangeScope(
        name="bar",
        ctrl_combo_attr="_fc_ctrl_combo_bar",
        baseline_combo_attr="_fc_baseline_combo_bar",
        redraw=lambda a: redraw_bars(a._ctx),
        tab_names=("Bar Plots",),
    )


def _activate_response(ctx) -> None:
    """Repaint, as the other plotting leaves do (the descriptor declares the
    main rail section, which the tab switch shows).

    Without this the figure was whatever it was when the tab body was first
    built. A leaf that is built while the plate is empty and shown again after
    a dataset is loaded drew nothing, with no control on the page out of place
    to suggest why — and the generic ``redraw_app`` fan-out reaches only
    Distribution and Heat Map, so nothing else was going to repaint it.
    """
    _response_redraw(ctx)


def _channel_response(ctx) -> None:
    """Repaint when the Channel or Property changes.

    The tab had `on_activate` and `on_selection_changed` and not this one, so a
    Property switched while Response was on screen left the previous property's
    curves drawn — until the user left the tab and came back, which is what
    `on_activate` was doing for them. A figure that is one control-change stale
    is a plot of the wrong data that looks exactly like a plot of the right
    data, which is the same reason the other two hooks exist.
    """
    _response_redraw(ctx)


def _sel_response(ctx) -> None:
    """Repaint on a selection change.

    A tab with no hook here falls through to the shared ``app._redraw()``,
    which does not reach this figure — so selecting different wells left the
    curves drawn from the previous selection, which is a plot of the wrong
    data that looks exactly like a plot of the right data.
    """
    _response_redraw(ctx)


def _fold_change_scope_response():
    # the feature can be removed: a build profile may leave it out
    from review.core.fold_change_scopes import FoldChangeScope
    from review.features.response.controller import redraw_response
    return FoldChangeScope(
        name="response",
        ctrl_combo_attr="_fc_ctrl_combo_response",
        baseline_combo_attr="_fc_baseline_combo_response",
        redraw=lambda a: redraw_response(a._ctx),
        tab_names=("Response Curves",),
    )


def _saved_plots_card_decorator():
    """The Saved Plots plot-card decorator (lazy). Plot tabs apply this via
    ``ui_helpers.apply_plot_card_decorators`` so they never import saved_plots —
    a profiled-out Saved Plots simply isn't in the registry, so nothing runs."""
    # the feature can be removed: a build profile may leave it out
    from review.features.saved_plots.controller import wire_save_to_gallery
    return wire_save_to_gallery


def _response_view_state_io():
    """Response Curves' (snapshot, apply) view-state pair (lazy).

    The fit is the point of the page and is not recoverable from the plate, so
    a saved plot without this block restored with no curve and no EC50 while
    looking like a complete restore.
    """
    # the feature can be removed: a build profile may leave it out
    from review.features.response.view_state_io import (
        apply_response, snapshot_response,
    )
    return snapshot_response, apply_response


def _barplot_view_state_io():
    """Bar Plots' (snapshot, apply) view-state pair (lazy): taken from the page's state and written back into it,
    never read off its controls."""
    # the feature can be removed: a build profile may leave it out
    from review.features.barplot.view_state_io import apply_bar, snapshot_bar
    return snapshot_bar, apply_bar


def _scatter_view_state_io():
    """Scatter Plot's (snapshot, apply) view-state pair (lazy): taken from the page's state and written back into it,
    never read off its controls."""
    # the feature can be removed: a build profile may leave it out
    from review.features.scatter.view_state_io import apply_scatter, snapshot_scatter
    return snapshot_scatter, apply_scatter


def _distribution_view_state_io():
    """Distribution's (snapshot, apply) view-state pair (lazy): taken from the page's state and written back into it,
    never read off its controls."""
    # the feature can be removed: a build profile may leave it out
    from review.features.distribution.view_state_io import apply_distribution, snapshot_distribution
    return snapshot_distribution, apply_distribution


def _image_table_view_state_io():
    """Image Table's (snapshot, apply) view-state pair (lazy). ``view_state``
    fans this out via the registry so it never names Image Table — a profiled-out
    Image Table isn't in the registry, so its ``view_state_io.py`` is never
    imported and the tab's serialization simply doesn't run."""
    # the feature can be removed: a build profile may leave it out
    from review.features.image_browser.image_table.view_state_io import (
        apply_image_table, snapshot_image_table,
    )
    return snapshot_image_table, apply_image_table


# ─────────────────────────────────────────────────────────────────────────────
# The descriptor list — the single source of truth. Comment a line to remove
# a feature.
# ─────────────────────────────────────────────────────────────────────────────

def _features() -> list[FeatureDescriptor]:
    return [
        # ── Analysis ──────────────────────────────────────────────────────
        # "Plotting" is a bespoke composite container (built by
        # centre_view._build_plotting); build=None → the page-stack resolves
        # Home is first, and that is the whole of what makes it the landing
        # page: `centre_view.build_centre` adds pages in registry order and
        # calls `setCurrentIndex(0)`. No special case anywhere.
        FeatureDescriptor(
            name="Home", group="Home", on_phone=True, icon="home", build=_build_home,
            sheet="review.features.home.labels._labels_qss",
            states=(StateSpec("home", _state_home),),
            # ``home.sync_sidebar``: the Sample Map tab's layer switch
            # repaints Home's chrome through this — **Import** writes
            # selections and well labels, so it means nothing on the Variables
            # layer, and the tab cannot import Home's controller because that
            # controller imports the tab's.
            #
            # ``home.refresh``: core's way to repaint this page from outside a
            # tab change. Returning from the Datasets pane brings back a
            # completeness record that Home reports and nothing else reads
            # (``core/tab_controller._resync_record_on_return``).
            services={"home.sync_sidebar": _svc_home_sync_sidebar,
                      "home.refresh": _svc_home_refresh,
                      "home.pay_cell_gating_if_shown": _svc_home_pay_cell_gating},
            on_activate=_activate_home,
            on_dataset_loaded=_loaded_home,
            on_selection_changed=_sel_home,
        ),
        # its builder from its local fallback map. Its plot sub-tabs are the
        # sub-leaf descriptors below.
        FeatureDescriptor(name="Plotting", group="Analysis", on_phone=True, icon="line-chart"),
        FeatureDescriptor(
            name="Statistics", group="Analysis", on_phone=True, icon="sigma", build=_build_stats,
            # No ``rail_sections``: its own plate assigns the comparison
            # groups, so the rail shows no picker here (``_activate_statistics``).
            states=(StateSpec("stats", _state_stats),),
            on_activate=_activate_statistics,
            on_channel_changed=_channel_stats,
        ),
        FeatureDescriptor(
            name="Multivariate", group="Analysis", on_phone=True, icon="scatter-chart",
            style_facets=_lazy_state("review.features.multivariate._style_facets", "style_facets"),
            rail_sections=_MAIN, build=_build_multivariate,
            lazy_only=True,
            states=(StateSpec("multivariate", _state_multivariate),),
            on_activate=_activate_multivariate,
            on_selection_changed=_sel_multivariate,
            on_channel_changed=_channel_multivariate,
            redraw=_redraw_multivariate,
        ),
        FeatureDescriptor(
            name="Spatial", group="Analysis", on_phone=True, icon="waypoints",
            style_facets=_lazy_state("review.features.spatial._style_facets", "style_facets"),
            rail_sections=_MAIN, build=_build_spatial,
            lazy_only=True,
            states=(StateSpec("spatial", _state_spatial),),
            on_activate=_activate_spatial,
            on_selection_changed=_sel_spatial,
            on_channel_changed=_channel_spatial,
            redraw=_redraw_spatial,
        ),
        # ── Assays: pages that mean something only on a dataset with that
        # kind of input (nanowell-array plates; smFISH channels) ───────────
        FeatureDescriptor(
            name="Nanowells", group="Assays", on_phone=True, icon="hexagon",
            style_facets=_lazy_state("review.features.nanowell._style_facets", "style_facets"),
            rail_sections=_MAIN, build=_build_nanowell,
            lazy_only=True,
            states=(StateSpec("nanowell", _state_nanowell),),
            on_activate=_activate_nanowell,
            on_dataset_loaded=_loaded_nanowell,
            on_selection_changed=_sel_nanowell,
            on_channel_changed=_channel_nanowell,
            redraw=_redraw_nanowell,
            view_state_io=_nanowell_view_state_io,
            # QC Triage's and Home's *Set anchor…* for a timepoint the run left unaddressed.
            # *nanowell.follow_qc_params*: the QC layer's after-apply step, so a Cell Gating change reaches the page
            # while it is on screen (Split View) rather than only when it is next shown.
            services={"nanowell.open_anchor": _svc_nanowell_open_anchor,
                      # What an AI agent asks of nanowells; a build without the page does not offer it.
                      "agent.draw_nanowells": lambda: _import_attr("review.features.nanowell._agent_draw", "draw_nanowells"),
                      "agent.test_nanowells": lambda: _import_attr("review.features.nanowell._agent_stats", "nanowell_test"),
                      "agent.nanowell_image": lambda: _import_attr("review.features.nanowell._agent_crop", "nanowell_image"),
                      "agent.nanowell_view": lambda: _import_attr("review.features.nanowell._agent_view", "nanowell_view"),
                      "agent.nanowell_fiducials": lambda: _import_attr("review.features.nanowell._agent_fiducials", "nanowell_fiducials"),
                      "agent.nanowell_problems": lambda: _import_attr("review.features.nanowell._agent_problems", "nanowell_problems"),
                      "agent.nanowell_anchor_view": lambda: _import_attr("review.features.nanowell._agent_anchor_view",
                                                                         "nanowell_anchor_view"),
                      "agent.nanowell_montage": lambda: _import_attr("review.features.nanowell._agent_montage", "nanowell_montage"),
                      "agent.set_nanowell_anchor": lambda: _import_attr("review.features.nanowell._agent_anchor_set",
                                                                        "set_nanowell_anchor"),
                      "agent.save_nanowell_settings": lambda: _import_attr("review.features.nanowell._agent_save",
                                                                           "save_nanowell_settings"),
                      "agent.nanowell_quality": lambda: _import_attr("review.features.nanowell._agent_check", "nanowell_quality"),
                      "agent.nanowell_places": lambda: _import_attr("review.features.nanowell._agent_check", "nanowell_places"),
                      "agent.nanowells_same_as_page": lambda: _import_attr("review.features.nanowell._agent_check",
                                                                           "nanowells_same_as_page"),
                      "agent.nanowell_batch": lambda: _import_attr("review.features.nanowell._agent_batch", "nanowell_batch"),
                      "agent.nanowell_settings": lambda: _import_attr("review.features.nanowell._agent_settings", "nanowell_settings"),
                      "nanowell.test_design": lambda: _import_attr("review.features.nanowell.rare_reach_compute", "design"),
                      "nanowell.follow_qc_params": _svc_nanowell_follow_qc_params,
                      "observations.nanowell": _svc_nanowell_observations,
                      "observations.nanowell_metrics": _svc_nanowell_metric_specs,
                      # Saved Cells lists the page's saved subsets beside its cell sets and gates.
                      "nanowell.saved_subsets": _svc_nanowell_saved_subsets,
                      "nanowell.use_saved_subset": _svc_nanowell_use_saved_subset,
                      "nanowell.scope_choices": _svc_nanowell_plot_link("scope_choices"),
                      "nanowell.set_subset_by_name": _svc_nanowell_plot_link("set_subset_by_name"),
                      "nanowell.set_baseline": _svc_nanowell_plot_link("set_baseline"),
                      "nanowell.metric_names": _svc_nanowell_plot_link("metric_names"),
                      "nanowell.subset_label": _svc_nanowell_plot_link("subset_label"),
                      "nanowell.show_nanowell": _svc_nanowell_plot_link("show_nanowell"),
                      "segmentation.nanowell_overlay": _svc_nanowell_segmentation_overlay,
                      "image_table.nanowell_frame": _svc_nanowell_table_frame},
        ),
        FeatureDescriptor(
            name="Tracking", group="Assays", on_phone=True, icon="move",
            style_facets=_lazy_state("review.features.tracking._style_facets", "style_facets"),
            rail_sections=_MAIN, build=_build_tracking,
            lazy_only=True,
            states=(StateSpec("tracking", _state_tracking),),
            on_activate=_activate_tracking,
            on_dataset_loaded=_loaded_tracking,
            on_selection_changed=_sel_tracking,
            on_channel_changed=_channel_tracking,
            redraw=_redraw_tracking,
            view_state_io=_tracking_view_state_io,
            services={"tracking.show_track": _svc_tracking("show_track"),
                      "tracking.track_of": _svc_tracking("track_of"),
                      "tracking.track_frames": _svc_tracking("track_frames"),
                      # What an AI agent asks of the page: they go with it.
                      "agent.draw_tracks": lambda: _import_attr("review.features.tracking._agent_draw", "draw_tracks"),
                      "agent.list_tracks": lambda: _import_attr("review.features.tracking._agent_table", "list_tracks"),
                      "agent.track_images": lambda: _import_attr("review.features.tracking._agent_film", "track_images"),
                      "agent.tracking_settings": lambda: _import_attr("review.features.tracking._agent_settings", "tracking_settings"),
                      "agent.tracks_described": lambda: _import_attr("review.features.tracking._agent_settings", "tracks_described")},
        ),
        # smFISH is not an image viewer: it sweeps and sets the spot-count
        # threshold that Apply to All writes into the CSVs (``smFISH_Thresh``),
        # and its frame view exists to validate that cut. Like Nanowells it is
        # defined by a distinct kind of input data, so the two share **Assays**.
        FeatureDescriptor(
            name="smFISH", group="Assays", on_phone=True, icon="dna", rail_sections=_MAIN,
            build=_build_smfish, lazy_only=True,
            on_activate=_activate_smfish,
            on_selection_changed=_sel_smfish,
            on_dataset_loaded=_loaded_smfish,
            single_well_selection=True,
            states=(StateSpec("smfish", _state_smfish),),
            # What an AI agent asks of the page: it goes with it.
            services={"agent.smfish_image": lambda: _import_attr("review.features.smfish._agent_image", "smfish_image"),
                      "agent.save_spot_counts": lambda: _import_attr("review.features.smfish._agent_save", "save_spot_counts")},
        ),
        # ── Inspect: the raw evidence behind a number — the images and the
        # per-cell rows (a Review CSV row double-clicks to its cell in
        # Segmentation) ───────────────────────────────────────────────────
        FeatureDescriptor(
            name="Image Browser", group="Inspect", on_phone=True, icon="layout-grid",
            build=_build_image_browser,
            lazy_only=True,
            on_dataset_loaded=_loaded_image_browser,
            states=(
                StateSpec("review_image", _state_review_image),
                StateSpec("preview", _state_preview),
                # These two belong to the Image Table / Playground sub-tabs, whose
                # state modules are physically stripped from a subset bundle that
                # narrows Image Browser's sub-tabs. Tag them so build_feature_registry
                # skips the slice (and its import) when the sub-tab is profiled out.
                StateSpec("image_table", _state_image_table, subtab="Image Table"),
                StateSpec("playground", _state_playground, subtab="Playground"),
            ),
            # The preview picker is a sidebar the image tabs share, built with
            # the shell rather than with a tab body, so the shell reaches it by
            # name instead of importing it.
            services={"preview.build_picker": _svc_preview_build_picker,
                      # QC triage's *Open in Segmentation*: Segmentation is the
                      # sub-tab no profile removes, so the service survives
                      # every build that ships Image Browser at all.
                      "image_browser.show_field": _svc_image_browser_show_field,
                      "image_browser.show_cell": _svc_image_browser_show_cell,
                      # The shown field's whole stack, read as the side views read it: the 3-D view's only way to a
                      # stack, so the app keeps one stack reader.
                      "image_browser.stack_source": _svc_side_views("stack_source"),
                      "image_browser.read_stack": _svc_side_views("read_stack"),
                      "image_browser.flat_plan": _svc_side_views("flat_plan"),
                      "image_browser.included_ids": _svc_side_views("included_ids"),
                      # The flat-field the side views divide each plane by, for the cell inspector's flat-field Stage.
                      "image_browser.flatfield_for_strips": lambda: _import_attr(
                          "review.features.image_browser.review_image.collect", "flatfield_for_strips")},
        ),
        FeatureDescriptor(
            name="Review CSV", group="Inspect", on_phone=False, icon="file-spreadsheet",
            rail_sections=_MAIN, build=_build_review_csv,
            on_activate=_activate_review_csv,
            on_selection_changed=_sel_review_csv,
        ),
        # Every saved cell set and every gate in one list, each with the way to
        # look at its cells; the actions are the ones the stores already had.
        FeatureDescriptor(
            name="Saved Cells", group="Inspect", on_phone=True, icon="tag",
            rail_sections=_MAIN, build=_build_saved_cells,
            on_activate=_activate_saved_cells,
        ),
        # The per-cell 3-D inspector: no rail entry and no page. It is the card on the inspector's Detail tab, opened
        # by an *Inspect cell* action on the Scatter cell popup, a Cell Browser tile and a nucleus in Segmentation, each a
        # call to ``cell_inspector.open`` so a build without this feature offers none of them.
        FeatureDescriptor(
            name="Cell Inspector",
            states=(StateSpec("cell_inspector", _state_cell_inspector),),
            services={"cell_inspector.open": lambda: _import_attr(_CELL_INSPECTOR, "open_inspector"),
                      "cell_inspector.can_inspect": lambda: _import_attr(_CELL_INSPECTOR, "can_inspect"),
                      "cell_inspector.render_saved": lambda: _import_attr(_CELL_INSPECTOR, "render_saved"),
                      "cell_inspector.restore_saved": lambda: _import_attr(_CELL_INSPECTOR, "restore_saved")},
        ),
        # What an AI agent asks of the open dataset (``allwell_agent.py``): no rail entry and no page, only services.
        FeatureDescriptor(name="Agent", states=(StateSpec("agent", _state_agent),), services={
            "agent.describe": lambda: _import_attr("review.features.agent.describe", "describe"),
            "agent.memory": lambda: _import_attr("review.features.agent._person_check", "memory"),
            "agent.keep_caches_away": lambda: _import_attr("review.features.agent._person_check", "keep_caches_away"),
            "agent.what_to_compare": lambda: _import_attr("review.features.agent._person_check", "what_to_compare"),
            "agent.groups_to_compare": lambda: _import_attr("review.features.agent._same_as_page", "groups_to_compare"),
            "agent.same_as_page": lambda: _import_attr("review.features.agent._same_as_page", "same_as_page"),
            "agent.draw_plot": lambda: _import_attr("review.features.agent.draw", "draw_plot"),
            "agent.draw_multivariate": lambda: _import_attr("review.features.agent.draw_multivariate", "draw_multivariate"),
            "agent.draw_spatial": lambda: _import_attr("review.features.agent.draw_spatial", "draw_spatial"),
            "agent.plate_briefing": lambda: _import_attr("review.features.agent.plate_briefing", "plate_briefing"),
            "agent.explain_value": lambda: _import_attr("review.features.agent.explain_value", "explain_value"),
            "agent.list_settings": lambda: _import_attr("review.features.agent.list_settings", "list_settings"),
            "agent.compare_groups": lambda: _import_attr("review.features.agent.compare", "compare_groups"),
            "agent.batch_export": lambda: _import_attr("review.features.agent.batch_export", "batch_export"),
            "agent.export_report": lambda: _import_attr("review.features.agent.export_report", "export_report"),
            "agent.suggest_cutoff": lambda: _import_attr("review.features.agent.suggest_cutoff", "suggest_cutoff"),
            "agent.field_image": lambda: _import_attr("review.features.agent.field_image", "field_image"),
            "agent.list_files": lambda: _import_attr("review.features.agent.image_files", "list_files"),
            "agent.edit_image": lambda: _import_attr("review.features.agent.edit_image", "edit_image"),
            "agent.save_image": lambda: _import_attr("review.features.agent.edit_image", "save_image"),
            "agent.image_grid": lambda: _import_attr("review.features.agent.image_grid", "image_grid"),
            "agent.image_movie": lambda: _import_attr("review.features.agent.image_movie", "image_movie"),
            "agent.read_cells": lambda: _import_attr("review.features.agent.read_cells", "read_cells"),
            "agent.cell_images": lambda: _import_attr("review.features.agent.cell_images", "cell_images"),
            "agent.cell_lists": lambda: _import_attr("review.features.agent.cell_lists", "cell_lists"),
            "agent.save_cell_list": lambda: _import_attr("review.features.agent.cell_lists", "save_cell_list"),
            "agent.read_plate_map": lambda: _import_attr("review.features.agent.plate_map", "read_plate_map"),
            "agent.save_groups": lambda: _import_attr("review.features.agent.save_groups", "save_groups"),
            "agent.save_cell_rules": lambda: _import_attr("review.features.agent.save_cell_rules", "save_cell_rules"),
            "agent.save_ratios": lambda: _import_attr("review.features.agent.save_ratios", "save_ratios"),
            "agent.save_plot": lambda: _import_attr("review.features.agent.save_plot", "save_plot"),
            "agent.remove_saved_plot": lambda: _import_attr("review.features.agent.save_plot", "remove_saved_plot"),
        }),
        # ── Output: where work leaves the app ─────────────────────────────
        FeatureDescriptor(
            name="Saved Plots", group="Output", on_phone=True, icon="image",
            rail_sections=_MAIN, build=_build_saved_plots,
            lazy_only=True,
            on_activate=_activate_saved_plots,
            plot_card_decorator=_saved_plots_card_decorator,
            # The headless report reads the gallery and draws each plot
            # through these, so the report names no feature.
            services={"saved_plots.gallery": _svc_saved_plots_gallery,
                      "saved_plots.render": _svc_saved_plots_render,
                      "saved_plots.save_figure": _svc_saved_plots_save_figure,
                      "saved_plots.report_pdf": _svc_saved_plots_report_pdf,
                      "saved_plots.stored_report": lambda: _import_attr(
                          "review.features.saved_plots.controller", "write_stored_report"),
                      "saved_plots.is_a_report": lambda: _import_attr(
                          "review.features.saved_plots._report", "is_a_saved_plots_report"),
                      "saved_plots.report_cover": _svc_saved_plots_report_cover},
        ),
        FeatureDescriptor(
            name="Batch Export", group="Output", on_phone=False, icon="boxes",
            # No ``rail_sections``: each export's own plate assigns its groups,
            # and an export reads those groups, never the rail's selection
            # (``base_panel`` swaps the selection out while it collects), so a
            # rail picker here would select wells nothing reads.
            build=_build_batch_export,
            sheet="review.features.batch_export._group_card_qss",
            on_activate=_activate_batch_export,
        ),

        # ── The 3-D view: a window, no rail entry ──────────────────────────
        # Reached only through its service: the Segmentation page's tool row and
        # the track viewer build their 3-D control only when ``view_3d.open``
        # exists, so a build without the package shows no control at all.
        FeatureDescriptor(
            name="3-D View",
            states=(StateSpec("view_3d", _state_view_3d),),
            on_dataset_loaded=_loaded_view_3d,
            services={"view_3d.open": _svc_view_3d("open_view"),
                      "view_3d.can_open": _svc_view_3d("can_open"),
                      "view_3d.phone_note": _svc_view_3d("phone_note"),
                      # What an AI agent asks of the view: it goes with it.
                      "agent.volume_image": lambda: _import_attr("review.features.view_3d._agent_still", "volume_image")},
        ),

        # ── Plotting sub-leaves (no rail entry; dispatch hooks only) ───────
        FeatureDescriptor(
            name="Heat Map", parent="Plotting", build=_build_heatmap,
            style_facets=_lazy_state("review.features.heatmap._style_facets", "style_facets"),
            # The layout editor is part of the page (the right end of its
            # control band); the rail plate is its drag source while the page
            # is focused.
            rail_sections=_MAIN,
            plate_drag_source=True,
            on_activate=_activate_heatmap,
            on_channel_changed=_channel_heatmap,
            redraw=_redraw_heatmap,
            view_state_io=_heatmap_view_state_io,
            states=(StateSpec("heatmap", _state_heatmap),),
            services={
                "heatmap.refresh_layout_panel":
                    _svc_heatmap_refresh_layout_panel,
                "heatmap.well_dropped": _svc_heatmap_well_dropped,
                "heatmap.show_loaded": lambda: _import_attr("review.features.heatmap._saved_settings", "show_loaded"),
                "heatmap.sync_widgets": lambda: _import_attr(
                    "review.features.heatmap._saved_settings", "sync_widgets_to_slice"),
                # The grid the page draws, which a saved plot of it carries (``saved_plots.collect``).
                "heatmap.drawn_grid": lambda: _import_attr("review.features.heatmap.view_state_io", "drawn_grid"),
                # The timepoint the page draws, for the export that writes it (``export.service``).
                "heatmap.shown_timepoint": lambda: _import_attr(
                    "review.features.heatmap.controller", "shown_timepoint"),
            },
            # Well medians over nanowells under Observations: Nanowells (<feature>/_observations.py).
            observations=("cells", "nanowells"),
        ),
        FeatureDescriptor(
            name="Bar Plots", parent="Plotting", build=_build_barplot,
            style_facets=_lazy_state("review.features.barplot._style_facets", "style_facets"),
            rail_sections=_MAIN,
            states=(StateSpec("bar", _state_bar),),
            on_activate=_activate_bar_plots,
            on_selection_changed=_sel_bar_plots,
            on_channel_changed=_channel_bar,
            redraw=_redraw_bar_plots,
            fold_change_scope_factory=_fold_change_scope_bar,
            # A view reset (``view_state.reset``) puts the page's choices back, and a restored plot-level significance
            # setting is shown, without naming the page.
            services={"barplot.reset_view": lambda: _import_attr(
                "review.features.barplot.view_state_io", "reset_bar"),
                      "barplot.refresh_controls": lambda: _import_attr(
                          "review.features.barplot.controller", "refresh_controls")},
            view_state_io=_barplot_view_state_io,
            # Well medians over nanowells under Observations: Nanowells (<feature>/_observations.py).
            observations=("cells", "nanowells"),
        ),
        FeatureDescriptor(name="Line Graphs", parent="Plotting", build=_build_lineplot,
                          style_facets=_lazy_state("review.features.lineplot._style_facets", "style_facets"),
                          rail_sections=_MAIN,
                          on_activate=_activate_default_plot,
                          redraw=_redraw_line_graphs,
                          # Well medians over time under Observations: Nanowells (lineplot/_observations.py).
                          observations=("cells", "nanowells")),
        FeatureDescriptor(name="Response Curves", parent="Plotting",
                          style_facets=_lazy_state("review.features.response._style_facets", "style_facets"),
                          rail_sections=_MAIN,
                          build=_build_response, redraw=_redraw_response,
                          on_activate=_activate_response,
                          on_selection_changed=_sel_response,
                          on_channel_changed=_channel_response,
                          states=(StateSpec("response", _state_response),),
                          fold_change_scope_factory=_fold_change_scope_response,
                          view_state_io=_response_view_state_io),
        FeatureDescriptor(
            name="Scatter Plot", parent="Plotting", build=_build_scatter,
            style_facets=_lazy_state("review.features.scatter._style_facets", "style_facets"),
            rail_sections=_MAIN,
            on_activate=_activate_scatter,
            on_selection_changed=_sel_scatter,
            on_channel_changed=_channel_scatter,
            redraw=_redraw_scatter,
            states=(StateSpec("scatter", _state_scatter),),
            # A view reset (``view_state.reset``) puts the page's axis choices back without naming the page.
            services={"scatter.reset_view": lambda: _import_attr(
                "review.features.scatter.view_state_io", "reset_scatter"),
                      "scatter.show_cell": lambda: _import_attr("review.features.scatter.controller", "show_cell"),
                      "scatter_plot.card_for_view": lambda: _import_attr(
                          "review.features.scatter.view_state_io", "card_for_view")},
            view_state_io=_scatter_view_state_io,
            # Any nanowell metric against any other, per nanowell or as well medians (scatter/_observations.py).
            observations=("cells", "nanowells"),
        ),
        FeatureDescriptor(
            name="Distribution", parent="Plotting", build=_build_distribution,
            style_facets=_lazy_state("review.features.distribution._style_facets", "style_facets"),
            rail_sections=_MAIN,
            on_activate=_activate_distribution,
            on_channel_changed=_channel_distribution,
            redraw=_redraw_distribution,
            states=(StateSpec("distribution", _state_distribution),),
            # The timepoint the page draws, for the export that writes it (``export.service``).
            services={"distribution.shown_timepoint": lambda: _import_attr(
                "review.features.distribution.controller", "shown_timepoint"),
                      # A view reset (``view_state.reset``) puts the page's choices back without naming the page.
                      "distribution.reset_view": lambda: _import_attr(
                          "review.features.distribution.view_state_io", "reset_distribution")},
            view_state_io=_distribution_view_state_io,
            # Each nanowell's value of the band's metric under Observations: Nanowells (distribution/_observations.py).
            observations=("cells", "nanowells"),
        ),

        # ── Image Browser sub-leaves (dispatch hooks only) ─────────────────
        # Not removable: it has no catalog entry, so its source is never
        # stripped, and `removable=False` keeps its tab whatever a `[subtabs]`
        # line says. `thin` still lists it, which is now a no-op it can keep or
        # drop freely.
        FeatureDescriptor(name="Segmentation", parent="Image Browser",
                          build=_build_segmentation_subtab,
                          rail_sections=_PREVIEW,
                          on_activate=_activate_segmentation, removable=False,
                          services={
                              "review_image.refresh": _svc_review_image_refresh,
                              "review_image.update_preview":
                                  _svc_review_image_update_preview,
                          }),
        FeatureDescriptor(name="Image Table", parent="Image Browser",
                          build=_build_image_table_subtab,
                          sheet="review.features.image_browser.image_table._shelf_qss",
                          rail_sections=_IMAGE_TABLE,
                          on_activate=_activate_image_table,
                          on_dataset_loaded=_loaded_image_table,
                          view_state_io=_image_table_view_state_io,
                          # The track editor's saved mask edit: the grid on screen is drawn again.
                          services={"image_table.refresh_outlines": _svc_image_table_refresh_outlines}),
        FeatureDescriptor(name="Cell Browser", parent="Image Browser",
                          build=_build_cell_browser_subtab,
                          rail_sections=_CELL_BROWSER,
                          on_activate=_activate_cell_browser,
                          on_selection_changed=_sel_cell_browser,
                          on_dataset_loaded=_loaded_cell_browser,
                          # Saved Cells' *View in Cell Browser*.
                          services={"cell_browser.browse": _svc_cell_browser_browse,
                                    "cell_browser.refresh_count": _svc_cell_browser_refresh_count,
                                    "cell_browser.redraw_outlines": _svc_cell_browser_redraw_outlines}),
        FeatureDescriptor(name="Playground", parent="Image Browser",
                          build=_build_playground_subtab,
                          rail_sections=_MAIN,
                          on_activate=_activate_playground,
                          on_selection_changed=_sel_playground,
                          on_dataset_loaded=_loaded_playground,
                          single_well_selection=True,
                          services={
                              "agent.try_segmentation": lambda: _import_attr(
                                  "review.features.image_browser.playground._agent_try", "try_segmentation"),
                              "agent.playground_settings": lambda: _import_attr(
                                  "review.features.image_browser.playground._agent_try", "playground_settings")}),

        # ── Home sub-leaves ───────────────────────────────────────────────
        # Home enumerates its tabs from these, in this order, so a profile
        # cannot name a tab that is not declared here. No ``on_activate``:
        # dispatch is keyed on ``current_centre_tab``, which resolves Home's
        # tabs to "Home" rather than descending into them
        # (``tab_controller._resolve_leaf``); Home's own sub-tab handler does
        # the per-tab work. The first three are load-bearing for code that
        # never asks whether they are present — see ``removable``.
        FeatureDescriptor(name="Cell Gating", parent="Home",
                          build=_build_cell_gating, removable=False,
                          services={
                              # Saved Cells' *Manage on Cell Gating*.
                              "cell_gating.show": _svc_cell_gating_show,
                              "cell_gating.threshold_count_on_changed":
                                  _svc_cell_gating_threshold_count_on_changed,
                              "cell_gating.threshold_spots3d_on_changed":
                                  _svc_cell_gating_threshold_spots3d_on_changed,
                              "cell_gating.threshold_frac_on_changed":
                                  _svc_cell_gating_threshold_frac_on_changed,
                              "cell_gating.load_cell_areas":
                                  _svc_cell_gating_load_cell_areas,
                              "cell_gating.read_owed_cell_areas": lambda: _import_attr(
                                  "review.features.home.cell_gating.controller",
                                  "cell_gating_read_owed_cell_areas"),
                              "cell_gating.load_threshold_count_on":
                                  _svc_cell_gating_load_threshold_count_on,
                              "cell_gating.load_threshold_spots3d_on":
                                  _svc_cell_gating_load_threshold_spots3d_on,
                              "cell_gating.load_threshold_frac_on":
                                  _svc_cell_gating_load_threshold_frac_on,
                              "cell_gating.build_subtab":
                                  _svc_cell_gating_build_subtab,
                              "cell_gating.refresh_included_count":
                                  _svc_cell_gating_refresh_included_count,
                              "cell_gating.apply_persisted_state":
                                  _svc_cell_gating_apply_persisted_state,
                              "cell_gating.start_worker":
                                  _svc_cell_gating_start_worker,
                              # The QC layer's size classes are shaded on the cell-area curve; an edit of them
                              # alone re-projects nothing, so it asks for the curves to be drawn again.
                              "cell_gating.replot_cdfs": lambda: _import_attr(
                                  "review.features.home.cell_gating.controller", "cell_gating_replot_cdfs"),
                          }),
        # **One tab for the three ways of annotating a well.** Groups,
        # Variables and Well Labels were three sibling sub-tabs that all took a
        # well selection and all looked alike, and the Variables one carried a
        # plate of its own beneath the rail's, so two were on screen with one
        # greyed. They are layers of one tab now — one plate at a time, and a
        # switch that names what it is showing. The three bodies are unchanged
        # and still live in their own sub-packages; ``sample_map`` builds each
        # into a page of its stack.
        #
        # ``removable=False``: the layer roster comes from
        # ``collect.DECLARATION_ROLES`` and every layer's body is built at once,
        # so there is no profile in which two of the three ship without the
        # third. A profile that wants none of them drops this descriptor whole,
        # which is the granularity that is actually coherent.
        FeatureDescriptor(name="Sample Map", parent="Home",
                          build=_build_sample_map, removable=False,
                          subtab_inset=True,
                          services={
                              "groups.panel_refresh": _svc_groups_panel_refresh,
                              "groups.map_refresh": _svc_groups_map_refresh,
                              "variables.refresh": _svc_variables_refresh,
                              "labels.grid_refresh": _svc_labels_grid_refresh,
                          }),
        FeatureDescriptor(name="Ratios", parent="Home", build=_build_ratios),
        FeatureDescriptor(name="Pipeline Info", parent="Home",
                          build=_build_pipeline_info,
                          services={"agent.run_record": lambda: _import_attr(
                              "review.features.home.pipeline_info._agent_run_record", "run_record")}),
        # Every problem the plate's own records report, one row each, with the
        # action each kind of problem admits. Removable: the field exclusions
        # it writes are an inclusion layer registered below unconditionally,
        # so a build without this tab still honours the ones on disk.
        # Inset by its frame, as Ratios and Pipeline Info inset their own bodies: its count and its buttons started
        # at the page's edge (UX review U20).
        FeatureDescriptor(name="QC Triage", parent="Home",
                          build=_build_triage, subtab_inset=True,
                          services={"agent.qc_triage": lambda: _import_attr("review.features.home.triage._agent_triage",
                                                                            "qc_triage"),
                                    "agent.save_triage": lambda: _import_attr("review.features.home.triage._agent_decide",
                                                                              "save_triage")}),
    ]


def build_feature_registry(profile=None) -> FeatureRegistry:
    """Assemble the registry, filtered to *profile*.

    ``profile`` is a :class:`core.profile.Profile`; ``None`` resolves
    the active profile from the ``ALLWELL_PROFILE`` env var (default = the full
    feature set). This is the single seam that lets one codebase run as any
    declared subset — the thin build is a profile, not a fork. A descriptor is
    kept when the profile admits it (a sub-leaf follows its ``parent``); the
    removability contract drops everything else for free.
    """
    # the feature can be removed: a build profile may leave it out
    from core.profile import active_profile
    if profile is None:
        profile = active_profile()

    # The sub-leaf names that survive, per parent — decided by the *same*
    # predicate that keeps the descriptors, so the two halves cannot disagree.
    # `includes_subtab` is deliberately not used here: it is a bare string check
    # against the `[subtabs]` allowlist and ignores `removable`, so tagging a
    # `StateSpec` with a non-removable sub-tab would keep the descriptor and drop
    # its slice — an app that boots and then raises `AttributeError` on first use.
    kept_subleaves: dict[str, set] = {}
    for leaf in _features():
        if leaf.parent and profile.includes(leaf):
            kept_subleaves.setdefault(leaf.parent, set()).add(leaf.name)

    def _admit_states(d):
        # Drop a surviving composite parent's sub-tab-tagged state slices whose
        # sub-tab the profile excludes. Descriptor-level ``includes`` keeps the
        # parent (e.g. Image Browser) while the sub-tab narrowing only removes the
        # separate sub-leaf descriptors — which carry no state — so without this
        # the parent's ``image_table`` / ``playground`` slices would still attach
        # and eagerly import their physically-stripped state modules.
        if not any(s.subtab for s in d.states):
            return d
        admitted = kept_subleaves.get(d.name, set())
        kept = tuple(s for s in d.states if not s.subtab or s.subtab in admitted)
        return d if kept == d.states else replace(d, states=kept)

    registry = FeatureRegistry(_admit_states(d) for d in _features()
                               if profile.includes(d))
    for key, factory in _SUPPORT_SERVICES.items():
        registry.register_service(key, factory, owner=key.split(".", 1)[0])
    register_hooks(registry)
    return registry


def register_hooks(registry: FeatureRegistry) -> None:
    """Register every process-wide hook that depends on which features *registry* holds: the cache projectors and
    the image pages' mask source. Each clears what an earlier registry registered, so a registry built again with
    fewer features (another profile, a test that drops a descriptor) leaves none of the dropped feature's hooks behind.
    One function, so a caller that rebuilds a registry cannot re-run one hook and forget the other."""
    _register_cache_projectors(registry)
    _register_mask_source(registry)


#: Services offered by the **support libraries** — QC, crop, the export-style
#: panel. They own no tab, so they carry no descriptor and no profile may drop
#: them; QC in particular is the always-applied inclusion layer. They are
#: registered here rather than in ``core/`` for the same reason the descriptor
#: services are: this module is the only one allowed to name a feature.
_SUPPORT_SERVICES = {
    "qc.recompute_all": lambda: _import_attr(
        "review.features.qc.controller", "recompute_qc_all"),
    # The two halves of ``qc.recompute_all``, for a caller that runs the first
    # off the GUI thread behind a progress popup (the Cell Gating FOV picker).
    "qc.reproject_verdicts": lambda: _import_attr(
        "review.features.qc.controller", "reproject_verdicts"),
    "qc.finish_recompute": lambda: _import_attr(
        "review.features.qc.controller", "finish_qc_recompute"),
    # The QC parameters, read and changed from a page that is not the Cell Gating panel: the Nanowells page's
    # mirror of the nanowell focus switch, which is the QC layer's, so it goes through the one route a QC edit
    # takes (the re-projection of every verdict layer behind a progress popup, then the save and the redraw).
    "qc.get_params": lambda: _import_attr(
        "review.features.qc.controller", "get_qc_params"),
    "qc.set_params_with_progress": lambda: _import_attr(
        "review.features.qc.controller", "set_qc_params_with_progress"),
    # The Plotting band's Population control: restrict every plot to one size class (``QCParams.population``).
    "qc.set_population": lambda: _import_attr(
        "review.features.qc.controller", "set_population"),
    "qc.refresh_gate_widgets": lambda: _import_attr(
        "review.features.qc.tab_view", "qc_gate_refresh_widgets"),
    "crop.project_cache": lambda: _import_attr(
        "review.features.crop.controller", "apply_crop_to_cache"),
    "export_style.open_panel": lambda: _import_attr(
        "review.features.export.style", "open_export_style_panel"),
    "export_style.sidebar": lambda: _import_attr(
        "review.features.export.style", "style_sidebar"),
    "export_style.copy_figure": lambda: _import_attr(
        "widgets.fig_clipboard", "copy_figure_to_clipboard"),
}


def _import_attr(module: str, name: str):
    """Resolve ``module.name`` on call — the lazy-factory contract every
    service and hook here follows, so declaring one imports nothing."""
    import importlib
    return getattr(importlib.import_module(module), name)


def _lazy_projector(module: str, name: str, **fixed):
    """A cache projector that resolves ``module.name`` on its first call.

    The same laziness every hook here has, and for the same reason: building
    the registry must not pull a feature module in. Registering the resolved
    functions instead cost the build 15ms -> 6.6s in a process that had not
    already imported the data layer, because reaching ``apply_qc_to_cache``
    means importing pandas through ``data_loading``. The app never noticed —
    ``runtime_app`` imports that layer at module scope anyway — but a caller
    that only wants to read the descriptors paid it, and the module docstring
    promises they do not.

    *fixed* is bound into every call, which is how the curation projector says
    it is projecting onto a frame that has just been built.
    """
    def _project(ctx, label=None):
        return _import_attr(module, name)(ctx, label, **fixed)

    # Named for the function it stands in for, so a traceback, a log line and
    # ``tests/test_one_load_path.py``'s roster check all read as before.
    _project.__name__ = name
    _project.__qualname__ = name
    return _project


def _register_cache_projectors(registry: FeatureRegistry) -> None:
    """Register the row-cache projectors: curation, QC, crop, field quality,
    the focus cut, and field exclusions, and the track join when *registry*
    holds the Tracking feature.

    The projection of the inclusion-verdict columns onto a freshly loaded frame
    is wired here, with the rest of the feature wiring, because this module is
    the one allowed to import a feature. ``data/cache_projectors`` holds the
    list and ``data/data_loading.load_and_project`` runs it, neither of them
    naming a feature.

    Order matches the dataset loader's own sequence — curation, then QC, then
    crop, then field quality — though nothing depends on it: the four write
    different columns, and none of the other three touches the ``Included``
    that curation owns.

    Field quality is registered here like the rest even though it lives under
    ``data/`` rather than under a feature. It is registered rather than called
    directly for the same reason the other three are: ``load_and_project`` runs
    the list without naming anything, so this stays the one place that knows
    what the list contains.

    **Every registration here is unconditional except the two the Tracking
    feature owns, the mask-edit projector (registered first, so every verdict
    below judges the edited and created cells) and the track join, which
    are made only when *registry* has the Tracking feature.** An earlier version
    of this paragraph said "a profile that strips a feature strips its
    projector with it", which was not true of the code beneath it: nothing here
    consulted the feature registry or the active profile, and each
    `_lazy_projector` resolves its module on call. For the inclusion layers
    that is the right behaviour rather than a gap to close — every one of them
    is an *inclusion* layer, and a build that drops a tab must not thereby
    change which cells count. The field-exclusion projector QC triage writes
    for is one more inclusion layer of the same kind, and is unconditional for
    the same reason: a build that strips the tab must still honour exclusions
    on disk. The track join is the one projector that is not an inclusion
    layer: it adds columns and decides no cell's inclusion, so a build without
    the Tracking feature loads a tracked dataset with no track columns and
    leaves its ``out/tracks/`` folder untouched. The mask-edit projector is
    the one that does decide which cells count (a removed cell is excluded,
    a created one is added), and it is registered only with the feature on
    purpose: the edits are made in the Tracking page's editor, and a build
    without that page reads the dataset as the run wrote it.

    **The curation projector is bound with ``note_change=False``.** It is
    writing onto a frame ``load_and_project`` created a moment ago, which
    cannot have a memoized aggregate of its own, while a bump strands the
    entries every *other* well already has — see
    ``data/curation.apply_curation_to_cache``. It is the same reasoning
    ``cache_projectors.project_verdict_column`` states for QC and crop, which
    is why those two need nothing said here.

    **Each registration declares the columns its verdict reads** (``columns=``),
    so ``review/data/narrow_rows.py`` can read a well narrowly and still apply
    every layer. ``tests/test_narrow_rows.py`` holds each declaration to its
    verdict, and a projector registered without one sends every narrow read back
    to the whole frame.

    Idempotent: it clears first, so building several registries in one test
    session cannot stack duplicates.
    """
    # the feature can be removed: a build profile may leave it out
    from review.data.cache_projectors import (
        clear_cache_projectors, register_cache_projector,
    )

    clear_cache_projectors()
    # The mask edits of the Tracking feature, first of all: they change which cells exist and what their measurements
    # are, and every verdict below judges those cells (the gating pass would otherwise never see a created cell, and
    # would judge a reshaped one on its old numbers). Registered only when the registry has the Tracking descriptor; a
    # build without it reads the dataset as the run wrote it.
    if registry.get("Tracking") is not None:
        register_cache_projector(_lazy_projector(
            "review.features.tracking._mask_projector", "apply_mask_edits_to_cache"),
            columns=_lazy_projector("review.features.tracking._mask_projector", "mask_edit_input_columns"))
    # Gating before curation, the order the gating pass itself uses: it writes
    # ``Included`` from the gates and then re-asserts the user's per-cell
    # overrides on top. The other way round, a reloaded well would lose every
    # manual inclusion to the gate.
    register_cache_projector(_lazy_projector(
        "review.features.home.cell_gating.gating_compute", "apply_gating_to_cache"),
        columns=_lazy_projector("review.features.home.cell_gating.gating_compute", "gating_input_columns"))
    register_cache_projector(_lazy_projector(
        "review.data.curation", "apply_curation_to_cache",
        note_change=False),
        columns=_lazy_projector("review.data.curation", "curation_input_columns"))
    register_cache_projector(_lazy_projector(
        "review.features.qc.controller", "apply_qc_to_cache"),
        columns=_lazy_projector("review.features.qc.controller", "qc_input_columns"))
    register_cache_projector(_lazy_projector(
        "review.features.crop.controller", "apply_crop_to_cache"),
        columns=_lazy_projector("review.features.crop.controller", "crop_input_columns"))
    # Field quality last, because it is the only one that can decline to write
    # its column at all — no block, a plate only partly measured, or a well
    # whose FOV labels the app already knows are untrustworthy. Ordering does
    # not matter to the result (the four write different columns), but the one
    # that sometimes writes nothing reads better at the end of the list.
    register_cache_projector(_lazy_projector(
        "review.data.field_quality_cache", "apply_field_quality_to_cache"),
        columns=_lazy_projector("review.data.field_quality_cache", "field_quality_input_columns"))
    # The per-cell focus cut, beside the per-field verdict above because they
    # are two poolings of one measurement rather than two subsystems. Both are
    # off by default and neither subsumes the other: the field verdict removes
    # a whole field or none of it, this one removes the soft part of a field.
    register_cache_projector(_lazy_projector(
        "review.data.focus_gate", "apply_focus_gate_to_cache"),
        columns=_lazy_projector("review.data.focus_gate", "focus_input_columns"))
    # The cells of a nanowell whose rim was out of focus at their timepoint. Its own column rather than a second
    # rule inside ``Focus_Pass``, so every surface names the rule that left a cell out; unconditional like the
    # rest, so a build without the Nanowells page still leaves out the same cells.
    register_cache_projector(_lazy_projector(
        "review.data.nanowell_focus_gate", "apply_nanowell_focus_to_cache"),
        columns=_lazy_projector("review.data.nanowell_focus_gate", "nanowell_focus_input_columns"))
    # Cells the image border cuts (imclearborder). Its own column rather than a
    # debris bound, so every surface that explains an exclusion names it right.
    register_cache_projector(_lazy_projector(
        "review.data.border_gate", "apply_border_gate_to_cache"),
        columns=_lazy_projector("review.data.border_gate", "border_input_columns"))
    # Fields excluded by hand from QC triage. Unconditional like the rest:
    # a build that strips the triage tab must still honour exclusions a
    # previous session wrote, or the same plate would count different cells
    # in two builds.
    register_cache_projector(_lazy_projector(
        "review.data.field_exclusions", "apply_field_exclusions_to_cache"),
        columns=_lazy_projector("review.data.field_exclusions", "field_exclusions_input_columns"))
    # The fields of view chosen on the Cell Gating tab. Unconditional for the
    # same reason: a selection saved with the dataset restricts every build.
    register_cache_projector(_lazy_projector(
        "review.data.fov_selection", "apply_fov_selection_to_cache"),
        columns=_lazy_projector("review.data.fov_selection", "fov_selection_input_columns"))
    # The one saved-cell set excluded from analysis (Cell Gating → Saved cells).
    register_cache_projector(_lazy_projector(
        "review.data.saved_cells_gate", "apply_saved_cells_gate_to_cache"),
        columns=_lazy_projector("review.data.saved_cells_gate", "saved_cells_input_columns"))
    # The size class the analysis is restricted to (the Plotting band's Population). Unconditional: a choice saved
    # with the dataset restricts every build, as the other layers' saved choices do.
    register_cache_projector(_lazy_projector(
        "review.data.population_gate", "apply_population_to_cache"),
        columns=_lazy_projector("review.data.population_gate", "population_input_columns"))
    # The tracks joined onto the cells. The one registration owned by a removable feature, so it is made only when
    # the feature is in this build; it reads no column beyond the identity ones every narrow read carries.
    if registry.get("Tracking") is not None:
        register_cache_projector(_lazy_projector(
            "review.data.track_join", "apply_tracks_to_cache"),
            columns=lambda ctx, label: ())


def _register_mask_source(registry: FeatureRegistry) -> None:
    """Tell the image pages which label image to draw (``review.data.mask_source``).

    With the Tracking feature in the build the source applies a well's saved mask corrections; without it none is
    registered, so Segmentation, the Image Table, the Cell Browser and the cell crops draw the run's own masks. Cleared
    first, like the projectors, so repeated app construction in a process cannot leave a stale one behind. The hooks
    resolve their module on first call, as every hook here does.
    """
    # the feature can be removed: a build profile may leave it out
    from review.data import mask_source

    mask_source.clear_mask_source()
    if registry.get("Tracking") is None:
        return

    def _edit(ctx, well, fov, tp, original, plane_indices=None):
        return _import_attr("review.data.effective_mask_source", "edit_frame")(ctx, well, fov, tp, original, plane_indices)

    def _signature(ctx, well):
        return _import_attr("review.data.effective_mask_source", "signature")(ctx, well)

    mask_source.register_mask_source(_edit, _signature)
    mask_source.register_edit_notice(
        lambda ctx, wells=None: _import_attr("review.features.tracking._mask_notice", "edit_notice")(ctx, wells))
    mask_source.register_edit_prepare(
        lambda ctx, well: _import_attr("review.features.tracking._mask_projector", "prepare")(ctx, well))


def attach_feature_state(state, registry: FeatureRegistry | None = None) -> None:
    """Attach every feature-owned slice onto *state* (an ``AppState``).

    Called at app construction (and by test fixtures that build an ``AppState``
    directly). Idempotent. With a feature removed from ``FEATURES`` — or excluded
    by the active profile — its slice is simply never attached.
    """
    if registry is None:
        registry = build_feature_registry()
    for descriptor in registry.all():
        for spec in descriptor.states:
            setattr(state, spec.attr, spec.factory())


def register_pane_sheets(registry: FeatureRegistry | None = None) -> None:
    """Import every present page's sheet module (``FeatureDescriptor.sheet``), so its rules are in the application
    sheet from the first time it is applied. Called before the sheet is built; a page a profile strips is not in
    the registry, so its module is never named."""
    for descriptor in (registry or build_feature_registry()).all():
        if descriptor.sheet:
            importlib.import_module(descriptor.sheet)
