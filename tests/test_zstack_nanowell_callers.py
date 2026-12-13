"""G3: every caller on the Nanowells page that cuts crops, or stitches a montage, hands the page's plane to the read.

``test_zstack_nanowell_reads.py`` proves the readers honour a view they are given; this file proves each caller gives
it. The assertion is at the boundary: the call the caller makes to ``crops_for_sites`` / ``site_crops`` / ``channel_frame``
is recorded with the ``view`` it passed (a spy that goes on to run the real reader), so a caller that dropped ``view=``
reads the run's measured plane in silence and is caught here, whatever the reader does with it. The page's view is set to
plane 3 (``ZView("plane", 3)``), which no default is.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from review.domain.z_view import ZView  # noqa: E402
from review.features.nanowell import controller as nwc  # noqa: E402
from review.features.nanowell.image_compute import crops_for_sites as real_crops_for_sites  # noqa: E402
from review.features.nanowell.image_compute import site_crops as real_site_crops  # noqa: E402
from tests.test_nanowell_crop_view import _images, _press_pop_out  # noqa: E402
from tests.test_nanowell_fluorescence_channel import page  # noqa: E402,F401  (the two-channel page)
from tests.test_nanowell_page import _click_dot  # noqa: E402

PLANE3 = ZView("plane", 3)


@pytest.fixture
def spied(monkeypatch):
    """``{"crops_for_sites": [view, ...], "site_crops": [(channel, view), ...]}``, each call recorded, then run for real."""
    calls = {"crops_for_sites": [], "site_crops": []}

    def crops_for_sites(*args, **kwargs):
        calls["crops_for_sites"].append(kwargs.get("view", "NOT PASSED"))
        return real_crops_for_sites(*args, **kwargs)

    def site_crops(*args, **kwargs):
        calls["site_crops"].append((kwargs.get("channel", ""), kwargs.get("view", "NOT PASSED")))
        return real_site_crops(*args, **kwargs)

    monkeypatch.setattr(nwc, "crops_for_sites", crops_for_sites)
    monkeypatch.setattr(nwc, "site_crops", site_crops)
    return calls


def _at_plane_3(page_ctx):
    """The page on plane 3 with no crop held, so every figure has to cut its own."""
    st = page_ctx.state.feature_slice("nanowell")
    st.z_view = PLANE3
    nwc._drop_crops(st, popout=True)
    return st


def test_the_extremes_montage_cuts_its_crops_at_the_pages_plane(page, qtbot, spied):  # noqa: F811
    st = _at_plane_3(page)
    nwc.set_view(page, "extremes")
    qtbot.waitUntil(lambda: bool(spied["crops_for_sites"]), timeout=10000)
    assert spied["crops_for_sites"] == [PLANE3] * len(spied["crops_for_sites"])
    qtbot.waitUntil(lambda: bool(st.crops), timeout=10000)


def test_the_site_detail_strip_cuts_its_crops_at_the_pages_plane(page, qtbot, spied):  # noqa: F811
    st = _at_plane_3(page)
    _click_dot(qtbot, page, ("A01", 1, 0))
    qtbot.waitUntil(lambda: bool(spied["site_crops"]), timeout=10000)
    assert spied["site_crops"] == [("", PLANE3)] * len(spied["site_crops"])
    qtbot.waitUntil(lambda: ("A01", 1, 0) in st.crops, timeout=10000)


def test_the_pop_out_and_the_channels_beside_it_are_cut_at_the_pages_plane(page, qtbot, spied):  # noqa: F811
    st = _at_plane_3(page)
    _click_dot(qtbot, page, ("A01", 1, 0))
    qtbot.waitUntil(lambda: ("A01", 1, 0) in st.crops, timeout=10000)
    st.popout_channels = ["GFP"]                         # a channel drawn beside the page's own phase image
    nwc._drop_crops(st, popout=True)
    spied["site_crops"].clear()
    _press_pop_out(qtbot, page)
    qtbot.waitUntil(lambda: len(_images(page, "_nw_popout_fig")) >= 2 and ("A01", 1, 0) in st.crops, timeout=10000)
    qtbot.waitUntil(lambda: any(channel == "GFP" for channel, _view in spied["site_crops"]), timeout=10000)
    assert {channel for channel, _view in spied["site_crops"]} >= {"", "GFP"}      # the pop-out's own and _popout_more's
    assert [view for _channel, view in spied["site_crops"]] == [PLANE3] * len(spied["site_crops"])


def test_the_distribution_window_cuts_the_page_it_shows_at_the_pages_plane(page, qtbot, monkeypatch):  # noqa: F811
    from review.features.nanowell import _window_controller as wnc

    st = _at_plane_3(page)
    seen = []

    def crops_for_sites(*args, **kwargs):
        seen.append(kwargs.get("view", "NOT PASSED"))
        return real_crops_for_sites(*args, **kwargs)

    monkeypatch.setattr(nwc, "crops_for_sites", crops_for_sites)
    sites = [("A01", 0, 0), ("A01", 1, 0)]
    timepoints = list(st.data.timepoints("A01"))
    wnc._want_crops(page, st, sites, timepoints)
    qtbot.waitUntil(lambda: bool(seen), timeout=10000)
    assert seen == [PLANE3] * len(seen)
    qtbot.waitUntil(lambda: not st.fetching, timeout=10000)


# ── the Image Table's frame ──────────────────────────────────────────────────
def test_the_image_tables_frame_function_stitches_a_channel_at_the_view_it_is_given(tmp_path, monkeypatch):
    from review.data.nanowell_images import montage_token
    from review.features.nanowell import table_frame_compute as tfc
    from tests.test_zstack_nanowell_reads import PX, SIDE, _data

    data = _data(tmp_path)                                       # measured: max over planes 0-2 (50 and 51); plane 3 is 90 / 91
    data.image_channels = ["GFP"]
    data.timepoints = lambda _well: ["t0"]
    monkeypatch.setattr(tfc, "_data", lambda _ctx, _well: (data, ""))
    monkeypatch.setattr(tfc, "frame_geometry", lambda *_a: ((0.0, 0.0, PX, SIDE, 2 * SIDE + 16), ""))
    token = montage_token("GFP")
    chosen = tfc.table_frame(None, "A01", "t0", token, view=PLANE3)
    assert chosen.values is not None, chosen.note
    assert chosen.values[SIDE // 2, SIDE // 2] == 90.0 and chosen.values[SIDE // 2, 100] == 91.0
    unasked = tfc.table_frame(None, "A01", "t0", token)
    assert unasked.values[SIDE // 2, SIDE // 2] == 50.0


def _phase_montage_fixture(tmp_path, monkeypatch):
    """``table_frame``'s collaborators, stood in for the stored montage only: the run's PNG is a constant 7."""
    from types import SimpleNamespace

    import numpy as np

    from review.features.nanowell import table_frame_compute as tfc
    from tests.test_zstack_nanowell_reads import PX, SIDE, _data

    data = _data(tmp_path)
    data.timepoints = lambda _well: ["t0"]
    monkeypatch.setattr(tfc, "_data", lambda _ctx, _well: (data, ""))
    monkeypatch.setattr(tfc, "frame_geometry", lambda *_a: ((0.0, 0.0, PX, SIDE, 2 * SIDE + 16), ""))
    monkeypatch.setattr(tfc, "read_montage", lambda *_a: (SimpleNamespace(image=np.full((SIDE, 2 * SIDE + 16), 7)), ""))
    return tfc


def test_the_phase_montage_says_it_is_the_located_plane_beside_a_pinned_one(tmp_path, monkeypatch):
    from review.data.nanowell_images import montage_token

    tfc = _phase_montage_fixture(tmp_path, monkeypatch)
    said = ("The phase montage is the plane the wells were located on, not the plane the table is pinned to; "
            "choose MONTAGE of a fluorescence channel to see the pinned plane.")
    pinned = tfc.table_frame(None, "A01", "t0", montage_token(), view=PLANE3)
    assert pinned.values is not None and pinned.values[0, 0] == 7.0         # the saved picture, still drawn
    assert pinned.note == said
    assert tfc.table_frame(None, "A01", "t0", montage_token(), view=ZView("max")).note == said
    assert tfc.table_frame(None, "A01", "t0", montage_token()).note == ""   # a measured table has nothing to add


def test_the_phase_montage_note_reaches_the_status_lines_record(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from review.data import dataset_dims
    from review.data.nanowell_images import montage_token
    from review.features.image_browser.image_table import image_compose as compose

    tfc = _phase_montage_fixture(tmp_path, monkeypatch)

    class Features:
        def query(self, key, ctx, well, tp, token, *, view, default=None):
            return tfc.table_frame(None, well, tp, token, view=view)

    table = SimpleNamespace(drawn_plane="plane:3", fixed_vals={"plane": "plane:3"}, scan_misses=set(), raw_fallbacks=set(),
                            partial_scans=set(), nanowell_frame_notes=set())
    ctx = SimpleNamespace(features=Features(), state=SimpleNamespace(image_table=table))
    monkeypatch.setattr(dataset_dims, "dataset_has_stacks", lambda _ctx: True)
    compose._load_array(ctx, {}, "A01", montage_token(), "t0", "")
    assert [note for (_key, note, _missing, _total) in table.nanowell_frame_notes] == [tfc.PHASE_MONTAGE_NOT_PINNED]


# ── a figure cut at a plane in which some panels are the run's montage ────────
def test_a_figure_with_montage_panels_says_they_are_not_the_chosen_plane(tmp_path):
    """A crop that fell back to the run's montage (``image_compute._cut_well``) is the plane the wells were located on, so the
    figure's note, which names the chosen plane for the figure, says so while one is held — and only under a look-only view
    and only while one is held."""
    import numpy as np

    from review.features.nanowell.image_compute import Crop
    from review.features.nanowell.state import NanowellState
    from tests.test_zstack_nanowell_reads import _data

    data = _data(tmp_path, z_block={"handling": "max", "planes_total": 5, "plane_indices": [0, 1, 2]})
    st = NanowellState(data=data)
    st.z_view = PLANE3
    chip = "Located on phase, best-focus plane · showing phase, plane 4 of 5."
    run_says = nwc.z_sentence(data, "")
    image = np.zeros((4, 4))
    tile, montage = Crop(image, "tile", ""), Crop(image, "montage", "from the montage: the owner tile's image could not be found")
    shown = {("A01", 0, 0): {"t0": tile}}
    assert nwc.crop_z_sentence(st, "", shown) == f"{run_says} {chip}"     # every panel is at the chosen plane: nothing to add
    shown[("A01", 1, 0)] = {"t0": montage}
    assert nwc.crop_z_sentence(st, "", shown) == (
        f"{run_says} {chip} Panels from the run's montage are the plane the wells were located on, not the one chosen.")
    assert nwc.crop_z_sentence(st, "", {("A01", 1, 0): {"t0": None}}) == f"{run_says} {chip}"   # no crop there: no panel
    st.z_view = ZView.MEASURED                                            # as measured, the montage is the same plane
    assert nwc.crop_z_sentence(st, "", shown) == run_says


def test_a_montage_crop_held_for_a_site_the_figure_does_not_show_leaves_the_clause_out(tmp_path):
    """The stores hold other wells' crops. Only the crops the figure draws are asked: the sentence is built from what the caller
    passes, never from ``st.crops`` / ``st.window_crops`` / ``st.popout_crops``, so a montage crop held for another site says
    nothing, and the same crop shown says it."""
    import numpy as np

    from review.features.nanowell.image_compute import Crop
    from review.features.nanowell.state import NanowellState
    from tests.test_zstack_nanowell_reads import _data

    data = _data(tmp_path, z_block={"handling": "max", "planes_total": 5, "plane_indices": [0, 1, 2]})
    st = NanowellState(data=data)
    st.z_view = PLANE3
    image = np.zeros((4, 4))
    held = {"t0": Crop(image, "montage", "")}
    st.crops[("A02", 0, 0)] = held                                        # another well's crop, in every store
    st.window_crops[("A02", 0, 0)] = held
    st.popout_crops[(("A02", 0, 0), "GFP")] = held
    elsewhere = {("A01", 0, 0): {"t0": Crop(image, "tile", "")}}
    assert nwc.MONTAGE_PANEL_NOT_CHOSEN not in nwc.crop_z_sentence(st, "", elsewhere)
    assert nwc.MONTAGE_PANEL_NOT_CHOSEN in nwc.crop_z_sentence(st, "", {**elsewhere, ("A02", 0, 0): held})


def test_a_new_dataset_does_not_inherit_the_old_tile_stores_depth():
    """``reset_data`` lets the old tile store go, and letting it go writes its page count back as the held depth; the held depth
    is the dataset's, so the reset clears it *after* the release. Cleared first, a new 2-D dataset read as a 3-plane stack
    (a Z bar, a chip) until its own tile store existed."""
    from types import SimpleNamespace

    from review.features.nanowell import z_bar_compute as zbc
    from review.features.nanowell.state import NanowellState

    st = NanowellState()
    st.tile_store = SimpleNamespace(source=SimpleNamespace(depth=3), cancelled=False)
    assert zbc.tile_depth(st) == 3
    st.reset_data()
    assert st.tile_depth_held == 0 and zbc.tile_depth(st) == 0


# ── a stack from before the z block, its tiles let go ─────────────────────────
from tests.test_nanowell_full_montage import montage_page  # noqa: E402,F401  (stack_page builds on it)
from tests.test_zstack_nanowell_bar import stack_page  # noqa: E402,F401  (the three-plane page)


def test_a_pre_z_block_stack_keeps_its_chip_on_the_crop_figures_after_the_tiles_are_released(stack_page, qtbot):
    """Array + Full resolution -> plane 3 -> Image layer back to the run montage (the tile store is let go) -> Extremes: the
    crops are cut at plane 3 and the figure's note names it, though ``st.tile_store`` is gone and the run recorded no z
    block to say the dataset is a stack."""
    from tests.test_nanowell_full_montage import _full

    ctx = stack_page
    st = ctx.state.feature_slice("nanowell")
    st.data.z_block = {}
    _full(qtbot, ctx)
    ctx.widgets.get("_nw_z_bar").set_view(ZView("plane", 2))
    image_cb = ctx.widgets.get("_nw_image_cb")
    image_cb.setCurrentIndex(image_cb.findData("montage"))
    assert st.tile_store is None and st.z_view == ZView("plane", 2)
    assert nwc.crop_z_sentence(st, "", {}) == "Plane 3 of 3 · not measured."
    nwc.set_view(ctx, "extremes")
    fig = ctx.widgets.get("_nw_fig")
    qtbot.waitUntil(lambda: any("Plane 3 of 3 · not measured." in " ".join(t.get_text().split()) for t in fig.texts
                                if t.get_gid() == "nw-extremes-caption"), timeout=10000)
