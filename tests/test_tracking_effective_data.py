"""Rows E1, E2 and E3: the effective data of a well whose masks were edited, through the sequence the app runs.

``load_well_tracks`` applies the well's mask corrections to the archive's label images first, takes the cells they
removed out of the link table (a track ``delete``'s way: daughters become roots), gives the cells they created a row
with no parent, and only then applies the track corrections, so a track ``link`` may name a cell that exists only
because of a mask edit. The tests write operations through the persistence modules (what the controller's writers do),
read the store as a page does, and assert exact values.

The dataset is ``tests/fixtures/tracked_dataset.py``'s: ``A01`` field ``001`` has nucleus 2 for four timepoints
(``00h00m`` to ``01h30m``, a 5 x 5 square centred at ``(24, 12)``), dividing at ``02h00m`` into nuclei 3 and 4; nucleus 9
sits at ``(44, 44)``; the frame is 64 x 64 and the field's drift is zero. Labels in a frame go to 9, so the next label
is 10, and the rows from ``(48, 48)`` down and right are empty.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from pipeline import track_tables as tt
from review.data import effective_mask, track_store
from review.persistence import mask_edits as mask_file
from review.persistence.track_edits import append_ops as append_track_ops
from tests.fixtures.tracked_dataset import SCHEMA, SEPARATOR, build_tracked_dataset

pytest.importorskip("tifffile")

LAST = "01h30m"       # the last frame of nucleus 2
DIVIDES = "02h00m"    # the frame its two daughters, 3 and 4, appear in
SQUARE = [[50, 50], [56, 50], [56, 56], [50, 56]]   # x, y: rows 50..55 and columns 50..55 of the frame


@pytest.fixture
def memo():
    track_store.clear_memo()
    yield
    track_store.clear_memo()


@pytest.fixture
def ds(tmp_path):
    return build_tracked_dataset(tmp_path / "ds", wells=("A01",), gap_fov=None)


def _sums(ds):
    return tt.frame_checksums(ds.out_dir / "A01_out.zip", schema=SCHEMA, sep=SEPARATOR)


def _frames(ds, *timepoints):
    sums = _sums(ds)
    return {tp: sums[("001", tp)] for tp in timepoints}


def _mask_op(ds, kind, timepoint, **keys):
    return {"op": kind, "fov": "001", "timepoint": timepoint, "frames": _frames(ds, timepoint),
            "source": "all-well", "batch": "b1", **keys}


def _load(ds):
    """What the app does after a write: the store forgets the well, then it is read again."""
    track_store.invalidate(ds.out_dir, "A01")
    return track_store.load_well_tracks(ds.out_dir, "A01", schema=SCHEMA, sep=SEPARATOR)


def _original(ds, timepoint, fov="001"):
    archive = ds.out_dir / "A01_out.zip"
    member = effective_mask.frame_index(archive, schema=SCHEMA, sep=SEPARATOR)[(fov.lstrip("0") or "1", timepoint)].member
    return effective_mask.read_label_frame(archive, member)


def _row(links, fov, timepoint, nucleus):
    hit = links[(links["fov"].astype(str) == fov) & (links["timepoint"].astype(str) == timepoint)
                & (links["nucleus_id"] == nucleus)]
    assert len(hit) == 1, f"{len(hit)} rows for {(fov, timepoint, nucleus)}"
    return hit.iloc[0]


def _parent(links, fov, timepoint, nucleus):
    row = _row(links, fov, timepoint, nucleus)
    if pd.isna(row["prev_timepoint"]):
        return None
    return (str(row["prev_timepoint"]), int(row["prev_nucleus_id"]))


# ── E1: the sequence ────────────────────────────────────────────────────────────────────────────────────────


def test_a_well_without_a_mask_file_has_an_empty_mask_report_and_the_same_links(ds, memo):
    tracks = _load(ds)
    report = tracks.mask_report
    assert tracks.mask_ops == () and report == track_store.MaskReport()
    assert _parent(tracks.links, "001", DIVIDES, 3) == (LAST, 2)
    assert track_store.removal_notes(tracks, tracks) == ()


def test_a_created_cell_is_unlinked_and_a_track_link_to_it_applies_in_the_order_the_app_runs(ds, memo):
    original = _original(ds, LAST)
    label = mask_file.mint_label(ds.out_dir, "A01", "001", LAST, original)
    assert label == 10
    (mask_id,) = mask_file.append_ops(
        ds.out_dir, "A01", [_mask_op(ds, "add", LAST, label=label, polygon=SQUARE)])
    tracks = _load(ds)

    created = ("001", LAST, 10)
    report = tracks.mask_report
    assert report.applied == (mask_id,) and report.created == {created} and report.added == {created}
    assert report.removed == frozenset() and report.not_applicable == () and report.problem is None
    row = _row(tracks.links, "001", LAST, 10)
    # no parent (D3); the position is the mean pixel index of rows 50..55 and columns 50..55, plus a drift of zero
    assert _parent(tracks.links, "001", LAST, 10) is None
    assert (row["corrected_row_px"], row["corrected_col_px"]) == (52.5, 52.5)
    assert row["track_edited"] and row["generation"] == 0
    # nothing else changed: the divisions are as the tracker linked them
    assert _parent(tracks.links, "001", DIVIDES, 3) == (LAST, 2)

    # a track operation names the created cell: nucleus 2 at 01h00m is made its parent
    frames = _frames(ds, "01h00m", LAST)
    (link_id,) = append_track_ops(ds.out_dir, "A01", [
        {"op": "link", "parent": ["001", "01h00m", 2], "child": ["001", LAST, 10], "frames": frames}])
    linked = _load(ds)
    assert linked.edit_report.applied == (link_id,) and linked.edit_report.not_applicable == ()
    assert _parent(linked.links, "001", LAST, 10) == ("01h00m", 2)
    # nucleus 2 at 01h00m now has two daughters, so the lineage knows the created cell
    assert int(_row(linked.links, "001", LAST, 10)["root_track_id"]) == int(_row(linked.links, "001", "00h00m", 2)["root_track_id"])


def test_a_deleted_cell_leaves_the_tracks_and_its_daughters_become_roots(ds, memo):
    before = _load(ds)
    assert _parent(before.links, "001", DIVIDES, 3) == (LAST, 2) and _parent(before.links, "001", DIVIDES, 4) == (LAST, 2)
    parent_track = int(_row(before.links, "001", LAST, 2)["track_id"])

    (mask_id,) = mask_file.append_ops(ds.out_dir, "A01", [_mask_op(ds, "delete", LAST, label=2)])
    after = _load(ds)

    gone = ("001", LAST, 2)
    report = after.mask_report
    assert report.applied == (mask_id,)
    assert report.removed == {gone} and report.unlinked == {gone}
    assert report.orphaned == {("001", DIVIDES, 3), ("001", DIVIDES, 4)}
    assert (after.links[(after.links["fov"] == "001") & (after.links["timepoint"] == LAST)
                        & (after.links["nucleus_id"] == 2)].empty)
    assert _parent(after.links, "001", DIVIDES, 3) is None and _parent(after.links, "001", DIVIDES, 4) is None
    # the daughters start tracks of their own, with no parent track, and the cell before the removed one is edited
    for daughter in (3, 4):
        row = _row(after.links, "001", DIVIDES, daughter)
        assert pd.isna(row["parent_track_id"]) and row["generation"] == 0 and row["track_edited"]
    assert len(after.links) == len(before.links) - 1
    kept = after.table.set_index("track_id").loc[parent_track]
    assert (kept["first_timepoint"], kept["last_timepoint"], kept["n_cells"]) == ("00h00m", "01h00m", 3)
    assert track_store.removal_notes(after, before) == (
        f"Cell 3 at {DIVIDES} and cell 4 at {DIVIDES} now have no parent and start tracks of their own.",)
    assert track_store.problems(after) == ()


def _merge_op(ds, timepoint, labels, into):
    return {"op": "merge", "fov": "001", "timepoint": timepoint, "labels": list(labels), "into": into,
            "frames": _frames(ds, timepoint)}


@pytest.mark.parametrize("link, named", [
    (None, "Cell 3 at {d} and cell 4 at {d} now have no parent and start tracks of their own."),
    ("cut", "Cell 4 at {d} now has no parent and starts a track of its own."),
    ("relink", "Cell 4 at {d} now has no parent and starts a track of its own."),
    ("adopt", "Cell 1 at {d} and cell 4 at {d} now have no parent and start tracks of their own."),
], ids=["as-tracked", "a-daughter-cut", "a-daughter-linked-elsewhere", "a-cell-linked-to-it"])
def test_the_cells_named_after_a_removal_are_the_ones_the_persons_links_left(ds, memo, link, named):
    def track_op(kind, **cells):
        append_track_ops(ds.out_dir, "A01", [{"op": kind, "frames": _frames(ds, LAST, DIVIDES), **cells}])

    if link == "cut":
        track_op("cut", cell=["001", DIVIDES, 3])
    elif link == "relink":
        track_op("link", parent=["001", LAST, 1], child=["001", DIVIDES, 3])
    elif link == "adopt":
        track_op("cut", cell=["001", DIVIDES, 3])
        track_op("cut", cell=["001", DIVIDES, 1])
        track_op("link", parent=["001", LAST, 2], child=["001", DIVIDES, 1])
    before = _load(ds)
    mask_file.append_ops(ds.out_dir, "A01", [_mask_op(ds, "delete", LAST, label=2)])

    assert track_store.removal_notes(_load(ds), before) == (named.format(d=DIVIDES),)


@pytest.mark.parametrize("cut_away", [False, True], ids=["both-tracked", "merged-away-cell-was-never-linked"])
def test_a_merge_names_the_kept_cell_and_every_daughter_left_without_a_parent(ds, memo, cut_away):
    if cut_away:                                        # cell 2 taken out of the tracks before the merge
        append_track_ops(ds.out_dir, "A01", [{"op": "delete", "cell": ["001", LAST, 2], "frames": _frames(ds, LAST)}])
    before = _load(ds)
    mask_file.append_ops(ds.out_dir, "A01", [_merge_op(ds, LAST, [1, 2], 1)])

    lost = f"cell 1 at {DIVIDES}" if cut_away else f"cell 1 at {DIVIDES}, cell 3 at {DIVIDES}"
    lost = f"Cell 1 at {LAST} and {lost}" if cut_away else f"Cell 1 at {LAST}, {lost} and cell 4 at {DIVIDES}"
    assert track_store.removal_notes(_load(ds), before) == (f"{lost} now have no parent and start tracks of their own.",)


def test_reshaped_cells_keep_their_links_and_a_removed_cell_the_tracker_never_linked_is_only_reported(ds, memo):
    ops = [
        _mask_op(ds, "redraw", LAST, label=2, polygon=[[10, 22], [14, 22], [14, 26], [10, 26]]),
        _mask_op(ds, "delete", "00h00m", label=2),
    ]
    (redraw_id, delete_id) = mask_file.append_ops(ds.out_dir, "A01", ops)
    tracks = _load(ds)
    report = tracks.mask_report
    assert report.applied == (redraw_id, delete_id)
    assert report.reshaped == {("001", LAST, 2)} and report.removed == {("001", "00h00m", 2)}
    assert _parent(tracks.links, "001", LAST, 2) == ("01h00m", 2) and _parent(tracks.links, "001", DIVIDES, 3) == (LAST, 2)
    # the first frame's cell 2 was linked (it has a daughter in the next frame), and is gone from the tracks
    assert report.unlinked == {("001", "00h00m", 2)}
    assert _parent(tracks.links, "001", "00h30m", 2) is None


# ── E1: refusals and the memo ───────────────────────────────────────────────────────────────────────────────


def test_a_stale_operation_and_a_missing_cell_are_reported_and_change_nothing(ds, memo):
    stale = _mask_op(ds, "delete", LAST, label=2)
    stale["frames"] = {LAST: "01h30m:deadbeef:1"}
    missing = _mask_op(ds, "delete", LAST, label=77)
    other_field = dict(_mask_op(ds, "delete", LAST, label=2), fov="009")
    ids = mask_file.append_ops(ds.out_dir, "A01", [stale, missing, other_field])
    tracks = _load(ds)
    report = tracks.mask_report
    assert report.applied == () and report.stale == (ids[0],)
    assert report.not_applicable == (
        (ids[1], "the cell is not in this frame"),
        (ids[2], track_store.REASON_MASK_FIELD),
    )
    assert report.removed == frozenset() and _parent(tracks.links, "001", DIVIDES, 3) == (LAST, 2)
    assert track_store.correction_notes(tracks) == (
        "1 mask correction(s) for A01 were made on images that have since changed and are not applied.",
        "2 mask correction(s) for A01 no longer fit its cells and are not applied.",
    )
    assert "corrections" in track_store.problems(tracks)


def test_the_memo_is_keyed_on_the_mask_file_and_invalidate_covers_it(ds, memo):
    first = track_store.load_well_tracks(ds.out_dir, "A01", schema=SCHEMA, sep=SEPARATOR)
    assert track_store.load_well_tracks(ds.out_dir, "A01", schema=SCHEMA, sep=SEPARATOR) is first
    (op_id,) = mask_file.append_ops(ds.out_dir, "A01", [_mask_op(ds, "delete", LAST, label=2)])
    # no invalidate: the signature alone sees the new file
    second = track_store.load_well_tracks(ds.out_dir, "A01", schema=SCHEMA, sep=SEPARATOR)
    assert second is not first and second.mask_report.applied == (op_id,)
    # withdrawing it, and the store told so, gives the unedited well back
    mask_file.remove_ops(ds.out_dir, "A01", [op_id])
    track_store.invalidate(ds.out_dir, "A01")
    third = track_store.load_well_tracks(ds.out_dir, "A01", schema=SCHEMA, sep=SEPARATOR)
    assert third.mask_report == track_store.MaskReport() and len(third.links) == len(first.links)


def test_a_mask_file_from_a_newer_all_well_is_said_and_not_applied(ds, memo):
    path = mask_file.mask_edits_path(ds.out_dir, "A01")
    path.write_text('{"format_version": 99, "ops": []}', encoding="utf-8")
    tracks = _load(ds)
    assert tracks.mask_report.problem == "The mask corrections file for A01 was written by a newer All-Well and is not applied."
    assert track_store.correction_notes(tracks)[0] == tracks.mask_report.problem
    assert len(tracks.links) == len(_load_without(ds, path).links)


def _load_without(ds, path: Path):
    path.unlink()
    return _load(ds)


def test_without_the_archive_the_cell_masks_cannot_be_read_and_the_operation_says_so(ds, memo):
    (op_id,) = mask_file.append_ops(ds.out_dir, "A01", [_mask_op(ds, "delete", LAST, label=2)])
    (ds.out_dir / "A01_out.zip").unlink()
    tracks = _load(ds)
    assert tracks.mask_report.not_applicable == ((op_id, track_store.REASON_MASK_NO_ARCHIVE),)
    assert _parent(tracks.links, "001", DIVIDES, 3) == (LAST, 2)


# ── E3: the effective mask every reader calls ───────────────────────────────────────────────────────────────


def test_effective_mask_is_the_edited_image_and_leaves_an_unaddressed_frame_alone(ds):
    original = _original(ds, LAST)
    assert (original == 2).sum() == 25
    mask_file.append_ops(ds.out_dir, "A01", [_mask_op(ds, "delete", LAST, label=2)])

    edited = effective_mask.effective_mask(ds.out_dir, "A01", "001", LAST, original, schema=SCHEMA, sep=SEPARATOR)
    expected = original.copy()
    expected[expected == 2] = 0
    assert np.array_equal(edited, expected) and (original == 2).sum() == 25
    # the field's normalised token (the per-cell frame's) reaches the same operations
    again = effective_mask.effective_mask(ds.out_dir, "A01", "1", LAST, original, schema=SCHEMA, sep=SEPARATOR)
    assert np.array_equal(again, expected)
    # another frame and another field are not addressed: the very same array comes back
    other = _original(ds, "01h00m")
    assert effective_mask.effective_mask(ds.out_dir, "A01", "001", "01h00m", other, schema=SCHEMA, sep=SEPARATOR) is other


def test_an_operation_made_on_a_changed_frame_is_stale_and_the_image_is_the_original(ds):
    original = _original(ds, LAST)
    stale = _mask_op(ds, "delete", LAST, label=2)
    stale["frames"] = {LAST: "01h30m:deadbeef:1"}
    mask_file.append_ops(ds.out_dir, "A01", [stale])
    result = effective_mask.effective_frame(ds.out_dir, "A01", "001", LAST, original, schema=SCHEMA, sep=SEPARATOR)
    assert np.array_equal(result.mask, original) and result.report.stale and not result.report.applied


def test_the_track_viewer_loads_the_edited_outline(ds, monkeypatch):
    """What the viewer draws: ``_film_load.load_frames`` cuts its mask from the effective image, not the archive's."""
    from review.data import frame_load
    from review.features.tracking import _film_load
    from review.features.tracking.film_compute import Frame

    original = _original(ds, LAST).astype(np.int32)
    image = np.full(original.shape, 500, dtype=np.uint16)
    monkeypatch.setattr(frame_load, "load_frame_array", lambda *a, **k: image)
    monkeypatch.setattr(frame_load, "load_mask_array", lambda *a, **k: original.copy())
    ctx = SimpleNamespace(state=SimpleNamespace(dataset=SimpleNamespace(
        data_dir=str(ds.out_dir), pipeline_info={"schema": SCHEMA, "separator": SEPARATOR})))
    frame = Frame(fov="1", timepoint=LAST, index=3, nucleus_id=2, centre_rc=(24.0, 12.0), area_px=25.0)

    def outline():
        (loaded,) = _film_load.load_frames(ctx, {}, "A01", [frame], "DAPI", "Raw", 11)
        return loaded.mask_crop

    assert (outline() == 2).sum() == 25
    mask_file.append_ops(ds.out_dir, "A01", [_mask_op(ds, "delete", LAST, label=2)])
    assert (outline() == 2).sum() == 0 and not outline().any()


