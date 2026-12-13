"""The application style sheet under every theme the app offers, for tests of how a control looks in each."""

from __future__ import annotations

import pytest

from ui import theme


@pytest.fixture(params=theme.available_themes())
def sheet(qapp, request):
    theme.apply_theme(request.param)
    before = qapp.styleSheet()
    qapp.setStyleSheet(theme.qss())
    yield theme
    theme.apply_theme("blue")
    qapp.setStyleSheet(before)
