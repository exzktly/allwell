"""The status line of the main window after a load: what the load has to report stays there; a clean load names the
dataset and its counts, as the window title always does.

Slow lane — this constructs the whole ``AllWellApp``."""

from __future__ import annotations

import json

import pytest

from tests.fixtures.mini_dataset import build_mini_dataset

pytestmark = pytest.mark.slow

REPORT = "Loaded with 1 item(s) missing: cell overrides"


def _pump(qapp, qtbot) -> None:
    qtbot.wait(400)
    qapp.processEvents()


def _window(qapp, qtbot):
    from allwell import AllWellApp

    win = AllWellApp(None)
    qtbot.addWidget(win)
    win.show()
    _pump(qapp, qtbot)
    return win


def _damaged(folder):
    (folder / "cell_overrides.json").write_text("{")
    return folder


def _settled(win, qapp, qtbot) -> str:
    worker = win._review._ctx.runtime.cell_gating.worker
    if worker is not None:
        worker.wait()
    _pump(qapp, qtbot)
    return win._status_lbl_app.text()


def test_the_report_stays_and_a_clean_load_names_the_dataset(qapp, qtbot, tmp_path):
    win = _window(qapp, qtbot)
    bad = _damaged(build_mini_dataset(tmp_path / "bad"))
    clean = build_mini_dataset(tmp_path / "clean")

    win._review._load_path(bad)
    assert _settled(win, qapp, qtbot) == REPORT
    assert win.windowTitle() == "All-Well — bad"

    win._review._load_path(clean)
    assert _settled(win, qapp, qtbot) == "Loaded: clean"

    # The same folder, repaired and opened again, has nothing left to report.
    win._review._load_path(bad)
    assert _settled(win, qapp, qtbot) == REPORT
    (bad / "cell_overrides.json").unlink()
    win._review._load_path(bad)
    assert _settled(win, qapp, qtbot) == "Loaded: bad"


def test_the_report_of_an_in_out_dataset_opened_by_its_root_stays(qapp, qtbot, tmp_path):
    win = _window(qapp, qtbot)
    _damaged(build_mini_dataset(tmp_path / "plate" / "out"))
    (tmp_path / "plate" / "in").mkdir()
    win._review._load_path(tmp_path / "plate")
    assert _settled(win, qapp, qtbot) == REPORT


@pytest.mark.parametrize("hand_over", ["_open_dataset_in_review", "_on_analyze_pipeline_complete"])
def test_the_report_stays_when_the_window_hands_the_dataset_to_review(qapp, qtbot, tmp_path, hand_over):
    win = _window(qapp, qtbot)
    bad = _damaged(build_mini_dataset(tmp_path / "bad"))
    clean = build_mini_dataset(tmp_path / "clean")

    getattr(win, hand_over)(bad)
    _pump(qapp, qtbot)
    assert _settled(win, qapp, qtbot) == REPORT

    getattr(win, hand_over)(clean)
    # Before the load has run, the line must not keep the other dataset's report.
    assert win._status_lbl_app.text() != REPORT
    _pump(qapp, qtbot)
    assert _settled(win, qapp, qtbot) == "Loaded: clean"


def test_the_report_is_on_the_line_when_the_gating_pass_ends(qapp, qtbot, tmp_path):
    win = _window(qapp, qtbot)
    bad = _damaged(build_mini_dataset(tmp_path / "gated"))
    info = json.loads((bad / "pipeline_info.json").read_text())
    info["cell_gating"] = {"fluor_gates": {"gfp": 5.0}}
    (bad / "pipeline_info.json").write_text(json.dumps(info))

    win._review._load_path(bad)
    assert win._review._ctx.runtime.cell_gating.worker is not None, "no gating pass"
    assert _settled(win, qapp, qtbot) == REPORT


