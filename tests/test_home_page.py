"""Home, built for real, against a loaded dataset.

Everything computable is tested without an application in
``test_home_collect.py``. What needs a real app is the wiring: that Home is the
page Review opens on, that its plate paints from the record, that its tabs and
their sidebar behave, and that taking the eager first-tab slot did not cost the
attribute twelve modules read off Plotting.

Slow lane, deliberately one file — each of these builds a full ``ReviewApp``
whose Qt↔Python reference web is never reclaimed in-process.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from review.features.home import collect as hc


def _write_run_check(app, wells: dict, **kw) -> None:
    """Put a completeness record into the loaded dataset and re-read it."""
    app._app_state.dataset.pipeline_info["run_check"] = _record_block(wells, **kw)


def _record_block(wells: dict, **kw) -> dict:
    """A completeness record covering *wells*, in the shape the pipeline and the
    Validate tool both write (``pipeline.completeness.build_block``)."""
    block = {
        "version": 1, "skipped": False, "partial_scan": False, "suspended": False,
        "finished_at": "2026-08-09T12:00:00Z", "duration_s": 3720.0,
        "host": "test-host", "wells": wells,
        "totals": {
            "wells": len(wells),
            "complete": sum(1 for w in wells.values() if w["health"] == "complete"),
            "partial": sum(1 for w in wells.values() if w["health"] == "partial"),
            "missing_csv": 0, "no_output": 0,
            "intent": sum(w["intent"] for w in wells.values()),
            "covered_any": sum(w["covered_any"] for w in wells.values()),
            "covered_csv": sum(w["covered_csv"] for w in wells.values()),
        },
        "errors": {"files": 0, "by_type": {}}, "findings": [],
    }
    block.update(kw)
    return block


def _well(health="complete", *, intent=8, covered_any=8, failed=()):
    return {"intent": intent, "covered_any": covered_any,
            "covered_csv": covered_any, "missing_count": intent - covered_any,
            "missing": [], "csv_state": "ok", "has_in": True,
            "has_out_zip": covered_any > 0, "has_out_folder": False,
            "failed": list(failed), "health": health}


# ── the landing page ────────────────────────────────────────────────────────

def test_home_is_the_page_the_app_opens_on(viewer_app):
    assert viewer_app._notebook.pageNames()[0] == "Home"
    assert viewer_app._notebook.currentName() == "Home"


def test_taking_the_eager_slot_did_not_cost_the_plotting_notebook(viewer_app):
    """``_plotting_notebook`` is set as a side effect of Plotting's builder, and
    Plotting used to be built eagerly because it was first. Twelve modules read
    that attribute; the explicit pre-build in ``centre_view`` is what keeps them
    working now that Home is first."""
    assert getattr(viewer_app, "_plotting_notebook", None) is not None


def test_home_appears_in_the_rail(viewer_app):
    nav = getattr(viewer_app, "_section_nav", None)
    assert nav is not None
    assert nav.currentKey() == "Home"


# ── the plate ───────────────────────────────────────────────────────────────

def test_the_plate_paints_the_record(loaded_app):
    wells = dict.fromkeys(loaded_app._app_state.dataset.well_paths, None)
    assert wells, "premise: the fixture dataset has wells"
    first = sorted(wells)[0]
    _write_run_check(loaded_app, {
        first: _well("partial", covered_any=4),
    })
    from review.features.home.controller import refresh_home
    refresh_home(loaded_app._ctx)

    cells = hc.plate_cells(loaded_app._ctx)
    assert cells[first] == hc.CELL_PARTIAL
    assert hc.plate_fractions(loaded_app._ctx)[first] == pytest.approx(0.5)
    assert loaded_app._home_plate is not None


def test_the_built_plate_wears_the_colour_blind_safe_palette(loaded_app):
    """Through the real builder and the real repaint: each state's well holds
    the token ``tests/test_home_plate_is_colour_blind_safe.py`` measured, by
    value. The record names wells the fixture does not load; the plate keeps
    them (``plate_cells``), which is what gives one well per state here."""
    from ui import theme
    from review.features.home.controller import refresh_home

    _write_run_check(loaded_app, {
        "A01": _well("complete"),
        "A02": _well("partial", covered_any=4),
        "B01": _well("partial", covered_any=6, failed=["f1"]),
        "B02": _well("missing", covered_any=0),
        "C01": _well("csv_only"),
        "C02": _well("partial", covered_any=0),
    })
    refresh_home(loaded_app._ctx)

    expected = {"A01": theme.Colors.run_done, "A02": theme.Colors.home_partial,
                "B01": theme.Colors.run_problem, "B02": theme.Colors.accent,
                "C01": theme.Colors.stale, "C02": theme.Colors.run_pending}
    grid = loaded_app._home_plate._grid
    from widgets.well_plate_selector import _parse_well_id
    drawn = {w: grid._colors[_parse_well_id(w)].name().upper() for w in expected}
    assert drawn == {w: c.upper() for w, c in expected.items()}


def test_clicking_a_well_selects_it_rather_than_navigating(loaded_app):
    first = sorted(loaded_app._app_state.dataset.well_paths)[0]
    from review.features.home.controller import on_home_plate_selection

    on_home_plate_selection(loaded_app._ctx, [first])

    assert first in loaded_app._app_state.selection.selected_wells
    assert loaded_app._notebook.currentName() == "Home", (
        "a click on the summary page must not teleport the reader away")


# ── notes ───────────────────────────────────────────────────────────────────

def test_home_carries_the_only_notes_editor(loaded_app):
    """The page that used to hold the long-form editor is gone, and its box with
    it. A second editor over one string needed a mirror to stop the stale one
    writing back over an edit; one editor needs no such thing, and a second one
    reappearing without the roster knowing would resurrect that bug."""
    ctx = loaded_app._ctx
    from review.core.ui_helpers import NOTES_WIDGET_KEYS, notes_schedule_save

    assert NOTES_WIDGET_KEYS == ("_home_notes_edit",)
    home = ctx.widgets.get_or_none("_home_notes_edit")
    assert home is not None
    assert ctx.widgets.get_or_none("_notes_edit") is None

    home.setPlainText("the incubator alarmed overnight")
    notes_schedule_save(ctx, widget_key="_home_notes_edit")
    assert ctx.state.selection.notes_text == "the incubator alarmed overnight"


def test_a_save_that_never_moved_focus_still_captures_the_home_edit(loaded_app):
    ctx = loaded_app._ctx
    from review.core.ui_helpers import commit_focused_notes

    home = ctx.widgets.get_or_none("_home_notes_edit")
    home.setPlainText("typed but not committed")
    home.setFocus()

    commit_focused_notes(ctx)
    assert ctx.state.selection.notes_text == "typed but not committed"


# ── the record's absence is visible ─────────────────────────────────────────

def test_a_dataset_with_no_record_says_so_on_the_page(loaded_app):
    loaded_app._app_state.dataset.pipeline_info.pop("run_check", None)
    from review.features.home.controller import refresh_home
    refresh_home(loaded_app._ctx)

    # Said once, in the notice with the one button that acts on it (UX review U3): not again in the plate caption,
    # the masthead, or by Health's own re-check button.
    notice = loaded_app._home_next_step
    assert notice.lead() == "No completeness record." and notice.action_button().isVisibleTo(loaded_app)
    assert hc.next_step(loaded_app._ctx)["action"] == "validate"
    assert loaded_app._home_plate_summary.text() == ""
    assert "completeness" not in loaded_app._home_run_meta.text()
    assert not loaded_app._home_validate_btn.isVisibleTo(loaded_app)


def test_every_tile_reads_as_a_dash_without_a_record(loaded_app):
    loaded_app._app_state.dataset.pipeline_info.pop("run_check", None)
    from review.features.home.controller import refresh_home
    from review.features.home.tab_view import DASH

    refresh_home(loaded_app._ctx)
    tiles = hc.stat_tiles(loaded_app._ctx)
    unavailable = [t for t in tiles if not t.available]
    assert unavailable, "premise: some tiles depend on the record"
    from review.features.home.tab_view import format_value
    assert all(format_value(t.value) == DASH for t in unavailable)


# ── actions ─────────────────────────────────────────────────────────────────

def test_the_analyze_action_switches_the_pane(loaded_app):
    from review.core.tab_controller import PANE_MODES
    from review.features.home.controller import run_home_action

    stack = getattr(loaded_app, "_central_pane_stack", None)
    if stack is None or stack.count() < 2:
        pytest.skip("this build has no Analyze pane mounted")

    run_home_action(loaded_app._ctx, "analyze")
    assert PANE_MODES[stack.currentIndex()] == "analyze"


def test_an_action_with_nothing_behind_it_does_nothing(viewer_app):
    """No dataset open: reload has nothing to reload and must not raise."""
    from review.features.home.controller import run_home_action
    run_home_action(viewer_app._ctx, "reload")
    run_home_action(viewer_app._ctx, "not-an-action")


def test_a_page_action_navigates(loaded_app):
    from review.features.home.controller import run_home_action
    run_home_action(loaded_app._ctx, "plot")
    assert loaded_app._notebook.currentName() == "Plotting"


# ── repainting ──────────────────────────────────────────────────────────────

def test_refresh_is_safe_before_the_page_is_built(viewer_app):
    """Hooks fire for pages whose bodies may never have been built."""
    from review.features.home.controller import refresh_home
    for name in ("_home_title", "_home_plate"):
        viewer_app._ctx.widgets._m.pop(name, None) if hasattr(
            viewer_app._ctx.widgets, "_m") else None
    refresh_home(viewer_app._ctx)


def test_repainting_twice_leaves_one_set_of_rows(loaded_app):
    _write_run_check(loaded_app, {
        w: _well() for w in sorted(loaded_app._app_state.dataset.well_paths)[:2]})
    from review.features.home.controller import refresh_home

    refresh_home(loaded_app._ctx)
    first = loaded_app._home_health.layout().count()
    refresh_home(loaded_app._ctx)
    assert loaded_app._home_health.layout().count() == first, (
        "a repaint must replace the rows, not append to them")


def test_a_record_written_while_the_user_was_in_another_pane_reaches_the_page(
        loaded_app, mini_dataset):
    """The loop Home's own next step sets up, driven the way a user drives it.

    "Check it now" switches to the Datasets pane, the Validate tool writes a
    ``run_check`` block into the sidecar on disk, and the user comes back to
    Review — where Home is still the current page, so no tab changed and no
    activation hook fired. Without a re-read on the pane change the page that
    sent them off goes on saying the dataset has never been checked.

    Asserted on the masthead the user reads, not on the dict behind it: the
    record can be correct in state and never reach the label.
    """
    from PySide6.QtWidgets import QWidget

    from review.features.home.controller import refresh_home

    app = loaded_app
    app._app_state.dataset.pipeline_info.pop("run_check", None)
    refresh_home(app._ctx)
    assert app._home_next_step.lead() == "No completeness record.", (
        "premise: the page starts out reporting no record")

    # The panes the shell mounts around Review; a bare ReviewApp has none,
    # and the round trip is the whole subject of this test.
    app.mountAnalyzePane(QWidget())
    app.mountDatasetsPane(QWidget())
    stack = app._central_pane_stack

    stack.setCurrentIndex(2)                      # → Datasets, to run the check
    path = Path(mini_dataset) / "pipeline_info.json"
    on_disk = json.loads(path.read_text())
    on_disk["run_check"] = _record_block(
        {w: _well() for w in sorted(app._app_state.dataset.well_paths)},
        source="validate", finished_at="2026-08-09T12:00:00Z")
    path.write_text(json.dumps(on_disk))
    stack.setCurrentIndex(0)                      # → back to Review, on Home

    meta = app._home_run_meta.text()
    assert "checked 2026-08-09T12:00:00Z" in meta, meta
    assert hc.next_step(app._ctx)["action"] != "validate", (
        "the page must stop offering the check the user just ran")
    assert app._home_validate_btn.isVisibleTo(app), "with a record, Health offers a re-check at any time"


# ── the rail, across a navigation ───────────────────────────────────────────
#
# These are the only tests in this file that measure geometry, so they are the
# only ones that need the window actually shown and its events pumped: an
# unshown ``ReviewApp`` has never laid anything out, and every height reads
# as a widget default.

_RAIL_W, _RAIL_H = 1600, 1000


def _laid_out(app, qapp):
    app.resize(_RAIL_W, _RAIL_H)
    app.show()
    for _ in range(15):
        qapp.processEvents()
    return app


def _goto(app, qapp, name: str) -> None:
    app._notebook.setCurrentByName(name)
    for _ in range(5):
        qapp.processEvents()


def test_leaving_home_and_coming_back_leaves_the_rail_links_alone(loaded_app, qapp):
    """The reported defect, in the sequence it was reported in.

    Home is the one page that shows no rail frame — its plate is on the page,
    so the rail's picker would be a second one. ``on_tab_change`` hides every
    frame before dispatching, so on Home the rail's nav was the only growable
    item left in a column stretched to the viewport, and its rows spread from
    33px to 81px.
    """
    app = _laid_out(loaded_app, qapp)
    nav = app._section_nav
    hint = nav.sizeHint().height()

    _goto(app, qapp, "Plotting")
    away = nav.height()
    _goto(app, qapp, "Home")

    assert away == hint, "premise: the nav sits at its hint on an ordinary page"
    assert nav.height() == hint, (
        f"back on Home the nav is {nav.height()}px against a hint of {hint}px — "
        "the links have spread to fill the rail")


def test_a_page_with_a_rail_body_still_gets_the_space(loaded_app, qapp):
    """The other half: the trailing spacer must not compete with the frame it
    was added to sit beside. Plotting's rail body owns the slack.

    Measured as *who absorbs a change in height*, not as a comparison against
    another widget. This asserted ``frame.height() > nav.height()`` for as long
    as the nav was the shorter of the two, which made it a proxy for the real
    contract rather than the contract itself — and the proxy expired: the nav
    grew with the sections on it (339px at its hint here), the fixture's window
    did not, and the frame's share fell below it while still taking every
    available pixel. The comparison then failed on a layout that was behaving
    exactly as this test's own docstring requires.

    Growing the window is the direct question. The stretch-0 items — the dataset
    button, the nav, the separator, the plate slot — keep their heights, the
    trailing ``addStretch(0)`` keeps taking nothing, and the stretch-1 frame
    takes the difference. That holds through any change to how tall the nav's
    list of sections happens to be — but only while the column *fits* its
    viewport. The rail is a scroll area: once the stretch-0 items plus the
    frame's own minimum exceed the viewport, the column is laid out at its
    minimum and scrolls, and there is no slack for anyone to take. Plotting
    opens on Heat Map, whose layout configurator sits in the main frame (about
    490px at its minimum), and in the 1000px window the column needs ~1,230px.
    So the window is first grown until the column fits, and that is asserted
    as a premise: a column that overflows is reported as overflowing, not
    misreported as a spacer stealing the slack.
    """
    app = _laid_out(loaded_app, qapp)
    _goto(app, qapp, "Plotting")
    frame = app._sidebar_main_frame
    nav = app._section_nav
    plate = app._sidebar_plate_slot
    column = frame.parentWidget()
    viewport = column.parentWidget()

    scroll = viewport.parentWidget()

    # A margin past the bare shortfall: the plate's minimum depends on the
    # column's width, which the vertical scroll bar takes from, so a window
    # grown by exactly the shortfall can flap between fitting and not.
    shortfall = column.minimumSizeHint().height() - viewport.height()
    if shortfall > 0:
        app.resize(_RAIL_W, app.height() + shortfall + 100)
        for _ in range(15):
            qapp.processEvents()
    assert not scroll.verticalScrollBar().isVisible() and \
        column.height() == viewport.height(), (
            f"premise: the rail column (minimum {column.minimumSizeHint().height()}px) "
            f"should fit its {viewport.height()}px viewport before the window grows; "
            f"an overflowing column scrolls and has no slack to give the frame")

    assert frame.isVisible()
    before = frame.height()
    nav_before, plate_before = nav.height(), plate.height()

    _GROWTH = 200
    app.resize(_RAIL_W, app.height() + _GROWTH)
    for _ in range(15):
        qapp.processEvents()

    assert frame.height() == before + _GROWTH, (
        f"the rail's per-page frame took {frame.height() - before}px of the "
        f"{_GROWTH}px the column gained — the trailing spacer, or another item "
        f"in the column, is competing with it for the slack")
    assert (nav.height(), plate.height()) == (nav_before, plate_before), (
        "the stretch-0 items above the frame should keep their own heights "
        "while the frame absorbs the change")


# ── before a dataset is open ────────────────────────────────────────────────

def test_home_shows_the_load_prompt_rather_than_an_unfilled_page(viewer_app):
    """Home is the page the app launches on, so this is the first screen."""
    from review.core.ui_helpers import NO_DATASET_TITLE

    stack = viewer_app._ctx.widgets.get_or_none("_home_empty_stack")
    assert stack is not None, "premise: Home's body is wrapped"
    assert stack.currentIndex() == 0, "an unfilled Home is showing instead"
    placeholder = stack._empty_placeholder
    assert placeholder._text.text() == NO_DATASET_TITLE
    assert placeholder._action.text() == "Open a dataset"


def test_the_page_comes_back_once_a_dataset_is_open(loaded_app):
    stack = loaded_app._ctx.widgets.get_or_none("_home_empty_stack")
    assert stack is not None
    assert stack.currentIndex() == 1, "the placeholder is still covering Home"


def test_the_record_survives_a_round_trip_through_the_sidecar(loaded_app, tmp_path):
    """What the page reads is what the pipeline writes — same shape, no
    adapter in between."""
    from pipeline.completeness import HEALTH_STATES

    _write_run_check(loaded_app, {"A01": _well()})
    block = loaded_app._app_state.dataset.pipeline_info["run_check"]
    reloaded = json.loads(json.dumps(block))
    assert reloaded == block
    assert all(w["health"] in HEALTH_STATES for w in reloaded["wells"].values())


# ── the page's tabs ─────────────────────────────────────────────────────────

def _subtabs(app):
    return app._ctx.runtime.home.subtabs


def _goto_subtab(app, qtbot, name: str) -> None:
    """Select one of Home's tabs. Distinct from ``_goto`` above, which moves
    between *pages* — shadowing that one silently sent its callers here."""
    sub = _subtabs(app)
    for i in range(sub.count()):
        if sub.tabText(i) == name:
            sub.setCurrentIndex(i)
            qtbot.wait(10)
            return
    raise AssertionError(f"no Home tab named {name!r}")


def test_the_page_opens_on_overview(loaded_app):
    """Overview leads because Home is the landing page and it reports rather
    than asks. The definition editors follow it, and QC Triage — a report on
    the run rather than a definition — closes the row."""
    sub = _subtabs(loaded_app)
    assert [sub.tabText(i) for i in range(sub.count())] == [
        "Overview", "Cell Gating", "Sample Map", "Ratios", "Pipeline Info",
        "QC Triage",
    ]
    assert sub.tabText(sub.currentIndex()) == "Overview"


def test_every_definition_tab_is_built_after_a_load(loaded_app):
    """The timing contract, and the reason the tabs are drained rather than
    built on first click.

    These editors' widgets are read after a load by persistence hydration, by
    the plot tabs' threshold quick-edit and by the Playground's context bar —
    none of which open a tab first. That was true when the definitions were a
    page of their own, drained by ``centre_view``; moving them onto the eagerly
    built landing page must not quietly make them lazy.
    """
    ctx = loaded_app._ctx
    assert ctx.runtime.home.built == {
        "Cell Gating": True, "Sample Map": True, "Ratios": True,
        "Pipeline Info": True, "QC Triage": True,
    }
    for key in ("_rep_list", "_lbl_grid", "_ratio_panel"):
        assert ctx.widgets.get_or_none(key) is not None, key
    assert ctx.runtime.cell_gating.fluor_gate_edits is not None
    assert callable(ctx.runtime.pipeline_info.refresh)


def test_home_shows_no_rail_body_on_any_tab(loaded_app, qtbot):
    """``activate_home``'s docstring has always said Home shows no rail frame,
    and the sample frame contradicted it: it carried the plate that composed a
    group. The frame is gone — Home declares no ``rail_sections`` — so no rail
    frame may be showing on any of Home's tabs."""
    ctx = loaded_app._ctx
    assert ctx.widgets.get_or_none("_sidebar_sample_frame") is None
    frames = [ctx.widgets.get(s.key) for s in ctx.features.rail_sections()]

    for name in ("Overview", "Cell Gating", "Sample Map", "Ratios",
                 "Pipeline Info"):
        _goto_subtab(loaded_app, qtbot, name)
        shown = [f.objectName() or repr(f) for f in frames
                 if f.isVisibleTo(loaded_app)]
        assert not shown, f"{name}: a rail body appeared"


