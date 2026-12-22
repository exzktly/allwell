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
    ctx, window = minimal_shell(qtbot, saves=True)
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
    calls.layouts = []
    calls.made = []
    real = fig.draw_side_views

    def spy(figure, inp, region=None):
        calls.append((inp, region))
        made = real(figure, inp, region)
        calls.texts.append(made["text"])                       # what the figure printed in its corner
        calls.layouts.append(made["layout"])
        calls.made.append(made)
        return made

    monkeypatch.setattr(fig, "draw_side_views", spy)
    return calls


def _rows(out):
    """The run's one CSV (``side_views_fields.csv``), named here and not read from the module."""
    return list(csv.DictReader((out / "side_views_fields.csv").open()))


def test_a_run_writes_one_figure_per_field_each_cut_from_its_own_field(qtbot, tmp_path, drawn):
    panel, _ctx, out = _open(qtbot, tmp_path)
    panel._run_batch()
    names = sorted(f.name for f in out.glob("side_views_*"))
    expected = sorted(f"side_views_Drug_A_{well}_001_{timepoint_token(i)}.png" for well in ("A01", "A02") for i in range(TIMEPOINTS))
    assert names == sorted(expected + ["side_views_fields.csv"])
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


def test_the_strips_are_the_maximum_over_the_whole_field_and_no_crosshair_is_drawn(qtbot, tmp_path, drawn):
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
    # A maximum over the whole field passes through no one point: no crosshair, no accent line in a strip, no x / y readout.
    assert inp.crosshair is False
    made = drawn.made[0]
    assert [len(made[k].lines) for k in ("xy", "xz", "yz")] == [0, 0, 0], "a crosshair or a cut line was drawn"
    assert not any(line.startswith("x ") for line in made["text"]), made["text"]


def test_the_stretch_is_printed_and_recorded_for_every_file_and_is_the_rule_s(qtbot, tmp_path, drawn):
    from matplotlib.textpath import TextPath

    from review.features.batch_export import side_views_panel
    from ui import theme

    panel, _ctx, out = _open(qtbot, tmp_path)
    panel._run_batch()
    rows = _rows(out)
    aspect = 1.0 / 0.75                                                              # 1.0 um a plane, 0.75 um a pixel
    width, height = (v * side_views_panel.LAYOUT_DPI for v in side_views_panel.FIGSIZE)
    for row, lay, (inp, _region) in zip(rows, drawn.layouts, drawn, strict=True):
        factor = int(row["z_stretch"])
        # The margin left of the XY image is the padding plus the widest tick label, measured here in the tick type size: the
        # figure's tick labels are the plane numbers 1, 3 and 5 of a five-plane field (no recorded numbers).
        widest = max(TextPath((0, 0), t, size=theme.PlotType.small).get_extents().width for t in ("1", "3", "5"))
        left = lay["xy"][0]
        assert left > fig._PAD + widest * side_views_panel.LAYOUT_DPI / 72.0, "the margin holds the tick labels"
        assert left == pytest.approx(fig._PAD + fig._tick_label_px(["1", "3", "5"], side_views_panel.LAYOUT_DPI))
        # With that margin the scale is the room left over (desk form: the YZ strip beside the image, the XZ strip under it) ...
        def scale(f):
            strip = DEPTH * aspect * f
            return min((width - left - fig._PAD - fig._GAP) / (64 + strip), (height - 2 * fig._PAD - fig._GAP) / (64 + strip))

        assert lay["scale"] == pytest.approx(scale(factor), rel=1e-9)
        # ... and the factor is the smallest whole one that makes the strip at least the minimum thick at that scale.
        assert DEPTH * aspect * factor * scale(factor) >= sv.MIN_STRIP_PX
        assert DEPTH * aspect * (factor - 1) * scale(factor) < sv.MIN_STRIP_PX, "stretched by more than the rule asks"
        assert inp.depth == DEPTH
    assert len({r["z_stretch"] for r in rows}) == 1 and int(rows[0]["z_stretch"]) > 1   # the fixture is one the rule must stretch
    assert {float(r["um_per_plane"]) for r in rows} == {1.0}
    assert all(f"Z stretched ×{r['z_stretch']}" in text and "true: 1.0 µm per plane" in text for r, text in zip(rows, drawn.texts, strict=True))   # printed on every file
    assert all(r["mode"] == "max" for r in rows) and "x" not in rows[0] and "y" not in rows[0], "no crosshair, so no x / y column"


