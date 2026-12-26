"""``pipeline/zstack.py``: the Z spec, reading a stack, reducing it, choosing a focus plane, writing it.

Every fixture is written in the test, each plane different, always with
``photometric='minisblack'`` (tifffile otherwise stores a 3- or 4-plane array as one planar-RGB page).
"""
from __future__ import annotations

import io
from argparse import Namespace

import numpy as np
import pytest
import tifffile
from scipy import ndimage

from pipeline import zstack
from pipeline.zstack import ZSpec

H, W = 24, 32


def _stack(depth: int, dtype=np.uint16) -> np.ndarray:
    """Plane k is constant 100 * (k + 1) plus a ramp, so every plane differs everywhere."""
    ramp = np.arange(H * W, dtype=np.int64).reshape(H, W) % 7
    return np.stack([(100 * (k + 1) + ramp).astype(dtype) for k in range(depth)])


def _write(path, depth: int):
    zstack.write_stack(path, _stack(depth), z_step_um=0.5)
    return path


def test_plane_number_and_index_round_trip():
    assert [zstack.plane_number(i) for i in (0, 1, 10)] == [1, 2, 11]
    assert [zstack.plane_index(n) for n in (1, 2, 11)] == [0, 1, 10]
    with pytest.raises(ValueError):
        zstack.plane_number(-1)
    with pytest.raises(ValueError):
        zstack.plane_index(0)


@pytest.mark.parametrize(
    "kwargs, message",
    [
        ({"handling": "plane"}, "needs the plane"),
        ({"handling": "max", "plane_index": 2}, "only for Z handling 'plane'"),
        ({"handling": "max", "step_every": 0}, "at least 1"),
        ({"handling": "max", "range_index": (5, 2)}, "5:2"),
        ({"handling": "max", "range_index": (0, -1)}, "below plane index 0"),
        ({"handling": "planes"}, "reserved; not built"),
        ({"handling": "sideways"}, "Unknown Z handling"),
    ],
)
def test_zspec_refuses_contradictions(kwargs, message):
    with pytest.raises(ValueError, match=message):
        ZSpec(**kwargs)


def test_from_args_reads_the_flags_and_a_namespace_that_predates_them():
    spec = ZSpec.from_args(Namespace(z_handling="best_focus", z_plane_index=None, z_range_index="2:8", z_step_every=2))
    assert spec == ZSpec("best_focus", None, (2, 8), 2)
    assert ZSpec.from_args(Namespace()) == ZSpec(None, None, None, 1)
    with pytest.raises(ValueError, match="A:B"):
        ZSpec.from_args(Namespace(z_range_index="3"))


def test_planes_honours_range_and_stride():
    assert ZSpec("max", range_index=(2, 8), step_every=2).planes(11) == [2, 4, 6, 8]
    assert ZSpec("max", range_index=(2, 8), step_every=3).planes(11) == [2, 5, 8]
    assert ZSpec("max").planes(5) == [0, 1, 2, 3, 4]
    assert ZSpec("max", step_every=2).planes(5) == [0, 2, 4]


def test_a_range_past_the_stack_is_refused_not_clipped():
    with pytest.raises(ValueError, match=r"^Plane 12 is not in this stack \(11 planes\)\.$"):
        ZSpec("max", range_index=(2, 11)).planes(11)
    with pytest.raises(ValueError, match=r"^Plane 6 is not in this stack \(5 planes\)\.$"):
        ZSpec("plane", plane_index=5).planes(5)


@pytest.mark.parametrize("depth", [2, 3, 4, 5])
def test_write_stack_writes_one_page_per_plane(tmp_path, depth):
    p = _write(tmp_path / "s.tif", depth)
    with tifffile.TiffFile(p) as t:
        assert len(t.pages) == depth
        assert t.series[0].axes == "ZYX"


def test_write_stack_refuses_a_2d_array(tmp_path):
    with pytest.raises(ValueError, match="writes a ZYX stack"):
        zstack.write_stack(tmp_path / "x.tif", np.zeros((H, W), np.uint16), z_step_um=None)


def test_page_count_reads_no_pixels(tmp_path, monkeypatch):
    p = _write(tmp_path / "s.tif", 5)

    def boom(self, *a, **k):
        raise AssertionError("a pixel was decoded")

    monkeypatch.setattr(tifffile.TiffPage, "asarray", boom)
    monkeypatch.setattr(tifffile.TiffFile, "asarray", boom, raising=False)
    assert zstack.page_count(p) == 5
    assert zstack.page_count(p.read_bytes()) == 5


