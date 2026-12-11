"""A run that finishes into the dataset Review has open must reach Review's Cell Gating state.

Driven through the real window and its real hand-off: Review opens a dataset, an Analyze run (here its sidecar write,
``_apply_thresholds_to_pipeline_info``) re-estimates the thresholds on another Z setting, ``AllWellApp``'s
``_on_analyze_pipeline_complete`` fires, and then a Cell Gating save happens (the controller's own persist call).
"""

from __future__ import annotations

import json
import logging

from pipeline.auto_threshold_pass import _apply_thresholds_to_pipeline_info as run_writes


def _sidecar(path):
    return json.loads((path / "pipeline_info.json").read_text())


def test_a_save_after_a_run_into_the_open_dataset_keeps_the_runs_thresholds(qapp, qtbot, mini_dataset):
    from allwell import AllWellApp
    from review.features.home.cell_gating.controller import _cell_gating_persist_params

    log = logging.getLogger("p15")
    info = _sidecar(mini_dataset)
    info["z"] = {"handling": "max", "planes_total": 9}
    (mini_dataset / "pipeline_info.json").write_text(json.dumps(info))
    run_writes(mini_dataset, {"gfp": 100.0}, log, z_options={"z_handling": "max"})

    win = AllWellApp(None)
    try:
        review = win._review
        review._load_path(mini_dataset)
        ctx = review._ctx
        assert ctx.state.cell_gating.thresh_frac_on["gfp"] == 100.0

        # A second run, on another Z setting, re-estimates the automatic value.
        info = _sidecar(mini_dataset)
        info["z"] = {"handling": "mean", "planes_total": 9}
        (mini_dataset / "pipeline_info.json").write_text(json.dumps(info))
        run_writes(mini_dataset, {"gfp": 250.0}, log, z_options={"z_handling": "mean"})
        assert _sidecar(mini_dataset)["cell_gating"]["thresh_frac_on"]["gfp"] == 250.0

        win._on_analyze_pipeline_complete(mini_dataset)
        qtbot.waitUntil(lambda: ctx.state.cell_gating.thresh_frac_on.get("gfp") == 250.0, timeout=20000)

        _cell_gating_persist_params(ctx)     # any Cell Gating save: a FOV pick, a drawn gate

        saved = _sidecar(mini_dataset)["cell_gating"]
        assert saved["thresh_frac_on"]["gfp"] == 250.0
        assert saved["thresh_frac_on_auto"]["gfp"]["z_setting"]["handling"] == "mean"
    finally:
        win.close()


def _a_run_rewrites_the_sidecar(dataset) -> None:
    """What an Analyze run on another Z setting leaves in the sidecar: the automatic thresholds re-estimated."""
    log = logging.getLogger("p15")
    info = _sidecar(dataset)
    info["z"] = {"handling": "mean", "planes_total": 9}
    (dataset / "pipeline_info.json").write_text(json.dumps(info))
    run_writes(dataset, {"gfp": 250.0}, log, z_options={"z_handling": "mean"})


def _open_on_a_first_run(app, dataset):
    log = logging.getLogger("p15")
    info = _sidecar(dataset)
    info["z"] = {"handling": "max", "planes_total": 9}
    (dataset / "pipeline_info.json").write_text(json.dumps(info))
    run_writes(dataset, {"gfp": 100.0}, log, z_options={"z_handling": "max"})
    app._load_path(dataset)
    assert app._ctx.state.cell_gating.thresh_frac_on["gfp"] == 100.0


def test_a_run_that_was_not_handed_to_review_is_not_overwritten_by_a_gating_save(viewer_app, mini_dataset):
    """A run that ended in an error or a Suspend never calls ``_on_analyze_pipeline_complete``, but its auto-threshold
    pass has already rewritten the sidecar. Review, still holding the old value, saved it back wholesale."""
    from review.features.home.cell_gating.controller import _cell_gating_persist_params

    _open_on_a_first_run(viewer_app, mini_dataset)
    ctx = viewer_app._ctx
    _a_run_rewrites_the_sidecar(mini_dataset)

    _cell_gating_persist_params(ctx)           # any Cell Gating save: a FOV pick, a drawn gate

    saved = _sidecar(mini_dataset)["cell_gating"]
    assert saved["thresh_frac_on"] == {"gfp": 250.0}
    assert saved["thresh_frac_on_auto"]["gfp"]["z_setting"]["handling"] == "mean"
    # Review follows the file, so the next save is the user's own and goes through.
    assert ctx.state.cell_gating.thresh_frac_on["gfp"] == 250.0
    ctx.state.cell_gating.thresh_frac_on["gfp"] = 300.0
    _cell_gating_persist_params(ctx)
    again = _sidecar(mini_dataset)["cell_gating"]
    assert again["thresh_frac_on"] == {"gfp": 300.0}
    assert "gfp" not in again.get("thresh_frac_on_auto", {})          # now the user's value, as it should be


def test_a_save_tells_the_user_why_it_was_not_made(viewer_app, mini_dataset):
    from review.features.home.cell_gating.controller import _cell_gating_persist_params

    _open_on_a_first_run(viewer_app, mini_dataset)
    seen: list[str] = []
    viewer_app._ctx.notify.set_status = seen.append
    _a_run_rewrites_the_sidecar(mini_dataset)
    _cell_gating_persist_params(viewer_app._ctx)
    assert len(seen) == 1 and seen[0].startswith("An Analyze run changed this dataset's cell gating"), seen
