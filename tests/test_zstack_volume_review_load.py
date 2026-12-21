"""A whole-volume dataset the pipeline wrote, read back by the readers Review uses (audit row C7).

Every other Review test of a whole-volume dataset works on a results folder the test built by hand, so nothing held that
what the pipeline writes is what Review reads. Here the plate is rendered, run through ``process_microscopy.main`` (the real
per-group function, the end-of-run steps on, as a user's run is) and the folder it leaves is read with Review's own
readers: ``data_loading.load_well_csv`` for the table, ``viewer_state.read_pipeline_info`` for the sidecar,
``effective_mask`` for the label stack in the archive, and the functions the Property lists and the size bound read.

The plate is ``test_zstack_volume``'s (cell B five planes deep, cell A three, in a 5-plane stack) with every second plane
measured, so the stored pages are the acquisition planes 0, 2 and 4 and a page number is not a plane number.
"""

from __future__ import annotations

import logging
from types import SimpleNamespace

import numpy as np
import pytest

from review.data.data_loading import load_well_csv
from review.data.dataset_dims import dataset_is_volume
from review.data.metric_labels import listable_metric_labels
from review.domain.qc_params import size_column
from review.domain.viewer_state import read_pipeline_info
from review.domain.z_view import pipeline_info_z_rows
from tests.test_zstack_volume import _plate, _record, _run_real

# The label-stack reader belongs to the Tracking feature's mask edits, which a build can leave out.
em = pytest.importorskip("review.data.effective_mask", reason="the Tracking feature is not in this build")

#: The whole-volume run's rows are voxels of ``0.65 x 0.65 x 1.0`` um (a 0.5 um step read every second plane), so a volume
#: in um3 divided by this is a whole number of voxels.
VOXEL_UM3 = 0.65 * 0.65 * 1.0
EVERY_SECOND = ("--z_step_every", "2")
NO_Z_STEP_SENTENCE = "The 3-D watershed needs the Z step, so each plane was segmented and the planes linked into 3-D cells."


class _Capture(logging.Handler):
    def __init__(self):
        super().__init__(logging.INFO)
        self.messages: list[str] = []

    def emit(self, record):
        self.messages.append(record.getMessage())


def _load(plate):
    out = plate / "out"
    _fov, _tp, _smfish, info = read_pipeline_info(out)
    table = load_well_csv(out / "measurements_C01.csv.gz").sort_values("nucleus_id").reset_index(drop=True)
    return SimpleNamespace(out=out, info=info, table=table)


def _planes(loaded):
    """``{acquisition plane: {label id: pixels}}`` of the well's one label stack, each plane read through Review's reader."""
    archive = em.archive_path(loaded.out, "C01")
    entry = em.frame_index(archive, schema=loaded.info["schema"], sep=loaded.info["separator"])[("F001", "0h")]
    _stack, held = em.read_label_stack(archive, entry.member)
    return {p: {int(i): int((frame == i).sum()) for i in np.unique(frame) if i}
            for p in held for frame in [em.read_label_frame(archive, entry.member, plane=p)]}


@pytest.fixture(scope="module")
def runs(tmp_path_factory):
    """Four runs of the one plate, each loaded as Review loads it: linked and 3-D (Z step known, every second plane), 3-D asked
    with no Z step in the record, and a 2-D (max projection) run."""
    root = tmp_path_factory.mktemp("c7")
    made = {}
    with pytest.MonkeyPatch.context() as mp:
        for name, record, flags in (
            ("linked", _record(0.5, 0.65, 5), ("--z_volume_method", "linked", *EVERY_SECOND)),
            ("3d", _record(0.5, 0.65, 5), ("--z_volume_method", "3d", *EVERY_SECOND)),
            ("nostep", _record(None, 0.65, 5), ("--z_volume_method", "3d")),
            ("flat", _record(0.5, 0.65, 5), ("--z_handling", "max")),
        ):
            plate = _plate(root / name, record)
            capture = _Capture()
            logger = logging.getLogger()
            was = logger.level
            logger.addHandler(capture)
            logger.setLevel(logging.INFO)
            try:
                assert _run_real(mp, plate, *flags) == 0
            finally:
                logger.removeHandler(capture)
                logger.setLevel(was)
            loaded = _load(plate)
            loaded.log = capture.messages
            made[name] = loaded
    return made


def test_the_z_block_records_the_method_asked_and_no_fallback(runs):
    for name in ("linked", "3d"):
        z = runs[name].info["z"]
        assert (z["handling"], z["volume_method"], z["fallbacks"]) == ("volume", name, [])
        assert (z["plane_indices"], z["step_every"], z["z_step_um"], z["pixel_size_um"]) == ([0, 2, 4], 2, 0.5, 0.65)


def test_the_volume_columns_hold_the_voxels_the_method_found(runs):
    """B is met first (id 1) and A second. Linked, A's cell is the plane-2 disc alone (149 pixels, one plane); 3-D, the Z
    smoothing carries it onto the planes either side (109, 145, 109): 603 and 363 voxels, against 595 and 149 linked."""
    for name, voxels, extent in (("linked", [595, 149], [3, 1]), ("3d", [603, 363], [3, 3])):
        table = runs[name].table
        assert table["nucleus_id"].tolist() == [1, 2]
        assert (table["volume_um3"] / VOXEL_UM3).round().astype(int).tolist() == voxels, name
        assert table["z_extent_planes"].tolist() == extent, name