def test_import_is_offered_only_where_it_means_something(loaded_app, qtbot):
    """Import merges a sample-definitions JSON. Beside the report it names
    nothing the user can see."""
    btn = loaded_app._ctx.widgets.get("_home_import_btn")

    _goto_subtab(loaded_app, qtbot, "Sample Map")
    assert btn.isVisibleTo(loaded_app)
    _goto_subtab(loaded_app, qtbot, "Overview")
    assert not btn.isVisibleTo(loaded_app)


def test_a_plate_drag_edits_the_group_only_from_the_groups_layer(loaded_app, qtbot):
    """Two failures in one test, because they are two halves of one rule.

    The plate must still commit from the Groups layer once a group exists — the
    plate goes passive in group mode unless a *well-editing* pane is on screen,
    and that predicate is page-level, so Home has to be named in it or the drag
    silently does nothing. And it must not commit from any other layer, where
    ``selectionDragFinished`` still fires on programmatic refresh ticks and
    would rewrite the group's composition unasked. The guard used to ask the
    Home sub-tab's title; the layers of one tab are what say it now, and the
    question is the same one.
    """
    from review.core.selection_controller import (
        _plate_passive_in_group_mode, sel_by_id,
    )
    from review.features.home.sample_map.controller import set_layer

    ctx = loaded_app._ctx
    wells = sorted(ctx.state.dataset.well_paths)
    assert len(wells) >= 3, "premise: the fixture has wells to drag across"
    ctx.state.selection.selections.append(
        {"id": "g1", "name": "G1", "wells": [wells[0]]})
    plate = ctx.widgets.get("_rep_map_plate")

    _goto_subtab(loaded_app, qtbot, "Sample Map")
    set_layer(ctx, "Replicates")
    # Entering the tab deselects whatever was active, so a plate click has no
    # consequence until the user picks a group — the order a real edit follows.
    assert ctx.state.selection.current_selection_id is None
    ctx.state.selection.current_selection_id = "g1"

    assert not _plate_passive_in_group_mode(ctx), (
        "the plate went passive on the Groups layer, so a drag would be dropped")
    plate.setSelectedWellIds(wells[:2])
    plate.selectionDragFinished.emit()
    qtbot.wait(10)
    assert sel_by_id(ctx, "g1").get("wells") == wells[:2]

    set_layer(ctx, "Well Labels")
    ctx.state.selection.current_selection_id = "g1"
    plate.setSelectedWellIds(wells[1:3])
    plate.selectionDragFinished.emit()
    qtbot.wait(10)
    assert sel_by_id(ctx, "g1").get("wells") == wells[:2], (
        "a drag from a layer other than Groups rewrote the group")


