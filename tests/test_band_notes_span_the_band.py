"""The sentences under the Plotting band read across the page, one a line (UX review U24).

The band's help lines — what Group by did (``_plotting_grouping_note``) and why a plot has no nanowell view
(``observation_band``'s cells-only note) — sat side by side in a row with a trailing stretch. A word-wrapped label in
a row is given its wrapped size hint, not the row's width, so the grouping sentence ran down a narrow column of a few
words a line beside an empty page. ``centre_view.notes_row`` is the row ``build_centre`` lays them in.
"""

from __future__ import annotations

from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from review.core.centre_view import notes_row
from ui import theme

GROUPING = ("Grouped by Treatment: each bar pools the wells of one treatment, and the error bars are the spread "
            "between those wells rather than between the cells inside any one of them.")
CELLS_ONLY = "Nanowell views are not offered here: this plot reads cells."


def test_each_band_note_takes_the_band_s_width(qtbot):
    host = QWidget()
    qtbot.addWidget(host)
    outer = QVBoxLayout(host)
    outer.setContentsMargins(0, 0, 0, 0)
    notes = notes_row(host)
    outer.addWidget(notes)
    outer.addStretch(1)
    labels = []
    for text in (GROUPING, CELLS_ONLY):
        label = QLabel(text)
        label.setWordWrap(True)
        notes.layout().addWidget(label)
        labels.append(label)
    host.resize(1200, 400)
    host.show()
    qtbot.waitExposed(host)

    inner = 1200 - 2 * theme.Metrics.page_inset
    for label in labels:
        assert label.x() == theme.Metrics.page_inset, "a note starts at the page inset"
        assert label.width() == inner, f"{label.text()[:20]!r} is {label.width()} px wide in a {inner} px row"
    # One line each at this width: the long sentence is not folded into a column.
    line = labels[0].fontMetrics().lineSpacing()
    assert labels[0].height() < 2 * line, f"the grouping sentence wrapped to {labels[0].height()} px"
