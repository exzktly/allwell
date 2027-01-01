"""What the close asks Datasets about, and what a job that is stopped or cut off leaves in its folder."""

from __future__ import annotations

import tempfile
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("PySide6")
tifffile = pytest.importorskip("tifffile")

from datasets.core.cancellation import is_cancelled                      # noqa: E402
from datasets.demo_data import demo_data_compute, synthetic_compute      # noqa: E402
from datasets.import_loose import apply, resume                          # noqa: E402
from domain.unfinished_dataset import SAMPLE, unfinished_note            # noqa: E402

SCHEMA = "experiment:channel:well:fov:timepoint"


def _loose(folder: Path) -> Path:
    folder.mkdir(parents=True)
    for well in ("A01", "A02", "A03"):
        tifffile.imwrite(folder / f"exp_GFP_{well}_F001_t001.tif", np.zeros((4, 4), np.uint16))
    return folder


def _zip(folder: Path, **kwargs):
    return apply.convert_in_place(folder, filename_schema=SCHEMA, filename_sep="_", **kwargs)


@pytest.mark.parametrize("named", ["plate", "plate/in"])
def test_a_stop_between_wells_marks_the_dataset_and_running_again_finishes_it(tmp_path, named):
    folder, root = _loose(tmp_path / named), tmp_path / "plate"
    asked = []

    with pytest.raises(ValueError) as stop:
        _zip(folder, is_cancelled=lambda: asked.append(1) or len(asked) > 1)

    assert is_cancelled(stop.value) and len(list(folder.glob("*.zip"))) == 1
    assert "Zip Loose Folder in Datasets was writing this dataset" in unfinished_note(root)

    _zip(folder)

    assert not unfinished_note(root) and sorted(p.name for p in (root / "in").glob("*.zip")) == ["A01.zip", "A02.zip", "A03.zip"]


def test_a_run_that_fails_before_it_changes_anything_leaves_no_mark(tmp_path, monkeypatch):
    folder = _loose(tmp_path / "plate")
    from datasets.import_loose import zipper

    def fails(*_args, **_kwargs):
        raise RuntimeError("the zipper did not start")

    monkeypatch.setattr(zipper, "run_zipper", fails)
    with pytest.raises(RuntimeError):
        _zip(folder)

    assert not unfinished_note(folder)


def test_zipping_in_place_leaves_the_mark_of_a_conversion_into_the_folder(tmp_path):
    """That mark holds the settings its resume is matched on, and it is not this run's to take away."""
    folder = _loose(tmp_path / "plate")
    resume.begin(folder, {"source": "elsewhere"})

    _zip(folder)

    assert "source" in (folder / resume.IN_PROGRESS_MARKER).read_text()


@pytest.mark.parametrize("cancelled", [False, True])
def test_a_sample_is_marked_while_it_is_filled_and_not_after(tmp_path, cancelled):
    dest, inside = tmp_path / "sample", []

    def fill():
        with demo_data_compute._new_dataset(dest, lambda: cancelled):
            inside.append(unfinished_note(dest))
            if cancelled:
                raise ValueError("stopped")

    if cancelled:
        with pytest.raises(demo_data_compute.PrepareCancelled):
            fill()
        assert not dest.exists(), "a cancelled preparation keeps nothing"
    else:
        fill()
        assert dest.is_dir() and not (dest / SAMPLE).exists()
    assert inside[0].startswith("Sample Data in Datasets was preparing this sample")


@pytest.mark.parametrize("fails", [False, True])
def test_the_drawn_sample_is_marked_while_it_is_drawn_and_not_after(tmp_path, monkeypatch, fails):
    dest, inside, real = tmp_path / "synthetic", [], synthetic_compute._write_record

    def record(folder):
        inside.append(unfinished_note(folder))
        if fails:
            raise OSError("disk full")
        real(folder)

    monkeypatch.setattr(synthetic_compute, "_write_record", record)
    if fails:
        with pytest.raises(OSError):
            synthetic_compute.render_synthetic_plate(dest)
        assert not dest.exists()
    else:
        synthetic_compute.render_synthetic_plate(dest)
        assert not (dest / SAMPLE).exists()
    assert inside[0].startswith("Sample Data in Datasets was preparing this sample")


def test_the_pane_names_the_pages_that_have_a_job_running(qapp_or_none, monkeypatch):
    from datasets.tab import DatasetsTab

    tab = DatasetsTab(queue_state_dir=Path(tempfile.mkdtemp()))
    try:
        assert tab.running_jobs() == []
        for name in ("subset", "watch_folder"):
            monkeypatch.setattr(tab._controllers[name], "is_busy", lambda: True)
        assert tab.running_jobs() == ["Subset / Split", "Watch Folder"]

        monkeypatch.setattr(tab._controllers["concatenate"], "_undo_busy", lambda: True)
        assert tab.running_jobs() == ["Concatenate Datasets", "Subset / Split", "Watch Folder"]
    finally:
        monkeypatch.undo()
        tab.shutdown()
        tab.deleteLater()


@pytest.fixture
def qapp_or_none():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def test_at_the_desk_an_analysis_alone_is_not_asked_about_and_a_datasets_job_is(qapp_or_none, monkeypatch):
    import types

    import allwell
    from PySide6.QtWidgets import QMessageBox

    asked = []
    monkeypatch.setattr(allwell, "_analyze_run_busy", lambda _a: True)
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: asked.append(a[1:3]) or QMessageBox.Cancel)
    jobs: list[str] = []
    win = types.SimpleNamespace(_analyze=object(), _datasets=types.SimpleNamespace(running_jobs=lambda: jobs))

    assert allwell.AllWellApp._confirm_close(win) is True and not asked

    jobs.append("Merge Plates")
    assert allwell.AllWellApp._confirm_close(win) is False
    assert asked == [("Stop the running jobs?",
                      "Merge Plates and an analysis are running. Closing All-Well stops them.\n\nClose anyway?")]


def test_the_window_s_place_is_on_disk_before_the_close_goes_on(qapp_or_none, tmp_path):
    """A close over a job that does not stop ends the process, with no later moment at which Qt would write it."""
    import types

    import allwell
    from PySide6.QtCore import QByteArray, QSettings

    path = tmp_path / "settings.ini"
    held = QSettings(str(path), QSettings.IniFormat)     # kept alive: destroying it would write it
    win = types.SimpleNamespace(screen=lambda: None, _qsettings=lambda: held, _review=None,
                                saveGeometry=lambda: QByteArray(b"g"), saveState=lambda: QByteArray(b"s"))

    allwell.AllWellApp._save_window_state(win)

    assert "geometry" in path.read_text()
