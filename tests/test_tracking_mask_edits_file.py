"""Rows S2 and S3: the mask edits file (``review/persistence/mask_edits.py``) on a scratch folder."""

from __future__ import annotations

import json
import re

import numpy as np
import pytest

from review.domain.mask_edits import apply_mask_edits
from review.persistence import _io
from review.persistence import mask_edits as pm
from review.persistence import track_edits as pt

WELL = "A01"
HEX32 = re.compile(r"^[0-9a-f]{32}$")
UTC = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
CS = "T2:0a1b2c3d:80"
SQUARE = [[1, 1], [3, 1], [3, 3], [1, 3]]


def _add(label=4, **extra):
    return {"op": "add", "fov": "001", "timepoint": "T2", "frames": {"T2": CS}, "source": "all-well",
            "label": label, "polygon": SQUARE, **extra}


def _delete(label=1, **extra):
    return {"op": "delete", "fov": "001", "timepoint": "T2", "frames": {"T2": CS}, "source": "all-well",
            "label": label, **extra}


def _complete(op, ident, **extra):
    return dict(op, id=ident * 32, written_at="2026-12-06T19:18:53Z", **extra)


def test_the_path_is_the_wells_mask_edits_file_in_the_tracks_folder(tmp_path):
    assert pm.mask_edits_path(tmp_path, WELL) == tmp_path / "tracks" / "A01_mask_corrections.json"


def test_the_path_finds_the_file_under_any_spelling_of_the_label(tmp_path):
    tracks = tmp_path / "tracks"
    tracks.mkdir()
    (tracks / "A1_mask_corrections.json").write_text('{"format_version": 1, "ops": []}')
    assert pm.mask_edits_path(tmp_path, "A01") == tracks / "A1_mask_corrections.json"
    assert pm.mask_edits_path(tmp_path, "A10") == tracks / "A10_mask_corrections.json"  # not A1's file


def test_an_append_lands_in_the_existing_files_spelling_and_never_beside_it(tmp_path):
    tracks = tmp_path / "tracks"
    tracks.mkdir()
    (tracks / "A1_mask_corrections.json").write_text('{"format_version": 1, "ops": []}')
    pm.append_ops(tmp_path, WELL, [_add()])
    assert sorted(p.name for p in tracks.iterdir()) == ["A1_mask_corrections.json"]
    assert len(pm.read_mask_edits(tmp_path, WELL)) == 1


def test_the_mask_file_and_the_track_corrections_file_never_find_each_other(tmp_path):
    tracks = tmp_path / "tracks"
    tracks.mkdir()
    (tracks / "A01_edits.json").write_text('{"format_version": 1, "ops": []}')
    assert pm.mask_edits_path(tmp_path, WELL) == tracks / "A01_mask_corrections.json"
    pm.append_ops(tmp_path, WELL, [_add()])
    assert pt.edits_path(tmp_path, WELL) == tracks / "A01_edits.json"  # still the track file, not the mask one
    assert pt.read_edits(tmp_path, WELL) == []
    assert len(pm.read_mask_edits(tmp_path, WELL)) == 1


def test_no_file_reads_as_no_operations_and_creates_nothing(tmp_path):
    assert pm.read_mask_edits(tmp_path, WELL) == []
    assert not (tmp_path / "tracks").exists()


def test_append_then_read_returns_the_same_dictionaries(tmp_path):
    ops = [_complete(_add(), "a", batch="9" * 32), _complete(_delete(), "b", batch="9" * 32)]
    assert pm.append_ops(tmp_path, WELL, ops) == ["a" * 32, "b" * 32]
    assert pm.read_mask_edits(tmp_path, WELL) == ops
    doc = json.loads(pm.mask_edits_path(tmp_path, WELL).read_text())
    assert doc["format_version"] == 1 and doc["ops"] == ops


def test_a_second_append_adds_after_the_first(tmp_path):
    first, second = _complete(_add(), "a"), _complete(_delete(), "b")
    pm.append_ops(tmp_path, WELL, [first])
    assert pm.append_ops(tmp_path, WELL, [second]) == ["b" * 32]
    assert pm.read_mask_edits(tmp_path, WELL) == [first, second]


