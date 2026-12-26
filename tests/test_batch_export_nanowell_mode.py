"""Batch Export's Nanowells mode (tracker I4): per export group, the chosen view per metric and a summary CSV.

Driven through the real panel constructor and the real run, on a real nanowell run's output. What is pinned is the
half that is this mode's: the figures are drawn by the page's own ``draw_view`` with the group's wells and the
panel's choices (asserted at that call, the boundary), one file per metric — per well on the Array map — the CSV
carries the page's own summary numbers and names a group's well that has no nanowell table, and a gallery record
restores to the figure's view rather than to the page's.
"""

from __future__ import annotations

import csv

import pytest

pytest.importorskip("PySide6")

from review.domain.batch_models import BarGroup  # noqa: E402
from tests.test_nanowell_review_load import run_with_a_cell  # noqa: E402,F401  (module fixture)


@pytest.fixture
def panel(qtbot, run_with_a_cell, tmp_path):  # noqa: F811

    from review.features.batch_export.nanowell_panel import NanowellBatchExportPanel
    from review.features.nanowell.subset_compute import Subset
    from tests._minimal_shell import load_dataset, minimal_shell

    ctx, window = minimal_shell(qtbot)
    window._ctx, window._app_state, window._features = ctx, ctx.state, ctx.features
    load_dataset(ctx, run_with_a_cell)
    ctx.state.feature_slice("nanowell").subset = Subset()     # the run holds one cell: the default would leave none
    p = NanowellBatchExportPanel(ctx, window)
    p._groups = [BarGroup("Drug A", solo_wells=["A01", "B07"])]   # B07 has no nanowell table
    p._out_dir_edit.setText(str(tmp_path / "export"))
    p._out_dir_edit.editingFinished.emit()
    for box, key in zip(p._metric_list.boxes(), p._metric_list.keys(), strict=True):
        box.setChecked(key in ("n", "c"))
    p._threshold_edits["n"].setText("2")             # every ticked metric needs its cut (tracker I9)
    p._threshold_edits["n"].editingFinished.emit()
    p._threshold_edits["c"].setText("0.15")
    p._threshold_edits["c"].editingFinished.emit()
    return p, ctx


def _drawn(monkeypatch):
    """Spy on the page's composition, still drawing through it."""
    from review.features.batch_export import nanowell_panel
    from review.features.nanowell import controller

    calls = []
    real = controller.draw_view

    def spy(fig, view, *args, **kwargs):
        calls.append({"view": view, **{k: kwargs[k] for k in ("metric", "groups", "well", "tableless", "cohort",
                                                                  "moving")},
                      "moving_centred": kwargs.get("moving_centred", False)})
        return real(fig, view, *args, **kwargs)

    monkeypatch.setattr(nanowell_panel, "_draw_view", spy)     # the panel's own handle on it
    return calls


def test_each_metric_is_the_page_s_figure_of_the_group_and_the_csv_holds_the_page_s_summary(panel, tmp_path,
                                                                                             monkeypatch):
    from review.features.nanowell.collect import load_nanowell_data
    from review.features.nanowell.distribution_compute import wells_summary
    from review.features.nanowell.series_compute import site_metrics

    p, ctx = panel
    calls = _drawn(monkeypatch)
    p._run_batch()
    out = tmp_path / "export"
    assert sorted(f.name for f in out.glob("nanowell_*")) == [
        "nanowell_Drug_A_c.png", "nanowell_Drug_A_n.png", "nanowell_Drug_A_summary.csv"]
    assert [(c["view"], c["metric"], c["groups"], c["tableless"]) for c in calls] == [
        ("distribution", "n", {"A01": ["A01"]}, ["B07"]), ("distribution", "c", {"A01": ["A01"]}, ["B07"])]
    rows = list(csv.DictReader((out / "nanowell_Drug_A_summary.csv").open()))
    data = load_nanowell_data(ctx.state.dataset.data_dir)
    expected = wells_summary(site_metrics(data, "earliest"), ["A01"], "n", channels=data.channels,
                             responding_above=2.0)
    n_rows = [r for r in rows if r["metric"] == "n"]
    assert [(r["well"], r["timepoint"], int(r["n_sites"]), int(r["n_used"]), float(r["median"]),
             float(r["fraction_responding"]), r["responding_above"]) for r in n_rows] == [
        (w, t, s, u, m, f, "2.0") for w, t, s, u, m, f in
        expected[["well", "timepoint", "n_sites", "n_used", "median", "fraction_responding"]].itertuples(index=False)]
    assert {r["metric"] for r in rows if r["well"] == "A01"} == {"n", "c"}
    assert [r["note"] for r in rows if r["well"] == "B07"] == ["no nanowell table"]


