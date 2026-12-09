"""A picker's summary stands level with the band's other summaries (design tracker P12).

Measured in geometry under the theme, so it is a UI-lane test (``tests/_lanes.py::UI_LANE_FILES``). The behaviour —
caption above, value inside — is held by ``tests/test_a_summary_keeps_its_caption_apart.py``.
"""

from __future__ import annotations

from PySide6.QtWidgets import QToolButton, QWidget

from widgets.control_band import ControlBand
from widgets.summary_button import set_summary


_HOSTS: list[QWidget] = []


def test_a_picker_stands_level_with_the_other_summaries_on_the_band(qapp):
    """Under the theme a picker's face (a push button) was 25 px tall and a panel's (a tool button) 28, and the band,
    which aligns its items at the bottom, set the picker's caption and button 3 px lower than their neighbours'."""
    from PySide6.QtWidgets import QHBoxLayout

    from ui import theme
    from widgets.multi_select import MultiSelectButton

    host = QWidget()
    _HOSTS.append(host)
    host.setStyleSheet(theme.qss())
    QHBoxLayout(host).setContentsMargins(0, 0, 0, 0)
    band = ControlBand(host)
    host.layout().addWidget(band)
    panel = QToolButton()
    set_summary(panel, "Statistics", "SEM")
    picker = MultiSelectButton(None, noun="Timepoints", title="Timepoints", plain=True)
    picker.setFaceFormatter(lambda _c, _a: ("Timepoints", "all 1"))
    band.add_scope("", panel)
    band.add_scope("", picker)
    host.resize(900, band.band_height())
    host.show()
    qapp.processEvents()
    face = picker.faceButton()
    assert face.height() == panel.height() == ControlBand.ROW_H, (face.height(), panel.height())
    assert face.mapTo(host, face.rect().topLeft()).y() == panel.mapTo(host, panel.rect().topLeft()).y()
    host.hide()
