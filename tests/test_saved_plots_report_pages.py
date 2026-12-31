"""The Saved Plots PDF, measured in the PDF itself: how small a figure's text prints, where the pages break, that nothing
runs off a page, and that a plot with no picture says so in its place.

A figure is saved here as the app saves one: a 300-dpi PNG and its vector twin, which records the text's sizes.
"""

from __future__ import annotations

import re
from types import SimpleNamespace

import matplotlib
import numpy as np
import pytest

matplotlib.use("Agg")
from matplotlib.figure import Figure  # noqa: E402

from review.features.saved_plots import _pages as P  # noqa: E402
from review.features.saved_plots._report import build_saved_plots_report, is_a_saved_plots_report  # noqa: E402
from tests._pdf_pages import read_pdf  # noqa: E402

MARGIN = 43.2


def _figure(folder, name, width, height, *, sections=1, text=6.0, frame=False, headed=False, dpi=150):
    """A figure of *sections* plots down the page, saved as PNG and SVG; *frame* boxes them all in one border."""
    fig = Figure(figsize=(width, height))
    for n in range(sections):
        ax = fig.add_axes([0.1, 1 - (n + 0.85) / sections, 0.8, 0.6 / sections])
        ax.plot([0, 1], [0, 1])
        ax.tick_params(labelsize=text)
        if headed:
            fig.text(0.1, 1 - (n + 0.12) / sections, f"heading {n}", fontsize=text, va="top")
    if frame:
        from matplotlib.patches import Rectangle
        fig.add_artist(Rectangle((0.02, 0.005), 0.96, 0.99, fill=False, transform=fig.transFigure))
    png, svg = folder / f"{name}.png", folder / f"{name}.svg"
    fig.savefig(png, dpi=dpi)
    with matplotlib.rc_context({"svg.fonttype": "none"}):
        fig.savefig(svg)
    return png, svg


def _rec(rid="p", title="Dose", tab="Bar Plots", summary="Tab: Bar Plots\nWells (1): A01", **more):
    return SimpleNamespace(id=rid, title=title, tab=tab, created_at="2026-01-01T10:00:00", summary=summary, **{"copied_from": "", **more})


def _report(tmp_path, records, pictures, **how):
    out = tmp_path / "r.pdf"
    built = build_saved_plots_report(records, lambda r: (pictures.get(r.id) or (None, None))[0], out,
                                     vector_path_for=lambda r: (pictures.get(r.id) or (None, None))[1], **how)
    pages = read_pdf(out)
    assert len(pages) == built.pages and all(page.holds_everything() for page in pages)
    assert all(y >= MARGIN - 1 for page in pages for _x, y, _w, _h in page.pictures), "past the bottom margin"
    return built, pages


# ── how small the text prints ────────────────────────────────────────────────

def test_a_figure_taller_than_a_page_continues_at_a_size_that_can_be_read(tmp_path):
    """The reported figure: 11.4 × 22.6 in with 6 pt text, which shrunk to one page printed at under 2 pt."""
    built, pages = _report(tmp_path, [_rec()], {"p": _figure(tmp_path, "tall", 11.4, 22.6, sections=6)})
    plot, = built.plots
    assert plot.pages == tuple(range(2, len(pages) + 1)) and len(plot.pages) > 1
    shown = pages[1:]
    scales = {round(page.pictures[0][2] / (11.4 * 72), 3) for page in shown}
    assert len(scales) == 1, "every part of one figure is at one size"
    scale, = scales
    assert plot.smallest_text_pt == pytest.approx(6 * scale, abs=0.06) and 6 * scale >= P.MIN_TEXT_PT
    assert sum(page.pictures[0][3] for page in shown) == pytest.approx(22.6 * 72 * scale, abs=1), "a row was lost"
    assert all("Dose" in page.text for page in shown)
    assert f"continued, page {len(shown)} of {len(shown)}" in shown[-1].text and "continued" not in shown[0].text
    assert "Wells (1): A01" in shown[-1].text and "Wells (1): A01" not in shown[0].text


def test_a_figure_that_can_be_read_on_one_page_stays_on_one(tmp_path):
    built, pages = _report(tmp_path, [_rec()], {"p": _figure(tmp_path, "one", 7, 5)})
    assert built.plots[0].pages == (2,) and pages[1].width < pages[1].height
    assert built.plots[0].smallest_text_pt >= P.MIN_TEXT_PT
    assert "smallest text" not in pages[1].text


