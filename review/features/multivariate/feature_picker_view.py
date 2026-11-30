"""What the Multivariate page's **Features** row reads.

The page itself is specs (``controls.SPECS``: Standardize and the column picker, a multi-select whose entries are the
dataset's feature columns under a heading per family, Intensity / Shape / Ratios). The columns come from
``collect.available_feature_columns`` (metric registry x detected channels, plus ``detect_shape_features`` for the shape
morphology columns actually emitted by this run, plus active ratios), so a dataset that computed a different set of
shape properties surfaces exactly those; they are never a hardcoded catalog.
"""

from __future__ import annotations

from review.features.multivariate.collect import available_feature_columns
from widgets.multi_select import summarise


def features_summary(ctx) -> str:
    """``3 of 12`` — what the band's Features row reads."""
    st = ctx.state.feature_slice("multivariate")
    if st is None:
        return ""
    total = sum(len(cols) for cols in available_feature_columns(ctx).values())
    return summarise(len(st.feature_cols), total)