def test_missing_ids_and_times_are_filled_and_the_callers_dicts_are_not_touched(tmp_path):
    one, two = _add(), _delete()
    before = [json.dumps(one), json.dumps(two)]
    ids = pm.append_ops(tmp_path, WELL, [one, two])
    assert [json.dumps(one), json.dumps(two)] == before
    stored = pm.read_mask_edits(tmp_path, WELL)
    assert [op["id"] for op in stored] == ids and all(HEX32.match(i) for i in ids) and ids[0] != ids[1]
    assert all(UTC.match(op["written_at"]) for op in stored)


def test_given_ids_and_times_are_kept(tmp_path):
    op = _add(id="1" * 32, written_at="2020-01-02T03:04:05Z")
    pm.append_ops(tmp_path, WELL, [op])
    assert pm.read_mask_edits(tmp_path, WELL) == [op]


@pytest.mark.parametrize(
    "bad",
    [
        {"fov": "001", "timepoint": "T2", "frames": {"T2": CS}, "label": 4},  # no op
        _add() | {"op": 3},
        {k: v for k, v in _add().items() if k != "polygon"},
        {k: v for k, v in _add().items() if k != "label"},
        {k: v for k, v in _delete().items() if k != "label"},
        {k: v for k, v in _add().items() if k != "frames"},
        {k: v for k, v in _add().items() if k != "fov"},
        {k: v for k, v in _add().items() if k != "timepoint"},
        {"op": "merge", "fov": "001", "timepoint": "T2", "frames": {"T2": CS}, "labels": [1, 2]},  # no into
        {"op": "paint", "fov": "001", "timepoint": "T2", "frames": {"T2": CS}, "label": 5},  # no rle
        None,
    ],
)
def test_an_operation_without_what_it_addresses_raises_and_writes_nothing(tmp_path, bad):
    with pytest.raises(ValueError):
        pm.append_ops(tmp_path, WELL, [_add(), bad])
    assert pm.op_problem(bad) is not None
    assert not pm.mask_edits_path(tmp_path, WELL).exists()


@pytest.mark.parametrize("bad", ["", "abc", "A" * 32, "0" * 31, "0" * 33, 7])
def test_an_id_that_is_not_32_lower_case_hex_digits_raises_and_writes_nothing(tmp_path, bad):
    with pytest.raises(ValueError):
        pm.append_ops(tmp_path, WELL, [_add(id=bad)])
    assert not pm.mask_edits_path(tmp_path, WELL).exists()


def test_a_valid_operation_has_no_problem():
    assert pm.op_problem(_add()) is None
    assert pm.op_problem(_complete(_delete(), "a")) is None


def test_resending_the_same_operations_with_the_same_ids_writes_them_once(tmp_path):
    ops = [_complete(_add(), "a"), _complete(_delete(), "b")]
    assert pm.append_ops(tmp_path, WELL, ops) == ["a" * 32, "b" * 32]
    assert pm.append_ops(tmp_path, WELL, ops) == []
    assert pm.read_mask_edits(tmp_path, WELL) == ops


def test_an_id_the_file_already_holds_for_another_operation_is_refused(tmp_path):
    pm.append_ops(tmp_path, WELL, [_complete(_add(), "a")])
    with pytest.raises(ValueError):
        pm.append_ops(tmp_path, WELL, [_complete(_delete(), "a")])
    assert len(pm.read_mask_edits(tmp_path, WELL)) == 1


def test_two_equal_operations_with_different_ids_are_both_written(tmp_path):
    pm.append_ops(tmp_path, WELL, [_delete(), _delete()])
    assert len(pm.read_mask_edits(tmp_path, WELL)) == 2


def test_numpy_numbers_are_written_as_plain_numbers_and_the_file_is_valid_json(tmp_path):
    op = _add(label=np.int64(4), polygon=[[np.float64(1.5), np.int32(1)], [3, 1], [3, np.float32(3.0)]])
    op["frames"] = {"T2": CS}
    pm.append_ops(tmp_path, WELL, [op])
    stored = json.loads(pm.mask_edits_path(tmp_path, WELL).read_text())["ops"][0]
    assert stored["label"] == 4 and type(stored["label"]) is int
    assert stored["polygon"] == [[1.5, 1], [3, 1], [3, 3.0]]
    assert all(type(v) in (int, float) for vertex in stored["polygon"] for v in vertex)


def test_remove_ops_removes_by_id_counts_and_ignores_unknown_ids(tmp_path):
    ops = [_complete(_add(), "a"), _complete(_delete(), "b"), _complete(_delete(2), "c")]
    pm.append_ops(tmp_path, WELL, ops)
    assert pm.remove_ops(tmp_path, WELL, ["b" * 32, "9" * 32]) == 1
    assert pm.read_mask_edits(tmp_path, WELL) == [ops[0], ops[2]]


