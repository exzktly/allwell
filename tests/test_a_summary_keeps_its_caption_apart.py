"""A button that summarises a setting keeps its caption and its value apart (design tracker P12).

A band button that opens a page used to read ``Statistics: SEM · per well ›``: its state in its label, against the
design language's "no button carries its state in its label" and "a band control has its label above it". Every host
then split that one string back apart at ``": "``. Now the producer records the caption and the value as two fields
(``widgets.summary_button.set_summary``), the button reads the value alone, the band draws the caption above it, and
the inspector's list row and the phone's sheet read the two fields rather than parsing the text.

The last test holds the source: no module builds the old ``Caption: value ›`` string by hand, apart from the
Nanowells status line, whose chips report the conditions that shape the figure — a statement of state, not a control
(``STATUS_CHIPS`` says why per site).
"""

from __future__ import annotations

import ast

from PySide6.QtWidgets import QToolButton, QWidget

from tests._repo_scan import parse_source, python_sources, rel
from widgets.control_band import ControlBand, SummaryGroup
from widgets.summary_button import CHEVRON, set_summary, summary_of


_HOSTS: list[QWidget] = []


def _band_with(button) -> tuple[ControlBand, SummaryGroup]:
    host = QWidget()
    _HOSTS.append(host)          # kept, or the band and everything on it are deleted with the host
    band = ControlBand(host)
    item = band.add_scope("", button)
    return band, item


def test_the_band_draws_the_caption_above_and_the_button_reads_the_value(qapp):
    button = QToolButton()
    set_summary(button, "Statistics", "SEM · per well")
    _band, item = _band_with(button)
    assert isinstance(item, SummaryGroup)
    assert item.caption().text() == "Statistics"
    assert button.text() == f"SEM · per well {CHEVRON}"
    assert button.accessibleName() == "Statistics: SEM · per well"


def test_the_caption_follows_the_value_and_a_setting_with_none_shows_its_name_on_the_button(qapp):
    button = QToolButton()
    set_summary(button, "Fold change", "vs DMSO")
    _band, item = _band_with(button)
    set_summary(button, "Fold change", "")
    assert item.caption().text() == ""
    assert button.text() == f"Fold change {CHEVRON}"
    set_summary(button, "Fold change", "vs Ctrl")
    assert item.caption().text() == "Fold change"
    assert button.text() == f"vs Ctrl {CHEVRON}"


def test_the_caption_stands_down_while_a_host_draws_it_in_a_column_of_its_own(qapp):
    from widgets.list_row import make_list_row, undo_list_row

    button = QToolButton()
    set_summary(button, "Statistics", "SEM")
    _band, item = _band_with(button)
    make_list_row(button, caption=False)
    assert item.caption().isHidden()
    undo_list_row(button)
    assert not item.caption().isHidden()
    assert item.caption().text() == "Statistics"


def test_a_value_holding_a_colon_is_read_whole(qapp):
    """The old reading split the text at its first ``": "``, so a rule on a gate named ``Ratio: A/B`` put ``Ratio`` in
    the caption. The two fields are read as they were given."""
    from widgets.list_row import make_list_row, painter_of

    button = QToolButton()
    set_summary(button, "Gate", "Ratio: A/B ≥ 2")
    make_list_row(button)
    assert painter_of(button).parts(button) == ("Gate", "Ratio: A/B ≥ 2")
    assert summary_of(button) == ("Gate", "Ratio: A/B ≥ 2")


def test_an_inspector_panel_button_is_a_summary_on_the_band(qapp):
    """Through the real producer: a Data panel's button with a value reads it, and the band captions it."""
    from review.core import inspector_panels as panels

    parent = QWidget()
    button, _content, _layout = panels.make_popover_button("Statistics", parent, tab="data",
                                                           summary=lambda: "SEM · per well")
    _band, item = _band_with(button)
    assert isinstance(item, SummaryGroup)
    assert item.caption().text() == "Statistics"
    assert button.text() == f"SEM · per well {CHEVRON}"


def test_a_picker_s_face_is_a_summary_and_ends_in_its_chevron(qapp):
    """The timepoint pickers' plain face read ``Timepoints: all 1`` with no › where every other row had one."""
    from widgets.multi_select import MultiSelectButton

    picker = MultiSelectButton(None, noun="Timepoints", title="Timepoints", plain=True)
    picker.setFaceFormatter(lambda _c, _a: ("Timepoints", "all 1"))
    _band, item = _band_with(picker)
    assert isinstance(item, SummaryGroup)
    assert item.caption().text() == "Timepoints"
    assert picker.faceButton().text() == f"all 1 {CHEVRON}"


def test_a_hidden_summary_leaves_no_empty_slot_on_the_band(qapp):
    """A page hides a control it has nothing to offer for (Nanowells, on a dataset with no nanowell tables); its group
    stayed, so the band kept an empty slot at its left and started its first control 16 px in rather than 12."""
    from widgets.multi_select import MultiSelectButton

    panel = QToolButton()
    set_summary(panel, "Subset", "all")
    panel.hide()
    _band, item = _band_with(panel)
    assert item.isHidden(), "a button hidden before it reached the band left its group shown"
    panel.show()
    assert not item.isHidden()
    panel.hide()
    assert item.isHidden()

    picker = MultiSelectButton(None, noun="Timepoints", title="Timepoints", plain=True)
    picker.setFaceFormatter(lambda _c, _a: ("Timepoints", "all 1"))
    _band, item = _band_with(picker)
    picker.hide()
    assert item.isHidden(), "a picker hidden by its page left its group shown"
    picker.show()
    assert not item.isHidden()


#: Sites that still build ``Caption: value ›`` by hand, by file and line count, each with its reason.
STATUS_CHIPS = {
    # The Nanowells status line under the figure: one chip per condition that shapes it (Window, Cell Gating,
    # Resolve). A chip is the statement "this is applied"; it is not a control whose value is chosen there, so its
    # state is its label by design (design tracker P12, the status line's row).
    "review/features/nanowell/status_view.py": 3,
}


def _is_chevron(node: ast.AST) -> bool:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return CHEVRON in node.value
    if isinstance(node, ast.FormattedValue):
        inner = node.value
        return getattr(inner, "id", None) == "CHEVRON" or getattr(inner, "attr", None) == "CHEVRON"
    return False


def _hand_built_summaries() -> dict[str, int]:
    found: dict[str, int] = {}
    for path in python_sources():
        name = rel(path)
        if name.startswith("tests/"):
            continue
        for node in ast.walk(parse_source(path)):
            if not isinstance(node, ast.JoinedStr) or not any(_is_chevron(v) for v in node.values):
                continue
            text = "".join(v.value if isinstance(v, ast.Constant) and isinstance(v.value, str) else "{}"
                           for v in node.values)
            if ": {" in text:
                found[name] = found.get(name, 0) + 1
    return found


def test_no_module_builds_a_caption_and_value_into_one_label():
    found = _hand_built_summaries()
    extra = {f: n for f, n in found.items() if n > STATUS_CHIPS.get(f, 0)}
    assert not extra, ("a button text built as 'Caption: value ›' — give the button its summary with "
                       f"widgets.summary_button.set_summary instead: {extra}")


def test_every_status_chip_entry_still_describes_a_site():
    """``STATUS_CHIPS`` is held to the tree: an entry larger than the sites it excuses would let a new one in."""
    found = _hand_built_summaries()
    stale = {f: n for f, n in STATUS_CHIPS.items() if found.get(f, 0) < n}
    assert not stale, f"lower these entries of STATUS_CHIPS: {stale}"