def test_the_array_map_writes_one_figure_per_well(panel, tmp_path, monkeypatch):
    p, _ctx = panel
    calls = _drawn(monkeypatch)
    p._view_cb.setCurrentIndex(p._view_cb.findData("array"))
    p._run_batch()
    assert sorted(f.name for f in (tmp_path / "export").glob("*.png")) == [
        "nanowell_Drug_A_c_A01.png", "nanowell_Drug_A_n_A01.png"]
    assert [(c["view"], c["well"]) for c in calls] == [("array", "A01"), ("array", "A01")]
    # Drawn as the lattice map, and its gallery record restores those layers, not whatever the page was left on.
    from review.features.nanowell.state import ArrayLayers

    assert p._figure_view.get("layers") == ArrayLayers.preset("map")


def test_a_group_with_no_nanowell_table_is_skipped_and_says_so(panel, tmp_path):
    p, _ctx = panel
    p._groups = [BarGroup("Empty", solo_wells=["B07"]), BarGroup("Drug A", solo_wells=["A01"])]
    p._run_batch()
    assert sorted(f.name for f in (tmp_path / "export").glob("nanowell_*.png")) == [
        "nanowell_Drug_A_c.png", "nanowell_Drug_A_n.png"]


def test_a_gallery_record_restores_the_figure_s_view_and_the_page_is_not_moved(panel):
    p, ctx = panel
    st = ctx.state.feature_slice("nanowell")
    st.view, st.metric = "distribution", "n"
    from review.features.nanowell.state import ArrayLayers

    page_layers = st.layers
    p._figure_view = {"view": "array", "metric": "c", "axis": "time", "baseline": "earliest",
                      "cohort": True, "well": "A01", "timepoint": "0h", "layers": ArrayLayers.preset("map")}
    seen = {}

    def capture(ctx_, tab):
        seen.update(view=st.view, metric=st.metric, cohort=st.cohort, well=st.well, tab=tab,
                    positions=st.layers.positions)
        return {}, {}

    import review.features.batch_export.base_panel as base

    original = base._capture_params
    base._capture_params = capture
    try:
        p._capture_group_params(p._groups[0], None)
    finally:
        base._capture_params = original
    assert seen == {"view": "array", "metric": "c", "cohort": True, "well": "A01", "tab": "Nanowells",
                    "positions": "lattice"}
    assert (st.view, st.metric, st.cohort, st.layers) == ("distribution", "n", False, page_layers)


def test_a_group_s_replicate_sets_stay_sets_and_its_solo_wells_stand_alone():
    """The grouping the page draws: a set keeps its wells together, a solo well is its own group, and a well with
    no nanowell table is left out of both (it is named on the figure and in the CSV instead)."""
    from review.domain.batch_models import ReplicateSet
    from review.features.batch_export.nanowell_panel import NanowellBatchExportPanel

    from types import SimpleNamespace

    grp = BarGroup("G", members=[ReplicateSet("Drug", ["A01", "A02", "H12"])], solo_wells=["B03", "A02", "C09"])
    ctx = SimpleNamespace(state=SimpleNamespace(dataset=SimpleNamespace(well_labels={}, well_paths={}),
                                                selection=SimpleNamespace(variables=None)))
    groups = NanowellBatchExportPanel._figure_groups(SimpleNamespace(_ctx=ctx), grp, {"A01", "A02", "B03"})
    assert groups == {"Drug": ["A01", "A02"], "B03": ["B03"]}
    # A labelled well is named as the page names it, by its label.
    ctx.state.dataset.well_labels = {"B03": "Vehicle"}
    groups = NanowellBatchExportPanel._figure_groups(SimpleNamespace(_ctx=ctx), grp, {"A01", "A02", "B03"})
    assert groups == {"Drug": ["A01", "A02"], "Vehicle": ["B03"]}


