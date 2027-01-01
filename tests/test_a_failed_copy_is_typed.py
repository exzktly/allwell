"""A figure copy says whether it failed as a value, and each place that asks is shown the right thing.

The three readers of :class:`widgets.outcome.Outcome` are driven through their own controls: a plot card's
hover Copy button, the Image Table's Share menu and a plot tab's Share menu. The failure is made where the world makes
it (nothing renders), and a sentence that merely begins "Copy failed" is not a failure.
"""

from __future__ import annotations

import pytest
from matplotlib.figure import Figure

import widgets.fig_clipboard as fc
from widgets.outcome import Outcome

FAILED = "Copy failed: the figure could not be rendered."
LOOKALIKE = "Copy failed is only words here"


@pytest.fixture
def clipboard(monkeypatch, qapp):
    """Say what the next copy does: ``"ok"`` (the real Qt clipboard path), ``"broken"`` (nothing renders) or
    ``"lookalike"`` (a successful result whose sentence begins like a failure)."""
    monkeypatch.setattr(fc, "_macos_pasteboard_write", lambda *a, **k: False)
    real = fc.copy_figure_to_clipboard

    def set_outcome(outcome: str) -> None:
        if outcome == "broken":
            monkeypatch.setattr(fc, "_render_figure", lambda *a, **k: b"")
        elif outcome == "lookalike":
            monkeypatch.setattr(fc, "copy_figure_to_clipboard", lambda *a, **k: Outcome(True, LOOKALIKE))
        else:
            assert fc.copy_figure_to_clipboard is real

    return set_outcome


@pytest.mark.parametrize("outcome, shown", [
    ("ok", ("Copied plot to clipboard", "success")),
    ("broken", (FAILED, "danger")),
    ("lookalike", ("Copied plot to clipboard", "success")),
])
def test_the_plot_card_s_copy_button_tells_the_user_what_happened(monkeypatch, qtbot, clipboard, outcome, shown):
    from widgets.plot_card import PlotCard
    from widgets.toast import Toast

    toasts = []
    monkeypatch.setattr(Toast, "show_message",
                        lambda _parent, text, *, kind="neutral", **_k: toasts.append((text, kind)))
    card = PlotCard(figsize=(3, 2))
    qtbot.addWidget(card)
    ax = card.figure.add_subplot(1, 1, 1)
    ax.plot([0, 1], [0, 1])
    card._hover_ax = ax
    copied = []
    card.panelCopied.connect(copied.append)
    clipboard(outcome)

    card._copy_btn.click()

    assert toasts == [shown]
    assert copied == [shown[0]]


@pytest.mark.parametrize("outcome, statuses, criticals", [
    ("ok", ["Image table copied figure to clipboard (PDF/SVG/PNG)."], []),
    ("broken", [], [("Copy failed", "Could not render the image table.")]),
    ("lookalike", ["Image table copy failed is only words here"], []),
])
def test_the_image_table_s_copy_as_svg_entry_tells_the_user_what_happened(
        monkeypatch, qtbot, clipboard, outcome, statuses, criticals):
    from PySide6.QtGui import QAction
    from PySide6.QtWidgets import QMessageBox, QWidget

    from review.features.image_browser.image_table import export, tab_view
    from tests._minimal_shell import minimal_shell

    monkeypatch.setattr(fc.sys, "platform", "linux")
    ctx, window = minimal_shell(qtbot)
    host = QWidget()
    window.setCentralWidget(host)
    tab_view.build_image_table_tab(ctx, host)
    fig = Figure(figsize=(3, 2))
    fig.add_subplot(1, 1, 1).plot([0, 1], [0, 1])
    monkeypatch.setattr(export, "_build_export_figure", lambda _ctx: (fig, {"_dpi": 72}))
    said, boxes = [], []
    window._set_status = said.append
    monkeypatch.setattr(QMessageBox, "critical", lambda _parent, title, text: boxes.append((title, text)))
    entry = [a for a in host.findChildren(QAction) if a.text() == "Copy figure as SVG"]
    assert len(entry) == 1
    clipboard(outcome)

    entry[0].trigger()

    assert said == statuses
    assert boxes == criticals


@pytest.mark.parametrize("outcome, sentence", [
    ("ok", "Copied figure to clipboard (PDF/SVG/PNG)."),
    ("broken", FAILED),
])
def test_a_plot_tab_s_copy_as_svg_entry_shows_the_sentence(monkeypatch, qtbot, clipboard, outcome, sentence):
    from PySide6.QtWidgets import QWidget

    from review.core.ui_helpers import build_plot_save_menu
    from tests._minimal_shell import minimal_shell

    monkeypatch.setattr(fc.sys, "platform", "linux")
    ctx, window = minimal_shell(qtbot)
    band = QWidget()
    window.setCentralWidget(band)
    card = QWidget(band)
    fig = Figure(figsize=(3, 2))
    fig.add_subplot(1, 1, 1).plot([0, 1], [0, 1])
    card.figure = fig
    window.show()
    ctx.widgets.register("_scatter_card", card)
    said = []
    window._set_status = said.append
    _button, menu, _data = build_plot_save_menu(
        ctx, band, card_key="_scatter_card", data_label="Data", data_cb=lambda: None, cells_cb=lambda: None)
    entry = next(a for a in menu.actions() if a.text() == "Copy figure as SVG")
    clipboard(outcome)

    entry.trigger()

    assert said == [sentence]


@pytest.mark.parametrize("pasteboard_takes_it, sentence", [
    (True, "Copied as vector (PDF/SVG) — paste into Illustrator."),
    (False, "Copied as raster — native vector clipboard unavailable "
            "(install pyobjc-framework-Cocoa for vector paste)."),
])
def test_both_macos_copies_that_work_say_they_did(monkeypatch, qapp, pasteboard_takes_it, sentence):
    handed = []

    def pasteboard(pdf_bytes, svg_bytes, png_bytes):
        handed.append((pdf_bytes[:4], b"<svg" in svg_bytes, png_bytes[:4]))
        return pasteboard_takes_it

    monkeypatch.setattr(fc.sys, "platform", "darwin")
    monkeypatch.setattr(fc, "_macos_pasteboard_write", pasteboard)
    fig = Figure(figsize=(3, 2))
    fig.add_subplot(1, 1, 1).plot([0, 1], [0, 1])

    said = fc.copy_figure_to_clipboard(fig)

    assert said == Outcome(True, sentence)
    assert handed == [(b"%PDF", True, b"\x89PNG")]
