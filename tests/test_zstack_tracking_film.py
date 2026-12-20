"""K8: the film and the mask editor on a whole-volume run: a plane by default, projections look-only.

The dataset is ``tests/fixtures/tracked_dataset.py``'s volume variant (K11) written with its raw stacks (``with_images``) and the
``z`` block a whole-volume run puts in ``pipeline_info.json`` (the fixture writes none). Its raw and corrected images hold
``100 + 10 * page`` on the background and ``1000 + 100 * i + 10 * page`` on a cell (``i`` the timepoint index, ``page`` the stack
position), so the page a frame was read from is the number in its pixels. ``UNEVEN`` holds acquisition planes 1, 2, 4, 5 and 9 of ten: the middle of the planes *measured* is acquisition plane 4 (page 2 of
those five). The default-plane test also puts a sixth, unmeasured plane (7) in the raw files, so they hold planes 1, 2, 4, 5, 7, 9:
the middle measured plane is still plane 4 (page 2), while half the pages the files hold (``depth // 2``) is page 3, plane 5. With
only the five measured pages in the file the two agree (page 2), and a default that took half the depth is not seen. The tracker's
own example (planes 0, 2, 4, 6 of depth 8) cannot tell them apart either: both are 4.

Every test enters through the page's real builder (``build_page``), and what is asserted is what reached the picture: the pixels the
film read, the outline style and ink of the painted frame, the saved operation and the effective stack.
"""
from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("tifffile")
pytest.importorskip("review.features.tracking", reason="the Tracking feature is not in this build")

from PySide6.QtCore import QPointF, Qt  # noqa: E402

from review.data import track_store, volume_mask  # noqa: E402
from review.domain.z_view import ZView  # noqa: E402
from review.features.tracking import _frame_masks, controller, film_compute, viewer_view  # noqa: E402
from review.features.tracking._film_load import DASHED, FAINT, SOLID  # noqa: E402
from review.features.tracking.z_note_compute import PROJECTION_EDIT  # noqa: E402
from tests._repo_scan import python_sources  # noqa: E402
from tests.fixtures.tracked_dataset import build_tracked_dataset, timepoint_token  # noqa: E402
from tests.test_tracking_editor import _press_correct, _shown  # noqa: E402
from tests.test_tracking_viewer import _focus, write_recoverable_settings  # noqa: E402
from tests.test_tracking_editor_tools import _draw, _rect  # noqa: E402

UNEVEN = (1, 2, 4, 5, 9)        # page 2 (acquisition plane 4) is the middle of the planes measured; 2 is half their number, 5 half of the ten
CUT = (1, 3, 5, 7, 9)           # a Subset-cut run: acquisition plane 5 is page 2
THE_REMOVED_SENTENCE = "Tracked runs measure a projection."


@pytest.fixture(autouse=True)
def clean_memo():
    track_store.clear_memo()
    yield
    track_store.clear_memo()


@pytest.fixture(autouse=True)
def desk():
    from PySide6.QtCore import QRect

    from core import phone_layout
    from tests._screens import FakeScreen

    phone_layout.set_on(False)
    with FakeScreen(QRect(0, 0, 1440, 900)):
        yield
    phone_layout.set_on(False)


def _add_raw_plane(archive: Path, after_page: int, plane_index: int) -> None:
    """Rewrite every raw stack of *archive* holding one more plane, acquisition plane *plane_index*, after page *after_page*: a plane
    the run did not measure (a range or a stride left it out) that the files still hold. Its pixels are the page before it plus 5, so
    a cell on it reads ``1000 + 100 * i + 25`` where page 2's reads ``+ 20``. The label members are untouched (the tracking record
    holds their checksums, and an archive rewritten would read as out of date)."""
    from pipeline import zstack
    from pipeline.zstack import write_stack

    with zipfile.ZipFile(archive) as zf:
        members = {name: zf.read(name) for name in zf.namelist()}
    for name in [n for n in members if n.endswith(".tif")]:
        path = archive.parent / "_raw_member.tif"
        path.write_bytes(members[name])
        with zstack.open_stack(path) as st:
            planes = list(st.plane_indices or range(st.depth))
            stack = np.stack([zstack.read_plane(path, i) for i in range(st.depth)])
        path.unlink()
        new = np.concatenate([stack[: after_page + 1], stack[after_page: after_page + 1] + 5, stack[after_page + 1:]])
        planes.insert(after_page + 1, plane_index)
        buffer = io.BytesIO()
        write_stack(buffer, new, z_step_um=1.0, plane_indices=planes)
        members[name] = buffer.getvalue()
    with zipfile.ZipFile(archive, "w") as zf:
        for name, data in members.items():
            zf.writestr(name, data)


