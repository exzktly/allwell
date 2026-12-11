"""The per-cell focus column is kept under every Z handling and says what it was measured on.

Measured (tracker M13): on a max or mean projection the column still orders cells sharp to soft, but on another scale
than on a plane (in-focus cells read about 0.5 to 0.8 of the plane value under max, 0.3 to 0.75 under mean), so a cut
set on a plane run misjudges a projection run. Review therefore labels the column with the handling the dataset's own
``z`` record names, never the handling an Analyze form currently shows.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from pipeline.field_quality_record import FOCUS_COLUMN
from pipeline.zstack_record import FOCUS_CUT_STAMP_KEY
from review.data.focus_gate import focus_label, focus_measured_on, focus_status, well_focus_distribution
from review.domain.qc_params import QCParams


def _frame(values):
    df = pd.DataFrame({"nucleus_id": list(range(1, len(values) + 1)), "area_px": [100] * len(values)})
    df[FOCUS_COLUMN] = [np.nan if v is None else v for v in values]
    return df


class _Ctx:
    def __init__(self, info, params, cache=None):
        cache = cache if cache is not None else {"A01": _frame([0.30, 0.02, 0.25])}
        self.state = type("S", (), {})()
        self.state.dataset = type("D", (), {})()
        self.state.dataset.cache = cache
        self.state.dataset.well_paths = dict.fromkeys(cache)
        self.state.dataset.pipeline_info = info
        self.state.qc = type("Q", (), {})()
        self.state.qc.params = params


def _z(handling, depth=5):
    return {"z": {"handling": handling, "planes_total": depth}}


CUT = QCParams(focus_min=0.10)


def test_the_focus_label_names_the_projection():
    """Excludes the unqualified sentence, and a qualifier naming the wrong projection."""
    mx = focus_status(_Ctx(_z("max"), CUT))[0]
    mean = focus_status(_Ctx(_z("mean"), CUT))[0]
    assert mx == "Focus (on the max projection): 1 cell of 3 read below 0.1."
    assert mean == "Focus (on the mean projection): 1 cell of 3 read below 0.1."
    nocut = focus_status(_Ctx(_z("max"), QCParams()))[0]
    assert nocut.startswith("Focus (on the max projection) measured for 3 cells. No threshold set")
    assert focus_label(_Ctx(_z("max"), CUT)) == "Focus (on the max projection)"


@pytest.mark.parametrize("info", [_z("plane"), _z("best_focus"), _z(None), {}, {"z": {"handling": "max", "planes_total": 1}}])
def test_a_plane_run_s_label_is_unchanged(info):
    """A plane run, a best-focus run, an older dataset and an input with no stacks read as they always did."""
    ctx = _Ctx(info, CUT)
    assert focus_measured_on(ctx) == ""
    assert focus_status(ctx)[0] == "1 cell of 3 read below 0.1."
    assert focus_label(ctx) == "Focus"


def test_the_cell_gating_panel_shows_the_qualified_label(qtbot):
    """Through the real builder: the panel's focus sentence is the one a max-recorded dataset earns, and a dataset
    recorded on a plane (the form's setting is not consulted: the record is the only source Review has) reads plain."""
    from PySide6.QtWidgets import QWidget

    from review.features.qc.tab_view import build_qc_gate_controls
    from tests.test_focus_gate import _live_ctx

    texts = {}
    for handling in ("max", "plane"):
        ctx = _live_ctx({"A01": _frame([0.30, 0.02, 0.25])}, CUT, _z(handling))
        ctx.app._ctx = ctx
        parent = QWidget()
        qtbot.addWidget(parent)
        row = build_qc_gate_controls(ctx, parent)
        qtbot.addWidget(row)
        ctx.app._parent, ctx.app._row = parent, row
        texts[handling] = ctx.app._qc_gate_widgets["focus_status"].text()
    assert texts["max"] == "Focus (on the max projection): 1 cell of 3 read below 0.1."
    assert texts["plane"] == "1 cell of 3 read below 0.1."


def test_the_distribution_names_what_it_was_measured_on():
    ctx = _Ctx(_z("mean"), CUT)
    dist = well_focus_distribution(ctx, "A01")
    assert dist.subject.endswith("focus on the mean projection")
    assert not well_focus_distribution(_Ctx(_z("plane"), CUT), "A01").subject.count("projection")


def test_the_cut_is_tied_to_the_setting_it_was_set_on(monkeypatch):
    """P9's mechanism, which this row reuses: a cut saved on a plane run is dropped once the output is a projection."""
    from review.persistence.qc_params import _drop_a_stale_focus_cut
    from review.persistence import qc_params as mod

    stamp_plane = {"handling": "plane", "plane_index": 2, "range_index": None, "step_every": 1}
    saved = {}
    ctx = type("C", (), {})()
    ctx.state = type("S", (), {})()
    ctx.state.dataset = type("D", (), {})()
    ctx.state.dataset.pipeline_info = _z("max")
    ctx.state.qc = type("Q", (), {})()
    data = {"focus_min": 0.2, FOCUS_CUT_STAMP_KEY: stamp_plane}
    monkeypatch.setattr(mod._doc, "set_section", lambda c, name, payload: saved.update(payload))
    _drop_a_stale_focus_cut(ctx, data)
    assert "focus_min" not in data and "focus_min" not in saved
    assert ctx.state.qc.focus_cut_reset_from == "plane 3"
