"""A batch export's figures and files keep the Channel and Property the run was started with.

Real panels on a minimal shell holding the mini dataset, driven through the Run button over two groups. The Channel and
Property menus (X, for Scatter) are changed as soon as the first figure is written, and the second group's figure and
files still have to be the first's column, by name and by value.
"""
from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from review.domain.batch_models import BarGroup, ReplicateSet  # noqa: E402
from tests.test_batch_export_modes_run_off_the_gui_thread import _bar, _line, _response  # noqa: E402
from tests.test_batch_export_scatter_cell_file_uses_the_run_s_axes import _read, shell  # noqa: E402, F401

#: The mode's builder and its Channel and Property menus.
MODES = {
    "line": (_line, "_line_channel_cb", "_line_channel_cb_metric"),
    "bar": (_bar, "_bar_channel_cb", "_bar_channel_cb_metric"),
    "response": (_response, "_response_channel_cb", "_response_channel_cb_metric"),
}


def _choose(combo, text):
    index = next(i for i in range(combo.count()) if combo.itemText(i) == text)
    combo.setCurrentIndex(index)


def _words(fig):
    titles = [fig._suptitle.get_text()] if fig._suptitle is not None else []
    return titles + [t for ax in fig.axes for t in (ax.get_title(), ax.get_ylabel(), ax.get_xlabel())]


def _run(qtbot, monkeypatch, panel, out_dir, change):
    """Press Run over two groups, calling *change* once the first figure is written. Returns each figure's words."""
    from review.features.batch_export import base_panel

    figures = []
    real = base_panel.save_export_figure

    def save(fig, *a, **k):
        figures.append(_words(fig))
        result = real(fig, *a, **k)
        if len(figures) == 1:
            change()
        return result

    monkeypatch.setattr(base_panel, "save_export_figure", save)
    panel._groups = [BarGroup("One", members=[ReplicateSet("RepA", ["A01", "A02"])], solo_wells=["B01"]),
                     BarGroup("Two", members=[ReplicateSet("RepB", ["A01", "A02"])], solo_wells=["B01"])]
    panel._out_dir_edit.setText(str(out_dir))
    panel._out_dir_edit.editingFinished.emit()
    panel._run_btn.click()
    qtbot.waitUntil(lambda: panel._export_run is None, timeout=60000)
    assert len(figures) == 2, f"{len(figures)} figures: {panel._prog_lbl.text()}"
    return figures


@pytest.mark.parametrize("mode", list(MODES))
def test_a_menu_changed_during_a_run_renames_nothing(qtbot, shell, tmp_path, monkeypatch, mode):
    ctx = shell
    build, channel_attr, metric_attr = MODES[mode]
    panel = build(ctx)
    qtbot.addWidget(panel)
    panel._cell_rows_cb.setChecked(True)
    channel_cb, metric_cb = getattr(panel, channel_attr), getattr(panel, metric_attr)
    _choose(channel_cb, "GFP")
    out = tmp_path / "out"
    # mCherry's cutoff was never set, so a title that looked at its column would drop "(above threshold)".
    del ctx.state.cell_gating.thresh_frac_on["mcherry"]
    ctx.state.cell_gating.starting_cutoffs = False

    def change():
        _choose(channel_cb, "MCHERRY")
        if mode != "response":   # its title takes only the column from the menus; a Total column hides the cutoff case
            _choose(metric_cb, "Total Intensity")

    first, second = _run(qtbot, monkeypatch, panel, out, change)

    assert panel._picks[channel_attr].channel == "mcherry"
    assert [t.replace("Two", "One") for t in second] == first
    said = " | ".join(second)
    assert "GFP Mean Intensity (above threshold)" in said and "MCHERRY" not in said and "Total" not in said, said
    # Both groups hold the same wells, so the second's files are the first's with its names: header and every value.
    files = sorted(out.glob("*.csv"))
    ones, twos = [p for p in files if "One" in p.name], [p for p in files if "Two" in p.name]
    assert len(ones) == len(twos) == 2, [p.name for p in files]
    for one, two in zip(ones, twos):
        assert two.read_text().replace("Two", "One").replace("RepB", "RepA") == one.read_text(), two.name


@pytest.mark.parametrize("mode", ["cells", "aggregate"])
def test_a_scatter_axis_changed_during_a_run_moves_neither_the_figure_nor_the_per_cell_file(qtbot, shell, tmp_path,
                                                                                            monkeypatch, mode):
    from review.features.batch_export import ScatterBatchExportPanel

    panel = ScatterBatchExportPanel(shell, None, scatter_mode=mode, use_sidebar_groups=False)
    qtbot.addWidget(panel)
    x_attr = panel._axis_attrs[0]
    _choose(getattr(panel, x_attr), "GFP")
    panel._cell_rows_cb.setChecked(True)
    for box, key in zip(panel._tp_lb.boxes(), panel._tp_lb.keys(), strict=True):
        box.setChecked(key == "0.0")
    out = tmp_path / "out"

    first, second = _run(qtbot, monkeypatch, panel, out, lambda: _choose(getattr(panel, x_attr), "MCHERRY"))

    assert panel._picks[x_attr].channel == "mcherry"
    assert [t.replace("Two", "One") for t in second] == first
    (cells,) = out.glob("*Two*_cells.csv")
    notes, _rows = _read(cells)
    axis = next(line for line in notes if line.startswith(("# axes:", "# x axis:")))
    assert "gfp_mean_intensity" in axis and "x=mcherry" not in axis and "from mcherry" not in axis, axis


def test_the_line_title_names_the_control_the_run_was_started_with(qtbot, shell):
    """The Control menu stays live too: the title takes the control of the request the numbers are divided by."""
    from review.features.batch_export._run import ExportColumn, read_line_request

    ctx = shell
    panel = _line(ctx)
    qtbot.addWidget(panel)
    panel._groups = [BarGroup("One", members=[], solo_wells=["A01", "B01"])]
    panel._fc_vs_control_on, panel._fc_control = True, _control("A01")
    request = read_line_request(panel)
    panel._fc_control = _control("B01")
    assert request.column == ExportColumn(channel="gfp", metric="mean_intensity", val_col="gfp_mean_intensity")

    with panel._app_group_scope(panel._groups[0]), panel._app_val_col_scope(request.val_col):
        fig = panel._render_group_figure(panel._groups[0], request.threshold, request.use_sem, request.band_lbl,
                                         column=request.column, fc_state=request.fc_state)

    title = fig.axes[0].get_title()
    assert "A01" in title and "B01" not in title, title


def _control(well):
    from review.domain.fold_change import ControlRef

    return ControlRef("well", well)
