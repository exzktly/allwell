"""Image Table ▸ Share ▸ Export movie… plays the grid over its timepoints.

Each test is written against the wrong implementation that would otherwise
pass it:

* every frame shows **its own** timepoint — the fixture gives each timepoint a
  different grey, and the live grid's ``last_render`` (the arrays decoded for
  the one timepoint Generate drew) a fourth grey, so a movie that reused those
  arrays, or that never moved the cells off the Generate timepoint, plays one
  picture under every label and fails;
* a cell with no image at some timepoint is a **grey named placeholder** and is
  counted — a black square would be indistinguishable from a dark field;
* a grid that already lays timepoints along an axis is **refused**, not
  silently flattened into copies of one picture;
* a cancelled export leaves **no file** — a half-written movie reads as a
  finished one;
* the timepoint **filter** is honoured — a movie of every timepoint would pass a
  test that only counted "more than one frame";
* the time label is written in a strip **above** the grid, so the cell pixels
  under where a burned-in label would sit are unchanged.

Fast lane: the same plain-data fake ctx ``test_image_table_frames_export``
uses, so no ``ReviewApp`` is built. The renderer below the cell (LUT and
colormap) is replaced with the identity so the fixture's greys survive to the
frame; the loader, the overlay / chrome / mark steps, the tiling, the label
and both encoders are the real ones.
"""
from __future__ import annotations

import shutil
import subprocess
from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6")
np = pytest.importorskip("numpy")
Image = pytest.importorskip("PIL.Image")

from review.features.image_browser.image_table import _movie as MV  # noqa: E402
from review.features.image_browser.image_table import export as E  # noqa: E402
from review.features.image_browser.image_table import grid_layout as GL  # noqa: E402
from review.features.image_browser.image_table import movie_compute as M  # noqa: E402

SRC = 64
TPS = ["0h", "12h", "24h"]
#: One grey per timepoint, and a fourth for the stale ``last_render`` arrays.
GREY = {"0h": 40, "12h": 120, "24h": 200}
STALE = 250


def _cell(well, chan="GFP", tp="12h", fov="1"):
    return {"well": well, "chan": chan, "tp": tp, "fov": fov}


def _ctx(cells, *, active_timepoints=()):
    from review.features.image_browser.image_table.state import ImageTableState

    st = ImageTableState()
    st.label_mode = "none"
    st.scale_bar_show = False
    st.cell_gap = 4
    st.active_timepoints = set(active_timepoints)
    # What Generate left behind: arrays for the cells at the Generate timepoint.
    st.last_render = {(r, c): np.full((SRC, SRC, 3), STALE, np.uint8)
                      for r, row in enumerate(cells) for c, _ in enumerate(row)}
    st.image_cache = {}
    return SimpleNamespace(
        window=None,
        state=SimpleNamespace(
            image_table=st,
            dataset=SimpleNamespace(well_labels={}, data_dir=None),
            channel=SimpleNamespace(ratio_metrics=[]),
        ),
        runtime=SimpleNamespace(image_table=SimpleNamespace(cells=cells, crop_tool=None)),
        notify=SimpleNamespace(set_status=lambda *_a, **_k: None),
    )


@pytest.fixture
def sources(monkeypatch):
    """Serve a solid grey per timepoint; ``missing`` names (well, tp) with no image."""
    missing: set = set()
    loads: list = []

    def _load(_ctx, _cache, well, chan, tp, fov, **_kw):
        loads.append((well, tp))
        if (well, tp) in missing:
            return None
        return np.full((SRC, SRC, 3), GREY[tp], np.uint8)

    monkeypatch.setattr(E, "_load_array", _load)
    from review.features.image_browser.image_table import controller as ITC
    monkeypatch.setattr(ITC, "_prefetch_cell_arrays", lambda *a, **k: None)
    monkeypatch.setattr(E, "cell_display_rgb", lambda _c, _k, _cell, _r, _crop, arr: arr)
    monkeypatch.setattr(GL, "_timepoint_options", lambda _ctx: list(TPS))
    return SimpleNamespace(missing=missing, loads=loads)


def _gif_frames(path):
    im = Image.open(path)
    out = []
    for i in range(im.n_frames):
        im.seek(i)
        out.append(np.asarray(im.convert("RGB")))
    return out, im.info.get("duration")


def _centre(frame, r, c, *, box, gap, top=0):
    """The pixel at the centre of grid cell (r, c)."""
    y = top + r * (box + gap) + box // 2
    x = c * (box + gap) + box // 2
    return tuple(int(v) for v in frame[y, x])


# ── each frame is its own timepoint ──────────────────────────────────────────

def test_every_frame_shows_its_own_timepoint(tmp_path, sources):
    cells = [[_cell("A01"), _cell("A02")]]
    ctx = _ctx(cells)
    out = tmp_path / "m.gif"
    report = MV.render_movie(ctx, out, M.MovieOptions(fmt="gif", fps=5, show_time=False))

    frames, duration = _gif_frames(out)
    assert report.frames == len(frames) == 3
    assert duration == 200                       # 5 fps
    for frame, tp in zip(frames, TPS):
        for c in (0, 1):
            assert _centre(frame, 0, c, box=SRC, gap=4) == (GREY[tp],) * 3, tp
    # The grid itself is untouched: still at its Generate timepoint.
    assert all(cell["tp"] == "12h" for row in cells for cell in row)


