"""The every-page tour's side-views stop measures the strips, not the placeholder.

Ticking Side views starts a read of the stack off the GUI thread, and until it lands the figure says ``Reading the stack…`` in the
strips' place. A fixed wait after the press can measure that placeholder and pass a page whose strips never fit. The tour waits
instead for a draw made after the press that holds the strips or a message other than the reading one (``tests/_page_tour.py``,
``wait_for_side_views``). These tests hold that wait to a read slower than the fixed wait it replaced.
"""

from __future__ import annotations

import numpy as np
import pytest
from PySide6.QtCore import QTimer

from review.core.side_views_figure import SideInputs
from review.domain import side_views as sv
from tests import _page_tour as tour


def _inputs(*, cuts=None, message: str = "") -> SideInputs:
    return SideInputs(rgb=np.zeros((4, 4, 3), np.uint8), cuts=cuts, depth=3, plane=0, plane_numbers=None, aspect=None,
                      um_per_plane=None, um_per_px=None, lut=(0.0, 1.0), tint=(255, 255, 255), message=message)


def _cuts() -> sv.SideCuts:
    stack = np.zeros((3, 4, 4), np.uint16)
    return sv.side_cuts(stack, 1, 1, sv.visible_region(4, 4, 1.0, (2, 2)), sv.CUT)


def test_only_a_new_draw_with_strips_or_a_final_message_is_settled():
    reading, before = _inputs(message=sv.READING), _inputs(cuts=_cuts())
    assert not tour.side_views_settled(None, None), "nothing drawn yet"
    assert not tour.side_views_settled(before, before), "the draw left from before the press"
    assert not tour.side_views_settled(reading, before), "the placeholder while the stack is read"
    assert tour.side_views_settled(_inputs(cuts=_cuts()), before), "the strips"
    assert tour.side_views_settled(_inputs(message=sv.MISMATCH), before), "a message a person would read and stop at"
    assert not tour.side_views_settled(_inputs(), before), "no strips and nothing said is not a finished draw"


def test_the_stop_waits_for_a_read_slower_than_the_fixed_wait_it_replaced(qapp):
    """The old stop pumped 600 ms and measured whatever was there; this read lands at 1.5 s."""
    shown = {"inp": _inputs(message=sv.READING)}
    drawn = _inputs(cuts=_cuts())
    QTimer.singleShot(1500, lambda: shown.update(inp=drawn))
    tour.wait_for_side_views(qapp, lambda: shown["inp"], None, "Image Browser/Playground", limit_s=10.0)
    assert shown["inp"] is drawn, "the stop measured the 'Reading the stack…' placeholder"


def test_a_stop_whose_strips_never_come_is_a_finding(qapp):
    with pytest.raises(AssertionError, match="were not drawn within"):
        tour.wait_for_side_views(qapp, lambda: _inputs(message=sv.READING), None, "Image Browser/Playground", limit_s=0.3)
