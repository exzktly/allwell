"""The Nanowells page on a whole-volume run (tracker N10): the cell volume metric, the labels that say which plane or volume
each measure comes from, the size classes judged on volume, and each cell's outline drawn as the footprint it is.

Every case is built from a synthetic dataset written by hand: a site table, a per-cell table with the volume columns, a
``pipeline_info.json`` whose ``z`` block says ``handling == "volume"``, a montage and the outlines file. A **2-D twin** is the
same plate with none of that (no ``z`` block, no ``volume_um3`` column), so each case also says what a dataset that is not a
volume run keeps. The page cases go through the real builder (``tests/test_nanowell_page.py``'s minimal shell).

One nanowell holds a different number of cells at each timepoint, so a mean, a sum and a median of their volumes are three
different numbers (the fixture is built so each wrong reduction fails):

* nanowell 0: one cell a timepoint, 100, 200, 300 and 700 µm³ at t0..t3 (a window of 3 at t3 is 200, 300, 700);
* nanowell 1: two cells at t0, 100 and 300 µm³ (mean 200, sum 400);
* nanowell 2: three cells at t0, 100, 100 and 700 µm³ (mean 300, median 100, sum 900);
* every other cell of nanowells 1 and 2 is 150 µm³ alone.
"""

from __future__ import annotations

import json

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("PySide6")

from matplotlib.figure import Figure  # noqa: E402

from review.domain.size_classes import SizeClassRule, classify_rows  # noqa: E402
from review.features.nanowell import controller as nwc  # noqa: E402
from review.features.nanowell import distribution_compute as dc  # noqa: E402
from review.features.nanowell import image_compute as ic  # noqa: E402
from review.features.nanowell.collect import is_volume, load_nanowell_data  # noqa: E402
from review.features.nanowell.series_compute import long_format, site_metrics  # noqa: E402
from tests.test_nanowell_page import _click_dot, _loaded, _page  # noqa: E402
from tests.test_nanowell_review_data import _dataset, _row  # noqa: E402

TPS = ["t0", "t1", "t2", "t3"]
STARTS = {tp: f"2026-03-01T{9 + i:02d}:00:00" for i, tp in enumerate(TPS)}
#: ``(timepoint, nanowell q) -> the volumes (µm³) of that nanowell's cells``.
VOLUMES = {("t0", 0): [100.0], ("t1", 0): [200.0], ("t2", 0): [300.0], ("t3", 0): [700.0],
           ("t0", 1): [100.0, 300.0], ("t0", 2): [100.0, 100.0, 700.0],
           **{(tp, q): [150.0] for tp in TPS[1:] for q in (1, 2)}}
#: Montage scale: 2 µm a pixel, from the well frame's origin. Every nanowell sits at (100, 100) µm (``_row``).
MONTAGE_UM_PER_PX = 2.0
OUTLINE_UM_PER_PX = 0.5


def _cell_rows(volume: bool, volumes_by_site: dict | None = None) -> list[dict]:
    """The per-cell table: every cell of ``VOLUMES``, the volume column only in a volume run. Nanowell 0's cell is at the
    nanowell (so its outline lands in the crop); the others are far off, in nanowells of their own."""
    rows = []
    for (tp, q), volumes in (volumes_by_site or VOLUMES).items():
        for k, v in enumerate(volumes):
            row = {"well": "A01", "timepoint": tp, "fov": "F0", "nucleus_id": 1 + 10 * q + k, "nw_q": q, "nw_r": 0,
                   "well_x_um": 100.0 if q == 0 else 300.0, "well_y_um": 100.0 if q == 0 else 300.0,
                   "GFP_mean_intensity": v / 10, "area_px": 50.0}
            if volume:
                row["volume_um3"] = v
            rows.append(row)
    return rows