def test_a_2d_member_and_a_colour_image_count_one_plane(tmp_path):
    tifffile.imwrite(tmp_path / "p.tif", np.zeros((H, W), np.uint16))
    tifffile.imwrite(tmp_path / "c.tif", np.zeros((H, W, 3), np.uint8), photometric="rgb")
    assert zstack.page_count(tmp_path / "p.tif") == 1
    assert zstack.page_count(tmp_path / "c.tif") == 1
    assert zstack.read_stack(tmp_path / "p.tif").shape == (H, W)


def test_read_plane_reads_that_plane_alone(tmp_path, monkeypatch):
    p = _write(tmp_path / "s.tif", 4)
    decoded = []
    real = tifffile.TiffPage.asarray

    def spy(self, *a, **k):
        decoded.append(self.index)
        return real(self, *a, **k)

    monkeypatch.setattr(tifffile.TiffPage, "asarray", spy)
    out = zstack.read_plane(p, 2)
    assert np.array_equal(out, _stack(4)[2])
    assert decoded == [2]
    with pytest.raises(IndexError, match=r"^Plane 5 is not in this stack \(4 planes\)\.$"):
        zstack.read_plane(p, 4)


def test_read_stack_round_trips_from_a_path_a_file_and_bytes(tmp_path):
    p = _write(tmp_path / "s.tif", 3)
    want = _stack(3)
    assert np.array_equal(zstack.read_stack(p), want)
    assert np.array_equal(zstack.read_stack(p.read_bytes()), want)
    with open(p, "rb") as fh:
        assert np.array_equal(zstack.read_stack(fh), want)
    assert zstack.read_stack(p).shape == (3, H, W)


def test_a_planar_rgb_page_is_not_a_stack(tmp_path):
    rgb = np.stack([np.full((H, W), v, np.uint16) for v in (100, 200, 300)])
    p = tmp_path / "rgb.tif"
    tifffile.imwrite(p, rgb, photometric="rgb", planarconfig="separate")
    assert zstack.page_count(p) == 1
    with pytest.raises(zstack.ColourImageError):
        zstack.read_stack(p)
    assert zstack.read_plane(p, 0).shape == (H, W, 3)


def test_a_contradictory_file_is_refused_with_the_sentence(tmp_path):
    # What tifffile writes for a 3-plane array without photometric: one RGB page whose metadata says ZYX.
    # The ambiguity is the point of this fixture, so the warning pyproject.toml turns into an error is
    # expected here and asserted rather than hidden.
    p = tmp_path / "bad.tif"
    with pytest.warns(DeprecationWarning, match="are stored as RGB with separate component planes"):
        tifffile.imwrite(p, _stack(3), metadata={"axes": "ZYX"})
    with tifffile.TiffFile(p) as t:
        assert t.series[0].axes == "ZYX" and len(t.pages) == 1
    for call in (zstack.read_stack, zstack.page_count):
        with pytest.raises(ValueError, match=r"^Cannot tell a 3-plane stack from a color image\. Re-convert this dataset\.$"):
            call(p)


def test_a_hyperstack_is_refused(tmp_path):
    p = tmp_path / "h.tif"
    tifffile.imwrite(p, np.zeros((2, 3, H, W), np.uint16), photometric="minisblack", metadata={"axes": "CZYX"})
    with pytest.raises(
        ValueError,
        match=r"^This image has a Z axis and a channel axis \(axes CZYX\)\. Split the channels into separate files\.$",
    ):
        zstack.read_stack(p)


@pytest.mark.parametrize("handling", ["max", "mean"])
def test_max_and_mean_stream_equal_the_array_answer(tmp_path, handling):
    depth = 6
    p = _write(tmp_path / "s.tif", depth)
    spec = ZSpec(handling, range_index=(1, 5), step_every=2)  # planes 1, 3, 5
    from_array = zstack.reduce_stack(_stack(depth), spec)
    seen = []
    with zstack.open_stack(p) as src:
        real = src.plane
        src.plane = lambda i: (seen.append(i), real(i))[1]
        streamed = zstack.reduce_stack(src, spec)
    assert seen == [1, 3, 5]
    assert np.array_equal(streamed, from_array)
    chosen = _stack(depth)[[1, 3, 5]]
    if handling == "max":
        assert streamed.dtype == np.uint16
        assert np.array_equal(streamed, chosen.max(axis=0))
    else:
        assert streamed.dtype == np.float32
        assert np.array_equal(streamed, chosen.astype(np.float64).mean(axis=0).astype(np.float32))


