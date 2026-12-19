"""Row K6: a volume run's exchange archive carries Z (``pipeline.tracking._field_graph``, ``_write_geff``, ``write_export``).

The graph test needs no ``geff``. The tests that read a store back with ``geff`` start with ``importorskip("geff")`` and skip
where it is not installed (the default test stack); the rest go through the step's own entry point (``main``) with the GEFF
writer stood in for by ``tests/_track_well_fixture.stub_write_geff``, which records the arguments the real writer gets.
Every expected number is read off the record the test writes (pixel 0.5 um, planes 2.0 um apart), not off the code under test.
"""

from __future__ import annotations

import json
import zipfile

import networkx as nx
import pandas as pd
import pytest

from pipeline import track_tables as tt
from pipeline import tracking as trk
from tests import _track_well_fixture as wf
from tests.test_zstack_tracking_units import _record, _run


def _rows(with_z: bool) -> pd.DataFrame:
    rows = pd.DataFrame(
        {
            "timepoint": ["T1", "T2"], "nucleus_id": [1, 1], "corrected_row_px": [10.0, 11.0], "corrected_col_px": [4.0, 5.0],
            "prev_timepoint": [None, "T1"], "prev_nucleus_id": [float("nan"), 1.0],
        }
    )
    if with_z:
        rows["z_index"] = [2.5, 3.0]
    return rows


def _graph(with_z: bool):
    return trk._field_graph(nx, _rows(with_z), index_of={"T1": 0, "T2": 1}, base=tt.NODE_ID_BASE, fov="1")


def test_the_volume_graph_carries_z():
    graph = _graph(True)
    assert [graph.nodes[n].get("z") for n in sorted(graph.nodes)] == [2.5, 3.0]
    assert [(graph.nodes[n]["y"], graph.nodes[n]["x"]) for n in sorted(graph.nodes)] == [(10.0, 4.0), (11.0, 5.0)]


def test_a_2d_graph_has_no_z():
    assert all("z" not in graph_node for graph_node in _graph(False).nodes.values())


def _archive(tmp_path, monkeypatch, record, **kw):
    _linker, tracks, _record_json = _run(tmp_path, monkeypatch, record, stack_planes=5, label_planes=5, **kw)
    with zipfile.ZipFile(tt.exchange_path(tracks, wf.WELL)) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def _stub(members, fov="1"):
    return json.loads(members[f"{fov}/tracks.geff/stub.json"])


def test_the_step_writes_a_volume_s_nodes_with_z_and_the_scales_to_the_writer(tmp_path, monkeypatch):
    members = _archive(tmp_path, monkeypatch, _record(pixel=0.5, acquired=2.0))
    stub = _stub(members)
    assert stub["nodes"] and all("z" in attrs for _node, attrs in stub["nodes"])
    assert stub["axes"] == {"volume": True, "um_per_px": 0.5, "um_per_plane_index": 2.0}


def test_a_volume_without_a_record_passes_no_scales(tmp_path, monkeypatch):
    stub = _stub(_archive(tmp_path, monkeypatch, None))
    assert stub["axes"] == {"volume": True, "um_per_px": None, "um_per_plane_index": None}


def test_a_2d_run_s_archive_is_what_it_was(tmp_path, monkeypatch):
    _linker, tracks, _ = _run(tmp_path, monkeypatch, _record(), z_handling=None)
    with zipfile.ZipFile(tt.exchange_path(tracks, wf.WELL)) as archive:
        stub = json.loads(archive.read("1/tracks.geff/stub.json"))
    assert "axes" not in stub
    assert all(set(attrs) == {"t", "y", "x", "nucleus_id", "fov", "timepoint"} for _n, attrs in stub["nodes"])
    assert set(stub["extra"]["allwell"]) == {"node_id_base", "timepoints", "well", "fov"}


def test_a_volume_export_holds_no_mask_and_the_same_track_table(tmp_path, monkeypatch):
    """No mask is copied into the archive, so a volume run has no mask stack to write; its CTC table is the 2-D one's."""
    volume = _archive(tmp_path / "v", monkeypatch, _record())
    assert not [n for n in volume if n.endswith((".tif", ".tiff"))]
    assert volume["1/man_track.txt"].decode().splitlines()[0].split() == ["1", "0", "5", "0"]  # one track over the six timepoints, no parent


def _real_graph():
    graph = nx.DiGraph()
    graph.add_node(1, t=0, z=2.5, y=10.0, x=4.0)
    graph.add_node(2, t=1, z=3.0, y=11.0, x=5.0)
    graph.add_edge(1, 2)
    return graph


