"""The pages whose controls are written as specs (``ui/controls``), and how a test builds each one for real.

``tests/test_every_spec_shows_its_state.py`` walks every page here: each control's bound state is set, and every
home the control is rendered into must show it. A page joins this roster in the commit that converts it, and
``test_every_spec_module_is_walked`` fails while a module defining ``SPECS`` is missing from it — so a converted page
is covered by having been converted, not by someone remembering to add a test.

Each entry is ``module -> (build, views)``: *build(qtbot, tmp_path)* returns the page's context after building the
page through its real builder and loading a dataset; *views* returns ``[(name, show)]``, the page's modes and the
states that decide what they offer, each a callable that puts the page in it (a control's visibility is a predicate
of them).
"""

from __future__ import annotations


def _nanowell_page(qtbot, tmp_path):
    from tests.test_nanowell_page import _loaded, _page, _write_nanowell_dataset

    ctx = _page(qtbot, _write_nanowell_dataset(tmp_path))
    ctx.state.selection.selected_wells = {"A01", "B01"}
    _loaded(qtbot, ctx)
    # The pop-out crops window renders its own specs (POPOUT_WINDOW_SPECS) when it is first opened; open it, so the
    # walk reaches them too.
    from review.features.nanowell.tab_view import _popout_window

    _popout_window(ctx)
    return ctx


def _nanowell_views(ctx):
    """Every view, in a state where each of the page's spec controls can act: a fluorescence fold change (so the
    Channel and the Baseline reach the figure), the moving average on and the baseline a timepoint (so its own
    window does). Put straight onto the state with one control refresh and no redraw: the walk measures controls."""
    from review.features.nanowell import controller as nwc
    from review.features.nanowell.controls import VIEWS
    from review.features.nanowell.series_compute import baseline_at

    from dataclasses import replace

    from review.domain.sample_variables import Variable, VariableSet, VariableValue
    from review.features.nanowell import distribution_style_compute as dsc

    st = ctx.state.feature_slice("nanowell")
    tps = list(st.data.timepoints())
    layers, variables = st.layers, getattr(ctx.state.selection, "variables", None)
    donor = VariableSet((Variable("v_donor", "Donor", values=(VariableValue("d1", "1"), VariableValue("d2", "2"))),),
                        {"v_donor": {"A01": "d1", "B01": "d2"}})

    def show(view, **variant):
        st.view, st.metric, st.moving, st.moving_centred = view, "brightness_fc", 3, False
        st.baseline, st.baseline_moving, st.axis = baseline_at(tps[-1]), 1, "time"
        st.dist_style = variant.get("dist_style", dsc.AUTO)
        st.identity_mode = variant.get("identity_mode", "blink")
        st.layers = variant.get("layers", layers)
        st.stats_test = variant.get("stats_test", "welch")
        ctx.state.selection.variables = variant.get("variables", variables)
        nwc._call(ctx, "_nw_refresh_controls")

    views = [(view, (lambda v=view: show(v))) for view, _label in VIEWS]
    # The controls one view offers only in one of its own states: the violin's Smoothing, the histogram's Bins, the
    # distance colouring,
    # the Array's image over measured positions, and a rare-responders test on a plate with a donor variable.
    return views + [
        ("distribution, violins", lambda: show("distribution", dist_style=dsc.VIOLIN)),
        ("distribution, histograms", lambda: show("distribution", dist_style=dsc.HISTOGRAM)),
        ("identity, distance", lambda: show("identity", identity_mode="distance")),
        ("array, full resolution", lambda: show("array", layers=replace(layers, image="tiles", positions="measured"))),
        ("statistics, rare responders", lambda: show("statistics", stats_test="rare", variables=donor)),
    ]


def _nanowell_binder(ctx):
    return ctx.widgets.get("_nw_binder")


def _nanowell_quiet(monkeypatch):
    """Each write redraws the page's figures, which is nine tenths of the walk's time and none of what it measures."""
    from review.features.nanowell import controller as nwc

    monkeypatch.setattr(nwc, "redraw", lambda *a, **k: None)
    monkeypatch.setattr(nwc, "redraw_detail", lambda *a, **k: None)


def _tracking_page(qtbot, tmp_path):
    from tests._minimal_shell import build_page
    from tests.fixtures.tracked_dataset import build_tracked_dataset

    from review.features.tracking import collect

    ds = build_tracked_dataset(tmp_path / "ds", wells=("A01", "A02"), fovs=("001",), gap_fov=None)
    ctx = build_page(qtbot, "Tracking", ds.out_dir)[0]
    ctx.window.show()
    qtbot.waitExposed(ctx.window)
    ctx.state.selection.selected_wells = {"A01", "A02"}
    # collected here, in line, so the walk's own quiet patch (which stops every write collecting) is no obstacle
    ctx.state.feature_slice("tracking").data = collect.collect_wells(ctx, ["A01", "A02"], "gfp_mean_intensity")
    return ctx


def _tracking_views(ctx):
    """One view per entry of ``state.VIEWS`` (the Traces view offers the controls, the others none yet), and the Traces
    view again over a dataset with no shape features: the walk writes each Channel's last entry, and for a shape
    feature the Property is greyed, so it is only offered where the last entry is a real channel. The Lineage view is
    shown in both its modes, each of which offers a list the other hides."""
    from review.features.tracking.state import VIEWS

    st = ctx.state.feature_slice("tracking")
    shapes = list(ctx.state.channel.shape_features)

    def show(view, with_shapes=True, lineages="one"):
        st.view, st.channel, st.metric, st.lineage_show = view, "", "", lineages
        ctx.state.channel.shape_features = list(shapes) if with_shapes else []
        ctx.widgets.get("_tr_refresh_controls")()
    return [(view, (lambda v=view: show(v))) for view in VIEWS] + [
        ("traces, no shape features", lambda: show("traces", with_shapes=False)),
        ("lineage, all in field", lambda: show("lineage", lineages="field"))]


def _tracking_quiet(monkeypatch):
    """Each write collects again or redraws the figure, which is none of what the walk measures."""
    from review.features.tracking import controller

    monkeypatch.setattr(controller, "tr_recompute", lambda *a, **k: None)
    monkeypatch.setattr(controller, "tr_redraw", lambda *a, **k: None)


def _distribution_page(qtbot, tmp_path):
    from tests._minimal_shell import build_page
    from tests.fixtures.mini_dataset import build_mini_dataset

    from domain.selections_format import make_selection

    ctx, _window, _frame, _bands = build_page(qtbot, "Distribution", build_mini_dataset(tmp_path / "mini"))
    wells = sorted(ctx.state.dataset.well_paths)[:2]
    ctx.state.selection.selections = [make_selection(name="Treated", wells=wells)]     # a set, so Pool can act
    # The Replicates panel is built for the inspector when it opens (``inspector_panels.make_spec_panel``): open it,
    # so the walk reaches its control.
    from review.core import inspector_panels

    inspector_panels.press(ctx.widgets.get("_distribution_replicates_btn"))
    return ctx


