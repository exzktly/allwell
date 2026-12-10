"""Row M8: *Discard corrections* of a field removes its outline (mask) corrections as well as its track corrections.

The page is the tracked dataset with two fields (``001`` and ``002``) and its raw images. Operations are written through the
real writers (``apply_track_ops``, ``apply_mask_ops``), the command is the real menu item of the *Correct tracks* button, and
the confirmation is answered the way a person would (``QMessageBox.question`` is replaced by a function that records what it
was asked and returns Yes or No, because a real one blocks forever offscreen). What is read back is both files.
"""

from __future__ import annotations

import json

import numpy as np
import pytest

from tests.test_tracking_edit_path import CUT_AT, DISCARD, _asked, _cut, _menu, _wait
from tests.test_tracking_viewer import _open

pytest.importorskip("tifffile")

FIRST = "00h00m"
QUESTION = ("Discard the corrections of A01 · field 001?\n\n"
            "This removes 2 track corrections and 3 outline corrections of this field. Other fields are not touched, and "
            "what is removed cannot be brought back except by correcting the field again.")


@pytest.fixture(autouse=True)
def clean_memo():
    from review.data import track_store
    from review.features.tracking import _mask_projector

    track_store.clear_memo()
    _mask_projector.forget()
    yield
    track_store.clear_memo()
    _mask_projector.forget()


def _mask(ctx, fov: str, kind: str, timepoint: str = FIRST, **keys) -> dict:
    from review.features.tracking import controller as trc
    from review.features.tracking import editor_tools_compute as tc

    return tc.mask_op(kind, fov, timepoint, trc.frame_stamp(ctx, "A01", fov, timepoint), tc.new_id(), **keys)


def _mask_file(ds) -> list[dict]:
    path = ds.out_dir / "tracks" / "A01_mask_corrections.json"
    return json.loads(path.read_text())["ops"] if path.exists() else []


def _track_file(ds) -> list[dict]:
    path = ds.out_dir / "tracks" / "A01_edits.json"
    return json.loads(path.read_text())["ops"] if path.exists() else []


@pytest.fixture
def edited(qtbot, tmp_path):
    """Field 001 holds 2 track and 3 outline corrections, field 002 holds 1 and 1; returns ``(ctx, state, dataset)``."""
    from review.features.tracking import controller as trc

    ctx, st, ds = _open(qtbot, tmp_path, fovs=("001", "002"))
    assert trc.apply_track_ops(ctx, "A01", [_cut(ds, ("001", CUT_AT, 1), source="app"),
                                            _cut(ds, ("001", "04h00m", 1), source="app"),
                                            _cut(ds, ("002", CUT_AT, 1), source="app")]).applied
    ops = [_mask(ctx, "001", "delete", label=2), _mask(ctx, "001", "delete", label=1),
           _mask(ctx, "001", "delete", "00h30m", label=1), _mask(ctx, "002", "delete", label=2)]
    assert trc.apply_mask_ops(ctx, "A01", ops).applied == tuple(op["id"] for op in ops)
    _wait(qtbot, st)
    qtbot.waitUntil(lambda: st.mask_bridges == [], timeout=20000)
    return ctx, st, ds


def _fields(ops: list[dict]) -> list[str]:
    return sorted({op["fov"] if "fov" in op else (op.get("cell") or op["child"])[0] for op in ops})


