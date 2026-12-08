"""Row C3 + C4: the track store and the cache projector that joins tracks onto the per-cell frames.

Every test builds J13's tracked dataset (``tests/fixtures/tracked_dataset.py``) and loads it through
``tests/_minimal_shell.py::load_dataset`` with the projector registered. The Tracking feature's descriptor does not
exist yet, so the projector is registered the way the row prescribes: ``_register_cache_projectors`` is handed a
stand-in registry whose ``get("Tracking")`` answers, and the test asserts the projector list.

Field 1 and field 2 of J13's wells reuse the same ``nucleus_id`` at the same timepoints, so a join that forgets the
field cannot pass the named-cell assertions: nucleus 3 at ``02h00m`` is track 6 (parent 2) in field ``001`` and
track 15 (parent 11) in field ``002``.
"""

from __future__ import annotations

import json
import shutil
import zipfile
from pathlib import Path

import pandas as pd
import pytest

from pipeline import track_tables as tt
from tests._minimal_shell import load_dataset, minimal_shell
from tests.fixtures.tracked_dataset import SCHEMA, SEPARATOR, build_tracked_dataset

pytest.importorskip("tifffile")

TP4 = "02h00m"  # timepoint index 4, where nucleus 3 is born from nucleus 2
STALE_TEXT = "Tracks: 1 well(s) have fields whose tracks are out of date and are not shown (A01)."
UNVERIFIED_TEXT = "Tracks: 1 well(s) cannot be checked because the image archive is not here (A01)."
UNREADABLE_TEXT = "Tracks: 1 well(s) have tracking files that cannot be read (A01)."


class _Registry:
    """What ``_register_cache_projectors`` is given: ``get`` answers for ``Tracking`` or not."""

    def __init__(self, has_tracking: bool):
        self.has_tracking = has_tracking

    def get(self, name):
        return object() if name == "Tracking" and self.has_tracking else None


@pytest.fixture(autouse=False)
def projector():
    """The test registers the track projector itself (``_open``); the app's own registration is put back after."""
    from review.features.registry import build_feature_registry

    yield
    build_feature_registry()


@pytest.fixture(autouse=False)
def clean_memo():
    from review.data import track_store

    track_store.clear_memo()
    yield track_store
    track_store.clear_memo()


class _Spy:
    def __init__(self):
        self.toasts: list[tuple[str, dict]] = []
        self.statuses: list[str] = []


def _open(qtbot, monkeypatch, root: Path, *, tracking: bool = True):
    """A minimal shell with *root*'s ``out`` loaded, and the notifications it sent recorded."""
    ctx, window = minimal_shell(qtbot)
    window._ctx, window._app_state, window._features = ctx, ctx.state, ctx.features
    spy = _Spy()
    monkeypatch.setattr(ctx.notify, "toast", lambda text, **kw: spy.toasts.append((text, kw)))
    monkeypatch.setattr(ctx.notify, "set_status", lambda text, *a, **kw: spy.statuses.append(text))
    # after the shell: building a registry registers the projectors afresh, and the app's own has no Tracking yet
    from review.features.registry import _register_cache_projectors

    _register_cache_projectors(_Registry(tracking))
    load_dataset(ctx, root / "out")
    return ctx, spy


def _build(tmp_path, **kwargs):
    kwargs.setdefault("wells", ("A01", "B01"))
    return build_tracked_dataset(tmp_path / "ds", **kwargs)


def _cell(frame: pd.DataFrame, fov: str, timepoint: str, nucleus: int) -> pd.Series:
    """The one row of a loaded frame (its ``fov`` already normalised by the loader) for a cell."""
    hit = frame[(frame["fov"].astype(str) == fov) & (frame["timepoint"].astype(str) == timepoint)
                & (frame["nucleus_id"] == nucleus)]
    assert len(hit) == 1, f"{len(hit)} rows for the cell {(fov, timepoint, nucleus)}"
    return hit.iloc[0]


def _rewrite_label(zip_path: Path, member_part: str) -> None:
    """Replace one label member's bytes, leaving every other member and the member's name as they were."""
    with zipfile.ZipFile(zip_path) as source:
        members = [(i.filename, source.read(i.filename)) for i in source.infolist()]
    hit = [name for name, _ in members if member_part in name and name.endswith("_labels.tif")]
    assert len(hit) == 1, hit
    with zipfile.ZipFile(zip_path, "w") as out:
        for name, data in members:
            out.writestr(name, data + b"\0" if name == hit[0] else data)


def _info(root: Path) -> dict:
    return json.loads((root / "out" / "pipeline_info.json").read_text())


# ── summary and the sentences ────────────────────────────────────────────────────────────────────────────


def test_summary_on_the_worked_examples():
    from review.data.track_join import summary

    assert summary(["A01"], [], []) == STALE_TEXT
    assert summary(["A01", "B03"], ["C02"], []) == (
        "Tracks: 2 well(s) have fields whose tracks are out of date and are not shown (A01, B03). "
        "1 well(s) cannot be checked because the image archive is not here (C02)."
    )
    assert summary([], [], ["A01"]) == UNREADABLE_TEXT
    assert summary([], ["A01"], []) == UNVERIFIED_TEXT
    # all three, in the order stale, unverified, unreadable
    assert summary(["A01"], ["B01"], ["C01"]).split(". ")[1].startswith("1 well(s) cannot be checked")
    assert summary([], [], []) == ""


