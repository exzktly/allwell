"""A real ``ReviewApp`` builds the Tracking page on a whole-volume tracked dataset and what a person sees is checked as literal text.

The dataset is ``tests/fixtures/tracked_dataset.py``'s volume variant written with its raw stacks: one well ``A01``, one field,
twelve half-hour frames, five stack positions that are acquisition indices ``CUT = (1, 3, 5, 7, 9)`` of ten (planes 2, 4, 6, 8,
10), a Z step of 2.5 µm per plane index and 0.75 µm pixels. Nucleus 1 (track 1) walks 22 columns and sinks from page 1 (indices 0
to 3) to page 2 (4 to 7) to page 3 (8 to 11), so it is on planes 4 to 8, and at ``02h00m`` it is on page 2 = acquisition index 5 =
plane 6. The raw image holds ``100 + 10 * page`` on the background and ``1000 + 100 * i + 10 * page`` on a cell (``i`` the
timepoint index, ``page`` the stack position), so the pixel the film shows names the plane it was read from.

Everything is entered as a person enters it: the dataset is loaded by the app, the Tracking page is never opened before *Show track*
is pressed on the Scatter cell viewer, the table is chosen in the page's view bar, the Z bar is stepped with the ``.`` key, and the
inspector is the one in the track editor opened by *Correct tracks*. Full-app (``slow``): run it alone,
``scripts/test.sh tests/test_zstack_tracking_app.py -m ""``.
"""

from __future__ import annotations

import logging
import re

import pytest

pytest.importorskip("tifffile")
pytest.importorskip("review.features.tracking", reason="the Tracking feature is not in this build")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

from review.data import track_store  # noqa: E402
from review.domain.z_view import ZView  # noqa: E402
from review.features.tracking import inspector_compute as ic  # noqa: E402
from review.features.tracking.state import VIEWS  # noqa: E402
from tests.fixtures.tracked_dataset import build_tracked_dataset  # noqa: E402

CUT = (1, 3, 5, 7, 9)
DRIFT_NOTE = "Drift is corrected in X and Y only."
NO_STEP_NOTE = "3-D distances need the Z step, which is not recorded."
MEASURED_NOTE = "Plane 6 of 10 · measured as a whole volume"


@pytest.fixture(autouse=True)
def clean_memo():
    track_store.clear_memo()
    yield
    track_store.clear_memo()


def _volume_app(viewer_app, tmp_path, caplog, *, z_step_um=2.5):
    """``(app, ds)``: the app with the volume dataset loaded, ``A01`` selected, the Tracking page never opened."""
    from review.data.metric_labels import METRIC_KEY_TO_LABEL

    ds = build_tracked_dataset(tmp_path / "ds", wells=("A01",), fovs=("001",), gap_fov=None, copies={}, with_images=True,
                               pixel_size_um=0.75, depth=5, z_step_um=z_step_um, plane_indices=CUT)
    with caplog.at_level(logging.WARNING):
        viewer_app._load_path(ds.out_dir)
    ctx = viewer_app._ctx
    ctx.state.dataset.in_dir = ds.in_dir
    st = ctx.state.feature_slice("tracking")
    st.channel, st.metric, st.min_steps = "GFP", METRIC_KEY_TO_LABEL["mean_intensity"], 0
    ctx.state.selection.selected_wells = {"A01"}
    viewer_app.show()
    assert "Tracking" in viewer_app._centre_pending_builders           # nobody has opened it
    return viewer_app, ds


def _no_builder_raised(caplog) -> None:
    """The app's centre builder catches a raising tab builder and logs it, so read the log (``test_app_smoke``'s way)."""
    failed = [r.getMessage() for r in caplog.records if re.search(r"build.*failed", r.getMessage(), re.I)]
    assert failed == []


def _until(qtbot, condition, why: str, timeout: int = 15000) -> None:
    """``qtbot.waitUntil`` that fails as an ``AssertionError`` saying *why* (a timeout names no cause)."""
    from pytestqt.exceptions import TimeoutError as QtTimeout

    try:
        qtbot.waitUntil(condition, timeout=timeout)
    except QtTimeout:
        raise AssertionError(why) from None


