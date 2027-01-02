"""A batch export draws every group with the settings it was started with; which cells are counted stays the window's.

Real panels on real datasets, driven through the Run button over two groups, twice: once undisturbed, and once with
every setting a figure is drawn from changed as soon as the first figure is written. Every figure's text and every file
of the second run have to be the first's.

The change is made on a thread of its own, as the window's: the run's worker sees the values held for the run, so a
write it made itself would not be the user's.
"""
from __future__ import annotations

import contextlib
import dataclasses
import threading

import pytest

pytest.importorskip("PySide6")

from matplotlib.text import Text  # noqa: E402

from review.data import data_loading, narrow_rows  # noqa: E402
from review.domain.batch_models import BarGroup, ReplicateSet  # noqa: E402
from review.domain import thread_scoped  # noqa: E402
from review.domain.control_ref import ControlRef  # noqa: E402
from tests.test_batch_export_modes_run_off_the_gui_thread import _bar, _line, _response  # noqa: E402
from tests.test_batch_export_scatter_cell_file_uses_the_run_s_axes import shell  # noqa: E402, F401
from tests.test_nanowell_review_load import run_with_a_cell  # noqa: E402, F401  (module fixture)


@pytest.fixture(autouse=True)
def _on_a_worker_thread(monkeypatch):
    """Runs go off the window's thread, as in the app; the rest of the suite runs them inline."""
    monkeypatch.delenv("ALLWELL_EXPORT_INLINE", raising=False)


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
    response = ctx.state.feature_slice("response")
    if response is not None:
        response.x_variable_id, response.series_variable_ids = "line", ["dose"]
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


@pytest.mark.parametrize("series", [False, True], ids=["grouped", "grouped and split"])
def test_a_response_export_under_a_group_by(qtbot, shell, tmp_path, monkeypatch, series):  # noqa: F811
    """*Group by* crosses the Response tab's X variable, read off the tab: the one it held at the start of the run."""
    from review.domain import sample_variables as sv

    def build():
        panel = _response(shell)
        (dose,) = shell.state.selection.variables.variables
        line = sv.Variable(id="line", name="Line", kind=sv.TEXT,
                           values=(sv.VariableValue("l0", "HeLa", None), sv.VariableValue("l1", "U2OS", None)))
        shell.state.selection.variables = sv.VariableSet(
            variables=(dose, line),
            assignments={**shell.state.selection.variables.assignments,
                         "line": {"A01": "l0", "A02": "l0", "B01": "l1"}})
        shell.state.plot.group_by_variable = "line"
        tab = shell.state.feature_slice("response")
        tab.x_variable_id, tab.series_variable_ids = "dose", ["line"] if series else []
        panel._reconcile_variables()
        panel._cell_rows_cb.setChecked(True)
        return panel

    _figures, files = _same_as_undisturbed(qtbot, monkeypatch, tmp_path, shell, build)
    tables = [data for name, data in files.items() if name == "response_Two.csv"]
    assert any(b"HeLa" in data for data in tables), tables


# ── which cells are counted is the window's, all through a run ──────────────

#: The change made while the run draws, by the name the run says it under.
def _leave_out_saved_cells(ctx):
    ctx.state.cell_sets.exclude = "bad"


def _choose_other_fields(ctx):
    ctx.state.cell_gating.fov_selection = {"99"}


def _gate_harder(ctx):
    ctx.state.cell_gating.applied_gating = _gating(1e9)


def _gating(floor):
    return {"fluor_gates": {"mcherry": floor}, "use_scatter": False, "gating_gates": [], "use_thresh": False,
            "thresh_gates": [], "ratios": None}


CHANGES = {"saved cells left out": _leave_out_saved_cells, "chosen fields": _choose_other_fields,
           "gating": _gate_harder}
_VERDICTS = ("Included", "FOV_Pass", "Saved_Cells_Pass")


def _scatter(mode):
    def build(ctx):
        from review.features.batch_export import ScatterBatchExportPanel

        return ScatterBatchExportPanel(ctx, None, scatter_mode=mode, use_sidebar_groups=False)

    return build


COUNTING = {"line": _line, "bar": _bar, "response": _response, "cells": _scatter("cells"),
            "aggregate": _scatter("aggregate")}


def _verdicts(ctx):
    """Each well's verdict columns as the window holds them."""
    frames = {well: data_loading.get_rows(ctx, well) for well in sorted(ctx.state.dataset.well_paths)}
    return {well: {name: list(frame[name]) for name in _VERDICTS if name in frame.columns}
            for well, frame in frames.items()}