def test_the_movie_never_reads_the_live_grids_decoded_arrays(tmp_path, sources):
    """``last_render`` holds STALE; not one pixel of it may reach a frame."""
    ctx = _ctx([[_cell("A01")]])
    out = tmp_path / "m.gif"
    MV.render_movie(ctx, out, M.MovieOptions(fmt="gif", show_time=False))
    frames, _ = _gif_frames(out)
    assert all(not np.any(f == STALE) for f in frames)
    assert sources.loads == [("A01", tp) for tp in TPS]


# ── what a frame is short of is in the frame ─────────────────────────────────

def test_a_cell_without_an_image_is_a_named_grey_placeholder(tmp_path, sources):
    sources.missing.add(("A02", "12h"))
    ctx = _ctx([[_cell("A01"), _cell("A02")]])
    out = tmp_path / "m.gif"
    report = MV.render_movie(ctx, out, M.MovieOptions(fmt="gif", show_time=False))

    frames, _ = _gif_frames(out)
    middle = frames[1]
    corner = tuple(int(v) for v in middle[2, SRC + 4 + 2])   # inside A02's box, off its text
    assert corner == M.MISSING_RGB
    assert corner != M.BACKGROUND_RGB
    # The note is drawn: the placeholder is not one flat colour.
    tile = middle[:SRC, SRC + 4:2 * SRC + 4]
    assert len({tuple(p) for p in tile.reshape(-1, 3)}) > 1
    assert (report.missing, report.panels) == (1, 6)
    assert "1 of 6 cell-frames had no image" in report.status(4)


# ── refusals ─────────────────────────────────────────────────────────────────

def test_a_grid_with_timepoints_on_an_axis_is_refused(tmp_path, sources):
    cells = [[_cell("A01", tp="0h"), _cell("A01", tp="24h")]]
    out = tmp_path / "m.gif"
    with pytest.raises(ValueError, match="Timepoint is laid out on the grid"):
        MV.render_movie(_ctx(cells), out, M.MovieOptions(fmt="gif"))
    assert not out.exists()
    assert sources.loads == []


def test_one_timepoint_is_not_a_movie(tmp_path, sources):
    ctx = _ctx([[_cell("A01")]], active_timepoints={"12h"})
    with pytest.raises(ValueError, match="at least two timepoints"):
        MV.render_movie(ctx, tmp_path / "m.gif", M.MovieOptions(fmt="gif"))


# ── the timepoint filter ─────────────────────────────────────────────────────

def test_the_timepoint_filter_chooses_the_frames(tmp_path, sources):
    ctx = _ctx([[_cell("A01")]], active_timepoints={"0h", "24h"})
    out = tmp_path / "m.gif"
    report = MV.render_movie(ctx, out, M.MovieOptions(fmt="gif", show_time=False))
    frames, _ = _gif_frames(out)
    assert report.frames == 2
    assert [_centre(f, 0, 0, box=SRC, gap=4)[0] for f in frames] == [GREY["0h"], GREY["24h"]]


# ── cancelling ───────────────────────────────────────────────────────────────

def test_a_cancelled_export_leaves_no_file(tmp_path, sources):
    ctx = _ctx([[_cell("A01")]])
    out = tmp_path / "m.gif"
    calls = []

    def _cancel():
        calls.append(1)
        return len(calls) > 1          # let the first frame through, then stop

    report = MV.render_movie(ctx, out, M.MovieOptions(fmt="gif"), cancelled=_cancel)
    assert report.cancelled and report.path is None
    assert not out.exists()
    assert report.status(4).startswith("Movie export cancelled")


# ── the time label ───────────────────────────────────────────────────────────

def test_the_time_label_sits_above_the_grid_not_on_it(tmp_path, sources):
    ctx = _ctx([[_cell("A01")]])
    with_t, without = tmp_path / "a.gif", tmp_path / "b.gif"
    MV.render_movie(ctx, with_t, M.MovieOptions(fmt="gif", show_time=True))
    MV.render_movie(ctx, without, M.MovieOptions(fmt="gif", show_time=False))
    a, _ = _gif_frames(with_t)
    b, _ = _gif_frames(without)
    top = a[0].shape[0] - b[0].shape[0]
    assert top > 0
    # The cell's top-left corner, where a burned-in label would have gone, is
    # the cell's own grey in the labelled movie too.
    assert tuple(a[0][top + 1, 1]) == (GREY["0h"],) * 3
    # And the strip carries ink.
    assert len({tuple(p) for p in a[0][:top].reshape(-1, 3)}) > 1


@pytest.mark.parametrize("tp, want", [("24h", "t = 24h"), ("1.5", "t = 1.5 h"),
                                       ("T03", "t = T03"),
                                       # The app's hours parser reads this as 2 h;
                                       # the label must not.
                                       ("treated_arm_2", "t = treated_arm_2")])
