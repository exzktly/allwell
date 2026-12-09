"""Every inspector page built with ``make_spec_panel`` is measured once its row is pressed (tracker row M7, CLAUDE.md §7.10 #1).

Such a page exists only after its row is pressed (``review.core.inspector_panels.make_spec_panel`` builds its content for the
inspector each time it opens and deletes it when it leaves), so the every-page tour, which measures a page as it opens, never
sees it. Each is opened here the way a user opens it, through the page's real builder on the minimal shell, at the desk and
at a phone's size, and the open page is given the measured checks of ``tests/_layout_checks.py``: the spec checks (every
label shown and whole, every value as the state's, every greyed control saying why) and the page tour's clipping and overflow
checks.

Name the wrong implementation that still passes: a case whose row did not open measures the page behind it and finds nothing,
so each case asserts the press opened a page and that the page holds spec-rendered controls (``specId``), and measures the
widget that holds the page, not the whole window. A check loosened to make a finding go away would fail
``tests/test_guards_bite.py``, which holds each check on a violation; a finding here is fixed in the page.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtWidgets import QAbstractButton, QApplication  # noqa: E402

from tests import _layout_checks as lc  # noqa: E402
from tests._screens import DESK, PHONE_SIDEWAYS, PHONE_UPRIGHT, FakeScreen, pump  # noqa: E402
from ui import theme  # noqa: E402
from tests.test_nanowell_subset_fits_a_phone import _Sheet  # noqa: E402

#: The checks run on an open page: the spec checks, and the page tour's clipping and overflow checks.
PAGE_CHECKS = (*lc.SPEC_CHECKS, lc.clipped_text, lc.clipped_scroll_content, lc.cut_off_controls, lc.off_window,
               lc.scroll_slivers, lc.double_carets, lc.labels_outside_controls)


def _row(ctx, text: str):
    """The band row whose panel opens a page and whose caption starts with *text*."""
    from review.core import inspector_panels
    from widgets.summary_button import summary_of

    found = [b for b in ctx.window.findChildren(QAbstractButton)
             if inspector_panels.panel_of(b) is not None and summary_of(b)[0].startswith(text)]
    assert found, f"no row {text!r} on the page"
    return found[0]


def _named(name: str):
    return lambda ctx: ctx.widgets.get(name)


def _distribution(qtbot, tmp_path):
    from domain.selections_format import make_selection
    from tests._minimal_shell import build_page
    from tests.fixtures.mini_dataset import build_mini_dataset

    ctx, _w, _f, _b = build_page(qtbot, "Distribution", build_mini_dataset(tmp_path / "mini"))
    wells = sorted(ctx.state.dataset.well_paths)[:2]
    ctx.state.selection.selections = [make_selection(name="Treated", wells=wells)]
    return ctx


def _scatter(mode):
    def build(qtbot, tmp_path):
        from tests._minimal_shell import build_page
        from tests.fixtures.mini_dataset import build_mini_dataset

        ctx, _w, _f, _b = build_page(qtbot, "Scatter Plot", build_mini_dataset(tmp_path / "mini"))
        ctx.state.selection.selected_wells = set(sorted(ctx.state.dataset.well_paths)[:2])
        ctx.runtime.scatter.set_mode(mode)
        return ctx
    return build


def _response(qtbot, tmp_path):
    from review.features.response import controller as rc
    from tests._spec_pages import _response_page

    ctx = _response_page(qtbot, tmp_path)
    # One state that offers every control, the walk's own (``tests/_spec_pages._response_views``).

    st = ctx.state.feature_slice("response")
    st.fit_model, st.series_variable_ids = "4pl", ["cl"]
    ctx.state.plot.fc_control_mode, ctx.state.plot.fc_vs_control_on = "single", False
    rc.redraw_response(ctx)
    return ctx


def _line(qtbot, tmp_path):
    from tests._minimal_shell import build_page
    from tests.fixtures.mini_dataset import build_mini_dataset

    ctx, _w, _f, _b = build_page(qtbot, "Line Graphs", build_mini_dataset(tmp_path / "mini"))
    ctx.state.selection.selected_wells = set(sorted(ctx.state.dataset.well_paths)[:2])
    return ctx


def _segmentation(qtbot, tmp_path):
    from tests._spec_pages import _shell_with

    return _shell_with("review.features.preview.panel_view.build_review_image_panel")(qtbot, tmp_path)


def _nanowells(qtbot, tmp_path):
    """The Nanowells page over a nanowell dataset, loaded, with two wells selected."""
    from tests.test_nanowell_page import _loaded, _page, _write_nanowell_dataset

    ctx = _page(qtbot, _write_nanowell_dataset(tmp_path))
    ctx.state.selection.selected_wells = {"A01", "B01"}
    _loaded(qtbot, ctx)
    return ctx


def _nanowells_with_variables(qtbot, tmp_path):
    """The Nanowells page on a plate that declares sample variables, so *Color & split* offers its choices."""
    from tests.test_nanowell_page import _loaded, _page, _write_nanowell_dataset
    from tests.test_nanowell_page_variables import WELLS, _vset

    counts = {w: {"t_c": [1, 2, 0, 1], "t_a": [2, 3, 1, i]} for i, w in enumerate(WELLS)}
    ctx = _page(qtbot, _write_nanowell_dataset(tmp_path, counts=counts))
    ctx.state.selection.selected_wells = set(WELLS)
    ctx.state.selection.variables = _vset()
    _loaded(qtbot, ctx)
    return ctx


def _image_table(qtbot, tmp_path):
    """The Image Table's style panel in the splitter the desk inspector docks beside (``_spec_pages._image_table_page``
    has none, so no page could open)."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QSplitter, QVBoxLayout, QWidget

    from review.features.image_browser.image_table.tab_view import _build_style_panel
    from tests._minimal_shell import minimal_shell

    ctx, window = minimal_shell(qtbot)
    window._ctx, window._app_state, window._features = ctx, ctx.state, ctx.features
    panel = QWidget()
    layout = QVBoxLayout(panel)
    split = QSplitter(Qt.Horizontal)
    split.addWidget(panel)
    window.setCentralWidget(split)
    window._h_pane = split
    _build_style_panel(ctx, panel, layout)
    # The Cell row is the action strip's, which the tab builds beside the style panel: built the same way here.
    from review.features.image_browser.image_table._cell_controls import build_cell_row

    layout.addWidget(build_cell_row(ctx, panel))
    window.resize(1400, 900)
    window.show()
    return ctx


