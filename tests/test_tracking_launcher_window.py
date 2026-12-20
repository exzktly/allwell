"""The launcher's window, click and self-check code, driven with stand-ins for Motile Tracker (tracker row L4).

Motile Tracker, napari and funtracks cannot run in any lane, so these tests hand ``main`` fake libraries (a viewer
that closes, a button that clicks, an export that writes the files funtracks would) and drive the real
``_run_window`` / ``on_click`` / ``_send_back`` / ``_check_returned``. They prove the launcher's own logic, the order
it writes its files in and what it does when something fails; they do not prove the installed libraries, which only
the recorded ``--self-check`` run does.
"""

from __future__ import annotations

import importlib.util
import json
import os
import types

import pytest

from tests._repo_scan import REPO_ROOT

np = pytest.importorskip("numpy")
tifffile = pytest.importorskip("tifffile")
nx = pytest.importorskip("networkx")

SCRIPT = REPO_ROOT / "review" / "features" / "tracking" / "_motile_launcher.py"
BASE = 1000
SESSION = "a" * 32


def _load():
    spec = importlib.util.spec_from_file_location("_motile_launcher_window_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Run:
    """One launcher run on a bundle of three cells (1 at t0; 1001 and 1002 its daughters at t1)."""

    def __init__(self, tmp_path, monkeypatch, scenario="ok", self_check=True, on_run=None, manifest=None, volume=False):
        self.L = _load()
        self.replaced = []
        self.notified = []
        self.image_calls = []
        self.import_calls = []
        self.closed = 0
        self.exports = 0
        self.scenario = scenario
        self.bundle = b = tmp_path / "bundle"
        b.mkdir()
        self.labels = lab = np.zeros((2, 2, 4, 4) if volume else (2, 4, 4), np.int32)
        cells = lab[:, 1] if volume else lab         # a volume's cells are on its second plane
        cells[0, 0, 0] = 1
        cells[1, 1, 1] = 1
        cells[1, 2, 2] = 2
        tifffile.imwrite(b / "labels.tif", lab)
        tifffile.imwrite(b / "nuclear.tif", lab.astype(np.uint16))
        (b / "links.csv").write_text(
            "node_id,t,y,x,nucleus_id,parent_node_id\n1,0,0,0,1,\n1001,1,1,1,1,1\n1002,1,2,2,2,1\n")
        (b / "bundle.json").write_text(json.dumps({
            "format_version": 1, "session": SESSION, "n_nodes": 3, "n_links": 2, "node_id_base": BASE,
            "well": "A01", "fov": "1", **(manifest or {})}))
        real_replace = os.replace

        def spy(src, dst):
            self.replaced.append((os.path.basename(src), os.path.basename(dst)))
            real_replace(src, dst)

        monkeypatch.setattr(os, "replace", spy)
        self.libs = self._libs(on_run)
        self.L._import_libraries = lambda: self.libs
        self.code = self.L.main(["x", str(b), *(["--self-check"] if self_check else [])])

    def _libs(self, on_run):
        run, L = self, self.L
        tv = types.SimpleNamespace()
        state = {}
        timers = []
        buttons = []

        class Graph:
            def __init__(self, g):
                self.g = g

            def node_ids(self):
                return list(self.g.nodes)

            def edge_ids(self):
                return list(range(self.g.number_of_edges()))

        class Viewer:
            def __init__(self):
                self.window = types.SimpleNamespace(add_dock_widget=lambda *a, **k: None)

            def add_image(self, *a, **k):
                run.image_calls.append(k)

            def close(self):
                run.closed += 1

        class Button:
            def __init__(self, text):
                self.cb = []
                buttons.append(self)
                self.clicked = types.SimpleNamespace(connect=self.cb.append)

            def click(self):
                for c in self.cb:
                    c()

        def import_from_geff(path, node_name_map, segmentation_path, **kw):
            run.import_calls.append(kw)
            g = nx.DiGraph()
            rows = L.read_links_csv(run.bundle / "links.csv")
            for r in rows:
                g.add_node(r["node_id"], t=r["t"])
            for r in rows:
                if r["parent_node_id"] is not None:
                    g.add_edge(r["parent_node_id"], r["node_id"])
            return g

        def add_tracks(g, name):
            tv.tracks = types.SimpleNamespace(graph_solution=Graph(g))
            tv.g = g

        tv.tracks_list = types.SimpleNamespace(add_tracks=add_tracks)

        def export_to_geff(tracks, directory, **kw):
            run.exports += 1
            if run.scenario == "export_fails" or (run.scenario == "export_fails_once" and run.exports == 1):
                raise RuntimeError("export blew up")
            directory.mkdir(parents=True)
            state["g"] = tv.g
            out = np.where(run.labels > 0, run.labels + np.arange(2).reshape((2,) + (1,) * (run.labels.ndim - 1)) * BASE, 0)
            out = out.astype(np.int64 if run.scenario == "wide_labels" else np.int32)
            if run.scenario == "bad_labels":
                out[(1,) + (1,) * (out.ndim - 3) + (2, 2)] = 7
            tifffile.imwrite(directory.parent / "segmentation.tif", out)

        def delete_edge(tracks, edge):
            tv.g.remove_edge(*edge)

        def napari_run():
            if on_run is not None:
                on_run(buttons[0], run)
            for t in timers:
                t()

        return types.SimpleNamespace(
            geff=types.SimpleNamespace(write=lambda *a, **k: None, read=lambda path: (state["g"], None)),
            napari=types.SimpleNamespace(Viewer=Viewer, run=napari_run), networkx=nx, np=np, tifffile=tifffile,
            export_to_geff=export_to_geff, import_from_geff=import_from_geff, UserDeleteEdge=delete_edge,
            show_error=run.notified.append, StartupWidget=lambda v, mode: None,
            TracksViewer=types.SimpleNamespace(get_instance=lambda v: tv),
            QTimer=types.SimpleNamespace(singleShot=lambda ms, f: timers.append(f)), QPushButton=Button)

    def error(self):
        path = self.bundle / "launcher_error.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def test_a_self_check_run_writes_the_labels_before_done_json_and_done_json_through_its_temporary(
        tmp_path, monkeypatch, capsys):
    run = Run(tmp_path, monkeypatch)
    assert run.code == 0, run.error()
    assert run.replaced == [("segmentation.tif", "labels.tif"), ("done.json.tmp", "done.json")]
    returned = run.bundle / "returned"
    assert (returned / "links.csv").read_text() == "node_id,t,parent_node_id\n1,0,\n1001,1,\n1002,1,1\n"
    done = json.loads((returned / "done.json").read_text())
    assert done["session"] == SESSION and done["n_nodes"] == 3 and done["n_links"] == 1
    assert "self-check ok: nodes 3, links sent 2, links returned 1" in capsys.readouterr().out
    assert run.closed == 1 and run.error() is None


