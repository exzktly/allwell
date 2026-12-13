"""The smFISH spot filter: a 5 x 5 Laplacian-of-Gaussian-shaped kernel applied to one 2-D plane, and its 3-D counterpart for
a whole volume (Qt-free).

It lives here, and not in ``process_microscopy``, because the whole-volume path filters with it and the orchestrator is
held to a line budget.
"""

from __future__ import annotations

import numpy as np


SMFISH_LOG_KERNEL = np.array([
    [-4, -1, 0, -1, -4],
    [-1, 2, 3, 2, -1],
    [0, 3, 4, 3, 0],
    [-1, 2, 3, 2, -1],
    [-4, -1, 0, -1, -4],
], dtype=np.float32)

#: The lateral σ, in pixels, of the Gaussian LoG the 3-D filter uses. The 2-D kernel above is *not* a sampled Gaussian LoG,
#: so "the same filter in 3-D" has no exact meaning; this is the closest one. Measured by least squares: the response of
#: ``-scipy.ndimage.gaussian_laplace`` to a unit impulse in a 5 x 5 window (``mode="constant"``), scaled by a free
#: amplitude, fitted to :data:`SMFISH_LOG_KERNEL` over σ from 0.5 to 3.0 px in steps of 0.01. The best σ is 1.37 px (amplitude
#: 64.7); the residual sum of squares is 47.7 against the kernel's own energy (sum of squares) of 140, so about two thirds of
#: the kernel is explained and one third is not. The consequence: a 3-D run's filtered values are on a different scale from a
#: 2-D run's, and a spot threshold chosen on one does not transfer to the other.
SMFISH_LOG_SIGMA_PX = 1.37

#: The smallest σ along Z, in planes. A Gaussian derivative sampled at less than half a plane collapses to a three-point
#: difference and is no longer one, so a fine XY pixel over a coarse Z step does not get a σ_z below this.
SMFISH_LOG_SIGMA_Z_FLOOR = 0.5


def apply_smfish_log(image: np.ndarray) -> np.ndarray:
    from scipy.ndimage import convolve
    return convolve(image.astype(np.float32), SMFISH_LOG_KERNEL)


def smfish_sigma(scale) -> list[float]:
    """``[σ_z, σ_y, σ_x]`` of the 3-D filter: σ_z in planes, the others in pixels. *scale* is a
    :class:`pipeline.zstack_volume.VolumeScale` (the effective spacing between measured planes and the XY pixel size, in µm).

    The lateral σ is :data:`SMFISH_LOG_SIGMA_PX`; σ_z is that physical width read in planes (``σ · x_um / z_um``), floored at
    :data:`SMFISH_LOG_SIGMA_Z_FLOOR`. A scale without a Z step or a pixel size has no σ_z: the caller falls back to the per-plane
    filter first, so asking is an error."""
    if scale.z_um is None or scale.x_um is None:
        raise ValueError("The 3-D smFISH filter needs the Z step and the pixel size.")
    sigma_z = max(SMFISH_LOG_SIGMA_Z_FLOOR, SMFISH_LOG_SIGMA_PX * scale.x_um / scale.z_um)
    return [float(sigma_z), SMFISH_LOG_SIGMA_PX, SMFISH_LOG_SIGMA_PX]


def filter_volume(stack: np.ndarray, scale) -> np.ndarray:
    """The 3-D smFISH filter of a ``ZYX`` *stack*: ``-gaussian_laplace`` with :func:`smfish_sigma`, as ``float32``.

    The sign makes a bright spot a positive peak, as the 2-D kernel does. The values are on a different scale from
    :func:`apply_smfish_log`'s (see :data:`SMFISH_LOG_SIGMA_PX`), so a threshold does not carry between the two."""
    from scipy.ndimage import gaussian_laplace

    return -gaussian_laplace(np.asarray(stack, dtype=np.float32), sigma=tuple(smfish_sigma(scale)))
