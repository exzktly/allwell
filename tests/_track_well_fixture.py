"""A well to run ``python -m pipeline.tracking`` on, and the stand-ins that let it run without Trackastra.

Shared by ``tests/test_track_step.py`` (the command's own tests) and ``tests/test_reuse_is_keyed_completely.py`` (the
two keys of the step's reuse decision that live in ``track_well`` and not in ``field_is_current``).

The well ``A01`` has two fields. Field ``"1"`` has every timepoint ``T1`` to ``T6``; field ``"2"`` lacks ``T4``. Each
field holds three discs of radius 3, 14 rows apart, moving two columns a timepoint (so a nearest-centroid linker
that gives up beyond 6 px links every disc to its own earlier self). The two fields' discs sit on different rows, so
a call of the linker names its field by the row of the first disc in its first frame: 10 for field ``"1"``, 12 for
field ``"2"``.
"""

from __future__ import annotations

import io
import json
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd
import tifffile

from pipeline.zstack import write_stack

SCHEMA = "experiment:channel:well:fov:timepoint"
SEP = "_"
TOKEN = "DAPI"
WELL = "A01"
WELL_TIMEPOINTS = ("T1", "T2", "T3", "T4", "T5", "T6")
FIELD_TIMEPOINTS = {"1": WELL_TIMEPOINTS, "2": ("T1", "T2", "T3", "T5", "T6")}
FIELD_FIRST_ROW = {"1": 10, "2": 12}
SHAPE = (48, 48)
MAX_LINK_PX = 6.0


def tif(array: np.ndarray) -> bytes:
    buffer = io.BytesIO()
    tifffile.imwrite(buffer, array)
    return buffer.getvalue()


def stack_tif(planes: np.ndarray) -> bytes:
    """A ``ZYX`` multi-page TIFF. ``photometric="minisblack"`` is not optional: tifffile writes a three- or
    four-plane array as one planar-RGB page without it."""
    buffer = io.BytesIO()
    tifffile.imwrite(buffer, planes, photometric="minisblack", metadata={"axes": "ZYX"})
    return buffer.getvalue()


def raw_member(fov: str, timepoint: str) -> str:
    return f"exp_{TOKEN}_{WELL}_{fov}_{timepoint}.tif"


def label_member(fov: str, timepoint: str) -> str:
    return f"exp_{TOKEN}_{WELL}_{fov}_{timepoint}_labels.tif"


def discs(fov: str, timepoint: str, *, radius: int = 3, extra: tuple[tuple[int, int, int], ...] = (),
          dtype=np.uint16) -> np.ndarray:
    """The label frame of one field at one timepoint: discs 1 to 3, then each ``(label, row, col)`` of *extra*."""
    step = WELL_TIMEPOINTS.index(timepoint)
    rows, cols = np.mgrid[0 : SHAPE[0], 0 : SHAPE[1]]
    frame = np.zeros(SHAPE, dtype=dtype)
    centres = [(k + 1, FIELD_FIRST_ROW[fov] + 14 * k, 10 + 2 * step) for k in range(3)] + list(extra)
    for label, r0, c0 in centres:
        frame[(rows - r0) ** 2 + (cols - c0) ** 2 <= radius**2] = label
    return frame


