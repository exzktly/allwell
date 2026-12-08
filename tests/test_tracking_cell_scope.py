"""Row J1: Share ▸ Save cell data… on the Tracking page writes every included cell that is in a track, of the selected
wells that have usable tracks, at every timepoint.

The scope is what the export reads: ``plot`` names the file (``tracking_cells.csv``), ``wells`` says which wells and under
which group name, ``required_columns`` keeps a well read without the join out, and ``timepoints`` empty is what keeps every
timepoint in.
"""

from __future__ import annotations

import pytest

from tests._minimal_shell import build_page
from tests.fixtures.tracked_dataset import build_tracked_dataset

pytest.importorskip("tifffile")


@pytest.fixture
def page(qtbot, tmp_path):
    from review.data import track_store

    track_store.clear_memo()
    ds = build_tracked_dataset(tmp_path / "ds", wells=("A01", "A02", "B01"), fovs=("001",), gap_fov=None,
                               untracked=("A02",))
    ctx, _window, _frame, _bands = build_page(qtbot, "Tracking", ds.out_dir)
    ctx.state.selection.selected_wells = {"A01", "A02", "B01"}
    yield ctx
    track_store.clear_memo()


def test_the_scope_names_the_page_and_requires_a_track(page):
    from review.features.tracking.cell_scope_compute import NOTE, cell_scope

    scope = cell_scope(page)
    assert scope.required_columns == ("track_id",)
    assert scope.plot == "tracking" and scope.timepoints == () and scope.include_gate is True
    assert scope.notes == (("cells", NOTE),)
    assert NOTE == ("Every cell that is in a track, at every timepoint. "
                    "The page's track filters do not apply to this file.")


def test_only_the_wells_with_usable_tracks_are_in_the_scope(page):
    from review.features.tracking.cell_scope_compute import cell_scope

    assert cell_scope(page).wells == (("A01", "A01"), ("B01", "B01"))


def test_with_no_usable_well_there_is_no_scope_to_export(page):
    from review.features.tracking.cell_scope_compute import cell_scope

    page.state.selection.selected_wells = {"A02"}
    assert cell_scope(page) is None
    page.state.selection.selected_wells = set()
    assert cell_scope(page) is None


def test_a_well_whose_rows_carry_no_track_column_contributes_no_cell(page):
    """``required_columns`` is a presence check (``population_mask``): a well read without the join (the Tracking
    projector absent, or a frame the join could not reach) has no ``track_id`` and writes no rows, while the same well
    with the column writes all of them. A cell inside a joined well whose own ``track_id`` is empty is still written,
    with the track columns empty; the scope does not drop it."""
    from review.data.data_loading import get_rows
    from review.features.export.cell_scope_compute import population_mask
    from review.features.tracking.cell_scope_compute import cell_scope

    scope = cell_scope(page)
    rows = get_rows(page, "A01")
    assert len(rows) == 50 and int(population_mask(rows, scope).sum()) == 50
    assert int(population_mask(rows.drop(columns=["track_id"]), scope).sum()) == 0


def test_a_well_the_page_has_already_judged_is_not_read_again_for_the_scope(page, qtbot, monkeypatch):
    from review.data import track_join
    from review.features.tracking import controller
    from review.features.tracking.cell_scope_compute import cell_scope

    st = page.state.feature_slice("tracking")
    controller.tr_on_selection_changed(page)
    qtbot.waitUntil(lambda: st.bridge is None and st.data is not None and sorted(st.data) == ["A01", "A02", "B01"],
                    timeout=10000)
    calls: list[str] = []
    real = track_join.load_for
    monkeypatch.setattr(track_join, "load_for", lambda c, w: (calls.append(w), real(c, w))[1])
    assert cell_scope(page).wells == (("A01", "A01"), ("B01", "B01"))
    assert calls == []
    # a well the page has not collected is read, which is the memoised read the page itself would make
    st.data = {"A01": st.data["A01"]}
    assert cell_scope(page).wells == (("A01", "A01"), ("B01", "B01"))
    assert sorted(calls) == ["A02", "B01"]