def test_plane_best_focus_none_and_volume_reductions():
    st = _stack(4)
    assert np.array_equal(zstack.reduce_stack(st, ZSpec("plane", plane_index=2)), st[2])
    assert np.array_equal(zstack.reduce_stack(st, ZSpec("best_focus"), focus_index=3), st[3])
    assert np.array_equal(zstack.reduce_stack(st, ZSpec(None)), st[0])
    with pytest.raises(ValueError, match="focus_index"):
        zstack.reduce_stack(st, ZSpec("best_focus"))
    with pytest.raises(ValueError, match="volume keeps every plane; it is not a reduction"):
        zstack.reduce_stack(st, ZSpec("volume"))
    with pytest.raises(ValueError, match=r"Plane 5 is not in this stack \(4 planes\)\."):
        zstack.reduce_stack(st, ZSpec("plane", plane_index=4))


@pytest.mark.parametrize("handling", ["max", "mean", "plane", "best_focus"])
def test_a_depth_one_stack_returns_its_one_plane(handling):
    plane = _stack(1)[0]
    spec = ZSpec(handling, plane_index=0 if handling == "plane" else None)
    assert np.array_equal(zstack.reduce_stack(plane, spec, focus_index=0), plane)
    assert np.array_equal(zstack.reduce_stack(plane[None], spec, focus_index=0), plane)


def _textured(seed=0) -> np.ndarray:
    """Sparse nucleus-sized blobs (sigma 3 px). The fluorescence focus score is a Laplacian of Gaussian at sigma 3
    (``zstack.FOCUS_LOG_SIGMA``), so it judges nucleus-scale structure; this fixture was pixel-scale smoothed noise,
    which that scale does not rank by blur, so it is replaced by what the score is for."""
    rng = np.random.default_rng(seed)
    points = np.zeros((96, 96))
    for _ in range(25):
        points[rng.integers(6, 90), rng.integers(6, 90)] = rng.uniform(0.5, 1.0)
    return ndimage.gaussian_filter(points, 3.0) * 1000


def test_best_focus_prefers_sharp_over_bright():
    sharp = _textured()
    blurred = ndimage.gaussian_filter(sharp, 1.0) * 4.0  # amplified x4: brighter, higher variance, out of focus
    stack = np.stack([sharp, blurred])
    assert blurred.var() > sharp.var() and blurred.max() > sharp.max()
    # The wrong rules each pick the blurred plane: raw gradient energy, Laplacian variance, brightest plane.
    raw = [float(np.mean(ndimage.sobel(p, axis=0) ** 2 + ndimage.sobel(p, axis=1) ** 2)) for p in stack]
    lap = [float(ndimage.laplace(p).var()) for p in stack]
    assert np.argmax(raw) == 1 and np.argmax(lap) == 1 and np.argmax(stack.max(axis=(1, 2))) == 1
    assert zstack.best_focus_index(stack, [0, 1]) == 0


def test_best_focus_honours_the_planes_given():
    sharp = _textured()
    stack = np.stack([ndimage.gaussian_filter(sharp, 4.0), ndimage.gaussian_filter(sharp, 2.0), sharp])
    assert zstack.best_focus_index(stack, [0, 1, 2]) == 2
    assert zstack.best_focus_index(stack, [0, 1]) == 1
    assert zstack.best_focus_index(stack, [0]) == 0


def test_best_focus_flat_planes_score_zero_and_ties_go_to_the_lowest():
    flat = np.full((16, 16), 50.0)
    assert zstack.best_focus_index(np.stack([flat, flat, flat]), [0, 1, 2]) == 0
    assert zstack.best_focus_index(np.stack([flat, flat, flat]), [2, 1]) == 1


def test_best_focus_on_a_source(tmp_path):
    sharp = _textured().astype(np.uint16)
    blurred = ndimage.gaussian_filter(sharp.astype(float), 3.0).astype(np.uint16)
    p = tmp_path / "f.tif"
    zstack.write_stack(p, np.stack([blurred, sharp, blurred]), z_step_um=None)
    with zstack.open_stack(p) as src:
        assert zstack.best_focus_index(src, [0, 1, 2]) == 1


def test_the_module_is_in_the_remote_manifest():
    from services.remote_manifest import _REQUIRED_REMOTE_FILES as REMOTE_FILES

    assert "pipeline/zstack.py" in REMOTE_FILES


