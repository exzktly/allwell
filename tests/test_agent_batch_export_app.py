"""``agent.batch_export`` on a real app: its tables against what ``draw_plot`` states and what the fixture's formulas give, its
files against the ones the page writes, and the app left as it was.

The dataset is ``test_agent_draw_plot_app``'s: three fields a well, a saved floor and ON cutoff that each split a group, a
well with no cells at 48 h, and groups asked for against plate order.
"""

from __future__ import annotations

import csv
import json
import os
import time

import pytest
from PySide6.QtWidgets import QApplication, QMessageBox

from agent.protocol import BatchExport, CellRules, DrawPlot, FigureGroups, ListSettings, Refused
from tests.test_agent_draw_plot_app import (
    CUTOFF,
    GROUPS,
    _assert_same,
    _cells,
    _dataset,
    _expected,
    _files,
    _give_doses,
    _let_saves_run_out,
    _live,
)

pytestmark = [pytest.mark.slow, pytest.mark.timeout(600)]

BAR, LINE, CELLS, POINTS = "Bar Plots", "Line Graphs", "Scatter Plot (cells)", "Scatter Plot (aggregate)"
TPS = (0.0, 24.0, 48.0)
NAMES = {g.name: g.wells for g in GROUPS}


@pytest.fixture
def gated(viewer_app, tmp_path, monkeypatch):
    import allwell_agent

    # As in the worker: what the page would put in a dialog is raised.
    for name in ("warning", "critical", "information", "question"):
        monkeypatch.setattr(QMessageBox, name, staticmethod(lambda _p=None, title="", text="", *_a, **_k: (_ for _ in ()).throw(
            allwell_agent._dialog(title, text))))
    folder = _dataset(tmp_path / "ds", gated=True)
    viewer_app._load_path(folder)
    return viewer_app._ctx, folder


def _make(ctx, destination, kinds, **params) -> dict:
    params = {"groups": GROUPS, "channels": ["mcherry"], **params}
    return ctx.features.query("agent.batch_export", ctx, BatchExport(destination=destination and str(destination), kinds=kinds, **params))


def _refused(ctx, destination, kinds, **params) -> str:
    """The refusal, which leaves nothing on the disk."""
    was = sorted(os.listdir(destination)) if destination.exists() else None
    with pytest.raises(Refused) as said:
        _make(ctx, destination, kinds, **params)
    assert (sorted(os.listdir(destination)) if destination.exists() else None) == was
    return str(said.value)


def _table(path) -> list[dict]:
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(line for line in fh if not line.startswith("#")))


def _num(cell: str) -> float | None:
    return float(cell) if cell else None


def _close(got, want, what):
    assert (got is None) == (want is None) and (got is None or got == pytest.approx(want, rel=1e-5)), (what, got, want)


def _drawn(ctx, kind, **params) -> dict:
    said = ctx.features.query("agent.draw_plot", ctx, DrawPlot(kind=kind, channel="mcherry", groups=GROUPS, **params))
    return {(r["group"], r["timepoint_h"]): r for r in said["drawn"]["values"]}


