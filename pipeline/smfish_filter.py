"""The smFISH spot filter: a 5 x 5 Laplacian-of-Gaussian-shaped kernel applied to one 2-D plane (Qt-free).

It lives here, and not in ``process_microscopy``, because the whole-volume path filters per plane with it and the
orchestrator is held to a line budget.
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


def apply_smfish_log(image: np.ndarray) -> np.ndarray:
    from scipy.ndimage import convolve
    return convolve(image.astype(np.float32), SMFISH_LOG_KERNEL)
