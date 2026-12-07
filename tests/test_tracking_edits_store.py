"""Row L2: the track store applies the corrections file, through the sequence the app runs.

Every test builds J13's tracked dataset, writes operations with ``append_ops``, drops the well's memo entry with
``invalidate``, calls ``load_well_tracks`` and (for the per-cell frame) the cache projector, and asserts exact
numbers. ``remove_ops`` then gives back exactly the unedited result.

The numbers come from the dataset: ``A01`` field ``001``, nucleus 8 is track 4 (seven cells, ``00h00m`` to
``03h00m``, ending at ``(44, 24)``, clear of the 15 px edge margin), and field ``002`` has a gap at ``03h00m``
that splits nucleus 1 into tracks 10 (``00h00m`` to ``02h30m``, path 10) and 17 (``03h30m`` to ``05h30m``, path 8).
"""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pandas as pd
import pytest

from pipeline import track_tables as tt
from review.data import track_store
from review.data.track_store import correction_notes
from review.persistence.track_edits import append_ops, remove_ops
from tests._minimal_shell import load_dataset, minimal_shell
from tests.fixtures.tracked_dataset import SCHEMA, SEPARATOR, build_tracked_dataset

pytest.importorskip("tifffile")

PROBLEM_NEWER = "The corrections file for A01 was written by a newer All-Well and is not applied."


@pytest.fixture
def memo():
    track_store.clear_memo()
    yield
    track_store.clear_memo()


@pytest.fixture
def projector():
    from review.features.registry import build_feature_registry

    yield
    build_feature_registry()


def _dataset(tmp_path, **kwargs):
    kwargs.setdefault("wells", ("A01", "B01"))
    return build_tracked_dataset(tmp_path / "ds", **kwargs)


def _sums(ds, well="A01"):
    return tt.frame_checksums(ds.out_dir / f"{well}_out.zip", schema=SCHEMA, sep=SEPARATOR)


def _frames(ds, *cells, well="A01"):
    sums = _sums(ds, well)
    return {tp: sums[(fov, tp)] for fov, tp in cells}


def _cut(ds, cell, **extra):
    return {"op": "cut", "cell": list(cell), "frames": _frames(ds, cell[:2]), **extra}


def _load(ds, well="A01"):
    """What the app does after a write: drop the entry, read the well again."""
    track_store.invalidate(ds.out_dir, well)
    return track_store.load_well_tracks(ds.out_dir, well, schema=SCHEMA, sep=SEPARATOR)


def _open(qtbot, ds):
    from review.features.registry import _register_cache_projectors

    class _Registry:
        def get(self, name):
            return object() if name == "Tracking" else None

    ctx, window = minimal_shell(qtbot)
    window._ctx, window._app_state, window._features = ctx, ctx.state, ctx.features
    _register_cache_projectors(_Registry())
    load_dataset(ctx, ds.out_dir)
    return ctx


def _project(ctx, well="A01"):
    from review.data.track_join import apply_tracks_to_cache

    assert apply_tracks_to_cache(ctx, well) == []
    return ctx.state.dataset.cache[well]


def _row(frame, fov, timepoint, nucleus):
    hit = frame[(frame["fov"].astype(str) == fov) & (frame["timepoint"].astype(str) == timepoint)
                & (frame["nucleus_id"] == nucleus)]
    assert len(hit) == 1
    return hit.iloc[0]


def _track(tracks, track_id):
    hit = tracks.table[tracks.table["track_id"] == track_id]
    assert len(hit) == 1, f"{len(hit)} rows for track {track_id}"
    return hit.iloc[0]


# ── a cut ────────────────────────────────────────────────────────────────────────────────────────────────


