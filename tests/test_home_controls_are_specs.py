"""Home › Overview's two quiet commands are specs (``review/features/home/controls.py``), pressed through the page the app
builds (``build_home_overview`` against a loaded dataset): each runs the Home action it names.
"""
from __future__ import annotations

from tests.test_home_phone_layout import _overview


def test_reload_and_the_health_recheck_run_their_home_actions(shell_ctx, qtbot, monkeypatch):
    from review.features.home import controller

    ctx, _scroll = _overview(shell_ctx, qtbot, width=1200)
    ran: list[str] = []
    monkeypatch.setattr(controller, "run_home_action", lambda c, key: ran.append(key))
    binder = ctx.widgets.get("_home_binder")
    assert binder.widget("reload") is ctx.widgets.get("_home_action_reload")
    assert binder.widget("validate") is ctx.widgets.get("_home_validate_btn")
    ctx.widgets.get("_home_action_reload").click()
    ctx.widgets.get("_home_validate_btn").click()
    assert ran == ["reload", "validate"]
    assert [b.property("variant") for b in (ctx.widgets.get("_home_action_reload"),
                                             ctx.widgets.get("_home_validate_btn"))] == ["quiet", "quiet"]