def _distribution_views(ctx):
    """The page has one view; its controls are offered whatever the state, so it is walked once as built."""
    return [("as built", lambda: ctx.widgets.get("_distribution_binder").refresh())]


def _scatter_page(qtbot, tmp_path):
    from tests._minimal_shell import build_page
    from tests.fixtures.mini_dataset import build_mini_dataset

    ctx, _window, _frame, _bands = build_page(qtbot, "Scatter Plot", build_mini_dataset(tmp_path / "mini"))
    ctx.state.selection.selected_wells = set(sorted(ctx.state.dataset.well_paths)[:2])
    _open_scatter_axes(ctx, "cells")
    return ctx


def _open_scatter_axes(ctx, mode):
    """Press the mode's Axes row, as a user does: its page holds only specs, so it is built for the inspector when it
    opens (``inspector_panels.make_spec_panel``) and its pickers exist only while it is on show. Whatever page was
    open is left first, so the one shown is the mode's."""
    from review.core import inspector_panels, inspector_service

    inspector_service.pop(ctx)
    inspector_panels.press(ctx.widgets.get("_scatter_axes_btn" if mode == "cells" else "_scatter_agg_axes_btn"))


def _scatter_views(ctx):
    """Both modes: a control's mode is a predicate of the page's state, so each is walked in each, with that mode's
    Axes page open."""
    def show(mode):
        ctx.runtime.scatter.set_mode(mode)
        _open_scatter_axes(ctx, mode)
    return [(mode, (lambda m=mode: show(m))) for mode in ("cells", "aggregate")]


def _response_page(qtbot, tmp_path):
    from domain.selections_format import make_selection
    from review.domain import sample_variables as sv
    from tests._minimal_shell import build_page
    from tests.fixtures.mini_dataset import build_mini_dataset

    ctx, _w, _f, _b = build_page(qtbot, "Response Curves", build_mini_dataset(tmp_path / "mini"))
    wells = ["A01", "A02", "B01", "B02"]

    def num(vid, name, unit, vals):
        return sv.Variable(id=vid, name=name, kind=sv.NUMBER, unit=unit,
                           values=tuple(sv.VariableValue(f"{vid}{i}", f"{v:g}", v) for i, v in enumerate(vals)))

    line = sv.Variable(id="cl", name="Cell line", kind=sv.TEXT, unit="",
                       values=(sv.VariableValue("hela", "HeLa", None), sv.VariableValue("u2os", "U2OS", None)))
    ctx.state.selection.variables = sv.VariableSet(
        variables=(num("dose", "Dose", "µM", (1.0, 10.0)), num("dens", "Density", "cells/well", (100.0, 200.0)), line),
        assignments={"dose": dict(zip(wells, ("dose0", "dose1", "dose0", "dose1"))),
                     "dens": dict(zip(wells, ("dens0", "dens1", "dens0", "dens1"))),
                     "cl": dict(zip(wells, ("hela", "hela", "u2os", "u2os")))})
    ctx.state.selection.selections = [make_selection(name=w, wells=[w]) for w in wells]
    ctx.state.selection.selected_wells = set(wells)
    return ctx


def _response_views(ctx):
    """One state that offers every control: two Number variables (X has a choice), a fit model, two series."""
    from review.features.response import controller as rc

    def show():
        st = ctx.state.feature_slice("response")
        st.fit_model, st.series_variable_ids = "4pl", ["cl"]
        ctx.state.plot.fc_control_mode, ctx.state.plot.fc_vs_control_on = "single", False
        rc.redraw_response(ctx)

    def show_with(row):
        # The Curves and Fit pages hold only specs, so each is built for the inspector when its row is pressed
        # (``inspector_panels.make_spec_panel``) and its controls exist only while it is on show: open it, as a user
        # does, leaving whatever page was open first.
        from review.core import inspector_panels, inspector_service

        def go():
            show()
            inspector_service.pop(ctx)
            assert inspector_panels.press(ctx.widgets.get(row)), f"{row} did not open"
        return go

    def per_sample():
        show()
        _per_sample_controls(ctx)
        rc.redraw_response(ctx)

    return [("fit on, two series, Curves open", show_with("_response_curves_btn")),
            ("fit on, two series, Fit open", show_with("_response_fit_btn")),
            ("per-sample controls", per_sample)]


def _per_sample_controls(ctx):
    """Per-sample controls in force, the one state that offers the Fold change render choice
    (``review.core.fold_change_specs.per_sample_on``)."""
    ctx.state.plot.fc_control_mode, ctx.state.plot.fc_vs_control_on = "per_member", True


def _datasets_page(controller_cls, **kw):
    """A Datasets tool page has no Review context: the walk is handed its page as the window, its binder beside it."""
    from types import SimpleNamespace

    def build(qtbot, tmp_path):
        controller = controller_cls(**kw)
        qtbot.addWidget(controller.page)
        controller.page.resize(900, 700)
        controller.page.show()
        return SimpleNamespace(window=controller.page, controller=controller, binder=controller.page._binder)
    return build


def _watch_folder_page(qtbot, tmp_path):
    from datasets.watch_folder.controller import WatchFolderController
    return _datasets_page(WatchFolderController)(qtbot, tmp_path)


def _watch_folder_views(c):
    return [("idle", lambda: c.window.set_running(False)), ("running", lambda: c.window.set_running(True)),
            ("idle again", lambda: c.window.set_running(False))]


def _validate_page(qtbot, tmp_path):
    from datasets.validate.controller import ValidateController
    return _datasets_page(ValidateController, on_open_in_analyze=lambda *_a, **_k: None)(qtbot, tmp_path)


def _validate_views(c):
    st = c.binder.store.state

    def put(**fields):
        def show():
            for name, value in fields.items():
                setattr(st, name, value)
            c.binder.refresh()
        return show
    return [("before a check", put(repairable=False, has_findings=False, needs_completion=False)),
            ("repairable", put(repairable=True, has_findings=True)),
            ("unrepairable findings", put(repairable=False, has_findings=True)),
            ("completion offered", put(needs_completion=True))]


def _heatmap_page(qtbot, tmp_path):
    from review.features.heatmap.layout_view import _ensure_sidebar_layout
    from tests._minimal_shell import build_page
    from tests.fixtures.mini_dataset import build_mini_dataset

    ctx, _w, _f, _b = build_page(qtbot, "Heat Map", build_mini_dataset(tmp_path / "mini"))
    _ensure_sidebar_layout(ctx).assign(0, 0, ["A01"])
    return ctx


def _open_heatmap_statistics(ctx):
    """Aggregation and Rep-set avg are on the Statistics page, built for the inspector when its row opens."""
    from tests._fold_change_page import open_row

    open_row(ctx, "Statistics")


def _heatmap_views(ctx):
    """Aggregation's options follow the active Property, and Empty cell's offer the grid's selected cell."""
    def prop(metric):
        def show():
            _open_heatmap_statistics(ctx)
            ctx.state.channel.active_metric = metric
            ctx.widgets.get("_heatmap_binder").refresh()
        return show

    def cell():
        _open_heatmap_statistics(ctx)
        ctx.widgets.get("_heatmap_layout_table").setCurrentCell(0, 0)
        ctx.widgets.get("_heatmap_binder").refresh()
    return [("mean intensity", prop("mean_intensity")), ("total intensity", prop("total_intensity")),
            ("a well selected in the grid", cell)]


