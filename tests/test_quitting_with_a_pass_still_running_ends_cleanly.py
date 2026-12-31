"""Quitting while a background thread is still running ends the process with its own exit code, never with an abort.

Qt aborts the process when a running ``QThread`` is destroyed, which the end of the interpreter does to one still
inside a well. Each case runs in a child process, through the application's own ``main``.
"""

from __future__ import annotations

import os
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from core.worker_bridge import EXIT_WAIT_S                                           # noqa: E402

REPO = Path(__file__).resolve().parent.parent

#: ``allwell.main`` on a gated dataset, closing its windows once the load's gating pass is inside its first well, which
#: it stays in for ``argv[2]`` seconds. With a non-zero ``argv[3]`` the event loop is left with that code instead.
_QUIT = """
    import atexit, json, sys, threading, time
    from pathlib import Path

    from tests.fixtures.mini_dataset import build_mini_dataset

    data, hold, code = build_mini_dataset(Path(sys.argv[1])), float(sys.argv[2]), int(sys.argv[3])
    sidecar = data / "pipeline_info.json"
    sidecar.write_text(json.dumps({**json.loads(sidecar.read_text()), "cell_gating": {"fluor_gates": {"gfp": 0.001}}}))
    sys.argv = ["allwell.py", "--data_dir", str(data)]
    import allwell
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication
    from review.features.home.cell_gating import controller
    from startup import boot_diag

    reached, real = threading.Event(), controller.apply_fluor_gating

    def gate(df, **config):
        if not reached.is_set():
            reached.set()
            threading.Event().wait(hold)
            print("the held well was gated", flush=True)
        return real(df, **config)

    controller.apply_fluor_gating = gate
    announce = boot_diag.announce_previous_ending

    def then_close():
        announce()
        # Between these two lines run the handlers ``main`` registered, the exit past running threads among them.
        atexit.register(print, "atexit handlers ran", flush=True)
        atexit.register(lambda: print("atexit began", time.time(), flush=True))
        timer = QTimer(QApplication.instance())

        def poll():
            if reached.is_set():
                timer.stop()
                print("closing", time.time(), flush=True)
                if code:
                    QApplication.instance().exit(code)
                else:
                    QApplication.instance().closeAllWindows()

        timer.timeout.connect(poll)
        timer.start(10)

    boot_diag.announce_previous_ending = then_close
    atexit.register(lambda: print("exit handlers ended", time.time(), flush=True))     # registered first, runs last
    allwell.main()
"""


def _run(tmp_path, source: str, *args) -> subprocess.CompletedProcess:
    script = tmp_path / "child.py"
    script.write_text(textwrap.dedent(source), encoding="utf-8")
    env = {**os.environ, "HOME": str(tmp_path), "QT_QPA_PLATFORM": "offscreen", "PYTHONPATH": str(REPO),
           "PYTHONUNBUFFERED": ""}
    return subprocess.run([sys.executable, str(script), *args], cwd=REPO, capture_output=True, text=True,
                          timeout=120, env=env)


def _quit_with_a_pass_held(tmp_path, hold: float, code: int = 0) -> tuple[float, bool]:
    """Run :data:`_QUIT`; return the seconds from closing the window to the end of the process, and whether the held
    well's gating ran to its end."""
    child = _run(tmp_path, _QUIT, str(tmp_path / "data"), str(hold), str(code))
    ended = time.time()

    assert child.returncode == code, (child.returncode, child.stderr[-3000:])
    assert "atexit handlers ran" in child.stdout, child.stdout[-2000:]
    closing = [line for line in child.stdout.splitlines() if line.startswith("closing ")]
    return ended - float(closing[0].split()[1]), "the held well was gated" in child.stdout


def test_a_pass_that_outlasts_the_limit_is_left_and_the_process_ends_with_its_exit_code(tmp_path):
    took, gated = _quit_with_a_pass_held(tmp_path, 100.0)

    assert EXIT_WAIT_S <= took < EXIT_WAIT_S + 10 and not gated, (took, gated)


def test_a_pass_that_ends_within_the_limit_is_waited_for(tmp_path):
    took, gated = _quit_with_a_pass_held(tmp_path, 2.0)

    assert took < EXIT_WAIT_S and gated, (took, gated)


def test_an_ordinary_quit_waits_for_nothing(tmp_path):
    child = _run(tmp_path, _QUIT, str(tmp_path / "data"), "0", "0")
    assert child.returncode == 0, (child.returncode, child.stderr[-3000:])
    at = {line.rsplit(" ", 1)[0]: float(line.rsplit(" ", 1)[1]) for line in child.stdout.splitlines()
          if line.startswith(("closing ", "atexit began ", "exit handlers ended "))}

    assert at["exit handlers ended"] - at["atexit began"] < 1.0, at


def test_a_quit_past_a_held_pass_keeps_the_event_loop_s_exit_code(tmp_path):
    took, gated = _quit_with_a_pass_held(tmp_path, 100.0, code=7)

    assert not gated, took


