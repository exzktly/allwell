"""*Restore settings* on a saved plot whose record holds a gate that cannot be used: the usable gates come back, and the
status line names what did not, still there when the gating pass the restore started has ended. A report that redraws the
record says it under the plot.

Slow lane — this constructs a real ``ReviewApp``."""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QAbstractButton

from review.core import view_state_controller as view_state
from review.features.saved_plots._render import render_saved_plot
from review.features.saved_plots.controller import get_store, save_plot_from_card

pytestmark = pytest.mark.slow

LOST = "Not read from the saved plot: FluorGating floors: 1 of 2 values unreadable."
GATE = "Not read from the saved plot: scatter gates: 1 of 2 gates unreadable."
GOOD = {"x_col": "gfp_mean_intensity", "y_col": "mcherry_mean_intensity", "x0": 0.0, "x1": 900.0, "y0": 0.0, "y1": 900.0}


def _saved(app, thresholds):
    ctx = app._ctx
    view_state._activate_tab(ctx, "Bar Plots")
    assert save_plot_from_card(ctx, "Bar Plots", b"\x89PNG", "Panel A").ok
    rec = get_store(ctx).records[-1]
    rec.thresholds = thresholds
    return rec


def _settled(app, qapp, qtbot) -> str:
    worker = app._ctx.runtime.cell_gating.worker
    assert worker is not None, "no gating pass"
    worker.wait()
    qtbot.wait(300)
    return app._status_lbl.text()


def _press_restore(app, qtbot):
    ctx = app._ctx
    view_state._activate_tab(ctx, "Saved Plots")
    qtbot.wait(200)
    (button, *_rest) = [b for b in app.findChildren(QAbstractButton) if b.text() == "Restore settings"]
    button.click()


def test_the_good_gates_come_back_and_the_bad_one_is_named_after_the_pass(loaded_app, qapp, qtbot):
    rec = _saved(loaded_app, {"fluor_gates": {"gfp": 5.0, "mcherry": "high"}})
    loaded_app._ctx.state.cell_gating.fluor_gates.clear()

    _press_restore(loaded_app, qtbot)

    assert loaded_app._ctx.state.cell_gating.fluor_gates.get("gfp") == 5.0
    assert "mcherry" not in loaded_app._ctx.state.cell_gating.fluor_gates or \
        loaded_app._ctx.state.cell_gating.fluor_gates["mcherry"] == 0.0
    assert _settled(loaded_app, qapp, qtbot) == f"Restored “{rec.title}”. {LOST}"


def test_a_bad_scatter_gate_is_named_beside_the_other_things_the_restore_says(loaded_app, qapp, qtbot):
    rec = _saved(loaded_app, {"scatter_gates": [GOOD, {**GOOD, "x0": "left"}], "use_scatter_gates": True})
    rec.params["selected_wells"] = ["A01", "C12"]

    _press_restore(loaded_app, qtbot)

    assert loaded_app._ctx.state.cell_gating.scatter_gates == [GOOD]
    assert _settled(loaded_app, qapp, qtbot) == (
        f"Restored “{rec.title}”. It names 1 well(s) this dataset does not have (“C12”), so the figure shows only the "
        f"wells that are here. {GATE}")


def test_a_record_with_nothing_unusable_says_nothing_of_the_kind(loaded_app, qapp, qtbot):
    _saved(loaded_app, {"fluor_gates": {"gfp": 5.0}})

    _press_restore(loaded_app, qtbot)

    assert _settled(loaded_app, qapp, qtbot) == "Cell gating applied."


def test_a_report_says_it_under_the_redrawn_plot(loaded_app):
    rec = _saved(loaded_app, {"fluor_gates": {"gfp": 5.0, "mcherry": "high"}})

    drawn = render_saved_plot(loaded_app._ctx, rec)

    assert drawn.reason == ""
    assert drawn.note == LOST


