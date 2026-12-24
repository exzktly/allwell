"""Drawn gates that no layer uses, and an ON cutoff set to the value its channel starts at, are the dataset's: made with the
app's own controls, the window closed, and the folder opened by another one."""

from __future__ import annotations

import json

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from review.data.data_loading import df_included_mask
from review.features.agent._cutoffs import own_cutoff
from tests.test_agent_draw_plot_app import _dataset, _let_saves_run_out


def _file(folder) -> dict:
    return json.loads((folder / "pipeline_info.json").read_text()).get("cell_gating") or {}


def _open(qtbot, folder):
    from review.runtime_app import ReviewApp

    app = ReviewApp()
    qtbot.addWidget(app)
    app._load_path(folder)
    app._notebook.setCurrentByName("Home")
    _settle(app)
    return app


def _settle(app):
    _let_saves_run_out()
    worker = app._ctx.runtime.cell_gating.worker
    if worker is not None:
        worker.wait()
    _let_saves_run_out()


def _counted(app) -> dict[str, int]:
    return {well: int(df_included_mask(app._get_rows(well)).sum()) for well in ("A01", "A02", "B01", "B02")}


def _drag(app, start, end):
    """A drag with the left button on the Scatter Plot, from one point of its axes (as a share of them) to another."""
    from matplotlib.backend_bases import MouseEvent

    canvas, ax = app._ctx.widgets.get("_scatter_canvas"), app._ctx.widgets.get("_ax_scatter")
    canvas.draw()
    for name, at in (("button_press_event", start), ("motion_notify_event", end), ("button_release_event", end)):
        x, y = ax.transAxes.transform(at)
        canvas.callbacks.process(name, MouseEvent(name, canvas, x, y, button=1))


def _properties(app):
    from review.features.export.style import style_sidebar

    return style_sidebar(app, "scatter_cells")


def _draw_gate(app):
    """Through *Draw gate* of the Scatter Plot's Properties."""
    app._notebook.setCurrentByName("Scatter Plot")
    _let_saves_run_out()
    _properties(app)._gate_draw_btn.click()
    _drag(app, (0.05, 0.05), (0.5, 0.95))


def _names(app) -> list[str]:
    return [g["name"] for g in app._ctx.state.cell_gating.scatter_gates]


@pytest.mark.timeout(600)
def test_a_gate_stays_with_the_dataset_when_nothing_uses_it(qtbot, tmp_path):
    folder = _dataset(tmp_path / "gated", gated=True)
    app = _open(qtbot, folder)
    before = _counted(app)
    _draw_gate(app)
    _settle(app)
    assert _names(app) == ["Gate 1"] == [g["name"] for g in _file(folder)["scatter_gates"]], "it is saved as it is drawn"
    assert _counted(app) == before
    drawn = _file(folder)["scatter_gates"][0]

    app._notebook.setCurrentByName("Home")
    radio = app._ctx.widgets.get("_cell_gating_use_scatter_gates_cb")
    radio.click()
    _settle(app)
    assert _file(folder)["use_scatter_gates"] is True and _counted(app) != before, "in use it changes which cells count"
    group = next(g for g in app._ctx.runtime.cell_gating.button_groups if radio in g.buttons())
    next(b for b in group.buttons() if b is not radio).click()
    _settle(app)
    block = _file(folder)
    assert "use_scatter_gates" not in block and block["scatter_gates"] == [drawn] and _counted(app) == before
    app.close()

    again = _open(qtbot, folder)
    assert again._ctx.state.cell_gating.scatter_gates == [drawn] and not again._ctx.state.cell_gating.use_scatter_gates
    assert _counted(again) == before
    again._notebook.setCurrentByName("Scatter Plot")
    _settle(again)
    assert _names(again) == ["Gate 1"], "building the Scatter Plot leaves it as it is"
    # Renamed and cleared from the Properties, each is the file's at once.
    from review.features.scatter.gating import rename_gate

    assert rename_gate(again._ctx, 0, "Left") and [g["name"] for g in _file(folder)["scatter_gates"]] == ["Left"]
    _properties(again)._on_clear_gates()
    assert "scatter_gates" not in _file(folder)


@pytest.mark.timeout(600)
def test_a_cutoff_set_to_the_starting_value_is_the_persons(qtbot, tmp_path):
    folder = _dataset(tmp_path / "gated", gated=True)
    app = _open(qtbot, folder)
    ctx, edits = app._ctx, app._ctx.runtime.cell_gating.thresh_frac_edits
    own = lambda c, ch: own_cutoff(c, ch)                           # noqa: E731
    assert [own(ctx, ch) for ch in ("gfp", "dapi", "mcherry")] == [None, None, 86.0]
    assert (float(edits["gfp"].text()), float(edits["dapi"].text())) == (50.0, 0.0)

    # Another channel's edit commits every box, and the boxes nobody touched stay as they are.
    def _type(ch, text):
        edits[ch].setFocus()
        edits[ch].selectAll()
        QTest.keyClicks(edits[ch], text)
        QTest.keyClick(edits[ch], Qt.Key_Return)
        _settle(app)

    edits["gfp"].setFocus()
    edits["gfp"].editingFinished.emit()                             # passed through with Tab
    _type("mcherry", "90")
    assert _file(folder)["thresh_frac_on"] == {"mcherry": 90.0} and own(ctx, "gfp") is None
    _type("gfp", "50")
    assert _file(folder)["thresh_frac_on"] == {"gfp": 50.0, "mcherry": 90.0} and own(ctx, "gfp") == 50.0
    # Enter alone, on the number that is there.
    edits["dapi"].setFocus()
    QTest.keyClick(edits["dapi"], Qt.Key_Return)
    _settle(app)
    assert _file(folder)["thresh_frac_on"] == {"dapi": 0.0, "gfp": 50.0, "mcherry": 90.0}
    assert _file(folder)["thresh_frac_on_set"] == ["dapi", "gfp"]
    app.close()

    again = _open(qtbot, folder)
    assert [own(again._ctx, ch) for ch in ("gfp", "dapi", "mcherry")] == [50.0, 0.0, 90.0]
    # A dataset opened after it has none, though its run wrote the nuclear channel's 0.
    plain = _dataset(tmp_path / "plain", gated=False)
    info = json.loads((plain / "pipeline_info.json").read_text())
    (plain / "pipeline_info.json").write_text(json.dumps(info | {"cell_gating": {"thresh_frac_on": {"dapi": 0.0}}}))
    again._load_path(plain)
    _settle(again)
    assert [own(again._ctx, ch) for ch in ("gfp", "dapi", "mcherry")] == [None] * 3
    assert again._ctx.state.cell_gating.own_cutoffs == set()
    # The ON threshold row of the plots is the same control: its number is the person's.
    from review.core.channel_state_controller import set_on_cutoff

    set_on_cutoff(again._ctx, 50.0, "gfp")
    _settle(again)
    assert own(again._ctx, "gfp") == 50.0 and _file(tmp_path / "plain")["thresh_frac_on"] == {"gfp": 50.0}