def _write(tmp_path, *, volume: bool, volumes_by_site: dict | None = None):
    """One well, three nanowells, four timepoints; *volume* makes it a whole-volume run's tables."""
    import io
    import zipfile

    from PIL import Image

    from pipeline.nanowell_outlines import outlines_path, save_outlines

    rows = []
    for (tp, q), volumes in (volumes_by_site or VOLUMES).items():
        n = len(volumes)
        rows.append(_row(tp, q, 0, n=n, c=0.1 * n, gfp=100.0 * n))
    grids = {"A01": {tp: {"status": "ok", "montage_origin_um": [0.0, 0.0], "montage_um_per_px": MONTAGE_UM_PER_PX,
                          "tiles": [{"tile": "F0", "left_um": 0.0, "top_um": 0.0, "source": "lattice"}]}
                     for tp in TPS}}
    out = _dataset(tmp_path, {"A01": rows}, starts=STARTS, grids=grids)
    pd.DataFrame(_cell_rows(volume, volumes_by_site)).to_csv(out / "measurements_A01.csv", index=False)
    info = json.loads((out / "pipeline_info.json").read_text())
    if volume:
        info["z"] = {"handling": "volume", "planes_total": 5, "plane_indices": [0, 1, 2, 3, 4]}
    (out / "pipeline_info.json").write_text(json.dumps(info))
    buffer = io.BytesIO()
    Image.fromarray(np.full((120, 120), 80, dtype=np.uint8)).save(buffer, format="PNG")
    with zipfile.ZipFile(out / "A01_out.zip", "w") as zf:
        for tp in TPS:
            zf.writestr(f"A01_{tp}_montage.png", buffer.getvalue())
    mask = np.ones((6, 6), dtype=bool)                   # 3 µm square, round the nanowell's one cell
    save_outlines(outlines_path(out / "nanowells", "A01"),
                  [(tp, "F0", 1, 98.5, 98.5, OUTLINE_UM_PER_PX, mask) for tp in TPS])
    return out


@pytest.fixture
def volume_data(tmp_path):
    (tmp_path / "vol").mkdir()
    return load_nanowell_data(_write(tmp_path / "vol", volume=True))


@pytest.fixture
def twin_data(tmp_path):
    (tmp_path / "twin").mkdir()
    return load_nanowell_data(_write(tmp_path / "twin", volume=False))


def _page_of(qtbot, tmp_path, *, volume: bool):
    ctx = _page(qtbot, _write(tmp_path, volume=volume))
    ctx.state.selection.selected_wells = {"A01"}
    return ctx, _loaded(qtbot, ctx)


def _combo(ctx, name="_nw_metric_cb"):
    combo = ctx.widgets.get(name)
    return {combo.itemData(i): combo.itemText(i) for i in range(combo.count())}


# ── the metric is offered on a volume dataset only ────────────────────────────
def test_cell_volume_is_offered_only_on_a_volume_dataset(qtbot, tmp_path_factory, volume_data, twin_data):
    assert "volume" in dc.available_metrics(volume_data) and "volume" not in dc.available_metrics(twin_data)
    assert dc.available_metrics(twin_data) == tuple(k for k in dc.METRICS if k not in dc.VOLUME_ONLY)
    assert {"volume", "volume_fc"} <= set(dc.available_metrics(volume_data)) and {"volume", "volume_fc"} == dc.VOLUME_ONLY
    # The page's own Metric list, read from the real combo.
    ctx, _st = _page_of(qtbot, tmp_path_factory.mktemp("vol"), volume=True)
    assert "volume" in _combo(ctx)
    ctx, _st = _page_of(qtbot, tmp_path_factory.mktemp("twin"), volume=False)
    assert "volume" not in _combo(ctx)
    # And the lists a plot's picker and the pop-out's Sort and Corner are built from.
    from review.features.nanowell import _window_controller as wnc
    from review.features.nanowell import observation_compute as oc

    assert "volume" in [k for _l, k in wnc.composite_sort_choices(volume_data)]
    assert "volume" not in [k for _l, k in wnc.composite_sort_choices(twin_data)]
    assert "volume" in [k for _l, k in wnc.composite_label_choices(volume_data)]
    assert "volume" not in [k for _l, k in wnc.composite_label_choices(twin_data)]
    assert "volume" in [m.key for m in oc._metric_specs(volume_data.channels, volume=True)]
    assert "volume" not in [m.key for m in oc._metric_specs(twin_data.channels)]


def test_a_volume_choice_kept_from_a_volume_dataset_draws_cell_count_on_one_that_is_not(twin_data):
    metric, channel, note = nwc.resolve_metric("distribution", "volume", None, twin_data.channels, False)
    assert (metric, channel) == ("n", None)
    assert note == "Cell volume (mean per cell) is measured only in a whole-volume run, so Cell count is shown."
    assert nwc.resolve_metric("distribution", "volume", None, [], True) == ("volume", None, "")
    # A caller that does not say defaults to a dataset that is not a volume run, so a volume choice is never drawn on one
    # by omission (Batch Export once did): the default draws Cell count.
    assert nwc.resolve_metric("distribution", "volume_fc", None, [])[:2] == ("n", None)