def test_a_created_cell_of_a_drifting_field_is_placed_with_the_field_s_drift(ds, memo):
    """Field ``002`` has the cumulative drift ``[0, -3]`` at ``01h30m``: the corrected column is the pixels' mean
    column (52.5) minus three, the row is untouched, never the raw centroid and never zero."""
    sums = _sums(ds)
    op = {"op": "add", "fov": "002", "timepoint": LAST, "frames": {LAST: sums[("002", LAST)]}, "label": 10,
          "polygon": SQUARE, "source": "all-well", "batch": "b1"}
    mask_file.append_ops(ds.out_dir, "A01", [op])
    tracks = _load(ds)
    assert tracks.mask_report.added == {("002", LAST, 10)}
    row = _row(tracks.links, "002", LAST, 10)
    assert (row["corrected_row_px"], row["corrected_col_px"]) == (52.5, 49.5)


# ── D3: a merged cell starts unlinked ───────────────────────────────────────────────────────────────────────


def test_a_merged_cell_keeps_its_row_with_no_parent_and_its_partners_lose_their_links(ds, memo):
    before = _load(ds)
    assert _parent(before.links, "001", DIVIDES, 3) == (LAST, 2) and _parent(before.links, "001", DIVIDES, 4) == (LAST, 2)
    # cell 3 has a later frame, whose row points at (DIVIDES, 3)
    followers = {(str(r.fov), str(r.timepoint), int(r.nucleus_id)) for r in before.links.itertuples()
                 if str(r.fov) == "001" and str(r.prev_timepoint) == DIVIDES and r.prev_nucleus_id == 3}
    assert followers, "the fixture's cell 3 must have a later frame, or this test would measure nothing"

    (mask_id,) = mask_file.append_ops(ds.out_dir, "A01", [_mask_op(ds, "merge", DIVIDES, labels=[3, 4], into=3)])
    after = _load(ds)
    report = after.mask_report

    assert report.applied == (mask_id,)
    assert report.removed == {("001", DIVIDES, 4)} and report.detached == {("001", DIVIDES, 3)}
    assert report.reshaped == {("001", DIVIDES, 3)}                 # still re-measured (M1/M2)
    # the merged cell keeps its row (so the user can link it) but has no parent; the merged-away cell has no row
    assert _parent(after.links, "001", DIVIDES, 3) is None
    assert after.links[(after.links["fov"] == "001") & (after.links["timepoint"] == DIVIDES) & (after.links["nucleus_id"] == 4)].empty
    # the cell it was a daughter of has no daughter now, and the cells that followed it have no parent
    assert not (after.links["fov"].eq("001") & after.links["prev_nucleus_id"].eq(2) & after.links["prev_timepoint"].eq(LAST)).any()
    for cell in followers:
        assert _parent(after.links, *cell) is None
    assert followers <= report.orphaned
    # a saved track link to the merged cell applies on top, because the cell is in the table
    append_track_ops(ds.out_dir, "A01", [{
        "op": "link", "parent": ["001", LAST, 2], "child": ["001", DIVIDES, 3],
        "frames": _frames(ds, LAST, DIVIDES), "source": "all-well", "batch": "b2"}])
    linked = _load(ds)
    assert _parent(linked.links, "001", DIVIDES, 3) == (LAST, 2)
