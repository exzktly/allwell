"""Row L1: the corrections file (``review/persistence/track_edits.py``) on a scratch folder."""

from __future__ import annotations

import json
import re

import pytest

from review.domain.track_edits import apply_edits
from review.persistence import _io
from review.persistence import track_edits as pe

WELL = "A01"
HEX32 = re.compile(r"^[0-9a-f]{32}$")
UTC = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")


def _cut(cell=("001", "T3", 5), **extra):
    return {"op": "cut", "cell": list(cell), "frames": {"T3": "T3:0a1b2c3d:4194432"}, "source": "motile", **extra}


def _link(parent=("001", "T3", 5), child=("001", "T5", 5), **extra):
    return {"op": "link", "parent": list(parent), "child": list(child),
            "frames": {"T3": "T3:0a1b2c3d:1", "T5": "T5:0a1b2c3d:2"}, "source": "motile", **extra}


def _complete(op, ident, **extra):
    return dict(op, id=ident * 32, written_at="2026-12-06T19:18:53Z", **extra)


def test_the_path_is_the_wells_file_in_the_tracks_folder(tmp_path):
    assert pe.edits_path(tmp_path, WELL) == tmp_path / "tracks" / "A01_edits.json"


def test_no_file_reads_as_no_operations_and_creates_nothing(tmp_path):
    assert pe.read_edits(tmp_path, WELL) == []
    assert not (tmp_path / "tracks").exists()


def test_append_then_read_returns_the_same_dictionaries(tmp_path):
    ops = [_complete(_cut(), "a", batch="9" * 32), _complete(_link(), "b", batch="9" * 32)]
    ids = pe.append_ops(tmp_path, WELL, ops)
    assert ids == ["a" * 32, "b" * 32]
    assert pe.read_edits(tmp_path, WELL) == ops
    doc = json.loads(pe.edits_path(tmp_path, WELL).read_text())
    assert doc["format_version"] == 1 and doc["ops"] == ops


def test_a_second_append_adds_after_the_first(tmp_path):
    first = _complete(_cut(), "a")
    second = _complete(_cut(("001", "T4", 5)), "b")
    pe.append_ops(tmp_path, WELL, [first])
    assert pe.append_ops(tmp_path, WELL, [second]) == ["b" * 32]
    assert pe.read_edits(tmp_path, WELL) == [first, second]


def test_missing_ids_and_times_are_filled_and_the_callers_dicts_are_not_touched(tmp_path):
    one, two = _cut(), _cut(("001", "T4", 5))
    before = [json.dumps(one), json.dumps(two)]
    ids = pe.append_ops(tmp_path, WELL, [one, two])
    assert [json.dumps(one), json.dumps(two)] == before
    assert len(ids) == 2 and ids[0] != ids[1]
    assert all(HEX32.match(i) for i in ids)
    written = pe.read_edits(tmp_path, WELL)
    assert [op["id"] for op in written] == ids
    assert all(UTC.match(op["written_at"]) for op in written)


def test_given_ids_and_times_are_kept(tmp_path):
    op = _complete(_cut(), "f")
    pe.append_ops(tmp_path, WELL, [op])
    assert pe.read_edits(tmp_path, WELL)[0]["id"] == "f" * 32
    assert pe.read_edits(tmp_path, WELL)[0]["written_at"] == "2026-12-06T19:18:53Z"


@pytest.mark.parametrize("bad", [
    {"cell": ["001", "T3", 5]},                       # no op
    {"op": 3, "cell": ["001", "T3", 5]},              # op not a string
    {"op": "cut"},                                    # no cell
    {"op": "delete"},
    {"op": "link", "parent": ["001", "T1", 5]},       # no child
    {"op": "link", "child": ["001", "T1", 5]},        # no parent
])
def test_an_operation_without_its_cells_raises_and_writes_nothing(tmp_path, bad):
    with pytest.raises(ValueError, match="an operation needs an op and the cells it addresses"):
        pe.append_ops(tmp_path, WELL, [_cut(), bad])    # a good one first: nothing of the call is written
    assert not pe.edits_path(tmp_path, WELL).exists()


