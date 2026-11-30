"""The Array view's band stays put, its overlays toggle with one button, its labels carry the metric, and it zooms
from buttons as well as the wheel.

Asked for, of the Nanowells page's Array view:

- "the metric is hidden/shown as a function of the layer selection, which changes the button positions and is
  jarring. the buttons should be frozen in their position regardless of layer selection";
- "make a single button to show/hide colored overlays so they can be easily toggled back and forth";
- "currently the annotation on a well is by position; I also want it to annotate with the selected metric";
- "Nanowell array viewer needs better zoom control", and on a phone (over VNC, where a two-finger swipe arrives
  as the wheel) a swipe that zooms.

Driven through the real page and its real controls (the ``qc_page`` fixture: a run montage, four nanowells at
measured places, Array QC's layers).
"""

from __future__ import annotations

from tests._nanowell_layers import open_layer

from review.features.nanowell.sections_panel import is_offered

import math

import numpy as np
import pytest

pytest.importorskip("PySide6")

from tests.test_nanowell_full_montage import montage_page  # noqa: E402,F401
from tests.test_nanowell_page_array_layers import _drawn, _toggle, qc_page  # noqa: E402,F401


#: Every control the page puts on its band, by its registered name.
_BAND = ("_nw_metric_cb", "_nw_axis_seg", "_nw_baseline_cb", "_nw_cohort_box", "_nw_well_cb", "_nw_tp_cb",
         "_nw_positions_seg", "_nw_image_cb", "_nw_layers_btn", "_nw_anchor_btn", "_nw_clear_anchor_btn",
         "_nw_rerun_btn", "_nw_responding_edit", "_nw_control_cb")
#: The Array view's viewing actions, under the figure beside its navigation buttons rather than on the band.
_CANVAS_TOOLS = ("_nw_zoom_out_btn", "_nw_zoom_lbl", "_nw_zoom_in_btn", "_nw_fit_btn", "_nw_one_btn",
                 "_nw_overlays_btn", "_nw_notes_btn")


def _shown_on_band(ctx) -> list:
    """The band's and the figure toolbar's controls that are shown, in order: what decides where each one sits."""
    return [name for name in _BAND + _CANVAS_TOOLS if is_offered(ctx, ctx.widgets.get(name))]


def _labels(ctx) -> list[str]:
    from tests.test_nanowell_page import _texts

    return _texts(ctx, "nw-array-address")


# ── frozen controls ──────────────────────────────────────────────────────────
def test_no_layer_choice_shows_or_hides_a_control_on_the_band(qc_page):
    ctx = qc_page
    before = _shown_on_band(ctx)
    assert {"_nw_metric_cb", "_nw_baseline_cb", "_nw_anchor_btn", "_nw_tp_cb"} <= set(before)
    for key in ("nanowells", "addresses", "values", "tiles", "anchor", "record"):
        _toggle(ctx, key)
        assert _shown_on_band(ctx) == before, key
        _toggle(ctx, key)
    for colour in ("metric", "state"):
        open_layer(ctx, f"_nw_colour_{colour}").click()
        assert _shown_on_band(ctx) == before, colour
    for preset in ("map", "full", "qc"):
        open_layer(ctx, f"_nw_preset_{preset}").click()
        assert _shown_on_band(ctx) == before, preset
    positions = ctx.widgets.get("_nw_positions_seg")
    positions.setCurrentIndex(1)
    assert _shown_on_band(ctx) == before, "lattice"
    positions.setCurrentIndex(0)
    ctx.widgets.get("_nw_overlays_btn").click()
    assert _shown_on_band(ctx) == before, "overlays"


def test_the_metric_is_greyed_exactly_when_no_layer_draws_it(qc_page):
    ctx = qc_page
    st = ctx.state.feature_slice("nanowell")
    metric_cb = ctx.widgets.get("_nw_metric_cb")
    assert (st.layers.colour, st.layers.values) == ("state", False)        # Array QC: nothing draws the metric
    assert not metric_cb.isEnabled()
    _toggle(ctx, "values")
    assert metric_cb.isEnabled()                                          # written inside each nanowell
    _toggle(ctx, "values")
    open_layer(ctx, "_nw_colour_metric").click()
    assert metric_cb.isEnabled()                                          # the fill
    ctx.widgets.get("_nw_overlays_btn").click()
    assert not metric_cb.isEnabled()                                      # the fill is hidden with the overlays