def test_the_tables_hold_what_draw_plot_states(gated, tmp_path):
    ctx, folder = gated
    before, files = _live(ctx), _files(folder)
    kept = json.dumps(ctx.runtime.batch_export.export_groups_doc, default=str)
    binders = set(ctx.runtime.sem.binders)
    own = [w for w in QApplication.allWidgets() if type(w).__name__.endswith("BatchExportPanel")]
    for unit in ("field", "well"):
        out = tmp_path / unit
        said = _make(ctx, out, [BAR, LINE, POINTS], channel_y="gfp", replicate_unit=unit)
        assert (said["figures_made"], said["all_made"], said["replicate_unit"]) == (11, False, unit)
        # At 0 h no cell over the floor is ON; alpha's well has no cell at 48 h.
        assert said["not_made"] == [{"kind": POINTS, "channel": "mcherry", "channel_y": "gfp", "reason": why} for why in (
            "zeta: no scatter-aggregate data at 0 h", "alpha: no scatter-aggregate data at 0 h",
            "alpha: no scatter-aggregate data at 48 h")]
        bar, line, points = said["runs"]
        assert [r["folder"] for r in said["runs"]] == [str(out / n) for n in (
            "bar_mcherry", "line_mcherry", "scatter_agg_mcherry_vs_gfp")]
        assert bar["files"] == {"zeta": [f"bar_zeta_t{t}.png" for t in (0, 24, 48)], "alpha": [
            f"bar_alpha_t{t}.png" for t in (0, 24, 48)]}
        assert bar["groups_with_no_value"] == {"bar_zeta_t0.png": ["zeta"], "bar_alpha_t0.png": ["alpha"],
                                               "bar_alpha_t48.png": ["alpha"]}
        assert "groups_with_no_value" not in line and "groups_with_no_value" not in points
        assert line["timepoints_with_no_value"] == {"batch_zeta.png": {"zeta": [0.0]}, "batch_alpha.png": {"alpha": [0.0, 48.0]}}
        assert "timepoints_with_no_value" not in bar and "timepoints_with_no_value" not in points
        assert line["files"] == {"zeta": ["batch_zeta.png"], "alpha": ["batch_alpha.png"]}
        assert unit in bar["value_is"] and "ON cells" in bar["value_is"]
        for run, plot, tables in ((bar, BAR, [t[:-4] + ".csv" for names in bar["files"].values() for t in names]),
                                  (line, LINE, ["batch_zeta.csv", "batch_alpha.csv"])):
            rows = [r for t in tables for r in _table(f"{run['folder']}/{t}")]
            drawn = _drawn(ctx, plot, replicate_unit=unit)
            # A line has no row for a timepoint with no ON cell; a bar's table says so with empty cells.
            assert {(r["member"], float(r["timepoint_h"])) for r in rows} == {
                k for k, v in drawn.items() if run is bar or v["value"] is not None}
            assert run["table_columns"] == list(rows[0])
            for r in rows:
                tp = float(r["timepoint_h"])
                mean, sem, _n, frac, on = _expected(NAMES[r["member"]], tp, unit)
                shown = drawn[r["member"], tp]
                for cell, key, want in (("mean_mcherry_mean_intensity", "value", mean), ("sem_mcherry_mean_intensity", "spread", sem),
                                        ("fraction_above_threshold", "fraction_on", frac),
                                        ("events_per_replicate_mean", "cells_on", on)):
                    if (r["member"], tp) != ("alpha", 48.0):
                        _close(_num(r[cell]), want, (run["kind"], r["member"], tp, cell))
                        _close(shown[key], want, key)
                if (r["member"], tp) == ("alpha", 48.0):
                    assert r["mean_mcherry_mean_intensity"] == "" and shown["value"] is None
                assert float(r["threshold"]) == CUTOFF
        # draw_plot takes no replicate_unit for this plot, and follows the dataset's.
        saved = ctx.state.plot.use_fov_replicates
        ctx.state.plot.use_fov_replicates = unit == "field"
        drawn = _drawn(ctx, "Scatter Plot", channel_y="gfp", settings={"plotting_points": "aggregate"})
        ctx.state.plot.use_fov_replicates = saved
        for name in [n for names in points["files"].values() for n in names]:
            (row,) = _table(f"{points['folder']}/{name[:-4]}.csv")
            shown = drawn[row["group"], float(row["timepoint_h"])]
            assert (float(row["x"]), float(row["y"])) == pytest.approx((shown["value"], shown["value_y"]), rel=1e-5)
            for cell, key in (("x_sem", "spread"), ("y_sem", "spread_y")):
                _close(_num(row[cell]), shown[key], (name, cell))
        assert said["cells_counted"]["mcherry"] and set(said["cells_counted"]) == {"mcherry", "gfp"}
    _let_saves_run_out()
    _assert_same(ctx, before)
    assert json.dumps(ctx.runtime.batch_export.export_groups_doc, default=str) == kept
    assert _files(folder) == files, "the dataset is not written"
    # No panel of a request is left to follow the app's settings.
    assert set(ctx.runtime.sem.binders) == binders
    assert not [w for w in QApplication.allWidgets() if type(w).__name__.endswith("BatchExportPanel") and w not in own]


def _by_hand(ctx, mode, folder, fill_in) -> None:
    """The page's panel, its controls and its Run."""
    from review.features.batch_export.tab_view import _build_mode_panel

    panel = _build_mode_panel(ctx, mode, None)
    fill_in(panel)
    panel._cmd_binder.write("batch.out_dir", str(folder))
    panel.run_here = True
    panel._run_batch()
    assert panel.ended.outcome.committed
    panel.deleteLater()


