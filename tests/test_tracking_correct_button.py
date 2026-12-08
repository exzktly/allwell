"""Row L5: the *Correct tracks* button on the Tracking page, built by the registry's own builder.

Every case drives the page ``tests/_minimal_shell.py::build_page`` builds and reads what a person reads: the button's
menu as it is when opened (``aboutToShow``, which is what pressing the button does before the menu is drawn), the
send action's text, whether it is enabled, and its tooltip. The check of Motile Tracker's Python is stubbed by assigning
a :class:`MotileCheck` to ``ctx.widgets.get("_tr_roundtrip").check``, the attribute the menu reads.

The send action's two sentences about a session in progress or a return waiting are asserted with row L6
(``tests/test_tracking_roundtrip_session.py``), and the *Discard corrections* action with row L10 (tracker section 4).
"""

from __future__ import annotations

import json
import os
import stat
import threading

import pytest

from review.features.tracking._motile_env import VERIFIED_MOTILE_TRACKER, MotileCheck
from tests._minimal_shell import build_page
from tests.fixtures.tracked_dataset import build_tracked_dataset

pytest.importorskip("tifffile")

GOOD = MotileCheck(True, f"Motile Tracker {VERIFIED_MOTILE_TRACKER} found.", {})
SEND = "Correct {} · field {} in Motile Tracker"
LOCATION = "Set Motile Tracker location…"


@pytest.fixture(autouse=True)
def _fresh_memo():
    from review.data import track_store

    track_store.clear_memo()
    yield
    track_store.clear_memo()


def _page(qtbot, tmp_path, *, selected=("A02",), images=True, **kwargs):
    kwargs.setdefault("wells", ("A01", "A02", "B01"))
    kwargs.setdefault("with_images", True)
    ds = build_tracked_dataset(tmp_path / "ds", **kwargs)
    ctx, window, _frame, _bands = build_page(qtbot, "Tracking", ds.out_dir)
    if images:
        ctx.state.dataset.in_dir = ds.in_dir                # load_dataset leaves it unset
    ctx.state.selection.selected_wells = set(selected)
    from review.features.tracking._roundtrip_controller import MOTILE, set_editor_preference

    set_editor_preference(MOTILE)                       # these cases are about the Motile Tracker action leading the button
    rt = ctx.widgets.get("_tr_roundtrip")
    rt.check = GOOD
    return ctx, rt, ds


def _open(ctx):
    """What pressing the button does before the menu is drawn; returns ``{text: action}``."""
    menu = ctx.widgets.get("_tr_correct_btn").menu()
    menu.aboutToShow.emit()
    return {a.text(): a for a in menu.actions()}


def _send(ctx):
    actions = _open(ctx)
    [text] = [t for t in actions if t.startswith("Correct ") and t.endswith("in Motile Tracker")]
    return actions[text]


def _tracks_of(ctx, well, fov):
    from review.data import track_join

    table = track_join.load_for(ctx, well).table
    return int(table.loc[table["fov"].astype(str) == fov, "track_id"].iloc[0])


# --- the button is on the page, once -------------------------------------------------------------------------


def test_the_button_is_in_the_band_with_the_menu_the_row_lists(qtbot, tmp_path):
    ctx, rt, _ds = _page(qtbot, tmp_path)
    button = ctx.widgets.get("_tr_correct_btn")
    assert button.text().startswith("Correct tracks") and button.text().count("▾") == 1
    assert button.menu() is rt.menu
    assert rt.parent() is not None and rt.parent().isWidgetType()      # destroyed with the page
    assert list(_open(ctx)) == [SEND.format("A02", "001"), "Correct A02 · field 001 in All-Well…", LOCATION,
                                "Default editor: All-Well", "Default editor: Motile Tracker"]
    # Correct tracks leads the band's actions; Share, Display and Style are gathered into the tab group after it
    # (``finish_band`` moves them there whatever order they were added in, so their relative order is not asked here).
    from widgets.control_band import ControlBand

    band = button.parent()
    while not isinstance(band, ControlBand):
        band = band.parent()
    assert [type(w).__name__ for w in band.actions()] == ["QToolButton", "PageTabs"]
    assert band.actions()[0] is button


def test_a_session_in_progress_adds_the_cancel_action(qtbot, tmp_path):
    ctx, rt, _ds = _page(qtbot, tmp_path)
    rt.state = "open"
    assert list(_open(ctx)) == [SEND.format("A02", "001"), "Correct A02 · field 001 in All-Well…",
                                "Cancel the Motile Tracker session", LOCATION,
                                "Default editor: All-Well", "Default editor: Motile Tracker"]


# --- which field --------------------------------------------------------------------------------------------