def test_a_cut_splits_the_track_and_renumbers_the_ones_after_it(qtbot, tmp_path, memo, projector):
    ds = _dataset(tmp_path)
    ctx = _open(qtbot, ds)
    before = _load(ds)
    assert len(before.table) == 21 and before.edit_report.applied == () and before.ops == ()
    assert before.deleted.empty and not before.links["track_edited"].any()
    unedited_frame = _project(ctx).copy()

    (op_id,) = append_ops(ds.out_dir, "A01", [_cut(ds, ("001", "01h30m", 8))])
    after = _load(ds)

    assert after.edit_report.applied == (op_id,) and after.edit_report.problem is None
    assert [o["id"] for o in after.ops] == [op_id]
    assert after.deleted.empty
    assert len(after.table) == 22 and len(tt.read_table(tt.tracks_path(ds.out_dir / "tracks", "A01"))) == 21
    one = after.table[after.table["fov"] == "001"].set_index("track_id")
    assert list(one.index) == list(range(1, 11))
    first, second = one.loc[4], one.loc[5]
    assert (first["first_timepoint"], first["last_timepoint"], first["n_cells"]) == ("00h00m", "01h00m", 3)
    assert (second["first_timepoint"], second["last_timepoint"], second["n_cells"]) == ("01h30m", "03h00m", 4)
    assert first["fate"] == "lost" and second["start"] == "appeared"
    # nucleus 9 is now track 6, nucleus 3 track 7, nucleus 4 track 8, nuclei 5 and 6 tracks 9 and 10
    links = after.links[after.links["fov"] == "001"]
    assert {int(n): sorted(set(g["track_id"])) for n, g in links.groupby("nucleus_id")} == {
        1: [1], 2: [2], 3: [7], 4: [8], 5: [9], 6: [10], 7: [3], 8: [4, 5], 9: [6]}
    assert one["parent_track_id"].dropna().astype(int).to_dict() == {7: 2, 8: 2, 9: 7, 10: 7}
    # every cell of both halves is edited, track 2 (the cut touched neither) is not
    edited = links.groupby("track_id")["track_edited"].all().to_dict()
    assert {t for t, flag in edited.items() if flag} == {4, 5}
    assert not links[links["track_id"] == 2]["track_edited"].any()

    frame = _project(ctx)
    assert (_row(frame, "1", "01h00m", 8)["track_id"], _row(frame, "1", "01h30m", 8)["track_id"]) == (4, 5)
    assert bool(_row(frame, "1", "01h30m", 8)["track_edited"]) and not bool(_row(frame, "1", "01h30m", 2)["track_edited"])
    assert _row(frame, "1", "01h30m", 8)["step_px"] != _row(frame, "1", "01h30m", 8)["step_px"]   # NaN: no link now

    # withdrawing it gives back exactly the unedited result
    assert remove_ops(ds.out_dir, "A01", [op_id]) == 1
    again = _load(ds)
    pd.testing.assert_frame_equal(again.links, before.links)
    pd.testing.assert_frame_equal(again.table, before.table)
    assert again.ops == () and again.deleted.empty and again.edit_report.applied == ()
    pd.testing.assert_frame_equal(_project(ctx)[unedited_frame.columns], unedited_frame)


# ── a delete ─────────────────────────────────────────────────────────────────────────────────────────────


def test_a_delete_takes_the_cell_out_and_the_next_one_starts_a_track(qtbot, tmp_path, memo, projector):
    ds = _dataset(tmp_path)
    ctx = _open(qtbot, ds)
    cell = ("001", "02h00m", 1)
    append_ops(ds.out_dir, "A01", [{"op": "delete", "cell": list(cell), "frames": _frames(ds, cell[:2])}])
    tracks = _load(ds)
    assert tracks.deleted.to_dict("list") == {"fov": ["001"], "timepoint": ["02h00m"], "nucleus_id": [1]}
    assert tracks.deleted["nucleus_id"].dtype == "Int64"
    assert cell not in set(zip(tracks.links["fov"], tracks.links["timepoint"], tracks.links["nucleus_id"]))
    late = _track(tracks, 8)
    assert (late["fov"], late["first_timepoint"], late["start"], late["n_cells"]) == ("001", "02h30m", "appeared", 7)
    assert _track(tracks, 1)["last_timepoint"] == "01h30m"
    assert tracks.edit_report.deleted == frozenset({cell})

    frame = _project(ctx)
    gone = _row(frame, "1", "02h00m", 1)
    assert pd.isna(gone["track_id"]) and pd.isna(gone["step_px"]) and bool(gone["track_edited"]) is True
    untouched = _row(frame, "1", "02h00m", 7)
    assert untouched["track_id"] == 3 and bool(untouched["track_edited"]) is False
    assert (_row(frame, "1", "02h30m", 1)["track_id"], bool(_row(frame, "1", "02h30m", 1)["track_edited"])) == (8, True)
    # a cell the tracker never saw is not "edited"
    assert frame["track_edited"].dtype == bool