def test_with_nothing_asked_the_figures_are_the_pages_own(gated, tmp_path):
    """A dataset with a saved view, Properties and export groups of its own, and a channel nobody set an ON cutoff for: the
    pictures and tables are byte for byte those the page writes, which no other view gives."""
    from review.domain.batch_models import BarGroup
    from review.domain.control_ref import ControlRef
    from review.domain.plot_members import plot_replicate_sets_loaded

    ctx, folder = gated
    for name, wells in (("zeta", ["B02", "B01"]), ("alpha", ["A02"])):
        ctx.window._sel_add(name=name, wells=wells, replicates=None, source="user", make_current=True)
    plot = ctx.state.plot
    plain = _make(ctx, tmp_path / "plain", [BAR, LINE], channels=["gfp"], groups=[])
    assert (plain["figures_are"], plain["settings_in_force"], plain["saved_properties_in_force"]) == (None, [], {})
    assert [g["name"] for g in plain["groups"]] == ["zeta", "alpha"], "with no export group saved, the dataset's groups"
    plot.use_sem, plot.fc_vs_control_on, plot.fc_control, plot.fc_vs_t0_on = False, True, ControlRef.for_replicate_set("alpha"), True
    plot.bar_err_kind, plot.bar_pool_replicates, plot.time_scale = "ci95", False, 2.0
    ctx.state.export_prefs.axis_prefs = {key: {"title_size": 19, "y_lim_max": "1"} for key in ("bar", "line")}
    sets = {rs.name: rs for rs in plot_replicate_sets_loaded(ctx)}

    def groups(panel):
        panel._groups = [BarGroup("both", members=[sets["alpha"], sets["zeta"]]), BarGroup("one well", solo_wells=["B02"])]
        panel._persist_groups()

    channel = ctx.state.channel
    was = channel.active_channel, ctx.runtime.view_state.pending
    channel.active_channel, width, plot.bar_width = "gfp", plot.bar_width, 0.3
    for mode in ("bar", "line"):
        _by_hand(ctx, mode, tmp_path / f"page_{mode}", groups)
    # As on a dataset whose Bar Plots nobody has opened since: what was saved with the tab waits for it.
    channel.active_channel, plot.bar_width = was[0], width
    ctx.runtime.view_state.pending = {BAR: {"bar_width": 0.3}}
    _let_saves_run_out()
    before, files = _live(ctx), _files(folder)
    said = _make(ctx, tmp_path / "ours", [BAR, LINE], channels=["gfp"], groups=[])
    for mode, run in zip(("bar", "line"), said["runs"], strict=True):
        page = {p.name: p.read_bytes() for p in (tmp_path / f"page_{mode}").iterdir() if p.suffix != ".json"}
        ours = {p.name: p.read_bytes() for p in (tmp_path / "ours" / f"{mode}_gfp").iterdir() if p.suffix != ".json"}
        assert set(page) == set(ours) and len(page) == {"bar": 12, "line": 4}[mode]
        assert [n for n in page if page[n] != ours[n]] == []
        assert "spread is the SD of those well values. The figure shows them as a fold change against alpha and against the baseline" in run["value_is"]
    assert said["figures_are"] == "the export groups saved on the Batch Export page"
    assert said["figures"] == [{"name": "both", "groups": ["alpha", "zeta"]}, {"name": "one well", "groups": ["B02"]}]
    assert said["groups"] == [{"name": "alpha", "wells": ["A02"]}, {"name": "zeta", "wells": ["B02", "B01"]}, {"name": "B02", "wells": ["B02"]}]
    assert {s["name"]: (s["value"], s["from"]) for s in said["settings_in_force"]} == {
        "fc_control": ("alpha", "the dataset"), "fc_baseline": (True, "the dataset"), "stat_spread": (False, "the dataset")}
    assert said["saved_properties_in_force"] == {"title_size": 19}
    groups_of = ctx.features.query("agent.list_settings", ctx, ListSettings(kind=f"Batch Export: {BAR}", channel="gfp"))["groups"]
    listed = {row["name"]: row for group in groups_of for row in ctx.features.query("agent.list_settings", ctx, ListSettings(
        kind=f"Batch Export: {BAR}", channel="gfp", group=group["group"]))["settings"]}
    assert (listed["fc_baseline"]["value"], listed["fc_baseline"]["default"]) == (True, False)
    assert (said["saved_view_in_force"], said["saved_view_not_in_a_batch"]) == ([], ["replicates drawn separately"])
    counted = said["cells_counted"]["gfp"]
    assert (counted["on_cutoff"], counted["on_cutoff_is_the_starting_one"]) == (50.0, True)
    assert counted["in_words"][-1] == "A cell is ON when its gfp is > 50, where All-Well starts: no ON cutoff is saved for gfp."
    rows = _table(f"{said['runs'][1]['folder']}/batch_both.csv")
    assert ctx.runtime.view_state.pending == {BAR: {"bar_width": 0.3}} and plot.bar_width == width
    ctx.runtime.view_state.pending = was[1]
    assert {float(r["threshold"]) for r in rows} == {50.0} and rows[0]["fraction_above_threshold"] != ""
    # The dataset's own groups by their names are themselves; the same name with other wells is a group of the request.
    named = _make(ctx, tmp_path / "named", [LINE], channels=["gfp"], figures=[FigureGroups("both", ["alpha", "zeta"])],
                  groups=[g for g in GROUPS])
    assert (tmp_path / "named" / "line_gfp" / "batch_both.png").read_bytes() == (tmp_path / "page_line" / "batch_both.png").read_bytes()
    assert named["figures_are"] is None
    other = _make(ctx, tmp_path / "other", [LINE], channels=["gfp"], groups=[type(GROUPS[0])("zeta", ["A01"])])
    assert {r["wells"] for r in _table(f"{other['runs'][0]['folder']}/batch_zeta.csv")} == {"A01"}
    _let_saves_run_out()
    _assert_same(ctx, before)
    assert _files(folder) == files