def test_one_plate_is_on_screen_on_every_home_tab(loaded_app, qtbot):
    """The whole point of the merge, asserted against the real application.

    Three sibling editors meant three plates, and on Variables two of them were
    on screen at once — the rail's, greyed, behind the tab's own live one. Home
    shows at most one now: Overview's report plate, or the current layer's, or
    none.

    **At most, not exactly.** The Variables layer hides its plate until a
    variable exists, and the fixture's dataset declares none — so a layer
    showing nothing is correct here, and a layer showing a *different* layer's
    plate is the failure. A variable is defined below to check the plate does
    appear once there is something to draw, or "at most one" would be satisfied
    by a tab that never draws anything.
    """
    from review.features.home.sample_map.controller import (
        LAYER_PLATES, LAYERS, set_layer,
    )

    ctx = loaded_app._ctx
    every_plate = ("_home_plate", *LAYER_PLATES.values())

    def _visible():
        return [k for k in every_plate
                if (w := ctx.widgets.get_or_none(k)) is not None
                and w.isVisibleTo(loaded_app)]

    _goto_subtab(loaded_app, qtbot, "Overview")
    assert _visible() == ["_home_plate"]

    _goto_subtab(loaded_app, qtbot, "Sample Map")
    for layer in LAYERS:
        set_layer(ctx, layer)
        qtbot.wait(10)
        assert _visible() in ([LAYER_PLATES[layer]], []), (
            f"{layer}: {_visible()} on screen")

    # And with something to draw, the layer's own plate is up.
    from review.domain.sample_variables import new_variable
    ctx.state.selection.variables, _id = new_variable(
        ctx.state.selection.variables, "Dose")
    set_layer(ctx, "Variables")
    qtbot.wait(10)
    assert _visible() == [LAYER_PLATES["Variables"]]

    for name in ("Cell Gating", "Ratios", "Pipeline Info"):
        _goto_subtab(loaded_app, qtbot, name)
        assert _visible() == [], f"{name}: a plate is on screen with nothing to say"


