"""A whole-volume group's images: ``_labels`` and ``_tophat`` as stacks of the measured planes, the overlay as a projection.

Every test names the wrong implementation it excludes (CLAUDE.md §7.8): writing every plane of the input instead of the measured
ones, writing a stack through the 2-D writer (tifffile reads a 3-plane stack as RGB), an overlay drawn from the max-projected
labels, and a mask reader that quietly returns the first plane of a stack.
"""
from __future__ import annotations

import io
import zipfile
from pathlib import Path

import imageio.v3 as iio
import numpy as np
import pytest
import tifffile
from skimage.segmentation import find_boundaries

import process_microscopy as pm
from pipeline import io as pio
from pipeline.output_images import write_processed_images
from pipeline.zstack import ZSpec, page_count, read_plane_indices, read_stack
from pipeline.zstack_volume import VolumePlan, VolumeScale

SIZE = 48
SCHEMA = ["experiment", "channel", "well", "fov", "timepoint"]


def _read_label_frame():
    """``review.data.effective_mask.read_label_frame``. The module ships with the Tracking feature (``profiles/full.toml``)
    and is deleted with it, so a build without that feature skips the reads here and keeps every other check."""
    return pytest.importorskip("review.data.effective_mask",
                               reason="the Tracking feature is not in this build").read_label_frame


def _disc(cy, cx, radius):
    yy, xx = np.mgrid[:SIZE, :SIZE]
    return (yy - cy) ** 2 + (xx - cx) ** 2 < radius ** 2


def _group(tmp_path: Path, depth: int, z_spec: ZSpec, scale=VolumeScale(1.5, 0.65, 0.65), radius=lambda k: 8,
           records: list | None = None, **options):
    """One cell lit on every plane of a *depth*-plane stack (its disc *radius* of plane ``k`` may vary, so that each stored page
    holds a different mask), run through ``process_image_group``; returns the output dir."""
    nuc = np.zeros((depth, SIZE, SIZE), np.uint16)
    gfp = np.zeros((depth, SIZE, SIZE), np.uint16)
    for k in range(depth):
        nuc[k][_disc(24, 24, radius(k))] = 500 + k
        gfp[k][_disc(24, 24, 8)] = 1000 * (k + 1)
    src, out = tmp_path / "in", tmp_path / "out"
    src.mkdir()
    out.mkdir()
    paths = []
    for token, stack in (("DAPI", nuc), ("GFP", gfp)):
        path = src / f"exp_{token}_C01_F001_0h.tif"
        tifffile.imwrite(str(path), stack, photometric="minisblack")
        paths.append(path)
    plan = VolumePlan("linked", "per_plane", scale)
    result, _quality = pm.process_image_group(
        paths[0], paths[1:], ["GFP"], out, "DAPI", False, 50, [False], [50], schema=SCHEMA, sep="_",
        segmentation_method="classical_threshold", z_spec=z_spec, volume_plan=plan, background_method="none",
        **options)
    if records is not None:
        records.extend(result)
    return out


def test_labels_and_tophat_are_written_as_minisblack_stacks_with_their_plane_indices(tmp_path):
    out = _group(tmp_path, depth=7, z_spec=ZSpec("volume", range_index=(2, 4)))
    for suffix, dtype in (("_labels", np.int32), ("_tophat", np.uint16)):
        for stem in (("DAPI",) if suffix == "_labels" else ("DAPI", "GFP")):
            path = out / f"exp_{stem}_C01_F001_0h{suffix}.tif"
            stack = read_stack(path)
            assert stack.shape == (3, SIZE, SIZE), f"{path.name}: one page per measured plane, not per input plane"
            assert stack.dtype == dtype
            assert read_plane_indices(path) == [2, 3, 4], f"{path.name} does not say which planes it holds"
    gfp = read_stack(out / "exp_GFP_C01_F001_0h_tophat.tif")
    assert gfp[:, 24, 24].tolist() == [3000, 4000, 5000], "the planes written are the measured ones, in order"
    with tifffile.TiffFile(out / "exp_DAPI_C01_F001_0h_labels.tif") as tif:
        assert tif.shaped_metadata[0]["z_step_um"] == 1.5, "the effective spacing between the planes the stack holds"
        assert tif.pages[0].photometric == tifffile.PHOTOMETRIC.MINISBLACK
    assert not list(out.glob("__aw_tmp_*")), "the atomic write left its temp file"


