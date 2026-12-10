"""The inspector widget: tabs, pages, the header, and the lending of widgets.

Every lending test puts the lent widget *between* two siblings, so "appended at
the end" and "returned to its index" are different outcomes (CLAUDE.md §7.8 #2).
"""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from widgets import form_registry
from widgets.inspector import FORM_KIND, Inspector


def _home(qtbot, names=("a", "b", "c", "d")):
    """A parent whose layout holds one label per name, in order."""
    home = QWidget()
    qtbot.addWidget(home)
    lay = QVBoxLayout(home)
    labels = {}
    for n in names:
        labels[n] = QLabel(n, home)
        lay.addWidget(labels[n])
    return home, lay, labels


def _order(lay) -> list[str]:
    return [lay.itemAt(i).widget().text() for i in range(lay.count())
            if lay.itemAt(i).widget() is not None]


@pytest.fixture
def insp(qtbot):
    w = Inspector()
    qtbot.addWidget(w)
    w.setTabs([("data", "Data"), ("display", "Display"), ("style", "Style")])
    return w


def test_a_pushed_widget_is_inside_the_inspector_and_visible(insp, qtbot):
    home, _lay, labels = _home(qtbot)
    insp.setTabWidget("data", labels["a"])
    insp.show()
    insp.pushPage("fc", "Fold change", labels["c"])
    assert insp.isAncestorOf(labels["c"])
    assert labels["c"].isVisible()
    assert insp.currentKey() == "fc"
    assert insp.depth() == 1


def test_popping_gives_the_widget_back_at_its_index_with_its_width_limits(insp, qtbot):
    home, lay, labels = _home(qtbot)
    labels["b"].setMinimumWidth(37)
    labels["b"].setMaximumWidth(211)
    insp.setTabWidget("data", labels["d"])
    insp.pushPage("p", "P", labels["b"])
    assert (labels["b"].minimumWidth(), labels["b"].maximumWidth()) != (37, 211)
    assert insp.popPage() is True
    assert labels["b"].parentWidget() is home
    assert _order(lay)[:3] == ["a", "b", "c"]
    assert (labels["b"].minimumWidth(), labels["b"].maximumWidth()) == (37, 211)
    assert insp.depth() == 0


def test_two_widgets_from_one_layout_return_to_their_places_in_either_order(insp, qtbot):
    home, lay, labels = _home(qtbot)
    insp.setTabWidget("data", labels["b"])          # lent first, index 1
    insp.pushPage("p", "P", labels["c"])            # then index 2, read as 1
    insp.setTabWidget("data", None)                 # the first goes back first
    assert _order(lay) == ["a", "b", "d"]
    insp.popPage()
    assert _order(lay) == ["a", "b", "c", "d"]


def test_close_gives_back_every_page_of_every_tab(insp, qtbot):
    home, lay, labels = _home(qtbot)
    free = QLabel("free", home)                     # in no layout, like a popover's content
    insp.setTabWidget("data", labels["a"])
    insp.setTabWidget("display", labels["c"])
    insp.pushPage("p", "P", labels["b"], tab="data")
    insp.pushPage("q", "Q", free, tab="display")
    insp.giveBackAll()
    assert _order(lay) == ["a", "b", "c", "d"]
    assert free.parentWidget() is home and free.isHidden()
    assert not any(insp.holds(w) for w in (*labels.values(), free))
    assert insp.depth() == 0


def test_a_hidden_widget_goes_back_hidden(insp, qtbot):
    _home_, _lay, labels = _home(qtbot)
    labels["b"].hide()
    insp.setTabWidget("data", labels["a"])
    insp.pushPage("p", "P", labels["b"])
    assert not labels["b"].isHidden()
    insp.popPage()
    assert labels["b"].isHidden()