def test_remove_ops_refuses_a_bare_string_of_ids(tmp_path):
    with pytest.raises(TypeError):
        pm.remove_ops(tmp_path, WELL, "a" * 32)


def test_remove_ops_without_a_file_removes_nothing_and_creates_nothing(tmp_path):
    assert pm.remove_ops(tmp_path, WELL, ["a" * 32]) == 0
    assert not (tmp_path / "tracks").exists()


def test_removing_the_last_operation_keeps_the_file_with_an_empty_list(tmp_path):
    pm.append_ops(tmp_path, WELL, [_complete(_add(), "a")])
    assert pm.remove_ops(tmp_path, WELL, ["a" * 32]) == 1
    assert json.loads(pm.mask_edits_path(tmp_path, WELL).read_text()) == {"format_version": 1, "ops": [], "label_high_water": {"001": {"T2": 4}}}


def test_an_operation_and_a_top_level_key_of_a_later_version_survive_append_and_remove(tmp_path):
    later = {"op": "feather", "id": "e" * 32, "future_key": [1, {"x": 2}], "label": 3}
    path = pm.mask_edits_path(tmp_path, WELL)
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"format_version": 1, "ops": [later], "note": {"keep": "me"}}))
    pm.append_ops(tmp_path, WELL, [_complete(_add(), "a")])
    pm.remove_ops(tmp_path, WELL, ["a" * 32])
    doc = json.loads(path.read_text())
    assert doc == {"format_version": 1, "ops": [later], "note": {"keep": "me"}, "label_high_water": {"001": {"T2": 4}}}


def test_a_newer_format_is_refused_by_every_function_and_the_file_is_not_touched(tmp_path):
    path = pm.mask_edits_path(tmp_path, WELL)
    path.parent.mkdir(parents=True)
    text = json.dumps({"format_version": 2, "ops": []})
    path.write_text(text)
    for call in (
        lambda: pm.read_mask_edits(tmp_path, WELL),
        lambda: pm.append_ops(tmp_path, WELL, [_add()]),
        lambda: pm.remove_ops(tmp_path, WELL, ["a" * 32]),
    ):
        with pytest.raises(pm.EditsFormatTooNew) as err:
            call()
        assert (err.value.found, err.value.supported) == (2, 1)
    assert path.read_text() == text


def test_the_errors_are_the_track_corrections_files_so_one_except_serves_both():
    assert pm.EditsFormatTooNew is pt.EditsFormatTooNew and pm.EditsUnreadable is pt.EditsUnreadable


@pytest.mark.parametrize(
    "text",
    ["", "{not json", "[]", '{"ops": []}', '{"format_version": "1", "ops": []}', '{"format_version": true, "ops": []}',
     '{"format_version": 0, "ops": []}', '{"format_version": 1}', '{"format_version": 1, "ops": [3]}'],
)
def test_a_file_that_is_not_the_shape_is_unreadable_and_is_not_overwritten(tmp_path, text):
    path = pm.mask_edits_path(tmp_path, WELL)
    path.parent.mkdir(parents=True)
    path.write_text(text)
    for call in (
        lambda: pm.read_mask_edits(tmp_path, WELL),
        lambda: pm.append_ops(tmp_path, WELL, [_add()]),
        lambda: pm.remove_ops(tmp_path, WELL, ["a" * 32]),
    ):
        with pytest.raises(pm.EditsUnreadable) as err:
            call()
        assert err.value.path == path and path.name in str(err.value)
    assert path.read_text() == text


def test_a_suspended_write_raises_and_writes_nothing(tmp_path):
    with _io.writes_suspended(tmp_path):
        with pytest.raises(_io.WritesSuspended):
            pm.append_ops(tmp_path, WELL, [_add()])
    assert not pm.mask_edits_path(tmp_path, WELL).exists()
    pm.append_ops(tmp_path, WELL, [_complete(_add(), "a")])
    before = pm.mask_edits_path(tmp_path, WELL).read_bytes()
    with _io.writes_suspended(tmp_path):
        with pytest.raises(_io.WritesSuspended):
            pm.remove_ops(tmp_path, WELL, ["a" * 32])
        assert pm.read_mask_edits(tmp_path, WELL)  # reading is not a write
    assert pm.mask_edits_path(tmp_path, WELL).read_bytes() == before


