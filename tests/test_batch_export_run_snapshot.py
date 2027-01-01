"""A batch export describes one configuration, and says which one.

An export runs on a worker thread while the window stays live, so the panel's combos can move while an
export is in flight (they used to move through a ``processEvents`` per job; now the event loop simply runs). Three
findings here come out of that, plus one about a control the panel inherits and
then misreports.

* the channel was snapshotted once before the loop while the value column and
  the metric were re-read from the live combos per job — so a group could be
  exported as one channel from another channel's column, in a file named and
  titled for the wrong one of the two;
* ``_app_val_col_scope`` restored the app's column only ``if saved is not None``,
  which leaves the batch's own column on shared state exactly when there was
  none before;
* the multi-timepoint scatter aggregate drew without ``color``, discarding the
  per-timepoint gradient that is the reason that figure exists;
* a per-sample control mapping inherited from the plot tab left the Control combo
  reading ``—`` — "no control" — while the export normalised against it;
* the four scatter job methods each re-read the X and Y axis combos, so one run
  could plot two different columns into one output directory under one manifest.

These drive the real methods with stubs rather than building a panel, because
the defects are in the *sequence* of reads, not in any widget.
"""
from __future__ import annotations

import ast

import tempfile
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest


pytest.importorskip("PySide6")

from PySide6.QtWidgets import (  # noqa: E402
    QHBoxLayout, QWidget,
)

from review.features.batch_export.line_panel import LineBatchExportPanel  # noqa: E402
from tests._repo_scan import parse_source
from review.core.channel_state import ChannelState
from review.core.dataset_state import DatasetState
from review.core.plot_state import PlotState
from tests._real_state import app_state, real, viewer_ctx
from review.features.batch_export import _fold_change_row


# ── item 104: the value-column scope restores what was there ────────────────

class _ScopeStub:
    _app_val_col_scope = LineBatchExportPanel._app_val_col_scope

    def __init__(self, pre):
        self._ctx = viewer_ctx(
            state=app_state(channel=real(ChannelState, active_val_col=pre)))


def test_the_value_column_scope_restores_a_real_column():
    s = _ScopeStub("gfp_mean_intensity")
    with s._app_val_col_scope("mcherry_total_intensity"):
        assert s._ctx.state.channel.active_val_col == "mcherry_total_intensity"
    assert s._ctx.state.channel.active_val_col == "gfp_mean_intensity"


def test_the_value_column_scope_restores_a_none():
    # ``None`` is a value that was there, so ``None`` is what goes back. Guarding
    # on ``saved is not None`` read "the app had no column selected" as "there is
    # nothing to put back", leaving the batch's column on shared app state.
    s = _ScopeStub(None)
    with s._app_val_col_scope("mcherry_total_intensity"):
        pass
    assert s._ctx.state.channel.active_val_col is None


# ── item 100: the channel and its column are read together ──────────────────

class _ReadStub:
    # The roster the two readers share, off the real class rather than
    # respelled here: a stub that carried its own copy would go on passing
    # after a mode joined the roster and the readers stopped agreeing.
    _CHANNEL_COMBO_ATTRS = LineBatchExportPanel._CHANNEL_COMBO_ATTRS
    _selected_export_channel = LineBatchExportPanel._selected_export_channel
    _export_val_col_for = LineBatchExportPanel._export_val_col_for
    _selected_export_metric_key = LineBatchExportPanel._selected_export_metric_key


def test_the_channel_and_the_column_are_read_together(qapp):
    """The pair must come from ONE read of the panel, not two at different times.

    Asserted against the real readers: whatever the user does to the combos
    mid-run, the channel and the column a job exports have to describe the same
    selection.
    """
    s = _ReadStub()
    s._ctx = viewer_ctx(state=app_state(channel=real(ChannelState,
        active_channel="gfp", active_metric="mean_intensity",
        ratio_metrics=[], smfish_channels=set(), label_to_channel_key={},
    )))
    from review.features.batch_export.state import ChannelPick

    pick = ChannelPick(channel="gfp", metric="Mean Intensity")
    s._picks = {"_line_channel_cb": pick}

    # What ``_run_line_batch_export`` does: read the whole selection once,
    # before the job loop.
    ch = s._selected_export_channel() or s._ctx.state.channel.active_channel
    val_col = s._export_val_col_for("_line_channel_cb")
    metric = s._selected_export_metric_key("_line_channel_cb")

    # processEvents() between jobs lets the user move the combos.
    pick.channel, pick.metric = "mcherry", "Total Intensity"

    # Every later job still uses the snapshot, so the pair stays consistent.
    assert val_col.startswith(ch), (
        f"job would export channel {ch!r} against column {val_col!r}")
    assert metric == "mean_intensity"


