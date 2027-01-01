"""The bundle one field is sent to Motile Tracker in, and the return read back (tracker row L3, section 5.8).

A bundle is a folder of exactly four files, written by :func:`write_bundle`:

``nuclear.tif``
    the field's raw nuclear frames ``(T, Y, X)``, in the raw frames' own dtype, **not** corrected and not read
    through Review's display loaders; ``T`` is the number of the *well's* timepoints, so the stack index is the
    well's timepoint index and a timepoint the field lacks is an all-zero frame. A whole-volume run's field is
    ``(T, Z, Y, X)``: each frame is the stack of the planes the run kept.
``labels.tif``
    the field's ``_labels`` images ``(T, Y, X)`` (``(T, Z, Y, X)`` for a volume) as ``int32``, each frame **as it
    stands once the well's saved mask corrections are applied** (``review.data.effective_mask.effective_frame``, the one
    function every reader of an edited label image calls), label values unchanged (a label is a ``nucleus_id``), all
    zero where the field has no frame.
``links.csv``
    one row per cell of the field in the link table it is given (a cell a correction deleted is not in it),
    ``node_id,t,y,x,nucleus_id,parent_node_id``, sorted by ``node_id``.
``bundle.json``
    the manifest, written last; it records the ids of the field's track and mask operations that were **applied** at
    the moment of sending (an operation judged stale or not applicable was not in what was sent).

**Formats.** A 2-D field's bundle is ``format_version`` 1 and has the keys it always had. A whole-volume field's is
``format_version`` 2 and adds ``shape_vox`` (``[Z, Y, X]``), ``plane_indices`` (the acquisition index of each Z
position, which a returned paint is addressed by) and ``scale`` (``[1, z_um, y_um, x_um]`` for the axes ``t, z, y, x``,
or ``null`` when the run does not state both the pixel size and the Z step). ``z_um`` is the micrometres between two
**stored** planes: the run's own ``um_per_plane_index`` (read from the tracking record, which took it from the acquisition
record through ``util.acquisition_record.um_per_plane_index``) times the gap between the kept planes. Motile Tracker takes
one spacing, so a volume whose kept planes are not evenly spaced is refused (:data:`SENTENCE_UNEVEN_PLANES`).

The pixels are read with the tracking step's own readers (``pipeline.tracking.list_well_frames`` and
``read_field_stacks``), straight from ``in/<WELL>.zip`` and ``<WELL>_out.zip``, so what the editor shows is what the
step saw. Nothing is written until every refusal has been decided: a bundle that cannot be written leaves its
folder as it was.

:func:`read_returned` reads what the launcher sent back and checks that it belongs to this bundle. Qt-free;
``tifffile`` is imported inside the functions that use it.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from pipeline import track_tables as tt
from pipeline import tracking
from pipeline.zstack_record import recorded_plane_kept
from review.data import effective_mask, track_store
from util.acquisition_record import effective_z_step
from util.json_write import write_json_atomic

#: The newest ``format_version`` of ``bundle.json``, which only a whole-volume field's bundle has; the launcher refuses a
#: bundle of a newer one.
BUNDLE_FORMAT_VERSION = 2
#: The ``format_version`` of a 2-D field's bundle: unchanged, so an older launcher keeps working on 2-D runs.
FLAT_BUNDLE_FORMAT_VERSION = 1

NUCLEAR_FILE = "nuclear.tif"
LABELS_FILE = "labels.tif"
LINKS_FILE = "links.csv"
MANIFEST_FILE = "bundle.json"
LINKS_HEADER = "node_id,t,y,x,nucleus_id,parent_node_id"
RETURNED_DIR = "returned"
DONE_FILE = "done.json"

_POSITION_DECIMALS = 3
_SESSION = re.compile(r"[0-9a-f]{32}")
_LABELS_DTYPE = np.dtype(np.int32)

SENTENCE_NOT_THIS_BUNDLE = "The returned files do not belong to this bundle and were not read."
SENTENCE_WRONG_SIZE = "The returned label stack has a different size from the one that was sent and was not read."
SENTENCE_INCOMPLETE = "The returned files are incomplete and were not read."
#: A volume whose kept planes have no one spacing (``{planes}`` is :func:`pipeline.zstack.plane_words` of them).
#: Said with the send confirmation when a volume goes out with no scale (the record's own pixel size or Z step is missing).
SENTENCE_IN_VOXELS = "Sent in voxels: the acquisition record states no pixel size or Z step."
SENTENCE_UNEVEN_PLANES = "Motile Tracker needs evenly spaced planes; this dataset keeps {planes}."


class BundleRefused(Exception):
    """A field that cannot be written as a bundle; the message is the sentence the page shows."""


class ReturnRejected(Exception):
    """A return that must not be read as this bundle's; the message is the sentence the page shows."""


