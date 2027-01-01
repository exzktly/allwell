"""A batch export draws every group with the settings it was started with.

Real panels on real datasets, driven through the Run button over two groups, twice: once undisturbed, and once with
every setting a figure is drawn from changed as soon as the first figure is written. Every figure's text and every file
of the second run have to be the first's.

The change is made on a thread of its own, as the window's: the run's worker sees the values held for the run, so a
write it made itself would not be the user's.
"""
from __future__ import annotations

import dataclasses
import threading

import pytest

pytest.importorskip("PySide6")

from matplotlib.text import Text  # noqa: E402

from review.domain.batch_models import BarGroup, ReplicateSet  # noqa: E402
from review.domain.control_ref import ControlRef  # noqa: E402
from tests.test_batch_export_modes_run_off_the_gui_thread import _bar, _line, _response  # noqa: E402
from tests.test_batch_export_scatter_cell_file_uses_the_run_s_axes import shell  # noqa: E402, F401
from tests.test_nanowell_review_load import run_with_a_cell  # noqa: E402, F401  (module fixture)


def _texts(fig):
    return [t.get_text() for t in fig.findobj(Text) if t.get_text()]


def _change_everything(ctx, panel):
    """Every setting a figure is drawn from, as a user could set it in the window while the run draws."""
    plot, gating = ctx.state.plot, ctx.state.cell_gating
    other = ControlRef.for_well("B01")
    plot.use_sem = not plot.use_sem
    plot.use_fov_replicates = not plot.use_fov_replicates
    plot.bar_pool_replicates = not plot.bar_pool_replicates
    plot.fc_vs_control_on, plot.fc_control, plot.fc_control_mode = True, other, "single"
    plot.fc_vs_t0_on = not plot.fc_vs_t0_on
    panel._fc_vs_control_on, panel._fc_control, panel._fc_control_mode = True, other, "single"
    for channel in list(gating.thresh_frac_on):
        gating.thresh_frac_on[channel] += 5.0
        gating.fluor_gates[channel] = 1e9
    ctx.state.dataset.well_labels.update({well: "renamed" for well in ctx.state.dataset.well_paths})
    ctx.state.selection.selections = []
    if ctx.state.selection.variables is not None:
        ctx.state.selection.variables = type(ctx.state.selection.variables)()
    options = getattr(panel, "_scat", None)   # only the Scatter modes have display options of their own
    if options is not None:
        for field in ("xlog", "ylog", "agg_xlog", "agg_ylog", "density", "color_tp", "gates", "split_tp"):
            setattr(options, field, not getattr(options, field))
        options.layout = "separate"


def _run(qtbot, monkeypatch, panel, groups, out, change=None, *, at_least=2):
    """Press Run over *groups*, calling *change* from another thread once the first figure is written. Returns each
    figure's text and each file's bytes."""
    from review.features.batch_export import base_panel

    figures = []
    real = base_panel.save_export_figure

    def save(fig, *a, **k):
        figures.append(_texts(fig))
        result = real(fig, *a, **k)
        if len(figures) == 1 and change is not None:
            thread = threading.Thread(target=change)
            thread.start()
            thread.join()
        return result

    panel._groups = groups
    panel._out_dir_edit.setText(str(out))
    panel._out_dir_edit.editingFinished.emit()
    with monkeypatch.context() as patched:
        patched.setattr(base_panel, "save_export_figure", save)
        panel._run_btn.click()
        qtbot.waitUntil(lambda: panel._export_run is None, timeout=60000)
    assert len(figures) >= at_least, f"{len(figures)} figures: {panel._prog_lbl.text()}"
    return figures, {p.name: p.read_bytes() for p in sorted(out.iterdir()) if p.is_file()}


def _two_groups():
    return [BarGroup("One", members=[ReplicateSet("RepA", ["A01", "A02"])], solo_wells=["B01"]),
            BarGroup("Two", members=[ReplicateSet("RepB", ["A01", "A02"])], solo_wells=["B01"])]


def _same_as_undisturbed(qtbot, monkeypatch, tmp_path, ctx, build, groups=_two_groups):
    """The disturbed run's figures and files are the undisturbed run's. Returns the undisturbed run."""
    panel = build()
    qtbot.addWidget(panel)
    figures, files = _run(qtbot, monkeypatch, panel, groups(), tmp_path / "undisturbed")
    other = build()
    qtbot.addWidget(other)
    changed, changed_files = _run(qtbot, monkeypatch, other, groups(), tmp_path / "disturbed",
                                  lambda: _change_everything(ctx, other))
    assert changed == figures
    assert sorted(changed_files) == sorted(files)
    assert [name for name in files if changed_files[name] != files[name]] == []
    return figures, files


def _controlled(ctx, panel):
    """The fold change against A02, so a control that moved mid-run shows in the numbers."""
    control = ControlRef.for_well("A02")
    panel._fc_vs_control_on, panel._fc_control = True, control
    ctx.state.plot.fc_vs_control_on, ctx.state.plot.fc_control = True, control
    panel._cell_rows_cb.setChecked(True)
    return panel


