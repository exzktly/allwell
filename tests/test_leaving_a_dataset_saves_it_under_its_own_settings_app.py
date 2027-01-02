"""The real application: a focus cut set just before another dataset is opened is still there on reopening."""

from __future__ import annotations

import json

import pytest

pytest.importorskip("PySide6")

from pipeline.zstack_record import FOCUS_CUT_STAMP_KEY  # noqa: E402
from review.features.qc import controller as qc  # noqa: E402
from review.persistence import _doc  # noqa: E402
from tests.fixtures.mini_dataset import build_mini_dataset  # noqa: E402


def _z(root, handling):
    path = root / "pipeline_info.json"
    info = json.loads(path.read_text())
    info["z"] = {"handling": handling, "planes_total": 5}
    path.write_text(json.dumps(info))
    return root


def test_the_real_app_keeps_a_cut_set_just_before_another_dataset_is_opened(viewer_app, tmp_path):
    app = viewer_app
    x = _z(build_mini_dataset(tmp_path / "x"), "max")
    y = _z(build_mini_dataset(tmp_path / "y"), "middle")
    app._load_path(x)
    ctx = app._ctx
    ctx.state.qc.params = qc.get_qc_params(ctx).with_updates(focus_min=0.09)
    app._persistence.schedule_save("qc_params")         # still waiting when the next dataset is opened

    app._load_path(y)
    app._load_path(x)

    saved = json.loads((x / _doc.PERSISTENCE_FILENAME).read_text())["qc_params"]
    assert (saved.get("focus_min"), saved.get(FOCUS_CUT_STAMP_KEY, {}).get("handling")) == (0.09, "max"), saved
    assert (ctx.state.qc.params.focus_min, ctx.state.qc.focus_cut_reset_from) == (0.09, None)