def _cell_browser(qtbot, tmp_path):
    from tests._spec_pages import _shell_with

    # A vertical frame, as the app holds the page: in the walk's horizontal one the band's tab group is asked its height
    # at no width, and the inspector's cap above the page grew the window to 3,292 px (the real app keeps 980).
    return _shell_with("review.features.image_browser.cell_browser.tab_view.build_cell_browser_tab", "v")(qtbot, tmp_path)


def _mode_row(spec_name: str, summary):
    """The Plotting band's Observations or Points row, built as ``centre_view`` builds it, on the band the minimal shell
    gives a Plotting page."""
    def build(qtbot, tmp_path):
        from review.core import plotting_band
        from review.core.ui_helpers import PLOTTING_BAND_KEY

        ctx = _distribution(qtbot, tmp_path)
        band = ctx.widgets.get(PLOTTING_BAND_KEY)
        spec = getattr(plotting_band, spec_name)
        band.add_scope("", plotting_band.make_mode_row(ctx, band, spec, tooltip="", summary=lambda: summary(ctx)))
        return ctx
    return build


def _on_cutoff_row(qtbot, tmp_path):
    """Line Graphs with the band's ON threshold row built as ``centre_view`` builds it
    (``plotting_band.make_on_cutoff_row``)."""
    from review.core.plotting_band import make_on_cutoff_row
    from review.core.ui_helpers import PLOTTING_BAND_KEY

    ctx = _line(qtbot, tmp_path)
    band = ctx.widgets.get(PLOTTING_BAND_KEY)
    band.add_scope("", make_on_cutoff_row(ctx, band), trailing=True)
    return ctx


def _observations_summary(ctx) -> str:
    from review.domain.observation import OBSERVATION_LABELS

    return OBSERVATION_LABELS[ctx.state.plot.observations]


def _points_summary(ctx) -> str:
    from review.core.plotting_band import POINTS_LABELS

    return POINTS_LABELS[getattr(ctx.state.scatter, "mode", None) or "cells"]


def _bar_colour_and_split(qtbot, tmp_path):
    """Bar Plots, on a plate with sample variables, with the band's *Color & split* row built as ``centre_view`` builds it."""
    from review.core import decoration_specs
    from review.core.group_by_controller import decoration_summary
    from review.core.plotting_band import plotting_binder
    from review.core.ui_helpers import PLOTTING_BAND_KEY
    from tests._spec_pages import _barplot_page
    from tests.test_nanowell_page_variables import _vset

    ctx = _barplot_page(qtbot, tmp_path)
    ctx.state.selection.variables = _vset()
    band = ctx.widgets.get(PLOTTING_BAND_KEY)
    band.add_action(decoration_specs.make_row(
        ctx, band, plotting_binder(ctx), title="Color & split", note_name="_plotting_decorate_note",
        summary=lambda: decoration_summary(ctx), tooltip="Color and split the plot by a sample variable"))
    return ctx