def test_with_no_focus_the_first_tracked_well_of_the_selection_is_named(qtbot, tmp_path):
    """A01 is built untracked and sorts first: taking the first selected well whether or not it is tracked names it."""
    ctx, _rt, _ds = _page(qtbot, tmp_path, selected=("A01", "A02"), untracked=("A01",))
    send = _send(ctx)
    assert send.text() == "Correct A02 · field 001 in Motile Tracker"
    assert send.isEnabled() and send.toolTip() == send.text()


def test_a_focused_track_names_its_own_well_and_field(qtbot, tmp_path):
    ctx, _rt, _ds = _page(qtbot, tmp_path, selected=("A01", "A02"), untracked=("A01",))
    st = ctx.state.feature_slice("tracking")
    st.focus = ("B01", _tracks_of(ctx, "B01", "002"))
    assert _send(ctx).text() == "Correct B01 · field 002 in Motile Tracker"
    st.focus = None
    assert _send(ctx).text() == "Correct A02 · field 001 in Motile Tracker"


def test_a_focus_the_table_does_not_hold_falls_back_to_the_selection(qtbot, tmp_path):
    ctx, _rt, _ds = _page(qtbot, tmp_path)
    ctx.state.feature_slice("tracking").focus = ("B01", 99999)
    assert _send(ctx).text() == "Correct A02 · field 001 in Motile Tracker"


# --- why it is disabled: each cause alone ----------------------------------------------------------------------


def _assert_disabled(ctx, sentence):
    send = _send(ctx)
    assert not send.isEnabled()
    assert send.toolTip() == sentence
    assert ctx.widgets.get("_tr_correct_btn").toolTip() == sentence


def test_cause_1_no_selected_well_has_tracks(qtbot, tmp_path):
    ctx, _rt, _ds = _page(qtbot, tmp_path, selected=("A01",), untracked=("A01",))
    _assert_disabled(ctx, "There are no tracks to correct in the selected wells.")
    assert _send(ctx).text() == "Correct tracks in Motile Tracker"


def test_cause_2_the_field_is_out_of_date(qtbot, tmp_path):
    ctx, _rt, _ds = _page(qtbot, tmp_path, selected=("A01",), stale=("A01",))
    _assert_disabled(ctx, "The tracks of A01 · field 001 are out of date and cannot be corrected.")


def test_cause_3_the_input_archive_is_absent(qtbot, tmp_path):
    ctx, _rt, ds = _page(qtbot, tmp_path)
    assert _send(ctx).isEnabled()
    (ds.in_dir / "A02.zip").unlink()
    _assert_disabled(ctx, "The images of A02 are not on this machine, so its tracks cannot be sent for correction "
                          "(in/A02.zip was not found).")


def test_cause_3_the_output_archive_is_absent_and_is_named_second(qtbot, tmp_path):
    ctx, _rt, ds = _page(qtbot, tmp_path)
    (ds.out_dir / "A02_out.zip").unlink()
    _assert_disabled(ctx, "The images of A02 are not on this machine, so its tracks cannot be sent for correction "
                          "(A02_out.zip was not found).")


def test_cause_3_with_both_archives_absent_the_input_is_named_first(qtbot, tmp_path):
    ctx, _rt, ds = _page(qtbot, tmp_path)
    (ds.in_dir / "A02.zip").unlink()
    (ds.out_dir / "A02_out.zip").unlink()
    assert "(in/A02.zip was not found)" in _send(ctx).toolTip()


def test_cause_3_a_dataset_with_no_input_folder(qtbot, tmp_path):
    ctx, _rt, _ds = _page(qtbot, tmp_path, images=False)
    assert ctx.state.dataset.in_dir is None
    _assert_disabled(ctx, "The images of A02 are not on this machine, so its tracks cannot be sent for correction "
                          "(in/A02.zip was not found).")


def test_cause_4_the_movie_has_more_timepoints_than_motile_tracker_can_number(qtbot, tmp_path):
    ctx, _rt, ds = _page(qtbot, tmp_path)
    path = ds.out_dir / "tracks" / "A02_record.json"
    record = json.loads(path.read_text())
    record["parameters"]["node_id_base"] = 1_000_000_000          # 11 later timepoints: 11e9 is past 2,147,483,647
    path.write_text(json.dumps(record))
    _assert_disabled(ctx, "This field cannot be sent for correction: its movie has more timepoints than Motile "
                          "Tracker can number.")


def test_cause_7_the_check_says_no(qtbot, tmp_path):
    ctx, rt, _ds = _page(qtbot, tmp_path)
    rt.check = MotileCheck(False, "There is no file at /nowhere/python.")
    rt._key = rt._signature()
    _assert_disabled(ctx, "There is no file at /nowhere/python.")