def _saved_set(ctx, name, rows):
    from domain.image_identity import CellKey
    from review.domain.cell_set import CellSet

    cells = frozenset(CellKey.from_row({"fov": row.fov, "timepoint": row.timepoint, "nucleus_id": row.nucleus_id},
                                       well="A01").as_tuple() for row in rows.itertuples())
    saved = CellSet(name=name, cells=cells)
    ctx.state.cell_sets.sets = [saved]
    return saved


def _a_saved_set(ctx):
    rows = data_loading.get_rows(ctx, "A01")
    assert _saved_set(ctx, "bad", rows).cells
    ctx.state.cell_gating.applied_gating = _gating(0.0)
    ctx.state.dataset.cache.clear()


@pytest.mark.parametrize("what", list(CHANGES))
@pytest.mark.parametrize("mode", list(COUNTING))
def test_a_well_read_during_a_run_is_counted_as_the_window_counts_it(
        qtbot, shell, tmp_path, monkeypatch, mode, what):  # noqa: F811
    """The rows a run reads go into the cache the window draws from, so their verdicts are the ones in force now. The
    run says the cells counted changed, in its closing message and in the manifest of what it wrote."""
    import json

    _a_saved_set(shell)
    panel = COUNTING[mode](shell)
    qtbot.addWidget(panel)
    from review.features.batch_export._run import ExportRun

    start = ExportRun.start

    def change_then_start(run):
        # The window's change, once the run has taken its settings and before it reads a well.
        from review.core.selection_controller import invalidate_stats_cache

        shell.state.dataset.cache.clear()
        invalidate_stats_cache(shell)
        CHANGES[what](shell)
        start(run)

    judged = []
    project = data_loading.run_projectors

    def judge(ctx, label):
        judged.append(label)
        project(ctx, label)

    monkeypatch.setattr(ExportRun, "start", change_then_start)
    monkeypatch.setattr(data_loading, "run_projectors", judge)
    monkeypatch.setattr(narrow_rows, "run_projectors", judge)
    # Groups of wells of their own, so that each has its own to read.
    groups = [BarGroup("One", solo_wells=["B01"]), BarGroup("Two", solo_wells=["A01", "A02"])]
    _run(qtbot, monkeypatch, panel, groups, tmp_path / "out", at_least=0)
    assert judged, "the run read no well, so nothing was measured"
    window = _verdicts(shell)
    shell.state.dataset.cache.clear()
    assert window == _verdicts(shell)
    said = panel._prog_lbl.text()
    assert said.endswith(f" · the cells counted changed while it ran ({what})"), said
    manifest = tmp_path / "out" / "batch_export_manifest.json"
    # A change that leaves every group without a cell writes nothing, so there is no record to say it in.
    assert manifest.is_file() != said.startswith("Exported 0 group(s)"), said
    if manifest.is_file():
        assert json.loads(manifest.read_text())["cells_counted_changed_during_run"] == [what]


def test_a_narrow_read_takes_the_columns_the_window_s_verdicts_need(shell):  # noqa: F811
    """The read is narrowed to what the projectors declare, and they judge by the window's settings: a run holding a
    gating of its own must not leave out a column the window's gating cuts on."""
    shell.state.cell_gating.applied_gating = _gating(1.0)
    with thread_scoped.scoped(shell.state.cell_gating, applied_gating=None):
        assert "mcherry_mean_intensity" in narrow_rows.verdict_columns(shell, "A01")


def test_every_limit_on_the_cells_counted_is_compared(shell):  # noqa: F811
    from review.features.batch_export._run_settings import cells_counted, cells_counted_changes

    _a_saved_set(shell)
    at_start = cells_counted(shell)
    assert cells_counted_changes(shell, at_start) == []
    for change in CHANGES.values():
        change(shell)
    qc = shell.state.qc.params
    shell.state.qc.params = dataclasses.replace(qc, enabled=not qc.enabled)
    shell.state.dataset.field_exclusions = {("A01", "1", "0"): {"reason": "out of focus"}}
    shell.state.dataset.crop_region = "another"
    shell.runtime.review.included_overrides = {("A01", "1", "0", "1"): "0"}
    assert cells_counted_changes(shell, at_start) == [
        "saved cells left out", "chosen fields", "gating", "QC limits", "excluded fields", "crop",
        "cells excluded by hand"]


