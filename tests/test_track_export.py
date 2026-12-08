"""The exchange archive (row F1): ``pipeline.tracking.write_export`` and ``ctc_rows``.

The GEFF writer is the one place ``geff`` is imported (``pipeline.tracking._write_geff``) and the test stack does not
install it, so the fast tests replace that one function with ``tests/_track_well_fixture.stub_write_geff`` and read what
it was given: the graph's node ids, attributes and edges, and the ``extra`` block. The test that writes a real store and
reads it back with ``geff.read`` starts with ``importorskip("geff")`` and skips in CI and in the default local
environment; it was run by hand against geff 1.3.1, zarr 2.18.3 and networkx 3.4.2 (see the row's Evidence).

The dataset is J13's (``tests/fixtures/tracked_dataset.py``), written by the real writers: field ``"001"`` and field
``"002"`` (drift ``[0, -i]``, a failed segmentation at timepoint index 6), with divisions in both. Every expected number
below was derived from that fixture's script by hand, not by calling the code under test.
"""

from __future__ import annotations

import json
import subprocess
import sys
import zipfile
from pathlib import Path

import pandas as pd
import pytest

from pipeline import track_tables as tt
from pipeline import tracking as trk
from util.zip_write import ZipWriteError
from tests import _track_well_fixture as wf
from tests.fixtures.tracked_dataset import build_tracked_dataset

REPO = Path(__file__).resolve().parent.parent
BASE = 1_000_000

FIELD_001_MAN_TRACK = (
    "1 0 11 0\n2 0 3 0\n3 0 5 0\n4 0 6 0\n5 3 3 0\n6 4 7 2\n7 4 11 2\n8 8 11 6\n9 8 11 6\n"
)
# Field 002's segmentation failed at timepoint index 6, so no track crosses it and its tracks are numbered after
# field 001's (10 to 21): the ones that begin at index 7 are roots, not daughters.
FIELD_002_MAN_TRACK = (
    "10 0 5 0\n11 0 3 0\n12 0 5 0\n13 0 5 0\n14 3 3 0\n15 4 5 11\n16 4 5 11\n17 7 11 0\n18 7 7 0\n19 7 11 0\n"
    "20 8 11 18\n21 8 11 18\n"
)
TOKENS = [f"{i // 2:02d}h{(i % 2) * 30:02d}m" for i in range(12)]
TIMEPOINTS_TXT = "".join(f"{t}\n" for t in TOKENS)


@pytest.fixture(scope="module")
def j13(tmp_path_factory):
    """``(links, record)`` of J13's well A01, as the step's writers wrote them and the readers read them."""
    root = tmp_path_factory.mktemp("export_j13")
    dataset = build_tracked_dataset(root, wells=("A01",), copies={})
    tracks = dataset.out_dir / tt.TRACKS_DIR
    return tt.read_links(tt.links_path(tracks, "A01")), tt.read_record(tt.record_path(tracks, "A01"))


def _members(path: Path) -> dict[str, bytes]:
    with zipfile.ZipFile(path) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def _stub_of(members: dict[str, bytes], fov: str) -> dict:
    return json.loads(members[f"{fov}/tracks.geff/stub.json"])


@pytest.fixture
def stubbed(monkeypatch):
    monkeypatch.setattr(trk, "_write_geff", wf.stub_write_geff)


# --- ctc_rows ----------------------------------------------------------------------------------------------


def _hand_links() -> pd.DataFrame:
    """One field of a six-timepoint well. The well has ``d`` and this field has no cell at it.

    Track 2 (a daughter of 1) and track 3 (the other) both begin at ``c``; track 2 goes on past the hole to ``f``
    (an edit's link across a gap); track 4 is a root that begins after the hole. The rows are out of order.
    """
    rows = [
        (4, "e", None), (2, "e", 1), (3, "c", 1), (1, "b", None), (2, "c", 1), (2, "f", 1), (1, "a", None),
        (3, "e", 1),
    ]
    return pd.DataFrame(
        {
            "timepoint": pd.array([r[1] for r in rows], dtype="string"),
            "track_id": pd.array([r[0] for r in rows], dtype="Int64"),
            "parent_track_id": pd.array([r[2] for r in rows], dtype="Int64"),
        }
    )


