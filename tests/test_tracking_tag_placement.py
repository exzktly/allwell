"""Rows U73 and U75: where a cell's number tag goes.

On six real HeLa frames (52 nuclei in a 520 x 400 field) the tags, hung inside each cell's top-right corner, overlapped each
other ("32 33", "9 21 20") and covered much of the picture, and a cell on the frame's edge had its tag drawn off the picture.
:func:`overlay_compute.place_tags` puts each tag beside its cell, inside the frame, over no other tag and over no other cell,
and lets a tag give way when it has no such spot; the picked and hovered cells keep theirs.

The fixture is shaped like that field rather than like the 64 x 64 test movie, where five cells never crowd: fifty nuclei of
10 to 20 by 9 to 16 pixels a pixel apart at the least, seeded, two of them touching (the dividing pair), two smaller than a tag
side by side, some on the frame's edges, and tags of the size an id
pill has on screen at the fit (about 20 x 16 screen pixels at 1.18 screen pixels to an image pixel).
"""

from __future__ import annotations

import numpy as np
import pytest

from review.features.tracking import overlay_compute as oc

FRAME = (520.0, 400.0)
TAG = (17.0, 13.5)


def _dense() -> dict[int, oc.Box]:
    """Fifty cell boxes, none overlapping another, in a 520 x 400 frame, as the HeLa frame at 02h00m holds them."""
    rng = np.random.default_rng(7)
    boxes: dict[int, oc.Box] = {
        1: (0.0, 300.0, 14.0, 318.0),                 # on the top edge
        2: (380.0, 100.0, 400.0, 122.0),              # on the bottom edge
        3: (200.0, 500.0, 216.0, 520.0),              # on the right edge
        4: (150.0, 0.0, 166.0, 18.0),                 # on the left edge
        5: (190.0, 200.0, 212.0, 224.0),              # the dividing pair, touching
        6: (190.0, 224.0, 212.0, 248.0),
        7: (60.0, 60.0, 72.0, 72.0),                  # two small nuclei a pixel apart, narrower than a tag
        8: (60.0, 73.0, 72.0, 85.0),
    }
    label = 9
    while label <= 50:
        h, w = float(rng.integers(9, 17)), float(rng.integers(10, 21))
        top, left = float(rng.integers(0, int(FRAME[1] - h))), float(rng.integers(0, int(FRAME[0] - w)))
        box = (top, left, top + h, left + w)
        if all(oc._overlap((box[0] - 1, box[1] - 1, box[2] + 1, box[3] + 1), other) == 0 for other in boxes.values()):
            boxes[label] = box
            label += 1
    return boxes


def _tag_box(spot, size=TAG) -> oc.Box:
    x, y = spot
    return (y, x, y + size[1], x + size[0])


def test_the_fixture_is_dense_enough_that_the_old_corner_tags_collide():
    """The fixture can tell the two placements apart: hung inside each cell's top-right corner, as before, tags overlap."""
    boxes = _dense()
    old = {k: _tag_box((b[3] - TAG[0], b[0])) for k, b in boxes.items()}
    clashes = sum(1 for a in old for b in old if a < b and oc._overlap(old[a], old[b]))
    covered = sum(1 for k, t in old.items() for j, b in boxes.items() if j != k and oc._overlap(t, b))
    assert clashes >= 1 and covered >= 1, (clashes, covered)


def test_tags_go_beside_their_cells_inside_the_frame_over_no_other_tag_and_no_other_cell():
    boxes = _dense()
    placed = oc.place_tags(boxes, {k: TAG for k in boxes}, FRAME, gap=1.0)
    tags = {k: _tag_box(v) for k, v in placed.items()}
    assert len(placed) >= 40                                         # most keep theirs at the fit
    for k, tag in tags.items():
        assert 0 <= tag[1] and tag[3] <= FRAME[0] and 0 <= tag[0] and tag[2] <= FRAME[1], (k, tag)
        assert all(oc._overlap(tag, tags[j]) == 0 for j in tags if j != k), k
        assert all(oc._overlap(tag, boxes[j]) == 0 for j in boxes if j != k), k


def test_a_tag_on_the_frame_s_edge_is_drawn_on_the_picture():
    boxes = _dense()
    placed = oc.place_tags(boxes, {k: TAG for k in (1, 2, 3, 4)}, FRAME, gap=1.0)
    assert set(placed) == {1, 2, 3, 4}
    for spot in placed.values():
        tag = _tag_box(spot)
        assert tag[0] >= 0 and tag[1] >= 0 and tag[2] <= FRAME[1] and tag[3] <= FRAME[0], tag


def test_a_crowded_tag_gives_way_and_the_picked_and_hovered_cells_always_keep_theirs():
    # twelve cells filling a 60 x 14 frame: no tag fits anywhere without covering a cell other than its own
    boxes = {k + 1: (7.0 * (k // 6), 10.0 * (k % 6), 7.0 * (k // 6) + 7.0, 10.0 * (k % 6) + 10.0) for k in range(12)}
    frame = (60.0, 14.0)
    sizes = {k: TAG for k in boxes}
    plain = oc.place_tags(boxes, sizes, frame)
    assert len(plain) < len(boxes)                                   # some give way
    kept = oc.place_tags(boxes, sizes, frame, first=[2, 3])
    assert {2, 3} <= set(kept)                                       # the picked and the hovered keep theirs
    assert oc._overlap(_tag_box(kept[2]), _tag_box(kept[3])) == 0


@pytest.mark.parametrize("where, expected", [
    ("right", (61.0, 10.0)), ("left", (22.0, 10.0)), ("above", (43.0, -4.5)), ("below", (43.0, 31.0)),
])
def test_each_spot_is_beside_the_box(where, expected):
    assert oc._spot(where, (10.0, 40.0, 30.0, 60.0), TAG, 1.0) == expected
