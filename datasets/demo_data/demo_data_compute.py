"""Turn a downloaded, verified public archive (``util/public_data.py``) into an All-Well dataset folder.  Qt-free.

The converters are passed in by the caller, because a Datasets tool imports no other tool (ARCHITECTURE §6b): Zip
Loose Folder's ``convert_to_new_destination`` for CHO, Convert OME-TIFF's ``convert`` with its ``ConversionParams``
for tubhiswt.  Only the first :data:`TIMEPOINTS` timepoints are converted.

A destination that already holds anything is refused.  A failure or a cancel removes what the call wrote, so a
half-converted dataset never stands as a sample.  The extracted source files are removed either way.

CHO's TIFFs carry their pixel size only in a TIFF tag and Zip Loose writes none into the acquisition record, so
:func:`stamp_scale` writes it, with the Z step, into ``in/acquisition.json`` (:data:`CHO_UM_PER_PX`,
:data:`CHO_UM_PER_PLANE`, the dataset page's figures).  tubhiswt states neither, and its record says so.
"""
from __future__ import annotations

import shutil
import tempfile
import zipfile
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

from datasets.demo_data.catalogue import entry
from datasets.demo_data.check_compute import write_answer_key
from pipeline.zstack import stack_header
from util import acquisition_record
from util.aw_safe import swallow
from util.image_exts import is_run_input_member
from util.public_archives import ARCHIVES
from util.safe_delete import safe_rmtree
from util.schema import DEFAULT_SCHEMA, DEFAULT_SEP, parse_schema
from util.well_token import canonical_well_label, well_archives

TIMEPOINTS = 10

CHO_UM_PER_PX, CHO_UM_PER_PLANE = 0.202, 1.0
#: The two CHO sequences become the two fields of well A01.
CHO_FIELDS = (("01", "f0"), ("02", "f1"))

TUBHISWT_FOLDER = "tubhiswt-4D"
TUBHISWT_FIRST = "tubhiswt_C0_TP0.ome.tif"
TUBHISWT_MEMBERS = tuple(f"{TUBHISWT_FOLDER}/tubhiswt_C{c}_TP{t}.ome.tif" for c in (0, 1) for t in range(43))
#: How the file is read so that its T axis is time: one well, one field, every plane kept.
TUBHISWT_SETTINGS = dict(grid_rows=1, grid_cols=1, fovs_per_well=1, frame_order="time_in_pos", experiment="E",
                         z_import="kept", timepoint_subset=tuple(f"t{t}" for t in range(TIMEPOINTS)))

_NO_START = "The sample's files state no acquisition time"


class PrepareCancelled(Exception):
    """The caller cancelled; nothing of the dataset is left."""


class PrepareError(Exception):
    """The archive does not hold what the sample needs."""


def prepare_cho(archive: str | Path, dest: str | Path, convert_loose: Callable, *,
                log: Callable[[str], None] | None = None,
                cancelled: Callable[[], bool] | None = None) -> Path:
    """The first ten timepoints of both CHO sequences as the two fields of well A01 in *dest*, with their scale."""
    dest, asked = Path(dest), cancelled or (lambda: False)
    members = {f"Fluo-N3DH-CHO/{seq}/t{t:03d}.tif": f"ctc_nuc_A01_{field}_t{t:03d}.tif"
               for seq, field in CHO_FIELDS for t in range(TIMEPOINTS)}
    with _new_dataset(dest, asked) as source:
        _extract(Path(archive), members, source, asked)
        convert_loose(source, dest, filename_schema=DEFAULT_SCHEMA, filename_sep=DEFAULT_SEP,
                      log=log, is_cancelled=asked)
        stamp_scale(dest, CHO_UM_PER_PX, CHO_UM_PER_PLANE, source_name=ARCHIVES["cho"].filename)
        _finish(dest, "cho", asked)
    return dest


def prepare_tubhiswt(archive: str | Path, dest: str | Path, convert_ome: Callable, params_type: Callable, *,
                     log: Callable[[str], None] | None = None,
                     cancelled: Callable[[], bool] | None = None) -> Path:
    """The first ten timepoints of the two-channel tubhiswt stacks as well A01 of a plate in *dest*.

    *params_type* is Convert OME-TIFF's ``ConversionParams``, called with :data:`TUBHISWT_SETTINGS`.  All 86 files
    are extracted: the first one's metadata names the others.
    """
    dest, asked = Path(dest), cancelled or (lambda: False)
    members = {name: name.rsplit("/", 1)[1] for name in TUBHISWT_MEMBERS}
    with _new_dataset(dest, asked) as source:
        _extract(Path(archive), members, source, asked)
        convert_ome(source / TUBHISWT_FIRST, dest, params_type(**TUBHISWT_SETTINGS), log=log, is_cancelled=asked)
        _finish(dest, "tubhiswt", asked)
    return dest


