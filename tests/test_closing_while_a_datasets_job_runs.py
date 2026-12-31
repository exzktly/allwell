"""Closing the window while a Datasets job runs asks first, and leaves nothing that passes for a whole dataset.

Each job case runs in a child process through ``allwell.main`` and the window's own close
(``tests/_closing_case.py``): an abort is the end of a process, which no test can see from inside it.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from allwell import _close_question                                  # noqa: E402
from domain.unfinished_dataset import unfinished_note                # noqa: E402
from services.input_resolution_service import unfinished_dataset_note  # noqa: E402
from util.zip_append import pending_journals                         # noqa: E402

REPO = Path(__file__).resolve().parent.parent
#: Longer than any job here is allowed to take: the step is still held when the process ends.
HELD = 600


def _close(tmp_path, job: str, hold: float, answer: str = "close") -> tuple[subprocess.CompletedProcess, Path]:
    home, work = tmp_path / "home", tmp_path / "work"
    home.mkdir(exist_ok=True)
    env = {**os.environ, "HOME": str(home), "QT_QPA_PLATFORM": "offscreen", "PYTHONPATH": str(REPO),
           "ALLWELL_STATE_DIR": str(home / ".allwell"), "ALLWELL_SCRATCH_DIR": str(tmp_path / "scratch")}
    child = subprocess.run(
        [sys.executable, str(REPO / "tests" / "_closing_case.py"), job, str(work), str(hold), answer],
        cwd=REPO, capture_output=True, text=True, timeout=120, env=env)
    assert child.returncode == 0, (child.returncode, child.stderr[-4000:])
    assert "Destroyed while thread" not in child.stderr
    return child, work


def _said(child, start: str) -> list[str]:
    return [line[len(start):].strip() for line in child.stdout.splitlines() if line.startswith(start + " ")]


def _asked(child) -> list[list[str]]:
    return [json.loads(line) for line in _said(child, "ASKED")]


def _stops(page: str) -> list[list[str]]:
    return [["Stop the running job?", f"{page} is running. Closing All-Well stops it.\n\nClose anyway?"]]


@pytest.mark.parametrize(("job", "page", "written"), [
    ("concatenate", "Concatenate Datasets", "out_ds"),
    ("merge_plates", "Merge Plates", "out_ds"),
    ("subset", "Subset / Split", "out_ds"),
    ("convert", "Convert ND2", "out_ds"),
    ("zip_loose", "Zip Loose Folder", "out_ds"),
    ("zip_in_place", "Zip Loose Folder", "plate"),
])
def test_a_job_cut_off_at_the_close_leaves_a_dataset_that_says_it_is_unfinished(tmp_path, job, page, written):
    child, work = _close(tmp_path, job, HELD)

    assert _asked(child) == _stops(page) and _said(child, "closed") == ["True"]
    root = work / written
    assert list((root / ("in" if (root / "in").is_dir() else ".")).glob("*.zip")), "the job had written a well"
    assert f"{page} in Datasets was writing this dataset and has not finished" in unfinished_note(root)


def test_a_sample_cut_off_at_the_close_says_it_is_unfinished(tmp_path):
    child, _work = _close(tmp_path, "sample", HELD)

    assert _asked(child) == _stops("Sample Data")
    [sample] = (tmp_path / "home" / ".allwell" / "samples").glob("synthetic")
    assert list((sample / "in").glob("*.zip"))
    assert unfinished_note(sample).startswith("Sample Data in Datasets was preparing this sample and has not finished")


@pytest.mark.parametrize("job", ["in_place", "undo"])
def test_an_addition_cut_off_at_the_close_keeps_the_notes_that_undo_it(tmp_path, job):
    child, work = _close(tmp_path, job, HELD)

    assert _asked(child) == _stops("Concatenate Datasets")
    assert pending_journals(work / "one" / "in")


@pytest.mark.parametrize(("job", "page"), [("validate", "Validate & Repair"), ("watch_folder", "Watch Folder")])
def test_a_job_that_writes_no_wells_is_asked_about_and_ends_cleanly(tmp_path, job, page):
    child, _work = _close(tmp_path, job, HELD)

    assert _asked(child) == _stops(page) and _said(child, "closed") == ["True"]


@pytest.mark.parametrize("job", ["image_check", "nothing"])
def test_a_page_s_own_check_and_an_idle_window_are_not_asked_about(tmp_path, job):
    child, _work = _close(tmp_path, job, HELD)

    assert not _asked(child) and _said(child, "closed") == ["True"]


def test_declining_keeps_the_window_and_the_job_which_ends_as_it_would_have(tmp_path):
    child, work = _close(tmp_path, "concatenate", 5, "cancel")

    assert _said(child, "closed") == ["False"] and _said(child, "still") == ["busy True visible True"]
    assert _said(child, "the") == ["job ended by itself True"]
    assert not unfinished_note(work / "out_ds") and (work / "out_ds" / "out" / "pipeline_info.json").is_file()
    assert len(list((work / "out_ds" / "in").glob("*.zip"))) == 12


def test_a_job_that_ends_while_the_question_is_up_is_not_recorded_as_stopped(tmp_path):
    child, work = _close(tmp_path, "concatenate", HELD, "finish")

    assert _asked(child) == _stops("Concatenate Datasets")
    assert _said(child, "queue") == ['["succeeded"]']
    assert "did not stop" not in child.stderr and not unfinished_note(work / "out_ds")


def test_a_job_that_stops_when_asked_is_recorded_as_interrupted_not_done(tmp_path):
    child, work = _close(tmp_path, "concatenate", 1.5)

    assert _said(child, "queue") == ['["running"]']       # what the next start reads as interrupted
    assert "did not stop" not in child.stderr and unfinished_note(work / "out_ds")


@pytest.mark.parametrize(("jobs", "analysis", "title", "text"), [
    ([], True, "Stop the running analysis?", "An analysis is running. Closing All-Well stops it."),
    (["Merge Plates"], False, "Stop the running job?", "Merge Plates is running. Closing All-Well stops it."),
    (["Merge Plates"], True, "Stop the running jobs?",
     "Merge Plates and an analysis are running. Closing All-Well stops them."),
    (["Subset / Split", "Watch Folder"], False, "Stop the running jobs?",
     "Subset / Split and Watch Folder are running. Closing All-Well stops them."),
    (["Subset / Split", "Watch Folder"], True, "Stop the running jobs?",
     "Subset / Split, Watch Folder and an analysis are running. Closing All-Well stops them."),
])
def test_one_question_names_everything_that_the_close_would_stop(jobs, analysis, title, text):
    assert _close_question(jobs, analysis) == (title, f"{text}\n\nClose anyway?")


def test_the_note_is_said_of_a_folder_being_zipped_where_it_stands(tmp_path):
    (tmp_path / ".aw_import_loose_in_progress").write_text("{}")
    with zipfile.ZipFile(tmp_path / "A01.zip", "w") as archive:
        archive.writestr("a.tif", b"x")

    assert unfinished_dataset_note(tmp_path) == unfinished_note(tmp_path) != ""
    assert unfinished_dataset_note(tmp_path / "in") == unfinished_note(tmp_path)
    assert unfinished_dataset_note(None) == ""


def test_zipping_in_place_stops_between_wells_when_the_close_asks_it_to(tmp_path):
    child, work = _close(tmp_path, "zip_in_place", 1.5)

    assert "did not stop" not in child.stderr
    assert unfinished_note(work / "plate") and list((work / "plate").rglob("*.tif")), "it did not run on to the end"
