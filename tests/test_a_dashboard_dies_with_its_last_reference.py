"""A dashboard is deleted when its last reference is dropped, not when Python's cyclic collector next runs.

A dashboard in a reference cycle stays alive, with every widget in it, after nothing refers to it. The collector then
runs at whatever allocation comes next, which can be inside ``event()`` of one of the dashboard's own children (the
plate's action row, an ``OverflowRow``): the child is deleted while it is executing and raises ``Internal C++ object
(OverflowRow) already deleted``.

The collector is switched off here, so only reference counting can free anything.

The converter dashboards are not in the list: signal connections keep them alive for good, so the collector never
deletes them under a running call either.
"""
from __future__ import annotations

import gc
import importlib
import weakref

import pytest

pytest.importorskip("PySide6")

import shiboken6  # noqa: E402
from PySide6.QtWidgets import QWidget  # noqa: E402

from analyze.run_dashboard import RunDashboard  # noqa: E402
from widgets.overflow_row import OverflowRow  # noqa: E402

DASHBOARDS = [
    ("analyze.run_dashboard", "RunDashboard"),
    ("datasets.concatenate.dashboard", "ConcatDashboard"),
    ("datasets.import_loose.dashboard", "ImportLooseDashboard"),
    ("datasets.merge_plates.dashboard", "MergePlatesDashboard"),
    ("datasets.validate.dashboard", "ValidateDashboard"),
]


@pytest.fixture
def no_collector():
    gc.disable()
    try:
        yield
    finally:
        gc.enable()


@pytest.mark.parametrize("module,name", DASHBOARDS)
def test_dropping_the_last_reference_deletes_the_dashboard(qapp, no_collector, module, name):
    cls = getattr(importlib.import_module(module), name)
    first = cls()
    wrapper, plate = weakref.ref(first), first._plate
    del first
    assert wrapper() is None
    assert shiboken6.isValid(plate) is False


def test_the_next_dashboard_is_the_only_one_left_and_works(qapp, no_collector):
    first = RunDashboard()
    first.reset(remote=True, total=4)
    (old_row,) = first.findChildren(OverflowRow)
    del first
    assert shiboken6.isValid(old_row) is False

    second = RunDashboard()
    second.reset(remote=True, total=2)
    second.set_well_stage("A01", "upload")
    assert second.run.count("upload") == 1


def test_a_parented_dashboard_still_answers_its_plate_s_hover(qapp):
    """The plate holds the dashboard weakly, so the hover text must still come from a dashboard that only its Qt parent
    keeps alive."""
    host = QWidget()
    dashboard = RunDashboard(host)
    dashboard.reset(total=1)
    dashboard.set_well_stage("B02", "process")
    expected = dashboard._well_tooltip("B02")
    provider = dashboard._plate._grid._tooltip_provider
    assert expected != "B02"              # the dashboard's own sentence, not the plate's fallback to the well id
    del dashboard
    gc.collect()
    assert provider("B02") == expected