@dataclass(frozen=True)
class BundleInfo:
    """What was written: ``n_nodes`` rows of ``links.csv``, ``n_links`` of them with a parent, the field's shape."""

    n_nodes: int
    n_links: int
    shape_px: tuple[int, int]
    #: A whole-volume field was sent with no scale (the record states no pixel size or no Z step): the editor works in voxels.
    in_voxels: bool = False


@dataclass(frozen=True)
class Returned:
    """A return read back: ``done.json``'s dict, ``returned/links.csv`` (``node_id``, ``t``, ``parent_node_id`` as
    ``Int64``, an empty parent ``<NA>``) and ``returned/labels.tif`` as it was written, ``(T, Y, X)``."""

    done: dict
    links: pd.DataFrame
    labels: np.ndarray


# --- What the record says ---------------------------------------------------------------------------------------


def _text(value: object) -> str | None:
    return value if isinstance(value, str) and value else None


def _node_id_base(record: Mapping) -> int:
    parameters = record.get("parameters")
    base = parameters.get("node_id_base") if isinstance(parameters, Mapping) else None
    if not isinstance(base, int) or isinstance(base, bool) or base < 2:
        raise BundleRefused(
            f"The tracking record of {record.get('well', 'this well')} does not say how its cells are numbered, "
            "so the field cannot be sent."
        )
    return base


def _timepoints(record: Mapping) -> list[str]:
    timepoints = record.get("timepoints")
    if not isinstance(timepoints, list) or not all(isinstance(t, str) for t in timepoints):
        raise BundleRefused(
            f"The tracking record of {record.get('well', 'this well')} has no list of timepoints, "
            "so the field cannot be sent."
        )
    return timepoints


def naming(record: Mapping) -> tuple[str, str, str]:
    """The record's own ``filename_schema``, ``filename_sep`` and ``nuclear_token``, or a refusal."""
    parameters = record.get("parameters")
    provenance = record.get("provenance")
    schema = _text(parameters.get("filename_schema")) if isinstance(parameters, Mapping) else None
    sep = _text(parameters.get("filename_sep")) if isinstance(parameters, Mapping) else None
    token = _text(provenance.get("nuclear_token")) if isinstance(provenance, Mapping) else None
    if schema is None or sep is None or token is None:
        raise BundleRefused(
            f"The tracking record of {record.get('well', 'this well')} does not say how its images are named, "
            "so the field cannot be sent."
        )
    return schema, sep, token


def _field_cells(cells: pd.DataFrame, fov: str) -> pd.DataFrame:
    return cells[cells["fov"].astype(str) == str(fov)]


def max_node_id(cells: pd.DataFrame, record: dict, fov: str) -> int:
    """The largest node id the field's cells would have: ``(T - 1) * base`` plus its largest ``nucleus_id``.

    ``T`` is the number of the well's timepoints and ``base`` the record's own ``node_id_base``. A field with no
    cell counts its largest nucleus id as 0. Compare it with ``pipeline.track_tables.MAX_EDITOR_NODE_ID``.
    """
    base = _node_id_base(record)
    last_index = max(len(_timepoints(record)) - 1, 0)
    mine = _field_cells(cells, fov)
    largest = int(mine["nucleus_id"].astype("int64").max()) if len(mine) else 0
    return last_index * base + largest


# --- The rows of links.csv ----------------------------------------------------------------------------------------


