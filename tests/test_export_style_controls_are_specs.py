"""The Properties sidebar's ``PlotState`` controls are rendered from specs (``review/features/export/controls.py``),
driven through the real ``ExportStyleSidebar`` constructor (CLAUDE.md §7.8 rule 3).

The controls were a segment, a switch or a stepper each with its own handler, its own ``blockSignals`` re-seed
(``_resync_bar_geometry``, ``_resync_swarm_spacing``, a segment loop) and, for the two Statistics segments, an observer
on the runtime. They are state paths now, so each test does two things a hand-built control could pass half of:

* **the user's choice reaches the state**, asserted as the exact value the renderers read and with the redraw it must
  ask for — through the widget a user drives, so a control connected to nothing fails;
* **a state written elsewhere reaches the control** (a restored view, a dataset load, a plot card's flip), written
  *after* the panel was built to a value different from the one it was built with, so a control that reads its state
  once, at construction, fails.

Each docstring names the wrong implementation that would still pass the weaker assertion.
"""

from __future__ import annotations

import pytest

from tests.test_properties_follow_the_plot import _sidebar as _built_sidebar

pytestmark = pytest.mark.qt


def _build(qtbot, monkeypatch, attr: str):
    """The real panel for the figure *attr* names, its two redraw entry points recorded rather than stubbed away:
    ``"active"`` for ``_redraw_active_plot`` (the controls that restyle by redrawing the tab in view), ``"bound"`` for
    ``_redraw_bound_figure`` (the figure the panel is bound to). Recorded after the build, which patches both."""
    from review.features.export.properties_view import ExportStyleSidebar

    app, fig, sb = _built_sidebar(qtbot, monkeypatch, attr)
    calls: list[str] = []
    monkeypatch.setattr(ExportStyleSidebar, "_redraw_active_plot",
                        lambda self: calls.append("active"), raising=False)
    monkeypatch.setattr(ExportStyleSidebar, "_redraw_bound_figure",
                        lambda self: calls.append("bound") or True, raising=False)
    return app, fig, sb, calls


def _w(sb, spec_id: str):
    return sb._binder.widget(spec_id)


# ── every spec is built through the builder ──────────────────────────────────

def test_every_spec_the_figure_offers_is_a_bound_control(qtbot, monkeypatch):
    """A spec is on a panel as a widget the binder holds, not as a hand-built one beside it: ``bound_of`` answers for
    each, and the widget carries its spec's id. The Bar figure is offered everything but Show gates, which is the
    per-cell scatter's; the scatter is offered that one."""
    from review.features.export.controls import BY_ID
    from ui.controls.binding import bound_of

    _a, _f, bar, _c = _build(qtbot, monkeypatch, "_bar_fig")
    ids = {b.spec.id for b in bar._binder.controls()}
    # Not offered on the Bar figure: the per-cell scatter's gates, gate names, density and log pair, and the heat map's
    # colour scale limits and cell value format.
    assert ids == set(BY_ID) - {"show_gates", "gate_names", "scatter_density", "scatter_x_log", "scatter_y_log",
                                "c_lim_min", "c_lim_max", "heatmap_value_format"}
    for bound in bar._binder.controls():
        assert bound_of(bound.widget) is bound and bound.widget.property("specId") == bound.spec.id
    _a, _f, scatter, _c = _build(qtbot, monkeypatch, "_scatter_fig")
    assert "show_gates" in {b.spec.id for b in scatter._binder.controls()}


# ── a segmented control: Colours ─────────────────────────────────────────────

@pytest.mark.parametrize("attr, field, others", [
    ("_bar_fig", "bar_color_mode", ("line_color_mode", "response_color_mode")),
    ("_line_fig", "line_color_mode", ("bar_color_mode", "response_color_mode")),
    ("_response_fig", "response_color_mode", ("bar_color_mode", "line_color_mode")),
])
def test_the_colour_segment_writes_its_own_tabs_field(qtbot, monkeypatch, attr, field, others):
    """Its own field and no other's — a handler writing ``bar_color_mode`` from the Line tab would grey the Bar tab and
    leave the traces coloured — and it asks for a redraw of the bound figure, the only way the colour reaches the
    screen."""
    app, _f, sb, calls = _build(qtbot, monkeypatch, attr)
    plot = app._app_state.plot
    before = {name: getattr(plot, name) for name in others}
    _w(sb, "colour_mode").setCurrentByData("grey")
    assert getattr(plot, field) == "grey"
    assert {name: getattr(plot, name) for name in others} == before
    assert calls == ["bound"]


