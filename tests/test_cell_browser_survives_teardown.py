"""A thumbnail or count that arrives after the Cell Browser page was torn down is dropped, not raised.

The worker composes tiles on another thread and delivers each through a queued signal, so a result can land after
the page's grid and count label were deleted (a rebuild, a mask edit that redraws every image page, the window
closing). CI caught it as ``RuntimeError: Internal C++ object (QGridLayout) already deleted`` in ``on_cell_ready``
and the same for the count ``QLabel`` in ``_update_count``.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QGridLayout, QLabel, QWidget

import shiboken6

from review.features.image_browser.cell_browser import controller


def _ctx(grid, label):
    state = SimpleNamespace()
    cb = SimpleNamespace(gen=1, grid=grid, count_label=label, state=state, binder=None, extent_by_channel={})
    return SimpleNamespace(runtime=SimpleNamespace(cell_browser=cb))


@pytest.fixture
def deleted(qapp):
    host = QWidget()
    grid = QGridLayout(host)
    label = QLabel("count", host)
    shiboken6.delete(host)
    assert not shiboken6.isValid(grid) and not shiboken6.isValid(label)
    return grid, label


def test_a_tile_for_a_deleted_grid_is_dropped(deleted, monkeypatch):
    grid, label = deleted
    made = []

    def thumb(*_a, **_k):
        tile = QWidget()
        made.append(tile)
        return tile

    monkeypatch.setattr(controller, "make_cell_thumb", thumb)
    controller.on_cell_ready(_ctx(grid, label), {"gen": 1, "index": 0, "rgb": None, "desc": {}})
    assert len(made) == 1          # the tile was composed, and then not added to a grid that no longer exists


def test_a_count_for_a_deleted_label_is_dropped(deleted, monkeypatch):
    grid, label = deleted
    monkeypatch.setattr(controller, "count_text", lambda st: pytest.fail("read the count of a torn-down page"))
    controller._update_count(_ctx(grid, label))
