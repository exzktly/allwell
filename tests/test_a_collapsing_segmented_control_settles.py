"""A collapsible segmented control resized across the width its segments need settles; it never recurses.

The control's first form toggled its segments' visibility inside ``resizeEvent``, and hiding them shrank its size hint,
so the row laid it out again at another width and ``resizeEvent`` came straight back: on the unfolded Duo's Controls
sheet the every-page tour died there with a segfault (exit -11, the C stack exhausted). Run in a subprocess, since the
failure takes the interpreter down: the real builder renders Bar Plots' *Show* into an inspector row in a scroll area,
the window is swept a pixel at a time across the collapse point in both directions, ``_fit`` must never run inside
itself, and the control must end each sweep in the right form.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("PySide6")

_REPO = Path(__file__).resolve().parent.parent

_SCRIPT = r"""
import sys
sys.path.insert(0, {repo!r})
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QScrollArea, QVBoxLayout, QWidget
from ui import theme
import widgets.segmented_control as sc

app = QApplication.instance() or QApplication([])
app.setStyleSheet(theme.qss())
# How deep the body of _fit (past its guard) nests: it reads _natural_width once per run of the body.
depth, worst = [0], [0]
natural = sc.SegmentedControl._natural_width
fit = sc.SegmentedControl._fit
def counting_fit(self):
    depth[0] += 1
    try:
        fit(self)
    finally:
        depth[0] -= 1
def counting_natural(self):
    worst[0] = max(worst[0], depth[0])
    return natural(self)
sc.SegmentedControl._fit = counting_fit
sc.SegmentedControl._natural_width = counting_natural

from ui.controls.binding import Binder, MappingStore
from ui.controls.build import ColumnRows, render_rows
from review.features.barplot.controls import SPECS
spec = next(s for s in SPECS if s.id == "show")
store = MappingStore({{spec.bind: "bars"}})
win = QWidget()
outer = QVBoxLayout(win)
area = QScrollArea()
area.setWidgetResizable(True)
area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
body = QWidget()
column = QVBoxLayout(body)
binder = Binder(store)
render_rows(ColumnRows(body, column), [spec], binder)
binder.refresh()
column.addStretch(1)
area.setWidget(body)
outer.addWidget(area)
win.show()
app.processEvents()
for width in list(range(600, 150, -1)) + list(range(150, 600)):
    win.resize(width, 200)
    app.processEvents()
(seg,) = [w for w in win.findChildren(sc.SegmentedControl) if w.isVisible()]
assert worst[0] == 1, f"_fit re-entered itself {{worst[0]}} deep: a show or hide inside a resize came back to it"
assert not seg.isCollapsed(), "wide again, the control is still collapsed"
win.resize(160, 200)
app.processEvents()
assert seg.isCollapsed(), "narrow, the control did not collapse"
print("settled")
"""


def test_sweeping_the_width_across_the_collapse_point_settles():
    """The edit that breaks it: drop the re-entry guard in ``_fit`` (its body nests two deep in this sweep already,
    and on the unfolded Duo's sheet it nested until the C stack ran out)."""
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    done = subprocess.run([sys.executable, "-c", _SCRIPT.format(repo=str(_REPO))], env=env, capture_output=True,
                          text=True, timeout=120)
    assert done.returncode == 0 and "settled" in done.stdout, (
        f"the control did not settle (exit {done.returncode}): {done.stderr[-800:]}")
