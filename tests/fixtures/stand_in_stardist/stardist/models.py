"""A model that finds bright blobs, for tests of what surrounds StarDist. Put this folder's parent on ``PYTHONPATH``.

Its answer depends on everything a caller passes, each in its own way: a blob is kept when its mean normalised brightness
reaches the probability threshold, and with an overlap threshold above 0.6 each blob comes out as two halves. "Downloading"
the model writes a weight file where the real one is kept; :data:`SLOW` seconds, if the environment names some, go by first.
"""

import os
import time
from pathlib import Path
from types import SimpleNamespace

import numpy as np

SLOW = "STAND_IN_STARDIST_SECONDS"


class StarDist2D:
    thresholds = SimpleNamespace(prob=0.5, nms=0.3)

    @classmethod
    def from_pretrained(cls, name):
        root = Path(os.environ.get("KERAS_HOME") or Path.home() / ".keras")
        weights = root / "models" / "StarDist2D" / name / "weights_best.h5"
        if not weights.is_file():
            weights.parent.mkdir(parents=True, exist_ok=True)
            weights.write_bytes(b"stand-in")
        return cls()

    def predict_instances(self, image, prob_thresh=None, nms_thresh=None, n_tiles=None):
        from scipy import ndimage

        time.sleep(float(os.environ.get(SLOW) or 0))
        prob = self.thresholds.prob if prob_thresh is None else prob_thresh
        overlap = self.thresholds.nms if nms_thresh is None else nms_thresh
        blobs, count = ndimage.label(np.asarray(image) > 0.3)
        out, last = np.zeros(blobs.shape, np.int32), 0
        for blob in range(1, count + 1):
            rows, cols = np.nonzero(blobs == blob)
            if len(rows) < 20 or image[rows, cols].mean() < prob:
                continue
            halves = cols > cols.mean() if overlap > 0.6 else np.zeros(len(cols), bool)
            for half in np.unique(halves):
                last += 1
                out[rows[halves == half], cols[halves == half]] = last
        return out, {}