def test_ctc_rows_are_the_well_s_indices_with_the_hole_kept_and_the_parent_or_zero():
    rows = trk.ctc_rows(_hand_links(), ["a", "b", "c", "d", "e", "f"])
    # track 2: cells at c, e, f (three cells) over indices 2 to 5, so end - start is 3, one more than 3 - 1
    assert rows == [(1, 0, 1, 0), (2, 2, 5, 1), (3, 2, 4, 1), (4, 4, 4, 0)]


def test_ctc_rows_count_in_the_well_s_list_not_the_field_s_own():
    # the same field read against a well list with two earlier timepoints the field never had
    rows = trk.ctc_rows(_hand_links(), ["x", "y", "a", "b", "c", "d", "e", "f"])
    assert rows == [(1, 2, 3, 0), (2, 4, 7, 1), (3, 4, 6, 1), (4, 6, 6, 0)]


def test_ctc_rows_refuse_a_timepoint_the_well_does_not_have():
    with pytest.raises(tt.TrackFormatError, match="timepoint 'f' of track 2 is not one of the well's"):
        trk.ctc_rows(_hand_links(), ["a", "b", "c", "d", "e"])


def test_ctc_rows_refuse_a_track_with_two_parents():
    links = _hand_links()
    links.loc[0, "track_id"] = 3  # the root's cell at e now claims track 3, whose parent is 1, with parent NA
    with pytest.raises(tt.TrackFormatError, match="track 3 has the parents 0 and 1"):
        trk.ctc_rows(links, ["a", "b", "c", "d", "e", "f"])


# --- write_export ------------------------------------------------------------------------------------------


def test_the_archive_holds_three_things_per_field_in_ascending_field_order_and_no_mask(j13, tmp_path, stubbed):
    links, record = j13
    target = tmp_path / "A01_exchange.zip"
    trk.write_export(target, well="A01", links=links, record=record)
    with zipfile.ZipFile(target) as archive:
        assert archive.namelist() == [
            "001/tracks.geff/a_second.txt", "001/tracks.geff/stub.json", "001/tracks.geff/z_first.txt",
            "001/man_track.txt", "001/timepoints.txt",
            "002/tracks.geff/a_second.txt", "002/tracks.geff/stub.json", "002/tracks.geff/z_first.txt",
            "002/man_track.txt", "002/timepoints.txt",
        ]
    members = _members(target)
    assert members["001/man_track.txt"].decode() == FIELD_001_MAN_TRACK
    assert members["002/man_track.txt"].decode() == FIELD_002_MAN_TRACK
    assert members["001/timepoints.txt"].decode() == TIMEPOINTS_TXT == members["002/timepoints.txt"].decode()
    assert not [name for name in members if name.lower().endswith((".tif", ".tiff"))]


def test_the_geff_graph_has_a_node_per_cell_with_an_id_that_encodes_it_and_the_corrected_position(
    j13, tmp_path, stubbed
):
    links, record = j13
    target = tmp_path / "A01_exchange.zip"
    trk.write_export(target, well="A01", links=links, record=record)
    stub = _stub_of(_members(target), "002")
    nodes = {node: attributes for node, attributes in stub["nodes"]}
    rows = links[links["fov"] == "002"]
    assert len(nodes) == len(rows) == 46 == record["fields"]["002"]["n_cells"]
    index = {token: i for i, token in enumerate(record["timepoints"])}
    assert set(nodes) == {
        index[t] * BASE + int(n) for t, n in zip(rows["timepoint"].tolist(), rows["nucleus_id"].tolist())
    }
    # nucleus 1 at timepoint index 5 sits at corrected (8, 18); the field's drift there is [0, -5], so its raw
    # centroid, (8, 23), is what an exporter that forgot the drift would have written
    assert nodes[5 * BASE + 1] == {
        "t": 5, "y": 8.0, "x": 18.0, "nucleus_id": 1, "fov": "002", "timepoint": "02h30m",
    }
    # a node of the second copy of the ids of the fixture's script is not here: field 001's nucleus 1 is its own
    assert nodes[11 * BASE + 4]["timepoint"] == "05h30m" and nodes[11 * BASE + 4]["nucleus_id"] == 4