def test_summary_names_five_wells_and_counts_the_rest():
    from review.data.track_join import summary

    seven = [f"{r}01" for r in "ABCDEFG"]
    assert summary(seven, [], []) == (
        "Tracks: 7 well(s) have fields whose tracks are out of date and are not shown "
        "(A01, B01, C01, D01, E01, and 2 more)."
    )
    six = seven[:6]
    assert summary([], six, []).endswith("(A01, B01, C01, D01, E01, and 1 more).")
    assert summary([], seven[:5], []).endswith("(A01, B01, C01, D01, E01).")


# ── (1) a named cell, on the lazy path and from the parquet cache ────────────────────────────────────────


def _assert_named_cells(frame: pd.DataFrame) -> None:
    one = _cell(frame, "1", TP4, 3)
    assert (one["track_id"], one["parent_track_id"], one["root_track_id"], one["generation"]) == (6, 2, 2, 1)
    assert (one["track_n_cells"], bool(one["spans_movie"]), one["step_px"]) == (4, False, 4.0)
    two = _cell(frame, "2", TP4, 3)
    assert (two["track_id"], two["parent_track_id"], two["root_track_id"], two["generation"]) == (15, 11, 11, 1)
    # nucleus 1 walks 2 px a step along its row for the whole movie: the same cell address, two different tracks
    assert [_cell(frame, f, TP4, 1)["track_id"] for f in ("1", "2")] == [1, 10]
    assert _cell(frame, "1", TP4, 1)["step_px"] == 2.0
    assert bool(_cell(frame, "1", TP4, 1)["spans_movie"]) is True


def test_a_named_cell_has_the_track_the_fixture_gives_it(qtbot, monkeypatch, tmp_path, projector, clean_memo):
    from review.data.data_loading import get_rows

    ds = _build(tmp_path)
    ctx, _ = _open(qtbot, monkeypatch, ds.root)
    _assert_named_cells(ctx.state.dataset.cache["A01"])
    # the lazy path: the cache forgot the well and get_rows reads and projects it again
    del ctx.state.dataset.cache["A01"]
    _assert_named_cells(get_rows(ctx, "A01"))
    # the second open of the same dataset reads the parquet cache the first one wrote
    ctx2, _ = _open(qtbot, monkeypatch, ds.root)
    _assert_named_cells(ctx2.state.dataset.cache["A01"])


def test_the_columns_and_dtypes_every_page_relies_on(qtbot, monkeypatch, tmp_path, projector, clean_memo):
    from review.data.track_join import TRACK_COLUMNS

    ds = _build(tmp_path)
    ctx, _ = _open(qtbot, monkeypatch, ds.root)
    frame = ctx.state.dataset.cache["A01"]
    assert TRACK_COLUMNS == ("track_id", "parent_track_id", "root_track_id", "generation", "track_n_cells",
                             "spans_movie", "step_px", "track_edited")
    assert [str(frame[c].dtype) for c in TRACK_COLUMNS] == [
        "Int64", "Int64", "Int64", "Int64", "Int64", "boolean", "float64", "bool"]
    # nothing but the tracks' columns was added, and the frame's own fov stays as the loader wrote it
    assert set(frame["fov"].astype(str)) == {"1", "2"}
    # a root track has no parent, and a cell with no predecessor has no step: empty, not zero
    first = _cell(frame, "1", "00h00m", 1)
    assert pd.isna(first["parent_track_id"]) and pd.isna(first["step_px"])
    assert first["track_id"] == 1


# ── (2) the frame is never reordered or resized ──────────────────────────────────────────────────────────


def test_a_cell_the_links_lack_changes_neither_length_nor_order(qtbot, monkeypatch, tmp_path, projector,
                                                                clean_memo):
    from review.data.track_join import apply_tracks_to_cache

    ds = _build(tmp_path)
    tracks_dir = ds.out_dir / "tracks"
    record = tt.read_record(tt.record_path(tracks_dir, "A01"))
    links = tt.read_links(tt.links_path(tracks_dir, "A01"))
    # nucleus 9 is a track of one cell that nothing links to, so removing its row leaves a consistent table
    dropped = (links["fov"] == "001") & (links["nucleus_id"] == 9)
    assert int(dropped.sum()) == 1
    kept = links[~dropped].reset_index(drop=True)
    derived = tt.derive_track_columns(kept, record["timepoints"],
                                      field_timepoints={f: e["timepoints"] for f, e in record["fields"].items()})
    table = tt.track_table(derived, well_timepoints=record["timepoints"], fields=record["fields"])
    tt.write_well_tracks(tracks_dir, "A01", derived, table, record)

    ctx, _ = _open(qtbot, monkeypatch, ds.root)
    frame = ctx.state.dataset.cache["A01"]
    # a non-default, shuffled, repeated-free index: a merge would hand back 0..n-1
    frame.index = pd.Index(range(len(frame) * 3, 0, -3))
    before_index, before_ids = frame.index.copy(), frame["nucleus_id"].tolist()
    assert apply_tracks_to_cache(ctx, "A01") == []
    assert frame.index.equals(before_index)
    assert frame["nucleus_id"].tolist() == before_ids
    gone = _cell(frame, "1", "01h30m", 9)
    assert pd.isna(gone["track_id"]) and pd.isna(gone["step_px"]) and pd.isna(gone["spans_movie"])
    # the cell beside it (nucleus 8, same field and time) is joined; 9 was the 5th track, so 8 is still 4
    assert _cell(frame, "1", "01h30m", 8)["track_id"] == 4