_LIVE_READS = {"_export_val_col_for", "_selected_export_metric_key", "_selected_export_channel",
               "_selected_metric_label", "read_export_column", "_fc_state", "_control_setting"}
#: The panel's own controls and options, which a run's worker may not look at either.
_LIVE_STATE = {"_picks", "_scat", "_bar", "_resp", "_fc_control", "_fc_control_map", "_fc_control_mode",
               "_fc_control_render", "_fc_vs_control_on", "_fc_vs_t0_on"}
#: What a Qt control is asked for its value with.
_WIDGET_READS = {"currentText", "currentData", "currentIndex", "isChecked"}
#: The one function that may name the panel's controls from a job: it reads them only outside a run.
_OUTSIDE_A_RUN_ONLY = {"fold_change_control_refs"}


def _functions(tree) -> dict:
    """Every function of *tree* by name, closures included."""
    found: dict = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef):
            found.setdefault(node.name, []).append(node)
    return found


def _named(fn):
    """The names *fn* reads, called or not: ``name``, ``anything.name`` and ``getattr(anything, "name")``. A method
    handed on as a callback, put in a ``partial`` or bound to a local name is followed like a call."""
    for node in ast.walk(fn):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            yield node.id
        elif isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Load):
            yield node.attr
        elif (isinstance(node, ast.Call) and getattr(node.func, "id", "") == "getattr" and len(node.args) > 1
              and isinstance(node.args[1], ast.Constant)):
            yield node.args[1].value


def _aliases(tree) -> dict:
    """``name -> the function it is bound to`` for each class attribute of *tree* that is another name's function."""
    found: dict = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            for line in node.body:
                if isinstance(line, ast.Assign) and isinstance(line.value, (ast.Name, ast.Attribute)):
                    bound = line.value.id if isinstance(line.value, ast.Name) else line.value.attr
                    found.update({target.id: bound for target in line.targets if isinstance(target, ast.Name)})
    return found


def _run_job_names(tree) -> list[str]:
    """What each ``_run_batch_jobs`` call of *tree* passes as its per-job function."""
    names = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and getattr(node.func, "attr", "") == "_run_batch_jobs":
            job = next(k.value for k in node.keywords if k.arg == "run_job_fn")
            names.append(job.id if isinstance(job, ast.Name) else job.attr)
    return names


def _live_reads_of_a_job(panel: str, trees: dict) -> tuple[set[str], list[str]]:
    """The functions *panel*'s jobs reach, and each live read of the panel in one.

    Followed by name from each job through the panel's module and the shared ones, so a renderer, a per-job method and
    a module function a job hands the panel to are all read, however they are named.
    """
    defined: dict = {}
    aliases: dict = {}
    for name in (panel, *sorted(n for n in trees if n != panel and not _is_mode_panel(n))):
        aliases.update(_aliases(trees[name]))
        for fn_name, nodes in _functions(trees[name]).items():
            defined.setdefault(fn_name, []).extend((name, node) for node in nodes)
    todo = _run_job_names(trees[panel])
    assert todo and set(todo) <= set(defined), f"{panel}: a job this guard cannot find: {todo}"
    reached: set[str] = set()
    offenders: list[str] = []
    while todo:
        fn_name = todo.pop()
        if fn_name in aliases and aliases[fn_name] != fn_name:
            todo.append(aliases[fn_name])
        if fn_name in reached or fn_name not in defined or fn_name in _LIVE_READS:
            continue
        reached.add(fn_name)
        for file, fn in defined[fn_name]:
            todo.extend(_named(fn))
            for node in ast.walk(fn):
                offence = _live_read(node)
                if offence and fn_name not in _OUTSIDE_A_RUN_ONLY:
                    offenders.append(f"{file}:{node.lineno} {fn_name} {offence}")
    return reached, sorted(set(offenders))


def _is_mode_panel(name: str) -> bool:
    return name.endswith("_panel.py") and name != "base_panel.py"


def _live_read(node) -> str:
    """What *node* reads off the panel as it is now, in the guard's words; ``""`` when it reads nothing."""
    if isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Load):
        if node.attr in _LIVE_READS:
            return f"names {node.attr}"
        if node.attr in _LIVE_STATE:
            return f"reads {node.attr}"
        if node.attr in _WIDGET_READS:
            return f"asks a control for {node.attr}"
    elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and node.id in _LIVE_READS:
        return f"names {node.id}"
    elif (isinstance(node, ast.Call) and getattr(node.func, "id", "") == "getattr" and len(node.args) > 1
          and isinstance(node.args[1], ast.Constant) and node.args[1].value in _LIVE_STATE | _LIVE_READS):
        return f"reads {node.args[1].value}"
    return ""