def test_import_is_offered_on_the_layers_it_writes(loaded_app, qtbot):
    """**Import** merges a sample-definitions JSON — replicate selections and
    well labels — so it means something on two of the three layers and nothing
    on the third.

    That was a per-*tab* rule while Variables was a tab of its own, decided by
    an ``owns_plate`` descriptor field: the rail's plate coloured by group
    membership sat behind the tab's own coloured by variable value, and the
    button came off with the frame. The merge makes it a per-**layer** rule, and
    a finer one — Variables is now a layer of the very tab whose other two
    layers are what Import writes, so the tab cannot answer for it.
    """
    from review.features.home.sample_map.controller import set_layer

    ctx = loaded_app._ctx
    button = ctx.widgets.get("_home_import_btn")

    _goto_subtab(loaded_app, qtbot, "Sample Map")
    for layer in ("Replicates", "Well Labels"):
        set_layer(ctx, layer)
        qtbot.wait(10)
        assert button.isVisibleTo(loaded_app), layer

    set_layer(ctx, "Variables")
    qtbot.wait(10)
    assert not button.isVisibleTo(loaded_app), (
        "Import merges replicate selections, which is not what a button called "
        "Import means on a page of variables")


def test_a_greyed_plate_actually_looks_greyed(qtbot):
    """``setEnabled(False)`` on this widget used to be a no-op on screen.

    Nothing in ``WellPlateSelector`` consulted ``isEnabled()``, so the plate
    rendered pixel-identically in both states and greying it said nothing. Every
    signal it carries is a colour, so it drains them behind a scrim rather than
    keeping a disabled twin of each fill.
    """
    from widgets.well_plate_selector import WellPlateSelector

    def shot(enabled):
        plate = WellPlateSelector()
        qtbot.addWidget(plate)
        plate.setEnabledWells([f"{r}{c:02d}" for r in "ABCDEFGH" for c in range(1, 13)])
        plate.setSelectedWellIds(["A01", "B02"])
        plate.resize(330, 240)
        plate.setEnabled(enabled)
        return plate.grab().toImage()

    live, greyed = shot(True), shot(False)
    differing = sum(
        1 for x in range(0, live.width(), 3) for y in range(0, live.height(), 3)
        if live.pixelColor(x, y) != greyed.pixelColor(x, y)
    )
    assert differing > 100, (
        f"only {differing} sampled pixels differ — a greyed plate reads as live")


