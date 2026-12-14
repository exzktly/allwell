"""Where a dashed outline is painted (Qt-free, numpy only).

Review's Segmentation page, the Image Table's and the Playground's look-only overlays, and Analyze's Test detection crops
(a Whole volume's footprints) all draw an outline dashed when it is not the measured image's own. They share this one
rule so the dash is the same wherever a person sees it. It lives in ``domain/`` because more than one pane uses it (§3 rule 1), it is Qt-free, and ``util/`` is the folder the remote worker is sent
in full (``services/remote_manifest``), which a drawing rule has no business in.
"""
from __future__ import annotations

import numpy as np


def look_only_dash_mask(h: int, w: int) -> np.ndarray:
    """Where a look-only view's outlines are painted: the pixels on every other diagonal band, so an outline of any
    direction is broken into dashes. The dash length is derived from the image size as the crop rectangle's is
    (``_draw_crop_outline``), long enough never to subsample into a solid line at low zoom."""
    t = max(2, int(round(min(h, w) / 200)))
    dash = max(2 * t, int(round(min(h, w) / 25)))
    yy, xx = np.indices((h, w))
    return ((yy + xx) // dash) % 2 == 0