def test_a_colour_mode_set_elsewhere_is_the_one_the_segment_and_its_summary_show(qtbot, monkeypatch):
    """A restored view writes the field behind the cached panel's back. A segment read once at construction keeps
    showing Plate over grey bars — and the click that would correct it emits nothing."""
    app, _f, sb, calls = _build(qtbot, monkeypatch, "_bar_fig")
    seg = _w(sb, "colour_mode")
    seg.setCurrentByData("grey")
    assert sb._color_seg_preview.text() == "Grey"
    app._app_state.plot.bar_color_mode = "plate"
    sb._resync_plot_state_segments()
    assert seg.currentData() == "plate" and sb._color_seg_preview.text() == "Plate"
    assert calls == ["bound"], "catching up with the state is not an edit: no second redraw"
    seg.setCurrentByData("grey")
    assert app._app_state.plot.bar_color_mode == "grey"


def test_the_response_segment_offers_series_not_plate(qtbot, monkeypatch):
    """The label belongs to the tab: a response curve is a series pooled over wells, so it has no plate colour."""
    _a, _f, sb, _c = _build(qtbot, monkeypatch, "_response_fig")
    seg = _w(sb, "colour_mode")
    assert [seg.segmentText(i) for i in range(seg.count())] == ["Series", "Grey"]
    assert sb._binder.bound("colour_mode").label.text() == "Curve colours"


# ── the Statistics segments, and the app's own flags ─────────────────────────

def test_choosing_an_error_bar_kind_stores_it_and_turns_use_sem_through_the_app(qtbot, monkeypatch):
    """SD from SEM stores the kind *and* flips ``use_sem`` through the app's own toggle (which the plot cards share);
    each differs from the start, so a segment connected to only one of them fails."""
    app, _f, sb, calls = _build(qtbot, monkeypatch, "_bar_fig")
    plot = app._app_state.plot
    plot.bar_err_kind, plot.use_sem = "sem", True
    sb._binder.refresh()
    flips: list[bool] = []

    def toggle():
        flips.append(True)
        plot.use_sem = not plot.use_sem

    app._toggle_sem = toggle
    _w(sb, "err_kind").setCurrentByData("sd")
    assert plot.bar_err_kind == "sd" and plot.use_sem is False and flips == [True]
    assert calls == ["active"]
    assert sb._stats_preview.text() == "SD · Replicates"


def test_an_error_kind_written_elsewhere_is_the_one_the_segment_shows(qtbot, monkeypatch):
    app, _f, sb, _c = _build(qtbot, monkeypatch, "_bar_fig")
    app._app_state.plot.bar_err_kind = "ci95"
    sb._resync_plot_state_segments()
    assert _w(sb, "err_kind").currentData() == "ci95"
    assert sb._stats_preview.text() == "CI95 · Replicates"


def test_a_sem_sd_flip_from_a_plot_card_moves_the_segment_and_the_state_the_renderer_reads(qtbot, monkeypatch):
    """The runtime's observers reach the segment. A segment that moved and left ``bar_err_kind`` behind drew 95% CI
    from SD under a label that read SD; one that never heard of the flip kept the old kind."""
    app, _f, sb, calls = _build(qtbot, monkeypatch, "_bar_fig")
    plot = app._app_state.plot
    plot.bar_err_kind, plot.use_sem = "sem", True
    sb._binder.refresh()
    plot.use_sem = False
    for observer in app._ctx.runtime.sem.observers:
        observer(False)
    assert plot.bar_err_kind == "sd" and _w(sb, "err_kind").currentData() == "sd"
    assert calls == [], "the card that flipped it redraws; a second redraw would double every toggle"


def test_a_sem_sd_flip_does_not_switch_error_bars_back_on(qtbot, monkeypatch):
    """"None" is a choice about whether to draw error bars at all, not about which one; a flip made from a plot card
    must leave it. (This was a grep for the guard's own text in the module; it is the behaviour now.)"""
    app, _f, sb, _c = _build(qtbot, monkeypatch, "_bar_fig")
    plot = app._app_state.plot
    plot.bar_err_kind = "none"
    sb._binder.refresh()
    assert _w(sb, "err_kind").currentData() == "none"
    plot.use_sem = not plot.use_sem
    for observer in app._ctx.runtime.sem.observers:
        observer(bool(plot.use_sem))
    assert plot.bar_err_kind == "none" and _w(sb, "err_kind").currentData() == "none"