def test_the_help_drawer_lands_on_the_current_tab_not_the_top_of_the_chapter(
        loaded_app, qtbot):
    """``current_centre_tab`` deliberately does not descend into Home, so every
    tab here resolves to the leaf ``"Home"``. Left at that, opening the help
    drawer from Ratios scrolled to the top of the Home chapter -- the same place
    it lands from Overview, and indistinguishable from the scroll having failed.

    ``_review_help_section`` ignores ``self``; it reads the ctx off the review
    pane it is handed, so the loaded app stands in for it directly.
    """
    import allwell
    from ui import help_topics

    resolve = allwell.AllWellApp._review_help_section

    for tab, heading in (("Ratios", "Ratios"),
                         ("Pipeline Info", "Pipeline Info"),
                         ("Cell Gating", "Cell Gating")):
        _goto_subtab(loaded_app, qtbot, tab)
        assert resolve(None, loaded_app) == heading, tab

    # **Sample Map resolves to its current layer, not to the tab.** Each of the
    # three has a heading of its own under the tab's, so landing on the tab
    # would put the reader above the paragraph describing what is in front of
    # them — and it would leave the three layer entries in ``SECTION_BY_PAGE``
    # with no reader at all. Asserted per layer rather than once, because a
    # version that answered "Replicates" for every layer passes a single check.
    from review.features.home.sample_map.controller import LAYERS, set_layer

    _goto_subtab(loaded_app, qtbot, "Sample Map")
    for layer in LAYERS:
        set_layer(loaded_app._ctx, layer)
        assert resolve(None, loaded_app) == layer, layer

    # Overview is the report page, not a sub-leaf. It has no heading of its own
    # and correctly falls through to the Home chapter.
    _goto_subtab(loaded_app, qtbot, "Overview")
    assert resolve(None, loaded_app) == help_topics.SECTION_BY_PAGE["Home"]


