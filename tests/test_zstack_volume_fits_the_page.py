"""What a whole-volume dataset adds to three pages fits where the same page holds a 2-D dataset.

The every-page render test on the tracked whole-volume dataset found three layout defects, each a width a page held that
its 2-D twin did not. Each is pinned here without the full app, in the widget the page builds:

* the Tracking page's Property box sized to its widest entry (``smFISH Count (voxels)``) instead of the one it shows;
* the film's Z bar was one row 337 px wide in an inspector column that gives it 318;
* Cell Gating's cutoff table, with a third cutoff column, is wider than a phone's 414 px viewport.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6")

PROPERTY_ENTRIES = ("Mean Intensity", "smFISH Count (voxels)", "smFISH Spots (3-D)")


def test_a_compact_box_is_never_asked_to_be_as_wide_as_its_widest_entry(qtbot):
    from widgets.labeled_combo import unlabelled

    box = unlabelled("Property")
    qtbot.addWidget(box)
    box.addItems(PROPERTY_ENTRIES)
    box.show()
    widest = max(box.fontMetrics().horizontalAdvance(text) for text in PROPERTY_ENTRIES)
    shown = box.fontMetrics().horizontalAdvance("Mean Intensity")
    assert box.sizeHint().width() < widest
    # Qt's own minimum is as wide as the widest entry, which held the band at 178 px for an entry 128 px wide.
    assert box.minimumSizeHint().width() == box.sizeHint().width()
    assert box.minimumSizeHint().width() < widest + (box.sizeHint().width() - shown)


def test_the_tracking_property_choice_is_the_box_that_sizes_to_its_entry():
    controls = pytest.importorskip("review.features.tracking.controls", reason="the Tracking feature is not in this build")

    spec = next(s for s in controls.SPECS if s.id == "metric")
    assert spec.label == "Property" and spec.compact is True


def _bar(qtbot, qapp, width: int, **kw):
    from PySide6.QtWidgets import QVBoxLayout, QWidget

    from review.core.app_state import AppState
    from review.core.z_bar_view import ZBar
    from ui import theme

    qapp.setStyleSheet(theme.qss())
    bar = ZBar(SimpleNamespace(state=AppState()), **kw)
    bar.set_planes(5)
    host = QWidget()
    qtbot.addWidget(host)
    QVBoxLayout(host).addWidget(bar)
    host.resize(width, 200)
    host.show()
    qtbot.waitExposed(host)
    qapp.processEvents()
    return bar, host


def test_the_film_asks_for_a_bar_that_stacks_when_narrow_and_the_builder_passes_it_on(qtbot):
    import ast
    from pathlib import Path

    from PySide6.QtWidgets import QWidget

    from review.core.app_state import AppState
    from review.core.z_bar_view import build_bar
    from tests._repo_scan import parse_source

    host = QWidget()
    qtbot.addWidget(host)
    ctx = SimpleNamespace(state=AppState(), widgets=SimpleNamespace(register=lambda _key, widget: widget))
    assert build_bar(ctx, "k", host, stack_when_narrow=True).scrubber._stacked is True
    assert build_bar(ctx, "k", host).scrubber._stacked is False

    path = Path(__file__).resolve().parents[1] / "review" / "features" / "tracking" / "viewer_view.py"
    if not path.is_file():
        pytest.skip("the Tracking feature is not in this build")
    calls = [n for n in ast.walk(parse_source(path)) if isinstance(n, ast.Call)
             and getattr(n.func, "id", "") == "build_bar"]
    assert len(calls) == 1
    assert {k.arg: getattr(k.value, "value", None) for k in calls[0].keywords}["stack_when_narrow"] is True


def test_the_film_s_z_bar_fits_the_inspector_column_and_stays_one_row_where_there_is_room(qtbot, qapp):
    # The track viewer's column in the 350 px inspector is 318 px (350 less the slot's and the viewer's margins).
    narrow, _host = _bar(qtbot, qapp, 318, stack_when_narrow=True)
    assert narrow.minimumSizeHint().width() <= 318, narrow.minimumSizeHint()
    assert narrow.scrubber.slider.geometry().top() >= narrow.scrubber.back_button.geometry().bottom(), \
        "in 318 px the slider sits under the chevrons"
    wide, _host2 = _bar(qtbot, qapp, 900, stack_when_narrow=True)
    assert wide.scrubber.slider.geometry().top() < wide.scrubber.back_button.geometry().bottom(), \
        "in 900 px the slider is beside the chevrons, as on the desk"


def _ctx(volume: bool):
    ctx = SimpleNamespace(
        state=SimpleNamespace(
            channel=SimpleNamespace(fluor_channels=["gfp", "dapi"], ratio_metrics=[], smfish_channels={"gfp"},
                                    seg_channel_token="dapi", smfish_spots3d_channels={"gfp"} if volume else set()),
            cell_gating=SimpleNamespace(thresh_frac_on={}, fluor_gates={}, thresh_count_on={}, thresh_spots3d_on={}),
            dataset=SimpleNamespace(pipeline_info=(
                {"z": {"handling": "volume", "planes_total": 5, "plane_indices": [0, 1, 2, 3, 4]}} if volume else {})),
        ))
    host, thresh = None, None
    ctx.runtime = SimpleNamespace(cell_gating=SimpleNamespace(
        inner=host, thresh_inner=thresh, fluor_gate_edits={}, thresh_frac_edits={}, thresh_count_edits={},
        thresh_spots3d_edits={}))
    return ctx


def _tables(qtbot, qapp, *, volume: bool, phone: bool):
    from PySide6.QtWidgets import QVBoxLayout, QWidget

    from core import phone_layout
    from widgets import form_registry
    from review.features.home.cell_gating.controller import _cell_gating_build_channel_controls
    from review.features.home.cell_gating.threshold_table_view import ThresholdTable
    from tests._screens import PHONE_UPRIGHT
    from tests._touch_sizes import touch_sizes

    ctx = _ctx(volume)
    page = QWidget()
    qtbot.addWidget(page)
    lay = QVBoxLayout(page)
    for name in ("inner", "thresh_inner"):
        w = QWidget(page)
        QVBoxLayout(w)
        lay.addWidget(w)
        setattr(ctx.runtime.cell_gating, name, w)
    page.resize(PHONE_UPRIGHT.width() - 32, 800)
    if not phone:
        _cell_gating_build_channel_controls(ctx)
        page.show()
        qtbot.waitExposed(page)
        return page.findChildren(ThresholdTable), page
    with touch_sizes(qapp, PHONE_UPRIGHT, [page]):
        phone_layout.set_on(True)
        try:
            _cell_gating_build_channel_controls(ctx)
            page.show()
            qtbot.waitExposed(page)
            tables = page.findChildren(ThresholdTable)
            for table in tables:            # what the phone shell does to a declared widget when the layout is on
                form_registry.custom_apply(table)(True)
            qapp.processEvents()
            page.layout().activate()
            return tables, page
        finally:
            phone_layout.set_on(False)


def test_a_volume_dataset_s_cutoff_table_fits_a_phone_viewport(qtbot, qapp):
    from PySide6.QtWidgets import QWidget

    from core import phone_layout
    from tests._screens import PHONE_UPRIGHT
    from tests._touch_sizes import touch_sizes

    tables, page = _tables(qtbot, qapp, volume=True, phone=True)
    on = next(t for t in tables if t._columns() >= 3)
    assert on.is_stacked()
    with touch_sizes(qapp, PHONE_UPRIGHT, [page]):
        phone_layout.set_on(True)
        try:
            assert on.minimumSizeHint().width() <= PHONE_UPRIGHT.width() - 32, on.minimumSizeHint()
        finally:
            phone_layout.set_on(False)
    # Each channel is a block: its name, then one line per cutoff with the header at the left and the edit at the right.
    lines = {}
    for child in on.findChildren(QWidget):
        if child.isVisibleTo(on) and child.parentWidget() is on:
            lines.setdefault(child.geometry().top(), []).append(child)
    captions = [w.text() for ws in lines.values() for w in ws if hasattr(w, "text") and w.text().startswith("ON >")]
    assert sorted(captions) == sorted(
        ["ON >\n(ThreshFracOn, per-cell MFI)", "ON >\n(ThreshCountOn, voxel count)",
         "ON >\n(ThreshSpots3DOn, 3-D spot count)"] * 2)
    # And each caption has its edit (or its n/a cell) beside it, visible, to its right: a stacked form that hid every
    # edit would leave six captions and a table that fits a phone.
    cells = set(on._cells.values())
    shown = [w for w in cells if w.isVisibleTo(on)]
    for caption in [w for ws in lines.values() for w in ws if hasattr(w, "text") and w.text().startswith("ON >")]:
        beside = [w for w in shown if abs(w.geometry().top() - caption.geometry().top()) <= 4
                  and w.geometry().left() >= caption.geometry().right()]
        assert len(beside) == 1, (caption.text(), [type(w).__name__ for w in beside])


def test_a_2d_dataset_keeps_its_columns_on_a_phone_and_a_volume_one_keeps_them_on_the_desk(qtbot, qapp):
    two_d, _ = _tables(qtbot, qapp, volume=False, phone=True)
    assert [t.is_stacked() for t in two_d] == [False, False]
    desk, _ = _tables(qtbot, qapp, volume=True, phone=False)
    assert [t.is_stacked() for t in desk] == [False, False]


def test_a_table_leaving_the_stacked_form_shows_no_old_caption_and_keeps_what_its_owner_hid(qtbot, qapp):
    from PySide6.QtWidgets import QLabel

    from widgets import form_registry

    tables, page = _tables(qtbot, qapp, volume=True, phone=True)
    on = next(t for t in tables if t._columns() >= 3)
    cell = on._cells[(1, 1)]
    kept = on._cells[(1, 2)]
    form_registry.custom_apply(on)(False)    # the desk form
    kept.setVisible(False)                   # a cell its owner hid on the desk
    form_registry.custom_apply(on)(True)     # the stacked one: the captions are made anew
    form_registry.custom_apply(on)(False)
    # No DeferredDelete is processed here: a caption copy removed from the grid must already be hidden, not left on screen.
    shown_captions = [lb for lb in on.findChildren(QLabel) if lb.isVisibleTo(on) and lb.text().startswith("ON >")]
    assert [lb.text() for lb in shown_captions] == [
        lb.text() for lb in on._cells.values() if isinstance(lb, QLabel) and lb.isVisibleTo(on) and lb.text().startswith("ON >")]
    assert cell.isVisibleTo(on)
    assert not kept.isVisibleTo(on) and kept.isHidden(), "the desk form puts back what its owner hid, not every cell shown"