def test_nothing_a_job_runs_reads_a_live_channel_menu():
    """A guard on the shape, not on one instance of it: whatever a run writes or titles takes what the run was started
    with, in the job and in everything the job calls."""
    folder = Path("review/features/batch_export")
    trees = {p.name: parse_source(p) for p in folder.glob("*.py")}
    offenders, reached = [], {}
    for name in sorted(trees):
        if not _is_mode_panel(name) or not _run_job_names(trees[name]):
            continue
        reached[name], found = _live_reads_of_a_job(name, trees)
        offenders += found
    assert set(reached) >= {"line_panel.py", "bar_panel.py", "scatter_panel.py", "response_panel.py",
                            "nanowell_panel.py", "side_views_panel.py"}, f"a mode's job is not scanned: {set(reached)}"
    # The renderers and the module functions are what a scan of the job bodies alone would miss.
    assert {"export_line_group", "_write_line_csv", "_render_group_figure"} <= reached["line_panel.py"]
    assert {"_render_bar_group_figure", "_render_per_cell_panels", "_finish_cell_figure"} <= reached["bar_panel.py"]
    assert {"_render_group_figure", "_figure_title"} <= reached["response_panel.py"]
    assert {"_run_scatter_cells_job", "_render_scatter_cells_figure", "_write_cell_rows_for"} <= reached["scatter_panel.py"]
    assert offenders == [], (
        "a job reads the panel's controls, which stay live while it runs; pass it what the run was "
        "started with:\n  " + "\n  ".join(offenders))


def _job_that(body: str) -> str:
    return f"def _go(panel):\n    def _one(grp, d):\n        {body}\n    panel._run_batch_jobs(run_job_fn=_one)\n"


@pytest.mark.parametrize("job, named", [
    ("def _render(panel):\n    panel._selected_export_channel()\n" + _job_that("panel._render()"),
     ["x_panel.py:2 _render names _selected_export_channel"]),
    (_job_that("export_group(panel)"), ["_run.py:2 export_group reads _picks"]),
    ("def _render(panel):\n    panel._scat\n" + _job_that("draw(panel._render)"), ["x_panel.py:2 _render reads _scat"]),
    ("def _render(panel):\n    panel._bar\n" + _job_that("partial(panel._render, grp)"),
     ["x_panel.py:2 _render reads _bar"]),
    ("def _render(panel):\n    panel._resp\n" + _job_that("later = panel._render"),
     ["x_panel.py:2 _render reads _resp"]),
    (_job_that("read = panel._selected_metric_label"), ["x_panel.py:3 _one names _selected_metric_label"]),
    (_job_that("helper(panel)"), ["_other.py:2 helper reads _fc_control"]),
    (_job_that("getattr(panel, '_picks')"), ["x_panel.py:3 _one reads _picks"]),
    ("def _render(panel):\n    panel._tps\n    panel._picks\n" + _job_that("getattr(panel, '_render')()"),
     ["x_panel.py:3 _render reads _picks"]),
    ("class P:\n    _draw = helpers.helper\n" + _job_that("panel._draw()"), ["_other.py:2 helper reads _fc_control"]),
    (_job_that("panel._sc_cells_x_cb.currentText()"), ["x_panel.py:3 _one asks a control for currentText"]),
], ids=["a read in a renderer", "a job that only calls a module function", "a callback", "a partial",
        "a bound method", "a bound reader", "another module of the package", "getattr", "a method by getattr",
        "a method bound in a class body", "a combo's text"])
def test_the_live_read_guard_follows_what_a_job_names(job, named):
    trees = {"x_panel.py": ast.parse(job), "base_panel.py": ast.parse(""),
             "_run.py": ast.parse("def export_group(panel):\n    return panel._picks['a']\n"),
             "_other.py": ast.parse("def helper(panel):\n    return panel._fc_control\n")}
    assert _live_reads_of_a_job("x_panel.py", trees)[1] == named


# ── item 99: the multi-tp scatter aggregate keeps its timepoint colour ──────