def _barplot_page(qtbot, tmp_path):
    from domain.selections_format import make_selection
    from tests._minimal_shell import build_page
    from tests.fixtures.mini_dataset import build_mini_dataset

    ctx, _w, _f, _b = build_page(qtbot, "Bar Plots", build_mini_dataset(tmp_path / "mini"))
    wells = sorted(ctx.state.dataset.well_paths)[:2]
    ctx.state.selection.selections = [make_selection(name="Treated", wells=wells)]     # a set, so Pool can act
    from review.features.barplot.controller import ordered_bar_keys

    # The bar order, which the app's window installs (``runtime_app``) and the shell does not.
    ctx.runtime.barplot.current_keys = lambda: ordered_bar_keys(ctx)
    return ctx


def _barplot_views(ctx):
    """A custom order (so Reset order acts), significance on (so Bracket label does), Histogram (so Bins does)."""
    def show():
        # Pooling is on the Statistics page, built for the inspector when its row opens.
        from tests._fold_change_page import open_row

        open_row(ctx, "Statistics")
        ctx.state.plot.bar_order = ["A02", "A01"]
        ctx.state.plot.show_significance = True
        ctx.state.bar.histogram, ctx.state.bar.swarm, ctx.state.bar.violin = True, False, False
        ctx.state.plot.fc_control_mode, ctx.state.plot.fc_vs_control_on = "single", False
        ctx.widgets.get("_bar_binder").refresh()

    def violin():
        show()
        ctx.state.bar.histogram, ctx.state.bar.violin = False, True     # Smooth acts only on the violins
        ctx.widgets.get("_bar_binder").refresh()

    def per_sample():
        show()
        _per_sample_controls(ctx)
        ctx.widgets.get("_bar_binder").refresh()
    def no_sets():
        # No replicate set on the plate: the one state that offers Spread across FOVs (greyed while a set is active),
        # last because it empties the selections the other views rely on.
        show()
        ctx.state.selection.selections = []
        ctx.widgets.get("_bar_binder").refresh()
    return [("bars, significance on", show), ("violins", violin), ("per-sample controls", per_sample),
            ("no replicate sets", no_sets)]


def _spatial_page(qtbot, tmp_path):
    from tests._minimal_shell import build_page
    from tests.fixtures.mini_dataset import build_mini_dataset

    ctx, _w, _f, _b = build_page(qtbot, "Spatial", build_mini_dataset(tmp_path / "mini"))
    ctx.state.selection.selected_wells = {"A01", "A02"}
    return ctx


def _spatial_views(ctx):
    """Each level: Cell offers Level, Viz, Metric, Timepoint; Colony the method and Min. samples; Summary its two."""
    from review.features.spatial import controller as spc
    from review.features.spatial import state as sp

    def show(level):
        ctx.state.feature_slice("spatial").level = level
        spc.refresh_controls(ctx)
    return [(lvl, (lambda v=lvl: show(v))) for lvl in sp.LEVELS]


def _multivariate_page(qtbot, tmp_path):
    from tests._minimal_shell import build_page
    from tests.fixtures.mini_dataset import build_mini_dataset

    ctx, _w, _f, _b = build_page(qtbot, "Multivariate", build_mini_dataset(tmp_path / "mini"))
    return ctx


def _multivariate_views(ctx):
    """One view per mode, clustering hierarchical so Linkage is offered."""
    from review.features.multivariate import controller as mvc
    from review.features.multivariate import state as mv

    def show(mode):
        # Standardize and the column picker are on the Features page, built for the inspector when its row opens.
        from tests._fold_change_page import open_row

        open_row(ctx, "Features")
        st = ctx.state.feature_slice("multivariate")
        st.mode, st.cluster_method = mode, "hierarchical"
        mvc.refresh_controls(ctx)
    return [(m, (lambda x=m: show(x))) for m in mv.MODES]


def _merge_plates_page(qtbot, tmp_path):
    from datasets.merge_plates.controller import MergePlatesController
    return _datasets_page(MergePlatesController)(qtbot, tmp_path)


def _merge_plates_views(c):
    return [("idle", lambda: c.window.set_remap_enabled(False)), ("remap on", lambda: c.window.set_remap_enabled(True))]


def _subset_page(qtbot, tmp_path):
    from datasets.subset.controller import SubsetController
    return _datasets_page(SubsetController, on_open_in_review=lambda _p: None)(qtbot, tmp_path)


def _subset_views(c):
    return [("a new folder", lambda: c.window.set_in_place(False)), ("in place", lambda: c.window.set_in_place(True)),
            ("a new folder again", lambda: c.window.set_in_place(False))]


def _concatenate_page(qtbot, tmp_path):
    from datasets.concatenate.controller import ConcatenateController
    return _datasets_page(ConcatenateController)(qtbot, tmp_path)


def _concatenate_views(c):
    return [("idle", lambda: c.binder.refresh()), ("gap typed", lambda: c.window.set_gap_text("24h"))]


def _stats_page(qtbot, tmp_path):
    from review.domain import sample_variables as sv
    from tests._minimal_shell import build_page
    from tests.fixtures.mini_dataset import build_mini_dataset

    ctx, _w, _f, _b = build_page(qtbot, "Statistics", build_mini_dataset(tmp_path / "mini"))
    wells = ["A01", "A02", "B01", "B02"]

    def text(vid, name, vals):
        return sv.Variable(id=vid, name=name, kind=sv.TEXT, unit="",
                           values=tuple(sv.VariableValue(f"{vid}{i}", v, None) for i, v in enumerate(vals)))
    ctx.state.selection.variables = sv.VariableSet(
        variables=(text("cl", "Cell line", ("HeLa", "U2OS")), text("tr", "Treatment", ("DMSO", "Drug"))),
        assignments={"cl": dict(zip(wells, ("cl0", "cl0", "cl1", "cl1"))),
                     "tr": dict(zip(wells, ("tr0", "tr1", "tr0", "tr1")))})
    return ctx


def _stats_views(ctx):
    """One view per kind of picker a test offers."""
    from review.domain.batch_models import BarGroup
    from review.features.stats import controller as sc

    def show(test):
        def go():
            st = ctx.state.stats
            st.groups = [BarGroup("Ctrl", solo_wells=["A01", "A02"]), BarGroup("Drug", solo_wells=["B01", "B02"])]
            st.test = test
            sc.stats_refresh_group_list(ctx)
        return go
    return [("pairwise", show("Mann-Whitney U")), ("Dunnett", show("Dunnett (vs control group)")),
            ("paired", show("Paired t-test")), ("two-way", show("Two-way ANOVA"))]


