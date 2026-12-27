"""The MCP server as a client meets it: the tools, what they answer, and the process over real standard input and output.

Needs ``mcp``, which cannot be installed beside All-Well's own packages, so this file skips in the suite's environment
and in CI. Run it from the repository root in an environment made from ``requirements-agent.txt`` plus pytest::

    <agent env>/bin/python -m pytest --noconftest -p no:cacheprovider tests/test_agent_mcp_server.py

``--noconftest`` because the suite's conftest imports the application. The worker is ``tests/_fake_agent_worker.py``.
"""

from __future__ import annotations

import ast
import asyncio
import base64
import dataclasses
import json
import os
import re
import signal
import subprocess
import sys
import time
import typing
from pathlib import Path

import pytest

pytest.importorskip("mcp", reason="the MCP server's own environment only (requirements-agent.txt)")

from mcp import Client, StdioServerParameters  # noqa: E402
from mcp.server.mcpserver.exceptions import ToolError  # noqa: E402
from mcp.types import ElicitationCapability, ElicitResult, UrlElicitationCapability  # noqa: E402

from agent import protocol  # noqa: E402
from agent.mcp_server import manual, picture_view, schemas, server  # noqa: E402
from agent.mcp_server.paths import Allowed  # noqa: E402
from agent.mcp_server.schemas import (  # noqa: E402
    Approval, CellAddress, CellChannel, CellRange, ChangeApproval, ChangedCellList, ConversionSettings, GridChannel, NanowellCondition, NanowellRules, ReplaceReport,
    RunApproval, RunSettings,
)
from agent.mcp_server.questions import _ON_THE_FORM, _quoting, run_lines  # noqa: E402
from agent.mcp_server.server import (  # noqa: E402
    INSTRUCTIONS, _QuestionsAsked, approval_question, build_server, build_tools, change_question, run_question,
)
from agent.mcp_server.supervisor import Hello, Supervisor  # noqa: E402
from agent.mcp_server.tools import images, kit  # noqa: E402
from agent.protocol import METHODS  # noqa: E402
from agent.protocol import CellAddress as ProtocolCellAddress  # noqa: E402
from agent.protocol import CellChannel as ProtocolCellChannel  # noqa: E402
from agent.protocol import CellRange as ProtocolCellRange  # noqa: E402
from agent.protocol import ChangedCellList as ProtocolChangedCellList  # noqa: E402
from agent.protocol import ConversionSettings as ProtocolSettings  # noqa: E402
from agent.protocol import GridChannel as ProtocolGridChannel  # noqa: E402
from agent.protocol import NanowellCondition as ProtocolCondition  # noqa: E402
from agent.protocol import NanowellRules as ProtocolRules  # noqa: E402
from agent.protocol import RunSettings as ProtocolRunSettings  # noqa: E402
from tests._repo_scan import parse_source
from tests._agent_processes import gone  # noqa: E402

REPO = Path(__file__).resolve().parents[1]
FAKE = Path(__file__).with_name("_fake_agent_worker.py")
OFFERED = [m for m in METHODS if m != "shutdown"]
#: (destructive, idempotent) of the tools that are not read-only.
CHANGES = {"save_lab_note": (True, False), "start_conversion": (True, False), "start_run": (True, False), "start_dataset_change": (True, False), "stop_job": (False, True),
            "suspend_job": (False, True), "test_connection": (False, False), "delete_host_storage": (True, False),
            "request_node": (False, False), "release_node": (False, True),
            "move_job": (False, True), "save_recipe": (True, False), "start_recipe": (True, False), "start_watch": (True, False),
            "continue_recipe": (True, False), "start_sample": (False, False), "export_report": (True, False),
            "batch_export": (False, False), "save_groups": (True, False), "save_plot": (False, False),
            "image_movie": (False, False), "save_image": (False, False), "save_cell_list": (True, False),
            "save_cell_rules": (True, False), "save_ratios": (True, False), "save_spot_counts": (True, False), "save_triage": (True, False), "save_nanowell_settings": (True, False),
            "set_nanowell_anchor": (True, False),
            "remove_saved_plot": (True, False)}
#: What a tool keeps to itself: no argument an agent can give may stand for the person's approval.
NOT_OFFERED = {("delete_host_storage", "approved"), ("delete_host_storage", "plan_id"),
               ("request_node", "approved"), ("request_node", "plan_id"),
               ("save_spot_counts", "approved"), ("save_spot_counts", "plan_id"),
               ("start_conversion", "approved"), ("start_run", "approved"), ("export_report", "approved"),
               ("start_dataset_change", "approved"), ("start_recipe", "approved"), ("start_watch", "approved"),
               ("continue_recipe", "approved"), ("continue_recipe", "plan_id"), ("start_sample", "approved"),
               ("try_segmentation", "job_id"),
               ("image_movie", "max_px")}
#: What this server does by itself, with no counterpart in the worker: waiting would hold up every other request there.
SERVERS_OWN = {("job_status", "wait_s")}
SETTINGS = {"well_source": "grid", "grid_rows": 2, "grid_cols": 3, "origin": "B02", "direction": "col", "serpentine": False,
            "fovs_per_well": 4, "timepoint_stride": 5, "timepoint_subset": ["6h"], "z_import": "kept", "z_plane_stride": 6,
            "z_plane_indices": [7], "experiment": "e", "well_subset": ["C03"], "workers": 8, "use_folder": True,
            "format": "ome_tiff", "frame_order": "pos_in_time", "well_order": ["B02", "A01"], "flip_x": True, "flip_y": True,
            "filename_schema": "well:channel", "filename_separator": "-", "leave_out_unmatched": True}
RUN = {"sample_settings": True, "plate": "nanowell", "nanowell_format": "50um", "segmentation_channel": "PHASE", "channels": ["Cy5"],
       "segmentation_method": "cellpose_labelfree", "cytoplasm_channel": "GFP", "min_nucleus_area_px": 9,
       "nucleus_diameter_um": 7.5, "cell_diameter_px": 31.0, "cell_diameter_um": 12.5, "wells": ["B02"], "blank_wells": ["C04"],
       "z_handling": "mean", "tile_grid": "2x3", "scan_order": "top-left-row", "tile_overlap_percent": 5.0,
       "pixel_size_um": 0.5, "filename_schema": "well:channel", "filename_separator": "-",
       "other": {"analyze_z_range": [2, 4], "analyze_track_on": True, "analyze_mesh_ratio": "5.5", "analyze_workers": 2}}
CELL = {"well": "B02", "fov": "2", "timepoint_h": 48.0, "cell": 7}
IMAGES = {"wells": ["B02", "A01"], "timepoints_h": [48.0], "fovs": ["2"], "rows": ["well", "channel"], "columns": ["timepoint"],
        "columns_per_band": 3, "overlay": True, "plate": "turned", "crop": [1, 2, 30, 40], "plane": 3, "projection": "mean",
        "channels": [{"channel": "rfp", "show": "threshold", "window_low": 1.5, "window_high": 90.0, "window_per_cell": True,
                      "colors": "Cyan", "log": True, "outlines": True, "color_each_cell": True, "centre_on_no_change": True}]}
#: One value of each type a setting takes: none may arrive as another (1.0 as true, "2" as 2).
PLOT_SETTINGS = {"show": "violin", "smooth": 40, "bar_width": 0.5, "value_labels": True, "line_order_rsets": ["b", "a"],
                 "y_lim_max": {"1": "2", "2": 4}}
GROUPS = [{"name": "Drug", "wells": ["B02", "B01"]}, {"name": "Ctrl", "wells": ["A01"]}]
RULES = {"conditions": [{"field": "gate", "op": "in", "a": 1.5, "b": 2.5, "values": ["Mid"], "at": "every",
                         "at_timepoint_h": 6.5}], "match": "any", "saved": ["Responders"], "lift_base_rules": True}


def journal(tmp_path) -> list[str]:
    return (tmp_path / "journal").read_text().splitlines()


def asked(tmp_path) -> list[dict]:
    return [json.loads(line) for line in journal(tmp_path) if line.startswith("{")]


def pids(tmp_path) -> list[int]:
    return [int(line.split()[1]) for line in journal(tmp_path) if line.startswith("start ")]


def words(result) -> str:
    return "".join(getattr(block, "text", "") for block in result.content)


def talk(tmp_path, scenario, hello: str = "all", client_options: dict | None = None, **kwargs) -> None:
    """Run *scenario(client)* against the server in this process, over the fake worker."""
    (tmp_path / "data" / "plate").mkdir(parents=True, exist_ok=True)

    async def body():
        worker = Supervisor([sys.executable, str(FAKE), str(tmp_path / "journal"), hello], tmp_path / "log", **kwargs)
        try:
            server = build_server(worker, Allowed([str(tmp_path / "data")]), await worker.start())
            async with Client(server, **(client_options or {})) as client:
                await scenario(client)
        finally:
            await worker.close()

    asyncio.run(asyncio.wait_for(body(), 60))


# ── the tools ───────────────────────────────────────────────────────────────

def test_one_tool_per_method_with_the_protocols_own_params():
    """The arguments are written out in ``server.py`` for their descriptions, so this holds them to the dataclasses."""
    tools = build_tools(None, None)
    assert set(tools) == set(OFFERED)          # in any order: what a client is sent is put in the protocol's order
    for name, tool in tools.items():
        fields = {f.name: f for f in dataclasses.fields(METHODS[name]) if (name, f.name) not in NOT_OFFERED}
        shown = {k: v for k, v in tool.parameters["properties"].items() if (name, k) not in SERVERS_OWN}
        assert set(shown) == set(fields), name
        needed = {n for n, f in fields.items()
                  if f.default is dataclasses.MISSING and f.default_factory is dataclasses.MISSING}
        assert set(tool.parameters.get("required", [])) == needed, name
        for key, f in fields.items():
            assert shown[key].get("description"), f"{name}.{key} has no description"
            if key not in needed:
                default = f.default_factory() if f.default is dataclasses.MISSING else f.default
                if dataclasses.is_dataclass(default):
                    default = dataclasses.asdict(default)
                assert shown[key]["default"] == default, f"{name}.{key}"
        assert tool.parameters["additionalProperties"] is False
        hints = tool.annotations
        assert hints.read_only_hint is (name not in CHANGES), name
        assert (hints.destructive_hint, hints.idempotent_hint) == CHANGES.get(name, (False, True)), name
        assert "\n " not in tool.description, f"{name}'s description carries its source indentation"
        assert len(tool.description) > 80 and tool.output_schema["type"] == "object"


def test_a_plate_maps_proposal_and_a_before_are_the_protocols():
    for ours, theirs in ((schemas.PlateMapProposal, protocol.PlateMapProposal), (schemas.RenameGroup, protocol.RenameGroup),
                         (schemas.PlateMapVariable, protocol.PlateMapVariable), (schemas.PlateMapValue, protocol.PlateMapValue),
                         (schemas.SavedDefinitions, protocol.SavedDefinitions),
                         (schemas.ArrayPlace, protocol.ArrayPlace),
                         (schemas.SavedNanowellSettings, protocol.SavedNanowellSettings)):
        assert list(ours.model_fields) == [f.name for f in dataclasses.fields(theirs)]
        # An earlier version's "before" has no labels, and None leaves the saved ones as they are.
        optional = {name for name, f in ours.model_fields.items() if not f.is_required()} - {"well_labels"}
        assert not optional, "a part left out would be saved as its default"


@pytest.mark.parametrize("offered, protocols", [(ConversionSettings, ProtocolSettings), (RunSettings, ProtocolRunSettings)])
def test_the_settings_are_the_protocols(offered, protocols):
    ours, theirs = offered.model_fields, dataclasses.fields(protocols)
    assert list(ours) == [f.name for f in theirs]
    assert offered().model_dump() == dataclasses.asdict(protocols())
    hints = typing.get_type_hints(protocols)
    # A choice is shown to the agent as its values; the worker checks it again against its own build.
    if "other" in hints:            # any setting's value; the worker's dataclass says only that it is an object
        assert hints["other"] is dict
        hints["other"] = dict[str, schemas.SettingValue]
    hints |= {n: f.annotation for n, f in ours.items() if "Literal" in str(f.annotation) and hints[n] == (str | None)}
    assert {n: f.annotation for n, f in ours.items()} == hints and all(f.description for f in ours.values())


def test_only_what_the_worker_answers_is_offered(tmp_path):
    async def scenario(client):
        assert [t.name for t in (await client.list_tools()).tools] == ["open_dataset", "describe_dataset"]
        assert (await client.list_prompts()).prompts == []
        assert (await client.call_tool("draw_plot", {"kind": "Bar Plots", "channel": "gfp"})).is_error

    talk(tmp_path, scenario, hello="few")
    assert [r["method"] for r in asked(tmp_path)] == ["shutdown"]


CELLS = {"on_cutoffs": {"rfp": 40.0}, "spot_cutoffs": {"rfp": None}, "spot_cutoffs_3d": {"rfp": 3.0},
         "inclusion_floors": {"gfp": 5.5}, "gates_to_count": [], "gates_to_be_on": ["Both"], "fields": ["3"],
         "gates_to_draw": [{"name": "Mine", "x": "gfp", "y": "rfp", "x_min": 1.5, "x_max": 2.5, "y_min": 3.5, "y_max": 4.5,
                            "x_property": "Max Intensity", "y_property": "Mean Intensity"}],
         "quality": {"qc_enabled": True, "qc_min_area": 80.5, "size_class_1_label": "T", "qc_max_area": None}}