def _heatmap(qtbot, tmp_path):
    from tests._spec_pages import _heatmap_page

    return _heatmap_page(qtbot, tmp_path)


def _multivariate(qtbot, tmp_path):
    from tests._spec_pages import _multivariate_page

    return _multivariate_page(qtbot, tmp_path)


def _bar(qtbot, tmp_path):
    from tests._spec_pages import _barplot_page

    return _barplot_page(qtbot, tmp_path)


#: ``(case, how the page is built, how its row is found)``.
CASES = [
    ("Distribution / Replicates", _distribution, _named("_distribution_replicates_btn")),
    ("Scatter cells / Axes", _scatter("cells"), _named("_scatter_axes_btn")),
    ("Scatter wells / Axes", _scatter("aggregate"), _named("_scatter_agg_axes_btn")),
    ("Response / Curves", _response, _named("_response_curves_btn")),
    ("Response / Fit", _response, _named("_response_fit_btn")),
    ("Response / Fold change", _response, _named("_response_fc_btn")),
    ("Response / Statistics", _response, lambda ctx: _row(ctx, "Statistics")),
    ("Segmentation / Stage", _segmentation, _named("_review_image_stage_btn")),
    ("Line / Statistics", _line, lambda ctx: _row(ctx, "Statistics")),
    ("Line / Fold change", _line, lambda ctx: _row(ctx, "Fold change")),
    ("Scatter wells / Statistics", _scatter("aggregate"), lambda ctx: _row(ctx, "Statistics")),
    ("Nanowells / Problem", _nanowells, _named("_nw_qc_walk_btn")),
    ("Nanowells / Layers", _nanowells, _named("_nw_layers_btn")),
    ("Nanowells / Display range", _nanowells, _named("_nw_display_range_btn")),
    ("Nanowells / Color & split", _nanowells_with_variables, _named("_nw_decorate_btn")),
    ("Image Table / Cell", _image_table, _named("_image_table_cell_btn")),
    ("Segmentation / Delete scope", _segmentation, _named("_review_delete_scope_btn")),
    ("Segmentation / Crop scope", _segmentation, _named("_review_crop_scope_btn")),
    ("Segmentation / Brightness", _segmentation, _named("_review_lut_btn")),
    ("Segmentation / Colors", _segmentation, _named("_review_colors_btn")),
    ("Cell Browser / Brightness", _cell_browser, _named("_cell_browser_lut_btn")),
    ("Plotting band / Observations", _mode_row("OBSERVATIONS", _observations_summary),
     lambda ctx: _row(ctx, "Observations")),
    ("Plotting band / Points", _mode_row("POINTS", _points_summary), lambda ctx: _row(ctx, "Points")),
    ("Plotting band / ON threshold", _on_cutoff_row, _named("_plotting_thresh_frac_btn")),
    ("Bar / Color & split", _bar_colour_and_split, lambda ctx: _row(ctx, "Color")),
    ("Heat Map / Statistics", _heatmap, lambda ctx: _row(ctx, "Statistics")),
    ("Heat Map / Labels", _heatmap, _named("_heatmap_labels_button")),
    ("Multivariate / Features", _multivariate, lambda ctx: _row(ctx, "Features")),
    ("Bar / Fold change", _bar, lambda ctx: _row(ctx, "Fold change")),
    ("Bar / Statistics", _bar, lambda ctx: _row(ctx, "Statistics")),
]


def _measure(ctx, row, target, qtbot):
    """Press *row*, let the page settle, and return the findings of every check on *target*."""
    from review.core import inspector_panels

    if inspector_panels.panel_of(row) is not None:
        assert inspector_panels.press(row), "the row did not open its page"
    else:
        row.click()             # a page row of a page (the Nanowells Display range) opens its page through its own press
    qtbot.wait(50)
    pump(QApplication.instance(), 20, 100)
    shown = [w for w in lc.visible_widgets(target) if w.property("specId")]
    assert shown, "the page opened with no spec-rendered control on it"
    return [f for check in PAGE_CHECKS for f in check(target)]


def _say(findings) -> str:
    return "\n".join(f"{f.check}: {f.widget}: {f.detail}" if hasattr(f, "detail") else str(f) for f in findings)


@pytest.mark.parametrize("case, build, find_row", CASES, ids=[c[0] for c in CASES])
def test_the_page_fits_at_the_desk(case, build, find_row, qtbot, tmp_path, qapp):
    with FakeScreen(DESK):
        ctx = build(qtbot, tmp_path)
        ctx.window.resize(DESK.width(), DESK.height())
        ctx.window.setStyleSheet(theme.qss())        # as the app styles it: the theme hides a captioned menu's arrow
        ctx.window.show()
        pump(qapp, 20, 100)
        findings = _measure(ctx, find_row(ctx), ctx.window, qtbot)
    assert findings == [], f"{case} at the desk:\n{_say(findings)}"


