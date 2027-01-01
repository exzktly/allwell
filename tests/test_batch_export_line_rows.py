"""The line export's CSV rows and the per-group job around them, without a panel."""

from __future__ import annotations

from contextlib import nullcontext
from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6")

from review.domain.baseline_reliability import REASON  # noqa: E402
from review.features.batch_export import _group_editor, _rows_compute, _run, line_panel  # noqa: E402
from review.features.batch_export._common import BarGroup  # noqa: E402
from review.features.export import service as export_service  # noqa: E402
from review.features.lineplot.controller import LinePoint  # noqa: E402


def _series(key, mean, **kw):
    point = LinePoint(t=24.0, mean=mean, spread=0.5, frac=0.5, n_above=2, n_total=4)
    return SimpleNamespace(key=key, kind="well", wells=[key], points=[point], baseline_ts=(0.0,), weak=(False,),
                           fc_control=None, fc_outcome="ok", **kw)


def _rows(raw, fc, **flags):
    return _rows_compute.line_csv_rows(
        "G", raw, fc, well_labels={}, columns=export_service, ch="gfp", metric="mean", threshold=1.0, band_lbl="SEM",
        per_fov=False, cut_set=True, fc_vs_ctrl=flags.get("vs_ctrl", False), fc_vs_t0=flags.get("vs_t0", False))


def test_a_member_the_fold_change_pass_hides_gets_no_row():
    rows = _rows([_series("A01", 10.0), _series("A02", 20.0)], [_series("A02", 4.0)], vs_ctrl=True)
    assert [r["member"] for r in rows] == ["A02"]


@pytest.mark.parametrize("flags", [{"vs_ctrl": True}, {"vs_t0": True}])
def test_fold_change_fills_its_columns_and_names_them(flags):
    (row,) = _rows([_series("A01", 10.0)], [_series("A01", 4.0)], **flags)
    assert row["fold_change_mean"] == "4.000000"
    names = _rows_compute.line_csv_fieldnames("gfp", "mean", "SEM", True, columns=export_service)
    assert set(row) == set(names)
    assert "fold_change_mean" not in _rows_compute.line_csv_fieldnames("gfp", "mean", "SEM", False,
                                                                      columns=export_service)


def _request(**changes):
    off = SimpleNamespace(vs_control_on=False, vs_t0_on=False)
    values = dict(channel="gfp", val_col="gfp", metric="mean", threshold=1.0, cut_set=True, use_sem=True,
                  band_lbl="SEM", fmt="png", fc_state=off)
    return _run.LineRequest(**{**values, **changes})


def _job_panel(saved=None, cells=None):
    return SimpleNamespace(
        _out_path=lambda folder, name: folder / name, _note_unresolved_control=lambda grp: None,
        _app_group_scope=lambda grp: nullcontext(), _app_val_col_scope=lambda col: nullcontext(),
        _render_group_figure=lambda *a, **k: object(),
        _save_figure=lambda fig, path, fmt, **k: saved.append(path.name),
        _write_cell_rows_for=lambda grp, folder, stem, **k: cells.append((grp.name, folder, stem, k["val_col"])))


def _job(monkeypatch, tmp_path, write):
    monkeypatch.setattr(_run, "_write_line_csv", write)
    return _run.export_line_group(_job_panel(), _request(), SimpleNamespace(name="G"), tmp_path, set())


def test_a_group_with_no_rows_is_skipped_before_a_figure_is_drawn(monkeypatch, tmp_path):
    result = _job(monkeypatch, tmp_path, lambda *a: [])
    assert isinstance(result, _run.SkippedJob)
    assert str(result) == "G: no data for this group — nothing exported"


def test_a_csv_that_cannot_be_written_is_the_job_s_error(monkeypatch, tmp_path):
    def write(*a):
        raise OSError("disk full")

    assert _job(monkeypatch, tmp_path, write) == "G CSV: disk full"


def test_two_names_with_one_stem_get_two_files_and_each_its_cell_rows(monkeypatch, tmp_path):
    paths, saved, cells = [], [], []
    monkeypatch.setattr(_run, "_write_line_csv", lambda panel, request, grp, path: paths.append(path.name) or [{}])
    panel, used = _job_panel(saved, cells), set()
    for name in ("Cond 1", "Cond/1"):
        assert _run.export_line_group(panel, _request(), SimpleNamespace(name=name), tmp_path, used) is None
    assert len(set(paths)) == 2 and len(set(saved)) == 2
    assert cells == [(name, tmp_path, path[:-len(".csv")], "gfp") for name, path in zip(("Cond 1", "Cond/1"), paths)]


@pytest.mark.parametrize("vs_ctrl, vs_t0, mode, control, outcome", [
    (True, False, "control", "CTRL", "ok"),
    (False, True, "t0", "", ""),
])
def test_a_row_says_how_it_was_normalised_and_whether_its_baseline_is_weak(vs_ctrl, vs_t0, mode, control, outcome):
    weak, sound = _series("A01", 4.0), _series("A02", 4.0)
    weak.weak = (True,)
    for series in (weak, sound):
        series.fc_control = SimpleNamespace(display_name="CTRL")
    rows = _rows([_series("A01", 10.0), _series("A02", 10.0)], [weak, sound], vs_ctrl=vs_ctrl, vs_t0=vs_t0)
    assert [(r["fold_change_mode"], r["fold_change_control"], r["fold_change_outcome"], r["fold_change_unreliable"])
            for r in rows] == [(mode, control, outcome, REASON), (mode, control, outcome, "")]