def test_every_argument_reaches_the_worker(tmp_path):
    """Each set away from its default, so one that is dropped or crossed with another shows."""
    calls = {
        "open_dataset": {"path": str(tmp_path / "data" / "plate")},
        "describe_dataset": {},
        "plate_briefing": {"path": str(tmp_path / "data" / "plate")},
        "explain_value": {"well": "B02", "channel": "gfp", "timepoint_h": 48.0, "statistic": "median", "compare_with": ["A01"],
                          "settings": {"property": "Median Intensity"}, "cells": CELLS, "picture": False},
        "show_pictures": {"files": ["/p/a.png"], "captions": ["A"], "title": "T"},
        "lab_notes": {"topic": "channels"},
        "save_lab_note": {"note": "Cy5 is the dead stain.", "topic": "channels", "replaces": "n2", "remove": "n1"},
        "validate_dataset": {"path": str(tmp_path / "data" / "plate")},
        "run_errors": {"path": str(tmp_path / "data" / "plate"), "limit": 7},
        "inspect_input": {"path": str(tmp_path / "data")},
        "draw_plot": {"kind": "Scatter Plot", "channel": "gfp", "groups": GROUPS, "timepoints_h": [48.0, 6.5],
                      "replicate_unit": "field", "channel_y": "rfp", "variable": "Dose", "dpi": 120, "timepoint_h": None,
                      "settings": PLOT_SETTINGS, "cells": CELLS},
        "draw_multivariate": {"features": ["Shape", "rfp"], "groups": GROUPS, "view": "Dimension reduction", "timepoint_h": 6.5, "all_timepoints": True,
                              "settings": {"color_by": "well"}, "cells": CELLS, "dpi": 120},
        "draw_spatial": {"groups": GROUPS, "view": "Cell map", "timepoint_h": 6.5, "metric": "rfp", "settings": {"eps": 30},
                         "cells": CELLS, "dpi": 120},
        "list_settings": {"kind": "Line Graphs", "group": "Axes", "channel": "rfp", "settings": PLOT_SETTINGS},
        "compare_groups": {"groups": GROUPS, "channel": "rfp", "timepoint_h": 6.5, "test": "Mann-Whitney U",
                           "replicate_unit": "field", "statistic": "fraction_on",
                           "settings": {"control": "a"}, "cells": CELLS},
        "suggest_cutoff": {"channel": "rfp", "positive_well": "B02", "negative_well": "C04", "timepoint_h": 48.0, "value_min": 1.5,
                           "value_max": 90.0, "specificity_weight": 4.0, "max_points": 500, "control": "a",
                           "control_operator": "subtract", "baseline_h": 6.5, "baseline_first": True,
                           "baseline_operator": "subtract", "order": "t0_first"},
        "field_image": {"well": "B02", "fov": "3", "timepoint_h": 48.0, "channel": "rfp", "outlines": False,
                        "max_px": 333, "stage": "raw", "window_low": 1.5, "window_high": 90.0, "plane": 3,
                        "projection": "mean"},
        "smfish_image": {"well": "B02", "fov": "3", "timepoint_h": 48.0, "channel": "rfp", "threshold": 20.5, "show": "cdf",
                         "overlays": False, "window_low": 1.5, "window_high": 90.0, "plane": 3, "projection": "mean",
                         "crop": [1, 2, 30, 40], "dpi": 133},
        "volume_image": {"well": "B02", "fov": "3", "timepoint_h": 48.0, "channel": "rfp", "show": "masks", "stretch": 4,
                         "azimuth": -75.5, "elevation": 12.5, "window_low": 1.5, "window_high": 90.0},
        "image_grid": {**IMAGES, "max_px": 444, "settings": {"label_mode": "identity", "cell_pad": 2.5}},
        "image_movie": {**IMAGES, "destination": str(tmp_path / "data" / "film.gif"), "settings": {"image_table_movie_fps": 8}},
        "cell_images": {
            "channels": [{"channel": "rfp", "show": "corrected", "window_low": 1.0, "window_high": 7.0, "colors": "Red"}],
            "wells": ["B02"], "timepoints_h": [48.0], "fovs": ["2"], "where": [{"property": "rfp", "low": 1.5, "high": None}],
            "sort_by": "area", "highest_first": False, "counted_only": True, "cells": [CELL], "saved_list": "mine",
            "follow": {**CELL, "cell": 8}, "values": ["shape"], "count": 7, "skip": 3, "outlines": False,
            "tile_shows": "planes", "max_px": 555},
        "read_cells": {"wells": ["B02"], "timepoints_h": [48.0], "fovs": ["2"], "where": [{"property": "rfp", "low": 1.5, "high": None}],
                       "columns": ["area_px"], "sort_by": "area_px", "highest_first": False, "counted_only": True, "count": 7, "skip": 3},
        "cell_lists": {"name": "mine", "count": 9, "skip": 4},
        "save_cell_list": {
            "name": "mine", "add": [CELL], "remove": [{**CELL, "cell": 8}], "note": "bright",
            "restore": {"dataset": "/d", "name": "mine", "place": 1, "saved": {"name": "mine", "a later key": [1]},
                        "cells_left": 4, "put_back": [["B02", "1", "24.0", "7"]], "take_out": []}},
        "try_segmentation": {"well": "B02", "fov": "3", "timepoint_h": 48.0, "channel": "rfp", "image": str(tmp_path / "data" / "one.tif"),
                             "method": "cellpose", "settings": {"seg_prob": 0.3, "binary": True}, "max_px": 333},
        "draw_nanowells": {"groups": GROUPS, "metric": "signal", "channel": "rfp", "timepoint_h": 48.0,
                           "first_timepoint_h": 6.5, "axis": "time", "style": "violin", "responding_above": 2.5,
                           "rules": RULES, "dpi": 120, "settings": {"moving": 3, "excluded_wells": ["A02"]}},
        "draw_tracks": {"view": "lineage", "groups": GROUPS, "channel": "rfp", "metric": "mean_intensity",
                        "track": {"well": "B02", "track_id": 7}, "dpi": 120, "settings": {"min_steps": 3}, "cells": CELLS},
        "list_tracks": {"groups": GROUPS, "track": {"well": "B02", "track_id": 7}, "channel": "rfp", "metric": "mean_intensity",
                        "sort_by": "Speed (px/h)", "descending": True, "first_row": 51, "rows": 20,
                        "settings": {"table_fate": "divided"}, "cells": CELLS},
        "track_images": {"track": {"well": "B02", "track_id": 7}, "channel": "rfp", "timepoints_h": [48.0, 6.5],
                         "stage": "corrected", "window_low": 1.5, "window_high": 90.0, "plane": 3, "projection": "mean", "panel_px": 333},
        "test_nanowells": {"groups": GROUPS, "control": GROUPS[1]["name"], "metric": "signal", "channel": "rfp",
                           "timepoint_h": 48.0, "first_timepoint_h": 6.5, "direction": "lower", "stratify_by": "Patient",
                           "rules": RULES, "dpi": 120, "test": "dunnett", "compare": "wells", "settings": {"cohort": True}},
        "nanowell_image": {"nanowells": [{"well": "B02", "q": 3, "r": -5}, {"well": "A01", "q": 0, "r": 7}],
                           "channel": "phase", "timepoints_h": [48.0, 6.5], "marks": False, "panel_px": 333,
                           "window_low": 1.5, "window_high": 90.0, "first_timepoint_h": 6.5, "rules": RULES,
                           "saved_window": True, "more_channels": ["rfp"], "plane": 3, "projection": "mean", "values": True,
                           "size_classes": True, "columns": 4},
        "nanowell_view": {"view": "gallery", "metric": "signal", "well": "A01", "groups": GROUPS, "channel": "rfp",
                          "timepoint_h": 48.0, "first_timepoint_h": 6.5, "image_channel": "rfp", "timepoints_h": [6.5],
                          "value_low": 1.5, "value_high": 2.5, "page": 2, "center_on": {"q": 3, "r": -5}, "plane": 3,
                          "projection": "mean", "window_low": 1.5, "window_high": 90.0, "saved_window": True, "rules": RULES,
                          "dpi": 120, "settings": {"popout_layout": "hex"}},
        "nanowell_test_design": {"control_wells": 4, "treatment_wells": [3, 2]},
        "list_files": {"path": str(tmp_path / "data" / "plate"), "pattern": "*.tif"},
        "edit_image": {"panels": [{"file": str(tmp_path / "data" / "plate"), "member": "a.tif", "page": 2, "well": "B02", "timepoint_h": 48.0,
                                   "fov": "3", "channel": "rfp", "stage": "corrected", "plane": 4, "montage": True, "unit": "um",
                                   "region": [1.5, 2.5, 30.0, 40.0], "window_low": 1.5, "window_high": 90.0, "gamma": 0.5, "smooth_px": 1.5,
                                   "invert": True, "color": "red", "title": "Before", "marks": [
                                       {"kind": "arrow", "x": 1.5, "y": 2.5, "x2": 3.5, "y2": 4.5, "radius": 5.5, "at": "n41", "label": "here",
                                        "color": "cyan"}]}],
                       "columns": 2, "max_px": 700},
        "save_image": {"panels": [{"file": str(tmp_path / "data" / "plate"), "member": "a.tif", "page": 2, "well": "B02", "timepoint_h": 48.0,
                                   "fov": "3", "channel": "rfp", "stage": "corrected", "plane": 4, "montage": True, "unit": "um",
                                   "region": [1.5, 2.5, 30.0, 40.0], "window_low": 1.5, "window_high": 90.0, "gamma": 0.5, "smooth_px": 1.5,
                                   "invert": True, "color": "red", "title": "Before", "marks": [
                                       {"kind": "arrow", "x": 1.5, "y": 2.5, "x2": 3.5, "y2": 4.5, "radius": 5.5, "at": "n41", "label": "here",
                                        "color": "cyan"}]}],
                       "columns": 2, "destination": str(tmp_path / "data" / "made.png")},
        "qc_triage": {"wells": ["B02"]},
        "run_record": {"parameters": ["qc_options"]},
        "nanowell_fiducials": {"wells": ["B02"]},
        "nanowell_problems": {"wells": ["B02"], "problems": ["contradicted"]},
        "nanowell_anchor_view": {"well": "B02", "timepoint_h": 48.0, "across": 5.5, "center_on": "n41", "center_x_um": 1.5,
                                 "center_y_um": 2.5, "names": True, "picture_from": "tiles"},
        "list_conversion_settings": {"source": str(tmp_path / "data" / "plate"), "settings": SETTINGS},
        "plan_conversion": {"source": str(tmp_path / "data" / "plate"), "destination": str(tmp_path / "data" / "new"),
                            "settings": SETTINGS},
        "start_conversion": {"source": str(tmp_path / "data" / "plate"), "destination": str(tmp_path / "data" / "new"),
                             "plan_id": "b0bc", "settings": SETTINGS},
        "plan_concatenate": {"dataset1": str(tmp_path / "data" / "plate"), "dataset2": str(tmp_path / "data" / "later"),
                             "destination": str(tmp_path / "data" / "new"), "gap": "6h", "in_place": True,
                             "after_jobs": [str(tmp_path / "data" / "one")]},
        "plan_subset": {"source": str(tmp_path / "data" / "plate"), "destination": str(tmp_path / "data" / "new"),
                        "wells": ["A01"], "timepoints": ["6h"], "fovs": ["f2"], "channels": ["GFP"], "z_plane_indices": [3],
                        "filename_schema": "well:fov", "filename_separator": "-", "in_place": True, "after_jobs": []},
        "plan_merge_plates": {"dataset1": str(tmp_path / "data" / "plate"), "dataset2": str(tmp_path / "data" / "later"),
                              "destination": str(tmp_path / "data" / "new"), "dataset2_first_well": "E05", "after_jobs": []},
        "plan_repair": {"path": str(tmp_path / "data" / "plate")},
        "plan_undo_addition": {"path": str(tmp_path / "data" / "plate")},
        "start_dataset_change": {"plan_id": "9f3c"},
        "list_run_targets": {},
        "list_run_settings": {"path": str(tmp_path / "data" / "plate"), "after_job": None, "settings": RUN, "run_on": "hpc",
                              "replace": True, "group": "Z stack"},
        "plan_run": {"path": str(tmp_path / "data" / "plate"), "after_job": None, "settings": RUN, "run_on": "hpc",
                     "replace": True, "rerun_for_anchors": True, "keep_node": False},
        "start_run": {"plan_id": "7c1e", "path": str(tmp_path / "data" / "plate"), "after_job": None, "settings": RUN,
                      "run_on": "hpc", "replace": True, "rerun_for_anchors": True, "keep_node": False},
        "job_status": {"job_id": str(tmp_path / "data" / "one"), "show_window": True},
        "stop_job": {"job_id": str(tmp_path / "data" / "one"), "force": True},
        "suspend_job": {"job_id": str(tmp_path / "data" / "one")},
        "plan_resume": {"path": str(tmp_path / "data" / "plate")},
        "test_connection": {"run_on": "hpc", "test": "node"},
        "list_host_storage": {"run_on": "hpc"},
        "delete_host_storage": {"run_on": "hpc", "folders": ["runs/run-0123456789abcdef"]},
        "node_status": {"run_on": "hpc"},
        "request_node": {"run_on": "hpc"},
        "release_node": {"job_id": str(tmp_path / "data" / "one")},
        "list_jobs": {},
        "move_job": {"job_id": str(tmp_path / "data" / "one"), "before": str(tmp_path / "data" / "two")},
        "list_recipes": {},
        "read_recipe": {"name": "mine"},
        "save_recipe": {"name": "mine", "job_id": str(tmp_path / "data" / "one")},
        "plan_recipe": {"name": "mine", "source": str(tmp_path / "data" / "plate")},
        "start_recipe": {"plan_id": str(tmp_path / "data" / "plate")},
        "continue_recipe": {"run_id": str(tmp_path / "data" / "plate")},
        "plan_watch": {"folder": str(tmp_path / "data" / "inbox"), "recipe": None, "destination": str(tmp_path / "data" / "new"),
                       "convert": SETTINGS, "analyse": RUN, "run_on": "hpc", "quiet_minutes": 7.5, "require_change": False,
                       "give_up_hours": 9.0},
        "start_watch": {"plan_id": str(tmp_path / "data" / "inbox")},
        "list_samples": {},
        "plan_sample": {"sample": "cho", "destination": str(tmp_path / "data" / "new" / "cho")},
        "start_sample": {"plan_id": str(tmp_path / "data" / "new" / "cho")},
        "read_plate_map": {"path": str(tmp_path / "data" / "map.xlsx"), "sheet": "Dose", "leave_out": ["Replicate"],
                           "decimal_mark": ",", "rename": [{"name": "Plate 1", "new_name": "Treatment"}],
                           "blanks_in_groups": True},
        "export_report": {"destination": str(tmp_path / "data" / "earlier.pdf"), "plots": ["p2", "p1"], "title": "Mine",
                          "replace": True},
        "batch_export": {"destination": str(tmp_path / "data" / "figures"), "kinds": ["Scatter Plot (cells)", "Bar Plots"],
                         "channels": ["gfp", "phase"], "channel_y": "rfp", "groups": GROUPS,
                         "figures": [{"name": "Both", "groups": ["Ctrl", "Drug"]}], "timepoints_h": [48.0, 6.5],
                         "replicate_unit": "field", "settings": {"fmt": "pdf"}, "cells": CELLS, "variable": "Dose",
                         "rules": RULES, "deck": True, "saved_plots": True},
        "save_groups": {
            "add": GROUPS, "replace": [{"name": "Old", "wells": ["C01"]}], "remove": ["Gone"],
            "rename": [{"name": "a", "new_name": "b"}], "remove_variables": ["Dose"],
            "set_variables": [{"name": "Line", "kind": "text", "unit": "x", "values": [{"label": "HeLa", "wells": ["A01"]},
                                                                                    {"label": None, "wells": ["A02"]}]}],
            "groups_from_variables": ["Line"], "set_labels": {"A01": "WT"},
            "plate_map": {"variables": [{"name": "Dose", "kind": "number", "unit": "nM", "values": [
                {"label": "10", "number": 10.0, "wells": ["A01"]}, {"label": "DMSO", "number": None, "wells": ["A02"]}]}],
                "groups": GROUPS},
            "restore": {"dataset": "/d", "groups": [{"id": "ab", "a key of a later version": [1.0]}],
                        "current_group_id": "ab", "variables": None, "well_labels": {"A01": "x"}}},
        "save_cell_rules": {
            "cells": CELLS, "add_gates": [{"name": "Both", "x": "gfp", "y": "rfp", "x_min": 1.0, "x_max": 2.0, "y_min": 3.0,
                                           "y_max": 4.0, "x_property": "Max Intensity", "y_property": "Median Intensity"}],
            "change_gates": [{"name": "Old", "new_name": "New", "x_min": 5.0, "x_max": 6.0, "y_min": 7.0, "y_max": 8.0}],
            "remove_gates": ["Gone"],
            "restore": {"dataset": "/d", "gating": {"thresh_frac_on": {"gfp": 60.0}}, "quality": None}},
        "save_ratios": {
            "add": [{"name": "G/R", "numerator": "gfp", "denominator": "rfp", "numerator_metric": "max_intensity",
                     "denominator_metric": "total_intensity", "epsilon": 1.0}],
            "change": [{"name": "Old", "new_name": "New", "numerator": "rfp", "denominator": "gfp",
                        "numerator_metric": "total_intensity", "denominator_metric": "max_intensity", "epsilon": 2.0}],
            "remove": ["Gone"], "restore": {"dataset": "/d", "ratios": [{"name": "G/R", "a key of a later version": [1.0]}]}},
        "save_spot_counts": {"channel": "rfp", "threshold": 20.5},
        "save_triage": {"accept": ["a|B02|||"], "leave_out": ["b|B02|1|0h|"], "reopen": ["c|C04|||"], "reason": "blurred",
                        "restore": {"dataset": "/d", "excluded_fields": [{"well": "B02", "a later key": 1}],
                                    "accepted": {"k": {"state": "accepted"}}}},
        "save_nanowell_settings": {"kind": "Nanowell array", "settings": {"layer_cells": True},
                                   "restore": {"dataset": "/d", "settings": {"metric": "n", "layers": {"cells": False}}}},
        "set_nanowell_anchor": {
            "well": "B02", "timepoint_h": 48.0, "name": "n41", "x_um": 1.5, "y_um": 2.5, "clear": True, "replace_the_persons": True,
            "restore": {"dataset": "/d", "well": "B02", "timepoint": "48h", "x_um": 1.0, "y_um": 2.0, "set_by": "person"}},
        "save_plot": {"figure_id": "fig-1", "title": "Dose of drug"},
        "remove_saved_plot": {"plot_id": "p7"},
    }
    (tmp_path / "data" / "later").mkdir(parents=True, exist_ok=True)
    (tmp_path / "data" / "map.xlsx").write_bytes(b"PK")
    (tmp_path / "data" / "one.tif").write_bytes(b"II")
    assert list(calls) == OFFERED

    async def scenario(client):
        for name, arguments in calls.items():
            result = await client.call_tool(name, arguments)
            assert not result.is_error, words(result)

    talk(tmp_path, scenario, client_options={"elicitation_callback": _person()})
    got = [(r["method"], r["params"]) for r in asked(tmp_path)][:-1]
    # A start is checked before the person is asked, and a job is looked at before it is stopped.
    for method in ("start_conversion", "start_run", "export_report", "start_dataset_change", "start_recipe", "continue_recipe",
                   "start_watch", "start_sample", "request_node", "delete_host_storage", "save_spot_counts"):
        approved = [p.pop("approved") if "approved" in p else False for m, p in got if m == method]
        assert approved == [False] * (len(approved) - 1) + [True] and len(approved) >= 2, method
    # Which plan the approval is for is the server's to say: the one whose form the person saw.
    assert [p.pop("plan_id", None) for m, p in got if m == "continue_recipe"][-1] == _change("cut")["plan_id"]
    assert [p.pop("plan_id", None) for m, p in got if m == "request_node"][-1] == _asked_node()["plan_id"]
    assert [p.pop("plan_id", None) for m, p in got if m == "delete_host_storage"][-1] == _asked_storage()["plan_id"]
    assert [p.pop("plan_id", None) for m, p in got if m == "save_spot_counts"][-1] == _asked_counts()["plan_id"]
    # A job is looked at before work follows it, changes it or shows it: that it is of an allowed folder.
    got = [c for c in got if c[0] != "job_status" or "show_window" in c[1]]
    assert [c for i, c in enumerate(got) if i == 0 or c != got[i - 1]] == list(calls.items())


def test_a_batch_goes_into_an_allowed_folder_or_into_saved_plots_alone(tmp_path):
    (tmp_path / "data").mkdir()
    (tmp_path / "secret").mkdir()
    (tmp_path / "data" / "link").symlink_to(tmp_path / "secret")

    async def scenario(client):
        for given in (tmp_path / "secret" / "figs", tmp_path / "data" / "link" / "figs"):
            result = await client.call_tool("batch_export", {"kinds": ["Bar Plots"], "destination": str(given)})
            assert result.is_error and f"{given} is outside the folders" in words(result)
        assert not (await client.call_tool("batch_export", {"kinds": ["Bar Plots"], "saved_plots": True})).is_error

    talk(tmp_path, scenario)
    (sent,) = [r["params"] for r in asked(tmp_path) if r["method"] == "batch_export"]
    assert (sent["destination"], sent["saved_plots"], sent["deck"], sent["rules"], sent["cells"]) == (None, True, False, None, None)


def test_an_argument_the_tool_does_not_have_is_refused(tmp_path):
    """The SDK alone drops it and answers with the default: here, every timepoint instead of the one asked for."""
    async def scenario(client):
        flat = await client.call_tool("draw_plot", {"kind": "Bar Plots", "channel": "gfp", "timepoint": 48})
        assert flat.is_error and "timepoint" in words(flat)
        nested = await client.call_tool("draw_plot", {"kind": "Bar Plots", "channel": "gfp",
                                                      "groups": [{"name": "a", "wells": ["A01"], "colour": "red"}]})
        assert nested.is_error and "colour" in words(nested)

    talk(tmp_path, scenario)
    assert [r["method"] for r in asked(tmp_path)] == ["shutdown"]


def test_one_timepoint_goes_by_the_name_it_has_elsewhere(tmp_path):
    async def scenario(client):
        assert not (await client.call_tool("draw_plot", {"kind": "Bar Plots", "channel": "gfp", "timepoint_h": 48})).is_error

    talk(tmp_path, scenario)
    assert (asked(tmp_path)[0]["params"]["timepoint_h"], asked(tmp_path)[0]["params"]["timepoints_h"]) == (48.0, [])


def test_a_nanowell_test_without_its_control_or_direction_reaches_the_worker_without_them(tmp_path):
    """Which has the page's for each, or refuses: the server fills in nothing."""
    async def scenario(client):
        await client.call_tool("test_nanowells", {"groups": GROUPS, "metric": "n"})

    talk(tmp_path, scenario)
    sent = asked(tmp_path)[0]["params"]
    assert (sent["test"], sent["control"], sent["direction"], sent["compare"]) == (None, None, None, None)


def test_only_what_changes_nothing_is_asked_again_of_a_new_worker(tmp_path):
    """Both requests reach a worker that is just stopping."""
    async def scenario(client):
        drawn = await client.call_tool("draw_plot", {"kind": "Bar Plots", "channel": "die-once"})
        assert not drawn.is_error and drawn.structured_content["server_notices"] == [
            "All-Well was started again, because it stopped (exit code 3) during draw_plot."]

    talk(tmp_path, scenario)
    assert [r["method"] for r in asked(tmp_path)] == ["draw_plot", "draw_plot", "shutdown"] and len(pids(tmp_path)) == 2


def test_what_writes_is_never_asked_again(tmp_path):
    made = []

    class _Watched(Supervisor):
        async def call(self, method, params, *, again=False):
            made.append((method, again))
            return await super().call(method, params, again=again)

    async def body():
        worker = _Watched([sys.executable, str(FAKE), str(tmp_path / "journal"), "all"], tmp_path / "log")
        (tmp_path / "data" / "plate").mkdir(parents=True)
        try:
            server = build_server(worker, Allowed([str(tmp_path / "data")]), await worker.start())
            async with Client(server, elicitation_callback=_person()) as client:
                await client.call_tool("start_conversion", _start_args(tmp_path))
                await client.call_tool("start_run", _run_args(tmp_path))
                await client.call_tool("stop_job", {"job_id": str(tmp_path / "data" / "one")})
                await client.call_tool("save_plot", {"figure_id": "f", "title": "t"})
        finally:
            await worker.close()

    asyncio.run(asyncio.wait_for(body(), 60))
    assert {m for m, again in made if again} == {"job_status"} and {m for m, _ in made} == {
        "start_conversion", "start_run", "job_status", "stop_job", "save_plot"}


def test_a_picture_comes_with_its_values(tmp_path):
    async def scenario(client):
        for name, arguments in (("draw_plot", {"kind": "Bar Plots", "channel": "big"}),
                                ("field_image", {"well": "A01", "fov": "1", "timepoint_h": 0, "channel": "gfp"})):
            result = await client.call_tool(name, arguments)
            image, text = result.content
            assert result.structured_content == json.loads(text.text)
            assert result.structured_content["drawn"]["undefined"] is None
            assert result.structured_content["extra"] == ["kept"], "a field this server does not know was dropped"
            assert "png" not in result.structured_content
            assert (image.type, image.mime_type) == ("image", "image/png")
            assert base64.b64decode(image.data).startswith(b"\x89PNG")
            assert len(image.data) == (320_000 if name == "draw_plot" else 16)

    talk(tmp_path, scenario)


def test_a_test_in_several_pictures_brings_them_all_in_order(tmp_path):
    async def scenario(client):
        result = await client.call_tool("test_nanowells", {"groups": GROUPS, "control": "a", "metric": "n",
                                                             "direction": "lower"})
        *images, text = result.content
        assert "more_png" not in result.structured_content and "png" not in text.text
        assert [base64.b64decode(image.data)[-1:] for image in images] == [b"\n", b"1", b"2"]

    talk(tmp_path, scenario)


def test_what_a_tool_takes_in_parts_is_the_protocols():
    for ours, theirs in ((GridChannel, ProtocolGridChannel), (CellChannel, ProtocolCellChannel), (CellRange, ProtocolCellRange),
                         (CellAddress, ProtocolCellAddress), (ChangedCellList, ProtocolChangedCellList),
                         (NanowellRules, ProtocolRules), (NanowellCondition, ProtocolCondition)):
        assert list(ours.model_fields) == [f.name for f in dataclasses.fields(theirs)]
    condition = {"field": "ring", "op": "le"}
    assert NanowellCondition(**condition).model_dump() == dataclasses.asdict(ProtocolCondition(**condition))


def test_an_answer_without_its_picture_is_an_error(tmp_path):
    async def scenario(client):
        result = await client.call_tool("draw_plot", {"kind": "Bar Plots", "channel": "no-picture"})
        assert result.is_error and "draw_plot is missing its picture" in words(result)

    talk(tmp_path, scenario)


def test_a_refusal_reaches_the_model_with_what_is_available(tmp_path):
    async def scenario(client):
        result = await client.call_tool("draw_plot", {"kind": "Bar Plots", "channel": "refuse"})
        assert result.is_error
        assert words(result) == "Error executing tool draw_plot: Unknown channel 'refuse'. Available: gfp, rfp."

    talk(tmp_path, scenario)


@pytest.mark.parametrize("tool", ["open_dataset", "validate_dataset", "run_errors", "inspect_input", "read_plate_map"])
def test_a_folder_that_is_not_allowed_never_reaches_the_worker(tmp_path, tool):
    (tmp_path / "data").mkdir()
    (tmp_path / "secret").mkdir()
    (tmp_path / "data" / "link").symlink_to(tmp_path / "secret")

    async def scenario(client):
        for given in (tmp_path / "secret", tmp_path / "data" / "link"):
            result = await client.call_tool(tool, {"path": str(given)})
            assert result.is_error and f"{given} is outside the folders" in words(result)

    talk(tmp_path, scenario)
    assert [r["method"] for r in asked(tmp_path)] == ["shutdown"]


@pytest.mark.parametrize("link", ["in", "out", None])
def test_what_is_known_of_a_raw_folder_is_withheld_when_its_images_or_results_lie_elsewhere(tmp_path, link):
    plate = tmp_path / "data" / "plate"
    (tmp_path / "secret").mkdir()
    for name in ("in", "out"):
        (plate / name).mkdir(parents=True) if name != link else None
    if link:
        plate.mkdir(parents=True, exist_ok=True)
        (plate / link).symlink_to(tmp_path / "secret")

    async def scenario(client):
        result = await client.call_tool("inspect_input", {"path": str(plate)})
        assert result.is_error is bool(link)
        assert "is outside the folders" in words(result) if link else result.structured_content["dataset"]

    talk(tmp_path, scenario)


def test_a_restart_is_said_on_the_answer_and_on_an_error(tmp_path):
    plate = tmp_path / "data" / "plate"

    async def scenario(client):
        await client.call_tool("open_dataset", {"path": str(plate)})
        for after in ("gfp", "refuse"):
            broken = await client.call_tool("draw_plot", {"kind": "Bar Plots", "channel": "die"})
            assert broken.is_error and "stopped (exit code 3)" in words(broken)
            result = await client.call_tool("draw_plot", {"kind": "Bar Plots", "channel": after})
            assert result.is_error is (after == "refuse")
            assert f"{plate} was reopened after that restart." in words(result)
            if after == "gfp":
                assert len(result.structured_content["server_notices"]) == 2
        plain = await client.call_tool("describe_dataset", {})
        assert "server_notices" not in plain.structured_content

    talk(tmp_path, scenario)


def test_a_client_that_gives_up_does_not_pass_its_answer_on(tmp_path):
    async def scenario(client):
        call = asyncio.create_task(client.call_tool("draw_plot", {"kind": "Bar Plots", "channel": "slow"}))
        await asyncio.sleep(0.4)
        call.cancel()
        with pytest.raises(asyncio.CancelledError):
            await call
        after = await client.call_tool("describe_dataset", {})
        assert after.structured_content == {"open": None, "answered": 2, "undefined": None}

    talk(tmp_path, scenario)
    assert len(pids(tmp_path)) == 1


# ── a conversion, and the person's approval ─────────────────────────────────

