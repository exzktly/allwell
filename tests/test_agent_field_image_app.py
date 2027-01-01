"""``field_image`` asked of the real worker process, beside the Segmentation page in the same app.

Slow lane: it starts the app once.
"""

from __future__ import annotations

import base64
import hashlib
import io
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from tests._agent_worker import AgentProcess
from tests.fixtures.field_image_dataset import GATE, SHAPE, build_field_image_dataset

pytestmark = [pytest.mark.slow, pytest.mark.timeout(300)]

RED, TURQUOISE = (255, 64, 64), (0, 255, 221)
ASKED = {"well": "A01", "fov": "1", "timepoint_h": 24, "channel": "gfp", "max_px": SHAPE[1]}

#: The worker as it is, with ``describe_dataset`` replaced by a person who opens the Segmentation page on the same field: the
#: pixels the page draws are the answer, with what its shared view holds before and after.
_WITH_A_PERSON = """
import base64, io, sys
import allwell_agent as A
def looked_at(worker, params):
    from PIL import Image
    from review.features.image_browser.review_image.display_view import refresh_review_image_ctx, update_preview_ctx
    ctx = worker.app._ctx
    view = ctx.state.image_view
    before = [dict(view.lut_by_channel), view.z_view.kind, ctx.state.preview.selected_well]
    ctx.runtime.centre.build_pending("Image Browser")
    ctx.state.channel.active_image_channel = "gfp"
    ctx.state.preview.selected_well = "A01"
    update_preview_ctx(ctx, "A01")
    refresh_review_image_ctx(ctx)
    held = io.BytesIO()
    Image.fromarray(ctx.runtime.review_image.base_rgb).save(held, format="PNG")
    menus = [ctx.widgets.get(n).currentText() for n in ("_review_image_fov_menu", "_review_image_tp_menu")]
    return {"png": base64.b64encode(held.getvalue()).decode(), "before": before, "menus": menus}
A.METHODS_HERE["describe_dataset"] = looked_at
sys.exit(A.main())
"""


def _snapshot(root: Path) -> dict:
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(root.rglob("*"))
            if p.is_file() and ".aw_parquet" not in p.parts}


def _rgb(png: str) -> np.ndarray:
    return np.asarray(Image.open(io.BytesIO(base64.b64decode(png))))


def test_the_worker_shows_what_the_segmentation_page_shows_and_carries_no_gate_over(tmp_path):
    gated = build_field_image_dataset(tmp_path / "gated", gated=True)
    plain = build_field_image_dataset(tmp_path / "plain")
    before = _snapshot(gated), _snapshot(plain)
    with AgentProcess(tmp_path, _WITH_A_PERSON) as worker:
        assert "field_image" in worker.hello["methods"]
        assert worker.ask("field_image", **ASKED)["error"]["message"].startswith("No dataset is open.")
        assert worker.ask("open_dataset", path=str(gated))["ok"]
        first = worker.ask("field_image", **ASKED)["result"]
        assert first["drawn"]["gates"] == [{"kind": "fluorescence", "channel": "gfp", "keeps_above": GATE}]
        assert first["drawn"]["outlines"]["table"]["excluded_by"] == {"below the intensity gate": 1, "touches the image border": 1}
        assert worker.ask("field_image", **{**ASKED, "fov": "9"})["error"]["available"] == ["1", "2"]
        assert worker.ask("field_image", **{**ASKED, "window_high": 5000.0, "stage": "raw"})["ok"]

        page = worker.ask("describe_dataset")["result"]
        assert page["menus"] == ["1", "24"]
        assert page["before"] == [{}, "measured", None], "the requests left nothing on the page"
        mine, theirs = _rgb(first["png"]), _rgb(page["png"])
        # The page draws no outline round a cell that is left out until it is asked why; everything else is the same.
        left_out = (mine == TURQUOISE).all(axis=-1)
        assert left_out.sum() > 100 and (mine == RED).all(axis=-1).sum() > 100
        np.testing.assert_array_equal(mine[~left_out], theirs[~left_out])

        assert worker.ask("open_dataset", path=str(plain))["ok"]
        second = worker.ask("field_image", **ASKED)["result"]["drawn"]
        assert second["gates"] == [] and second["outlines"]["drawn"]["included"] == 3, "the last dataset's are not this one's"
        assert worker.ask("open_dataset", path=str(gated))["ok"]
        again = worker.ask("field_image", **ASKED)["result"]
        # Each answer's picture has a file of its own, named for the moment and the request: the name is all that differs.
        assert again.pop("picture_files") != first.pop("picture_files") and again == first
    assert (_snapshot(gated), _snapshot(plain)) == before
