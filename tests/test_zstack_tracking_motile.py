"""Row K9: the Motile Tracker round trip on a whole-volume run, through the app's own writer, reader and comparison.

Motile Tracker itself cannot run in this lane (it needs a GL display; row M7 measured it under ``xvfb`` with Motile
Tracker 5.0.1 and recorded that a ``(T, Z, Y, X)`` session returns the node ids unchanged). What a person's session
returns is therefore written here by hand, in the shape M7 measured: ``returned/labels.tif`` holds each cell's node id
(``timepoint index * node_id_base + nucleus_id``), a cut link is a missing parent, a deleted cell is a node missing from the
returned graph with its pixels left in the labels, and a painted cell is its node id on more voxels.

The fixture is K11's tracked volume: five timepoints, five stored planes whose acquisition indices are 2 to 6 (so a plane's
page is never its plane index), 2.0 µm between planes and 0.65 µm pixels. Cell 1 (nucleus 1) is a 5 x 5 x 3 box at
row 8, column 8 + 2 i that sinks one plane at timepoint index 4; cell 2 sits at row 24, column 12 on planes 1 to 3.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

tifffile = pytest.importorskip("tifffile")
# The round trip belongs to the tracking feature: without its package this whole file skips itself.
pytest.importorskip("review.features.tracking.roundtrip_compute", reason="the Tracking feature is not in this build")

from pipeline import track_tables as tt  # noqa: E402
from review.data import track_store  # noqa: E402
from review.domain import mask_edits as mask_domain  # noqa: E402
from review.features.tracking import bundle_compute as bc  # noqa: E402
from review.features.tracking import roundtrip_compute as rc  # noqa: E402
from tests.fixtures.tracked_dataset import SCHEMA, SEPARATOR, build_tracked_dataset  # noqa: E402

WELL, FOV = "A02", "001"
BASE = 1_000_000
SESSION = "0123456789abcdef0123456789abcdef"
#: The acquisition index of each stored plane: stack position ``p`` is acquisition plane ``PLANES[p]``.
PLANES = (2, 3, 4, 5, 6)


@pytest.fixture(autouse=True)
def _room_for_the_stacks(monkeypatch):
    from pipeline import tracking
    monkeypatch.setattr(tracking, "stack_limit_bytes", lambda: 64 * 2**30)      # not what this machine has left


@pytest.fixture
def sent(tmp_path):
    """The fixture's field ``001`` written as a bundle: ``(dataset, bundle folder)``."""
    track_store.clear_memo()
    ds = build_tracked_dataset(
        tmp_path / "ds", wells=(WELL,), copies={WELL: 1}, with_images=True, n_timepoints=5, depth=5, z_step_um=2.0,
        pixel_size_um=0.65, plane_indices=PLANES, gap_fov=None)
    tracks = track_store.load_well_tracks(ds.out_dir, WELL, schema=SCHEMA, sep=SEPARATOR)
    dest = tmp_path / "bundle"
    dest.mkdir()
    bc.write_bundle(
        dest, well=WELL, fov=FOV, in_zip=ds.in_dir / f"{WELL}.zip", out_zip=ds.out_dir / f"{WELL}_out.zip",
        record=json.loads(json.dumps(tracks.record)), cells=tracks.links,
        frame_checksums=tt.frame_checksums(ds.out_dir / f"{WELL}_out.zip", schema=SCHEMA, sep=SEPARATOR),
        session=SESSION, created_at="2026-12-20T00:00:00Z")
    yield ds, dest
    track_store.clear_memo()


def _sent(dest: Path):
    return tifffile.imread(dest / "labels.tif"), pd.read_csv(dest / "links.csv", dtype={"parent_node_id": "Int64"})


def _node_labels(labels: np.ndarray) -> np.ndarray:
    """The sent labels as Motile Tracker returns them: each cell's value is its node id."""
    offset = (np.arange(labels.shape[0], dtype=np.int32) * BASE)[:, None, None, None]
    return np.where(labels > 0, labels + offset, 0).astype(np.int32)


def _send_back(dest: Path, labels: np.ndarray, *, cut=(), gone=()) -> None:
    """Write ``returned/`` as a session that cut the links *cut* (child node ids) and deleted the nodes *gone* would."""
    _labels, links = _sent(dest)
    kept = links[~links["node_id"].isin(gone)]
    parents = kept["parent_node_id"].where(~kept["node_id"].isin(cut)).where(~kept["parent_node_id"].isin(gone))
    returned = dest / "returned"
    returned.mkdir()
    pd.DataFrame({"node_id": kept["node_id"], "t": kept["t"], "parent_node_id": parents}).to_csv(
        returned / "links.csv", index=False)
    tifffile.imwrite(returned / "labels.tif", labels.astype(np.int32), photometric="minisblack")
    (returned / "done.json").write_text(json.dumps({"format_version": 1, "session": SESSION}), encoding="utf-8")