@pytest.mark.parametrize("edit, name", [
    (lambda ctx: ctx.runtime.review.included_overrides.update({("A01", "1", "0", "1"): "0"}), "cells excluded by hand"),
    (lambda ctx: ctx.state.dataset.field_exclusions.update({("A01", "1", "0"): {"reason": "blur"}}), "excluded fields"),
    (lambda ctx: ctx.state.dataset.crop_scope_wells.add("A02"), "crop"),
    (lambda ctx: ctx.state.dataset.crop_scope_fovs.add("2"), "crop"),
    (lambda ctx: ctx.state.dataset.crop_scope_tps.add("24"), "crop"),
], ids=["by hand", "fields", "the crop's wells", "the crop's fields", "the crop's timepoints"])
def test_a_limit_edited_in_place_is_a_change(shell, edit, name):  # noqa: F811
    """The window edits these objects rather than replacing them, so what a run starts from must be a copy."""
    from review.features.batch_export._run_settings import cells_counted, cells_counted_changes

    shell.runtime.review.included_overrides = {}
    dataset = shell.state.dataset
    dataset.crop_scope_wells, dataset.crop_scope_fovs, dataset.crop_scope_tps = {"A01"}, {"1"}, {"0"}
    at_start = cells_counted(shell)
    edit(shell)
    assert cells_counted_changes(shell, at_start) == [name]


def test_qc_limits_first_read_during_a_run_are_not_a_change(shell):  # noqa: F811
    from review.domain.qc_params import get_qc_params
    from review.features.batch_export._run_settings import cells_counted, cells_counted_changes

    shell.state.qc.params = None
    at_start = cells_counted(shell)
    get_qc_params(shell)
    assert cells_counted_changes(shell, at_start) == []


def test_an_undisturbed_run_says_nothing_of_the_cells_counted(qtbot, shell, tmp_path, monkeypatch):  # noqa: F811
    import json

    panel = _line(shell)
    qtbot.addWidget(panel)
    closing, status = _said(qtbot, panel, tmp_path / "out", monkeypatch)
    assert "cells counted" not in closing + status
    assert "cells_counted_changed_during_run" not in json.loads(
        (tmp_path / "out" / "batch_export_manifest.json").read_text())


def test_saved_cell_sets_are_held_without_copying_their_cells(shell):  # noqa: F811
    from review.features.batch_export._run_settings import copy_run_settings, run_settings_shown

    saved = _saved_set(shell, "big", data_loading.get_rows(shell, "A01"))
    held = copy_run_settings(shell)
    shell.state.cell_sets.sets.clear()
    with run_settings_shown(held):
        (seen,) = shell.state.cell_sets.sets
    assert seen is saved


def test_the_run_lets_go_of_its_settings(qtbot, shell, tmp_path, monkeypatch):  # noqa: F811
    panel = _line(shell)
    qtbot.addWidget(panel)
    _run(qtbot, monkeypatch, panel, _two_groups(), tmp_path / "out")
    assert [panel._run_settings_held, panel._run_control, panel._run_cells_at_start] == [None, None, None]


def test_a_solo_well_s_own_control_is_looked_for(qtbot, shell, tmp_path, monkeypatch):  # noqa: F811
    """B01 is in no set of either group, only a solo well of both."""
    panel = _line(shell)
    qtbot.addWidget(panel)
    _with_control(shell, panel, None, mode="per_sample", control_map={"B01": ControlRef.for_well("H12")})
    closing, _status = _said(qtbot, panel, tmp_path / "out", monkeypatch)
    assert closing.endswith(" · control not found for 2 group(s)"), closing


def _named_twice(wells):
    return lambda: [BarGroup(name, solo_wells=list(wells)) for name in ("One", "Two")]


def _nanowell(qtbot, run_with_a_cell):  # noqa: F811
    """The context of a nanowell run, and what builds its panel."""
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

    return ctx, build


def test_a_nanowell_export(qtbot, run_with_a_cell, tmp_path, monkeypatch):  # noqa: F811
    ctx, build = _nanowell(qtbot, run_with_a_cell)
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


# ── what the worker reads off the window ────────────────────────────────────