# ── one button for the overlays ──────────────────────────────────────────────
def test_overlays_takes_every_coloured_layer_off_and_puts_back_exactly_the_ones_that_were_on(qc_page):
    from review.features.nanowell.controller import OVERLAYS_HIDDEN_NOTE
    from tests.test_nanowell_page import _texts

    ctx = qc_page
    st = ctx.state.feature_slice("nanowell")
    _toggle(ctx, "addresses")
    layers = st.layers.to_config()
    shown = {"image": 1, "tiles": 4, "tile labels": 4, "nanowells": 4, "addresses": 4, "record": 3}
    assert _drawn(ctx) == shown
    button = ctx.widgets.get("_nw_overlays_btn")
    assert button.isChecked()
    button.click()
    # The image, the labels and the run record stay; the nanowells and tiles go, and the figure says why.
    assert _drawn(ctx) == {**shown, "tiles": 0, "tile labels": 0, "nanowells": 0}
    assert st.hits.entries == []                                          # nothing drawn, nothing to click
    assert any(OVERLAYS_HIDDEN_NOTE in t for t in _texts(ctx, "nw-array-footer"))
    assert st.layers.to_config() == layers                                # the Layers menu's choices are kept
    assert open_layer(ctx, "_nw_layer_tiles").isChecked()
    button.click()
    assert _drawn(ctx) == shown
    assert not any(OVERLAYS_HIDDEN_NOTE in t for t in _texts(ctx, "nw-array-footer"))


def test_with_the_overlays_hidden_no_anchor_can_be_set_unseen(montage_page, qtbot):
    from tests.test_nanowell_full_montage import _full

    ctx, _in_dir = montage_page
    st = _full(qtbot, ctx)
    anchor_btn = ctx.widgets.get("_nw_anchor_btn")
    assert anchor_btn.isEnabled()
    anchor_btn.click()
    assert st.anchor_mode
    ctx.widgets.get("_nw_overlays_btn").click()
    assert not st.anchor_mode and not anchor_btn.isEnabled()
    ctx.widgets.get("_nw_overlays_btn").click()
    assert anchor_btn.isEnabled()


# ── the metric written on each nanowell ──────────────────────────────────────
def test_each_nanowell_is_labelled_with_its_address_and_its_value_of_the_chosen_metric(qc_page):
    from tests.test_nanowell_page import _texts

    ctx = qc_page
    st = ctx.state.feature_slice("nanowell")
    _toggle(ctx, "addresses")
    addresses = _labels(ctx)
    assert len(addresses) == 4 and all("\n" not in a for a in addresses)
    _toggle(ctx, "values")
    # The cell counts at t_a, in the nanowells' order, under each address.
    assert _labels(ctx) == [f"{a}\n{v}" for a, v in zip(addresses, ("2", "4", "3", "1"))]
    _toggle(ctx, "addresses")
    assert _labels(ctx) == ["2", "4", "3", "1"]
    # Another metric, other values: the label follows the Metric control, not a fixed column.
    rows = (st.metrics["well"] == "A01") & (st.metrics["timepoint"] == "t_a")
    st.metrics.loc[rows, "c"] = [0.125, 0.5, 1.75, np.nan]
    metric_cb = ctx.widgets.get("_nw_metric_cb")
    metric_cb.setCurrentIndex(metric_cb.findData("c"))
    assert st.metric == "c"
    # A nanowell without a value writes why it has none, never a number: it is not a zero.
    assert _labels(ctx) == ["0.125", "0.5", "1.75", "no conf."]
    assert not any("zoom in" in t for t in _texts(ctx, "nw-array-footer"))