def test_a_wide_figure_turns_the_page(tmp_path):
    built, pages = _report(tmp_path, [_rec()], {"p": _figure(tmp_path, "wide", 11, 5)})
    assert pages[1].width > pages[1].height and built.plots[0].pages == (2,)
    assert built.plots[0].smallest_text_pt >= P.MIN_TEXT_PT


def test_a_page_is_turned_for_a_larger_figure_even_when_it_could_be_read_upright(tmp_path):
    built, pages = _report(tmp_path, [_rec()], {"p": _figure(tmp_path, "wide", 11, 5, text=8.0)})
    assert pages[1].width > pages[1].height and built.plots[0].smallest_text_pt == pytest.approx(8 * 705.6 / 792, abs=0.06)


def test_a_tall_figure_that_can_be_read_upright_is_continued_upright(tmp_path):
    built, pages = _report(tmp_path, [_rec()], {"p": _figure(tmp_path, "tall", 7, 22, sections=6)})
    assert len(built.plots[0].pages) > 1 and all(page.width < page.height for page in pages)


def test_a_caption_moves_to_the_next_page_before_the_figure_is_shrunk_for_it(tmp_path):
    summary = "Tab: Bar Plots\n" + "\n".join(f"Setting {n}: on" for n in range(40))
    built, pages = _report(tmp_path, [_rec(summary=summary)], {"p": _figure(tmp_path, "a", 8, 9)})
    assert built.plots[0].pages == (2, 3) and built.plots[0].smallest_text_pt >= P.MIN_TEXT_PT
    assert "Setting" not in pages[1].text and "Setting 39: on" in pages[2].text and "settings" in pages[2].text


@pytest.mark.parametrize("size, sections, advice", [
    ((30, 8), 1, "from a narrower window"), ((9, 40), 1, "its panels one at a time"), ((30, 40), 6, "from a narrower window")])
def test_text_that_cannot_be_kept_readable_is_said_in_points(tmp_path, size, sections, advice):
    """Too wide for either page, or too tall with one plot from top to bottom and so nowhere to break. Too wide *and* too
    tall is continued, which prints it larger than one page would."""
    built, pages = _report(tmp_path, [_rec()], {"p": _figure(tmp_path, "big", *size, sections=sections, dpi=60)})
    assert (len(built.plots[0].pages) > 2) == (sections > 1)
    plot = built.plots[0]
    assert plot.smallest_text_pt < P.MIN_TEXT_PT and not plot.reason
    printed = float(re.search(r"prints at about ([\d.]+) pt, under the 5 pt", pages[1].words())[1])
    assert printed == plot.smallest_text_pt == pytest.approx(6 * pages[1].pictures[0][2] / (size[0] * 72), abs=0.06)
    assert advice in pages[1].words()


def test_a_save_without_its_vector_twin_is_laid_out_for_the_apps_smallest_text(tmp_path):
    png, _svg = _figure(tmp_path, "tall", 11.4, 22.6, sections=6)
    built, pages = _report(tmp_path, [_rec()], {"p": (png, None)})
    assert built.plots[0].smallest_text_pt is None and len(built.plots[0].pages) > 1
    wide = _figure(tmp_path, "w", 30, 8, dpi=60)[0]
    _built, pages = _report(tmp_path, [_rec()], {"p": (wide, None)})
    assert re.search(r"about [\d.]+ pt or less, under", pages[1].words())


def test_the_picture_keeps_its_own_pixels(tmp_path):
    png, svg = _figure(tmp_path, "a", 7, 5, dpi=300)
    _built, pages = _report(tmp_path, [_rec()], {"p": (png, svg)})
    sizes = [tuple(map(int, m)) for m in re.findall(rb"/Width (\d+) /Height (\d+)",
                                                    (tmp_path / "r.pdf").read_bytes(), re.S)]
    assert (2100, 1500) in sizes


def test_a_small_picture_is_not_blown_up_past_its_page(tmp_path):
    _built, pages = _report(tmp_path, [_rec()], {"p": _figure(tmp_path, "s", 2, 1.5)})
    assert pages[1].pictures[0][2] == pytest.approx(2 * 72 * 1.5, abs=0.5)


# ── where a figure is cut ────────────────────────────────────────────────────

def _strip(*bands) -> np.ndarray:
    """A 200-px wide picture of ``(rows, kind)``: ``ink``, ``gap``, or ``frame`` (only the sides of a border)."""
    rows = []
    for count, kind in bands:
        row = np.full((count, 200, 3), 255, np.uint8)
        if kind == "ink":
            row[:, 2:198] = 0
        elif kind == "frame":
            row[:, [2, 197]] = 0
        elif kind == "axis":
            row[:, [2, 60]] = 0
        elif kind in ("tint", "line", "bar"):      # a section's ground, its faint border, or a bar, inside a frame
            row[:, 2:198] = {"tint": 243, "line": 235, "bar": 200}[kind]
            row[:, [2, 197]] = 0
        rows.append(row)
    return np.concatenate(rows)