def test_a_line_export(qtbot, shell, tmp_path, monkeypatch):  # noqa: F811
    _same_as_undisturbed(qtbot, monkeypatch, tmp_path, shell, lambda: _controlled(shell, _line(shell)))


def test_a_line_export_against_a_replicate_set(qtbot, shell, tmp_path, monkeypatch):  # noqa: F811
    """The control is a set outside the export's groups, which each group's scope has to carry in: by the name the run
    was started with, not the one the Control menu holds by then."""
    from domain.selections_format import make_selection

    def build():
        shell.state.selection.selections = [make_selection(
            name="DMSO", wells=["A02"], source="rep_set", used_names=set(), used_ids=set(), fallback_color_idx=0)]
        panel = _controlled(shell, _line(shell))
        panel._fc_control = ControlRef.for_replicate_set("DMSO")
        return panel

    figures, _files = _same_as_undisturbed(qtbot, monkeypatch, tmp_path, shell, build)
    assert any("DMSO" in text for text in figures[1]), figures[1]


def test_every_state_object_a_run_reads_is_held(shell):  # noqa: F811
    """One change to each of them, made as the window's: the run's view of it is what it was."""
    from review.features.batch_export._run_settings import copy_run_settings, run_settings_shown

    state = shell.state
    changes = [(state.plot, "use_sem", not state.plot.use_sem), (state.selection, "selected_wells", {"H12"}),
               (state.channel, "active_channel", "other"), (state.cell_gating, "use_scatter_gates",
                                                              not state.cell_gating.use_scatter_gates),
               (state.cell_sets, "highlight", "other"), (state.scatter, "apply_gates_to_points",
                                                         not state.scatter.apply_gates_to_points),
               (state.dataset, "well_labels", {"A01": "renamed"})]
    drawing = shell.runtime.scatter
    changes += [(drawing, "gate_draw_mode", True), (drawing, "gate_edit", "a drag")]
    before = [getattr(obj, name) for obj, name, _new in changes]
    held = copy_run_settings(shell)
    for obj, name, new in changes:
        setattr(obj, name, new)
    with run_settings_shown(held):
        assert [getattr(obj, name) for obj, name, _new in changes] == before
    assert [getattr(obj, name) for obj, name, _new in changes] == [new for _obj, _name, new in changes]


@pytest.mark.parametrize("display", ["bar", "beeswarm", "violin", "histogram"])
def test_a_bar_export(qtbot, shell, tmp_path, monkeypatch, display):  # noqa: F811
    def build():
        panel = _controlled(shell, _bar(shell))
        panel._bar.display = display
        return panel

    _same_as_undisturbed(qtbot, monkeypatch, tmp_path, shell, build)


def test_a_response_export(qtbot, shell, tmp_path, monkeypatch):  # noqa: F811
    def build():
        panel = _response(shell)
        shell.state.plot.fc_vs_control_on, shell.state.plot.fc_control = True, ControlRef.for_well("A02")
        panel._cell_rows_cb.setChecked(True)
        return panel

    _same_as_undisturbed(qtbot, monkeypatch, tmp_path, shell, build)


@pytest.mark.parametrize("split", [True, False], ids=["a figure per timepoint", "every timepoint in one"])
@pytest.mark.parametrize("mode", ["cells", "aggregate"])
def test_a_scatter_export(qtbot, shell, tmp_path, monkeypatch, mode, split):  # noqa: F811
    from review.features.batch_export import ScatterBatchExportPanel

    def build():
        panel = ScatterBatchExportPanel(shell, None, scatter_mode=mode, use_sidebar_groups=False)
        panel._scat = dataclasses.replace(panel._scat, split_tp=split)
        panel._cell_rows_cb.setChecked(True)
        return panel

    _same_as_undisturbed(qtbot, monkeypatch, tmp_path, shell, build)


def _named_twice(wells):
    return lambda: [BarGroup(name, solo_wells=list(wells)) for name in ("One", "Two")]


def test_a_nanowell_export(qtbot, run_with_a_cell, tmp_path, monkeypatch):  # noqa: F811
    from review.features.batch_export.nanowell_panel import NanowellBatchExportPanel
    from review.features.nanowell.subset_compute import Subset
    from tests._minimal_shell import load_dataset, minimal_shell

    ctx, window = minimal_shell(qtbot)
    window._ctx, window._app_state, window._features = ctx, ctx.state, ctx.features
    load_dataset(ctx, run_with_a_cell)
    ctx.state.feature_slice("nanowell").subset = Subset()

    def build():
        panel = NanowellBatchExportPanel(ctx, window)
        for box, key in zip(panel._metric_list.boxes(), panel._metric_list.keys(), strict=True):
            box.setChecked(key == "n")
        panel._threshold_edits["n"].setText("2")
        panel._threshold_edits["n"].editingFinished.emit()
        return panel

    _same_as_undisturbed(qtbot, monkeypatch, tmp_path, ctx, build, _named_twice(["A01"]))


