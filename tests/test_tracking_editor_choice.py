"""Row P1: the editor preference and the two actions of the *Correct tracks* button, through the page's real builder.

The button is built by ``tests/_minimal_shell.py::build_page`` (the registry's own builder) and read as a person reads it:
the menu as it is when it opens (``aboutToShow``), each action's text, enabled state and tooltip, and what pressing one
calls. The preference is the real ``tracking/editor`` setting in the per-test settings file.
"""

from __future__ import annotations

import pytest

from review.features.tracking._motile_env import VERIFIED_MOTILE_TRACKER, MotileCheck
from review.features.tracking._roundtrip_controller import (
    ALL_WELL, EDITOR_NOT_BUILT, MOTILE, editor_preference, set_editor_preference,
)
from tests._minimal_shell import build_page
from tests.fixtures.tracked_dataset import build_tracked_dataset

pytest.importorskip("tifffile")

GOOD = MotileCheck(True, f"Motile Tracker {VERIFIED_MOTILE_TRACKER} found.", {})
ALL_WELL_ACTION = "Correct A02 · field 001 in All-Well…"
MOTILE_ACTION = "Correct A02 · field 001 in Motile Tracker"


@pytest.fixture(autouse=True)
def _fresh_memo():
    from review.data import track_store

    track_store.clear_memo()
    yield
    track_store.clear_memo()


def _page(qtbot, tmp_path):
    ds = build_tracked_dataset(tmp_path / "ds", wells=("A01", "A02", "B01"), with_images=True)
    ctx, _window, _frame, _bands = build_page(qtbot, "Tracking", ds.out_dir)
    ctx.state.dataset.in_dir = ds.in_dir
    ctx.state.selection.selected_wells = {"A02"}
    rt = ctx.widgets.get("_tr_roundtrip")
    rt.check = GOOD
    return ctx, rt


def _open(ctx):
    menu = ctx.widgets.get("_tr_correct_btn").menu()
    menu.aboutToShow.emit()
    return {a.text(): a for a in menu.actions()}


def test_the_default_is_all_well_and_it_leads_the_menu_disabled_with_its_reason(qtbot, tmp_path):
    ctx, rt = _page(qtbot, tmp_path)
    rt.editor_opener = None                       # no editor attached: the page attaches the in-app one when it is built
    assert editor_preference() == ALL_WELL
    actions = _open(ctx)
    assert list(actions)[:2] == [ALL_WELL_ACTION, MOTILE_ACTION]
    editor = actions[ALL_WELL_ACTION]
    assert not editor.isEnabled() and editor.toolTip() == EDITOR_NOT_BUILT == "The in-app editor is not built yet."
    assert actions[MOTILE_ACTION].isEnabled()                                   # its own reasons are untouched
    assert ctx.widgets.get("_tr_correct_btn").toolTip() == EDITOR_NOT_BUILT       # the leading action's reason


def test_choosing_motile_tracker_on_the_data_page_stores_the_setting_and_makes_it_lead(qtbot, tmp_path):
    """The preference is a control on the page's Data panel (a menu holds commands only), and the menu holds no setting."""
    from core.app_settings import app_settings

    ctx, _rt = _page(qtbot, tmp_path)
    seg = ctx.widgets.get("_tr_editor_seg")
    assert seg.count() == 2
    assert seg.currentData() == ALL_WELL
    assert not any(a.isCheckable() for a in _open(ctx).values())
    seg.setCurrentIndex(1)                                                       # Motile Tracker, as a click picks it
    assert app_settings().value("tracking/editor") == MOTILE == editor_preference()
    actions = _open(ctx)
    assert list(actions)[:2] == [MOTILE_ACTION, ALL_WELL_ACTION]
    assert "Motile Tracker" in ctx.widgets.get("_tr_correct_btn").toolTip()


def test_an_unknown_stored_value_reads_as_the_default():
    from core.app_settings import app_settings

    app_settings().setValue("tracking/editor", "emacs")
    assert editor_preference() == ALL_WELL
    with pytest.raises(ValueError):
        set_editor_preference("emacs")


def test_an_attached_editor_enables_the_action_and_pressing_it_hands_over_the_field(qtbot, tmp_path):
    ctx, rt = _page(qtbot, tmp_path)
    opened = []
    rt.editor_opener = lambda well, fov: opened.append((well, fov))
    action = _open(ctx)[ALL_WELL_ACTION]
    assert action.isEnabled() and action.toolTip() != EDITOR_NOT_BUILT
    action.trigger()
    assert opened == [("A02", "001")]


def test_the_button_still_draws_one_arrow_with_either_editor_leading(qtbot, tmp_path):
    ctx, _rt = _page(qtbot, tmp_path)
    button = ctx.widgets.get("_tr_correct_btn")
    for which in (ALL_WELL, MOTILE):
        set_editor_preference(which)
        _open(ctx)
        assert button.text() == "Correct tracks ▾" and button.property("menuIndicator") == "none"
