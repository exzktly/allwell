"""A frame whose file will not decode is a failure, not an absence.

The decode door answers a corrupt page-0 TIFF with ``None`` rather than raising. ``frame_load.load_frame_array`` reports that
through the caller's ``decode_errors`` set, as it does for a read that raises, and the Tracking viewer then says the frame
could not be read just now instead of claiming that no image was found for it.
"""
from __future__ import annotations

import types

import pytest

from review.data import frame_load as fl
from review.data import image_discovery as D


@pytest.fixture
def corrupt_ref(tmp_path, monkeypatch):
    bad = tmp_path / "A01_GFP_F001_0.tif"
    bad.write_bytes(b"this is not a tiff")
    D.invalidate_decode_cache()
    ref = D.ImgRef(disk_path=bad)
    monkeypatch.setattr(fl, "load_well_channel", lambda *a, **k: {("F001", "0"): ref})
    yield ref
    D.invalidate_decode_cache()


def test_a_corrupt_member_reaches_decode_errors(corrupt_ref):
    errors: set = set()
    arr = fl.load_frame_array(None, {}, "A01", "GFP", "0", "F001", decode_errors=errors)
    assert arr is None
    assert errors == {("A01", "0", "F001")}


def test_the_tracking_viewer_says_the_frame_could_not_be_read(corrupt_ref):
    pytest.importorskip("review.features.tracking", reason="the Tracking feature is not in this build")
    from review.features.tracking import _film_load
    from review.features.tracking.film_compute import Frame

    frame = Frame(fov="F001", timepoint="0", index=0, nucleus_id=1, centre_rc=(10.0, 10.0), area_px=100.0)
    (loaded,) = _film_load.load_frames(types.SimpleNamespace(), {}, "A01", [frame], "gfp", "Raw", 16)
    assert loaded.problem == "The images for A01 could not be read just now; they are read again on the next visit."
    assert loaded.final is False
