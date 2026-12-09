"""The control specs, the builder and the binding layer (``ui/controls``), without a page.

Each test builds the case where the right and wrong implementations differ (CLAUDE.md §7.8 rule 2): a binder that
wrote back what it put in, a switch synced quietly whose knob stayed put, a foot row whose Enter went to the first
button, a choice whose state is not its first entry.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication, QDialog, QVBoxLayout, QWidget  # noqa: E402

from ui.controls import spec as k  # noqa: E402
from ui.controls.binding import REASON_PROPERTY, Binder, MappingStore, bound_of  # noqa: E402
from ui.controls.build import render_band, render_foot, render_form, render_rows  # noqa: E402
from ui.controls.spec import ControlSpec, Option, Placement  # noqa: E402
from widgets.summary_button import summary_of  # noqa: E402


def _choice(**kw):
    base = dict(id="metric", kind=k.CHOICE, label="Metric", place=k.band(), bind="page.metric",
                options=(Option("a", "Alpha"), Option("b", "Beta"), Option("c", "Gamma", enabled=False, tip="no")))
    base.update(kw)
    return ControlSpec(**base)


# ── the spec refuses what the design language forbids ───────────────────────

@pytest.mark.parametrize("kw, words", [
    (dict(kind=k.SWITCH, place=k.band(), options=None), "switch"),
    (dict(kind=k.SWITCH, place=k.card("Input"), options=None), "switch"),
    (dict(kind=k.SEGMENTED, options=tuple(Option(i, str(i)) for i in range(6))), "segmented"),
    (dict(kind=k.SEGMENTED, options=(Option(1, "One"),)), "segmented"),
    (dict(kind=k.ACTION, bind="", options=None, button="loud", on_press=lambda s: None), "button kinds"),
    (dict(kind=k.ACTION, bind="", options=None, button=k.PRIMARY), "on_press"),
    (dict(label="Metric:"), "colon"),
    (dict(label="Open..."), "…"),
    (dict(label=""), "no label"),
    (dict(bind=""), "bound"),
    (dict(kind="dial"), "not a kind"),
    (dict(options=None), "options"),
    (dict(decimals=lambda s: 1), "only a number"),
    (dict(minimum=lambda s: -1.0), "only a number"),
])
def test_a_spec_that_breaks_the_rules_is_refused(kw, words):
    with pytest.raises(ValueError, match=words):
        _choice(**kw)


def test_a_switch_in_an_inspector_row_and_a_checkbox_on_a_band_are_allowed():
    ControlSpec(id="s", kind=k.SWITCH, label="Show significance", place=k.appearance("Plot"), bind="p.s")
    ControlSpec(id="c", kind=k.CHECKBOX, label="Fixed cohort", place=k.band(), bind="p.c")


def test_a_placement_names_a_home():
    with pytest.raises(ValueError, match="home"):
        Placement("sidebar")


def test_two_controls_on_a_page_cannot_share_an_id():
    with pytest.raises(ValueError, match="share"):
        k.by_id([_choice(), _choice()])


# ── the binding layer ───────────────────────────────────────────────────────

def _band(qapp):
    from widgets.control_band import ControlBand
    return ControlBand()


def test_the_binder_shows_the_state_and_writes_only_the_user_s_change(qapp):
    store = MappingStore({"page.metric": "b"})
    binder = Binder(store)
    band = _band(qapp)
    built = render_band(band, [_choice()], binder)
    binder.refresh()
    combo = built["metric"].widget
    # "b" is not the first entry: a binder that left the combo where filling it put it would show "Alpha".
    assert combo.currentText() == "Beta"
    assert store.writes == [], "filling the control and selecting the state's value wrote it back"
    combo.setCurrentIndex(0)                    # the user's choice
    assert store.writes == [("page.metric", "a")]
    store.values["page.metric"] = "b"           # changed elsewhere
    binder.refresh()
    assert combo.currentText() == "Beta"
    assert store.writes == [("page.metric", "a")]
    # The greyed entry keeps its reason.
    assert not combo.model().item(2).isEnabled()


def test_a_greyed_control_says_why_and_a_hidden_one_hides_its_labelled_item(qapp):
    store = MappingStore({"page.metric": "a", "locked": True, "shown": True})
    binder = Binder(store)
    band = _band(qapp)
    spec = _choice(tooltip="What each dot is.",
                   disabled=lambda s: "Nothing to measure." if s.read("locked") else None,
                   visible=lambda s: bool(s.read("shown")))
    built = render_band(band, [spec], binder)
    binder.refresh()
    w = built["metric"].widget
    assert not w.isEnabled()
    assert w.property(REASON_PROPERTY) == "Nothing to measure."
    assert w.toolTip() == "What each dot is.\n\nNothing to measure."
    store.values["locked"] = False
    binder.refresh()
    assert w.isEnabled() and w.toolTip() == "What each dot is." and w.property(REASON_PROPERTY) == ""
    store.values["shown"] = False
    binder.refresh()
    item = built["metric"].item
    assert item is not None and item.isHidden(), "the label above the control stayed when the control was hidden"


def test_a_switch_synced_from_state_moves_its_knob(qapp):
    """A switch's knob follows a ``toggled`` the binder blocks; the switch must paint its true state anyway
    (``ToggleSwitch.checkStateSet``). The adapter reports the knob, so this fails if the knob stays put."""
    store = MappingStore({"p.sig": False})
    binder = Binder(store)
    host = _Rows()
    spec = ControlSpec(id="sig", kind=k.SWITCH, label="Show significance", place=k.appearance("Plot"),
                       bind="p.sig")
    built = render_rows(host, [spec], binder)
    binder.refresh()
    switch = built["sig"].widget
    assert switch.knobPosition == 0.0
    store.values["p.sig"] = True
    binder.refresh()
    assert switch.isChecked() and switch.knobPosition == 1.0
    assert built["sig"].adapter.shown() is True
    assert store.writes == []


def test_a_store_whose_write_starts_no_refresh_still_gets_its_derived_state(qapp):
    store = MappingStore({"p.n": 3})
    binder = Binder(store)
    seen = []
    binder.after_refresh(lambda: seen.append(store.read("p.n")))
    host = _Rows()
    spec = ControlSpec(id="n", kind=k.NUMBER, label="Average over", place=k.data("Smoothing"), bind="p.n",
                       minimum=1, maximum=9)
    built = render_rows(host, [spec], binder)
    binder.refresh()
    built["n"].widget.setValue(5)
    assert store.writes == [("p.n", 5)]
    assert seen[-1] == 5


def test_a_page_row_reads_its_summary_and_opens_its_page(qapp):
    store = MappingStore({"features": 3})
    opened = []
    spec = ControlSpec(id="features", kind=k.PAGE_ROW, label="Features", place=k.data("Plot"),
                       summary=lambda s: f"{s.read('features')} of 12", on_press=lambda s: opened.append(1))
    binder = Binder(store)
    host = _Rows()
    built = render_rows(host, [spec], binder)
    binder.refresh()
    w = built["features"].widget
    assert summary_of(w) == ("Features", "3 of 12") and w.text() == "3 of 12 ›"
    store.values["features"] = 4
    binder.refresh()
    assert summary_of(w) == ("Features", "4 of 12") and w.text() == "4 of 12 ›"
    w.click()
    assert opened == [1]


def test_grouped_controls_are_one_item_shown_while_one_member_is(qapp):
    store = MappingStore({"well": "A01", "tp": "t1", "show_well": False, "show_tp": False})
    opts = lambda key: (lambda s: [Option(s.read(key), s.read(key))])  # noqa: E731
    specs = [ControlSpec(id="well", kind=k.CHOICE, label="Well", place=k.band("where"), bind="well",
                         options=opts("well"), visible=lambda s: s.read("show_well")),
             ControlSpec(id="tp", kind=k.CHOICE, label="Timepoint", place=k.band("where"), bind="tp",
                         options=opts("tp"), visible=lambda s: s.read("show_tp"))]
    binder = Binder(store)
    band = _band(qapp)
    built = render_band(band, specs, binder)
    binder.refresh()
    group = built["well"].item.parentWidget()
    assert group.isHidden()
    store.values["show_tp"] = True
    binder.refresh()
    assert not group.isHidden() and built["well"].item.isHidden() and not built["tp"].item.isHidden()


# ── homes ───────────────────────────────────────────────────────────────────

class _Rows(QWidget):
    """The smallest host with ``add_row``: an inspector section's shape."""

    def __init__(self) -> None:
        super().__init__()
        self._lay = QVBoxLayout(self)

    def add_row(self, caption, *widgets):
        from widgets.labelled_field import LabelledField
        row = QWidget(self)
        lay = QVBoxLayout(row)
        for w in widgets:
            lay.addWidget(LabelledField(caption, w, row) if caption else w)
        self._lay.addWidget(row)
        return row