def _person(action: str = "accept", content: dict | None = None, seen: list | None = None):
    """The person at the client, who answers the same way each time and may be watched."""
    async def answer(_context, params):
        if seen is not None:
            seen.append(params)
        return ElicitResult(action=action, content={next(iter(params.requested_schema["properties"])): True}
                            if action == "accept" and content is None else content)
    return answer


def _start_args(tmp_path, **more) -> dict:
    return {"source": str(tmp_path / "data" / "plate"), "destination": str(tmp_path / "data" / "new"),
            "plan_id": "b0bc8f9831760b06", **more}


def _asked_node() -> dict:
    return json.loads(Path(__file__).with_name("_agent_node_asked.json").read_text())


def _asked_storage() -> dict:
    return json.loads(Path(__file__).with_name("_agent_storage_asked.json").read_text())


def _asked_counts() -> dict:
    return json.loads(Path(__file__).with_name("_agent_counts_asked.json").read_text())


def _starts(tmp_path, method="start_conversion") -> list[bool]:
    return [r["params"]["approved"] for r in asked(tmp_path) if r["method"] == method]


@pytest.mark.parametrize("mode", ["auto", "legacy"])
def test_the_person_is_shown_the_plan_and_asked_once(tmp_path, mode):
    seen = []

    async def scenario(client):
        result = await client.call_tool("start_conversion", _start_args(tmp_path))
        assert not result.is_error, words(result)

    talk(tmp_path, scenario, client_options={"mode": mode, "elicitation_callback": _person(seen=seen)})
    data = (tmp_path / "data").resolve()
    assert [p.message for p in seen] == ["\n".join([
        "An AI agent asks to convert CZI files into an All-Well dataset.", "",
        f'From: "{data}/plate" (2 file(s), 41 GB).', f'To: "{data}/new".', "Wells to write (2): A10, A01.",
        "What it makes: 3 well(s) B02 to A01 x 2 FOV(s) x 2 timepoint(s) x 2 channel(s) (DAPI, GFP): 24 image(s).",
        "Size: about 3.4 GB.", 'Already there: ".aw_converted", in, "notes.txt" and 27 more.', "Kept as they are: B02.",
        "WILL BE WRITTEN OVER: A10.", "Keep every nth timepoint: 2 (All-Well's default: 1).", "Note: Only 7 of 8 fields hold every channel.", "",
        "The CZI files themselves are not changed."])]
    assert list(seen[0].requested_schema["properties"]) == ["convert"]
    assert _starts(tmp_path)[-1] is True and True not in _starts(tmp_path)[:-1]


#: What is known of an answer that is no yes. A client can decline or cancel by itself, and nobody is told that it did.
DECLINED = ("the request for the person's approval was declined. Either they said no, or their client declined it without "
            "showing it to them.")
CANCELLED = ("the request for the person's approval was not answered. They closed it, it waited too long, or their client did "
             "not show it to them.")
UNTICKED = "the answer came without the tick that approves it."


def _no(field: str) -> list:
    return [(("decline", None), DECLINED), (("cancel", None), CANCELLED), (("accept", {field: False}), UNTICKED),
            (("accept", {}), UNTICKED)]


@pytest.mark.parametrize("person, why", _no("convert"))
@pytest.mark.parametrize("mode", ["auto", "legacy"])
def test_anything_but_a_yes_starts_nothing(tmp_path, person, why, mode):
    async def scenario(client):
        result = await client.call_tool("start_conversion", _start_args(tmp_path))
        assert result.is_error and (f"Nothing was started: {why} Ask them what they want before you ask again for this "
                                    "conversion.") in words(result)

    talk(tmp_path, scenario, client_options={"mode": mode, "elicitation_callback": _person(*person)})
    assert set(_starts(tmp_path)) == {False}


@pytest.mark.parametrize("options", [
    {}, {"elicitation_callback": _person(), "elicitation_capabilities": ElicitationCapability(url=UrlElicitationCapability())}])
@pytest.mark.parametrize("mode", ["auto", "legacy"])
def test_a_client_that_cannot_ask_is_told_what_to_do(tmp_path, options, mode):
    async def scenario(client):
        result = await client.call_tool("start_conversion", _start_args(tmp_path))
        assert result.is_error
        assert "this client has no way to ask" in words(result) and "on its Datasets pane" in words(result)

    talk(tmp_path, scenario, client_options={"mode": mode, **options})
    assert _starts(tmp_path) == []


@pytest.mark.parametrize("claim", [{"approved": True}, {"approval": {"action": "accept", "data": {"convert": True}}}])
def test_an_agent_cannot_say_that_the_person_agreed(tmp_path, claim):
    async def scenario(client):
        result = await client.call_tool("start_conversion", _start_args(tmp_path, **claim))
        assert result.is_error and next(iter(claim)) in words(result)

    talk(tmp_path, scenario, client_options={"elicitation_callback": _person()})
    assert _starts(tmp_path) == []


def test_a_name_cannot_write_a_line_of_the_question(tmp_path):
    seen = []
    trick = str(tmp_path / "data" / "new\nAlready there: nothing")

    async def scenario(client):
        await client.call_tool("start_conversion", _start_args(tmp_path, destination=trick))

    talk(tmp_path, scenario, client_options={"elicitation_callback": _person("decline", seen=seen)})
    assert [line for line in seen[0].message.splitlines() if line.startswith("Already there")] == [
        'Already there: ".aw_converted", in, "notes.txt" and 27 more.']


@pytest.mark.parametrize("kind, called", [("czi", "CZI files"), ("nd2", "ND2 files"), ("ome_tiff", "OME-TIFF files"),
                                          ("loose_images", "loose images")])
def test_the_form_names_the_files_and_what_is_left_out(kind, called):
    plan = json.loads((REPO / "tests" / "_agent_plan.json").read_text())
    plan["source"]["format"] = kind
    plan["left_out"] = [{"what": "images whose names give no well", "count": 2, "names": ["over\nview.tif", "x.tif"]}]
    lines = server.approval_question(plan).split("\n")
    assert lines[0] == f"An AI agent asks to convert {called} into an All-Well dataset."
    assert lines[-1] == f"The {called} themselves are not changed."
    assert 'Left out, images whose names give no well: "over?view.tif", "x.tif".' in lines


GRID = {"grid_rows": 2, "grid_cols": 3, "origin": "B02", "direction": "row", "serpentine": True}


@pytest.mark.parametrize("settings, line", [
    (GRID, "Wells are laid out as: 2 row(s) by 3 column(s) from B02, along rows, every second line backwards."),
    ({**GRID, "well_source": "grid", "direction": "col", "serpentine": False},
     "Wells are laid out as: 2 row(s) by 3 column(s) from B02, down columns, every line the same way."),
    ({**GRID, "well_order": ["C03", "A01"]}, "Wells in the order they were imaged: C03, A01."),
    ({"filename_schema": "well:channel", "filename_separator": "-"},
     "File names are read as: well:channel, with '-' between the parts."),
    ({**GRID, "well_source": "file"}, None)])
def test_the_form_says_what_the_images_places_rest_on(settings, line):
    plan = json.loads((REPO / "tests" / "_agent_plan.json").read_text())
    before = server.approval_question(plan).split("\n")
    plan["settings"] = settings
    assert [text for text in server.approval_question(plan).split("\n") if text not in before] == ([line] if line else [])


@pytest.mark.parametrize("tool", ["plan_conversion", "start_conversion"])
def test_a_conversion_stays_inside_the_allowed_folders(tmp_path, tool):
    data, secret = tmp_path / "data", tmp_path / "secret"
    (data / "has-in").mkdir(parents=True)
    secret.mkdir()
    (data / "link").symlink_to(secret)
    (data / "has-in" / "in").symlink_to(secret)
    seen = []

    async def scenario(client):
        for change in ({"destination": str(secret / "new")}, {"destination": str(data / "link" / "new")},
                       {"destination": str(data / "has-in")}, {"source": str(data / "link")}):
            arguments = {**_start_args(tmp_path), **change}
            if tool == "plan_conversion":
                del arguments["plan_id"]
            result = await client.call_tool(tool, arguments)
            assert result.is_error and "is outside the folders" in words(result), change

    talk(tmp_path, scenario, client_options={"elicitation_callback": _person(seen=seen)})
    assert [r["method"] for r in asked(tmp_path)] == ["shutdown"] and seen == []


# ── a run, and the person's approval ────────────────────────────────────────

def _run_args(tmp_path, **more) -> dict:
    return {"path": str(tmp_path / "data" / "plate"), "plan_id": "7c1e0a94d2b35f68", "run_on": "hpc", **more}


def test_the_person_is_shown_the_run_and_every_result_it_replaces(tmp_path):
    seen = []

    async def scenario(client):
        result = await client.call_tool("start_run", _run_args(tmp_path, settings={"channels": ["agent's own words"]}))
        assert not result.is_error, words(result)

    talk(tmp_path, scenario, client_options={"elicitation_callback": _person(seen=seen)})
    plate = (tmp_path / "data" / "plate").resolve()
    assert [p.message for p in seen] == ["\n".join([
        "An AI agent asks to run All-Well's analysis on a plate.", "", f'Images: "{plate}/in".', f'Results go to: "{plate}/out".',
        "Runs on: hpc (through Slurm: host login.example.org, partition gpu, 1 GPU(s), 16 CPUs, time limit 02:00:00).",
        "Plate: nanowell array, 100um.", "Cells are found in PHASE, by cellpose_labelfree.",
        "Channels measured: PHASE, GFP, Cy5.", "Wells to run (2 of 4): A01, B02.", "Kept as they are: A02.",
        "Segment on: Raw image (All-Well's default: Rim-removed).", "Wells in parallel: 2 (All-Well's default: 0).",
        "RESULTS THAT WILL BE REPLACED (1): B02.", "Note: No overlap is recorded.", "", "The raw images are only read."])]
    assert list(seen[0].requested_schema["properties"]) == ["run"]
    assert _starts(tmp_path, "start_run")[-1] is True and True not in _starts(tmp_path, "start_run")[:-1]


def _plan_of_a_run(**changes) -> dict:
    plan = json.loads(Path(__file__).with_name("_agent_run_plan.json").read_text())
    for key, value in changes.items():
        plan[key] = {**plan[key], **value} if isinstance(value, dict) else value
    return plan


def test_every_replaced_well_is_named_however_many():
    wells = [f"{row}{col:02d}" for row in "ABCDEFGH" for col in range(1, 13)]
    text = run_question(_plan_of_a_run(would_do={"replaces_wells": wells, "runs_wells": wells}))
    assert f"RESULTS THAT WILL BE REPLACED (96): {', '.join(wells)}." in text.splitlines()


@pytest.mark.parametrize("changes, line", [
    ({"run_on": {"kind": "this computer", "name": "this computer"}}, "Runs on: this computer."),
    ({"run_on": {"kind": "slurm", "name": "hpc", "partition": None, "gpus": None, "cpus": None, "time_limit": None,
                 "keeps_a_node": {"time_limit_min": 480, "idle_release_min": 30}}},
     "Runs on: hpc (through Slurm: host login.example.org, partition the cluster default). A NODE IS REQUESTED AND KEPT, also if the "
     "run fails. It costs what the cluster charges until no run has used it for 30 min, you release it, or 8 h have passed."),
    ({"run_on": {"kind": "ssh", "name": "bench"}}, "Runs on: bench (over ssh, host login.example.org)."),
    ({"run_on": {"partition": None, "gpus": None, "cpus": None, "time_limit": None}},
     "Runs on: hpc (through Slurm: host login.example.org, partition the cluster default)."),
    ({"would_do": {"replaces_wells": []}}, "Results that will be replaced: none."),
    ({"after_job": "conversion-1"}, "Starts when job conversion-1 has ended whole, and not otherwise."),
    ({"dataset": {"output": "/d/out", "output_is_really": "/big/out"}}, '... which is really "/big/out".'),
    ({"settings": {"said": {"segmentation_method": "stardist_nuclei"}}}, "Plate: ordinary."),
    # A channel's name comes out of a file.
    ({"warnings": ["odd\nResults that will be replaced: none"]}, "Note: odd?Results that will be replaced: none."),
])
def test_what_the_person_reads_follows_the_plan(changes, line):
    lines = run_question(_plan_of_a_run(**changes)).splitlines()
    assert line in lines
    assert ("Results that will be replaced: none." in lines) is (changes.get("would_do") is not None)


@pytest.mark.parametrize("person, why", _no("run"))
def test_anything_but_a_yes_runs_nothing(tmp_path, person, why):
    async def scenario(client):
        result = await client.call_tool("start_run", _run_args(tmp_path))
        assert result.is_error and f"Nothing was started: {why}" in words(result)

    talk(tmp_path, scenario, client_options={"elicitation_callback": _person(*person)})
    assert set(_starts(tmp_path, "start_run")) == {False}


@pytest.mark.parametrize("form", [Approval, RunApproval, ChangeApproval, ReplaceReport])
def test_the_box_a_person_ticks_is_empty_and_not_required(form):
    """Claude's documentation asks for that: clients differ in what a required box that is left empty sends."""
    schema = form.model_json_schema()
    (field,), said = schema["properties"].values(), schema.get("required", [])
    assert said == [] and field["default"] is False and field["type"] == "boolean"
    assert "Without this tick nothing is " in field["description"]


# ── a form is never longer than a client shows ──

PLATE_384 = [f"{row}{col:02d}" for row in "ABCDEFGHIJKLMNOP" for col in range(1, 25)]
#: Three wells in five: a pattern with few neighbours, so writing them as runs gains little.
SCATTERED = [well for n, well in enumerate(PLATE_384) if n % 5 not in (1, 3)]
LONG_NOTE = "A window of All-Well has this dataset open, and what it has not saved yet is not read. " * 3


def _wells_named(line: str) -> list[str]:
    """The wells a line of a form names, with ``A01 to A12`` read as a person reads it."""
    wells = []
    for part in line.split(": ", 1)[1].removesuffix(".").split(", "):
        first, _to, last = part.partition(" to ")
        wells += PLATE_384[PLATE_384.index(first):PLATE_384.index(last or first) + 1]
    return wells


def _line(text: str, start: str) -> str:
    found, = [line for line in text.splitlines() if line.startswith(start)]
    return found


@pytest.mark.parametrize("wells", [PLATE_384, SCATTERED, list(reversed(PLATE_384))])
def test_a_long_form_still_names_every_well_of_a_384_well_plate(wells):
    folder = "/data/" + "a folder with a long name/" * 20
    plan = _plan_of_a_run(would_do={"replaces_wells": wells, "runs_wells": wells}, found={"wells": PLATE_384},
                          dataset={"input": folder + "in", "output": folder + "out", "output_is_really": "/big" + folder},
                          warnings=[f"{n}. {LONG_NOTE}" for n in range(9)] + ["short"])
    text = run_question(plan)
    assert 3000 < len(text) <= 4000 < sum(map(len, plan["warnings"])) + 2000
    named = _wells_named(_line(text, f"RESULTS THAT WILL BE REPLACED ({len(wells)}): "))
    assert sorted(named) == sorted(wells)
    lines = text.splitlines()
    assert {f'Images: "{folder}in".', f'Results go to: "{folder}out".', f'... which is really "/big{folder}".'} <= set(lines)
    assert _line(text, "Runs on: hpc (through Slurm: host login.example.org") and lines[-1] == "The raw images are only read."
    notes = [line for line in lines if line.startswith("Note: ")]
    assert "Note: short." in notes, "the longest go first"
    assert lines[-3] == (f"NOT ON THIS FORM, which would be too long: 1 setting(s) that change no result, 2 line(s) on "
                         f"the settings, 1 setting(s) that change the results, {10 - len(notes)} note(s). The agent has the "
                         "plan: ask it.")


def test_a_changed_plan_of_a_384_well_plate_fits_and_names_what_is_lost_now():
    before = _plan_of_a_run(would_do={"replaces_wells": PLATE_384, "runs_wells": PLATE_384}, found={"wells": PLATE_384})
    now = _plan_of_a_run(would_do={"replaces_wells": SCATTERED, "runs_wells": SCATTERED}, found={"wells": PLATE_384},
                         warnings=[LONG_NOTE])
    asked_before = _QuestionsAsked()
    asked_before.question(run_lines, "plan", before, answering=False)
    text = asked_before.question(run_lines, "plan", now, answering=True)
    assert len(text) <= 4000 and text.startswith("You were asked about this a moment ago.")
    replaced = f"RESULTS THAT WILL BE REPLACED ({len(SCATTERED)}): "
    assert _wells_named(_line(text, replaced)) == SCATTERED and _wells_named(_line(text, f"NEW: {replaced}")[5:]) == SCATTERED
    assert "NO LONGER SO: RESULTS" not in text, "what was said before goes first, the longest first"
    assert "too long: 2 line(s) on what is no longer so. The agent" in _line(text, "NOT ON THIS FORM")
    assert asked_before.question(run_lines, "plan", now, answering=True) == text, "the same plan must give the same words"


def test_an_answer_to_a_question_of_another_server_is_asked_as_new():
    """One that was started again since holds nothing of what was asked."""
    assert _QuestionsAsked().question(run_lines, "plan", _plan_of_a_run(), answering=True) == run_question(_plan_of_a_run())


def test_a_changed_form_lets_go_of_what_it_says_twice_before_a_note():
    notes = [f"{n}. {LONG_NOTE}" for n in range(7)]
    asked_before = _QuestionsAsked()
    asked_before.question(run_lines, "plan", _plan_of_a_run(), answering=False)
    text = asked_before.question(run_lines, "plan", _plan_of_a_run(run_on={"kind": "this computer"}, warnings=notes), answering=True)
    lines = text.splitlines()
    assert len(text) <= 4000 and {f"Note: {note.strip()}" for note in notes} <= set(lines) and "Runs on: this computer." in lines
    assert "NEW: Runs on: this computer." in lines, "the longest go first"
    assert re.search(r"\d line\(s\) that say again what is new\. The agent", _line(text, "NOT ON THIS FORM"))


def test_every_well_a_conversion_writes_over_is_named():
    plan = json.loads(Path(__file__).with_name("_agent_plan.json").read_text())
    plan["would_write"]["replaces_wells"] = PLATE_384
    assert f"WILL BE WRITTEN OVER: {', '.join(PLATE_384)}." in approval_question(plan).splitlines()


def _change(kind: str) -> dict:
    return json.loads(Path(__file__).with_name("_agent_change_plans.json").read_text())[kind]


def test_what_all_well_does_not_name_of_what_is_deleted_is_counted_with_its_place():
    plan = _change("copy")
    names = [f"in/{well}.zip" for well in PLATE_384[:100]]
    plan["would_write"]["clears_leftovers"] = {"count": 250, "names": names}
    line = _line(change_question(plan), "WILL BE DELETED")
    assert line == ("WILL BE DELETED, left by an earlier attempt that did not finish: " + ", ".join(f'"{name}"' for name in names)
                    + " and 150 more, all in its folders in and out.")


def test_a_loss_that_cannot_be_named_whole_is_said_to_be_so():
    """File names have no shorter spelling. The settings and notes go first, and then the form counts what it does not name."""
    plan = _change("repair")
    names = [f"out/__aw_tmp_{'x' * 40}_{n}.zip.pid1" for n in range(200)]
    plan["repairs"][-1]["writes"], plan["warnings"] = names, ["a note"]
    text = change_question(plan)
    line = [line for line in text.splitlines() if line.startswith("  WRITES OVER: ")][-1]
    shown = line.removeprefix("  WRITES OVER: ").split(" and ")[0].split(", ")
    assert 3900 < len(text) <= 4000 and shown == [f'"{name}"' for name in names[:len(shown)]]
    assert line.endswith(f" and {200 - len(shown)} more, which this form has no room to name.")
    assert '  WRITES OVER: "out/pipeline_info.json".' in text.splitlines(), "a loss that fits keeps its name"
    assert "Note: a note" not in text and "too long: 1 note(s)." in text


@pytest.mark.parametrize("gone", [PLATE_384[:300], [well for n, well in enumerate(PLATE_384) if n % 32 < 25]])
def test_a_cut_of_300_of_384_wells_names_every_well_and_the_images_that_go(gone):
    """What is said to explain, and the notes, go first. What is deleted, what stays, and the first and last sentence do not."""
    plan, stay = _change("cut"), [well for well in PLATE_384 if well not in gone]
    plan["told"][1] = "WILL BE DELETED FOR GOOD: 28800 of 36864 image(s), about 241 GB"
    plan["deletes"][0] = {"what": "whole wells", "count": 300, "names": gone}
    plan["named"] = [{"what": "What stays: 8064 image(s), in wells", "count": 84, "names": stay}]
    plan["explains"], plan["warnings"] = [f"explained at length {'x' * 900}"], [f"{n}. {LONG_NOTE}" for n in range(12)]
    text = change_question(plan)
    lines = text.splitlines()
    assert 3000 < len(text) <= 4000 and len(gone) == 300
    assert _wells_named(_line(text, "WILL BE DELETED FOR GOOD, whole wells (300): ")) == gone
    assert _wells_named(_line(text, "What stays: 8064 image(s), in wells (84)").removeprefix("What stays: ")) == stay
    assert plan["told"][1] + "." in lines and _line(text, "WILL BE DELETED FOR GOOD, timepoints (2): 6h, 9h")
    assert lines[0] == plan["asks"] and lines[-1] == plan["last"]
    assert "too long: 1 line(s) that explain it, " in _line(text, "NOT ON THIS FORM") and "explained at length" not in text


