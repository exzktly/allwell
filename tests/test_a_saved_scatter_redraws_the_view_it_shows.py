"""A saved Scatter Plot is redrawn on the page it was saved from.

The tab has a card for its per-cell page and one for its per-group page, and the gallery knows a tab by one card. A
per-cell plot was therefore redrawn, for the headless report and for a deck's missing vectors, as whatever the per-group
card held, which is usually nothing.
"""

from __future__ import annotations

import re

import numpy as np
import pytest

from tests.test_agent_draw_plot_app import _dataset
from review.core.selection_controller import sel_add


def _points(card) -> int:
    """The dots drawn: markers of a line on the per-cell page, a collection on the per-group one."""
    axes = card.figure.axes
    return (sum(len(np.asarray(c.get_offsets())) for ax in axes for c in ax.collections)
            + sum(len(line.get_xdata()) for ax in axes for line in ax.lines if line.get_linestyle() == "None"))


def _blank(card) -> None:
    for ax in card.figure.axes:
        ax.clear()
    assert _points(card) == 0


def _dots(svg) -> list[bytes]:
    """Where everything drawn by reference is, dots and ticks, whatever the ids are called."""
    return re.findall(rb'<use [^>]*?(x="[^"]+" y="[^"]+")', svg.read_bytes())


@pytest.mark.parametrize("mode, key", [("cells", "_scatter_card"), ("aggregate", "_scatter_agg_card")])
def test_a_saved_scatter_plot_is_redrawn_on_its_own_card(viewer_app, tmp_path, mode, key):
    from review.features.saved_plots.controller import regenerate_missing_vectors
    from review.features.saved_plots.state import get_store

    ctx = viewer_app._ctx
    viewer_app._load_path(_dataset(tmp_path / "plate", gated=False))
    sel_add(viewer_app._ctx, name="b", wells=["B02", "B01"], replicates=None, source="user", make_current=True)
    viewer_app._notebook.setCurrentByName("Scatter Plot")
    ctx.runtime.scatter.set_mode(mode)
    ctx.runtime.scatter.tp_selections = dict.fromkeys(ctx.runtime.scatter.tp_selections, True)
    ctx.features.redraw(ctx, "Scatter Plot")
    card = ctx.widgets.get(key)
    shown = _points(card)
    assert shown > 0
    card.saveFigureToGallery()
    record = get_store(ctx).records[-1]
    # The other page is showing when it is asked for.
    ctx.runtime.scatter.set_mode("aggregate" if mode == "cells" else "cells")
    _blank(card)
    drawn = ctx.features.query("saved_plots.render", ctx, record)
    assert not drawn.reason and _points(card) == shown
    # The picture is of that card, and the other one holds something else.
    assert drawn.png == get_store(ctx).image_path(ctx, record).read_bytes()
    kept = _dots(get_store(ctx).vector_path(ctx, record))
    assert kept
    record.svg_filename = ""
    _blank(card)
    assert regenerate_missing_vectors(ctx, get_store(ctx), [record]) and _points(card) == shown
    assert _dots(get_store(ctx).vector_path(ctx, record)) == kept
