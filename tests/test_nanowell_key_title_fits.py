"""The occupancy key's title stays inside the figure, however narrow the figure is.

Reported from a phone held upright, Nanowells ▸ Distribution: the key at the figure's top read
"aseline (earliest):" — its title, "Cells at baseline (earliest):", is right-aligned against the key's first dot and
ran left over the figure's own edge. A phone draws plot text at true phone sizes by raising the figure's DPI, so a
432 px figure is about 185 pt wide, less than the key's dots and its title need side by side.

Measured on drawn figures (Agg), through the calls a figure makes: ``_head_room`` for the key's band and
``_occupancy_key`` to draw it. The title is fitted as it is drawn (``renderer._fitted_text_class``: smaller first,
then broken), so what is asserted is where it lands: inside the figure, clear of the dots' labels.
"""

from __future__ import annotations

import pytest
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure

from review.features.nanowell import renderer as nwr

#: A phone held upright (432 px at the phone's raised DPI), the same held sideways, and a desk's plot card.
PHONE_UPRIGHT_IN = (2.57, 4.6)
PHONE_SIDEWAYS_IN = (5.5, 2.0)
DESK_IN = (11.0, 6.0)

PLAIN = dict(title="Cells at baseline", baseline="earliest")
#: The longest the Distribution key's title gets: a Subset that removes whole classes names them faint.
FILTERED = dict(title="Cells at baseline", baseline="first measurable", starting=(1, 2))
TRAJECTORIES = dict(title="Thick lines · cells at baseline")


def _drawn_key(size_in, *, title, baseline="", starting=(None, None)):
    """``(figure, title text, dot-label texts, key axes)`` of a key drawn as a figure draws it."""
    fig = Figure(figsize=size_in, dpi=168)
    FigureCanvasAgg(fig)
    _top, bottom, height = nwr._head_room(fig, floor_top=0.86, key_text=nwr._key_heading(title, baseline, starting))
    nwr._occupancy_key(fig, title, baseline=baseline, starting=starting, at=(bottom, height))
    fig.canvas.draw()
    key = fig.axes[-1]
    legend = [t for t in key.texts if t.get_gid() == "nw-legend"]
    labels = [t for t in legend if t.get_text() in ("0", "1", "2", "3+", "?")]
    (heading,) = [t for t in legend if t not in labels]
    assert [t.get_text() for t in labels] == ["0", "1", "2", "3+", "?"]
    return fig, heading, labels, key


@pytest.mark.parametrize("size_in", [PHONE_UPRIGHT_IN, PHONE_SIDEWAYS_IN, DESK_IN], ids=["upright", "sideways", "desk"])
@pytest.mark.parametrize("words", [PLAIN, FILTERED, TRAJECTORIES], ids=["plain", "filtered", "trajectories"])
def test_the_key_s_title_is_inside_the_figure_and_clear_of_its_dots(size_in, words):
    fig, heading, labels, key = _drawn_key(size_in, **words)
    renderer = fig.canvas.get_renderer()
    box = heading.get_window_extent(renderer)
    width, height = fig.canvas.get_width_height()
    assert box.x0 >= 0 and box.x1 <= width, (
        f"the key's title {heading.get_text()!r} spans x {box.x0:.0f}..{box.x1:.0f} px of a {width} px figure")
    band = key.get_window_extent(renderer)
    # The text box carries the face's leading above and below the ink, so a few pixels of it are allowed.
    slack = 0.1 * box.height
    assert box.y1 <= height + 3, f"the key's title ends at y {box.y1:.0f} px, above a {height} px figure"
    assert box.y0 >= band.y0 - slack and box.y1 <= band.y1 + slack, (
        f"the key's title {heading.get_text()!r} spans y {box.y0:.0f}..{box.y1:.0f} px, outside its band "
        f"{band.y0:.0f}..{band.y1:.0f} px: it runs over the panels' titles")
    first = labels[0].get_window_extent(renderer)
    assert box.x1 <= first.x0, "the key's title runs over its first dot's label"