def test_a_subset_cut_dataset_tags_its_labels_with_the_acquisition_planes_and_reads_them_back_by_them(tmp_path):
    """A Subset-cut dataset stores acquisition planes [0, 2, 4, 6, 8] as pages 0-4. The label stack is tagged with the
    acquisition indices (what a record of original plane numbers holds), so plane 2 is stored page 1 and plane 1, which the
    acquisition never had here, is refused: a tag of the stored pages [0..4] would answer plane 1 with page 1 and plane 2
    with page 2, each a different plane from the one asked for."""
    kept = [0, 2, 4, 6, 8]
    records: list = []
    out = _group(tmp_path, depth=5, z_spec=ZSpec("volume").with_kept(kept), radius=lambda k: 6 + k, records=records)
    path = out / "exp_DAPI_C01_F001_0h_labels.tif"
    assert read_plane_indices(path) == kept
    archive = tmp_path / "C01_out.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.write(path, path.name)
    stored = read_stack(path)
    areas = [int((page > 0).sum()) for page in stored]
    assert len(set(areas)) == 5, "each stored page holds a different mask, so the page returned says which was read"
    by_acquisition_plane = sum(a * k for a, k in zip(areas, kept)) / sum(areas)
    by_stored_page = sum(a * page for page, a in enumerate(areas)) / sum(areas)
    assert [r["centroid_z_index"] for r in records] == [pytest.approx(by_acquisition_plane)], (
        f"the CSV's Z index is on the axis of the label stack's plane tag (acquisition planes), not the stored pages' "
        f"({by_stored_page:.3f})")
    read_label_frame = _read_label_frame()
    assert np.array_equal(read_label_frame(archive, path.name, plane=2), stored[1])
    assert np.array_equal(read_label_frame(archive, path.name, plane=8), stored[4])
    with pytest.raises(ValueError, match=r"holds the plane\(s\) \[0, 2, 4, 6, 8\]; plane 1 was not measured"):
        read_label_frame(archive, path.name, plane=1)


def test_a_three_plane_labels_stack_is_not_read_as_rgb(tmp_path):
    """Exactly 3 planes is where tifffile's guess goes wrong: written with no photometric it is one planar RGB page."""
    out = _group(tmp_path, depth=5, z_spec=ZSpec("volume", range_index=(1, 3)))
    path = out / "exp_DAPI_C01_F001_0h_labels.tif"
    assert page_count(path) == 3
    with tifffile.TiffFile(path) as tif:
        assert len(tif.pages) == 3 and all(len(page.shape) == 2 for page in tif.pages)
    assert read_plane_indices(path) == [1, 2, 3]


def _outline(*masks):
    return np.logical_or.reduce([find_boundaries(m, mode="outer") for m in masks])


def test_the_overlay_is_one_png_of_the_max_projection_with_every_footprint_outlined(tmp_path):
    """Cell 1 sits on planes 0-1 and cell 2 on planes 3-4 with footprints that overlap: a projection of the labels keeps one
    id per pixel, so the outline of cell 1 inside cell 2's footprint exists only if each footprint is outlined on its own."""
    a, b = _disc(20, 20, 8), _disc(20, 28, 8)
    labels = np.zeros((5, SIZE, SIZE), np.int32)
    labels[0:2][:, a] = 1
    labels[3:5][:, b] = 2
    raw = np.zeros((5, SIZE, SIZE), np.uint16)
    raw[1, 40:44, 4:8] = 100         # the brightest thing is on plane 1 ...
    raw[3, 40:44, 10:14] = 50        # ... and the next on plane 3: only a projection shows both
    out = tmp_path / "overlay.png"
    pio.save_volume_overlay(raw, labels, out)
    image = iio.imread(out)
    assert image.shape == (SIZE, SIZE, 3) and image.dtype == np.uint8
    red = (image[..., 0] == 255) & (image[..., 1] == 0) & (image[..., 2] == 0)
    assert red[20, 28], "cell 1's outline at (20, 28) lies inside cell 2's footprint and is hidden by a projection of the labels"
    assert red[20, 20], "cell 2's outline at (20, 20) lies inside cell 1's footprint"
    wrong = np.argwhere(red != _outline(a, b)).tolist()
    assert not wrong, f"the red pixels are the union of each footprint's outer boundary; these differ: {wrong[:8]}"
    assert image[41, 5, 0] == 255 and image[41, 11, 0] == 127, "grey is the maximum projection of the raw nuclear stack"
    assert image[41, 5, 1] == image[41, 5, 2] == 255 and image[41, 11, 1] == 127


def test_the_overlay_of_a_volume_group_is_written_as_the_one_png(tmp_path):
    out = _group(tmp_path, depth=5, z_spec=ZSpec("volume"))
    assert sorted(p.name for p in out.glob("*_overlay*")) == ["exp_DAPI_C01_F001_0h_overlay.png"]
    assert iio.imread(out / "exp_DAPI_C01_F001_0h_overlay.png").shape == (SIZE, SIZE, 3)


def _archive(tmp_path: Path, labels: np.ndarray, **tags) -> tuple[Path, str]:
    member = "exp_DAPI_C01_F001_0h_labels.tif"
    buf = io.BytesIO()
    if labels.ndim == 3:
        from pipeline.zstack import write_stack

        write_stack(buf, labels, z_step_um=1.0, **tags)
    else:
        tifffile.imwrite(buf, labels)
    path = tmp_path / "C01_out.zip"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr(member, buf.getvalue())
    return path, member