def _smfish_page(qtbot, tmp_path):
    from review.features.smfish import tab_view
    from tests._minimal_shell import build_page
    from tests.fixtures.mini_dataset import build_mini_dataset

    ctx, _w, _f, _b = build_page(qtbot, "smFISH", build_mini_dataset(tmp_path / "mini", with_smfish=True))
    tab_view.smfish_sync_from_app(ctx)
    return ctx


def _smfish_views(ctx):
    def show():
        sm = ctx.state.smfish
        sm.channel_options = ["mcherry", "gfp"]
        sm.fov_options, sm.tp_options = ["1", "2"], ["0", "24"]
        sm.fov, sm.timepoint = "1", "0"
        ctx.widgets.get("_smfish_binder").refresh()
    return [("as loaded", show)]


def _shell_with(builder_path, layout="v"):
    """A Review page built by its own builder into a frame the minimal shell's window holds."""
    def build(qtbot, tmp_path):
        import importlib

        from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

        from tests._minimal_shell import load_dataset, minimal_shell
        from tests.fixtures.mini_dataset import build_mini_dataset

        module, name = builder_path.rsplit(".", 1)
        ctx, window = minimal_shell(qtbot)
        window._ctx, window._app_state, window._features = ctx, ctx.state, ctx.features
        load_dataset(ctx, build_mini_dataset(tmp_path / "mini"))
        frame = QWidget()
        (QVBoxLayout if layout == "v" else QHBoxLayout)(frame)
        # In the splitter the desk inspector docks beside (``app_shell_view``), so a page built for the inspector
        # (``inspector_panels.make_spec_panel``) can open.
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QSplitter

        split = QSplitter(Qt.Horizontal)
        split.addWidget(frame)
        window.setCentralWidget(split)
        window._h_pane = split
        getattr(importlib.import_module(module), name)(ctx, frame)
        window.resize(1400, 900)
        window.show()
        return ctx
    return build


def _with_stage_open(ctx):
    """The Segmentation page with each of its spec pages open in turn (Stage, Brightness, Colors): each holds only its
    own specs, so it is built for the inspector when its row is pressed (``inspector_panels.make_spec_panel``), as a user
    presses it."""
    def show(row, name):
        def open_it():
            from review.core import inspector_panels, inspector_service

            inspector_service.pop(ctx)
            assert inspector_panels.press(ctx.widgets.get(row)), f"the {name} page did not open"
        return open_it
    def side_views():
        # Follow selected cell is on the band and offered only while the side views are shown (the state the Side views
        # button sets; the walk puts it there and refreshes, with no stack to cut).
        ctx.state.review_image.side_views = True
        ctx.widgets.get("_review_image_binder").refresh()

    return [(f"{name} open", show(row, name)) for row, name in (
        ("_review_image_stage_btn", "Stage"), ("_review_lut_btn", "Brightness"), ("_review_colors_btn", "Colors"))
            ] + [("side views shown", side_views)]


def _as_built(name):
    return lambda ctx: [("as built", lambda: ctx.widgets.get(name).refresh())]


def _cell_browser_views(ctx):
    st = lambda: ctx.runtime.cell_browser.state                      # noqa: E731

    def put(cells):
        def show():
            st().cells, st().loaded = cells, 0
            ctx.widgets.get("_cell_browser_binder").refresh()
        return show
    def whole_volume():
        # A dataset measured as a whole volume offers Tiles show (the control's visible predicate reads only the z block), so the
        # walk writes the tile mode and checks every home shows it.
        ctx.state.dataset.pipeline_info["z"] = {"handling": "volume", "planes_total": 5}
        put(list(range(10)))()

    return [("nothing left", put([])), ("cells left", put(list(range(10)))), ("a whole volume", whole_volume)]


def _image_table_page(qtbot, tmp_path):
    from PySide6.QtWidgets import QVBoxLayout, QWidget

    from review.features.image_browser.image_table.tab_view import _build_style_panel
    from tests._minimal_shell import minimal_shell

    ctx, window = minimal_shell(qtbot)
    panel = QWidget()
    layout = QVBoxLayout(panel)
    window.setCentralWidget(panel)
    _build_style_panel(ctx, panel, layout)
    window.show()
    return ctx


def _playground_views(ctx):
    def show(method):
        from review.features.image_browser.playground.controls import STAGES

        st = ctx.state.playground
        st.source = STAGES[-1][0]                   # every correction stage on, so its parameters act
        st.background_method = method
        st.flatfield_mode = "empty_well" if method == "empty_well" else "none"
        ctx.widgets.get("_playground_binder").refresh()
    return [(m, (lambda x=m: show(x))) for m in ("robust_mesh", "fft_bandpass", "empty_well")]


def _sample_map_page(qtbot, tmp_path):
    from types import SimpleNamespace

    from PySide6.QtWidgets import QWidget

    from review.features.home.sample_map.tab_view import build_sample_map_subtab
    from tests.test_one_plate_on_the_sample_map import _ctx

    ctx = _ctx()
    frame = QWidget()
    qtbot.addWidget(frame)
    frame.resize(900, 700)
    build_sample_map_subtab(ctx, frame)
    frame.show()
    # The walk measures its window; the stub context's window is a namespace, so the frame stands in for it.
    return SimpleNamespace(**{**vars(ctx), "window": frame, "_frame": frame})


def _sample_map_views(ctx):
    from review.features.home.sample_map.controller import LAYERS, set_layer
    return [(layer, (lambda v=layer: set_layer(ctx, v))) for layer in LAYERS]


def _ome_page(qtbot, tmp_path):
    from datasets.ome_import.controller import OmeImportController
    return _datasets_page(OmeImportController, on_open_in_analyze=lambda *_a: None)(qtbot, tmp_path)


def _converter_views(c):
    """Idle, and with the grid typed in; the running state greys everything, with its reason."""
    def grid():
        c.window._put("rows", "2")
        c.window._put("cols", "3")
    return [("idle", lambda: c.binder.refresh()), ("grid typed", grid)]


def _ome_views(c):
    """The converter's views, and a single packed image, for which Frame order is offered."""
    def packed():
        c.window._state.frame_order_offered = True
        c.binder.refresh()
    return [*_converter_views(c), ("a single packed image", packed)]


def _czi_page(qtbot, tmp_path):
    from datasets.czi_import.controller import CziImportController
    return _datasets_page(CziImportController, on_open_in_analyze=lambda *_a: None,
                          on_add_to_queue=lambda *_a: None)(qtbot, tmp_path)


def _import_loose_page(qtbot, tmp_path):
    from datasets.import_loose.controller import ImportLooseController
    return _datasets_page(ImportLooseController, on_open_in_analyze=lambda *_a: None,
                          on_add_to_queue=lambda *_a: None)(qtbot, tmp_path)


def _import_loose_views(c):
    return [("a new folder", lambda: c.window.set_in_place(False)), ("in place", lambda: c.window.set_in_place(True)),
            ("a new folder again", lambda: c.window.set_in_place(False))]


def _job_queue_page(qtbot, tmp_path):
    from types import SimpleNamespace

    from datasets.job_queue.view import JobQueuePage

    page = JobQueuePage()
    qtbot.addWidget(page)
    page.resize(900, 700)
    page.show()
    return SimpleNamespace(window=page, binder=page._binder)