# ── the recent-datasets card, on a page built for real ──────────────────────

def test_the_recents_card_opens_the_dataset_it_names(loaded_app, tmp_path,
                                                     monkeypatch, qtbot):
    """The one thing only a real app can show: that the card is built, painted
    from the store, and wired to the load path.

    Everything else about this list — capping, dedupe, what a missing folder
    does, what reaches ``_load_path`` — is asserted without an application in
    ``test_recent_datasets.py`` and ``test_home_empty_state.py``. This is the
    seam those cannot see: that ``_build_recents`` ran, that ``refresh_home``
    reached ``_paint_recents``, and that a button on the real page carries the
    handler. A control that is offered and does nothing is the failure this
    file exists for.
    """
    from review.core.recent_datasets import record_open
    from review.features.home.controller import refresh_home

    other = tmp_path / "another_plate"
    other.mkdir()

    class _Settings:
        def __init__(self):
            self._d = {}

        def value(self, key, default=None):
            return self._d.get(key, default)

        def setValue(self, key, value):  # noqa: N802 - Qt's spelling
            self._d[key] = value

    settings = _Settings()
    record_open(settings, str(other), "another_plate", 1.0)
    # Patched at the module the app actually reads, not onto the app object.
    # ``raising=False`` on a real ``ReviewApp`` is what hid this feature
    # being dead: it created a ``_qsettings`` the class does not have and then
    # verified the card against it. ``tests/test_no_invented_app_attributes.py``
    # now fails on that shape.
    from core import app_settings as app_settings_module
    monkeypatch.setattr(app_settings_module, "app_settings", lambda: settings)

    opened = []
    assert hasattr(loaded_app, "_load_path"), (
        "the app has no _load_path, so patching one here would test a route "
        "that does not exist"
    )
    monkeypatch.setattr(loaded_app, "_load_path", opened.append)

    ctx = loaded_app._ctx
    refresh_home(ctx)

    card = ctx.widgets.get("_home_recents_card")
    host = ctx.widgets.get("_home_recents")
    assert card is not None and host is not None, "the card was never built"
    assert card.isVisible() or card.isVisibleTo(card.parent()), (
        "the card is hidden although there is a dataset to offer"
    )
    assert host.layout().count() == 1, (
        f"{host.layout().count()} rows for one remembered dataset"
    )

    # ``row_entry`` and not ``itemAt(0).widget()``: a row that can be forgotten
    # is a container holding the open button, a slot and the ×, and a row that
    # cannot is the bare button. Asking the accessor is what keeps a caller from
    # driving the wrapper instead of the control.
    from widgets.removable_row import row_entry

    button = row_entry(host.layout().itemAt(0).widget())
    assert "another_plate" in button.text()
    button.click()
    # The open is deferred on a 50 ms timer (``recent_view.open_recent``). A
    # fixed 200 ms wait missed it when the test ran late in a busy process —
    # earlier apps' leftover timers and events ahead of it — so the test waits
    # for the open itself, and the assertion below still names the failure.
    import pytestqt.exceptions
    try:
        qtbot.waitUntil(lambda: bool(opened), timeout=5000)
    except pytestqt.exceptions.TimeoutError:
        pass
    assert opened == [other], (
        "clicking the row did not reach _load_path, so the card is a picture "
        "of a shortcut rather than a shortcut"
    )



