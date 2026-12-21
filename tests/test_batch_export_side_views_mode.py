"""Batch Export's Side views mode: one figure per field of each group's wells, the strips the maximum over the field, the stretch on every file.

Driven through the page's mode builder (``tab_view._build_mode_panel``, the one the mode bar calls) and the panel's real run, on the
whole-volume fixture of ``tests/fixtures/tracked_dataset.py`` (``depth`` planes per field: ``100 + 10 * page`` on the background and
``1000 + 100 * i + 10 * page`` on a cell of timepoint *i*, so the brightest voxel of a field says which timepoint it was cut from).
What is asserted is what reached the figure (the inputs ``draw_side_views`` was handed), what reached the disk (the files and the CSV) and
what the CSV says about each, computed here from the fixture's script and the figure's size and not from the code under test.
"""
from __future__ import annotations

import csv

import numpy as np
import pytest

pytest.importorskip("PySide6")
pytest.importorskip("tifffile")

from review.core import side_views_figure as fig  # noqa: E402
from review.domain import side_views as sv  # noqa: E402
from review.domain.batch_models import BarGroup  # noqa: E402
from tests.fixtures.tracked_dataset import build_tracked_dataset, timepoint_token  # noqa: E402

TIMEPOINTS = 3
DEPTH = 5


def _open(qtbot, tmp_path, *, handling="volume", pixel_size_um=0.75, depth=DEPTH, plane=None):
    import json

    from review.features.batch_export import tab_view
    from tests._minimal_shell import load_dataset, minimal_shell

    ds = build_tracked_dataset(tmp_path / "ds", wells=("A01", "A02"), fovs=("001",), gap_fov=None, copies={}, n_timepoints=TIMEPOINTS,
                               with_images=True, pixel_size_um=pixel_size_um, depth=depth, z_step_um=1.0)
    if handling != "volume":                                   # a run that measured one plane of each field
        path = ds.out_dir / "pipeline_info.json"
        info = json.loads(path.read_text())
        info["z"] = {"handling": handling, "planes_total": depth, "plane_index": plane, "page0_wells": []}
        path.write_text(json.dumps(info))
    ctx, window = minimal_shell(qtbot)
    window._ctx, window._app_state, window._features = ctx, ctx.state, ctx.features
    load_dataset(ctx, ds.out_dir)
    ctx.state.dataset.in_dir = ds.in_dir
    ctx.state.channel.active_image_channel = "GFP"
    panel = tab_view._build_mode_panel(ctx, "side_views", window)
    panel._groups = [BarGroup("Drug A", solo_wells=["A01", "A02"])]
    panel._out_dir_edit.setText(str(tmp_path / "export"))
    panel._out_dir_edit.editingFinished.emit()
    return panel, ctx, tmp_path / "export"


@pytest.fixture
def drawn(monkeypatch):
    """Every call of ``draw_side_views`` of a run: ``[(inputs, region)]``, still drawing."""
    class Calls(list):
        texts: list

    calls = Calls()
    calls.texts = []
    real = fig.draw_side_views

    def spy(figure, inp, region=None):
        calls.append((inp, region))
        made = real(figure, inp, region)
        calls.texts.append(made["text"])                       # what the figure printed in its corner
        return made

    monkeypatch.setattr(fig, "draw_side_views", spy)
    return calls


def _rows(out):
    return list(csv.DictReader((out / "side_views_Drug_A_fields.csv").open()))


