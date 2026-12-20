"""The one decision a test that needs something outside the test stack makes when it is missing.

A developer's machine lacks the public datasets, or Trackastra, so the test **skips with the reason**; the CI job that
exists to run it names an environment variable (``ALLWELL_PUBLIC_DATA_REQUIRED``, ``ALLWELL_TRACK_REQUIRED``) that turns
the skip into a failure carrying the same reason, because a skip there reads as run and is not.
``tests/_public_data.py`` and ``tests/_track_real.py`` both call this, so the two cannot drift.
"""
from __future__ import annotations

import os

import pytest


def skip_or_fail(reason: str, required_var: str, *, failure_prefix: str = "") -> None:
    """End the test: ``pytest.fail`` with *reason* (after *failure_prefix*) when ``<required_var>=1``, else ``pytest.skip``."""
    if os.environ.get(required_var) == "1":
        pytest.fail(failure_prefix + reason)
    pytest.skip(reason)
