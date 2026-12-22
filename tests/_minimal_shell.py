"""A real ``ViewerContext`` around a bare window, for one-feature tests.

A full-app test builds ``ReviewApp`` — every tab, the rail, the title bar, the
persistence registry, about 1,800 QObjects — and none of it is ever reclaimed
in-process, which is why those tests live in the slow lane, run a file or two
per process. Most of that is irrelevant to a test whose subject is one feature:
the feature reaches the app only through its ``ViewerContext``.

This builds that context the way ``ReviewApp.__init__`` does — the feature
registry, ``AppState`` with every feature's state slice attached, one attribute
store shared by the widget registry and the runtime namespaces, an
``EventBus`` — around a plain ``QMainWindow`` standing in as ``ctx.window``,
which is all a feature uses the window for: a parent for its dialogs and a host
for the widget handles the registry stamps onto it. Nothing is stubbed: the
state, the registry and the runtime are the production classes.

:func:`load_dataset` loads a dataset folder through the same calls
``review.core.load_controller`` makes — the sidecar reader, the repository's
per-well load, the timepoint and FOV caches, and the channel recalculation —
without the progress dialogs, the persistence restores and the sidebar repaint,
which belong to the shell this leaves out. A test whose subject *is* one of
those (loading, persistence, navigation, the sidebar, the band) keeps using the
real app.

Row Q3 of the remediation plan (deleted when its last row closed; ``git log --
_Docs/Markdowns/IMPLEMENTATION_REMEDIATION_PLAN.md`` recovers it).
"""

from __future__ import annotations

import logging
from pathlib import Path

import pytest


class _NoPersistence:
    """The shell's persistence registry, with nothing behind it: ``save`` writes nothing and says nothing. A minimal shell has no
    dataset folder to write ``persistence.json`` into, and a page that saves as part of what it does (Batch Export saves the export
    groups when a run starts) would otherwise log an ``AttributeError`` on ``None`` in every test of it. Only ``save`` is here, and
    only a shell asked for it gets it (``minimal_shell(..., saves=True)``): code that asks ``ctx.persistence is not None`` before
    calling the rest of the registry (``cell_sets``' ``schedule_save``) must go on finding no registry at all."""

    def save(self, *_args, **_kwargs) -> None:
        return None


def minimal_shell(qtbot, *, saves: bool = False):
    """``(ctx, window)``: a production ``ViewerContext`` with no ``ReviewApp``. *saves*: attach :class:`_NoPersistence`, for a page
    that calls ``ctx.persistence.save`` without asking whether there is a registry (Batch Export)."""
    from PySide6.QtWidgets import QMainWindow

    from review.core.app_runtime import AppRuntime
    from review.core.app_state import AppState
    from review.core.event_bus import EventBus
    from review.core.widget_registry import WidgetRegistry
    from review.features.registry import attach_feature_state, build_feature_registry
    from review.viewer_context import ViewerContext

    window = QMainWindow()
    qtbot.addWidget(window)
    features = build_feature_registry()
    state = AppState()
    attach_feature_state(state, features)
    store: dict = {}
    ctx = ViewerContext(
        state=state,
        bus=EventBus(),
        widgets=WidgetRegistry(window, store=store),
        runtime=AppRuntime(store=store),
        features=features,
        _window=window,
    )
    if saves:
        object.__setattr__(ctx, "persistence", _NoPersistence())  # attached after construction, as the app attaches its registry
    return ctx, window