# ── the value ─────────────────────────────────────────────────────────────────
def test_cell_volume_is_the_mean_of_the_cells_volumes_per_nanowell(volume_data):
    metrics = site_metrics(volume_data)
    at_t0 = metrics[metrics["timepoint"] == "t0"].set_index("nw_q")["volume"]
    # Two cells of 100 and 300 give 200 (a sum is 400); three of 100, 100 and 700 give 300 (a median is 100, a sum 900).
    assert at_t0[0] == 100.0 and at_t0[1] == 200.0 and at_t0[2] == 300.0
    assert metrics["volume"].notna().sum() == len(VOLUMES)               # a value wherever the nanowell has cells


def test_a_2_d_dataset_has_no_volume_column_at_all(twin_data, volume_data):
    metrics = site_metrics(twin_data)
    assert "volume" not in metrics.columns and "volume_fc" not in metrics.columns
    assert "volume" not in long_format(metrics, twin_data.channels).columns
    assert {"volume", "volume_fc"} <= set(long_format(site_metrics(volume_data), volume_data.channels).columns)


def test_the_fold_change_of_volume_is_each_timepoint_over_the_baseline(volume_data):
    metrics = site_metrics(volume_data)
    nanowell = metrics[metrics["nw_q"] == 0].sort_values("tp_order")
    assert nanowell["volume_fc"].tolist() == pytest.approx([1.0, 2.0, 3.0, 7.0])


# ── every control the sibling values honour ───────────────────────────────────
def _distribution(data, metrics, metric, *, moving=0, channel=None):
    _hit, model = nwc.draw_view(Figure(), "distribution", metrics, data, groups={"A01": ["A01"]}, metric=metric,
                                channel=channel, axis="wells", timepoint="t3", control="", baseline="earliest",
                                cohort=False, well="A01", well_timepoint="t3", moving=moving)
    swarm = model.panels[0].swarms[0]
    return dict(zip([s[1] for s in swarm.sites], swarm.values.tolist())), model


def test_volume_honours_the_moving_average(volume_data):
    metrics = site_metrics(volume_data)
    raw, _model = _distribution(volume_data, metrics, "volume")
    windowed, _model = _distribution(volume_data, metrics, "volume", moving=3)
    # Nanowell 0 at t3: raw 700; the window of 3 is its volumes at t1, t2 and t3. Nanowells 1 and 2 are 150 throughout
    # from t1 (a window of 3 over 150 is 150).
    assert raw[0] == 700.0 and windowed[0] == pytest.approx((200.0 + 300.0 + 700.0) / 3)
    assert windowed[1] == windowed[2] == 150.0
    # The same windows the brightness metric takes over the same timepoints (the cells' mean intensity is volume / 10).
    bright_raw, _m = _distribution(volume_data, metrics, "brightness", channel="GFP")
    bright_win, _m = _distribution(volume_data, metrics, "brightness", moving=3, channel="GFP")
    assert bright_raw[0] == 70.0 and bright_win[0] == pytest.approx(windowed[0] / 10)


def test_volume_follows_cell_gating_like_brightness(volume_data, monkeypatch):
    """The nanowell's mean volume is over the cells Cell Gating keeps, as its brightness is."""
    from review.features.nanowell import cell_gate_compute as cg

    cells = pd.DataFrame(_cell_rows(True))
    included = (cells["volume_um3"] != 700.0).to_numpy()                 # gate out the 700 µm³ cells
    sites, total, out = cg.well_left_out("A01", cells, included)
    kept = sites.set_index(["timepoint", "nw_q"])["kept_cell_volume"]
    assert (total, out) == (len(cells), 2)
    assert kept[("t0", 2)] == 100.0 and kept[("t3", 0)] != kept[("t3", 0)]          # nanowell 0 at t3 keeps no cell
    frame = site_metrics(volume_data)
    gate = cg.GateTally(sites=sites, cells=total, excluded=out)
    gated = site_metrics(volume_data, gate=gate).set_index(["timepoint", "nw_q"])["volume"]
    assert gated[("t0", 2)] == 100.0 and np.isnan(gated[("t3", 0)]) and gated[("t0", 1)] == 200.0
    assert frame.set_index(["timepoint", "nw_q"])["volume"][("t0", 2)] == 300.0


