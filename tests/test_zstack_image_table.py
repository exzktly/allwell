"""The Image Table's *Plane* Fixed chip, its one ``_ROOT_DIMS``, and the ``Z:`` token on every export label.

No app is built, but the shelf is: the chip is made by the real ``_build_fixed`` on the real builder's host widget
(CLAUDE.md §7.6). The five-plane fixture holds the disc value ``10 * (k + 1)`` over a background of ``BACKGROUNDS[k]``,
chosen so that the measured plane, plane index 3, the maximum and the mean each give a different (disc, background) pair.
"""
from __future__ import annotations

import io
import zipfile
from types import SimpleNamespace

import numpy as np
import pytest
import tifffile

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication, QComboBox, QVBoxLayout, QWidget

from review.core.dataset_state import DatasetState
from review.data import frame_load
from review.data import image_discovery as D
from review.domain.z_view import ZView
from review.features.image_browser.image_table import builder_view as B
from review.features.image_browser.image_table import image_compose as IC
from review.features.image_browser.image_table import state as S
from review.features.image_browser.image_table.state import ImageTableState, plane_token, plane_view, spec_from_state
from tests._real_state import app_state, viewer_ctx

_app = QApplication.instance() or QApplication([])

H, W = 16, 20
BACKGROUNDS = [0, 3, 1, 9, 2]
DISC = (slice(4, 10), slice(5, 12))
BG = (0, 0)
DEPTH = 5


def _stack(depth: int = DEPTH) -> np.ndarray:
    out = np.zeros((depth, H, W), np.uint16)
    for k in range(depth):
        out[k] = BACKGROUNDS[k]
        out[k][DISC] = 10 * (k + 1)
    return out


def _member(tmp_path):
    buf = io.BytesIO()
    tifffile.imwrite(buf, _stack(), photometric="minisblack", metadata={"axes": "ZYX"})
    zp = tmp_path / "A01.zip"
    with zipfile.ZipFile(zp, "w", zipfile.ZIP_STORED) as zf:
        zf.writestr("A01_GFP_F001_0.tif", buf.getvalue())
    return D.ImgRef(zip_path=zp, zip_member="A01_GFP_F001_0.tif")


def _ctx(block, fixed=None, *, labels=None):
    ds = DatasetState()
    ds.pipeline_info = {"z": block} if block else {}
    ds.well_labels = labels or {}
    table = ImageTableState()
    table.fixed_vals = dict(fixed or {})
    notes: list[str] = []
    return viewer_ctx(state=app_state(dataset=ds, image_table=table),
                           notify=SimpleNamespace(set_status=notes.append), notes=notes)


# The run measured plane index 1 (disc 20, background 3) of five.
PLANE_RUN = {"handling": "plane", "plane_index": 1, "planes_total": DEPTH, "page0_wells": []}
MAX_RUN = {"handling": "max", "planes_total": 11, "plane_indices": list(range(11)), "page0_wells": []}


def _pixel(ctx, tmp_path, monkeypatch):
    ref = _member(tmp_path)
    monkeypatch.setattr(frame_load, "load_well_channel", lambda *a, **k: {("F001", "0"): ref})
    arr = IC._load_array(ctx, {}, "A01", "GFP", "0", "F001")
    return float(arr[DISC][0, 0]), float(arr[BG])


# ── one definition ───────────────────────────────────────────────────────────────────────────────────────────────

def test_one_root_dims():
    assert B._ROOT_DIMS is S._ROOT_DIMS
    assert B.ROOT_LABEL is S.ROOT_LABEL
    assert S.FIXED_ONLY_DIMS == ("plane",)
    assert "plane" not in S._ROOT_DIMS
    assert S.ROOT_LABEL["plane"] == "Plane"


def test_plane_is_offered_only_on_a_stack_dataset():
    spec = spec_from_state(ImageTableState())
    assert B._fixed_dims(spec, _ctx(PLANE_RUN)) == ["well", "timepoint", "fov", "plane"]
    assert B._fixed_dims(spec, _ctx({"handling": None, "planes_total": 1})) == ["well", "timepoint", "fov"]
    assert B._fixed_dims(spec) == ["well", "timepoint", "fov"]          # no ctx: today's answer


def test_plane_never_goes_on_an_axis():
    state = ImageTableState()
    state.row_dims, state.col_dims = ["plane"], ["well"]
    spec = spec_from_state(state)
    assert spec.rows.root is None and spec.cols.root == "well"
    assert B.chip_moves(spec, "plane") == []
    assert not B._accept_axis("plane") and not B._accept_fixed("plane")


# ── the chip, built by the real builder ──────────────────────────────────────────────────────────────────────────