# ── a link across the gap, in the field with drift ───────────────────────────────────────────────────────


def test_a_link_across_the_gap_joins_the_tracks_and_counts_no_step_across_it(qtbot, tmp_path, memo, projector):
    ds = _dataset(tmp_path)
    parent, child = ("002", "02h30m", 1), ("002", "03h30m", 1)
    append_ops(ds.out_dir, "A01", [{
        "op": "link", "parent": list(parent), "child": list(child), "frames": _frames(ds, parent[:2], child[:2])}])
    tracks = _load(ds)
    assert len(tracks.table) == 20
    joined = _track(tracks, 10)
    assert (joined["first_timepoint"], joined["last_timepoint"], joined["n_cells"]) == ("00h00m", "05h30m", 11)
    # the two former paths (10 and 8) added; the step across the gap (4.0) is not counted, so not 22
    assert joined["path_px"] == 18.0 and joined["mean_step_px"] == 2.0
    nucleus_one = tracks.links[(tracks.links["fov"] == "002") & (tracks.links["nucleus_id"] == 1)]
    assert set(nucleus_one["track_id"]) == {10} and nucleus_one["track_edited"].all()
    assert nucleus_one[nucleus_one["timepoint"] == "03h30m"]["step_px"].tolist() == [4.0]   # (8, 18) to (8, 22)
    assert _track(tracks, 17)["first_timepoint"] == "03h30m" and _track(tracks, 17)["n_cells"] == 1   # the old 18

    ctx = _open(qtbot, ds)
    frame = _project(ctx)
    assert _row(frame, "2", "03h30m", 1)["track_id"] == 10 and _row(frame, "2", "03h30m", 1)["step_px"] == 4.0


# ── operations in two fields, and the memo ───────────────────────────────────────────────────────────────


def test_operations_in_two_fields_are_both_applied(tmp_path, memo):
    ds = _dataset(tmp_path)
    ids = append_ops(ds.out_dir, "A01", [_cut(ds, ("001", "01h30m", 8)), _cut(ds, ("002", "01h30m", 8))])
    tracks = _load(ds)
    assert tracks.edit_report.applied == tuple(ids) and len(tracks.table) == 23
    flagged = tracks.links[tracks.links["track_edited"]]
    assert sorted(set(flagged["fov"])) == ["001", "002"]
    assert set(flagged["nucleus_id"]) == {8}


def test_the_memo_sees_an_edit_even_without_an_invalidate(tmp_path, memo):
    ds = _dataset(tmp_path)
    one = track_store.load_well_tracks(ds.out_dir, "A01", schema=SCHEMA, sep=SEPARATOR)
    append_ops(ds.out_dir, "A01", [_cut(ds, ("001", "01h30m", 8))])
    two = track_store.load_well_tracks(ds.out_dir, "A01", schema=SCHEMA, sep=SEPARATOR)
    assert two is not one and len(two.table) == len(one.table) + 1


# ── operations that do not apply ─────────────────────────────────────────────────────────────────────────


def test_a_declined_operation_is_reported_with_its_reason_and_changes_nothing(tmp_path, memo):
    from review.domain.track_edits import REASON_NO_LINK

    ds = _dataset(tmp_path)
    base = _load(ds)
    (op_id,) = append_ops(ds.out_dir, "A01", [_cut(ds, ("001", "00h00m", 1))])   # a first cell has no link to cut
    tracks = _load(ds)
    assert tracks.edit_report.not_applicable == ((op_id, REASON_NO_LINK),) and tracks.edit_report.applied == ()
    assert [o["id"] for o in tracks.ops] == [op_id]
    pd.testing.assert_frame_equal(tracks.table, base.table)
    assert not tracks.links["track_edited"].any()