# ── (3) a stale field is not joined ──────────────────────────────────────────────────────────────────────


def test_a_stale_field_is_not_joined_and_is_said_once(qtbot, monkeypatch, tmp_path, projector, clean_memo):
    from review.data.track_join import apply_tracks_to_cache, report_unreported

    ds = _build(tmp_path)
    _rewrite_label(ds.out_dir / "A01_out.zip", "_A01_002_00h00m_labels")
    ctx, spy = _open(qtbot, monkeypatch, ds.root)
    frame = ctx.state.dataset.cache["A01"]
    second = frame[frame["fov"].astype(str) == "2"]
    first = frame[frame["fov"].astype(str) == "1"]
    assert len(second) > 0 and second["track_id"].isna().all() and second["step_px"].isna().all()
    assert first["track_id"].notna().all()
    assert _cell(frame, "1", TP4, 3)["track_id"] == 6
    # the other well is untouched by A01's stale field
    assert ctx.state.dataset.cache["B01"]["track_id"].notna().all()

    from review.data.track_join import load_for

    tracks = load_for(ctx, "A01")
    assert tracks.field_states == {"001": "tracked", "002": "stale"}
    assert set(tracks.links["fov"]) == {"001"} and set(tracks.table["fov"]) == {"001"}

    assert spy.toasts == [] and spy.statuses == []        # loading and projecting said nothing
    assert report_unreported(ctx) == STALE_TEXT
    apply_tracks_to_cache(ctx)
    apply_tracks_to_cache(ctx, "A01")
    assert report_unreported(ctx) == ""                   # once per memo entry
    assert [text for text, _ in spy.toasts] == [STALE_TEXT]
    assert spy.toasts[0][1] == {"kind": "warn", "msec": 9000}
    assert spy.statuses == [STALE_TEXT]


def test_a_stale_earlier_field_leaves_the_later_fields_ids_as_written(qtbot, monkeypatch, tmp_path, projector,
                                                                      clean_memo):
    """Field 001 is stale: field 002 keeps 10..21, not a renumbering from 1, which no file on disk agrees with."""
    ds = _build(tmp_path)
    _rewrite_label(ds.out_dir / "A01_out.zip", "_A01_001_00h00m_labels")
    ctx, _ = _open(qtbot, monkeypatch, ds.root)
    frame = ctx.state.dataset.cache["A01"]
    assert frame[frame["fov"].astype(str) == "1"]["track_id"].isna().all()
    assert _cell(frame, "2", TP4, 3)["track_id"] == 15
    assert sorted(set(frame["track_id"].dropna())) == list(range(10, 22))


# ── (4) the archive is gone ──────────────────────────────────────────────────────────────────────────────


def test_without_the_archive_every_field_is_unverified_and_joined(qtbot, monkeypatch, tmp_path, projector,
                                                                  clean_memo):
    from review.data.track_join import load_for, report_unreported

    ds = _build(tmp_path)
    (ds.out_dir / "A01_out.zip").unlink()
    ctx, spy = _open(qtbot, monkeypatch, ds.root)
    frame = ctx.state.dataset.cache["A01"]
    assert "track_id" in frame.columns and frame["track_id"].notna().all()
    assert _cell(frame, "1", TP4, 3)["track_id"] == 6
    assert load_for(ctx, "A01").field_states == {"001": "unverified", "002": "unverified"}
    assert report_unreported(ctx) == UNVERIFIED_TEXT
    assert [text for text, _ in spy.toasts] == [UNVERIFIED_TEXT]


# ── (5) a newer format ───────────────────────────────────────────────────────────────────────────────────


def test_a_newer_record_is_unreadable_and_named(qtbot, monkeypatch, tmp_path, projector, clean_memo):
    from review.data.track_join import apply_tracks_to_cache, load_for, report_unreported
    from review.data.track_store import well_kind

    ds = _build(tmp_path)
    path = tt.record_path(ds.out_dir / "tracks", "A01")
    record = json.loads(path.read_text())
    record["format_version"] = tt.RECORD_FORMAT_VERSION + 1
    path.write_text(json.dumps(record))
    ctx, spy = _open(qtbot, monkeypatch, ds.root)
    tracks = load_for(ctx, "A01")
    assert well_kind(tracks) == ("unreadable", "made by a newer All-Well")
    assert tracks.record == {"unreadable": "made by a newer All-Well"}
    assert apply_tracks_to_cache(ctx, "A01") == ["A01"]
    frame = ctx.state.dataset.cache["A01"]
    assert "track_id" in frame.columns and frame["track_id"].isna().all()
    assert report_unreported(ctx) == UNREADABLE_TEXT
    assert [text for text, _ in spy.toasts] == [UNREADABLE_TEXT]


def test_a_missing_links_file_and_a_broken_one_are_unreadable_with_their_reason(qtbot, monkeypatch, tmp_path,
                                                                                projector, clean_memo):
    from review.data.track_store import load_well_tracks, well_kind

    ds = _build(tmp_path)
    tt.links_path(ds.out_dir / "tracks", "A01").unlink()
    tt.links_path(ds.out_dir / "tracks", "B01").write_bytes(b"not a gzip file")
    one = load_well_tracks(ds.out_dir, "A01", schema=SCHEMA, sep=SEPARATOR)
    assert well_kind(one) == ("unreadable", "the links file is missing")
    two = load_well_tracks(ds.out_dir, "B01", schema=SCHEMA, sep=SEPARATOR)
    kind, reason = well_kind(two)
    assert kind == "unreadable" and reason.startswith("B01_links.csv.gz cannot be read as a gzipped CSV")