def test_back_is_hidden_on_a_first_page_and_shown_on_a_pushed_one(insp, qtbot):
    _h, _lay, labels = _home(qtbot)
    insp.setTabWidget("data", labels["a"])
    insp.setTitle("Bar Plots")
    insp.show()
    assert not insp.back_button.isVisible()
    assert insp.title_label.text() == "Bar Plots"
    insp.pushPage("fc", "Fold change", labels["b"])
    insp.pushPage("pair", "Per-sample control", labels["c"])
    assert insp.back_button.isVisible()
    assert insp.title_label.text() == "Per-sample control"
    assert insp.crumb_label.text() == "Data › Fold change"
    insp.back_button.click()
    assert insp.currentKey() == "fc"
    insp.back_button.click()
    assert not insp.back_button.isVisible()
    assert insp.popPage() is False


def test_a_tab_with_no_widget_or_disabled_cannot_be_shown(insp, qtbot):
    _h, _lay, labels = _home(qtbot)
    insp.setTabWidget("data", labels["a"])
    assert insp.showTab("style") is False           # no widget
    assert insp.currentTab() == "data"
    insp.setTabWidget("style", labels["b"])
    insp.setTabEnabled("style", False)
    assert insp.showTab("style") is False           # disabled
    assert insp.currentTab() == "data"
    insp.setTabEnabled("style", True)
    assert insp.showTab("style") is True
    assert insp.currentTab() == "style"
    assert insp.currentWidget() is labels["b"]


def test_a_large_page_asks_for_the_full_height_and_leaving_it_for_half(insp, qtbot):
    _h, _lay, labels = _home(qtbot)
    insp.setTabWidget("data", labels["a"])
    sizes: list[str] = []
    insp.sizeWanted.connect(sizes.append)
    insp.pushPage("p", "P", labels["b"], large=True)
    assert sizes[-1] == "full"
    insp.popPage()
    assert sizes[-1] == "half"
    insp.pushPage("q", "Q", labels["c"])
    assert sizes[-1] == "half"


def test_close_asks_the_host_and_does_nothing_itself(insp, qtbot):
    _h, _lay, labels = _home(qtbot)
    insp.setTabWidget("data", labels["a"])
    insp.pushPage("p", "P", labels["b"])
    asked: list[bool] = []
    insp.closeRequested.connect(lambda: asked.append(True))
    insp.close_button.click()
    assert asked == [True]
    assert insp.holds(labels["b"]) and insp.currentKey() == "p"
    assert insp.close_button.accessibleName() == "Close" and not insp.close_button.text()


def test_page_changed_names_the_page_on_show(insp, qtbot):
    _h, _lay, labels = _home(qtbot)
    insp.setTabWidget("data", labels["a"])
    insp.setTabWidget("display", labels["d"])
    seen: list[str] = []
    insp.pageChanged.connect(seen.append)
    insp.pushPage("fc", "Fold change", labels["b"], tab="display")
    assert seen[-1] == "fc" and insp.currentTab() == "display"
    insp.popPage()
    assert seen[-1] == "display"
    insp.showTab("data")
    assert seen[-1] == "data"


def test_pushing_a_page_already_on_the_stack_returns_to_it(insp, qtbot):
    _h, lay, labels = _home(qtbot)
    insp.setTabWidget("data", labels["a"])
    insp.pushPage("fc", "Fold change", labels["b"])
    insp.pushPage("pair", "Per-sample", labels["c"])
    insp.pushPage("fc", "Fold change", labels["b"])
    assert insp.pageKeys() == ["fc"]
    assert not insp.holds(labels["c"])


def test_a_lent_widget_deleted_by_its_owner_leaves_no_page_behind(insp, qtbot):
    import shiboken6
    _h, _lay, labels = _home(qtbot)
    insp.setTabWidget("data", labels["a"])
    insp.pushPage("p", "P", labels["b"])
    shiboken6.delete(labels["b"])
    assert insp.depth() == 0
    assert insp.currentKey() == "data"
    assert insp.currentWidget() is labels["a"]


