"""A check row whose label is read from the state keeps its description and its greyed reason when it is relabelled.

The binder (``ui/controls/binding.py::Binder._refresh_one``) writes a control's tooltip — the spec's description, and
the reason when the control is greyed — and then, for a label read from the store, relabels it. ``CheckRow.setText``
replaced the tooltip with the bare new name, so a Nanowells ▸ Layers row greyed in the same refresh that changed its
label (*Tiles* becoming *Tiles (not on the lattice frame)*) told neither what it draws nor why it cannot be ticked,
until some later refresh happened to leave the label alone.

Name the wrong implementation that still passes: a row that keeps the old *name* in its tooltip after a relabel (the
first paragraph is checked to be the new one), and a row that keeps the description but drops the reason (both
paragraphs are checked, and the greyed state is checked to be the reason's).
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtWidgets import QVBoxLayout, QWidget  # noqa: E402

DESCRIPTION = "Draw the imaging tiles' outlines."
REASON = "The lattice frame cannot draw tiles."
RELABELLED = "Tiles (not on the lattice frame)"


def _layers(qtbot):
    """Two Layers-like check specs through the real ``render_check_list`` and ``Binder``: *Tiles* reads its label and
    its greyed reason from the same setting, so one refresh both relabels and greys it."""
    from ui.controls import spec as k
    from ui.controls.binding import Binder, MappingStore
    from ui.controls.build import render_check_list
    from ui.controls.spec import ControlSpec

    store = MappingStore({"lattice": False, "l.tiles": True, "l.wells": True})

    def label(s):
        return RELABELLED if s.read("lattice") else "Tiles"

    def disabled(s):
        return REASON if s.read("lattice") else None

    specs = [ControlSpec(id="tiles", kind=k.CHECKBOX, label=label, place=k.data("Layers"), bind="l.tiles",
                         tooltip=DESCRIPTION, disabled=disabled),
             ControlSpec(id="wells", kind=k.CHECKBOX, label="Wells", place=k.data("Layers"), bind="l.wells",
                         tooltip="Draw the wells.")]
    binder = Binder(store)
    host = QWidget()
    qtbot.addWidget(host)
    layout = QVBoxLayout(host)
    rows, bound = render_check_list(host, specs, binder)
    layout.addWidget(rows)
    binder.refresh()
    return host, binder, bound["tiles"].widget


def test_a_row_greyed_and_relabelled_in_one_refresh_keeps_its_description_and_reason(qtbot):
    _host, binder, row = _layers(qtbot)        # the host is held here: qtbot keeps only a weak reference
    assert row.toolTip() == f"Tiles\n\n{DESCRIPTION}"

    binder.write("lattice", True)
    assert row.text() == RELABELLED and not row.isEnabled()
    assert row.toolTip() == f"{RELABELLED}\n\n{DESCRIPTION}\n\n{REASON}", \
        f"after the relabelling refresh the tooltip reads {row.toolTip()!r}"

    binder.refresh()                     # a refresh that leaves the label alone composes the same tooltip
    assert row.toolTip() == f"{RELABELLED}\n\n{DESCRIPTION}\n\n{REASON}"

    binder.write("lattice", False)       # enabled and named back: the reason goes, the description stays
    assert row.isEnabled() and row.toolTip() == f"Tiles\n\n{DESCRIPTION}", \
        f"after the row was enabled again the tooltip reads {row.toolTip()!r}"


def test_a_bare_row_relabelled_shows_its_new_name_alone(qtbot):
    """No host tip: the tooltip is the whole name, the new one after ``setText``."""
    from widgets.check_row import CheckRow

    row = CheckRow("Wells")
    qtbot.addWidget(row)
    row.setText("Wells (12)")
    assert row.toolTip() == "Wells (12)"
    row.setToolTip("Draw the wells.")
    row.setText("Wells (13)")
    assert row.toolTip() == "Wells (13)\n\nDraw the wells."
    row.setToolTip("")
    assert row.toolTip() == "Wells (13)"