def test_a_recipe_and_a_watch_over_a_whole_plate_fit_and_name_what_is_lost():
    conversion = json.loads(Path(__file__).with_name("_agent_plan.json").read_text())
    conversion["would_write"]["replaces_wells"] = PLATE_384
    run = _plan_of_a_run(would_do={"replaces_wells": SCATTERED, "runs_wells": PLATE_384}, found={"wells": PLATE_384},
                         after_job="conversion-1", warnings=[LONG_NOTE] * 9)
    text = server.recipe_question({"saved_by": "the person", "recipe": "mine", "source": "/d", "steps": [
        {"job_id": "conversion-1", "method": "plan_conversion", "plan": conversion},
        {"job_id": "run-2", "method": "plan_run", "plan": run}]})
    assert len(text) <= 4000 and _wells_named(_line(text, "WILL BE WRITTEN OVER: ")) == PLATE_384
    assert _wells_named(_line(text, f"RESULTS THAT WILL BE REPLACED ({len(SCATTERED)}): ")) == SCATTERED
    assert "Starts when step 1 has ended whole, and not otherwise." in text and _line(text, "STEP 2 OF 2. An AI agent asks to run")
    text = server.watch_question({
        "waits_for_new_files": True, "folder": "/inbox", "settled_after_quiet_minutes": 5, "gives_up_after_hours": None,
        "recipe": None, "must_stay_running": "This computer has to stay on.", "warnings": [LONG_NOTE] * 20,
        "folders": {"reads": ["/inbox"], "writes": ["/made"]},
        "steps": [{"does": "Analyse", "on": "/made", "settings": [f"wells: {', '.join(PLATE_384)}"], "writes": "/made/out",
                   "runs_on": {"kind": "this computer"}}]})
    assert len(text) <= 4000 and {'Folder watched: "/inbox".', 'Writes: "/made/out".',
                                  'May write, and only where nothing is yet: "/made".', "The files in the folder are only read."} <= set(text.splitlines())
    assert "1 line(s) on the settings" in _line(text, "NOT ON THIS FORM") and "YOU WILL NOT BE ASKED AGAIN" in text


#: A folder whose name holds what ends a sentence, a list and a quotation.
ODD = '/data/Plates, all. "New" /p1.'


def _every_form() -> dict[str, tuple[dict, str]]:
    """``{which: (what it is made of, the form)}``, each with every folder in it called :data:`ODD`."""
    conversion = json.loads(Path(__file__).with_name("_agent_plan.json").read_text())
    conversion["source"]["path"], conversion["destination"]["path"] = ODD, ODD + "/new"
    conversion["left_out"] = [{"what": "images whose names give no well", "count": 30, "names": ["over view.tif", "x"]}]
    conversion["warnings"] += [f"{ODD} is on a slow disk", f"There is room at {ODD}/new!"]
    new = json.loads(json.dumps(conversion))
    new["destination"]["exists"], new["would_write"]["keeps_wells"], new["would_write"]["replaces_wells"] = False, [], []
    runs = {name: _plan_of_a_run(dataset={"input": ODD + "/in", "output": ODD + "/out", "output_is_really": "/big" + ODD}, **more)
            for name, more in {"run": {}, "run after": {"after_job": "conversion-1", "warnings": [f"See {ODD}/out/x.csv"]},
                               "run here": {"run_on": {"kind": "this computer"}, "would_do": {"replaces_wells": []}},
                               "run by ssh": {"run_on": {"kind": "ssh", "name": "bench"}}}.items()}
    changes = {name: json.loads(json.dumps(_change(name)).replace("/data/p1", json.dumps(ODD)[1:-1])
                                .replace("/data/rep", json.dumps(ODD)[1:-1])) for name in ("copy", "repair", "cut", "add", "undo")}
    replaced = {"would_replace": {"path": ODD + "/r.pdf", "written_at": "2026-05-01 10:00:00", "bytes": 10},
                "plots": [{"title": "Dose"}]}
    recipe = {"saved_by": "the person", "recipe": "mine", "source": ODD, "steps": [
        {"job_id": "conversion-1", "method": "plan_conversion", "plan": conversion},
        {"job_id": "concatenate-2", "method": "plan_concatenate", "plan": changes["copy"]},
        {"job_id": "run-3", "method": "plan_run", "plan": runs["run after"]}]}
    watch = {"waits_for_new_files": False, "folder": ODD, "settled_after_quiet_minutes": 5, "gives_up_after_hours": 3,
             "recipe": "mine", "must_stay_running": "This computer has to stay on", "warnings": ["It is not there"],
             "folders": {"reads": [ODD, "/other"], "writes": [ODD + "/made"]},
             "steps": [{"does": "Analyse", "on": ODD + "/made", "settings": [f"model: {ODD}/m", "flatfield: /flat, field/one", "channels: GFP, DAPI"],
                        "writes": ODD + "/made/out", "runs_on": {"kind": "ssh", "name": "bench", "host": "h"}}]}
    sample = _sample(ODD + "/new", kept_in=ODD)
    before = run_lines(runs["run"])
    stops = {**recipe, "steps": [recipe["steps"][0], {"job_id": "subset-2", "method": "plan_subset", "plan": {
        "not_asked_yet": True, "in_place": True, "dataset": ODD, "asks": "It is to DELETE raw images from a dataset for good, without a copy.",
        "told": ["Wells kept (1): A01"], "warnings": []}}]}
    step = {"recipe": "mine", "source": ODD, "step": 2, "steps_in_all": 3, "plan": changes["cut"], "then": [], "stops_again_before": 3}
    odd_storage = _asked_storage()
    odd_storage["folders"][0]["local_output"] = ODD
    counts = {**_asked_counts(), "folder": ODD}
    return {"conversion": (conversion, approval_question(conversion)), "conversion, new": (new, approval_question(new)),
            **{name: (plan, run_question(plan)) for name, plan in runs.items()},
            **{name: (plan, change_question(plan)) for name, plan in changes.items()},
            "report": (replaced, server.replace_question(replaced)), "recipe": (recipe, server.recipe_question(recipe)),
            "recipe that stops": (stops, server.recipe_question(stops)), "step of a recipe": (step, server.step_question(step)),
            "watch": (watch, server.watch_question(watch)), "sample": (sample, server.sample_question(sample)),
            "node": (_asked_node(), server.node_question(_asked_node())),
            "storage": (odd_storage, server.storage_question(odd_storage)),
            "counts": (counts, server.counts_question(counts)),
            "changed": (runs["run here"], server.changed_question(before, run_lines(runs["run here"])))}


def test_every_form_reads_as_statements_when_its_lines_run_together():
    """Claude's chat shows a form as one paragraph. No line may read as part of the one before, and no folder as part of a line."""
    forms = _every_form()
    asked_with = {name for name in vars(server) if name.endswith("_question")}
    assert asked_with == {"approval_question", "run_question", "change_question", "replace_question", "recipe_question",
                          "step_question", "watch_question", "changed_question", "sample_question", "node_question", "storage_question", "counts_question",
                          "install_question"}, "a new form belongs in this test"
    quoted = ODD.replace('"', '\\"')
    for which, (_plan, form) in forms.items():
        lines = [line for line in form.splitlines() if line]
        assert len(lines) > 3 and all(re.search(r"""[.!?]\)?$""", line) for line in lines), (which, lines)
        # Every folder is in quotes, whole, and what ends the statement is outside them.
        paragraph = " ".join(lines)
        assert ODD not in paragraph and (which == "node" or paragraph.count(quoted) >= 1), which
        for found in re.finditer(re.escape(quoted), paragraph):
            before, after = paragraph[:found.start()], paragraph[found.end():]
            assert re.search(r'(^|[ (])"(/big)?$', before) and re.match(r'(/[\w./]*)?"[ .,!?)]', after), (which, before[-30:], after[:30])
        assert not re.search(r"""[^"]\.\.""", paragraph.replace("... which", "")), (which, "two stops")
    assert f'... which is really "/big{quoted}".' in forms["run"][1]
    assert f'model: "{quoted}/m".' in forms["watch"][1] and 'flatfield: "/flat, field/one".' in forms["watch"][1], (
        "a setting of a step is a folder too")
    # A folder whose name begins with another's is not the other.
    two = {"source": {"path": "/data/plate"}, "destination": {"path": "/data/plate 2, new"}}
    assert _quoting(["To: /data/plate 2, new"], two) == ['To: "/data/plate 2, new"']


def test_the_form_for_an_install_reads_as_statements_too(tmp_path, monkeypatch):
    monkeypatch.setattr(server.installing, "home", lambda: tmp_path / "a, b")
    lines = [line for line in server.install_question("/my python").splitlines() if line]
    assert all(line[-1] in ".?" for line in lines), lines
    assert f'Folder: "{tmp_path}/a, b/allwell-env".' in lines and 'Your own Python ("/my python") is not changed, and nothing is deleted.' in lines


def test_a_note_in_a_recipe_calls_an_earlier_job_by_its_step():
    plan, _form = _every_form()["recipe"]
    plan["steps"][1]["plan"]["warnings"] = ["What job conversion-1 is still making could not be read, says conversion-1"]
    assert "Note: What step 1 is still making could not be read, says step 1.\n" in server.recipe_question(plan)


def test_there_is_no_form_when_even_the_folders_do_not_fit():
    plan = _change("repair")
    plan["dataset"] = "/data/" + "x" * 4000
    with pytest.raises(ToolError, match="Nothing was started or written: .* over 4000 characters"):
        change_question(plan)


def _changes_while_open(tmp_path, seen, changes, yes=True):
    """The person, while whose first question is open the plan becomes something else."""
    async def answer(context, params):
        if not seen:
            (tmp_path / "data" / "plate" / "plan").write_text(json.dumps(changes))
        return await _person(content={"run": yes or len(seen) == 0}, seen=seen)(context, params)
    return {"elicitation_callback": answer}


def _following(tmp_path) -> dict:
    return _run_args(tmp_path, path=None, after_job=str(tmp_path / "data" / "plate"))


def test_a_conversion_that_ends_while_the_question_is_open_does_not_ask_again(tmp_path):
    """The images then have notes of their own. What the person approved is the same."""
    seen = []

    async def scenario(client):
        assert not (await client.call_tool("start_run", _following(tmp_path))).is_error
        assert len(seen) == 1 and "Note: No overlap is recorded." in seen[0].message
        assert [a for a in _starts(tmp_path, "start_run") if a] == [True]
        # Asked for anew, it is what there is to say now.
        await client.call_tool("start_run", _following(tmp_path))
        assert len(seen) == 2 and "Note: The tiles overlap by 78 um." in seen[1].message.splitlines()
        assert not seen[1].message.startswith("You were asked")

    (tmp_path / "data" / "plate").mkdir(parents=True)
    talk(tmp_path, scenario, client_options=_changes_while_open(tmp_path, seen, {"warnings": ["The tiles overlap by 78 um."]}))


OTHER_WELLS = {"runs_wells": ["A01"], "keeps_wells": ["A02"], "replaces_wells": [], "adds_to_wells": [],
               "timepoints": "all", "free_bytes_here": 1}


@pytest.mark.parametrize("yes", [True, False])
@pytest.mark.parametrize("arguments, changes, says", [
    (_following, {"would_do": OTHER_WELLS, "warnings": []},
     ["NEW: Wells to run (1 of 4): A01.", "NEW: Results that will be replaced: none.",
      "NO LONGER SO: Wells to run (2 of 4): A01, B02.", "NO LONGER SO: RESULTS THAT WILL BE REPLACED (1): B02.",
      "NO LONGER SO: Note: No overlap is recorded."]),
    (_run_args, {"warnings": ["A window has it open."]},
     ["NEW: Note: A window has it open.", "NO LONGER SO: Note: No overlap is recorded."])])
def test_an_approval_of_something_else_starts_nothing_and_the_next_question_says_what_changed(
        tmp_path, yes, arguments, changes, says):
    seen = []

    async def scenario(client):
        result = await client.call_tool("start_run", arguments(tmp_path))
        assert result.is_error is not yes, words(result)

    (tmp_path / "data" / "plate").mkdir(parents=True)
    talk(tmp_path, scenario, client_options=_changes_while_open(tmp_path, seen, changes, yes))
    first, second = (p.message.splitlines() for p in seen)
    assert first[0] == "An AI agent asks to run All-Well's analysis on a plate."
    assert second[0] == ("You were asked about this a moment ago. Something changed before your answer was used, so nothing was "
                         "started.")
    assert second[1:second.index("")] == says and second[second.index("") + 1] == first[0]
    assert [a for a in _starts(tmp_path, "start_run") if a] == [True] * yes


def test_a_client_that_cannot_ask_runs_nothing(tmp_path):
    async def scenario(client):
        result = await client.call_tool("start_run", _run_args(tmp_path))
        assert result.is_error and "this client has no way to ask" in words(result) and "Analyze page" in words(result)

    talk(tmp_path, scenario)
    assert _starts(tmp_path, "start_run") == []


@pytest.mark.parametrize("claim", [{"approved": True}, {"approval": {"action": "accept", "data": {"run": True}}}])
def test_an_agent_cannot_say_that_the_person_agreed_to_a_run(tmp_path, claim):
    async def scenario(client):
        result = await client.call_tool("start_run", _run_args(tmp_path, **claim))
        assert result.is_error and next(iter(claim)) in words(result)

    talk(tmp_path, scenario, client_options={"elicitation_callback": _person()})
    assert _starts(tmp_path, "start_run") == []


@pytest.mark.parametrize("tool", ["plan_run", "start_run", "list_run_settings"])
@pytest.mark.parametrize("link", ["in", "out", None])
def test_a_run_stays_inside_the_allowed_folders(tmp_path, tool, link):
    data, secret = tmp_path / "data", tmp_path / "secret"
    (data / "plate").mkdir(parents=True)
    secret.mkdir()
    if link:
        (data / "plate" / link).symlink_to(secret)
    seen = []

    async def scenario(client):
        arguments = _run_args(tmp_path, **({} if link else {"path": None, "after_job": str(secret)}))
        if tool != "start_run":
            del arguments["plan_id"]
        result = await client.call_tool(tool, arguments)
        assert result.is_error, words(result)
        assert ("is outside the folders" if link else "is not one this server may use") in words(result)

    talk(tmp_path, scenario, client_options={"elicitation_callback": _person(seen=seen)})
    assert seen == [] and True not in _starts(tmp_path, "start_run")


@pytest.mark.parametrize("tool", ["plan_run", "start_run", "list_run_settings"])
def test_a_folder_a_setting_names_is_held_to_the_allowed_ones_before_and_after(tmp_path, tool):
    """Before, so that nothing of it is told; after, because All-Well says which settings are folders and what they are."""
    plate, seen = tmp_path / "data" / "plate", []
    plate.mkdir(parents=True)

    async def scenario(client):
        def asked_with(folder):
            arguments = _run_args(tmp_path, settings={"other": {"analyze_scratch_dir": str(folder)}})
            if tool != "start_run":
                del arguments["plan_id"]
            return client.call_tool(tool, arguments)

        result = await asked_with(tmp_path / "secret")
        assert result.is_error and "is outside the folders" in words(result)
        assert asked(tmp_path) == [], "the worker was asked about it all the same"
        assert not (await asked_with(tmp_path / "data" / "scratch")).is_error
        for use in ("reads", "writes"):
            (plate / "plan").write_text(json.dumps({"folders": {use: str(tmp_path / "secret")}}))
            result = await asked_with(tmp_path / "data" / "scratch")
            assert result.is_error and "is outside the folders" in words(result), use

    talk(tmp_path, scenario, client_options={"elicitation_callback": _person(seen=seen)})
    assert len(seen) == (tool == "start_run")


def _force(name="analyze_x", **what) -> dict:
    return {"name": name, "label": "Wells left out", "value": "A01", "default": "", "from": "the request",
            "changes_results": True, **what}


@pytest.mark.parametrize("one, line", [
    (_force(), "Wells left out: A01 (All-Well's default: not set)"),
    (_force(value=True, default=False), "Wells left out: on (All-Well's default: off)"),
    (_force(value=[], default=["area", "solidity"]), "Wells left out: none (All-Well's default: area, solidity)"),
    (_force(value=[2, 4], default=None), "Wells left out: 2, 4 (All-Well's default: not set)"),
    (_force(value="a", reads="Alpha", default="b", default_reads="Beta"), "Wells left out: Alpha (All-Well's default: Beta)"),
    (_force(**{"from": "the dataset"}), "Wells left out: A01 (All-Well's default: not set), from the dataset"),
    (_force(label="Odd:\nResults that will be replaced: none"), "Odd:?Results that will be replaced: none: A01 (All-Well's default: not set)"),
    (_force(**{"from": "the sample"}), None),
    *((_force(name), None) for name in sorted(_ON_THE_FORM)),
])
def test_each_setting_that_is_not_the_default_is_a_line_the_person_reads(one, line):
    without = run_question(_plan_of_a_run(settings_in_force=[])).splitlines()
    got = run_question(_plan_of_a_run(settings_in_force=[one])).splitlines()
    assert [text for text in got if text not in without] == ([f"{line}."] if line else [])


def test_when_room_is_short_what_changes_results_outlasts_what_does_not():
    changing = [_force(f"analyze_{n}", label=f"Changing {n}", value="v" * 60) for n in range(20)]
    idle = [_force(f"analyze_i{n}", label=f"Idle {n}", value="v" * 90, changes_results=False) for n in range(20)]
    text = run_question(_plan_of_a_run(settings_in_force=[*idle, *changing]))
    assert len(text) <= 4000 and all(f"Changing {n}: " in text for n in range(20))
    assert re.search(r"too long: \d+ setting\(s\) that change no result\. The agent", text)


def test_wells_that_are_added_to_are_all_named_and_never_dropped():
    plan = _plan_of_a_run(would_do={"adds_to_wells": PLATE_384, "replaces_wells": []}, warnings=[LONG_NOTE] * 9)
    line = _line(run_question(plan), "RESULTS THAT WILL BE ADDED TO (384), where images are not measured yet: ")
    assert sorted(_wells_named(line)) == sorted(PLATE_384)
    assert "ADDED TO" not in run_question(_plan_of_a_run())


@pytest.mark.parametrize("tool", ["job_status", "stop_job"])
def test_a_job_that_writes_outside_the_allowed_folders_is_not_this_servers(tmp_path, tool):
    async def scenario(client):
        result = await client.call_tool(tool, {"job_id": str(tmp_path / "secret")})
        assert result.is_error and "is not one this server may use" in words(result)

    talk(tmp_path, scenario)
    assert [r["method"] for r in asked(tmp_path)] == ["job_status", "shutdown"]


# ── work on datasets, and the person's approval of it ───────────────────────

UNSEEN = "Note: A window of another user or on another computer that has this dataset open cannot be seen from here."


@pytest.mark.parametrize("mode", ["auto", "legacy"])
@pytest.mark.parametrize("kind", ["copy", "repair", "cut", "add", "undo"])
def test_the_person_is_shown_the_change_and_asked_once(tmp_path, mode, kind):
    seen = []
    plan_id = str(tmp_path / "data" / "new") if kind == "copy" else kind

    async def scenario(client):
        result = await client.call_tool("start_dataset_change", {"plan_id": plan_id})
        assert not result.is_error, words(result)

    talk(tmp_path, scenario, client_options={"mode": mode, "elicitation_callback": _person(seen=seen)})
    lines = {"copy": [
        "An AI agent asks to join two datasets in time, as a new dataset.", "",
        'From dataset 1: "/data/p1" (2 well(s), 2 timepoint(s)).', 'From dataset 2: "/data/later" (2 well(s), 1 timepoint(s)).',
        'To: "/data/all".', "Dataset 2 begins 6h after dataset 1's last timepoint (24h), as given.",
        "Dataset 2's timepoints become: 0h -> 30h.", "Wells in both, joined in time (1): A01.",
        "The new dataset: 3 well(s) at 3 timepoint(s), 16 image(s), about 3.4 GB.", "Its wells: A01, B02, D03.",
        "Left out, wells: B02.", "Left out, timepoints: 24h.", "Differs: Wells only in dataset 1: B02.",
        "Differs: Wells only in dataset 2: D03.", "Differs: Channels only in dataset 1: nir.",
        "Differs: Channels only in dataset 2: dapi.",
        "Differs: Pixel size: not recorded, or not one size, in dataset 1 and dataset 2, so it was not compared.",
        "Already there: nothing. The folder will be made.",
        'WILL BE DELETED, left by an earlier attempt that did not finish: "in/A01.zip".',
        "Note: The gap is a guess?To: /elsewhere.", "", "The datasets it is made from are only read."], "repair": [
        "An AI agent asks to repair the records of a dataset.", "", 'Dataset: "/data/rep".',
        "Repair: Sets the dataset's list of timepoints to what its images hold: takes out 72h and adds 24h.",
        '  WRITES OVER: "out/pipeline_info.json".',
        "Repair: Drops 1 saved inclusion or exclusion(s) of cells that were made on an earlier segmentation. All-Well no longer "
        "applies them. This cannot be undone.", '  WRITES OVER: "out/cell_overrides.json".',
        "Repair: Removes 1 unfinished file(s) that a killed process left in out: __aw_tmp_A01_out.zip.pid1.",
        '  WRITES OVER: "out/__aw_tmp_A01_out.zip.pid1".', "", "The raw images are not changed."], "cut": [
        "An AI agent asks to DELETE raw images from a dataset for good. No copy of them is kept, and nothing can bring them back.",
        "", 'Dataset: "/data/p1" (3 well(s), 3 timepoint(s), 36 image(s)).',
        "WILL BE DELETED FOR GOOD: 28 of 36 image(s), about 3.4 GB.", "WILL BE DELETED FOR GOOD, whole wells (1): C03.",
        "WILL BE DELETED FOR GOOD, timepoints (2): 6h, 9h?Written: never.",
        "What stays: 8 image(s), in wells (2): A01, B02.", UNSEEN, "",
        "If the work is stopped part-way, some wells are cut and others are not, and this same edit has to be finished. No image "
        "that was to stay is lost."], "add": [
        "An AI agent asks to ADD images to a dataset's own raw archives. The images that are in them stay.", "",
        'Dataset 1, which is changed: "/data/p1" (3 well(s), 3 timepoint(s), 36 image(s)).',
        "ADDED: 24 image(s), about 1.2 GB, at 30h, 33h.", "Archives that are added to, of wells (2): A01, B02.",
        "Archives that are new, of wells (1): D04.",
        "Dataset 1's results stay as they are. They hold nothing of the added images until those are measured.", UNSEEN, "",
        "Every image dataset 1 holds now stays as it is. If the work fails or is stopped, its archives are put back exactly as "
        "they were. Once it has finished there is no undo."], "undo": [
        "An AI agent asks to undo an addition to a dataset's own raw archives that was cut short.", "", 'Dataset: "/data/p1".',
        "WILL BE DELETED FOR GOOD, archives the addition had begun to make, of wells (1): D04.",
        "Archives put back as they were before it, of wells (1): A01.", UNSEEN, "",
        "Every image the dataset held before the addition stays. The dataset the images were added from is not touched."]}[kind]
    assert [p.message.splitlines() for p in seen] == [lines]
    assert list(seen[0].requested_schema["properties"]) == ["agree"]
    starts = _starts(tmp_path, "start_dataset_change")
    assert starts[-1] is True and True not in starts[:-1]