def test_a_label_stack_that_is_not_int32_fails_the_self_check(tmp_path, monkeypatch):
    run = Run(tmp_path, monkeypatch, "wide_labels")
    assert run.code == 4
    assert run.error()["stage"] == "self-check"
    assert "int64" in run.error()["message"]


def test_labels_that_do_not_decode_to_the_sent_frames_fail_the_self_check(tmp_path, monkeypatch):
    run = Run(tmp_path, monkeypatch, "bad_labels")
    assert run.code == 4
    assert run.error()["stage"] == "self-check"
    assert "frame 1" in run.error()["message"]


def test_an_export_failure_in_the_self_check_is_the_error_that_is_reported(tmp_path, monkeypatch, capfd):
    run = Run(tmp_path, monkeypatch, "export_fails")
    assert run.code == 4
    assert run.error()["stage"] == "export"
    assert run.error()["message"] == "RuntimeError: export blew up"
    assert "RuntimeError: export blew up" in capfd.readouterr().err


def test_a_failed_export_keeps_the_window_open_and_a_second_press_sends(tmp_path, monkeypatch, capfd):
    seen = {}

    def person(button, run):
        button.click()  # fails
        seen["closed_after_failure"] = run.closed
        seen["error_after_failure"] = run.error()
        seen["stderr"] = capfd.readouterr().err
        button.click()  # succeeds

    run = Run(tmp_path, monkeypatch, "export_fails_once", self_check=False, on_run=person)
    assert seen["closed_after_failure"] == 0
    assert seen["error_after_failure"]["stage"] == "export"
    assert "RuntimeError: export blew up" in seen["stderr"]
    assert len(run.notified) == 1 and "export blew up" in run.notified[0]
    assert run.code == 0 and run.closed == 1
    assert (run.bundle / "returned" / "done.json").is_file()
    assert run.error() is None  # the error of the first try does not outlive the second


