"""What the Analyze form holds, as one typed object.

The form used to be a set of widgets that every reader asked for its value — ``_collect_run_options`` when a run is
collected, preflight and validation, the presets, *Copy from a run* and a queued job being edited. Those values are
fields here, and the readers read the fields; the widgets that show them are kept equal to the fields by the form's
own change signals, so a restore that sets a widget (a preset, a sidecar, a queued job) still reaches the state through
the same signal it always raised. The on-disk keys of a preset, a saved run and a queued job are not touched: they are
written from these values by the same code as before.

Cards converted so far: *Data* (the input folder), *Channels* (the rows) and *Segmentation* (method, channel).
"""

from __future__ import annotations

from dataclasses import dataclass

#: The method a fresh form selects, and what a blank selection means.
DEFAULT_SEG_METHOD = "stardist_nuclei"
#: The segmentation channel a fresh form names, and what a blank entry means.
DEFAULT_NUCLEAR_TOKEN = "NIR"


@dataclass
class AnalyzeFormState:
    """The Analyze form's converted cards."""

    #: Data: the input folder as shown (the raw text; readers strip it).
    input_dir: str = ""