def _drift_of(record: Mapping, fov: str, timepoint: str) -> tuple[float, float]:
    """The field's cumulative drift ``(row, col)`` at *timepoint*; a missing entry is a refusal, never zero."""
    fields = record.get("fields")
    entry = fields.get(fov) if isinstance(fields, Mapping) else None
    drift = entry.get("drift") if isinstance(entry, Mapping) else None
    shift = drift.get(timepoint) if isinstance(drift, Mapping) else None
    if not isinstance(shift, (list, tuple)) or len(shift) != 2:
        raise BundleRefused(
            f"The tracking record of {record.get('well', 'this well')} has no drift for field {fov} at "
            f"{timepoint}, so the cells' positions in the images cannot be given."
        )
    return float(shift[0]), float(shift[1])


def _rows(cells: pd.DataFrame, record: Mapping, fov: str, base: int) -> list[tuple]:
    """``(node_id, t, y, x, nucleus_id, parent_node_id | None)`` per cell of the field, sorted by node id."""
    index_of = {token: i for i, token in enumerate(_timepoints(record))}
    mine = _field_cells(cells, fov)
    rows: list[tuple] = []
    for cell in mine.itertuples(index=False):
        token, nucleus = str(cell.timepoint), int(cell.nucleus_id)
        if token not in index_of:
            raise BundleRefused(f"Cell {nucleus} of field {fov} is at {token}, which is not a timepoint of the well.")
        t = index_of[token]
        drift_row, drift_col = _drift_of(record, fov, token)
        parent = None
        if not (pd.isna(cell.prev_timepoint) or pd.isna(cell.prev_nucleus_id)):
            before = str(cell.prev_timepoint)
            if before not in index_of:
                raise BundleRefused(
                    f"Cell {nucleus} of field {fov} follows a cell at {before}, which is not a timepoint of the well."
                )
            parent = _node(index_of[before], int(cell.prev_nucleus_id), base)
        y = round(float(cell.corrected_row_px) - drift_row, _POSITION_DECIMALS) + 0.0
        x = round(float(cell.corrected_col_px) - drift_col, _POSITION_DECIMALS) + 0.0
        rows.append((_node(t, nucleus, base), t, y, x, nucleus, parent))
    rows.sort(key=lambda row: row[0])
    present = {row[0] for row in rows}
    for row in rows:
        if row[5] is not None and row[5] not in present:
            raise BundleRefused(
                f"Cell {row[4]} of field {fov} follows a cell that is not in the field's tracks, "
                "so the field cannot be sent."
            )
    return rows


def _node(t: int, nucleus_id: int, base: int) -> int:
    try:
        return tt.node_id(t, nucleus_id, base)
    except tt.TrackingRefused as err:
        raise BundleRefused(str(err)) from err


def _links_text(rows: list[tuple]) -> str:
    lines = [LINKS_HEADER]
    for node, t, y, x, nucleus, parent in rows:
        lines.append(f"{node},{t},{y:.{_POSITION_DECIMALS}f},{x:.{_POSITION_DECIMALS}f},{nucleus},"
                     f"{'' if parent is None else parent}")
    return "\n".join(lines) + "\n"


# --- The stacks ---------------------------------------------------------------------------------------------------


def _effective_labels(
    stacks: tracking.FieldStacks, *, out_dir: Path, well: str, schema: str, sep: str
) -> tuple[np.ndarray, list[str]]:
    """The field's label stack with every frame passed through ``effective_frame``, and the ids of the mask
    operations that were applied to it (sorted). A frame whose mask corrections cannot be used is refused, never
    sent as if edited."""
    edited = np.empty(stacks.labels.shape, dtype=_LABELS_DTYPE)
    applied: set[str] = set()
    # a volume's pixel corrections are addressed by the acquisition plane, which is not the stack position once planes were cut
    planes = tuple(stacks.z_plane_indices) if stacks.is_volume and stacks.z_plane_indices is not None else None
    for position, token in enumerate(stacks.timepoints):
        found = effective_mask.effective_frame(
            out_dir, well, stacks.fov, token, stacks.labels[position], schema=schema, sep=sep, plane_indices=planes
        )
        if found.problem:
            raise BundleRefused(f"{found.problem.rstrip('.')}, so field {stacks.fov} cannot be sent.")
        edited[position] = found.mask
        if found.report is not None:
            applied.update(found.report.applied)
    return edited, sorted(applied)