def test_the_module_imports_no_scipy_at_module_scope():
    import ast
    from pathlib import Path

    from tests._repo_scan import parse_source

    tree = parse_source(Path(zstack.__file__))
    top = [n for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom))]
    names = {a.name.split(".")[0] for n in top for a in n.names} | {n.module.split(".")[0] for n in top if isinstance(n, ast.ImportFrom) and n.module}
    assert "scipy" not in names


def test_write_stack_accepts_a_buffer():
    buf = io.BytesIO()
    zstack.write_stack(buf, _stack(3), z_step_um=None)
    assert np.array_equal(zstack.read_stack(buf.getvalue()), _stack(3))


def test_a_plane_outside_the_asked_range_is_refused():
    st = _stack(11)
    spec = ZSpec("plane", plane_index=0, range_index=(2, 5))
    with pytest.raises(ValueError, match=r"^Plane 1 is not among the planes asked for \(planes 3 to 6\)\.$"):
        spec.planes(11)
    with pytest.raises(ValueError, match="not among the planes asked for"):
        zstack.reduce_stack(st, spec)
    stride = ZSpec("plane", plane_index=3, range_index=(2, 6), step_every=2)  # planes 2, 4, 6
    with pytest.raises(ValueError, match="not among the planes asked for"):
        stride.planes(11)
    assert np.array_equal(zstack.reduce_stack(st, ZSpec("plane", plane_index=4, range_index=(2, 6), step_every=2)), st[4])


def test_a_focus_plane_outside_the_asked_range_is_refused():
    st = _stack(11)
    spec = ZSpec("best_focus", range_index=(2, 5))
    with pytest.raises(ValueError, match=r"^Plane 10 is not among the planes asked for \(planes 3 to 6\)\.$"):
        zstack.reduce_stack(st, spec, focus_index=9)
    assert np.array_equal(zstack.reduce_stack(st, spec, focus_index=3), st[3])


def test_a_negative_plane_names_the_index_the_caller_gave(tmp_path):
    p = _write(tmp_path / "s.tif", 4)
    with pytest.raises(IndexError, match=r"^Plane index -1 is not in this stack \(4 planes\)\.$"):
        zstack.read_plane(p, -1)
    with pytest.raises(ValueError, match=r"^Plane index -3 is not in this stack \(4 planes\)\."):
        zstack.reduce_stack(_stack(4), ZSpec("best_focus"), focus_index=-3)


def test_read_stack_of_an_array_applies_the_colour_rule():
    colour = np.zeros((H, W, 3), np.uint8)
    with pytest.raises(zstack.ColourImageError):
        zstack.read_stack(colour)
    st = _stack(4)
    assert np.array_equal(zstack.read_stack(st), st)
    plane = st[0]
    assert np.array_equal(zstack.read_stack(plane), plane)


def test_read_stack_of_a_four_dimensional_array_is_refused_not_cut():
    h = np.zeros((2, 5, H, W), np.uint16)
    h[1] = 7
    with pytest.raises(ValueError, match=r"4 dimensions \(shape \(2, 5, 24, 32\)\)"):
        zstack.read_stack(h)
    with pytest.raises(ValueError, match="1 dimensions"):
        zstack.read_stack(np.zeros(5))


def test_best_focus_index_refuses_planes_outside_the_stack():
    st = _stack(4)
    with pytest.raises(ValueError, match=r"^Plane index -1 is not in this stack \(4 planes\)\.$"):
        zstack.best_focus_index(st, [-1])
    with pytest.raises(ValueError, match=r"^Plane 5 is not in this stack \(4 planes\)\.$"):
        zstack.best_focus_index(st, [0, 4])


def test_planes_of_the_plane_handling_is_that_plane_and_best_focus_keeps_the_range():
    assert ZSpec("plane", plane_index=4, range_index=(2, 6), step_every=2).planes(11) == [4]
    assert ZSpec("plane", plane_index=3).planes(11) == [3]
    assert ZSpec("best_focus", range_index=(2, 6), step_every=2).planes(11) == [2, 4, 6]
    assert ZSpec("max").planes(3) == [0, 1, 2]


@pytest.mark.parametrize("damaged", [b"II*\0\0\0\0\0", b"II*\0\x08\0\0\0"], ids=["no page", "cut after its header"])
def test_a_tiff_without_an_image_says_so(damaged):
    """It was reported as "list index out of range", which tells a person nothing."""
    with pytest.raises(tifffile.TiffFileError, match="holds no image: it is damaged, or was not copied whole"):
        zstack.read_plane(io.BytesIO(damaged), 0)
