"""A destination ``persistence.json`` a tool cannot read is copied before its inclusion settings are written over it."""

from __future__ import annotations

import json

import pytest

from datasets.concatenate import apply as concat_apply
from datasets.concatenate import concatenate_compute as cc
from datasets.core.inclusion_carry import InclusionSource, carry_inclusion
from tests.fixtures.dataset_builder import build_dataset

DOC = "persistence.json"
COPY = "persistence.unreadable-1.json"


def _carry(tmp_path, destination: bytes | None):
    for name in ("source", "dest"):
        (tmp_path / name).mkdir()
    (tmp_path / "source" / DOC).write_text(json.dumps({"qc_params": {"min_area": 5}}))
    if destination is not None:
        (tmp_path / "dest" / DOC).write_bytes(destination)
    said: list[str] = []
    summary = carry_inclusion([InclusionSource(tmp_path / "source", "dataset 1")], tmp_path / "dest", said.append)
    return tmp_path / "dest", said, summary


def _names(dest):
    return sorted(p.name for p in dest.iterdir())


@pytest.mark.parametrize("content", [b'{"ratios": [1', b'[{"ratios": 1}]', b"\xff\xfe"], ids=["cut short", "a list", "bytes"])
def test_a_file_that_is_not_an_object_is_copied_and_the_summary_names_the_copy(tmp_path, content):
    dest, said, summary = _carry(tmp_path, content)

    assert _names(dest) == [DOC, COPY] and (dest / COPY).read_bytes() == content
    assert json.loads((dest / DOC).read_text()) == {"qc_params": {"min_area": 5}}
    line = f"{DOC} could not be read. It was kept as {COPY} before saving over it."
    assert summary == line and line in said


def test_a_file_with_a_byte_order_mark_is_read_and_carried_on(tmp_path):
    dest, said, summary = _carry(tmp_path, b"\xef\xbb\xbf" + json.dumps({"ratios": [1]}).encode())

    assert json.loads((dest / DOC).read_text()) == {"ratios": [1], "qc_params": {"min_area": 5}}
    assert _names(dest) == [DOC] and summary == "" and not [s for s in said if "Warning" in s]


@pytest.mark.parametrize("content", [None, b'{"ratios": [1]}'], ids=["no file", "a good file"])
def test_a_good_destination_gets_no_copy_and_no_message(tmp_path, content):
    dest, said, summary = _carry(tmp_path, content)

    assert _names(dest) == [DOC] and summary == "" and len(said) == 1 and said[0].startswith("Carried ")


def test_with_no_copy_the_file_is_left_as_it_is(tmp_path, monkeypatch):
    def _refuse(_p):
        raise OSError("disk full")

    monkeypatch.setattr("datasets.core.inclusion_carry.keep_copy", _refuse)

    dest, said, summary = _carry(tmp_path, b"{")

    assert (dest / DOC).read_bytes() == b"{" and _names(dest) == [DOC]
    line = (f"{DOC} could not be read, and no copy of it could be made: disk full. It was left as it is; the QC limits, "
            "crop region and fields excluded by hand were not carried.")
    assert summary == line and line in said



def test_concatenate_into_a_dataset_with_a_damaged_file_keeps_it_and_says_so_in_the_summary(tmp_path):
    d1, d2, dest = tmp_path / "d1", tmp_path / "d2", tmp_path / "dest"
    build_dataset(d1, wells=["A01"], timepoints=["0h", "24h"])
    build_dataset(d2, wells=["A01"], timepoints=["0h", "24h"])
    (d1 / "out" / DOC).write_text(json.dumps({"qc_params": {"min_area": 5}}))
    plan = cc.build_merge_plan(d1, d2, dest)
    (dest / "out").mkdir(parents=True)
    (dest / "out" / DOC).write_bytes(b"{cut")

    summary = concat_apply.execute_plan(plan, log=lambda _line: None)

    assert (dest / "out" / COPY).read_bytes() == b"{cut"
    assert summary.endswith(f"{DOC} could not be read. It was kept as {COPY} before saving over it."), summary
