"""The Array view on a canvas too short for its title, key and footer (tracker N16).

A window of 836 x 409 px (836 x 500 at dpi 200) leaves the Nanowells canvas about 89 px tall. The footer's room and the
title's room, both in points, then crossed: ``_array_axes`` asked ``add_axes`` for a negative height and the page read
"Nanowells: the page could not be drawn". The sibling views hold their panels at least ``_MIN_PANEL_SHARE`` of the
figure (``renderer._adjust``) and draw the footer over them; the array now does the same.
"""
from __future__ import annotations

import pytest

pytest.importorskip("matplotlib")


def _scene():
    from review.features.nanowell.array_compute import ArrayScene
    from tests.test_nanowell_array_key import _sites

    sites = _sites(["measured", "empty", "occluded"])
    return ArrayScene("A01", "0h", "lattice", sites, 3, 0, {"measured": 1, "empty": 1, "occluded": 1}, 100.0)


@pytest.mark.parametrize("dpi", [100, 200])
@pytest.mark.parametrize("height_px", [89, 60, 30])
def test_a_short_canvas_still_gives_the_array_a_positive_height(dpi, height_px):
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure

    from review.features.nanowell.renderer import _MIN_PANEL_SHARE, render_array
    from review.features.nanowell.state import ArrayLayers

    fig = Figure(figsize=(836 / dpi, height_px / dpi), dpi=dpi)
    FigureCanvasAgg(fig)
    drawn = render_array(fig, _scene(), ArrayLayers(image="off", colour="state"), label="Cell count")
    fig.canvas.draw()
    assert drawn.ax.get_position().height >= _MIN_PANEL_SHARE - 1e-9
    # The footer is kept, drawn over the array's foot, not dropped for lack of room.
    assert [t for t in fig.texts if t.get_gid() == "nw-array-footer"]
