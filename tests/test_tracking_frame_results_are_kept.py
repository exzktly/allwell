"""Row F7: a save does not decode and re-apply every edited label frame of the well.

``track_store``'s memo is keyed on the corrections files' content, so it rebuilds after every save, and the rebuild used to
read each label frame any mask operation addresses and apply its operations again, on the window's thread. Measured on 48
edited 1024 x 1024 frames of about 400 cells each, that was 12.3 to 12.8 s, of which 11.9 s was one full-image comparison
per label in ``apply_mask_edits``' reshaped-cell report (quadratic in the labels) and the rest decoding. Two changes: the
report is one pass, and what applying a frame's operations produced is kept, keyed on everything it depends on.

Every expectation names the wrong implementation it excludes (CLAUDE.md §7.8).
"""

from __future__ import annotations

import numpy as np
import pytest

pytest.importorskip("tifffile")

from pipeline import track_tables as tt  # noqa: E402
from review.data import effective_mask, track_store  # noqa: E402
from review.domain.mask_edits import apply_mask_edits  # noqa: E402
from review.persistence import mask_edits as mask_file  # noqa: E402
from tests.fixtures.tracked_dataset import SCHEMA, SEPARATOR, build_tracked_dataset, timepoint_token  # noqa: E402

WELL = "A01"
FOVS = ("001", "002")


# -- the report: one pass, the same answer ------------------------------------------------------------------------


def _square(image: np.ndarray, label: int, top: int, left: int, size: int = 5) -> None:
    image[top:top + size, left:left + size] = label


def _oracle_reshaped(original: np.ndarray, edited: np.ndarray) -> frozenset[int]:
    """The definition, one full-image comparison per kept label: a kept label whose pixel set differs."""
    kept = (set(np.unique(original).tolist()) & set(np.unique(edited).tolist())) - {0}
    return frozenset(v for v in kept if not np.array_equal(original == v, edited == v))


@pytest.mark.parametrize("dtype", [np.uint8, np.uint16, np.int32])
def test_the_reshaped_cells_are_the_ones_whose_pixels_changed_whatever_the_dtype(dtype):
    """A cell is reshaped when an operation took pixels from it or gave it pixels, not when it merely survives. An
    implementation listing every surviving label (or only the labels an operation names) fails: label 3 is never named
    and loses pixels to the redraw; label 4 is never named and is untouched."""
    image = np.zeros((64, 64), dtype)
    _square(image, 1, 2, 2)
    _square(image, 2, 20, 20)
    _square(image, 3, 20, 26)
    _square(image, 4, 40, 40)
    _square(image, 5, 50, 5)
    ops = [
        {"op": "redraw", "label": 2, "polygon": [[20, 20], [28, 20], [28, 25], [20, 25]],
         "fov": "001", "timepoint": "t", "frames": {"t": "x"}, "id": "a"},      # takes columns 26-27 of cell 3, not all of it
        {"op": "delete", "label": 5, "fov": "001", "timepoint": "t", "frames": {"t": "x"}, "id": "b"},
        {"op": "add", "label": 9, "polygon": [[10, 30], [14, 30], [14, 34], [10, 34]],
         "fov": "001", "timepoint": "t", "frames": {"t": "x"}, "id": "c"},
    ]
    edited, report = apply_mask_edits(image, ops, "x")
    assert sorted(report.applied) == ["a", "b", "c"]
    assert report.reshaped == _oracle_reshaped(image, edited)
    assert report.reshaped == frozenset({2, 3}), "2 redrawn, 3 lost its pixels to it; 1 and 4 untouched; 5 removed, 9 created"
    assert report.removed == frozenset({5}) and report.created == frozenset({9})


def test_a_merge_reshapes_the_cell_it_merges_into_and_removes_the_others():
    image = np.zeros((32, 32), np.uint16)
    _square(image, 1, 2, 2)
    _square(image, 2, 10, 10)
    _square(image, 3, 20, 20)
    ops = [{"op": "merge", "labels": [1, 2], "into": 1, "fov": "001", "timepoint": "t", "frames": {"t": "x"}, "id": "m"}]
    edited, report = apply_mask_edits(image, ops, "x")
    assert report.reshaped == _oracle_reshaped(image, edited) == frozenset({1})
    assert report.removed == frozenset({2})


# -- the store: a frame whose operations did not change is not decoded again --------------------------------------


