"""A loose-image conversion that is stopped midway is told apart from a finished one, and is finished by starting it again.

The destination of a stopped run held whole archives of some wells and nothing else: Analyze took it for a plate, and a
second run refused it as a folder that "already has files". The marker (``datasets/import_loose/resume.py``) is what the
page, the run and Analyze read.
"""

from __future__ import annotations

import hashlib
import json
import os

import pytest

from datasets.import_loose import resume
from datasets.import_loose.apply import convert_to_new_destination
from services.input_resolution_service import layout_readout, plan_input_layout
from tests._datasets_worker import run_worker_to_completion
from tests.test_reuse_is_keyed_completely import REUSE_CONTRACTS

SCHEMA = "channel:well:fov"
NOTE = ("Zip Loose Folder in Datasets was writing this dataset and has not finished, so some wells may be missing. Start it again "
        "there with the same settings to finish it.")


def _loose(folder, wells=("A01", "A02", "B01")):
    folder.mkdir()
    for well in wells:
        for fov in ("f1", "f2"):
            (folder / f"GFP_{well}_{fov}.tif").write_bytes(f"{well}{fov}".encode())
    (folder / ".DS_Store").write_bytes(b"\0")
    (folder / "notes.txt").write_text("plate 7")
    return folder


def _hashes(folder):
    return {p.name: (hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns) for p in folder.iterdir()}


def _convert(source, dest, *, stop_after=None, schema=SCHEMA):
    """A run of one well at a time, which is told to stop once *stop_after* wells are done."""
    done, log = [], []
    summary = convert_to_new_destination(
        source, dest, filename_schema=schema, filename_sep="_", workers=1, log=log.append,
        is_cancelled=lambda: stop_after is not None and len(done) >= stop_after,
        progress=lambda well, stage: done.append(well) if stage == "done" else None)
    return summary, done, log


@pytest.fixture
def stopped(tmp_path):
    source, dest = _loose(tmp_path / "loose"), tmp_path / "plate"
    before = _hashes(source)
    with pytest.raises(ValueError, match="Cancelled"):
        _convert(source, dest, stop_after=1)
    assert sorted(p.name for p in (dest / "in").iterdir()) == ["A01.zip"] and _hashes(source) == before
    return source, dest


def test_the_same_run_started_again_converts_the_rest(stopped):
    source, dest = stopped
    before, first = _hashes(source), (dest / "in" / "A01.zip").stat().st_mtime_ns
    summary, done, log = _convert(source, dest)
    assert summary == f"Wrote 3 well(s) (1 kept from an interrupted run) into {dest / 'in'}."
    assert done == ["A01", "A02", "B01"] and "  A01: already converted by the interrupted run, kept" in log
    assert sorted(p.name for p in (dest / "in").iterdir()) == ["A01.zip", "A02.zip", "B01.zip"]
    assert (dest / "in" / "A01.zip").stat().st_mtime_ns == first and _hashes(source) == before
    assert [p.name for p in dest.iterdir()] == ["in"]
    with pytest.raises(ValueError, match="already has files"):
        _convert(source, dest)


def test_analyze_says_that_the_dataset_is_unfinished_until_it_is(stopped):
    source, dest = stopped
    for picked in (dest, dest / "in"):
        assert NOTE in layout_readout(plan_input_layout(picked), None)
    _convert(source, dest)
    assert layout_readout(plan_input_layout(dest), None) == plan_input_layout(dest).message


def _a_file_replaced(source, dest):
    path = source / "GFP_A01_f1.tif"
    stat = path.stat()
    path.write_bytes(b"replaced")                   # another size, at the same time of writing
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    return {}


def _a_file_rewritten(source, dest):
    os.utime(source / "GFP_A01_f1.tif", ns=(1, 1))
    return {}


def _a_file_added(source, dest):
    (source / "GFP_A01_f3.tif").write_bytes(b"new")
    return {}


#: For each key of the resume, ways to change it alone.
CHANGES = {
    "source": [None],
    "filename_schema": [lambda s, d: {"schema": "ignore:well:fov"}],
    "filename_sep": [None],
    "images": [_a_file_replaced, _a_file_rewritten, _a_file_added],
}


def test_every_key_of_the_resume_has_a_change_below(stopped):
    _source, dest = stopped
    recorded = json.loads((dest / resume.IN_PROGRESS_MARKER).read_text())
    assert set(CHANGES) == set(recorded) == set(REUSE_CONTRACTS["import_loose.resume"])


