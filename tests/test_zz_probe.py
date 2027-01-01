import threading, collections, json, os
import pytest
pytest.importorskip("PySide6")
from tests.test_batch_export_a_run_keeps_its_settings import _two_groups, _named_twice, _controlled
from tests.test_batch_export_modes_run_off_the_gui_thread import shell, MODES, _tick  # noqa
from review.domain.batch_models import BarGroup, ReplicateSet
OUT = os.environ.get("PROBE_OUT", "/tmp/claude-0/s/397635251236/scratchpad/probe.txt")
def say(*a):
    with open(OUT, "a") as f: print(*a, file=f)

def threaded(qtbot, monkeypatch, panel, groups, out, change=None):
    """real worker; change runs on the GUI thread while the worker is held after its first figure"""
    from review.features.batch_export import base_panel
    figs, ready, go = [], threading.Event(), threading.Event()
    real = base_panel.save_export_figure
    from matplotlib.text import Text
    def save(fig, *a, **k):
        figs.append([t.get_text() for t in fig.findobj(Text) if t.get_text()])
        r = real(fig, *a, **k)
        if len(figs) == 1 and change: ready.set(); go.wait(30)
        return r
    panel._groups = groups
    panel._out_dir_edit.setText(str(out)); panel._out_dir_edit.editingFinished.emit()
    with monkeypatch.context() as m:
        m.setattr(base_panel, "save_export_figure", save)
        panel._run_btn.click()
        if change:
            qtbot.waitUntil(lambda: ready.is_set() or panel._export_run is None, timeout=60000)
            try: change()
            finally: go.set()
        qtbot.waitUntil(lambda: panel._export_run is None, timeout=60000)
    files = {p.name: p.read_bytes() for p in sorted(out.iterdir()) if p.is_file()} if out.exists() else {}
    return figs, files

@pytest.mark.parametrize("mode", list(MODES))
@pytest.mark.parametrize("edit", ["saved", "fov"])
def test_row_cache(qtbot, shell, tmp_path, monkeypatch, mode, edit):
    from review.core import cell_sets
    from review.data import data_loading as dl
    from review.data.fov_selection import apply_fov_selection_to_cache
    from review.core.selection_controller import invalidate_stats_cache
    ctx = shell
    monkeypatch.setattr(type(ctx.persistence), "schedule_save", lambda *a, **k: None, raising=False)
    panel = MODES[mode](ctx); qtbot.addWidget(panel); panel._cell_rows_cb.setChecked(True)
    df = dl.get_rows(ctx, "B02")
    cells = [("B02", r.fov, r.timepoint, r.nucleus_id) for r in df.itertuples()]
    s = cell_sets.add_set(ctx, cells, name="bad")
    fovs = sorted(df["fov"].astype(str).unique())
    def change():
        # the row cache let B02 go (budget / idle trim), and the user edits in the window
        del ctx.state.dataset.cache["B02"]
        if edit == "saved":
            cell_sets.set_excluded(ctx, "bad")
        else:
            ctx.state.cell_gating.fov_selection = {"nothing"}
            apply_fov_selection_to_cache(ctx); invalidate_stats_cache(ctx)
    threaded(qtbot, monkeypatch, panel, [BarGroup("One", solo_wells=["A01","A02"]), BarGroup("Two", solo_wells=["B01","B02"])], tmp_path/"o", change)
    held = ctx.state.dataset.cache.get("B02")
    got = dl.get_rows(ctx, "B02")
    n = int(dl.df_included_mask(got).sum())
    del ctx.state.dataset.cache["B02"]
    fresh = dl.get_rows(ctx, "B02")
    say("ROWCACHE", mode, edit, "held by worker:", held is not None, "window counts", n, "a fresh read", int(dl.df_included_mask(fresh).sum()), "of", len(got), panel._prog_lbl.text())