def _fixed_host(ctx, spec):
    host = QWidget()
    QVBoxLayout(host)
    ctx.runtime = SimpleNamespace(image_table=SimpleNamespace(fixed_panel_body=host, builder_dirty=False))
    return host


def test_the_chip_offers_the_show_choices_and_stores_a_token(monkeypatch):
    ctx = _ctx(PLANE_RUN)
    spec = spec_from_state(ctx.state.image_table)
    monkeypatch.setattr(B, "_schedule_apply", lambda c: None)
    monkeypatch.setattr(B, "_refresh_shape", lambda c, s: None)
    for dim in ("well", "timepoint", "fov"):
        spec.fixed[dim] = ""
    monkeypatch.setattr(B, "_root_values", lambda c, d, _orig=B._root_values: ["x"] if d != "plane" else _orig(c, d))
    host = _fixed_host(ctx, spec)
    B._build_fixed(ctx, spec)
    combos = host.findChildren(QComboBox)
    plane = combos[-1]
    labels = [plane.itemText(i) for i in range(plane.count())]
    # a One plane run measured plane 2 only: the planes it did not use are marked
    assert labels == ["As measured", "Max projection", "Mean projection", "1 (not measured)", "2",
                      "3 (not measured)", "4 (not measured)", "5 (not measured)"]
    assert spec.fixed["plane"] == "measured"
    plane.setCurrentIndex(labels.index("4 (not measured)"))
    assert spec.fixed["plane"] == "plane:3"                  # the 0-based index, never the label
    assert ctx.runtime.image_table.builder_dirty is True
    plane.setCurrentIndex(labels.index("Max projection"))
    assert spec.fixed["plane"] == "max"


# ── the pinned plane reaches the pixels ──────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("token,expected", [
    ("measured", (20.0, 3.0)),          # the run's own plane, index 1
    ("plane:3", (40.0, 9.0)),
    ("max", (50.0, 9.0)),
    ("mean", (30.0, 3.0)),
])
def test_the_pinned_plane_reaches_the_pixels(tmp_path, monkeypatch, token, expected):
    ctx = _ctx(PLANE_RUN, {"plane": token})
    assert _pixel(ctx, tmp_path, monkeypatch) == expected


def test_a_stored_plane_pins_nothing_on_a_two_d_dataset(tmp_path, monkeypatch):
    ctx = _ctx({"handling": None, "planes_total": 1}, {"plane": "plane:3"})
    assert IC.pinned_z_view(ctx) == ZView.MEASURED
    assert ctx.state.image_table.fixed_vals == {"plane": "plane:3"}         # kept in the layout, unused


# ── every export label carries the token ─────────────────────────────────────────────────────────────────────────

CELL = {"well": "A01", "chan": "GFP", "tp": "0", "fov": "F001"}


def test_every_export_label_carries_the_token():
    from review.features.image_browser.image_table import export as X

    measured = _ctx(MAX_RUN)
    assert IC.cell_identity_label(measured, CELL).endswith("  Z:max")             # as measured too
    pinned = _ctx({**MAX_RUN, "planes_total": 11}, {"plane": "plane:5"})
    label = IC.cell_identity_label(pinned, CELL)
    assert label.endswith("  Z:6/11")
    assert X._cell_title(pinned, CELL, None) == label                              # the PNG title

    named: list[str] = []
    frames = SimpleNamespace(record=lambda slot, **kw: named.append(kw["name"]))
    X._record_frame(frames, pinned, cell=CELL, slot=(0, 0), clean=None, chrome=None, overlay_chans=None,
                    cell_max_px=None, title="t", title_pt=8.0)
    assert named == [label]                                                        # the pptx frame name


def test_a_two_d_dataset_label_is_unchanged():
    ctx = _ctx(None, {"plane": "plane:5"})
    assert not IC.cell_identity_label(ctx, CELL).endswith("Z:6")
    assert "Z:" not in IC.cell_identity_label(ctx, CELL)


# ── the layout keeps an index, and a restore clamps ──────────────────────────────────────────────────────────────

def test_the_token_round_trips_as_an_index():
    assert plane_token("plane", 3) == "plane:3"
    assert plane_view("plane:3") == ZView("plane", 3)
    assert plane_view("max") == ZView("max") and plane_view("mean") == ZView("mean")
    assert plane_view("measured") == ZView.MEASURED
    assert plane_view("plane:x") == ZView.MEASURED and plane_view(None) == ZView.MEASURED