def _record_kept(dataset_dir: Path, kept) -> None:
    """Say in the acquisition record that the raw files hold planes *kept* (what the Z bar numbers its pages by)."""
    from util.acquisition_record import read_record, write_record

    payload = read_record(dataset_dir)
    for stamp in payload["timepoints"].values():
        stamp["z_plane_indices_kept"] = [int(i) for i in kept]
    write_record(dataset_dir, payload)


def _open_volume(qtbot, tmp_path, plane_indices=UNEVEN, unmeasured_plane=None):
    """``(ctx, dataset)``: the Tracking page built on a whole-volume dataset holding *plane_indices* of ten acquired planes."""
    from review.data.metric_labels import METRIC_KEY_TO_LABEL
    from tests._minimal_shell import build_page

    ds = build_tracked_dataset(tmp_path / "ds", wells=("A01",), fovs=("001",), gap_fov=None, copies={}, with_images=True,
                               pixel_size_um=0.75, depth=len(plane_indices), z_step_um=1.0, plane_indices=plane_indices)
    path = ds.out_dir / "pipeline_info.json"
    info = json.loads(path.read_text())
    held = len(plane_indices) + (unmeasured_plane is not None)
    info["z"] = {"handling": "volume", "planes_total": held, "plane_indices": list(plane_indices)}
    path.write_text(json.dumps(info))
    if unmeasured_plane is not None:
        _add_raw_plane(ds.in_dir / "A01.zip", max(i for i, p in enumerate(plane_indices) if p < unmeasured_plane), unmeasured_plane)
        _record_kept(ds.out_dir.parent, sorted((*plane_indices, unmeasured_plane)))
    write_recoverable_settings(ds.out_dir)
    ctx = build_page(qtbot, "Tracking", ds.out_dir)[0]
    ctx.window.show()
    qtbot.waitExposed(ctx.window)
    ctx.state.dataset.in_dir = ds.in_dir
    st = ctx.state.feature_slice("tracking")
    st.channel, st.metric, st.min_steps = "GFP", METRIC_KEY_TO_LABEL["mean_intensity"], 0
    ctx.state.selection.selected_wells = {"A01"}
    controller.tr_on_selection_changed(ctx)
    qtbot.waitUntil(lambda: st.bridge is None and st.data is not None and "A01" in st.data, timeout=10000)
    return ctx, ds


def _until(qtbot, condition, why: str, timeout: int = 10000) -> None:
    """``qtbot.waitUntil`` that fails as an ``AssertionError`` saying *why* (a timeout names no cause)."""
    from pytestqt.exceptions import TimeoutError as QtTimeout

    try:
        qtbot.waitUntil(condition, timeout=timeout)
    except QtTimeout:
        raise AssertionError(why) from None


def _cell_values(viewer) -> dict[int, float]:
    """``{timepoint index: the brightest pixel of the crop the film read}`` for every frame loaded."""
    return {viewer._frames[i].index: float(v.crop.max()) for i, v in viewer._loaded.items() if v.crop is not None}