def _job_queue_views(c):
    from services.job_queue import JobState

    def summary():
        c.window.set_summary({JobState.PENDING: 1})
    return [("idle", lambda: c.binder.refresh()), ("one pending", summary),
            ("one running", lambda: c.window.set_job_running(1))]


def _saved_cells_page(qtbot, tmp_path):
    from PySide6.QtWidgets import QWidget

    from review.core.cell_sets import add_set
    from review.features.saved_cells.tab_view import build_saved_cells_tab
    from tests._minimal_shell import load_dataset, minimal_shell
    from tests.fixtures.mini_dataset import build_mini_dataset
    from tests.test_saved_cells_page import _CELLS

    ctx, window = minimal_shell(qtbot)
    window._ctx, window._app_state, window._features = ctx, ctx.state, ctx.features
    data = build_mini_dataset(tmp_path / "mini", with_shape=True)
    load_dataset(ctx, data)
    ctx.state.dataset.data_dir = data
    add_set(ctx, _CELLS, source="lasso")
    host = QWidget(window)
    window.setCentralWidget(host)
    build_saved_cells_tab(ctx, host)
    window.show()
    return ctx


def _saved_cells_views(ctx):
    page = ctx.widgets.get("_saved_cells_page")

    def selected():
        page.sets.selectRow(0)
        page._binder.refresh()
    return [("a set selected", selected)]


#: Modules defining ``SPECS`` that the walk does not build, each with why — an exemption is a row with a reason.
def _dialog(make):
    """A dialog of specs on a :class:`ui.dialog_store.DialogState`: the walk is handed the dialog as the window and
    its body's binder (each foot is ``render_foot``'s, held by ``dialog_primary_is_default``)."""
    from types import SimpleNamespace

    def build(qtbot, tmp_path):
        dialog = make()
        qtbot.addWidget(dialog)
        dialog.show()
        return SimpleNamespace(window=dialog, binder=dialog.binder)
    return build


def _view_3d_window(qtbot, tmp_path):
    """The 3-D view's window, built on a minimal shell's real state with its view page showing and two channels offered. No
    canvas is built (no graphics check has passed), and a channel change is recorded rather than read: the walk measures the
    controls, and ``tests/test_view_3d_window_reads.py`` drives what each one reads through the real Segmentation page."""
    from types import SimpleNamespace

    from review.features.view_3d.window_view import VIEW, View3dWindow
    from tests._minimal_shell import minimal_shell

    ctx, _shell = minimal_shell(qtbot)
    win = View3dWindow(None, ctx, on_check=lambda _ctx: None, on_pick=lambda _ctx, _nid: None,
                       on_channel=lambda _ctx, _name: None, on_stage=lambda _ctx: None)
    qtbot.addWidget(win)
    win.set_channels(["gfp", "mcherry"], "gfp")
    win.pages.setCurrentIndex(VIEW)
    win.show()
    return SimpleNamespace(window=win, binder=win.binder)


class _Fit:
    """One analysis the Copy dialog offers, as ``review.core.recipe`` describes it."""

    def __init__(self, key, title, status):
        self.key, self.title, self.status = key, title, status

    def describe(self):
        return f"{self.title}: {self.status}"


def _copy_analysis_page(qtbot, tmp_path):
    from review.core.recipe_view import CopyAnalysisDialog

    return _dialog(lambda: CopyAnalysisDialog([_Fit("gating", "Gating", "clean"), _Fit("ratios", "Ratios", "clean"),
                                               _Fit("plots", "Plots", "clean")], "plateA"))(qtbot, tmp_path)


def _reset_analysis_page(qtbot, tmp_path):
    from review.core.reset_scopes_view import ResetAnalysisDialog

    return _dialog(ResetAnalysisDialog)(qtbot, tmp_path)


def _image_table_output_page(qtbot, tmp_path):
    """The Image Table's Output row, built by its real builder in a bare shell."""
    from PySide6.QtWidgets import QVBoxLayout, QWidget

    from review.features.image_browser.image_table._output_controls import build_output_row
    from tests._minimal_shell import minimal_shell

    ctx, window = minimal_shell(qtbot)
    panel = QWidget()
    layout = QVBoxLayout(panel)
    window.setCentralWidget(panel)
    layout.addWidget(build_output_row(ctx, panel, has_ffmpeg=True))
    window.show()
    return ctx


def _image_table_output_views(ctx):
    """Table shows the switch alone; Movie shows its four settings beside it."""
    def put(mode):
        def show():
            ctx.state.image_table.output = mode
            ctx.widgets.get("_image_table_output_binder").refresh()
        return show
    return [("table", put("table")), ("movie", put("movie"))]


def _as_shown(c):
    """A dialog has one state, the one it opens in."""
    return [("as shown", lambda: None)]


#: ``module -> {spec id: reason}``: specs of a walked page that no view of the walk can offer, each with the test that
#: drives it instead. A reason per spec, never a module-wide pass: the rest of the page is still walked.
NOT_OFFERED_BY_THE_WALK = {
    # The Distances choice is shown only on a whole-volume dataset; the walk's mini dataset is 2-D.
    "review.features.spatial.controls": {
        "distances": "offered only on a whole-volume dataset, which the walk's mini dataset is not; "
                     "tests/test_zstack_spatial3d.py flips it through the real Spatial page and reads the numbers, the "
                     "figure's note and the summary it changes, and checks when it is hidden or disabled with its reason",
    },
    # The Playground's Side views box and its mode are offered only when the shown frame is a stack; the walk's mini
    # dataset is 2-D.
    "review.features.image_browser.playground.controls": {
        spec_id: "offered only on a frame that is a Z stack, which the walk's mini dataset has not; "
                 "tests/test_zstack_playground_side_views.py ticks the box and chooses the mode through the real page "
                 "and reads the strips they draw, and checks the box hidden on a 2-D frame"
        for spec_id in ("side_views", "side_mode")
    },
    "review.features.scatter.controls": {
        spec_id: "offered only under Observations: Nanowells on a dataset with a nanowell run, which the walk's mini "
                 "dataset has not; tests/test_scatter_nanowells_subset_baseline_and_click.py and "
                 "tests/test_scatter_draws_nanowell_observations.py drive it through the real page"
        for spec_id in ("nw_x", "nw_y", "nw_subset", "nw_baseline",
                        "agg_nw_x", "agg_nw_y", "agg_nw_subset", "agg_nw_baseline")
    },
    # The "Z stacks" row is shown only once the chosen source holds Z stacks; the walk's
    # sources are flat, so the row is never offered to it. tests/test_zstack_converter_form.py drives it through
    # the real ND2, CZI and OME-TIFF pages with stacked sources, and checks its value reaches the conversion.
    "datasets.core.packed_form": {
        "packed_z_import": "offered only for a source holding Z stacks, which the walk's flat sources are not; "
                           "tests/test_zstack_converter_form.py drives it through the real ND2 and CZI pages",
        "packed_z_stride": "the Keep every nth Z-plane box, offered only for a source holding Z stacks; "
                           "tests/test_zstack_plane_picker.py sets it through the real ND2 and CZI pages and reads "
                           "the indices it sends, restores it and keeps it in a queued job",
    },
    "datasets.ome_import.controls": {
        "ome_z_import": "offered only for a source holding Z stacks, which the walk's flat sources are not; "
                        "tests/test_zstack_converter_form.py drives it through the real OME-TIFF page",
        "ome_z_stride": "the Keep every nth Z-plane box, offered only for a source holding Z stacks; "
                        "tests/test_zstack_plane_picker.py sets it through the real OME-TIFF page and reads the "
                        "indices it sends, restores it and keeps it in a queued job",
    },
}