def test_a_figure_that_reads_use_sem_alone_is_offered_sem_and_sd_and_follows_it(qtbot, monkeypatch):
    app, _f, sb, _c = _build(qtbot, monkeypatch, "_line_fig")
    seg = _w(sb, "err_kind")
    assert [seg.segmentText(i) for i in range(seg.count())] == ["SEM", "SD"]
    app._app_state.plot.bar_err_kind = "ci95"          # what the bar plot may have left in the shared state
    app._app_state.plot.use_sem = False
    sb._binder.refresh()
    assert seg.currentData() == "sd", "this figure draws SD whatever the stored kind says"


def test_across_asks_the_app_to_flip_and_follows_its_flag(qtbot, monkeypatch):
    app, _f, sb, _c = _build(qtbot, monkeypatch, "_bar_fig")
    fov = {"on": False}
    flips: list[bool] = []

    def flip():
        flips.append(True)
        fov["on"] = not fov["on"]

    app._use_fov_spread_active = lambda: fov["on"]
    app._toggle_fov_replicates = flip
    sb._binder.refresh()
    _w(sb, "across").setCurrentByData("fov")
    assert fov["on"] is True and flips == [True]
    assert sb._stats_preview.text().endswith("· FOV")
    # The per-FOV switch on a plot card flips it: the segment follows.
    fov["on"] = False
    for observer in app._ctx.runtime.fov.observers:
        observer(False)
    assert _w(sb, "across").currentData() == "rep" and sb._stats_preview.text().endswith("· Replicates")


def test_show_writes_the_bar_show_mode_and_follows_a_restore(qtbot, monkeypatch):
    app, _f, sb, calls = _build(qtbot, monkeypatch, "_bar_fig")
    plot = app._app_state.plot
    seg = _w(sb, "show_mode")
    assert sb._show_seg is seg and seg.currentData() == "mean_spread"
    seg.setCurrentByData("all_pts")
    assert plot.bar_show_mode == "all_pts" and calls == ["active"]
    plot.bar_show_mode = "mean"
    sb._resync_plot_state_segments()
    assert seg.currentData() == "mean"


def test_the_bar_only_show_segment_is_not_built_elsewhere(qtbot, monkeypatch):
    _a, _f, line, _c = _build(qtbot, monkeypatch, "_line_fig")
    assert getattr(line, "_show_seg", None) is None
    assert "show_mode" not in {b.spec.id for b in line._binder.controls()}


# ── switches and steppers: Bars and Beeswarm ─────────────────────────────────

def test_the_bar_width_switch_and_stepper_write_the_width_the_plot_draws(qtbot, monkeypatch):
    """Auto is ``0.0``; off writes the number the stepper shows (0.6 at first), and the stepper writes only while Auto
    is off. Each step redraws once."""
    app, _f, sb, calls = _build(qtbot, monkeypatch, "_bar_fig")
    plot = app._app_state.plot
    auto, width = sb._bars_auto_tog, sb._bars_width_step
    assert auto.isChecked() and not width.isEnabled() and width.value() == 0.6
    width.setValue(0.3)
    assert plot.bar_width == 0.0 and calls == [], "a stepper moved under Auto writes nothing"
    auto.setChecked(False)
    assert plot.bar_width == pytest.approx(0.3) and width.isEnabled()
    width.setValue(0.4)
    assert plot.bar_width == pytest.approx(0.4)
    auto.setChecked(True)
    assert plot.bar_width == 0.0 and calls == ["active"] * 3


def test_switching_auto_off_writes_the_width_last_shown_not_a_constant(qtbot, monkeypatch):
    """The stepper is greyed while Auto is on and still shows the width it will use. A switch writing 0.6 every time
    passes the first test and not this one."""
    app, _f, sb, _c = _build(qtbot, monkeypatch, "_bar_fig")
    sb._bars_auto_tog.setChecked(False)
    sb._bars_width_step.setValue(0.4)
    sb._bars_auto_tog.setChecked(True)
    assert sb._bars_width_step.value() == pytest.approx(0.4) and not sb._bars_width_step.isEnabled()
    sb._bars_auto_tog.setChecked(False)
    assert app._app_state.plot.bar_width == pytest.approx(0.4)