def stamp_scale(dest: str | Path, um_per_px: float, um_per_plane: float, *, source_name: str | None = None) -> None:
    """Write the XY pixel size and, for stacks, the spacing of the source's planes into *dest*'s acquisition record.

    A dataset with no record gets one made from its well archives (their fields, timepoints, sizes and depths).
    """
    record = acquisition_record.read_record(dest) or _record_from_archives(Path(dest), source_name)
    for meta in record["timepoints"].values():
        meta["pixel_size_um"] = {"x": um_per_px, "y": um_per_px}
        if (meta.get("z_planes") or 1) > 1:
            meta["z_step_um"] = meta["z_step_acquired_um"] = um_per_plane
            meta["z_step_reason"] = None
            acquisition_record.record_plane_cut(meta, meta.get("z_plane_indices_kept"), z_import=meta.get("z_import"))
    acquisition_record.write_record(dest, record)


def _record_from_archives(dest: Path, source_name: str | None) -> dict:
    """A record naming every image in *dest*'s archives, with the size and depth their headers state."""
    fields = parse_schema(DEFAULT_SCHEMA)
    seen: dict[tuple[str, str, str], set] = {}
    for path in well_archives(dest / "in"):
        with zipfile.ZipFile(path) as archive:
            for name in archive.namelist():
                if not is_run_input_member(name):
                    continue
                parts = dict(zip(fields, Path(name).stem.split(DEFAULT_SEP)))
                rows, cols, _dtype, depth = stack_header(archive.read(name))
                tile = (canonical_well_label(parts["well"]), parts["fov"], parts["timepoint"])
                seen.setdefault(tile, set()).add((rows, cols, depth))
    if not seen:
        raise PrepareError(f"{dest} holds no images")
    record = acquisition_record.new_record(source_files=[source_name] if source_name else [])
    for timepoint in sorted({tp for _well, _field, tp in seen}):
        shapes = set().union(*(shape for (_w, _f, tp), shape in seen.items() if tp == timepoint))
        meta = acquisition_record.new_timepoint()
        meta["start_reason"] = _NO_START
        meta["tile_size_px"] = {"x": _agreed(c for _r, c, _d in shapes), "y": _agreed(r for r, _c, _d in shapes)}
        meta["z_planes"] = _agreed(d for _r, _c, d in shapes)
        meta["z_import"] = "kept" if (meta["z_planes"] or 1) > 1 else None
        record["timepoints"][timepoint] = meta
    for well, field, timepoint in sorted(seen):
        tile = {"well": well, "field": field, "timepoint": timepoint, "mosaic_xy_px": None, "stage_xy_um": None}
        if source_name:
            tile["source_file"] = source_name
        record["tiles"].append(tile)
    return record


def _agreed(values):
    values = set(values)
    return next(iter(values)) if len(values) == 1 else None


def _finish(dest: Path, sample_id: str, asked: Callable[[], bool]) -> None:
    """Write ``demo.json`` last, so a dataset that has one is whole."""
    if asked():
        raise PrepareCancelled("Cancelled.")
    sample = entry(sample_id)
    write_answer_key(dest, sample=sample_id, expected=None, source={
        "archive_sha256": ARCHIVES[sample.archive].sha256, "url": ARCHIVES[sample.archive].url,
        "terms": sample.terms, "attribution": sample.attribution,
        "links": [url for _label, url in sample.links]})


@contextmanager
def _new_dataset(dest: Path, asked: Callable[[], bool]) -> Iterator[Path]:
    """Yield a scratch folder for the source files, for filling the new or empty folder *dest*."""
    existed = dest.exists()
    if existed and (not dest.is_dir() or any(dest.iterdir())):
        raise FileExistsError(f"{dest} already holds files; choose a new, empty folder")
    dest.parent.mkdir(parents=True, exist_ok=True)
    # A folder of our own around the source files: the delete layer refuses one directly in the home folder.
    holder = Path(tempfile.mkdtemp(prefix=".sample-source-", dir=dest.parent))
    source = holder / "source"
    source.mkdir()
    try:
        yield source
    except BaseException as exc:
        _take_back(dest, existed)
        if isinstance(exc, Exception) and asked():   # the converters raise their own words for a cancel
            raise PrepareCancelled("Cancelled.") from exc
        raise
    finally:
        with swallow("removing the extracted sample source files"):
            safe_rmtree(source, inside=holder)
            holder.rmdir()


def _take_back(dest: Path, existed: bool) -> None:
    """Remove what a failed conversion wrote into *dest*, which held nothing before."""
    if not dest.is_dir():
        return
    for child in [*dest.iterdir()]:
        with swallow("removing a half-converted sample"):
            if child.is_dir() and not child.is_symlink():
                safe_rmtree(child, inside=dest)
            else:
                child.unlink()
    if not existed:
        with swallow("removing the half-converted sample's folder"):
            dest.rmdir()


def _extract(archive: Path, members: dict[str, str], folder: Path, asked: Callable[[], bool]) -> None:
    """Copy the named *members* of *archive* into *folder* under their new names; nothing else is read."""
    with zipfile.ZipFile(archive) as zf:
        held = set(zf.namelist())
        missing = [m for m in members if m not in held]
        if missing:
            raise PrepareError(f"{archive.name} does not hold {missing[0]}")
        for member, name in members.items():
            if asked():
                raise PrepareCancelled("Cancelled.")
            with zf.open(member) as src, (folder / name).open("wb") as out:
                shutil.copyfileobj(src, out)
