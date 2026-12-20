"""Row R32: a dataset load gives the Cell Browser a fresh page.

``CellBrowserState`` is built once with the tab. Without a reset, a second load left the first dataset's cells,
count, ``generated`` flag and the filters of its last Generate standing, and an editor landing in the new dataset
(``redraw_outlines``, which collects again with those stored filters once ``generated`` is set) filled the gallery
unasked. The test runs the real page (``tests/_minimal_shell.build_page`` through the registry's builder), presses
the real Generate path, then fires the registry's ``on_dataset_loaded`` hooks the way ``load_controller`` does.
The wrong implementation it rules out: a reset that empties ``cells`` and the grid but leaves ``generated`` (and the
stored filters) set, which looks right on screen until the next edit lands.
"""

from __future__ import annotations

import pytest

pytest.importorskip("pyarrow.parquet")
pytest.importorskip("tifffile")

from review.features.image_browser.cell_browser import controller as C  # noqa: E402
from review.features.image_browser.cell_browser.collect import CellDescriptor, Criterion  # noqa: E402
from tests._minimal_shell import build_page, load_dataset  # noqa: E402
from tests.test_tracking_edited_cells_are_stated_on_image_pages import _page, world  # noqa: E402,F401
from tests.test_tracking_mask_projector import WELL  # noqa: E402


def _fire_dataset_loaded(ctx) -> None:
    """The fan-out ``review.core.load_controller`` runs after a load (its loop over the registry's hooks)."""
    for descriptor in ctx.features.with_hook("on_dataset_loaded"):
        descriptor.on_dataset_loaded(ctx)


def _cell() -> CellDescriptor:
    return CellDescriptor(well=WELL, fov="001", tp_token="00h00m", timepoint_h=0.0, filename="f",
                          nucleus_id="2", row_idx=0, centroid_row=None, centroid_col=None)


def test_a_second_load_leaves_an_empty_gallery_that_an_editor_landing_does_not_fill(qtbot, world, monkeypatch):
    ctx = _page(qtbot, world, "Cell Browser")
    cb = ctx.runtime.cell_browser
    st = cb.state
    collected: list[tuple] = []

    def fake_collect(_ctx, criteria, *_a, **_k):
        collected.append(tuple(criteria))
        return [_cell()]

    monkeypatch.setattr(C, "collect_cells", fake_collect)
    monkeypatch.setattr(C, "read_criteria", lambda _ctx: [Criterion(column="area", lo=1.0, hi=None)])
    ctx.state.channel.fluor_channels = ctx.state.channel.fluor_channels or ["GFP"]
    C.apply_filters(ctx)                                  # Generate on dataset A
    qtbot.waitUntil(lambda: not st.loading_page, timeout=10000)
    assert st.generated and len(st.cells) == 1 and cb.grid.count() == 1
    assert st.criteria, "the Generate must have stored its filters, or the test measures nothing"

    load_dataset(ctx, world.ds.out_dir)                   # dataset B
    _fire_dataset_loaded(ctx)

    new = cb.state
    assert new.cells == [] and new.n_matched == 0 and new.loaded == 0
    assert new.generated is False and new.generated_wells == set()
    assert new.criteria == [] and new.sort_keys == [] and new.saved_cells is None and not new.scatter_gate_mode
    assert cb.grid.count() == 0
    assert ctx.widgets.get("_cell_browser_count_label").text() == "Showing 0 / 0 cells"
    gen_btn = cb.generate_btn
    assert gen_btn.isEnabled() and gen_btn.text() == "Generate"
    assert C.count_text(new) == "Showing 0 / 0 cells"

    n_collected = len(collected)
    C.redraw_outlines(ctx, WELL)                          # the track editor saves an edit in the new dataset
    assert len(collected) == n_collected, "an edit landing re-collected with the previous dataset's filters"
    assert cb.state.cells == [] and cb.grid.count() == 0

    C.apply_filters(ctx)                                  # Generate is what fills it again
    qtbot.waitUntil(lambda: not cb.state.loading_page, timeout=10000)
    assert len(cb.state.cells) == 1


def test_a_load_keeps_what_the_user_staged_on_the_display_controls(qtbot, world):
    ctx = _page(qtbot, world, "Cell Browser")
    st = ctx.runtime.cell_browser.state
    st.want_page_size, st.want_tophat = 12, True
    _fire_dataset_loaded(ctx)
    assert (ctx.runtime.cell_browser.state.want_page_size, ctx.runtime.cell_browser.state.want_tophat) == (12, True)


def test_a_load_with_the_page_never_built_does_nothing(qtbot, world):
    ctx = build_page(qtbot, "Segmentation", world.ds.out_dir)[0]
    assert ctx.runtime.cell_browser.state is None
    _fire_dataset_loaded(ctx)                             # must not raise, nor invent a state
    assert ctx.runtime.cell_browser.state is None