@pytest.mark.parametrize("key, change", [(k, c) for k, changes in CHANGES.items() for c in changes])
def test_another_run_is_refused_and_writes_nothing(stopped, tmp_path, key, change):
    source, dest = stopped
    if key == "source":
        there = source
        source = _loose(tmp_path / "other")
        for path in source.iterdir():               # a copy, down to its times
            os.utime(path, ns=(1, (there / path.name).stat().st_mtime_ns))
        how = {}
    elif key == "filename_sep":
        # No other separator finds these wells in these names, so the comparison is asked directly.
        recorded = json.loads((dest / resume.IN_PROGRESS_MARKER).read_text())
        assert resume.refusal(dest, recorded) == ""
        assert "different settings" in resume.refusal(dest, {**recorded, "filename_sep": "-"})
        return
    else:
        how = change(source, dest)
    was = _hashes(dest / "in")
    says = "images in the source folder have changed" if key == "images" else "made with different settings"
    with pytest.raises(ValueError, match=says):
        _convert(source, dest, **how)
    assert _hashes(dest / "in") == was


def test_a_run_that_stopped_before_its_first_well_holds_nobody_up(tmp_path):
    source, dest = _loose(tmp_path / "loose"), tmp_path / "plate"
    with pytest.raises(ValueError, match="Cancelled"):
        _convert(source, dest, stop_after=0)
    assert _convert(source, dest, schema="ignore:well:fov")[0].startswith("Wrote 3 well(s) into")


def test_a_run_that_stopped_before_its_first_well_does_not_open_a_folder_that_holds_something(tmp_path):
    source, dest = _loose(tmp_path / "loose"), tmp_path / "plate"
    with pytest.raises(ValueError, match="Cancelled"):
        _convert(source, dest, stop_after=0)
    (dest / "out").mkdir()
    (dest / "out" / "A01.csv").write_text("x")
    with pytest.raises(ValueError, match="already has files"):
        _convert(source, dest, schema="ignore:well:fov")


# ── the page and the queue ──────────────────────────────────────────────────

@pytest.fixture
def controller(qapp):
    from datasets.import_loose.controller import ImportLooseController

    ctrl = ImportLooseController(on_open_in_analyze=lambda _p: None)
    yield ctrl
    ctrl.shutdown()


def _fill(ctrl, source, dest, schema=SCHEMA):
    page = ctrl.page
    page.set_filename_schema(schema)
    page.set_filename_sep("_")
    page._src_field.set_path(str(source))
    page._on_source_changed()
    page._dest_field.set_path(str(dest))
    page._dest_field.changed.emit()         # what choosing a folder does
    return page


def test_the_page_says_it_would_finish_the_run_and_does(stopped, controller):
    source, dest = stopped
    page = _fill(controller, source, dest)
    assert "↳ Resuming an interrupted run: 1 well(s) are already converted and will be kept." in page._readout.text()
    assert page._run_btn.isEnabled()
    page._run_btn.click()
    run_worker_to_completion(controller)
    assert controller._last_result[0] and "(1 kept from an interrupted run)" in controller._last_result[1]
    assert sorted(p.name for p in (dest / "in").iterdir()) == ["A01.zip", "A02.zip", "B01.zip"]
    assert "Resuming" not in page._readout.text()


def test_the_page_refuses_another_run_there_as_soon_as_the_schema_differs(stopped, controller):
    source, dest = stopped
    page = _fill(controller, source, dest)
    page.set_filename_schema("ignore:well:fov")
    assert "Resuming" not in page._readout.text() and not page._run_btn.isEnabled()
    assert "interrupted conversion made with different settings" in page._dest_field._hint.text()
    page.set_filename_schema(SCHEMA)
    assert "Resuming" in page._readout.text() and page._run_btn.isEnabled()


def test_a_queued_job_that_was_stopped_is_finished_by_the_queue(stopped, controller):
    source, dest = stopped
    controller.start_from_queue({"source": str(source), "destination": str(dest), "in_place": False,
                                 "filename_schema": SCHEMA, "filename_sep": "_"})
    run_worker_to_completion(controller)
    assert controller._last_result[0] and "(1 kept from an interrupted run)" in controller._last_result[1]