def build_well(
    folder: Path,
    *,
    changed: dict[tuple[str, str], np.ndarray] | None = None,
    extra_raw: tuple[tuple[str, str], ...] = (),
    stack_planes: int = 1,
    label_planes: int = 1,
    label_extent: tuple[int, int] | None = None,
    label_indices: tuple[int, ...] | None = None,
    raw_indices: tuple[int, ...] | None = None,
) -> tuple[Path, Path]:
    """Write ``A01.zip`` and ``A01_out.zip`` into *folder*; *changed* replaces a label frame, *extra_raw* adds a
    nuclear image with no label image (a timepoint only the raw archive knows).

    With ``stack_planes`` above 1 each raw member is a stack of that many planes whose plane *k* is the frame a
    single-plane well holds times ``k + 1``, so the last plane is the brightest.

    With ``label_planes`` above 1 each label member is a stack of that many pages, as a whole-volume run writes it
    (``write_stack``), holding the frame's discs on the pages ``label_extent`` names (first and last, inclusive; every
    page by default) and nothing on the others. ``label_indices`` tags the stack with the acquisition index of each page
    (``write_stack(plane_indices=)``); without it the stack carries no record of its planes. ``raw_indices`` does the same for
    the raw stacks, which then stand for a dataset whose converter kept only those acquisition planes (its length is
    ``stack_planes``)."""
    changed = changed or {}
    folder.mkdir(parents=True, exist_ok=True)
    in_zip, out_zip = folder / f"{WELL}.zip", folder / f"{WELL}_out.zip"
    with zipfile.ZipFile(in_zip, "w") as raw, zipfile.ZipFile(out_zip, "w") as out:
        for fov, timepoints in FIELD_TIMEPOINTS.items():
            for tp in timepoints:
                labels = changed.get((fov, tp), discs(fov, tp))
                single = (labels > 0).astype(np.uint16) * 900 + 100
                if stack_planes > 1 and raw_indices is not None:
                    buffer = io.BytesIO()
                    write_stack(buffer, np.stack([single * (k + 1) for k in range(stack_planes)]), z_step_um=None,
                                plane_indices=raw_indices)
                    raw.writestr(raw_member(fov, tp), buffer.getvalue())
                elif stack_planes > 1:
                    raw.writestr(raw_member(fov, tp), stack_tif(np.stack([single * (k + 1) for k in range(stack_planes)])))
                else:
                    raw.writestr(raw_member(fov, tp), tif(single))
                if label_planes > 1:
                    first, last = label_extent or (0, label_planes - 1)
                    pages = np.stack([labels if first <= k <= last else np.zeros_like(labels) for k in range(label_planes)])
                    buffer = io.BytesIO()
                    write_stack(buffer, pages, z_step_um=None, plane_indices=label_indices)
                    out.writestr(label_member(fov, tp), buffer.getvalue())
                else:
                    out.writestr(label_member(fov, tp), tif(labels))
        # what a real output archive holds beside the label images, none of which is a field's frame
        out.writestr("overview_labels.tif", tif(np.ones(SHAPE, dtype=np.uint16)))
        out.writestr(f"__MACOSX/._{label_member('1', 'T1')}", b"not a tiff")
        out.writestr("A01/", b"")
        out.writestr(".DS_Store", b"\x00\x01")
        for fov, tp in extra_raw:
            raw.writestr(raw_member(fov, tp), tif(np.full(SHAPE, 100, dtype=np.uint16)))
    return in_zip, out_zip


def argv(in_zip: Path, out_zip: Path, tracks: Path, *extra: str) -> list[str]:
    return [
        "--in_zip", str(in_zip), "--out_zip", str(out_zip), "--tracks_dir", str(tracks), "--well", WELL,
        "--filename_schema", SCHEMA, "--filename_sep", SEP, "--nuclear_token", TOKEN, "--no_drift", *extra,
    ]