def test_deleting_the_inspector_gives_its_pages_back(qtbot):
    from PySide6.QtCore import QCoreApplication, QEvent
    home, lay, labels = _home(qtbot)
    insp = Inspector()
    insp.setTabs([("data", "Data")])
    insp.setTabWidget("data", labels["a"])
    insp.pushPage("p", "P", labels["c"])
    insp.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    assert _order(lay) == ["a", "b", "c", "d"]
    assert labels["c"].parentWidget() is home


def test_it_declares_itself_to_the_form_registry(insp):
    assert form_registry.kind_of(insp) == FORM_KIND
    assert insp in form_registry.declared(FORM_KIND)


def test_a_filled_tab_widget_gets_exactly_the_tab_s_height_even_when_it_wraps(insp, qtbot):
    """A widget lent with ``fill`` (a figure, which has no height of its own to
    ask for) takes its tab's height. One that holds a wrapping row has a height
    for its width, and a scroll area gives such content the sum of everything's
    *preferred* height instead: the Nanowells site detail was 1,547 px in an
    820 px tab, scrolled, its crops under the fold. The tall child here prefers
    1,500 px and can live in 40."""
    from PySide6.QtCore import QSize

    from widgets.flow_layout import FlowLayout

    class Tall(QWidget):
        def sizeHint(self):
            return QSize(200, 1500)

        def minimumSizeHint(self):
            return QSize(40, 40)

    home = QWidget()
    qtbot.addWidget(home)
    home_lay = QVBoxLayout(home)
    panel = QWidget(home)
    lay = QVBoxLayout(panel)
    row = QWidget(panel)
    flow = FlowLayout(row)
    for text in ("one", "two", "three"):
        flow.addWidget(QLabel(text))
    lay.addWidget(row)
    tall = Tall(panel)
    lay.addWidget(tall, 1)
    home_lay.addWidget(panel)
    assert lay.hasHeightForWidth(), "premise: the panel's layout wraps"

    insp.resize(320, 600)
    insp.show()
    qtbot.waitExposed(insp)
    insp.setTabWidget("style", panel, fill=True)
    insp.showTab("style")
    slot = insp.slotOf(panel)
    assert slot is not None
    qtbot.waitUntil(lambda: panel.height() > 100 and slot.verticalScrollBar().maximum() == 0, timeout=2000)
    assert panel.height() <= slot.viewport().height()
    assert panel.height() >= slot.viewport().height() - 40, "it has the tab's height, not a strip of it"
    assert tall.height() > 100, "the stretching child was given the room"

    # Given back, it is in its own layout again and nothing of the box is left.
    insp.setTabWidget("style", None)
    assert panel.parentWidget() is home and home_lay.indexOf(panel) == 0
    from PySide6.QtCore import QCoreApplication, QEvent

    from widgets.inspector import _FillBox
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    assert not slot.widget().findChildren(_FillBox), "an empty box was left in the tab for every loan"


def test_a_filled_tab_scrolls_when_its_widget_s_least_height_grows_past_the_tab(insp, qtbot):
    """A filled widget whose least height grows after it is lent — a figure pinning its rows once drawn — gets that
    height and the tab scrolls. The box held the least height it had when lent, so the slot laid the widget out
    under its own: Nanowells' site detail drew 902 px of figures in 146 on a 1280 × 720 tablet, its crops controls
    under the crops card (``SMALL_SCREEN_FIT_TRACKER.md`` F4). Wrong implementation: the box that never passes its
    widget's layout request up, which leaves the panel the viewport's height."""
    from PySide6.QtWidgets import QApplication

    from tests._layout_checks import laid_out_under_least

    panel = QWidget()
    qtbot.addWidget(panel)
    lay = QVBoxLayout(panel)
    lay.addWidget(QLabel("Selected nanowell", panel))
    figure = QWidget(panel)
    lay.addWidget(figure, 1)
    insp.resize(320, 500)
    insp.show()
    qtbot.waitExposed(insp)
    insp.setTabWidget("style", panel, fill=True)
    insp.showTab("style")
    slot = insp.slotOf(panel)
    qtbot.waitUntil(lambda: panel.height() > 100)
    figure.setMinimumHeight(1400)                     # the figure pins its rows once it has drawn
    for _ in range(4):
        QApplication.processEvents()
    qtbot.waitUntil(lambda: slot.verticalScrollBar().maximum() > 0, timeout=2000)
    assert figure.height() >= 1400
    assert panel.height() >= panel.minimumSizeHint().height()
    assert laid_out_under_least(insp) == []


