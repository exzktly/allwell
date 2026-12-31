"""A screenshot capture of a ``PlotCard`` flips its theme without telling the tab to recompute."""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("matplotlib")


from widgets.plot_card import PlotCard  # noqa: E402


@pytest.fixture()
def card(qapp):
    c = PlotCard(figsize=(3, 2))
    yield c
    c.deleteLater()


def test_a_capture_does_not_fire_the_theme_signal(card):
    """The signal is wired straight to a full tab recompute, and a capture
    flips the theme twice — so one Copy click ran two complete recomputes, the
    first of them between the flip and the savefig it wrapped."""
    seen: list[str] = []
    card.plotThemeChanged.connect(seen.append)

    card.setPlotTheme("screen")
    seen.clear()

    with card._publication_capture():
        assert card._plot_theme == "publication"
    assert card._plot_theme == "screen", "the capture left the theme flipped"
    assert seen == [], f"the round trip emitted {seen}"


def test_an_ordinary_theme_change_still_fires_the_signal(card):
    seen: list[str] = []
    card.setPlotTheme("screen")
    card.plotThemeChanged.connect(seen.append)
    card.setPlotTheme("publication")
    assert seen == ["publication"]


def test_a_capture_that_raises_still_puts_the_theme_back(card):
    card.setPlotTheme("screen")
    with pytest.raises(RuntimeError):
        with card._publication_capture():
            raise RuntimeError("savefig blew up")
    assert card._plot_theme == "screen"
    assert card._theme_signal_suppressed is False


def test_a_failing_restore_does_not_wedge_the_signal_off_for_ever(card, monkeypatch):
    """The suppression flag has to be cleared even when the restoring flip
    raises. Otherwise one failed capture silently unsubscribes every tab
    recompute from the theme for the card's whole life."""
    card.setPlotTheme("screen")

    real = card.setPlotTheme

    def _boom(mode):
        if mode == "screen":
            raise RuntimeError("restore blew up")
        return real(mode)

    monkeypatch.setattr(card, "setPlotTheme", _boom)
    with pytest.raises(RuntimeError):
        with card._publication_capture():
            pass
    assert card._theme_signal_suppressed is False

    monkeypatch.undo()
    seen: list[str] = []
    card.plotThemeChanged.connect(seen.append)
    card.setPlotTheme("screen")
    assert seen == ["screen"], "plotThemeChanged never fired again"