def test_label_frames_lists_a_stacked_member_without_opening_it(tmp_path):
    label_frames = pytest.importorskip("pipeline.track_tables",  # the tracking feature's; absent in a build without it
                                       reason="the Tracking feature is not in this build").label_frames
    path, member = _archive(tmp_path, np.zeros((3, 16, 16), np.int32), plane_indices=[2, 3, 4])
    frames = label_frames(path, schema=SCHEMA, sep="_")
    assert [(f.member, f.timepoint) for fs in frames.values() for f in fs] == [(member, "0h")]


def test_read_label_frame_refuses_a_stack_without_a_plane_and_names_it(tmp_path):
    """Returning page 0 of a stack would hand tracking a plane it did not ask for."""
    path, member = _archive(tmp_path, np.zeros((3, 16, 16), np.int32), plane_indices=[2, 3, 4])
    read_label_frame = _read_label_frame()
    with pytest.raises(ValueError) as err:
        read_label_frame(path, member)
    assert str(err.value) == f"{member} is a stack of 3 planes; this view reads one plane."


def test_read_label_frame_returns_the_stored_page_asked_for(tmp_path):
    """The planes hold 2, 3 and 4, so stored plane 3 is page 1: a reader taking the plane number as the page gets page 3
    (which does not exist) or, for plane 2, the wrong plane."""
    stack = np.stack([np.full((16, 16), v, np.int32) for v in (7, 8, 9)])
    path, member = _archive(tmp_path, stack, plane_indices=[2, 3, 4])
    read_label_frame = _read_label_frame()
    assert int(read_label_frame(path, member, plane=3)[0, 0]) == 8
    assert int(read_label_frame(path, member, plane=2)[0, 0]) == 7
    assert read_label_frame(path, member, plane=4).shape == (16, 16)


def test_read_label_frame_refuses_a_plane_that_was_not_measured(tmp_path):
    path, member = _archive(tmp_path, np.zeros((3, 16, 16), np.int32), plane_indices=[2, 3, 4])
    read_label_frame = _read_label_frame()
    with pytest.raises(ValueError, match=r"holds the plane\(s\) \[2, 3, 4\]; plane 1 was not measured"):
        read_label_frame(path, member, plane=1)


def test_read_label_frame_still_returns_a_two_d_member_as_it_was(tmp_path):
    image = np.arange(256, dtype=np.int32).reshape(16, 16)
    path, member = _archive(tmp_path, image)
    read_label_frame = _read_label_frame()
    assert np.array_equal(read_label_frame(path, member), image)


def test_two_d_outputs_are_byte_identical(tmp_path, monkeypatch):
    """A 2-D group goes through ``_safe_imwrite`` and writes the bytes it always did: the same call made with the tifffile
    arguments the writer used before this row, then compared."""
    labels = np.zeros((SIZE, SIZE), np.int32)
    labels[_disc(20, 20, 6)] = 1
    raw = np.random.default_rng(3).integers(0, 4000, (SIZE, SIZE)).astype(np.uint16)
    out, ref = tmp_path / "out", tmp_path / "ref"
    out.mkdir()
    ref.mkdir()
    seen = []
    real = pio._safe_imwrite
    monkeypatch.setattr("pipeline.output_images._safe_imwrite", lambda p, d: (seen.append(Path(p).name), real(p, d))[1])
    nuc = tmp_path / "exp_DAPI_C01_F001_0h.tif"
    write_processed_images(
        save_tophat_images=True, nuclear_path=nuc, fluor_paths=[], fluor_tokens=[], output_dir=out, nir_raw=raw,
        nir_corr=raw.astype(np.float32), fluor_tophat=[], fluor_corr=[], smfish_set=set(),
        segmentation_method="classical_threshold", nuclear_points=None, cytoplasm_tophat=None,
        cytoplasm_binary_mask=None, labels=labels, background_method="none", nuclear_token="DAPI", nuclear_ceiling=65535.0)
    assert sorted(seen) == ["exp_DAPI_C01_F001_0h_labels.tif", "exp_DAPI_C01_F001_0h_tophat.tif"], (
        "the 2-D path writes through _safe_imwrite")
    assert (out / "exp_DAPI_C01_F001_0h_overlay.png").exists()
    tifffile.imwrite(str(ref / "l.tif"), labels)
    tifffile.imwrite(str(ref / "t.tif"), raw)
    assert (out / "exp_DAPI_C01_F001_0h_labels.tif").read_bytes() == (ref / "l.tif").read_bytes()
    assert (out / "exp_DAPI_C01_F001_0h_tophat.tif").read_bytes() == (ref / "t.tif").read_bytes()
    assert read_plane_indices(out / "exp_DAPI_C01_F001_0h_labels.tif") is None


def test_a_stack_records_an_uncorrected_channel_once_not_once_per_plane(tmp_path):
    from pipeline import correction_shortfall

    def run():
        _group(tmp_path, depth=3, z_spec=ZSpec("volume"), flatfield_mode="empty_well", flatfield_models={})
        return [], {}

    assert correction_shortfall.recording(run)[1] == {
        "uncorrected": {"flatfield": ["DAPI", "GFP"], "segmentation_unflatfielded": ["DAPI"]}}
