"""One Datasets job, run in this process through ``allwell.main``, and the window closed half way through it.

Run by ``tests/test_closing_while_a_datasets_job_runs.py`` as ``python tests/_closing_case.py <job> <folder> <hold>
<answer> [<limit>]``; *limit* stands for ``core.worker_bridge.EXIT_WAIT_S``, to keep a test short. The job is held inside one of its own steps for *hold* seconds, the window is closed by its own close, and
*answer* (``close`` or ``cancel``) is given to whatever the close asks. What is printed is read by the test.
"""

from __future__ import annotations

import faulthandler
import json
import os
import sys
import threading
import time
import zipfile
from pathlib import Path

import numpy as np
import tifffile

WELLS = [f"{row}{column:02d}" for row in "AB" for column in range(1, 7)]
reached, released = threading.Event(), threading.Event()


def _hold(seconds: float) -> None:
    """Wait *seconds* the first time, or until released; nothing is held after that."""
    reached.set()
    if not released.wait(seconds):
        released.set()


def _hold_publishing(seconds: float, after: int = 2) -> None:
    """Every well archive published off the GUI thread after the first *after* waits before it is published."""
    real, count, lock = os.replace, [0], threading.Lock()

    def replace(source, target, *args, **kwargs):
        if str(target).endswith(".zip") and threading.current_thread() is not threading.main_thread():
            with lock:
                count[0] += 1
                held = count[0] > after
            if held:
                _hold(seconds)
        return real(source, target, *args, **kwargs)

    os.replace = replace


def _dataset(root: Path, timepoints=("0h", "1h")) -> str:
    from tests.fixtures.dataset_builder import build_dataset

    return str(build_dataset(root, wells=WELLS, timepoints=list(timepoints), real_images=True))


def _raw(root: Path, tag: str) -> str:
    """A dataset holding only ``in/``, as a converter leaves it."""
    from tests.test_concatenate_in_place import _raw as raw_plate

    return str(raw_plate(root, wells=WELLS, timepoints=("0h",), tag=tag))


def _loose(root: Path) -> str:
    root.mkdir(parents=True)
    for well in WELLS:
        for tp in ("t001", "t002"):
            tifffile.imwrite(root / f"exp_GFP_{well}_F001_{tp}.tif", np.zeros((4, 4), np.uint16))
    return str(root)


def concatenate(folder, hold):
    spec = {"dataset1": _dataset(folder / "one"), "dataset2": _dataset(folder / "two"), "destination": str(folder / "out_ds")}
    _hold_publishing(hold)
    return "concatenate", lambda c: c.start_from_queue(spec)


def in_place(folder, hold):
    from datasets.concatenate import in_place as module

    spec = {"dataset1": _raw(folder / "one", "d1"), "dataset2": _raw(folder / "two", "d2"), "in_place": True, "gap": "1"}
    real, count = module._append_well, [0]

    def append(run, item, **kwargs):
        real(run, item, **kwargs)
        count[0] += 1
        if count[0] > 2:
            _hold(hold)

    module._append_well = append
    return "concatenate", lambda c: c.start_from_queue(spec)


def undo(folder, hold):
    """An addition cut off by the death of the process adding it, then undone by Concatenate's second worker."""
    from tests._append_crash import crash_append
    from util import zip_append

    one = _raw(folder / "one", "d1")
    crash_append(Path(one) / "in" / "A01.zip", "after")
    real = zip_append.recover

    def recover(*args, **kwargs):
        _hold(hold)
        return real(*args, **kwargs)

    zip_append.recover = recover
    return "concatenate", lambda c: c._start_undo(one, "undo")


def merge_plates(folder, hold):
    spec = {"dataset1": _dataset(folder / "one"), "dataset2": _dataset(folder / "two"),
            "destination": str(folder / "out_ds"), "remap_enabled": True, "remap_origin": "C01"}
    _hold_publishing(hold)
    return "merge_plates", lambda c: c.start_from_queue(spec)


def subset(folder, hold):
    spec = {"source": _dataset(folder / "one"), "destination": str(folder / "out_ds"), "wells": None,
            "timepoint_labels": ["0h"], "fovs": None}
    _hold_publishing(hold)
    return "subset", lambda c: c.start_from_queue(spec)


def convert(folder, hold):
    from tests._nd2_fixture import write_nd2

    folder.mkdir(exist_ok=True)
    write_nd2(folder / "plate.nd2", n_pos=8, n_t=2, well_names=[f"A{i}" for i in range(1, 9)])
    spec = {"source": str(folder / "plate.nd2"), "destination": str(folder / "out_ds"), "params": {}}
    _hold_publishing(hold)
    return "nd2_import", lambda c: c.start_from_queue(spec)


