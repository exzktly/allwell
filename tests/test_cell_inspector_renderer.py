"""The inspector's figure (``renderer.draw_inspector`` / ``renderer.export``), drawn offscreen with no window.

Every line of text stays on the figure however many the numbers row carries (it was drawn at fixed fractions of a fixed
row, so with three channel means, the field-edge note and a track line the last two fell below the figure's foot); the
scale bar's label is the bar's length; a saved picture carries no interaction hint; the triplet's XY plane is the
Scatter popup's drawing."""

from __future__ import annotations

import numpy as np
import pytest
from matplotlib.figure import Figure
from matplotlib.text import Text

from review.features.cell_inspector import inspector_compute as ic
from review.features.cell_inspector import renderer
from tests import _cell_inspector_fixtures as fx


def _busy_cell(**kw):
    """A cell whose numbers row is long: three channel means, the edge note and the brightness sentence."""
    row = {"volume_um3": 1234.4, "z_extent_planes": 5, "gfp_mean_intensity": 321.0, "rfp_mean_intensity": 12.5,
           "dapi_mean_intensity": 900.0}
    return fx.cell(row=row, at_edge=True, window_rule="shared",
                   mean_columns=(("GFP", "gfp_mean_intensity"), ("RFP", "rfp_mean_intensity"), ("DAPI", "dapi_mean_intensity")),
                   **kw)


def _inputs(data, **kw):
    return renderer.InspectorInputs(data=data, mesh=ic.mesh_of(data.mask, data.um_per_px, data.um_per_plane), **kw)


def _off_figure(fig) -> list[str]:
    """Every drawn text whose extent leaves the figure (a pixel of rounding either way)."""
    from matplotlib.backends.backend_agg import FigureCanvasAgg

    canvas = fig.canvas if hasattr(fig.canvas, "get_renderer") else FigureCanvasAgg(fig)
    canvas.draw()
    r = canvas.get_renderer()
    w, h = fig.bbox.width, fig.bbox.height
    out = []
    for t in fig.findobj(Text):
        if not t.get_text() or not t.get_visible() or t.figure is None:
            continue
        e = t.get_window_extent(r)
        if e.x0 < -1 or e.y0 < -1 or e.x1 > w + 1 or e.y1 > h + 1:
            out.append(f"{t.get_text()!r} at x {e.x0:.0f}..{e.x1:.0f} y {e.y0:.0f}..{e.y1:.0f} of {w:.0f} x {h:.0f}")
    return out


@pytest.mark.parametrize("track_lines", [(), ("Track ends at t 05h30m.",), ("No cell at t 3.", "A third line of the stepper.")])
def test_every_line_of_a_long_numbers_row_is_drawn_on_the_figure(track_lines):
    inp = _inputs(_busy_cell(), track_lines=track_lines, show_hint=True, show_neighbours=True, left_out=2)
    fig = Figure(figsize=(renderer.FIG_W_IN, renderer.figure_height_in(inp)), dpi=100)
    out = renderer.draw_inspector(fig, inp)
    assert _off_figure(fig) == []
    assert ic.EDGE_NOTE in out["text"] and all(line in out["text"] for line in track_lines)
    assert out["height_in"] == pytest.approx(renderer.figure_height_in(inp))


def test_the_figure_grows_by_a_line_per_line_of_the_numbers_row():
    plain = renderer.figure_height_in(_inputs(fx.cell()))
    longer = renderer.figure_height_in(_inputs(fx.cell(), track_lines=("Track ends at t 3.",)))
    assert longer - plain == pytest.approx(renderer._LINE_IN)              # rules out a fixed height that a line can fall off