def test_discard_removes_the_fields_outline_and_track_corrections_after_asking_with_both_counts(qtbot, edited, monkeypatch):
    """The row's evidence. Withdrawing only the track operations (what the command did before) leaves the field's three
    outline operations in the file and the effective mask without cell 2; and the question names both counts."""
    from review.features.tracking import controller as trc

    ctx, st, ds = edited
    asked = _asked(monkeypatch)
    assert len(_track_file(ds)) == 3 and len(_mask_file(ds)) == 4
    assert 2 not in np.unique(trc.frame_mask(ctx, "A01", "001", FIRST)).tolist()

    _menu(ctx)[DISCARD].trigger()
    assert asked == [("Discard corrections?", QUESTION)]
    _wait(qtbot, st)
    qtbot.waitUntil(lambda: st.mask_bridges == [], timeout=20000)

    assert _fields(_track_file(ds)) == ["002"] and len(_track_file(ds)) == 1, "field 002's track correction survives"
    assert _fields(_mask_file(ds)) == ["002"] and len(_mask_file(ds)) == 1, "field 002's outline correction survives"
    assert 2 in np.unique(trc.frame_mask(ctx, "A01", "001", FIRST)).tolist(), "the erased cell is back in field 001"
    assert 2 not in np.unique(trc.frame_mask(ctx, "A01", "002", FIRST)).tolist(), "field 002 is still edited"
    sentence = "2 track corrections and 3 outline corrections of A01 · field 001 were discarded."
    assert ctx.widgets.get("_tr_roundtrip").status_text() == sentence
    assert ctx.widgets.get("_tr_status").text().endswith(sentence)
    assert DISCARD not in _menu(ctx), "field 001 has none left"


def test_answering_no_removes_nothing(qtbot, edited, monkeypatch):
    ctx, st, ds = edited
    asked = _asked(monkeypatch, "no")
    track_before, mask_before = _track_file(ds), _mask_file(ds)
    _menu(ctx)[DISCARD].trigger()
    qtbot.wait(200)
    assert len(asked) == 1 and _track_file(ds) == track_before and _mask_file(ds) == mask_before


def test_the_other_pages_see_the_discard_through_the_one_refresh_path(qtbot, edited, monkeypatch):
    """The outline half of a discard goes through ``withdraw_mask_ops``, so every page re-reads the well (row M7)."""
    from review.data import data_loading as dl
    from review.features.tracking import _mask_projector as mp

    ctx, st, ds = edited
    refreshed: list[str] = []
    real = mp.refresh_well

    def spy(c, well, **kwargs):
        refreshed.append(well)
        return real(c, well, **kwargs)

    monkeypatch.setattr(mp, "refresh_well", spy)
    _asked(monkeypatch)
    _menu(ctx)[DISCARD].trigger()
    qtbot.waitUntil(lambda: refreshed == ["A01"], timeout=20000)
    rows = dl.get_rows(ctx, "A01")
    removed = int((rows["MaskEdit_Pass"] == 0).sum()) if "MaskEdit_Pass" in rows.columns else 0
    assert removed == 1, f"only field 002's erased cell is still excluded, got {removed}"


def test_a_field_with_only_outline_corrections_is_still_offered_and_says_zero_track_corrections(qtbot, tmp_path, monkeypatch):
    from review.features.tracking import controller as trc

    ctx, st, ds = _open(qtbot, tmp_path, fovs=("001", "002"))
    assert DISCARD not in _menu(ctx)
    op = _mask(ctx, "001", "delete", label=2)
    assert trc.apply_mask_ops(ctx, "A01", [op]).applied == (op["id"],)
    qtbot.waitUntil(lambda: st.mask_bridges == [], timeout=20000)
    asked = _asked(monkeypatch)
    _menu(ctx)[DISCARD].trigger()
    assert "0 track corrections and 1 outline correction of this field" in asked[0][1]
    qtbot.waitUntil(lambda: _mask_file(ds) == [], timeout=10000)
    assert ctx.widgets.get("_tr_roundtrip").status_text() == (
        "0 track corrections and 1 outline correction of A01 · field 001 was discarded.")


def test_a_mask_file_that_cannot_be_rewritten_is_said_after_the_track_corrections_went(qtbot, edited, monkeypatch):
    import review.persistence.mask_edits as mask_file

    ctx, st, ds = edited

    def refuse(*args, **kwargs):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(mask_file, "_write", refuse)
    _asked(monkeypatch)
    _menu(ctx)[DISCARD].trigger()
    _wait(qtbot, st)
    assert _fields(_track_file(ds)) == ["002"]
    assert len(_mask_file(ds)) == 4, "nothing of the outline file was removed"
    assert ctx.widgets.get("_tr_roundtrip").status_text() == (
        "2 track corrections of A01 · field 001 discarded, but the outline corrections could not be: "
        "[Errno 13] Permission denied.")
