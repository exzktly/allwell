"""The Z bar's *Show* item in a page's Controls sheet, when the page is built after the phone layout is already on.

``PhoneShell`` adapts a declared widget on its first Show only, and ``add_phone_show`` hides the item until the bar is shown, so a
page built lazily after the switch to phone layout (the Tracking page, Segmentation's playground) never had its item put in its
phone form: the sheet offered no *Show*. ``add_phone_show`` now applies the layout's current state itself once the item is in place.
Here a real ``PhoneShell`` is built on the host before the page, as the app builds it, and nothing calls the item's apply by hand.
"""
from __future__ import annotations

import types

from PySide6.QtWidgets import QVBoxLayout, QWidget


def _pump(qapp, n: int = 20) -> None:
    for _ in range(n):
        qapp.processEvents()


def _page_after_the_switch(qtbot, qapp):
    from core import phone_layout
    from review.core.image_view_state import ImageViewState
    from review.core.widget_registry import WidgetRegistry
    from review.core.z_bar_view import build_bar
    from ui.phone_shell import PhoneHandles, PhoneShell
    from widgets.control_band import ControlBand

    host = QWidget()
    qtbot.addWidget(host)
    host.resize(400, 700)
    shell = PhoneShell(host, PhoneHandles())
    shell.desk_button.setParent(host)
    shell._rail_status.setParent(host)
    host.show()
    phone_layout.set_on(True)
    _pump(qapp)
    page = QWidget(host)
    QVBoxLayout(page)
    band = ControlBand(page)
    page.layout().addWidget(band)
    ctx = types.SimpleNamespace(widgets=WidgetRegistry(), state=types.SimpleNamespace(image_view=ImageViewState()))
    bar = build_bar(ctx, "_bar", page, layout=page.layout(), band=band, phone_key="_show")
    page.show()
    bar.show()                                           # a dataset that holds stacks
    _pump(qapp)
    return ctx, bar, shell


def test_a_page_built_after_the_switch_to_phone_layout_gets_its_show_item_in_phone_form(qtbot, qapp):
    from core import phone_layout

    try:
        ctx, bar, shell = _page_after_the_switch(qtbot, qapp)
        item = ctx.widgets.get("_show")
        shell._sweep(force=False)                      # the shell's own pass over what exists; it hands the item nothing the build did not
        _pump(qapp)
        assert item.property("phoneForm") is True, "the item was never put in its phone form"
    finally:
        phone_layout.set_on(False)
        _pump(qapp)


def test_the_show_item_is_hidden_at_the_desk(qtbot, qapp):
    from core import phone_layout
    from review.core.image_view_state import ImageViewState
    from review.core.widget_registry import WidgetRegistry
    from review.core.z_bar_view import build_bar
    from widgets.control_band import ControlBand

    phone_layout.set_on(False)
    page = QWidget()
    qtbot.addWidget(page)
    QVBoxLayout(page)
    band = ControlBand(page)
    page.layout().addWidget(band)
    ctx = types.SimpleNamespace(widgets=WidgetRegistry(), state=types.SimpleNamespace(image_view=ImageViewState()))
    bar = build_bar(ctx, "_bar", page, layout=page.layout(), band=band, phone_key="_show")
    page.show()
    bar.show()
    _pump(qapp)
    item = ctx.widgets.get("_show")
    assert not item.property("phoneForm") and not item.isVisibleTo(page)