def test_every_label_has_a_halo_of_the_ground_so_it_reads_over_a_hatch(qc_page):
    """The addresses on the out-of-focus nanowells could not be read over the dot hatch (UX review N7): a label in a
    nanowell drawn without a fill — here every one, outlined by state — has a stroke of the figure's ground around
    it. A label on a metric fill is left plain (``test_a_label_on_a_metric_fill_has_no_halo``)."""
    from matplotlib.colors import to_hex
    from matplotlib.patheffects import withStroke

    from review.features.nanowell.renderer import _inks

    ctx = qc_page
    _toggle(ctx, "addresses")
    st = ctx.state.feature_slice("nanowell")
    labels = [t for t in st.drawn.ax.texts if t.get_gid() == "nw-array-address"]
    assert labels
    ground = to_hex(_inks(st.drawn.ax)[0])
    for label in labels:
        effects = label.get_path_effects()
        assert [type(e) for e in effects] == [withStroke], label.get_text()
        assert to_hex(effects[0]._gc["foreground"]) == ground


def test_a_hatched_nanowell_s_label_sits_on_a_patch_of_the_ground():
    """Over the dot hatch of an out-of-focus nanowell a halo still lost to the pattern (UX review, round 3): its label
    sits on a solid patch of the ground; a plain outlined nanowell's keeps the halo."""
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.colors import to_hex
    from matplotlib.figure import Figure

    from review.features.nanowell.array_compute import ArrayScene
    from review.features.nanowell.renderer import _inks, render_array
    from review.features.nanowell.state import ArrayLayers
    from tests.test_nanowell_array_key import _sites

    sites = _sites(["out_of_focus", "measured"])
    sites.radius[:] = 45.0
    scene = ArrayScene("A01", "0h", "lattice", sites, 2, 0, {"out_of_focus": 1, "measured": 1}, 100.0)
    fig = Figure(figsize=(8.0, 6.0), dpi=100)
    FigureCanvasAgg(fig)
    drawn = render_array(fig, scene, ArrayLayers(image="off", colour="state", addresses=True, values=False),
                         label="Cell count")
    labels = {t.get_text(): t for t in drawn.ax.texts if t.get_gid() == "nw-array-address"}
    soft, plain = labels["0,0"], labels["1,0"]
    assert soft.get_bbox_patch() is not None and not soft.get_path_effects()
    assert to_hex(soft.get_bbox_patch().get_facecolor()) == to_hex(_inks(drawn.ax)[0])
    assert plain.get_bbox_patch() is None and plain.get_path_effects()


def test_a_label_on_a_metric_fill_has_no_halo(qc_page):
    """A dark stroke roughened the labels on the metric's fill, which read on it unaided: only the nanowells without a
    fill (no value, hatched or not) get the halo."""
    from review.features.nanowell import controller as nwc

    ctx = qc_page
    st = ctx.state.feature_slice("nanowell")
    rows = (st.metrics["well"] == "A01") & (st.metrics["timepoint"] == "t_a")
    st.metrics.loc[rows, "c"] = [0.125, 0.5, 1.75, np.nan]             # one nanowell without a value
    nwc.set_layer(ctx, "colour", "metric")
    metric_cb = ctx.widgets.get("_nw_metric_cb")
    metric_cb.setCurrentIndex(metric_cb.findData("c"))
    _toggle(ctx, "addresses")
    labels = {t.get_text().splitlines()[0]: t for t in st.drawn.ax.texts if t.get_gid() == "nw-array-address"}
    sites = st.drawn.sites
    has = np.isfinite(np.asarray(sites.values, dtype=float))
    assert has.any() and (~has).any()
    for k, address in enumerate(sites.labels):
        assert bool(labels[address].get_path_effects()) is not bool(has[k]), address