def test_a_side_views_export(qtbot, tmp_path, monkeypatch):
    pytest.importorskip("tifffile")
    from tests.test_batch_export_side_views_mode import _open

    panel, ctx, _out = _open(qtbot, tmp_path / "ds")

    from review.features.batch_export import tab_view

    _same_as_undisturbed(qtbot, monkeypatch, tmp_path, ctx,
                         lambda: tab_view._build_mode_panel(ctx, "side_views", ctx.window), _named_twice(["A01"]))


def _said(qtbot, panel, out, monkeypatch):
    """The run's closing message and its status line."""
    statuses = []
    monkeypatch.setattr(type(panel._ctx.notify), "set_status", lambda _self, text: statuses.append(text))
    _run(qtbot, monkeypatch, panel, _two_groups(), out, at_least=0)
    return panel._prog_lbl.text(), statuses[-1]


MODES = {"line": _line, "bar": _bar, "response": _response}


def _with_control(ctx, panel, control, *, on=True, mode="single", control_map=None):
    mapping = control_map or {}
    panel._fc_vs_control_on, panel._fc_control = on, control
    panel._fc_control_mode, panel._fc_control_map = mode, dict(mapping)
    plot = ctx.state.plot
    plot.fc_vs_control_on, plot.fc_control = on, control
    plot.fc_control_mode, plot.fc_control_map = mode, dict(mapping)


@pytest.mark.parametrize("mode", list(MODES))
def test_a_control_no_loaded_well_answers_to_is_said(qtbot, shell, tmp_path, monkeypatch, mode):  # noqa: F811
    panel = MODES[mode](shell)
    qtbot.addWidget(panel)
    _with_control(shell, panel, ControlRef.for_well("H12"))
    closing, status = _said(qtbot, panel, tmp_path / "out", monkeypatch)
    assert closing.endswith(" · control not found for 2 group(s)"), closing
    assert "One: control not found (H12) (and 1 more — see the log)" in status, status


def test_the_response_mode_looks_for_the_response_tab_s_control(qtbot, shell, tmp_path, monkeypatch):  # noqa: F811
    """The mode has no Control row of its own: the one set on the tab after the mode was opened is the run's."""
    panel = _response(shell)
    qtbot.addWidget(panel)
    shell.state.plot.fc_vs_control_on, shell.state.plot.fc_control = True, ControlRef.for_well("H12")
    closing, _status = _said(qtbot, panel, tmp_path / "out", monkeypatch)
    assert closing.endswith(" · control not found for 2 group(s)"), closing


@pytest.mark.parametrize("control, on", [(ControlRef.for_well("A02"), True), (ControlRef.for_well("H12"), False),
                                         (None, True)], ids=["loaded", "fold change off", "none picked"])
def test_nothing_is_said_of_a_control_that_is_not_missing(qtbot, shell, tmp_path, monkeypatch, control, on):  # noqa: F811
    panel = _line(shell)
    qtbot.addWidget(panel)
    _with_control(shell, panel, control, on=on)
    closing, status = _said(qtbot, panel, tmp_path / "out", monkeypatch)
    assert "control not found" not in closing + status, (closing, status)


@pytest.mark.parametrize("key", ["RepA", "A01"], ids=["a set's own", "a member well's own"])
def test_a_per_sample_control_is_looked_for_in_its_own_group(qtbot, shell, tmp_path, monkeypatch, key):  # noqa: F811
    """RepA is in the first group only; A01 is a well of both groups' sets. The single control left over from the other
    mode is not the group's control."""
    panel = _line(shell)
    qtbot.addWidget(panel)
    _with_control(shell, panel, ControlRef.for_well("G11"), mode="per_sample",
                  control_map={key: ControlRef.for_well("H12")})
    closing, status = _said(qtbot, panel, tmp_path / "out", monkeypatch)
    count = 1 if key == "RepA" else 2
    assert closing.endswith(f" · control not found for {count} group(s)"), closing
    assert "control not found (H12)" in status and "G11" not in status, status


def test_a_run_with_an_error_says_the_missing_control_too(qtbot, shell, tmp_path, monkeypatch):  # noqa: F811
    from review.features.batch_export import base_panel

    def refuse(*_a, **_k):
        raise OSError("disk full")

    panel = _line(shell)
    qtbot.addWidget(panel)
    _with_control(shell, panel, ControlRef.for_well("H12"))
    monkeypatch.setattr(base_panel, "save_export_figure", refuse)
    panel._groups = _two_groups()
    panel._out_dir_edit.setText(str(tmp_path / "out"))
    panel._out_dir_edit.editingFinished.emit()
    panel._run_btn.click()
    qtbot.waitUntil(lambda: panel._export_run is None, timeout=60000)
    said = panel._prog_lbl.text()
    assert "error(s)" in said and "control not found for 2 group(s). See log." in said, said