def test_the_film_opens_on_the_middle_measured_plane(qtbot, tmp_path):
    """The files hold planes 1, 2, 4, 5, 7, 9 (six pages); the run measured 1, 2, 4, 5, 9. Middle measured: plane 4, page 2. Half the
    pages held (``depth // 2``): page 3, plane 5."""
    ctx, _ds = _open_volume(qtbot, tmp_path, unmeasured_plane=7)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    assert ctx.state.image_view.z_view == ZView("plane", 2)                    # page 2 of the six the files hold, not page 3
    assert viewer.z_bar().view() == ZView("plane", 2) and viewer.z_bar().isVisibleTo(viewer)
    assert _cell_values(viewer) == {i: 1000.0 + 100 * i + 10 * 2 for i in (4, 5, 6, 7)}      # page 2's pixels (page 3's would read +30)
    assert all(v.mask_crop is not None and v.mask_crop.any() for v in viewer._loaded.values())      # and plane 4 is measured: outlined


def test_the_film_opens_on_the_middle_page_of_a_file_holding_only_the_measured_planes(qtbot, tmp_path):
    ctx, _ds = _open_volume(qtbot, tmp_path)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    assert _cell_values(viewer) == {i: 1000.0 + 100 * i + 10 * 2 for i in (4, 5, 6, 7)}
    assert ctx.state.image_view.z_view == ZView("plane", 2)


def test_an_unmeasured_plane_shows_its_image_with_no_outlines(qtbot, tmp_path):
    ctx, _ds = _open_volume(qtbot, tmp_path, unmeasured_plane=7)                # the raw holds acquisition plane 7 (page 4), the labels do not
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    assert all(v.mask_crop is not None and v.mask_crop.any() for v in viewer._loaded.values())      # plane 2: measured, outlined
    viewer.z_bar().set_view(ZView("plane", 4))                                  # page 4 of the raw: acquisition plane 7
    qtbot.waitUntil(lambda: viewer.loaded_count() == 4 and set(_cell_values(viewer).values()) == {1000.0 + 100 * i + 35 for i in (4, 5, 6, 7)},
                    timeout=10000)
    assert all(v.mask_crop is not None and not v.mask_crop.any() for v in viewer._loaded.values())   # an image, no outline at all
    assert all(v.style == SOLID for v in viewer._loaded.values())


def _style_of(state: tuple, kw: dict) -> str:
    """The outline style ``_paint`` was called with: its third argument after the window (``state, size, style``), or the keyword."""
    return kw.get("style", state[2] if len(state) > 2 else SOLID)


def _painted_frames(monkeypatch):
    """``[(style, image, bare, frame)]``: every frame the film paints from now on, the outline style it was given, the picture, the same
    picture with no outline (the image alone: a grey crop holds the grey of a link ink too, so the ink a frame *adds* is the
    difference) and the track's frame."""
    painted: list[tuple[str, object, object, object]] = []
    real = viewer_view._paint

    def spy(frame, crop, mask_crop, window, *state, **kw):
        image = real(frame, crop, mask_crop, window, *state, **kw)
        painted.append((_style_of(state, kw), image, real(frame, crop, None, window, *state, **kw), frame))
        return image

    monkeypatch.setattr(viewer_view, "_paint", spy)
    return painted


def _rgb_of(image) -> np.ndarray:
    """The ``(height, width, 3)`` pixels of the QImage *image*, without the padding at the end of each row."""
    arr = np.frombuffer(image.constBits(), dtype=np.uint8).reshape(image.height(), image.bytesPerLine())[:, : image.width() * 3]
    return arr.reshape(image.height(), image.width(), 3).copy()


def _pixels_of(image, ink: str) -> int:
    """How many pixels of the QImage *image* are exactly the ``#RRGGBB`` *ink*."""
    want = [int(ink.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4)]
    arr = np.frombuffer(image.constBits(), dtype=np.uint8).reshape(image.height(), image.bytesPerLine())[:, : image.width() * 3]
    return int((arr.reshape(image.height(), image.width(), 3) == want).all(axis=-1).sum())


def _ink_added(painted_frame, ink: str) -> int:
    """How many more pixels of *ink* the outline put in a painted frame than the bare image holds."""
    _style, image, bare, _frame = painted_frame
    return _pixels_of(image, ink) - _pixels_of(bare, ink)


