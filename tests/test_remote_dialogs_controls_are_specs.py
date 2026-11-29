"""The Analyze pane's remote dialogs: their foot rows and fields are specs on a typed state (``analyze/dialog_controls.py``).

Driven through the real dialogs (``test_remote_dialogs_follow_the_design_language.py`` builds the same ones), and read at what
a person sees and what the dialog does when they press.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6")

from ui.controls.binding import bound_of  # noqa: E402


class _Probe:
    """A scheduler test that never answers: the window stays open until the test ends it."""

    def __init__(self) -> None:
        import threading

        self.cancelled = threading.Event()
        self.returned = threading.Event()

    def run(self, on_line):
        self.cancelled.wait(5)
        self.returned.set()
        from services.scheduler_probe import ProbeResult

        return ProbeResult(returncode=None, output=[])

    def cancel(self) -> None:
        self.cancelled.set()


def test_the_scheduler_test_s_one_button_is_a_spec_that_reads_cancel_then_close(qtbot):
    from analyze.scheduler_test_dialog import SchedulerTestDialog
    from services.scheduler_probe import ProbeResult

    probe = _Probe()
    dlg = SchedulerTestDialog(None, probe, "hpc")
    qtbot.addWidget(dlg)
    assert bound_of(dlg._close_btn).spec.id == "scheduler_close" and dlg._close_btn.text() == "Cancel"
    dlg._on_done(ProbeResult(returncode=0, output=[]))
    assert dlg._close_btn.text() == "Close"
    dlg._close_btn.click()
    assert dlg.result() == dlg.Rejected
    qtbot.waitUntil(probe.returned.is_set, timeout=5000)


def test_the_granted_node_log_buttons_are_specs_that_press_their_commands(qtbot):
    from analyze.granted_node_log_dialog import GrantedNodeLogDialog

    node = SimpleNamespace(transcript=SimpleNamespace(lines=lambda: ["sent"], subscribe=lambda _cb: (lambda: None)),
                           read_remote_log=lambda: "held")
    dlg = GrantedNodeLogDialog(None, node, "hpc")
    qtbot.addWidget(dlg)
    assert [bound_of(b).spec.id for b in (dlg._refresh_btn, dlg._copy_btn, dlg._close_btn)] == [
        "granted_refresh", "granted_copy", "granted_close"]
    from PySide6.QtWidgets import QApplication

    dlg._copy_btn.click()
    assert "sent" in QApplication.clipboard().text()
    dlg._close_btn.click()
    assert not dlg.isVisible()