def _planned(pixels, height=100.0):
    picture = P.Picture(pixels, 200.0, float(len(pixels)), 5.0, True)
    return P.plan(picture, lambda turned: (200.0 if not turned else 100.0, height, height))


def test_a_page_ends_between_sections_rather_than_inside_ones_frame():
    pixels = _strip((60, "ink"), (8, "gap"), (10, "ink"), (20, "frame"), (62, "ink"))
    assert _planned(pixels).rows == ((0, 64), (64, 160))


def test_a_frame_with_no_section_break_is_cut_where_only_its_sides_are():
    pixels = _strip((70, "ink"), (20, "frame"), (70, "ink"))
    assert _planned(pixels).rows == ((0, 80), (80, 160))


def test_a_tinted_section_taller_than_a_page_is_cut_between_its_rows():
    """The Rare responders figure tints each test's block, so no row inside one is the page's own colour."""
    pixels = _strip((70, "ink"), (20, "tint"), (70, "ink"))
    assert _planned(pixels).rows == ((0, 80), (80, 160))


def test_the_line_round_a_section_is_not_part_of_the_gap_beside_it():
    """Page, border, tint: the cut goes into the taller of the two, never through the border."""
    pixels = _strip((60, "ink"), (3, "gap"), (1, "line"), (12, "tint"), (84, "ink"))
    assert _planned(pixels).rows == ((0, 70), (70, 160))


def test_a_gap_starts_below_the_last_row_that_holds_something():
    pixels = _strip((60, "ink"), (10, "axis"), (20, "frame"), (70, "ink"))
    assert P.empty_bands(pixels, 4)[1] == [(70, 90)]


def test_a_picture_too_narrow_to_have_an_inside_is_cut_at_its_gaps_alone():
    pixels = np.full((40, 200, 3), 255, np.uint8)
    pixels[10:20, 100] = 0
    assert P.empty_bands(pixels, 4) == ([(0, 10), (20, 40)], [])


def test_a_plain_bar_across_the_figure_is_not_a_gap():
    pixels = _strip((70, "ink"), (20, "bar"), (70, "ink"))
    assert _planned(pixels).rows == ((0, 160),)


def test_an_axis_line_is_never_taken_for_a_frame():
    pixels = _strip((70, "ink"), (20, "axis"), (70, "ink"))
    layout = _planned(pixels)
    assert layout.rows == ((0, 160),) and layout.scale < 1


def test_a_page_never_ends_in_a_heading():
    """The gap under the heading is the taller, and the cut still goes above it."""
    pixels = _strip((70, "ink"), (10, "gap"), (6, "ink"), (12, "gap"), (62, "ink"))
    assert _planned(pixels).rows == ((0, 75), (75, 160))


def test_a_page_is_filled_before_it_ends():
    pixels = _strip((10, "ink"), (30, "gap"), (30, "ink"), (6, "gap"), (90, "ink"))
    assert _planned(pixels).rows == ((0, 73), (73, 166))


@pytest.mark.parametrize("gaps, cut", [((4, 10), 90), ((10, 4), 72)])
def test_a_page_ends_in_the_taller_of_two_gaps_that_leave_it_about_as_full(gaps, cut):
    pixels = _strip((67, "ink"), (gaps[0], "gap"), (14, "ink"), (gaps[1], "gap"), (65, "ink"))
    assert _planned(pixels).rows == ((0, cut), (cut, 160))


def test_a_small_gap_that_fills_a_page_comes_before_a_tall_one_that_leaves_it_half_empty():
    pixels = _strip((50, "ink"), (12, "gap"), (24, "ink"), (6, "gap"), (62, "ink"))
    assert _planned(pixels).rows == ((0, 89), (89, 154))


def test_a_section_that_fits_a_page_is_kept_whole_and_one_far_under_a_page_is_joined_by_the_next():
    """Three sections of 80, 40 and 70 rows, each with a gap inside its frame that would fill the page before it."""
    pixels = _strip((80, "ink"), (10, "gap"), (12, "ink"), (20, "frame"), (13, "ink"), (10, "gap"), (30, "ink"), (12, "frame"),
                    (30, "ink"))
    assert _planned(pixels).rows == ((0, 85), (85, 140), (140, 217))


def _strip_planned(pixels, text_pt, height=100.0, beside=None):
    return P.plan(P.Picture(pixels, 200.0, float(len(pixels)), text_pt, True),
                  lambda turned: (100.0 if turned else 200.0, height if beside is None else beside, height))


