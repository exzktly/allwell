"""A figure too tall for one slide continues over several, cut where it is empty, its shapes still shapes.

The Nanowells page's Rare responders figure is two to three times as high as it is wide. Fitted whole to one slide its
text came out at under 2 points. Driven through the deck builder, from a real capture of a figure with four framed
sections, and read back from the slides' own XML.
"""

from __future__ import annotations

import io
import re
import zipfile
from types import SimpleNamespace

import pytest

pytest.importorskip("matplotlib")

from review.features.saved_plots import _deck  # noqa: E402

EMU_PT = 12700
SECTIONS = ("Alpha", "Beta", "Gamma", "Delta")
#: Uneven heights in inches, so the cuts are not where equal parts would put them.
HEIGHTS = (3.0, 5.0, 4.0, 5.5)


def _figure(width: float = 9.0, sections=SECTIONS, heights=HEIGHTS, left: float = 0.15):
    from matplotlib.figure import Figure
    from matplotlib.lines import Line2D

    total = sum(heights)
    fig = Figure(figsize=(width, total))
    top = total
    for name, height in zip(sections, heights):
        y0, y1 = (top - height + 0.15) / total, (top - 0.15) / total
        fig.add_artist(Line2D([0.02, 0.98, 0.98, 0.02, 0.02], [y0, y0, y1, y1, y0], color="#445566"))
        fig.text(0.05, y1 - 0.15 / total, f"{name} section", fontsize=7, va="top")
        ax = fig.add_axes([left, y0 + 0.7 / total, 0.85 - left, y1 - y0 - 1.3 / total])
        ax.bar(["a", "b"], [1, 2])
        ax.tick_params(labelsize=7)
        top -= height
    return fig


def _record(tmp_path, fig, name: str = "tall", *, vector: bool = True):
    from widgets.fig_clipboard import render_figure_svg

    png, svg = tmp_path / f"{name}.png", tmp_path / f"{name}.svg"
    fig.savefig(png, dpi=100)
    if vector:
        svg.write_bytes(render_figure_svg(fig))
    return SimpleNamespace(id=name, title=name, tab="Nanowells", created_at="", summary="Tab: Nanowells", png=png,
                           svg=svg if vector else None)


def _deck_of(tmp_path, *records):
    out = tmp_path / "deck.pptx"
    result = _deck.build_saved_plots_deck(records, lambda r: r.svg, lambda r: r.png, out)
    with zipfile.ZipFile(out) as held:
        names = sorted((n for n in held.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)),
                       key=lambda n: int(re.search(r"\d+", n).group()))
        slides = [held.read(n).decode() for n in names][1:]            # without the cover
    return result, slides


def _texts(slide: str) -> str:
    return " ".join(re.findall(r"<a:t>([^<]*)</a:t>", slide))


def _figure_sizes(slide: str) -> list[float]:
    """The type sizes in the figure's own group, in points."""
    return [int(s) / 100 for s in re.findall(r'sz="(\d+)"', slide[slide.index("<p:grpSp>"):])]


def test_each_section_is_whole_on_one_slide_and_its_text_is_readable(tmp_path):
    result, slides = _deck_of(tmp_path, _record(tmp_path, _figure()))
    assert len(slides) == 4 and result.vector == 1 and result.raster == 0 and "all editable" in result.summary()
    for n, (slide, name) in enumerate(zip(slides, SECTIONS), start=1):
        said = _texts(slide)
        assert [s for s in SECTIONS if f"{s} section" in said] == [name]
        assert f"tall ({n} of 4)" in said
        # 7 pt drawn, on 8.58 of the figure's 9 inches: before, one slide of 5.68 in for 17.5 made it 2.3 pt.
        assert min(_figure_sizes(slide)) > 6
        # Nothing hangs off the slide, the frame cut with its section included.
        for y, cy in re.findall(r'<a:off x="-?\d+" y="(-?\d+)"/><a:ext cx="\d+" cy="(\d+)"/>', slide):
            assert int(y) >= 0 and int(y) + int(cy) <= 7.5 * 914400


def test_a_figure_that_fits_stays_on_one_slide_in_the_shared_place(tmp_path):
    from review.features.saved_plots._align import AnchorBox

    seen = []
    real = _deck._place_vector

    def spy(slide, svg, *, figure_w, result, anchor=None):
        seen.append(anchor)
        return real(slide, svg, figure_w=figure_w, result=result, anchor=anchor)

    small = _record(tmp_path, _figure(9.0, ("Alpha",), (5.0,)), "small")
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(_deck, "_place_vector", spy)
        _result, alone = _deck_of(tmp_path, small)
        _result, both = _deck_of(tmp_path, _record(tmp_path, _figure(left=0.5)), small)
    assert len(alone) == 1 and len(both) == 5 and "small (" not in _texts(both[-1])
    # The tall figure beside it, whose axes leave half its width free, does not shrink the place the others' axes share.
    assert isinstance(seen[0], AnchorBox) and seen[0] == seen[1]


def test_a_tall_picture_with_no_vector_is_cut_too_and_says_what_it_is(tmp_path):
    from PIL import Image

    out = tmp_path / "deck.pptx"
    record = _record(tmp_path, _figure(), vector=False)
    result, slides = _deck_of(tmp_path, record)
    assert len(slides) == 4 and (result.vector, result.raster) == (0, 1)
    assert "saved without a vector capture" in _texts(slides[0])
    with zipfile.ZipFile(out) as held:
        pictures = [Image.open(io.BytesIO(held.read(n))) for n in held.namelist() if n.endswith(".png")]
    assert sum(p.height for p in pictures) == 1750 and {p.width for p in pictures} == {900}


def test_a_figure_with_nowhere_to_cut_stays_whole(tmp_path):
    from matplotlib.figure import Figure

    fig = Figure(figsize=(6.0, 18.0))
    ax = fig.add_axes([0.1, 0.05, 0.8, 0.9])
    ax.imshow([[0.0, 1.0], [1.0, 0.0]], aspect="auto", interpolation="bilinear")
    _result, slides = _deck_of(tmp_path, _record(tmp_path, fig))
    assert len(slides) == 1


def test_a_vector_of_another_picture_is_not_cut_by_this_one_s_gaps(tmp_path):
    record = _record(tmp_path, _figure())
    record.svg = _record(tmp_path, _figure(9.0, ("Alpha",), (5.0,)), "other").svg
    result, slides = _deck_of(tmp_path, record)
    assert len(slides) == 4 and (result.vector, result.raster) == (0, 1)
    assert "is not of the picture that was saved with it" in _texts(slides[0])