def test_an_operation_made_on_other_pixels_is_stale_and_the_link_stays_as_tracked(tmp_path, memo):
    ds = _dataset(tmp_path)
    base = _load(ds)
    wrong = {"01h30m": _sums(ds)[("002", "01h30m")]}     # the checksum of a different frame
    (op_id,) = append_ops(ds.out_dir, "A01", [{"op": "cut", "cell": ["001", "01h30m", 8], "frames": wrong}])
    tracks = _load(ds)
    assert tracks.edit_report.stale == (op_id,) and tracks.edit_report.applied == ()
    assert tracks.field_states == {"001": "tracked", "002": "tracked"}
    pd.testing.assert_frame_equal(tracks.links, base.links)
    assert (tracks.links[(tracks.links["fov"] == "001") & (tracks.links["nucleus_id"] == 8)]["track_id"] == 4).all()


def test_a_rewritten_label_makes_the_field_stale_and_its_operation_stale(tmp_path, memo):
    ds = _dataset(tmp_path)
    (op_id,) = append_ops(ds.out_dir, "A01", [_cut(ds, ("001", "01h30m", 8))])
    path = ds.out_dir / "A01_out.zip"
    with zipfile.ZipFile(path) as source:
        members = [(i.filename, source.read(i.filename)) for i in source.infolist()]
    with zipfile.ZipFile(path, "w") as out:
        for name, data in members:
            out.writestr(name, data + b"\0" if "_A01_001_01h30m_labels" in name else data)
    tracks = _load(ds)
    assert tracks.field_states == {"001": "stale", "002": "tracked"}
    assert tracks.edit_report.stale == (op_id,) and tracks.edit_report.applied == ()
    assert set(tracks.links["fov"]) == {"002"}                      # the stale field shows no tracks at all
    assert not tracks.links["track_edited"].any()


def test_without_the_archive_the_operations_apply_and_the_fields_are_unverified(tmp_path, memo):
    ds = _dataset(tmp_path)
    (op_id,) = append_ops(ds.out_dir, "A01", [_cut(ds, ("001", "01h30m", 8))])
    (ds.out_dir / "A01_out.zip").unlink()
    tracks = _load(ds)
    assert tracks.field_states == {"001": "unverified", "002": "unverified"}
    assert tracks.edit_report.applied == (op_id,) and len(tracks.table) == 22


# ── a file that cannot be used ───────────────────────────────────────────────────────────────────────────


def test_a_newer_edits_file_is_named_and_the_trackers_links_stay(tmp_path, memo):
    ds = _dataset(tmp_path)
    base = _load(ds)
    tt.edits_path(ds.out_dir / "tracks", "A01").write_text(json.dumps({"format_version": 2, "ops": []}))
    tracks = _load(ds)
    assert tracks.edit_report.problem == PROBLEM_NEWER
    assert tracks.ops == () and tracks.edit_report.applied == ()
    pd.testing.assert_frame_equal(tracks.links, base.links)
    pd.testing.assert_frame_equal(tracks.table, base.table)
    assert track_store.well_kind(tracks) == ("tracked", "")


def test_an_unreadable_edits_file_is_named_and_the_well_still_loads_unedited(tmp_path, memo):
    ds = _dataset(tmp_path)
    base = _load(ds)
    tt.edits_path(ds.out_dir / "tracks", "A01").write_text("{this is not json")
    tracks = _load(ds)
    problem = tracks.edit_report.problem
    assert problem.startswith("The corrections file for A01 could not be read and is not applied: ")
    assert "Expecting property name" in problem
    assert tracks.ops == () and tracks.field_states == {"001": "tracked", "002": "tracked"}
    pd.testing.assert_frame_equal(tracks.links, base.links)
    pd.testing.assert_frame_equal(tracks.table, base.table)
    assert len(tracks.table) == 21      # never an empty well, and never silently unedited


