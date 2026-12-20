"""The script Motile Tracker's own Python runs to correct one field's tracks (tracker row L4, section 5.8, 9.9).

This file is run **by path**, with the interpreter of an environment that holds Motile Tracker (``<python>
_motile_launcher.py <bundle_dir> [--self-check]``). It imports nothing from All-Well, because that environment has
no All-Well in it, and the app never imports it: the app only finds it (``_motile_env.launcher_path``) and starts
it. Only the standard library is imported at module level; ``numpy``, ``networkx``, ``tifffile``, ``geff``,
``napari``, ``qtpy``, ``funtracks`` and ``motile_tracker`` are imported inside :func:`main`, so the pure helpers
below import and run in a test lane that has none of them.

It reads a bundle (the four files ``bundle_compute.write_bundle`` wrote), opens Motile Tracker in editing mode on
it with a *Send back to All-Well* button docked, and, when the button is pressed, writes ``returned/links.csv``,
``returned/labels.tif`` and, last, ``returned/done.json`` beside the bundle, then closes the window.

Exit codes: ``0`` the window was closed (whether or not anything was sent back; ``returned/done.json`` tells the
two apart), ``2`` the bundle is missing, unreadable or of a newer ``format_version``, ``3`` a library failed to
import, ``4`` ``--self-check`` failed, ``1`` any other exception. On every non-zero exit ``launcher_error.json`` is
written into the bundle folder first (``{"stage", "message", "traceback"}``) and the traceback goes to stderr.

Node positions are deliberately **not** passed to the editor's import: with a position named, funtracks checks that
the label image holds the node's label at that position and raises when it does not, which a ring-shaped nucleus's
centroid does not satisfy. Without it the editor computes each position from the masks.
"""

from __future__ import annotations

import os
import sys

# Python puts this script's own folder first on sys.path, and that folder is a feature package of All-Well whose
# files (``__init__.py``, ``bundle_compute.py``, ...) would shadow modules of the Motile Tracker environment.
# Remove it before anything else is imported.
_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:] = [p for p in sys.path if os.path.abspath(p or os.getcwd()) != _HERE]

import csv  # noqa: E402
import json  # noqa: E402
import shutil  # noqa: E402
import traceback  # noqa: E402
from datetime import datetime, timezone  # noqa: E402
from pathlib import Path  # noqa: E402
from types import SimpleNamespace  # noqa: E402

#: The ``bundle.json`` ``format_version``s this script reads: 1 is a 2-D field's bundle, 2 a whole-volume field's, whose
#: manifest also states ``scale`` (``bundle_compute.FLAT_BUNDLE_FORMAT_VERSION`` and ``BUNDLE_FORMAT_VERSION``).
SUPPORTED_BUNDLE_FORMAT = frozenset({1, 2})
#: What ``done.json`` says about its own layout.
DONE_FORMAT_VERSION = 1

_BUNDLE_FILES = ("nuclear.tif", "labels.tif", "links.csv", "bundle.json")
_LINKS_COLUMNS = ("node_id", "t", "y", "x", "nucleus_id", "parent_node_id")
_RETURNED_HEADER = "node_id,t,parent_node_id"
_SELF_CHECK_DELAY_MS = 1500
_VERSION_PACKAGES = ("motile-tracker", "funtracks", "geff", "napari")

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_BUNDLE = 2
EXIT_IMPORT = 3
EXIT_SELF_CHECK = 4


class UsageError(Exception):
    """The command line is not ``<bundle_dir> [--self-check]``; ``bundle`` is the one folder it named, if any."""

    def __init__(self, message, bundle=None):
        super().__init__(message)
        self.bundle = bundle


class BundleError(Exception):
    """The bundle is missing, unreadable or newer than this script reads."""


class SelfCheckFailed(Exception):
    """``--self-check`` found the installed libraries do not behave as this script assumes."""


# --- Pure helpers (no library beyond the standard one) ----------------------------------------------------------