def _live_reads(monkeypatch, ctx) -> set[str]:
    """Record every field of a state object that a thread other than the window's reads as the window has it: not
    from the values held for a run, and not for a verdict (``thread_scoped.live_state``, live by design)."""
    seen: set[str] = set()
    judging = threading.local()
    live_state = thread_scoped.live_state

    @contextlib.contextmanager
    def flagged():
        before = getattr(judging, "on", False)
        judging.on = True
        try:
            with live_state():
                yield
        finally:
            judging.on = before

    monkeypatch.setattr(thread_scoped, "live_state", flagged)
    named = {name: obj for name, obj in vars(ctx.state).items() if dataclasses.is_dataclass(obj)}
    for name, obj in named.items():
        cls = type(obj)
        real = cls.__getattribute__
        watched = frozenset(f.name for f in dataclasses.fields(obj))

        def read(self, attr, real=real, watched=watched, owner=obj, name=name):
            if (self is owner and attr in watched and threading.current_thread() is not threading.main_thread()
                    and not getattr(judging, "on", False) and not thread_scoped.lookup(self, attr)[0]):
                seen.add(f"{name}.{attr}")
            return real(self, attr)

        monkeypatch.setattr(cls, "__getattribute__", read)
    return seen


#: What a run may read as the window has it, each with why.
_MAY_STAY_LIVE = {
    # The open dataset's own record. Opening another one cancels the run.
    **dict.fromkeys(("dataset.acquisition_record", "dataset.data_dir", "dataset.fov_integrity", "dataset.fov_tp_extractor",
                     "dataset.in_dir", "dataset.measured_timepoints_cache", "dataset.pipeline_info",
                     "dataset.well_paths"), "the loaded dataset"),
    "dataset.cache": "the rows the window and the run share",
    "dataset.read_listener": "where the load's status line is told of a read",
    "dataset.rows_version": "a counter of edits, which keys what is memoised",
    "stats_cache.populations": "read once, to build the run's own store over it",
    # Which cells are counted stays the window's, and the run says when it changed (``cells_counted``).
    **dict.fromkeys(("qc.params", "dataset.crop_region", "dataset.field_exclusions"), "which cells are counted"),
    # Filled by the run, or once for the dataset: no one's choice.
    "nanowell.data": "the nanowell table read off disk",
    "nanowell.loaded_for": "which dataset and baseline that table is of",
    "review_image.source_planes": "which planes the dataset's files hold, asked once",
}


@pytest.mark.parametrize("mode", list(COUNTING))
def test_a_run_reads_no_setting_off_the_window(qtbot, shell, tmp_path, monkeypatch, mode):  # noqa: F811
    panel = _controlled(shell, COUNTING[mode](shell))
    qtbot.addWidget(panel)
    shell.state.dataset.cache.clear()
    seen = _live_reads(monkeypatch, shell)
    _run(qtbot, monkeypatch, panel, _two_groups(), tmp_path / "out", at_least=1)
    assert seen <= set(_MAY_STAY_LIVE), sorted(seen - set(_MAY_STAY_LIVE))


def test_a_nanowell_run_reads_no_setting_off_the_window(qtbot, run_with_a_cell, tmp_path, monkeypatch):  # noqa: F811
    ctx, build = _nanowell(qtbot, run_with_a_cell)
    panel = build()
    qtbot.addWidget(panel)
    seen = _live_reads(monkeypatch, ctx)
    _run(qtbot, monkeypatch, panel, _named_twice(["A01"])(), tmp_path / "out")
    assert seen <= set(_MAY_STAY_LIVE), sorted(seen - set(_MAY_STAY_LIVE))


def test_a_side_views_run_reads_no_setting_off_the_window(qtbot, tmp_path, monkeypatch):
    pytest.importorskip("tifffile")
    from review.features.batch_export import tab_view
    from tests.test_batch_export_side_views_mode import _open

    _panel, ctx, _out = _open(qtbot, tmp_path / "ds")
    panel = tab_view._build_mode_panel(ctx, "side_views", ctx.window)
    qtbot.addWidget(panel)
    seen = _live_reads(monkeypatch, ctx)
    _run(qtbot, monkeypatch, panel, _named_twice(["A01"])(), tmp_path / "out")
    assert seen <= set(_MAY_STAY_LIVE), sorted(seen - set(_MAY_STAY_LIVE))


# ── changes seen as the run goes ────────────────────────────────────────────

