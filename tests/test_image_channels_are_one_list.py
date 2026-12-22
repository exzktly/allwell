"""The image channels a viewer offers are one list (``review.domain.channel_roles.image_channels``): Scatter's cell viewer, the
track viewer's film and the 3-D view's *Channel* each read it, rather than three copies of the same body."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from review.domain.channel_roles import image_channels


def test_the_quantified_channels_sorted_then_the_nuclear_stain_once():
    """Wrong implementations: unsorted, the nuclear stain dropped, or added a second time in another case."""
    assert image_channels(["mcherry", "gfp"], {"nuclear_token": " DAPI "}) == ["gfp", "mcherry", "DAPI"]
    assert image_channels(["gfp", "dapi"], {"nuclear_token": "DAPI"}) == ["dapi", "gfp"]
    assert image_channels(None, None) == []
    assert image_channels(["gfp"], {"nuclear_token": ""}) == ["gfp"]


def _ctx(chans, info):
    return SimpleNamespace(state=SimpleNamespace(channel=SimpleNamespace(fluor_channels=chans),
                                                 dataset=SimpleNamespace(pipeline_info=info)))


@pytest.mark.parametrize("feature, module, name", [
    ("Scatter", "review.features.scatter.cell_viewer_view", "popup_channels"),
    ("Tracking", "review.features.tracking._frame_masks", "popup_channels"),
    ("3-D View", "review.features.view_3d.controller", "channels"),
    ("Cell Inspector", "review.data.cell_crop", "popup_channels"),
])
def test_each_viewer_offers_the_one_list(feature, module, name):
    """Wrong implementation: a viewer that keeps its own copy and drifts (here, one that forgets the nuclear stain)."""
    pytest.importorskip("PySide6")
    import importlib

    try:
        fn = getattr(importlib.import_module(module), name)
    except ImportError:
        pytest.skip(f"the {feature} feature is not in this build")
    ctx = _ctx(["mcherry", "gfp"], {"nuclear_token": "Hoechst"})
    assert fn(ctx) == ["gfp", "mcherry", "Hoechst"]