def _cell_values(viewer) -> dict[int, float]:
    """``{timepoint index: the brightest pixel of the crop the film read}`` for every frame loaded."""
    return {viewer._frames[i].index: float(v.crop.max()) for i, v in viewer._loaded.items() if v.crop is not None}


def test_show_track_from_scatter_opens_the_volume_film_on_its_measured_plane_and_the_dot_key_steps_it(qtbot, viewer_app, tmp_path, caplog):
    from review.data.data_loading import get_rows
    from review.features.scatter.cell_viewer_view import open_scatter_cell_viewer

    app, _ds = _volume_app(viewer_app, tmp_path, caplog)
    ctx = app._ctx
    rows = get_rows(ctx, "A01")
    hit = rows[(rows["timepoint"].astype(str) == "02h00m") & (rows["nucleus_id"].astype(int) == 1)]
    open_scatter_cell_viewer(ctx, "A01", "", "1", int(rows.index.get_loc(hit.index[0])))
    scatter_viewer = ctx.runtime.scatter.cell_viewer
    qtbot.waitUntil(lambda: scatter_viewer._img_label.text() != "Loading…", timeout=10000)
    # Offered: on the row, or in its ⋯ menu. A volume's cell has three buttons, more than the narrowest inspector holds.
    btn = scatter_viewer._show_track_btn
    assert btn.isVisibleTo(scatter_viewer) or btn in scatter_viewer._jump_row.hidden_items()
    scatter_viewer._show_track_btn.click()
    _until(qtbot, lambda: ctx.widgets.get_or_none("_tr_viewer") is not None
           and ctx.widgets.get("_tr_viewer").focused_track() == ("A01", 1), "Show track did not land on track 1 of A01")
    viewer = ctx.widgets.get("_tr_viewer")
    assert viewer.current_timepoint() == "02h00m"
    _until(qtbot, lambda: viewer.loaded_count() == 12 and "Loading frames" not in viewer._note.text(),
           "the film did not read its twelve frames")

    # the film opened on the middle measured plane: page 2 of the five, plane 6 of the ten acquired
    bar = viewer.z_bar()
    assert bar.isVisibleTo(viewer) and bar.view() == ZView("plane", 2) and bar.scrubber.readout.text() == "6 / 10"
    assert viewer._note.text() == MEASURED_NOTE
    assert _cell_values(viewer) == {i: 1000.0 + 100 * i + 20 for i in range(12)}
    assert viewer._frame.has_image() and viewer._frame._caption == "02h00m · 2 h"
    assert (viewer._brightness.low.text(), viewer._brightness.high.text()) == ("120", "2120")      # the contrast range the film was read in

    # `.` with the keyboard focus in the page steps one plane on: page 3, plane 8
    viewer._play_btn.setFocus()
    QTest.keyClick(viewer._play_btn, Qt.Key_Period)
    bar.flush()
    assert bar.view() == ZView("plane", 3) and bar.scrubber.readout.text() == "8 / 10"
    _until(qtbot, lambda: viewer.loaded_count() == 12 and "Loading frames" not in viewer._note.text()
           and _cell_values(viewer) != {i: 1000.0 + 100 * i + 20 for i in range(12)}, "the film still shows page 2 after the step")
    assert viewer._note.text() == "Plane 8 of 10 · measured as a whole volume"
    assert viewer._frame.has_image() and viewer._frame._caption == "02h00m · 2 h"
    assert (viewer._brightness.low.text(), viewer._brightness.high.text()) == ("130", "2130")      # every pixel of plane 8 is 10 brighter
    assert _cell_values(viewer) == {i: 1000.0 + 100 * i + 30 for i in range(12)}
    assert ctx.state.image_view.z_view == ZView("plane", 3)
    _no_builder_raised(caplog)