def test_a_saved_plane_round_trips_and_clamps():
    from review.features.image_browser.image_table import view_state_io as V

    ctx = _ctx({**PLANE_RUN, "planes_total": 3})
    ctx.state.image_table.fixed_vals = {"plane": "plane:3", "fov": "F001"}
    V._clamp_restored_plane(ctx)
    assert ctx.state.image_table.fixed_vals == {"plane": "plane:2", "fov": "F001"}
    assert ctx.notes == ["Image Table: Plane 4 is not in this stack (3 planes). Using 3."]
    ctx.notes.clear()
    V._clamp_restored_plane(ctx)                                    # now inside the stack: nothing to say
    assert ctx.notes == []
    assert ctx.state.image_table.fixed_vals["plane"] == "plane:2"


def test_a_saved_plane_survives_the_layout_snapshot():
    from review.features.image_browser.image_table import view_state_io as V

    ctx = _ctx(PLANE_RUN, {"plane": "plane:3"})
    assert V._snapshot_builder(ctx)["fixed_vals"] == {"plane": "plane:3"}


# ── look-only outlines ───────────────────────────────────────────────────────────────────────────────────────────

def _outline_pixels(look_only: bool) -> int:
    arr = np.full((64, 64), 5.0, np.float32)
    mask = np.zeros((64, 64), np.int32)
    mask[10:50, 10:50] = 1                                           # a 40 px square: a 156 px perimeter
    rgb = IC._compose_image_table_rgb(arr, mask, lo=0.0, hi=10.0, cmap_name="Greys", is_overlay=False,
                                      show_boundaries=True, look_only=look_only)
    return int(np.all(rgb == 255, axis=-1).sum())


def test_outlines_on_a_pinned_plane_are_dashed():
    whole, dashed = _outline_pixels(False), _outline_pixels(True)
    assert whole == 156
    assert 0.3 * whole < dashed < 0.7 * whole


def test_the_table_dashes_outlines_only_for_a_pinned_non_measured_plane():
    assert IC.pinned_z_view(_ctx(PLANE_RUN, {"plane": "plane:3"})) == ZView("plane", 3)
    assert IC.pinned_z_view(_ctx(PLANE_RUN, {"plane": "measured"})) == ZView.MEASURED
    assert IC.pinned_z_view(_ctx(PLANE_RUN)) == ZView.MEASURED


def test_the_hover_says_measured_for_the_cell_value_on_a_pinned_plane():
    pinned = _ctx(PLANE_RUN, {"plane": "plane:3"})
    assert IC.measured_mfi_suffix(pinned, "  MFI:12.0") == "  measured: MFI:12.0"
    assert IC.measured_mfi_suffix(_ctx(PLANE_RUN), "  MFI:12.0") == "  MFI:12.0"
    assert IC.measured_mfi_suffix(pinned, "") == ""
    assert IC.pinned_plane_token(pinned) == "plane:3" and IC.pinned_plane_token(_ctx(PLANE_RUN)) is None


# ── what the grid shows is what Generate drew, not what the chip says now ────────────────────────────────────────

def _generated(ctx):
    """Generate has run at the chip's present value."""
    IC.snapshot_drawn_plane(ctx)


def test_moving_the_chip_without_generate_changes_nothing_that_describes_the_drawn_grid(tmp_path, monkeypatch):
    ctx = _ctx({**PLANE_RUN, "planes_total": DEPTH}, {"plane": "plane:2"})
    _generated(ctx)                                                # drawn at plane number 3: disc 30, background 1
    ctx.state.image_table.fixed_vals["plane"] = "plane:3"          # the chip moved; the layout applied; no Generate
    assert _pixel(ctx, tmp_path, monkeypatch) == (30.0, 1.0)       # not the new plane's (40, 9)
    assert IC.cell_identity_label(ctx, CELL).endswith("  Z:3/5")   # not Z:4/5
    assert IC.pinned_plane_token(ctx) == "plane:2"
    assert IC.measured_mfi_suffix(ctx, "  MFI:1.0") == "  measured: MFI:1.0"
    _generated(ctx)                                                # Generate again: now it is drawn at plane number 4
    assert _pixel(ctx, tmp_path, monkeypatch) == (40.0, 9.0)
    assert IC.cell_identity_label(ctx, CELL).endswith("  Z:4/5")


def test_moving_the_chip_back_to_measured_is_not_seen_until_generate():
    ctx = _ctx(PLANE_RUN, {"plane": "plane:2"})
    _generated(ctx)
    ctx.state.image_table.fixed_vals["plane"] = "measured"
    assert IC.pinned_z_view(ctx) == ZView("plane", 2)


# ── dashed outlines, through cell_display_rgb ────────────────────────────────────────────────────────────────────

