"""Spatial tab Properties (Export-Style) side panel.

The Spatial tab pre-allocates a right-side dock (like the plotting tabs) and its
Properties button opens the shared ``ExportStyleSidebar`` mounted in that dock.
This asserts the wiring: the dock exists, the panel resolves to the Spatial
figure, and opening / toggling it shows and hides the dock.
"""

from __future__ import annotations

import pytest


def _open_spatial(app):
    app._set_selected_wells(set(app._app_state.dataset.well_paths))
    assert app._notebook.setCurrentByName("Spatial")
    assert hasattr(app, "_sp_canvas"), "Spatial tab did not build"


@pytest.mark.slow
def test_spatial_properties_panel_opens_and_toggles(loaded_app_shape):
    app = loaded_app_shape
    _open_spatial(app)

    # Opening resolves the style panel to the Spatial figure and shows it as
    # the inspector's Appearance tab (Display and Style became one tab in #1375)
    # — beside the page, not in a dock of the plot's.
    from review.core import inspector_service as svc
    app._ctx.figures.open_style_panel("spatial")
    fig = app._ctx.widgets.get_or_none("_sp_fig")
    sidebars = getattr(app, "_export_style_sidebars", {}) or {}
    sb = sidebars.get(id(fig))
    assert sb is not None, "the style panel was not created for the Spatial figure"
    insp = svc.inspector(app._ctx)
    assert svc.is_open(app._ctx) and insp.currentTab() == "appearance"
    assert insp.tabWidget("appearance") is sb and insp.isAncestorOf(sb)
    assert not sb.isHidden(), "the panel should be shown after opening"

    # The same press again closes it, and the panel goes back to its park.
    app._ctx.figures.open_style_panel("spatial")
    assert not svc.is_open(app._ctx)
    assert not insp.holds(sb) and sb.isHidden()

    # And the panel's own close path closes the inspector too.
    app._ctx.figures.open_style_panel("spatial")
    assert svc.is_open(app._ctx)
    sb._close_dock()
    assert not svc.is_open(app._ctx) and sb.isHidden()


def _form_of(widget):
    """The inspector's Data-tab form that *widget* has a row in, and that row; ``(None, None)`` outside one."""
    row, node = None, widget
    while node is not None:
        if node.objectName() == "ControlSheetRow":
            row = node
        if node.objectName() == "ControlBandForm":
            return node, row
        node = node.parentWidget()
    return None, None


@pytest.mark.slow
def test_each_control_has_a_row_of_its_own_on_the_data_tab(loaded_app_shape):
    """The Spatial controls are rows of one form on the inspector's Data tab, so a narrow pane (the inspector open, Split
    View) never crushes one control against another. Both the always-present Level and the parameters shown only for one
    level (Colonies) are in it, each in its own row."""
    app = loaded_app_shape
    _open_spatial(app)
    reg = app._ctx.widgets
    level_form, level_row = _form_of(reg.get_or_none("_sp_level_seg"))
    method_form, method_row = _form_of(reg.get_or_none("_sp_method_cb"))
    assert level_form is not None and level_form is method_form
    assert level_row is not None and method_row is not None and level_row is not method_row
