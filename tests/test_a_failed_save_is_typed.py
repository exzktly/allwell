"""A save to Saved Plots says whether it failed as a value, and each place that asks is shown the right thing.

The readers of the save's :class:`widgets.outcome.Outcome` are driven through their own controls: a plot card's two
hover buttons, a plot tab's Share menu and the Image Table's Share menu. The two failures are made where the world makes
them (no dataset is loaded; the picture cannot be written), and a sentence that merely begins "Save failed" is not a
failure.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from matplotlib.figure import Figure

from widgets.outcome import Outcome

NO_DATASET = "Save failed: load a dataset first"
NOT_WRITTEN = "Save failed: could not write image"
LOOKALIKE = "Save failed is only words here"


def _shell(qtbot, monkeypatch, tmp_path, case):
    """A real context in the state *case* names."""
    from review.features.saved_plots import controller
    from tests._minimal_shell import minimal_shell

    ctx, window = minimal_shell(qtbot)
    if case != "no dataset":
        ctx.state.dataset.data_dir = tmp_path
    if case == "unwritable":                       # tests run as root, so the write itself is made to fail
        real = Path.write_bytes

        def refuse(path, data):
            if path.parent.name == "saved_plots":
                raise OSError("read-only file system")
            return real(path, data)

        monkeypatch.setattr(Path, "write_bytes", refuse)
    if case == "raises":
        def boom(*_a, **_k):
            raise RuntimeError("boom")

        monkeypatch.setattr(controller, "save_figure_to_gallery", boom)
    if case == "lookalike":
        monkeypatch.setattr(controller, "save_figure_to_gallery", lambda *a, **k: Outcome(True, LOOKALIKE))
    return ctx, window


def _toasts(monkeypatch) -> list:
    from widgets.toast import Toast

    toasts: list = []
    monkeypatch.setattr(Toast, "show_message",
                        lambda _parent, text, *, kind="neutral", **_k: toasts.append((text, kind)))
    return toasts


@pytest.mark.parametrize("control", ["panel button", "figure button", "Share menu"])
@pytest.mark.parametrize("case, shown", [
    ("saved", ("Saved “A title” to Saved Plots", "success")),
    ("no dataset", (NO_DATASET, "danger")),
    ("unwritable", (NOT_WRITTEN, "danger")),
    ("raises", ("Save failed: boom", "danger")),
    ("lookalike", (LOOKALIKE, "success")),
])
def test_a_plot_s_save_controls_tell_the_user_what_happened(monkeypatch, qtbot, tmp_path, control, case, shown):
    from PySide6.QtWidgets import QVBoxLayout, QWidget

    from review.core.ui_helpers import build_plot_save_menu
    from review.features.saved_plots.controller import wire_save_to_gallery
    from widgets.plot_card import PlotCard

    ctx, window = _shell(qtbot, monkeypatch, tmp_path, case)
    toasts = _toasts(monkeypatch)
    host = QWidget()
    window.setCentralWidget(host)
    card = PlotCard(figsize=(3, 2))
    QVBoxLayout(host).addWidget(card)
    ax = card.figure.add_subplot(1, 1, 1)
    ax.plot([0, 1], [0, 1])
    ax.set_title("A title")
    card.figure.suptitle("A title")
    wire_save_to_gallery(ctx, card, "Bar Plots")
    ctx.widgets.register("_saved_probe_card", card)

    if control == "panel button":
        card._hover_ax = ax
        card._save_btn.click()
    elif control == "figure button":
        card._save_fig_btn.click()
    else:
        _button, menu, _data = build_plot_save_menu(
            ctx, host, card_key="_saved_probe_card", data_label="Data", data_cb=lambda: None, cells_cb=lambda: None)
        next(a for a in menu.actions() if a.text() == "Save to Saved Plots").trigger()

    assert toasts == [shown]


@pytest.mark.parametrize("case, said", [
    ("saved", "Saved “Image grid (2×3)” to Saved Plots"),
    ("no dataset", NO_DATASET),
    ("unwritable", NOT_WRITTEN),
    ("lookalike", LOOKALIKE),
])
def test_the_image_table_s_save_entry_says_what_happened(monkeypatch, qtbot, tmp_path, case, said):
    from PySide6.QtGui import QAction
    from PySide6.QtWidgets import QWidget

    from review.features.image_browser.image_table import export, tab_view

    ctx, window = _shell(qtbot, monkeypatch, tmp_path, case)
    host = QWidget()
    window.setCentralWidget(host)
    tab_view.build_image_table_tab(ctx, host)
    fig = Figure(figsize=(3, 2))
    fig.add_subplot(1, 1, 1).plot([0, 1], [0, 1])
    monkeypatch.setattr(export, "_build_export_figure", lambda _ctx, **_k: (fig, {"_dpi": 72}))
    statuses: list = []
    window._set_status = statuses.append
    entry = [a for a in host.findChildren(QAction) if a.text() == "Save to Saved Plots"]
    assert len(entry) == 1

    entry[0].trigger()

    assert statuses == [said]


def test_a_save_handler_that_returns_no_outcome_is_shown_as_a_failure(monkeypatch, qtbot):
    from widgets.plot_card import PlotCard

    toasts = _toasts(monkeypatch)
    card = PlotCard(figsize=(3, 2))
    qtbot.addWidget(card)
    card.figure.add_subplot(1, 1, 1).plot([0, 1], [0, 1])
    card.set_save_handler(lambda *_a: "Saved")

    card._save_fig_btn.click()

    assert toasts == [("Save failed: 'str' object has no attribute 'message'", "danger")]
