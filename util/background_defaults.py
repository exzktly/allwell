"""The background method names and default radius, in a module with no imaging dependency.

``services/pipeline_service.py`` (the argv builder the remote client imports) and ``util/settings_digest.py`` (which the remote
client also imports) need these values, and ``pipeline.background`` imports numpy and scipy, which the remote client must not (``tests/
test_incremental_keys_shared.py::test_remote_runner_stays_imaging_stack_free``). ``pipeline.background`` re-exports every name here, so
its importers are unchanged.
"""

from __future__ import annotations

import math

#: Background-subtraction methods selectable via ``--background``.
BACKGROUND_METHODS = ("none", "top_hat", "sliding_disk", "fov_median", "empty_well",
                      "robust_mesh", "fft_bandpass")

#: The method a run uses when ``--background`` is not given — the one default the command line, the Analyze form, the
#: pipeline's function signatures and the Z-stack volume path all import, so they cannot come to disagree
#: (``tests/test_background_default_is_one_value.py``). ``robust_mesh`` because on a field with a slow brightness ramp
#: across it the classical segmenter counted the right number of cells in 16 of 18 fields after it, against 6 of 18
#: after ``sliding_disk`` and 2 of 18 on the raw field, with no loss on flat fields, and it takes about a seventh of the
#: time on a 1024 x 1024 field (0.34 s against 2.6 s).
DEFAULT_BACKGROUND_METHOD = "robust_mesh"

#: The background radius, in pixels, when none is given: the structuring element of ``top_hat`` and ``sliding_disk``, the
#: scale of ``robust_mesh`` (its grid tile is this over ``--mesh_ratio``) and the cutoff of
#: ``fft_bandpass``.
DEFAULT_BACKGROUND_RADIUS_PX = 100

#: The ``robust_mesh`` default radius in micrometres, used instead of :data:`DEFAULT_BACKGROUND_RADIUS_PX` when the pixel
#: size is known. A fixed pixel count is a different physical scale at every magnification: 100 px is 65 um at 0.65 um per
#: pixel but 20 um at 0.202, where the 6.7 um tile it gives is smaller than a CHO cell and cost two of ten matches on the
#: CHO stack (7 against 9 in 2-D, 5 against 6 in 3-D). 60 um at 0.202 um per pixel restored the matches (9 and 6), and 60 and
#: 120 um counted alike on a field with a brightness ramp. What the measurement does not show is that 60 um is the best
#: radius: on the CHO 3-D stack 60 um gives 15 objects where 120 um (and the uncorrected image) give 13, and 120 um was equal
#: or better than 60 um on every row measured. 60 um is the radius the user ruled; it is a choice, not a minimum found.
DEFAULT_MESH_RADIUS_UM = 60.0


def default_background_radius(method: str, pixel_size_um) -> tuple[int, float | None]:
    """``(radius in pixels, micrometres it was converted from)`` for a radius nobody typed: :data:`DEFAULT_MESH_RADIUS_UM`
    converted with *pixel_size_um* for ``robust_mesh`` when it is known (a positive number), else
    :data:`DEFAULT_BACKGROUND_RADIUS_PX` and ``None``."""
    try:
        pixel = float(pixel_size_um) if pixel_size_um is not None else None
    except (TypeError, ValueError):
        pixel = None
    if method == "robust_mesh" and pixel is not None and math.isfinite(pixel) and pixel > 0:
        return max(1, round(DEFAULT_MESH_RADIUS_UM / pixel)), DEFAULT_MESH_RADIUS_UM
    return DEFAULT_BACKGROUND_RADIUS_PX, None


#: What a *saved* run that names no background method meant. Before :data:`DEFAULT_BACKGROUND_METHOD` became
#: ``robust_mesh`` the default was ``sliding_disk``, so a queued job or an options mapping written then, which does not
#: carry the key, keeps running — and is restored — as the method it was written for. A run's own record never needs this:
#: it names the method that ran, and the settings digest hashes that name, so a run recorded under the old default still
#: carries ``background=sliding_disk``.
LEGACY_BACKGROUND_METHOD = "sliding_disk"