def parse_args(argv):
    """``(bundle_dir, self_check)`` from ``sys.argv`` style *argv* (the script's own name first)."""
    self_check = False
    folders = []
    unknown = []
    for arg in list(argv)[1:]:
        if arg == "--self-check":
            self_check = True
        elif arg.startswith("--"):
            unknown.append(arg)
        else:
            folders.append(arg)
    known = Path(folders[0]) if len(folders) == 1 else None
    if unknown:
        raise UsageError(f"unknown option {unknown[0]}", known)
    if len(folders) != 1:
        raise UsageError("usage: _motile_launcher.py <bundle_dir> [--self-check]")
    return Path(folders[0]), self_check


def read_links_csv(path):
    """The rows of a bundle's ``links.csv`` as dicts: ints for ids and ``t``, floats for ``y`` and ``x``,
    ``parent_node_id`` ``None`` for a cell with no parent."""
    with open(path, newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        missing = [c for c in _LINKS_COLUMNS if c not in (reader.fieldnames or [])]
        if missing:
            raise BundleError(f"links.csv has no column {missing[0]}")
        rows = []
        for raw in reader:
            parent = raw["parent_node_id"]
            rows.append({
                "node_id": int(raw["node_id"]),
                "t": int(raw["t"]),
                "y": float(raw["y"]),
                "x": float(raw["x"]),
                "nucleus_id": int(raw["nucleus_id"]),
                "parent_node_id": int(parent) if parent != "" else None,
            })
    return rows


def graph_rows(rows):
    """``(nodes, edges)`` to add to the graph sent to the editor: ``nodes`` are ``(node_id, t, nucleus_id)`` for
    every row, ``edges`` are ``(parent_node_id, node_id)`` for each row with a parent, a link that skips a
    timepoint included."""
    nodes = [(r["node_id"], r["t"], r["nucleus_id"]) for r in rows]
    edges = [(r["parent_node_id"], r["node_id"]) for r in rows if r["parent_node_id"] is not None]
    return nodes, edges


def returned_rows(nodes_with_t, edges):
    """The rows of ``returned/links.csv`` as ``(node_id, t, parent_node_id)``, sorted by node then parent.

    A node with no parent has one row whose parent is ``None``; a node with two parents has two rows, so the case
    All-Well rejects is representable and reaches it rather than being lost here."""
    parents = {}
    for parent, child in edges:
        parents.setdefault(child, []).append(parent)
    out = []
    for node_id, t in nodes_with_t:
        for parent in parents.get(node_id, [None]):
            out.append((node_id, t, parent))
    out.sort(key=lambda r: (r[0], r[2] is not None, r[2] if r[2] is not None else 0))
    return out


def format_returned_links(rows):
    """The text of ``returned/links.csv``: ``\\n`` line ends, an empty field for a missing parent."""
    lines = [_RETURNED_HEADER]
    lines += [f"{n},{t},{'' if p is None else p}" for n, t, p in rows]
    return "\n".join(lines) + "\n"


def parse_returned_links(text):
    """``(node_id, t, parent_node_id | None)`` tuples from the text :func:`format_returned_links` wrote."""
    out = []
    for line in text.splitlines()[1:]:
        node, t, parent = line.split(",")
        out.append((int(node), int(t), int(parent) if parent != "" else None))
    return out


def decode_labels(frame, base):
    """The ``nucleus_id`` in each pixel of a returned frame: its cell's node id modulo *base*, zero kept zero."""
    import numpy as np

    frame = np.asarray(frame)
    return np.where(frame > 0, frame % base, 0)


# --- The bundle -------------------------------------------------------------------------------------------------


def load_bundle(bundle):
    """``(manifest, rows)`` of a bundle folder, or :class:`BundleError` saying what is wrong with it."""
    bundle = Path(bundle)
    if not bundle.is_dir():
        raise BundleError(f"the bundle folder {bundle} does not exist")
    for name in _BUNDLE_FILES:
        if not (bundle / name).is_file():
            raise BundleError(f"the bundle has no {name}")
    try:
        manifest = json.loads((bundle / "bundle.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise BundleError(f"bundle.json cannot be read: {exc}") from exc
    if not isinstance(manifest, dict):
        raise BundleError("bundle.json is not a JSON object")
    version = manifest.get("format_version")
    if not isinstance(version, int) or isinstance(version, bool):
        raise BundleError("bundle.json has no format_version")
    if version not in SUPPORTED_BUNDLE_FORMAT:
        raise BundleError(
            f"the bundle is format {version}, newer than this script reads ({max(SUPPORTED_BUNDLE_FORMAT)})")
    if not isinstance(manifest.get("session"), str) or not manifest["session"]:
        raise BundleError("bundle.json has no session")
    try:
        rows = read_links_csv(bundle / "links.csv")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise BundleError(f"links.csv cannot be read: {exc}") from exc
    return manifest, rows


# --- Errors -----------------------------------------------------------------------------------------------------


def _write_error(bundle, stage, exc) -> Path | None:
    """Write ``launcher_error.json`` into the bundle folder and the traceback to stderr; return the file's path
    or ``None`` when the folder cannot be written (the traceback is on stderr either way)."""
    text = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
    first = (str(exc).strip().splitlines() or [""])[0]
    message = f"{type(exc).__name__}: {first}" if first else type(exc).__name__
    sys.stderr.write(text)
    path = Path(bundle) / "launcher_error.json"
    try:
        # Atomic by hand (temp file, then replace): this script cannot import util.json_write, see the module docstring.
        scratch = path.with_name(path.name + ".tmp")
        with open(scratch, "w", encoding="utf-8") as handle:
            json.dump({"stage": stage, "message": message, "traceback": text}, handle)
        os.replace(scratch, path)
    except OSError as write_failure:
        sys.stderr.write(f"launcher_error.json could not be written: {write_failure}\n")
        return None
    return path


def _fail(bundle, stage, exc, code):
    _write_error(bundle, stage, exc)
    return code


# --- The window -------------------------------------------------------------------------------------------------


def _import_libraries():
    import geff
    import napari
    import networkx
    import numpy
    import tifffile
    from funtracks.import_export import export_to_geff, import_from_geff
    from funtracks.user_actions import UserDeleteEdge
    from motile_tracker.application_menus.main_app import StartupWidget
    from napari.utils.notifications import show_error
    from motile_tracker.data_views.views_coordinator.tracks_viewer import TracksViewer
    from qtpy.QtCore import QTimer
    from qtpy.QtWidgets import QPushButton

    return SimpleNamespace(
        geff=geff, napari=napari, networkx=networkx, np=numpy, tifffile=tifffile,
        export_to_geff=export_to_geff, import_from_geff=import_from_geff, UserDeleteEdge=UserDeleteEdge,
        show_error=show_error, StartupWidget=StartupWidget, TracksViewer=TracksViewer, QTimer=QTimer, QPushButton=QPushButton,
    )


def _versions():
    from importlib import metadata

    out = {}
    for name in _VERSION_PACKAGES:
        try:
            out[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            out[name] = "unknown"
    return out


def _scale_of(manifest, ndim) -> list[float] | None:
    """The ``scale`` a volume bundle states for its ``ndim`` axes (``t, z, y, x``), or ``None`` when it states none.

    Only a format 2 manifest has one; a format 1 manifest's is never read. A scale that is not one positive number per axis is
    a :class:`BundleError`, because Motile Tracker would take a wrong one without saying so."""
    if manifest.get("format_version", 1) < 2 or manifest.get("scale") is None:
        return None
    scale = manifest["scale"]
    if (not isinstance(scale, list) or len(scale) != ndim
            or not all(isinstance(v, (int, float)) and not isinstance(v, bool) and 0 < v < float("inf") for v in scale)):
        raise BundleError(f"bundle.json states a scale of {scale!r}, not one positive number for each of the {ndim} axes")
    return [float(v) for v in scale]


def _write_graph(libs, bundle, rows):
    """Write the sent graph as ``bundle/work/sent.geff`` (zarr format 2: the library's default is 3)."""
    nodes, edges = graph_rows(rows)
    graph = libs.networkx.DiGraph()
    for node_id, t, nucleus_id in nodes:
        graph.add_node(node_id, t=t, nucleus_id=nucleus_id)
    for parent, child in edges:
        graph.add_edge(parent, child)
    work = bundle / "work"
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    libs.geff.write(graph, work / "sent.geff", axis_names=["t"], axis_types=["time"], zarr_format=2)
    return work / "sent.geff"


def _send_back(libs, bundle, manifest, tracks):
    """Export what the editor holds to ``bundle/returned``; ``done.json`` is written last."""
    session = manifest.get("session")
    if not isinstance(session, str) or not session:
        raise BundleError("bundle.json has no session, so a return could not be matched to it")
    returned = bundle / "returned"
    if returned.exists():
        shutil.rmtree(returned)
    returned.mkdir()
    libs.export_to_geff(
        tracks, returned / "export", overwrite=True, seg_relabel=None,
        save_segmentation=True, seg_file_format="tiff",
    )
    graph, _metadata = libs.geff.read(returned / "export" / "tracks.geff")
    nodes_with_t = [(int(n), int(graph.nodes[n]["t"])) for n in graph.nodes]
    edges = [(int(u), int(v)) for u, v in graph.edges]
    rows = returned_rows(nodes_with_t, edges)
    (returned / "links.csv").write_text(format_returned_links(rows), encoding="utf-8", newline="")
    os.replace(returned / "segmentation.tif", returned / "labels.tif")
    done = {
        "format_version": DONE_FORMAT_VERSION,
        "session": session,
        "n_nodes": len(nodes_with_t),
        "n_links": len(edges),
        "labels_dtype": "int32",
        "sent_at": datetime.now(timezone.utc).isoformat(),
        "versions": _versions(),
    }
    temporary = returned / "done.json.tmp"
    temporary.write_text(json.dumps(done), encoding="utf-8")
    os.replace(temporary, returned / "done.json")
    return done


def _check_returned(libs, bundle, manifest, rows, cut):
    """The self-check's assertions on what a send-back wrote after the link *cut* (parent, child) was cut."""
    np = libs.np
    returned = bundle / "returned"
    sent_pairs = {(r["parent_node_id"], r["node_id"]) for r in rows if r["parent_node_id"] is not None}
    back = parse_returned_links((returned / "links.csv").read_text(encoding="utf-8"))
    back_pairs = {(p, n) for n, _t, p in back if p is not None}
    expected_pairs = sent_pairs - {cut}
    if len(back_pairs) != len(sent_pairs) - 1 or back_pairs != expected_pairs:
        raise SelfCheckFailed(
            f"expected {len(sent_pairs) - 1} links without {cut}, got {len(back_pairs)}: "
            f"{sorted(back_pairs ^ expected_pairs)[:5]}"
        )
    sent = libs.tifffile.imread(bundle / "labels.tif")
    labels = libs.tifffile.imread(returned / "labels.tif")
    if labels.dtype != np.int32 or labels.shape != sent.shape:
        raise SelfCheckFailed(f"returned labels are {labels.dtype} {labels.shape}, sent {sent.shape}")
    ids_by_frame = {}
    for r in rows:
        ids_by_frame.setdefault(r["t"], set()).add(r["nucleus_id"])
    base = int(manifest["node_id_base"])
    for t in range(sent.shape[0]):
        keep = np.isin(sent[t], sorted(ids_by_frame.get(t, ())))
        expected = np.where(keep, sent[t], 0)
        if not np.array_equal(decode_labels(labels[t], base), expected):
            raise SelfCheckFailed(f"frame {t} of the returned labels does not decode to the frame that was sent")
    return len(sent_pairs)


def _self_check(libs, bundle, manifest, rows, tv, button, outcome_error=None):
    """Everything a person does, done without one, to prove the installed libraries against this bundle."""
    editor = tv.tracks.graph_solution
    n_nodes = len(list(editor.node_ids()))
    n_links = len(list(editor.edge_ids()))
    if n_nodes != manifest["n_nodes"] or n_links != manifest["n_links"]:
        raise SelfCheckFailed(
            f"the editor holds {n_nodes} nodes and {n_links} links, the bundle sent "
            f"{manifest['n_nodes']} and {manifest['n_links']}"
        )
    with_parent = [r for r in rows if r["parent_node_id"] is not None]
    if not with_parent:
        raise SelfCheckFailed("the bundle has no link to cut")
    target = min(with_parent, key=lambda r: r["node_id"])
    cut = (target["parent_node_id"], target["node_id"])
    libs.UserDeleteEdge(tv.tracks, cut)
    button.click()
    if outcome_error is not None and outcome_error():
        raise SelfCheckFailed("the export failed, see the export error")
    sent = _check_returned(libs, bundle, manifest, rows, cut)
    print(f"self-check ok: nodes {n_nodes}, links sent {sent}, links returned {sent - 1}", flush=True)


def _run_window(libs, bundle, manifest, rows, self_check, progress):
    """Build the window and run it; returns the exit code. ``progress["stage"]`` names where a failure is."""
    progress["stage"] = "build"
    sent = _write_graph(libs, bundle, rows)
    viewer = libs.napari.Viewer()
    libs.StartupWidget(viewer, mode="editing")
    nuclear = libs.tifffile.imread(bundle / "nuclear.tif")
    # Motile Tracker 5.0.1 takes the scale per axis, time included, on the image and on the import (measured, row M7)
    scale = _scale_of(manifest, nuclear.ndim)
    viewer.add_image(nuclear, name="nuclear", **({"scale": scale} if scale else {}))
    tracks = libs.import_from_geff(
        sent, node_name_map={"time": "t", "seg_id": "nucleus_id"}, segmentation_path=bundle / "labels.tif",
        **({"scale": scale} if scale else {}),
    )
    tv = libs.TracksViewer.get_instance(viewer)
    tv.tracks_list.add_tracks(tracks, f"All-Well {manifest.get('well', '')} field {manifest.get('fov', '')}")
    button = libs.QPushButton("Send back to All-Well")
    outcome = {"error": None, "stage": None, "code": EXIT_OK}

    def on_click():
        try:
            _send_back(libs, bundle, manifest, tv.tracks)
        except Exception as exc:  # the window stays open so the person's edits are not lost; see the notes below
            outcome.update(error=exc, stage="export", code=EXIT_ERROR)
            _write_error(bundle, "export", exc)  # the traceback reaches stderr now, not when the window closes
            libs.show_error(f"Sending back failed: {type(exc).__name__}: {exc}. Nothing was sent; you can try again.")
            return
        outcome.update(error=None, stage=None, code=EXIT_OK)
        stale = bundle / "launcher_error.json"
        if stale.exists():
            stale.unlink()
        viewer.close()

    button.clicked.connect(on_click)
    viewer.window.add_dock_widget(button, name="All-Well", area="bottom")

    if self_check:
        def run_self_check():
            try:
                _self_check(libs, bundle, manifest, rows, tv, button, lambda: outcome["error"])
            except Exception as exc:  # the check's own verdict: stage self-check, exit 4
                if outcome["error"] is None:  # an export failure already recorded is the cause, keep it
                    outcome.update(error=exc, stage="self-check")
                outcome["code"] = EXIT_SELF_CHECK
                viewer.close()

        libs.QTimer.singleShot(_SELF_CHECK_DELAY_MS, run_self_check)

    progress["stage"] = "window"
    libs.napari.run()
    if outcome["error"] is not None:
        return _fail(bundle, outcome["stage"], outcome["error"], outcome["code"])
    return EXIT_OK


def main(argv=None):
    """Run the launcher; returns the process exit code."""
    argv = sys.argv if argv is None else argv
    try:
        bundle, self_check = parse_args(argv)
    except UsageError as exc:
        sys.stderr.write(f"{exc}\n")
        if exc.bundle is not None and exc.bundle.is_dir():
            _write_error(exc.bundle, "bundle", exc)
        return EXIT_BUNDLE
    try:
        manifest, rows = load_bundle(bundle)
    except BundleError as exc:
        return _fail(bundle, "bundle", exc, EXIT_BUNDLE)
    try:
        libs = _import_libraries()
    except Exception as exc:  # not only ImportError: an ABI, pydantic or Qt/GL plugin failure raises at import too
        return _fail(bundle, "import", exc, EXIT_IMPORT)
    progress = {"stage": "build"}
    try:
        return _run_window(libs, bundle, manifest, rows, self_check, progress)
    except Exception as exc:  # anything the window or the build raised: one error file, exit 1
        return _fail(bundle, progress["stage"], exc, EXIT_ERROR)


if __name__ == "__main__":
    sys.exit(main())