def test_a_row_label_read_from_the_store_recaptions_the_row(qapp):
    """A callable label is the row's caption in an inspector home too: a refresh after its state changes re-captions
    the row (the Nanowells Statistics *Control* / *vs* caption is the case it came from)."""
    from PySide6.QtWidgets import QLabel

    store = MappingStore({"s.test": "welch", "s.vs": "a"})
    specs = [ControlSpec(id="vs", kind=k.CHOICE, label=lambda st: "Control" if st.read("s.test") == "rare" else "vs",
                         place=k.data("Statistics"), bind="s.vs", options=(Option("a", "A"), Option("b", "B")))]
    host, binder = _Rows(), Binder(store)
    built = render_rows(host, specs, binder)
    binder.refresh()
    captions = lambda: [lab.text() for lab in host.findChildren(QLabel) if lab.text() in ("vs", "Control")]  # noqa: E731
    assert captions() == ["vs"] and built["vs"].label is not None
    binder.write("s.test", "rare")
    assert captions() == ["Control"]


def test_a_form_card_puts_the_label_in_its_column_and_a_checkbox_across(qapp):
    from widgets.form_grid import FormGrid

    store = MappingStore({"in.path": "/data/plate", "in.force": True})
    specs = [ControlSpec(id="path", kind=k.PATH, label="Input folder", place=k.card("Input"), bind="in.path",
                         help="The plate's folder."),
             ControlSpec(id="force", kind=k.CHECKBOX, label="Re-run every well", place=k.card("Input"),
                         bind="in.force")]
    grid = FormGrid()
    binder = Binder(store)
    built = render_form(grid, specs, binder)
    binder.refresh()
    # A path is a PathField, which draws its own label: it goes across both columns, as a checkbox does.
    from PySide6.QtWidgets import QLabel
    assert "Input folder" in [lbl.text() for lbl in built["path"].widget.findChildren(QLabel)]
    assert built["path"].adapter.shown() == "/data/plate"
    assert built["force"].widget.isChecked()
    built["force"].widget.setChecked(False)
    assert store.writes == [("in.force", False)]