def test_what_of_a_saved_view_is_named_is_on_the_figures(gated, tmp_path):
    """Each part of a saved view alone: the answer names it as in force exactly where it changes a file."""
    from pathlib import Path

    from review.features.response.controller import numeric_variables

    ctx, _folder = gated
    _give_doses(ctx)
    for name, wells in (("zeta", ["B02", "B01"]), ("alpha", ["A02"])):
        ctx.window._sel_add(name=name, wells=wells, replicates=None, source="user", make_current=True)
    plot, variable = ctx.state.plot, numeric_variables(ctx)[0].id

    def drawn(tag):
        said = _make(ctx, tmp_path / tag, [BAR, LINE, POINTS, "Response Curves"], channel_y="gfp", variable="Dose", groups=[])
        for key in ("saved_view_in_force", "saved_view_not_in_a_batch"):        # said once where every kind says the same
            for run in said["runs"]:
                run.setdefault(key, said.get(key))
        return {r["kind"]: ({p.name: p.read_bytes() for p in Path(r["folder"]).iterdir() if p.suffix != ".json"}, r)
                for r in said["runs"]}

    plain = drawn("plain")
    assert all(run["saved_view_in_force"] == run["saved_view_not_in_a_batch"] == [] for _files_of, run in plain.values())
    for field, value, name in (
            ("group_by_variable", variable, "group by variable"), ("colour_by_variable", variable, "color by variable"),
            ("split_by_variable", variable, "split by variable"), ("bar_pool_replicates", False, "replicates drawn separately"),
            ("observations", "nanowells", "nanowells as observations"), ("fc_vs_t0_on", True, "fold change vs a timepoint")):
        was = getattr(plot, field)
        setattr(plot, field, value)
        try:
            now = drawn(field)
        finally:
            setattr(plot, field, was)
        for kind, (written, run) in now.items():
            differs = written != plain[kind][0]
            setting = field == "fc_vs_t0_on" and kind in (BAR, LINE)
            if setting:
                assert differs and "fold change against the baseline timepoint" in run["value_is"]
                assert run["saved_view_in_force"] == run["saved_view_not_in_a_batch"] == []
            else:
                assert (run["saved_view_in_force"], run["saved_view_not_in_a_batch"]) == (
                    ([name], []) if differs else ([], [name])), (field, kind)
        if field == "fc_vs_t0_on":
            said = now["Response Curves"][1]["value_is"]
            assert said.endswith("The figure and its table both give them as fold change vs first timepoint (ratio)"), said


def test_the_files_are_the_ones_the_page_writes(gated, tmp_path):
    """The same figures by hand: the page's panel, its controls and its Run."""
    from review.domain.batch_models import BarGroup, ReplicateSet
    from review.features.agent._draw_state import held_view
    from review.features.batch_export.tab_view import _build_mode_panel

    ctx, _folder = gated
    together = [FigureGroups("both", ["alpha", "zeta"])]
    ours = _make(ctx, tmp_path / "ours", [BAR, CELLS], channel_y="gfp", figures=together, timepoints_h=[24.0],
                 settings={"cell_rows": True, "fmt": "svg"})
    assert ours["figures"] == [{"name": "both", "groups": ["alpha", "zeta"]}] and ours["timepoints_h"] == [24.0]
    for mode, run in zip(("bar", "scatter_cells"), ours["runs"], strict=True):
        with held_view(ctx, BAR):
            panel = _build_mode_panel(ctx, mode, None)
            panel._groups = [BarGroup("both", members=[ReplicateSet("alpha", NAMES["alpha"]), ReplicateSet("zeta", NAMES["zeta"])])]
            write = panel._cmd_binder.write
            attrs = list(panel._picks)
            for attr, channel in zip(attrs, ("mcherry", "gfp"), strict=False):
                write(f"pick.{attr}.channel", channel)
            write("tp.chosen", [o for o in panel._tps.options if float(o) == 24.0])
            write("batch.cell_rows", True)
            write("batch.fmt", "svg")
            write("batch.out_dir", str(tmp_path / f"page_{mode}"))
            panel.run_here = True
            panel._run_batch()
            assert panel.ended.outcome.committed
            panel.deleteLater()
        page = tmp_path / f"page_{mode}"
        names = sorted(os.listdir(page))
        assert names == sorted(os.listdir(run["folder"])) and run["tables_of_every_cell"] == 1
        assert len([n for n in names if n.endswith(".csv")]) == 2
        for name in names:
            if name.endswith(".csv") and not name.endswith("_cells.csv"):
                assert (page / name).read_bytes() == (tmp_path / "ours" / os.path.basename(run["folder"]) / name).read_bytes(), name
        (cells,) = [n for n in names if n.endswith("_cells.csv")]
        rows = _table(f"{run['folder']}/{cells}")
        assert rows == _table(page / cells)
        # One timepoint's figure has one timepoint's cells beside it.
        assert {float(r["timepoint_hours"]) for r in rows} == {24.0}
        assert len(rows) == sum(len(_cells(w, 24.0)) for w in ("A02", "B01", "B02"))