def test_a_bad_operation_leaves_an_existing_file_byte_identical(tmp_path):
    pe.append_ops(tmp_path, WELL, [_complete(_cut(), "a")])
    path = pe.edits_path(tmp_path, WELL)
    before = path.read_bytes()
    with pytest.raises(ValueError):
        pe.append_ops(tmp_path, WELL, [_cut(("001", "T4", 5)), {"cell": [1]}])
    assert path.read_bytes() == before


def test_the_same_operation_appended_again_is_written_once(tmp_path):
    ops = [_complete(_cut(), "a"), _complete(_link(), "b")]
    assert pe.append_ops(tmp_path, WELL, ops) == ["a" * 32, "b" * 32]
    path = pe.edits_path(tmp_path, WELL)
    before = path.read_bytes()
    # the same operations again, whether or not they carry ids and times of their own
    assert pe.append_ops(tmp_path, WELL, ops) == []
    assert pe.append_ops(tmp_path, WELL, [_cut(), _link()]) == []
    assert path.read_bytes() == before
    assert len(pe.read_edits(tmp_path, WELL)) == 2


def test_a_same_cell_on_a_different_frame_or_a_different_kind_is_a_different_operation(tmp_path):
    pe.append_ops(tmp_path, WELL, [_cut()])
    changed_frame = _cut(frames={"T3": "T3:ffffffff:1"})
    other_cell = _cut(("001", "T4", 5))
    other_field = _cut(("002", "T3", 5))
    delete = {"op": "delete", "cell": ["001", "T3", 5], "frames": _cut()["frames"]}
    assert len(pe.append_ops(tmp_path, WELL, [changed_frame, other_cell, other_field, delete])) == 4
    assert len(pe.read_edits(tmp_path, WELL)) == 5


def test_two_equal_operations_in_one_call_are_written_once(tmp_path):
    assert len(pe.append_ops(tmp_path, WELL, [_cut(), _cut()])) == 1
    assert len(pe.read_edits(tmp_path, WELL)) == 1


def test_an_id_the_file_already_holds_for_another_operation_is_refused(tmp_path):
    pe.append_ops(tmp_path, WELL, [_complete(_cut(), "a")])
    path = pe.edits_path(tmp_path, WELL)
    before = path.read_bytes()
    with pytest.raises(ValueError, match="already used"):
        pe.append_ops(tmp_path, WELL, [_complete(_cut(("001", "T4", 5)), "a")])
    assert path.read_bytes() == before


def test_an_operation_of_a_later_version_is_kept_whole_through_append_and_remove(tmp_path):
    path = pe.edits_path(tmp_path, WELL)
    path.parent.mkdir(parents=True)
    note = {"id": "n" * 32, "op": "annotate", "cell": ["001", "T3", 5], "note": "mitotic", "later": [1, {"k": 2}]}
    first = _complete(_cut(), "a")
    path.write_text(json.dumps({"format_version": 1, "ops": [first, note], "written_by": "later"}))
    second = _complete(_cut(("001", "T4", 5)), "b")
    pe.append_ops(tmp_path, WELL, [second])
    assert pe.read_edits(tmp_path, WELL) == [first, note, second]
    assert pe.remove_ops(tmp_path, WELL, ["a" * 32]) == 1
    ops = pe.read_edits(tmp_path, WELL)
    assert ops == [note, second]
    assert ops[0]["note"] == "mitotic" and ops[0]["later"] == [1, {"k": 2}]
    # a key of the document this version does not know is kept as well
    assert json.loads(path.read_text())["written_by"] == "later"


def test_remove_ops_removes_by_id_counts_and_ignores_unknown_ids(tmp_path):
    ops = [_complete(_cut(), "a"), _complete(_cut(("001", "T4", 5)), "b"), _complete(_cut(("001", "T5", 5)), "c")]
    pe.append_ops(tmp_path, WELL, ops)
    assert pe.remove_ops(tmp_path, WELL, ["b" * 32, "0" * 32]) == 1
    assert pe.read_edits(tmp_path, WELL) == [ops[0], ops[2]]
    path = pe.edits_path(tmp_path, WELL)
    before = path.read_bytes()
    assert pe.remove_ops(tmp_path, WELL, ["0" * 32]) == 0
    assert path.read_bytes() == before
    assert pe.remove_ops(tmp_path, WELL, []) == 0


def test_remove_ops_without_a_file_removes_nothing_and_creates_nothing(tmp_path):
    assert pe.remove_ops(tmp_path, WELL, ["a" * 32]) == 0
    assert not (tmp_path / "tracks").exists()