def test_closing_the_window_after_a_failed_export_exits_1_with_the_error(tmp_path, monkeypatch):
    run = Run(tmp_path, monkeypatch, "export_fails", self_check=False, on_run=lambda button, run: button.click())
    assert run.code == 1
    assert run.error()["stage"] == "export"
    assert not (run.bundle / "returned" / "done.json").exists()


def test_the_self_check_cuts_a_link(tmp_path, monkeypatch):
    """Without the cut the returned links equal the sent ones and the check must say so."""
    run = Run(tmp_path, monkeypatch)
    assert run.code == 0
    sent = run.L.parse_returned_links((run.bundle / "returned" / "links.csv").read_text())
    assert [(n, p) for n, _t, p in sent] == [(1, None), (1001, None), (1002, 1)]


def test_a_return_with_no_session_is_refused_before_anything_is_written(tmp_path, monkeypatch):
    run = Run(tmp_path, monkeypatch, self_check=False)
    L = run.L
    with pytest.raises(L.BundleError, match="no session"):
        L._send_back(run.libs, run.bundle, {"n_nodes": 3}, object())
    assert not (run.bundle / "returned" / "done.json").exists()


def test_an_import_that_fails_with_something_other_than_importerror_is_reported(tmp_path, monkeypatch):
    run = Run(tmp_path, monkeypatch)
    L = run.L

    def boom():
        raise RuntimeError("Qt platform plugin could not be initialised")

    L._import_libraries = boom
    for name in ("returned", "launcher_error.json"):
        target = run.bundle / name
        if target.is_dir():
            import shutil
            shutil.rmtree(target)
        elif target.exists():
            target.unlink()
    assert L.main(["x", str(run.bundle)]) == 3
    assert run.error()["stage"] == "import"
    assert run.error()["message"] == "RuntimeError: Qt platform plugin could not be initialised"


def test_a_format_1_bundle_is_opened_with_no_scale_anywhere(tmp_path, monkeypatch):
    """Rules out passing ``scale=`` to a 2-D session (the stand-in import of a format 1 run takes none)."""
    run = Run(tmp_path, monkeypatch)
    assert run.code == 0, run.error()
    assert run.image_calls == [{"name": "nuclear"}] and run.import_calls == [{}]


def test_a_format_2_bundle_gives_its_scale_to_the_image_and_to_the_import(tmp_path, monkeypatch):
    """Row K9, measured in M7: Motile Tracker 5.0.1 takes the per-axis scale (time first) on both calls. Rules out a launcher that
    reads format 2 and states the scale to one of them only (the image drawn to scale and the masks not, or the reverse)."""
    scale = [1.0, 2.0, 0.65, 0.65]
    run = Run(tmp_path, monkeypatch, manifest={"format_version": 2, "scale": scale, "shape_vox": [2, 4, 4]}, volume=True)
    assert run.code == 0, run.error()
    assert run.image_calls == [{"name": "nuclear", "scale": scale}]
    assert run.import_calls == [{"scale": scale}]


def test_a_format_2_bundle_that_states_no_scale_is_opened_in_voxels(tmp_path, monkeypatch):
    run = Run(tmp_path, monkeypatch, manifest={"format_version": 2, "scale": None}, volume=True)
    assert run.code == 0, run.error()
    assert run.image_calls == [{"name": "nuclear"}] and run.import_calls == [{}]


def test_a_scale_that_does_not_fit_the_stack_is_refused_not_passed_on(tmp_path, monkeypatch):
    run = Run(tmp_path, monkeypatch, manifest={"format_version": 2, "scale": [1.0, 0.65, 0.65]}, volume=True)
    assert run.code == 1 and "scale" in run.error()["message"]
    assert run.image_calls == [] and run.import_calls == []