#: ``allwell.main`` failing while it builds its window, after a thread has been started.
_NEVER_STARTED = """
    import sys, threading
    from PySide6.QtCore import QThread

    import allwell
    from core import worker_bridge

    worker_bridge.EXIT_WAIT_S = 0.5
    reached = threading.Event()

    class Held(QThread):
        def run(self):
            reached.set()
            threading.Event().wait(100)

    def cannot(**_kwargs):
        thread = Held()
        worker_bridge.keep_until_finished(thread)
        thread.start()
        assert reached.wait(20)
        raise RuntimeError("the window cannot be built")

    allwell.AllWellApp = cannot
    sys.excepthook = sys.__excepthook__        # the app's own opens a dialog, which nobody is here to close
    sys.argv = ["allwell.py"]
    allwell.main()
"""


def test_a_start_that_fails_with_a_thread_running_ends_with_a_failure(tmp_path):
    child = _run(tmp_path, _NEVER_STARTED)

    assert "the window cannot be built" in child.stderr and "still running" in child.stderr, child.stderr[-3000:]
    assert child.returncode == 1, child.returncode


#: Two threads that outlive the exit, and a log that is only written when logging is shut down.
_TWO_HELD = """
    import atexit, logging, logging.handlers, sys, threading, time
    from PySide6.QtCore import QThread
    from PySide6.QtWidgets import QApplication

    qapp = QApplication([])
    from core import worker_bridge

    buffered = logging.handlers.MemoryHandler(1000, flushLevel=logging.CRITICAL,
                                              target=logging.FileHandler(sys.argv[1]))
    logging.getLogger().addHandler(buffered)
    worker_bridge.EXIT_WAIT_S = 3.0
    atexit.register(worker_bridge.exit_past_running_threads, [3])

    class Held(QThread):
        def __init__(self):
            super().__init__()
            self.reached = threading.Event()

        def run(self):
            self.reached.set()
            threading.Event().wait(100)

    for _ in range(2):
        thread = Held()
        worker_bridge.keep_until_finished(thread)
        thread.start()
        assert thread.reached.wait(20)
    atexit.register(lambda: print(time.time(), flush=True))     # runs first
    sys.exit(0)
"""


def test_the_limit_is_for_all_threads_together_and_the_log_says_so(tmp_path):
    log = tmp_path / "exit.log"
    child = _run(tmp_path, _TWO_HELD, str(log))
    ended = time.time()

    assert child.returncode == 3, (child.returncode, child.stderr[-3000:])
    took = ended - float(child.stdout.split()[0])
    assert 3.0 <= took < 5.0, took
    assert "Held, Held still running after 3s" in log.read_text()


#: A job thread of the progress runner, stopped at teardown while it is still inside its work, and then an exit with a
#: status of its own.
_JOB = """
    import atexit, sys, threading
    from types import SimpleNamespace

    from PySide6.QtWidgets import QApplication

    qapp = QApplication([])
    from core import worker_bridge
    from review.core import progress_jobs

    atexit.register(worker_bridge.exit_past_running_threads, [3])
    atexit.register(print, "later handlers ran")        # runs first; its line is still in the buffer at the early end
    worker_bridge.EXIT_WAIT_S = 0.5
    slot = SimpleNamespace(runner=None, stop=None)
    ctx = SimpleNamespace(runtime=SimpleNamespace(jobs=slot), window=None)
    reached = threading.Event()

    def work(_report):
        reached.set()
        threading.Event().wait(100)

    progress_jobs.run_in_background(ctx, title="t", text="t", work=work, on_done=lambda _r: None)
    assert reached.wait(20)
    slot.stop()
    ctx = slot = None
    print("quitting")
    sys.exit(3)
"""


def test_a_job_thread_still_working_at_exit_does_not_abort_the_process(tmp_path):
    child = _run(tmp_path, _JOB)

    assert child.stdout.split("\n")[:2] == ["quitting", "later handlers ran"] and child.returncode == 3, (child.returncode, child.stderr[-3000:])


#: The pane in a window of its own arms the same exit: its ``main`` with a thread that outlives the window.
_PANE = """
    import sys, threading
    from PySide6.QtCore import QThread, QTimer
    from PySide6.QtWidgets import QApplication

    qapp = QApplication([])
    from core import worker_bridge
    from review import runtime_app

    worker_bridge.EXIT_WAIT_S = 0.5
    reached = threading.Event()

    class Held(QThread):
        def run(self):
            reached.set()
            threading.Event().wait(100)

    thread = Held()

    def start_and_close():
        worker_bridge.keep_until_finished(thread)
        thread.start()
        assert reached.wait(20)
        qapp.closeAllWindows()

    QTimer.singleShot(200, start_and_close)
    sys.argv = ["pane"]
    runtime_app.main()
    print("returned", flush=True)
"""


def test_the_pane_in_its_own_window_ends_the_same_way(tmp_path):
    child = _run(tmp_path, _PANE)

    assert child.stdout.strip() == "returned" and child.returncode == 0, (child.returncode, child.stderr[-3000:])