def test_no_sample_map_layer_starts_at_the_pane_edge(loaded_app):
    """Every layer's content is inset from the left edge of the page.

    The rail sits hard against the pane's left edge and the collapse toggle
    floats over that boundary, overhanging the centre pane by half its width —
    and by its whole width once the rail is collapsed, when the toggle parks at
    x=0 (``core/app_shell_view.position_rail_toggle``). Content flush at x=0
    sits underneath it.

    Each layer pays the inset somewhere different, because each has a different
    leftmost thing: Replicates on its outer layout, Variables on its editor
    column, Well Labels inside its grid card. Measuring the result rather than
    reading the three call sites is the point — Replicates shipped with none of
    it and looked exactly like a page that had one, and no test of any of the
    three builders could have caught that, because none of them is wrong on its
    own.

    Geometry, so a fourth layer is covered by existing rather than by being
    added to a list. Widgets that span the page — separators, wrapped hint
    labels — are skipped: those are rules and paragraphs, not the left margin a
    reader sees, and every layer has some.
    """
    from PySide6.QtCore import QPoint
    from PySide6.QtWidgets import QApplication, QWidget

    from ui import theme
    from review.features.home.controller import _subtabs
    from review.features.home.sample_map.controller import (
        LAYERS, STACK_KEY, set_layer,
    )

    app = loaded_app
    app.resize(1500, 950)
    app.show()
    try:
        sub = _subtabs(app._ctx)
        names = [sub.tabText(i) for i in range(sub.count())]
        assert "Sample Map" in names, names
        sub.setCurrentIndex(names.index("Sample Map"))
        QApplication.processEvents()

        stack = app._ctx.widgets.get_or_none(STACK_KEY)
        assert stack is not None, "the Sample Map layer stack was never built"

        measured: dict[str, tuple] = {}
        for layer in LAYERS:
            set_layer(app._ctx, layer)
            QApplication.processEvents()
            page = stack.currentWidget()
            assert page.width() > 100, (
                f"{layer}'s page was never laid out (w={page.width()}), so "
                "this measured nothing"
            )
            # ``type(w) is QWidget`` and not ``isinstance``: a bare QWidget is
            # where all three layers put their layouts, so counting those would
            # report x=0 for every layer however it is inset, and the test
            # would fail identically before and after the fix.
            leftmost = None
            for w in page.findChildren(object):
                if type(w) is QWidget or not hasattr(w, "isVisibleTo"):
                    continue
                if not hasattr(w, "mapTo") or not hasattr(w, "width"):
                    continue
                if not w.isVisibleTo(page) or w.width() <= 1:
                    continue
                x = w.mapTo(page, QPoint(0, 0)).x()
                if x + w.width() >= page.width() - 2:
                    continue            # spans the page: a rule or a paragraph
                if leftmost is None or x < leftmost[0]:
                    leftmost = (x, type(w).__name__, w.objectName())
            assert leftmost is not None, f"{layer} drew nothing measurable"
            measured[layer] = leftmost

        flush = {name: seen for name, seen in measured.items()
                 if seen[0] < theme.Spacing.sm}
        assert not flush, (
            "these Sample Map layers put content against the pane's left edge, "
            f"under the rail toggle: {flush} (the others: {measured})"
        )
    finally:
        app.hide()