# ── (6) the launcher's own "not tracked" record ──────────────────────────────────────────────────────────


def test_a_not_tracked_record_is_untracked_with_its_reason_and_no_toast(qtbot, monkeypatch, tmp_path, projector,
                                                                        clean_memo):
    from review.data.track_join import apply_tracks_to_cache, load_for, report_unreported
    from review.data.track_store import well_kind

    ds = _build(tmp_path)
    tracks_dir = ds.out_dir / "tracks"
    for maker in (tt.links_path, tt.tracks_path):
        maker(tracks_dir, "A01").unlink()
    reason = "the tracking environment is not ready on this host (run Bootstrap)"
    tt.record_path(tracks_dir, "A01").write_text(json.dumps({
        "format_version": 1, "well": "A01", "timepoints": [], "provenance": {}, "parameters": {}, "columns": {},
        "fields": {}, "not_tracked": {"status": "skipped", "reason": reason}}))
    ctx, spy = _open(qtbot, monkeypatch, ds.root)
    assert well_kind(load_for(ctx, "A01")) == ("untracked", reason)
    assert apply_tracks_to_cache(ctx, "A01") == []
    assert ctx.state.dataset.cache["A01"]["track_id"].isna().all()
    assert report_unreported(ctx) == ""
    assert spy.toasts == [] and spy.statuses == []


def test_a_well_with_no_record_is_untracked_with_no_reason(qtbot, monkeypatch, tmp_path, projector, clean_memo):
    from review.data.track_join import load_for
    from review.data.track_store import well_kind

    ds = _build(tmp_path, untracked=("B01",))
    ctx, spy = _open(qtbot, monkeypatch, ds.root)
    tracks = load_for(ctx, "B01")
    assert tracks.record is None and well_kind(tracks) == ("untracked", "")
    assert ctx.state.dataset.cache["B01"]["track_id"].isna().all()
    assert spy.toasts == []


# ── (7) any spelling of the well, and no prefix matching ─────────────────────────────────────────────────


def test_files_named_a1_join_a01_and_the_neighbour_a10_gets_nothing(qtbot, monkeypatch, tmp_path, projector,
                                                                    clean_memo):
    ds = _build(tmp_path, wells=("A01", "A10"), untracked=("A10",))
    out = ds.out_dir
    (out / "measurements_A01.csv").rename(out / "measurements_A1.csv")
    (out / "A01_out.zip").rename(out / "A1_out.zip")
    for name in ("links.csv.gz", "tracks.csv.gz", "record.json"):
        (out / "tracks" / f"A01_{name}").rename(out / "tracks" / f"A1_{name}")
    ctx, spy = _open(qtbot, monkeypatch, ds.root)
    assert set(ctx.state.dataset.cache.keys()) == {"A01", "A10"}
    assert _cell(ctx.state.dataset.cache["A01"], "1", TP4, 3)["track_id"] == 6
    assert ctx.state.dataset.cache["A10"]["track_id"].isna().all()
    from review.data.track_join import report_unreported

    assert report_unreported(ctx) == ""   # the archive was found under its spelling too: nothing is unverified
    assert spy.toasts == []


# ── (8) the raw field token survives the normalised join ─────────────────────────────────────────────────


def test_the_field_tokens_the_store_holds_are_the_raw_ones(qtbot, monkeypatch, tmp_path, projector, clean_memo):
    from review.data.track_join import load_for

    ds = _build(tmp_path)
    ctx, _ = _open(qtbot, monkeypatch, ds.root)
    frame = ctx.state.dataset.cache["A01"]
    assert set(frame["fov"].astype(str)) == {"1", "2"}             # the loader normalised the frame
    assert _cell(frame, "1", TP4, 3)["track_id"] == 6              # and the join still found the cell
    tracks = load_for(ctx, "A01")
    assert set(tracks.links["fov"]) == {"001", "002"}
    assert set(tracks.table["fov"]) == {"001", "002"}
    assert tracks.field_states == {"001": "tracked", "002": "tracked"}
    assert set(tracks.record["fields"]) == {"001", "002"}


# ── (9) the memo ─────────────────────────────────────────────────────────────────────────────────────────


def test_a_well_is_read_once_until_a_file_changes(tmp_path, monkeypatch, clean_memo):
    from review.data import track_store

    ds = _build(tmp_path)
    reads = []
    real = tt.read_links
    monkeypatch.setattr(tt, "read_links", lambda path: reads.append(path) or real(path))
    one = track_store.load_well_tracks(ds.out_dir, "A01", schema=SCHEMA, sep=SEPARATOR)
    two = track_store.load_well_tracks(ds.out_dir, "A01", schema=SCHEMA, sep=SEPARATOR)
    assert two is one and len(reads) == 1
    tt.edits_path(ds.out_dir / "tracks", "A01").write_text(json.dumps({"format_version": 1, "ops": []}))
    three = track_store.load_well_tracks(ds.out_dir, "A01", schema=SCHEMA, sep=SEPARATOR)
    assert three is not one and len(reads) == 2
    # invalidate drops the entry even when no file moved
    track_store.invalidate(ds.out_dir, "A01")
    assert track_store.load_well_tracks(ds.out_dir, "A01", schema=SCHEMA, sep=SEPARATOR) is not three
    assert len(reads) == 3


