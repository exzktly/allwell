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
    assert len(seen) == 1 and seen[0].startswith("This dataset's cell gating changed on disk"), seen


def test_the_refusal_notice_is_what_remains_after_the_gating_pass_it_kicks(viewer_app, mini_dataset, qtbot):
    """The restore starts a gating pass whose own status lines ("Applying cell gating", "Cell gating applied.")
    replaced the notice within a second. Driven through the handler a typed threshold reaches."""
    from review.features.home.cell_gating.controller import cell_gating_on_threshold_frac_on_change
    from review.core.cell_gating_controller import SIDECAR_MOVED_NOTICE

    _open_on_a_first_run(viewer_app, mini_dataset)
    ctx = viewer_app._ctx
    seen: list[str] = []
    original = ctx.notify.set_status

    def record(message):
        seen.append(message)
        original(message)

    ctx.notify.set_status = record
    _a_run_rewrites_the_sidecar(mini_dataset)
    ctx.runtime.cell_gating.thresh_frac_edits["gfp"].setText("300")
    cell_gating_on_threshold_frac_on_change(ctx)
    qtbot.waitUntil(lambda: ctx.runtime.cell_gating.worker is None or not ctx.runtime.cell_gating.worker.isRunning(),
                    timeout=20000)
    qtbot.wait(1500)
    assert seen[-1] == SIDECAR_MOVED_NOTICE, seen
    assert "Cell gating applied." in seen, seen        # the pass did run and end, and the notice came after it
    assert seen.index("Cell gating applied.") < len(seen) - 1
    assert ctx.state.cell_gating.notice_after_pass == SIDECAR_MOVED_NOTICE      # kept for any later pass


def _edit_through_the_handler(ctx, value):
    from review.features.home.cell_gating.controller import cell_gating_on_threshold_frac_on_change

    ctx.runtime.cell_gating.thresh_frac_edits["gfp"].setText(str(value))
    cell_gating_on_threshold_frac_on_change(ctx)


def test_ordinary_edits_are_never_refused(viewer_app, mini_dataset, qtbot):
    """Three edits in a row, an edit after Reset analysis, and an edit after an unrelated key of pipeline_info.json
    was rewritten all land, with no refusal. Each save must record the block it wrote."""
    from review.core.cell_gating_controller import SIDECAR_MOVED_NOTICE, clear_from_pipeline_info

    _open_on_a_first_run(viewer_app, mini_dataset)
    ctx = viewer_app._ctx
    seen: list[str] = []
    original = ctx.notify.set_status

    def record(message):
        seen.append(message)
        original(message)

    ctx.notify.set_status = record
    for value in (110.0, 120.0, 130.0):
        _edit_through_the_handler(ctx, value)
        assert _sidecar(mini_dataset)["cell_gating"]["thresh_frac_on"]["gfp"] == value

    clear_from_pipeline_info(ctx)
    assert "cell_gating" not in _sidecar(mini_dataset)
    _edit_through_the_handler(ctx, 140.0)
    assert _sidecar(mini_dataset)["cell_gating"]["thresh_frac_on"]["gfp"] == 140.0

    info = _sidecar(mini_dataset)
    info["notes"] = "an unrelated writer"
    (mini_dataset / "pipeline_info.json").write_text(json.dumps(info, indent=4))
    _edit_through_the_handler(ctx, 150.0)
    assert _sidecar(mini_dataset)["cell_gating"]["thresh_frac_on"]["gfp"] == 150.0
    qtbot.wait(300)
    assert SIDECAR_MOVED_NOTICE not in seen, seen


import pytest


@pytest.mark.parametrize("path", ["frac", "fluor", "scatter_gates", "scatter_thresh"])
def test_the_refusal_notice_is_the_last_status_whichever_control_made_the_edit(viewer_app, mini_dataset, qtbot, path):
    """Each handler used to start a pass of its own after the refused save, whose "Cell gating applied." replaced the
    notice. The handlers now stop at a refusal, and the notice is re-posted at the end of any pass that does run."""
    from review.features.home.cell_gating import controller as c
    from review.core.cell_gating_controller import SIDECAR_MOVED_NOTICE

    _open_on_a_first_run(viewer_app, mini_dataset)
    ctx = viewer_app._ctx
    qtbot.wait(1500)
    seen: list[str] = []
    original = ctx.notify.set_status

    def record(message):
        seen.append(message)
        original(message)

    ctx.notify.set_status = record
    _a_run_rewrites_the_sidecar(mini_dataset)
    rt = ctx.runtime.cell_gating
    if path == "frac":
        rt.thresh_frac_edits["gfp"].setText("300")
        c.cell_gating_on_threshold_frac_on_change(ctx)
    elif path == "fluor":
        rt.fluor_gate_edits["gfp"].setText("5")
        c.cell_gating_on_gating_change(ctx)
    else:
        name = "use_scatter_gates_cb" if path == "scatter_gates" else "use_scatter_thresh_cb"
        box = getattr(rt, name)
        box.blockSignals(True)
        box.setChecked(not box.isChecked())
        box.blockSignals(False)
        handler = (c.cell_gating_on_use_scatter_gates_change if path == "scatter_gates"
                   else c.cell_gating_on_use_scatter_thresh_change)
        handler(ctx)
    qtbot.wait(5000)
    assert seen and seen[-1] == SIDECAR_MOVED_NOTICE, seen
    # Not consumed by the first pass: a later pass of any kind ends with it again.
    c.cell_gating_recompute_now(ctx)
    c._cell_gating_on_finished(ctx)
    assert seen[-1] == SIDECAR_MOVED_NOTICE, seen
    # A save that lands is the user's own edit and clears it.
    ctx.state.cell_gating.thresh_frac_on["gfp"] = 320.0
    assert c._cell_gating_persist_params(ctx) is False
    assert ctx.state.cell_gating.notice_after_pass is None
