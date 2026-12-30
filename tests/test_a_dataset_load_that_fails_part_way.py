"""A dataset load that fails part way closes what it opened.

Driven through ``load_controller.load_directory`` with a production ``ViewerContext`` and the real persistence
registry; only the shell's widgets are stand-ins.
"""

from __future__ import annotations

from functools import partial
from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6")

from review.core import idle_memory, load_controller  # noqa: E402
from review.core.channel_state_controller import set_ratio_metrics  # noqa: E402
from review.data.data_loading import extract_well_token  # noqa: E402
from review.persistence.registry import build_persistence_registry  # noqa: E402
from tests._minimal_shell import minimal_shell  # noqa: E402
from tests.fixtures.mini_dataset import build_mini_dataset  # noqa: E402


class _Bar:
    def __init__(self):
        self.visible = False

    def setVisible(self, on):
        self.visible = bool(on)

    def isVisible(self):
        return self.visible

    def maximum(self):
        return 0

    def setRange(self, *_a):
        pass

    def setValue(self, *_a):
        pass

    def setMaximum(self, *_a):
        pass


@pytest.fixture
def shell(qtbot, monkeypatch):
    """``(ctx, window, said)``: *said* is every text the status line was given, in order."""
    ctx, window = minimal_shell(qtbot)
    said: list[str] = []
    bar = _Bar()
    ctx.widgets.register("_progress_bar", bar)
    window._ctx, window._app_state, window._features = ctx, ctx.state, ctx.features
    window._event_bus = ctx.bus
    window._extract_well_token = extract_well_token
    window._set_ratio_metrics = partial(set_ratio_metrics, ctx)
    window._set_status = said.append
    window._hide_progress = lambda: bar.setVisible(False)
    window._rebuild_all_timepoints_cache = ctx.state.dataset.rebuild_timepoints
    window._rebuild_all_fovs_cache = ctx.state.dataset.rebuild_fovs
    window._refresh_sidebar_map = lambda: None
    window._dir_label = SimpleNamespace(setText=lambda _t: None)
    persistence = build_persistence_registry(ctx)
    window._persistence = persistence
    object.__setattr__(ctx, "persistence", persistence)
    monkeypatch.setattr(ctx.notify, "set_status", said.append)
    monkeypatch.setattr(ctx.features, "with_hook", lambda _name: [])
    monkeypatch.setattr(idle_memory, "install", lambda _ctx: None)
    return ctx, window, said


def _fail_the_load_of(monkeypatch, persistence, name):
    """Make the registry's ``load(name)`` raise; return the list of every domain the load asked for."""
    real = persistence.load
    asked: list[str] = []

    def load(domain):
        asked.append(domain)
        if domain == name:
            raise OSError(f"{domain} cannot be read")
        real(domain)

    monkeypatch.setattr(persistence, "load", load)
    return asked


def test_a_load_that_raises_part_way_closes_its_progress_display(shell, tmp_path, monkeypatch):
    ctx, window, _said = shell
    _fail_the_load_of(monkeypatch, window._persistence, "sample_variables")

    with pytest.raises(OSError):
        load_controller.load_directory(ctx, build_mini_dataset(tmp_path / "mini"))

    bar = ctx.widgets.get_or_none("_progress_bar")
    assert not bar.visible, "the load raised and left its progress bar on screen"