@dataclass
class Linker:
    """A stand-in for ``link_stack``: each disc of a frame to the nearest disc of the frame before, within 6 px (the Z
    distance counts too when the labels are a volume's, whose centroids have a ``z``).

    Records one entry per call: ``(field_first_row, frames, mode, shape)``. ``raises`` maps a first row to an
    exception to raise instead of linking. With *log_dir* each call also writes ``call<N>.npz`` (the frames and labels it was
    given) and ``call<N>.json`` (``mode``, ``model``, ``volume``), which is how a linker running in another process
    (``tests/_track_e2e``'s interpreter) tells the test what it received.
    """

    calls: list[tuple[int, int, str, tuple[int, ...]]] = field(default_factory=list)
    #: The image stack each call was given, in the same order as ``calls``.
    images: list[np.ndarray] = field(default_factory=list)
    #: The model each call was given, in the same order as ``calls``.
    models: list[str] = field(default_factory=list)
    raises: dict[int, Exception] = field(default_factory=dict)
    log_dir: Path | None = None

    def __call__(self, images, labels, *, mode, model, device="auto"):
        from pipeline import tracking as trk

        cells = trk.cell_centroids(labels)
        volume = "z" in cells.columns
        first = cells[cells["t"] == 0]
        key = int(round(float(first["row"].min()))) if len(first) else -1
        if self.log_dir is not None:
            index = len(self.calls)
            np.savez(self.log_dir / f"call{index}.npz", images=np.asarray(images), labels=np.asarray(labels))
            (self.log_dir / f"call{index}.json").write_text(json.dumps({"mode": mode, "model": model, "volume": volume}))
        self.calls.append((key, int(labels.shape[0]), mode, tuple(images.shape)))
        self.images.append(np.array(images))
        self.models.append(model)
        if key in self.raises:
            raise self.raises[key]
        rows = []
        for t in range(1, labels.shape[0]):
            before, now = cells[cells["t"] == t - 1], cells[cells["t"] == t]
            for _, cell in now.iterrows():
                if len(before) == 0:
                    continue
                gap = (before["row"] - cell["row"]) ** 2 + (before["col"] - cell["col"]) ** 2
                if volume:
                    gap = gap + (before["z"] - cell["z"]) ** 2
                dist = np.sqrt(gap.to_numpy())
                nearest = int(np.argmin(dist))
                if dist[nearest] <= MAX_LINK_PX:
                    rows.append((t - 1, int(before["nucleus_id"].iloc[nearest]), t, int(cell["nucleus_id"]), 1.0))
        return pd.DataFrame(rows, columns=list(trk.EDGE_COLUMNS)).astype(
            {"t_prev": np.int64, "id_prev": np.int64, "t_next": np.int64, "id_next": np.int64,
             "weight": np.float64}
        )

    def fields_linked(self) -> list[int]:
        """The first rows of the calls, in order: 10 is field ``"1"``, 12 is field ``"2"``."""
        return [call[0] for call in self.calls]


def stub_write_geff(graph, store_path, *, extra, **axes) -> None:
    """Stands in for ``pipeline.tracking._write_geff``, the one place ``geff`` is imported (it is not in the test
    stack): a directory with one file saying which nodes (id and attributes), edges and extra block the real call
    would have got. A volume field's call also passes its axis arguments (``volume``, ``um_per_px``,
    ``um_per_plane_index``), which the file then records under ``axes``; a 2-D field's call passes none."""
    store_path = Path(store_path)
    store_path.mkdir(parents=True)
    # created out of sorted order, so the member order of the archive is the exporter's, not the file system's
    (store_path / "z_first.txt").write_text("z")
    (store_path / "a_second.txt").write_text("a")
    (store_path / "stub.json").write_text(
        json.dumps(
            {
                "nodes": [[node, graph.nodes[node]] for node in sorted(graph.nodes)],
                "edges": sorted(graph.edges),
                "extra": extra,
                **({"axes": axes} if axes else {}),
            },
            sort_keys=True,
        )
    )


def apply_stubs(setter, linker: Linker) -> Linker:
    """Replace ``link_stack`` (with *linker*), ``stack_limit_bytes``, the GEFF writer, ``weights_hash`` and ``linker_versions`` on
    ``pipeline.tracking`` by ``setter(module, name, value)``: ``monkeypatch.setattr`` in a test, plain ``setattr`` in the
    interpreter ``tests/_track_e2e`` writes for a subprocess. The one list of what stands in for Torch and Trackastra."""
    from pipeline import tracking as trk

    setter(trk, "link_stack", linker)
    # the real limit is half the memory the container has left, which a busy or small one makes a few MB
    setter(trk, "stack_limit_bytes", lambda: 1 << 40)
    setter(trk, "_write_geff", stub_write_geff)
    setter(trk, "weights_hash", lambda model: "0123456789abcdef0123")
    setter(trk, "linker_versions", lambda: {"trackastra": "0.5.3", "motile": "0.4.0", "torch": "2.4.1"})
    return linker


def install_stubs(monkeypatch) -> Linker:
    """Patch ``link_stack``, ``weights_hash``, ``linker_versions`` and the GEFF writer, and return the linker."""
    return apply_stubs(monkeypatch.setattr, Linker())