def test_a_foot_row_makes_its_primary_the_default_and_takes_enter_from_the_others(qapp):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    pressed = []
    specs = [ControlSpec(id="test", kind=k.ACTION, label="Test SSH", place=Placement(k.DIALOG_FOOT),
                         button=k.DEFAULT, on_press=lambda s: pressed.append("test")),
             ControlSpec(id="save", kind=k.ACTION, label="Save", place=Placement(k.DIALOG_FOOT),
                         button=k.PRIMARY, on_press=lambda s: pressed.append("save"))]
    dialog = QDialog()
    column = QVBoxLayout(dialog)
    binder = Binder(MappingStore())
    row, built = render_foot(dialog, specs, binder)
    column.addWidget(row)
    binder.refresh()
    save, test = built["save"].widget, built["test"].widget
    assert save.isDefault() and not test.isDefault() and not test.autoDefault()
    dialog.show()
    test.setFocus()       # the first button in the chain, as Test SSH was inside Add remote server's form
    QTest.keyClick(dialog, Qt.Key_Return)
    assert pressed == ["save"]
    dialog.close()


def test_a_foot_row_with_two_primaries_is_refused(qapp):
    specs = [ControlSpec(id=n, kind=k.ACTION, label=n.title(), place=Placement(k.DIALOG_FOOT), button=k.PRIMARY,
                         on_press=lambda s: None) for n in ("run", "export")]
    with pytest.raises(ValueError, match="one primary"):
        render_foot(QWidget(), specs, Binder(MappingStore()))


