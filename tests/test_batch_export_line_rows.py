"""The line export's CSV rows and the per-group job around them, without a panel."""

from __future__ import annotations

from contextlib import nullcontext
from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6")

from review.features.batch_export import _rows_compute, _run  # noqa: E402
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


def _job(monkeypatch, tmp_path, write):
    monkeypatch.setattr(_run, "_write_line_csv", write)
    panel = SimpleNamespace(_out_path=lambda folder, name: folder / name,
                            _app_group_scope=lambda grp: nullcontext(),
                            _app_val_col_scope=lambda col: nullcontext())
    request = SimpleNamespace(fmt="png", val_col="gfp")
    return _run.export_line_group(panel, request, SimpleNamespace(name="G"), tmp_path, set())


def test_a_group_with_no_rows_is_skipped_before_a_figure_is_drawn(monkeypatch, tmp_path):
    result = _job(monkeypatch, tmp_path, lambda *a: [])
    assert isinstance(result, _run.SkippedJob)
    assert str(result) == "G: no data for this group — nothing exported"


def test_a_csv_that_cannot_be_written_is_the_job_s_error(monkeypatch, tmp_path):
    def write(*a):
        raise OSError("disk full")

    assert _job(monkeypatch, tmp_path, write) == "G CSV: disk full"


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
    off = SimpleNamespace(vs_control_on=False, vs_t0_on=False)
    request = SimpleNamespace(fc_state=off, threshold=1.0, use_sem=True, val_col="v", channel="gfp", metric="mean",
                              band_lbl="SEM", cut_set=False)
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
