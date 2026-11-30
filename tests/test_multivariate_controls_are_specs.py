"""Plotting › Multivariate's controls are rendered from specs (``review/features/multivariate/controls.py``), driven
through the real page builder in the minimal shell (CLAUDE.md §7.8 rule 3).

The four modes are the page's tabs; what each mode offers is a predicate of the mode, so what is asserted is that a
tab click changes which controls are offered, that a choice reaches ``MultivariateState``, and that a state written
elsewhere (a restored view) reaches the control it describes.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")


@pytest.fixture
def page(qtbot, mini_dataset):
    from tests._minimal_shell import build_page

    ctx, window, _frame, _bands = build_page(qtbot, "Multivariate", mini_dataset)
    return ctx, window


def _go(ctx, mode):
    bar = ctx.widgets.get("_mv_mode_bar")
    bar.setCurrentIndex(next(i for i in range(bar.count()) if bar.tabData(i) == mode))


def _offered(ctx, window, *names) -> list[bool]:
    return [ctx.widgets.get(n).isVisibleTo(window) for n in names]


def test_each_mode_offers_only_its_own_controls(page):
    from review.features.multivariate import state as mv_state

    ctx, window = page
    names = ("_mv_corr_view_seg", "_mv_method_cb", "_mv_cmethod_cb", "_mv_facet_value_cb", "_mv_tp_cb")
    for mode, expected in ((mv_state.MODE_CORRELATION, [True, False, False, False, True]),
                           (mv_state.MODE_DIMRED, [False, True, False, False, True]),
                           (mv_state.MODE_CLUSTERING, [False, False, True, False, True]),
                           (mv_state.MODE_FACET, [False, False, False, True, True])):
        _go(ctx, mode)
        assert ctx.state.feature_slice("multivariate").mode == mode
        assert _offered(ctx, window, *names) == expected, mode


def test_linkage_is_offered_only_for_hierarchical_clustering(page):
    from review.features.multivariate import state as mv_state

    ctx, window = page
    _go(ctx, mv_state.MODE_CLUSTERING)
    method = ctx.widgets.get("_mv_cmethod_cb")
    assert not ctx.widgets.get("_mv_linkage_cb").isVisibleTo(window)
    method.setCurrentIndex(method.findData("hierarchical"))
    assert ctx.state.feature_slice("multivariate").cluster_method == "hierarchical"
    assert ctx.widgets.get("_mv_linkage_cb").isVisibleTo(window)


def test_each_choice_reaches_the_state(page):
    from review.features.multivariate import state as mv_state

    ctx, _window = page
    st = ctx.state.feature_slice("multivariate")
    w = ctx.widgets.get
    _go(ctx, mv_state.MODE_DIMRED)
    color = w("_mv_color_cb")
    color.setCurrentIndex(color.findData("well"))
    _go(ctx, mv_state.MODE_CLUSTERING)
    w("_mv_kspin").setValue(6)
    _go(ctx, mv_state.MODE_FACET)
    row = w("_mv_facet_row_cb")
    row.setCurrentIndex(row.findData("group"))
    agg = w("_mv_facet_agg_cb")
    agg.setCurrentIndex(agg.findData("median"))
    assert (st.color_by, st.cluster_count, st.facet_row, st.facet_agg) == ("well", 6, "group", "median")


def test_the_timepoint_filter_lists_the_hours_and_writes_the_filter(page):
    from review.data.data_loading import get_all_timepoints

    ctx, _window = page
    tps = [float(t) for t in get_all_timepoints(ctx)]
    assert len(tps) == 3, "the mini dataset needs three timepoints"
    combo = ctx.widgets.get("_mv_tp_cb")
    assert [combo.itemText(i) for i in range(combo.count())] == ["All timepoints"] + [f"{t:g} h" for t in tps]
    combo.setCurrentIndex(2)
    assert ctx.state.feature_slice("multivariate").timepoints == [tps[1]]
    combo.setCurrentIndex(0)
    assert ctx.state.feature_slice("multivariate").timepoints == []


def test_a_restored_view_reaches_the_controls(page):
    """A restore writes the state, then re-reads the controls: the method combo must not keep reading PCA while the
    axes render t-SNE."""
    from review.features.multivariate import controller as mv_ctrl
    from review.features.multivariate import state as mv_state

    ctx, window = page
    st = ctx.state.feature_slice("multivariate")
    st.mode, st.color_by, st.facet_agg = mv_state.MODE_FACET, "timepoint", "std"
    mv_ctrl.refresh_controls(ctx)
    assert ctx.widgets.get("_mv_mode_bar").tabData(ctx.widgets.get("_mv_mode_bar").currentIndex()) == st.mode
    assert ctx.widgets.get("_mv_facet_agg_cb").currentText() == "std"
    assert ctx.widgets.get("_mv_facet_agg_cb").isVisibleTo(window)
    assert ctx.widgets.get("_mv_color_cb").currentData() == "timepoint"


def test_standardize_is_greyed_in_correlation_and_says_why(page):
    from review.features.multivariate import state as mv_state
    from review.features.multivariate.controls import STANDARDIZE_NOT_USED

    from tests._fold_change_page import open_row

    ctx, _window = page
    open_row(ctx, "Features")                   # Standardize is on the page built when its row opens
    switch = ctx.widgets.get("_mv_standardize_cb")
    assert not switch.isEnabled() and switch.toolTip().endswith(STANDARDIZE_NOT_USED)
    _go(ctx, mv_state.MODE_DIMRED)
    assert switch.isEnabled()
    before = bool(ctx.state.feature_slice("multivariate").standardize)
    switch.setChecked(not before)
    assert ctx.state.feature_slice("multivariate").standardize is (not before)
