"""Zip Loose Folder says, before a run is started, which images are damaged and which are there twice.

Both were packed without a word: an archive with an empty TIFF in it looks like any other, and ``f1`` and ``f01`` became
two fields of one well. The checks are the ones an agent's plan refuses by (``import_loose_compute``).
"""

from __future__ import annotations

import hashlib
import io
import time
import zipfile

import numpy as np
import pytest
import tifffile
from PySide6.QtWidgets import QApplication, QMessageBox

from datasets.import_loose.import_loose_compute import read_header, same_image_twice, scan_folder, unreadable_images
from tests._datasets_worker import run_worker_to_completion

SCHEMA = "channel:well:fov"


def _image(value=1, shape=(6, 8)) -> bytes:
    out = io.BytesIO()
    tifffile.imwrite(out, np.full(shape, value, np.uint16), photometric="minisblack")
    return out.getvalue()


def _loose(folder, *names):
    folder.mkdir()
    for i, name in enumerate(names):
        (folder / name).write_bytes(_image(i + 1))
    (folder / ".DS_Store").write_bytes(b"\0")
    (folder / "notes.txt").write_text("plate 7")
    return folder


def _hashes(folder):
    return {p.name: (hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns) for p in folder.iterdir()}


@pytest.fixture
def controller(qapp):
    from datasets.import_loose.controller import ImportLooseController

    ctrl = ImportLooseController(on_open_in_analyze=lambda _p: None)
    yield ctrl
    ctrl.shutdown()


def _pick(ctrl, source, dest=None, schema=SCHEMA):
    page = ctrl.page
    page.set_filename_schema(schema)
    page.set_filename_sep("_")
    page._src_field.set_path(str(source))
    page._on_source_changed()
    if dest is not None:
        page._dest_field.set_path(str(dest))
        page._dest_field.changed.emit()     # what choosing a folder does
    return page


def _until(page, done):
    end = time.monotonic() + 20
    while time.monotonic() < end:
        QApplication.processEvents()
        if done(page._readout.text()):
            return page._readout.text()
        time.sleep(0.01)
    raise AssertionError(f"the page never said it: {page._readout.text()}")


def _settled(page):
    return _until(page, lambda text: "Checking" not in text)


TWICE = ("GFP_A01_f01.tif and GFP_A01_f1.tif are the same image by this schema: one well, channel, field, timepoint and plane. "
         "Both would be packed. If another part of the names tells them apart, the schema is wrong; otherwise take one out of "
         "the folder.")


def test_the_page_names_two_spellings_of_one_image_at_once(controller, tmp_path):
    source = _loose(tmp_path / "loose", "GFP_A01_f1.tif", "GFP_A01_f01.tif", "GFP_A01_f2.tif", "GFP_B02_f1.tif")
    page = _pick(controller, source, tmp_path / "d")
    assert TWICE in page._readout.text() and page._run_btn.isEnabled()
    page.set_filename_schema("channel:well:ignore")     # the part that tells them apart is not read: now three are one
    assert "Both would be packed, and so would 1 more such pair(s)." in page._readout.text()


@pytest.mark.parametrize("schema, names, twice", [
    ("channel:well:fov", ("GFP_A01_f1", "GFP_A01_f01"), 1),
    ("channel:well:fov", ("GFP_A01_f1", "gfp_a1_F1"), 1),
    ("channel:well:fov", ("GFP_A01_f1", "DAPI_A01_f1"), 0),
    ("channel:well:fov", ("GFP_A01_f1", "GFP_A01_f10"), 0),
    ("channel:well:fov", ("GFP_A01_f1", "GFP_A02_f1"), 0),
    ("channel:well:timepoint", ("GFP_A01_12h", "GFP_A01_012h"), 1),
    ("channel:well:timepoint", ("GFP_A01_12h", "GFP_A01_24h"), 0),
    ("channel:well:z", ("GFP_A01_z1", "GFP_A01_z2"), 0),
    ("channel:well:fov", ("GFP_A01", "GFP_A01_f1"), 0),
])
def test_what_counts_as_the_same_image(tmp_path, schema, names, twice):
    source = _loose(tmp_path / "loose", *(f"{n}.tif" for n in names))
    assert len(scan_folder(source, filename_schema=schema, filename_sep="_").twice) == twice


