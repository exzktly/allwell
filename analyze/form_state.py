"""What the Analyze form holds, as one typed object.

The form used to be a set of widgets that every reader asked for its value — ``_collect_run_options`` when a run is
collected, preflight and validation, the presets, *Copy from a run* and a queued job being edited. Those values are
fields here, and the readers read the fields; the widgets that show them are kept equal to the fields by the form's
own change signals, so a restore that sets a widget (a preset, a sidecar, a queued job) still reaches the state through
the same signal it always raised. The on-disk keys of a preset, a saved run and a queued job are not touched: they are
written from these values by the same code as before.

Cards converted so far: *Data* (the input folder), *Channels* (the rows) and *Segmentation* (the method and its
channel; the per-method parameter pages are not yet).
"""

from __future__ import annotations

from dataclasses import dataclass, field

#: The method a fresh form selects, and what a blank selection means.
DEFAULT_SEG_METHOD = "stardist_nuclei"
#: The segmentation channel a fresh form names, and what a blank entry means.
DEFAULT_NUCLEAR_TOKEN = "NIR"


@dataclass
class ChannelState:
    """One channel row: the name as typed and its role (Quantify is neither flag; smFISH and Phase never both)."""

    name: str = ""
    smfish: bool = False
    phase: bool = False


@dataclass
class AnalyzeFormState:
    """The Analyze form's converted cards."""

    #: Data: the input folder as shown (the raw text; readers strip it).
    input_dir: str = ""
    #: Segmentation: the method (its CLI value) and the channel the cells are found in, as typed.
    seg_method: str = DEFAULT_SEG_METHOD
    nuclear_token: str = DEFAULT_NUCLEAR_TOKEN
    #: Segmentation: the method is fixed (a nanowell array is always segmented label-free).
    method_locked: bool = False
    #: Channels: one entry per row, in the rows' order (``analyze.channel_rows`` adds and removes them with the rows).
    channels: list[ChannelState] = field(default_factory=list)

    def fluor_tokens(self) -> list[str]:
        """The channel names listed, in order, blanks left out."""
        return [c.name.strip() for c in self.channels if c.name.strip()]

    def smfish_tokens(self) -> list[str]:
        return [c.name.strip() for c in self.channels if c.smfish and c.name.strip()]

    def phase_token(self) -> str:
        """The single channel flagged as the phase/brightfield image, or ``""``."""
        return next((c.name.strip() for c in self.channels if c.phase and c.name.strip()), "")