def test_a_key_pushed_again_with_a_rebuilt_widget_replaces_its_page(insp, qtbot):
    """An owner that rebuilds its page (the Image Table rebuilds a channel's
    chips on every edit) pushes the same key with a new widget: the old page
    goes, and Back does not lead to it."""
    first, second = QLabel("first"), QLabel("second")
    for w in (first, second):
        qtbot.addWidget(w)
    insp.pushPage("chan", "Channel", first, tab="data")
    insp.pushPage("chan", "Channel", second, tab="data")
    assert insp.depth() == 1 and insp.currentWidget() is second
    assert not insp.holds(first)


def test_a_page_goes_with_the_widget_it_was_lent_from(insp, qtbot):
    """Image Table's channel page is a child of its pill's ⚙; removing the channel deletes the pill. Lent, the page
    is the inspector's child, so it stayed on show editing a channel no longer there, and on its way back, with no
    home, became a window of its own (#1385 review row A4). It goes with its home, as it would have as its child."""
    import shiboken6
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtWidgets import QLabel, QPushButton

    gear = QPushButton("⚙")
    page = QLabel("GFP channel", gear)
    insp.pushPage("image_table/channel", "GFP", page, tab="data")
    assert insp.currentWidget() is page
    gear.deleteLater()
    for _ in range(3):
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        QCoreApplication.processEvents()
    assert not shiboken6.isValid(page), "the page outlived the widget it was lent from"
    assert insp.currentKey() != "image_table/channel"


def test_a_widget_from_a_nested_row_goes_back_to_its_row_shown(insp, qtbot):
    """Only the home's top layout was asked for the widget's place, so one in a row of it came back hidden and
    outside any layout (#1385 review row A5)."""
    from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

    home = QWidget()
    qtbot.addWidget(home)
    outer = QVBoxLayout(home)
    row = QHBoxLayout()
    outer.addLayout(row)
    a, b = QLabel("a", home), QLabel("b", home)
    row.addWidget(a)
    row.addWidget(b)
    home.show()
    insp.pushPage("p", "Page", b)
    insp.popPage()
    assert row.indexOf(b) == 1 and not b.isHidden()


def test_a_widget_from_a_flow_layout_goes_back_into_it(insp, qtbot):
    """The search for a lent widget's place asked box layouts only, so one from a ``FlowLayout`` came back hidden
    and outside it (#1385 review row G2)."""
    from PySide6.QtWidgets import QLabel, QWidget

    from widgets.flow_layout import FlowLayout

    home = QWidget()
    qtbot.addWidget(home)
    flow = FlowLayout(home)
    a, b = QLabel("a", home), QLabel("b", home)
    flow.addWidget(a)
    flow.addWidget(b)
    home.show()
    insp.pushPage("p", "Page", b)
    insp.popPage()
    assert flow.indexOf(b) == 1 and not b.isHidden()


