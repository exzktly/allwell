"""Every tool of the Datasets pane is offered to an AI agent, or says here why it is not; and so is every option of the
tools that are.

The pane's own registry (``datasets/tab.py::_FEATURES``) is what the rosters are held against, so a tool or an option added
later fails here until somebody decides.
"""

from __future__ import annotations

import dataclasses

import pytest

from agent import protocol as P
from datasets import agent_conversion as C
from datasets.czi_import import czi_import_compute
from datasets.czi_import.controls import build_specs as czi_specs
from datasets.import_loose.controls import build_specs as loose_specs
from datasets.nd2_import import nd2_import_compute
from datasets.nd2_import.controls import build_specs as nd2_specs
from datasets.ome_import import ome_import_compute
from datasets.ome_import.controls import build_specs as ome_specs
from datasets.tab import _FEATURES

#: The converter of ``plan_conversion`` / ``start_conversion`` that is each tool, or the request that is.
OFFERED = {"czi_import": "czi", "nd2_import": "nd2", "ome_import": "ome_tiff", "import_loose": "loose_images",
           "validate": "validate_dataset"}
#: Tools an agent cannot use, and why. The first word of each reason is the tracker's row that would offer it.
NOT_OFFERED = {
    "concatenate": "AG30: writes a dataset out of others, and no request plans it yet.",
    "subset": "AG30: Subset / Split writes a dataset out of another, and no request plans it yet.",
    "merge_plates": "AG30: writes a dataset out of several, and no request plans it yet.",
    "watch_folder": "AG31: starts work by itself while nobody is there to approve it, which needs a decision of its own.",
    "Automation": "AG31: the job queue, the recipes and the runs, which hold work of every other tool.",
}
#: What a tool that is offered can do and an agent cannot ask for.
PARTS_NOT_OFFERED = {
    "validate": "AG30: Repair, which changes the dataset it is given.",
    "import_loose": "R9: grouping the images in place, which deletes the originals. The plan says so (not_offered).",
}


def _tools(features) -> set[str]:
    """Each tool by its kind, and one that has none by its name."""
    return {feature.kind or feature.name for feature in features}


def _undecided(tools: set[str]) -> set[str]:
    return tools - set(OFFERED) - set(NOT_OFFERED)


def test_every_tool_of_the_pane_is_offered_or_says_why_not():
    tools = _tools(_FEATURES)
    assert not _undecided(tools), "Offer each to the agent, or write the reason in NOT_OFFERED."
    assert set(OFFERED) | set(NOT_OFFERED) == tools, "A roster names a tool the pane no longer has."
    assert not set(OFFERED) & set(NOT_OFFERED) and set(PARTS_NOT_OFFERED) <= set(OFFERED)
    assert all(len(reason.split()) > 5 for reason in (*NOT_OFFERED.values(), *PARTS_NOT_OFFERED.values()))


def test_the_guard_sees_a_tool_that_was_added():
    first = _FEATURES[0]
    added = dataclasses.replace(first, kind="stitch")
    assert _undecided(_tools([*_FEATURES, added])) == {"stitch"}


def test_what_is_said_to_be_offered_is():
    requests = {how for how in OFFERED.values() if how not in C.CONVERTERS}
    assert set(C.CONVERTERS) == set(OFFERED.values()) - requests and requests <= set(P.METHODS)


@pytest.mark.parametrize("kind, compute", [("czi", czi_import_compute), ("nd2", nd2_import_compute),
                                           ("ome_tiff", ome_import_compute)])
def test_every_setting_a_converter_has_can_be_asked_for(kind, compute):
    settings = C.CONVERTERS[kind].SETTINGS
    assert {f.name for f in dataclasses.fields(compute.ConversionParams)} <= settings
    assert settings <= {f.name for f in dataclasses.fields(P.ConversionSettings)}


def test_every_setting_belongs_to_a_converter():
    used = set().union(*(c.SETTINGS for c in C.CONVERTERS.values())) | {"format"}
    assert used == {f.name for f in dataclasses.fields(P.ConversionSettings)}


#: What each control of the pages is in a request, by the end of its id. ``None`` is a control that is no setting:
#: *Open dataset in Analyze*, which the conversion's answer does by naming the folder to analyse, and grouping in place,
#: which PARTS_NOT_OFFERED has the reason for.
FIELDS = {
    "source": "source", "destination": "destination", "well_source": "well_source", "rows": "grid_rows",
    "cols": "grid_cols", "origin": "origin", "direction": "direction", "serpentine": "serpentine", "snake": "serpentine",
    "experiment": "experiment", "fovs": "fovs_per_well", "stride": "timepoint_stride", "z_import": "z_import",
    "z_stride": "z_plane_stride", "workers": "workers", "frame_order": "frame_order", "flip_x": "flip_x",
    "flip_y": "flip_y", "open": None, "in_place": None}


def _nothing(*_args):
    return ""


@pytest.mark.parametrize("kind, specs", [
    ("czi", czi_specs(pick_source=_nothing, source_rule=_nothing, pick_dest=_nothing, dest_rule=_nothing)),
    ("nd2", nd2_specs(pick_source=_nothing, source_rule=_nothing, pick_dest=_nothing, dest_rule=_nothing)),
    ("ome_tiff", ome_specs(pick_source=_nothing, pick_dest=_nothing, dest_rule=_nothing)),
    ("loose_images", loose_specs(destination_rule=_nothing))])
def test_every_control_of_a_converters_page_is_a_field_of_the_request(kind, specs):
    """The page's schema picker is no control of this kind: it is filename_schema and filename_separator."""
    names = {spec_id.split("_", 1)[1] for spec_id in specs}
    assert names <= set(FIELDS), "Make it a field of the request, or say here why it is none."
    fields = {FIELDS[name] for name in names} - {None}
    assert fields - {"source", "destination"} <= C.CONVERTERS[kind].SETTINGS and {"source", "destination"} <= fields