def test_every_kind_builds_and_carries_its_record(qapp):
    store = MappingStore({"v.text": "x", "v.range": (2, 5), "v.multi": frozenset({"a"}), "v.seg": "b"})
    specs = [
        ControlSpec(id="text", kind=k.TEXT, label="Name", place=k.data("S"), bind="v.text"),
        ControlSpec(id="range", kind=k.RANGE, label="Brightness", place=k.data("S"), bind="v.range", maximum=10),
        ControlSpec(id="multi", kind=k.MULTI, label="Channels", place=k.data("S"), bind="v.multi",
                    options=(Option("a", "A"), Option("b", "B"))),
        ControlSpec(id="seg", kind=k.SEGMENTED, label="Along x", place=k.data("S"), bind="v.seg",
                    options=(Option("a", "Time"), Option("b", "Wells"))),
    ]
    binder = Binder(store)
    host = _Rows()
    built = render_rows(host, specs, binder)
    binder.refresh()
    for spec in specs:
        b = built[spec.id]
        assert bound_of(b.widget) is b
        assert b.adapter.shown() == store.read(spec.bind), spec.id
    built["seg"].widget.setCurrentIndex(0)
    built["multi"].widget.boxes()[1].setChecked(True)          # a person ticks B
    assert ("v.seg", "a") in store.writes and ("v.multi", frozenset({"a", "b"})) in store.writes


def test_a_decimal_number_holds_a_float(qapp):
    store = MappingStore({"w.quiet": 2.5})
    spec = ControlSpec(id="quiet", kind=k.NUMBER, label="Quiet for", place=k.card("Settle"), bind="w.quiet",
                       minimum=0.1, maximum=120.0, step=0.1, decimals=1)
    from widgets.form_grid import FormGrid
    grid = FormGrid()
    binder = Binder(store)
    built = render_form(grid, [spec], binder)
    binder.refresh()
    assert built["quiet"].adapter.shown() == 2.5          # an integer box would show 2 (or 3)
    built["quiet"].widget.setValue(12.5)
    assert store.writes == [("w.quiet", 12.5)]


def test_a_number_whose_range_and_places_follow_the_store_is_reranged_before_its_value(qapp):
    """A number whose minimum and decimal places are functions of the store (the Plotting band's ON cutoff: a spot
    count from -1 in whole numbers, an intensity from 0 to one place) is re-ranged and re-rounded on every refresh,
    *before* its value is set. The fixture is built so the wrong orders differ: the value -1 is below the range the
    box was built with, so a binder that set the value first (or never re-ranged) shows 0, and a box still at one
    place shows -1.0 as the text "-1.0"."""
    store = MappingStore({"v.cut": 88.5, "v.count": False})

    def count(s):
        return bool(s.read("v.count"))

    spec = ControlSpec(id="cut", kind=k.NUMBER, label=lambda s: "ON spots" if count(s) else "ON threshold",
                       place=k.data("S"), bind="v.cut", minimum=lambda s: -1.0 if count(s) else 0.0, maximum=1e9,
                       step=1.0, decimals=lambda s: 0 if count(s) else 1)
    binder = Binder(store)
    page = QWidget()
    from ui.controls.build import ColumnRows

    built = render_rows(ColumnRows(page, QVBoxLayout(page)), [spec], binder)
    binder.refresh()
    box = built["cut"].widget
    assert (box.value(), box.minimum(), box.decimals(), box.text()) == (88.5, 0.0, 1, "88.5")
    assert built["cut"].adapter.value() == 88.5 and built["cut"].label.text() == "ON threshold"

    store.values.update({"v.cut": -1.0, "v.count": True})
    binder.refresh()
    assert (box.value(), box.minimum(), box.decimals(), box.text()) == (-1.0, -1.0, 0, "-1")
    assert built["cut"].label.text() == "ON spots"
    assert store.writes == [], "re-ranging the box wrote a value back"

    box.setValue(3.0)               # a person types 3: the value is a float, rounded to the places in force
    assert store.writes == [("v.cut", 3.0)]
    assert isinstance(store.writes[0][1], float)


def test_render_actions_builds_buttons_for_a_row_that_owns_its_primary(qapp):
    from ui.controls.build import render_actions

    pressed = []
    specs = [ControlSpec(id="repair", kind=k.ACTION, label="Apply repairs", place=Placement(k.DIALOG_FOOT),
                         button=k.DEFAULT, on_press=lambda s: pressed.append(1),
                         disabled=lambda s: None if s.read("ok") else "Nothing to repair.")]
    store = MappingStore({"ok": False})
    binder = Binder(store)
    (btn,) = render_actions(specs, binder)
    binder.refresh()
    assert not btn.isEnabled() and not btn.autoDefault() and btn.toolTip() == "Nothing to repair."
    store.values["ok"] = True
    binder.refresh()
    btn.click()
    assert pressed == [1]
    with pytest.raises(ValueError, match="primary"):
        render_actions([ControlSpec(id="run", kind=k.ACTION, label="Run", place=Placement(k.DIALOG_FOOT),
                                    button=k.PRIMARY, on_press=lambda s: None)], binder)