def test_a_changed_archive_rebuilds_the_entry(tmp_path, clean_memo):
    from review.data import track_store

    ds = _build(tmp_path)
    before = track_store.load_well_tracks(ds.out_dir, "A01", schema=SCHEMA, sep=SEPARATOR)
    assert set(before.field_states.values()) == {"tracked"}
    _rewrite_label(ds.out_dir / "A01_out.zip", "_A01_001_00h00m_labels")
    after = track_store.load_well_tracks(ds.out_dir, "A01", schema=SCHEMA, sep=SEPARATOR)
    assert after.field_states == {"001": "stale", "002": "tracked"}


def test_the_memo_is_bounded_by_rows_and_keeps_the_newest(tmp_path, monkeypatch, clean_memo):
    from review.data import track_store

    ds = _build(tmp_path)
    monkeypatch.setattr(track_store, "MEMO_MAX_ROWS", 1)
    track_store.load_well_tracks(ds.out_dir, "A01", schema=SCHEMA, sep=SEPARATOR)
    track_store.load_well_tracks(ds.out_dir, "B01", schema=SCHEMA, sep=SEPARATOR)
    assert list(track_store._MEMO) == [(str(ds.out_dir.resolve()), "B01")]
    # one entry always stays, however large
    track_store.load_well_tracks(ds.out_dir, "A01", schema=SCHEMA, sep=SEPARATOR)
    assert list(track_store._MEMO) == [(str(ds.out_dir.resolve()), "A01")]


def test_a_recently_used_entry_outlives_an_older_one(tmp_path, monkeypatch, clean_memo):
    from review.data import track_store

    ds = _build(tmp_path, wells=("A01", "B01", "C01"))
    load = lambda w: track_store.load_well_tracks(ds.out_dir, w, schema=SCHEMA, sep=SEPARATOR)  # noqa: E731
    rows = len(load("A01").links)
    load("B01")
    load("A01")                       # A01 is now the newest, B01 the oldest
    monkeypatch.setattr(track_store, "MEMO_MAX_ROWS", 2 * rows + 1)
    load("C01")
    assert list(track_store._MEMO) == [(str(ds.out_dir.resolve()), "A01"), (str(ds.out_dir.resolve()), "C01")]


# ── (12) the memo is not kept across datasets ────────────────────────────────────────────────────────────


def test_clear_memo_keeps_only_the_named_folder(tmp_path, clean_memo):
    from review.data import track_store

    first = build_tracked_dataset(tmp_path / "one", wells=("A01",))
    second = build_tracked_dataset(tmp_path / "two", wells=("A01",))
    for ds in (first, second):
        track_store.load_well_tracks(ds.out_dir, "A01", schema=SCHEMA, sep=SEPARATOR)
    assert {k[0] for k in track_store._MEMO} == {str(first.out_dir.resolve()), str(second.out_dir.resolve())}
    track_store.clear_memo(keep=str(second.out_dir))
    assert {k[0] for k in track_store._MEMO} == {str(second.out_dir.resolve())}
    track_store.clear_memo()
    assert not track_store._MEMO


# ── announcing, once per entry ───────────────────────────────────────────────────────────────────────────


def test_take_unreported_speaks_once_per_entry_and_again_after_a_rebuild(tmp_path, clean_memo):
    from review.data import track_store

    ds = _build(tmp_path)
    load = lambda w: track_store.load_well_tracks(ds.out_dir, w, schema=SCHEMA, sep=SEPARATOR)  # noqa: E731
    load("A01")
    assert track_store.take_unreported(ds.out_dir, "A01") is None            # a good well says nothing
    assert track_store.take_unreported(ds.out_dir, "nowhere") is None
    _rewrite_label(ds.out_dir / "A01_out.zip", "_A01_002_00h00m_labels")
    load("A01")
    assert track_store.take_unreported(ds.out_dir, "A01") == STALE_TEXT
    assert track_store.take_unreported(ds.out_dir, "A01") is None
    load("A01")                                                              # a memo hit does not re-arm it
    assert track_store.take_unreported(ds.out_dir, "A01") is None
    (ds.out_dir / "A01_out.zip").unlink()                                    # the entry is rebuilt: it speaks again
    load("A01")
    assert track_store.take_unreported(ds.out_dir, "A01") == UNVERIFIED_TEXT


# ── the schema comes from the dataset, or from the record when it has none ───────────────────────────────


def test_a_dataset_without_a_schema_uses_the_one_the_record_was_made_with(qtbot, monkeypatch, tmp_path, projector,
                                                                          clean_memo):
    from review.data import track_store
    from review.data.track_join import load_for

    ds = _build(tmp_path)
    ctx, _ = _open(qtbot, monkeypatch, ds.root)
    ctx.state.dataset.pipeline_info = {k: v for k, v in _info(ds.root).items() if k not in ("schema", "separator")}
    track_store.clear_memo()
    assert load_for(ctx, "A01").field_states == {"001": "tracked", "002": "tracked"}


# ── registration ─────────────────────────────────────────────────────────────────────────────────────────


