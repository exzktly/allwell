"""Where a dashed outline is painted (Qt-free, numpy only).

Review's Segmentation page, the Image Table's and the Playground's look-only overlays, and Analyze's Test detection crops
(a Whole volume's footprints) all draw an outline dashed when it is not the measured image's own. They share this one
rule so the dash is the same wherever a person sees it. It lives in ``ui/`` because it is screen chrome that
more than one pane uses and none owns (§3 rules 1 and 4): nothing writes it to disk, so it is not one of ``domain/``'s nouns,
and ``util/`` is sent to the remote worker in full (``services/remote_manifest``), where a drawing rule has no business.
"""
from __future__ import annotations

import numpy as np

#: The matplotlib ``linestyle`` a look-only *vector* outline is drawn in (a contour or a ``LineCollection``): the raster
#: rule below's counterpart for an overlay drawn as lines. Review's smFISH look-only contour and the Nanowells page's
#: footprint outlines (a whole-volume run's) share it, so a dashed outline is the same pattern wherever it is drawn.
LOOK_ONLY_LINESTYLE = "dashed"


def look_only_dash_mask(h: int, w: int) -> np.ndarray:
    """Where a look-only view's outlines are painted: the pixels on every other diagonal band, so an outline of any
    direction is broken into dashes. The dash length is derived from the image size as the crop rectangle's is
    (``_draw_crop_outline``), long enough never to subsample into a solid line at low zoom."""
    t = max(2, int(round(min(h, w) / 200)))
    dash = max(2 * t, int(round(min(h, w) / 25)))
    yy, xx = np.indices((h, w))
    return ((yy + xx) // dash) % 2 == 0