def _display_outline_pixels(monkeypatch, ctx) -> int:
    arr = np.full((64, 64), 5.0, np.float32)
    mask = np.zeros((64, 64), np.int32)
    mask[10:50, 10:50] = 1
    monkeypatch.setattr(IC, "_row_display_opts", lambda c, r, tok=None: (False, True, ""))
    monkeypatch.setattr(IC, "_parse_lut", lambda c, r, tok: (0.0, 10.0))
    monkeypatch.setattr(IC, "_row_cmap_name", lambda c, r, tok: "Greys")
    monkeypatch.setattr(IC, "_row_log_scale", lambda c, r, tok: False)
    monkeypatch.setattr(IC, "_row_label_colors", lambda c, r, tok: False)
    monkeypatch.setattr(IC, "_load_mask_array", lambda *a, **k: mask)
    rgb = IC.cell_display_rgb(ctx, {}, CELL, 0, None, arr)
    return int(np.all(rgb == 255, axis=-1).sum())


def test_cell_display_rgb_dashes_outlines_under_a_pinned_plane(monkeypatch):
    solid = _display_outline_pixels(monkeypatch, _ctx(PLANE_RUN))
    dashed = _display_outline_pixels(monkeypatch, _ctx(PLANE_RUN, {"plane": "plane:3"}))
    assert solid == 156
    assert 0.3 * solid < dashed < 0.7 * solid


# ── the hover, through the cell's real event filter ──────────────────────────────────────────────────────────────

def _hover(monkeypatch, ctx, tmp_path):
    from PySide6.QtCore import QEvent, QPointF
    from PySide6.QtGui import QPixmap
    from PySide6.QtWidgets import QLabel, QToolTip

    from review.features.image_browser.image_table import controller as C

    ref = _member(tmp_path)
    monkeypatch.setattr(frame_load, "load_well_channel", lambda *a, **k: {("F001", "0"): ref})
    monkeypatch.setattr(C, "_row_display_opts", lambda c, r, tok=None: (False, False, ""))
    monkeypatch.setattr(C, "_find_ratio_for_channel", lambda c, ch: None)
    monkeypatch.setattr(C, "_cell_mfi", lambda *a, **k: 12.5)
    C._HOVER_ARRAY = ((), None)
    shown: list[str] = []
    monkeypatch.setattr(QToolTip, "showText", staticmethod(lambda pt, text, *a: shown.append(text)))
    lbl = QLabel()
    lbl.resize(W, H)
    lbl.setPixmap(QPixmap(W, H))
    lbl._raw_shape = (H, W)
    C._install_cell_events(ctx, lbl, None, "A01", "GFP", "0", "F001")

    class _Move:
        type = staticmethod(lambda: QEvent.MouseMove)
        position = staticmethod(lambda: QPointF(6, 5))
        globalPosition = staticmethod(lambda: QPointF(6, 5))

    def read() -> str:
        lbl._image_table_event_filter.eventFilter(lbl, _Move)
        return shown[-1]
    return read, lbl


def test_the_hover_reads_the_drawn_plane_and_prefixes_the_measured_value(tmp_path, monkeypatch):
    ctx = _ctx(PLANE_RUN, {"plane": "plane:2"})
    _generated(ctx)
    read, lbl = _hover(monkeypatch, ctx, tmp_path)
    text = read()
    assert "(6, 5) = 30" in text and text.endswith("measured: MFI:12.5")
    ctx.state.image_table.fixed_vals["plane"] = "plane:3"          # moved, not generated: the same cell reads the same
    assert "(6, 5) = 30" in read()
    _generated(ctx)                                                # generated: the held frame must not be served stale
    assert "(6, 5) = 40" in read()


def test_the_hover_of_a_measured_grid_has_no_measured_prefix(tmp_path, monkeypatch):
    ctx = _ctx(PLANE_RUN)
    _generated(ctx)
    read, _lbl = _hover(monkeypatch, ctx, tmp_path)
    text = read()
    assert "(6, 5) = 20" in text and text.endswith("  MFI:12.5") and "measured:" not in text


def test_a_dataset_swap_forgets_the_drawn_plane_and_the_restore_clamp():
    """``clear_caches`` runs on every dataset load. Without its two resets, a clamp said on dataset A would be repeated on
    dataset B's Generate whenever B draws the same ``plane:<n>`` token, and B's labels would describe A's drawn plane."""
    table = ImageTableState()
    table.drawn_plane = "plane:2"
    table.plane_clamp = ("plane:2", "Plane 4 is not in this stack (3 planes). Using 3.")
    table.clear_caches()
    assert table.drawn_plane is None
    assert table.plane_clamp is None
    ctx = viewer_ctx(state=app_state(image_table=table))
    assert IC.plane_clamp_clause(ctx) == ""