def test_a_run_writes_one_figure_per_field_each_cut_from_its_own_field(qtbot, tmp_path, drawn):
    panel, _ctx, out = _open(qtbot, tmp_path)
    panel._run_batch()
    names = sorted(f.name for f in out.glob("side_views_*"))
    expected = sorted(f"side_views_Drug_A_{well}_001_{timepoint_token(i)}.png" for well in ("A01", "A02") for i in range(TIMEPOINTS))
    assert names == sorted(expected + ["side_views_Drug_A_fields.csv"])
    assert all((out / n).stat().st_size > 0 for n in names)
    assert len(drawn) == 2 * TIMEPOINTS
    # each figure is the field of its own timepoint: the brightest voxel of a field is 1000 + 100 * i + 10 * (a plane of 0..4)
    seen = [int((inp.cuts.xz.max() - 1000) // 100) for inp, _r in drawn]
    assert seen == [0, 1, 2, 0, 1, 2]
    assert [r["timepoint"] for r in _rows(out)] == [timepoint_token(i) for i in range(TIMEPOINTS)] * 2


def _raw_stack(ds_dir, well: str, tp: str) -> np.ndarray:
    """The field's raw planes read straight from the well's archive with tifffile (not through the app's readers)."""
    import io
    import zipfile

    import tifffile

    with zipfile.ZipFile(ds_dir / "in" / f"{well}.zip") as archive:
        name = next(n for n in archive.namelist() if "_GFP_" in n and f"_{tp}" in n)
        return tifffile.imread(io.BytesIO(archive.read(name)))


def test_the_strips_are_the_maximum_over_the_whole_field_and_the_crosshair_is_its_centre(qtbot, tmp_path, drawn):
    panel, _ctx, _out = _open(qtbot, tmp_path)
    panel._run_batch()
    inp, region = drawn[0]
    raw = _raw_stack(tmp_path / "ds", "A01", timepoint_token(0))
    assert raw.shape == (DEPTH, 64, 64)
    assert (region.width, region.height) == (64, 64)                                  # the whole field, not a crop
    assert inp.cuts.mode == sv.MAX and (inp.cuts.x, inp.cuts.y) == (32, 32)
    assert np.array_equal(inp.cuts.xz, raw.max(axis=1))                               # over every row of the field
    assert np.array_equal(inp.cuts.yz, raw.max(axis=2).T)                             # over every column
    assert not np.array_equal(inp.cuts.xz, raw[:, 32, :]), "the field's cells are all on its centre row: max and cut cannot be told apart"


def test_the_stretch_is_printed_and_recorded_for_every_file_and_is_the_rule_s(qtbot, tmp_path, drawn):
    panel, _ctx, out = _open(qtbot, tmp_path)
    panel._run_batch()
    rows = _rows(out)
    aspect = 1.0 / 0.75                                                              # 1.0 um a plane, 0.75 um a pixel
    # the figure is 1000 x 650 pixels as laid out; the XY image is 64 x 64, so by the layout's own arithmetic (padding 6, tick room 26,
    # gap 8) the strip's true thickness is depth * aspect * scale screen pixels, with scale limited by the width: the rule then stretches
    # it by the smallest whole factor that makes it 96 thick
    for factor in {int(r["z_stretch"]) for r in rows}:
        scale = (1000 - 26 - 6 - 8 - 0) / (64 + DEPTH * aspect * factor)
        assert DEPTH * aspect * factor * scale >= sv.MIN_STRIP_PX
        assert factor == 1 or DEPTH * aspect * (factor - 1) * scale < sv.MIN_STRIP_PX * 1.05, "stretched by more than the rule asks"
    assert len({r["z_stretch"] for r in rows}) == 1 and int(rows[0]["z_stretch"]) > 1   # the fixture is one the rule must stretch
    assert {float(r["um_per_plane"]) for r in rows} == {1.0}
    assert all(f"Z stretched ×{r['z_stretch']}" in text and "true: 1.0 µm per plane" in text for r, text in zip(rows, drawn.texts, strict=True))   # printed on every file
    assert all(r["mode"] == "max" and r["x"] == "32" and r["y"] == "32" for r in rows)


def test_the_xy_panel_is_the_measured_plane_named_on_the_figure(qtbot, tmp_path, drawn):
    panel, _ctx, out = _open(qtbot, tmp_path, handling="plane", plane=3)
    panel._run_batch()
    inp, _region = drawn[0]
    assert inp.plane == 3 and "XY: the measured plane" in inp.note and "A01 · field 001 · 00h00m" in inp.note
    raw = _raw_stack(tmp_path / "ds", "A01", timepoint_token(0))
    lo, hi = np.percentile(raw, (1.0, 99.8))
    from review.core.frame_render import lut_to_u8

    assert np.array_equal(inp.rgb[..., 0], lut_to_u8(raw[3], lo, hi))                # the XY image is page 3, not the maximum over the planes
    assert not np.array_equal(inp.rgb[..., 0], lut_to_u8(raw.max(axis=0), lo, hi))
    assert {r["plane"] for r in _rows(out)} == {"4"}                                  # the plane's number, from 1


def test_a_field_with_no_single_measured_plane_shows_the_maximum_and_says_so(qtbot, tmp_path, drawn):
    panel, _ctx, out = _open(qtbot, tmp_path)                                        # a whole-volume run measures no single plane
    panel._run_batch()
    inp, _region = drawn[0]
    assert inp.plane is None and "XY: maximum over the planes" in inp.note
    assert {r["plane"] for r in _rows(out)} == {"max"}


def test_a_run_without_a_recorded_scale_says_so_in_the_file_and_the_figure(qtbot, tmp_path, drawn):
    panel, _ctx, out = _open(qtbot, tmp_path, pixel_size_um=None)
    panel._run_batch()
    assert all(inp.aspect is None for inp, _r in drawn)
    assert {r["um_per_plane"] for r in _rows(out)} == {""} and all(r["note"].startswith("Z spacing unknown") for r in _rows(out))


def test_the_destinations_are_files_only(qtbot, tmp_path):
    panel, _ctx, _out = _open(qtbot, tmp_path)
    assert panel._has_saved_plots() is False and panel._to_deck_cb is None and panel._to_gallery_cb is None


def test_a_dataset_with_no_stacks_is_refused_and_the_mode_is_not_offered(qtbot, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    from review.features.batch_export import side_views_panel, tab_view

    panel, ctx, out = _open(qtbot, tmp_path)
    from review.data import dataset_dims

    monkeypatch.setattr(dataset_dims, "dataset_has_stacks", lambda _ctx: False)        # what both the run and the bar ask
    said = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: said.append(a[-1]))
    panel._run_batch()
    assert said == [side_views_panel.NO_STACKS] and not out.exists()
    assert tab_view._side_views_offered(ctx) is False


def _tab(qtbot, tmp_path, *, depth):
    """The real Batch Export tab (``build_batch_export_tab``) on a tracked dataset of stacks (*depth*) or of 2-D images (``None``)."""
    from PySide6.QtWidgets import QWidget

    from review.features.batch_export import tab_view
    from tests._minimal_shell import load_dataset, minimal_shell

    ds = build_tracked_dataset(tmp_path / "ds", wells=("A01",), fovs=("001",), gap_fov=None, copies={}, n_timepoints=2, with_images=True,
                               pixel_size_um=0.75, depth=depth, z_step_um=1.0 if depth else None)
    ctx, window = minimal_shell(qtbot)
    window._ctx, window._app_state, window._features = ctx, ctx.state, ctx.features
    load_dataset(ctx, ds.out_dir)
    ctx.state.dataset.in_dir = ds.in_dir
    parent = QWidget()
    qtbot.addWidget(parent)
    tab_view.build_batch_export_tab(ctx, parent)
    return ctx, ctx.runtime.batch_export.inline_state["mode_bar"], (window, parent)     # the page's widgets live as long as the caller holds these


def test_the_mode_is_in_the_bar_only_on_a_dataset_of_stacks(qtbot, tmp_path):
    ctx, bar, _keep = _tab(qtbot, tmp_path, depth=DEPTH)
    labels = [bar.tabText(i) for i in range(bar.count())]
    side = labels.index("Segmentation (side views)")
    assert bar.isTabVisible(side)
    ctx.runtime.batch_export.set_mode("side_views")
    assert ctx.runtime.batch_export.inline_state["mode"] == "side_views" and bar.currentIndex() == side


def test_a_dataset_of_2d_images_hides_the_mode_and_a_saved_view_of_it_falls_back(qtbot, tmp_path):
    ctx, bar, _keep = _tab(qtbot, tmp_path, depth=None)
    side = [bar.tabText(i) for i in range(bar.count())].index("Segmentation (side views)")
    assert not bar.isTabVisible(side)
    ctx.runtime.batch_export.set_mode("side_views")
    assert ctx.runtime.batch_export.inline_state["mode"] == "line"


@pytest.mark.parametrize(("fields_per_well", "asks"), [(100, False), (101, True)])
def test_an_export_of_more_than_200_figures_asks_first_and_one_of_200_does_not(qtbot, tmp_path, monkeypatch, fields_per_well, asks):
    from PySide6.QtWidgets import QMessageBox

    panel, _ctx, _out = _open(qtbot, tmp_path)                       # one group of two wells: 2 * fields_per_well figures
    monkeypatch.setattr(panel, "_fields_of", lambda cache, well, channel: [(f"{i:03d}", "t0", None) for i in range(fields_per_well)])
    started, asked = [], []
    monkeypatch.setattr(panel, "_run_batch_jobs", lambda **kw: started.append(kw["jobs"]))

    def question(_parent, title, text, *_a, **_k):
        asked.append((title, text))
        return QMessageBox.No

    monkeypatch.setattr(QMessageBox, "question", question)
    panel._run_batch()
    n = 2 * fields_per_well
    if asks:
        assert asked == [("Large export", f"This writes {n} figures. Continue?")] and started == [], "No stops the export before anything is written"
        monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: asked.append(a[2]) or QMessageBox.Yes)
        panel._run_batch()
        assert len(started) == 1, "Yes starts it"
    else:
        assert asked == [] and len(started) == 1, "exactly 200 figures is not asked about"
