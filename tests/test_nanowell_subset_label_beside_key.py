"""The figure's subset label and the occupancy key's title share the top of the Distribution without overlapping.

Seen after *Use as subset*: "Subset: Distribution window: inside “Window 1” (2 nanowells)" was written over
"Cells at baseline (earliest):" at the figure's top left, both unreadable — the label was broken to half the figure
whatever the key's title needed, and the title ran leftwards to the figure's edge whatever was there. Both are fitted
as they are drawn now (``renderer._subset_label_room``, ``_key_title_room``). Measured on the real page's figure at a
desk's width, a phone's held upright and sideways, in whatever font this machine draws in.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import Qt  # noqa: E402

from review.features.nanowell.renderer import KEY_TITLE_GID, SUBSET_LABEL_GID  # noqa: E402
from tests.test_nanowell_window_page import _drawn, page  # noqa: E402,F401

#: Figure sizes in inches at 100 dpi: a desk's plot card, a phone's upright (3.4 in is where the two overlapped in
#: this container's Inter; DejaVu Sans, wider, overlaps sooner), a phone's sideways.
SIZES = {"desk": (7.7, 7.0), "phone upright": (3.4, 5.0), "phone sideways": (5.0, 3.4)}


def _boxes(fig):
    fig.set_dpi(100)
    renderer = fig.canvas.get_renderer()
    fig.draw(renderer)
    label = next(t for t in fig.texts if t.get_gid() == SUBSET_LABEL_GID)
    title = next(t for ax in fig.axes for t in ax.texts if t.get_gid() == KEY_TITLE_GID and hasattr(t, "_aw_source"))
    return label, title, label.get_window_extent(renderer), title.get_window_extent(renderer)


@pytest.mark.parametrize("size", list(SIZES))
def test_the_subset_label_and_the_key_s_title_do_not_overlap(page, qtbot, size):
    _drawn(page, qtbot)
    qtbot.mouseClick(page.widgets.get("_nw_window_subset_btn"), Qt.LeftButton)
    fig = page.widgets.get("_nw_fig")
    fig.set_size_inches(*SIZES[size])
    label, title, a, b = _boxes(fig)
    assert label.get_text().replace("\n", " ").startswith("Subset: inside “Window 1”")
    assert title._aw_source.startswith("Cells at baseline")
    assert not a.overlaps(b), (f"{size}: the subset label {a} and the key's title {b} overlap\n"
                               f"label: {label.get_text()!r}\ntitle: {title.get_text()!r}")
    assert a.x0 >= 0 and b.x0 >= 0 and b.x1 <= fig.bbox.width, "a text runs off the figure"