def test_the_folder_is_synced_after_the_replace(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(pm, "_fsync_dir", lambda directory: calls.append(directory))
    pm.append_ops(tmp_path, WELL, [_add()])
    assert calls == [tmp_path / "tracks"]


# --- row S3: minting labels through the file --------------------------------------------------------------


def _frame():
    m = np.zeros((8, 10), dtype=np.int32)
    m[1:4, 1:5] = 1
    m[1:4, 5:9] = 2
    m[5:7, 1:3] = 3
    return m


def test_two_adds_made_one_after_another_get_distinct_labels_that_survive_a_reread(tmp_path):
    frame = _frame()
    first_label = pm.mint_label(tmp_path, WELL, "001", "T2", frame)
    pm.append_ops(tmp_path, WELL, [_add(first_label)])
    second_label = pm.mint_label(tmp_path, WELL, "001", "T2", frame)
    pm.append_ops(tmp_path, WELL, [_add(second_label, polygon=[[6, 5], [9, 5], [9, 7], [6, 7]])])
    assert (first_label, second_label) == (4, 5)
    assert [op["label"] for op in pm.read_mask_edits(tmp_path, WELL)] == [4, 5]


def test_a_label_is_not_reused_after_its_cell_is_erased_or_after_its_operation_is_withdrawn(tmp_path):
    # This test used to assert 4 after the withdrawal, which pinned the defect: a saved link or override that named
    # cell 4 then attached to the next cell drawn.
    frame = _frame()
    ids = pm.append_ops(tmp_path, WELL, [_add(4), _delete(4)])
    assert pm.mint_label(tmp_path, WELL, "001", "T2", frame) == 5
    pm.remove_ops(tmp_path, WELL, ids)
    assert pm.mint_label(tmp_path, WELL, "001", "T2", frame) == 5
    again = pm.append_ops(tmp_path, WELL, [_add(5)])      # a redo-like write of label 5: the next is 6, with or without it
    assert pm.mint_label(tmp_path, WELL, "001", "T2", frame) == 6
    pm.remove_ops(tmp_path, WELL, again)
    assert pm.mint_label(tmp_path, WELL, "001", "T2", frame) == 6


def test_the_high_water_mark_is_per_field_frame_and_covers_a_file_written_before_it_existed(tmp_path):
    frame = _frame()
    path = pm.mask_edits_path(tmp_path, WELL)
    path.parent.mkdir(parents=True)
    old = _add(7)
    old["id"] = "a" * 32
    path.write_text(json.dumps({"format_version": 1, "ops": [old], "future_key": 1}), encoding="utf-8")
    pm.remove_ops(tmp_path, WELL, ["a" * 32])             # undo of an op the old file held with no mark
    assert pm.mint_label(tmp_path, WELL, "001", "T2", frame) == 8
    assert pm.mint_label(tmp_path, WELL, "001", "T3", frame) == 4
    assert pm.mint_label(tmp_path, WELL, "002", "T2", frame) == 4
    assert json.loads(path.read_text(encoding="utf-8"))["future_key"] == 1


def test_a_label_a_track_edit_or_an_override_names_is_never_minted(tmp_path):
    frame = _frame()
    pt.append_ops(tmp_path, WELL, [{"op": "link", "parent": ["001", "T1", 2], "child": ["001", "T2", 9]},
                                   {"op": "cut", "cell": ["001", "T2", 12]},
                                   {"op": "delete", "cell": ["002", "T2", 40]}])
    assert pm.mint_label(tmp_path, WELL, "001", "T2", frame) == 13       # the link's child 9 and the cut's 12, not 002's 40
    (tmp_path / "cell_overrides.json").write_text(json.dumps({"version": 2, "overrides": [
        {"well": WELL, "fov": "001", "tp": "T2", "nucleus_id": "20", "included": "0", "seg_fp": "stale"},
        {"well": "B02", "fov": "001", "tp": "T2", "nucleus_id": "50", "included": "0"}]}), encoding="utf-8")
    assert pm.mint_label(tmp_path, WELL, "001", "T2", frame) == 21       # a stale override still counts; another well's does not


def test_what_is_written_is_what_apply_mask_edits_applies(tmp_path):
    ids = pm.append_ops(tmp_path, WELL, [_add(4), _delete(3)])
    out, rep = apply_mask_edits(_frame(), pm.read_mask_edits(tmp_path, WELL), CS)
    assert rep.applied == tuple(ids) and (out == 4).sum() == 4 and (out == 3).sum() == 0