def _sideways_sheet() -> tuple[int, int]:
    """The sideways Controls sheet on a 936 x 432 phone: a right-hand panel as wide as the phone held upright
    (``phone_shell.LANDSCAPE_SHEET_PT``), as tall as the window less the strip of touch buttons under it."""
    from core import phone_layout
    from ui.phone_shell import LANDSCAPE_SHEET_PT

    unit = phone_layout.phone_unit(PHONE_SIDEWAYS.width(), PHONE_SIDEWAYS.height())
    return (phone_layout.touch_px(unit, LANDSCAPE_SHEET_PT),
            PHONE_SIDEWAYS.height() - phone_layout.touch_px(unit, phone_layout.TOUCH_ROW_PT))


#: ``(case, held) -> why it does not fit``: the pages that do not fit a phone once its touch sizes apply. Each is
#: ``xfail(strict=True)``, so the fix that makes one fit fails the run until its entry goes. Empty: measured with the
#: touch sizes applied, all thirty pages fit upright and sideways on the minimal shell's datasets (the full app's
#: misfits — Response Curves' Curves and the wide pop-ups of Scatter, the Image Table and Multivariate — came from long column names those datasets do not carry).
DOES_NOT_FIT_AT_TOUCH_SIZES: dict[tuple[str, str], str] = {}


def _phone_cases():
    for case, build, find_row in CASES:
        for held in ("upright", "sideways"):
            row = DOES_NOT_FIT_AT_TOUCH_SIZES.get((case, held))
            marks = [pytest.mark.xfail(strict=True, raises=AssertionError, reason=row)] if row else []
            yield pytest.param(case, build, find_row, held, marks=marks, id=f"{case}-{held}")


@pytest.mark.parametrize("case, build, find_row, held", list(_phone_cases()))
def test_the_page_fits_a_phone(case, build, find_row, held, qtbot, tmp_path, qapp, monkeypatch):
    """The inspector is the phone's Controls sheet: a surface of the sheet's size (432 x 818 on a 432 x 936 phone held
    upright; the right-hand panel sideways), registered as the phone's host as ``PhoneShell`` registers one, with the
    phone's touch sizes on the page and the sheet (``tests/_touch_sizes.py``: the type scale, the touch unit, the
    application style sheet and the rescale of what the widgets froze, as entering phone layout applies them) — a page
    measured at the desk's sizes in a phone-sized frame fitted where the phone's controls do not (#1388 phone-sheet tracker row P3)."""
    from PySide6.QtWidgets import QComboBox, QWidget

    from core import phone_layout
    from review.core import inspector_service as svc
    from tests._touch_sizes import touch_sizes

    screen, size = (PHONE_UPRIGHT, (432, 818)) if held == "upright" else (PHONE_SIDEWAYS, _sideways_sheet())
    with FakeScreen(screen):
        monkeypatch.setattr(phone_layout, "is_on", lambda: True)
        ctx = build(qtbot, tmp_path)
        ctx.window.resize(screen.width(), screen.height())
        ctx.window.setStyleSheet(theme.qss())
        ctx.window.show()
        sheet = _Sheet(qtbot, ctx, size)
        sheet.holder.setStyleSheet(theme.qss())
        svc.set_phone_host(ctx, sheet)
        pump(qapp, 20, 100)
        # The page was built at the desk, as the app builds one before the phone's layout is entered: its widgets and
        # the inspector's are brought to the phone's sizes, then the page's row is pressed and the page built at them.
        tops = (ctx.window, sheet.holder, svc.inspector(ctx))
        with touch_sizes(qapp, screen, [w for top in tops for w in (top, *top.findChildren(QWidget))]) as unit:
            ctx.window.setStyleSheet(theme.qss())
            sheet.holder.setStyleSheet(theme.qss())
            pump(qapp, 20, 100)
            findings = _measure(ctx, find_row(ctx), sheet.holder, qtbot)
            # The page is measured at the phone's sizes, not the desk's: its tallest choice or button stands at least
            # a thumb's touch floor (the style sheet's floor; a page of a lone Stepper, which the phone shell gives a
            # touch form of its own, has neither).
            floor = phone_layout.touch_px(unit, phone_layout.TOUCH_MIN_PT)
            heights = [w.height() for w in lc.visible_widgets(sheet.holder)
                       if w.property("specId") and isinstance(w, (QComboBox, QAbstractButton))]
            assert not heights or max(heights) >= floor - 1, (
                f"{case}: the page's controls are {max(heights)} px tall, the touch floor {floor}")
    assert findings == [], f"{case} on a phone held {held}:\n{_say(findings)}"
