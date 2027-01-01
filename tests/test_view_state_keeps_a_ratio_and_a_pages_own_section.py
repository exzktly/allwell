"""Two things a saved view used to undo: the active ratio, saved by a name no channel has, and the Nanowells page's settings,
which a copy made when the window was closed replaced at the page's first visit."""

from __future__ import annotations

import json

import pytest

from review.domain.ratio_models import RatioMetric
from review.core import view_state_controller as view_state
from tests._minimal_shell import load_dataset, minimal_shell
from tests.fixtures.compare_dataset import build_compare_dataset

RATIO = RatioMetric("G over R", "gfp", "mean_intensity", "mcherry", "mean_intensity")


@pytest.fixture
def ctx(qtbot, tmp_path):
    ctx, _window = minimal_shell(qtbot)
    load_dataset(ctx, build_compare_dataset(tmp_path / "plate"))
    ctx.state.channel.set_ratio_metrics([RATIO])
    return ctx


def _active(ctx):
    return ctx.state.channel.active_channel, ctx.state.channel.active_val_col


@pytest.mark.parametrize("start", ["gfp", "ratio:G over R"])
@pytest.mark.parametrize("saved", ["ratio:G over R", "G over R"])       # as it is saved, and as it was
def test_a_saved_view_of_a_ratio_comes_back_as_the_ratio(ctx, saved, start):
    from review.core.channel_state_controller import set_active_channel

    set_active_channel(ctx, RATIO.key())
    state = view_state.snapshot(ctx)
    assert state["active_channel"] == "ratio:G over R"
    set_active_channel(ctx, start)
    view_state.restore(ctx, {**state, "active_channel": saved})
    assert _active(ctx) == ("G over R", "ratio:G over R")


def test_a_channel_with_a_ratios_name_is_the_channel(ctx):
    ctx.state.channel.set_ratio_metrics([RatioMetric("mcherry", "gfp", "mean_intensity", "dapi", "mean_intensity")])
    view_state.restore(ctx, {**view_state.snapshot(ctx), "active_channel": "mcherry"})
    assert _active(ctx) == ("mcherry", "mcherry_mean_intensity")


@pytest.mark.parametrize(("section", "waits"), [({"moving": 3}, {"Bar Plots": {"a": 1}}),
                                               (None, {"Bar Plots": {"a": 1}, "Nanowells": {"moving": 9}})])
def test_a_pages_own_section_goes_before_the_copy_in_the_view(ctx, section, waits):
    folder = ctx.state.dataset.data_dir
    view = {**view_state.snapshot(ctx), "tabs": {"Bar Plots": {"a": 1}, "Nanowells": {"moving": 9}}}
    blocks = {"schema_version": 1, "view_state": view, **({"nanowell": section} if section else {})}
    (folder / "persistence.json").write_text(json.dumps(blocks))
    load_dataset(ctx, folder)
    ctx.window._app_state = ctx.state
    view_state.load_from_data_dir(ctx)
    pending = ctx.runtime.view_state.pending
    assert {k: v for k, v in pending.items() if k in ("Bar Plots", "Nanowells")} == waits