def test_the_projector_is_registered_only_when_the_registry_has_tracking():
    from review.data.cache_projectors import iter_cache_projectors, iter_projector_declarations
    from review.features.registry import _register_cache_projectors, build_feature_registry

    try:
        _register_cache_projectors(_Registry(False))
        absent = [p.__name__ for p in iter_cache_projectors()]
        assert "apply_tracks_to_cache" not in absent
        assert "apply_mask_edits_to_cache" not in absent
        assert "apply_field_exclusions_to_cache" in absent    # the inclusion layers are unconditional

        _register_cache_projectors(_Registry(True))
        present = [p.__name__ for p in iter_cache_projectors()]
        assert present.count("apply_tracks_to_cache") == 1
        # the feature's two projectors are the only difference; the mask edits' is the first (test_tracking_mask_projector)
        assert [n for n in present if n not in ("apply_tracks_to_cache", "apply_mask_edits_to_cache")] == absent
        (declared,) = [cols for fn, cols in iter_projector_declarations() if fn.__name__ == "apply_tracks_to_cache"]
        assert tuple(declared(None, "A01")) == ()
    finally:
        build_feature_registry()


def test_the_real_registry_still_registers_every_inclusion_layer():
    from review.data.cache_projectors import iter_cache_projectors
    from review.features.registry import build_feature_registry

    build_feature_registry()
    names = {p.__name__ for p in iter_cache_projectors()}
    assert {"apply_qc_to_cache", "apply_crop_to_cache", "apply_curation_to_cache"} <= names


# ── a narrow read gets the columns too ───────────────────────────────────────────────────────────────────


def test_a_narrow_read_carries_the_track_columns(qtbot, monkeypatch, tmp_path, projector, clean_memo):
    from review.data.narrow_rows import narrow_rows

    ds = _build(tmp_path)
    ctx, _ = _open(qtbot, monkeypatch, ds.root)
    full = ctx.state.dataset.cache["A01"]
    del ctx.state.dataset.cache["A01"]          # a held well would be returned whole
    narrow = narrow_rows(ctx, "A01", ["gfp_mean_intensity"])
    assert "A01" not in ctx.state.dataset.cache
    assert set(narrow.columns) < set(full.columns)             # it really was a narrow read, not the whole frame
    assert "dapi_mean_intensity" not in narrow.columns
    one = _cell(narrow, "1", TP4, 3)
    assert (one["track_id"], one["parent_track_id"]) == (6, 2)
    assert _cell(narrow, "2", TP4, 3)["track_id"] == 15


def test_the_modules_name_no_feature_package():
    root = Path(__file__).resolve().parent.parent / "review" / "data"
    for name in ("track_store.py", "track_join.py"):
        assert "review.features" not in (root / name).read_text(), name


# ── the projector never speaks; the window thread does ───────────────────────────────────────────────────


def test_a_projector_run_on_a_worker_says_nothing_and_leaves_the_sentence_for_the_window(
        qtbot, monkeypatch, tmp_path, projector, clean_memo):
    import threading

    from review.data import track_store
    from review.data.track_join import apply_tracks_to_cache

    ds = _build(tmp_path)
    _rewrite_label(ds.out_dir / "A01_out.zip", "_A01_002_00h00m_labels")
    ctx, spy = _open(qtbot, monkeypatch, ds.root)
    results = []
    worker = threading.Thread(target=lambda: results.append(apply_tracks_to_cache(ctx)))
    worker.start()
    worker.join(30)
    assert results == [[]]
    assert spy.toasts == [] and spy.statuses == []
    # the window thread's report is still to come, and comes once
    assert track_store.take_unreported(ds.out_dir, "A01") == STALE_TEXT
    assert track_store.take_unreported(ds.out_dir, "A01") is None


# ── field tokens that are one field once normalised ──────────────────────────────────────────────────────


def test_two_field_tokens_that_normalise_alike_make_the_well_unreadable_naming_both(
        qtbot, monkeypatch, tmp_path, projector, clean_memo):
    from review.data.track_join import apply_tracks_to_cache, load_for, report_unreported
    from review.data.track_store import well_kind

    ds = _build(tmp_path)
    path = tt.record_path(ds.out_dir / "tracks", "A01")
    record = json.loads(path.read_text())
    record["fields"]["1"] = dict(record["fields"]["001"])
    path.write_text(json.dumps(record))
    ctx, _ = _open(qtbot, monkeypatch, ds.root)
    assert well_kind(load_for(ctx, "A01")) == (
        "unreadable", "the fields '001' and '1' are the same field once normalised")
    assert apply_tracks_to_cache(ctx, "A01") == ["A01"]
    assert ctx.state.dataset.cache["A01"]["track_id"].isna().all()
    assert report_unreported(ctx) == UNREADABLE_TEXT


# ── a frame with no fov column ───────────────────────────────────────────────────────────────────────────


def test_a_frame_without_fov_is_not_joined_when_the_well_has_two_fields(qtbot, monkeypatch, tmp_path, projector,
                                                                         clean_memo, caplog):
    from review.data.track_join import apply_tracks_to_cache

    ds = _build(tmp_path)
    ctx, _ = _open(qtbot, monkeypatch, ds.root)
    frame = ctx.state.dataset.cache["A01"]
    frame.drop(columns=["fov"], inplace=True)
    with caplog.at_level("WARNING", logger="review"):
        assert apply_tracks_to_cache(ctx, "A01") == ["A01"]
    assert len(frame) == 96 and frame["track_id"].isna().all() and frame["step_px"].isna().all()
    assert "the well has 2 tracked fields" in caplog.text


