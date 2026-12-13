"""Nanowell preflight says what a Z stack costs, from the acquisition record alone (tracker row N2).

``analyze.nanowell_preflight.nanowell_input_report`` reads the record and the archives' member names and never an
image; with a Z handling set and tiles of several planes it warns that every tile is read whole.
"""

from __future__ import annotations

import zipfile

import pytest

from analyze.nanowell_preflight import nanowell_input_report
from tests.test_nanowell_cli import SCHEMA
from tests.test_nanowell_form import _plate
from util.acquisition_record import read_record_file, write_record_file

OPTS = {"filename_schema": ":".join(SCHEMA), "filename_sep": "_", "nanowell_format": "100um", "nanowell_margin_um": ""}


def _stack_plate(tmp_path, planes):
    root, _ = _plate(tmp_path)
    path = root / "in" / "acquisition.json"
    record = read_record_file(path)
    for meta in record["timepoints"].values():
        meta["z_planes"] = planes
    write_record_file(path, record)
    return root


@pytest.fixture
def no_member_is_opened(monkeypatch):
    """Call it once the plate is built (building one writes members): from then on no archive member may be opened."""
    def refuse(*_a, **_k):
        raise AssertionError("preflight opened an archive member")

    def arm():
        monkeypatch.setattr(zipfile.ZipFile, "open", refuse)
        monkeypatch.setattr(zipfile.ZipFile, "read", refuse)
    return arm


def test_a_stack_record_warns_with_the_plane_count(tmp_path, no_member_is_opened):
    root = _stack_plate(tmp_path, 11)
    no_member_is_opened()
    problems, warnings = nanowell_input_report(str(root), {**OPTS, "z_handling": "best_focus"})
    assert problems == []
    assert warnings == ["Each tile is a stack of 11 planes: every tile is read whole to take its sharpest phase "
                        "plane, so a well reads about 11× the data of a 2-D run."]


def test_no_handling_adds_no_stack_warning(tmp_path, no_member_is_opened):
    root = _stack_plate(tmp_path, 11)
    flat = _stack_plate(tmp_path / "flat", 1)
    no_member_is_opened()
    assert nanowell_input_report(str(root), {**OPTS, "z_handling": None}) == ([], [])
    assert nanowell_input_report(str(root), OPTS) == ([], [])
    assert nanowell_input_report(str(flat), {**OPTS, "z_handling": "max"}) == ([], [])


def test_a_cut_record_warns_with_the_planes_the_files_hold(tmp_path, no_member_is_opened):
    """A dataset cut to three of its eleven acquired planes holds three-plane tiles: the warning counts those, not the
    acquired depth (``timepoint_depth``, not the record's raw ``z_planes``)."""
    root = _stack_plate(tmp_path, 11)
    path = root / "in" / "acquisition.json"
    record = read_record_file(path)
    for meta in record["timepoints"].values():
        meta["z_plane_indices_kept"] = [0, 5, 10]
    write_record_file(path, record)
    no_member_is_opened()
    problems, warnings = nanowell_input_report(str(root), {**OPTS, "z_handling": "best_focus"})
    assert problems == []
    assert warnings == ["Each tile is a stack of 3 planes: every tile is read whole to take its sharpest phase "
                        "plane, so a well reads about 3× the data of a 2-D run."]