@pytest.mark.parametrize("text_pt, rows", [(6.0, ((0, 115), (115, 225))), (5.2, ((0, 58), (58, 115), (115, 170), (170, 225)))])
def test_a_figure_is_printed_smaller_for_fuller_pages_but_never_under_the_smallest_text(text_pt, rows):
    """Two pages of 110 rows, where a page holds 100: a little smaller they fit, if the text allows that."""
    pixels = _strip((53, "ink"), (10, "gap"), (47, "ink"), (10, "gap"), (45, "ink"), (10, "gap"), (50, "ink"))
    layout = _strip_planned(pixels, text_pt)
    assert layout.rows == rows and layout.scale * text_pt >= P.MIN_TEXT_PT - 1e-6
    assert (layout.scale < 1) is (len(rows) == 2)


def test_a_figure_is_not_printed_smaller_for_a_page_that_is_only_a_little_fuller():
    pixels = _strip((80, "ink"), (10, "gap"), (14, "ink"), (10, "gap"), (70, "ink"))
    layout = _strip_planned(pixels, 6.0)
    assert (layout.rows, layout.scale) == (((0, 85), (85, 184)), 1.0)


def test_no_page_shows_only_the_empty_edge_of_a_figure():
    assert _planned(_strip((60, "ink"), (10, "gap"), (25, "ink"), (10, "gap"))).rows == ((0, 65), (65, 105))


def test_the_last_page_leaves_room_for_the_caption_where_that_saves_one():
    """The first gap is the better one to end a page in. Its last part leaves a tall caption no room, the second one's does."""
    pixels = _strip((75, "ink"), (10, "gap"), (13, "ink"), (4, "gap"), (68, "ink"))
    assert _strip_planned(pixels, 5.0, beside=99.0).rows == ((0, 80), (80, 170))
    assert _strip_planned(pixels, 5.0, beside=70.0).rows == ((0, 100), (100, 170))


def test_a_picture_with_no_ink_is_one_band():
    assert P.empty_bands(np.full((9, 20, 3), 255, np.uint8), 4) == ([(0, 9)], [])


def test_the_real_figures_sections_are_not_sliced(tmp_path):
    """Each page of a headed figure starts with a heading: the heading's own rows are whole in one part."""
    png, svg = _figure(tmp_path, "h", 11.4, 22.6, sections=6, frame=True, headed=True)
    picture, _ = P.read_picture(png, svg)
    layout = P.plan(picture, lambda turned: (705.0, 380.0, 450.0) if turned else (525.0, 580.0, 650.0))
    assert len(layout.rows) > 1
    for top, _bottom in layout.rows[1:]:
        row = picture.pixels[top].min(axis=1)
        assert (row[40:-40] > 250).all(), "the cut goes through ink"


# ── text ─────────────────────────────────────────────────────────────────────

def test_long_titles_group_names_and_settings_wrap_inside_the_page(tmp_path):
    names = "; ".join(f"Anti-PD1 + CTLA4 bispecific 10 ug/mL day {n} (A0{n % 9})" for n in range(24))
    unbroken = "Subset: " + "x" * 300
    rec = _rec(title="A title that says a great deal about this figure " * 9, summary=f"Tab: Nanowells\nGroups (24): {names}\n{unbroken}")
    built, pages = _report(tmp_path, [rec], {"p": _figure(tmp_path, "a", 7, 5)})
    right = max(page.text_box[2] for page in pages[1:])
    assert right <= min(page.width for page in pages[1:]) - MARGIN + 2
    said = " ".join(page.words() for page in pages[1:])
    assert "day 23 (A05)" in said and "…" in said
    assert said.replace(" ", "").count("x" * 300) == 1, "a word longer than a line is broken, not cut"
    assert min(size for page in pages for size in page.type_sizes) >= 8


def test_a_wrapped_settings_line_is_indented_after_its_first(tmp_path):
    first, *rest = P.wrapped("Groups: one two three four five", 60, 8, hanging="    ")
    assert first.startswith("Groups:") and rest and all(line.startswith("    ") for line in rest)


def test_markup_in_a_name_is_printed_and_not_read(tmp_path):
    rec = _rec(title="Cost $5 and $6_a$", summary="Tab: x\nGroups: a$b_c$ ≤ 5 µM")
    _built, pages = _report(tmp_path, [rec], {"p": _figure(tmp_path, "a", 7, 5)}, title="Up $1^2$", dataset_name="p$x$")
    assert "Cost $5 and $6_a$" in pages[1].text and "a$b_c$ ≤ 5 µM" in pages[1].text
    assert "Up $1^2$" in pages[0].text and "p$x$" in pages[0].text


