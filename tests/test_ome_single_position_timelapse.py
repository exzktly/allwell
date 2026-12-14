"""Convert OME-TIFF reads a one-position file's ``T`` axis as time, not as fields (tracker row I14, ruling Q100).

A single-image OME file packs positions and timepoints into one ``T`` frame sequence, and the page's defaults read every
frame as a field.  For a file that images one place over time that turned 43 timepoints into 43 fields of ``t0``.  The
file has to say it is that kind: all its stage coordinates name one place, or it has none and declares
``Experiment Type="TimeLapse"``.  A file that says neither (a bare ``T`` axis) and a plate scan are read as before.
"""
from __future__ import annotations

import numpy as np
import tifffile

from datasets.ome_import.ome_import_compute import (
    ConversionParams,
    plan_conversion,
    read_layout,
    suggest_layout,
)

FRAMES = 5


def _ome_xml(frames: int, *, experiment: str = "", coords: list[tuple[float, float]] | None = None) -> str:
    experiment_xml = f'<Experiment ID="Experiment:0" Type="{experiment}"/>' if experiment else ""
    planes = "".join(
        f'<Plane TheT="{i}" TheC="0" TheZ="0"'
        + (f' PositionX="{coords[i][0]}" PositionY="{coords[i][1]}"' if coords else "") + "/>"
        for i in range(frames))
    mapping = "".join(f'<TiffData FirstT="{i}" FirstC="0" FirstZ="0" IFD="{i}" PlaneCount="1"/>' for i in range(frames))
    return (
        '<OME xmlns="http://www.openmicroscopy.org/Schemas/OME/2016-06">'
        f"{experiment_xml}"
        '<Image ID="Image:0" Name="scan"><Pixels ID="Pixels:0" DimensionOrder="XYZCT" Type="uint16" '
        f'SizeX="6" SizeY="6" SizeC="1" SizeZ="1" SizeT="{frames}">'
        '<Channel ID="Channel:0:0" Name="DAPI" SamplesPerPixel="1"/>'
        f"{planes}{mapping}</Pixels></Image></OME>")


def write_one_image(path, frames=FRAMES, *, experiment="", coords=None):
    tifffile.imwrite(str(path), np.zeros((frames, 6, 6), np.uint16),
                     description=_ome_xml(frames, experiment=experiment, coords=coords),
                     metadata=None, photometric="minisblack")
    return path


def _plate_coords(cells: int) -> list[tuple[float, float]]:
    return [(c * 9000.0, 0.0) for c in range(cells)]


def test_a_declared_timelapse_with_no_coordinates_is_one_well_in_time_order(tmp_path):
    layout = read_layout(write_one_image(tmp_path / "t.ome.tif", experiment="TimeLapse"))
    s = suggest_layout(layout)
    assert s is not None
    assert (s.rows, s.cols, s.fovs_per_well, s.frame_order, s.n_timepoints) == (1, 1, 1, "time_in_pos", FRAMES)
    # The plan this suggestion applies to: one well, one field, FRAMES timepoints (not FRAMES fields of one timepoint).
    plan = plan_conversion(layout, ConversionParams(grid_rows=1, grid_cols=1, fovs_per_well=s.fovs_per_well,
                                                    frame_order=s.frame_order))
    assert (plan.n_wells, plan.fovs_per_well, plan.n_timepoints) == (1, 1, FRAMES)


def test_every_frame_at_one_stage_place_is_one_position(tmp_path):
    layout = read_layout(write_one_image(tmp_path / "t.ome.tif", coords=[(100.0, 200.0)] * FRAMES))
    s = suggest_layout(layout)
    assert s is not None and (s.fovs_per_well, s.frame_order, s.n_timepoints) == (1, "time_in_pos", FRAMES)


def test_one_coordinate_on_one_frame_names_nothing_about_the_rest(tmp_path):
    path = tmp_path / "lone.ome.tif"
    tifffile.imwrite(str(path), np.zeros((96, 6, 6), np.uint16), metadata=None, photometric="minisblack",
                     description=_ome_xml(96).replace('<Plane TheT="0" TheC="0" TheZ="0"/>',
                                                      '<Plane TheT="0" TheC="0" TheZ="0" PositionX="1" PositionY="2"/>'))
    layout = read_layout(path)
    assert layout.stage_positions == [(1.0, 2.0)] and layout.n_frames == 96
    assert suggest_layout(layout) is None


def test_coordinates_on_only_some_frames_name_nothing_about_the_rest(tmp_path):
    # Two frames, and every frame but one, carry a coordinate at the one place: the frames without one are unplaced.
    for placed in (2, 95):
        path = tmp_path / f"part{placed}.ome.tif"
        xml = _ome_xml(96)
        for i in range(placed):
            xml = xml.replace(f'<Plane TheT="{i}" TheC="0" TheZ="0"/>',
                              f'<Plane TheT="{i}" TheC="0" TheZ="0" PositionX="1" PositionY="2"/>')
        tifffile.imwrite(str(path), np.zeros((96, 6, 6), np.uint16), metadata=None, photometric="minisblack",
                         description=xml)
        layout = read_layout(path)
        assert layout.stage_positions == [(1.0, 2.0)] * placed and layout.n_frames == 96
        assert suggest_layout(layout) is None