WALK_EXEMPT = {
    "analyze.agent_form": "the Analyze form without its window: its one spec made here is the pairing the form's *Pair "
                          "blanks…* window makes, for an agent and on no page; tests/test_agent_run_every_setting.py sets it",
    "analyze.tracking_env_controls": "the Local tracking dialog, a window of its own; tests/test_tracking_env_dialog.py "
                                     "presses each of its buttons and types in its field through the real dialog",
    "analyze.tracking_controls": "the Analyze form's Track cells card, whose one spec built here is the Set up local "
                                 "tracking button; tests/test_tracking_local_card.py "
                                 "(test_the_setup_button_opens_the_dialog) presses it through the real AnalyzeTab",
    "review.features.agent._settings_extra": "what a person sets with a gesture or a hand-built widget, described for an "
                                             "agent and on no page; tests/test_agent_settings_app.py sets each",
    "review.features.nanowell._agent_page": "Exclude wells as a list, which the page gives as a button for the one well "
                                            "shown; tests/test_agent_nanowell_settings.py sets it against that button",
    "review.features.image_browser.playground._agent_page": "the page's color map, which it gives as a picker of its own, "
                                                            "described for an agent and on no page; "
                                                            "tests/test_agent_try_segmentation.py sets it",
    "review.features.agent._quality_page": "the quality filters the Cell Gating panel builds by hand, described for an agent "
                                           "and on no page; tests/test_agent_quality_rules.py sets each",
    "review.features.heatmap.labels_view": "text specs generated per opening, one per row and column of the grid, on "
                                           "the Heat Map binder; tests/test_heatmap_labels_page.py presses the real "
                                           "Labels row and checks each field's value, rename, restore and rebuild",
    "review.features.home.cell_gating.controls": "three action specs (Jump to the CDFs, Optimize ON cutoff…, "
                                                 "Auto-threshold with its busy label), on a page only a full app "
                                                 "builds; tests/test_cell_gating_controls_are_specs.py (slow lane) "
                                                 "presses each through the real page",
    "review.features.qc.controls": "the QC gate's specs are built per panel by specs(), their field widths read from "
                                   "the theme at build time; tests/test_qc_gate_controls_are_specs.py drives each "
                                   "through the real build_qc_gate_controls",
    "review.features.home.controls": "two action specs (Reload, Check this dataset now) and no value; "
                                     "tests/test_home_controls_are_specs.py presses both through the real Overview",
    "review.features.home.ratios.controls": "two action specs and no value; tests/test_ratios_controls_are_specs.py "
                                            "holds Remove selected's reason through the real panel",
    "review.features.tracking.viewer_view": "the track viewer's Image channel and Image source specs are built "
                                            "unbound, their values held by the viewer, which appears only once a "
                                            "track is focused; tests/test_tracking_viewer.py drives each through "
                                            "set_focus and the real viewer (choices)",
    "review.core.brightness_row": "the two display-range specs of an inspector viewer's brightness row are built "
                                  "unbound, their values told to the row by its viewer; "
                                  "tests/test_brightness_row.py types into both with real keys",
    "review.features.cell_inspector.controls": "the inspector card's Channel and Show neighbours, built with the card, "
                                               "which appears on the Detail tab only once a cell is inspected; "
                                               "tests/test_cell_inspector_app.py chooses a channel through the real "
                                               "combo (the cell is read again in it) and turns the switch on and off "
                                               "(the neighbours are meshed, drawn and hidden), and a restore checks "
                                               "the switch shows the saved value",
    "review.features.tracking._film_side_view": "the film's Side views box and mode, rendered into the track viewer's "
                                                "film section, which appears only once a track of a whole-volume run is "
                                                "focused; tests/test_zstack_tracking_film_side_views.py ticks the box and "
                                                "picks the mode through the real viewer and checks TrackingState and the figure",
    "review.features.tracking.editor_frame_bar_view": "one switch spec (Auto-advance after link) in the track "
                                                      "editor's own window, not a Review page, so no page walk "
                                                      "reaches it; tests/test_tracking_editor_header.py presses it "
                                                      "through the real editor and checks the Link tool advances",
    "analyze.z_stack_controls": "the Analyze form's Z stack card (Measure on, Plane, Planes, every nth plane), shown "
                                "only once the input scan finds stacks, which no page walk's dataset has; "
                                "tests/test_zstack_card.py drives each row through the real AnalyzeTab on a stack "
                                "input and reads the flags, the readout, the restore notes and the reasons it greys",
    "review.core.z_bar_view": "one choice spec (Show) on the Z bar, which sits under three single-frame viewers and is "
                              "built with each, not by a page walk; tests/test_zstack_bar.py chooses each entry "
                              "through the real bar and reads the shared view and the slider it leaves",
    "review.features.review_csv.controls": "two action specs and no value; "
                                           "tests/test_review_csv_controls_are_specs.py presses both",
    "review.features.saved_plots.controls": "one action spec (Clear all) and no value; "
                                            "tests/test_saved_plots_controls_are_specs.py holds its reason",
    "review.features.batch_export.controls": "one module, five panels: the Output, Plot and fold-change rows of the "
                                             "line, bar, scatter (cells and aggregate), response and nanowell "
                                             "panels, each panel with its own binder (panel._cmd_binder) and its "
                                             "own rows, so no single built page offers every spec and the walk's "
                                             "'every spec rendered' check cannot hold for one of them; its text "
                                             "specs hold folders, limits and cuts with no number to step, which "
                                             "the walk's value chooser has no sample for. Each panel's rows are "
                                             "driven through the real panel, writing state and reading it back "
                                             "(and the greying reasons asserted), by "
                                             "tests/test_batch_export_controls_are_specs.py, "
                                             "test_batch_export_nanowell_mode.py and "
                                             "test_batch_export_bar_histogram.py",
    "review.core.fold_change_specs": "the Fold change controls (Control, Baseline, operators, Order, render, "
                                     "per-sample row), held by the binders of the pages that carry the panel; Bar's "
                                     "lent page is built with the page, so its walk reaches them, while Line's and "
                                     "Response's are built for the inspector when the row is pressed; "
                                     "tests/test_fold_change_specs.py drives them through the real installer",
    "review.features.barplot.ratio_baseline_view": "the Bar tab's Then relative to row (variable, value, within each), "
                                                   "on the Fold change page that is built for the inspector when its "
                                                   "row opens; tests/test_bar_relative_to_control.py and "
                                                   "tests/test_bar_relative_to_in_the_tab.py drive each through the "
                                                   "real row, and tests/test_barplot_controls_are_specs.py holds that "
                                                   "the page renders every spec once",
    "review.core.decoration_specs": "Colour by, Split by and Then by, shared by the Plotting band's Color & split page "
                                    "and the Nanowells page's own, each built for the inspector when its row is pressed; "
                                    "tests/test_decoration_specs.py drives them through the real rows",
    "ui.shell_controls": "the window's own chrome (the title bar's mode bar, presentation toggle, Refresh, Help and "
                         "remote-node indicator; the rail's section list; the phone strip), each a custom widget "
                         "adopted into its spec on the shell binder, in a window only a full app builds; "
                         "tests/test_the_shell_controls_are_specs.py (slow lane) drives each through the real window",
    "review.core.statistics_specs": "the SEM / SD choice and the per-FOV switch, held by the binders of the pages that "
                                    "carry a Statistics row (Bar and Heat Map, whose kept Statistics page is built with "
                                    "the page, so those pages' walks reach them; Line, Response and the aggregate "
                                    "Scatter build theirs for the inspector when the row is pressed) and by Batch "
                                    "Export's Plot form; tests/test_the_statistics_controls_are_specs.py and "
                                    "tests/test_data_controls_are_not_on_display.py drive them through the real "
                                    "pages and the real rows, across pages",
    "review.features.home.variables.controls": "the Variables layer's definition rail, on a stub context the Sample Map "
                                               "walk does not build a variable into; "
                                               "tests/test_sample_map_controls_are_specs.py and "
                                               "tests/test_variables_tab.py drive every one through the real tab",
    "review.features.nanowell.qc_view": "the QC view's Problem choice (a choice spec), on a page built when its row is "
                                        "pressed; tests/test_nanowell_qc_view.py presses the row and drives the choice "
                                        "through the real page",
    "review.features.preview._frame_scope_controls": "the frame-scope popover's three pickers and two commands (Delete scope "
                                                    "and Crop scope), in the pages the Segmentation band's rows build; "
                                                    "tests/test_delete_scope_view.py and test_crop_scope_view.py drive "
                                                    "each through the real popover",
    "review.features.image_browser.image_table._cell_controls": "the Cell page's Row, Column and four value lists, on a "
                                                               "page built when its row is pressed; "
                                                               "tests/test_image_table_cell_page.py presses the row "
                                                               "(and the right-click shortcut) through the real Image "
                                                               "Table and drives each list",
    "review.features.nanowell.display_range_view": "the Display range page's one adopted range page, built when its row is "
                                                   "pressed; tests/test_nanowell_display_range.py presses the row and "
                                                   "drives the page's fields and Auto",
    "review.features.nanowell._subset_controls": "the Subset editor's match, Saved list, name box and Save / Rename / Delete "
                                                 "over the editor's draft; tests/test_nanowell_saved_subsets.py "
                                                 "drives each through the real editor and holds Save's tooltip",
    "review.features.nanowell._layers_controls": "the Array Layers page's check boxes and preset buttons, in the "
                                                 "page its Layers row builds; tests/test_nanowell_page_array_layers.py "
                                                 "and test_nanowell_array_controls.py drive each through its real "
                                                 "widget (the row's registry names)",
    "review.features.nanowell._section_controls": "its specs are the Nanowells page's, joined to "
                                                 "review.features.nanowell.controls.SPECS and walked there",
    "analyze.dialog_controls": "the remote dialogs' specs (G1-G7), each dialog driven through its real window, its "
                               "primary the default and its reasons asserted, by "
                               "tests/test_remote_dialogs_controls_are_specs.py in the remote lane",
    "analyze.bg_map_controls": "the Background map (G8): its Pair blanks… button is on the Analyze form, which is "
                               "mid-conversion and not yet walked, and its editor window's mode, foot and Undo's reason "
                               "are driven through the real AnalyzeTab and window by "
                               "tests/test_bg_map_and_curve_windows_are_specs.py",
    "analyze.form_controls": "the Analyze form is mid-conversion (rows A1-A8); tests/test_analyze_form_controls_are_specs.py "
                             "drives the converted cards through the real AnalyzeTab until the form joins the walk",
    "analyze.qc_controls": "the Analyze form's Image correction and Measurements & filters boxes (A5), on a form that is "
                           "mid-conversion and not yet walked; tests/test_analyze_qc_controls_are_specs.py drives "
                           "every one through the real AnalyzeTab, in both directions (a box set from code reaches "
                           "the state, the state written through the binder reaches the box), and holds the rows "
                           "each correction method offers, the Background well's reason and the focus cut's note",
    "analyze.advanced_controls": "the Analyze form's Advanced, Run scope, Auto-threshold and run-time detection boxes (A6), "
                                 "on a form that is mid-conversion and not yet walked; "
                                 "tests/test_analyze_advanced_controls_are_specs.py drives every one through the real "
                                 "AnalyzeTab, in both directions, and holds the Auto-threshold rows' rules, the "
                                 "schema picker's greying and the scratch Browse…",
    "analyze.nanowell_controls": "the Analyze form's Nanowells section (A4), on a form that is mid-conversion and not yet "
                                 "walked, in the Nanowells feature's files; "
                                 "tests/test_nanowell_form_controls_are_specs.py drives every one through the real "
                                 "AnalyzeTab in both directions and holds the mode, the greying and the cell diameter's "
                                 "reason",
    "ui.dialog_checklist": "the checkbox specs a checklist dialog makes for each of its scopes; walked through the "
                           "dialogs that use it, review.core.recipe_view and review.core.reset_scopes_view",
    "ui.dataset_tools": "one action spec per tool and no value; tests/test_review_dialogs_are_specs.py presses one "
                        "and holds that none is the default",
    "ui.mcp_window.controls": "the MCP window, whose controls follow files that other programs write; tests/test_mcp_window.py presses "
                              "every button and makes every choice, and reads the files back",
    "ui.local_storage_view": "its area checkboxes are built after an asynchronous survey of the disk; "
                             "tests/test_review_dialogs_are_specs.py waits for it and drives a tick into the state",
    "review.features.home.cell_gating.optimizer_view": "a window only a full app opens (its test uses loaded_app); "
                                                       "tests/test_review_dialogs_are_specs.py types into its fields "
                                                       "and holds that Optimize is the default",
    "review.features.image_browser.playground.nanowell_view": "one action spec (Copy settings) and no value; "
                                                              "tests/test_review_dialogs_are_specs.py holds its reason "
                                                              "and presses it",
    "review.core.plotting_band": "the Plotting band's Channel and Property, on the band every plot page shares, which "
                                 "only a full app builds; tests/test_plotting_band_controls_are_specs.py (slow lane) "
                                 "drives both through the real band",
    "review.features.home.groups.controller": "the New replicate set dialog's name and foot, on a dialog driven by "
                                              "a plate; tests/test_group_names_from_variables.py drives its real "
                                              "closures and presses Create",
    "review.features.home.groups.controls": "Quick replicates, on the Groups tab whose builder needs a sample map "
                                            "context; tests/test_review_dialogs_are_specs.py drives two settings into "
                                            "the session state and holds Apply as the primary",
    "review.features.export.controls": "the Properties sidebar is built once per figure, not once per page, and a "
                                       "spec it does not offer a figure is never rendered (Show gates is the per-cell "
                                       "scatter's alone, the colour segment three tabs' own); "
                                       "tests/test_export_style_controls_are_specs.py builds the real sidebar on the "
                                       "Bar, Line, Response and scatter figures and drives each control through its "
                                       "widget, then writes the state elsewhere and checks the widget shows it",
    "review.features.export._pref_controls": "the Properties sidebar's figure-style preferences, one set per figure and "
                                            "each offered by the figure's style facets; "
                                            "tests/test_export_style_controls_are_specs.py drives one control of each "
                                            "section through the real sidebar for \"All\" and for one axis, and "
                                            "tests/test_properties_control_contract.py measures every bound key",
    "review.features.home.triage.controls": "six action specs and no value, each offered by the selected findings; "
                                            "tests/test_triage_controls_are_specs.py drives every one through the real "
                                            "page",
}