def test_a_greyed_stepper_says_why(qtbot, monkeypatch):
    from review.features.export.controls import AUTO_SPACING_REASON, AUTO_WIDTH_REASON
    from ui.controls.binding import REASON_PROPERTY

    _a, _f, sb, _c = _build(qtbot, monkeypatch, "_bar_fig")
    for stepper, reason in ((sb._bars_width_step, AUTO_WIDTH_REASON), (sb._swarm_spacing_step, AUTO_SPACING_REASON)):
        assert not stepper.isEnabled() and stepper.property(REASON_PROPERTY) == reason
        assert reason in stepper.toolTip()
    sb._bars_auto_tog.setChecked(False)
    assert sb._bars_width_step.isEnabled() and sb._bars_width_step.property(REASON_PROPERTY) == ""
    assert AUTO_WIDTH_REASON not in sb._bars_width_step.toolTip()


def test_the_bar_geometry_set_elsewhere_is_what_a_reopened_panel_shows(qtbot, monkeypatch):
    app, _f, sb, calls = _build(qtbot, monkeypatch, "_bar_fig")
    plot = app._app_state.plot
    plot.bar_width, plot.bar_group_spacing = 0.35, 0.1
    sb._resync_plot_state_segments()
    assert not sb._bars_auto_tog.isChecked() and sb._bars_width_step.isEnabled()
    assert sb._bars_width_step.value() == pytest.approx(0.35) and sb._bars_spacing_step.value() == pytest.approx(0.1)
    assert calls == []
    plot.bar_width = 0.0
    sb._resync_plot_state_segments()
    assert sb._bars_auto_tog.isChecked() and sb._bars_width_step.value() == pytest.approx(0.6)


def test_the_group_spacing_stepper_writes_its_field_alone(qtbot, monkeypatch):
    app, _f, sb, calls = _build(qtbot, monkeypatch, "_bar_fig")
    sb._bars_spacing_step.setValue(0.5)
    assert app._app_state.plot.bar_group_spacing == pytest.approx(0.5)
    assert app._app_state.plot.bar_width == 0.0 and calls == ["active"]


def test_the_beeswarm_spacing_writes_a_multiple_and_follows_a_restore(qtbot, monkeypatch):
    app, _f, sb, calls = _build(qtbot, monkeypatch, "_bar_fig")
    plot = app._app_state.plot
    sb._swarm_auto_tog.setChecked(False)
    assert plot.swarm_spacing == 1.0
    sb._swarm_spacing_step.setValue(0.4)
    assert plot.swarm_spacing == pytest.approx(0.4)
    sb._swarm_auto_tog.setChecked(True)
    assert plot.swarm_spacing == 0.0 and calls == ["active"] * 3
    plot.swarm_spacing = 2.5
    sb._resync_plot_state_segments()
    assert not sb._swarm_auto_tog.isChecked() and sb._swarm_spacing_step.value() == pytest.approx(2.5)


# ── switches and a text field: Overlays ──────────────────────────────────────

def test_the_overlay_switches_write_their_own_flag(qtbot, monkeypatch):
    app, _f, sb, calls = _build(qtbot, monkeypatch, "_bar_fig")
    plot = app._app_state.plot
    _w(sb, "threshold_line").setChecked(True)
    assert plot.show_threshold_line is True and plot.show_value_labels is False
    _w(sb, "value_labels").setChecked(True)
    assert plot.show_value_labels is True and calls == ["active", "active"]
    plot.show_threshold_line, plot.show_value_labels = False, False
    sb._binder.refresh()
    assert not _w(sb, "threshold_line").isChecked() and not _w(sb, "value_labels").isChecked()


def test_the_value_format_is_stored_stripped_and_redraws_only_while_labels_are_shown(qtbot, monkeypatch):
    app, _f, sb, calls = _build(qtbot, monkeypatch, "_bar_fig")
    plot = app._app_state.plot
    field = _w(sb, "value_format")
    field.setText("  %.1f ")
    field.editingFinished.emit()
    assert plot.value_label_format == "%.1f" and calls == [], "no labels are drawn, so nothing to redraw"
    plot.show_value_labels = True
    field.setText("%d")
    field.editingFinished.emit()
    assert plot.value_label_format == "%d" and calls == ["active"]
    plot.value_label_format = "%.3e"
    sb._binder.refresh()
    assert field.text() == "%.3e"


