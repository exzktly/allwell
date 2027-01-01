"""Batch Export's violins, beeswarms and histograms are the Bar Plots tab's under every fold-change setting.

The tab is built by its real builder and Batch Export draws the same groups from the same settings. What is compared is
what each mean panel drew: every mark's y values, its title and its axis label. The beeswarm's dots are also worked out
here from the plate's own cells.
"""
from __future__ import annotations

import numpy as np
import pytest
from matplotlib.collections import PathCollection

from domain.selections_format import make_selection
from review.domain.batch_models import BarGroup, ReplicateSet
from review.domain.control_ref import ControlRef
from review.features.barplot.controller import ordered_bar_keys
from review.features.barplot.controller import redraw_bars
from tests._minimal_shell import build_page
from tests.test_the_older_fold_change_faults import CUT, _plate, _values
from review.features.batch_export._run import read_export_column

CTL, SET, SOLO = ["A01", "B02"], ["A02"], ["B01"]


def _rule(well, t, fov, cell):
    """Every well its own values at every timepoint, one OFF cell each, so no two settings draw alike."""
    if cell == 6:
        return 8
    return {"A01": 40 + t // 4, "B02": 52 + t // 6, "A02": 60 + t, "B01": 75 + t // 2}[well] + 3 * cell + fov


def _page(qtbot, tmp_path, groups, wells, rule=_rule, **settings):
    plate = _plate(tmp_path / "plate", rule)
    ctx = build_page(qtbot, "Bar Plots", plate)[0]
    ctx.state.cell_gating.thresh_frac_on["gfp"] = CUT
    ctx.state.selection.selections = [make_selection(name=n, wells=w) for n, w in groups]
    ctx.state.selection.selected_wells = set(wells)
    ctx.runtime.barplot.current_keys = lambda: ordered_bar_keys(ctx)
    ctx.runtime.barplot.well_display_label = lambda well: well
    ctx.state.bar.tp_selections = {"48": True}
    for name, value in settings.items():
        setattr(ctx.state.plot, name, value)
    return ctx, plate


def _shape(ctx, shape: str) -> None:
    bar = ctx.state.bar
    bar.violin, bar.swarm, bar.histogram = shape == "violin", shape == "beeswarm", shape == "histogram"


def _marks(ax) -> list:
    """The y values of every mark on *ax*, mark by mark."""
    out = []
    for c in ax.collections:
        if isinstance(c, PathCollection):   # dots: where they are, not the marker's own outline
            out.append(np.asarray(c.get_offsets(), dtype=float)[:, 1])
        else:
            out += [p.vertices[:, 1] for p in c.get_paths()]
    out += [np.asarray(line.get_ydata(), dtype=float) for line in ax.lines]
    out += [np.array([p.get_y(), p.get_y() + p.get_height()]) for p in ax.patches]
    return sorted((np.round(np.sort(y), 9).tolist() for y in out if len(y)), key=str)


def _drawn_on_the_tab(ctx):
    redraw_bars(ctx)
    ax = ctx.widgets.get_or_none("_ax_bar_mean")
    return _marks(ax), " ".join(ax.get_title().split()), " ".join(ax.get_ylabel().split())


def _exported(ctx, monkeypatch, group, shape: str):
    from review.features.batch_export import BarBatchExportPanel

    panel = BarBatchExportPanel(ctx, None, use_sidebar_groups=False)
    monkeypatch.setattr(panel, "_export_val_col_for", lambda _cb: "gfp_mean_intensity")
    with panel._app_val_col_scope("gfp_mean_intensity"):
        figure = panel._render_bar_group_figure(
            group, [48.0], ["48"], CUT, ctx.state.plot.use_sem, "SEM", fc_state=panel._fc_state(),
            display_mode=shape, violin_bw=ctx.state.bar.violin_smooth / 100.0, column=read_export_column(panel, "_bar_channel_cb"))
    ax = figure.axes[0]
    return _marks(ax), " ".join(ax.get_title().split()), " ".join(ax.get_ylabel().split())


SHAPES = ["violin", "beeswarm", "histogram"]
#: (vs control, vs baseline, control's operation, baseline's operation, order)
SETTINGS = [(False, False, "ratio", "ratio", "ctrl_first"), (True, False, "ratio", "ratio", "ctrl_first"),
            (True, False, "subtract", "ratio", "ctrl_first"), (False, True, "ratio", "ratio", "ctrl_first"),
            (False, True, "ratio", "subtract", "ctrl_first")]
SETTINGS += [(True, True, c, b, o) for c in ("ratio", "subtract") for b in ("ratio", "subtract")
             for o in ("ctrl_first", "t0_first")]


@pytest.mark.parametrize("grouped", [True, False], ids=["sets", "wells"])
@pytest.mark.parametrize("shape", SHAPES)
def test_the_exported_cells_are_the_tabs_cells_under_every_setting(qtbot, tmp_path, monkeypatch, shape, grouped):
    groups = (("set", SET), ("solo", SOLO)) if grouped else ()
    ctx, _plate_dir = _page(qtbot, tmp_path, groups, SET + SOLO, fc_control=ControlRef.for_well("A01"),
                            fc_baseline_tp="24")
    group = BarGroup("g", members=[ReplicateSet(n, w) for n, w in groups], solo_wells=[] if grouped else SET + SOLO)
    _shape(ctx, shape)
    seen = []
    for on_control, on_base, op_ctrl, op_t0, order in SETTINGS:
        plot = ctx.state.plot
        plot.fc_vs_control_on, plot.fc_vs_t0_on = on_control, on_base
        plot.fc_op_ctrl, plot.fc_op_t0, plot.fc_order = op_ctrl, op_t0, order
        tab, exported = _drawn_on_the_tab(ctx), _exported(ctx, monkeypatch, group, shape)
        where = (on_control, on_base, op_ctrl, op_t0, order)
        assert exported[0] == tab[0] and tab[0], where
        assert exported[1:] == tab[1:], where
        assert ("fold change" in exported[1]) == (on_control or on_base), where
        seen.append(str(tab[0]))
    assert len(set(seen)) >= 9, "the settings must draw different figures for equality to mean anything"


@pytest.mark.parametrize("op_ctrl", ["ratio", "subtract"])
def test_the_exported_dots_are_the_cells_over_the_control(qtbot, tmp_path, monkeypatch, op_ctrl):
    ctx, plate = _page(qtbot, tmp_path, (), SET, fc_control=ControlRef.for_well("A01"), fc_vs_control_on=True,
                       fc_op_ctrl=op_ctrl)
    marks = _exported(ctx, monkeypatch, BarGroup("g", solo_wells=SET), "beeswarm")[0]
    control = np.mean([v for v in _values(plate, "A01", 48) if v > CUT])
    cells = np.array([v for v in _values(plate, "A02", 48) if v > CUT])
    want = np.round(np.sort(cells / control if op_ctrl == "ratio" else cells - control), 9).tolist()
    assert want in marks


@pytest.mark.parametrize("shape", SHAPES)
def test_a_control_set_of_another_group_still_scales_the_exported_cells(qtbot, tmp_path, monkeypatch, shape):
    ctx, _plate_dir = _page(qtbot, tmp_path, (("ctl", CTL), ("set", SET)), CTL + SET,
                            fc_control=ControlRef.for_replicate_set("ctl"), fc_vs_control_on=True, fc_vs_t0_on=True)
    _shape(ctx, shape)
    both = BarGroup("g", members=[ReplicateSet("ctl", CTL), ReplicateSet("set", SET)])
    assert _exported(ctx, monkeypatch, both, shape)[0] == _drawn_on_the_tab(ctx)[0]
    alone = _exported(ctx, monkeypatch, BarGroup("g", members=[ReplicateSet("set", SET)]), shape)[0]
    ctx.state.selection.selections = [make_selection(name="ctl", wells=CTL), make_selection(name="set", wells=SET)]
    ctx.state.selection.selections[0]["hidden"] = True
    assert alone == _drawn_on_the_tab(ctx)[0] and alone


@pytest.mark.parametrize("render", ["self", "hidden"])
@pytest.mark.parametrize("shape", SHAPES)
def test_per_sample_controls_and_a_hidden_control_are_the_tabs(qtbot, tmp_path, monkeypatch, shape, render):
    ctx, _plate_dir = _page(
        qtbot, tmp_path, (("ctl", CTL), ("set", SET), ("solo", SOLO)), CTL + SET + SOLO, fc_vs_control_on=True,
        fc_control_mode="per_member", fc_control_render=render,
        fc_control_map={"set": ControlRef.for_replicate_set("ctl"), "solo": ControlRef.for_well("A02"),
                        "ctl": ControlRef.for_replicate_set("ctl")})
    _shape(ctx, shape)
    group = BarGroup("g", members=[ReplicateSet("ctl", CTL), ReplicateSet("set", SET), ReplicateSet("solo", SOLO)])
    tab, exported = _drawn_on_the_tab(ctx), _exported(ctx, monkeypatch, group, shape)
    assert exported[0] == tab[0] and tab[0]
    assert exported[1:] == tab[1:]


def test_a_column_with_no_baseline_is_left_blank_on_both(qtbot, tmp_path, monkeypatch):
    ctx, _plate_dir = _page(qtbot, tmp_path, (), SET + SOLO, fc_control=ControlRef.for_well("H12"),
                            fc_vs_control_on=True)
    _shape(ctx, "beeswarm")
    tab = _drawn_on_the_tab(ctx)
    exported = _exported(ctx, monkeypatch, BarGroup("g", solo_wells=SET + SOLO), "beeswarm")
    assert exported[0] == tab[0]
    assert exported[0] == [[0.0], [0.0]], "one cross per column and no cell under a control that names nothing"



@pytest.mark.parametrize("shape", SHAPES)
def test_with_fold_change_off_the_renderers_get_no_scaling(qtbot, tmp_path, monkeypatch, shape):
    from review.features.barplot import _per_cell_draw as renderer

    ctx, _plate_dir = _page(qtbot, tmp_path, (), SET)
    real, got = getattr(renderer, f"draw_{shape}"), []
    monkeypatch.setattr(renderer, f"draw_{shape}", lambda *a, **kw: got.append(kw["cell_scale"]) or real(*a, **kw))
    _exported(ctx, monkeypatch, BarGroup("g", solo_wells=SET), shape)
    assert got == [None]


@pytest.mark.parametrize("pooled", [True, False], ids=["pooled", "per well"])
def test_a_well_takes_its_sets_control_and_a_hidden_one_leaves_the_export(qtbot, tmp_path, monkeypatch, pooled):
    """Per-sample controls written against the sets, with the sets pooled into one column or drawn well by well."""
    groups = (("ctl", CTL), ("set", ["A02", "B01"]))
    ctx, _plate_dir = _page(
        qtbot, tmp_path, groups, CTL + ["A02", "B01"], fc_vs_control_on=True, fc_control_mode="per_member",
        fc_control_render="hidden", use_fov_replicates=False,
        fc_control_map={"set": ControlRef.for_replicate_set("ctl")})
    ctx.state.plot.bar_pool_replicates = pooled
    _shape(ctx, "beeswarm")
    group = BarGroup("g", members=[ReplicateSet(n, w) for n, w in groups])
    from review.features.batch_export import BarBatchExportPanel

    panel = BarBatchExportPanel(ctx, None, use_sidebar_groups=False)
    monkeypatch.setattr(panel, "_export_val_col_for", lambda _cb: "gfp_mean_intensity")
    with panel._app_val_col_scope("gfp_mean_intensity"):
        figure = panel._render_bar_group_figure(
            group, [48.0], ["48"], CUT, ctx.state.plot.use_sem, "SEM", fc_state=panel._fc_state(),
            display_mode="beeswarm", violin_bw=1.0, pool_replicates=pooled, column=read_export_column(panel, "_bar_channel_cb"))
    assert _marks(figure.axes[0]) == _drawn_on_the_tab(ctx)[0] != []


@pytest.mark.parametrize("shape", SHAPES)
def test_the_exported_title_names_the_controls_of_the_exported_group(qtbot, tmp_path, monkeypatch, shape):
    groups = (("set", SET), ("solo", SOLO))
    ctx, _plate_dir = _page(
        qtbot, tmp_path, groups, SET + SOLO, fc_vs_control_on=True, fc_control_mode="per_member",
        fc_control_map={"set": ControlRef.for_well("A01"), "solo": ControlRef.for_well("B02")})
    _shape(ctx, shape)
    one = _exported(ctx, monkeypatch, BarGroup("g", members=[ReplicateSet("set", SET)]), shape)
    assert one[2] == "GFP Mean Intensity (fold change vs A01 (ratio))"
    assert "(fold change vs A01 (ratio))" in one[1]
    assert _drawn_on_the_tab(ctx)[2] != one[2], "the tab plots both, so it has two controls to name"


@pytest.mark.parametrize("shape", SHAPES)
def test_a_baseline_one_column_lacks_is_counted_as_on_the_tab(qtbot, tmp_path, monkeypatch, shape):
    def rule(well, t, fov, cell):
        return None if (well, t) == ("B01", 24) else _rule(well, t, fov, cell)

    ctx, _plate_dir = _page(qtbot, tmp_path, (), SET + SOLO, rule, fc_vs_t0_on=True, fc_baseline_tp="24")
    _shape(ctx, shape)
    tab, exported = _drawn_on_the_tab(ctx), _exported(ctx, monkeypatch, BarGroup("g", solo_wells=SET + SOLO), shape)
    assert exported == tab
    assert "1 of 2" in exported[1] and "1 of 2" not in exported[2]


@pytest.mark.parametrize("shape", SHAPES)
def test_a_set_defined_only_in_batch_export_is_scaled_by_its_own_baseline(qtbot, tmp_path, monkeypatch, shape):
    ctx, _plate_dir = _page(qtbot, tmp_path, (("mine", SET + SOLO),), SET + SOLO, fc_vs_t0_on=True)
    _shape(ctx, shape)
    group = BarGroup("g", members=[ReplicateSet("mine", SET + SOLO)])
    known = _exported(ctx, monkeypatch, group, shape)
    assert known == _drawn_on_the_tab(ctx)
    ctx.state.selection.selections = []
    assert _exported(ctx, monkeypatch, group, shape) == known


def test_the_columns_left_keep_their_own_names_and_inks(qtbot, tmp_path, monkeypatch):
    """With the control hidden, each column left is still labelled and coloured as its member."""
    from matplotlib.colors import to_hex

    from review.domain.plate_layout import WELL_COLORS
    from review.features.batch_export import BarBatchExportPanel

    ctx, _plate_dir = _page(
        qtbot, tmp_path, (("ctl", CTL), ("set", SET), ("solo", SOLO)), CTL + SET + SOLO, fc_vs_control_on=True,
        fc_control_mode="per_member", fc_control_render="hidden",
        fc_control_map={"set": ControlRef.for_replicate_set("ctl"), "solo": ControlRef.for_replicate_set("ctl"),
                        "ctl": ControlRef.for_replicate_set("ctl")})
    _shape(ctx, "beeswarm")
    panel = BarBatchExportPanel(ctx, None, use_sidebar_groups=False)
    monkeypatch.setattr(panel, "_export_val_col_for", lambda _cb: "gfp_mean_intensity")
    group = BarGroup("g", members=[ReplicateSet("ctl", CTL), ReplicateSet("set", SET), ReplicateSet("solo", SOLO)])
    with panel._app_val_col_scope("gfp_mean_intensity"):
        figure = panel._render_bar_group_figure(
            group, [48.0], ["48"], CUT, True, "SEM", fc_state=panel._fc_state(), display_mode="beeswarm", violin_bw=1.0, column=read_export_column(panel, "_bar_channel_cb"))
    ax = figure.axes[0]
    assert [t.get_text() for t in figure.axes[1].get_xticklabels()] == ["set", "solo"]
    inks = [to_hex(c.get_facecolors()[0]) for c in ax.collections if len(c.get_offsets()) > 1]
    assert inks == [to_hex(WELL_COLORS[1]), to_hex(WELL_COLORS[2])]