def test_the_xy_panel_is_the_measured_plane_named_on_the_figure(qtbot, tmp_path, drawn):
    panel, _ctx, out = _open(qtbot, tmp_path, handling="plane", plane=3)
    panel._run_batch()
    inp, _region = drawn[0]
    assert inp.plane == 3 and "XY: the measured plane" in inp.note and "A01 · field 001 · 00h00m" in inp.note
    raw = _raw_stack(tmp_path / "ds", "A01", timepoint_token(0))
    lo, hi = float(raw[3].min()), float(raw[3].max())                                # no saved range: the first field's own image
    from review.core.frame_render import lut_to_u8

    assert inp.lut == (lo, hi)
    assert "plane 4" in drawn.made[0]["text"], "the measured plane is named by its number"
    assert drawn.made[0]["xz"].lines and len(drawn.made[0]["xz"].lines) == 1, "the plane line, and no crosshair line"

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
    # the pixel size is unknown, so the strip cannot be drawn at true scale; the Z step (1 µm in the fixture) is still recorded and printed
    rows = _rows(out)
    assert {r["um_per_plane"] for r in rows} == {"1.0"}
    # the CSV's note is the figure's own head line, a whole sentence with its factor, and it names the pixel size, not the spacing
    assert [r["note"] for r in rows] == [text[0] for text in drawn.texts]
    assert all(text[0].startswith("Pixel size unknown: planes drawn ×") and text[0].rsplit("×", 1)[1].isdigit() for text in drawn.texts)
    assert all("true: 1.0 µm per plane" in text for text in drawn.texts)


def test_a_run_with_a_pixel_size_and_no_z_step_notes_only_the_spacing(qtbot, tmp_path, drawn, monkeypatch):
    """Wrong implementation: the export leaves the pixel size out of what it hands the figure and the note, which then say both
    sizes are unknown."""
    from review.data import dataset_dims

    panel, _ctx, out = _open(qtbot, tmp_path)
    monkeypatch.setattr(dataset_dims, "dataset_scale", lambda _ctx: (0.75, None))
    panel._run_batch()
    rows = _rows(out)
    assert rows and all(r["note"].startswith("Z spacing unknown: planes drawn ×") for r in rows), [r["note"] for r in rows]
    assert all(text[0].startswith("Z spacing unknown: planes drawn ×") for text in drawn.texts)


def test_the_destinations_are_files_only(qtbot, tmp_path):
    panel, _ctx, _out = _open(qtbot, tmp_path)
    assert panel._has_saved_plots() is False and panel._to_deck_cb is None and panel._to_gallery_cb is None


