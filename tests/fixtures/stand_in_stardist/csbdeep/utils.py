"""``normalize`` as csbdeep does it, by percentiles."""

import numpy as np


def normalize(x, pmin=3, pmax=99.8, axis=None, clip=False, eps=1e-20, dtype=np.float32):
    low, high = (np.percentile(x, p, axis=axis, keepdims=True) for p in (pmin, pmax))
    out = (np.asarray(x, dtype) - low) / (high - low + eps)
    return np.clip(out, 0, 1) if clip else out