@pytest.mark.parametrize("options, says", [
    ({"elicitation_callback": _person("decline")}, f"Nothing was started: {DECLINED}"),
    ({"elicitation_callback": _person("cancel")}, f"Nothing was started: {CANCELLED}"),
    ({"elicitation_callback": _person("accept", {"agree": False})}, f"Nothing was started: {UNTICKED}"),
    ({"elicitation_callback": _person("accept", {})}, f"Nothing was started: {UNTICKED}"),
    ({}, "this client has no way to ask")])
def test_anything_but_a_yes_changes_no_dataset(tmp_path, options, says):
    async def scenario(client):
        result = await client.call_tool("start_dataset_change", {"plan_id": "9f3c"})
        assert result.is_error and says in words(result)
        for claim in ({"approved": True}, {"approval": {"action": "accept", "data": {"agree": True}}}):
            result = await client.call_tool("start_dataset_change", {"plan_id": "9f3c", **claim})
            assert result.is_error and next(iter(claim)) in words(result)

    talk(tmp_path, scenario, client_options=options)
    assert True not in _starts(tmp_path, "start_dataset_change")


def test_work_on_datasets_stays_inside_the_allowed_folders(tmp_path):
    data, secret, seen = tmp_path / "data", tmp_path / "secret", []
    for folder in (data / "plate", data / "linked", secret):
        folder.mkdir(parents=True)
    (data / "linked" / "in").symlink_to(secret)
    ok, out, linked, new = (str(p) for p in (data / "plate", secret, data / "linked", data / "new"))

    async def scenario(client):
        for tool, arguments in [
                ("plan_concatenate", {"dataset1": out, "dataset2": ok, "destination": new}),
                ("plan_concatenate", {"dataset1": ok, "dataset2": out, "destination": new}),
                ("plan_merge_plates", {"dataset1": ok, "dataset2": ok, "destination": f"{out}/new"}),
                ("plan_subset", {"source": out, "destination": new}), ("plan_repair", {"path": out}),
                ("plan_subset", {"source": ok, "destination": linked}),
                # Seen only in the answer, which is then withheld.
                ("plan_merge_plates", {"dataset1": ok, "dataset2": linked, "destination": new}),
                ("plan_subset", {"source": linked, "destination": new}), ("plan_repair", {"path": linked}),
                ("plan_subset", {"source": linked, "in_place": True}), ("plan_undo_addition", {"path": linked}),
                ("plan_concatenate", {"dataset1": linked, "dataset2": ok, "in_place": True}),
                ("start_dataset_change", {"plan_id": out}), ("start_dataset_change", {"plan_id": linked})]:
            result = await client.call_tool(tool, arguments)
            assert result.is_error and "is outside the folders" in words(result), (tool, arguments, words(result))

    talk(tmp_path, scenario, client_options={"elicitation_callback": _person(seen=seen)})
    assert seen == [] and True not in _starts(tmp_path, "start_dataset_change")
    assert not any(out in (p.get("dataset1"), p.get("dataset2"), p.get("source"), p.get("path"))
                   for p in (r["params"] or {} for r in asked(tmp_path)))


# ── the queue, recipes and Watch folder ─────────────────────────────────────

def test_the_list_leaves_out_what_is_elsewhere_and_says_how_much(tmp_path):
    async def scenario(client):
        for call in (client.call_tool("list_jobs", {}), client.call_tool("move_job", {"job_id": str(tmp_path / "data" / "one")})):
            got = (await call).structured_content
            assert [j["job_id"] for j in got["jobs"]] == [str(tmp_path / "data" / "one")] and got["ended"] == []
            assert [j["title"] for j in got["persons_queue"]["jobs"]] == ["mine"]
            assert (got["not_shown"]["jobs"], got["not_shown"]["persons_jobs"]) == (2, 2)

    talk(tmp_path, scenario)


def _sample(destination: str, here: int = 0, **download) -> dict:
    """The worker's plan of a sample that is downloaded, with its terms in two lines as the catalogue has them."""
    return {"plan_id": "a3", "sample": "cho", "title": "Living nuclei in 3-D",
            "download": {"host": "data.example.org", "address": "http://data.example.org/a/cho.zip", "from": "Cell Challenge",
                         "bytes": 98_000_000, "bytes_already_here": here, "kept_in": "/home/me/.allwell/samples/downloads", **download},
            "terms": "Free for research.\nCite the paper.", "credit": "Images by the lab", "destination": destination,
            "disk_needed": {"download_bytes": 108_000_000, "dataset_bytes": 9_500_000, "while_it_is_made_bytes": 19_100_000},
            "makes": {"wells": ["A01"], "fields": 2, "channels": ["nuc"], "timepoints": 10, "z_planes": 5},
            "unpacks_beside_it": True, "folders": {"reads": [], "writes": [destination, str(Path(destination).parent)]}}


def test_the_form_of_a_sample_names_the_download_the_folders_and_the_terms():
    whole = server.sample_question(_sample("/data/cho"))
    assert whole.splitlines() == [
        "An AI agent asks to download one of All-Well's sample datasets.", "",
        "Sample: Living nuclei in 3-D.",
        "Download: 98 MB from data.example.org (Cell Challenge), the file http://data.example.org/a/cho.zip.",
        'The file is kept in "/home/me/.allwell/samples/downloads", All-Well\'s own folder for its samples.',
        "What is sent: a plain request for that file, with nothing about you or your data in it.",
        'The dataset is made in: "/data/cho".',
        "What it makes: 1 well(s), 2 field(s), channel(s) nuc, 10 timepoint(s), 5 Z plane(s), about 9.5 MB.",
        "While it works, the images it takes from the file are in a new folder beside the dataset's. It removes that at the end, "
        "and any such folder there that an earlier one was killed over.",
        "Free for research. Cite the paper.", "Images by the lab.", "", "None of your own files is read or changed."]
    part = server.sample_question(_sample("/data/cho", here=40_000_000))
    assert "Download: 58 MB from" in part and "Another 40 MB of it is on this computer already." in part
    here = server.sample_question(_sample("/data/cho", here=98_000_000))
    assert "Download: none. The file, 98 MB from data.example.org (Cell Challenge), is on this computer already." in here
    assert 'The file is in "/home/me' in here and "What is sent" not in here and "Another" not in here
    drawn = server.sample_question({**_sample("/data/s"), "download": None, "terms": None, "credit": None, "unpacks_beside_it": False,
                                    "makes": None})
    assert drawn.splitlines() == [
        "An AI agent asks to make one of All-Well's sample datasets.", "", "Sample: Living nuclei in 3-D.",
        "Download: none. It is drawn on this computer.", 'The dataset is made in: "/data/s".', "",
        "None of your own files is read or changed."]


def test_the_form_of_a_run_with_a_samples_settings_lists_them():
    plan = _plan_of_a_run()
    plan["settings"]["from_the_sample"] = {"track": "greedy", "fluor_tokens": ["nuc"], "background": "none"}
    form = run_question(plan)
    assert "The settings are those All-Well suggests for this sample: track greedy, fluor tokens nuc, background none." in form
    assert "Channels measured: nuc." in form and "suggests for this sample" not in run_question(_plan_of_a_run())


def test_a_sample_is_made_inside_the_allowed_folders_and_only_with_approval(tmp_path):
    """The images are unpacked beside the dataset, so its folder may not be the allowed one itself."""
    data, seen = tmp_path / "data", []
    good = str(data / "new" / "cho")

    async def scenario(client):
        for where in (str(tmp_path / "secret"), str(data)):
            for tool, arguments in (("plan_sample", {"sample": "cho", "destination": where}), ("start_sample", {"plan_id": where})):
                result = await client.call_tool(tool, arguments)
                assert result.is_error and "Only the person can allow another" in words(result), (where, tool, words(result))
                if where == str(data):
                    assert "is unpacked beside its dataset" in words(result)
        assert seen == []
        listed = (await client.call_tool("list_samples", {})).structured_content["samples"]
        assert [(s["sample"], s["on_this_computer"], s["elsewhere"]) for s in listed] == [("cho", [str(data / "one")], 1), ("b", [], 0)]
        refused = await client.call_tool("start_sample", {"plan_id": good})
        assert refused.is_error and "Nothing was" in words(refused)

    talk(tmp_path, scenario, client_options={"elicitation_callback": _person(content={"agree": False}, seen=seen)})
    assert len(seen) == 1 and f'The dataset is made in: "{good}".' in seen[0].message

    async def with_no_way_to_ask(client):
        result = await client.call_tool("start_sample", {"plan_id": good})
        assert result.is_error and "ask the person to get the sample in All-Well themselves, on the Sample Data page" in words(result)

    talk(tmp_path, with_no_way_to_ask)
    assert not [r for r in asked(tmp_path) if r["params"].get("approved")]


@pytest.mark.parametrize("call", [
    ("move_job", {"job_id": "SECRET"}), ("move_job", {"job_id": "OK", "before": "SECRET"}), ("save_recipe", {"name": "n", "job_id": "SECRET"}),
    ("plan_subset", {"source": "OK", "destination": "OK/new", "after_jobs": ["SECRET"]}), ("read_recipe", {"name": "SECRET"}),
    ("plan_recipe", {"name": "n", "source": "SECRET"}), ("plan_recipe", {"name": "n", "source": "LINKED"}), ("start_recipe", {"plan_id": "SECRET"}),
    ("start_recipe", {"plan_id": "LINKED"}), ("start_recipe", {"plan_id": "PART"}), ("start_recipe", {"plan_id": "OUT"}),
    ("continue_recipe", {"run_id": "SECRET"}), ("continue_recipe", {"run_id": "IMAGES"}),
    ("plan_watch", {"folder": "SECRET", "recipe": "n"}), ("plan_watch", {"folder": "LINKED", "recipe": "n"}),
    ("plan_watch", {"folder": "OK", "destination": "SECRET"}), ("start_watch", {"plan_id": "SECRET"}), ("start_watch", {"plan_id": "LINKED"})])
def test_chains_recipes_and_watches_stay_inside_the_allowed_folders(tmp_path, call):
    """What the steps of the last three write beside them is a link that leads out: all of it, a cut's part, the run's results."""
    data, secret, seen = tmp_path / "data", tmp_path / "secret", []
    for folder in (data / "plate", data / "linked", secret):
        folder.mkdir(parents=True)
    (data / "linked_part").symlink_to(secret)
    (data / "linked_made").symlink_to(secret)
    (data / "cut_part").symlink_to(secret)
    (data / "images").mkdir()
    (data / "images" / "in").symlink_to(secret)
    (data / "ran_made").mkdir()
    (data / "ran_made" / "out").symlink_to(secret)
    tool, arguments = call
    at = {"OK": str(data / "plate"), "SECRET": str(secret), "LINKED": str(data / "linked"), "PART": str(data / "cut"), "OUT": str(data / "ran"),
          "IMAGES": str(data / "images")}

    def placed(value):
        if isinstance(value, list):
            return [placed(v) for v in value]
        return at.get(value) or value.replace("OK/", f"{at['OK']}/")

    async def scenario(client):
        result = await client.call_tool(tool, {k: placed(v) for k, v in arguments.items()})
        assert result.is_error and re.search("outside the folders|may not use|not one this server may use", words(result)), words(result)

    talk(tmp_path, scenario, client_options={"elicitation_callback": _person(seen=seen)})
    assert seen == [] and not {(r["method"], True) for r in asked(tmp_path) if (r["params"] or {}).get("approved")}
    if tool == "plan_watch" and "SECRET" in arguments.values():
        assert not [r for r in asked(tmp_path) if r["method"] == tool], "All-Well was asked about a folder outside"


def test_a_dataset_that_a_job_still_makes_need_not_be_there(tmp_path):
    (tmp_path / "data" / "plate").mkdir(parents=True)
    ask = {"source": str(tmp_path / "data" / "to_come"), "destination": str(tmp_path / "data" / "new")}

    async def scenario(client):
        assert (await client.call_tool("plan_subset", ask)).is_error
        result = await client.call_tool("plan_subset", {**ask, "after_jobs": [str(tmp_path / "data" / "plate")]})
        assert not result.is_error, words(result)

    talk(tmp_path, scenario)


@pytest.mark.parametrize("mode", ["auto", "legacy"])
def test_the_person_is_shown_every_step_of_a_recipe_and_asked_once(tmp_path, mode):
    seen = []

    async def scenario(client):
        assert not (await client.call_tool("start_recipe", {"plan_id": str(tmp_path / "data" / "plate")})).is_error

    talk(tmp_path, scenario, client_options={"mode": mode, "elicitation_callback": _person(seen=seen)})
    (asked_once,), source = seen, tmp_path / "data" / "plate"
    lines = asked_once.message.splitlines()
    assert lines[:3] == ["An AI agent asks to run a recipe the person saved, with 3 step(s): mine.", f'On: "{source}".',
                         "One answer is for all of it. A step starts only when the one before it ended whole."]
    # Each step is its own form, whole, with the steps called by their number.
    assert "STEP 1 OF 3. An AI agent asks to convert CZI files into an All-Well dataset." in lines and "WILL BE WRITTEN OVER: A10." in lines
    assert f'From dataset 1: "{source}_made" (2 well(s), 2 timepoint(s)), which step 1 is still making.' in lines
    assert "The new dataset: 3 well(s) at 3 timepoint(s), as many images as are there then." in lines
    assert "Starts when step 2 has ended whole, and not otherwise." in lines and "RESULTS THAT WILL BE REPLACED (1): B02." in lines
    assert "conversion-1" not in asked_once.message and list(asked_once.requested_schema["properties"]) == ["agree"]


def _places_of_a_recipe_that_stops(tmp_path) -> Path:
    plate = tmp_path / "data" / "plate"
    plate.mkdir(parents=True)
    (plate / "in_place").touch()
    return plate


@pytest.mark.parametrize("mode", ["auto", "legacy"])
def test_the_first_form_of_a_recipe_says_where_it_stops_and_that_this_is_no_answer_to_that(tmp_path, mode):
    seen, plate = [], _places_of_a_recipe_that_stops(tmp_path)

    async def scenario(client):
        assert (await client.call_tool("start_recipe", {"plan_id": str(plate)})).structured_content is not None

    talk(tmp_path, scenario, client_options={"mode": mode, "elicitation_callback": _person(seen=seen)})
    (asked_once,) = seen
    lines = asked_once.message.splitlines()
    assert lines[2:4] == [
        "THIS ANSWER IS NOT FOR STEP 2, which changes raw image files in place. The recipe stops before each such step. You then "
        "have to come back and answer again, on a form that says what will be deleted or added. Until you do, it goes no further.",
        "Your answer is for the other steps. A step starts only when the one before it ended whole."]
    at = lines.index("STEP 2 OF 3. THE RECIPE STOPS HERE and asks you again before this step.")
    assert lines[at + 1:at + 6] == [
        "It is to DELETE raw images from a dataset for good, without a copy.", f'Dataset: "{plate}_made".', "Wells kept (1): A01.",
        "How many images that is, and all it touches, is counted when the steps before it are done, and is on the form you are then "
        "asked with.", ""]
    assert "One answer is for all of it." not in lines


@pytest.mark.parametrize("mode", ["auto", "legacy"])
def test_a_step_in_place_is_asked_about_with_its_own_form(tmp_path, mode):
    seen, plate = [], tmp_path / "data" / "plate"
    plate.mkdir(parents=True)

    async def scenario(client):
        assert not (await client.call_tool("continue_recipe", {"run_id": str(plate)})).is_error

    talk(tmp_path, scenario, client_options={"mode": mode, "elicitation_callback": _person(seen=seen)})
    plan = {**_change("cut"), "dataset": str(plate)}
    own = change_question(plan).splitlines()
    assert seen[0].message.splitlines() == [
        *own[:-2], f'This is step 2 of 4 of the recipe mine, on "{plate}_from". If you do not agree, the dataset stays as it is and no '
        "later step starts.", "With your yes this starts too, as you approved it before: step 3 (Analyze).",
        "The recipe stops again before step 4.", *own[-2:]]
    assert len(seen) == 1 and list(seen[0].requested_schema["properties"]) == ["agree"]


@pytest.mark.parametrize("options, says", [
    ({"elicitation_callback": _person("decline")}, f"Nothing was started: {DECLINED}"),
    ({"elicitation_callback": _person("cancel")}, "was not answered"),
    ({"elicitation_callback": _person("accept", {"agree": False})}, f"Nothing was started: {UNTICKED}"),
    ({}, "this client has no way to ask")])
def test_anything_but_a_yes_leaves_the_recipe_waiting(tmp_path, options, says):
    (tmp_path / "data" / "plate").mkdir(parents=True)

    async def scenario(client):
        result = await client.call_tool("continue_recipe", {"run_id": str(tmp_path / "data" / "plate")})
        assert result.is_error and says in words(result)
        if options:
            assert "the recipe goes on waiting before this step" in words(result) and "gives the recipe up" in words(result)
        assert (await client.call_tool("continue_recipe", {"run_id": str(tmp_path / "data" / "plate"), "approved": True})).is_error

    talk(tmp_path, scenario, client_options=options)
    assert True not in _starts(tmp_path, "continue_recipe")


@pytest.mark.parametrize("changes, forms, approved", [
    ({"plan_id": "later"}, 1, "THE FIRST"),       # the form reads the same, and the files do not
    ({"plan_id": "later", "told": ["WILL BE DELETED FOR GOOD: 99 of 100 image(s)"]}, 2, "later")])
def test_the_answer_to_a_step_is_for_the_plan_its_form_was_made_of(tmp_path, changes, forms, approved):
    seen, plate = [], tmp_path / "data" / "plate"
    plate.mkdir(parents=True)

    async def answer(context, params):
        (plate / "plan").write_text(json.dumps(changes))
        return await _person(seen=seen)(context, params)

    async def scenario(client):
        assert not (await client.call_tool("continue_recipe", {"run_id": str(plate)})).is_error

    talk(tmp_path, scenario, client_options={"mode": "auto", "elicitation_callback": answer})
    assert len(seen) == forms and ("NEW: WILL BE DELETED FOR GOOD: 99 of 100" in seen[-1].message) == (forms == 2)
    last = [r["params"] for r in asked(tmp_path) if r["method"] == "continue_recipe"][-1]
    assert last["approved"] and last["plan_id"] == (_change("cut")["plan_id"] if approved == "THE FIRST" else approved)


@pytest.mark.parametrize("mode", ["auto", "legacy"])
def test_a_watch_is_approved_once_with_all_it_may_do(tmp_path, mode):
    seen = []

    async def scenario(client):
        assert not (await client.call_tool("start_watch", {"plan_id": str(tmp_path / "data" / "inbox")})).is_error

    talk(tmp_path, scenario, client_options={"mode": mode, "elicitation_callback": _person(seen=seen)})
    folder = tmp_path / "data" / "inbox"
    assert [p.message for p in seen] == ["\n".join([
        "An AI agent asks to watch a folder and to start work by itself when the files are there.", "", f'Folder watched: "{folder}".',
        "Starts after something in it has changed and then nothing has changed for 5 minute(s), once.", "Gives up after 48 hour(s).",
        "What it does is the recipe mine.", "", "Step 1: Convert the files into a dataset.", "z import: kept.",
        f'Writes: "{folder}_made".', "", f'Step 2: Analyse ("{folder}_made").', "plate: ordinary.",
        f'Writes: "{folder}_made/out".', "Runs on: this computer.", "",
        "Every other setting is read from the files or is All-Well's default.", f'May read: "{folder}".',
        f'May write, and only where nothing is yet: "{folder}_made", "{folder}_made/in".',
        "YOU WILL NOT BE ASKED AGAIN. If anything would be otherwise, or needs an answer, nothing is started.",
        "This computer has to stay on.", "Note: It does not exist yet.", "", "The files in the folder are only read."])]
    assert list(seen[0].requested_schema["properties"]) == ["agree"]


@pytest.mark.parametrize("tool", ["start_recipe", "start_watch"])
@pytest.mark.parametrize("options, says", [
    ({"elicitation_callback": _person("decline")}, f"Nothing was started: {DECLINED}"),
    ({"elicitation_callback": _person("accept", {"agree": False})}, f"Nothing was started: {UNTICKED}"),
    ({}, "this client has no way to ask")])
def test_anything_but_a_yes_starts_no_recipe_and_no_watch(tmp_path, tool, options, says):
    async def scenario(client):
        ask = {"plan_id": str(tmp_path / "data" / "plate")}
        result = await client.call_tool(tool, ask)
        assert result.is_error and says in words(result)
        assert (await client.call_tool(tool, {**ask, "approved": True})).is_error

    talk(tmp_path, scenario, client_options=options)
    assert True not in _starts(tmp_path, tool)


@pytest.mark.parametrize("changes, times", [
    ({"warnings": ["Notes of the images."]}, 1), ({"summary": "1 well(s) at 3 timepoint(s)"}, 2)])