def test_removing_the_last_operation_keeps_the_file_with_an_empty_list(tmp_path):
    pe.append_ops(tmp_path, WELL, [_complete(_cut(), "a")])
    assert pe.remove_ops(tmp_path, WELL, ["a" * 32]) == 1
    path = pe.edits_path(tmp_path, WELL)
    assert path.exists()
    assert json.loads(path.read_text()) == {"format_version": 1, "ops": []}
    assert pe.read_edits(tmp_path, WELL) == []


def test_a_newer_format_is_refused_by_every_function_and_the_file_is_not_touched(tmp_path):
    path = pe.edits_path(tmp_path, WELL)
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"format_version": 2, "ops": [{"id": "x" * 32, "op": "future"}]}))
    before = path.read_bytes()
    with pytest.raises(pe.EditsFormatTooNew) as read:
        pe.read_edits(tmp_path, WELL)
    assert (read.value.found, read.value.supported) == (2, 1)
    with pytest.raises(pe.EditsFormatTooNew):
        pe.append_ops(tmp_path, WELL, [_cut()])
    with pytest.raises(pe.EditsFormatTooNew):
        pe.remove_ops(tmp_path, WELL, ["x" * 32])
    assert path.read_bytes() == before


@pytest.mark.parametrize("text, why", [
    ("{not json", ""),
    ("[]", "top level"),
    ('{"ops": []}', "format_version"),
    ('{"format_version": "1", "ops": []}', "format_version"),
    ('{"format_version": 1}', "ops"),
    ('{"format_version": 1, "ops": {"a": 1}}', "ops"),
    ('{"format_version": 1, "ops": [1]}', "ops"),
    ('{"format_version": 0, "ops": []}', "format_version"),
])
def test_a_file_that_is_not_the_shape_is_unreadable_and_is_not_overwritten(tmp_path, text, why):
    path = pe.edits_path(tmp_path, WELL)
    path.parent.mkdir(parents=True)
    path.write_text(text)
    with pytest.raises(pe.EditsUnreadable) as err:
        pe.read_edits(tmp_path, WELL)
    assert err.value.path == path
    assert why in err.value.reason
    with pytest.raises(pe.EditsUnreadable):
        pe.append_ops(tmp_path, WELL, [_cut()])
    with pytest.raises(pe.EditsUnreadable):
        pe.remove_ops(tmp_path, WELL, ["a" * 32])
    assert path.read_text() == text


def test_a_suspended_write_raises_and_writes_nothing(tmp_path):
    with _io.writes_suspended(tmp_path):
        with pytest.raises(_io.WritesSuspended):
            pe.append_ops(tmp_path, WELL, [_cut()])
    assert not pe.edits_path(tmp_path, WELL).exists()
    # and a removal from a file that exists
    pe.append_ops(tmp_path, WELL, [_complete(_cut(), "a")])
    before = pe.edits_path(tmp_path, WELL).read_bytes()
    with _io.writes_suspended(tmp_path):
        with pytest.raises(_io.WritesSuspended):
            pe.remove_ops(tmp_path, WELL, ["a" * 32])
        assert pe.read_edits(tmp_path, WELL)     # reading is not a write
    assert pe.edits_path(tmp_path, WELL).read_bytes() == before


def test_what_is_written_is_what_apply_edits_applies(tmp_path):
    import pandas as pd
    links = pd.DataFrame({
        "fov": pd.array(["001"] * 3, dtype="string"), "timepoint": pd.array(["T3", "T4", "T5"], dtype="string"),
        "nucleus_id": pd.array([5, 5, 5], dtype="Int64"),
        "prev_timepoint": pd.array([None, "T3", "T4"], dtype="string"),
        "prev_nucleus_id": pd.array([None, 5, 5], dtype="Int64"),
        "corrected_row_px": [1.0, 2.0, 3.0], "corrected_col_px": [1.0, 2.0, 3.0]})
    pe.append_ops(tmp_path, WELL, [_cut(("001", "T5", 5))])
    out, report = apply_edits(links, pe.read_edits(tmp_path, WELL), None)
    assert len(report.applied) == 1
    assert out["prev_nucleus_id"].isna().tolist() == [True, False, True]