def _scatter(
    stacks: tracking.FieldStacks, well_timepoints: list[str], labels_stack: np.ndarray | None = None
) -> tuple[np.ndarray, np.ndarray]:
    """The field's two stacks laid on the well's timepoints: index ``i`` is the well's ``i``-th timepoint; each frame
    is ``(Y, X)``, or ``(Z, Y, X)`` for a whole-volume field.

    *labels_stack* replaces the stacks' own labels (the effective ones) when given."""
    source = stacks.labels if labels_stack is None else labels_stack
    index_of = {token: i for i, token in enumerate(well_timepoints)}
    n = len(well_timepoints)
    frame_shape = tuple(stacks.labels.shape[1:])     # (Y, X), or (Z, Y, X) for a whole-volume field
    nuclear = np.zeros((n, *frame_shape), dtype=stacks.images.dtype)
    labels = np.zeros((n, *frame_shape), dtype=_LABELS_DTYPE)
    for position, token in enumerate(stacks.timepoints):
        if token not in index_of:
            raise BundleRefused(f"Field {stacks.fov} has a frame at {token}, which is not a timepoint of the well.")
        nuclear[index_of[token]] = stacks.images[position]
        labels[index_of[token]] = source[position]
    return nuclear, labels


def _frame_checksums_of(
    stacks: tracking.FieldStacks, well_timepoints: list[str], checksums: Mapping[tuple[str, str], str], fov: str
) -> list[str | None]:
    present = set(stacks.timepoints)
    out: list[str | None] = []
    for token in well_timepoints:
        if token not in present:
            out.append(None)
            continue
        try:
            out.append(checksums[(fov, token)])
        except KeyError:
            raise BundleRefused(f"Field {fov} at {token} has no checksum, so the field cannot be sent.") from None
    return out


# --- A volume's planes and scale ----------------------------------------------------------------------------------


def _volume_keys(stacks: tracking.FieldStacks, record: Mapping) -> dict:
    """The manifest keys only a whole-volume field's bundle has: ``shape_vox``, ``plane_indices`` and ``scale``.

    Raises :class:`BundleRefused` (:data:`SENTENCE_UNEVEN_PLANES`) when the kept planes have no one spacing, because
    Motile Tracker takes one Z scale for the whole stack. The scale is ``[1, z_um, y_um, x_um]``, from the numbers the
    tracking step derived its own distances with (``track_store.record_scales``, the record's ``um_per_px`` and
    ``um_per_plane_index``); ``z_um`` is that per-original-plane figure times the gap between the kept planes
    (``util.acquisition_record.effective_z_step``, the one rule for that gap). ``None`` unless the record states both numbers: the
    editor then works in voxels, as it did before it was told a scale.
    """
    # heavy: would load tifffile
    from pipeline.zstack import plane_words

    depth = int(stacks.labels.shape[1])
    planes = tuple(range(depth)) if stacks.z_plane_indices is None else tuple(int(i) for i in stacks.z_plane_indices)
    gap, _reason = effective_z_step(1.0, planes)
    if len(planes) > 1 and gap is None:
        raise BundleRefused(SENTENCE_UNEVEN_PLANES.format(planes=plane_words(planes)))
    scales = track_store.record_scales(record)
    scale = None
    if scales:
        scale = [1.0, scales["um_per_plane_index"] * (gap or 1.0), scales["um_per_px"], scales["um_per_px"]]
    return {
        "shape_vox": [int(n) for n in stacks.labels.shape[1:]],
        "plane_indices": list(planes),
        "scale": scale,
    }


# --- Writing ------------------------------------------------------------------------------------------------------