def test_a_page_lent_with_no_home_survives_its_return_and_another_home_s_death(insp, qtbot):
    """A page with no parent belongs to whoever holds it: it was deleted on its way back, and when any other
    loan's home was deleted (#1385 review row G3)."""
    import shiboken6
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtWidgets import QLabel, QPushButton

    orphan = QLabel("held by its owner")
    insp.pushPage("orphan", "Orphan", orphan, tab="data")
    gear = QPushButton("⚙")
    insp.pushPage("child", "Child", QLabel("child", gear), tab="data")
    gear.deleteLater()
    for _ in range(3):
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    assert shiboken6.isValid(orphan), "another home's death took the orphan with it"
    insp.popToRoot()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    assert shiboken6.isValid(orphan) and orphan.parentWidget() is None
    orphan.deleteLater()


def test_a_home_is_watched_once_however_many_loans_it_has(insp, qtbot):
    """Each loan from one home connected another ``destroyed`` receiver, and only one was taken away (#1385 review row G4)."""
    from PySide6.QtCore import SIGNAL
    from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

    home = QWidget()
    qtbot.addWidget(home)
    lay = QVBoxLayout(home)
    a, b = QLabel("a", home), QLabel("b", home)
    lay.addWidget(a)
    lay.addWidget(b)
    for _ in range(4):
        insp.pushPage("a", "A", a, tab="data")
        insp.pushPage("b", "B", b, tab="data")
        insp.popToRoot()
    assert home.receivers(SIGNAL("destroyed(QObject*)")) <= 1


def test_an_owned_page_is_deleted_when_it_leaves_and_a_lent_one_goes_home(insp, qtbot):
    """A page built for the inspector (``owned=True``) has no home to go back to: popping it, and replacing a tab's
    owned widget, delete it. A lent widget still goes back to its home. Giving an owned page back as if lent would
    leave it a parentless widget, which a later ``show`` turns into a window of its own."""
    import shiboken6
    from PySide6.QtCore import QCoreApplication, QEvent

    home, lay, labels = _home(qtbot)
    insp.show()
    owned_page = QLabel("built for the inspector")
    insp.pushPage("fc", "Fold change", owned_page, owned=True)
    assert insp.isAncestorOf(owned_page) and owned_page.isVisible()
    insp.popPage()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    assert not shiboken6.isValid(owned_page), "an owned page outlived its leaving"

    owned_root = QLabel("owned root")
    insp.setTabWidget("data", owned_root, owned=True)
    insp.setTabWidget("data", labels["a"])                  # replaced by a lent widget
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    assert not shiboken6.isValid(owned_root)
    insp.setTabWidget("data", None)
    assert labels["a"].parentWidget() is home and _order(lay) == ["a", "b", "c", "d"], "the lent one went home"


def test_a_short_page_holds_the_inspector_to_its_own_least_height_not_the_scroll_bar_s(qtbot):
    """On a phone held upright the Controls sheet stands as tall as its page when that fits. Two things held the
    inspector's least height above that: each slot's scroll area counted its touch-sized vertical bar (107 px) in its
    least height, though content that fits is never scrolled, and the stack of slots took the largest least height
    among all its pages, shown or not. The sheet stood at 164 px while the inspector claimed 188 (the every-page render
    test's ``under least`` on three Plotting sheet pages). Wrong implementations: either half left as it was."""
    from PySide6.QtWidgets import QApplication

    insp = Inspector()
    qtbot.addWidget(insp)
    insp.setTabs([("data", "Data"), ("appearance", "Appearance")])
    short, tall = QWidget(), QWidget()
    short.setMinimumHeight(30)
    tall.setMinimumHeight(400)
    insp.setTabWidget("data", short)
    insp.setTabWidget("appearance", tall)
    for key in ("data", "appearance"):
        insp.tabSlot(key).verticalScrollBar().setMinimumHeight(107)     # phone layout's touch-sized bar
    insp.showTab("data")
    insp.resize(400, 600)
    insp.show()
    QApplication.processEvents()
    slot = insp.tabSlot("data")
    content = slot.widget().minimumSizeHint().height()
    assert content < 107, "the setup is not a page shorter than the scroll bar's least"
    assert slot.minimumSizeHint().height() == content
    assert insp._stack.minimumSizeHint().height() == content
