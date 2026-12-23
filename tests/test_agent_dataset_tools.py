"""Every tool of the Datasets pane is offered to an AI agent, or says here why it is not; and so is every option of the
tools that are.

The pane's own registry (``datasets/tab.py::_FEATURES``) is what the rosters are held against, so a tool or an option added
later fails here until somebody decides.
"""

from __future__ import annotations

import ast
import dataclasses
from pathlib import Path

import pytest

from agent import protocol as P
from datasets import agent_change
from datasets import agent_conversion as C
from datasets.concatenate import controls as concatenate_controls
from datasets.czi_import import czi_import_compute
from datasets.czi_import.controls import build_specs as czi_specs
from datasets.import_loose.controls import build_specs as loose_specs
from datasets.merge_plates import controls as merge_controls
from datasets.nd2_import import nd2_import_compute
from datasets.nd2_import.controls import build_specs as nd2_specs
from datasets.ome_import import ome_import_compute
from datasets.ome_import.controls import build_specs as ome_specs
from datasets.subset import controls as subset_controls
from datasets.tab import _FEATURES
from datasets.validate import controls as validate_controls
from tests._repo_scan import parse_source

#: The converter of ``plan_conversion`` / ``start_conversion`` that is each tool, or the request that is.
OFFERED = {"czi_import": "czi", "nd2_import": "nd2", "ome_import": "ome_tiff", "import_loose": "loose_images",
           "validate": "validate_dataset", "concatenate": "plan_concatenate", "subset": "plan_subset",
           "merge_plates": "plan_merge_plates", "watch_folder": "plan_watch",
           # The Job Queue page: the agent's own queue, and the recipes that hold work of every other tool.
           "Automation": "list_jobs", "Sample Data": "plan_sample"}
#: Tools an agent cannot use, and why. The first word of each reason is the tracker's row that would offer it.
NOT_OFFERED: dict[str, str] = {}
#: What a tool that is offered can do and an agent cannot ask for.
PARTS_NOT_OFFERED = {
    "validate": "R9: removing the unfinished files a killed process left in the folder of raw images. The plan names them.",
    "concatenate": "Undoing an addition although its program may still be at work, and keeping one half done: the page asks the person.",
    "Automation": "The person's own queue is only read, and so are their recipes: an open window keeps both and writes them whole.",
    "Sample Data": "Deleting a sample the page made, and the check of a run against its answer key, which are the page's own buttons.",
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
    # Each planner of a new dataset is one that start_dataset_change can start; the others are Validate's other half and
    # the button Concatenate shows over an addition that a crash cut short.
    assert {c.PLAN_METHOD for c in agent_change.CHANGES.values()} == {
        how for how in requests if how.startswith("plan_")} - {"plan_watch", "plan_sample"} | {"plan_repair", "plan_undo_addition"}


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


#: What each control of the other pages is in that tool's plan request. ``None`` is a control that is no setting: opening the
#: result, which the job's answer says how to do; Concatenate's undo, which is the request plan_undo_addition; and what
#: PARTS_NOT_OFFERED and the plan's own not_offered have reasons for.
CHANGE_FIELDS = {
    "concat_dataset1": "dataset1", "concat_dataset2": "dataset2", "concat_destination": "destination", "concat_gap": "gap",
    "concat_undo_append": None, "concat_open": None,
    "subset_source": "source", "subset_schema": "filename_schema", "subset_separator": "filename_separator",
    "subset_in_place": "in_place", "subset_destination": "destination", "subset_open": None,
    "merge_dataset1": "dataset1", "merge_dataset2": "dataset2", "merge_destination": "destination",
    "merge_remap": "dataset2_first_well", "merge_remap_origin": "dataset2_first_well", "merge_open": None,
    "validate_dataset": "path", "validate_apply_repairs": "path", "validate_complete_run": None}
#: What a page holds outside its control list, as the job queue saves it: Concatenate's destination choice, the lists of what
#: Subset keeps, and the jobs a source comes from, which the queue keeps as links.
NOT_CONTROLS = {
    "plan_concatenate": {"in_place", "after_jobs"}, "plan_subset": {"after_jobs", "wells", "timepoints", "fovs", "channels", "z_plane_indices"},
    "plan_merge_plates": {"after_jobs"}, "plan_repair": set()}


@pytest.mark.parametrize("method, controls", [
    ("plan_concatenate", concatenate_controls), ("plan_subset", subset_controls), ("plan_merge_plates", merge_controls),
    ("plan_repair", validate_controls)])
def test_every_control_of_the_other_pages_is_a_field_of_the_request(method, controls):
    ids = {spec.id for spec in controls.SPECS}
    if method == "plan_repair":
        ids.add(controls.DATASET.id)
    assert ids <= set(CHANGE_FIELDS), "Make it a field of the request, or say here why it is none."
    fields = {CHANGE_FIELDS[i] for i in ids} - {None}
    assert fields | NOT_CONTROLS[method] == {f.name for f in dataclasses.fields(P.METHODS[method])}


@pytest.mark.parametrize("tool, renamed", [
    ("concatenate", {}), ("subset", {"timepoint_labels": "timepoints", "plane_indices": "z_plane_indices",
                                     "schema": "filename_schema", "separator": "filename_separator"}),
    ("merge_plates", {"remap_enabled": "dataset2_first_well", "remap_origin": "dataset2_first_well"})])
def test_everything_a_queued_job_of_the_tool_holds_can_be_asked_for(tool, renamed):
    """The keys the page saves for the job queue are all the choices the page has, whatever builds them."""
    source = Path(agent_change.__file__).parent / tool / "controller.py"
    (spec,) = [node for node in ast.walk(parse_source(source)) if isinstance(node, ast.FunctionDef) and node.name == "collect_spec"]
    (keys,) = [node.keys for node in ast.walk(spec) if isinstance(node, ast.Dict)]
    asked = {renamed.get(key.value, key.value) for key in keys}
    assert asked | {"after_jobs"} == {f.name for f in dataclasses.fields(P.METHODS[f"plan_{tool}"])}
