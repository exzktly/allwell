"""``agent.nanowell_montage``: a well's stitched image with the names of its nanowells' places, for ``agent.edit_image``.

``"the_runs_square"`` and ``"anchor"`` are places too: what the last run took for the array's central square, and the anchor
that is set. They are for showing a choice beside the run's once it is made (ruling R27), and the tool's words say so.
"""

from __future__ import annotations

from agent.protocol import Refused
from util.nanowell_anchors import AnchorsFileError, read_anchors

from . import _agent_data as nd
from . import full_montage_compute as fmc
from ._agent_anchor_set import origin_at
from ._agent_anchor_view import Shown
from .image_compute import read_montage

RUNS, ANCHOR = "the_runs_square", "anchor"
#: The ring round a nanowell, in distances between nanowells: outside its rim, inside its neighbours'.
_RING = 0.55


def nanowell_montage(ctx, well: str, hours: float) -> dict:
    shown = Shown(ctx, well, hours)
    montage, why = read_montage(shown.data, shown.well, shown.timepoint)
    if montage is None:
        raise Refused(f"There is no stitched image to look at. {why}")
    places, missing, guess = dict(shown.places), {}, (shown.block.get("fiducial") or {}).get("position_um")
    at = origin_at(shown.data, shown.well, shown.timepoint)
    source = {"well": shown.well, "timepoint": nd.timepoint_said(shown.data, shown.timepoint), "image": "the stitched image, as the run made it",
              "counted_from": shown.block.get("origin_method")}
    if at is not None:
        places[RUNS] = at
    elif guess:
        places[RUNS] = (float(guess[0]), float(guess[1]))
        source["the_runs_square_is"] = "its best guess, which it did not trust"
    else:
        missing[RUNS] = "The run found no square at this timepoint."
    path = fmc.anchors_file(shown.data)
    try:
        anchor = None if path is None else read_anchors(path).get((shown.well, shown.timepoint))
    except AnchorsFileError as exc:
        raise Refused(f"The dataset's anchors cannot be read: {exc}") from exc
    if anchor is None:
        missing[ANCHOR] = "No anchor is set at this timepoint."
    else:
        places[ANCHOR] = (anchor.x_um, anchor.y_um)
    return {"values": montage.image, "source": source, "um_per_px": montage.um_per_px, "origin_um": montage.origin_um, "places": places,
            "place_radius_um": None if shown.pitch is None else _RING * shown.pitch, "missing": missing}
