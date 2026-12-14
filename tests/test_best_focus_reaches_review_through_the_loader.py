"""A best-focus run's recorded planes reach Review through the real loader, not through a hand-built dict.

``field_quality`` is the block the decode door's *As measured* frame and QC Triage's end-plane row read from
``dataset.pipeline_info``. Every other test of them assigns ``pipeline_info`` by hand, which is how the loader came to
drop the block with all of them green. Here the sidecar is written to disk and read back by
``review.domain.viewer_state.read_pipeline_info``, and what the app would hold is what the features are driven with.

The two fields are built so the right answer is not the neighbouring one: field 1 focused on plane 3 and field 2 on
plane 4 (the last of five, so it is an end plane), neither is page 0 — a decoder that fell back to page 0 or to one
plane for the whole well, or a Triage that saw no block, gives a different answer for each.
"""
from __future__ import annotations

import json
from types import SimpleNamespace

from review.core.dataset_state import DatasetState
from review.data.frame_load import read_for_field
from review.domain.viewer_state import read_pipeline_info
from review.domain.z_view import ZRead, ZView
from review.features.home.triage import collect as tc


def _loaded_ctx(tmp_path):
    fields = [
        {"fov": "1", "timepoint": "0", "best_focus_plane_index": 3, "z_planes": 5, "best_focus_edge": False},
        {"fov": "2", "timepoint": "0", "best_focus_plane_index": 4, "z_planes": 5, "best_focus_edge": True},
    ]
    sidecar = {
        "schema": "{well}_{channel}", "separator": "_", "nuclear_token": "dapi", "fluor_tokens": ["gfp"],
        "z": {"handling": "best_focus", "planes_total": 5, "plane_indices": [0, 1, 2, 3, 4]},
        "field_quality": {"wells": {"A01": {"well": "A01", "fields": fields, "measured": 2, "measured_of": 2}},
                          "partial_wells": [], "measured": 2, "measured_of": 2},
    }
    (tmp_path / "pipeline_info.json").write_text(json.dumps(sidecar))
    ds = DatasetState()
    ds.begin_load(tmp_path)
    ds.well_paths["A01"] = tmp_path / "measurements_A01.csv"
    ds.pipeline_info = read_pipeline_info(tmp_path)[3]          # what load_controller assigns
    return SimpleNamespace(state=SimpleNamespace(dataset=ds, qc=SimpleNamespace(params=None)),
                           persistence=SimpleNamespace(save=lambda *_: None),
                           features=SimpleNamespace(call=lambda *a, **k: True))


def test_as_measured_reads_each_fields_recorded_plane(tmp_path):
    # The run records the acquisition's plane number (P13), so a measured read is marked acquisition-numbered
    # and the decode door finds the page that holds it.
    ctx = _loaded_ctx(tmp_path)
    assert read_for_field(ctx, ZView.MEASURED, "A01", "gfp", "0", "1") == ZRead("plane", 3, acquisition=True)
    assert read_for_field(ctx, ZView.MEASURED, "A01", "gfp", "0", "2") == ZRead("plane", 4, acquisition=True)


def test_triage_shows_the_end_plane_field_the_loader_kept(tmp_path):
    rows = [(r.well, r.fov, r.detail) for r in tc.triage_rows(_loaded_ctx(tmp_path)) if r.kind == tc.KIND_FOCUS_EDGE]
    assert rows == [("A01", "2", "Best focus on the last plane (5 of 5). The stack may have missed focus.")]