def test_cause_7_while_the_check_runs_the_gui_thread_is_not_held(qtbot, tmp_path, monkeypatch):
    """The check is slow by nature (a subprocess): opening the menu must return at once with ``Checking…``, and the
    answer must arrive afterwards by itself."""
    from review.features.tracking import _roundtrip_controller as rc

    ctx, rt, _ds = _page(qtbot, tmp_path)
    release, started = threading.Event(), threading.Event()
    ran_on: list[int] = []

    def slow(path, **_k):
        ran_on.append(threading.get_ident())
        started.set()
        release.wait(20)
        return MotileCheck(False, "slow answer")

    monkeypatch.setattr(rc, "check_motile_python", slow)
    rt.check = None
    rt._key = None
    _assert_disabled(ctx, "Checking Motile Tracker…")
    assert started.wait(10)
    assert ran_on == [ran_on[0]] and ran_on[0] != threading.get_ident()
    _open(ctx)                                                      # opened again while it runs: no second check
    release.set()
    qtbot.waitUntil(lambda: rt.check is not None, timeout=10000)
    assert rt.check.message == "slow answer"
    assert len(ran_on) == 1
    # the answer reached the menu and the button's tooltip by itself, with nothing opened again
    button = ctx.widgets.get("_tr_correct_btn")
    [action] = [a for a in button.menu().actions() if a.text().startswith("Correct ") and a.text().endswith("in Motile Tracker")]
    assert action.toolTip() == "slow answer" and button.toolTip() == "slow answer"
    _assert_disabled(ctx, "slow answer")


def test_with_every_cause_clear_the_action_is_enabled_and_the_button_has_its_own_tip(qtbot, tmp_path):
    from review.features.tracking._roundtrip_controller import BUTTON_TIP

    ctx, _rt, _ds = _page(qtbot, tmp_path)
    send = _send(ctx)
    assert send.isEnabled() and send.toolTip() == send.text()      # Qt's default: no sentence of its own
    assert ctx.widgets.get("_tr_correct_btn").toolTip() == BUTTON_TIP


def test_the_first_cause_that_holds_is_the_one_shown(qtbot, tmp_path):
    ctx, rt, ds = _page(qtbot, tmp_path)
    (ds.in_dir / "A02.zip").unlink()
    rt.check = MotileCheck(False, "the check")
    rt._key = rt._signature()
    assert _send(ctx).toolTip().startswith("The images of A02")


# --- Motile Tracker's location ------------------------------------------------------------------------------


def _stub_python(tmp_path, version=VERIFIED_MOTILE_TRACKER):
    path = tmp_path / "py" / "python"
    path.parent.mkdir(exist_ok=True)
    payload = {"versions": {"motile-tracker": version, "funtracks": "2", "geff": "1", "napari": "0.6"},
               "found": {"motile_tracker": True, "funtracks": True, "geff": True, "napari": True}}
    path.write_text("#!/bin/sh\necho '" + json.dumps(payload) + "'\n")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


def test_setting_the_location_stores_it_checks_it_and_says_what_was_found(qtbot, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog

    from core.app_settings import app_settings

    ctx, rt, _ds = _page(qtbot, tmp_path)
    rt.check = None
    stub = _stub_python(tmp_path)
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (str(stub), ""))
    _open(ctx)[LOCATION].trigger()
    status = ctx.widgets.get("_tr_status")
    qtbot.waitUntil(lambda: status.text() == f"Motile Tracker {VERIFIED_MOTILE_TRACKER} found.", timeout=15000)
    assert app_settings().value("tracking/motile_python") == str(stub) and rt.motile_python == str(stub)
    assert rt.check.ok and _send(ctx).isEnabled()


def test_a_cancelled_dialog_changes_nothing(qtbot, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog

    ctx, rt, _ds = _page(qtbot, tmp_path)
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: ("", ""))
    _open(ctx)[LOCATION].trigger()
    assert rt.motile_python == "" and ctx.widgets.get("_tr_status").text() == "" and rt.check is GOOD


def test_the_check_is_run_again_when_the_pythons_file_time_changes(qtbot, tmp_path, monkeypatch):
    from review.features.tracking import _roundtrip_controller as rc

    ctx, rt, _ds = _page(qtbot, tmp_path)
    stub = _stub_python(tmp_path)
    from core.app_settings import app_settings

    app_settings().setValue("tracking/motile_python", str(stub))
    calls: list[str] = []

    def counted(path, **_k):
        calls.append(path)
        return GOOD

    monkeypatch.setattr(rc, "check_motile_python", counted)
    rt.check = None
    rt._key = None
    _open(ctx)
    qtbot.waitUntil(lambda: rt.check is GOOD, timeout=10000)
    _open(ctx)
    assert calls == [str(stub)]                                     # held: not run again
    os.utime(stub, (1_000_000_000, 1_000_000_000))                  # the interpreter was replaced
    _open(ctx)
    qtbot.waitUntil(lambda: len(calls) == 2 and rt.check is GOOD, timeout=10000)
    assert calls == [str(stub), str(stub)]