def test_corrections_of_an_untracked_well_are_not_read(tmp_path, memo):
    ds = _dataset(tmp_path, untracked=("B01",))
    tracks_dir = ds.out_dir / "tracks"
    tt.edits_path(tracks_dir, "B01").write_text(json.dumps({"format_version": 1, "ops": [
        {"id": "a" * 32, "op": "cut", "cell": ["001", "01h30m", 8], "frames": {"01h30m": "x"}}]}))
    tracks = _load(ds, "B01")
    assert tracks.record is None and tracks.ops == () and tracks.edit_report is None and tracks.links.empty
    assert track_store.well_kind(tracks) == ("untracked", "")


def test_corrections_of_a_wholly_stale_well_are_all_stale(tmp_path, memo):
    ds = _dataset(tmp_path, stale=("A01",))
    # the operations were made on the frames the tracks were made from; the archive has since changed
    wrong = {"01h30m": "0" * 8}
    (op_id,) = append_ops(ds.out_dir, "A01", [{"op": "cut", "cell": ["001", "01h30m", 8], "frames": wrong}])
    tracks = _load(ds)
    assert set(tracks.field_states.values()) == {"stale"}
    assert tracks.edit_report.stale == (op_id,) and tracks.edit_report.applied == ()
    assert tracks.links.empty and tracks.table.empty


# ── cost: the archive's directory is listed, never read ──────────────────────────────────────────────────


@pytest.mark.parametrize("n_ops", [1, 50])
def test_the_archive_is_opened_twice_whatever_the_number_of_operations(tmp_path, memo, monkeypatch, n_ops):
    ds = _dataset(tmp_path)
    links = tt.read_links(tt.links_path(ds.out_dir / "tracks", "A01"))
    cells = [(f, t, int(n)) for f, t, n in zip(links["fov"], links["timepoint"], links["nucleus_id"])][:n_ops]
    sums = _sums(ds)
    append_ops(ds.out_dir, "A01", [
        {"op": "delete", "cell": list(c), "frames": {c[1]: sums[(c[0], c[1])]}} for c in cells])
    opened: list[str] = []
    real = zipfile.ZipFile.__init__

    def counting(self, file, *args, **kwargs):
        opened.append(Path(file).name)
        real(self, file, *args, **kwargs)

    def refuse(*_a, **_k):
        raise AssertionError("a member of the archive was read")

    monkeypatch.setattr(zipfile.ZipFile, "__init__", counting)
    monkeypatch.setattr(zipfile.ZipFile, "open", refuse)
    monkeypatch.setattr(zipfile.ZipFile, "read", refuse)
    tracks = _load(ds)
    assert len(tracks.edit_report.applied) == n_ops
    assert opened == ["A01_out.zip", "A01_out.zip"]


# ── review fixes: stale fields, and a problem is never invisible ─────────────────────────────────────────


def _rewrite_label(ds, member_part, well="A01"):
    path = ds.out_dir / f"{well}_out.zip"
    with zipfile.ZipFile(path) as source:
        members = [(i.filename, source.read(i.filename)) for i in source.infolist()]
    hit = 0
    with zipfile.ZipFile(path, "w") as out:
        for name, data in members:
            if member_part in name:
                data, hit = data + b"\0", hit + 1
            out.writestr(name, data)
    assert hit == 1, f"{hit} members matched {member_part}"


STALE_SENTENCE = "1 correction(s) for A01 were made on images that have since changed and are not applied."
DECLINED_SENTENCE = "1 correction(s) for A01 no longer fit its tracks and are not applied."


def _says(caplog, *parts):
    return [r.getMessage() for r in caplog.records if all(p in r.getMessage() for p in parts)]


