"""``review.data.mask_source``: the seam that lets a removable feature change the label image a page draws.

It lives in every build, so what it does with nothing registered is pinned here: the very array comes back and the
signature is empty. A registered source is called with exactly the arguments the page holds, and its answer is what the
page gets (the edited outlines themselves are ``test_tracking_edited_outlines_on_image_pages.py``).
"""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pytest

from review.data import mask_source


@pytest.fixture(autouse=True)
def _clean():
    mask_source.clear_mask_source()
    yield
    mask_source.clear_mask_source()


def test_with_nothing_registered_the_original_array_comes_back_and_the_signature_is_empty():
    original = np.arange(4, dtype=np.int32).reshape(2, 2)
    ctx = SimpleNamespace()
    assert mask_source.edit_frame_mask(ctx, "A01", "1", "0", original) is original
    assert mask_source.mask_signature(ctx, "A01") is None
    assert not mask_source.has_mask_source()


def test_a_registered_source_is_given_the_page_s_arguments_and_its_answer_is_returned():
    original = np.ones((2, 2), dtype=np.int32)
    edited = np.zeros((2, 2), dtype=np.int32)
    calls = []

    def edit(ctx, well, fov, tp, array):
        calls.append((well, fov, tp, array))
        return edited

    ctx = SimpleNamespace()
    mask_source.register_mask_source(edit, lambda c, well: ("sig", well))
    assert mask_source.edit_frame_mask(ctx, "B02", "3", "1.5", original) is edited
    assert calls == [("B02", "3", "1.5", original)]
    assert mask_source.mask_signature(ctx, "B02") == ("sig", "B02")
    mask_source.clear_mask_source()
    assert mask_source.edit_frame_mask(ctx, "B02", "3", "1.5", original) is original


def test_no_context_and_no_image_are_passed_through_without_asking_the_source():
    def boom(*args):
        raise AssertionError("the source must not be asked")

    mask_source.register_mask_source(boom, boom)
    original = np.ones((2, 2), dtype=np.int32)
    assert mask_source.edit_frame_mask(None, "A01", "1", "0", original) is original   # the render tests pass no ctx
    assert mask_source.edit_frame_mask(SimpleNamespace(), "A01", "1", "0", None) is None
    assert mask_source.mask_signature(None, "A01") is None
