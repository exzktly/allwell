"""A group renamed in the Groups list, through the app's own file and the next opening of the dataset."""

from __future__ import annotations

import json


def _doc(folder) -> dict:
    return json.loads((folder / "persistence.json").read_text())


def test_a_rename_in_the_groups_list_reaches_the_file_and_the_next_opening(loaded_app, mini_dataset):
    from review.core.selection_controller import sel_add
    from review.domain.control_ref import ControlRef
    from review.features.home.groups.selections_view import rep_panel_refresh
    from review.core.view_state_controller import apply_pending_tab_state

    app, ctx = loaded_app, loaded_app._ctx
    wells = sorted(ctx.state.dataset.well_paths)
    sel_add(ctx, "Mine", wells[:1], make_current=False)
    sel_add(ctx, "Ctrl", wells[1:2], make_current=False)
    ctx.state.plot.bar_order = ["Ctrl", "Mine"]
    ctx.state.plot.fc_control = ControlRef.for_replicate_set("Ctrl")
    ctx.state.feature_slice("nanowell").control = "Ctrl"
    ctx.runtime.batch_export.export_groups_doc = {"mine": [{"name": "e", "members": ["Ctrl"]}]}

    # The list fills when its page is shown; then what the list's own name field calls.
    rep_panel_refresh(ctx)
    groups = ctx.widgets.get("_rep_list")
    groups._on_renamed(next(s["id"] for s in ctx.state.selection.selections if s["name"] == "Ctrl"), "Vehicle")
    ctx.persistence.flush_all()
    saved = _doc(ctx.state.dataset.data_dir)
    assert saved["view_state"]["tabs"]["Bar Plots"]["bar_order"] == ["Vehicle", "Mine"]
    assert saved["view_state"]["fold_change"]["control"] == {"kind": "set", "name": "Vehicle"}
    assert saved["nanowell"]["control"] == "Vehicle"
    assert saved["export_groups"]["mine"][0]["members"] == ["Vehicle"]

    app._load_path(mini_dataset)
    assert [s["name"] for s in ctx.state.selection.selections] == ["Mine", "Vehicle"]
    apply_pending_tab_state(ctx, "Bar Plots")       # what bringing the page forward does
    assert ctx.state.plot.bar_order == ["Vehicle", "Mine"]
    assert ctx.state.plot.fc_control == ControlRef.for_replicate_set("Vehicle")
    assert ctx.state.feature_slice("nanowell").control == "Vehicle"
