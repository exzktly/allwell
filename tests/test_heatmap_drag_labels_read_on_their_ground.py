"""The Heat Map's row and column labels during a drag are in the figure's own inks (#1385 review row G9).

The label being dragged was the accent's pressed shade, which no palette change can make read on both grounds the
figure is drawn on — 2.6 : 1 on the dark card, 4.2 on publication white once the shade moved — and a label at rest
was reset to black, unreadable on the dark card. The dragged label is now the figure's strongest ink in bold, and a
label at rest its muted ink, whichever ground the figure is on.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")


def test_a_drag_colours_its_labels_in_the_figure_s_inks(qtbot, mini_dataset):
    from matplotlib.colors import to_hex

    from review.core.plot_style import tokens_for
    from review.features.heatmap import controller as hc
    from tests._minimal_shell import build_page

    ctx, _window, _frame, _bands = build_page(qtbot, "Heat Map", mini_dataset)
    ax = ctx.widgets.get("_heatmap_ax")
    labels = ax.get_xticklabels()
    if len(labels) < 2:
        labels = ax.get_yticklabels()
        kind = "row"
    else:
        kind = "col"
    assert len(labels) >= 2, "no labels to drag, so this measures nothing"
    _bg, title_fg, muted_fg, _grid, _spine = tokens_for(ax)
    ctx.runtime.heatmap.label_drag = {"kind": kind, "src": 0, "over": None}
    hc._update_drag_label_colors(ctx)
    labels = ax.get_xticklabels() if kind == "col" else ax.get_yticklabels()
    assert to_hex(labels[0].get_color()) == to_hex(title_fg) and labels[0].get_fontweight() == "bold"
    assert to_hex(labels[1].get_color()) == to_hex(muted_fg), "a label at rest is not the figure's muted ink"
    assert to_hex(muted_fg) != to_hex("black") and to_hex(title_fg) != to_hex("black")