def test_adopt_binds_a_hand_built_widget_through_its_binding_adapter(qapp):
    from ui.controls.build import adopt
    from widgets.toggle_switch import ToggleSwitch

    store = MappingStore({"p.on": True})
    binder = Binder(store)
    switch = ToggleSwitch("Show gates")
    bound = adopt(ControlSpec(id="gates", kind=k.SWITCH, label="Show gates", place=k.appearance("Plot"),
                              bind="p.on"), switch, binder)
    binder.refresh()
    assert switch.isChecked() and bound_of(switch) is bound
    switch.setChecked(False)
    assert store.writes == [("p.on", False)]
    with pytest.raises(TypeError, match="bindingAdapter"):
        adopt(ControlSpec(id="x", kind=k.TEXT, label="Name", place=k.data("S"), bind="p.x"), QWidget(), binder)


def test_a_text_that_commits_on_enter_does_not_write_when_focus_moves_on(qapp):
    """Go to a nanowell is a command: typing an address and clicking elsewhere must not go there."""
    store = MappingStore({"page.addr": ""})
    binder = Binder(store)
    spec = ControlSpec(id="addr", kind=k.TEXT, label="Nanowell", place=k.band(), bind="page.addr", commit="enter")
    band = _band(qapp)                               # held: the widget dies with its host
    built = render_band(band, [spec], binder)
    edit = built["addr"].widget
    edit.setText("-2,3")
    edit.editingFinished.emit()                      # focus left the box
    assert store.writes == [], "leaving the field wrote it"
    edit.returnPressed.emit()
    assert store.writes == [("page.addr", "-2,3")]
    with pytest.raises(ValueError, match="commit"):
        ControlSpec(id="x", kind=k.TEXT, label="X", place=k.band(), bind="p.x", commit="sometimes")


def test_a_control_refreshed_before_its_home_takes_it_does_not_become_a_window(qapp):
    from ui.controls.build import build_control

    spec = _choice()
    binder = Binder(MappingStore({"page.metric": "a"}))
    widget, adapter = build_control(spec, None, store=binder.store)
    binder.attach(spec, widget, adapter)
    binder.refresh()
    assert not widget.isVisible(), "a parentless control was shown as a window of its own"
    host = QWidget()
    QVBoxLayout(host).addWidget(widget)
    host.show()
    binder.refresh()
    assert widget.isVisible()


def test_a_spec_with_no_visible_rule_leaves_its_widget_s_visibility_to_its_home(qapp):
    """The shared Plotting band shows the page on screen's slot by hiding the other pages' items. A binder that showed
    every spec it holds whose ``visible`` says yes undid that on each refresh, and put Bar's Timepoints picker on the
    Heat Map page. A spec with a ``visible`` rule is still shown and hidden by it."""
    shown_by_home = _choice(id="a", bind="page.a")
    ruled = _choice(id="b", bind="page.b", visible=lambda s: s.read("page.on"))
    binder = Binder(MappingStore({"page.a": "a", "page.b": "a", "page.on": True}))
    host = _Rows()
    built = render_rows(host, [shown_by_home, ruled], binder)
    host.show()
    built["a"].widget.hide()                # the home hides it: another page's slot
    binder.refresh()
    assert built["a"].widget.isHidden(), "the binder re-showed what its home hid"
    binder.write("page.on", False)
    assert built["b"].widget.isHidden(), "a visible rule still hides its control"
    binder.write("page.on", True)
    assert not built["b"].widget.isHidden()


def test_text_being_typed_survives_a_refresh_another_control_sets_off(qapp):
    from PySide6.QtTest import QTest

    store = MappingStore({"p.lo": "1", "p.mode": "a"})
    specs = [ControlSpec(id="lo", kind=k.TEXT, label="Low", place=k.data("S"), bind="p.lo"),
             _choice(bind="p.mode")]
    binder = Binder(store)
    host = _Rows()
    built = render_rows(host, specs, binder)
    binder.refresh()
    edit = built["lo"].widget
    edit.clear()
    QTest.keyClicks(edit, "25")                  # typed, not committed
    built["metric"].widget.setCurrentIndex(1)    # another control changes, and the binder refreshes
    assert edit.text() == "25", "the refresh erased what was being typed"
    edit.editingFinished.emit()
    assert store.values["p.lo"] == "25"
    store.values["p.lo"] = "7"                   # set elsewhere after the commit
    binder.refresh()
    assert edit.text() == "7"