def test_an_operation_in_a_stale_field_is_stale_not_declined_and_the_other_field_still_applies(tmp_path, memo):
    ds = _dataset(tmp_path)
    on_stale = _cut(ds, ("001", "01h30m", 8))        # its own frame is unchanged; the field's 04h00m is not
    on_live = _cut(ds, ("002", "01h30m", 8))
    ids = append_ops(ds.out_dir, "A01", [on_stale, on_live])
    _rewrite_label(ds, "_A01_001_04h00m_labels")
    tracks = _load(ds)
    assert tracks.field_states == {"001": "stale", "002": "tracked"}
    assert tracks.edit_report.stale == (ids[0],)
    assert tracks.edit_report.not_applicable == () and tracks.edit_report.applied == (ids[1],)
    assert correction_notes(tracks) == (STALE_SENTENCE,)


def test_a_cut_in_a_stale_field_leaves_the_other_fields_track_ids_as_unedited(tmp_path, memo):
    ds = _dataset(tmp_path)
    unedited = _load(ds).table
    expected = unedited[unedited["fov"] == "002"]["track_id"].tolist()
    assert expected      # applying the cut would number field 002 one higher
    append_ops(ds.out_dir, "A01", [_cut(ds, ("001", "01h30m", 8))])
    _rewrite_label(ds, "_A01_001_04h00m_labels")
    tracks = _load(ds)
    assert tracks.table[tracks.table["fov"] == "002"]["track_id"].tolist() == expected


@pytest.mark.parametrize("kind", ["unreadable", "newer", "stale", "declined"])
def test_a_problem_with_the_corrections_is_logged_reported_once_and_in_problems(tmp_path, memo, caplog, kind):
    ds = _dataset(tmp_path)
    edits = tt.edits_path(ds.out_dir / "tracks", "A01")
    if kind == "unreadable":
        edits.write_text("{this is not json")
    elif kind == "newer":
        edits.write_text(json.dumps({"format_version": 2, "ops": []}))
    elif kind == "stale":
        append_ops(ds.out_dir, "A01", [{"op": "cut", "cell": ["001", "01h30m", 8],
                                        "frames": {"01h30m": _sums(ds)[("002", "01h30m")]}}])
    else:
        append_ops(ds.out_dir, "A01", [_cut(ds, ("001", "00h00m", 1))])
    with caplog.at_level("WARNING", logger="review"):
        tracks = _load(ds)
    sentence = {"unreadable": None, "newer": PROBLEM_NEWER, "stale": STALE_SENTENCE, "declined": DECLINED_SENTENCE}[kind]
    notes = correction_notes(tracks)
    assert len(notes) == 1
    if sentence is None:
        assert notes[0].startswith("The corrections file for A01 could not be read and is not applied: ")
    else:
        assert notes == (sentence,)
    assert len(_says(caplog, "A01", "A01_edits.json", notes[0])) == 1
    assert track_store.problems(tracks) == ("corrections",)
    once = "Tracks: 1 well(s) have corrections that are not applied (A01)."
    assert track_store.take_unreported(ds.out_dir, "A01") == once
    assert track_store.take_unreported(ds.out_dir, "A01") is None
    if kind in ("unreadable", "newer"):
        assert len(tracks.table) == 21 and tracks.ops == ()      # loaded unedited


def test_a_well_with_nothing_wrong_with_its_corrections_says_nothing(tmp_path, memo, caplog):
    ds = _dataset(tmp_path)
    append_ops(ds.out_dir, "A01", [_cut(ds, ("001", "01h30m", 8))])
    with caplog.at_level("WARNING", logger="review"):
        tracks = _load(ds)
    assert correction_notes(tracks) == () and track_store.problems(tracks) == ()
    assert track_store.take_unreported(ds.out_dir, "A01") is None
    assert not _says(caplog, "A01_edits.json")


def test_a_broken_edits_file_is_reported_on_a_well_whose_fields_all_failed(tmp_path, memo):
    ds = _dataset(tmp_path, failed=("A01",))
    tt.edits_path(ds.out_dir / "tracks", "A01").write_text(json.dumps({"format_version": 2, "ops": []}))
    tracks = _load(ds)
    assert tracks.links.empty and tracks.ops == ()
    assert tracks.edit_report.problem == PROBLEM_NEWER and tracks.edit_report.applied == ()
    assert track_store.problems(tracks) == ("corrections",)