def test_a_frame_without_fov_is_joined_when_the_well_has_one_field(qtbot, monkeypatch, tmp_path, projector,
                                                                    clean_memo):
    from review.data.track_join import apply_tracks_to_cache

    ds = build_tracked_dataset(tmp_path / "one", wells=("A01",), fovs=("001",), gap_fov=None)
    ctx, _ = _open(qtbot, monkeypatch, ds.root)
    frame = ctx.state.dataset.cache["A01"]
    frame.drop(columns=["fov"], inplace=True)
    assert apply_tracks_to_cache(ctx, "A01") == []
    hit = frame[(frame["timepoint"].astype(str) == TP4) & (frame["nucleus_id"] == 3)]
    assert hit["track_id"].tolist() == [6] and hit["parent_track_id"].tolist() == [2]


# ── an image archive that cannot be opened ───────────────────────────────────────────────────────────────


def test_a_broken_image_archive_leaves_the_tracks_unverified_and_says_so(qtbot, monkeypatch, tmp_path, projector,
                                                                          clean_memo, caplog):
    from review.data.track_join import load_for, report_unreported

    ds = _build(tmp_path)
    (ds.out_dir / "A01_out.zip").write_bytes(b"this is not a zip archive")
    with caplog.at_level("WARNING", logger="review"):
        ctx, _ = _open(qtbot, monkeypatch, ds.root)
    assert load_for(ctx, "A01").field_states == {"001": "unverified", "002": "unverified"}
    assert ctx.state.dataset.cache["A01"]["track_id"].notna().all()
    assert "the image archive cannot be opened" in caplog.text
    assert report_unreported(ctx) == UNVERIFIED_TEXT      # "...because the image archive is not here"


# ── the memo: key, cost, signature ───────────────────────────────────────────────────────────────────────


def test_a_relative_path_and_the_absolute_one_share_an_entry(tmp_path, clean_memo):
    from review.data import track_store

    ds = _build(tmp_path)
    detour = ds.out_dir / ".." / "out"
    one = track_store.load_well_tracks(ds.out_dir, "A01", schema=SCHEMA, sep=SEPARATOR)
    assert track_store.load_well_tracks(detour, "A01", schema=SCHEMA, sep=SEPARATOR) is one
    assert len(track_store._MEMO) == 1


def test_a_warm_call_lists_no_folder_and_a_cold_one_does(tmp_path, monkeypatch, clean_memo):
    from review.data import track_store

    ds = _build(tmp_path)
    listings = []
    real = Path.iterdir
    monkeypatch.setattr(Path, "iterdir", lambda self: listings.append(self) or real(self))
    track_store.load_well_tracks(ds.out_dir, "A01", schema=SCHEMA, sep=SEPARATOR)
    assert len(listings) > 0
    listings.clear()
    track_store.load_well_tracks(ds.out_dir, "A01", schema=SCHEMA, sep=SEPARATOR)
    assert listings == []
    # an untracked well is a warm hit too
    track_store.load_well_tracks(ds.out_dir, "Z99", schema=SCHEMA, sep=SEPARATOR)
    listings.clear()
    track_store.load_well_tracks(ds.out_dir, "Z99", schema=SCHEMA, sep=SEPARATOR)
    assert listings == []


def _same_size_rewrite(path: Path, old: str, new: str) -> None:
    """Replace *old* by *new* (same length) and put the modification time back, as a rewrite in one tick would."""
    import os

    assert len(old) == len(new)
    before = path.stat()
    path.write_text(path.read_text().replace(old, new))
    os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
    after = path.stat()
    assert (after.st_size, after.st_mtime_ns) == (before.st_size, before.st_mtime_ns)


def test_a_same_size_same_time_rewrite_of_the_record_is_seen(tmp_path, clean_memo):
    from review.data import track_store

    ds = _build(tmp_path)
    one = track_store.load_well_tracks(ds.out_dir, "A01", schema=SCHEMA, sep=SEPARATOR)
    assert one.record["provenance"]["model"] == "fixture"
    _same_size_rewrite(tt.record_path(ds.out_dir / "tracks", "A01"), '"model": "fixture"', '"model": "fixtura"')
    two = track_store.load_well_tracks(ds.out_dir, "A01", schema=SCHEMA, sep=SEPARATOR)
    assert two is not one and two.record["provenance"]["model"] == "fixtura"


def test_a_same_size_same_time_rewrite_of_the_edits_file_is_seen(tmp_path, clean_memo):
    from review.data import track_store

    ds = _build(tmp_path)
    edits = tt.edits_path(ds.out_dir / "tracks", "A01")
    edits.write_text(json.dumps({"format_version": 1, "ops": [], "note": "aaaa"}))
    one = track_store.load_well_tracks(ds.out_dir, "A01", schema=SCHEMA, sep=SEPARATOR)
    _same_size_rewrite(edits, "aaaa", "bbbb")
    assert track_store.load_well_tracks(ds.out_dir, "A01", schema=SCHEMA, sep=SEPARATOR) is not one


