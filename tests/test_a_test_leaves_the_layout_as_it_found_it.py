"""The harness fixture that fails a test leaving phone layout or the touch unit changed (CLAUDE.md §2, fast-lane rule 12).

A fixture's own behaviour is only seen by running tests under it, so each case writes a small test file beside a conftest that
re-exports the real fixtures from ``tests/conftest.py``, runs pytest on it in a subprocess, and reads the outcome. The wrong
implementations these cases fail: a fixture that repairs silently (the leaking test would pass), one that only checks the flag
(the touch unit case), one that compares to the desk rather than to the start (a module fixture holding phone layout would fail
every test of its file), and one that does not restore (every later test would fail too)."""

from __future__ import annotations

import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

pytest.importorskip("PySide6")

ROOT = Path(__file__).resolve().parent.parent

CONFTEST = """
from tests.conftest import _a_test_leaves_the_layout_as_it_found_it, _a_file_leaves_the_desk_layout  # noqa: F401
"""


def _run(tmp_path, body: str) -> str:
    (tmp_path / "conftest.py").write_text(CONFTEST)
    (tmp_path / "test_case.py").write_text(textwrap.dedent(body))
    out = subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "-p", "no:randomly", "-q", "-rA", "test_case.py"],
        cwd=tmp_path, capture_output=True, text=True, timeout=120,
        env={**__import__("os").environ, "PYTHONPATH": str(ROOT), "QT_QPA_PLATFORM": "offscreen"})
    return out.stdout + out.stderr


def test_a_test_that_leaves_the_touch_unit_on_fails_by_name_and_the_next_test_passes(tmp_path):
    out = _run(tmp_path, """
        def test_leaks():
            from core import phone_layout
            from ui import theme
            phone_layout.set_on(True)
            theme.set_touch_unit(3.0)
            phone_layout.set_on(False)          # the bare flag reset: the touch unit stays

        def test_innocent():
            from ui import theme
            assert theme.touch_unit() is None
    """)
    assert "ERROR test_case.py::test_leaks" in out and "test_case.py::test_leaks left the layout changed" in out, out
    assert "touch unit None -> 3.0" in out, out
    assert "PASSED test_case.py::test_innocent" in out, out


def test_a_module_fixture_holding_phone_layout_is_not_reported_against_each_test(tmp_path):
    out = _run(tmp_path, """
        import pytest

        @pytest.fixture(scope="module", autouse=True)
        def phone():
            from core import phone_layout
            from ui import theme
            phone_layout.set_on(True)
            theme.set_touch_unit(3.0)
            yield
            theme.set_touch_unit(None)
            phone_layout.set_on(False)

        def test_a():
            pass

        def test_b():
            pass
    """)
    assert "PASSED test_case.py::test_a" in out and "PASSED test_case.py::test_b" in out, out
    assert "left the layout changed" not in out and "ended in phone layout" not in out, out


def test_a_module_fixture_that_never_gives_phone_layout_back_fails_the_file(tmp_path):
    out = _run(tmp_path, """
        import pytest

        @pytest.fixture(scope="module", autouse=True)
        def phone():
            from ui import theme
            theme.set_touch_unit(3.0)
            yield

        def test_a():
            pass
    """)
    assert "test_case ended in phone layout" in out, out