def test_every_plane_of_the_label_stack_matches_the_table(runs):
    """Read per acquisition plane (0, 2, 4), the labels carry the ids of the table's rows, and one cell's pixels over the
    planes are its row's voxels. Plane 2 is page 1 of the stack, so a reader that took the page number as the plane returns
    plane 4's labels for it: A is 145 pixels on plane 2 and 109 on plane 4."""
    expected = {
        "linked": {0: {1: 201}, 2: {1: 193, 2: 149}, 4: {1: 201}},
        "3d": {0: {1: 201, 2: 109}, 2: {1: 201, 2: 145}, 4: {1: 201, 2: 109}},
    }
    for name, want in expected.items():
        planes = _planes(runs[name])
        assert planes == want, name
        table = runs[name].table
        voxels = (table["volume_um3"] / VOXEL_UM3).round().astype(int).tolist()
        for row, cell in enumerate(table["nucleus_id"].tolist()):
            assert sum(p.get(cell, 0) for p in planes.values()) == voxels[row], (name, cell)
        assert {i for p in planes.values() for i in p} == set(table["nucleus_id"].tolist())


def test_the_two_methods_do_not_write_each_others_labels(runs):
    """The pair that must stay distinguishable (§7.4 #3): A's pixels on plane 0 are none linked and 109 in 3-D."""
    assert _planes(runs["linked"])[0].get(2, 0) == 0
    assert _planes(runs["3d"])[0][2] == 109


def test_a_volume_dataset_offers_the_volume_properties_and_a_2d_one_does_not(runs):
    """The lists read ``dataset_is_volume`` of the loaded sidecar: the 3-D spot count (a volume run's alone) is listed for a
    volume dataset and left out of the 2-D one, and the size bound judges the volume column of a volume table and the area
    of a 2-D one."""
    spots = "smFISH Spots (3-D)"
    for name, column in (("linked", "volume_um3"), ("3d", "volume_um3"), ("nostep", "volume_vox")):
        loaded = runs[name]
        ctx = SimpleNamespace(state=SimpleNamespace(dataset=SimpleNamespace(pipeline_info=loaded.info)))
        assert dataset_is_volume(ctx) is True
        assert spots in listable_metric_labels(volume=dataset_is_volume(ctx))
        assert size_column(loaded.table.columns) == column, name
    flat = runs["flat"]
    ctx = SimpleNamespace(state=SimpleNamespace(dataset=SimpleNamespace(pipeline_info=flat.info)))
    assert dataset_is_volume(ctx) is False
    assert spots not in listable_metric_labels(volume=dataset_is_volume(ctx))
    assert size_column(flat.table.columns) == "area_px"
    assert not {"volume_um3", "volume_vox"} & set(flat.table.columns)
    assert _planes_is_one_image(flat)


def _planes_is_one_image(flat) -> bool:
    archive = em.archive_path(flat.out, "C01")
    entry = em.frame_index(archive, schema=flat.info["schema"], sep=flat.info["separator"])[("F001", "0h")]
    return em.read_label_stack(archive, entry.member)[1] is None


def test_no_z_step_with_3d_asked_is_linked_and_the_record_says_so(runs):
    nostep = runs["nostep"]
    z = nostep.info["z"]
    assert (z["volume_method"], z["z_step_um"]) == ("linked", None)
    assert z["fallbacks"] == [{"option": "volume_method", "asked": "3d", "used": "linked", "reason": "no Z step"}]
    assert "volume_um3" not in nostep.table.columns
    assert (nostep.table["volume_vox"].tolist(), nostep.table["nucleus_id"].tolist()) == ([981, 447], [1, 2])
    assert NO_Z_STEP_SENTENCE in nostep.log, "the run's log says what it did instead, in the approved words"


def test_review_s_pipeline_info_says_the_run_fell_back(runs):
    nostep = runs["nostep"].info
    rows = pipeline_info_z_rows(nostep["z"], None, engine=nostep.get("segmentation_method"))
    assert ("Volume segmentation", NO_Z_STEP_SENTENCE) in rows
    assert "Volume segmentation" not in dict(pipeline_info_z_rows(runs["3d"].info["z"], None)), "a run that did not fall back says nothing"
    cellpose = dict(pipeline_info_z_rows(nostep["z"], None, engine="cellpose_cyto3"))
    assert cellpose["Volume segmentation"] == "Cellpose in 3-D needs the Z step, so each plane was segmented and stitched into 3-D cells."


def test_review_s_pipeline_info_names_a_volume_run_s_handling(runs):
    rows = dict(pipeline_info_z_rows(runs["3d"].info["z"], None))
    assert rows["Measured on"].startswith("Whole volume (3-D)")
    assert rows["Z step"] == "0.5 µm"