def _link_ink_added(painted_frame) -> int:
    """The same for any of the five link-state inks."""
    return sum(_ink_added(painted_frame, viewer_view.link_ink(state)) for state in viewer_view.LINK_INKS)


def _assert_the_mark_is_the_footprint(ctx, viewer, painted_frame, ink: str, name: str) -> None:
    """The pixels of *ink* a faint frame added are exactly the outline of the cell's footprint in the edited label stack, cropped at the
    frame's centre as the film crops the image and enlarged to the picture's size: not merely some pixels in the ink."""
    _style, image, bare, frame = painted_frame
    stack, _planes = volume_mask.edited_stack(ctx, _mask_ref(ctx, frame.timepoint), "A01", frame.fov, frame.timepoint)
    crop = film_compute.centred_crop(_frame_masks.footprint_labels(stack, frame.nucleus_id), frame.centre_rc, viewer._side, fill=0)
    line, _halo = film_compute.outline_and_halo(viewer_view.outline(crop, frame.nucleus_id), image.width())
    assert line.any()

    def pixels(picture, ink=ink):
        arr = np.frombuffer(picture.constBits(), dtype=np.uint8).reshape(picture.height(), picture.bytesPerLine())[:, : picture.width() * 3]
        want = [int(ink.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4)]
        return (arr.reshape(picture.height(), picture.width(), 3) == want).all(axis=-1)

    drawn = pixels(image) & ~pixels(bare)
    line = line & viewer_view.faint_dot_mask(*line.shape)                  # dotted: the outline's pixels on the dots
    assert np.array_equal(drawn, line), (f"{name}: the faint mark is not the footprint's dotted outline at the frame's centre "
                                         f"({int((drawn & ~line).sum())} pixels off it, {int((line & ~drawn).sum())} of it missing)")


def test_the_cell_is_marked_faintly_where_it_is_on_a_plane_its_object_does_not_occupy(qtbot, tmp_path, monkeypatch):
    """Track 6 is nucleus 3, whose box spans positions 0 to 2 of the five measured (acquisition planes 1, 2 and 4); the files hold
    planes 1, 2, 4, 5, 7, 9. Solid in its link ink on plane 4 (page 2, where the film opens); a faint mark in ``track_off_plane`` at
    the same place on planes 5 and 9 (pages 3 and 5: measured, not occupied); nothing at all on plane 7 (page 4: not measured)."""
    from ui import theme

    ctx, _ds = _open_volume(qtbot, tmp_path, unmeasured_plane=7)
    painted = _painted_frames(monkeypatch)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    faint_ink = theme.Colors.track_off_plane
    assert painted and not any(p[0] == FAINT for p in painted)                # plane 4: occupied, so nothing faint
    assert max(_link_ink_added(p) for p in painted) > 0 and max(_ink_added(p, faint_ink) for p in painted) == 0
    for page, name in ((3, "page 3 (acquisition plane 5)"), (5, "page 5 (acquisition plane 9)")):       # measured, not occupied
        painted.clear()
        viewer.z_bar().set_view(ZView("plane", page))
        _until(qtbot, lambda: viewer.loaded_count() == 4 and all(v.style == FAINT for v in viewer._loaded.values()),
               f"{name}: the film's frames are not marked faint")
        _until(qtbot, lambda: any(p[0] == FAINT for p in painted), f"{name}: no frame was painted faint")
        marks = [p for p in painted if p[0] == FAINT]
        assert max(_ink_added(p, faint_ink) for p in marks) > 0, f"{name}: the cell's place is not marked"
        assert max(_link_ink_added(p) for p in marks) == 0, f"{name}: drawn in its link ink, as if it occupied the plane"
        for mark in marks:
            _assert_the_mark_is_the_footprint(ctx, viewer, mark, faint_ink, name)
    painted.clear()
    viewer.z_bar().set_view(ZView("plane", 4))                                 # the unmeasured plane 7: an image, no mark at all
    _until(qtbot, lambda: viewer.loaded_count() == 4 and all(v.style != FAINT for v in viewer._loaded.values())
           and all(not v.mask_crop.any() for v in viewer._loaded.values()), "the unmeasured plane is not drawn with no outline")
    assert painted and not any(_ink_added(p, faint_ink) or _link_ink_added(p) for p in painted)