def _offer(dest: Path, well=WELL) -> rc.Offer:
    return rc.load_and_compare(dest, None, well=well)


def _mask_ops(offer: rc.Offer, tokens) -> list[dict]:
    ids = iter(f"{i:032x}" for i in range(1, 99))
    ops = rc.to_ops(offer.comparison, offer.frames, batch="b" * 32, written_at="2026-12-20T00:00:00Z",
                    new_id=lambda: next(ids))
    return rc.split_ops(ops)[0]


def test_the_bundle_hands_motile_tracker_a_volume_in_the_acquisition_planes_it_was_cut_at(sent):
    _ds, dest = sent
    manifest = json.loads((dest / "bundle.json").read_text(encoding="utf-8"))
    assert manifest["plane_indices"] == list(PLANES) and manifest["scale"] == [1.0, 2.0, 0.65, 0.65]
    assert tifffile.imread(dest / "labels.tif").shape == (5, 5, 64, 64)


def test_an_unedited_volume_return_is_read_and_compared_as_nothing_changed(sent):
    """Rules out ``SENTENCE_WRONG_SIZE`` for every 4-D return (``_sent_shape`` said ``(T, Y, X)``), and a comparison that reads a
    plane shift as an edit."""
    ds, dest = sent
    labels, _links = _sent(dest)
    _send_back(dest, _node_labels(labels))
    back = bc.read_returned(dest)
    assert back is not None and back.labels.shape == (5, 5, 64, 64)
    offer = _offer(dest)
    assert offer.rejected == ""
    assert rc.summary(offer.comparison, WELL, FOV)[1] == f"{WELL} · field {FOV}: nothing was changed."
    assert rc.is_empty(offer.comparison)


def test_a_4d_return_of_another_shape_is_still_refused(sent):
    """Rules out accepting any 4-D return once ``_sent_shape`` knows the volume: a stack of five planes sent and four back."""
    _ds, dest = sent
    labels, _links = _sent(dest)
    _send_back(dest, _node_labels(labels)[:, :4])
    with pytest.raises(bc.ReturnRejected) as rejected:
        bc.read_returned(dest)
    assert str(rejected.value) == bc.SENTENCE_WRONG_SIZE


def test_a_cut_link_a_deleted_cell_and_a_cell_painted_into_a_new_plane_read_back_and_apply_exactly(sent):
    """The three edits M7 made in Motile Tracker: cut the link into cell 1 at index 1, delete cell 7 at index 4, and paint cell
    2 at index 1 onto the stack position 4 (acquisition plane 6), where it was not. The sentence is M7's; the paint reaches
    ``apply_mask_edits`` as one operation on plane 6 and the cell it gives is the returned cell, voxel for voxel.

    Rules out a paint written as one run-length encoding over the flattened stack (the shipped ``to_ops``: V5 refuses it), a
    paint addressed to the page position 4 (which plane 4 holds: wrong page, wrong voxels) and a paint of a whole stack."""
    ds, dest = sent
    labels, _links = _sent(dest)
    returned = _node_labels(labels)
    painted = np.zeros(returned.shape[1:], bool)
    painted[4, 22:27, 10:15] = True                     # 25 voxels of cell 2's 5 x 5 footprint, on a plane it was not on
    assert not (returned[1][painted] > 0).any()
    returned[1][painted] = BASE + 2
    _send_back(dest, returned, cut=[BASE + 1], gone=[4 * BASE + 7])
    offer = _offer(dest)
    assert rc.summary(offer.comparison, WELL, FOV)[1] == (
        f"{WELL} · field {FOV}: 1 link removed, 1 cell deleted. Masks: 1 cell redrawn.")
    ops = _mask_ops(offer, ds.timepoints)
    token = ds.timepoints[1]
    assert [(op["op"], op["label"], op["plane_index"]) for op in ops] == [("paint", 2, 6)]
    assert ops[0]["timepoint"] == token and ops[0]["rle"] == mask_domain.encode_rle(painted[4])
    result, report = mask_domain.apply_mask_edits(labels[1], ops, offer.frames[token], plane_indices=PLANES)
    assert report.applied == (ops[0]["id"],) and report.not_applicable == () and report.stale == ()
    expected = labels[1].copy()
    expected[painted] = 2
    assert np.array_equal(result, expected)
    assert np.array_equal(result == 2, returned[1] == BASE + 2)


