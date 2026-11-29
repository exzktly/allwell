"""Home › Cell Gating's two plain commands are specs (``review/features/home/cell_gating/controls.py``), pressed through
the real tab builder: Optimize ON cutoff opens the optimizer window, and both buttons keep their registry names.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from tests.test_cell_gating_layout import _build  # noqa: E402


@pytest.mark.slow
def test_optimize_opens_the_optimizer_and_both_commands_are_bound_to_the_page(loaded_app, qtbot, monkeypatch):
    from review.features.home.cell_gating import controls

    ctx = loaded_app._ctx
    opened: list = []
    monkeypatch.setattr(controls, "show_optimizer_window", lambda c: opened.append(c))
    _build(ctx, qtbot)
    binder = ctx.widgets.get("_cell_gating_binder")
    assert binder.widget("optimize") is ctx.widgets.get("_cell_gating_open_optimizer_btn")
    assert binder.widget("jump_cdf") is ctx.widgets.get("_cell_gating_jump_cdf_btn")
    ctx.widgets.get("_cell_gating_open_optimizer_btn").click()
    assert opened == [ctx]
