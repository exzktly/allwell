"""Row K1: a well the run linked again because the tracking record's format changed says so, with what became of its
saved corrections.

Everything goes through the sequence the app runs: the tracking step writes the record, ``track_store`` reads the
well's files and replays the saved corrections over the new links, and the Tracking page's first-visit line is
``take_unreported``'s. The corrections file is left exactly as the user's session wrote it.
"""

from __future__ import annotations

import json

import pytest

from pipeline import track_tables as tt
from pipeline import tracking as trk
from review.data import track_store
from review.persistence.track_edits import append_ops
from tests import _track_well_fixture as wf

pytest.importorskip("tifffile")

SENTENCE = ("Linked again once because the tracking record's format changed (format 1, now 2); "
            "1 saved correction(s) applied, 1 no longer fit.")


@pytest.fixture(autouse=True)
def _fresh_memo():
    track_store.clear_memo()
    yield
    track_store.clear_memo()


def _run(out_dir):
    return trk.main(wf.argv(out_dir / f"{wf.WELL}.zip", out_dir / f"{wf.WELL}_out.zip", out_dir / "tracks"))


def _tracked(tmp_path, monkeypatch):
    wf.install_stubs(monkeypatch)
    wf.build_well(tmp_path)
    assert _run(tmp_path) == 0
    return tmp_path


def _load(out_dir):
    track_store.invalidate(out_dir, wf.WELL)
    return track_store.load_well_tracks(out_dir, wf.WELL, schema=wf.SCHEMA, sep=wf.SEP)


def _cut(out_dir, nucleus):
    sums = tt.frame_checksums(out_dir / f"{wf.WELL}_out.zip", schema=wf.SCHEMA, sep=wf.SEP)
    return {"op": "cut", "cell": ["1", "T3", nucleus], "frames": {"T3": sums[("1", "T3")]}}


def _as_an_earlier_build_wrote_it(out_dir):
    path = tt.record_path(out_dir / "tracks", wf.WELL)
    record = json.loads(path.read_text())
    record["format_version"] = 1
    del record["provenance"]["z"]
    for entry in record["fields"].values():
        del entry["z_planes"], entry["plane_index_by_timepoint"]
    path.write_text(json.dumps(record))


def test_a_format_1_well_relinked_with_two_saved_corrections_says_one_applied_and_one_no_longer_fit(
        tmp_path, monkeypatch, capsys):
    out_dir = _tracked(tmp_path, monkeypatch)
    _as_an_earlier_build_wrote_it(out_dir)
    # nucleus 2 of field 1 at T3 is a cell; nucleus 99 is not, so the second correction no longer fits
    append_ops(out_dir, wf.WELL, [_cut(out_dir, 2), _cut(out_dir, 99)])
    edits_file = tt.edits_path(out_dir / "tracks", wf.WELL)
    saved = edits_file.read_bytes()

    assert _run(out_dir) == 0
    assert "linked again once" in capsys.readouterr().err

    assert tt.read_record(tt.record_path(out_dir / "tracks", wf.WELL)).get("relinked_from_format") == 1
    tracks = _load(out_dir)
    assert (len(tracks.edit_report.applied), len(tracks.edit_report.not_applicable)) == (1, 1)
    assert track_store.relink_note(tracks) == SENTENCE
    assert "relinked" in track_store.problems(tracks)
    # the page's line: the existing sentence for the correction that no longer fits, then the well's own
    assert track_store.take_unreported(out_dir, wf.WELL) == (
        f"Tracks: 1 well(s) have corrections that are not applied ({wf.WELL}). {wf.WELL}: {SENTENCE}")
    assert edits_file.read_bytes() == saved


def test_a_relinked_well_with_no_saved_corrections_says_only_that_it_was_linked_again(tmp_path, monkeypatch):
    out_dir = _tracked(tmp_path, monkeypatch)
    _as_an_earlier_build_wrote_it(out_dir)
    assert _run(out_dir) == 0
    assert track_store.relink_note(_load(out_dir)) == (
        "Linked again once because the tracking record's format changed (format 1, now 2).")


def test_a_well_that_was_never_relinked_says_nothing_of_it(tmp_path, monkeypatch):
    out_dir = _tracked(tmp_path, monkeypatch)
    append_ops(out_dir, wf.WELL, [_cut(out_dir, 2)])
    assert _run(out_dir) == 0                       # a second run at the same format keeps every field
    assert "relinked_from_format" not in tt.read_record(tt.record_path(out_dir / "tracks", wf.WELL))
    tracks = _load(out_dir)
    assert len(tracks.edit_report.applied) == 1
    assert track_store.relink_note(tracks) == ""
    assert "relinked" not in track_store.problems(tracks)
    assert track_store.take_unreported(out_dir, wf.WELL) is None
