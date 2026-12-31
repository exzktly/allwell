"""``widgets.overflow_row.OverflowRow``: a row of actions that stays on one line, the rest in a ⋯ menu.

The user's decision for a phone: a row of buttons that does not fit on one line wraps or stacks and breaks the row;
it stays on one line instead, the buttons that fit shown in order, the rest entries of a ⋯ menu at its end, a
destructive command the first to go there. Wrong implementations, each named against a test: a row that still wraps
(two lines), a ⋯ shown at a width with room for everything, Delete kept while an ordinary command goes, a menu entry
that does nothing or is enabled while its button is greyed.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication, QPushButton  # noqa: E402

from widgets.overflow_row import OverflowRow  # noqa: E402


def _row(qtbot, width):
    row = OverflowRow()
    qtbot.addWidget(row)
    pressed = []
    buttons = {}
    for text in ("Edit…", "Test", "Bootstrap…", "Storage…", "Delete"):
        b = QPushButton(text)
        b.setFixedWidth(100)
        b.clicked.connect(lambda _=False, t=text: pressed.append(t))
        buttons[text] = b
        row.add(b, overflow_first=text == "Delete")
    row.resize(width, 40)
    row.show()
    QApplication.processEvents()
    row.fit()
    # The row decides only on screen and from its own width: say so if either is not what the test set up.
    assert row.isVisible() and row.width() == width, (row.isVisible(), row.width(), width)
    return row, buttons, pressed


def _lines(row, buttons):
    """How many lines the shown buttons and the ⋯ lie on (by their centres, within half a button's height)."""
    shown = [b for b in buttons.values() if not b.isHidden()] + ([row.more] if not row.more.isHidden() else [])
    centres = sorted(w.geometry().center().y() for w in shown)
    return 1 + sum(1 for a, b in zip(centres, centres[1:]) if b - a >= shown[0].height() // 2)


def test_with_room_every_button_shows_and_there_is_no_more(qtbot):
    row, buttons, _ = _row(qtbot, 700)
    assert row.hidden_items() == [] and row.more.isHidden()


def test_too_narrow_it_stays_on_one_line_and_delete_goes_first(qtbot):
    row, buttons, _ = _row(qtbot, 360)
    hidden = row.hidden_items()
    assert buttons["Delete"] in hidden, "Delete was kept while an ordinary command went"
    assert not row.more.isHidden()
    assert _lines(row, buttons) == 1, "the row is on more than one line"
    shown = [t for t, b in buttons.items() if not b.isHidden()]
    assert shown == ["Edit…", "Test", "Bootstrap…"][:len(shown)], "the row did not keep its first commands"
    right = max(b.x() + b.width() for b in buttons.values() if not b.isHidden())
    assert right <= row.more.x() and row.more.x() + row.more.width() <= row.width()


def test_a_menu_entry_presses_its_button_and_follows_its_enabled_state(qtbot):
    row, buttons, pressed = _row(qtbot, 360)
    buttons["Storage…"].setEnabled(False)
    buttons["Storage…"].setToolTip("No server is selected.")
    row._fill_menu()
    entries = {a.text(): a for a in row.menu.actions()}
    assert "Delete" in entries and "Storage…" in entries
    assert not entries["Storage…"].isEnabled() and entries["Storage…"].toolTip() == "No server is selected."
    entries["Delete"].trigger()
    assert pressed == ["Delete"]


def test_widening_brings_every_button_back(qtbot):
    row, buttons, _ = _row(qtbot, 360)
    row.resize(700, 40)
    row.fit()
    assert row.hidden_items() == [] and row.more.isHidden()


def test_an_item_its_page_hides_is_neither_shown_nor_in_the_menu(qtbot):
    """A page hides a command it does not offer (a spec's visible rule, a mode's own controls). Wrong
    implementation: the row showing everything that fits, so the page's hidden command comes back."""
    row, buttons, _ = _row(qtbot, 700)
    buttons["Storage…"].hide()                                    # the page withdraws it
    QApplication.processEvents()
    row.fit()
    assert buttons["Storage…"].isHidden() and buttons["Storage…"] not in row.hidden_items()
    row.resize(360, 40)
    row.fit()
    row._fill_menu()
    assert "Storage…" not in [a.text() for a in row.menu.actions()]
    buttons["Storage…"].show()                                    # offered again
    QApplication.processEvents()
    row.resize(700, 40)
    row.fit()
    assert not buttons["Storage…"].isHidden()


def test_a_fixed_width_counts_whatever_the_text_asks_for(qtbot):
    """Buttons whose text asks for little but which are held at 200 px take 200 px. A row that measured them by
    their size hint (what their text asks for) found five of them fitting in 700 px and overflowed nothing — the
    same thing a smaller application font did to the row above, in a test worker an earlier file had left so."""
    row = OverflowRow()
    qtbot.addWidget(row)
    buttons = {}
    for text in ("a", "b", "c", "d", "x"):
        b = QPushButton(text)
        b.setFixedWidth(200)
        buttons[text] = b
        row.add(b, overflow_first=text == "x")
    assert sum(b.sizeHint().width() for b in buttons.values()) < 700, "the fixture no longer separates the two"
    row.resize(700, 40)
    row.show()
    QApplication.processEvents()
    row.fit()
    assert buttons["x"] in row.hidden_items() and not row.more.isHidden()
    assert _lines(row, buttons) == 1



def test_a_reason_too_long_to_share_the_line_goes_above_at_the_height_its_text_wraps_to(qtbot):
    """A page foot's reason beside its buttons was squeezed 64 px wide on a phone, a word to a line. It goes above
    them instead, as tall as its text wraps to at the row's width — the row reported one line fewer at first, so the
    reason drew 76 px of text in 64 — and when the page rewrites it longer, taller still. Driven through the foot
    the Datasets pages build (``ui.page_chrome.ActionRow``) and its own ``setDisabledReason``."""
    from PySide6.QtWidgets import QVBoxLayout, QWidget

    from ui.page_chrome import ActionRow

    host = QWidget()
    qtbot.addWidget(host)
    column = QVBoxLayout(host)
    primary = QPushButton("Concatenate")
    primary.setEnabled(False)
    queue = QPushButton("Add to queue")
    row = ActionRow(primary, others=(queue,))
    column.addWidget(row)
    column.addStretch(1)
    host.resize(260, 400)
    host.show()
    qtbot.waitExposed(host)
    reason = row._reason

    def settled():
        for _ in range(5):
            QApplication.processEvents()

    row.setDisabledReason("Choose a folder for “Dataset 1 (base)”.")
    settled()
    assert reason.isVisible() and reason.y() < primary.y(), "the reason did not go above"
    assert reason.height() >= reason.heightForWidth(reason.width()), "the reason has less height than its text"
    one = reason.height()
    row.setDisabledReason("Choose a folder for “Dataset 1 (base)”, then a second dataset to join to it, "
                          "then a folder for the output.")
    settled()
    assert reason.height() >= reason.heightForWidth(reason.width()) > one


def test_a_padded_row_asks_for_its_padding_on_top_of_its_buttons(qtbot):
    """A page that padded its box row (``setContentsMargins(0, 4, 0, 4)``) kept the padding when the row became an
    ``OverflowRow``; a size hint without the margins handed the padding out of the buttons' height, and the Playground
    dock drew every button 21 px tall against the 25 it needs. The wrong implementation this names: a hint of the
    tallest item alone, which a row with no margins (every other test here) cannot tell apart."""
    from PySide6.QtWidgets import QVBoxLayout, QWidget

    host = QWidget()
    qtbot.addWidget(host)
    column = QVBoxLayout(host)
    row = OverflowRow(host)
    row.setContentsMargins(0, 4, 0, 4)
    button = QPushButton("Open image…")
    row.add(button)
    column.addWidget(row)
    column.addStretch(1)
    host.resize(400, 300)
    host.show()
    QApplication.processEvents()
    need = button.sizeHint().height()
    bare = OverflowRow()
    qtbot.addWidget(bare)
    bare.add(QPushButton("Open image…"))
    # Against the same row unpadded, not against the button: the ⋯ can be the taller item under the app's stylesheet.
    assert row.sizeHint().height() == bare.sizeHint().height() + 8
    assert button.height() == need, f"the padding came out of the button: {button.height()} px < {need} px"


def test_a_foot_with_no_primary_keeps_its_way_out_and_lets_the_destructive_command_go_first(qtbot):
    """``ui.dialog_chrome.footer`` with no primary: the row's last button is the dialog's way out and never leaves it,
    and a destructive one is the first to. The wrong implementation this names is the one the review found: every
    button added alike, so the row emptied from its end — Close into the ⋯ first, Clear selected (destructive) kept
    — and on a phone, whose window adds no Close of its own when the foot has one, the way out was inside a menu."""
    from PySide6.QtWidgets import QWidget

    from ui import buttons, dialog_chrome

    host = QWidget()
    qtbot.addWidget(host)
    open_btn = buttons.default("Open folder")
    clear = buttons.destructive("Clear selected (3)")
    close = buttons.default("Close")
    for b in (open_btn, clear, close):
        b.setFixedWidth(100)
    row = dialog_chrome.footer(host, None, open_btn, clear, close)
    host.show()
    row.resize(280, 40)                       # room for two of the three and the ⋯
    row.show()
    QApplication.processEvents()
    row.fit()
    assert row.isVisible() and row.width() == 280, (row.isVisible(), row.width())
    assert row.hidden_items() == [clear], [b.text() for b in row.hidden_items()]
    assert not close.isHidden()


def test_render_action_row_refuses_an_id_that_is_not_in_the_row(qtbot):
    """A ``keep`` naming a spec that is not in the row (a renamed spec) used to drop out in silence, and the command it
    kept became one the row could hand to its ⋯."""
    import types

    from ui.controls import spec as k
    from ui.controls.binding import Binder
    from ui.controls.build import render_action_row
    from ui.controls.spec import ControlSpec, Placement

    specs = [ControlSpec(id=i, kind=k.ACTION, label=i.title(), place=Placement(k.DIALOG_FOOT), button=k.DEFAULT,
                         on_press=lambda s: None) for i in ("reset", "export")]
    binder = Binder(types.SimpleNamespace())
    with pytest.raises(ValueError, match="export_all"):
        render_action_row(specs, binder, keep=("export_all",))
    row, built = render_action_row(specs, binder, keep=("export",))
    qtbot.addWidget(row)
    assert [b.text() for b in built] == ["Reset", "Export"]


# ── a tool and the readout that modifies it leave together; a mode tool's check reaches the ⋯ ──

def _tool_row(qtbot, width):
    """[Keep] [Tool A] [Scope A] [Tool B] [Scope B] [Edit], each 100 px, the scopes tied to their tools."""
    row = OverflowRow()
    qtbot.addWidget(row)
    widgets = {}
    for text in ("Keep", "Tool A", "Scope A", "Tool B", "Scope B", "Edit"):
        b = QPushButton(text)
        b.setFixedWidth(100)
        widgets[text] = b
        tie = {"Scope A": "Tool A", "Scope B": "Tool B"}.get(text)
        row.add(b, keep=text == "Keep", with_item=widgets[tie] if tie else None)
    row.resize(width, 40)
    row.show()
    QApplication.processEvents()
    row.fit()
    return row, widgets


def test_a_scope_leaves_the_row_exactly_when_its_tool_does(qtbot):
    """Wrong implementation: items leaving one at a time from the end, so at a middle width *Scope B* is in the ⋯
    while *Tool B* is still on the row (the Segmentation row's *Crop cells* with its scope hidden)."""
    row, w = _tool_row(qtbot, 700)
    split = []
    for width in range(700, 120, -20):
        row.resize(width, 40)
        row.fit()
        for tool, scope in (("Tool A", "Scope A"), ("Tool B", "Scope B")):
            if w[tool].isHidden() != w[scope].isHidden():
                split.append((width, tool, w[tool].isHidden(), scope, w[scope].isHidden()))
    assert split == [], f"(width, tool, hidden, scope, hidden) where a scope and its tool parted: {split}"
    assert w["Tool B"].isHidden() and w["Tool A"].isHidden(), "the sweep never narrowed the row past both tools"


def test_with_item_must_name_an_item_of_the_row_that_may_leave(qtbot):
    row = OverflowRow()
    qtbot.addWidget(row)
    kept = row.add(QPushButton("Keep"), keep=True)
    with pytest.raises(ValueError):
        row.add(QPushButton("Scope"), with_item=kept)
    with pytest.raises(ValueError):
        row.add(QPushButton("Scope"), with_item=QPushButton("not on the row"))


def test_a_checkable_item_s_entry_is_checkable_and_mirrors_its_check(qtbot):
    """Wrong implementation: a plain action for every button, so an armed mode tool in the ⋯ reads exactly as an
    unarmed one."""
    row, buttons, _ = _row(qtbot, 360)
    tool = buttons["Delete"]
    tool.setCheckable(True)
    tool.setChecked(True)
    row._fill_menu()
    entry = next(a for a in row.menu.actions() if a.text() == "Delete")
    assert (entry.isCheckable(), entry.isChecked()) == (True, True)
    entry.trigger()                                  # pressing the entry presses the tool: unarmed now
    assert not tool.isChecked()
    row._fill_menu()
    entry = next(a for a in row.menu.actions() if a.text() == "Delete")
    assert (entry.isCheckable(), entry.isChecked()) == (True, False)
    plain = next(a for a in row.menu.actions() if a.text() == "Storage…")
    assert not plain.isCheckable()


# ── an item the page withdraws while it is in the ⋯ ──

def test_an_item_the_page_hides_while_it_is_in_the_menu_leaves_the_menu_and_stays_hidden(qtbot):
    """Wrong implementation: the row's hide and the page's hide are one state, so a command the page withdraws while
    the row has it in the ⋯ stays listed, still runs, and is back on the row when the row widens."""
    row, buttons, pressed = _row(qtbot, 360)
    storage = buttons["Storage…"]
    assert storage in row.hidden_items()
    storage.setVisible(False)                        # the page withdraws it
    QApplication.processEvents()
    row.fit()
    row._fill_menu()
    assert "Storage…" not in [a.text() for a in row.menu.actions()], "a withdrawn command is still in the ⋯"
    assert storage not in row.hidden_items()
    row.resize(700, 40)
    row.fit()
    assert storage.isHidden(), "a withdrawn command came back when the row widened"
    storage.setVisible(True)                         # offered again: the row decides again
    QApplication.processEvents()
    row.fit()
    assert not storage.isHidden()


def test_a_spec_whose_visible_rule_turns_false_while_it_is_in_the_menu_leaves_the_menu(qtbot):
    """The same withdrawal made through the binder's ``visible`` rule, which calls ``setVisible`` only when the
    widget's hidden state differs from the rule's — and an item in the ⋯ is already hidden."""
    from ui.controls import spec as k
    from ui.controls.binding import Binder, MappingStore
    from ui.controls.build import render_actions
    from ui.controls.spec import ControlSpec, Placement

    store = MappingStore({"offer": True})
    binder = Binder(store)
    spec = ControlSpec(id="cmd", kind=k.ACTION, label="Withdrawn command", place=Placement(k.DIALOG_FOOT),
                       button=k.DEFAULT, on_press=lambda s: None, visible=lambda s: bool(s.read("offer")))
    row = OverflowRow()
    qtbot.addWidget(row)
    keep = QPushButton("Keep")
    keep.setFixedWidth(200)
    row.add(keep, keep=True)
    (btn,) = render_actions([spec], binder)
    btn.setFixedWidth(200)
    row.add(btn)
    binder.refresh()
    row.resize(260, 40)
    row.show()
    QApplication.processEvents()
    row.fit()
    assert btn in row.hidden_items()
    binder.write("offer", False)
    QApplication.processEvents()
    row.fit()
    assert btn not in row.hidden_items(), "the spec withdrew it and the ⋯ still lists it"
    row.resize(700, 40)
    row.fit()
    assert btn.isHidden(), "the spec withdrew it and it came back when the row widened"


# ── a button's own menu is told it is shown before the ⋯ copies it ──

def test_a_button_menu_s_about_to_show_runs_before_its_entries_are_copied(qtbot):
    """Wrong implementation: copying the actions as they stand, so an entry whose text the menu sets as it opens
    ("Stop cropping" while cropping) reads its build-time text from the ⋯."""
    from PySide6.QtWidgets import QMenu, QToolButton

    row = OverflowRow()
    qtbot.addWidget(row)
    keep = QPushButton("Keep")
    keep.setFixedWidth(200)
    row.add(keep, keep=True)
    btn = QToolButton()
    btn.setText("Crop")
    btn.setFixedWidth(200)
    menu = QMenu(btn)
    btn.setMenu(menu)
    act = menu.addAction("Start")
    menu.aboutToShow.connect(lambda: act.setText("Stop"))
    row.add(btn)
    row.resize(260, 40)
    row.show()
    QApplication.processEvents()
    row.fit()
    assert btn in row.hidden_items()
    row._fill_menu()
    assert [a.text() for a in row.menu.actions() if not a.isSeparator()] == ["Stop"]


def _own_line_row(qtbot, width):
    """Generate, a zoom group of three and a menu command, the first two kept and the group ``own_line``: the Image
    Table's action strip."""
    from PySide6.QtWidgets import QHBoxLayout, QWidget

    row = OverflowRow()
    qtbot.addWidget(row)
    generate = QPushButton("Generate")
    generate.setFixedWidth(120)
    zoom = QWidget()
    lay = QHBoxLayout(zoom)
    lay.setContentsMargins(0, 0, 0, 0)
    for text in ("−", "100%", "+"):
        b = QPushButton(text)
        b.setFixedWidth(70)
        lay.addWidget(b)
    share = QPushButton("Share")
    share.setFixedWidth(100)
    row.add(generate, keep=True)
    row.add(zoom, keep=True, own_line=True)
    row.add(share)
    row.resize(width, 40)
    row.show()
    QApplication.processEvents()
    row.fit()
    QApplication.processEvents()
    return row, generate, zoom


def test_a_kept_group_takes_a_line_of_its_own_when_the_kept_items_do_not_fit_on_one(qtbot):
    """Beside Generate and the ⋯, a phone's zoom group was wider than the sheet, and Generate was squeezed to a letter
    (the every-page render on the iPhone Duo held upright). Too narrow for both, the group goes under the row and
    Generate keeps its width."""
    row, generate, zoom = _own_line_row(qtbot, 300)
    assert generate.width() == 120 and not zoom.isHidden()
    assert zoom.geometry().top() >= generate.geometry().bottom(), (zoom.geometry(), generate.geometry())
    assert row.minimumSizeHint().width() < 120 + 230 + row.more.sizeHint().width()


def test_with_room_the_kept_group_stays_on_the_row(qtbot):
    row, generate, zoom = _own_line_row(qtbot, 700)
    assert zoom.geometry().top() == generate.geometry().top(), (zoom.geometry(), generate.geometry())
    row.resize(300, row.height())                 # and goes under it, and back, as the width changes
    QApplication.processEvents()
    row.fit()
    QApplication.processEvents()
    assert zoom.geometry().top() >= generate.geometry().bottom(), (zoom.geometry(), generate.geometry())
    row.resize(700, row.height())
    QApplication.processEvents()
    row.fit()
    QApplication.processEvents()
    assert zoom.geometry().top() == generate.geometry().top(), (zoom.geometry(), generate.geometry())


def _refit(row, width):
    row.resize(width, row.height())
    QApplication.processEvents()
    row.fit()
    QApplication.processEvents()


def test_a_group_the_page_hid_while_it_was_under_the_row_stays_hidden(qtbot):
    """A page hides an item it does not offer; taking the group back onto the line must not show it again."""
    row, _generate, zoom = _own_line_row(qtbot, 300)
    zoom.hide()
    _refit(row, 300)
    _refit(row, 700)
    assert zoom.isHidden()


def test_the_group_comes_back_in_its_place_when_a_leading_widget_comes_back_too(qtbot):
    """The group went back to the layout index it left, recorded while the leading label sat above the row; with the
    label back on the line first, the group landed ahead of Share's neighbour order."""
    from PySide6.QtWidgets import QLabel

    row, generate, zoom = _own_line_row(qtbot, 700)
    lead = QLabel("Action")
    lead.setFixedWidth(160)
    row.set_leading(lead)
    _refit(row, 700)
    share = row._items[2].widget
    # Positions by ``indexOf``, never by wrapping ``itemAt``'s layout items (CLAUDE.md §7.10 #7).
    where = lambda: [row._layout.indexOf(w) for w in (lead, generate, zoom, share)]   # noqa: E731
    wide = where()
    assert wide == sorted(wide) and -1 not in wide, wide
    _refit(row, 300)
    assert row._layout.indexOf(zoom) == -1                    # under the row
    _refit(row, 700)
    assert where() == wide, (where(), wide)


def test_a_row_whose_buttons_are_pinned_asks_for_no_more_height_than_they_may_take(qtbot):
    """Phone layout's bottom strip pins a lent row's buttons to its slots' touch height. Wrong implementation: a height
    read from each button's hint alone, which held Nanowells' status row at a least height of 59 px in a 44 px strip, so
    the strip laid it out under its least."""
    from PySide6.QtWidgets import QAbstractButton

    row = OverflowRow(may_empty=True)
    qtbot.addWidget(row)
    tall = QPushButton("Details")
    tall.setMinimumHeight(0)
    tall.setStyleSheet("padding: 30px 4px;")        # a hint well above the pin, as touch padding makes it
    row.add(tall, keep=True)
    row.more.setStyleSheet("padding: 30px 4px;")
    assert tall.sizeHint().height() > 40 and row.more.sizeHint().height() > 40
    for b in row.findChildren(QAbstractButton):
        b.setFixedHeight(30)
    m = row.contentsMargins()
    assert row.minimumSizeHint().height() == 30 + m.top() + m.bottom()
    assert row.sizeHint().height() == 30 + m.top() + m.bottom()


def test_a_reason_above_the_buttons_is_counted_at_the_row_s_width(qtbot):
    """A form page's foot (``ui.page_chrome.ActionRow``) puts the disabled reason on its own line above the buttons.
    Its height was the label's size hint, which for a wrapping label is its height at a width of its own choosing — two
    lines — and the hidden ⋯'s hint was counted beside the buttons. On a phone upright the row claimed 106 px while it
    laid itself out at 84 (the every-page render test's ``under least`` on every Datasets tool). Wrong implementations:
    the label's size hint, or any count of a ⋯ that is not shown."""
    from PySide6.QtWidgets import QVBoxLayout, QWidget
    from ui.page_chrome import ActionRow

    host = QWidget()
    qtbot.addWidget(host)
    QVBoxLayout(host).addStretch(1)
    primary, queue = QPushButton("Concatenate"), QPushButton("Add to queue")
    for b in (primary, queue):
        b.setFixedSize(170, 16)                       # under the ⋯'s own hint, so counting the ⋯ shows
    row = ActionRow(primary, host, others=(queue,))
    host.layout().addWidget(row)
    primary.setEnabled(False)
    row.setDisabledReason("Choose a folder for “Dataset 1 (base)”.")
    host.resize(382, 400)
    host.show()
    for _ in range(5):
        QApplication.processEvents()
    assert row.more.isHidden() and row._lead_above, "the setup is not a reason above two buttons with no ⋯"
    m = row.contentsMargins()
    line = row._reason.heightForWidth(row.width() - m.left() - m.right())
    expected = line + row._column.spacing() + 16 + m.top() + m.bottom()
    assert row.sizeHint().height() == expected
    assert row.height() >= row.minimumSizeHint().height()


def test_an_item_shown_again_by_a_fit_of_a_hidden_row_is_laid_out_in_its_place(qtbot):
    """Qt lays nothing out for a hidden row. A fit that brings an item back must, or the item keeps the place it had when it
    left the row (a track viewer hidden by a switch of layout showed *Pop out* under its least width)."""
    row, buttons, _ = _row(qtbot, 360)
    assert buttons["Delete"] in row.hidden_items()
    row.hide()
    row.resize(700, 40)
    row.fit()
    ordered = list(buttons.values())
    assert [b.x() for b in ordered] == [k * (100 + row._gap) for k in range(len(ordered))]


def _fits_while_hidden(qtbot, monkeypatch, hide) -> int:
    """How many times rows fit themselves in the 200 ms after *hide* has hidden one with a fit still queued."""
    fits = []
    fit = OverflowRow._fit
    monkeypatch.setattr(OverflowRow, "_fit", lambda self: (fits.append(self), fit(self))[1])
    hide()
    qtbot.wait(200)
    return len(fits)


@pytest.mark.parametrize("kind", ["leading", "short text"])
def test_a_hidden_row_settles_after_a_fit_that_changes_what_it_shows(qtbot, monkeypatch, kind):
    """The fit shows an item again, which lays the hidden row out; that must not queue fit after fit until it is shown."""
    from PySide6.QtWidgets import QLabel

    row = OverflowRow()
    qtbot.addWidget(row)
    if kind == "leading":
        row.set_leading(QLabel("Why"))
    first, last = QPushButton("First button"), QPushButton("Last button")
    row.add(first, **({} if kind == "leading" else {"hold": True, "short_text": lambda: "First"}))
    row.add(last)
    row.resize(150, 40)
    row.show()
    qtbot.wait(50)
    assert row.hidden_items() == [last]

    def hide():
        row.hide()
        row.resize(700, 40)
        row._queue_fit()

    assert 1 <= _fits_while_hidden(qtbot, monkeypatch, hide) <= 3
    assert not row.isVisible() and row.hidden_items() == []


def test_an_action_row_shown_and_hidden_in_one_turn_of_the_event_loop_settles(qtbot, monkeypatch):
    """Showing the row queues a fit, which then runs with the page hidden again."""
    from PySide6.QtWidgets import QStackedWidget, QVBoxLayout, QWidget

    from ui.page_chrome import ActionRow

    pages, page, run = QStackedWidget(), QWidget(), QPushButton("Run")
    qtbot.addWidget(pages)
    run.setEnabled(False)
    row = ActionRow(run, page, others=(QPushButton("Reset"),))
    row.setDisabledReason("Choose a folder first.")
    QVBoxLayout(page).addWidget(row)
    pages.addWidget(page)
    pages.addWidget(QWidget())
    pages.resize(500, 300)
    pages.setCurrentIndex(1)
    pages.show()
    qtbot.wait(50)

    assert 1 <= _fits_while_hidden(qtbot, monkeypatch, lambda: (pages.setCurrentIndex(0), pages.setCurrentIndex(1))) <= 3
    assert not row.isVisible() and row.reason() == "Choose a folder first."
