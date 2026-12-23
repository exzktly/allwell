"""The contract between the MCP server and the worker (``agent/protocol.py``): strict params, one reply shape."""

from __future__ import annotations

import json
import subprocess
import sys

import pytest

from agent import protocol as P
from tests._repo_scan import REPO_ROOT


def _decode(method, **params):
    return P.decode_request(json.dumps({"id": 3, "method": method, "params": params}))


def test_a_request_round_trips_with_its_nested_groups():
    sent = P.DrawPlot(kind="Bar Plots", channel="gfp", groups=[P.Group("Ctrl", ["A01"])], timepoints_h=[48.0])
    got = P.decode_request(P.encode_request(9, "draw_plot", sent))
    assert (got.id, got.method, got.params) == (9, "draw_plot", sent)


def test_one_timepoint_is_a_list_of_one_and_survives_the_wire():
    asked = P.read_params(P.DrawPlot, dict(kind="Bar Plots", channel="gfp", timepoint_h=0))
    assert asked == P.DrawPlot("Bar Plots", "gfp", timepoints_h=[0.0])
    assert P.decode_request(P.encode_request(1, "draw_plot", asked)).params == asked


@pytest.mark.parametrize("params, says", [
    (dict(kind="Bar Plots", channel="gfp", timepoint=48), "Unknown key in params 'timepoint'"),
        (dict(kind="Bar Plots", channel="gfp", timepoint_h=48, timepoints_h=[6]), "Give either timepoint_h"),
    (dict(kind="Bar Plots"), "params needs channel"),
    (dict(kind="Bars", channel="gfp"), "Unknown params.kind 'Bars'. Available: Bar Plots, Line Graphs"),
    (dict(kind="Bar Plots", channel="gfp", timepoints_h=["48"]), "params.timepoints_h[0] must be float, not str"),
    (dict(kind="Bar Plots", channel="gfp", dpi=True), "params.dpi must be int, not bool"),
    (dict(kind="Bar Plots", channel="gfp", groups=[{"name": "a", "wels": []}]), "Unknown key in params.groups[0] 'wels'"),
])
def test_a_param_that_would_be_ignored_is_refused_by_name(params, says):
    with pytest.raises(P.Refused) as err:
        _decode("draw_plot", **params)
    assert says in str(err.value)


def test_a_comparison_must_choose_its_replicate_unit():
    with pytest.raises(P.Refused, match="params needs replicate_unit"):
        _decode("compare_groups", groups=[], channel="gfp", timepoint_h=48, test="t")


def test_a_whole_number_of_hours_is_a_float():
    got = _decode("compare_groups", groups=[], channel="gfp", timepoint_h=48, test="t", replicate_unit="well")
    assert type(got.params.timepoint_h) is float


@pytest.mark.parametrize("line", ["not json", "[]", '{"id": 4, "method": "nope"}'])
def test_an_unreadable_request_is_refused_not_raised(line):
    with pytest.raises(P.Refused):
        P.decode_request(line)


def test_the_id_survives_a_refused_request():
    assert P.request_id('{"id": 4, "method": "nope"}') == 4
    assert P.request_id("not json") == P.request_id("[]") == P.request_id('{"id": true}') == -1


def test_an_undefined_number_is_null_and_never_zero():
    import numpy as np
    line = P.encode_result(1, {"sem": float("nan"), "n": np.int64(3), "v": np.array([1.5, np.inf])})
    assert json.loads(line) == {"id": 1, "ok": True, "result": {"sem": None, "n": 3, "v": [1.5, None]}}
    assert line.count("\n") == 1


def test_an_error_lists_what_is_available():
    with pytest.raises(P.Refused) as err:
        P.need("NOPE", ["dapi", "gfp"], "channel")
    body = json.loads(P.encode_error(2, P.REFUSED, str(err.value), err.value.available))
    assert body == {"id": 2, "ok": False, "error": {
        "kind": "refused", "message": "Unknown channel 'NOPE'. Available: dapi, gfp.", "available": ["dapi", "gfp"]}}


def test_the_contract_loads_on_the_standard_library_alone():
    """The MCP server's environment has none of the app's packages, so ``-S`` (no site-packages) must still import it."""
    done = subprocess.run([sys.executable, "-S", "-c", "import agent.protocol"], cwd=REPO_ROOT,
                          capture_output=True, text=True)
    assert done.returncode == 0, done.stderr


def test_the_names_a_version_knows_reach_into_what_a_param_holds():
    """Through a list, an optional and a list of a dataclass that holds a list of another."""
    names = P.param_names()
    assert {"draw_plot", "draw_plot.groups", "draw_plot.groups.name", "draw_plot.groups.wells", "shutdown"} <= set(names)
    assert not [n for n in names if n.startswith("shutdown.")]
    assert "start_run.settings.segmentation_channel" in names and "save_groups.plate_map.variables.values.wells" in names
    assert P.not_known_to([n for n in names if n != "draw_plot.groups"] + ["zoom"]) == ["draw_plot.groups"]
    assert P.not_known_to(names) == [] and P.not_known_to(None) == names