def test_a_job_that_ends_while_a_change_waits_for_an_answer_does_not_ask_again(tmp_path, changes, times):
    """The number of images is then known. Anything else that differs is asked about."""
    seen, plan = [], json.loads(Path(__file__).with_name("_agent_change_plans.json").read_text(encoding="utf-8"))["copy"]
    waits = {"after_jobs": ["j"], "would_write": {**plan["would_write"], "images": None, "about_bytes": None},
             "sources": [{**plan["sources"][0], "made_by_job": "j"}, plan["sources"][1]]}
    place = tmp_path / "data" / "plate"
    place.mkdir(parents=True)
    (place / "plan").write_text(json.dumps(waits))

    async def answer(context, params):
        (place / "plan").write_text(json.dumps({"after_jobs": ["j"], **changes}))
        return await _person(seen=seen)(context, params)

    async def scenario(client):
        assert not (await client.call_tool("start_dataset_change", {"plan_id": str(place)})).is_error

    talk(tmp_path, scenario, client_options={"elicitation_callback": answer})
    assert len(seen) == times and "which job j is still making" in seen[0].message


# ── waiting for a job ───────────────────────────────────────────────────────

def _job(tmp_path, name="one", **status) -> str:
    """A job whose status is what this says, until it is called again."""
    folder = tmp_path / "data" / name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "next").write_text(json.dumps(status))
    (folder / "next").replace(folder / "status")
    return str(folder)


async def _wait(client, job: str, wait_s: float = 30, **more) -> dict:
    result = await client.call_tool("job_status", {"job_id": job, "wait_s": wait_s}, **more)
    assert not result.is_error, words(result)
    return result.structured_content


@pytest.fixture
def looks_often(monkeypatch):
    monkeypatch.setattr(kit, "LOOK_EVERY_S", 0.05)


def test_a_wait_ends_at_once_when_a_recipe_waits_for_the_person(tmp_path, looks_often):
    async def scenario(client):
        got = await _wait(client, _job(tmp_path, state="needs_approval", progress={"stage": "Step 2 waits"}))
        assert got["answered_because"] == "The recipe waits for the person, and for no job. See what_next." and got["waited_s"] < 5

    talk(tmp_path, scenario)


def test_a_wait_ends_when_the_job_does_and_others_are_answered_meanwhile(tmp_path, looks_often):
    told = []

    async def progress(done, total, message):
        told.append((done, total, message))

    async def scenario(client):
        job = _job(tmp_path, state="running", progress={"stage": "Wells"})
        waiting = asyncio.create_task(_wait(client, job, progress_callback=progress))
        await asyncio.sleep(0.5)
        other = await asyncio.wait_for(client.call_tool("describe_dataset", {}), 2)
        assert not other.is_error and not waiting.done()
        _job(tmp_path, state="done", result={"wells": 3})
        got = await asyncio.wait_for(waiting, 5)
        assert (got["state"], got["result"], got["answered_because"]) == ("done", {"wells": 3}, "The job has ended.")
        # One that has ended is not waited for.
        assert (await asyncio.wait_for(_wait(client, job), 2))["state"] == "done"

    talk(tmp_path, scenario)
    assert len(told) >= 3 and {t[1:] for t in told} == {(30, "Wells")} and [t[0] for t in told] == sorted({t[0] for t in told})


def test_a_try_waits_for_its_job_and_answers_with_the_picture(tmp_path, looks_often):
    """The stand-in worker answers field "slow" with the job named by the fov until a job_id is given."""
    told = []

    async def progress(_done, _total, message):
        told.append(message)

    async def scenario(client):
        job = _job(tmp_path, state="running", progress={"stage": "segmenting"})
        waiting = asyncio.create_task(client.call_tool("try_segmentation", {"well": "slow", "fov": job, "settings": {"seg_prob": 0.4}},
                                                       progress_callback=progress))
        await asyncio.sleep(0.5)
        assert not waiting.done()
        _job(tmp_path, state="done")
        got = await asyncio.wait_for(waiting, 5)
        assert not got.is_error, words(got)
        assert got.structured_content["drawn"] and "going" not in got.structured_content and len(got.content) == 2

    talk(tmp_path, scenario)
    assert set(told) == {"segmenting"}
    tried = [r["params"] for r in asked(tmp_path) if r["method"] == "try_segmentation"]
    assert [t.pop("job_id", None) for t in tried] == [None, str(tmp_path / "data" / "one")] and tried[0] == tried[1]


def test_a_try_that_takes_too_long_says_so_and_ends(tmp_path, looks_often, monkeypatch):
    monkeypatch.setattr(images, "TRY_WAIT_S", 0.3)

    async def scenario(client):
        job = _job(tmp_path, state="waiting")
        got = await asyncio.wait_for(client.call_tool("try_segmentation", {"well": "slow", "fov": job}), 5)
        assert not got.is_error and got.structured_content["going"] == {"job_id": job, "state": "waiting", "stage": None}
        assert "Call try_segmentation again with the same arguments" in got.structured_content["what_next"]
        (tmp_path / "secret").mkdir()
        outside = await client.call_tool("try_segmentation", {"well": "slow", "fov": str(tmp_path / "secret")})
        assert outside.is_error and "is not one this server may use" in words(outside)
        file = await client.call_tool("try_segmentation", {"image": str(tmp_path / "secret")})
        assert file.is_error and "is outside the folders" in words(file)

    talk(tmp_path, scenario)


def _opens(tmp_path):
    return [r["params"]["path"] for r in asked(tmp_path) if r["method"] == "open_dataset"]


def test_a_dataset_that_loads_for_long_is_waited_for_over_several_calls(tmp_path, looks_often, monkeypatch):
    """Claude Desktop gives up a call that lasts as long as a full plate takes to load."""
    monkeypatch.setattr(kit, "OPEN_WAIT_S", 0.3)
    (tmp_path / "data" / "slow").mkdir(parents=True)
    slow, other = str(tmp_path / "data" / "slow"), str(tmp_path / "data" / "plate")

    async def scenario(client):
        first = (await client.call_tool("open_dataset", {"path": slow})).structured_content
        assert first["loading"]["path"] == slow and "Call open_dataset again" in first["what_next"] and "open" not in first
        assert "Do not end your turn, ask the person whether to wait" in first["what_next"], "nobody should have to remind it"
        early = await client.call_tool("draw_plot", {"kind": "Bar Plots", "channel": "gfp"})
        assert early.is_error and "slow is still loading" in words(early) and "Call draw_plot again" in words(early)
        meanwhile = await client.call_tool("open_dataset", {"path": other})
        assert meanwhile.is_error or meanwhile.structured_content.get("open") == other
        while "loading" in (got := (await client.call_tool("open_dataset", {"path": slow})).structured_content):
            pass
        assert got["open"] == slow

    talk(tmp_path, scenario)
    assert "draw_plot" not in [r["method"] for r in asked(tmp_path)]


def test_a_load_whose_answer_nobody_fetched_is_the_next_requests_dataset(tmp_path, looks_often, monkeypatch):
    monkeypatch.setattr(kit, "OPEN_WAIT_S", 0.1)
    (tmp_path / "data" / "slow").mkdir(parents=True)
    slow = str(tmp_path / "data" / "slow")

    async def scenario(client):
        assert "loading" in (await client.call_tool("open_dataset", {"path": slow})).structured_content
        monkeypatch.setattr(kit, "OPEN_WAIT_S", 30.0)
        got = await client.call_tool("describe_dataset", {})
        assert got.structured_content["open"] == slow
        # And opening it again now reads it afresh.
        assert (await client.call_tool("open_dataset", {"path": slow})).structured_content["open"] == slow

    talk(tmp_path, scenario)
    assert _opens(tmp_path) == [slow, slow]


def test_an_answer_nobody_fetched_is_not_given_long_after(tmp_path, looks_often, monkeypatch):
    monkeypatch.setattr(kit, "OPEN_WAIT_S", 0.1)
    (tmp_path / "data" / "slow").mkdir(parents=True)
    slow = str(tmp_path / "data" / "slow")

    async def scenario(client):
        assert "loading" in (await client.call_tool("open_dataset", {"path": slow})).structured_content
        await asyncio.sleep(1.5)
        monkeypatch.setattr(kit, "OPENED_KEPT_S", 0.0)
        assert "loading" in (await client.call_tool("open_dataset", {"path": slow})).structured_content

    talk(tmp_path, scenario)
    assert _opens(tmp_path) == [slow, slow]


def test_a_dataset_that_is_loaded_again_after_a_crash_is_waited_for_too(tmp_path, looks_often, monkeypatch):
    monkeypatch.setattr(kit, "OPEN_WAIT_S", 0.3)
    (tmp_path / "data" / "slow").mkdir(parents=True)
    slow = str(tmp_path / "data" / "slow")

    async def scenario(client):
        while "loading" in (await client.call_tool("open_dataset", {"path": slow})).structured_content:
            pass
        assert (await client.call_tool("draw_plot", {"kind": "Bar Plots", "channel": "die"})).is_error
        waited = await client.call_tool("describe_dataset", {})
        assert waited.is_error and "still loading" in words(waited)
        while (got := await client.call_tool("describe_dataset", {})).is_error:
            assert "still loading" in words(got)
        told = got.structured_content["server_notices"]
        assert got.structured_content["open"] == slow and "started again" in told[0] and told[1] == f"{slow} was reopened after that restart."

    talk(tmp_path, scenario)
    # Asked for, then for the plot's one more try (a read whose worker stops at once is sent again), then for describe_dataset.
    assert _opens(tmp_path) == [slow] * 3


def test_an_image_outside_the_allowed_folders_is_not_opened_in_any_panel(tmp_path):
    async def scenario(client):
        (tmp_path / "secret.png").write_bytes(b"x")
        inside = str(tmp_path / "data" / "plate")
        got = await client.call_tool("edit_image", {"panels": [{"file": inside}, {"file": str(tmp_path / "secret.png")}]})
        assert got.is_error and "is outside the folders" in words(got)
        away = await client.call_tool("save_image", {"panels": [{"file": inside}], "destination": str(tmp_path / "out.png")})
        assert away.is_error and "is outside the folders" in words(away)

    talk(tmp_path, scenario)
    assert not {"edit_image", "save_image"} & {r["method"] for r in asked(tmp_path)}


def test_a_picture_is_named_for_what_it_is():
    made = kit.with_its_pictures("field_image", {"png": "/9j/4AAQ", "more_png": ["iVBORw0K"], "drawn": {}})
    assert [part.mime_type for part in made.content if part.type == "image"] == ["image/jpeg", "image/png"]


def test_the_states_of_a_job_that_goes_on_are_the_workers():
    from agent import jobs

    assert set(images.GOING) == jobs.LIVE


def test_a_wait_that_is_over_says_that_the_job_goes_on(tmp_path, looks_often):
    async def scenario(client):
        began = time.monotonic()
        got = await _wait(client, _job(tmp_path, state="running"), 1)
        assert 1 <= time.monotonic() - began < 3 and (got["state"], got["waited_s"]) == ("running", 1)
        assert got["answered_because"] == "The 1 s are over and the job is still going. Call again to go on waiting."
        at_once = await client.call_tool("job_status", {"job_id": str(tmp_path / "data" / "one")})
        assert at_once.structured_content["state"] == "running" and "answered_because" not in at_once.structured_content

    talk(tmp_path, scenario)


def test_what_is_to_be_acted_on_ends_a_wait_once(tmp_path, looks_often):
    """The first well that fails, then twice as many as were last told of, and a stop that somebody else asked for."""
    async def scenario(client):
        job, short = _job(tmp_path, state="running"), []

        async def ends_when(state="running", wells=()) -> bool:
            _job(tmp_path, state="running", progress={"attention": list(short)})
            waiting = asyncio.create_task(_wait(client, job, 1))
            await asyncio.sleep(0.3)
            short.extend(wells)
            _job(tmp_path, state=state, progress={"attention": list(short)})
            return (await waiting)["answered_because"].startswith("Something changed")

        assert [await ends_when(), await ends_when(wells=["A01 failed"]), await ends_when(), await ends_when(wells=["A02 failed"]),
                await ends_when(wells=["A03 failed"]), await ends_when(wells=["A04", "A05", "A06"]),
                await ends_when(state="stopping")] == [False, True, False, True, False, True, True]
        _job(tmp_path, state="stopping", progress={"attention": short})
        assert (await _wait(client, job, 0.5))["answered_because"].startswith("The 0.5 s are over")

    talk(tmp_path, scenario)


def test_a_stop_the_agent_asked_for_itself_does_not_end_the_wait_for_its_end(tmp_path, looks_often):
    async def scenario(client):
        job = _job(tmp_path, state="stopping")
        await client.call_tool("stop_job", {"job_id": job})
        assert (await _wait(client, job, 0.5))["answered_because"].startswith("The 0.5 s are over")

    talk(tmp_path, scenario)


def test_a_wait_outlasts_a_worker_that_is_busy(tmp_path, looks_often):
    async def scenario(client):
        job = _job(tmp_path, state="running")
        busy = asyncio.create_task(client.call_tool("draw_plot", {"kind": "Bar Plots", "channel": "slow"}))
        await asyncio.sleep(0.1)
        unknown = await client.call_tool("job_status", {"job_id": job, "wait_s": 0.3})
        assert unknown.is_error and "All-Well was busy with another call for 0.3 s" in words(unknown)
        await busy
        waiting = asyncio.create_task(_wait(client, job, 0.5))
        await asyncio.sleep(0.2)
        busy = asyncio.create_task(client.call_tool("draw_plot", {"kind": "Bar Plots", "channel": "slow"}))
        assert (await waiting)["state"] == "running" and not busy.done()
        await busy

    talk(tmp_path, scenario)


def test_a_client_that_gives_up_ends_the_wait(tmp_path, looks_often):
    async def scenario(client):
        waiting = asyncio.create_task(_wait(client, _job(tmp_path, state="running")))
        await asyncio.sleep(0.4)
        waiting.cancel()
        with pytest.raises(asyncio.CancelledError):
            await waiting
        await asyncio.sleep(0.3)
        before = len(asked(tmp_path))
        assert before >= 2
        await asyncio.sleep(0.5)
        assert len(asked(tmp_path)) == before, "the server went on asking about the job"

    talk(tmp_path, scenario)


def test_a_restart_during_a_wait_is_said(tmp_path, looks_often):
    async def scenario(client):
        waiting = asyncio.create_task(_wait(client, _job(tmp_path, state="running")))
        await asyncio.sleep(0.3)
        await client.call_tool("draw_plot", {"kind": "Bar Plots", "channel": "die"})
        got = await asyncio.wait_for(waiting, 10)
        assert got["state"] == "running" and got["answered_because"].startswith("All-Well was started again")
        assert len(got["server_notices"]) == 1

    talk(tmp_path, scenario)


def test_a_later_session_finds_its_jobs_and_only_those_it_may_see(tmp_path):
    jobs = [{"job_id": name, "folder": str(tmp_path / name / "plate")} for name in ("data", "secret")]
    (tmp_path / "jobs.json").write_text(json.dumps(jobs))

    async def scenario(client):
        result = await client.call_tool("job_status", {})
        assert result.structured_content == {"jobs": jobs[:1]}
        for bad in ({"wait_s": 5}, {"job_id": "x", "wait_s": 111}, {"job_id": "x", "wait_s": -1}):
            assert (await client.call_tool("job_status", bad)).is_error

    talk(tmp_path, scenario)


def test_the_instructions_are_whole_in_a_client_that_cuts_them_and_say_how_to_wait():
    said = " ".join(INSTRUCTIONS.split())
    assert len(INSTRUCTIONS) < 4096, "Claude Code cuts them there"
    assert f"call job_status with its job_id and wait_s {server.LONGEST_WAIT_S}:" in said
    assert "A job goes on when this session ends." in said and "list_jobs has every job, also of earlier sessions" in said


# ── the report, and the person's approval to replace one ────────────────────

def _exports(tmp_path) -> list[tuple]:
    return [(r["params"].get("replace", False), r["params"].get("approved", False)) for r in asked(tmp_path)
            if r["method"] == "export_report"]


def _export(tmp_path, client_options, **arguments):
    got = []

    async def scenario(client):
        got.append(await client.call_tool("export_report", arguments))

    talk(tmp_path, scenario, client_options=client_options)
    return got[0]


@pytest.mark.parametrize("mode", ["auto", "legacy"])
def test_a_new_report_is_written_without_a_question(tmp_path, mode):
    """Also by a client that could not ask one."""
    result = _export(tmp_path, {"mode": mode}, destination=str(tmp_path / "data" / "new.pdf"))
    assert not result.is_error, words(result)
    assert _exports(tmp_path) == [(False, False)]


@pytest.mark.parametrize("mode", ["auto", "legacy"])
def test_the_person_is_asked_before_a_report_is_replaced(tmp_path, mode):
    seen = []
    path = (tmp_path / "data").resolve() / "earlier.pdf"
    result = _export(tmp_path, {"mode": mode, "elicitation_callback": _person(seen=seen)}, destination=str(path), replace=True)
    assert not result.is_error, words(result)
    assert [p.message for p in seen] == ["\n".join([
        "An AI agent asks to write over an earlier report of All-Well's.", "", f'WILL BE WRITTEN OVER: "{path}".',
        "Written: 2026-05-01 10:00:00 (1.2 MB).", "With a report of 2 saved plot(s): GFP at 48 h, Dose?Written: never.", "",
        "The dataset and its saved plots are not changed."])]
    assert _exports(tmp_path)[-1] == (True, True) and set(_exports(tmp_path)[:-1]) == {(True, False)}


def test_replacing_where_nothing_is_asks_nothing_and_may_not_replace(tmp_path):
    """What appears at the path in the meantime is not something the person agreed to lose."""
    seen = []
    result = _export(tmp_path, {"elicitation_callback": _person(seen=seen)}, destination=str(tmp_path / "data" / "new.pdf"),
                     replace=True)
    assert not result.is_error and seen == [], words(result)
    assert _exports(tmp_path)[-1] == (False, False)


@pytest.mark.parametrize("person, why", _no("replace"))
@pytest.mark.parametrize("mode", ["auto", "legacy"])
def test_anything_but_a_yes_replaces_nothing(tmp_path, person, why, mode):
    result = _export(tmp_path, {"mode": mode, "elicitation_callback": _person(*person)},
                     destination=str(tmp_path / "data" / "earlier.pdf"), replace=True)
    assert result.is_error and f"Nothing was written: {why} The earlier report is as it was." in words(result)
    assert set(_exports(tmp_path)) == {(True, False)}


def test_a_client_that_cannot_ask_replaces_nothing(tmp_path):
    result = _export(tmp_path, {}, destination=str(tmp_path / "data" / "earlier.pdf"), replace=True)
    assert result.is_error and "Write the report under a new name instead" in words(result)
    assert _exports(tmp_path) == []


@pytest.mark.parametrize("claim", [{"approved": True}, {"approval": {"action": "accept", "data": {"replace": True}}}])
def test_an_agent_cannot_say_that_the_person_agreed_to_a_replacement(tmp_path, claim):
    result = _export(tmp_path, {"elicitation_callback": _person()}, destination=str(tmp_path / "data" / "earlier.pdf"),
                     replace=True, **claim)
    assert result.is_error and next(iter(claim)) in words(result)
    assert _exports(tmp_path) == []


@pytest.mark.parametrize("replace", [False, True])
def test_a_report_stays_inside_the_allowed_folders(tmp_path, replace):
    (tmp_path / "secret").mkdir()
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "link").symlink_to(tmp_path / "secret")
    for place in ("secret/r.pdf", "data/link/r.pdf"):
        result = _export(tmp_path, {"elicitation_callback": _person()}, destination=str(tmp_path / place), replace=replace)
        assert result.is_error and "is outside the folders" in words(result), place
    assert _exports(tmp_path) == []


def test_the_instructions_do_not_claim_that_nothing_is_written():
    said = " ".join(INSTRUCTIONS.split())
    assert ("start_conversion, start_run and start_dataset_change write files, and only after the person has approved it on "
            "their own screen.") in said
    assert ("save_groups, save_cell_rules, save_ratios, save_spot_counts, save_triage, save_cell_list, save_plot, remove_saved_plot and save_nanowell_settings change what is saved with the "
            "open dataset") in said
    assert "They are refused while an All-Well window on this computer has it open" in said
    assert "analysed dataset and change none" not in INSTRUCTIONS


# ── the picture in the chat ──────────────────────────────────────────────────

#: The files that register tools: ``server.py`` and the modules of ``tools``. A scan of one file alone would not see a
#: tool that lives in another.
TOOL_SOURCES = [Path(server.__file__), *sorted(Path(server.__file__).with_name("tools").glob("*.py"))]


def _nodes_of_the_tools():
    return (node for path in TOOL_SOURCES for node in ast.walk(parse_source(path)))


#: Every tool whose answer has a picture, as the server's own code says it: a new one that is not shown in the chat fails here.
DRAWS = {fn.name for fn in _nodes_of_the_tools() if isinstance(fn, ast.AsyncFunctionDef)
         and fn.name in METHODS and any(isinstance(c, ast.Call) and getattr(c.func, "id", "") in ("picture", "with_its_pictures") for c in ast.walk(fn))}


def test_what_draws_names_the_page_that_shows_it_and_the_page_is_there(tmp_path):
    from agent.mcp_server import picture_view

    async def scenario(client):
        named = {t.name: t.meta["ui"]["resourceUri"] for t in (await client.list_tools()).tools if t.meta and "ui" in t.meta}
        assert {"draw_plot", "edit_image", "nanowell_anchor_view", "try_segmentation", "explain_value"} <= set(named)
        assert set(named) == DRAWS
        page, = (await client.read_resource(*set(named.values()))).contents
        assert (page.mime_type, page.text) == ("text/html;profile=mcp-app", picture_view.PAGE)
        assert "http" not in page.text, "it loads nothing from anywhere"

    talk(tmp_path, scenario)


# ── the manual and the prompts ──────────────────────────────────────────────

def test_the_manual_is_readable_by_section(tmp_path):
    async def scenario(client):
        listing = (await client.read_resource("allwell://manual")).contents[0].text
        assert "- Bar Plots: allwell://manual/bar-plots\n" in listing
        section = (await client.read_resource("allwell://manual/bar-plots")).contents[0].text
        assert section.lstrip("#").startswith(" Bar Plots\n")
        with pytest.raises(Exception, match="no section 'nope'"):
            await client.read_resource("allwell://manual/nope")

    talk(tmp_path, scenario)