def test_the_multi_tp_scatter_aggregate_draws_each_point_in_its_timepoint_colour(monkeypatch):
    from review.features.batch_export.scatter_panel import (
        ScatterAxes,
        ScatterBatchExportPanel,
    )
    import review.features.scatter.controller as SC

    data = {
        "A01_tp0.0": {"x": [1.0], "y": [2.0], "x_err": [0.1], "y_err": [0.2],
                      "color": (0.1, 0.2, 0.9, 1.0), "marker": "o",
                      "timepoint": 0.0, "label": "A01 (t=0.0h)"},
        "A01_tp6.0": {"x": [3.0], "y": [4.0], "x_err": [0.1], "y_err": [0.2],
                      "color": (0.9, 0.8, 0.1, 1.0), "marker": "o",
                      "timepoint": 6.0, "label": "A01 (t=6.0h)"},
    }
    monkeypatch.setattr(SC, "collect_scatter_agg_data", lambda *a, **k: data)

    calls = []

    class _Ax:
        def errorbar(self, *a, **k):
            calls.append(k)

        def set_xscale(self, *a, **k):
            pass

        def set_yscale(self, *a, **k):
            pass

    class _Stub:
        # ``state.plot`` is not optional on a real ctx — ``PlotState`` declares
        # ``use_sem`` and ``use_fov_replicates`` as fields — and the CSV this
        # job writes names both (which interval, and what it is over). The stub
        # carried only what the code happened to read at the time, which is the
        # shape CLAUDE.md §7.8 warns about: a fixture that cannot disagree with
        # the implementation it was written beside.
        _ctx = viewer_ctx(state=app_state(
            dataset=real(DatasetState,
                well_labels={"A01": "A01"}, well_paths={"A01": "/x"}),
            plot=real(PlotState, use_sem=True, use_fov_replicates=False)))
        _tps_note = ScatterBatchExportPanel._tps_note
        _sc_agg_x_cb = _sc_agg_metric_x_cb = None
        _sc_agg_y_cb = _sc_agg_metric_y_cb = None

        def _agg_axis_labels(self, _x, _y, _opts):
            return ("x", "y")

        def _apply_agg_log_scale(self, _ax, _opts):
            pass

        @contextmanager
        def _app_group_scope(self, _grp):
            yield

        def _export_scatter_figure(self, draw, **_kw):
            draw(_Ax())

    tmp = Path(tempfile.mkdtemp())
    # The axis definitions arrive as a snapshot taken once per run, not read
    # off the combos per job — see ``ScatterAxes``.
    err = ScatterBatchExportPanel._run_scatter_agg_multi_tp_job(
        _Stub(), SimpleNamespace(name="G1", wells=[]), [0.0, 6.0],
        tmp / "a.csv", tmp / "a.png", "png",
        ScatterAxes(mode="aggregate", stat_x="Mean Fluorescence GFP",
                    stat_y="Mean Fluorescence GFP"))
    assert err is None
    assert len(calls) == 2
    # ``color`` here is the timepoint's position on the viridis gradient. Without
    # it matplotlib assigns its own cycle per series and the figure's colours say
    # nothing — and say something different from the tab and from the
    # single-timepoint export beside it.
    assert [k.get("color") for k in calls] == [(0.1, 0.2, 0.9, 1.0),
                                               (0.9, 0.8, 0.1, 1.0)]


# ── item 45: the Control combo names the mapping it inherited ───────────────

class _FcStub:
    _FC_NO_CONTROL_LABEL = LineBatchExportPanel._FC_NO_CONTROL_LABEL
    _FC_NO_BASELINE_LABEL = LineBatchExportPanel._FC_NO_BASELINE_LABEL
    _FC_T0_LABEL = LineBatchExportPanel._FC_T0_LABEL
    _FC_PER_SAMPLE_LABEL = LineBatchExportPanel._FC_PER_SAMPLE_LABEL
    _FC_PER_SAMPLE = LineBatchExportPanel._FC_PER_SAMPLE
    _fc_state = LineBatchExportPanel._fc_state


def _fc_panel(mode, control_map):
    from review.domain.control_ref import ControlRef

    s = _FcStub()
    s._ctx = viewer_ctx(state=app_state(
        dataset=real(DatasetState, well_paths={"A01": "/x", "B01": "/y"})))
    s._groups = []
    s._fc_vs_control_on = True
    s._fc_control = None
    s._fc_control_mode = mode
    s._fc_control_map = {k: ControlRef.for_well(v) for k, v in control_map.items()}
    s._fc_control_render = "self"
    s._fc_vs_t0_on = False
    from review.features.batch_export.controls import PanelStore
    from ui.controls.binding import Binder

    s._cmd_binder = Binder(PanelStore(s))
    holder = QWidget()
    _fold_change_row.build_fold_change_widgets(s, QHBoxLayout(holder))
    s._holder = holder          # keep the parent alive for the test's lifetime
    return s