@pytest.mark.parametrize("mode", list(MODES))
def test_reads(qtbot, shell, tmp_path, monkeypatch, mode):
    ctx = shell
    panel = MODES[mode](ctx); qtbot.addWidget(panel); panel._cell_rows_cb.setChecked(True)
    seen = collections.Counter()
    main = threading.get_ident()
    st = ctx.state
    from review.domain import thread_scoped as ts
    import dataclasses
    def watch(obj, tag):
        cls = type(obj)
        real = cls.__getattribute__
        def ga(self, name):
            v = real(self, name)
            if self is obj and threading.get_ident() != main and not name.startswith("__") and not callable(v):
                if not (ts.supports(self) and ts.lookup(self, name)[0]): seen[f"{tag}.{name}"] += 1
            return v
        monkeypatch.setattr(cls, "__getattribute__", ga, raising=False)
    done = set()
    for k, v in list(vars(st).items()):
        if v is not None and type(v) not in done and dataclasses.is_dataclass(v):
            done.add(type(v)); watch(v, k)
    watch(panel, "panel")
    threaded(qtbot, monkeypatch, panel, _two_groups(), tmp_path/"o")
    say("READS", mode, sorted(seen))

def _watch_run(qtbot, monkeypatch, ctx, panel, groups, out, tag):
    import dataclasses, traceback
    from review.domain import thread_scoped as ts
    seen = {}
    main = threading.get_ident()
    def watch(obj, t):
        cls = type(obj); real = cls.__getattribute__
        def ga(self, name):
            v = real(self, name)
            if self is obj and threading.get_ident() != main and not name.startswith("__") and not callable(v):
                if not (ts.supports(self) and ts.lookup(self, name)[0]):
                    seen.setdefault(f"{t}.{name}", [f"{f.filename.split('/review/')[-1]}:{f.lineno}" for f in traceback.extract_stack()[-5:-1]])
            return v
        monkeypatch.setattr(cls, "__getattribute__", ga, raising=False)
    done = set()
    for k, v in list(vars(ctx.state).items()):
        if v is not None and type(v) not in done and dataclasses.is_dataclass(v): done.add(type(v)); watch(v, k)
    watch(panel, "panel")
    threaded(qtbot, monkeypatch, panel, groups, out)
    base = ("dataset.", "stats_cache.", "qc.", "panel._run_", "panel._ctx", "panel._CELL", "panel._PANELS", "panel._X_PANELS", "panel._SHARE", "panel._spool")
    for k in sorted(seen):
        if not k.startswith(base): say("LIVE", tag, k, seen[k])
    say("LIVE-END", tag, len(seen), panel._prog_lbl.text())

def test_reads_response(qtbot, shell, tmp_path, monkeypatch):
    p = MODES["response"](shell); qtbot.addWidget(p); p._cell_rows_cb.setChecked(True)
    _watch_run(qtbot, monkeypatch, shell, p, _two_groups(), tmp_path/"o", "response")

def test_reads_nanowell(qtbot, run_with_a_cell, tmp_path, monkeypatch):
    from review.features.batch_export.nanowell_panel import NanowellBatchExportPanel
    from review.features.nanowell.subset_compute import Subset
    from tests._minimal_shell import load_dataset, minimal_shell
    monkeypatch.delenv("ALLWELL_EXPORT_INLINE", raising=False)
    ctx, window = minimal_shell(qtbot, saves=True)
    window._ctx, window._app_state, window._features = ctx, ctx.state, ctx.features
    load_dataset(ctx, run_with_a_cell); ctx.state.feature_slice("nanowell").subset = Subset()
    panel = NanowellBatchExportPanel(ctx, window); qtbot.addWidget(panel)
    for box, key in zip(panel._metric_list.boxes(), panel._metric_list.keys()): box.setChecked(True)
    panel._threshold_edits["n"].setText("2"); panel._threshold_edits["n"].editingFinished.emit()
    _watch_run(qtbot, monkeypatch, ctx, panel, _named_twice(["A01"])(), tmp_path/"o", "nanowell")

def test_reads_side(qtbot, tmp_path, monkeypatch):
    from tests.test_batch_export_side_views_mode import _open
    monkeypatch.delenv("ALLWELL_EXPORT_INLINE", raising=False)
    panel, ctx, _o = _open(qtbot, tmp_path/"ds")
    _watch_run(qtbot, monkeypatch, ctx, panel, _named_twice(["A01"])(), tmp_path/"o", "side")
from tests.test_nanowell_review_load import run_with_a_cell  # noqa