def test_the_request_looks_up_the_cutoff_by_the_resolved_key_and_reads_the_plot_s_settings(monkeypatch):
    monkeypatch.setattr(_run, "on_cutoff_for_column", lambda ctx, col, channel: {"ratio:R": 0.7}.get(channel, 50.0))
    monkeypatch.setattr(_run, "on_cut_not_set", lambda ctx, col, channel: channel != "ratio:R")
    panel = SimpleNamespace(
        _ctx=_ctx(use_sem=False), _out=SimpleNamespace(fmt="svg"), _fc_state=lambda: None,
        _selected_export_channel=lambda: "Ratio: R", _export_val_col_for=lambda attr: "v",
        _selected_export_metric_key=lambda attr: "mean", _resolved_channel_key=lambda channel: "ratio:R")
    request = _run.read_line_request(panel)
    assert (request.threshold, request.cut_set, request.band_lbl, request.use_sem, request.fmt) == (
        0.7, True, "SD", False, "svg")


def test_a_click_on_a_group_card_selects_that_group(qapp, monkeypatch):
    chosen = []
    monkeypatch.setattr(_group_editor, "group_color", lambda panel, index: "#112233")
    monkeypatch.setattr(_group_editor, "select_group", lambda panel, index: chosen.append(index))
    card = _group_editor.build_group_card(SimpleNamespace(_active_grp=0), 1, BarGroup("G"))
    card.mousePressEvent(None)
    assert chosen == [1]


@pytest.mark.parametrize("sidebar, says", [
    (True, "Define at least one non-empty group on Home → Sample Map → Replicates."),
    (False, "Define at least one non-empty group."),
])
def test_a_run_with_no_groups_says_where_to_define_one(monkeypatch, sidebar, says):
    told = []
    monkeypatch.setattr(line_panel.QMessageBox, "warning", lambda parent, title, text: told.append((title, text)))
    panel = SimpleNamespace(_run_is_refused=lambda: False, _groups_for_export=lambda: [],
                            _use_sidebar_groups=sidebar)
    line_panel.LineBatchExportPanel._run_batch(panel)
    assert told == [("No groups", says)]


def _ctx(per_fov=True, use_sem=True):
    return SimpleNamespace(state=SimpleNamespace(
        plot=SimpleNamespace(use_fov_replicates=per_fov, use_sem=use_sem),
        channel=SimpleNamespace(active_channel="gfp")))


@pytest.mark.parametrize("per_fov", [True, False])
def test_the_rows_are_built_with_the_plot_s_per_fov_setting(monkeypatch, per_fov):
    seen = {}
    monkeypatch.setattr(_run, "get_all_fluor_gates", lambda ctx: {})
    monkeypatch.setattr(_run, "collect_line_series_for_group", lambda *a, **k: [])
    monkeypatch.setattr(_run, "line_csv_rows", lambda *a, **k: seen.update(k) or [])
    monkeypatch.setattr(export_service, "figure_names_map", lambda ctx: {})
    request = _request(cut_set=False)
    _run._write_line_csv(SimpleNamespace(_ctx=_ctx(per_fov)), request, SimpleNamespace(name="G"), None)
    assert seen["per_fov"] is per_fov
    assert seen["cut_set"] is False


@pytest.mark.parametrize("unset", [True, False])
def test_the_request_says_whether_an_on_cutoff_is_set(monkeypatch, unset):
    monkeypatch.setattr(_run, "on_cutoff_for_column", lambda *a, **k: 3.0)
    monkeypatch.setattr(_run, "on_cut_not_set", lambda *a, **k: unset)
    panel = SimpleNamespace(
        _ctx=_ctx(), _out=SimpleNamespace(fmt="png"), _fc_state=lambda: None,
        _selected_export_channel=lambda: "gfp", _export_val_col_for=lambda attr: "v",
        _selected_export_metric_key=lambda attr: "mean", _resolved_channel_key=lambda channel: channel)
    assert _run.read_line_request(panel).cut_set is (not unset)


@pytest.mark.parametrize("module, cls, combo", [("line_panel", "LineBatchExportPanel", "_line_channel_cb"),
                                               ("bar_panel", "BarBatchExportPanel", "_bar_channel_cb")])
def test_a_mode_reads_the_channel_picked_in_its_own_row(module, cls, combo):
    panel_class = getattr(__import__(f"review.features.batch_export.{module}", fromlist=[cls]), cls)
    panel = SimpleNamespace(_CHANNEL_COMBO_ATTRS=panel_class._CHANNEL_COMBO_ATTRS, _ctx=_ctx(),
                            _picks={combo: SimpleNamespace(channel="rfp")})
    assert panel_class._selected_export_channel(panel) == "rfp"
