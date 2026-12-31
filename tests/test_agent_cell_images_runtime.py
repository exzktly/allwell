"""The agent's cell picture stands in for the Cell Browser's live namespace, and the stand-in reads like the real one."""

from __future__ import annotations

from review.features.agent import cell_images
from review.features.image_browser.cell_browser.state import CellBrowserState


def test_a_field_the_page_never_set_reads_none():
    state = CellBrowserState()
    own = cell_images._browser_runtime(state)
    assert own.state is state
    assert (own.grid, own.gate_choices, own.tp_selections) == (None, None, None)