@pytest.mark.parametrize("mode", list(MODES))
def test_threaded_change(qtbot, shell, tmp_path, monkeypatch, mode):
    """builder's change, on the GUI thread, real worker, fold change vs a well; plus x variable/export prefs; then layers released"""
    from tests.test_batch_export_a_run_keeps_its_settings import _change_everything
    from review.domain import thread_scoped as ts
    def build():
        p = _controlled(shell, MODES[mode](shell)); qtbot.addWidget(p); return p
    import copy
    saved = {k: copy.deepcopy(vars(getattr(shell.state, k))) for k in ("plot", "selection", "channel", "cell_gating", "cell_sets", "scatter")}
    a = threaded(qtbot, monkeypatch, build(), _two_groups(), tmp_path/"a")
    p = build()
    def ch():
        _change_everything(shell, p)
        r = shell.state.feature_slice("response"); r.x_variable_id = "zzz"; r.series_variable_ids = ["dose"]
        shell.state.export_prefs.style_prefs = {"title_size": 40, "x_log": True}; shell.state.export_prefs.axis_prefs = {"line": {"y_log": True}, "bar": {"y_log": True}}
        shell.state.channel.active_val_col = "mcherry_mean_intensity"; shell.state.plot.time_scale = 60.0; shell.state.plot.time_offset = 3.0
        p._cell_rows_cb.setChecked(False); p._out.fmt = "svg"
    b = threaded(qtbot, monkeypatch, p, _two_groups(), tmp_path/"b", ch)
    say("DISTURB", mode, "figs same", a[0]==b[0], "files same", a[1].keys()==b[1].keys(), [n for n in a[1] if b[1].get(n)!=a[1][n]], "live", ts._live, shell.state.plot.time_scale)

def test_x_live(qtbot, shell, tmp_path, monkeypatch):
    from review.domain import sample_variables as sv
    from review.features.batch_export.response_panel import ResponseBatchExportPanel
    ctx = shell
    MODES["response"](ctx)
    d = ctx.state.selection.variables.variables[0]
    line = sv.Variable(id="line", name="Cell line", kind=sv.TEXT, values=(sv.VariableValue("h", "HeLa"), sv.VariableValue("c", "CHO")))
    other = sv.Variable(id="t", name="Density", kind=sv.NUMBER, unit="", values=(sv.VariableValue("x", "5", 5.0),))
    ctx.state.selection.variables = sv.VariableSet(variables=(d, line, other), assignments={"dose": {"A01": "d0", "A02": "d1", "B01": "d2"},
        "line": {"A01": "h", "A02": "h", "B01": "h"}, "t": {"A01": "x", "A02": "x", "B01": "x"}})
    ctx.state.plot.group_by_variable = "line"
    r = ctx.state.feature_slice("response")
    def build():
        r.x_variable_id = "dose"; ctx.state.plot.group_by_variable = "line"
        p = ResponseBatchExportPanel(ctx, None, use_sidebar_groups=False); p._reconcile_variables(); _tick(p); qtbot.addWidget(p); return p
    g = lambda: [BarGroup(n, solo_wells=["A01", "A02", "B01"]) for n in ("One", "Two")]
    p = build(); a = threaded(qtbot, monkeypatch, p, g(), tmp_path/"a"); la = p._prog_lbl.text()
    p = build(); b = threaded(qtbot, monkeypatch, p, g(), tmp_path/"b", lambda: setattr(r, "x_variable_id", "t"))
    say("XLIVE", p._resp.x_var, la, "|", p._prog_lbl.text(), "figs same", a[0]==b[0], sorted(a[1]), sorted(b[1]), [n for n in a[1] if a[1][n]!=b[1].get(n)])
    for n in a[1]:
        if n.endswith("Two.csv"): say(a[1][n].decode()[:900], "\n--- disturbed\n", b[1].get(n, b"MISSING").decode()[:900])

def test_legacy(qtbot, shell, tmp_path, monkeypatch):
    from domain.selections_format import make_selection
    from review.domain.control_ref import ControlRef
    for ref in (ControlRef.for_replicate_set("DMSO"), ControlRef.legacy("DMSO")):
        shell.state.selection.selections = [make_selection(name="DMSO", wells=["A02"], source="rep_set", used_names=set(), used_ids=set(), fallback_color_idx=0)]
        p = MODES["line"](shell); qtbot.addWidget(p); p._fc_vs_control_on, p._fc_control = True, ref
        a = threaded(qtbot, monkeypatch, p, _two_groups(), tmp_path/ref.kind)
        import csv, io
        rows = list(csv.DictReader(io.StringIO(a[1]["batch_One.csv"].decode())))
        k = [c for c in rows[0] if "fold_change" in c]
        say("LEGACY", ref, p._prog_lbl.text(), {c: rows[0][c] for c in k})