# The lower cell (label 3, the one track 6 follows) holds rows 18 to 22, columns 10 to 14 on pages 0 to 2; the upper cell (label 8, the higher
# label) holds rows 20 to 24, columns 12 to 16 on page 3 alone, so in the max projection it covers rows 20 to 22, columns 12 to 14 of the
# lower cell's footprint. Written out by hand: no expected value below is read back through a function that draws a footprint.
LOWER, UPPER = 3, 8
LOWER_BOX, UPPER_BOX = (slice(18, 23), slice(10, 15)), (slice(20, 25), slice(12, 17))


def hand_footprint(box, shape=(64, 64)) -> np.ndarray:
    """The whole footprint of the cell in *box*: every pixel of the box."""
    out = np.zeros(shape, dtype=bool)
    out[box] = True
    return out


def the_two_overlapping_cells(shape) -> np.ndarray:
    """The five-page ``ZYX`` label stack of the two cells above, by hand (*shape* is the field's ``(rows, cols)``)."""
    stack = np.zeros((5, *shape), dtype=np.int32)
    stack[0:3, LOWER_BOX[0], LOWER_BOX[1]] = LOWER
    stack[3, UPPER_BOX[0], UPPER_BOX[1]] = UPPER
    return stack


def show_the_two_overlapping_cells(ctx, monkeypatch) -> None:
    """Make the edited label stack of every field-frame the hand-made one (``UNEVEN``'s five planes), the one place both the film and
    the editor read it from (``volume_mask.edited_stack``): the pipeline's own fixture cells never overlap on different planes."""
    tp = timepoint_token(0)
    real, _planes = volume_mask.edited_stack(ctx, _mask_ref(ctx, tp), "A01", "001", tp)
    stack = the_two_overlapping_cells(real.shape[1:])
    monkeypatch.setattr(volume_mask, "edited_stack", lambda *_a, **_k: (stack, UNEVEN))


def test_a_cell_is_drawn_whole_whatever_cell_lies_over_it_in_the_projection_and_off_its_planes(qtbot, tmp_path, monkeypatch):
    """The lower cell's whole footprint (25 pixels) is outlined, in the film's dashed frame under the max projection and in its faint mark on
    a measured plane it does not occupy, although the upper cell (the higher label) lies over 9 of them in the max projection. A film that
    outlined the max projection's label 3 (the 16 pixels the upper cell leaves it), or a footprint found from it, draws a notch."""
    ctx, _ds = _open_volume(qtbot, tmp_path)
    show_the_two_overlapping_cells(ctx, monkeypatch)
    calls: list = []
    real = viewer_view._paint

    def spy(frame, crop, mask_crop, window, *state, **kw):
        image = real(frame, crop, mask_crop, window, *state, **kw)
        calls.append((frame, crop, window, state, kw, image))
        return image

    monkeypatch.setattr(viewer_view, "_paint", spy)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    shape = viewer._loaded[next(iter(viewer._loaded))].mask_crop.shape
    assert shape == (viewer._side, viewer._side)
    whole = hand_footprint(LOWER_BOX).astype(np.int32) * LOWER
    covered = np.where(hand_footprint(UPPER_BOX), UPPER, whole)                # the max projection's labels: the upper cell wins where they meet
    assert (whole == LOWER).sum() == 25 and (covered == LOWER).sum() == 16     # the premise: the max projection holds 16 of the cell's 25 pixels
    for page, style, name in ((None, DASHED, "the max projection"), (3, FAINT, "page 3 (the upper cell's)"), (4, FAINT, "page 4 (empty)")):
        calls.clear()
        viewer.z_bar().set_view(ZView("max") if page is None else ZView("plane", page))
        _until(qtbot, lambda: viewer.loaded_count() == 4 and all(v.style == style for v in viewer._loaded.values())
               and any(_style_of(c[3], c[4]) == style for c in calls), f"{name}: the film's frames are not drawn in the {style!r} style")
        for i, loaded in viewer._loaded.items():
            frame = viewer._frames[i]
            expected = film_compute.centred_crop(whole, frame.centre_rc, viewer._side, fill=0)
            wrong = film_compute.centred_crop(covered, frame.centre_rc, viewer._side, fill=0)
            assert np.array_equal(loaded.mask_crop, expected), f"{name}: frame {i}'s label crop is not the cell's whole footprint"
            assert not np.array_equal(expected, wrong)
            ours = [c for c in calls if c[0] is frame and _style_of(c[3], c[4]) == style]
            assert ours, f"{name}: frame {i} was never painted in the {style!r} style"
            f, crop, window, state, kw, image = ours[-1]
            drawn = _rgb_of(image)
            for mask, whole_footprint in ((expected, True), (wrong, False)):
                again = _rgb_of(real(f, crop, mask, window, *state, **kw))
                assert np.array_equal(drawn, again) == whole_footprint, (
                    f"{name}: frame {i}'s picture {'is not' if whole_footprint else 'is'} the outline of the "
                    f"{'whole' if whole_footprint else 'covered'} footprint")