def test_frame_label_writes_the_token_and_never_invents_hours(tp, want):
    assert M.frame_label(tp) == want


# ── geometry helpers ─────────────────────────────────────────────────────────

def test_fit_to_box_never_enlarges_a_cell():
    small = np.full((10, 20, 3), 99, np.uint8)
    out = M.fit_to_box(small, 100, 50)
    assert out.shape == (50, 100, 3)
    assert int((out[..., 0] == 99).sum()) == 10 * 20       # same pixels, centred
    assert tuple(out[0, 0]) == M.BACKGROUND_RGB


def test_box_for_keeps_aspect_and_caps_the_longest_side():
    assert M.box_for(np.zeros((300, 600, 3)), 480) == (480, 240)
    assert M.box_for(np.zeros((100, 50, 3)), 480) == (50, 100)


def test_even_dims_pads_odd_frames_for_h264():
    f = np.zeros((11, 13, 3), np.uint8)
    assert M.even_dims(f).shape == (12, 14, 3)
    assert M.even_dims(np.zeros((12, 14, 3), np.uint8)).shape == (12, 14, 3)


def test_a_frame_of_a_different_size_is_refused(tmp_path):
    w = M.MovieWriter(tmp_path / "x.gif", "gif", 4)
    w.add(np.zeros((10, 10, 3), np.uint8))
    with pytest.raises(ValueError, match="differs"):
        w.add(np.zeros((12, 10, 3), np.uint8))


def test_mp4_without_ffmpeg_is_refused_up_front(tmp_path):
    with pytest.raises(RuntimeError, match="ffmpeg"):
        M.MovieWriter(tmp_path / "x.mp4", "mp4", 4, ffmpeg=None)


# ── MP4, where an ffmpeg exists ──────────────────────────────────────────────

@pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")),
                    reason="no ffmpeg / ffprobe on this machine")
def test_mp4_has_one_frame_per_timepoint_at_even_size(tmp_path, sources):
    ctx = _ctx([[_cell("A01"), _cell("A02"), _cell("A03")]])
    ctx.state.image_table.cell_gap = 3          # 3·64 + 2·3 = 198 wide, header makes height odd-prone
    out = tmp_path / "m.mp4"
    report = MV.render_movie(ctx, out, M.MovieOptions(fmt="mp4", fps=2),
                             ffmpeg=shutil.which("ffmpeg"))
    assert report.path == out and out.stat().st_size > 0
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_frames",
         "-show_entries", "stream=nb_read_frames,width,height,codec_name,r_frame_rate",
         "-of", "default=nw=1", str(out)],
        capture_output=True, text=True, check=True).stdout
    info = dict(line.split("=", 1) for line in probe.split())
    assert info["codec_name"] == "h264"
    assert int(info["nb_read_frames"]) == 3
    assert info["r_frame_rate"] == "2/1"
    assert int(info["width"]) % 2 == 0 and int(info["height"]) % 2 == 0


# ── the dialog ───────────────────────────────────────────────────────────────

def test_the_dialog_greys_mp4_without_ffmpeg_and_returns_what_was_chosen(qtbot):
    from PySide6.QtWidgets import QComboBox

    from review.features.image_browser.image_table.movie_view import NO_FFMPEG_TIP, MovieDialog

    dlg = MovieDialog(None, has_ffmpeg=False, n_frames=3)
    qtbot.addWidget(dlg)
    fmt = next(cb for cb in dlg.findChildren(QComboBox) if cb.itemData(0) == "mp4"
               or cb.itemText(0).startswith("MP4"))
    item = fmt.model().item(0)
    assert not item.isEnabled()
    assert item.toolTip() == NO_FFMPEG_TIP or NO_FFMPEG_TIP in (fmt.itemData(0, 3) or "")
    assert dlg.options().fmt == "gif"

    size = next(cb for cb in dlg.findChildren(QComboBox) if cb is not fmt)
    size.setCurrentIndex(size.count() - 1)          # what a user does: pick "Large"
    assert dlg.options().cell_size == "high"
    assert dlg.options().cell_max_px == M.CELL_SIZE_PRESETS["high"]


def test_the_share_menus_export_movie_runs_the_movie_export(qtbot, monkeypatch):
    """Built through the page's real builder (CLAUDE.md §7.8 rule 3) and pressed."""
    from PySide6.QtWidgets import QToolButton, QWidget

    from review.features.image_browser.image_table import tab_view
    from tests._minimal_shell import minimal_shell

    ctx, window = minimal_shell(qtbot)
    host = QWidget()
    window.setCentralWidget(host)
    calls = []
    monkeypatch.setattr(tab_view, "image_table_export_movie", lambda c: calls.append(c))
    tab_view.build_image_table_tab(ctx, host)
    share = [b for b in host.findChildren(QToolButton) if b.property("bandRole") == "share"]
    assert len(share) == 1
    titles = [a.text() for a in share[0].menu().actions()]
    assert titles.index("Export movie…") == titles.index("Export to PowerPoint…") + 1
    next(a for a in share[0].menu().actions() if a.text() == "Export movie…").trigger()
    assert calls == [ctx]