def test_the_prompts_name_only_tools_that_are_offered(tmp_path):
    async def scenario(client):
        assert [p.name for p in (await client.list_prompts()).prompts] == ["check_plate", "dose_response"]
        got = await client.get_prompt("dose_response", {"path": "/p", "channel": "gfp", "variable": "Dose"})
        text = got.messages[0].content.text
        assert "channel 'gfp' and variable 'Dose'" in text and "/p" in text

    talk(tmp_path, scenario)

    server = build_server(None, None, Hello("0", tuple(m for m in METHODS if m != "run_errors")))
    assert [p.name for p in asyncio.run(server.list_prompts())] == ["dose_response"]


# ── the process itself ──────────────────────────────────────────────────────

@pytest.fixture
def launch(tmp_path):
    """``python -m agent.mcp_server`` with its real flags. The "app python" is a script that starts the fake, and
    records that it was given ``allwell_agent.py`` to run."""
    (tmp_path / "data" / "plate").mkdir(parents=True)
    python = tmp_path / "app-python"

    def command(hello: str = "all") -> list[str]:
        python.write_text(f'#!/bin/sh\necho "$1" > "{tmp_path}/ran"\n'
                          f'exec "{sys.executable}" "{FAKE}" "{tmp_path}/journal" {hello}\n')
        python.chmod(0o755)
        return [sys.executable, "-m", "agent.mcp_server", "--app-python", str(python),
                "--allow", str(tmp_path / "data"), "--log-dir", str(tmp_path / "logs")]

    return command


def test_a_client_over_real_standard_input_and_output(tmp_path, launch):
    command = launch()

    async def body():
        params = StdioServerParameters(command=command[0], args=command[1:], cwd=str(REPO))
        async with Client(params) as client:
            assert [t.name for t in (await client.list_tools()).tools] == OFFERED
            opened = await client.call_tool("open_dataset", {"path": str(tmp_path / "data" / "plate")})
            assert opened.structured_content["open"] == str((tmp_path / "data" / "plate").resolve())
            drawn = await client.call_tool("draw_plot", {"kind": "Bar Plots", "channel": "big"})
            assert len(drawn.content[0].data) == 320_000

    asyncio.run(asyncio.wait_for(body(), 60))
    assert (tmp_path / "ran").read_text().strip() == str(REPO / "allwell_agent.py")
    assert "the fake worker's log line" in (tmp_path / "logs" / "worker.log").read_text()
    assert journal(tmp_path)[-1] == "left politely"
    assert gone(pids(tmp_path)[0])


def _mid_request(tmp_path, launch) -> subprocess.Popen:
    """The server, driven by hand, with a request running in the worker that would take a minute."""
    server = subprocess.Popen(launch(), cwd=REPO, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    def send(**message) -> None:
        server.stdin.write((json.dumps({"jsonrpc": "2.0", **message}) + "\n").encode())
        server.stdin.flush()

    send(id=1, method="initialize", params={"protocolVersion": "2025-06-18", "capabilities": {},
                                            "clientInfo": {"name": "t", "version": "0"}})
    assert json.loads(server.stdout.readline())["result"]["serverInfo"]["name"] == "allwell"
    send(method="notifications/initialized")
    send(id=2, method="tools/call", params={"name": "draw_plot", "arguments": {"kind": "Bar Plots", "channel": "hang"}})
    deadline = time.monotonic() + 20
    while not asked(tmp_path) and time.monotonic() < deadline:
        time.sleep(0.02)
    assert asked(tmp_path)[0]["method"] == "draw_plot"
    return server


@pytest.mark.parametrize("how", ["the client closes the pipe", "SIGTERM", "SIGINT"])
def test_ending_the_server_mid_request_leaves_no_worker(tmp_path, launch, how):
    server = _mid_request(tmp_path, launch)
    if how.startswith("SIG"):
        server.send_signal(getattr(signal, how))
        assert server.wait(timeout=5) == -getattr(signal, how)
    else:
        server.stdin.close()
        # A client waits two seconds before it kills the server.
        assert server.wait(timeout=2) == 0
    assert gone(pids(tmp_path)[0], within_s=1)
    rest = [json.loads(line) for line in server.stdout.read().splitlines()]       # raises on anything that is not MCP
    assert all(m["jsonrpc"] == "2.0" for m in rest)


def test_a_server_whose_worker_does_not_start_says_why_and_stops(tmp_path, launch):
    ran = subprocess.run(launch("exit"), cwd=REPO, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)
    assert ran.returncode == 1 and ran.stdout == ""
    assert "All-Well's MCP server did not start. All-Well did not start: it stopped (exit code 4)." in ran.stderr
    assert "Traceback" not in ran.stderr


# ── suspending and resuming a run ───────────────────────────────────

def test_only_a_job_and_a_dataset_of_the_allowed_folders_are_suspended_and_resumed(tmp_path):
    (tmp_path / "data" / "plate").mkdir(parents=True)

    async def scenario(client):
        assert (await client.call_tool("suspend_job", {"job_id": str(tmp_path / "secret" / "job")})).is_error
        assert not (await client.call_tool("plan_resume", {"path": str(tmp_path / "data" / "plate")})).is_error
        (tmp_path / "data" / "plate" / "plan").write_text(json.dumps({"folders": {"scratch": str(tmp_path / "secret")}}))
        assert (await client.call_tool("plan_resume", {"path": str(tmp_path / "data" / "plate")})).is_error

    talk(tmp_path, scenario)
    assert "suspend_job" not in [r["method"] for r in asked(tmp_path)]


# ── a node kept between runs ────────────────────────────────────────────────

@pytest.mark.parametrize("mode", ["auto", "legacy"])
def test_the_person_reads_what_node_is_asked_for_and_only_they_say_yes(tmp_path, mode):
    seen = []

    async def scenario(client):
        result = await client.call_tool("request_node", {"run_on": "hpc"})
        assert not result.is_error, words(result)

    talk(tmp_path, scenario, client_options={"mode": mode, "elicitation_callback": _person(seen=seen)})
    (form,) = seen
    assert form.message.splitlines() == [
        "An AI agent asks to request a node on hpc and keep it between runs.", "",
        "Host: login.example.org.", "Partition: gpu.", "Asked for: 1 GPU(s), 8 CPUs, 64G of memory.",
        "Time limit: 24 h, after which the cluster ends the node, even if a run is on it.",
        "Released when no run has used it for 30 min.",
        "Also released when you or the agent release it, and a few minutes after this computer stops or loses its connection. "
        "Closing All-Well or the agent does not release it.",
        "If no node is free: it waits in the queue for at most 90 min.",
        "Runs on this host, the agent's and your own, use this node, one at a time.", "",
        "A node costs what the cluster charges while it is kept, also when nothing runs on it."]
    last = [r["params"] for r in asked(tmp_path) if r["method"] == "request_node"][-1]
    assert last == {"run_on": "hpc", "plan_id": _asked_node()["plan_id"], "approved": True}


def test_a_node_that_no_rule_ends_early_says_so(tmp_path):
    seen = []
    (tmp_path / "node.json").write_text(json.dumps({
        "run_on": {**_asked_node()["run_on"], "partition": None, "cpus": None, "gpus": None}, "memory": None, "whole_node": True,
        "idle_release_min": 0, "queue_wait_min": 0, "time_limit_min": 90}))

    async def scenario(client):
        await client.call_tool("request_node", {"run_on": "hpc"})

    talk(tmp_path, scenario, client_options={"elicitation_callback": _person(seen=seen)})
    form = seen[0].message
    assert "Partition: the default of the cluster." in form and "Asked for: the whole node for itself." in form
    assert "NOT RELEASED WHEN IDLE" in form and "waits in the queue with no limit" in form and "Time limit: 90 min," in form
    assert "Released when no run" not in form


@pytest.mark.parametrize("person", [("decline",), ("cancel",), ("accept", {"agree": False}), ("accept", {})])
def test_no_node_is_asked_for_without_the_persons_yes(tmp_path, person):
    async def scenario(client):
        result = await client.call_tool("request_node", {"run_on": "hpc"})
        assert result.is_error and "Nothing was started" in words(result)

    talk(tmp_path, scenario, client_options={"elicitation_callback": _person(*person)})
    assert set(_starts(tmp_path, "request_node")) == {False}


def test_a_client_that_cannot_ask_gets_no_node_and_is_told_where_the_person_can(tmp_path):
    async def scenario(client):
        result = await client.call_tool("request_node", {"run_on": "hpc"})
        assert result.is_error and "request the node in All-Well themselves, in Manage Remotes" in words(result)

    talk(tmp_path, scenario)
    assert _starts(tmp_path, "request_node") == []


RUN_THERE = {"run_on": "hpc", "folders": ["runs/run-0123456789abcdef", "datasets/0123456789abcdef"]}


@pytest.mark.parametrize("mode", ["auto", "legacy"])
def test_the_person_reads_what_is_deleted_on_a_host_and_only_they_say_yes(tmp_path, mode):
    seen, agrees = [], _person()

    async def answers(context, params):
        # Changed while the form is open: what they approved is what they saw, and All-Well refuses the rest by its id.
        seen.append(params)
        (tmp_path / "storage.json").write_text(json.dumps({"plan_id": "another"}))
        return await agrees(context, params)

    async def scenario(client):
        await client.call_tool("delete_host_storage", RUN_THERE)

    talk(tmp_path, scenario, client_options={"mode": mode, "elicitation_callback": answers})
    assert seen[0].message.splitlines() == [
        "An AI agent asks to DELETE 2 folder(s), 1.2 GB, that All-Well keeps on hpc.", "",
        "Host: login.example.org.", "In: ~/allwell-staging.",
        "runs/run-0123456789abcdef: 1.2 GB, a run of plate 7, last used 2026-10-02 11:00, ITS RESULTS WERE NEVER CONFIRMED AS "
        'DOWNLOADED, results on this computer go to "/data/plate 7/out", MARKED TO BE KEPT in All-Well.',
        "datasets/0123456789abcdef: 2 B, the uploaded images of a plate it has no name for, last used 2026-10-02 11:00.", "",
        "1 run folder(s) hold results All-Well never confirmed as downloaded.",
        "Made from another computer (bench-pc). Whether a run there still needs them is not known here.",
        "Your images and results on this computer are not touched. A folder found in use at that moment is left alone.", "",
        "This cannot be undone."]
    last = [r["params"] for r in asked(tmp_path) if r["method"] == "delete_host_storage"][-1]
    assert last == {**RUN_THERE, "plan_id": _asked_storage()["plan_id"], "approved": True}


@pytest.mark.parametrize("person", [("decline",), ("cancel",), ("accept", {"agree": False}), ("accept", {}), None])
def test_nothing_is_deleted_on_a_host_without_the_persons_yes(tmp_path, person):
    async def scenario(client):
        result = await client.call_tool("delete_host_storage", RUN_THERE)
        assert result.is_error and ("Nothing was started" if person else "with Storage in Manage Remotes") in words(result)

    talk(tmp_path, scenario, client_options={"elicitation_callback": _person(*person)} if person else {})
    assert set(_starts(tmp_path, "delete_host_storage")) == ({False} if person else set())


COUNTS = {"channel": "rfp", "threshold": 20.5}


@pytest.mark.parametrize("mode", ["auto", "legacy"])
def test_the_person_reads_which_counts_are_written_over_and_only_they_say_yes(tmp_path, mode):
    seen, agrees = [], _person()

    async def answers(context, params):
        seen.append(params)             # changed while the form is open: the approval is for what they saw
        (tmp_path / "counts.json").write_text(json.dumps({"plan_id": "another"}))
        return await agrees(context, params)

    async def scenario(client):
        await client.call_tool("save_spot_counts", COUNTS)

    talk(tmp_path, scenario, client_options={"mode": mode, "elicitation_callback": answers})
    assert seen[0].message.splitlines() == [
        "An AI agent asks to count the smFISH spots of every cell and WRITE the counts into 3 table(s), one for each of 3 well(s).", "",
        'Dataset: "/data/plate 7/out".', "Channel: rfp.", "Threshold: 20.5.", "Columns written: rfp_smfish_count.",
        "WRITTEN OVER, the counts of rfp there now in 2 well(s): A01, B02.",
        "The dataset records the threshold 12.25 for them. Counting again at 12.25 brings them back, "
        "unless an older All-Well made them: with two smFISH channels it could count the first one's images for both.",
        "Not counted, for want of images, 1 well(s): C03.", "",
        "Every plot, gate and filter that uses these counts changes with them. Your images and the other columns are not touched."]
    last = [r["params"] for r in asked(tmp_path) if r["method"] == "save_spot_counts"][-1]
    assert last == {**COUNTS, "plan_id": _asked_counts()["plan_id"], "approved": True}


@pytest.mark.parametrize("person", [("decline",), ("cancel",), ("accept", {"agree": False}), ("accept", {}), None])
def test_no_counts_are_written_without_the_persons_yes(tmp_path, person):
    async def scenario(client):
        result = await client.call_tool("save_spot_counts", COUNTS)
        assert result.is_error and ("Nothing was started" if person else "on the smFISH page in All-Well themselves") in words(result)

    talk(tmp_path, scenario, client_options={"elicitation_callback": _person(*person)} if person else {})
    assert set(_starts(tmp_path, "save_spot_counts")) == ({False} if person else set())


def test_the_form_about_counts_says_when_they_are_gone_for_good_and_when_there_are_none():
    form = server.counts_question({**_asked_counts(), "threshold_before": None, "also": "rfp_smfish_spots3d", "wells_without_images": []})
    assert "never recorded. THEY CANNOT BE BROUGHT BACK." in form and "brings them back" not in form
    assert "Columns written: rfp_smfish_count and rfp_smfish_spots3d." in form and "want of images" not in form
    # A recorded threshold with no counts there: the threshold is of no counts that could be lost.
    form = server.counts_question({**_asked_counts(), "wells_with_counts": []})
    assert "No well has counts of rfp yet, so none are lost." in form and "WRITTEN OVER" not in form and "12.25" not in form


def test_a_job_about_no_folder_is_one_this_server_may_use(tmp_path):
    """The one that keeps a node. One about a folder outside stays out of reach."""
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "job").mkdir()
    (tmp_path / "jobs.json").write_text(json.dumps([{"job_id": "node-1", "folder": None}, {"job_id": "x-2", "folder": str(tmp_path / "elsewhere")}]))
    (tmp_path / "data" / "job" / "status").write_text(json.dumps({"folder": None}))
    outside = tmp_path / "elsewhere"

    async def scenario(client):
        assert not (await client.call_tool("release_node", {"job_id": str(tmp_path / "data" / "job")})).is_error
        assert (await client.call_tool("release_node", {"job_id": str(outside)})).is_error
        jobs = json.loads(words(await client.call_tool("job_status", {})))["jobs"]
        assert [j["job_id"] for j in jobs] == ["node-1"]

    talk(tmp_path, scenario)
    assert [r["method"] for r in asked(tmp_path)].count("release_node") == 1


@pytest.mark.parametrize("mode", ["auto", "legacy"])
def test_a_node_changed_while_the_form_is_open_is_asked_for_as_the_person_saw_it(tmp_path, mode):
    """With the id of what they saw, so that All-Well refuses it."""
    agrees = _person()

    async def answers(context, params):
        (tmp_path / "node.json").write_text(json.dumps({"plan_id": "another", "time_limit_min": 9000}))
        return await agrees(context, params)

    async def scenario(client):
        await client.call_tool("request_node", {"run_on": "hpc"})

    talk(tmp_path, scenario, client_options={"mode": mode, "elicitation_callback": answers})
    last = [r["params"] for r in asked(tmp_path) if r["method"] == "request_node"][-1]
    assert last["approved"] and last["plan_id"] == _asked_node()["plan_id"]


def test_a_loaded_dataset_comes_with_what_the_person_can_ask_for(tmp_path):
    """Said when it has loaded, whichever call that is, and not by the tool that lists the same again."""
    async def scenario(client):
        got = await client.call_tool("open_dataset", {"path": str(tmp_path / "data" / "plate")})
        told = got.structured_content["tell_the_person"]
        assert "plate briefing" in told and "value is high or low" in told and "lab's habits" in told and "start none unasked" in told
        assert "tell_the_person" not in (await client.call_tool("describe_dataset", {})).structured_content

    talk(tmp_path, scenario)


def test_a_value_explained_without_a_picture_is_still_an_answer(tmp_path):
    async def scenario(client):
        asked_for = {"well": "B02", "channel": "gfp", "timepoint_h": 48.0}
        shown = await client.call_tool("explain_value", asked_for)
        assert any(c.type == "image" for c in shown.content) and not shown.is_error

    talk(tmp_path, scenario)


def test_a_picture_the_client_kept_back_is_read_by_the_page_from_the_server(tmp_path, monkeypatch):
    from agent.mcp_server import picture_view
    monkeypatch.setattr(kit, "SENT", {})
    monkeypatch.setattr(kit, "MOST_SENT", 2)
    old = {"png": "/9j/4AAQ", "drawn": {}, "picture_files": ["C:\\Users\\x\\old-1.jpg"]}
    kit.with_its_pictures("draw_plot", old)
    kit.with_its_pictures("draw_plot", {"png": "iVBORw0K", "more_png": ["/9j/4AAQ"], "drawn": {}, "picture_files": ["/p/a-1.png", "/p/a-2.jpg"]})

    async def scenario(client):
        for name, data in (("a-1.png", "iVBORw0K"), ("a-2.jpg", "/9j/4AAQ")):
            page, = (await client.read_resource(picture_view.PICTURE.format(name=name))).contents
            assert page.blob == data
        with pytest.raises(Exception, match="not one of the last 2"):
            await client.read_resource(picture_view.PICTURE.format(name="old-1.jpg"))

    talk(tmp_path, scenario)


def test_no_wait_is_as_long_as_the_shortest_limit_of_a_client():
    """Cut off at 60 s, a model takes the server for hung and gives up (seen with a real one)."""
    assert max(server.LONGEST_WAIT_S, images.TRY_WAIT_S, kit.OPEN_WAIT_S) <= 50


def test_what_is_not_about_the_dataset_says_that_one_is_loading_and_leaves_its_answer(tmp_path, looks_often, monkeypatch):
    monkeypatch.setattr(kit, "OPEN_WAIT_S", 0.1)
    (tmp_path / "data" / "slow").mkdir(parents=True)
    slow = str(tmp_path / "data" / "slow")

    async def scenario(client):
        assert "loading" in (await client.call_tool("open_dataset", {"path": slow})).structured_content
        early = await client.call_tool("list_jobs", {}) if "list_jobs" in server.METHODS else await client.call_tool("job_status", {})
        assert early.is_error and "slow is still loading" in words(early)
        monkeypatch.setattr(kit, "OPEN_WAIT_S", 30.0)
        assert not (await client.call_tool("show_pictures", {})).is_error
        assert (await client.call_tool("open_dataset", {"path": slow})).structured_content["open"] == slow

    talk(tmp_path, scenario)
    assert _opens(tmp_path) == [slow], "the plate is not loaded twice"


# ── asked in a window of All-Well's own ──────────────────────────────────────

#: Stands in for ``allwell_agent.py --ask-the-person``: writes down what it was asked and answers what ``answer`` says once it is there.
WINDOW = """
import json, pathlib, sys, time
here = pathlib.Path(sys.argv[1])
asked = json.loads(sys.stdin.readline())
with (here / "asked").open("a") as f: f.write(json.dumps(asked) + "\\n")
while not (here / "answer").exists(): time.sleep(0.02)
print((here / "answer").read_text(), flush=True)
"""


def _with_windows(tmp_path, scenario, answer: str | None, monkeypatch, wait_s: float = 20.0, **client_options):
    from agent.mcp_server import approval_windows as W

    (tmp_path / "data" / "plate").mkdir(parents=True, exist_ok=True)
    (tmp_path / "window.py").write_text(WINDOW)
    if answer is not None:
        (tmp_path / "answer").write_text(answer)
    monkeypatch.setattr(W, "WAIT_S", wait_s)

    async def body():
        worker = Supervisor([sys.executable, str(FAKE), str(tmp_path / "journal"), "all"], tmp_path / "log")
        windows = W.ApprovalWindows([sys.executable, str(tmp_path / "window.py"), str(tmp_path)])
        try:
            built = build_server(worker, Allowed([str(tmp_path / "data")]), await worker.start(), windows)
            async with Client(built, **client_options) as client:
                await scenario(client)
        finally:
            await windows.close()
            await worker.close()
            build_server(None, None, Hello("0", ()))        # the next test's server has no windows

    asyncio.run(asyncio.wait_for(body(), 60))
    asked = tmp_path / "asked"
    return [json.loads(line) for line in asked.read_text().splitlines()] if asked.exists() else []


@pytest.mark.parametrize("mode", ["auto", "legacy"])
def test_a_client_without_forms_has_the_person_asked_in_a_window(tmp_path, monkeypatch, mode):
    async def scenario(client):
        result = await client.call_tool("start_run", _run_args(tmp_path))
        assert not result.is_error, words(result)

    asked, = _with_windows(tmp_path, scenario, "yes", monkeypatch, mode=mode)
    seen: list = []

    async def by_form(client):
        await client.call_tool("start_run", _run_args(tmp_path))

    talk(tmp_path, by_form, client_options={"elicitation_callback": _person(seen=seen)})
    assert asked["text"] == seen[0].message, "the words are those of the form"
    assert asked["yes"] == "Yes, run this analysis"


@pytest.mark.parametrize("answer, said", [("no", "the person pressed Cancel"), ("maybe", "none could be shown"), ("", "none could be shown")])
def test_only_a_yes_in_the_window_starts_anything(tmp_path, monkeypatch, answer, said):
    async def scenario(client):
        result = await client.call_tool("start_conversion", _start_args(tmp_path))
        assert result.is_error and said in words(result)
        if answer != "no":
            again = await client.call_tool("start_conversion", _start_args(tmp_path))
            assert again.is_error and "this client has no way to ask" in words(again) and "on its Datasets pane" in words(again)

    assert len(_with_windows(tmp_path, scenario, answer, monkeypatch)) == 1
    assert True not in _starts(tmp_path)