def test_the_geff_edges_are_the_links_and_none_crosses_the_gap(j13, tmp_path, stubbed):
    links, record = j13
    target = tmp_path / "A01_exchange.zip"
    trk.write_export(target, well="A01", links=links, record=record)
    edges = {tuple(e) for e in _stub_of(_members(target), "002")["edges"]}
    rows = links[links["fov"] == "002"]
    assert len(edges) == int(rows["prev_nucleus_id"].notna().sum()) == 38
    assert (3 * BASE + 2, 4 * BASE + 3) in edges and (3 * BASE + 2, 4 * BASE + 4) in edges  # the division
    assert (5 * BASE + 1, 6 * BASE + 1) not in edges  # no cell at index 6
    assert not [e for e in edges if e[0] // BASE < 6 <= e[1] // BASE]  # nothing from before the gap to after it


def test_the_geff_metadata_carries_the_base_the_timepoints_the_well_and_the_field(j13, tmp_path, stubbed):
    links, record = j13
    target = tmp_path / "A01_exchange.zip"
    trk.write_export(target, well="A01", links=links, record=record)
    members = _members(target)
    for fov in ("001", "002"):
        assert _stub_of(members, fov)["extra"] == {
            "allwell": {"node_id_base": BASE, "timepoints": TOKENS, "well": "A01", "fov": fov}
        }


def test_the_base_is_read_from_the_record_not_from_the_constant(j13, tmp_path, stubbed):
    links, record = j13
    other = {**record, "parameters": {**record["parameters"], "node_id_base": 10_000_000}}
    target = tmp_path / "A01_exchange.zip"
    trk.write_export(target, well="A01", links=links, record=other)
    stub = _stub_of(_members(target), "001")
    assert [n for n, _ in stub["nodes"]][:4] == [1, 2, 7, 8] and stub["extra"]["allwell"]["node_id_base"] == 10_000_000
    assert 5 * 10_000_000 + 1 in {n for n, _ in stub["nodes"]}


def test_a_field_that_failed_or_has_no_rows_gets_no_folder(j13, tmp_path, stubbed):
    links, record = j13
    failed = {**record, "fields": {
        **record["fields"], "002": tt.untracked_field("failed", "out of memory", timepoints=TOKENS),
    }}
    only_first = links[links["fov"] == "001"]
    target = tmp_path / "failed.zip"
    trk.write_export(target, well="A01", links=only_first, record=failed)
    assert {n.split("/")[0] for n in _members(target)} == {"001"}
    # a field the record calls tracked but the link table has no rows for gets no folder either
    target = tmp_path / "norows.zip"
    trk.write_export(target, well="A01", links=only_first, record=record)
    assert {n.split("/")[0] for n in _members(target)} == {"001"}


def test_a_failed_field_s_stray_rows_are_not_exported(j13, tmp_path, stubbed):
    links, record = j13
    failed = {**record, "fields": {
        **record["fields"], "002": tt.untracked_field("skipped", "no labels", timepoints=TOKENS),
    }}
    target = tmp_path / "A01_exchange.zip"
    trk.write_export(target, well="A01", links=links, record=failed)
    assert {n.split("/")[0] for n in _members(target)} == {"001"}


def test_an_empty_field_token_is_the_folder_underscore(j13, tmp_path, stubbed):
    links, record = j13
    rows = links[links["fov"] == "001"]
    rows = rows.assign(fov=pd.array([""] * len(rows), dtype="string"))
    entry = dict(record["fields"]["001"])
    well_record = {**record, "fields": {"": entry}}
    target = tmp_path / "A01_exchange.zip"
    trk.write_export(target, well="A01", links=rows, record=well_record)
    members = _members(target)
    assert sorted(members) == [
        "_/man_track.txt", "_/timepoints.txt", "_/tracks.geff/a_second.txt", "_/tracks.geff/stub.json",
        "_/tracks.geff/z_first.txt",
    ]
    assert members["_/man_track.txt"].decode() == FIELD_001_MAN_TRACK
    assert _stub_of(members, "_")["extra"]["allwell"]["fov"] == ""


def test_the_same_links_give_the_same_bytes_and_every_member_has_the_fixed_time(j13, tmp_path, stubbed):
    links, record = j13
    first, second = tmp_path / "one.zip", tmp_path / "two.zip"
    trk.write_export(first, well="A01", links=links, record=record)
    trk.write_export(second, well="A01", links=links, record=record)
    assert first.read_bytes() == second.read_bytes()
    with zipfile.ZipFile(first) as archive:
        assert {info.date_time for info in archive.infolist()} == {(1980, 1, 1, 0, 0, 0)}


def test_a_failure_part_way_leaves_no_file_and_no_staging_file(j13, tmp_path, monkeypatch):
    links, record = j13

    def fails_on_the_second_field(graph, store_path, *, extra):
        if extra["allwell"]["fov"] == "002":
            raise RuntimeError("disk full")
        wf.stub_write_geff(graph, store_path, extra=extra)

    monkeypatch.setattr(trk, "_write_geff", fails_on_the_second_field)
    folder = tmp_path / "tracks"
    folder.mkdir()
    target = folder / "A01_exchange.zip"
    with pytest.raises(RuntimeError, match="disk full"):
        trk.write_export(target, well="A01", links=links, record=record)
    assert list(folder.iterdir()) == []


def test_a_failure_leaves_the_earlier_archive_as_it_was(j13, tmp_path, monkeypatch, stubbed):
    links, record = j13
    target = tmp_path / "A01_exchange.zip"
    trk.write_export(target, well="A01", links=links, record=record)
    before = target.read_bytes()
    monkeypatch.setattr(trk, "_write_geff", lambda graph, store_path, *, extra: (_ for _ in ()).throw(OSError("x")))
    with pytest.raises(OSError):
        trk.write_export(target, well="A01", links=links, record=record)
    assert target.read_bytes() == before
    assert [p.name for p in tmp_path.iterdir()] == ["A01_exchange.zip"]


def test_a_link_to_a_cell_that_is_not_in_the_table_is_refused(j13, tmp_path, stubbed):
    links, record = j13
    rows = links[links["fov"] == "001"]
    broken = rows[~((rows["timepoint"] == TOKENS[2]) & (rows["nucleus_id"] == 1))]  # cell 1 at index 2 removed
    with pytest.raises(tt.TrackFormatError, match=r"links from the cell \('001', '01h00m', 1\)"):
        trk.write_export(tmp_path / "x.zip", well="A01", links=broken, record={**record, "fields": {
            "001": record["fields"]["001"]}})
    assert not (tmp_path / "x.zip").exists()


def test_the_module_and_ctc_rows_import_without_geff_or_networkx():
    code = (
        "import sys\n"
        "sys.modules['geff'] = None\n"
        "sys.modules['networkx'] = None\n"
        "from pipeline import tracking\n"
        "import pandas as pd\n"
        "frame = pd.DataFrame({'timepoint': ['a'], 'track_id': [1], 'parent_track_id': pd.array([None], dtype='Int64')})\n"
        "print(tracking.ctc_rows(frame, ['a']))\n"
    )
    done = subprocess.run([sys.executable, "-c", code], cwd=REPO, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "[(1, 0, 0, 0)]"


# --- the step's hook-up ------------------------------------------------------------------------------------


def _run_main(tmp_path, monkeypatch):
    wf.install_stubs(monkeypatch)
    in_zip, out_zip = wf.build_well(tmp_path / "well")
    tracks_dir = tmp_path / "tracks"
    return trk.main(wf.argv(in_zip, out_zip, tracks_dir)), tracks_dir


def test_the_command_writes_the_exchange_archive_between_the_tables_and_the_record(tmp_path, monkeypatch):
    seen = {}
    real = tt.write_well_tracks

    def spying(tracks_dir, well, links, table, record, *, exchange=None):
        def watched(path):
            exchange(path)
            seen["archive_then"] = path.exists()
            seen["record_then"] = tt.record_path(tracks_dir, well).exists()

        real(tracks_dir, well, links, table, record, exchange=watched if exchange is not None else None)

    monkeypatch.setattr(tt, "write_well_tracks", spying)
    code, tracks_dir = _run_main(tmp_path, monkeypatch)
    assert code == 0 and seen == {"archive_then": True, "record_then": False}
    members = _members(tt.exchange_path(tracks_dir, wf.WELL))
    assert sorted(n for n in members if "tracks.geff" not in n) == [
        "1/man_track.txt", "1/timepoints.txt", "2/man_track.txt", "2/timepoints.txt",
    ]
    assert sorted(n for n in members if "tracks.geff" in n) == [
        f"{f}/tracks.geff/{name}" for f in "12" for name in ("a_second.txt", "stub.json", "z_first.txt")
    ]
    assert members["1/man_track.txt"].decode() == "1 0 5 0\n2 0 5 0\n3 0 5 0\n"
    # field 2 has no T4 (index 3): its tracks split there and the second three begin at index 4
    assert members["2/man_track.txt"].decode() == "4 0 2 0\n5 0 2 0\n6 0 2 0\n7 4 5 0\n8 4 5 0\n9 4 5 0\n"
    assert members["2/timepoints.txt"].decode() == "T1\nT2\nT3\nT4\nT5\nT6\n"
    assert {n for n, _ in json.loads(members["2/tracks.geff/stub.json"])["nodes"]} == {
        *(i * BASE + k for i in (0, 1, 2, 4, 5) for k in (1, 2, 3))
    }


def test_a_failed_export_leaves_no_record_and_no_staging_file(tmp_path, monkeypatch):
    wf.install_stubs(monkeypatch)

    def refuses(graph, store_path, *, extra):
        raise OSError("no space left")

    monkeypatch.setattr(trk, "_write_geff", refuses)
    in_zip, out_zip = wf.build_well(tmp_path / "well")
    tracks_dir = tmp_path / "tracks"
    assert trk.main(wf.argv(in_zip, out_zip, tracks_dir)) == 1
    assert sorted(p.name for p in tracks_dir.iterdir()) == ["A01_links.csv.gz", "A01_tracks.csv.gz"]


# --- the real GEFF store -----------------------------------------------------------------------------------


def test_the_real_store_reads_back_with_geff(j13, tmp_path):
    geff = pytest.importorskip("geff")
    links, record = j13
    target = tmp_path / "A01_exchange.zip"
    trk.write_export(target, well="A01", links=links, record=record)
    with zipfile.ZipFile(target) as archive:
        names = archive.namelist()
        archive.extractall(tmp_path / "x", [n for n in names if n.startswith("002/tracks.geff/")])
    assert not [n for n in names if n.lower().endswith((".tif", ".tiff"))]
    graph, metadata = geff.read(tmp_path / "x" / "002" / "tracks.geff")
    rows = links[links["fov"] == "002"]
    index = {token: i for i, token in enumerate(record["timepoints"])}
    expected = {index[t] * BASE + int(n) for t, n in zip(rows["timepoint"].tolist(), rows["nucleus_id"].tolist())}
    assert set(graph.nodes) == expected and len(expected) == 46
    for node, attributes in graph.nodes(data=True):
        assert tt.decode_node_id(node, BASE) == (attributes["t"], attributes["nucleus_id"])
    # drift [0, -5] at index 5: corrected (8, 18) is not the raw (8, 23)
    node = graph.nodes[5 * BASE + 1]
    assert (node["y"], node["x"], node["fov"], node["timepoint"]) == (8.0, 18.0, "002", "02h30m")
    assert metadata.extra == {
        "allwell": {"node_id_base": BASE, "timepoints": TOKENS, "well": "A01", "fov": "002"}
    }
    assert (3 * BASE + 2, 4 * BASE + 3) in set(graph.edges)
    assert [(ax.name, ax.type, ax.unit) for ax in metadata.axes] == [
        ("t", "time", None), ("y", "space", "pixel"), ("x", "space", "pixel"),
    ]
    assert (tmp_path / "x" / "002" / "tracks.geff" / ".zgroup").is_file()  # zarr format 2


def test_write_geff_calls_geff_with_the_spec_s_axes_zarr_2_and_rewrites_the_metadata_with_extra(monkeypatch):
    calls = []

    class Metadata:
        def model_copy(self, *, update):
            calls.append(("model_copy", update))
            return self

        def write(self, store_path):
            calls.append(("metadata.write", store_path))

    class FakeGeff:
        @staticmethod
        def write(graph, store_path, **kwargs):
            calls.append(("write", graph, store_path, kwargs))

        @staticmethod
        def read(store_path):
            calls.append(("read", store_path))
            return "graph", Metadata()

    monkeypatch.setitem(sys.modules, "geff", FakeGeff)
    extra = {"allwell": {"node_id_base": BASE, "timepoints": ["a"], "well": "A01", "fov": "001"}}
    trk._write_geff("G", Path("store"), extra=extra)
    assert calls == [
        ("write", "G", Path("store"), {
            "axis_names": ["t", "y", "x"], "axis_types": ["time", "space", "space"],
            "axis_units": [None, "pixel", "pixel"], "zarr_format": 2,
        }),
        ("read", Path("store")),
        ("model_copy", {"extra": extra}),
        ("metadata.write", Path("store")),
    ]


# --- order and members ---------------------------------------------------------------------------------------


def test_fields_are_in_ascending_string_order_whatever_the_record_s_insertion_order(j13, tmp_path, stubbed):
    links, record = j13
    one = links[links["fov"] == "001"]
    entry = record["fields"]["001"]
    # "9" > "10" as strings; the record lists 9 first and 10 last, and the link rows list 9 first
    renamed = pd.concat(
        [one.assign(fov=pd.array(["9"] * len(one), dtype="string")),
         one.assign(fov=pd.array(["10"] * len(one), dtype="string"))],
        ignore_index=True,
    )
    ordered = {**record, "fields": {"9": entry, "10": entry}}
    target = tmp_path / "A01_exchange.zip"
    trk.write_export(target, well="A01", links=renamed, record=ordered)
    seen = []
    for name in _members(target):
        if name.split("/")[0] not in seen:
            seen.append(name.split("/")[0])
    assert seen == ["10", "9"]


def test_members_are_deflated_and_the_geff_files_are_added_in_sorted_order(j13, tmp_path, stubbed):
    links, record = j13
    target = tmp_path / "A01_exchange.zip"
    trk.write_export(target, well="A01", links=links, record=record)
    with zipfile.ZipFile(target) as archive:
        assert {info.compress_type for info in archive.infolist()} == {zipfile.ZIP_DEFLATED}
        geff = [n for n in archive.namelist() if n.startswith("001/tracks.geff/")]
    assert geff == ["001/tracks.geff/a_second.txt", "001/tracks.geff/stub.json", "001/tracks.geff/z_first.txt"]


def test_an_export_with_no_field_to_write_raises_and_publishes_nothing(j13, tmp_path, stubbed):
    links, record = j13
    target = tmp_path / "A01_exchange.zip"
    with pytest.raises(ZipWriteError):
        trk.write_export(target, well="A01", links=links.iloc[0:0], record=record)
    assert list(tmp_path.iterdir()) == []


def test_the_scratch_folder_is_staging_the_launcher_removes_with_the_well(j13, tmp_path, monkeypatch):
    """A step killed while it writes a store leaves its scratch folder beside the archive, under the staging name
    ``pipeline.tracking_launch.remove_well_files`` clears; it used to sit in the system temp folder for good."""
    import pipeline.tracking_launch as tl

    links, record = j13
    target = tmp_path / "A01_exchange.zip"
    seen: list[list[str]] = []

    def killed_midway(graph, store, *, extra):
        seen.append(sorted(p.name for p in tmp_path.iterdir() if p.is_dir()))
        raise KeyboardInterrupt            # stands for the kill: the scratch folder's cleanup does not run for SIGKILL

    monkeypatch.setattr(trk, "_write_geff", killed_midway)
    import tempfile

    kept: list[Path] = []
    real = tempfile.TemporaryDirectory

    class _Leaks(real):
        def __exit__(self, *exc):          # a kill never reaches __exit__: leave the folder as it was left
            self._finalizer.detach()         # nor does its garbage-collection finaliser
            kept.append(Path(self.name))

    monkeypatch.setattr(tempfile, "TemporaryDirectory", _Leaks)
    with pytest.raises(KeyboardInterrupt):
        trk.write_export(target, well="A01", links=links, record=record)
    assert len(seen[0]) == 1 and seen[0][0].startswith("__aw_tmp_A01_exchange.zip.geff-"), seen
    assert kept and kept[0].parent == tmp_path and kept[0].is_dir()
    tl.remove_well_files(tmp_path, "A01")
    assert not kept[0].exists(), "the well's cleanup left the scratch folder behind"
