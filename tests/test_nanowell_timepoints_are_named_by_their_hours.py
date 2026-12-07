"""A nanowell figure names its timepoint as the page's Timepoint control does, by its hours.

The control lists "0 h" and "5 h"; the Array title read "A01 · t_c", QC's columns "t_c" / "t_a", and Position's
heading "By ring · t_a" — the pipeline's labels, which a reader cannot match to the control. Headings carry the label
with its hours (``summary_compute.timepoint_phrase``, the form Statistics already uses); QC's narrow columns carry the
control's own name (UX review U6).
"""
from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from tests.test_nanowell_array_hover import array  # noqa: E402,F401 — the fixture: A01 at t_c and t_a


def test_the_array_title_names_the_timepoint_with_its_hours(array):  # noqa: F811
    hours = array.data.times_h["t_a"]
    titles = [ax.get_title(loc="left") for ax in array.drawn.ax.figure.axes]
    assert f"A01 · t_a · {hours:g} h" in titles, titles


def test_qc_names_each_column_as_the_timepoint_control_does():
    from matplotlib.figure import Figure

    from review.features.nanowell import _qc_render
    from review.features.nanowell.qc_compute import QcCell, QcMatrix

    cells = {("A01", tp): QcCell("A01", tp, "addressed") for tp in ("t_c", "t_a")}
    matrix = QcMatrix(wells=["A01"], timepoints=["t_c", "t_a"], cells=cells, checked_any=True,
                      times_h={"t_c": 0.0, "t_a": 5.0})
    fig = Figure(figsize=(6, 4))
    drawn = _qc_render.draw_qc(fig, matrix, which="all", out_dir=None)
    assert [t.get_text() for t in drawn.ax.get_xticklabels()] == ["0 h", "5 h"]