def _run_with(qtbot, monkeypatch, panel, out, after: dict, groups=None):
    """Run three groups of their own wells, calling ``after[k]`` once figure *k* is written. Returns the closing
    message, the status line and the manifest's list (``[]`` for none)."""
    import json

    from review.features.batch_export import base_panel

    statuses, drawn = [], []
    monkeypatch.setattr(type(panel._ctx.notify), "set_status", lambda _self, text: statuses.append(text))
    real = base_panel.save_export_figure

    def save(fig, *a, **k):
        result = real(fig, *a, **k)
        drawn.append(_texts(fig))
        if (change := after.get(len(drawn))) is not None:       # the window's, so made on a thread of its own
            thread = threading.Thread(target=change)
            thread.start()
            thread.join()
        return result

    monkeypatch.setattr(base_panel, "save_export_figure", save)
    panel._groups = groups or [BarGroup(name, solo_wells=[well])
                               for name, well in (("One", "B01"), ("Two", "A01"), ("Three", "A02"))]
    panel._out_dir_edit.setText(str(out))
    panel._out_dir_edit.editingFinished.emit()
    panel._run_btn.click()
    qtbot.waitUntil(lambda: panel._export_run is None, timeout=60000)
    monkeypatch.setattr(base_panel, "save_export_figure", real)
    manifest = out / "batch_export_manifest.json"
    listed = json.loads(manifest.read_text()).get("cells_counted_changed_during_run", []) if manifest.is_file() else []
    return panel._prog_lbl.text(), statuses[-1], listed


def _hand(shell):  # noqa: F811
    if shell.runtime.review.included_overrides is None:
        shell.runtime.review.included_overrides = {}
    return shell.runtime.review.included_overrides


def _exclude_by_hand(shell):  # noqa: F811
    _hand(shell)[("A01", "1", "0", "1")] = "0"


@pytest.mark.parametrize("change, undo, name", [
    (lambda ctx: setattr(ctx.state.cell_sets, "exclude", "bad"), lambda ctx: setattr(ctx.state.cell_sets, "exclude", None),
     "saved cells left out"),
    (_exclude_by_hand, lambda ctx: _hand(ctx).clear(), "cells excluded by hand"),
    (_exclude_by_hand, None, "cells excluded by hand"),
    (lambda ctx: setattr(ctx.state.dataset, "crop_scope_wells", {"A01"}), None, "crop"),
], ids=["a set, undone", "by hand, undone", "by hand", "the crop's wells"])
def test_a_change_is_said_though_it_is_undone_before_the_run_ends(
        qtbot, shell, tmp_path, monkeypatch, change, undo, name):  # noqa: F811
    _a_saved_set(shell)
    panel = _line(shell)
    qtbot.addWidget(panel)
    after = {1: lambda: change(shell)}
    if undo is not None:
        after[2] = lambda: undo(shell)
    closing, status, listed = _run_with(qtbot, monkeypatch, panel, tmp_path / "out", after)
    said = f" · the cells counted changed while it ran ({name})"
    assert closing.endswith(said) and status.endswith(said) and listed == [name], (closing, status, listed)
    # The next run of the same panel starts with nothing to say.
    closing, status, listed = _run_with(qtbot, monkeypatch, panel, tmp_path / "again", {})
    assert "cells counted" not in closing + status and listed == [], (closing, status, listed)


def test_the_status_line_says_it_when_a_group_has_no_data(qtbot, shell, tmp_path, monkeypatch):  # noqa: F811
    _a_saved_set(shell)
    shell.state.cell_sets.exclude = "bad"               # every cell of A01, from the start
    panel = _line(shell)
    qtbot.addWidget(panel)
    groups = [BarGroup("One", solo_wells=["B01"]), BarGroup("Nothing", solo_wells=["A01"])]
    closing, status, _listed = _run_with(qtbot, monkeypatch, panel, tmp_path / "out",
                                         {1: lambda: _exclude_by_hand(shell)}, groups)
    assert "with no data" in closing and "had no data" in status, (closing, status)
    assert status.endswith(" · the cells counted changed while it ran (cells excluded by hand)"), status


def test_a_change_made_after_the_last_figure_is_said(qtbot, shell, tmp_path, monkeypatch):  # noqa: F811
    """While the deck is built, before anything is committed."""
    panel = _line(shell)
    qtbot.addWidget(panel)
    real = panel._new_destination_spool

    def spool_whose_deck_takes_time():
        spool = real()
        write = spool.write_deck

        def write_deck(staging):
            _exclude_by_hand(shell)
            return write(staging)

        monkeypatch.setattr(spool, "write_deck", write_deck)
        return spool

    monkeypatch.setattr(panel, "_new_destination_spool", spool_whose_deck_takes_time)
    closing, _status, listed = _run_with(qtbot, monkeypatch, panel, tmp_path / "out", {})
    assert listed == ["cells excluded by hand"] and "(cells excluded by hand)" in closing, (closing, listed)