def _rewrite_volume(out, *, column: str | None):
    """The cell table with its volume column renamed to *column* (``None``: dropped), as a run that knew no voxel size writes."""
    cells = pd.read_csv(out / "measurements_A01.csv")
    cells = cells.rename(columns={"volume_um3": column}) if column else cells.drop(columns="volume_um3")
    cells.to_csv(out / "measurements_A01.csv", index=False)


def test_a_run_with_no_voxel_size_reads_its_volume_in_voxels_and_says_so(tmp_path):
    from review.domain.qc_params import SIZE_UNITS

    out = _write(tmp_path, volume=True)
    _rewrite_volume(out, column="volume_vox")
    data = load_nanowell_data(out)
    metrics = site_metrics(data)
    assert data.volume_column == "volume_vox"
    at_t0 = metrics[metrics["timepoint"] == "t0"].set_index("nw_q")["volume"]
    assert at_t0.tolist() == [100.0, 200.0, 300.0]                      # the same means, read from the voxel column
    assert dc.metric_name("volume", dc.volume_of(data)) == f"Cell volume (mean per cell, {SIZE_UNITS['volume_vox']})"
    assert nwc._label("volume", None, data) == "Cell volume (mean per cell, voxels)"
    # and the plot picker's header-only read agrees
    from review.features.nanowell.collect import site_volume_column

    assert site_volume_column(out) == "volume_vox"


def test_a_volume_run_with_cells_and_no_volume_column_says_so(tmp_path):
    out = _write(tmp_path, volume=True)
    _rewrite_volume(out, column=None)
    data = load_nanowell_data(out)
    metrics = site_metrics(data)
    from review.features.nanowell.series_compute import NO_VOLUME, exclusion_reason

    assert metrics["volume"].isna().all()
    assert set(exclusion_reason(metrics, "volume", data.channels)) == {NO_VOLUME}


# ── the labels ────────────────────────────────────────────────────────────────
def test_the_labels_say_where_each_measure_comes_from(qtbot, tmp_path_factory, volume_data, twin_data):
    ctx, _st = _page_of(qtbot, tmp_path_factory.mktemp("vol"), volume=True)
    shown = _combo(ctx)
    assert shown["brightness"] == "Cell fluorescence (mean per cell, over its volume)"
    assert shown["signal"] == "Nanowell fluorescence (total over the volume)"
    assert shown["c"] == "Confluence (on the locating plane)"
    assert shown["volume"] == "Cell volume (mean per cell, µm³)"
    assert shown["n"] == "Cell count" and shown["count_fc"] == "Count fold change"        # the others are not reworded
    # The figure's axis label says the same, with the channel after it.
    # (a run with no background column reads "own-well background subtracted" in the clause the labels already carry)
    assert nwc._label("brightness", "GFP", volume_data) == (
        "Cell fluorescence (mean per cell, over its volume, own-well background subtracted) · GFP")
    assert nwc._label("signal", "GFP", volume_data) == (
        "Nanowell fluorescence (total over the volume, own-well background subtracted) · GFP")
    assert nwc._label("c", None, volume_data) == "Confluence (on the locating plane)"
    assert nwc._label("volume", None, volume_data) == "Cell volume (mean per cell, µm³)"
    # The 2-D twin keeps today's words, in the combo and on the figure.
    twin_ctx, _st = _page_of(qtbot, tmp_path_factory.mktemp("twin"), volume=False)
    plain = _combo(twin_ctx)
    assert (plain["brightness"], plain["signal"], plain["c"]) == (
        "Cell fluorescence (mean per cell)", "Nanowell fluorescence (total)", "Confluence")
    assert nwc._label("brightness", "GFP", twin_data) == (
        "Cell fluorescence (mean per cell, own-well background subtracted) · GFP")
    assert nwc._label("c", None, twin_data) == "Confluence"