def test_what_is_refused_is_refused_before_a_file_is_written(gated, tmp_path, monkeypatch):
    from review.features.agent import batch_export as asked

    ctx, folder = gated
    out = tmp_path / "out"
    assert "kinds is empty" in _refused(ctx, out, [])
    assert "kinds has 'Bar Plots' more than once" in _refused(ctx, out, [BAR, BAR])
    assert "Line Graphs does not use timepoints_h" in _refused(ctx, out, [BAR, LINE], timepoints_h=[24.0])
    assert "(cells) does not use replicate_unit" in _refused(ctx, out, [CELLS], channel_y="gfp", replicate_unit="well")
    assert "Bar Plots does not use channel_y" in _refused(ctx, out, [BAR], channel_y="gfp")
    assert "yfp" in _refused(ctx, out, [BAR], channels=["yfp"])
    assert "yfp" in _refused(ctx, out, [CELLS], channel_y="yfp")
    assert "group in figure 'f'" in _refused(ctx, out, [BAR], figures=[FigureGroups("f", ["zeta", "gone"])])
    assert "names a group more than once" in _refused(ctx, out, [BAR], figures=[FigureGroups("f", ["zeta", "zeta"])])
    assert "at least one group" in _refused(ctx, out, [BAR], figures=[FigureGroups("f", [])])
    assert "12" in _refused(ctx, out, [BAR], timepoints_h=[12.0])
    # A setting one of the kinds lacks: the refusal says whose, and nothing of the other is made.
    said = _refused(ctx, out, [BAR, LINE], settings={"display": "Violin"})
    assert "display" in said and "this is of Line Graphs" in said
    assert "timepoints_h" in _refused(ctx, out, [BAR], settings={"timepoints": ["24"]})
    assert "saved_plots" in _refused(ctx, out, [BAR], settings={"to_gallery": True})
    assert "abc" in _refused(ctx, out, [BAR], settings={"axes_mean_high": "abc"})
    # Everything the page checks itself, in its own words.
    every = {f"axes_{k}_included": False for k in ("mean", "frac", "n")}
    assert _refused(ctx, out, [BAR], settings=every)
    # An ON cutoff that no figure asked for would show.
    assert "do not tell ON cells" in _refused(ctx, out, [CELLS], channel_y="gfp", cells=CellRules(on_cutoffs={"mcherry": 80.0}))
    _make(ctx, tmp_path / "with_cells", [CELLS], channel_y="gfp", cells=CellRules(on_cutoffs={"mcherry": 80.0}),
          settings={"cell_rows": True}, timepoints_h=[24.0])
    # As the Cell Gating page leaves it once it is built.
    ctx.state.cell_gating.thresh_frac_on["dapi"] = 0.0
    # A share needs a cutoff that cuts: dapi starts at none, and one can be taken off for a request.
    share = {"property_x": "Fraction above threshold", "property_y": "Fraction above threshold"}
    listed = ctx.features.query("agent.list_settings", ctx, ListSettings(kind=f"Batch Export: {POINTS}", channel="mcherry"))
    assert "property_x" in json.dumps(listed)
    assert "property_y cannot be 'Fraction above threshold': dapi has no ON cutoff" in _refused(ctx, out, [POINTS], channel_y="dapi", settings=share)
    assert "property_y cannot be 'Fraction above threshold': gfp has no ON cutoff" in _refused(
        ctx, out, [POINTS], channel_y="gfp", settings=share, cells=CellRules(on_cutoffs={"gfp": None}))

    assert ctx.state.cell_gating.thresh_frac_on["dapi"] == 0.0, "what the page wrote is there again"

    # Where it goes.
    assert "not an absolute path" in _refused_at(ctx, "figures")
    assert "does not exist" in _refused(ctx, tmp_path / "no" / "such", [BAR])
    (tmp_path / "a_file").write_text("x")
    assert "is a file" in _refused_at(ctx, str(tmp_path / "a_file"))
    held = tmp_path / "held"
    held.mkdir()
    (held / "mine.txt").write_text("x")
    assert "already holds files (mine.txt)" in _refused(ctx, held, [BAR])
    raw = tmp_path / "plate" / "in"
    raw.mkdir(parents=True)
    (tmp_path / "plate" / "out").mkdir()
    assert "holds raw images" in _refused(ctx, raw / "figs", [BAR])
    # Too many, counted before any is drawn.
    monkeypatch.setattr(asked, "MAX_FIGURES", 5)
    assert "This is 6 figures, and one request makes at most 5" in _refused(ctx, out, [BAR])
    monkeypatch.setattr(asked, "MAX_FIGURES_TWICE", 5)
    assert "with a deck or Saved Plots makes at most 5" in _refused(ctx, out, [BAR], deck=True)
    assert "with a deck or Saved Plots makes at most 5" in _refused(ctx, out, [BAR], saved_plots=True)
    monkeypatch.setattr(asked, "MAX_FIGURES", 6)
    assert _make(ctx, out, [BAR])["figures_made"] == 6
    # The same folder again: refused for what is there, and taken for what is not.
    assert "bar_mcherry is already there" in _refused(ctx, out, [LINE, BAR])
    assert _make(ctx, out, [LINE])["figures_made"] == 2
    # Into the dataset, which a window has open.
    monkeypatch.setattr(asked.open_windows, "refuse_if_open", lambda d: (_ for _ in ()).throw(Refused(f"open: {d}")))
    assert _refused(ctx, folder / "figures", [BAR]).startswith("open: ")
    assert _make(ctx, tmp_path / "elsewhere", [LINE])["all_made"]


def _refused_at(ctx, destination: str) -> str:
    with pytest.raises(Refused) as said:
        ctx.features.query("agent.batch_export", ctx, BatchExport([BAR], ["mcherry"], groups=GROUPS, destination=destination))
    return str(said.value)