# --- the button's own tooltip, computed when it is hovered ----------------------------------------------------------


def _hover(button):
    from PySide6.QtCore import QEvent, QPoint
    from PySide6.QtGui import QHelpEvent
    from PySide6.QtWidgets import QApplication

    QApplication.sendEvent(button, QHelpEvent(QEvent.ToolTip, QPoint(2, 2), button.mapToGlobal(QPoint(2, 2))))
    return button.toolTip()


def test_hovering_the_button_states_why_sending_is_disabled_as_of_now(qtbot, tmp_path):
    from review.features.tracking._roundtrip_controller import BUTTON_TIP

    ctx, _rt, _ds = _page(qtbot, tmp_path, selected=("A02",), untracked=("A01",))
    button = ctx.widgets.get("_tr_correct_btn")
    assert _hover(button) == BUTTON_TIP
    ctx.state.selection.selected_wells = {"A01"}                # an untracked well: nothing to correct
    assert _hover(button) == "There are no tracks to correct in the selected wells."
    ctx.state.selection.selected_wells = {"A02"}
    assert _hover(button) == BUTTON_TIP


def test_the_page_s_refresh_reads_no_well_and_the_hover_does(qtbot, tmp_path, monkeypatch):
    """Row J1: the page's refresh and activation read no well. Only the hover and the menu do."""
    from review.data import track_store

    ctx, _rt, _ds = _page(qtbot, tmp_path)
    calls: list[str] = []
    real = track_store.load_well_tracks

    def spy(out_dir, well, **kw):
        calls.append(well)
        return real(out_dir, well, **kw)

    monkeypatch.setattr(track_store, "load_well_tracks", spy)
    ctx.widgets.get("_tr_refresh_controls")()
    assert calls == []
    _hover(ctx.widgets.get("_tr_correct_btn"))
    assert calls == ["A02"]


# --- the enabled action, which answer counts, and what the check is given ------------------------------------------


def test_pressing_the_enabled_action_sends_the_field_it_names(qtbot, tmp_path):
    """The action's slot is the session's ``send_field`` with the well and field the action's text names; what the
    session then does is ``tests/test_tracking_roundtrip_session.py``'s."""
    ctx, rt, _ds = _page(qtbot, tmp_path)
    sent = []
    rt.send_field = lambda well, fov: sent.append((well, fov))
    send = _send(ctx)
    assert send.isEnabled()
    send.trigger()
    assert sent == [("A02", "001")]


def _stub_printing(tmp_path, name, version_expr, gate=None):
    """A Python that answers as Motile Tracker's, with *version_expr* (shell text) as its version; with *gate* it
    waits until that file exists."""
    path = tmp_path / name
    wait = f"while [ ! -e '{gate}' ]; do sleep 0.05; done\n" if gate else ""
    path.write_text(
        "#!/bin/sh\n" + wait
        + 'printf \'{"versions": {"motile-tracker": "%s"}, "found": {"motile_tracker": true, "funtracks": true, '
        '"geff": true, "napari": true}}\' ' + version_expr + "\n")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return str(path)


def test_an_answer_for_a_path_since_replaced_is_thrown_away(qtbot, tmp_path):
    ctx, rt, _ds = _page(qtbot, tmp_path)
    gate = tmp_path / "gate"
    slow = _stub_printing(tmp_path, "slow_python", '"A answer"', gate)
    fast = _stub_printing(tmp_path, "fast_python", '"B answer"')
    rt.check = None
    rt.set_motile_python(slow)
    rt.set_motile_python(fast)
    qtbot.waitUntil(lambda: rt.check is not None, timeout=15000)
    assert rt.check.versions["motile-tracker"] == "B answer"
    gate.write_text("")                                         # the first path answers late
    qtbot.wait(1500)
    assert rt.check.versions["motile-tracker"] == "B answer"
    assert ctx.widgets.get("_tr_status").text() == rt.check.message
    assert rt.check.message.startswith("Motile Tracker B answer found.")


def test_the_check_is_given_neither_qt_s_platform_nor_python_s_path(tmp_path, monkeypatch):
    """The child answers with what it was given, so the check must have been made with ``child_environment()``."""
    from review.features.tracking._motile_env import check_motile_python

    stub = _stub_printing(tmp_path, "python", '"qt=$QT_QPA_PLATFORM path=$PYTHONPATH"')
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("PYTHONPATH", "/allwell/own")
    got = check_motile_python(stub)
    assert got.versions["motile-tracker"] == "qt= path="