def test_the_faint_mark_reads_on_a_mid_grey_crop_because_it_sits_on_the_dark_halo():
    """On a crop of one mid grey (the case a bare line cannot read on: the old blue-grey ink was ~1.05:1 against it), the faint line
    has a ring of ``ink_dark`` pixels on both sides of it, exactly the pixels a link ink's halo covers, and its own contrast with that
    ring is WCAG 3:1 or more."""
    from tests._ciede import contrast
    from types import SimpleNamespace
    from ui import theme

    crop = np.full((12, 12), 100.0, dtype=np.float32)
    mask = np.zeros((12, 12), dtype=np.int32)
    mask[3:9, 3:9] = 1
    frame = SimpleNamespace(nucleus_id=1)
    line, halo = film_compute.outline_and_halo(viewer_view.outline(mask, 1), 48)
    image = viewer_view._paint(frame, crop, mask, (0.0, 200.0), "none", 48, FAINT)
    arr = np.frombuffer(image.constBits(), dtype=np.uint8).reshape(image.height(), image.bytesPerLine())[:, :48 * 3].reshape(48, 48, 3)

    def at(ink):
        return (arr == [int(ink.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4)]).all(axis=-1)

    assert np.array_equal(at(theme.Colors.track_off_plane), line & viewer_view.faint_dot_mask(48, 48))      # the line's dots, not all of it
    assert np.array_equal(at(theme.Colors.ink_dark), halo) and halo.any()
    assert contrast(theme.Colors.track_off_plane, theme.Colors.ink_dark) >= 3.0


def _runs(row: np.ndarray) -> list[tuple[bool, int]]:
    """``[(value, length)]``: the runs of equal values along a one-dimensional bool array."""
    out: list[tuple[bool, int]] = []
    for value in row.tolist():
        if out and out[-1][0] == value:
            out[-1] = (value, out[-1][1] + 1)
        else:
            out.append((value, 1))
    return out


def is_dotted(drawn: np.ndarray, line: np.ndarray) -> bool:
    """Whether *drawn* is *line* broken into dots: along the outline's long straight stretch (its widest row of pixels), ink and gap
    alternate in runs that are each one fixed length, at least two gaps and two dots between the two ends, and nothing is drawn off the line."""
    if (drawn & ~line).any() or not drawn.any():
        return False
    row = int(np.argmax(line.sum(axis=1)))                                    # the row holding the most outline: a horizontal side
    stretch = np.flatnonzero(line[row])
    runs = _runs(drawn[row, stretch[0]: stretch[-1] + 1])[1:-1]               # the ends are cut by where the stretch stops
    dots, gaps = {n for v, n in runs if v}, {n for v, n in runs if not v}
    return len(runs) >= 4 and len(dots) == 1 and len(gaps) == 1 and False not in {v != w for (v, _), (w, _) in zip(runs, runs[1:])}


