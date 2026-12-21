"""The Cell Inspector in the real window, at the desk and on an upright phone, measured with the every-page checks.

The every-page tour cannot see the inspector: it is behind a button (*Inspect cell*) the tour never presses (CLAUDE.md
§7.10 #1). On a phone the card was a 107 px sliver of the Controls sheet (a scroll area inside the sheet's own), its ⟲ ⟳ ‹ ›
were 34 to 41 px wide, under the touch floor, and at both sizes a line of its figure was drawn off it. Each screen runs
in a process of its own (``tests/_cell_inspector_phone_case.py``), as the every-page cases do, since a full app is never
reclaimed in-process (CLAUDE.md §2)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent


def _case(screen: str, tmp_path: Path) -> dict:
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen", "ALLWELL_DESKTOP": "1", "PYTHONPATH": str(REPO),
           "ALLWELL_STATE_DIR": str(tmp_path / "state"), "HOME": str(tmp_path / "home")}
    done = subprocess.run([sys.executable, "-m", "tests._cell_inspector_phone_case", screen, str(tmp_path / "data")],
                          cwd=REPO, env=env, capture_output=True, text=True, timeout=600)
    lines = [ln for ln in done.stdout.splitlines() if ln.startswith("{")]
    assert lines, f"the case printed no result (exit {done.returncode}):\n{done.stderr[-3000:]}"
    return json.loads(lines[-1])


@pytest.mark.slow
@pytest.mark.timeout(600)
@pytest.mark.parametrize("screen", ["desk", "phone-upright"])
def test_the_inspector_fits_the_window_with_nothing_off_its_figure(screen, tmp_path):
    seen = _case(screen, tmp_path)
    assert seen["opened"] and seen["drawn"] and seen["on_detail"], seen
    # the Cell Browser's Inspect cell: in the band at the desk, in the Controls sheet on a phone; only with a cell focused
    assert (seen["browser_btn_unfocused"], seen["browser_btn_focused"], seen["browser_opened"]) == (False, True, True), seen
    assert seen["findings"] == []
    assert seen["off_figure"] == []
    if screen == "phone-upright":
        assert seen["buttons_only"]
        assert seen["inner_scroll_max"] == 0                                # the sheet scrolls the card; nothing scrolls inside it
        assert seen["glyph_widths"] and min(seen["glyph_widths"]) >= 48     # the touch floor at the phone's unit, less a pixel
