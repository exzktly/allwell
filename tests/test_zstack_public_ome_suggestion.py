"""Convert OME-TIFF suggests time-in-position for the public ``tubhiswt-4D`` file (public-data lane, tracker row I14).

``tubhiswt_C0_TP0.ome.tif`` read alone is one image ``CTZYX`` of 2 channels, 43 timepoints and 10 planes with no stage
coordinates; its OME declares ``Experiment Type="TimeLapse"``.  At the page's defaults its 43 timepoints became 43 fields
of one timepoint; the suggestion is one well, one field and 43 timepoints in time order.
"""
from __future__ import annotations

from datasets.ome_import.ome_import_compute import ConversionParams, plan_conversion, read_layout, suggest_layout
from tests._public_data import extract, require

FILES = [f"tubhiswt-4D/tubhiswt_C{c}_TP{t}.ome.tif" for t in range(43) for c in (0, 1)]
FILES.sort(key=lambda name: name != "tubhiswt-4D/tubhiswt_C0_TP0.ome.tif")   # the file the page is handed comes first


def test_the_tubhiswt_file_is_suggested_as_one_well_in_time_order():
    # tifffile follows the OME-XML's companions, so all 86 files are extracted and the first one is what the page is given.
    first = extract(require("tubhiswt"), FILES)[0]
    layout = read_layout(first)
    assert (layout.single_image, layout.n_frames, layout.size_z, layout.stage_positions) == (True, 43, 10, [])
    s = suggest_layout(layout)
    assert s is not None
    assert (s.rows, s.cols, s.fovs_per_well, s.frame_order, s.n_timepoints) == (1, 1, 1, "time_in_pos", 43)
    plan = plan_conversion(layout, ConversionParams(grid_rows=1, grid_cols=1, fovs_per_well=s.fovs_per_well,
                                                    frame_order=s.frame_order))
    assert (plan.n_wells, plan.fovs_per_well, plan.n_timepoints) == (1, 1, 43)