def test_a_change_after_the_manifest_is_written_is_in_neither(qtbot, shell, tmp_path, monkeypatch):  # noqa: F811
    from review.features.batch_export import _run_mixin

    commit = _run_mixin.commit_staged_export

    def commit_then_exclude(*a, **k):
        commit(*a, **k)
        _exclude_by_hand(shell)

    monkeypatch.setattr(_run_mixin, "commit_staged_export", commit_then_exclude)
    panel = _line(shell)
    qtbot.addWidget(panel)
    closing, status, listed = _run_with(qtbot, monkeypatch, panel, tmp_path / "out", {})
    assert _hand(shell), "the change was not made"
    assert "cells counted" not in closing + status and listed == [], (closing, status, listed)


@pytest.mark.parametrize("mode", list(COUNTING))
def test_reading_a_well_again_is_not_a_change(qtbot, shell, tmp_path, monkeypatch, mode):  # noqa: F811
    from review.core.selection_controller import invalidate_stats_cache

    def drop():
        shell.state.dataset.cache.clear()
        invalidate_stats_cache(shell)

    panel = COUNTING[mode](shell)
    qtbot.addWidget(panel)
    drop()
    closing, status, listed = _run_with(qtbot, monkeypatch, panel, tmp_path / "out", {1: drop, 2: drop})
    assert "cells counted" not in closing + status and listed == [], (closing, status, listed)


def test_the_projectors_of_a_run_are_given_the_run_s_own_store(qtbot, shell, tmp_path, monkeypatch):  # noqa: F811
    """They judge by the window's settings, and still remember what they count in the store of the run alone."""
    from review.data.population_store import RunPopulationStore

    panel = _scatter("cells")(shell)
    qtbot.addWidget(panel)
    seen = []
    real = data_loading.iter_cache_projectors

    def record(ctx, _label):
        if threading.current_thread() is not threading.main_thread():
            seen.append(type(ctx.state.stats_cache.populations))

    monkeypatch.setattr(data_loading, "iter_cache_projectors", lambda: [*real(), record])
    shell.state.dataset.cache.clear()
    _run_with(qtbot, monkeypatch, panel, tmp_path / "out", {})
    assert seen and set(seen) == {RunPopulationStore}, seen


def test_the_window_s_notice_is_not_drawn_on_an_exported_figure(qtbot, shell, tmp_path, monkeypatch):  # noqa: F811
    """A redraw of the window's bar plot between a figure's collection and its drawing writes the notice the draw
    reads."""
    from review.features.barplot import _decorate

    record = _decorate._record
    written = []

    def record_then_redraw(ctx, notice):
        record(ctx, notice)
        thread = threading.Thread(target=lambda: setattr(ctx.state.feature_slice("bar"), "split_notice", "WINDOW NOTICE"))
        thread.start()
        thread.join()
        written.append(notice)

    monkeypatch.setattr(_decorate, "_record", record_then_redraw)
    panel = _bar(shell)
    qtbot.addWidget(panel)
    figures, _files = _run(qtbot, monkeypatch, panel, _two_groups(), tmp_path / "out")
    assert written, "no bar figure was decorated, so nothing was measured"
    assert not any("WINDOW NOTICE" in text for texts in figures for text in texts), figures


def test_a_saved_set_is_compared_as_the_set_and_the_wells_it_no_longer_stands_for(shell, monkeypatch):  # noqa: F811
    """Never its usable cells: a large set would be rebuilt after every figure."""
    from review.core import cell_sets
    from review.features.batch_export._run_settings import cells_counted, cells_counted_changes

    _a_saved_set(shell)
    shell.state.cell_sets.exclude = "bad"
    monkeypatch.setattr(cell_sets, "usable_cells", lambda *_a: pytest.fail("the set's cells were walked"))
    at_start = cells_counted(shell)
    assert cells_counted_changes(shell, at_start) == []
    shell.state.cell_sets.stale = {"bad": {"A01": 12}}
    assert cells_counted_changes(shell, at_start) == ["saved cells left out"]
