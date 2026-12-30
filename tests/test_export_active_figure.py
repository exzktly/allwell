"""``AllWellApp._export_active_figure`` saves the visible plot card's figure through the card's own toolbar."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6")


def test_it_saves_the_visible_card_and_only_that_one(qapp, monkeypatch):
    from allwell import AllWellApp
    from widgets.plot_card import PlotCard

    hidden, shown = PlotCard(header=False), PlotCard(header=False)
    saved = []
    for name, card in (("hidden", hidden), ("shown", shown)):
        monkeypatch.setattr(card.toolbar.nav, "save_figure", lambda name=name: saved.append(name))
    shown.show()

    AllWellApp._export_active_figure(SimpleNamespace(_review=SimpleNamespace(_line_card=hidden, _bar_card=shown)))

    assert saved == ["shown"]