def test_a_refresh_drops_the_records_of_widgets_that_were_deleted(qapp):
    """A page that adds and removes controls would otherwise keep one record per control it ever built."""
    import shiboken6

    from ui.controls.build import build_control

    binder = Binder(MappingStore({"p.a": "x", "p.b": "y"}))
    host = QWidget()
    widgets = []
    for name in ("a", "b"):
        spec = ControlSpec(id=name, kind=k.TEXT, label=name.upper(), place=k.data("S"), bind=f"p.{name}")
        widget, adapter = build_control(spec, host, store=binder.store)
        binder.attach(spec, widget, adapter)
        widgets.append(widget)
    binder.refresh()
    assert len(binder._bound) == 2
    shiboken6.delete(widgets[0])
    binder.refresh()
    assert [b.spec.id for b in binder._bound] == ["b"]


def test_adopt_lists_a_spec_s_options_on_a_widget_that_offers_them(qapp):
    """A widget with ``bindingSetOptions`` is filled from the spec's options on every refresh, as a spec-built choice is
    (the pop-out's Timepoints and Channels buttons); without it the page would have to refill the list by hand."""
    from widgets.multi_select import MultiSelectButton
    from ui.controls.build import adopt

    chosen = {"all": ["a"]}
    store = MappingStore({"p.picked": ["b"]})
    binder = Binder(store)
    spec = ControlSpec(id="picker", kind=k.MULTI, label="Pick", place=k.band(), bind="p.picked",
                       options=lambda s: [Option(v, v.upper()) for v in chosen["all"]])
    button = MultiSelectButton(noun="picker")
    adopt(spec, button, binder)
    binder.refresh()
    assert [(d, t) for d, t in button.items()] == [("a", "A")]
    chosen["all"] = ["a", "b"]
    binder.refresh()
    assert [(d, t) for d, t in button.items()] == [("a", "A"), ("b", "B")]
    assert button.checkedData() == ["b"]                    # the state's value, shown once the option exists
    button.setCheckedData(["a", "b"])                       # a person's ticks reach the store
    assert store.read("p.picked") == ["a", "b"]


def test_a_choice_refilled_outside_the_binder_gets_its_values_back(qapp):
    """A combo the builder filled, refilled by other code with the same texts and no values, showed no choice: the
    adapter skipped its own refill because the count still matched. It now refills unless the entries match exactly."""
    host = _Rows()
    binder = Binder(MappingStore({"page.metric": "b"}))
    built = render_rows(host, [_choice()], binder)
    combo = built["metric"].widget
    binder.refresh()                                     # the binder fills it first
    assert combo.currentData() == "b"
    blocked = combo.blockSignals(True)                   # a texts-only refill elsewhere, as ui_helpers' fills do
    combo.clear()
    combo.addItems(["Alpha", "Beta", "Gamma"])
    combo.blockSignals(blocked)
    binder.refresh()
    assert combo.currentData() == "b" and built["metric"].adapter.shown() == "b"


# ── a separator, and a choice that re-lists when its popup opens ─────────────

def _sep_choice(**kw):
    from ui.controls.spec import separator

    return _choice(options=(Option(None, "No control"), Option("per", "Per-sample"), separator(),
                            Option("a", "Alpha"), Option("b", "Beta")), **kw)


def test_a_separator_is_drawn_as_a_real_separator_and_is_never_a_value(qapp):
    """The rule between two groups of entries is ``QComboBox.insertSeparator``, not a blank entry the user could
    choose. Wrong implementation: ``addItem("", None)``, which is selectable and, with ``None`` meaning "No control",
    would be found by ``set_value(None)`` and written as a choice."""
    from PySide6.QtCore import Qt

    store = MappingStore({"page.metric": "a"})
    binder = Binder(store)
    host = _Rows()
    built = render_rows(host, [_sep_choice()], binder)
    binder.refresh()
    combo = built["metric"].widget
    assert [combo.itemText(i) for i in range(combo.count())] == ["No control", "Per-sample", "", "Alpha", "Beta"]
    assert combo.itemData(2, Qt.AccessibleDescriptionRole) == "separator", "row 2 is a blank entry, not a separator"
    assert combo.currentData() == "a"
    store.values["page.metric"] = None                  # "No control" is the value None: the first row, not the rule
    binder.refresh()
    assert combo.currentIndex() == 0 and built["metric"].adapter.shown() is None
    combo.blockSignals(True)
    combo.setCurrentIndex(2)                            # even made current from code, a separator is not shown...
    combo.blockSignals(False)
    assert built["metric"].adapter.shown() is None
    store.writes.clear()
    combo.setCurrentIndex(1)
    combo.setCurrentIndex(2)                            # ...and is not written as a user's choice
    assert store.writes == [("page.metric", "per")]


