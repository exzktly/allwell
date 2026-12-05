"""Pipeline Info says "not recorded", in the disabled ink, for a value the run's record does not hold — never a dash
or "None, None" (design language, wording; found by the design-language reconciliation, and given the design
language's own word for it, ``text_roles.NOT_RECORDED``, by #1385 review row F11e)."""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")


@pytest.mark.parametrize("value", [None, "", "None", [], [None, None], {}])
def test_an_unrecorded_value_reads_not_set(value):
    from review.features.home.pipeline_info.tab_view import _fmt

    assert _fmt(value) == "not recorded"


def test_a_half_set_pair_names_the_missing_half():
    from review.features.home.pipeline_info.tab_view import _fmt

    assert _fmt([20, None]) == "20, not recorded"
    assert _fmt([20, 400]) == "20, 400"
    assert _fmt(False) == "no"


def test_an_unrecorded_value_is_drawn_in_the_disabled_ink(qapp):
    from PySide6.QtGui import QColor
    from PySide6.QtWidgets import QTreeWidget

    from review.features.home.pipeline_info.tab_view import _value_row
    from ui import theme

    tree = QTreeWidget()
    tree.setColumnCount(2)
    unset, given = _value_row(tree, "Min solidity", None), _value_row(tree, "Separator", "_")
    disabled = QColor(theme.Colors.text_disabled).name()
    assert unset.text(1) == "not recorded" and unset.foreground(1).color().name() == disabled
    assert given.foreground(1).color().name() != disabled