def test_a_load_that_cannot_finish_keeps_both_sentences_and_shows_the_reset_controls(qapp, qtbot, tmp_path, monkeypatch):
    win = _window(qapp, qtbot)
    first = build_mini_dataset(tmp_path / "first")
    second = build_mini_dataset(tmp_path / "second")
    win._review._load_path(first)
    _settled(win, qapp, qtbot)

    ctx = win._review._ctx
    win._review._notebook.setCurrentByName("Plotting")
    _pump(qapp, qtbot)
    from PySide6.QtWidgets import QAbstractButton

    from review.core import plot_toggles
    from review.persistence import _doc

    plot_toggles.toggle_fov_replicates(ctx)
    _pump(qapp, qtbot)

    def _shown():
        switches = []
        for binder in list(ctx.runtime.sem.binders):
            try:
                switches.append(binder.widget("stat_fov").isChecked())
            except KeyError:
                pass
        buttons = [b.text() for b in win.findChildren(QAbstractButton)]
        return switches, {t for t in buttons if " · per " in t}

    assert _shown() == ([True], {"SEM · per FOV ›"}), _shown()
    cued = []
    ctx.runtime.image_table.inclusion_changed_cb = lambda: cued.append(ctx.state.dataset.data_dir)

    def _raise(*_a, **_k):
        raise RuntimeError("no such well")

    monkeypatch.setattr(ctx.state.repo, "open_well", _raise)
    # The save of the dataset being left was refused (``_doc.notice_on_leaving``).
    monkeypatch.setattr(_doc, "notice_on_leaving", lambda *_a: _doc.LEFT_NOTICE.format(name="first"))
    with pytest.raises(RuntimeError):
        win._review._load_path(second)
    assert _settled(win, qapp, qtbot) == (
        f"Could not finish loading {second} — see the log. — first: persistence.json could not be read when it was "
        "opened and later could, so changes made there were not saved. Open first again to use the file, then make "
        "them again.")
    assert _shown() == ([False], {"SEM · per well ›"}), _shown()
    assert cued and cued[-1] == second
    # A later chip update for that folder leaves the sentence; for another it names that one.
    win._update_dataset_chip(second)
    assert win._status_lbl_app.text().startswith("Could not finish loading ")
    win._update_dataset_chip(first)
    assert win._status_lbl_app.text() == "Loaded: first"


def _incomplete(folder):
    info = json.loads((folder / "pipeline_info.json").read_text())
    info["run_report"] = {"wells": {"A01": {"groups_total": 2, "groups_covered": 1}}, "incomplete_wells": ["A01"]}
    (folder / "pipeline_info.json").write_text(json.dumps(info))


def _pooled_fields(folder):
    rows = (folder / "mini_A01.csv").read_text().splitlines()
    (folder / "mini_A01.csv").write_text("\n".join(rows + rows[1:]) + "\n")


def _unfinished(folder):
    (folder.parent / ".aw_concat_in_progress").touch()


@pytest.mark.parametrize(("damage", "says"), [
    (_incomplete, "1 well(s) are incomplete (A01)"),
    (_pooled_fields, "1 well(s) have unusable FOV labels (A01)"),
    (_unfinished, "Concatenate Datasets in Datasets was writing this dataset"),
    (None, "persistence.json could not be read when it was opened"),
], ids=["incomplete wells", "field labels", "unfinished dataset", "refused save"])
def test_every_other_thing_a_load_says_stays_too(qapp, qtbot, tmp_path, monkeypatch, damage, says):
    from review.persistence import _doc

    win = _window(qapp, qtbot)
    folder = build_mini_dataset(tmp_path / "plate" / "out")
    if damage is None:
        win._review._load_path(build_mini_dataset(tmp_path / "first"))
        _settled(win, qapp, qtbot)
        monkeypatch.setattr(_doc, "notice_on_leaving", lambda *_a: _doc.LEFT_NOTICE.format(name="first"))
    else:
        damage(folder)

    win._review._load_path(folder)

    assert says in _settled(win, qapp, qtbot)


def test_a_dataset_opened_through_a_link_keeps_its_report(qapp, qtbot, tmp_path):
    win = _window(qapp, qtbot)
    real = _damaged(build_mini_dataset(tmp_path / "real"))
    (tmp_path / "link").symlink_to(real, target_is_directory=True)

    win._review._load_path(tmp_path / "link")
    assert _settled(win, qapp, qtbot) == REPORT
    win._update_dataset_chip(real)
    assert win._status_lbl_app.text() == REPORT


def test_a_load_that_fails_after_its_saved_view_is_in_keeps_that_datasets_replicate_unit(
        qapp, qtbot, tmp_path, monkeypatch):
    from review.core import load_controller, plot_toggles

    win = _window(qapp, qtbot)
    first = build_mini_dataset(tmp_path / "first")
    second = build_mini_dataset(tmp_path / "second")
    ctx = win._review._ctx
    win._review._load_path(second)
    _settled(win, qapp, qtbot)
    plot_toggles.toggle_fov_replicates(ctx)
    _pump(qapp, qtbot)
    win._review._load_path(first)
    _settled(win, qapp, qtbot)

    def _saved_unit():
        return json.loads((second / "persistence.json").read_text())["view_state"]["use_fov_replicates"]

    assert _saved_unit() is True

    def _raise(*_a, **_k):
        raise RuntimeError("late")

    with monkeypatch.context() as late:
        late.setattr(load_controller, "recalculate_threshold", _raise)
        with pytest.raises(RuntimeError):
            win._review._load_path(second)
    _pump(qapp, qtbot)
    assert ctx.state.plot.use_fov_replicates is True

    win._review._load_path(first)
    _settled(win, qapp, qtbot)
    assert _saved_unit() is True, "the failed load wrote the default over the saved choice"
    assert ctx.state.plot.use_fov_replicates is False