def test_a_slow_person_is_waited_for_in_one_window_and_a_yes_counts_once(tmp_path, monkeypatch):
    async def scenario(client):
        for _ in range(2):
            result = await client.call_tool("start_conversion", _start_args(tmp_path))
            assert result.is_error and "has not answered" in words(result) and "with the same arguments" in words(result)
        (tmp_path / "answer").write_text("yes")
        await asyncio.sleep(0.5)                    # answered while no call is waiting
        result = await client.call_tool("start_conversion", _start_args(tmp_path))
        assert not result.is_error, words(result)
        (tmp_path / "answer").unlink()
        result = await client.call_tool("start_conversion", _start_args(tmp_path))
        assert result.is_error and "has not answered" in words(result), "a second conversion is a second question"

    assert len(_with_windows(tmp_path, scenario, None, monkeypatch, wait_s=0.6)) == 2
    assert _starts(tmp_path).count(True) == 1


def test_a_client_with_forms_is_asked_there_and_no_window_opens(tmp_path, monkeypatch):
    async def scenario(client):
        assert not (await client.call_tool("start_run", _run_args(tmp_path))).is_error

    assert _with_windows(tmp_path, scenario, "no", monkeypatch, elicitation_callback=_person()) == []


def test_a_new_question_closes_the_window_of_the_one_it_replaces(tmp_path):
    from agent.mcp_server import approval_windows as W

    async def body():
        (tmp_path / "window.py").write_text(WINDOW)
        windows = W.ApprovalWindows([sys.executable, str(tmp_path / "window.py"), str(tmp_path)])
        W_WAIT, W.WAIT_S = W.WAIT_S, 0.5
        try:
            assert await windows.ask("run", "plan 1", "same words", "Yes") == W.WAITING
            first, = windows._windows.values()
            assert await windows.ask("run", "plan 2", "same words", "Yes") == W.WAITING
            await asyncio.wait_for(first.proc.wait(), 10)
            assert len(windows._windows) == 1, "an answer to the old plan can not be taken for the new"
        finally:
            W.WAIT_S = W_WAIT
            await windows.close()
        assert windows._windows == {}

    asyncio.run(asyncio.wait_for(body(), 60))


def test_every_tool_that_needs_a_yes_can_ask_for_it_in_a_window():
    """All of them, by the server's own code: one that asks only through the client can never be used from a client without forms."""
    resolved = [c for c in _nodes_of_the_tools() if isinstance(c, ast.Call) and getattr(c.func, "id", "") == "Resolve"]
    asks = [r.args[0] for r in resolved]
    assert len(asks) >= 11 and all(isinstance(a, ast.Call) and a.func.id == "by_window_too" for a in asks)
    forms = {fn.name for fn in _nodes_of_the_tools() if isinstance(fn, ast.AsyncFunctionDef)
             and any(isinstance(c, ast.Call) and getattr(c.func, "id", "") == "Elicit" for c in ast.walk(fn)) and fn.name.startswith("ask")}
    assert forms == {a.args[0].id for a in asks}


# ── before All-Well can run ─────────────────────────────────────────────────

def _install_server(tmp_path, monkeypatch, scenario, missing=("pandas",), problem="", **client_options):
    from agent.mcp_server import installing
    from agent.mcp_server.server import build_install_server

    monkeypatch.setattr(installing, "home", lambda: tmp_path)
    started = []
    monkeypatch.setattr(installing, "start", started.append)
    monkeypatch.setattr(installing, "look", lambda python: {"python": "3.10.1", "missing": list(missing), "parts": ["openpyxl"]})

    async def body():
        async with Client(build_install_server("/their/python", problem, tuple(missing), None), **client_options) as client:
            await scenario(client)

    asyncio.run(asyncio.wait_for(body(), 60))
    return started


def test_without_its_packages_it_says_which_and_offers_only_to_install_them(tmp_path, monkeypatch):
    async def scenario(client):
        assert [t.name for t in (await client.list_tools()).tools] == ["check_installation", "install_allwell"]
        said = (await client.call_tool("check_installation", {})).structured_content
        assert said["missing"] == [{"package": "pandas", "needed_for": "starting All-Well"},
                                   {"package": "openpyxl", "needed_for": "plate maps in Excel files"}]
        assert not said["ready"] and "install_allwell" in said["next"]
        (tmp_path / "allwell-install.json").write_text(json.dumps({"state": "failed", "doing": "downloading", "error": "no network"}))
        assert (await client.call_tool("check_installation", {})).structured_content["last_install"]["error"] == "no network"
        (tmp_path / "allwell-install.json").write_text(json.dumps({"state": "done", "python": sys.executable}))
        said = (await client.call_tool("check_installation", {})).structured_content
        assert said["installed"] and said["missing"] == [] and "quit" in said["next"]

    assert _install_server(tmp_path, monkeypatch, scenario) == []


@pytest.mark.parametrize("answer, starts", [("accept", ["/their/python"]), ("decline", [])])
def test_nothing_is_installed_without_the_persons_yes_and_they_see_what_and_where(tmp_path, monkeypatch, answer, starts):
    seen = []

    async def person(_context, params):
        seen.append(params.message)
        return ElicitResult(action=answer, content={"agree": True} if answer == "accept" else None)

    async def scenario(client):
        assert (await client.call_tool("install_allwell", {})).is_error is (answer != "accept")

    assert _install_server(tmp_path, monkeypatch, scenario, elicitation_callback=person) == starts
    assert len(seen) == 1 and str(tmp_path / "allwell-env") in seen[0] and "GB" in seen[0] and '("/their/python") is not changed' in seen[0]


def test_a_client_that_cannot_ask_installs_nothing_and_says_how_to_by_hand(tmp_path, monkeypatch):
    async def scenario(client):
        got = await client.call_tool("install_allwell", {})
        assert got.is_error and "python -m agent.mcp_server.installing" in got.content[0].text

    assert _install_server(tmp_path, monkeypatch, scenario) == []


def test_what_look_only_refuses_is_what_is_marked_as_changing_something():
    """The worker goes by the protocol's list (``agent/preferences.py``), a client by the tools' marks."""
    assert protocol.CHANGES_SOMETHING == set(CHANGES)


# ── what a client receives, as scripts/agent_mcp_surface.py writes it ───────

SURFACE = REPO / "scripts" / "agent_mcp_surface.py"


def _surface(*args, seed: str = "0") -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(SURFACE), *map(str, args)], capture_output=True, text=True, timeout=120,
                          env={**os.environ, "PYTHONPATH": str(REPO), "PYTHONHASHSEED": seed})


@pytest.fixture(scope="module")
def dumped(tmp_path_factory) -> bytes:
    out = tmp_path_factory.mktemp("surface") / "a.json"
    got = _surface("dump", out)
    assert got.returncode == 0, got.stderr
    return out.read_bytes()


def _changed(tmp_path, dumped: bytes, change=lambda surface: None, *flags) -> subprocess.CompletedProcess:
    """``compare`` of the dump with a copy of it that *change* has edited."""
    a, b = tmp_path / "a.json", tmp_path / "b.json"
    a.write_bytes(dumped)
    surface = json.loads(dumped)
    change(surface)
    b.write_text(json.dumps(surface), encoding="utf-8")
    return _surface("compare", a, b, *flags)


def _tool(surface: dict, name: str) -> dict:
    return next(t for t in surface["tools"] if t["name"] == name)


def test_two_dumps_of_one_tree_are_the_same_bytes(tmp_path, dumped):
    got = _surface("dump", tmp_path / "again.json", seed="1")
    assert got.returncode == 0, got.stderr
    assert (tmp_path / "again.json").read_bytes() == dumped
    assert dumped.endswith(b"}\n")


_TOOL = ("name", "title", "description", "parameters", "output_schema", "annotations", "meta")
#: Every key of each kind of entry in a dump. A new one is added here, and is then walked by the tests of ``compare``.
ENTRIES = {
    "tools": _TOOL,
    # The install server's two tools declare no shape for their answers.
    "install_tools": tuple(k for k in _TOOL if k != "output_schema"),
    "resources": ("name", "uri", "description", "mimeType"),
    "resource_templates": ("name", "uriTemplate", "description", "mimeType"),
    "resource_contents": ("uri", "mimeType", "text"),
    "prompts": ("name", "description", "arguments", "messages"),
}
_OF_EACH_SERVER = ("server_info", "capabilities", "protocol_version", "tools", "resources", "resource_templates",
                   "resource_contents", "prompts")
TOP = (*_OF_EACH_SERVER, "INSTRUCTIONS", *(f"install_{key}" for key in _OF_EACH_SERVER), "INSTALL_INSTRUCTIONS")


def _plain(model) -> dict:
    return model.model_dump(mode="json", by_alias=True, exclude_none=True)


async def _as_the_server_has_it(built) -> dict:
    """What *built* offers, from its own methods: not the way the script reads it."""
    found = {"tools": [_plain(t) for t in await built.list_tools()],
             "resources": [_plain(r) for r in await built.list_resources()],
             "resource_templates": [_plain(r) for r in await built.list_resource_templates()], "prompts": []}
    for prompt in await built.list_prompts():
        got = await built.get_prompt(prompt.name, {a.name: f"<{a.name}>" for a in prompt.arguments or []})
        found["prompts"].append({**_plain(prompt), "messages": [_plain(m) for m in got.messages]})
    async with Client(built) as client:
        found |= {"server_info": _plain(client.server_info), "capabilities": _plain(client.server_capabilities),
                  "protocol_version": client.protocol_version, "instructions": client.instructions}
    return found


def _manual_contents() -> list[dict]:
    parts = manual.sections(manual.MANUAL.read_text(encoding="utf-8"))
    return [{"uri": picture_view.URI, "mimeType": "text/html;profile=mcp-app", "text": picture_view.PAGE},
            {"uri": "allwell://manual", "mimeType": "text/markdown", "text": manual.contents(parts)},
            *({"uri": f"allwell://manual/{p.slug}", "mimeType": "text/markdown", "text": p.text} for p in parts)]


def test_a_dump_holds_every_field_of_everything_the_server_offers(dumped):
    surface = json.loads(dumped)
    assert sorted(surface) == sorted(TOP)
    for kind, keys in ENTRIES.items():
        # The install server offers no resource or prompt; one that appears has the keys of the other server's.
        more = surface.get(f"install_{kind}", []) if kind not in ("tools", "install_tools") else []
        for entry in surface[kind] + more:
            assert sorted(entry) == sorted(keys), (kind, entry.get("name", entry.get("uri")))
    made = build_tools(None, None)
    assert [t["name"] for t in surface["tools"]] == [m for m in METHODS if m in made]
    for sent in surface["tools"]:
        tool = made[sent["name"]]
        expected = {"name": tool.name, "title": tool.title, "description": tool.description, "parameters": tool.parameters,
                    "output_schema": tool.output_schema, "annotations": _plain(tool.annotations), "meta": tool.meta}
        assert sent == expected, sent["name"]
        # In order too: a client reads the arguments as they are listed, and ``==`` takes no notice. The order of a
        # schema's own keywords is the SDK's, so what each keyword holds is compared and not their order.
        for key in ("parameters", "output_schema"):
            assert ({word: json.dumps(value) for word, value in sent[key].items()}
                    == {word: json.dumps(value) for word, value in expected[key].items()}), (sent["name"], key)
    assert any(t["meta"] for t in surface["tools"])

    full = server.build_server(None, None, Hello(app_version="0", methods=tuple(METHODS)))
    offered = asyncio.run(_as_the_server_has_it(full))
    install = asyncio.run(_as_the_server_has_it(server.build_install_server(None, "", (), None)))
    for prefix, had in (("", offered), ("install_", install)):
        for key in ("server_info", "capabilities", "protocol_version", "resources", "resource_templates", "prompts"):
            assert surface[prefix + key] == had[key], prefix + key
    assert surface["install_tools"] == [
        {"title": None, "meta": None, **{{"inputSchema": "parameters", "outputSchema": "output_schema", "_meta": "meta"}.get(k, k): v
                                         for k, v in t.items()}} for t in install["tools"]]
    assert surface["INSTRUCTIONS"] == INSTRUCTIONS and surface["INSTALL_INSTRUCTIONS"] == server.INSTALL_INSTRUCTIONS
    assert surface["server_info"] == {"name": "allwell", "title": "All-Well", "version": "0"}
    assert surface["capabilities"]["extensions"] == {"io.modelcontextprotocol/ui": {}}
    assert [t["name"] for t in surface["install_tools"]] == ["check_installation", "install_allwell"]
    assert [r["name"] for r in surface["resources"]] == ["picture", "user_manual"]
    assert [r["name"] for r in surface["resource_templates"]] == ["sent_picture", "user_manual_section"]
    assert [p["name"] for p in surface["prompts"]] == [fn.__name__ for fn, _ in server.PROMPTS]
    assert "<path>" in json.dumps(surface["prompts"][0]["messages"])
    assert surface["resource_contents"] == _manual_contents()
    assert surface["install_resource_contents"] == []


def test_compare_is_quiet_about_equal_dumps_and_names_the_tool_one_character_changed(tmp_path, dumped):
    same = _changed(tmp_path, dumped)
    assert same.returncode == 0 and "nothing differs" in same.stdout, same.stdout + same.stderr

    def one_character(surface):
        _tool(surface, "open_dataset")["description"] += "."

    other = _changed(tmp_path, dumped, one_character)
    assert other.returncode == 1 and "== tools: open_dataset differs" in other.stdout, other.stdout + other.stderr
    assert other.stdout.count("== ") == 1


def _other(value):
    """A value that is not *value*."""
    if isinstance(value, str):
        return value + "."
    if isinstance(value, list):
        return value[:-1] if value else [{"name": "one_more"}]
    if isinstance(value, dict):
        return {**value, "one_more": True}
    return "other"


@pytest.mark.parametrize("flags, text", [((), frozenset()),
                                         (("--descriptions-only",), frozenset({"description", "title", "INSTRUCTIONS"}))],
                         ids=["whole", "descriptions-only"])
def test_compare_sees_a_change_in_every_part_of_a_dump(tmp_path, dumped, flags, text):
    surface = json.loads(dumped)
    parts = [(key,) for key in TOP if key not in text]
    parts += [(listed, 0, key) for listed, keys in ENTRIES.items() if surface[listed] for key in keys if key not in text]
    for part in parts:
        def change(other, part=part):
            for step in part[:-1]:
                other = other[step]
            other[part[-1]] = _other(other[part[-1]])

        got = _changed(tmp_path, dumped, change, *flags)
        assert got.returncode == 1 and part[0] in got.stdout, (part, got.stdout[:2000], got.stderr)
    moved = _changed(tmp_path, dumped, lambda s: s["tools"].reverse(), *flags)
    assert moved.returncode == 1 and "== tools: the order differs" in moved.stdout, moved.stdout[:2000]


@pytest.mark.parametrize("flags", [(), ("--descriptions-only",)], ids=["whole", "descriptions-only"])
def test_compare_sees_the_arguments_of_a_tool_in_another_order(tmp_path, dumped, flags):
    def reversed_arguments(surface):
        schema = _tool(surface, "explain_value")["parameters"]
        schema["properties"] = dict(reversed(schema["properties"].items()))

    got = _changed(tmp_path, dumped, reversed_arguments, *flags)
    assert got.returncode == 1 and "== tools: explain_value differs" in got.stdout, got.stdout + got.stderr


def test_descriptions_only_passes_over_text_and_nothing_else(tmp_path, dumped):
    def text(surface):
        surface["INSTRUCTIONS"] = "Shorter."
        tool = _tool(surface, "explain_value")
        tool["description"] += "."
        tool["title"] = "Why"
        del tool["parameters"]["properties"]["well"]["description"]
        next(iter(_tool(surface, "start_run")["parameters"]["$defs"].values()))["description"] = "A model."

    got = _changed(tmp_path, dumped, text, "--descriptions-only")
    assert got.returncode == 0, got.stdout + got.stderr
    assert _changed(tmp_path, dumped, text).returncode == 1

    def schema(surface):
        return _tool(surface, "explain_value")["parameters"]

    def a_default(surface):
        schema(surface)["properties"]["picture"]["default"] = False

    def a_default_that_is_words(surface):
        schema(surface)["properties"]["statistic"]["default"] = "median"

    def an_argument(surface):
        del schema(surface)["properties"]["cells"]

    def what_is_required(surface):
        schema(surface)["required"].pop()

    def what_is_allowed(surface):
        schema(surface)["properties"]["statistic"]["enum"].pop()

    for change in (a_default, a_default_that_is_words, an_argument, what_is_required, what_is_allowed):
        got = _changed(tmp_path, dumped, change, "--descriptions-only")
        assert got.returncode == 1 and "explain_value" in got.stdout, (change.__name__, got.stdout, got.stderr)


def _compared(tmp_path, a: dict, b: dict, *flags) -> subprocess.CompletedProcess:
    for name, surface in (("a.json", a), ("b.json", b)):
        (tmp_path / name).write_text(json.dumps(surface), encoding="utf-8")
    return _surface("compare", tmp_path / "a.json", tmp_path / "b.json", *flags)


def _one_tool(**parameters) -> dict:
    return {"tools": [{"name": "t", "parameters": parameters}]}


@pytest.mark.parametrize("before, after", [
    (_one_tool(properties={"x": {"default": False}}), _one_tool(properties={"x": {"default": 0}})),
    (_one_tool(properties={"x": {"default": True}}), _one_tool(properties={"x": {"default": 1}})),
    (_one_tool(properties={"x": {"default": 20}}), _one_tool(properties={"x": {"default": 20.0}})),
    (_one_tool(properties={"x": {"enum": [1, 2]}}), _one_tool(properties={"x": {"enum": [True, 2]}})),
    (_one_tool(properties={"x": {"const": 0}}), _one_tool(properties={"x": {"const": False}})),
    ({"capabilities": {"listChanged": 1}}, {"capabilities": {"listChanged": True}}),
], ids=["false-0", "true-1", "20-20.0", "enum", "const", "outside-the-tools"])
def test_compare_tells_apart_what_python_calls_equal(tmp_path, before, after):
    for flags in ((), ("--descriptions-only",)):
        got = _compared(tmp_path, before, after, *flags)
        assert got.returncode == 1 and "differs" in got.stdout, (flags, got.stdout, got.stderr)


@pytest.mark.parametrize("field, twice", [("prompts", {"name": "p"}), ("resources", {"name": "r", "uri": "u"})])
def test_entries_that_share_what_tells_them_apart_are_all_compared(tmp_path, field, twice):
    before = {field: [{**twice, "text": "one"}, {**twice, "text": "two"}]}
    after = {field: [{**twice, "text": "changed"}, {**twice, "text": "two"}]}
    assert _compared(tmp_path, before, after).returncode == 1


def test_resources_are_told_apart_by_their_address(tmp_path):
    before = {"resources": [{"name": "r", "uri": "a://1", "mimeType": "x"}, {"name": "r", "uri": "a://2", "mimeType": "x"}]}
    after = {"resources": [{"name": "r", "uri": "a://1", "mimeType": "y"}, before["resources"][1]]}
    got = _compared(tmp_path, before, after)
    assert got.returncode == 1 and "== resources: a://1 differs" in got.stdout, got.stdout + got.stderr


def test_descriptions_only_keeps_what_is_data(tmp_path):
    def surface(text: str = "one", value: str = "x", meta: str = "x", keyword: str = "x", other: str = "x") -> dict:
        named = {name: {"type": "string", "description": text} for name in ("title", "description", "default", "meta")}
        named["kept"] = {"default": {"title": value}}
        # What is not words is never text to leave out, whatever its key.
        tool = {"name": "t", "meta": {"title": meta}, "parameters": {"properties": named, "title": {"type": keyword}}}
        return {"tools": [tool], "resources": [{"name": "r", "uri": "u", "_meta": {"description": other}}]}

    got = _compared(tmp_path, surface(), surface(text="two"), "--descriptions-only")
    assert got.returncode == 0, got.stdout + got.stderr
    for changed in ("value", "meta", "keyword", "other"):
        got = _compared(tmp_path, surface(), surface(**{changed: "y"}), "--descriptions-only")
        assert got.returncode == 1, (changed, got.stdout, got.stderr)


def test_the_sizes_are_those_of_a_dump(dumped):
    surface = json.loads(dumped)
    tools = surface["tools"]
    listed = {t["name"]: len(json.dumps({"name": t["name"], "description": t["description"], "inputSchema": t["parameters"]}))
              for t in tools}
    defs = [t["parameters"]["$defs"] for t in tools if "$defs" in t["parameters"]]
    described = re.compile(r'"description": "((?:[^"\\]|\\.)*)"')
    got = _surface("size", "--json")
    assert got.returncode == 0, got.stderr
    sizes = json.loads(got.stdout)
    assert sizes == {
        "tools": len(tools),
        "read_only_tools": len(tools) - len(set(CHANGES) & set(listed)),
        "tools_list": sum(listed.values()),
        "tool_descriptions": sum(len(t["description"]) for t in tools),
        # No argument is itself called "description", so each such string in a schema is one.
        "argument_descriptions": sum(len(json.loads(f'"{text}"')) for t in tools
                                     for text in described.findall(json.dumps(t["parameters"]))),
        "defs": sum(len(json.dumps(d)) for d in defs),
        "defs_each_model_once": sum(len(one) for one in {json.dumps(model, sort_keys=True) for d in defs for model in d.values()}),
        "instructions": len(surface["INSTRUCTIONS"]),
        "largest_tools": [list(one) for one in sorted(listed.items(), key=lambda one: (-one[1], one[0]))[:10]],
    }
    plain = _surface("size")
    assert f"tools/list: {sizes['tools_list']:,} characters" in plain.stdout, plain.stdout