# ── the size classes ──────────────────────────────────────────────────────────
def test_size_classes_use_the_volume_column(volume_data):
    from review.features.nanowell.collect import cell_positions

    cells = cell_positions(volume_data, "A01", "t0")
    assert {"volume_um3", "area_px"} <= set(cells.columns)               # the Cells layer reads the volume as well
    rows = cells[cells["nw_q"] == 2].reset_index(drop=True)              # volumes 100, 100, 700; footprint 50 px each
    rule = SizeClassRule.of(("Big", 500, 1000), ("Small", 50, 200), unit="µm³")
    # Judged on volume: 100 → Small (1), 700 → Big (0). Judged on the footprint, all three are 50 px: Small by the bound
    # of 50 to 200 — so the two columns answer differently only for the 700 µm³ cell.
    assert classify_rows(rows, rule).tolist() == [1, 1, 0]
    assert classify_rows(rows, SizeClassRule.of(("Big", 500, 1000), ("Small", 50, 200))) is None   # a pixel rule: unjudged


# ── the outlines are footprints ───────────────────────────────────────────────
def _strip_artists(ctx):
    fig = ctx.widgets.get("_nw_strip_fig")
    gids = {}
    for ax in fig.axes:
        for collection in ax.collections:
            gids.setdefault(collection.get_gid(), []).append(collection)
    text = " ".join(t.get_text() for t in [*fig.texts, *[t for ax in fig.axes for t in ax.texts]])
    return gids, " ".join(text.split())


def _drawn_strip(qtbot, ctx, st):
    st.crop_cells = True
    nwc.nw_on_activate(ctx)
    _click_dot(qtbot, ctx, ("A01", 0, 0))
    fig = ctx.widgets.get("_nw_strip_fig")
    qtbot.waitUntil(lambda: any(ax.get_images() for ax in fig.axes)
                    and "nw-crop-outlines" in _strip_artists(ctx)[0], timeout=15000)
    return _strip_artists(ctx)


def _look_only_pattern(linewidth: float):
    """The ``(offset, dashes)`` matplotlib gives ``ui.dash_mask.LOOK_ONLY_LINESTYLE`` at *linewidth*."""
    from matplotlib.collections import LineCollection

    from ui.dash_mask import LOOK_ONLY_LINESTYLE

    return LineCollection([[(0, 0), (1, 1)]], linestyles=LOOK_ONLY_LINESTYLE, linewidths=linewidth).get_linestyle()[0]


def test_footprints_are_drawn_dashed_with_the_caption(qtbot, tmp_path_factory):
    ctx, st = _page_of(qtbot, tmp_path_factory.mktemp("vol"), volume=True)
    gids, caption = _drawn_strip(qtbot, ctx, st)
    for gid in ("nw-crop-outlines", "nw-crop-outlines-rim"):
        for collection in gids[gid]:
            offset, dashes = collection.get_linestyle()[0]
            assert dashes is not None and len(dashes) == 2            # dashed...
            assert collection.get_linestyle()[0] == _look_only_pattern(collection.get_linewidth()[0])   # ...in the shared pattern
    assert "outlines are each cell's footprint over its planes" in caption
    # The twin's outline is the solid line it always was, and its caption does not say footprint.
    twin_ctx, twin_st = _page_of(qtbot, tmp_path_factory.mktemp("twin"), volume=False)
    gids, caption = _drawn_strip(qtbot, twin_ctx, twin_st)
    for gid in ("nw-crop-outlines", "nw-crop-outlines-rim"):
        assert all(c.get_linestyle()[0][1] is None for c in gids[gid])
    assert "footprint" not in caption


def test_a_crop_of_a_volume_run_carries_that_its_outlines_are_footprints(volume_data, twin_data):
    assert is_volume(volume_data) and not is_volume(twin_data)
    for data, expected in ((volume_data, True), (twin_data, False)):
        metrics = site_metrics(data)
        crop = ic.site_crops(data, metrics, ("A01", 0, 0))["t0"]
        assert crop.outlines is not None and len(crop.outlines) == 1 and crop.footprint is expected


def test_the_volume_fold_change_is_typed_the_way_the_moving_average_reads_it():
    from review.features.nanowell import moving_compute as mvc
    from review.features.nanowell.series_compute import metric_kinds

    kinds = metric_kinds(["GFP"], True)
    assert kinds["volume"] == ("value", "volume") and kinds["volume_fc"] == ("fc", "volume")
    assert mvc.base_value("volume_fc") == "volume" and mvc.base_value("volume") is None
    assert "volume" not in metric_kinds(["GFP"]) and "volume_fc" not in metric_kinds(["GFP"])     # a 2-D page has none