def test_the_faint_mark_is_a_dotted_line_not_a_solid_one():
    """On a mid grey crop the off-plane mark's pixels are the outline's pixels at a regular rhythm of ink and gap along a side of the square (so
    its weight is below the solid link outlines'), where a solid line of the same ink would fail the same check and so would a rhythm that
    changes along the side."""
    from types import SimpleNamespace
    from ui import theme

    crop = np.full((12, 12), 100.0, dtype=np.float32)
    mask = np.zeros((12, 12), dtype=np.int32)
    mask[3:9, 3:9] = 1
    frame = SimpleNamespace(nucleus_id=1)
    line, _halo = film_compute.outline_and_halo(viewer_view.outline(mask, 1), 96)

    def drawn_in_ink(style):
        image = viewer_view._paint(frame, crop, mask, (0.0, 200.0), viewer_view.link_state_compute.NEITHER, 96, style)
        return (_rgb_of(image) == [int(theme.Colors.track_off_plane.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4)]).all(axis=-1)

    faint, solid = drawn_in_ink(FAINT), drawn_in_ink(SOLID)
    assert not solid.any()                                                    # (a solid frame is in the link ink, never this one)
    assert is_dotted(faint, line) and 0.3 < faint.sum() / line.sum() < 0.7    # drawn, and about half of the line
    assert not is_dotted(line, line)                                          # a solid mark of the same ink fails it
    uneven = faint.copy()
    uneven[:, 40:56] = line[:, 40:56]
    assert not is_dotted(uneven, line)                                        # and so does one that is solid for part of its length


def test_a_projection_draws_dashed_footprints_and_the_editor_disables_its_mask_tools(qtbot, tmp_path, monkeypatch):
    ctx, _ds = _open_volume(qtbot, tmp_path)
    painted = _painted_frames(monkeypatch)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)

    def ink_pixels(image) -> int:
        arr = np.frombuffer(image.constBits(), dtype=np.uint8).reshape(image.height(), image.bytesPerLine())[:, : image.width() * 3]
        rgb = arr.reshape(image.height(), image.width(), 3).astype(int)
        return int((np.abs(rgb[..., 0] - rgb[..., 1]) + np.abs(rgb[..., 1] - rgb[..., 2]) > 30).sum())

    solid = max(ink_pixels(image) for style, image, _bare, _frame in painted if style == SOLID)
    painted.clear()
    viewer.z_bar().set_view(ZView("max"))
    _until(qtbot, lambda: viewer.loaded_count() == 4 and all(v.style == DASHED for v in viewer._loaded.values()),
           "the film's frames under the max projection are not marked as dashed footprints")
    _until(qtbot, lambda: any(p[0] == DASHED for p in painted), "no frame was painted dashed")
    dashed_ink = max(ink_pixels(image) for style, image, _bare, _frame in painted if style == DASHED)
    assert 0 < dashed_ink < solid                                              # drawn, and on fewer pixels than the solid outline
    editor = _press_correct(ctx)
    _shown(qtbot, editor, timepoint_token(0))
    _until(qtbot, lambda: editor.projection() and editor.tools().mask_reason == PROJECTION_EDIT,
           f"the editor under a projection says {editor.tools().mask_reason!r} of its mask tools")
    assert editor.tools().mask_reason == "Edit masks on a plane, in Image Browser \u25b8 Segmentation."
    assert not editor.tools().button("Draw").isEnabled() and editor.tools().button("Draw").toolTip() == PROJECTION_EDIT
    assert editor.tools().button("Cut").isEnabled()                            # the link tools stay: a track is not a plane's