def test_a_request_out_of_time_or_with_a_failure_says_what_is_missing(gated, tmp_path, monkeypatch):
    from review.features.agent import batch_export as asked
    from review.features.batch_export.bar_panel import BarBatchExportPanel

    ctx, _folder = gated
    before = _live(ctx)
    # No time for a second run.
    monkeypatch.setattr(asked, "NO_NEW_RUN_S", 0.0)
    said = _make(ctx, tmp_path / "late", [BAR, LINE])
    assert said["runs"] == [] and [(r["kind"], r["channel"]) for r in said["not_started_for_want_of_time"]] == [
        (BAR, "mcherry"), (LINE, "mcherry")]
    assert not said["all_made"] and said["destination"] is None and not (tmp_path / "late").exists()
    # Stopped inside a run: the page keeps none of it, and the next one is made.
    monkeypatch.setattr(asked, "NO_NEW_RUN_S", 1e9)
    monkeypatch.setattr(asked, "STOP_S", 3.0)
    whole = BarBatchExportPanel._save_figure
    monkeypatch.setattr(BarBatchExportPanel, "_save_figure", lambda *a, **k: (time.sleep(3.2), whole(*a, **k)))
    said = _make(ctx, tmp_path / "stopped", [BAR])
    (left,) = said["not_started_for_want_of_time"]
    assert left["kind"] == BAR and left["stopped_after_figures"] == 1 and not (tmp_path / "stopped").exists()
    monkeypatch.setattr(asked, "STOP_S", 1e9)
    monkeypatch.setattr(asked, "STOP_BEFORE_A_DECK_S", 3.0)
    said = _make(ctx, tmp_path / "decked", [BAR], deck=True)
    assert [r["stopped_after_figures"] for r in said["not_started_for_want_of_time"]] == [1]
    # A table of cells that could not be written, which the page says and goes on.
    with monkeypatch.context() as patch:
        patch.setattr(BarBatchExportPanel, "_write_cell_rows_for", lambda self, *a, **k: self._run_notes.append("no cells for it"))
        said = _make(ctx, tmp_path / "noted", [BAR], timepoints_h=[24.0], settings={"cell_rows": True})
    assert said["figures_made"] == 2 and not said["all_made"]
    assert [r["reason"] for r in said["not_made"]] == ["no cells for it"] * 2
    # A figure that fails takes its run with it, as on the page; the other kind's stay.

    def fails(self, fig, path, fmt, **kw):
        if "alpha" in kw["title"]:
            raise ValueError("no ink")
        return whole(self, fig, path, fmt, **kw)

    monkeypatch.setattr(BarBatchExportPanel, "_save_figure", fails)
    said = _make(ctx, tmp_path / "failed", [BAR, LINE])
    assert [r["kind"] for r in said["runs"]] == [LINE] and os.listdir(tmp_path / "failed") == ["line_mcherry"]
    reasons = [r["reason"] for r in said["not_made"] if r["kind"] == BAR]
    assert any("no ink" in r for r in reasons) and any("were not kept" in r for r in reasons)
    with pytest.raises(Refused, match="No figure could be made, and nothing was written.*no ink"):
        _make(ctx, tmp_path / "none", [BAR])
    assert not (tmp_path / "none").exists()
    _assert_same(ctx, before)


def test_what_a_request_leaves_open_and_what_only_one_kind_has(gated, tmp_path, monkeypatch):
    from pathlib import Path
    from types import SimpleNamespace

    from review.features.agent import batch_export as asked
    from review.features.agent._batch_page import MODES, BatchPage, _build_panel

    ctx, _folder = gated
    # With no channel named: what the page's own form of each kind opens on.
    channel, was = ctx.state.channel, ctx.state.channel.active_channel
    for active in ("gfp", "mcherry"):
        channel.active_channel = active
        said = _make(ctx, tmp_path / f"all_{active}", [LINE, CELLS], channels=[], settings={"fmt": "svg"})
        assert [(r["kind"], r["channel"], r.get("channel_y")) for r in said["runs"]] == [
            (LINE, active, None), (CELLS, "gfp", "mcherry")]
        for run in said["runs"]:
            panel = _build_panel(ctx, MODES[run["kind"]].key, None)
            assert [pick.channel for pick in panel._picks.values()] == [c for c in (run["channel"], run.get("channel_y")) if c]
            panel.deleteLater()
    channel.active_channel = was
    assert _make(ctx, tmp_path / "y", [CELLS], channels=[], channel_y="gfp")["runs"][0]["channel_y"] == "gfp"
    # The page's channel is none of the images', or the dataset has one channel.
    with monkeypatch.context() as patch:
        patch.setattr(channel, "active_image_channel", "mcherry")
        assert asked._channel_of_the_page(ctx, "Segmentation (side views)") == "mcherry"
        patch.setattr(channel, "active_image_channel", "gone")
        assert asked._channel_of_the_page(ctx, "Segmentation (side views)") == "gfp"
        patch.setattr(channel, "fluor_channels", ["gfp"])
        patch.setattr(channel, "ratio_metrics", [])
        assert asked._second_channel(ctx) == "gfp"
    # What all runs say alike is said once, and what they do not by each.
    assert [s["name"] for s in said["settings_in_force"]] == ["fmt"] and "settings_in_force" not in said["runs"][0]
    assert said["time_correction"] is None
    rows = [{"n": 1, "same": 5}, {"n": 2, "same": 5}]
    assert (asked._once(rows, "same"), asked._once(rows, "n"), rows) == (5, None, [{"n": 1}, {"n": 2}])
    assert "Z99" in _refused(ctx, tmp_path / "n", [BAR], groups=[*GROUPS, type(GROUPS[0])("more", ["Z99"])])
    assert "Nanowells does not use cells" in _why(asked, ctx, ["Nanowells"], cells=CellRules())
    # A file nobody put there is none.
    (tmp_path / "mac").mkdir()
    (tmp_path / "mac" / ".DS_Store").write_text("x")
    assert _make(ctx, tmp_path / "mac", [LINE])["all_made"]
    # Two channels whose names make one folder name.
    pair = [SimpleNamespace(mode=MODES[BAR], channel=c, channel_y=None, kind=BAR) for c in ("a b", "A.b")]
    assert [f.name for f in asked._folders(Path(tmp_path), pair)] == ["bar_a_b", "bar_A_b_2"]
    # One run refused when its turn comes: the other is made, and the answer is of both.
    whole = BatchPage.run

    def run(self, *a, **k):
        if self.wanted.kind == BAR:
            raise Refused("the cells changed")
        return whole(self, *a, **k)

    monkeypatch.setattr(BatchPage, "run", run)
    said = _make(ctx, tmp_path / "half", [BAR, LINE])
    assert said["not_made"] == [{"kind": BAR, "channel": "mcherry", "reason": "the cells changed"}] and not said["all_made"]
    assert [r["kind"] for r in said["runs"]] == [LINE]


