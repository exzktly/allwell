"""What the check a person runs on their own files (``agent/check``) needs of Review beside its answers and comparisons."""

from __future__ import annotations

import importlib

from review.data.memory_budget import available_memory_bytes, physical_memory_bytes
from review.data.parquet_cache import keep_locally


def memory(_ctx=None, _params=None) -> dict:
    """The computer's memory, by the rule a load is budgeted with; ``None`` for what cannot be read."""
    return {"available_bytes": available_memory_bytes(), "bytes": physical_memory_bytes()}


def keep_caches_away(_ctx, out_dir) -> None:
    """Keep the fast copies of the tables in *out_dir* in this process's own folder: the check writes nothing beside them."""
    keep_locally(out_dir, "the check writes nothing beside the results")


def what_to_compare(ctx, _params=None) -> dict:
    """The plots, tests and nanowell views and tests this app offers, from its own rosters."""
    return {"plots": list(ctx.features.sub_leaves("Plotting")),
            "tests": list(importlib.import_module("review.features.stats.controller").TEST_LABELS),
            "nanowell_views": ["distribution", "array", "extremes"],
            "nanowell_tests": list(importlib.import_module("review.features.nanowell.statistics_compute").TEST_KEYS)}
