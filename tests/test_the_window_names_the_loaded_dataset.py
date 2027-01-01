"""The title and the status line of the main window name the dataset Review holds, with its counts: after a load, after
a folder without results, after a load that fails, and after no load at all.

Slow lane — this constructs the whole ``AllWellApp``."""

from __future__ import annotations

import json

import pytest
from PySide6.QtWidgets import QMessageBox

from tests.fixtures.mini_dataset import build_mini_dataset

pytestmark = pytest.mark.slow


def _window(qapp, qtbot):
    from allwell import AllWellApp

    win = AllWellApp(None)
    qtbot.addWidget(win)
    win.show()
    qtbot.wait(400)
    return win


def _two_wells_one_timepoint(folder):
    """A dataset that differs from the mini one in both counts."""
    build_mini_dataset(folder)
    for path in folder.glob("mini_B*.csv"):
        path.unlink()
    for path in folder.glob("mini_*.csv"):
        header, *rows = path.read_text().splitlines()
        path.write_text("\n".join([header, *(r for r in rows if ",0h," in r)]) + "\n")
    info = json.loads((folder / "pipeline_info.json").read_text())
    info["available_timepoints"] = ["0h"]
    (folder / "pipeline_info.json").write_text(json.dumps(info))
    return folder


def _load(win, folder):
    win._review._load_path(folder)


def _named(win) -> tuple[str, str]:
    return win.windowTitle(), win._status_lbl_app.text()


def test_a_load_names_the_dataset_and_its_counts(qapp, qtbot, tmp_path):
    win = _window(qapp, qtbot)
    _load(win, build_mini_dataset(tmp_path / "first"))
    assert _named(win) == ("All-Well — first · 4 wells · 3 timepoints", "Loaded: first · 4 wells · 3 timepoints")

    one = _two_wells_one_timepoint(tmp_path / "plate" / "out")
    (one / "mini_A02.csv").unlink()
    (tmp_path / "plate" / "in").mkdir()
    _load(win, one)
    assert _named(win) == ("All-Well — plate · 1 well · 1 timepoint", "Loaded: plate · 1 well · 1 timepoint")


def test_a_folder_without_results_keeps_the_loaded_datasets_name(qapp, qtbot, tmp_path, monkeypatch):
    monkeypatch.setattr(QMessageBox, "warning", lambda *_a, **_k: None)
    win = _window(qapp, qtbot)
    _load(win, build_mini_dataset(tmp_path / "first"))
    (tmp_path / "empty").mkdir()
    _load(win, tmp_path / "empty")
    assert _named(win) == ("All-Well — first · 4 wells · 3 timepoints", "Loaded: first · 4 wells · 3 timepoints")


def test_a_folder_without_results_with_nothing_loaded_names_nothing(qapp, qtbot, tmp_path, monkeypatch):
    monkeypatch.setattr(QMessageBox, "warning", lambda *_a, **_k: None)
    win = _window(qapp, qtbot)
    (tmp_path / "empty").mkdir()
    _load(win, tmp_path / "empty")
    assert _named(win) == ("All-Well", "Ready.")


@pytest.mark.parametrize(("phase", "title"), [
    ("open_well", "All-Well"),
    ("_persistence_doc_gaps", "All-Well — second · 2 wells"),
    ("recalculate_threshold", "All-Well — second · 2 wells · 1 timepoint"),
])
def test_a_load_that_fails_names_what_review_then_holds(qapp, qtbot, tmp_path, monkeypatch, phase, title):
    from review.core import load_controller

    win = _window(qapp, qtbot)
    _load(win, build_mini_dataset(tmp_path / "first"))
    second = _two_wells_one_timepoint(tmp_path / "second")

    def _raise(*_a, **_k):
        raise RuntimeError(phase)

    owner = win._review._ctx.state.repo if phase == "open_well" else load_controller
    monkeypatch.setattr(owner, phase, _raise)
    with pytest.raises(RuntimeError):
        _load(win, second)

    assert _named(win) == (title, f"Could not finish loading {second} — see the log.")


def test_a_load_that_fails_before_review_changes_datasets_keeps_the_name(qapp, qtbot, tmp_path, monkeypatch):
    from review.core import load_controller

    win = _window(qapp, qtbot)
    _load(win, build_mini_dataset(tmp_path / "first"))
    second = build_mini_dataset(tmp_path / "second")

    def _raise(*_a, **_k):
        raise RuntimeError("stop")

    monkeypatch.setattr(load_controller, "_save_the_outgoing_dataset", _raise)
    with pytest.raises(RuntimeError):
        _load(win, second)

    assert _named(win) == ("All-Well — first · 4 wells · 3 timepoints", "Loaded: first · 4 wells · 3 timepoints")


def test_a_dataset_handed_to_review_is_named_when_its_load_has_run(qapp, qtbot, tmp_path):
    win = _window(qapp, qtbot)
    _load(win, build_mini_dataset(tmp_path / "first"))
    second = _two_wells_one_timepoint(tmp_path / "second")

    win._open_dataset_in_review(second)
    assert win.windowTitle() == "All-Well — first · 4 wells · 3 timepoints", "not loaded yet"
    qtbot.waitUntil(lambda: win.windowTitle() == "All-Well — second · 2 wells · 1 timepoint")


@pytest.mark.parametrize("fails", [False, True], ids=["reload", "reload-that-fails"])
def test_homes_reload_names_what_review_then_holds(qapp, qtbot, tmp_path, monkeypatch, fails):
    from review.core import load_controller
    from review.features.home.controller import _reload_dataset

    win = _window(qapp, qtbot)
    folder = build_mini_dataset(tmp_path / "first")
    later = {p: p.read_text() for p in folder.glob("mini_B*.csv")}
    for path in later:
        path.unlink()
    _load(win, folder)
    assert _named(win)[0] == "All-Well — first · 2 wells · 3 timepoints"
    for path, text in later.items():                    # two more wells land while the dataset is open
        path.write_text(text)

    if fails:
        monkeypatch.setattr(load_controller, "_persistence_doc_gaps", lambda *_a, **_k: 1 / 0)
        with pytest.raises(ZeroDivisionError):
            _reload_dataset(win._review._ctx)
    else:
        _reload_dataset(win._review._ctx)

    assert _named(win)[0] == ("All-Well — first · 4 wells" + ("" if fails else " · 3 timepoints"))