def _why(asked, ctx, kinds, **params) -> str:
    """The refusal of a kind this dataset has no data for."""
    with pytest.raises(Refused) as said:
        asked._check_shape(ctx, BatchExport(kinds=kinds, destination="/x", groups=GROUPS, **params))
    return str(said.value)


def test_the_answer_says_which_hour_each_figure_prints(gated, tmp_path, monkeypatch):
    from matplotlib.text import Text

    from review.features.batch_export.base_panel import BatchExportPanel

    ctx, _folder = gated
    written: dict[str, str] = {}
    whole = BatchExportPanel._save_figure

    def spy(self, fig, path, fmt, **kw):
        fig.canvas.draw()
        written[path.name] = " | ".join(t.get_text() for t in fig.findobj(Text) if t.get_visible())
        return whole(self, fig, path, fmt, **kw)

    monkeypatch.setattr(BatchExportPanel, "_save_figure", spy)
    was = ctx.state.plot.time_scale, ctx.state.plot.time_offset
    ctx.state.plot.time_scale, ctx.state.plot.time_offset = 4.0, 2.0
    try:
        one = _make(ctx, tmp_path / "one", [BAR, CELLS, POINTS], channel_y="gfp", timepoints_h=[24.0])
        assert len(written) == 6 and all("98 h" in text for text in written.values()), written
        assert not any("24 h" in text for text in written.values()), written
        written.clear()
        several = _make(ctx, tmp_path / "several", [CELLS, POINTS], channel_y="gfp", settings={"sc_split_tp": False})
    finally:
        ctx.state.plot.time_scale, ctx.state.plot.time_offset = was
    said = one["time_correction"]
    assert [(t["timepoint_h"], t["corrected_h"]) for t in said["timepoints"]] == [(24.0, 98.0)]
    assert said["figures_print"] == {BAR: "corrected_h", CELLS: "corrected_h", POINTS: "corrected_h"}
    assert said["tables_and_file_names_have"] == "timepoint_h" and "t24" in one["runs"][0]["files"]["zeta"][0]
    assert several["figures_made"] == len(written) == 4
    assert all("× 4 + 2" in text for text in written.values()), written
    assert "98 h" in written["scatter_aggregate_alpha_all_tps.png"]
    assert not any("24 h" in text or "48 h" in text for text in written.values()), written
    # A figure of several timepoints has no point where there was no cell to count, and does not say so.
    cells, points = several["runs"]
    assert points["timepoints_with_no_value"] == {
        "scatter_aggregate_zeta_all_tps.png": {"zeta": [0.0]}, "scatter_aggregate_alpha_all_tps.png": {"alpha": [0.0, 48.0]}}
    assert cells["timepoints_with_no_value"] == {
        "scatter_cells_zeta_all_tps.png": {"zeta": [0.0]}, "scatter_cells_alpha_all_tps.png": {"alpha": [0.0, 48.0]}}


def test_no_cutoff_is_an_empty_cell_and_not_a_share_of_one(gated, tmp_path):
    from review.features.agent import batch_export as asked

    ctx, _folder = gated
    # Taken off for the request, the other channel staying at the cutoff All-Well starts it at.
    said = _make(ctx, tmp_path / "o", [BAR, LINE], channels=["gfp"], settings={"property": "Mean Intensity"},
                 cells=CellRules(on_cutoffs={"gfp": None}))
    assert said["cells_counted"]["gfp"]["on_cutoff"] is None and "No ON cutoff was applied for gfp." in said["cells_counted"]["gfp"]["in_words"]
    ctx.state.cell_gating.thresh_frac_on.pop("mcherry")
    both = _make(ctx, tmp_path / "b", [LINE], channels=["mcherry", "gfp"], cells=CellRules(on_cutoffs={"gfp": None}))
    assert [{r["threshold"] and float(r["threshold"]) for r in _table(f"{run['folder']}/batch_zeta.csv")} for run in both["runs"]] == [{50.0}, {""}]
    gating = ctx.state.cell_gating
    gating.use_scatter_thresh = True
    assert "on_cutoff_is_the_starting_one" not in asked._counted(ctx, "gfp", False), "a cell is ON inside the gates"
    gating.use_scatter_thresh = False
    dapi = _make(ctx, tmp_path / "d", [LINE], channels=["dapi"])
    assert dapi["cells_counted"]["dapi"]["on_cutoff"] is None and "no ON cutoff saved for dapi" in dapi["cells_counted"]["dapi"]["in_words"][-1]
    said["runs"] += dapi["runs"]
    for run in said["runs"]:
        for name in [n for names in run["files"].values() for n in names]:
            for row in _table(f"{run['folder']}/{name[:-4]}.csv"):
                assert {row[c] for c in ("threshold", "fraction_above_threshold", "fraction_sem", "events_total",
                                         "events_per_replicate_mean", "events_per_replicate_sem")} == {""}, row
    given = _make(ctx, tmp_path / "p", [LINE], channels=["gfp"], cells=CellRules(on_cutoffs={"gfp": 200.0}))
    rows = _table(f"{given['runs'][0]['folder']}/batch_zeta.csv")
    assert {float(r["threshold"]) for r in rows} == {200.0} and rows[0]["fraction_above_threshold"] != ""


