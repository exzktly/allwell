"""smFISH tab domain state.

Per-feature scalar state for the smFISH tab — the filename token separator, the
overlay-visibility toggle, and the one-shot "fit view on next redraw" latch that
used to live on the god-object as ``app._smfish_separator`` /
``_smfish_show_overlays`` / ``_smfish_fit_on_next_redraw`` (A8 state migration).

Only the flat scalars move here. The runtime objects — worker bridge, extractor,
classifier, token/zip maps, current label/image arrays, matplotlib figures and
CDF-popup handles — stay on the app; they are not typed-state candidates.

Qt-free: imports only stdlib.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class SmfishState:
    """smFISH feature-local scalar state.

    ``separator`` — the character splitting FOV/timepoint tokens in filenames.
    ``show_overlays`` — draw the segmentation overlays on the preview.
    ``fit_on_next_redraw`` — one-shot latch: refit the view extent on the next
    redraw (set after a load, cleared once consumed).
    """

    separator: str = "_"
    show_overlays: bool = True
    fit_on_next_redraw: bool = True

    # What the band and the Display page choose (``controls.py``). The lists are what the page offers — the channels
    # the run produced, then the FOVs and timepoints of the chosen channel's archive — written by ``tab_view`` when the
    # dataset or the channel changes (not saved: they are what the dataset has). A choice no longer on offer reads as
    # the first (``controls.selected``).
    channel: str = ""
    fov: str = ""
    timepoint: str = ""
    channel_options: list = field(default_factory=list)
    fov_options: list = field(default_factory=list)
    tp_options: list = field(default_factory=list)
    #: The Threshold box's text (the last applied value is restored into it per channel) and the LUT bounds' text; a
    #: blank LUT end is left to the image.
    threshold: str = "1500"
    lut_min: str = ""
    lut_max: str = ""
    #: Why the page's controls are greyed (no smFISH data in the run, an unreadable sidecar), or ``""``.
    controls_off: str = ""
    #: Whether the frame on screen is the smFISH channel's raw input at another plane or a projection (the Z bar's *Show* is
    #: not *As measured*, on a dataset that holds stacks). The run's spot counts belong to the measured LoG image, so the
    #: threshold, the overlay switch, the CDF and Apply global threshold are off while it is true.
    looking_at_input: bool = False