def test_a_restore_while_the_loads_pass_runs_keeps_the_loads_note_and_says_one_restore(loaded_app, qapp, qtbot,
                                                                                     monkeypatch):
    import threading

    from review.features.home.cell_gating.controller import GatingWorker

    rec = _saved(loaded_app, {"fluor_gates": {"gfp": 5.0, "mcherry": "high"}})
    release, run = threading.Event(), GatingWorker.run

    def held(worker):
        release.wait(30)
        run(worker)

    monkeypatch.setattr(GatingWorker, "run", held)
    loaded_app._ctx.state.cell_gating.load_notice = "What the load had to say."

    _press_restore(loaded_app, qtbot)
    _press_restore(loaded_app, qtbot)
    release.set()

    assert _settled(loaded_app, qapp, qtbot) == f"What the load had to say. — Restored “{rec.title}”. {LOST}"


def test_a_restore_is_not_said_again_over_a_dataset_loaded_since(loaded_app, qapp, qtbot, monkeypatch):
    import threading

    from review.features.home.cell_gating.controller import GatingWorker, cell_gating_start_gating_worker

    _saved(loaded_app, {"fluor_gates": {"gfp": 5.0, "mcherry": "high"}})
    release, run = threading.Event(), GatingWorker.run

    def held(worker):
        release.wait(30)
        run(worker)

    monkeypatch.setattr(GatingWorker, "run", held)
    _press_restore(loaded_app, qtbot)
    loaded_app._load_path(loaded_app._app_state.dataset.data_dir)
    release.set()

    cell_gating_start_gating_worker(loaded_app._ctx)    # the next dataset's own pass, whatever starts it
    assert _settled(loaded_app, qapp, qtbot) == "Cell gating applied."


def test_a_deck_export_that_redraws_a_plot_says_no_restore(loaded_app, qapp, qtbot, tmp_path, monkeypatch):
    """The export replays each record to draw it again: nobody restored anything, so no line says one was restored."""
    from review.features.saved_plots import controller as plots

    rec = _saved(loaded_app, {"fluor_gates": {"gfp": 5.0, "mcherry": "high"}})
    rec.params["selected_wells"] = ["A01", "C12"]                 # a well this dataset does not have
    rec.params["use_sem"] = "not a switch"                        # a setting that cannot be applied
    rec.params["batch_export"] = {"group": "G1"}
    dest = tmp_path / "deck.pptx"
    monkeypatch.setattr(plots, "_export_destination", lambda *_a, **_k: str(dest))
    said: list[str] = []
    real = loaded_app._set_status
    monkeypatch.setattr(loaded_app, "_set_status", lambda text: (said.append(text), real(text)))
    replayed = []
    real_restore = plots.restore_saved_plot
    monkeypatch.setattr(plots, "restore_saved_plot", lambda *a, **k: (replayed.append(a[1]), real_restore(*a, **k)))

    plots.export_deck_pptx(loaded_app._ctx)
    _settled_or_none(loaded_app, qtbot)

    assert replayed == [rec.id] and dest.is_file(), said
    assert not [line for line in said if "Restored" in line or "Not read" in line], said
    assert any(line.startswith("PowerPoint deck → deck.pptx") for line in said), said


def _settled_or_none(app, qtbot) -> None:
    worker = app._ctx.runtime.cell_gating.worker
    if worker is not None:
        worker.wait()
    qtbot.wait(300)


def test_a_replay_leaves_a_restores_line_waiting_for_the_gating_pass(loaded_app):
    """The line a person's own restore is waiting to say again is not replaced by a replay's silence."""
    from review.features.saved_plots import controller as plots

    rec = _saved(loaded_app, {"fluor_gates": {"gfp": 5.0, "mcherry": "high"}})
    gating = loaded_app._ctx.state.cell_gating
    gating.pass_pending, gating.restore_notice = True, "waiting"

    plots.restore_saved_plot(loaded_app._ctx, rec, adopt_groups=True)

    assert gating.restore_notice == "waiting"
