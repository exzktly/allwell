"""Pure logic + I/O helpers for the smFISH tab.

Holds the image-reference dataclass, member classifier, and zip scanning so
``review/tabs/smfish_tab_view.py`` only handles GUI work.
"""

from __future__ import annotations

import io
import logging

import numpy as np

from review.data.image_discovery import ImgRef as SmfishImgRef
from review.data.smfish_frames import make_classifier, scan_well_zip  # noqa: F401  (the tab and the worker take them from here)
from review.data.zip_members import read_member_bytes


logger = logging.getLogger("smfish_tab")


def read_image_arrays(sm_ref: SmfishImgRef, mk_ref: SmfishImgRef) -> tuple | None:
    """Decode a (smFISH/log image, mask) pair into ``np.ndarray``s.

    Returns ``(log_img, labels, sorted_inside_label_vals)`` or ``None`` when
    either image fails to load.
    """
    sm_raw = read_member_bytes(zip_path=sm_ref.zip_path, member=sm_ref.zip_member, logger=logger)
    mk_raw = read_member_bytes(zip_path=mk_ref.zip_path, member=mk_ref.zip_member, logger=logger)
    if sm_raw is None or mk_raw is None:
        return None
    from tifffile import imread

    log_img = imread(io.BytesIO(sm_raw)).astype(np.float32)
    labels = imread(io.BytesIO(mk_raw))
    vals = log_img[labels > 0]
    sorted_vals = np.sort(vals) if vals.size else np.array([], dtype=np.float32)
    return log_img, labels, sorted_vals


# Re-exports — the canonical implementations now live in image_identity.
# Kept here so existing callers `from review.features.smfish.controller
# import normalize_well_token, normalize_id` keep working without churn.