@pytest.mark.parametrize("kind", [k.SEGMENTED, k.MULTI])
def test_a_separator_is_refused_by_a_segmented_control_and_a_multi_select(kind):
    from ui.controls.spec import separator

    with pytest.raises(ValueError, match="separator"):
        _choice(kind=kind, options=(Option("a", "A"), separator(), Option("b", "B")))


def test_only_a_choice_can_refresh_on_open():
    with pytest.raises(ValueError, match="popup"):
        ControlSpec(id="s", kind=k.SWITCH, label="Show", place=k.appearance("Plot"), bind="p.s", refresh_on_open=True)


def test_a_choice_that_refreshes_on_open_re_lists_from_the_store_when_its_popup_opens(qapp):
    """Its entries follow data that fires no event. Wrong implementations: a list read once at build, and one re-read
    on a binder refresh only (neither sees the new entry, since the store changed with no refresh)."""
    entries = ["a"]
    store = MappingStore({"page.metric": "a"})
    binder = Binder(store)
    spec = _choice(options=lambda _s: [Option(e, e.upper()) for e in entries], refresh_on_open=True)
    host = _Rows()
    built = render_rows(host, [spec], binder)
    binder.refresh()
    combo = built["metric"].widget
    assert [combo.itemText(i) for i in range(combo.count())] == ["A"]
    entries.append("b")
    store.values["page.metric"] = "b"
    combo.popupAboutToShow.emit()                       # what ``showPopup`` does first
    assert [combo.itemText(i) for i in range(combo.count())] == ["A", "B"]
    assert combo.currentData() == "b"
    assert store.writes == [], "re-listing wrote a value back"


def test_a_popup_that_is_already_showing_is_not_re_listed(qapp, monkeypatch):
    entries = ["a"]
    binder = Binder(MappingStore({"page.metric": "a"}))
    spec = _choice(options=lambda _s: [Option(e, e.upper()) for e in entries], refresh_on_open=True)
    host = _Rows()                                      # held: the combo lives as long as its host
    built = render_rows(host, [spec], binder)
    binder.refresh()
    combo = built["metric"].widget
    entries.append("b")
    monkeypatch.setattr(type(combo.view()), "isVisible", lambda self: True)
    combo.popupAboutToShow.emit()
    assert combo.count() == 1, "the list was replaced under an open popup"


# ── a heading over the entries that follow it ───────────────────────────────

def _headed(kind, **kw):
    from ui.controls.spec import heading

    return _choice(kind=kind, options=(heading("Intensity"), Option("mean", "Mean"), Option("max", "Max"),
                                       heading("Shape"), Option("area", "Area")), **kw)


def test_a_heading_in_a_multi_select_is_a_caption_and_never_a_row_or_a_value(qapp):
    """The families of the Multivariate feature list. Wrong implementations: a check row for the heading (it would be
    ticked, and its None value written), and boxes misaligned with the entries after it (Max greyed instead of Shape's
    Area)."""
    store = MappingStore({"page.metric": frozenset({"area"})})
    binder = Binder(store)
    host = _Rows()                                      # held: the control lives as long as its host
    built = render_rows(host, [_headed(k.MULTI)], binder)
    binder.refresh()
    picker = built["metric"].widget
    assert picker.headings() == ["Intensity", "Shape"]
    assert picker.keys() == ["mean", "max", "area"]
    assert [b.text() for b in picker.boxes()] == ["Mean", "Max", "Area"]
    assert picker.checked() == ["area"]
    picker.all_button.click()                           # All is one write, of the entries, never of a heading
    assert store.values["page.metric"] == frozenset({"mean", "max", "area"})
    assert built["metric"].adapter.shown() == frozenset({"mean", "max", "area"})


