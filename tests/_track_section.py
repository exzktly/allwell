"""Skip a test of the Analyze form's tracking section only when the section's file is not there (tracker row J14).

``pytest.importorskip`` skips on any ``ImportError``, so a section that is present but broken (a typo in one of its own
imports) read as "this build has no section" and six tests, among them the one that pins exactly that case, skipped
instead of failing. :func:`require_section` asks whether the module can be *found*, which says nothing about whether it
imports; a present section is then imported by the test itself, and a failure there is a failure.
"""

from __future__ import annotations

import importlib.util

import pytest

SECTION = "analyze.tracking_section"


def section_is_in_this_build() -> bool:
    return importlib.util.find_spec(SECTION) is not None


def require_section() -> None:
    if not section_is_in_this_build():
        pytest.skip("this build has no Tracking section: its file was deleted")
