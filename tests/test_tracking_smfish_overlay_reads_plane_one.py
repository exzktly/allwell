"""The Tracking page's smFISH overlay counts from plane 0 of the smFISH member (tracker row H7).

Split from ``tests/test_zstack_readers_read_one_plane.py`` because it names the Tracking feature, and a test that
names it must go when the feature is deleted: this file is matched by ``tests/test_tracking_*.py``.
"""

from __future__ import annotations

from types import SimpleNamespace

from domain.image_identity import normalize_fov, normalize_tp
from tests.test_zstack_readers_read_one_plane import _smfish_members, _zip


def test_the_tracking_overlay_counts_from_plane_one_of_the_smfish_member(tmp_path):
    from review.features.tracking._smfish_overlay import Overlay, column_of

    spots0, labels0, sm, _mk = _smfish_members(tmp_path)
    archive = _zip(tmp_path / "A01_out.zip", {"sm.tif": sm})
    overlay = Overlay(archive, {"w3cy5": 5.0}, "_", None)
    overlay._images["w3cy5"] = {(normalize_fov("1"), normalize_tp("24h")): SimpleNamespace(
        zip_path=archive, zip_member="sm.tif")}
    counts, reasons = overlay.count("1", "24h", labels0)
    assert reasons == {}
    assert counts[column_of("w3cy5")] == {1: 4, 2: 0}        # a (3, H, W) array would be refused as another size