def write_bundle(
    dest: Path,
    *,
    well: str,
    fov: str,
    in_zip: Path,
    out_zip: Path,
    record: dict,
    cells: pd.DataFrame,
    frame_checksums: Mapping[tuple[str, str], str],
    session: str,
    created_at: str,
    track_op_ids: Sequence[str] = (),
    out_dir: Path | None = None,
) -> BundleInfo:
    """Write the four files of *fov*'s bundle into the existing, empty folder *dest*.

    *record* is the well's parsed record, *cells* its link table after corrections (``WellTracks.links``) and
    *frame_checksums* the store's ``(fov, timepoint)`` mapping. Raises :class:`BundleRefused`, with nothing
    written, when the record does not say how the images are named, when the field's largest node id exceeds the
    editor's limit, when *session* is not 32 lower-case hex digits, or when the reader cannot read the field. A
    ``TrackFormatError`` from the reader (an input or output archive that cannot be opened) propagates unchanged.

    ``labels.tif`` holds the **effective** masks: each frame goes through ``effective_frame`` (*out_dir*, the dataset's
    output folder, defaults to the folder of *out_zip*); a frame whose mask corrections file cannot be used (newer,
    unreadable, or an archive that cannot be read) refuses the whole field. The ids of the mask operations that
    were applied are what the manifest's ``mask_op_ids`` records.

    *track_op_ids* are the ids of the field's saved track operations that were applied to *cells* (the links are
    already the corrected ones); they are written to the manifest so that the return can tell whether either history
    changed since (a return of a field edited in the meantime is refused, never merged).
    """
    import tifffile

    dest = Path(dest)
    if not _SESSION.fullmatch(session if isinstance(session, str) else ""):
        raise BundleRefused("The bundle's session must be 32 lower-case hexadecimal digits.")
    schema, sep, nuclear_token = naming(record)
    base = _node_id_base(record)
    well_timepoints = _timepoints(record)
    largest = max_node_id(cells, record, fov)
    if largest > tt.MAX_EDITOR_NODE_ID:
        raise BundleRefused(
            "This field cannot be sent for correction: its movie has more timepoints than Motile Tracker can number."
        )
    rows = _rows(cells, record, fov, base)

    frames = tracking.list_well_frames(
        Path(in_zip), Path(out_zip), schema=schema, sep=sep, nuclear_token=nuclear_token
    )
    try:
        # The frames the step linked: under a Z handling it reduced each stack, and sending page 0 as the nuclear
        # image would show the editor a frame the linker never saw. A record with no ``z`` reads as no handling.
        z_spec, phase = tracking.z_spec_from_record(record)
        if z_spec is not None:                  # the record's indices are the acquisition's; a member that does not say which planes it holds is mapped by the dataset's list

            z_spec = z_spec.with_kept(recorded_plane_kept(Path(in_zip).parent))
        stacks = tracking.read_field_stacks(Path(in_zip), Path(out_zip), frames, fov, z_spec=z_spec, phase=phase)
    except tracking.FieldSkipped as err:
        raise BundleRefused(str(err)) from err
    volume_keys = _volume_keys(stacks, record) if stacks.is_volume else {}
    edited, mask_op_ids = _effective_labels(
        stacks, out_dir=Path(out_zip).parent if out_dir is None else Path(out_dir), well=well, schema=schema, sep=sep
    )
    nuclear, labels = _scatter(stacks, well_timepoints, edited)
    checksums = _frame_checksums_of(stacks, well_timepoints, frame_checksums, fov)
    n_links = sum(1 for row in rows if row[5] is not None)

    # ``photometric`` is stated because tifffile stores a (3, H, W) or (4, H, W) array as ONE planar-RGB
    # page otherwise, which a field of a three- or four-timepoint well would be.
    tifffile.imwrite(dest / NUCLEAR_FILE, nuclear, photometric="minisblack")
    tifffile.imwrite(dest / LABELS_FILE, labels, photometric="minisblack")
    (dest / LINKS_FILE).write_bytes(_links_text(rows).encode("utf-8"))
    write_json_atomic(
        dest / MANIFEST_FILE,
        {
            "format_version": BUNDLE_FORMAT_VERSION if volume_keys else FLAT_BUNDLE_FORMAT_VERSION,
            "session": session,
            "well": well,
            "fov": fov,
            "timepoints": list(well_timepoints),
            "frames": checksums,
            "node_id_base": base,
            "shape_px": [stacks.shape_px[0], stacks.shape_px[1]],
            "n_nodes": len(rows),
            "n_links": n_links,
            "nuclear_dtype": nuclear.dtype.name,
            "labels_dtype": labels.dtype.name,
            "nuclear_token": nuclear_token,
            "track_op_ids": [str(i) for i in track_op_ids],
            "mask_op_ids": [str(i) for i in mask_op_ids],
            "created_at": created_at,
            **volume_keys,
        },
    )
    return BundleInfo(n_nodes=len(rows), n_links=n_links, shape_px=stacks.shape_px,
                      in_voxels=bool(volume_keys) and volume_keys["scale"] is None)


