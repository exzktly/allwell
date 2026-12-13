"""Home › Cell Gating's two plain commands are specs (``review/features/home/cell_gating/controls.py``), pressed through
the real tab builder: Optimize ON cutoff opens the optimizer window, and both buttons keep their registry names.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from tests.test_cell_gating_layout import _build  # noqa: E402


@pytest.mark.slow
def test_optimize_opens_the_optimizer_and_both_commands_are_bound_to_the_page(loaded_app, qtbot, monkeypatch):
    from review.features.home.cell_gating import controls

    ctx = loaded_app._ctx
    opened: list = []
    monkeypatch.setattr(controls, "show_optimizer_window", lambda c: opened.append(c))
    _build(ctx, qtbot)
    binder = ctx.widgets.get("_cell_gating_binder")
    assert binder.widget("optimize") is ctx.widgets.get("_cell_gating_open_optimizer_btn")
    assert binder.widget("jump_cdf") is ctx.widgets.get("_cell_gating_jump_cdf_btn")
    ctx.widgets.get("_cell_gating_open_optimizer_btn").click()
    assert opened == [ctx]


@pytest.mark.slow
def test_auto_threshold_is_a_spec_whose_label_and_greying_follow_the_busy_flag(loaded_app, qtbot, monkeypatch):
    from review.features.home.cell_gating import controller, controls
    from ui.controls.binding import bound_of

    ctx = loaded_app._ctx
    _build(ctx, qtbot)
    btn = ctx.widgets.get("_cell_gating_auto_btn")
    assert bound_of(btn).spec.id == "auto_threshold"
    assert btn.text() == "Auto-threshold all channels" and btn.isEnabled() and btn.toolTip() == controls.AUTO_TIP
    controller.set_auto_threshold_busy(ctx, True)
    assert btn.text() == "Auto-thresholding…" and not btn.isEnabled()
    assert btn.toolTip().startswith(controls.AUTO_TIP) and "log drawer" in btn.toolTip().split("\n\n")[-1]
    controller.set_auto_threshold_busy(ctx, False)
    assert btn.text() == "Auto-threshold all channels" and btn.isEnabled() and btn.toolTip() == controls.AUTO_TIP

    pressed: list = []
    monkeypatch.setattr(controller, "cell_gating_auto_threshold", lambda c: pressed.append(c))
    btn.click()
    assert pressed == [ctx]


@pytest.mark.slow
def test_auto_threshold_refuses_a_whole_volume_dataset_with_the_pipelines_own_sentence(loaded_app, qtbot, monkeypatch):
    """Pressing the button on a dataset whose ``z`` block says ``outputs == "stacks"`` reports the sentence the end-of-run pass
    logs when it skips such a run and starts no pass: the estimate reads plane 0 of each stack, which is a number and the wrong
    one (measured on a volume dataset: ``{'gfp': 1.95}``). The same dataset with the block cleared starts a pass."""
    import json

    from pipeline.zstack_record import AUTO_THRESHOLD_SKIPPED_FOR_VOLUME
    from review.features.home.cell_gating import controller

    ctx = loaded_app._ctx
    _build(ctx, qtbot)
    said: list[str] = []
    monkeypatch.setattr(ctx.notify, "set_status", said.append)
    started: list = []
    monkeypatch.setattr(controller._AutoThresholdWorker, "start", lambda self, *a: started.append(self))
    sidecar = ctx.state.dataset.data_dir / "pipeline_info.json"
    info = json.loads(sidecar.read_text()) if sidecar.exists() else {}
    sidecar.write_text(json.dumps({**info, "z": {"handling": "volume", "outputs": "stacks"}}))
    btn = ctx.widgets.get("_cell_gating_auto_btn")
    btn.click()
    assert said == [AUTO_THRESHOLD_SKIPPED_FOR_VOLUME] and started == [], "a volume dataset is refused where the button reports"
    sidecar.write_text(json.dumps({**info, "z": {"handling": "max", "outputs": None}}))
    said.clear()
    btn.click()
    assert len(started) == 1 and AUTO_THRESHOLD_SKIPPED_FOR_VOLUME not in said, "any other dataset still runs the pass"