def test_undisturbed(qtbot, shell, tmp_path, monkeypatch):
    """hashes of an undisturbed export in every mode, to compare across trees"""
    import hashlib
    from review.domain.control_ref import ControlRef
    from matplotlib import rcParams
    rcParams["svg.hashsalt"] = "x"
    for mode in MODES:
      for var in ("plain", "fc", "pair", "cutoffs_off"):
        plot = shell.state.plot; plot.fc_vs_control_on = False; plot.fc_control = None
        g = shell.state.cell_gating
        if var == "cutoffs_off": g.fluor_gates.clear()
        else: g.fluor_gates.update(gfp=103.5, mcherry=55.75); g.thresh_frac_on.update(gfp=113.5, mcherry=61.25)
        p = MODES[mode](shell); qtbot.addWidget(p); p._cell_rows_cb.setChecked(True)
        for i, box in enumerate(p._tp_lb.boxes() if hasattr(p, "_tp_lb") and hasattr(p._tp_lb, "boxes") else ()): box.setChecked(True)
        if var in ("fc", "pair"):
            p._fc_vs_control_on = plot.fc_vs_control_on = True; p._fc_control = plot.fc_control = ControlRef.for_well("A02")
            p._fc_control_mode = plot.fc_control_mode = "per_sample" if var == "pair" else "single"
            p._fc_control_map = plot.fc_control_map = {"RepA": ControlRef.for_well("B01"), "B01": ControlRef.for_well("A01")} if var == "pair" else {}
        figs, files = threaded(qtbot, monkeypatch, p, _two_groups(), tmp_path/f"{mode}{var}")
        for n, b in files.items():
            if n.endswith("manifest.json") or n.endswith("_cells.csv"):
                import re; b = re.sub(rb"(?m)^#.*/.*$", b"", b); b = re.sub(rb"(?m)^.*(20\d\d-\d\d-\d\dT?|exported).*$", b"", b)
            say("HASH", mode, var, n, hashlib.md5(b).hexdigest()[:10])

@pytest.mark.parametrize("how", ["cancel", "raise", "ok", "dataset"])
def test_released(qtbot, shell, tmp_path, monkeypatch, how):
    from review.domain import thread_scoped as ts
    from review.features.batch_export import _scopes
    for n in range(2):
        p = MODES["line"](shell); qtbot.addWidget(p)
        with monkeypatch.context() as m:
            if how == "raise":
                def boom(*a, **k): raise SystemError("x")
                m.setattr(type(p), "_note_unresolved_control", boom)
            def ch():
                if how == "cancel": p._cancel_run()
                if how == "dataset": shell.runtime.batch_export.stop_run and p._export_run.cancel()
            threaded(qtbot, monkeypatch, p, _two_groups(), tmp_path/f"o{n}", ch if how != "raise" else None)
        say("REL", how, n, ts._live, p._run_settings_held, p._run_control, p._export_run, p._prog_lbl.text()[:80], shell.runtime.batch_export.active_run)

def test_copy_fails(qtbot, shell, tmp_path, monkeypatch):
    """every field the real app can put there"""
    from review.features.batch_export._run_settings import copy_run_settings
    for o in ("plot", "selection", "channel", "cell_gating", "cell_sets", "scatter"):
        for k, v in vars(getattr(shell.state, o)).items(): pass
    copy_run_settings(shell)

def test_gating_pass(qtbot, shell, tmp_path, monkeypatch):
    """README: 'the cutoffs ... changing them while it runs changes nothing in that run': the exclusion set is changed in the window"""
    from review.core import cell_sets
    from review.data import data_loading as dl
    monkeypatch.setattr(type(shell.persistence), "schedule_save", lambda *a, **k: None, raising=False)
    res = []
    for dist in (False, True):
        cell_sets.set_excluded(shell, None)
        p = MODES["line"](shell); qtbot.addWidget(p)
        df = dl.get_rows(shell, "A02")
        if not dist: cell_sets.add_set(shell, [("A02", r.fov, r.timepoint, r.nucleus_id) for r in df.itertuples()][:9], name="bad")
        res.append(threaded(qtbot, monkeypatch, p, _two_groups(), tmp_path/f"g{dist}", (lambda: cell_sets.set_excluded(shell, "bad")) if dist else None))
    say("VERDICT", [n for n in res[0][1] if res[0][1][n] != res[1][1][n]])
    for r in res: say(r[1]["batch_Two.csv"].decode().splitlines()[1])