# ── steppers over a conversion: Time ─────────────────────────────────────────

def test_the_interval_is_shown_as_an_interval_and_stored_as_a_multiplier(qtbot, monkeypatch):
    """The plate is imaged every four hours and the stored multiplier is 1; typing 8 stores 2, not 8 — a stepper that
    wrote what was typed would pass a plate whose spacing is one hour."""
    app, _f, sb, calls = _build(qtbot, monkeypatch, "_bar_fig")
    plot = app._app_state.plot
    app._app_state.dataset.all_timepoints_cache = [0, 4, 8, 12]
    sb._resync_plot_state_segments()
    step = sb._time_scale_stepper
    assert step.value() == 4.0 and sb._store.time_summary() == "4h/tp"
    step.setValue(8.0)
    assert plot.time_scale == pytest.approx(2.0) and calls == ["active"]
    assert step.value() == 8.0 and sb._store.time_summary() == "8h/tp"
    # A dataset with another spacing: the row shows the new plate's, and writes nothing while it does.
    app._app_state.dataset.all_timepoints_cache = [0, 6, 12]
    plot.time_scale = 1.0
    sb._resync_plot_state_segments()
    assert step.value() == 6.0 and plot.time_scale == 1.0 and calls == ["active"]


def test_the_offset_writes_hours_and_follows_the_state(qtbot, monkeypatch):
    app, _f, sb, calls = _build(qtbot, monkeypatch, "_bar_fig")
    plot = app._app_state.plot
    offset = _w(sb, "time_shift")
    offset.setValue(-2.0)
    assert plot.time_offset == -2.0 and plot.time_scale == 1.0 and calls == ["active"]
    plot.time_offset = 3.0
    sb._resync_plot_state_segments()
    assert offset.value() == 3.0 and sb._store.time_summary() == "+3"


# ── a switch on typed state elsewhere: Show gates ────────────────────────────

def test_show_gates_hides_the_stored_gates_without_discarding_them(qtbot, monkeypatch):
    app, _f, sb, calls = _build(qtbot, monkeypatch, "_scatter_fig")
    scatter = app._app_state.scatter
    switch = _w(sb, "show_gates")
    assert switch.isChecked() and scatter.gates_hidden is False
    switch.setChecked(False)
    assert scatter.gates_hidden is True and calls == ["bound"]
    scatter.gates_hidden = False
    sb._resync_plot_state_segments()
    assert switch.isChecked()


# ── the footer's commands ────────────────────────────────────────────────────

@pytest.mark.parametrize("spec_id, text, method", [
    ("reset", "Reset", "_reset_defaults"), ("save_preset", "Save preset", "_save_preset"),
    ("export", "Export…", "_export"),
])
def test_each_footer_command_is_a_default_action_spec_that_reaches_its_method(
        qtbot, monkeypatch, spec_id, text, method):
    from review.features.export.properties_view import ExportStyleSidebar

    called: list[str] = []
    monkeypatch.setattr(ExportStyleSidebar, method, lambda self, _m=method: called.append(_m))
    _a, _f, sb, _c = _build(qtbot, monkeypatch, "_line_fig")
    button = _w(sb, spec_id)
    assert button.text() == text and button.property("variant") == "default"
    button.click()
    assert called == [method]


# ── the panel's facet gating and the binder agree ────────────────────────────

def test_a_row_withheld_by_a_view_comes_back_whole(qtbot, monkeypatch):
    """The Nanowells figure draws a beeswarm on its Distribution view alone. The panel hides the row; the binder hides
    each control in it for the same reason. Coming back, the panel shows the row and the binder must show the controls:
    a binder that hid them and was never asked again leaves an empty row."""
    from review.core.plot_style import mark_style_view

    app, fig, sb, _c = _build(qtbot, monkeypatch, "_nw_fig")
    auto, step = sb._swarm_auto_tog, sb._swarm_spacing_step
    assert not auto.isHidden() and not step.isHidden()
    mark_style_view(app._ctx, fig, "array")
    assert auto.isHidden() and step.isHidden() and auto.parentWidget().isHidden()
    mark_style_view(app._ctx, fig, "")
    assert not auto.isHidden() and not step.isHidden() and not auto.parentWidget().isHidden()