def test_an_array_map_at_a_timepoint_the_well_lacks_says_so(panel, tmp_path, monkeypatch):
    """A batch run asked for one timepoint; a well not imaged then gets a figure saying that, not the map's
    "no addressed nanowells" placeholder (a different claim) and not another timepoint's map."""
    from review.features.batch_export import nanowell_panel

    p, _ctx = panel
    calls = _drawn(monkeypatch)
    messages = []
    monkeypatch.setattr(nanowell_panel, "_render_message", lambda fig, text, gid: messages.append(text))
    p._view_cb.setCurrentIndex(p._view_cb.findData("array"))
    # The list offers the dataset's own timepoints once the Nanowells page has read them; this fixture's page has not,
    # so the run's one timepoint is put to the state as the page's list would offer it.
    p._cmd_binder.write("nanowell.timepoint", "48h")
    p._run_batch()
    assert calls == []
    assert messages == ["A01 has no timepoint 48h: it was not imaged then, so there is no map to draw."] * 2


def test_unreadable_nanowell_tables_are_refused_with_the_reason(panel, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    from review.features.batch_export import nanowell_panel
    from review.features.nanowell.collect import NanowellSchemeError

    p, ctx = panel
    ctx.state.feature_slice("nanowell").data = None

    def boom(_path, **_kw):
        raise NanowellSchemeError("scheme_version 9 is not one this version reads")

    shown = []
    monkeypatch.setattr(nanowell_panel, "_load_nanowell_data", boom)
    monkeypatch.setattr(QMessageBox, "warning", lambda _parent, title, text: shown.append((title, text)))
    assert p._load("earliest", ["A01"]) is None
    assert shown and "scheme_version 9" in shown[0][1]


def test_tables_loaded_by_load_into_are_reused_by_the_batch_run(panel, monkeypatch):
    """Roll-up review X16: ``load_into`` left ``loaded_for`` as ``None``, and the batch run indexed it. It records
    what it loaded, as the page's own load does, and the batch run reuses those tables instead of reading again."""
    from review.features.batch_export import nanowell_panel
    from review.features.nanowell import controller

    p, ctx = panel
    st = ctx.state.feature_slice("nanowell")
    controller.load_into(st, ctx.state.dataset.data_dir)
    assert st.loaded_for == (str(ctx.state.dataset.data_dir), "earliest")
    monkeypatch.setattr(nanowell_panel, "_load_nanowell_data", lambda _path, **_kw: pytest.fail("read the tables again"))
    data, _metrics, _note = p._load("earliest", st.data.wells)
    assert data is st.data
    controller.set_baseline(st, "first_measurable")
    assert st.loaded_for == (str(ctx.state.dataset.data_dir), "first_measurable")


def test_a_batch_run_reads_the_wells_it_exports_when_the_page_has_not(panel, monkeypatch):
    """The Nanowells page reads only the wells it draws, so its tables need not hold a batch run's wells: the run
    reads exactly its own then, and uses the page's tables only when they hold every one of them."""
    from review.features.batch_export import nanowell_panel
    from review.features.nanowell.collect import load_nanowell_data

    p, ctx = panel
    st = ctx.state.feature_slice("nanowell")
    data_dir = ctx.state.dataset.data_dir
    st.data, st.loaded_for = load_nanowell_data(data_dir, wells=[]), (str(data_dir), "earliest")
    asked = []
    monkeypatch.setattr(nanowell_panel, "_load_nanowell_data",
                        lambda path, wells=None: asked.append(wells) or load_nanowell_data(path, wells=wells))
    data, _metrics, _note = p._load("earliest", ["A01", "B07"])
    assert asked == [["A01", "B07"]] and data.wells == ["A01"]       # B07 has no table, so it is not read
    st.data = data
    assert p._load("earliest", ["A01", "B07"])[0] is data and len(asked) == 1     # now held: not read again


def test_a_batch_whose_wells_have_no_nanowell_table_says_so_rather_than_raising(panel, monkeypatch):
    """Only the batch's wells are read, so when none of them has a table the loaded data holds no site and the
    metrics were computed over nothing: ``KeyError: 'state'``."""
    from PySide6.QtWidgets import QMessageBox

    p, ctx = panel
    ctx.state.feature_slice("nanowell").data = None
    shown = []
    monkeypatch.setattr(QMessageBox, "warning", lambda _parent, title, text: shown.append((title, text)))
    assert p._load("earliest", ["B07"]) is None                      # B07 has no nanowell table
    assert shown and "None of the groups' wells has a nanowell table" in shown[0][1]


def test_the_page_s_subset_is_used_and_the_csv_is_of_the_nanowells_kept(panel, tmp_path, monkeypatch):
    """The run's one cell sits in nanowell (1, 2) at 0h, so "≥1 cell at baseline" keeps that nanowell alone: the
    figure is drawn with the page's subset and every CSV row counts one nanowell, naming the subset."""
    from review.features.nanowell.subset_compute import Subset

    p, ctx = panel
    st = ctx.state.feature_slice("nanowell")
    st.subset = Subset.starting(1, None)
    p.window().show()                                           # the page's subset is named on show
    p.show()
    assert p._subset_label.text() == "Starting cells ≥1"
    calls = []
    from review.features.batch_export import nanowell_panel
    from review.features.nanowell import controller

    real = controller.draw_view
    monkeypatch.setattr(nanowell_panel, "_draw_view",
                        lambda fig, view, *a, **k: calls.append(k["subset"]) or real(fig, view, *a, **k))
    p._run_batch()
    assert calls == [Subset.starting(1, None)] * 2
    rows = [r for r in csv.DictReader((tmp_path / "export" / "nanowell_Drug_A_summary.csv").open())
            if r["well"] == "A01"]
    assert rows and {int(r["n_sites"]) for r in rows} == {1}
    assert {r["subset"] for r in rows} == {"Starting cells ≥1"}
    assert all(r["note"].startswith("Starting cells ≥1 (count at the earliest timepoint): 1 of ") for r in rows)


def test_the_moving_average_reaches_the_figure_and_the_csv_says_which_window_each_row_used(panel, tmp_path,
                                                                                          monkeypatch):
    """The panel's window is passed to the page's composition, and the summary is the page's summary at that
    window — not the measured one, which a run that dropped the setting on the way to the CSV would write."""
    from review.features.nanowell.collect import load_nanowell_data
    from review.features.nanowell.distribution_compute import wells_summary
    from review.features.nanowell.series_compute import site_metrics

    p, ctx = panel
    calls = _drawn(monkeypatch)
    assert p._run_settings()["moving"] == 0
    p._moving_spin.setValue(2)
    p._run_batch()
    assert [c["moving"] for c in calls] == [2, 2]
    rows = [r for r in csv.DictReader((tmp_path / "export" / "nanowell_Drug_A_summary.csv").open())
            if r["metric"] == "n" and r["well"] == "A01"]
    data = load_nanowell_data(ctx.state.dataset.data_dir)
    expected = wells_summary(site_metrics(data, "earliest"), ["A01"], "n", channels=data.channels, moving=2)
    measured = wells_summary(site_metrics(data, "earliest"), ["A01"], "n", channels=data.channels)
    assert list(expected["n_used"]) != list(measured["n_used"])          # the fixture can tell the two apart
    assert [(r["timepoint"], int(r["n_used"]), r["moving_average"]) for r in rows] == [
        (t, int(u), "2") for t, u in zip(expected["timepoint"], expected["n_used"])]


def test_a_centred_window_reaches_the_figure_and_the_csv(panel, tmp_path, monkeypatch):
    """The panel's Centred choice is passed to the page's composition with the odd window it allows, and the
    summary is the page's centred summary, its rows saying which kind of window they used."""
    from review.features.nanowell.collect import load_nanowell_data
    from review.features.nanowell.distribution_compute import wells_summary
    from review.features.nanowell.series_compute import site_metrics

    p, ctx = panel
    calls = _drawn(monkeypatch)
    p._moving_kind_cb.setCurrentIndex(p._moving_kind_cb.findData(True))
    p._moving_spin.setValue(4)
    assert (p._run_settings()["moving"], p._run_settings()["moving_centred"]) == (3, True)
    p._run_batch()
    assert [(c["moving"], c["moving_centred"]) for c in calls] == [(3, True), (3, True)]
    rows = [r for r in csv.DictReader((tmp_path / "export" / "nanowell_Drug_A_summary.csv").open())
            if r["metric"] == "n" and r["well"] == "A01"]
    data = load_nanowell_data(ctx.state.dataset.data_dir)
    expected = wells_summary(site_metrics(data, "earliest"), ["A01"], "n", channels=data.channels, moving=3,
                             moving_centred=True)
    assert [(r["timepoint"], int(r["n_used"]), r["moving_average"], r["moving_average_window"]) for r in rows] == [
        (t, int(u), "3", "centred") for t, u in zip(expected["timepoint"], expected["n_used"])]


def test_a_well_excluded_on_the_page_is_still_drawn_by_its_batch_group(panel, tmp_path, monkeypatch):
    """Tracker L16, declined: the page's *Exclude* applies to the page only — "the well stays in the rest of
    Review" — and a batch group draws the wells the user put in it. Pinned so that changing it is a decision, not
    a drift: with A01 excluded on the page, the group's figures and its CSV still hold A01."""
    p, ctx = panel
    ctx.state.feature_slice("nanowell").excluded_wells = ["A01"]
    calls = _drawn(monkeypatch)
    p._run_batch()
    assert [c["groups"] for c in calls] == [{"A01": ["A01"]}] * 2
    rows = list(csv.DictReader((tmp_path / "export" / "nanowell_Drug_A_summary.csv").open()))
    assert {r["metric"] for r in rows if r["well"] == "A01"} == {"n", "c"}


def test_the_baseline_s_window_reaches_the_figure_and_the_csv_says_which_window_each_row_used(panel, tmp_path,
                                                                                             monkeypatch):
    """The panel's baseline window goes to the page's composition and into the summary, which is the page's
    summary at that window. Under a named later timepoint it is used (under Earliest and First measurable there is
    no measured timepoint before the baseline, so it is off); the CSV's column names it per row, and a metric that
    is not a fold change says none."""
    from review.features.nanowell.collect import load_nanowell_data
    from review.features.nanowell.distribution_compute import wells_summary

    from review.features.batch_export import nanowell_panel
    from review.features.nanowell.series_compute import site_metrics

    p, ctx = panel
    calls = []
    from review.features.nanowell import controller
    real = controller.draw_view
    monkeypatch.setattr(nanowell_panel, "_draw_view", lambda fig, view, *a, **kw: (
        calls.append(kw["baseline_moving"]), real(fig, view, *a, **kw))[1])
    for box, key in zip(p._metric_list.boxes(), p._metric_list.keys(), strict=True):
        box.setChecked(key in ("n", "count_fc"))
    p._threshold_edits["count_fc"].setText("1")
    p._threshold_edits["count_fc"].editingFinished.emit()
    # The combo lists the dataset's own timepoints once the Nanowells page has read them; this fixture's page has
    # not, so the run's one timepoint is offered as the page would offer it.
    later = nanowell_panel._baseline_at("0h")
    p._cmd_binder.write("nanowell.baseline", later)
    p._moving_spin.setValue(2)
    p._baseline_moving_spin.setValue(2)
    assert p._run_settings()["baseline_moving"] == 2
    p._run_batch()
    assert calls == [2, 2]
    rows = list(csv.DictReader((tmp_path / "export" / "nanowell_Drug_A_summary.csv").open()))
    fold = [r for r in rows if r["metric"] == "count_fc" and r["well"] == "A01"]
    counts = [r for r in rows if r["metric"] == "n" and r["well"] == "A01"]
    assert fold and {r["baseline_moving_average"] for r in fold} == {"2"}
    assert counts and {r["baseline_moving_average"] for r in counts} == {""}
    data = load_nanowell_data(ctx.state.dataset.data_dir)
    metrics = site_metrics(data, later)
    expected = wells_summary(metrics, ["A01"], "count_fc", channels=data.channels, moving=2, baseline_moving=2)
    single = wells_summary(metrics, ["A01"], "count_fc", channels=data.channels, moving=2)
    assert list(expected["excluded"]) != list(single["excluded"])       # the fixture can tell the two apart
    said = ["; ".join(f"{k}: {v}" for k, v in sorted(d.items())) for d in expected["excluded"]]
    assert [r["excluded"] for r in fold] == said


def test_a_batch_run_leaves_out_nanowells_under_the_qc_layer_s_rim_focus_rule(panel, monkeypatch):
    """An export must never count a nanowell the page shows as out of focus: the run computes the metrics with the
    QC layer's rim focus rule — the one switch the page and every other tab follow — whatever it is set to."""
    from review.features.batch_export import nanowell_panel
    from review.domain import nanowell_rim_focus as rfc

    p, ctx = panel
    from review.features.qc.controller import get_qc_params

    base = get_qc_params(ctx)
    ctx.state.qc.params = base.with_updates(exclude_soft_nanowells=True, nanowell_focus_fraction=0.6)
    seen = []
    real = nanowell_panel._site_metrics

    def spy(data, baseline, gate=None, focus=None):
        seen.append(focus)
        return real(data, baseline, gate, focus)

    monkeypatch.setattr(nanowell_panel, "_site_metrics", spy)
    assert p._load("earliest", ["A01"]) is not None
    assert seen == [rfc.RimFocusRule(True, 0.6)]
    ctx.state.qc.params = base.with_updates(exclude_soft_nanowells=False, nanowell_focus_fraction=0.6)
    p._load("earliest", ["A01"])
    assert seen[-1] == rfc.RimFocusRule(False, 0.6) and not seen[-1].active()


def test_a_well_the_subset_empties_is_a_row_of_the_csv(panel, tmp_path):
    """The default Subset asks for 6 starting cells and the run's one nanowell has one, so nothing of A01 is
    summarised: the file says so in a row, instead of leaving the well out as if it had not been asked for."""
    from review.features.nanowell.subset_compute import DEFAULT

    p, ctx = panel
    ctx.state.feature_slice("nanowell").subset = DEFAULT
    p._run_batch()
    rows = list(csv.DictReader((tmp_path / "export" / "nanowell_Drug_A_summary.csv").open()))
    assert [(r["well"], r["note"], r["subset"]) for r in rows] == [
        ("B07", "no nanowell table", ""), ("A01", "no nanowell in the subset", DEFAULT.label())]


def test_a_batch_figure_names_the_page_s_saved_subset_on_itself(panel, tmp_path, monkeypatch):
    """A batch figure is a file read away from the page, so it says which subset it is of — by the name the page
    saved it under — and the panel says the same before the run."""
    from review.features.batch_export import nanowell_panel
    from review.features.nanowell import controller
    from review.features.nanowell.subset_compute import Subset

    p, ctx = panel
    st = ctx.state.feature_slice("nanowell")
    st.subset = Subset.starting(1, None)
    st.saved_subsets = {"Occupied": Subset.starting(1, None)}
    p.window().show()
    p.show()
    assert p._subset_label.text() == "“Occupied”: Starting cells ≥1"
    stamps = []
    real = controller.draw_view

    def spy(fig, view, *a, **k):
        drawn = real(fig, view, *a, **k)
        stamps.append([t.get_text() for t in fig.texts if t.get_gid() == "nw-subset-label"])
        return drawn

    monkeypatch.setattr(nanowell_panel, "_draw_view", spy)
    p._run_batch()
    assert stamps == [["Subset: “Occupied”"]] * 2


def test_the_nanowell_rows_write_the_options_a_run_reads_and_grey_what_a_view_does_not_use(panel):
    from review.features.batch_export.controls import NOT_THIS_VIEW

    p, _ctx = panel
    nw = p._nw
    assert (nw.view, nw.axis, nw.baseline, nw.moving, nw.subset, nw.metrics) == (
        "distribution", "time", "earliest", 1, True, frozenset({"n", "c"}))
    p._view_cb.setCurrentIndex(p._view_cb.findData("array"))
    assert nw.view == "array"
    for widget in (p._axis_cb, p._cohort_box, p._moving_spin, p._moving_kind_cb, p._baseline_moving_spin):
        assert not widget.isEnabled() and widget.toolTip().endswith(NOT_THIS_VIEW)
    assert p._tp_cb.isEnabled()
    p._view_cb.setCurrentIndex(p._view_cb.findData("trajectories"))
    p._moving_kind_cb.setCurrentIndex(p._moving_kind_cb.findData(True))
    assert nw.centred and p._moving_spin.singleStep() == 2
    p._moving_spin.setValue(3)
    p._subset_box.setChecked(False)
    settings = p._run_settings()
    assert (settings["view"], settings["moving"], settings["moving_centred"], settings["metrics"]) == (
        "trajectories", 3, True, ["n", "c"]) and not nw.subset
    assert set(p._threshold_edits) >= {"n", "c"} and not p._threshold_edits["count_fc"].isVisibleTo(p)


def _volume_panel(qtbot, tmp_path, *, volume: bool, voxels: bool = False):
    """The panel on a whole-volume run's output (``volume``) or on its 2-D twin, built by the real constructor."""
    from review.features.batch_export.nanowell_panel import NanowellBatchExportPanel
    from tests._minimal_shell import load_dataset, minimal_shell
    from tests.test_zstack_nanowell_volume_page import _write

    ctx, window = minimal_shell(qtbot)
    window._ctx, window._app_state, window._features = ctx, ctx.state, ctx.features
    out = _write(tmp_path / ("vol" if volume else "twin"), volume=volume)
    if voxels:                                   # a run that knew no voxel size writes volume_vox, not volume_um3
        import pandas as pd

        cells = pd.read_csv(out / "measurements_A01.csv").rename(columns={"volume_um3": "volume_vox"})
        cells.to_csv(out / "measurements_A01.csv", index=False)
    load_dataset(ctx, out)
    p = NanowellBatchExportPanel(ctx, window)
    p._groups = [BarGroup("Drug A", solo_wells=["A01"])]
    p._out_dir_edit.setText(str(tmp_path / "export"))
    p._out_dir_edit.editingFinished.emit()
    return p


def test_a_whole_volume_run_offers_cell_volume_and_draws_it_in_the_volume_wording(qtbot, tmp_path, monkeypatch):
    (tmp_path / "vol").mkdir()
    (tmp_path / "twin").mkdir()
    p = _volume_panel(qtbot, tmp_path, volume=True)
    offered = p._metric_offer()
    assert (offered.get("volume"), offered.get("volume_fc")) == ("Cell volume (mean per cell, µm³)",
                                                                 "Cell volume fold change")
    assert offered["c"] == "Confluence (on the locating plane)"          # the page's volume wording, not the 2-D one
    assert list(p._metric_list.keys()) == list(offered)                  # the tick list is the offer
    for box, key in zip(p._metric_list.boxes(), p._metric_list.keys(), strict=True):
        box.setChecked(key == "volume")
    p._threshold_edits["volume"].setText("150")
    p._threshold_edits["volume"].editingFinished.emit()
    calls = _drawn(monkeypatch)
    p._run_batch()
    # The metric is drawn as chosen: a default of "volume=True" or an unset flag would put Cell count in its place.
    assert [(c["view"], c["metric"]) for c in calls] == [("distribution", "volume")]
    assert [f.name for f in sorted((tmp_path / "export").glob("nanowell_*.png"))] == ["nanowell_Drug_A_volume.png"]
    twin = _volume_panel(qtbot, tmp_path, volume=False)
    assert not {"volume", "volume_fc"} & set(twin._metric_offer())
    assert twin._metric_offer()["c"] == "Confluence"


def test_a_voxel_only_run_is_worded_in_voxels_in_the_tick_list_the_cut_rows_and_the_warning(qtbot, tmp_path,
                                                                                         monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    (tmp_path / "vol").mkdir()
    p = _volume_panel(qtbot, tmp_path, volume=True, voxels=True)
    word = "Cell volume (mean per cell, voxels)"
    assert p._metric_offer()["volume"] == word                          # the tick list (and what the rows are built from)
    p._cmd_binder.refresh()                                              # runs the follow that words the cut rows
    assert p._threshold_edits["volume"]._cut_label.text() == word
    for box, key in zip(p._metric_list.boxes(), p._metric_list.keys(), strict=True):
        box.setChecked(key == "volume")
    shown = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: shown.append(a[2]))
    p._threshold_edits["volume"].setText("")
    p._threshold_edits["volume"].editingFinished.emit()
    p._run_batch()
    assert shown and word in shown[0]                                   # the "Responding above not set" warning


def test_the_mode_runs_on_its_worker_reads_its_tables_there_touches_no_widget_and_writes_what_the_inline_run_writes(
        panel, tmp_path, monkeypatch, qtbot):
    """The Nanowells mode reads its tables in its ``prepare`` step and draws in its jobs, both on the worker. The
    inline run is the reference (``ALLWELL_EXPORT_INLINE``, which the suite sets); the threaded run must write the
    same files, from a thread that is not the GUI thread, calling no widget there."""
    import threading

    from review.features.batch_export import nanowell_panel
    from tests._widgets_off_thread import watching_widgets

    p, _ctx = panel
    out = tmp_path / "export"
    p._run_batch()
    reference = {f.name: f.read_bytes() for f in out.glob("nanowell_*") if f.suffix == ".csv"}
    assert reference, "the inline run wrote no summary CSV"
    for f in out.iterdir():
        f.unlink()

    monkeypatch.setenv("ALLWELL_EXPORT_INLINE", "0")
    threads = []
    real_draw = nanowell_panel._draw_view
    monkeypatch.setattr(nanowell_panel, "_draw_view",
                        lambda *a, **k: threads.append(threading.current_thread()) or real_draw(*a, **k))
    with watching_widgets() as off_thread:
        p._run_batch()
        qtbot.waitUntil(lambda: p._export_run is None, timeout=60000)
    assert len(threads) == 2 and all(t is not threading.main_thread() for t in threads), [t.name for t in threads]
    assert off_thread == [], off_thread[:5]
    assert {f.name: f.read_bytes() for f in out.glob("nanowell_*") if f.suffix == ".csv"} == reference
    assert sorted(f.name for f in out.glob("nanowell_*.png")) == ["nanowell_Drug_A_c.png", "nanowell_Drug_A_n.png"]


def test_a_cancel_off_the_gui_thread_stops_after_the_figure_in_hand_not_at_the_end_of_the_group(panel, tmp_path, qtbot,
                                                                                                 monkeypatch):
    """One group, two metrics: one job that draws two figures. Run on its worker (the inline seam taken out), held
    inside the first figure while Cancel is pressed; the second metric is never drawn, and nothing is kept. A cancel
    that waited for the end of the job would draw both — every figure of an array map of a whole plate, in the
    worst case, before the window got its answer."""
    import threading

    from review.features.batch_export import nanowell_panel
    from review.features.nanowell import controller

    p, _ctx = panel
    monkeypatch.delenv("ALLWELL_EXPORT_INLINE", raising=False)
    reached, release = threading.Event(), threading.Event()
    drawn: list[threading.Thread] = []
    real = controller.draw_view

    def held(fig, view, *args, **kwargs):
        drawn.append(threading.current_thread())
        if len(drawn) == 1:
            reached.set()
            assert release.wait(30)
        return real(fig, view, *args, **kwargs)

    monkeypatch.setattr(nanowell_panel, "_draw_view", held)
    p._run_batch()
    qtbot.waitUntil(reached.is_set, timeout=60000)
    p._cancel_btn.click()
    release.set()
    qtbot.waitUntil(lambda: p._export_run is None, timeout=60000)

    assert drawn and drawn[0] is not threading.main_thread(), "the figure was drawn off the GUI thread"
    assert len(drawn) == 1, f"{len(drawn)} figures were drawn after the cancel; the second metric should never be"
    assert p._prog_lbl.text().startswith("Cancelled after 1 figure(s) drawn (0 of 1 export steps finished)"), (
        p._prog_lbl.text())
    out = tmp_path / "export"
    assert not out.exists() or not any(out.iterdir()), list(out.iterdir())
