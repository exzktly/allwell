"""``saved_plots._render.render_with_service``: a feature's own render service (Q169) is trusted for its picture only when it
drew one. A service that answers no reason and no PNG drew nothing, and the report must say so rather than list an empty
picture as drawn (CLAUDE.md §7: degraded output is never indistinguishable from good output)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from review.features.saved_plots._render import render_with_service

REC = SimpleNamespace(id="rec-1")


@pytest.mark.parametrize(("answer", "png", "svg", "reason"), [
    ((b"PNG", b"SVG", ""), b"PNG", b"SVG", ""),                                  # drawn
    ((b"PNG", None, ""), b"PNG", b"", ""),                                       # drawn, no vector copy
    ((b"", b"", ""), b"", b"", "the figure rendered no image"),                  # no reason, no picture: said
    ((b"", b"SVG", ""), b"", b"", "the figure rendered no image"),               # a vector copy alone is not a picture
    ((b"PNG", b"SVG", "the cell is gone"), b"", b"", "the cell is gone"),        # the service's own reason wins
])
def test_a_service_is_trusted_for_its_picture_only_when_it_drew_one(answer, png, svg, reason):
    out = render_with_service(None, REC, lambda _ctx, _rec: answer)
    assert (out.png, out.svg, out.reason) == (png, svg, reason)


def test_a_service_that_raises_is_named_as_failed():
    def boom(_ctx, _rec):
        raise ValueError("no stack")

    assert render_with_service(None, REC, boom).reason == "drawing it failed: no stack"