# ── the figure-style preferences: pref.<key> under the axis target ───────────

def _two_panel(qtbot, monkeypatch, attr: str = "_line_fig"):
    """The sidebar on a figure with two panels, so "Axis #" has a choice, re-gated as the app does."""
    from review.core.plot_style import regate_properties

    app, fig, sb, calls = _build(qtbot, monkeypatch, attr)
    fig.add_subplot(2, 1, 2)
    regate_properties(app._ctx, fig)
    return app, fig, sb, calls


def test_the_axis_target_is_a_choice_that_offers_the_panels_the_figure_has(qtbot, monkeypatch):
    """The picker is a spec: its options are the figure's panels and its row appears only when there is a choice."""
    _app, _fig, sb, _c = _build(qtbot, monkeypatch, "_line_fig")
    assert all(w.isHidden() for w in sb._axis_row), "one panel: no choice, no row"
    _app, _fig, sb, _c = _two_panel(qtbot, monkeypatch)
    cb = sb._axis_cb
    assert [cb.itemText(i) for i in range(cb.count())] == ["All", "1", "2"]
    assert not any(w.isHidden() for w in sb._axis_row)
    cb.setCurrentText("2")
    assert sb._current_axis == "2" and sb._prefs["axis_target"] == "2"
    assert sb._store.prefs.read("axis_target") == "2"


def test_a_font_size_edited_with_all_targeted_writes_the_baseline_and_the_all_bucket(qtbot, monkeypatch):
    """The exact value reaches ``prefs`` and the "All" bucket. A control writing only its widget's value, or only
    the bucket, leaves the style pass (which reads the flat key for "All") on the old size."""
    _a, _f, sb, _calls = _two_panel(qtbot, monkeypatch)
    _w(sb, "title_size").setValue(30)
    assert sb._prefs["title_size"] == 30 and sb._axis_buckets["All"]["title_size"] == 30
    assert sb._prefs["axis_label_size"] == 18, "only its own key"


def test_a_font_size_edited_with_one_axis_targeted_stays_in_that_axis_s_bucket(qtbot, monkeypatch):
    """The leak this rule exists for: a single-axis edit that also wrote the baseline would resize every panel.
    Another panel keeps showing the baseline, and an "All" edit afterwards drops the override."""
    _a, _f, sb, _c = _two_panel(qtbot, monkeypatch)
    _w(sb, "title_size").setValue(30)                         # the baseline, from "All"
    sb._axis_cb.setCurrentText("1")
    assert _w(sb, "title_size").value() == 30, "an axis with no override shows the baseline"
    _w(sb, "title_size").setValue(12)
    assert sb._prefs["title_size"] == 30, "the baseline must not move"
    assert sb._axis_buckets["1"]["title_size"] == 12
    sb._axis_cb.setCurrentText("2")
    assert _w(sb, "title_size").value() == 30
    sb._axis_cb.setCurrentText("1")
    assert _w(sb, "title_size").value() == 12
    sb._axis_cb.setCurrentText("All")
    _w(sb, "title_size").setValue(25)
    assert sb._prefs["title_size"] == 25 and "title_size" not in sb._axis_buckets["1"], (
        "an All edit resets every panel to the new baseline")


def test_the_tick_switches_and_choice_route_like_the_sizes(qtbot, monkeypatch):
    _a, _f, sb, _c = _two_panel(qtbot, monkeypatch)
    _w(sb, "tick_minor").setChecked(True)
    assert sb._prefs["tick_minor"] is True
    sb._axis_cb.setCurrentText("2")
    _w(sb, "tick_direction").setCurrentIndex(1)               # "in"
    assert sb._axis_buckets["2"]["tick_direction"] == "in" and sb._prefs["tick_direction"] == "out"
    sb._axis_cb.setCurrentText("All")
    assert _w(sb, "tick_direction").currentData() == "out"


def test_a_preference_written_elsewhere_is_shown_for_the_targeted_axis(qtbot, monkeypatch):
    """A dataset load rewrites the figure's preferences behind the cached panel: after the re-seed the control shows
    them, for the axis the panel is on. A control read once at build shows the old size."""
    _a, _f, sb, _c = _two_panel(qtbot, monkeypatch)
    sb._prefs["title_size"] = 41
    sb._axis_buckets["All"]["title_size"] = 41
    sb._resync_pref_fields()
    assert _w(sb, "title_size").value() == 41