def load_dataset(ctx, path: Path) -> None:
    """Load a flat dataset folder the way ``load_controller`` does, minus the
    shell: sidecar, per-well CSVs through the repository, caches, channels."""
    from review.core.channel_state_controller import recalculate_threshold
    from review.core.load_controller import (
        _looks_like_well_measurement_csv,
        _resolve_fov_tp_extractor,
    )
    from review.data.data_loading import extract_well_token
    from review.domain.viewer_state import read_pipeline_info
    from util.csv_gz import csv_stem, glob_csvs

    ds = ctx.state.dataset
    ds.in_dir = None
    extractor, _fluor, smfish, info = read_pipeline_info(
        path, logger=logging.getLogger("review"), check_parent=True)
    ds.fov_tp_extractor = _resolve_fov_tp_extractor(extractor, info)
    ds.pipeline_info = info
    ctx.state.channel.smfish_channels = smfish
    ds.begin_load(path)
    for csv in glob_csvs(path):
        if csv.name.startswith(".") or not _looks_like_well_measurement_csv(csv):
            continue
        token = extract_well_token(csv_stem(csv.name))
        ctx.state.repo.load_well(token or csv_stem(csv.name), csv)
    ds.rebuild_timepoints()
    ds.rebuild_fovs()
    recalculate_threshold(ctx)
    # The Nanowells page's saved settings, as the application's load reads them: its Subset has a default that a dataset
    # saved with *All nanowells* does not take.
    from review.persistence import nanowell

    nanowell.load_from_data_dir(ctx)


def build_page(qtbot, name: str, dataset: Path | None = None, *, size=(1400, 900)):
    """``(ctx, window, frame, bands)``: Review page *name* built by the
    registry's own ``build(ctx, frame)``, in a minimal shell.

    A Plotting leaf puts its controls in the Plotting page's shared band,
    which ``centre_view`` builds for a whole window; here a band is registered
    under the same key first, above the leaf's frame, so the leaf claims a
    slot of it exactly as it does in the application and its controls are on
    screen. *bands* is every ``ControlBand`` the page ended up with."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication, QSplitter, QVBoxLayout, QWidget

    from review.core.ui_helpers import PLOTTING_BAND_KEY
    from widgets.control_band import ControlBand

    ctx, window = minimal_shell(qtbot)
    window._ctx, window._app_state, window._features = ctx, ctx.state, ctx.features   # as ReviewApp sets them
    if dataset is not None:
        load_dataset(ctx, dataset)
    # The splitter Review's pages sit in (``app_shell_view``): the rail as
    # pane 0, the page as pane 1. The desk inspector docks at its right.
    split = QSplitter(Qt.Horizontal)
    rail = QWidget()
    rail.setFixedWidth(120)
    split.addWidget(rail)
    host = QWidget()
    QVBoxLayout(host)
    split.addWidget(host)
    window.setCentralWidget(split)
    window._h_pane = split
    if name in ctx.features.sub_leaves("Plotting"):
        band = ctx.widgets.register(PLOTTING_BAND_KEY, ControlBand(host))
        host.layout().addWidget(band)
    # The rail frames the page declares, as ``app_shell_view`` builds them for
    # the window: a page whose builder also fills a rail frame (Cell Browser's
    # filters) finds it registered, as it does in the application.
    descriptor = ctx.features.get(name)
    for section in getattr(descriptor, "rail_sections", ()) or ():
        if not ctx.widgets.has(section.key):
            ctx.widgets.register(section.key, QWidget(rail))
    frame = QWidget(host)
    host.layout().addWidget(frame, 1)
    descriptor.build(ctx, frame)
    band = ctx.widgets.get_or_none(PLOTTING_BAND_KEY)
    if band is not None and band.slot_names():
        band.show_slot(band.slot_names()[0])
    window.resize(*size)
    window.show()
    qtbot.waitExposed(window)
    QApplication.processEvents()
    return ctx, window, frame, window.findChildren(ControlBand)


@pytest.fixture
def shell(qtbot, tmp_path):
    """A minimal shell holding the mini dataset, with well ``A01`` selected; the fixture is its ``ctx``."""
    from tests.fixtures.mini_dataset import build_mini_dataset

    root = build_mini_dataset(tmp_path / "mini")
    ctx, window = minimal_shell(qtbot)
    window._ctx, window._app_state, window._features = ctx, ctx.state, ctx.features
    load_dataset(ctx, root)
    ctx.state.selection.selected_wells = {"A01"}
    return ctx