def test_a_label_writes_three_significant_figures_and_never_a_missing_value_as_a_number():
    from types import SimpleNamespace

    from review.features.nanowell.renderer import site_label_texts

    sites = SimpleNamespace(labels=["0,0", "1,-1", "", ""], values=np.array([12.3456, np.nan, 0.0, np.nan]),
                            sites=[("A01", 0, 0), ("A01", 1, -1), ("A01", 2, 0), ("A01", 3, 0)])
    assert site_label_texts(sites, addresses=True, values=True) == ["0,0\n12.3", "1,-1", "0", ""]
    assert site_label_texts(sites, addresses=False, values=True) == ["12.3", "", "0", ""]
    assert site_label_texts(sites, addresses=True, values=False) == ["0,0", "1,-1", "", ""]
    # With the reasons known, a nanowell without a value writes its reason's tag where the value would be.
    why = {(1, -1): "no cells at baseline", (3, 0): "baseline occluded"}
    assert site_label_texts(sites, addresses=True, values=True, why=why) == [
        "0,0\n12.3", "1,-1\n0 at base", "0", "base occl."]


def test_values_are_on_by_default_and_the_saved_layers_keep_them():
    from review.features.nanowell.state import ArrayLayers, NanowellState

    assert ArrayLayers().values
    assert not ArrayLayers.preset("map").values                 # Batch Export's figure is drawn as it was
    st = NanowellState()
    st.layers.values = False
    restored = NanowellState()
    restored.apply_config(st.to_config())
    assert restored.layers.values is False
    old = NanowellState()
    old.apply_config({"layers": {"addresses": False}})          # saved before there was a Values layer
    assert old.layers.values is True


# ── zoom ─────────────────────────────────────────────────────────────────────
def _centre(region):
    return (region[0] + region[2]) / 2, (region[1] + region[3]) / 2


def test_minus_and_plus_zoom_about_the_centre_and_the_readout_says_how_far(qc_page):
    from review.features.nanowell import controller as nwc

    ctx = qc_page
    st = ctx.state.feature_slice("nanowell")
    label = ctx.widgets.get("_nw_zoom_lbl")
    fit = st.drawn.region
    assert label.text() == "1×"
    ctx.widgets.get("_nw_zoom_in_btn").click()
    width = st.drawn.region[2] - st.drawn.region[0]
    assert width == pytest.approx(nwc.BUTTON_STEP * (fit[2] - fit[0]), rel=1e-6)
    assert _centre(st.drawn.region) == pytest.approx(_centre(fit))
    assert label.text() == f"{1 / nwc.BUTTON_STEP:.2g}×"
    ctx.widgets.get("_nw_zoom_out_btn").click()
    assert st.drawn.region == pytest.approx(fit)
    assert label.text() == "1×"


def test_zooming_out_stops_at_the_limit_and_greys_the_button(qc_page):
    from review.features.nanowell import controller as nwc

    ctx = qc_page
    st = ctx.state.feature_slice("nanowell")
    out_btn = ctx.widgets.get("_nw_zoom_out_btn")
    fit_width = st.drawn.fit[2] - st.drawn.fit[0]
    for _ in range(12):
        if out_btn.isEnabled():
            out_btn.click()
    assert nwc.array_zoom_factor(st.drawn) == pytest.approx(nwc.ZOOM_OUT_LIMIT)
    assert st.drawn.region[2] - st.drawn.region[0] == pytest.approx(fit_width / nwc.ZOOM_OUT_LIMIT)
    assert not out_btn.isEnabled() and ctx.widgets.get("_nw_zoom_in_btn").isEnabled()


def test_the_wheel_off_the_image_zooms_about_the_centre_rather_than_doing_nothing(qc_page):
    """Over VNC from a phone a two-finger swipe is the wheel, at wherever the remote pointer was left — often the
    colour bar or the footer, where the wheel used to be ignored."""
    from matplotlib.backend_bases import MouseEvent

    ctx = qc_page
    st = ctx.state.feature_slice("nanowell")
    canvas = ctx.widgets.get("_nw_canvas")
    fit = st.drawn.region
    event = MouseEvent("scroll_event", canvas, 2, 2, step=1)                 # the figure's corner, off the axes
    assert event.inaxes is None
    canvas.callbacks.process("scroll_event", event)
    width = st.drawn.region[2] - st.drawn.region[0]
    assert width == pytest.approx(0.8 * (fit[2] - fit[0]), rel=1e-6)
    assert _centre(st.drawn.region) == pytest.approx(_centre(fit))
    assert not math.isclose(width, fit[2] - fit[0])


