"""Batch Export calls each mode by the name of the Plotting page it exports, in Plotting's order (UX review U10).

The mode bar said "Line" and "Bar" — and in that order — beside Plotting's *Bar Plots* and *Line Graphs*, so the one
plot had two names, and each mode's page title was a third copy written by hand. The names and order now come from
``batch_export._modes``; this holds them against the feature registry, which is what names the Plotting pages.
"""

from __future__ import annotations

import pytest

from review.features.batch_export import _modes, tab_view
from review.features.registry import build_feature_registry


@pytest.fixture(scope="module")
def registry():
    return build_feature_registry()


def test_the_mode_bar_offers_these_names_in_this_order():
    assert [label for label, _key, _feature in tab_view._MODES] == [
        "Bar Plots", "Line Graphs", "Response Curves", "Scatter Plot (cells)", "Scatter Plot (aggregate)", "Nanowells",
        "Segmentation (side views)"]


def test_every_mode_is_named_after_a_page_the_registry_has(registry):
    for key, page, _qualifier, _feature in _modes.MODES:
        assert registry.get(page) is not None, f"mode {key!r} is named after {page!r}, which is no page"


def test_the_modes_of_plotting_pages_come_in_plotting_s_order(registry):
    plotting = list(registry.sub_leaves("Plotting"))
    pages = [page for _key, page, _q, _f in _modes.MODES if page in plotting]
    assert pages == sorted(pages, key=plotting.index), (pages, plotting)


@pytest.mark.parametrize("cls_name,key", [
    ("LineBatchExportPanel", "line"), ("BarBatchExportPanel", "bar"), ("ScatterBatchExportPanel", "scatter_cells"),
])
def test_a_panel_exports_the_page_its_mode_is_named_after(cls_name, key):
    import review.features.batch_export as pkg
    page = next(p for k, p, _q, _f in _modes.MODES if k == key)
    assert getattr(pkg, cls_name)._SOURCE_TAB == page


def test_a_panel_s_title_is_its_mode_s_name():
    from review.features.batch_export.bar_panel import BarBatchExportPanel
    from review.features.batch_export.line_panel import LineBatchExportPanel
    from review.features.batch_export.nanowell_panel import NanowellBatchExportPanel
    from review.features.batch_export.response_panel import ResponseBatchExportPanel
    from review.features.batch_export.scatter_panel import ScatterBatchExportPanel
    from review.features.batch_export.side_views_panel import SideViewsBatchExportPanel

    def title(cls, **attrs):
        panel = cls.__new__(cls)           # the title reads no widget, only the class and the scatter mode
        for k, v in attrs.items():
            setattr(panel, k, v)
        return panel._mode_title()

    assert title(LineBatchExportPanel) == "Line Graphs"
    assert title(BarBatchExportPanel) == "Bar Plots"
    assert title(ResponseBatchExportPanel) == "Response Curves"
    assert title(NanowellBatchExportPanel) == "Nanowells"
    assert title(SideViewsBatchExportPanel) == "Segmentation (side views)"
    assert title(ScatterBatchExportPanel, _scatter_mode="cells") == "Scatter Plot (cells)"
    assert title(ScatterBatchExportPanel, _scatter_mode="aggregate") == "Scatter Plot (aggregate)"