def test_a_dataset_with_no_stacks_is_refused_and_the_mode_is_not_offered(qtbot, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    from review.features.batch_export import side_views_panel, tab_view

    panel, ctx, out = _open(qtbot, tmp_path)
    from review.data import dataset_dims

    monkeypatch.setattr(dataset_dims, "dataset_has_stacks", lambda _ctx: False)        # what both the run and the bar ask
    ctx.state.review_image.has_stacks = None                                            # the answer is kept per dataset; a new dataset asks again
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
    ctx, window = minimal_shell(qtbot, saves=True)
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
    # The run itself is stubbed at the per-group function, so what is asked is the real pre-flight and what
    # "started" means is that the first group's export was reached.
    monkeypatch.setattr(type(panel), "_export_group", lambda self, *a, **k: started.append(a) or None)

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


def _one_plane_in(monkeypatch, wells):
    """Make every field of *wells* read as one plane (``ImageRepository.page_count``, what the run asks before decoding)."""
    from review.data.image_repository import ImageRepository

    real = ImageRepository.page_count
    monkeypatch.setattr(ImageRepository, "page_count",
                        staticmethod(lambda ref: 1 if ref is not None and any(f"{w}.zip" in str(ref.zip_path) for w in wells) else real(ref)))


def test_a_field_of_one_plane_gets_a_row_saying_so_and_no_figure(qtbot, tmp_path, drawn, monkeypatch):
    from review.features.batch_export import side_views_panel

    panel, _ctx, out = _open(qtbot, tmp_path)
    _one_plane_in(monkeypatch, ("A02",))
    panel._run_batch()
    rows = _rows(out)
    assert [r["well"] for r in rows] == ["A01"] * TIMEPOINTS + ["A02"] * TIMEPOINTS
    a02 = [r for r in rows if r["well"] == "A02"]
    assert all(r["note"] == side_views_panel.ONE_PLANE_NOTE and r["file"] == "" and r["plane"] == "" for r in a02)
    assert len(drawn) == TIMEPOINTS and not list(out.glob("side_views_Drug_A_A02_*"))


def test_a_group_whose_fields_all_hold_one_plane_is_skipped_by_name_and_still_listed(qtbot, tmp_path, drawn, monkeypatch):
    from review.features.batch_export import side_views_panel
    from review.features.batch_export.base_panel import SkippedJob

    panel, _ctx, out = _open(qtbot, tmp_path)
    _one_plane_in(monkeypatch, ("A01", "A02"))
    outcomes = []
    real = side_views_panel.SideViewsBatchExportPanel._export_group

    def spy(self, *a, **k):
        outcomes.append(real(self, *a, **k))
        return outcomes[-1]

    monkeypatch.setattr(side_views_panel.SideViewsBatchExportPanel, "_export_group", spy)
    panel._run_batch()
    assert len(outcomes) == 1 and isinstance(outcomes[0], SkippedJob)
    assert str(outcomes[0]) == "Drug A: none of its fields holds more than one plane — no side views drawn"
    assert drawn == [] and not list(out.glob("side_views_Drug_A_*"))
    # Nothing was drawn, so the runner committed nothing, and the CSV is written alone: the skipped fields are still listed, and why.
    rows = _rows(out)
    assert [(r["well"], r["timepoint"]) for r in rows] == [(w, timepoint_token(i)) for w in ("A01", "A02") for i in range(TIMEPOINTS)]
    assert {r["note"] for r in rows} == {side_views_panel.ONE_PLANE_NOTE} and {r["file"] for r in rows} == {""}


def test_a_dataset_cut_to_uneven_planes_is_refused_for_the_whole_run(qtbot, tmp_path, drawn, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    from review.data import dataset_dims

    panel, _ctx, out = _open(qtbot, tmp_path)
    monkeypatch.setattr(dataset_dims, "source_planes", lambda _ctx: ((2, 4, 7), 10))
    said = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: said.append(a[-1]))
    panel._run_batch()
    assert said == ["Side views need evenly spaced planes; this dataset keeps planes 3, 5, 8."]
    assert drawn == [] and not out.exists()
    monkeypatch.setattr(dataset_dims, "source_planes", lambda _ctx: ((2, 4, 6), 10))   # evenly spaced: the run goes ahead
    panel._run_batch()
    assert said == ["Side views need evenly spaced planes; this dataset keeps planes 3, 5, 8."] and len(drawn) == 2 * TIMEPOINTS


def test_a_run_of_two_groups_writes_one_csv_holding_both(qtbot, tmp_path, drawn):
    panel, _ctx, out = _open(qtbot, tmp_path)
    panel._groups = [BarGroup("Drug A", solo_wells=["A01"]), BarGroup("Drug B", solo_wells=["A02"])]
    panel._run_batch()
    assert sorted(f.name for f in out.glob("*.csv")) == ["side_views_fields.csv"]
    rows = _rows(out)
    assert [(r["group"], r["well"]) for r in rows] == [("Drug A", "A01")] * TIMEPOINTS + [("Drug B", "A02")] * TIMEPOINTS
    assert {r["file"] for r in rows if r["group"] == "Drug B"} == {f"side_views_Drug_B_A02_001_{timepoint_token(i)}.png" for i in range(TIMEPOINTS)}


def test_each_well_is_listed_once_per_run_by_the_count_and_the_export_together(qtbot, tmp_path, drawn, monkeypatch):
    panel, _ctx, _out = _open(qtbot, tmp_path)
    listed = []
    real = panel._fields_of
    monkeypatch.setattr(panel, "_fields_of", lambda cache, well, channel: listed.append(well) or real(cache, well, channel))
    panel._run_batch()
    assert listed == ["A01", "A02"] and len(drawn) == 2 * TIMEPOINTS
    panel._run_batch()                                                   # a new run lists again: the images may have changed between runs
    assert listed == ["A01", "A02"] * 2


def test_the_status_line_names_every_field_as_it_is_drawn_and_the_run_never_pumps_the_event_loop(qtbot, tmp_path, drawn, monkeypatch):
    from PySide6.QtWidgets import QApplication

    panel, _ctx, _out = _open(qtbot, tmp_path)
    seen, events = [], []
    real_set = panel._prog_lbl.setText
    monkeypatch.setattr(panel._prog_lbl, "setText", lambda text: seen.append(text) or real_set(text))
    monkeypatch.setattr(QApplication, "processEvents", staticmethod(lambda *a: events.append(len(drawn))))
    panel._run_batch()
    fields = [t for t in seen if "field " in t and " of " in t]
    n = 2 * TIMEPOINTS
    assert fields == [f"Exporting 'Drug A' (1/1): field {i} of {n} ({w} 001 {timepoint_token(t)})…"
                      for i, (w, t) in enumerate(((w, t) for w in ("A01", "A02") for t in range(TIMEPOINTS)), 1)]
    assert events == [], "the run reports through the worker's queued progress signal; it never pumps the GUI's event loop itself"



def _field_brightness(raw) -> float:
    return float(raw.max(axis=0).max())


def test_every_field_of_a_run_is_drawn_in_the_page_s_saved_range_and_tint(qtbot, tmp_path, drawn):
    from review.core.frame_render import lut_to_u8, tint_rgb

    panel, ctx, out = _open(qtbot, tmp_path)
    ctx.state.image_view.lut_by_channel["gfp"] = (150.0, 900.0)          # what the Brightness page saved for the channel
    ctx.state.review_image.tint_color = (255, 0, 160)
    panel._run_batch()
    assert len(drawn) == 2 * TIMEPOINTS
    for (inp, _region), row in zip(drawn, _rows(out), strict=True):
        assert inp.lut == (150.0, 900.0) and inp.tint == (255, 0, 160) and inp.publication is True
        raw = _raw_stack(tmp_path / "ds", row["well"], row["timepoint"])
        assert np.array_equal(inp.rgb, tint_rgb(lut_to_u8(raw.max(axis=0), 150.0, 900.0), (255, 0, 160)))
        assert (float(row["lut_lo"]), float(row["lut_hi"])) == (150.0, 900.0)


def test_with_no_saved_range_every_field_takes_the_first_field_s_range(qtbot, tmp_path, drawn):
    panel, ctx, out = _open(qtbot, tmp_path)
    assert ctx.state.image_view.lut_by_channel.get("gfp") is None
    panel._run_batch()
    raws = [_raw_stack(tmp_path / "ds", w, timepoint_token(i)) for w in ("A01", "A02") for i in range(TIMEPOINTS)]
    # The fixture's timepoints differ in brightness, so a range chosen field by field would differ from field to field.
    assert len({_field_brightness(r) for r in raws}) == TIMEPOINTS
    first = raws[0].max(axis=0)
    window = (float(first.min()), float(first.max()))
    assert [inp.lut for inp, _r in drawn] == [window] * len(drawn)
    assert {(float(r["lut_lo"]), float(r["lut_hi"])) for r in _rows(out)} == {window}
    assert ctx.state.image_view.lut_by_channel.get("gfp") is None, "the run reads the page's range; it does not set one"


def test_the_saved_file_keeps_the_figure_s_own_style_on_a_white_page(qtbot, tmp_path, monkeypatch):
    """What reached the file: the Properties style pass ran (``save_export_figure``), and the figure is still its own: no grid line over
    a strip, the tick labels in the size the margin was measured for, the page white and the text in the publication ink."""
    from review.features.batch_export import base_panel
    from ui import theme

    real = base_panel.save_export_figure
    saved = []

    def spy(figure, path, fmt, **kw):
        real(figure, path, fmt, **kw)
        saved.append(figure)

    monkeypatch.setattr(base_panel, "save_export_figure", spy)
    panel, _ctx, _out = _open(qtbot, tmp_path)
    panel._run_batch()
    assert len(saved) == 2 * TIMEPOINTS
    import matplotlib.colors as mcolors

    for figure in saved:
        for ax in figure.axes:
            assert not any(line.get_visible() for line in ax.get_xgridlines() + ax.get_ygridlines()), "a grid line over the image"
            sizes = {t.get_fontsize() for t in ax.get_xticklabels() + ax.get_yticklabels() if t.get_text()}
            assert sizes <= {theme.PlotType.small}, sizes
        assert mcolors.to_hex(figure.patch.get_facecolor()) == theme.CPub.bg.lower()
        inks = {mcolors.to_hex(t.get_color()) for t in figure.texts}
        assert inks == {theme.CPub.text_muted.lower()}, inks