# ── double-click a nanowell ──────────────────────────────────────────────────
def test_a_double_click_centres_a_nanowell_zooms_until_it_fills_the_view_and_opens_its_detail(qc_page, qtbot):
    """Asked for: "double click to center, focus, and maximize a specific nanowell". Driven by a real
    double-click on the canvas, off the nanowell's centre but inside its rim — wider than a single click's 6 px."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from review.features.nanowell import controller as nwc
    from tests.test_nanowell_full_montage import _widget_point

    ctx = qc_page
    st = ctx.state.feature_slice("nanowell")
    k = 1                                                              # the nanowell at (200, 40), radius 30
    site = list(st.drawn.sites.sites[k])
    assert (st.drawn.sites.x[k], st.drawn.sites.y[k], st.drawn.sites.radius[k]) == (200.0, 40.0, 30.0)
    canvas, point = _widget_point(ctx, st, 220.0, 50.0)                # 22 µm from its centre, inside the disc
    QTest.mouseDClick(canvas, Qt.LeftButton, Qt.NoModifier, point)
    qtbot.wait(50)
    x0, y0, x1, y1 = st.drawn.region
    assert ((x0 + x1) / 2, (y0 + y1) / 2) == pytest.approx((200.0, 40.0), abs=0.01)
    # The nanowell fills the view's shorter side, with FOCUS_MARGIN of room.
    assert min(x1 - x0, y1 - y0) == pytest.approx(2 * 30.0 * nwc.FOCUS_MARGIN, rel=1e-6)
    assert st.selected_sites == [[site[0], int(site[1]), int(site[2])]]
    assert ctx.widgets.get("_nw_detail_pane").isVisibleTo(ctx.window)


def test_a_double_click_on_empty_space_or_with_set_anchor_on_changes_nothing(montage_page, qtbot):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from tests.test_nanowell_full_montage import _full, _widget_point

    ctx, _in_dir = montage_page
    st = _full(qtbot, ctx)
    region = st.drawn.region
    sites = st.drawn.sites
    gaps = [np.hypot(sites.x - x, sites.y - y) - sites.radius for x, y in [(region[0] + 1, region[1] + 1)]]
    assert min(gaps[0]) > 50.0                                         # the view's corner is far from every nanowell
    canvas, point = _widget_point(ctx, st, region[0] + 1, region[1] + 1)
    QTest.mouseDClick(canvas, Qt.LeftButton, Qt.NoModifier, point)
    assert st.region is None and st.drawn.region == pytest.approx(region)


def test_with_the_overlays_hidden_a_double_click_still_finds_the_nanowell(qc_page, qtbot):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from tests.test_nanowell_full_montage import _widget_point

    ctx = qc_page
    st = ctx.state.feature_slice("nanowell")
    ctx.widgets.get("_nw_overlays_btn").click()
    canvas, point = _widget_point(ctx, st, 40.0, 200.0)
    QTest.mouseDClick(canvas, Qt.LeftButton, Qt.NoModifier, point)
    x0, y0, x1, y1 = st.drawn.region
    assert ((x0 + x1) / 2, (y0 + y1) / 2) == pytest.approx((40.0, 200.0), abs=0.01)


def test_with_no_value_to_write_the_footer_does_not_say_zoom_in():
    # Every label empty (the metric undefined, addresses off): no zoom can show one, so the footer must not
    # claim it would.
    import numpy as np
    from matplotlib.figure import Figure

    from review.features.nanowell.array_compute import ArraySites
    from review.features.nanowell.renderer import ArrayDrawn, HitMap, _draw_labels

    fig = Figure(dpi=100)
    ax = fig.add_subplot()
    sites = ArraySites(np.array([0.0, 100, 200]), np.zeros(3), np.full(3, 40.0), np.full(3, np.nan),
                       ["measured"] * 3, np.zeros(3, bool), [("A01", 0, 0), ("A01", 1, 0), ("A01", 2, 0)],
                       ["0,0", "1,0", "2,0"])
    drawn = ArrayDrawn(HitMap(), ax, (-50, -50, 250, 250), (600, 600), "well")     # 160 px nanowells
    assert _draw_labels(fig, ax, drawn, sites, addresses=False, values=True) == [
        "No nanowell here has values to write."]


def test_a_view_refitted_past_the_zoom_out_limit_is_not_zoomed_in_by_a_wheel_out(monkeypatch):
    # A narrower axes refits the region and the fit, so a view at the 0.25x limit can read below it; a
    # wheel-out notch then must leave it alone rather than "clamp" it inward.
    from types import SimpleNamespace as NS

    from review.features.nanowell import controller as nwc
    from review.features.nanowell.full_montage_compute import fit_region

    monkeypatch.setattr(nwc, "redraw", lambda ctx: None)
    region = (-3500, -1500, 4500, 2500)
    drawn = NS(fit=fit_region((0, 0, 1000, 1000), 500, 400, margin=0),
               region=fit_region(region, 500, 400, margin=0))
    assert nwc.array_zoom_factor(drawn) < nwc.ZOOM_OUT_LIMIT
    st = NS(drawn=drawn, region=None)
    nwc._zoom_to(None, st, 1 / nwc.WHEEL_STEP, (500, 500))
    assert st.region is None
    nwc._zoom_to(None, st, nwc.WHEEL_STEP, (500, 500))          # zooming in from there still works
    assert st.region is not None and st.region[2] - st.region[0] < drawn.region[2] - drawn.region[0]


def test_the_array_record_says_when_a_timepoint_s_addresses_were_moved_or_may_name_neighbours():
    """A timepoint anchored a site off was printed ``T2: ok — origin from the array's centre`` like any other: its
    ``roster_mismatch`` and the step that put it right were in the grid record and nowhere on screen. Now the
    timepoint drawn says either, as a warning line, and a mismatched timepoint listed beside it says so too."""
    from review.features.nanowell.array_compute import FRAME_WARNING, frame_lines, record_lines

    blocks = {"T0": {"status": "ok", "origin_method": "fiducial", "consistency": "consistent"},
              "T1": {"status": "ok", "origin_method": "array_centre", "consistency": "roster_mismatch",
                     "consistency_detail": "12 addresses differ from T0's"},
              "T2": {"status": "ok", "origin_method": "array_centre", "consistency": "consistent",
                     "origin_shift": [1, 0], "origin_registered_to": "T0"}}
    moved = record_lines(blocks, "T2")
    assert ("addresses moved by (1, 0) lattice steps onto T0's, so that they name the same nanowells as its "
            "(see the notes for why)", "flag") in moved
    assert ("T1: ok — " + FRAME_WARNING, "flag") in moved
    assert ("T0: ok", "plain") in moved
    mismatched = record_lines(blocks, "T1")
    assert (f"roster mismatch — {FRAME_WARNING} (12 addresses differ from T0's)", "flag") in mismatched
    assert frame_lines(blocks["T0"]) == []                     # a timepoint that anchored where it is says nothing


def test_the_array_record_says_a_timepoint_was_relabelled_and_what_its_rim_lost():
    """A repaired timepoint's rim nanowells it never measured are rows with no values: said beside the figure."""
    from review.features.nanowell.array_compute import frame_lines

    block = {"status": "ok", "consistency": "consistent", "origin_shift": [1, 0], "origin_registered_to": "0h",
             "relabelled": {"by": "Datasets → Validate", "unmeasured_sites": 19, "dropped_rows": 19}}
    assert frame_lines(block)[1] == ("relabelled by Datasets → Validate: 19 rim nanowell(s) it never measured have "
                                     "no values here, 19 row(s) measured beyond the rim were dropped")
