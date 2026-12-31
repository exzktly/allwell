"""Saved Plots PDF report builder + image-grid downsample dpi."""
from __future__ import annotations

from types import SimpleNamespace

import matplotlib
matplotlib.use("Agg")
import matplotlib.image as mpimg
import numpy as np

from review.features.saved_plots._report import build_saved_plots_report


def _rec(rid, title, tab, summary):
    return SimpleNamespace(id=rid, title=title, tab=tab,
                           created_at="2026-01-01T10:00:00", summary=summary, copied_from="")


def test_report_writes_valid_multipage_pdf(tmp_path):
    img = tmp_path / "a.png"
    mpimg.imsave(str(img), (np.random.rand(30, 50, 3) * 255).astype("uint8"))
    recs = [
        _rec("1", "Bar A", "Bar Plots", "Tab: Bar Plots\nWells (2): A01, B01"),
        _rec("2", "Missing", "Line Graphs", "Tab: Line Graphs"),  # no image
    ]
    paths = {"1": img, "2": tmp_path / "nope.png"}
    out = tmp_path / "report.pdf"

    built = build_saved_plots_report(
        recs, lambda r: paths[r.id], out,
        dataset_name="demo", summary_for=lambda r: r.summary)

    assert [p.pages for p in built.plots] == [(2,), (3,)] and built.pages == 3
    assert [p.id for p in built.not_drawn()] == ["2"]
    assert out.exists()
    assert out.read_bytes()[:5] == b"%PDF-"
    assert out.stat().st_size > 1000


def test_report_empty_records_still_writes_cover(tmp_path):
    out = tmp_path / "empty.pdf"
    built = build_saved_plots_report([], lambda r: None, out, dataset_name="d")
    assert built.plots == () and built.pages == 1
    assert out.read_bytes()[:5] == b"%PDF-"


def test_downsample_dpi_caps_longest_side():
    from review.features.image_browser.image_table.export import _downsample_dpi

    # 10in wide at 300dpi would be 3000px → capped to 1600/10 = 160 dpi.
    assert _downsample_dpi(300, 10.0, 4.0, max_px=1600) == 160
    # Never exceeds the original dpi (small figure).
    assert _downsample_dpi(120, 2.0, 2.0, max_px=1600) == 120
    # Never below the floor.
    assert _downsample_dpi(300, 100.0, 100.0, floor=60) == 60


def test_area_pool_rgb_averages_each_block():
    """The gallery snapshot must read at the live grid's brightness.

    The live thumbnail hands its RGB to Qt's smooth transform, which area-averages,
    so the pre-shrink here averages too. Peak-preserving pooling dilates sparse
    fluorescence and made the saved image brighter than the table it came from.
    """
    from review.features.image_browser.image_table.export import _area_pool_rgb

    # A single bright 2×2 spot on black, pooled 5× → one block of 25 pixels holds
    # the 4 bright ones, so the block averages to 4/25 of full scale.
    rgb = np.zeros((100, 100, 3), np.uint8)
    rgb[10:12, 10:12] = 255
    out = _area_pool_rgb(rgb, 20)  # ~5× shrink
    assert max(out.shape[:2]) <= 20
    assert int(out.max()) == round(255 * 4 / 25)
    # No-op when already within budget.
    small = np.zeros((10, 10, 3), np.uint8)
    assert _area_pool_rgb(small, 20) is small