@pytest.fixture
def dataset(tmp_path):
    track_store.clear_memo()
    ds = build_tracked_dataset(tmp_path / "ds", wells=(WELL,), fovs=FOVS, n_timepoints=4, gap_fov=None)
    yield ds
    track_store.clear_memo()


def _ops(ds, frames: list[tuple[str, int]], label: int = 1) -> list[dict]:
    sums = tt.frame_checksums(ds.out_dir / f"{WELL}_out.zip", schema=SCHEMA, sep=SEPARATOR)
    out = []
    for fov, i in frames:
        tp = timepoint_token(i)
        out.append({"op": "delete", "fov": fov, "timepoint": tp, "frames": {tp: sums[(fov, tp)]}, "label": label,
                    "source": "all-well", "batch": "b"})
    return out


class Decodes:
    """The real ``read_label_stack`` (the reader the track store decodes a frame with) counting which members it is asked for."""

    def __init__(self, monkeypatch):
        self.members: list[str] = []
        real = effective_mask.read_label_stack

        def counting(archive, member):
            self.members.append(member)
            return real(archive, member)

        monkeypatch.setattr(effective_mask, "read_label_stack", counting)

    def take(self) -> list[str]:
        taken, self.members = self.members, []
        return taken


def _load(ds):
    track_store.invalidate(ds.out_dir, WELL)           # what every save does: the well is rebuilt
    return track_store.load_well_tracks(ds.out_dir, WELL, schema=SCHEMA, sep=SEPARATOR)


def test_a_rebuild_decodes_only_the_frames_whose_operations_changed(dataset, monkeypatch):
    """The row's evidence. Rebuilding after a save that touched one frame must decode that frame alone: without the kept
    results every rebuild decodes all four, which is the cost this row measured."""
    decodes = Decodes(monkeypatch)
    frames = [("001", 0), ("001", 1), ("002", 0), ("002", 1)]
    mask_file.append_ops(dataset.out_dir, WELL, _ops(dataset, frames))

    first = _load(dataset)
    assert len(decodes.take()) == 4 and len(first.mask_report.applied) == 4

    again = _load(dataset)                                                  # a save that changed no frame's operations
    assert decodes.take() == [], "every frame's result was kept"
    assert again.mask_report.applied == first.mask_report.applied

    mask_file.append_ops(dataset.out_dir, WELL, _ops(dataset, [("002", 1)], label=2))   # one frame gains an operation
    after = _load(dataset)
    assert len(decodes.take()) == 1, "only the frame whose operations changed is decoded"
    assert len(after.mask_report.applied) == 5


def test_the_kept_result_gives_the_same_tracks_as_a_fresh_one(dataset, monkeypatch):
    """A kept result that dropped something the rebuild needs (the removed cells, the created cells' positions) would
    differ from the first build; compare the whole link table."""
    mask_file.append_ops(dataset.out_dir, WELL, _ops(dataset, [("001", 0), ("001", 1)]))
    first = _load(dataset)
    decodes = Decodes(monkeypatch)
    second = _load(dataset)
    assert decodes.take() == []
    assert second.links.equals(first.links) and second.table.equals(first.table)
    assert second.mask_report == first.mask_report and len(first.mask_report.removed) == 2


def test_a_rewritten_archive_is_decoded_again(dataset, monkeypatch):
    """The key holds the archive's size and modification time: the same frame in a replaced archive is not the same
    frame. A key of the member name and operations alone would keep serving the old result."""
    import os

    mask_file.append_ops(dataset.out_dir, WELL, _ops(dataset, [("001", 0)]))
    _load(dataset)
    archive = dataset.out_dir / f"{WELL}_out.zip"
    info = archive.stat()
    os.utime(archive, ns=(info.st_atime_ns, info.st_mtime_ns + 5_000_000_000))
    decodes = Decodes(monkeypatch)
    _load(dataset)
    assert len(decodes.take()) == 1


def test_a_failed_read_is_not_kept(dataset, monkeypatch):
    """A frame that could not be read says why now and is read again next time; a kept failure would hide a repaired
    archive."""
    mask_file.append_ops(dataset.out_dir, WELL, _ops(dataset, [("001", 0)]))
    real = effective_mask.read_label_stack
    monkeypatch.setattr(effective_mask, "read_label_stack", lambda *a: (_ for _ in ()).throw(OSError("gone")))
    broken = _load(dataset)
    assert broken.mask_report.applied == () and "gone" in broken.mask_report.not_applicable[0][1]
    monkeypatch.setattr(effective_mask, "read_label_stack", real)
    assert len(_load(dataset).mask_report.applied) == 1
