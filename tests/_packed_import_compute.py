"""What the CZI and ND2 converters' planning and resume marker share, tested once for both.

The two converters are separate copies of one design, so each needs its own run of every test. These are imported by
``tests/test_czi_import_compute.py`` and ``tests/test_nd2_import_compute.py`` and collected in each, against that
file's ``compute`` fixture (the converter's ``*_import_compute`` module) and its ``plate`` fixture (a two-well source
file named ``Plate7``, whose first well is ``C07``).
"""

from __future__ import annotations

import dataclasses


def test_the_destination_defaults_to_a_folder_beside_the_source(compute, plate):
    assert compute.default_dest(plate) == plate.parent / "Plate7"


def test_a_folder_holding_this_run_s_own_interrupted_work_is_resumable(
        compute, plate, tmp_path):
    dest = tmp_path / "dest"
    params = compute.ConversionParams()
    compute.write_run_marker(dest, plate, params)
    (dest / "in").mkdir(parents=True)
    (dest / "in" / "C07.zip").write_bytes(b"")

    state = compute.resume_state(dest, plate, params)

    assert state.resumable is True
    assert state.wells_done == 1
    assert state.mismatched is False
    assert compute.destination_problem(dest, plate, params) == ""


def test_the_worker_count_is_not_part_of_the_mapping(compute, plate, tmp_path):
    """It changes how fast the conversion goes and nothing about what it
    writes, so refusing a resume over it would refuse one that was safe."""
    assert "workers" not in compute._MAPPING_FIELDS
    dest = tmp_path / "dest"
    params = compute.ConversionParams()
    compute.write_run_marker(dest, plate, params)

    assert compute.resume_state(dest, plate,
                                dataclasses.replace(params, workers=7)).resumable


def test_a_marker_with_no_wells_behind_it_is_not_a_collision(compute, plate, tmp_path):
    """A run that failed before its first archive, or was cancelled and then
    had its settings changed. There is nothing on disk for a second mapping to
    contaminate, and the marker is a hidden file that "empty the folder" does
    not clear."""
    dest = tmp_path / "dest"
    compute.write_run_marker(dest, plate, compute.ConversionParams())
    other = compute.ConversionParams(well_source="grid", grid_rows=2, grid_cols=2)

    assert compute.resume_state(dest, plate, other) == type(
        compute.resume_state(dest, plate, other))()
    assert compute.destination_problem(dest, plate, other) == ""


def test_a_destination_holding_someone_else_s_plate_is_refused(compute, plate, tmp_path):
    dest = tmp_path / "dest"
    (dest / "in").mkdir(parents=True)
    (dest / "in" / "A01.zip").write_bytes(b"")

    assert "Already holds converted wells" in compute.destination_problem(
        dest, plate, compute.ConversionParams())


def test_a_finished_dataset_is_refused_by_its_pipeline_info(compute, plate, tmp_path):
    dest = tmp_path / "dest"
    (dest / "out").mkdir(parents=True)
    (dest / "out" / "pipeline_info.json").write_text("{}")

    assert "Already holds a finished dataset" in compute.destination_problem(
        dest, plate, compute.ConversionParams())
