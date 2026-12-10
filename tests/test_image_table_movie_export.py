"""Image Table in Movie output: Generate plays the layout over its timepoints.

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
* the movie is made from the layout alone — no test here ever draws the table,
  because Generate in Movie output does not;
* the **Output** switch is pressed as a user presses it, on the page's real
  builder, and Generate then exports the movie instead of drawing the table;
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
    with pytest.raises(ValueError, match="Timepoint is on Rows or Columns"):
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


# ── the TIFF stack ───────────────────────────────────────────────────────────

def test_a_tiff_stack_is_an_imagej_time_series_of_lossless_unpadded_frames(tmp_path, sources):
    """Fiji opens it as frames on the time axis at the chosen rate, every pixel as
    rendered. A writer that appended pages one at a time would be read by ImageJ
    as channels; one that padded like H.264 would add a black row and column."""
    import tifffile

    cells = [[_cell("A01"), _cell("A02")]]
    ctx = _ctx(cells)
    ctx.state.image_table.cell_gap = 3          # 2·64 + 3 = 131 wide: odd, so padding would show
    gif = tmp_path / "m.gif"
    MV.render_movie(ctx, gif, M.MovieOptions(fmt="gif", show_time=False))
    out = tmp_path / "m.tif"
    report = MV.render_movie(ctx, out, M.MovieOptions(fmt="tif", fps=6, show_time=False))
    assert report.path == out and report.frames == 3

    with tifffile.TiffFile(out) as tif:
        meta = tif.imagej_metadata
        series = tif.series[0]
        stack = tif.asarray()
    assert meta["frames"] == 3 and "channels" not in meta
    assert meta["fps"] == 6.0
    assert "finterval" not in meta              # a playback rate, not a time between timepoints
    assert series.axes == "TYXS"
    gif_frames, _ = _gif_frames(gif)
    assert stack.shape == (3, *gif_frames[0].shape) == (3, 64, 131, 3)
    for frame, tp in zip(stack, TPS):
        for c in (0, 1):
            assert _centre(frame, 0, c, box=SRC, gap=3) == (GREY[tp],) * 3, tp


def test_a_cancelled_tiff_export_leaves_no_file(tmp_path, sources):
    ctx = _ctx([[_cell("A01")]])
    out = tmp_path / "m.tif"
    calls = []

    def _cancel():
        calls.append(1)
        return len(calls) > 1

    report = MV.render_movie(ctx, out, M.MovieOptions(fmt="tif"), cancelled=_cancel)
    assert report.cancelled and report.path is None
    assert not out.exists()


def test_a_failed_tiff_write_leaves_no_file_and_closes_its_spool(tmp_path, monkeypatch):
    w = M.MovieWriter(tmp_path / "x.tif", "tif", 4)
    w.add(np.zeros((6, 7, 3), np.uint8))
    spool = w._spool

    def _boom():
        (tmp_path / "x.tif").write_bytes(b"half")
        raise OSError("disk full")

    monkeypatch.setattr(w, "_write_tiff", _boom)
    with pytest.raises(OSError, match="disk full"):
        w.close()
    assert not (tmp_path / "x.tif").exists()
    assert spool.closed


@pytest.mark.parametrize("typed, kept", [("movie.tiff", "movie.tiff"), ("movie.tif", "movie.tif"),
                                         ("movie", "movie.tif"), ("movie.mp4", "movie.tif")])
def test_the_save_dialog_keeps_a_tiff_name_and_fixes_any_other(tmp_path, monkeypatch, typed, kept):
    seen = {}
    monkeypatch.setattr(MV, "movie_refusal", lambda ctx: None)
    monkeypatch.setattr(MV, "movie_options", lambda ctx: M.MovieOptions(fmt="tif"))
    monkeypatch.setattr(MV, "movie_timepoints", lambda ctx: list(TPS))
    monkeypatch.setattr(MV, "_progress_dialog", lambda ctx, n: None)

    def _ask(parent, title, initial, filt):
        seen["filter"] = filt
        return str(tmp_path / typed), filt

    def _render(ctx, out, opts, **kw):
        seen["out"] = out
        return SimpleNamespace(path=None, status=lambda fps: "")

    monkeypatch.setattr(MV, "QFileDialog", SimpleNamespace(getSaveFileName=_ask))
    monkeypatch.setattr(MV, "render_movie", _render)
    ctx = SimpleNamespace(window=None, state=SimpleNamespace(dataset=SimpleNamespace(data_dir=str(tmp_path))),
                          notify=SimpleNamespace(set_status=lambda m: None))
    MV.image_table_export_movie(ctx, ffmpeg=None)
    assert seen["out"] == str(tmp_path / kept)
    assert seen["filter"] == "TIFF stack (ImageJ) (*.tif *.tiff)"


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


@pytest.mark.parametrize("tp, want", [("24h", "24 h"), ("1.5", "1.5 h"),
                                       ("T03", "T03"),
                                       # The app's hours parser reads this as 2 h;
                                       # the label must not.
                                       ("treated_arm_2", "treated_arm_2")])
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


@pytest.mark.parametrize("fmt", ["mp4", "avi"])
def test_an_ffmpeg_format_without_ffmpeg_is_refused_up_front(tmp_path, fmt):
    with pytest.raises(RuntimeError, match=f"{fmt.upper()} needs ffmpeg"):
        M.MovieWriter(tmp_path / f"x.{fmt}", fmt, 4, ffmpeg=None)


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


@pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")),
                    reason="no ffmpeg / ffprobe on this machine")
def test_avi_is_motion_jpeg_in_an_avi_container_one_frame_per_timepoint(tmp_path, sources):
    """Motion JPEG is the codec Fiji's AVI reader opens; an H.264 AVI would be a
    file named .avi that the reason for choosing AVI cannot read."""
    ctx = _ctx([[_cell("A01"), _cell("A02"), _cell("A03")]])
    ctx.state.image_table.cell_gap = 3
    out = tmp_path / "m.avi"
    report = MV.render_movie(ctx, out, M.MovieOptions(fmt="avi", fps=3),
                             ffmpeg=shutil.which("ffmpeg"))
    assert report.path == out and out.stat().st_size > 0
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_frames",
         "-show_entries", "stream=nb_read_frames,width,height,codec_name,r_frame_rate"
         ":format=format_name",
         "-of", "default=nw=1", str(out)],
        capture_output=True, text=True, check=True).stdout
    info = dict(line.split("=", 1) for line in probe.split())
    assert info["format_name"] == "avi"
    assert info["codec_name"] == "mjpeg"
    assert int(info["nb_read_frames"]) == 3
    assert info["r_frame_rate"] == "3/1"
    assert int(info["width"]) % 2 == 0 and int(info["height"]) % 2 == 0


def test_avi_streams_motion_jpeg_into_ffmpeg(tmp_path, monkeypatch):
    """The ffmpeg command line, without needing an ffmpeg: what a machine with
    none still has to get right."""
    seen = {}

    class _Proc:
        def __init__(self, cmd, **kw):
            seen["cmd"] = cmd
            self.stdin = open(tmp_path / "sink", "wb")
            self.stderr = None

        def wait(self):
            return 0

    monkeypatch.setattr(M.subprocess, "Popen", _Proc)
    w = M.MovieWriter(tmp_path / "x.avi", "avi", 5, ffmpeg="/fake/ffmpeg")
    w.add(np.zeros((10, 10, 3), np.uint8))
    w.close()
    cmd = seen["cmd"]
    assert cmd[cmd.index("-c:v") + 1] == "mjpeg"
    assert cmd[cmd.index("-r") + 1] == "5"
    assert "libx264" not in cmd
    assert cmd[-1] == str(tmp_path / "x.avi")


# ── the Output row and Generate, through the page's real builder ─────────────

def _segment(ctx, text):
    """A segment of the Output switch itself, read from the switch rather than
    from every button on the page."""
    from PySide6.QtWidgets import QToolButton

    switch = ctx.widgets.get("_image_table_output")
    return next(b for b in switch.findChildren(QToolButton) if b.text() == text)


def _built_tab(qtbot, monkeypatch):
    from PySide6.QtWidgets import QWidget

    from review.features.image_browser.image_table import _output_controls as OC
    from review.features.image_browser.image_table import tab_view
    from tests._minimal_shell import minimal_shell

    monkeypatch.setattr(OC.M, "find_ffmpeg", lambda: "/usr/bin/ffmpeg")
    ctx, window = minimal_shell(qtbot)
    host = QWidget()
    window.setCentralWidget(host)
    calls = []
    monkeypatch.setattr(tab_view, "image_table_export_movie", lambda c: calls.append(("movie", c)))
    monkeypatch.setattr(tab_view, "image_table_generate", lambda c, **k: calls.append(("table", c)))
    tab_view.build_image_table_tab(ctx, host)
    return ctx, host, calls


def test_generate_draws_the_table_by_default(qtbot, monkeypatch):
    ctx, host, calls = _built_tab(qtbot, monkeypatch)
    btn = ctx.widgets.get("_image_table_generate_btn")
    assert btn.text() == "Generate"
    btn.click()
    assert calls == [("table", ctx)]


def test_choosing_movie_makes_generate_export_the_movie(qtbot, monkeypatch):
    """Pressed as a user presses it: the Movie segment, then the same button."""
    ctx, host, calls = _built_tab(qtbot, monkeypatch)
    _segment(ctx, "Movie").click()
    assert ctx.state.image_table.output == "movie"
    btn = ctx.widgets.get("_image_table_generate_btn")
    assert btn.text() == "Export movie…"
    btn.click()
    assert calls == [("movie", ctx)]           # and the table was not drawn
    _segment(ctx, "Table").click()
    assert btn.text() == "Generate"


def test_the_movie_settings_show_only_in_movie_output(qtbot, monkeypatch):
    from PySide6.QtWidgets import QLabel

    ctx, host, _calls = _built_tab(qtbot, monkeypatch)
    fps = ctx.widgets.get("_image_table_movie_fps")
    assert not fps.isVisibleTo(host)
    # Nothing of the movie's shows in Table output — not a control, and not a
    # line of text left behind by one (a help caption outlived its hidden control).
    row = ctx.widgets.get("_image_table_output").parentWidget()
    shown = [lbl.text() for lbl in row.findChildren(QLabel) if lbl.isVisibleTo(host) and lbl.text()]
    assert shown == ["Output"], shown
    _segment(ctx, "Movie").click()
    assert fps.isVisibleTo(host)
    fps.setValue(12)                            # what typing a new rate does
    assert ctx.state.image_table.movie_fps == 12
    from review.features.image_browser.image_table._movie import movie_options
    assert movie_options(ctx).fps == 12


def test_a_restored_view_state_shows_its_output_on_the_row_and_on_generate(qtbot, monkeypatch):
    from review.features.image_browser.image_table import view_state_io as VS

    ctx, host, _calls = _built_tab(qtbot, monkeypatch)
    ctx.state.image_table.output = "movie"          # what restoring a saved Movie view does
    VS._refresh_output_row(ctx)
    assert ctx.widgets.get("_image_table_generate_btn").text() == "Export movie…"
    assert ctx.widgets.get("_image_table_output").currentData() == "movie"
    assert VS._snapshot_display(ctx)["output"] == "movie"


def test_the_share_menu_no_longer_carries_the_movie(qtbot, monkeypatch):
    from PySide6.QtWidgets import QToolButton

    ctx, host, _calls = _built_tab(qtbot, monkeypatch)
    share = [b for b in host.findChildren(QToolButton) if b.property("bandRole") == "share"]
    assert "Export movie…" not in [a.text() for a in share[0].menu().actions()]


@pytest.mark.parametrize("fmt", ["mp4", "avi"])
def test_ffmpeg_formats_are_greyed_and_a_saved_one_falls_back_to_gif_without_ffmpeg(qtbot, fmt):
    from PySide6.QtWidgets import QWidget

    from review.features.image_browser.image_table._output_controls import NO_FFMPEG_TIP, build_output_row
    from tests._minimal_shell import minimal_shell

    ctx, window = minimal_shell(qtbot)
    ctx.state.image_table.movie_fmt = fmt
    host = QWidget()
    window.setCentralWidget(host)
    build_output_row(ctx, host, has_ffmpeg=False)
    assert ctx.state.image_table.movie_fmt == "gif"
    combo = ctx.widgets.get("_image_table_movie_fmt")
    for key in ("mp4", "avi"):
        item = combo.model().item(combo.findData(key))
        assert not item.isEnabled()
        assert item.toolTip() == NO_FFMPEG_TIP.format(fmt=key.upper())
    assert combo.model().item(combo.findData("gif")).isEnabled()
    assert combo.model().item(combo.findData("tif")).isEnabled()


def test_a_saved_tiff_choice_is_kept_without_ffmpeg(qtbot):
    from PySide6.QtWidgets import QWidget

    from review.features.image_browser.image_table._output_controls import build_output_row
    from tests._minimal_shell import minimal_shell

    ctx, window = minimal_shell(qtbot)
    ctx.state.image_table.movie_fmt = "tif"
    host = QWidget()
    window.setCentralWidget(host)
    build_output_row(ctx, host, has_ffmpeg=False)
    assert ctx.state.image_table.movie_fmt == "tif"
    assert ctx.widgets.get("_image_table_movie_fmt").currentData() == "tif"


def test_with_ffmpeg_avi_is_offered_and_a_saved_avi_is_kept(qtbot):
    from PySide6.QtWidgets import QWidget

    from review.features.image_browser.image_table._output_controls import build_output_row
    from tests._minimal_shell import minimal_shell

    ctx, window = minimal_shell(qtbot)
    ctx.state.image_table.movie_fmt = "avi"
    host = QWidget()
    window.setCentralWidget(host)
    build_output_row(ctx, host, has_ffmpeg=True)
    assert ctx.state.image_table.movie_fmt == "avi"
    combo = ctx.widgets.get("_image_table_movie_fmt")
    item = combo.model().item(combo.findData("avi"))
    assert item.isEnabled()
    assert "Fiji" in item.toolTip()
    assert combo.currentData() == "avi"


def test_movie_output_turns_the_fixed_timepoint_into_its_frame_picker(qtbot, monkeypatch):
    """In Movie output the Fixed Timepoint stops pinning one value and says how many play."""
    from PySide6.QtWidgets import QComboBox, QToolButton

    from review.features.image_browser.image_table import builder_view as BV

    monkeypatch.setattr(BV, "_timepoint_options", lambda _ctx: list(TPS))
    ctx, host, _calls = _built_tab(qtbot, monkeypatch)
    fixed = ctx.runtime.image_table.fixed_panel_body
    # Table: Timepoint is pinned with a value combo, and no frame picker exists.
    BV.builder_refresh(ctx)
    assert not [b for b in fixed.findChildren(QToolButton) if b.text().startswith("▶")]
    assert fixed.findChildren(QComboBox)
    _segment(ctx, "Movie").click()
    pick = [b for b in fixed.findChildren(QToolButton) if b.text().startswith("▶")]
    assert [b.text() for b in pick] == ["▶ Timepoint · all 3 ›"]
    BV.apply_root_filter(ctx, "timepoint", {"0h", "24h"})
    pick = [b for b in fixed.findChildren(QToolButton) if b.text().startswith("▶")]
    assert [b.text() for b in pick] == ["▶ Timepoint · 2 of 3 ›"]


# ── refusals say what to do on the shelf ─────────────────────────────────────

def test_an_empty_layout_is_refused_without_mentioning_generate(sources):
    from review.features.image_browser.image_table._movie import movie_refusal

    ctx = _ctx([[{"well": "", "chan": "", "tp": "", "fov": ""}]])
    msg = movie_refusal(ctx)
    assert msg.startswith("The layout is empty")
    assert "Generate" not in msg


def test_a_timepoint_on_an_axis_is_refused_with_the_shelf_fix(sources):
    from review.features.image_browser.image_table._movie import movie_refusal

    ctx = _ctx([[_cell("A01", tp="0h"), _cell("A01", tp="24h")]])
    assert "drag Timepoint back to Fixed" in movie_refusal(ctx)


def test_table_names_only_the_output_choice(qtbot, monkeypatch):
    """One word, one meaning: "Table" is the Output switch's choice, so the
    action strip's menu of layout commands may not carry it too (design
    tracker P6). Read from every button the built tab shows."""
    from PySide6.QtWidgets import QAbstractButton

    ctx, host, _calls = _built_tab(qtbot, monkeypatch)
    switch = ctx.widgets.get("_image_table_output")
    named = [b for b in host.findChildren(QAbstractButton)
             if b.text().replace("▾", "").strip() == "Table"]
    assert named and all(switch.isAncestorOf(b) for b in named), \
        [b.parent().objectName() or type(b.parent()).__name__ for b in named]
    layout = [b for b in host.findChildren(QAbstractButton) if b.text().startswith("Layout")]
    assert len(layout) == 1
    texts = [a.text() for a in layout[0].menu().actions() if a.text()]
    assert texts == ["Reset table layout", "Clear rendered images", "Transpose rows and columns"]
