"""The Tracking figure is laid out for the width and the phone state it was drawn at, and drawn again when either changes.

The renderer reads no global state: the controller decides whether a figure is stacked (``controller.narrow_figure``: under
``renderer.NARROW_IN`` wide, or phone layout on) and hands the answer in. Nothing used to ask for a redraw when a window was
dragged across that width or phone layout was switched under an open page, so the figure stayed laid out for the old one.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")
pytest.importorskip("tifffile")

from core import phone_layout  # noqa: E402
from review.features.tracking import controller, renderer  # noqa: E402
from tests._minimal_shell import build_page  # noqa: E402
from tests.fixtures.tracked_dataset import build_tracked_dataset  # noqa: E402

#: A window wide enough that the figure on it is a desk's (the page leaves it well under half the window in this shell).
WIDE = 2600


@pytest.fixture(autouse=True)
def _reset():
    from review.data import track_store

    track_store.clear_memo()
    yield
    phone_layout.set_on(False)
    track_store.clear_memo()


def _page(qtbot, tmp_path):
    """The Traces view of two wells, one group each, in a desk-sized window."""
    from review.data.metric_labels import METRIC_KEY_TO_LABEL

    ds = build_tracked_dataset(tmp_path / "ds", wells=("A01", "A02"), fovs=("001",), gap_fov=None, copies={},
                               with_images=False)
    ctx = build_page(qtbot, "Tracking", ds.out_dir, size=(WIDE, 800))[0]
    ctx.window.show()
    qtbot.waitExposed(ctx.window)
    st = ctx.state.feature_slice("tracking")
    st.channel, st.metric, st.min_steps = "GFP", METRIC_KEY_TO_LABEL["mean_intensity"], 0
    ctx.state.selection.selected_wells = {"A01", "A02"}
    controller.tr_on_selection_changed(ctx)
    qtbot.waitUntil(lambda: st.bridge is None and st.data is not None and {"A01", "A02"} <= set(st.data), timeout=10000)
    return ctx, st


def _settle(qtbot, ctx, st, *, narrow: bool, panels: int) -> None:
    """Let the queued redraw run, then say what the figure is: stacked or side by side. A plain assertion, so a page that
    is never drawn again fails with what it still shows and not with a timeout."""
    qtbot.wait(600)
    assert (st.narrow_drawn, len(_lefts(ctx))) == (narrow, panels), (
        st.narrow_drawn, _lefts(ctx), ctx.widgets.get("_tr_fig").get_figwidth())


def _lefts(ctx) -> set[float]:
    return {round(float(ax.get_position().x0), 3) for ax in ctx.widgets.get("_tr_fig").axes}


def test_a_figure_dragged_across_the_narrow_width_is_drawn_again_stacked_and_again_side_by_side(qtbot, tmp_path):
    ctx, st = _page(qtbot, tmp_path)
    fig = ctx.widgets.get("_tr_fig")
    _settle(qtbot, ctx, st, narrow=False, panels=2)
    assert fig.get_figwidth() >= renderer.NARROW_IN, fig.get_figwidth()
    ctx.window.resize(600, 800)
    qtbot.waitUntil(lambda: fig.get_figwidth() < renderer.NARROW_IN, timeout=10000)
    _settle(qtbot, ctx, st, narrow=True, panels=1)
    ctx.window.resize(WIDE, 800)
    qtbot.waitUntil(lambda: fig.get_figwidth() >= renderer.NARROW_IN, timeout=10000)
    _settle(qtbot, ctx, st, narrow=False, panels=2)


def test_phone_layout_switched_on_under_an_open_page_stacks_a_figure_as_wide_as_a_desk(qtbot, tmp_path):
    ctx, st = _page(qtbot, tmp_path)
    fig = ctx.widgets.get("_tr_fig")
    _settle(qtbot, ctx, st, narrow=False, panels=2)
    assert fig.get_figwidth() >= renderer.NARROW_IN
    phone_layout.set_on(True)
    _settle(qtbot, ctx, st, narrow=True, panels=1)
    assert fig.get_figwidth() >= renderer.NARROW_IN, "the width did not change: the phone state did"
    phone_layout.set_on(False)
    _settle(qtbot, ctx, st, narrow=False, panels=2)


def test_the_renderer_reads_no_phone_state_a_figure_is_narrow_by_its_width_or_by_what_it_is_told():
    from matplotlib.figure import Figure

    wide = Figure(figsize=(9.0, 4.0))
    phone_layout.set_on(True)
    try:
        assert renderer.is_narrow(wide) is False, "the renderer asked phone layout"
    finally:
        phone_layout.set_on(False)
    assert renderer.is_narrow(wide, True) is True and renderer.is_narrow(Figure(figsize=(5.0, 4.0))) is True
    assert renderer.is_narrow(Figure(figsize=(5.0, 4.0)), False) is False
