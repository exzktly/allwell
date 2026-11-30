"""Phone layout's Controls sheet builds its own copy of a band control rendered from a spec (``ui/controls/sheet``).

The band is laid out as a form (``ControlBand.setForm``); an item the builder rendered from a spec carries its record
(the spec and the page's binder), so the sheet renders the spec again into its row on the same binder. The band's
widget stays in the band, out of sight, and comes back as it was; a hand-built item is moved as before. A sheet that
moved the band's widget instead would hold that very widget; one that built a copy off the binder would leave the copy
deaf to the state.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QPushButton  # noqa: E402

from ui.controls import spec as k  # noqa: E402
from ui.controls.binding import Binder, MappingStore, bound_of  # noqa: E402
from ui.controls.build import render_band  # noqa: E402
from ui.controls.sheet import rebuild_for_sheet  # noqa: E402
from ui.controls.spec import ControlSpec, Option  # noqa: E402
from widgets.control_band import ControlBand  # noqa: E402

_SPECS = [
    ControlSpec(id="metric", kind=k.CHOICE, label="Metric", place=k.band(), bind="p.metric",
                options=(Option("a", "Area"), Option("b", "Brightness"))),
    ControlSpec(id="bins", kind=k.NUMBER, label="Bins", place=k.band(), bind="p.bins", minimum=1, maximum=99,
                visible=lambda s: s.read("p.metric") == "a"),
]


@pytest.fixture
def band(qtbot):
    store = MappingStore({"p.metric": "a", "p.bins": 12})
    binder = Binder(store)
    band = ControlBand()
    qtbot.addWidget(band)
    built = render_band(band, _SPECS, binder)
    hand = QPushButton("Hand-built")
    band.add_scope("", hand)
    binder.refresh()
    band.show()
    return band, binder, built, hand


def test_the_sheet_holds_its_own_copy_of_a_spec_control_on_the_page_s_binder(band):
    band, binder, built, hand = band
    original = built["metric"].widget
    band.setForm(True, label_width=100, row_height=30, gap=4, rebuild=rebuild_for_sheet)
    form = band.form()
    copy = next((w for w in form.host.findChildren(type(original))
                 if w is not original and bound_of(w) is not None and bound_of(w).spec.id == "metric"), None)
    assert copy is not None, "the sheet built no copy of the Metric control: it moved the band's widget"
    assert not original.isVisibleTo(form.host), "the band's own widget waits out of sight while the sheet is open"
    assert hand.parentWidget() is not None and form.host.isAncestorOf(hand), "a hand-built item is moved as before"
    copy.setCurrentIndex(copy.findData("b"))            # the user picks in the sheet
    assert binder.store.read("p.metric") == "b" and original.currentData() == "b", "both copies follow the state"
    bins_row = next(row for row, item in form.rows("Data") if bound_of(item) is None and item.findChildren(
        type(built["bins"].widget)))
    assert bins_row.isHidden(), "the row of a control the state hides is hidden"

    band.setForm(False)
    assert built["metric"].widget is original and band.isAncestorOf(original) and not original.isHidden()
    assert band.isAncestorOf(hand)