def test_the_scale_bar_is_labelled_with_its_own_length_flat_in_the_corner():
    data = fx.cell()
    fig = Figure(figsize=(renderer.FIG_W_IN, 9.0), dpi=100)
    out = renderer.draw_inspector(fig, _inputs(data))
    ax = out["surface"]
    mesh = ic.mesh_of(data.mask, data.um_per_px, data.um_per_plane)
    span = float(np.ptp(mesh.verts, axis=0).max())
    want = ic.scale_bar_um(span)
    assert want != 10                                                       # the fixture's cell is small: a fixed 10 would be wrong
    assert ax._aw_scale_bar_um == want
    labels = [t.get_text() for t in ax.texts]
    assert labels == [f"Scale bar: {want} µm"]
    bar = [ln for ln in ax.lines if len(ln.get_data_3d()[0]) == 2][0]
    xs = bar.get_data_3d()[0]
    assert xs[1] - xs[0] == pytest.approx(want)                             # the line drawn is as long as its label says
    assert _off_figure(fig) == []


def test_a_saved_picture_carries_no_hint_and_no_stepper_line_and_draws_both_strips():
    data = fx.cell()
    inp = _inputs(data, show_hint=True, buttons_only=False, phone=True, track_lines=("Track ends at t 3.",))
    png, svg = renderer.export(inp)
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    text = svg.decode("utf-8", "replace")
    assert "Drag to turn" not in text and "Turn it with the buttons" not in text and "Track ends" not in text
    fig = Figure(figsize=(renderer.FIG_W_IN, 9.0))
    from dataclasses import replace

    out = renderer.draw_inspector(fig, replace(inp, show_hint=False, phone=False, track_lines=()))
    assert out["triplet"]["yz"] is not None                                 # the export is the desk drawing: YZ beside XY
    assert not any("Drag to turn" in t or "buttons" in t for t in out["text"])
    card = renderer.draw_inspector(Figure(figsize=(renderer.FIG_W_IN, 9.0)), inp)
    assert ic.hint(False) in card["text"]                                   # the card says it; the picture does not


def test_the_brightness_rule_is_said_in_the_scatter_popups_words():
    from review.data.cell_crop import AUTO_WINDOW, SHARED_WINDOW, window_sentence

    shared = renderer.draw_inspector(Figure(figsize=(renderer.FIG_W_IN, 9.0)), _inputs(fx.cell(window_rule=SHARED_WINDOW)))
    auto = renderer.draw_inspector(Figure(figsize=(renderer.FIG_W_IN, 9.0)), _inputs(fx.cell(window_rule=AUTO_WINDOW)))
    assert window_sentence(SHARED_WINDOW, "GFP") in " ".join(shared["text"])        # long: it goes on over a second line
    assert len([t for t in shared["text"] if t.startswith("Brightness")]) == 1
    # the inspector windows the crop of every plane and the popup its centre plane, so the automatic rule says where it was taken
    said = " ".join(auto["text"])
    assert "Brightness: automatic for this cell over its planes (1st–99th percentile)" in said
    assert window_sentence(AUTO_WINDOW, "GFP") == "Brightness: automatic for this cell (1st–99th percentile)"   # the popup's


def test_the_xy_plane_is_the_scatter_popups_drawing_of_the_centre_plane():
    from review.data.cell_crop import grey_with_outline, outline
    from ui import theme

    data = fx.cell()
    page = data.centre_page
    want = grey_with_outline(data.intensity[page], data.window, outline(data.mask[page].astype(np.int32), 1),
                             theme.Colors.cell_outline)
    assert np.array_equal(renderer._xy_rgb(data), want)


def test_the_runs_centroid_is_a_value_and_the_viewers_cut_is_a_sentence_below_them():
    """The run's ``centroid_z_index`` (plane 5.6) differs from the plane the XY cut is drawn on (plane 3): the first is listed
    under "Values from the run", the second is said in a sentence of its own after them, never as a run value."""
    data = fx.cell(row={"volume_um3": 1234.4, "centroid_z_index": 4.6})
    out = renderer.draw_inspector(Figure(figsize=(renderer.FIG_W_IN, 9.0)), _inputs(data))
    assert ("Centroid (Z)", "plane 5.6") in out["rows"]
    assert not any("plane 3" in value or "Centre" in label for label, value in out["rows"])
    note = "XY cut on plane 3, the centre of the mask drawn."
    text = out["text"]
    assert note in text and text.index(note) > text.index("Centroid (Z)  plane 5.6")