def test_planes_of_one_number_are_the_same_image(tmp_path):
    files = [tmp_path / f"GFP_A01_{z}.tif" for z in ("z1", "z01", "z2")]
    assert same_image_twice({"A01": files}, ["channel", "well", "z"], "_") == [(files[1], files[0])]


def _damage(source):
    (source / "GFP_A01_f1.tif").write_bytes(b"")
    whole = _image(shape=(60, 80))
    (source / "GFP_B02_f1.tif").write_bytes(whole[: len(whole) // 2])
    (source / "GFP_B02_f2.tif").write_bytes(b"not a TIFF")


def test_the_page_names_damaged_images_before_a_run(controller, tmp_path):
    source = _loose(tmp_path / "loose", "GFP_A01_f1.tif", "GFP_A01_f2.tif", "GFP_B02_f1.tif", "GFP_B02_f2.tif")
    _damage(source)
    before = _hashes(source)
    page = _pick(controller, source, tmp_path / "d")
    assert "Checking that the 4 image(s) can be read…" in page._readout.text()
    said = _settled(page)
    assert "3 image(s) cannot be read and would be packed as they are: GFP_A01_f1.tif (it is empty), GFP_B02_f1.tif (" in said
    assert "GFP_B02_f2.tif (" in said and "GFP_A01_f2.tif" not in said
    assert page._run_btn.isEnabled() and _hashes(source) == before


def test_a_file_cut_short_after_its_headers_is_damaged(tmp_path):
    path = tmp_path / "a.tif"
    data = np.zeros((60, 80), np.uint16)
    tifffile.imwrite(path, data, photometric="minisblack")
    assert unreadable_images([path]) == [] and read_header(path).width == 80
    with tifffile.TiffFile(path) as tif:
        start = tif.pages[0].dataoffsets[0]
    path.write_bytes(path.read_bytes()[: start + 100])
    [(name, why)] = unreadable_images([path])
    assert name == "a.tif" and "it was not copied whole" in why


def test_whole_images_leave_nothing_said(controller, tmp_path):
    source = _loose(tmp_path / "loose", "GFP_A01_f1.tif", "GFP_B02_f1.tif")
    said = _settled(_pick(controller, source, tmp_path / "d"))
    assert "cannot be read" not in said and "same image" not in said


def test_the_page_speaks_of_the_folder_it_shows(controller, tmp_path):
    first = _loose(tmp_path / "loose", "GFP_A01_f1.tif", "GFP_A01_f2.tif")
    (first / "GFP_A01_f1.tif").write_bytes(b"")
    second = _loose(tmp_path / "other", "GFP_C03_f1.tif")
    page = _pick(controller, first)
    controller._check_timer.stop()
    controller._check_images()                          # under way when the other folder is picked
    page._src_field.set_path(str(second))
    page._on_source_changed()
    assert "cannot be read" not in _settled(page)
    page._src_field.set_path(str(first))
    page._on_source_changed()
    assert "GFP_A01_f1.tif (it is empty)" in _settled(page)


def test_an_image_is_opened_once_however_often_the_schema_changes(tmp_path, monkeypatch):
    from datasets.import_loose import import_loose_compute as compute

    source = _loose(tmp_path / "loose", "GFP_A01_f1.tif", "GFP_A01_f2.tif")
    files, known, opened = sorted(source.glob("*.tif")), {}, []
    monkeypatch.setattr(compute, "read_header", lambda path: opened.append(path.name))
    compute.unreadable_images(files, known=known)
    compute.unreadable_images(files, known=known)
    assert opened == ["GFP_A01_f1.tif", "GFP_A01_f2.tif"]
    files[0].write_bytes(b"replaced")
    compute.unreadable_images(files, known=known)
    assert opened == ["GFP_A01_f1.tif", "GFP_A01_f2.tif", "GFP_A01_f1.tif"]


def test_a_queued_run_names_them_in_its_result(controller, tmp_path):
    source, dest = _loose(tmp_path / "loose", "GFP_A01_f1.tif", "GFP_A01_f01.tif", "GFP_B02_f1.tif"), tmp_path / "d"
    (source / "GFP_B02_f1.tif").write_bytes(b"")
    before, log = _hashes(source), []
    controller.page.append_log = log.append
    controller.start_from_queue({"source": str(source), "destination": str(dest), "in_place": False,
                                 "filename_schema": SCHEMA, "filename_sep": "_"})
    run_worker_to_completion(controller)
    ok, summary, _where = controller._last_result
    assert "  GFP_B02_f1.tif cannot be read: it is empty" in log
    assert ok and summary.startswith("Wrote 2 well(s) into")
    assert "1 image(s) cannot be read and were packed as they are: GFP_B02_f1.tif (it is empty)." in summary
    assert summary.endswith("one well, channel, field, timepoint and plane. Both were packed.")
    with zipfile.ZipFile(dest / "in" / "B02.zip") as archive:
        assert archive.read("GFP_B02_f1.tif") == b""
    assert _hashes(source) == before


def test_grouping_in_place_says_it_before_the_originals_go(controller, tmp_path, monkeypatch):
    source = _loose(tmp_path / "loose", "GFP_A01_f1.tif", "GFP_A01_f01.tif", "GFP_B02_f1.tif")
    (source / "GFP_B02_f1.tif").write_bytes(b"")
    page = _pick(controller, source)
    page.set_in_place(True)
    _settled(page)
    asked = []
    monkeypatch.setattr(QMessageBox, "question", lambda _p, _t, text, *_a: asked.append(text) or QMessageBox.No)
    page._run_btn.click()
    assert TWICE in asked[0] and "GFP_B02_f1.tif (it is empty)" in asked[0]
    assert (source / "GFP_B02_f1.tif").exists()


def test_a_check_that_ends_during_a_run_does_not_arm_the_buttons(controller, tmp_path, monkeypatch):
    source = _loose(tmp_path / "loose", "GFP_A01_f1.tif", "GFP_B02_f1.tif")
    page = _pick(controller, source, tmp_path / "d")
    _settled(page)
    assert page._run_btn.isEnabled()
    page.set_running(True)
    monkeypatch.setattr(controller, "is_busy", lambda: True)
    controller._on_images_checked(controller._images, [("GFP_A01_f1.tif", "it is empty")])
    assert not page._run_btn.isEnabled() and not page._queue_btn.isEnabled()


def test_a_folder_picked_while_another_is_looked_at_is_looked_at_next(controller, tmp_path, monkeypatch):
    """One check at a time: the one that is stopped says nothing of the new folder, and starts the check of it."""
    import threading

    from datasets.import_loose import import_loose_compute as compute

    first, second = _loose(tmp_path / "one", "GFP_A01_f1.tif"), _loose(tmp_path / "two", "GFP_B02_f1.tif")
    (second / "GFP_B02_f1.tif").write_bytes(b"")
    began, go_on, read = threading.Event(), threading.Event(), compute.read_header

    def slow(path):
        if path.parent == first:
            began.set()
            assert go_on.wait(20)
        return read(path)

    monkeypatch.setattr(compute, "read_header", slow)
    try:
        page = _pick(controller, first, tmp_path / "d")
        _until(page, lambda _text: began.is_set())
        page._src_field.set_path(str(second))
        page._on_source_changed()
        _until(page, lambda _text: controller._check_due)       # the new folder waits for the check that is going
    finally:
        go_on.set()
    assert "1 image(s) cannot be read and would be packed as they are: GFP_B02_f1.tif (it is empty)." in _settled(page)


def test_what_was_found_of_another_folder_is_not_said_of_this_one(controller, tmp_path):
    page = _pick(controller, _loose(tmp_path / "loose", "GFP_A01_f1.tif"), tmp_path / "d")
    text = _settled(page)
    controller._on_images_checked((tmp_path / "gone.tif",), [("gone.tif", "it is empty")])
    assert page._readout.text() == text