def test_a_touched_links_file_is_read_again(tmp_path, clean_memo):
    import os

    from review.data import track_store

    ds = _build(tmp_path)
    one = track_store.load_well_tracks(ds.out_dir, "A01", schema=SCHEMA, sep=SEPARATOR)
    links = tt.links_path(ds.out_dir / "tracks", "A01")
    stamp = links.stat().st_mtime_ns + 5_000_000_000
    os.utime(links, ns=(stamp, stamp))
    assert track_store.load_well_tracks(ds.out_dir, "A01", schema=SCHEMA, sep=SEPARATOR) is not one


def test_another_schema_is_another_entry_with_other_digests(tmp_path, clean_memo):
    from review.data import track_store

    ds = _build(tmp_path)
    one = track_store.load_well_tracks(ds.out_dir, "A01", schema=SCHEMA, sep=SEPARATOR)
    assert set(one.field_states.values()) == {"tracked"}
    other = track_store.load_well_tracks(ds.out_dir, "A01", schema="experiment:channel:well:timepoint:fov",
                                         sep=SEPARATOR)
    assert other is not one and set(other.field_states.values()) == {"stale"}


# ── cases the first version let through ──────────────────────────────────────────────────────────────────


def test_a_field_with_no_label_image_in_the_archive_is_stale_not_tracked(tmp_path, clean_memo):
    from review.data import track_store

    ds = _build(tmp_path)
    path = ds.out_dir / "A01_out.zip"
    with zipfile.ZipFile(path) as source:
        kept = [(i.filename, source.read(i.filename)) for i in source.infolist() if "_A01_002_" not in i.filename]
    with zipfile.ZipFile(path, "w") as out:
        for name, data in kept:
            out.writestr(name, data)
    states = track_store.load_well_tracks(ds.out_dir, "A01", schema=SCHEMA, sep=SEPARATOR).field_states
    assert states == {"001": "tracked", "002": "stale"}


def test_a_cell_with_no_nucleus_id_is_joined_to_nothing(qtbot, monkeypatch, tmp_path, projector, clean_memo):
    from review.data.track_join import apply_tracks_to_cache

    ds = _build(tmp_path)
    ctx, _ = _open(qtbot, monkeypatch, ds.root)
    frame = ctx.state.dataset.cache["A01"]
    frame["nucleus_id"] = frame["nucleus_id"].astype(float)
    row = frame.index[(frame["fov"].astype(str) == "1") & (frame["timepoint"].astype(str) == TP4)
                      & (frame["nucleus_id"] == 3)][0]
    frame.loc[row, "nucleus_id"] = float("nan")     # nucleus 1 is in this field at this timepoint: id 1 exists
    assert apply_tracks_to_cache(ctx, "A01") == []
    assert pd.isna(frame.loc[row, "track_id"]) and pd.isna(frame.loc[row, "step_px"])
    assert frame["track_id"].notna().sum() == len(frame) - 1


def test_load_for_passes_the_datasets_own_schema(qtbot, monkeypatch, tmp_path, projector, clean_memo):
    from review.data.track_join import load_for

    ds = _build(tmp_path)
    ctx, _ = _open(qtbot, monkeypatch, ds.root)
    assert set(load_for(ctx, "A01").field_states.values()) == {"tracked"}
    other = "experiment:channel:well:timepoint:fov"
    ctx.state.dataset.pipeline_info = {**ctx.state.dataset.pipeline_info, "schema": other}
    assert set(load_for(ctx, "A01").field_states.values()) == {"stale"}


def test_colliding_link_keys_are_refused_by_the_join_itself(qtbot, monkeypatch, tmp_path, projector, clean_memo):
    """The store catches colliding tokens, so a table that still collides can only be handed in directly."""
    import dataclasses

    from review.data.track_join import _project_one, load_for

    ds = _build(tmp_path)
    ctx, _ = _open(qtbot, monkeypatch, ds.root)
    tracks = load_for(ctx, "A01")
    twin = tracks.links.iloc[[0]].copy()
    twin["fov"] = pd.array(["1" if twin["fov"].iloc[0] == "001" else "001"], dtype="string")
    clashing = dataclasses.replace(tracks, links=pd.concat([tracks.links, twin], ignore_index=True))
    frame = ctx.state.dataset.cache["A01"].copy()
    try:
        why = _project_one(frame, clashing)
    except Exception as err:    # a guard that is gone surfaces as pandas' own error
        raise AssertionError(f"the join raised {err!r} instead of refusing the table") from err
    assert why == "two cells of the links share a field, timepoint and nucleus id"
    assert frame["track_id"].isna().all()


def test_with_two_spellings_of_a_well_on_disk_its_own_is_the_one_read(tmp_path, clean_memo):
    from review.data import track_store

    ds = _build(tmp_path, wells=("A01",))
    tracks_dir = ds.out_dir / "tracks"
    for name in ("links.csv.gz", "record.json", "tracks.csv.gz"):
        shutil.copy(tracks_dir / f"A01_{name}", tracks_dir / f"A1_{name}")
    tt.record_path(tracks_dir, "A1").write_text(json.dumps({
        "format_version": 1, "well": "A1", "timepoints": [], "provenance": {}, "parameters": {}, "columns": {},
        "fields": {}, "not_tracked": {"status": "skipped", "reason": "the other spelling"}}))
    assert track_store.well_kind(track_store.load_well_tracks(ds.out_dir, "A01", schema=SCHEMA, sep=SEPARATOR)) == (
        "tracked", "")