def test_the_suggestion_gives_the_reason_the_file_gave(tmp_path):
    coords = suggest_layout(read_layout(write_one_image(tmp_path / "c.ome.tif", coords=[(100.0, 200.0)] * FRAMES)))
    assert coords.describe() == ("one well with one field and 5 timepoint(s) in time order. The file is one image with a "
                                 "T axis and all of its 5 stage coordinates name one place, so its T axis is read as "
                                 "time rather than as fields")
    declared = suggest_layout(read_layout(write_one_image(tmp_path / "d.ome.tif", experiment="TimeLapse")))
    assert declared.describe().endswith("and it records no stage coordinates and declares a time lapse, so its T axis "
                                        "is read as time rather than as fields")


def test_a_bare_t_axis_with_no_declaration_is_still_undecided(tmp_path):
    assert suggest_layout(read_layout(write_one_image(tmp_path / "b.ome.tif"))) is None
    assert suggest_layout(read_layout(write_one_image(tmp_path / "z.ome.tif", experiment="ZStack"))) is None


def test_several_stage_positions_are_not_changed(tmp_path):
    # A declared timelapse that also has a plate's coordinates is a plate scan: the grid inference still reads it.
    layout = read_layout(write_one_image(tmp_path / "p.ome.tif", experiment="TimeLapse", coords=_plate_coords(FRAMES)))
    s = suggest_layout(layout)
    assert s is not None and not s.single_position
    assert (s.rows, s.cols, s.fovs_per_well, s.frame_order, s.n_positions) == (1, FRAMES, 1, "single", FRAMES)


def test_a_multi_image_file_is_not_changed(tmp_path):
    path = tmp_path / "m.ome.tif"
    with tifffile.TiffWriter(str(path), ome=True) as tw:
        for _ in range(2):
            tw.write(np.zeros((3, 1, 6, 6), np.uint16), metadata={"axes": "TCYX"})
    assert suggest_layout(read_layout(path)) is None


# -- the page: the suggestion is said before Convert, applied on a fresh file, and applied again when the button is pressed


def test_the_page_says_the_suggestion_and_the_button_applies_it(qapp, tmp_path):
    from datasets.ome_import.controller import OmeImportController

    path = write_one_image(tmp_path / "t.ome.tif", experiment="TimeLapse")
    page = OmeImportController().page
    page._src_field.set_path(str(path))
    page._on_source_changed()

    # Said, in the row every suggestion uses, before Convert is pressed.
    assert page._suggest_row.isVisibleTo(page) and page._suggest_btn.isVisibleTo(page)
    text = page._suggest_label.text()
    assert text == ("↳ Read from the file: one well with one field and 5 timepoint(s) in time order. The file is one image "
                    "with a T axis and it records no stage coordinates and declares a time lapse, so its T axis is read "
                    "as time rather than as fields.")
    # Applied on sight (the form held only defaults)...
    assert (page._state.fovs, page._state.frame_order, page._state.rows, page._state.cols) == ("1", "time_in_pos", "1", "1")

    # ...and pressing the button re-applies it over a form the user changed.
    page._put("fovs", "5")
    page._put("frame_order", "single")
    page._suggest_btn.click()
    assert (page._state.fovs, page._state.frame_order) == ("1", "time_in_pos")
    params = page.raw_fields().to_params()
    plan = plan_conversion(read_layout(path), params)
    assert (plan.n_wells, plan.fovs_per_well, plan.n_timepoints) == (1, 1, FRAMES)


def test_a_form_the_user_answered_is_not_overwritten_by_it(qapp, tmp_path):
    from datasets.ome_import.controller import OmeImportController

    path = write_one_image(tmp_path / "t.ome.tif", experiment="TimeLapse")
    page = OmeImportController().page
    page._put("fovs", "5")
    page._src_field.set_path(str(path))
    page._on_source_changed()
    assert page._state.fovs == "5"
    assert page._suggest_btn.isVisibleTo(page)      # still offered


def test_the_ambiguous_file_s_note_names_the_control_that_would_settle_it(qapp, tmp_path):
    from datasets.ome_import.controller import OmeImportController

    page = OmeImportController().page
    page._src_field.set_path(str(write_one_image(tmp_path / "bare.ome.tif")))
    page._on_source_changed()
    assert not page._suggest_btn.isVisibleTo(page)
    assert "records no stage coordinates" in page._suggest_label.text()
    assert page._suggest_label.text().endswith(
        'If this is one position imaged over time, set "Frame order" to "Timepoints within position" and "FOVs/well" to 1.')