def test_every_control_of_the_page_is_offered_or_a_field_or_withheld(gated):
    from review.features.agent._batch_page import FIELDS, MODES, PAGE, WITHHELD, Wanted, _named, batch_page

    ctx, _folder = gated
    _give_doses(ctx)
    for kind, mode in MODES.items():
        if kind == "Nanowells":         # on a nanowell plate, in test_agent_batch_export_modes_app
            continue
        wanted = Wanted(kind, {"zeta": ["zeta"]}, NAMES, list(TPS), "" if mode.no_cells else "mcherry",
                        "gfp" if mode.two_channels else None, variable="dose" if mode.needs_variable else "")
        with batch_page(ctx, wanted) as page:
            on_it = {_named(page.panel, b.spec).id for b in page.panel._cmd_binder.controls() if b.spec.valued}
        assert len(on_it) > (3 if mode.no_cells else 12)
        said = ctx.features.query("agent.list_settings", ctx, ListSettings(kind=PAGE + kind, channel=None if mode.no_cells else "mcherry"))
        listed = {name for group in said["groups"] for name in json.dumps(group).split('"')}
        assert on_it - listed - set(FIELDS) - set(WITHHELD) == set(), kind


def test_the_runs_groups_are_the_datasets_or_the_ones_asked_for(gated, tmp_path):
    """A group of the dataset's own keeps its color; other groups are not split by the plot's Group by; the unit asked for
    is the page's; and a figure of chosen timepoints lists the cells of those alone."""
    from dataclasses import replace
    from pathlib import Path

    from review.features.agent import batch_export as asked
    from review.features.agent._batch_page import batch_page
    from review.features.response.controller import numeric_variables

    ctx, _folder = gated
    _give_doses(ctx)
    for name, wells in (("zeta", ["B02", "B01"]), ("alpha", ["A02"])):
        ctx.window._sel_add(name=name, wells=wells, replicates=None, source="user", make_current=True)
    for selection, color in zip(ctx.state.selection.selections, ("#123456", "#654321"), strict=True):
        selection["color"] = color
    own = [type(GROUPS[0])("zeta", ["B02", "B01"]), type(GROUPS[0])("alpha", ["A02"])]
    ctx.state.plot.group_by_variable = numeric_variables(ctx)[0].id
    ctx.state.plot.use_fov_replicates = False

    def drawn(groups, **params):
        (wanted,) = asked._wanted(ctx, BatchExport(kinds=[LINE], destination="/x", channels=["gfp"], groups=groups, **params))
        with batch_page(ctx, replace(wanted, of_the_page=False)) as page:
            sets = [rs for g in page.panel._groups for rs in g.members]
            return wanted.new_groups, [(rs.name, sorted(rs.wells)) for rs in sets], [s["color"] for s in ctx.state.selection.selections], ctx.state.plot.use_fov_replicates

    asked_for = [("zeta", ["B01", "B02"]), ("alpha", ["A02"])]
    other = drawn([type(GROUPS[0])("zeta", ["B01"])], replicate_unit="field")
    assert (other[0], other[1], other[3]) == (True, [("zeta", ["B01"])], True)
    ctx.state.plot.group_by_variable = ""
    new, groups, colors, by_field = drawn(own)
    assert (new, groups, colors, by_field) == (False, asked_for, ["#123456", "#654321"], False)
    said = _make(ctx, tmp_path / "cells", [CELLS], channel_y="gfp", timepoints_h=[24.0], settings={"cell_rows": True, "sc_split_tp": False})
    rows = [r for f in Path(said["runs"][0]["folder"]).glob("*_cells.csv") for r in _table(f)]
    assert rows and {float(r["timepoint_hours"]) for r in rows} == {24.0}


@pytest.mark.parametrize("tab", ["plot", "bar"])
def test_a_tabs_own_table_has_no_share_where_no_cutoff_is_set(gated, tmp_path, monkeypatch, tab):
    from review.features.export import service

    ctx, _folder = gated
    monkeypatch.setattr(service, "ask_save_csv", lambda *_a, **_k: str(tmp_path / f"{tab}.csv"))
    ctx.window._sel_add(name="zeta", wells=["B01", "B02"], replicates=None, source="user", make_current=True)
    export = {"plot": service.export_plot_data, "bar": service.export_bar_plot_data}[tab]
    for unset in (False, True):
        monkeypatch.setattr(service, "on_cut_not_set", lambda *_a, _unset=unset, **_k: _unset)
        export(ctx)
        rows = _table(tmp_path / f"{tab}.csv")
        assert rows and all((r["threshold"] == "") is unset for r in rows)
