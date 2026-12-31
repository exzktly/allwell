"""The converters' Z-plane picker and the plane stride box.

The widget's own meaning (labels are plane numbers, data are 0-based indices; everything ticked is no selection;
nothing ticked is refused; a restored plane the source lacks is kept and marked) is tested on the bare widget. What
a person does with it is tested on each converter page's real controller: a plane ticked through the picker's own
checkbox reaches ``params().z_plane_indices`` as an *index*, the stride typed into its own box reaches
``z_plane_stride``, and neither hides under *Max projection only*.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication, QScrollArea

pytest.importorskip("tifffile")

from tests.test_zstack_converter_form import (  # noqa: E402
    DEPTH, _czi, _drive_ome, _drive_packed, _nd2, _ome, _settle,
)


def _tick(picker, index, on):
    """Tick or untick row *index* of a multi-select, through the same selection call a page uses."""
    ticked = picker.checkedData()
    picker.setCheckedData([d for j, d in enumerate(picker._data) if (on if j == index else d in ticked)])


def _tick_label(picker, label: str, on: bool) -> None:
    """What ticking the menu row *label* does."""
    texts = [text for _data, text in picker.items()]
    _tick(picker, texts.index(label), on)


# ── the widget's own meaning ─────────────────────────────────────────────────

def test_labels_are_plane_numbers_and_data_are_indices(qapp):
    from datasets.core.z_plane_picker import ZPlanePicker

    picker = ZPlanePicker()
    try:
        assert picker.objectName() == "ZPlanePicker"
        picker.set_source_keys(range(11))
        first_data, first_label = picker.items()[0]
        assert first_label == "1", f"first item labelled {first_label!r}, expected '1'"
        assert first_data == 0, f"first item's data is {first_data!r}, expected the index 0"
        assert [text for _d, text in picker.items()] == [str(n) for n in range(1, 12)]
        # Untick every plane but the third: the data that comes back is the index, not the number.
        for number in range(1, 12):
            if number != 3:
                _tick_label(picker, str(number), False)
        assert picker.subset() == (2,), f"plane 3 is index 2, got {picker.subset()}"
    finally:
        picker.deleteLater()


def test_everything_ticked_is_no_selection_and_nothing_is_refused(qapp):
    from datasets.core.z_plane_picker import ZPlanePicker

    picker = ZPlanePicker()
    try:
        picker.set_source_keys(range(4))
        assert picker.subset() == ()
        _tick_label(picker, "2", False)
        assert picker.subset() == (0, 2, 3)
        _tick_label(picker, "2", True)
        assert picker.subset() == (), "re-ticking the last plane is 'every plane' again"
        picker._set_all(False)
        assert picker.subset() is None
        assert picker.text().startswith("No Z-planes ticked"), picker.text()
        picker._set_all(True)
        assert picker.subset() == ()
    finally:
        picker.deleteLater()


def test_a_restored_plane_the_source_lacks_is_kept_and_marked(qapp):
    from datasets.core.z_plane_picker import ZPlanePicker

    picker = ZPlanePicker()
    try:
        picker.set_subset((6,))
        picker.set_source_keys(range(5))
        assert picker.items() == [(0, "1"), (1, "2"), (2, "3"), (3, "4"), (4, "5"), (6, "7 (not in this source)")]
        assert picker.checkedData() == [6]
        assert picker.subset() == (6,)
    finally:
        picker.deleteLater()


def test_a_plane_not_in_every_channel_is_marked(qapp):
    from datasets.core.z_plane_picker import ZPlanePicker

    picker = ZPlanePicker()
    try:
        picker.set_source_keys(range(10), partial=(8,))
        labels = dict(picker.items())
        assert labels[8] == "9 (not in every channel)"
        assert labels[7] == "8"
    finally:
        picker.deleteLater()


def test_reading_text(qapp):
    from datasets.core.z_plane_picker import ZPlanePicker

    picker = ZPlanePicker()
    try:
        picker.set_reading(True)
        picker._button.click()
        page = picker.page()
        assert page._empty.text() == ("Reading the Z-planes… they are listed here once the source has been read")
        assert picker.is_reading()
        picker.set_source_keys(range(3))
        assert not picker.is_reading()
    finally:
        picker.deleteLater()


def test_120_planes_scroll(qapp):
    from datasets.core.z_plane_picker import ZPlanePicker

    picker = ZPlanePicker()
    try:
        picker.set_source_keys(range(120))
        picker._button.click()
        window = picker._window
        window.resize(360, 640)                       # a phone's height
        window.show()
        QApplication.processEvents()
        scroll = window.findChild(QScrollArea)
        bar = scroll.verticalScrollBar()
        assert bar.maximum() > 0, "120 planes fit a phone-height window without scrolling"
        last = picker.page().boxes()[-1]
        assert last.text() == "120"
        scroll.ensureWidgetVisible(last)
        QApplication.processEvents()
        assert bar.value() > 0, "the last plane is not reachable by scrolling"
        window.close()
    finally:
        picker.deleteLater()


# ── the pages ────────────────────────────────────────────────────────────────

@pytest.fixture(params=["nd2", "czi", "ome"])
def fmt(request, qapp):
    if request.param == "nd2":
        from datasets.nd2_import.controller import Nd2ImportController as Controller
        make, drive = _nd2, _drive_packed
    elif request.param == "czi":
        from datasets.czi_import.controller import CziImportController as Controller
        make, drive = _czi, _drive_packed
    else:
        from datasets.ome_import.controller import OmeImportController as Controller
        make, drive = _ome, _drive_ome
    controllers = []

    def build():
        ctrl = Controller(on_open_in_analyze=lambda *_a: None, on_add_to_queue=lambda *_a: None)
        controllers.append(ctrl)
        return ctrl

    try:
        yield SimpleNamespace(name=request.param, build=build, make=make, drive=drive)
    finally:
        for ctrl in controllers:
            ctrl.shutdown()
            ctrl.page.deleteLater()


def _open(fmt, tmp_path, planes):
    ctrl = fmt.build()
    fmt.drive(ctrl.page, fmt.make(tmp_path, planes), tmp_path / f"dest{planes}")
    return ctrl.page


def _rows(page):
    """The three rows' captions and controls, in the form's own order."""
    return [(page._z_label, page._z_import_cb), (page._z_stride_label, page._z_stride_edit),
            (page._plane_label, page._plane_pick)]


def _order_in_form(page) -> list[str]:
    grid = page._z_label.parent()
    caps = [entry[1].text() for entry in grid._entries if entry[0] == "row"]
    return [c for c in caps if c in ("Z stacks", "Keep every nth Z-plane", "Z-planes")]


def test_rows_order_and_visibility(fmt, tmp_path):
    flat = _open(fmt, tmp_path, 1)
    for label, control in _rows(flat):
        assert not label.isVisibleTo(flat) and not control.isVisibleTo(flat), (
            f"{label.text()!r} is offered for a source of one plane")
    page = _open(fmt, tmp_path, 3)
    assert _order_in_form(page) == ["Z stacks", "Keep every nth Z-plane", "Z-planes"]
    for label, control in _rows(page):
        assert label.isVisibleTo(page) and control.isVisibleTo(page), f"{label.text()!r} is hidden for a stack"
    combo = page._z_import_cb
    combo.setCurrentIndex(combo.findData("max_projection"))
    _settle(page)
    for label, control in _rows(page):
        assert label.isVisibleTo(page) and control.isVisibleTo(page), (
            f"{label.text()!r} hides under Max projection only: the stride and the pick choose what is projected")


def test_the_pick_and_the_stride_reach_the_params_as_indices(fmt, tmp_path):
    page = _open(fmt, tmp_path, DEPTH)
    pick = page._plane_pick
    assert [text for _d, text in pick.items()] == [str(n) for n in range(1, DEPTH + 1)]
    assert page.params().z_plane_indices == () and page.params().z_plane_stride == 1
    # Keep planes 2, 3 and 5 (indices 1, 2, 4): untick the rest through the menu's own checkboxes.
    for number in range(1, DEPTH + 1):
        if number not in (2, 3, 5):
            _tick_label(pick, str(number), False)
    assert page.params().z_plane_indices == (1, 2, 4), page.params().z_plane_indices
    page._z_stride_edit.setText("2")
    QApplication.processEvents()
    assert page.params().z_plane_stride == 2
    # Both survive Max projection only: they choose which planes are projected.
    combo = page._z_import_cb
    combo.setCurrentIndex(combo.findData("max_projection"))
    _settle(page)
    params = page.params()
    assert (params.z_plane_indices, params.z_plane_stride, params.z_import) == ((1, 2, 4), 2, "max_projection")


def test_nothing_ticked_is_refused_by_the_form(fmt, tmp_path):
    page = _open(fmt, tmp_path, 3)
    page._plane_pick._set_all(False)
    assert "Tick at least one Z-plane to convert." in page.raw_fields().problems()
    page._plane_pick._set_all(True)
    assert "Tick at least one Z-plane to convert." not in page.raw_fields().problems()
    page._z_stride_edit.setText("0")
    assert "Keep every nth Z-plane must be a positive whole number, or blank to keep every plane." in (
        page.raw_fields().problems())


def test_a_flat_source_carries_no_plane_choice(fmt, tmp_path):
    page = _open(fmt, tmp_path, DEPTH)
    _tick_label(page._plane_pick, "4", False)
    page._z_stride_edit.setText("3")
    flat = _open(fmt, tmp_path, 1)
    flat._z_stride_edit.setText("3")
    params = flat.params()
    assert (params.z_plane_stride, params.z_plane_indices, params.z_import) == (1, (), None)


def test_set_params_restores_the_pick_and_the_stride(fmt, tmp_path):
    page = _open(fmt, tmp_path, DEPTH)
    for number in range(1, DEPTH + 1):
        if number not in (2, 3):
            _tick_label(page._plane_pick, str(number), False)
    page._z_stride_edit.setText("2")
    saved = page.params()
    other = _open(fmt, tmp_path, DEPTH)
    other.set_params(saved)
    assert other._plane_pick.subset() == (1, 2)
    assert other._state.z_stride == "2"
    assert other.params().z_plane_indices == (1, 2) and other.params().z_plane_stride == 2


def test_the_rows_lock_while_converting(fmt, tmp_path):
    page = _open(fmt, tmp_path, 3)
    page.set_running(True)
    assert not page._plane_pick.isEnabled()
    assert not page._z_stride_edit.isEnabled()
    page.set_running(False)
    assert page._plane_pick.isEnabled() and page._z_stride_edit.isEnabled()


def test_the_czi_listing_marks_planes_a_channel_lacks():
    from datasets.czi_import.czi_import_compute import plane_listing
    from pipeline.czi_read import CziLayout
    from pipeline.czi_set import CziSet

    deep = CziLayout(size_z=9, z_planes_by_channel={0: 9, 1: 6, 2: 1})
    assert plane_listing(CziSet(layouts=[deep])) == (9, (6, 7, 8))
    flat = CziLayout(size_z=1, z_planes_by_channel={0: 1})
    assert plane_listing(CziSet(layouts=[flat])) == (0, ())
    even = CziLayout(size_z=5, z_planes_by_channel={0: 5, 1: 5})
    assert plane_listing(CziSet(layouts=[even])) == (5, ())


def test_a_queued_job_keeps_the_pick_and_the_stride(fmt, tmp_path):
    """A job's spec carrying ``z_plane_indices`` (0, 2) and stride 2 comes back from the real controller's
    ``show_job`` as exactly those, through the page's own fields; a page that ignores them gives ``()`` and 1."""
    first = fmt.build()
    fmt.drive(first.page, fmt.make(tmp_path, DEPTH), tmp_path / "dest_queue")
    spec = first.collect_spec()
    assert spec["params"]["z_plane_indices"] == [] and spec["params"]["z_plane_stride"] == 1
    spec["params"]["z_plane_indices"] = [0, 2]
    spec["params"]["z_plane_stride"] = 2
    shown = fmt.build()
    shown.show_job(spec)
    _settle(shown.page)
    QApplication.processEvents()
    params = shown.page.params()
    assert params.z_plane_indices == (0, 2), params.z_plane_indices
    assert params.z_plane_stride == 2
    assert shown.collect_spec()["params"]["z_plane_indices"] == [0, 2]


def test_the_rows_hide_again_when_the_next_source_is_flat(fmt, tmp_path):
    """The same page, a stack and then a source of one plane: all three Z captions and controls go away again."""
    ctrl = fmt.build()
    page = ctrl.page
    fmt.drive(page, fmt.make(tmp_path, 3), tmp_path / "dest_stack")
    for label, control in _rows(page):
        assert label.isVisibleTo(page) and control.isVisibleTo(page), f"{label.text()!r} not shown for a stack"
    fmt.drive(page, fmt.make(tmp_path, 1), tmp_path / "dest_flat")
    for label, control in _rows(page):
        assert not label.isVisibleTo(page), f"{label.text()!r} caption stays after a flat source"
        assert not control.isVisibleTo(page), f"{label.text()!r} control stays after a flat source"
