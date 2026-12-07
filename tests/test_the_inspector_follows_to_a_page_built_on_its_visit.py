"""The inspector the user left open stays open on a section visited for the first time (UX review U21).

At the desk the page's tab group (Data | Appearance | Detail | Share) sits at the end of its band while the inspector
is closed, and across the inspector's top while it is open. The review found the group in the inspector on Plotting
and in the band on Multivariate, Spatial and Nanowells. The inspector was open on Plotting (Heat Map opens its Layout
panel while the layout is empty, ``heatmap/layout_view.open_layout_panel_if_empty``), closed on Statistics, which has
nothing for it, with the wish to have it open kept (``InspectorHost.wanted``) — and then stayed closed on every section
built on its first visit. ``inspector_service.sync`` follows the page change before such a section exists, found no
tab, and recorded the page as served, so nothing asked again once the section was built. The sync now forgets a page it
found nothing on, and ``inspector_service.retry`` asks again after the build (``centre_view._build_pending``) and when
the band's group is shown (``band_fixed_actions``).

Driven through the real window in a process of its own (``tests/_inspector_follows_case.py``), on a desk-sized screen,
walked through the rail in the order the review's tour took. ``loaded_app`` does not reproduce it: there the section
is found as the page changes, and the test passed against the defect.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent


@pytest.mark.slow
def test_the_open_inspector_opens_on_a_section_built_on_this_visit(tmp_path):
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen", "PYTHONPATH": str(REPO)}
    done = subprocess.run([sys.executable, "-m", "tests._inspector_follows_case", str(tmp_path)], cwd=REPO, env=env,
                          capture_output=True, text=True, timeout=600)
    lines = [ln for ln in done.stdout.splitlines() if ln.startswith("{")]
    assert lines, f"the case printed no result (exit {done.returncode}):\n{done.stderr[-3000:]}"
    seen = json.loads(lines[-1])
    assert {"Multivariate", "Spatial", "Image Browser"} <= set(seen["pending_before"]), \
        "both sections must still be unbuilt when the walk reaches them, or this measures nothing"
    assert seen["opened_on_plotting"] and seen["open_after_opening"]
    assert seen["Statistics"] == {"open": False, "tabs": []}
    # Image Table is found once its build's own deferred work has run (the build's retry); Cell Browser once its band's
    # group is shown (the group's).
    for key in ("Multivariate", "Spatial", "Image Browser/Image Table", "Image Browser/Cell Browser"):
        assert seen[key]["open"], f"the inspector left open stayed closed on {key}, built on this visit"
        assert "appearance" in seen[key]["tabs"], f"{key} offers an Appearance tab"
    # Closed by the user, it stays closed on the next section that has a tab for it.
    assert seen["smFISH"]["open"] is False
    # The band's sentences stack under it through the real builder (``centre_view.notes_row``, U24).
    assert seen["notes_layout"] == "QVBoxLayout"