#: ``module defining SPECS -> (build, views, binder_of[, quiet])``; *quiet*, given a ``monkeypatch``, silences what
#: a page's writes set off that the walk does not measure (a figure's redraw).
SPEC_PAGES = {
    "review.core.recipe_view": (_copy_analysis_page, _as_shown, lambda c: c.binder),
    "review.core.reset_scopes_view": (_reset_analysis_page, _as_shown, lambda c: c.binder),
    "review.features.image_browser.image_table._output_controls": (
        _image_table_output_page, _image_table_output_views,
        lambda ctx: ctx.widgets.get("_image_table_output_binder")),
    "review.features.nanowell.controls": (_nanowell_page, _nanowell_views, _nanowell_binder, _nanowell_quiet),
    "review.features.tracking.controls": (_tracking_page, _tracking_views,
                                          lambda ctx: ctx.widgets.get("_tr_binder"), _tracking_quiet),
    "review.features.distribution.controls": (_distribution_page, _distribution_views,
                                              lambda ctx: ctx.widgets.get("_distribution_binder")),
    "review.features.scatter.controls": (_scatter_page, _scatter_views,
                                         lambda ctx: ctx.widgets.get("_scatter_binder")),
    "review.features.response.controls": (_response_page, _response_views,
                                          lambda ctx: ctx.widgets.get("_response_binder")),
    "review.features.heatmap.controls": (_heatmap_page, _heatmap_views,
                                         lambda ctx: ctx.widgets.get("_heatmap_binder")),
    "review.features.barplot.controls": (_barplot_page, _barplot_views,
                                         lambda ctx: ctx.widgets.get("_bar_binder")),
    "review.features.spatial.controls": (_spatial_page, _spatial_views, lambda ctx: ctx.widgets.get("_sp_binder")),
    "review.features.multivariate.controls": (_multivariate_page, _multivariate_views,
                                              lambda ctx: ctx.widgets.get("_mv_binder")),
    "review.features.stats.controls": (_stats_page, _stats_views, lambda ctx: ctx.widgets.get("_stats_binder")),
    "review.features.smfish.controls": (_smfish_page, _smfish_views, lambda ctx: ctx.widgets.get("_smfish_binder")),
    "review.features.preview.controls": (_shell_with("review.features.preview.panel_view.build_review_image_panel"),
                                         _with_stage_open, lambda ctx: ctx.widgets.get("_review_image_binder")),
    "review.features.image_browser.cell_browser.controls": (
        _shell_with("review.features.image_browser.cell_browser.tab_view.build_cell_browser_tab", "h"),
        _cell_browser_views, lambda ctx: ctx.widgets.get("_cell_browser_binder")),
    "review.features.image_browser.image_table.controls": (_image_table_page, _as_built("_image_table_binder"),
                                                           lambda ctx: ctx.widgets.get("_image_table_binder")),
    "review.features.image_browser.playground.controls": (
        _shell_with("review.features.image_browser.playground.tab_view.build_playground_tab", "h"),
        _playground_views, lambda ctx: ctx.widgets.get("_playground_binder")),
    "datasets.merge_plates.controls": (_merge_plates_page, _merge_plates_views, lambda c: c.binder),
    "datasets.subset.controls": (_subset_page, _subset_views, lambda c: c.binder),
    "datasets.concatenate.controls": (_concatenate_page, _concatenate_views, lambda c: c.binder),
    "review.features.home.sample_map.controls": (_sample_map_page, _sample_map_views,
                                                 lambda ctx: ctx.widgets.get_or_none("_sample_map_binder")),
    "datasets.ome_import.controls": (_ome_page, _ome_views, lambda c: c.binder),
    # CZI's and ND2's forms are this one module's specs; the walk builds CZI's page, and ND2's is held by
    # tests/test_packed_converter_controls_are_specs.py, parametrised over both.
    "datasets.core.packed_form": (_czi_page, _converter_views, lambda c: c.binder),
    "datasets.import_loose.controls": (_import_loose_page, _import_loose_views, lambda c: c.binder),
    "datasets.job_queue.controls": (_job_queue_page, _job_queue_views, lambda c: c.binder),
    "review.features.saved_cells.controls": (_saved_cells_page, _saved_cells_views,
                                             lambda ctx: ctx.widgets.get("_saved_cells_page")._binder),
    "datasets.watch_folder.controls": (_watch_folder_page, _watch_folder_views, lambda c: c.binder),
    "datasets.validate.controls": (_validate_page, _validate_views, lambda c: c.binder),
    "review.features.view_3d.controls": (_view_3d_window, _as_shown, lambda c: c.binder),
}


def _drop_the_entries_of_a_feature_that_is_not_in_the_build(prefix: str, *tables: dict) -> None:
    """A build that deleted a feature has none of its spec modules, and the guards that hold these tables against the
    modules on disk would then name them as 'listed but gone'. Only an entry under *prefix* of a package that is absent
    is dropped; with the package present nothing changes (row J14)."""
    from importlib.util import find_spec

    if find_spec(prefix.rstrip(".")) is not None:
        return
    for table in tables:
        for key in [k for k in table if k.startswith(prefix)]:
            del table[key]


_drop_the_entries_of_a_feature_that_is_not_in_the_build("review.features.tracking.", SPEC_PAGES, WALK_EXEMPT)
_drop_the_entries_of_a_feature_that_is_not_in_the_build("analyze.tracking_controls", WALK_EXEMPT)
_drop_the_entries_of_a_feature_that_is_not_in_the_build("analyze.tracking_env_controls", WALK_EXEMPT)
_drop_the_entries_of_a_feature_that_is_not_in_the_build("review.features.view_3d.", SPEC_PAGES, WALK_EXEMPT)
_drop_the_entries_of_a_feature_that_is_not_in_the_build("review.features.cell_inspector.", SPEC_PAGES, WALK_EXEMPT)