def test_a_caption_longer_than_a_page_continues(tmp_path):
    summary = "\n".join(f"Setting {n}: on" for n in range(150))
    built, pages = _report(tmp_path, [_rec(summary=summary)], {"p": _figure(tmp_path, "a", 7, 5)})
    said = " ".join(page.words() for page in pages)
    assert [n for n in range(150) if said.count(f"Setting {n}: on") != 1] == []
    assert "settings, continued" in pages[-1].text


def test_the_reports_own_title_is_on_the_cover_and_the_file_is_still_a_report(tmp_path):
    built, pages = _report(tmp_path, [_rec()], {"p": _figure(tmp_path, "a", 7, 5)}, title="  Screen of 12 March " + "long " * 30)
    assert "Screen of 12 March" in pages[0].text and "Saved Plots Report" not in pages[0].text
    assert is_a_saved_plots_report(tmp_path / "r.pdf") and built.title.startswith("Screen of 12 March")


# ── a plot with no picture ───────────────────────────────────────────────────

def _png(image) -> bytes:
    import io
    out = io.BytesIO()
    image.save(out, format="PNG")
    return out.getvalue()


def _flat(path, shade=255):
    from PIL import Image
    Image.new("RGB", (300, 200), (shade, shade, shade)).save(path)
    return path


@pytest.mark.parametrize("make, reason", [
    (lambda d: _flat(d / "b.png"), "its picture is blank"), (lambda d: _flat(d / "g.png", 90), "its picture is blank"),
    (lambda d: d / "gone.png", r"its picture is missing \(gone.png\)"), (lambda d: None, "no picture of it was saved"),
    (lambda d: (d / "t.png").write_bytes(b"\x89PNG\r\n\x1a\nxx") and d / "t.png", "its picture could not be read"),
    (lambda d: (d / "n.png").write_bytes(b"not a picture") and d / "n.png", "its picture could not be read")])
def test_a_plot_with_no_picture_is_a_named_page_and_an_outcome(tmp_path, make, reason):
    good = _figure(tmp_path, "a", 7, 5)
    built, pages = _report(tmp_path, [_rec("bad", "Lost one"), _rec("p")], {"bad": (make(tmp_path), None), "p": good})
    lost, fine = built.plots
    assert re.search(reason, lost.reason) and lost.smallest_text_pt is None and fine.reason == ""
    assert (lost.pages, fine.pages) == ((2,), (3,)) and built.not_drawn() == [lost]
    assert "Lost one" in pages[1].text and re.search("Not drawn: " + reason, pages[1].words()) and pages[1].pictures == []


def test_a_transparent_picture_is_shown_on_white(tmp_path):
    """As the page shows it: read without its transparency, its empty part is black."""
    from PIL import Image
    image = Image.new("RGBA", (300, 200), (0, 0, 0, 0))
    assert P.unreadable(_png(image)).startswith("its picture is blank")
    image.paste((0, 0, 0, 255), (100, 50, 200, 150))
    image.save(tmp_path / "t.png")
    picture, reason = P.read_picture(tmp_path / "t.png", None)
    assert reason == "" and picture.pixels[0, 0].tolist() == [255] * 3 and picture.pixels[100, 150].tolist() == [0] * 3


def test_a_plot_copied_from_another_dataset_says_that_it_was(tmp_path):
    built, pages = _report(tmp_path, [_rec(copied_from="Plate 7")], {})
    assert built.plots[0].reason.startswith("Copied from Plate 7 and not yet drawn on this dataset.")
    assert "Not drawn: Copied from Plate 7" in pages[1].words()


def test_a_redraw_that_comes_out_blank_is_not_listed_as_drawn(tmp_path):
    assert P.unreadable(_flat(tmp_path / "b.png").read_bytes()).startswith("its picture is blank")
    assert "could not be read" in P.unreadable(b"png")
    assert P.unreadable(_figure(tmp_path, "a", 3, 2)[0].read_bytes()) == ""


def test_only_a_report_is_taken_for_one(tmp_path):
    fig = Figure()
    fig.text(0.5, 0.5, "/Creator (AllWell)")
    fig.savefig(tmp_path / "figure.pdf")
    (tmp_path / "text.pdf").write_text("/Creator (AllWell)")
    (tmp_path / "empty.pdf").write_bytes(b"")
    assert not any(is_a_saved_plots_report(tmp_path / f"{n}.pdf") for n in ("figure", "text", "empty"))