def test_a_cell_that_moves_in_z_between_timepoints_is_not_an_edit_and_moving_it_back_is(sent):
    """Cell 1 is on stack positions 0 to 2 until index 3 and on 1 to 3 at index 4. Returned as sent, nothing differs
    (above). The person then draws it back onto positions 0 to 2 at index 4: a paint of position 0 (acquisition plane 2) and
    a delete of position 3 (plane 5) of the cell, in that order so the cell never splits, and applying them gives the
    returned stack. Rules out dropping the planes the cell left, and writing the delete before the paint."""
    ds, dest = sent
    labels, _links = _sent(dest)
    assert labels[3, :, 8, 14].tolist() == [1, 1, 1, 0, 0] and labels[4, :, 8, 16].tolist() == [0, 1, 1, 1, 0]
    returned = _node_labels(labels)
    moved = returned[4] == 4 * BASE + 1
    returned[4][moved] = 0
    returned[4][:3][np.roll(moved, -1, axis=0)[:3]] = 4 * BASE + 1      # the same footprint, one plane up
    _send_back(dest, returned)
    offer = _offer(dest)
    assert rc.summary(offer.comparison, WELL, FOV)[1] == f"{WELL} · field {FOV}: Masks: 1 cell redrawn."
    ops = _mask_ops(offer, ds.timepoints)
    assert [(op["op"], op["label"], op["plane_index"]) for op in ops] == [("paint", 1, 2), ("delete", 1, 5)]
    token = ds.timepoints[4]
    result, report = mask_domain.apply_mask_edits(labels[4], ops, offer.frames[token], plane_indices=PLANES)
    assert report.not_applicable == () and len(report.applied) == 2
    moved_to = returned[4] == 4 * BASE + 1
    assert np.array_equal(result == 1, moved_to)
    others = (labels[4] != 1) & ~moved_to
    assert np.array_equal(result[others], labels[4][others])           # no other cell's voxel was touched


def test_a_2d_return_is_compared_as_before():
    """The per-plane split is for a volume: a 2-D frame's repaint is one paint with no ``plane_index``."""
    sent_frame = np.zeros((1, 6, 6), np.int32)
    sent_frame[0, 1:4, 1:4] = 5
    returned = np.zeros((1, 6, 6), np.int32)
    returned[0, 1:4, 1:3] = 5
    links = pd.DataFrame({"node_id": [5], "t": [0], "y": 1.0, "x": 1.0, "nucleus_id": [5],
                          "parent_node_id": pd.array([None], dtype="Int64")})
    back = pd.DataFrame({"node_id": pd.array([5], dtype="Int64"), "t": pd.array([0], dtype="Int64"),
                         "parent_node_id": pd.array([None], dtype="Int64")})
    c = rc.compare(links, back, sent_frame, returned, well=WELL, fov=FOV, timepoints=["T1"], node_id_base=BASE)
    (paint,) = rc.to_ops(c, {}, batch="b" * 32, written_at="w", new_id=lambda: "i" * 32)
    assert paint["op"] == "paint" and "plane_index" not in paint
    assert paint["rle"] == mask_domain.encode_rle(returned[0] == 5)


def _volume_ops(sent):
    """The mask operations of the cell-moved-in-Z return (a paint on plane 2 and a delete of plane 5 of one cell), and the
    paint a new cell would be (two planes)."""
    ds, dest = sent
    labels, _links = _sent(dest)
    returned = _node_labels(labels)
    returned[2][:2, 40:45, 40:45] = 2 * BASE + 77                      # a new cell, two planes deep
    moved = returned[4] == 4 * BASE + 1
    returned[4][moved] = 0
    returned[4][:3][np.roll(moved, -1, axis=0)[:3]] = 4 * BASE + 1
    _send_back(dest, returned)
    offer = _offer(dest)
    return offer, _mask_ops(offer, ds.timepoints)


def test_a_volume_cell_drawn_on_several_planes_is_one_cell_in_the_applied_sentence(sent):
    """Rules out counting operations as cells: the sentence said `3 cells redrawn, 2 erased` for one cell moved up a plane and one
    cell added on two, because a plane's paint is an operation and a plane's delete reads as an erased cell."""
    from review.features.tracking._return_controller import ReturnOffer

    offer, ops = _volume_ops(sent)
    assert len(ops) == 4          # paint 2 planes of the new cell, paint plane 2 and delete plane 5 of the moved one
    assert ReturnOffer._applied_words(offer.comparison, ops) == "1 cell redrawn, 1 added"
    assert ReturnOffer._whole_cells(ops, ops) == 2
    assert ReturnOffer._whole_cells(ops, ops[:3]) == 1                 # the moved cell's delete was not saved: it was not whole
    assert ReturnOffer._whole_cells(ops, []) == 0