def test_a_heading_in_a_choice_is_a_row_that_cannot_be_chosen_or_written(qapp):
    from PySide6.QtCore import Qt

    store = MappingStore({"page.metric": "max"})
    binder = Binder(store)
    host = _Rows()                                      # held: the control lives as long as its host
    built = render_rows(host, [_headed(k.CHOICE)], binder)
    binder.refresh()
    combo = built["metric"].widget
    assert [combo.itemText(i) for i in range(combo.count())] == ["Intensity", "Mean", "Max", "Shape", "Area"]
    assert not combo.model().flags(combo.model().index(0, 0)) & Qt.ItemIsEnabled
    assert not combo.model().flags(combo.model().index(3, 0)) & Qt.ItemIsSelectable
    assert combo.currentData() == "max"
    combo.blockSignals(True)
    combo.setCurrentIndex(3)                            # even made current from code, a heading is not shown...
    combo.blockSignals(False)
    assert built["metric"].adapter.shown() is None
    store.writes.clear()
    combo.setCurrentIndex(1)
    combo.setCurrentIndex(3)                            # ...and is not written as a user's choice
    assert store.writes == [("page.metric", "mean")]


def test_a_heading_is_refused_by_a_segmented_control():
    from ui.controls.spec import heading

    with pytest.raises(ValueError, match="heading"):
        _choice(kind=k.SEGMENTED, options=(Option("a", "A"), heading("More"), Option("b", "B")))


@pytest.mark.parametrize("rule", ["heading", "separator"])
def test_a_value_no_entry_holds_never_shows_a_heading_or_a_rule_as_the_choice(qapp, rule):
    """Filling a combo makes its first row current, and when that row is a heading or a rule and the state's value matches
    no entry, the combo read "Intensity" (or a blank) as its selection (tracker row V7). It shows no selection instead, and
    a value that does match is shown as ever. The edit that breaks it: leave the first row current when nothing matches."""
    from ui.controls.spec import heading, separator

    first = heading("Intensity") if rule == "heading" else separator()
    store = MappingStore({"page.metric": "gone"})
    binder = Binder(store)
    host = _Rows()                              # held: the rows own the combo, and a dropped host deletes it
    built = render_rows(host, [_choice(options=(first, Option("a", "Alpha"), Option("b", "Beta")))], binder)
    binder.refresh()
    combo = built["metric"].widget
    assert combo.currentIndex() == -1 and combo.currentText() == ""
    assert built["metric"].adapter.shown() is None
    assert store.writes == [], "showing no selection wrote one"
    store.values["page.metric"] = "b"
    binder.refresh()
    assert combo.currentData() == "b" and combo.currentText() == "Beta"
    store.values["page.metric"] = "gone"
    binder.refresh()
    assert combo.currentText() == "Beta", "a normal entry stays as it was when the value is unknown (unchanged behaviour)"


def test_a_tap_on_a_greyed_control_shows_its_reason_in_phone_layout_only(qapp):
    """A phone has no hover, so a greyed control's tooltip is never read there (tracker row V9, the user's decision): a
    tap shows the reason beside it. Wrong implementations this separates: no tap handling (nothing is shown), a tap that
    shows the plain tooltip rather than the reason, a bubble at the desk too, or one on an enabled control."""
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QToolTip

    from core import phone_layout

    store = MappingStore({"page.metric": "a", "locked": True})
    binder = Binder(store)
    band = _band(qapp)
    spec = _choice(tooltip="What each dot is.", disabled=lambda s: "Nothing to measure." if s.read("locked") else None)
    built = render_band(band, [spec], binder)
    band.show()
    binder.refresh()
    w = built["metric"].widget

    def tap():
        QToolTip.hideText()
        QApplication.processEvents()
        QTest.mouseClick(w, Qt.MouseButton.LeftButton, pos=QPoint(4, 4))
        QApplication.processEvents()
        return QToolTip.text() if QToolTip.isVisible() else ""

    try:
        assert tap() == "", "a bubble at the desk, where hovering already shows the reason"
        phone_layout.set_on(True)
        assert tap() == "Nothing to measure.", "a tap on a greyed control in phone layout did not show its reason"
        store.values["locked"] = False
        binder.refresh()
        assert w.isEnabled() and tap() == "", "a tap on a usable control showed a reason"
    finally:
        phone_layout.set_on(False)
        QToolTip.hideText()
