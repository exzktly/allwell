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
    return ctx


def _nanowell_views(ctx):
    """Every view, in a state where each of the page's spec controls can act: a fluorescence fold change (so the
    Channel and the Baseline reach the figure), the moving average on and the baseline a timepoint (so its own
    window does). Put straight onto the state with one control refresh and no redraw: the walk measures controls."""
    from review.features.nanowell import controller as nwc
    from review.features.nanowell.controls import VIEWS
    from review.features.nanowell.series_compute import baseline_at

    st = ctx.state.feature_slice("nanowell")
    tps = list(st.data.timepoints())

    def show(view):
        st.view, st.metric, st.moving, st.moving_centred = view, "brightness_fc", 3, False
        st.baseline, st.baseline_moving, st.axis = baseline_at(tps[-1]), 1, "time"
        nwc._call(ctx, "_nw_refresh_controls")

    return [(view, (lambda v=view: show(v))) for view, _label in VIEWS]


def _nanowell_binder(ctx):
    return ctx.widgets.get("_nw_binder")


def _distribution_page(qtbot, tmp_path):
    from tests._minimal_shell import build_page
    from tests.fixtures.mini_dataset import build_mini_dataset

    from domain.selections_format import make_selection

    ctx, _window, _frame, _bands = build_page(qtbot, "Distribution", build_mini_dataset(tmp_path / "mini"))
    wells = sorted(ctx.state.dataset.well_paths)[:2]
    ctx.state.selection.selections = [make_selection(name="Treated", wells=wells)]     # a set, so Pool can act
    return ctx


def _distribution_views(ctx):
    """The page has one view; its controls are offered whatever the state, so it is walked once as built."""
    return [("as built", lambda: ctx.widgets.get("_distribution_binder").refresh())]


def _scatter_page(qtbot, tmp_path):
    from tests._minimal_shell import build_page
    from tests.fixtures.mini_dataset import build_mini_dataset

    ctx, _window, _frame, _bands = build_page(qtbot, "Scatter Plot", build_mini_dataset(tmp_path / "mini"))
    ctx.state.selection.selected_wells = set(sorted(ctx.state.dataset.well_paths)[:2])
    return ctx


def _scatter_views(ctx):
    """Both modes: a control's mode is a predicate of the page's state, so each is walked in each."""
    return [(mode, (lambda m=mode: ctx.runtime.scatter.set_mode(m))) for mode in ("cells", "aggregate")]


#: ``module defining SPECS -> (build, views, binder_of)``.
SPEC_PAGES = {
    "review.features.nanowell.controls": (_nanowell_page, _nanowell_views, _nanowell_binder),
    "review.features.distribution.controls": (_distribution_page, _distribution_views,
                                              lambda ctx: ctx.widgets.get("_distribution_binder")),
    "review.features.scatter.controls": (_scatter_page, _scatter_views,
                                         lambda ctx: ctx.widgets.get("_scatter_binder")),
}