def test_the_geff_of_a_volume_has_four_axes(tmp_path):
    geff = pytest.importorskip("geff")
    store = tmp_path / "tracks.geff"
    trk._write_geff(_real_graph(), store, extra={"k": 1}, volume=True, um_per_px=0.5, um_per_plane_index=2.0)
    _graph, metadata = geff.read(store)
    axes = {a.name: a for a in metadata.axes}
    assert list(axes) == ["t", "z", "y", "x"]
    assert [axes[n].unit for n in axes] == [None, "plane", "pixel", "pixel"]
    assert metadata.extra == {"k": 1}
    if hasattr(axes["z"], "scale"):  # a geff with axis scales keeps the stored values and says what they are worth
        assert [axes[n].scale for n in axes] == [None, 2.0, 0.5, 0.5]
        assert [axes[n].scaled_unit for n in axes] == [None, "micrometer", "micrometer", "micrometer"]
    assert _graph.nodes[1]["z"] == 2.5  # the stored value is the plane index, unscaled


def test_a_geff_without_axis_scales_gets_them_in_the_extra_metadata(tmp_path, monkeypatch):
    geff = pytest.importorskip("geff")
    real = geff.write

    def old_write(graph, store, *, axis_names, axis_types, axis_units, zarr_format):
        return real(graph, store, axis_names=axis_names, axis_types=axis_types, axis_units=axis_units, zarr_format=zarr_format)

    monkeypatch.setattr(geff, "write", old_write)
    store = tmp_path / "tracks.geff"
    trk._write_geff(_real_graph(), store, extra={"k": 1}, volume=True, um_per_px=0.5, um_per_plane_index=2.0)
    _graph, metadata = geff.read(store)
    assert [a.name for a in metadata.axes] == ["t", "z", "y", "x"]
    assert metadata.extra == {"k": 1, "allwell_um_per_px": 0.5, "allwell_um_per_plane_index": 2.0}


def _fake_geff(monkeypatch, *, axis_scales: bool):
    """A stand-in ``geff`` module recording what ``_write_geff`` hands it: the write's keywords and the extra metadata it
    writes back, with a ``write`` that has or lacks the axis-scale parameters, so both branches run without ``geff``."""
    import sys
    import types

    seen: dict = {}

    class _Metadata:
        def __init__(self, extra=None):
            self.extra = extra

        def model_copy(self, update):
            return _Metadata(update["extra"])

        def write(self, store):
            seen["extra"] = self.extra

    if axis_scales:
        def write(graph, store, *, zarr_format, axis_names, axis_types, axis_units, axis_scales=None, scaled_units=None):
            seen["axes"] = {"names": axis_names, "units": axis_units, "scales": axis_scales, "scaled_units": scaled_units}
    else:
        def write(graph, store, *, zarr_format, axis_names, axis_types, axis_units):
            seen["axes"] = {"names": axis_names, "units": axis_units, "scales": None, "scaled_units": None}

    module = types.SimpleNamespace(write=write, read=lambda store: (None, _Metadata()))
    monkeypatch.setitem(sys.modules, "geff", module)
    return seen


@pytest.mark.parametrize("axis_scales", [True, False])
def test_a_volume_with_no_known_scale_writes_neither_scales_nor_extra_keys(tmp_path, monkeypatch, axis_scales):
    seen = _fake_geff(monkeypatch, axis_scales=axis_scales)
    trk._write_geff(_real_graph(), tmp_path / "g", extra={"k": 1}, volume=True, um_per_px=None, um_per_plane_index=None)
    assert seen["axes"]["names"] == ["t", "z", "y", "x"]
    assert seen["axes"]["scales"] is None
    assert seen["extra"] == {"k": 1}


def test_an_old_geff_gets_only_the_scale_that_is_known(tmp_path, monkeypatch):
    seen = _fake_geff(monkeypatch, axis_scales=False)
    trk._write_geff(_real_graph(), tmp_path / "g", extra={"k": 1}, volume=True, um_per_px=0.5, um_per_plane_index=None)
    assert seen["extra"] == {"k": 1, "allwell_um_per_px": 0.5}


def test_a_new_geff_gets_the_scales_on_the_axes_and_no_extra_keys(tmp_path, monkeypatch):
    seen = _fake_geff(monkeypatch, axis_scales=True)
    trk._write_geff(_real_graph(), tmp_path / "g", extra={"k": 1}, volume=True, um_per_px=0.5, um_per_plane_index=2.0)
    assert seen["axes"]["scales"] == [None, 2.0, 0.5, 0.5]
    assert seen["axes"]["scaled_units"] == [None, "micrometer", "micrometer", "micrometer"]
    assert seen["extra"] == {"k": 1}