def _summary(sb, title: str) -> str:
    """The one-glance text a folded section shows (the help-role label set as its value widget)."""
    from PySide6.QtWidgets import QLabel
    from widgets.collapsible_section import CollapsibleSection

    for sec in sb.findChildren(CollapsibleSection):
        if sec.titleText() == title:
            for label in sec.findChildren(QLabel):
                if label.property("textRole") == "help" and not label.property("textTone") and not label.wordWrap():
                    return label.text()
    return ""


def test_the_legend_controls_write_their_own_keys_and_the_summary_follows(qtbot, monkeypatch):
    """A switch, a stepper and a choice, each writing one key with the exact value. The summary is read off the
    switch's state, so one that was set once at build keeps saying On."""
    _a, _f, sb, _c = _build(qtbot, monkeypatch, "_line_fig")
    assert _summary(sb, "Legend") == "On"
    _w(sb, "legend_show").setChecked(False)
    assert sb._prefs["legend_show"] is False and _summary(sb, "Legend") == "Off"
    _w(sb, "legend_font_size").setValue(17)
    assert sb._prefs["legend_font_size"] == 17
    _w(sb, "legend_loc").setCurrentIndex(2)
    assert sb._prefs["legend_loc"] == "upper left" and sb._prefs["legend_show"] is False
    sb._prefs["legend_loc"] = "lower right"
    sb._resync_pref_fields()
    assert _w(sb, "legend_loc").currentData() == "lower right"


def test_the_grid_controls_write_their_keys_and_the_summary_follows(qtbot, monkeypatch):
    """The opacity is a stepper (the exact fraction), the style a choice whose data is the matplotlib token."""
    _a, _f, sb, _c = _build(qtbot, monkeypatch, "_line_fig")
    assert _summary(sb, "Grid") == "On"
    _w(sb, "grid_alpha").setValue(0.35)
    assert sb._prefs["grid_alpha"] == pytest.approx(0.35)
    _w(sb, "grid_style").setCurrentIndex(2)
    assert sb._prefs["grid_style"] == ":" and sb._prefs["grid_alpha"] == pytest.approx(0.35)
    _w(sb, "grid_show").setChecked(False)
    assert sb._prefs["grid_show"] is False and _summary(sb, "Grid") == "Off"


def test_a_line_style_choice_writes_the_token_not_the_label(qtbot, monkeypatch):
    """"Dashed (––)" is what a reader sees and "--" is what matplotlib takes; a choice writing its text stores a style
    that draws nothing. The marker size and width steppers write their own keys."""
    _a, _f, sb, _c = _build(qtbot, monkeypatch, "_line_fig")
    choice = _w(sb, "line_style")
    assert [choice.itemText(i) for i in range(choice.count())][:2] == ["Solid (—)", "Dashed (––)"]
    choice.setCurrentIndex(1)
    assert sb._prefs["line_style"] == "--"
    _w(sb, "line_width").setValue(2.5)
    _w(sb, "marker_size").setValue(7.5)
    assert sb._prefs["line_width"] == pytest.approx(2.5) and sb._prefs["marker_size"] == pytest.approx(7.5)
    assert sb._prefs["marker_edge_width"] == 0.8
    sb._prefs["line_style"] = ":"
    sb._resync_pref_fields()
    assert choice.currentData() == ":"


def test_a_limit_typed_with_all_targeted_reaches_the_flat_key_and_the_all_bucket(qtbot, monkeypatch):
    """The exact text, committed as a user commits it (Enter). A field that kept its text in the widget alone leaves the
    style pass, which reads the key, on the old limit."""
    _a, _f, sb, _c = _two_panel(qtbot, monkeypatch)
    field = _w(sb, "y_lim_max")
    field.setText("4.5")
    field.editingFinished.emit()
    assert sb._prefs["y_lim_max"] == "4.5" and sb._axis_buckets["All"]["y_lim_max"] == "4.5"
    assert sb._prefs["y_lim_min"] == "" and _w(sb, "x_lim_max").text() == ""


