"""Bare-`QApplication` widget tests for `widgets._support.set_variant`."""

from __future__ import annotations


from PySide6.QtWidgets import QPushButton  # noqa: E402

from widgets._support import set_variant  # noqa: E402


def test_set_variant_updates_the_dynamic_property(qapp):
    btn = QPushButton("Go")
    btn.setProperty("variant", "default")
    set_variant(btn, "primary")
    assert btn.property("variant") == "primary"