def test_the_control_combo_names_an_inherited_per_sample_mapping(qapp):
    s = _fc_panel("per_sample", {"S1": "A01"})
    # It used to read "—", which means "no control" in every other reading of
    # this widget, while the export normalised every member against the map.
    assert s._fc_ctrl_combo.currentText() == LineBatchExportPanel._FC_PER_SAMPLE_LABEL
    st = s._fc_state()
    assert st.control_mode == "per_sample" and st.control_map


def test_a_single_control_panel_offers_no_per_sample_entry(qapp):
    s = _fc_panel("single", {})
    texts = [s._fc_ctrl_combo.itemText(i) for i in range(s._fc_ctrl_combo.count())]
    assert LineBatchExportPanel._FC_PER_SAMPLE_LABEL not in texts
    assert s._fc_ctrl_combo.currentText() == "No control"   # named for what it does (#1385 review row F11b)
    assert s._fc_baseline_combo.itemText(0) == "No baseline"


def test_picking_one_control_replaces_the_inherited_mapping(qapp):
    s = _fc_panel("per_sample", {"S1": "A01"})
    s._fc_ctrl_combo.setCurrentText("B01")
    st = s._fc_state()
    assert st.control_mode == "single"
    assert getattr(st.control, "name", None) == "B01"
    assert st.control_map == ()
    # The entry that named the inherited mode is gone with the mode, so it
    # cannot be re-selected into a state the panel is no longer in.
    texts = [s._fc_ctrl_combo.itemText(i) for i in range(s._fc_ctrl_combo.count())]
    assert LineBatchExportPanel._FC_PER_SAMPLE_LABEL not in texts
    assert s._fc_ctrl_combo.currentText() == "B01"


# ── item 8: the scatter axes are read once per run, not once per job ────────

_SCATTER_JOB_METHODS = (
    "_run_scatter_cells_job",
    "_run_scatter_agg_job",
    "_run_scatter_cells_multi_tp_job",
    "_run_scatter_agg_multi_tp_job",
)

#: Every attribute on the panel that names a live axis control, and the two
#: helpers that read a pair of them. A job that touches any of these is reading
#: the panel as the user has left it, which for the second and later jobs of a
#: run is not the configuration the run was started with.
_LIVE_AXIS_READS = frozenset({
    "_sc_cells_x_cb", "_sc_cells_y_cb",
    "_sc_cells_metric_x_cb", "_sc_cells_metric_y_cb",
    "_sc_agg_x_cb", "_sc_agg_y_cb",
    "_sc_agg_metric_x_cb", "_sc_agg_metric_y_cb",
    "_scatter_axis_col", "_scatter_axis_stat", "_scatter_metric_key", "_picks",
    "_scatter_mode",
})


def _scatter_panel_fn(name: str):
    import ast

    src = (Path(__file__).resolve().parents[1]
           / "review" / "features" / "batch_export"
           / "scatter_panel.py").read_text()
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return node
    raise AssertionError(f"scatter_panel.py has no {name}")


@pytest.mark.parametrize("name", _SCATTER_JOB_METHODS)
def test_a_scatter_job_reads_no_live_axis_control(name):
    """Each job plots what the RUN was configured with, not what the panel says now.

    An AST check rather than a behavioural one because the four methods differ
    only in which pair of controls they used to read, and the multi-timepoint
    cells job read them twice — once for the CSV and once again for the figure,
    which put a figure and its own CSV on different columns inside a single job.
    A guard that names the controls catches the next one added.
    """
    import ast

    fn = _scatter_panel_fn(name)
    offenders = sorted({
        node.attr for node in ast.walk(fn)
        if isinstance(node, ast.Attribute) and node.attr in _LIVE_AXIS_READS
    })
    assert not offenders, (
        f"{name} reads {offenders} off the live panel; the axes are fixed for "
        "the whole run by _snapshot_scatter_axes and arrive as the `axes` "
        "argument"
    )


def test_the_snapshot_is_taken_before_the_job_loop():
    """...and the one place that IS allowed to read them runs once, up front."""
    import ast

    run_batch = _scatter_panel_fn("_run_batch")
    calls = [n for n in ast.walk(run_batch)
             if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
             and n.func.attr == "_snapshot_scatter_axes"]
    assert len(calls) == 1, "the run must resolve its axes exactly once"
    # Inside neither of the two `_run_job` closures — those are what the runner
    # calls per job.
    closures = [n for n in ast.walk(run_batch)
                if isinstance(n, ast.FunctionDef) and n.name == "_run_job"]
    assert closures, "_run_batch no longer defines _run_job"
    for closure in closures:
        assert not [n for n in ast.walk(closure)
                    if isinstance(n, ast.Call)
                    and isinstance(n.func, ast.Attribute)
                    and n.func.attr == "_snapshot_scatter_axes"]