def test_a_limit_typed_for_one_axis_is_that_axis_s_and_the_others_show_none(qtbot, monkeypatch):
    """The limit is in the bucket of the targeted axis (and the flat key, which the style pass applies to a targeted
    axis). A panel with no limit of its own shows none — not the one typed for its neighbour."""
    _a, _f, sb, _c = _two_panel(qtbot, monkeypatch)
    sb._axis_cb.setCurrentText("1")
    field = _w(sb, "y_lim_min")
    field.setText("0.5")
    field.editingFinished.emit()
    assert sb._axis_buckets["1"]["y_lim_min"] == "0.5" and "All" not in sb._axis_buckets or (
        sb._axis_buckets["All"].get("y_lim_min") in ("", None))
    sb._axis_cb.setCurrentText("2")
    assert field.text() == ""
    sb._axis_cb.setCurrentText("1")
    assert field.text() == "0.5"


def test_the_log_switch_writes_its_key_and_redraws_the_figure(qtbot, monkeypatch):
    """A redraw, not only a restyle: a tab that pins its own log state overrules a restyle outright. The base combo
    that stays hand-built is read into the summary beside it."""
    _a, _f, sb, calls = _two_panel(qtbot, monkeypatch)
    _w(sb, "y_log").setChecked(True)
    assert sb._prefs["y_log"] is True and sb._axis_buckets["All"]["y_log"] is True
    assert "bound" in calls and _summary(sb, "Limits & scale") == "Y log"
    sb._log_axis_widgets["y"][2].setCurrentText("2")
    assert _summary(sb, "Limits & scale") == "Y log base 2"


def test_the_per_cell_scatter_s_log_switches_write_the_scatter_keys(qtbot, monkeypatch):
    """The scatter pins its log state to preferences of its own (default on); writing the shared key would turn a
    switch that reads ``scatter_x_log`` into one that does nothing."""
    _a, _f, sb, _c = _build(qtbot, monkeypatch, "_scatter_fig")
    assert _w(sb, "scatter_x_log").isChecked() and "x_log" not in {b.spec.id for b in sb._binder.controls()}
    _w(sb, "scatter_x_log").setChecked(False)
    assert sb._prefs["scatter_x_log"] is False and sb._prefs["x_log"] is False


def test_auto_scale_blanks_every_limit_field_and_every_bucket(qtbot, monkeypatch):
    _a, _f, sb, _c = _two_panel(qtbot, monkeypatch)
    sb._axis_cb.setCurrentText("2")
    field = _w(sb, "y_lim_max")
    field.setText("9")
    field.editingFinished.emit()
    sb._axis_cb.setCurrentText("All")
    _w(sb, "auto_scale").click()
    assert sb._axis_buckets["2"].get("y_lim_max", "") in ("", None) and sb._prefs["y_lim_max"] == ""
    sb._axis_cb.setCurrentText("2")
    assert field.text() == ""


def test_turning_one_layout_engine_on_writes_the_other_off_whatever_axis_is_targeted(qtbot, monkeypatch):
    """Both on drew Constrained, so Tight looked on and did nothing: the write of one is also the write of the other.
    The layout is the figure's, not an axis's, so it reaches the flat key and no bucket even with one panel targeted
    (a store routing every key through the bucket would file it under "2")."""
    _a, _f, sb, _c = _two_panel(qtbot, monkeypatch)
    sb._axis_cb.setCurrentText("2")
    _w(sb, "layout_constrained").setChecked(True)
    assert sb._prefs["layout_constrained"] is True
    _w(sb, "layout_tight").setChecked(True)
    assert sb._prefs["layout_tight"] is True and sb._prefs["layout_constrained"] is False
    assert not _w(sb, "layout_constrained").isChecked()
    assert "layout_tight" not in sb._axis_buckets["2"]


def test_phone_layout_greys_the_layout_switches_with_the_reason(qtbot, monkeypatch):
    from core import phone_layout
    from review.core.plot_style import regate_properties
    from review.features.export._pref_controls import PHONE_LAYOUT_REASON

    app, fig, sb, _c = _build(qtbot, monkeypatch, "_line_fig")
    assert all(t.isEnabled() for t in sb._layout_engine_toggles)
    monkeypatch.setattr(phone_layout, "is_on", lambda: True)
    regate_properties(app._ctx, fig)
    for toggle in sb._layout_engine_toggles:
        assert not toggle.isEnabled() and PHONE_LAYOUT_REASON in toggle.toolTip()