# --- Reading the return ---------------------------------------------------------------------------------------------


def _read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as err:
        raise ReturnRejected(SENTENCE_NOT_THIS_BUNDLE) from err
    if not isinstance(data, dict):
        raise ReturnRejected(SENTENCE_NOT_THIS_BUNDLE)
    return data


def read_returned(dest: Path) -> Returned | None:
    """What the launcher sent back, or ``None`` until ``returned/done.json`` exists.

    Raises :class:`ReturnRejected` when ``done.json``'s session is not ``bundle.json``'s, when a returned file is
    missing or cannot be read as what it should be, and when the returned label stack's shape is not the one that
    was sent.
    """
    import tifffile

    dest = Path(dest)
    returned = dest / RETURNED_DIR
    done_path = returned / DONE_FILE
    if not done_path.is_file():
        return None
    done = _read_json(done_path)
    sent = _read_json(dest / MANIFEST_FILE)
    if done.get("session") != sent.get("session") or not isinstance(sent.get("session"), str):
        raise ReturnRejected(SENTENCE_NOT_THIS_BUNDLE)
    try:
        expected = _sent_shape(sent)
        links = pd.read_csv(
            returned / "links.csv",
            dtype={"node_id": "Int64", "t": "Int64", "parent_node_id": "Int64"},
            encoding="utf-8",
        )
        if links.columns.tolist() != ["node_id", "t", "parent_node_id"]:
            raise ValueError("the returned links have the wrong columns")
        labels = np.asarray(tifffile.imread(returned / "labels.tif"))
    except (OSError, ValueError, TypeError, tifffile.TiffFileError) as err:
        raise ReturnRejected(SENTENCE_INCOMPLETE) from err
    labels = as_stack(labels, expected)
    if tuple(labels.shape) != expected:
        raise ReturnRejected(SENTENCE_WRONG_SIZE)
    return Returned(done=done, links=links, labels=labels)


def _sent_shape(sent: Mapping) -> tuple[int, ...]:
    """``(T, rows, cols)`` of the stack that was sent, ``(T, Z, rows, cols)`` for a whole-volume field's bundle (the one
    that states ``shape_vox``), from ``bundle.json``; ``ValueError`` when it does not say."""
    timepoints, shape = sent.get("timepoints"), sent.get("shape_px")
    if not isinstance(timepoints, list) or not isinstance(shape, list) or len(shape) != 2:
        raise ValueError("bundle.json does not say what size was sent")
    if not all(isinstance(n, int) and not isinstance(n, bool) and n > 0 for n in shape):
        raise ValueError("bundle.json does not say what size was sent")
    if "shape_vox" in sent:
        vox = sent["shape_vox"]
        if (not isinstance(vox, list) or len(vox) != 3 or vox[1:] != shape
                or not all(isinstance(n, int) and not isinstance(n, bool) and n > 0 for n in vox)):
            raise ValueError("bundle.json does not say what size was sent")
        return len(timepoints), vox[0], vox[1], vox[2]
    return len(timepoints), shape[0], shape[1]


def as_stack(labels: np.ndarray, expected: tuple[int, ...]) -> np.ndarray:
    """*labels* as the stack *expected* names, when TIFF's own squeezing is the only difference.

    ``tifffile`` drops every axis of length one, so a one-timepoint field reads back ``(Y, X)`` (or ``(Z, Y, X)``) and a
    one-plane volume ``(T, Y, X)``. Axes of length one are put back when what is left is exactly *expected*'s other axes in
    order; anything else, a transposed or resized stack included, is returned as it is for the caller to refuse."""
    labels = np.asarray(labels)
    if labels.ndim == len(expected):
        return labels
    if tuple(n for n in labels.shape if n != 1) == tuple(n for n in expected if n != 1):
        return labels.reshape(expected)
    return labels
