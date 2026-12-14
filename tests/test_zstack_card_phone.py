"""The Analyze form's *Z stack* card fits a phone (row P5; geometry, so a UI-lane file that runs locally and never in CI).

The card appears only once the input scan has found a stack, and its *Plane* row, its *Planes* range, its stride and its
two notes appear only once a handling or a value is chosen, so the every-page render test (which measures the form before
anything is chosen) never sees them (CLAUDE.md §7.10 #1). Here the real ``AnalyzeTab`` is put in phone layout on a 432 px
screen, scanned onto an 11-plane plate, driven into each state, and the card's controls are measured against the form's
viewport: nothing wider than the viewport, nothing cut off its right edge, no sideways scroll.
"""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QAbstractSpinBox, QApplication, QComboBox, QLabel, QLineEdit

from core import phone_layout
from tests.test_zstack_card import CARD, _choose, _land, _make_phase

PHONE_WIDTH = 432


@pytest.fixture
def phone_tab(qtbot, monkeypatch):
    import analyze.run_footer

    monkeypatch.setattr(analyze.run_footer, "load_remotes", lambda: {})
    from analyze.tab import AnalyzeTab

    t = AnalyzeTab()
    qtbot.addWidget(t)
    t.resize(PHONE_WIDTH, 900)
    t.show()
    qtbot.waitExposed(t)
    phone_layout.set_on(True)
    # A bare tab will not narrow below its desk minimum, so the form's scroll area is held at the phone's width, which
    # is what the phone shell does to it.
    t._left_sidebar.setFixedWidth(PHONE_WIDTH)
    for _ in range(5):
        QApplication.processEvents()
    yield t
    phone_layout.set_on(False)


def _pump() -> None:
    for _ in range(5):
        QApplication.processEvents()


def _viewport(tab):
    assert tab._left_sidebar.viewport().width() <= PHONE_WIDTH, "the form is not held at the phone's width"
    return tab._left_sidebar.viewport()


def _measure(tab) -> list[str]:
    """What the card shows that does not fit the form's viewport: a control or note running past its right edge, or
    narrower than it needs; the card wider than the viewport."""
    card = tab._section_widgets[CARD]
    viewport = _viewport(tab)
    problems = []
    bar = tab._left_sidebar.horizontalScrollBar()
    if bar.maximum() > 0:
        problems.append(f"the form scrolls sideways by {bar.maximum()} px")
    need = card.minimumSizeHint().width()
    if need > viewport.width():
        problems.append(f"the card asks for {need} px of a {viewport.width()} px viewport")
    for kind in (QComboBox, QLineEdit, QAbstractSpinBox, QLabel):
        for w in card.findChildren(kind):
            if not w.isVisibleTo(card) or isinstance(w.parentWidget(), (QComboBox, QAbstractSpinBox)):
                continue
            right = w.mapTo(viewport, w.rect().topRight()).x()
            if right > viewport.width():
                problems.append(f"{kind.__name__} {getattr(w, 'text', lambda: '')()!r} ends at {right} "
                                f"of {viewport.width()}")
            if isinstance(w, QLabel) and w.wordWrap():
                if w.height() < w.heightForWidth(w.width()):
                    problems.append(f"the note {w.text()!r} is cut: {w.height()} px of {w.heightForWidth(w.width())}")
    return problems


def test_the_card_at_its_default_fits_a_phone(phone_tab, qtbot, tmp_path):
    _land(phone_tab, qtbot, tmp_path)
    _pump()
    assert not phone_tab._section_widgets[CARD].isHidden()
    assert _measure(phone_tab) == []


def test_the_plane_row_fits_a_phone(phone_tab, qtbot, tmp_path):
    _land(phone_tab, qtbot, tmp_path)
    _choose(phone_tab, "plane")
    phone_tab._z_plane_edit.setText("11")
    _pump()
    assert phone_tab._z_plane_edit.isVisibleTo(phone_tab._section_widgets[CARD])
    assert _measure(phone_tab) == []


def test_the_range_stride_readout_and_phase_note_together_fit_a_phone(phone_tab, qtbot, tmp_path):
    _land(phone_tab, qtbot, tmp_path, 120)
    _make_phase(phone_tab)
    phone_tab._z_range_control.low.setValue(3)
    phone_tab._z_range_control.high.setValue(118)
    phone_tab._z_step_edit.setText("2")
    _pump()
    card = phone_tab._section_widgets[CARD]
    assert phone_tab._z_readout_lbl.isVisibleTo(card) and phone_tab._z_phase_lbl.isVisibleTo(card)
    assert _measure(phone_tab) == []


def test_a_restored_plane_note_fits_a_phone(phone_tab, qtbot, tmp_path):
    _land(phone_tab, qtbot, tmp_path)
    phone_tab._apply_pipeline_info({"execution_options": {"z_handling": "plane", "z_plane_index": 13}})
    _pump()
    assert phone_tab._z_restore_lbl.isVisibleTo(phone_tab._section_widgets[CARD])
    assert _measure(phone_tab) == []


def test_the_whole_volume_rows_and_cost_note_fit_a_phone(phone_tab, qtbot, tmp_path):
    """Whole volume's Z step, pixel size, method and smFISH rows and its cost lines appear only once it is chosen (§7.10 #1)."""
    _land(phone_tab, qtbot, tmp_path)
    combo = phone_tab._seg_method_cb
    combo.setCurrentIndex(combo.findData("classical_threshold"))
    row = phone_tab._form_state.channels[0]
    phone_tab._form_binder.write(f"analyze.channel.{row.uid}.name", "GFP")
    phone_tab._form_binder.write(f"analyze.channel.{row.uid}.smfish", True)
    _choose(phone_tab, "volume")
    phone_tab._z_step_um_edit.setText("0.5")
    phone_tab._z_pixel_size_um_edit.setText("0.325")
    _pump()
    card = phone_tab._section_widgets[CARD]
    shown = (phone_tab._z_step_um_edit, phone_tab._z_pixel_size_um_edit, phone_tab._z_volume_method_combo, phone_tab._z_smfish_filter_combo,
             phone_tab._z_cost_lbl)
    assert all(w.isVisibleTo(card) for w in shown)
    assert _measure(phone_tab) == []
