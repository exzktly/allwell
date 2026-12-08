"""Whether the Tracking feature is in this build, for the rosters that name its page (tracker row J14).

A roster of pages, files or sites that lists Tracking is true of a build that has the feature and false of one that deleted
it, and a guard that holds the roster against the tree then names the entry as "listed but gone". Those guards stay in a
build without the feature (they are not ``test_tracking_*``), so each reads its roster through :func:`in_this_build` or
:func:`keep`. A roster that does *not* ask is a failure in the deleted copy that
``tests/test_track_feature_removable.py`` runs; with the feature present nothing here changes a roster.
"""

from __future__ import annotations

import importlib.util

#: The feature's page package. Looked up, never imported: asking must not load what it asks about.
PACKAGE = "review.features.tracking"


def in_this_build() -> bool:
    return importlib.util.find_spec(PACKAGE) is not None


def keep(items, *, tracking):
    """*items* with the Tracking entries dropped when the feature is not in this build. *tracking* says which are its
    entries: a predicate for a list, tuple or dict key."""
    if in_this_build():
        return items
    if isinstance(items, dict):
        return {k: v for k, v in items.items() if not tracking(k)}
    return type(items)(i for i in items if not tracking(i))