def zip_loose(folder, hold):
    spec = {"source": _loose(folder / "loose"), "destination": str(folder / "out_ds"), "in_place": False,
            "filename_schema": "experiment:channel:well:fov:timepoint", "filename_sep": "_"}
    _hold_publishing(hold)
    return "import_loose", lambda c: c.start_from_queue(spec)


def zip_in_place(folder, hold):
    spec = {"source": _loose(folder / "plate" / "in"), "destination": "", "in_place": True,
            "filename_schema": "experiment:channel:well:fov:timepoint", "filename_sep": "_"}
    _hold_publishing(hold)
    return "import_loose", lambda c: c.start_from_queue(spec)


def image_check(folder, hold):
    from datasets.import_loose import worker

    source, real = _loose(folder / "loose"), worker.unreadable_images

    def unreadable(files, **kwargs):
        _hold(hold)
        return real(files, **kwargs)

    worker.unreadable_images = unreadable

    def pick(controller):
        controller.page.set_source_path(source)
        controller.page._on_source_changed()

    return "import_loose", pick


def validate(folder, hold):
    spec = {"dataset": _dataset(folder / "one"), "apply_repair": False}
    real = zipfile.ZipFile.__init__

    def opened(self, *args, **kwargs):
        if threading.current_thread() is not threading.main_thread():
            _hold(hold)
        real(self, *args, **kwargs)

    zipfile.ZipFile.__init__ = opened
    return "validate", lambda c: c.start_from_queue(spec)


def watch_folder(folder, hold):
    (folder / "watched").mkdir(parents=True)
    spec = {"folder": str(folder / "watched"), "quiet_minutes": 60.0, "require_change": True}

    def start(controller):
        controller.start_from_queue(spec)
        reached.set()

    return "watch_folder", start


def sample(folder, hold):
    _hold_publishing(hold, after=1)
    return "demo_data", lambda c: c._start("synthetic", analyze_after=False)


def nothing(folder, hold):
    reached.set()
    return "watch_folder", lambda c: None


def main(job: str, folder: str, hold: str, answer: str, limit: str = "1") -> None:
    faulthandler.dump_traceback_later(60, exit=True)      # a hang says where, before the test gives up on it
    folder = Path(folder)
    sys.argv = ["allwell.py"]
    import allwell
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QMessageBox
    from startup import boot_diag
    from core import worker_bridge

    worker_bridge.EXIT_WAIT_S = float(limit)

    def question(parent, title, text, *args):
        print("ASKED", json.dumps([title, text]), flush=True)
        if answer == "finish":
            released.set()          # the job ends while the question is up, and its signals arrive under it
            end = time.monotonic() + 30
            while controller[0].is_busy() and time.monotonic() < end:
                time.sleep(0.05)
            QApplication.processEvents()
        return QMessageBox.Cancel if answer == "cancel" else QMessageBox.Close

    QMessageBox.question = staticmethod(question)
    controller: list = []
    announce = boot_diag.announce_previous_ending

    def then_close():
        announce()
        app = QApplication.instance()
        window = next(w for w in app.topLevelWidgets() if isinstance(w, allwell.AllWellApp))
        name, start = globals()[job](folder, float(hold))
        controller.append(window._datasets._controllers[name])
        timer = QTimer(app)

        def close_half_way():
            if not reached.is_set():
                return
            timer.stop()
            print("closing", time.time(), flush=True)
            queue = window._datasets._controllers["job_queue"].bridge
            closed = window.close()
            print("closed", closed, flush=True)
            print("queue", json.dumps([job.state for job in queue.queue.jobs]), flush=True)
            if not closed:
                print("still busy", controller[0].is_busy(), "visible", window.isVisible(), flush=True)
                released.set()
                done = QTimer(app)

                def when_done():
                    if not controller[0].is_busy():
                        done.stop()
                        print("the job ended by itself", window.isVisible(), flush=True)
                        app.exit(0)

                done.timeout.connect(when_done)
                done.start(20)

        timer.timeout.connect(close_half_way)

        def begin():
            start(controller[0])
            timer.start(20)

        QTimer.singleShot(0, begin)

    boot_diag.announce_previous_ending = then_close
    allwell.main()


if __name__ == "__main__":
    main(*sys.argv[1:])
