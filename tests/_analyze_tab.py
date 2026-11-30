"""The Analyze form as a test builds it: a real ``AnalyzeTab`` with no remotes configured.

``load_remotes`` reads the user's remotes file; stubbed to an empty mapping, the form's *Run on* offers this machine
only, whatever the machine running the test has configured. A test that needs a remote adds one through
``tests/_remotes.add_remote``.
"""

from __future__ import annotations

import pytest


@pytest.fixture
def tab(qtbot, monkeypatch):
    import analyze.run_footer

    monkeypatch.setattr(analyze.run_footer, "load_remotes", lambda: {})
    from analyze.tab import AnalyzeTab

    t = AnalyzeTab()
    qtbot.addWidget(t)
    return t