def test_an_edit_on_plane_5_changes_plane_5_of_the_effective_stack_only(qtbot, tmp_path):
    ctx, ds = _open_volume(qtbot, tmp_path, plane_indices=CUT)
    editor = _press_correct(ctx)
    tp = timepoint_token(5)
    _shown(qtbot, editor, timepoint_token(0))
    editor.z_bar().set_view(ZView("plane", 2))                                  # acquisition plane 5 of (1, 3, 5, 7, 9)
    qtbot.waitUntil(lambda: editor.z().plane == 5, timeout=10000)
    editor.set_position(5)
    _shown(qtbot, editor, tp)
    ref = _mask_ref(ctx, tp)
    before, planes = volume_mask.edited_stack(ctx, ref, "A01", "001", tp)
    assert planes == CUT and before[:, 50:58, 50:58].max() == 0
    page = _Driver(qtbot, editor)
    _draw(page, _rect(50, 50, 58, 54))
    qtbot.keyClick(editor.canvas(), Qt.Key_Return)
    saved = ds.out_dir / "tracks" / "A01_mask_corrections.json"
    assert saved.exists(), f"the add was not saved: {editor.message_text()!r}"
    ops = json.loads(saved.read_text())["ops"]
    assert len(ops) == 1, f"{len(ops)} operations saved ({ops!r}); the editor said {editor.message_text()!r}"
    (op,) = ops
    assert (op["op"], op["timepoint"], op["plane_index"]) == ("add", tp, 5)
    after, _ = volume_mask.edited_stack(ctx, ref, "A01", "001", tp)
    changed = [p for p in range(after.shape[0]) if not np.array_equal(after[p], before[p])]
    assert changed == [CUT.index(5)]
    assert (after[CUT.index(5)] == op["label"]).sum() == 8 * 4


def _mask_ref(ctx, tp):
    from review.data import frame_load

    cache: dict = {}
    frame_load.load_well_channel(ctx, cache, "A01", "gfp")
    return frame_load.mask_ref(cache, "A01", tp, "001")


class _Driver:
    """The editor, driven the way ``tests/test_tracking_editor_tools.py``'s ``Page`` drives it (``_draw`` wants these three)."""

    def __init__(self, qtbot, editor) -> None:
        self.qtbot, self.editor, self.canvas = qtbot, editor, editor.canvas()
        self.tools = editor.tools()

    def at(self, x, y):
        return self.canvas.mapFromScene(QPointF(x, y))

    def click(self, x, y) -> None:
        self.qtbot.mouseClick(self.canvas.viewport(), Qt.LeftButton, pos=self.at(x, y))

    def tool(self, name: str) -> None:
        self.qtbot.mouseClick(self.tools.button(name), Qt.LeftButton)


def test_the_z_bars_real_control_changes_the_frame_the_film_draws(qtbot, tmp_path):
    ctx, _ds = _open_volume(qtbot, tmp_path)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    before = _cell_values(viewer)
    bar = viewer.z_bar()
    qtbot.mouseClick(bar.scrubber.forward_button, Qt.LeftButton)               # the bar's own step button: one plane on (page 3)
    qtbot.waitUntil(lambda: bar.view() == ZView("plane", 3), timeout=5000)
    bar.flush()
    qtbot.waitUntil(lambda: viewer.loaded_count() == 4 and _cell_values(viewer) != before, timeout=10000)
    assert _cell_values(viewer) == {i: 1000.0 + 100 * i + 30 for i in (4, 5, 6, 7)}      # page 3's pixels
    assert ctx.state.image_view.z_view == ZView("plane", 3)


# ── the removed sentence ────────────────────────────────────────────────────────────────────────────────────


def files_saying(sentence: str, files) -> list[str]:
    """The files of *files* whose text holds *sentence*, by name."""
    return [Path(f).name for f in files if sentence in Path(f).read_text(encoding="utf-8")]


def test_the_sentence_that_tracked_runs_measure_a_projection_is_in_no_source_file():
    """A run of the tracker no longer measures a projection (K7), so no page says it does."""
    assert files_saying(THE_REMOVED_SENTENCE, python_sources()) == []