def _open_tracking(qtbot, app, view):
    """Choose the Tracking page as a person does and wait for the well's tracks; then choose *view* in the page's view bar."""
    ctx = app._ctx
    st = ctx.state.feature_slice("tracking")
    assert app._notebook.setCurrentByName("Tracking")
    _until(qtbot, lambda: st.data is not None and "A01" in st.data and st.bridge is None, "the page collected no tracks on its first visit")
    ctx.widgets.get("_tr_view_bar").setCurrentIndex(VIEWS.index(view))
    return ctx


def _table(ctx):
    table = ctx.widgets.get("_tr_table")
    header = [table.horizontalHeaderItem(c).text() for c in range(table.columnCount())]
    rows = [[table.item(r, c).text() for c in range(table.columnCount())] for r in range(table.rowCount())]
    return header, rows


def _inspector_texts_of_nucleus_1_at_02h00m(qtbot, ctx):
    """Press *Correct tracks* ▸ *Correct … in All-Well…* as a person does, pick nucleus 1 on frame ``02h00m`` with the Link tool
    (which writes nothing) and return the texts the editor's inspector shows."""
    from PySide6.QtCore import QPointF
    from tests.test_tracking_editor import _press_correct, _shown

    editor = _press_correct(ctx)
    _shown(qtbot, editor, "00h00m")
    editor.set_position(4)
    _shown(qtbot, editor, "02h00m")
    qtbot.mouseClick(editor.tools().button("Link"), Qt.LeftButton)
    canvas = editor.canvas()
    row, col = 8, 8 + 2 * 4                                         # nucleus 1 at index 4 is a 5 x 5 square centred on (8, 16)
    qtbot.mouseClick(canvas.viewport(), Qt.LeftButton, pos=canvas.mapFromScene(QPointF(col + 0.5, row + 0.5)))
    inspector = editor.cell_inspector
    _until(qtbot, lambda: isinstance(inspector.state(), ic.CellState) and not inspector.state().reading,
           "the inspector showed no cell")
    return inspector.texts()


def test_the_tracking_table_and_inspector_say_where_the_cells_are_in_z(qtbot, viewer_app, tmp_path, caplog):
    app, ds = _volume_app(viewer_app, tmp_path, caplog)
    ctx = _open_tracking(qtbot, app, "table")
    header, rows = _table(ctx)
    assert header[-2:] == ["Straightness", "Planes"]
    by_track = {r[header.index("Track")]: r[header.index("Planes")] for r in rows}
    assert by_track["1"] == "4 to 8"                               # nucleus 1: pages 1 to 3 = acquisition indices 3, 5, 7 = planes 4 to 8
    assert by_track["2"] == "6"                                    # nucleus 2 stays on page 2 = plane 6
    assert by_track["3"] == "6 to 8"                               # nucleus 7 starts on page 3 and rises to page 2 at index 3 = planes 8 to 6
    status = ctx.widgets.get("_tr_status").text()
    assert status.endswith(f" · {DRIFT_NOTE}") and NO_STEP_NOTE not in status
    texts = _inspector_texts_of_nucleus_1_at_02h00m(qtbot, ctx)
    assert "Z position" in texts and "12.5 µm (plane 6 of 10)" in texts
    _no_builder_raised(caplog)


def test_a_volume_run_with_no_recorded_z_step_says_so_in_the_status_and_the_inspector(qtbot, viewer_app, tmp_path, caplog):
    app, _ds = _volume_app(viewer_app, tmp_path, caplog, z_step_um=None)
    ctx = _open_tracking(qtbot, app, "table")
    header, rows = _table(ctx)
    assert ctx.widgets.get("_tr_status").text().endswith(f" · {NO_STEP_NOTE} · {DRIFT_NOTE}")
    assert dict((r[header.index("Track")], r[header.index("Path (µm)")]) for r in rows)["1"] == "16.5"     # XY only: 22 px of 0.75 µm
    texts = _inspector_texts_of_nucleus_1_at_02h00m(qtbot, ctx)
    assert "plane 6 of 10 · Z step not recorded" in texts
    _no_builder_raised(caplog)
