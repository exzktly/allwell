"""Turn a downloaded, verified public archive (``util/public_data.py``) into an All-Well dataset folder.  Qt-free.

The converters are passed in by the caller, because a Datasets tool imports no other tool (ARCHITECTURE §6b): Zip
Loose Folder's ``convert_to_new_destination`` for every downloaded sample.  Every timepoint each archive holds is
converted: the 92 of each Cell Tracking Challenge sequence (CHO, HeLa, GOWT1) and the mouse embryos' eleven.

A destination that already holds anything is refused.  A failure or a cancel removes what the call wrote, so a
half-converted dataset never stands as a sample.  The extracted source files are removed either way; they sit in a
``.sample-source-*`` folder beside *dest* that names its owning process (``core.process``), and a later prepare into
the same parent removes any such folder whose owner is no longer running (a prepare that was killed).

No sample's TIFFs hand Zip Loose a scale (CHO's carry the pixel size only in a TIFF tag, the others carry none), so
:func:`stamp_scale` writes it, with the Z step of a stack, into ``in/acquisition.json``.  The figures are each dataset
page's own (:data:`CTC_SEQUENCES`, :data:`BBBC050_UM_PER_PX`, :data:`BBBC050_UM_PER_PLANE`).
"""
from __future__ import annotations

import re
import shutil
import tempfile
import zipfile
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from core.process import OWNER_FILE, owner_alive, write_owner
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

#: The frames of each Cell Tracking Challenge training sequence (``t000`` ... ``t091``), all converted.
CTC_TIMEPOINTS = 92
#: Each challenge sample's two training sequences become the two fields of well A01.
CTC_FIELDS = (("01", "f0"), ("02", "f1"))


@dataclass(frozen=True)
class CtcSequence:
    """Where a Cell Tracking Challenge sample's frames are in its archive, what they are named in the dataset, and their
    scale as the challenge's dataset page states it (``um_per_plane`` is ``None`` for a 2-D sample)."""

    folder: str
    experiment: str
    um_per_px: float
    um_per_plane: float | None


#: https://celltrackingchallenge.net/3d-datasets/ (CHO) and https://celltrackingchallenge.net/2d-datasets/ (HeLa: 0.645
#: um pixels, 30-minute steps; GOWT1: 0.240 um pixels, 5-minute steps), read 2026-12-29.
CTC_SEQUENCES: dict[str, CtcSequence] = {
    "cho": CtcSequence("Fluo-N3DH-CHO", "ctc", 0.202, 1.0),
    "hela": CtcSequence("Fluo-N2DL-HeLa", "hela", 0.645, None),
    "gowt1": CtcSequence("Fluo-N2DH-GOWT1", "gowt1", 0.240, None),
}

#: The test set's figures; the train set's Z step is 1.75 um, which is why only the test set is converted.
BBBC050_UM_PER_PX, BBBC050_UM_PER_PLANE = 0.8, 2.0
#: The four test embryos become wells A01-A04, each one field.
BBBC050_EMBRYOS = tuple((n, f"A0{n}") for n in (1, 2, 3, 4))
#: The frame numbers in the test set's file names: every 50th of a 10-minute series, all kept as the timepoints.
BBBC050_FRAMES = tuple(range(1, 502, 50))

_NO_START = "The sample's files state no acquisition time"
#: The scratch folders this module makes beside a destination (``tempfile.mkdtemp``'s eight-character suffix).
SOURCE_PREFIX = ".sample-source-"
_SOURCE_NAME = re.compile(re.escape(SOURCE_PREFIX) + r"[a-z0-9_]{8}")


class PrepareCancelled(Exception):
    """The caller cancelled; nothing of the dataset is left."""


class PrepareError(Exception):
    """The archive does not hold what the sample needs."""


def prepare_ctc(sample_id: str, archive: str | Path, dest: str | Path, convert_loose: Callable, *,
                log: Callable[[str], None] | None = None,
                cancelled: Callable[[], bool] | None = None) -> Path:
    """Every timepoint of both training sequences of the Cell Tracking Challenge sample *sample_id* (a key of
    :data:`CTC_SEQUENCES`) as the two fields of well A01 in *dest*, with their scale."""
    seq, dest, asked = CTC_SEQUENCES[sample_id], Path(dest), cancelled or (lambda: False)
    members = {f"{seq.folder}/{number}/t{t:03d}.tif": f"{seq.experiment}_nuc_A01_{field}_t{t:03d}.tif"
               for number, field in CTC_FIELDS for t in range(CTC_TIMEPOINTS)}
    with _new_dataset(dest, asked) as source:
        _extract(Path(archive), members, source, asked)
        convert_loose(source, dest, filename_schema=DEFAULT_SCHEMA, filename_sep=DEFAULT_SEP,
                      log=log, is_cancelled=asked)
        stamp_scale(dest, seq.um_per_px, seq.um_per_plane, source_name=ARCHIVES[sample_id].filename)
        _finish(dest, sample_id, asked)
    return dest


def prepare_cho(archive: str | Path, dest: str | Path, convert_loose: Callable, *,
                log: Callable[[str], None] | None = None,
                cancelled: Callable[[], bool] | None = None) -> Path:
    """All 92 timepoints of both CHO sequences as the two fields of well A01 in *dest*, with their scale."""
    return prepare_ctc("cho", archive, dest, convert_loose, log=log, cancelled=cancelled)


def prepare_bbbc050(archive: str | Path, dest: str | Path, convert_loose: Callable, *,
                    log: Callable[[str], None] | None = None,
                    cancelled: Callable[[], bool] | None = None) -> Path:
    """The four test embryos of BBBC050, all eleven timepoints, as wells A01-A04 (field f0) in *dest*, with their scale.

    The file names keep the source's frame numbers (``t001``, ``t051`` ... ``t501``), which are 500 minutes apart.
    """
    dest, asked = Path(dest), cancelled or (lambda: False)
    members = {f"Images/test/Images/Emb{n}_t{t:03d}.tif": f"bbbc_nuc_{well}_f0_t{t:03d}.tif"
               for n, well in BBBC050_EMBRYOS for t in BBBC050_FRAMES}
    with _new_dataset(dest, asked) as source:
        _extract(Path(archive), members, source, asked)
        convert_loose(source, dest, filename_schema=DEFAULT_SCHEMA, filename_sep=DEFAULT_SEP,
                      log=log, is_cancelled=asked)
        stamp_scale(dest, BBBC050_UM_PER_PX, BBBC050_UM_PER_PLANE, source_name=ARCHIVES["bbbc050"].filename)
        _finish(dest, "bbbc050", asked)
    return dest


def stamp_scale(dest: str | Path, um_per_px: float, um_per_plane: float | None, *, source_name: str | None = None) -> None:
    """Write the XY pixel size and, for stacks, the spacing of the source's planes into *dest*'s acquisition record.
    *um_per_plane* is not read for a dataset of single planes, and may be ``None`` there.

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
                tokens = Path(name).stem.split(DEFAULT_SEP)
                if len(tokens) != len(fields):
                    raise PrepareError(f"{name} in {path.name} is not named {DEFAULT_SCHEMA}")
                parts = dict(zip(fields, tokens))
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
    sweep_stale_sources(dest.parent)
    # A folder of our own around the source files: the delete layer refuses one directly in the home folder.
    holder = Path(tempfile.mkdtemp(prefix=SOURCE_PREFIX, dir=dest.parent))
    write_owner(holder)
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
            _remove_holder(holder)


def sweep_stale_sources(parent: str | Path) -> list[Path]:
    """Remove the ``.sample-source-*`` folders in *parent* left by a prepare that is no longer running.

    Only a folder named exactly as this module names them, holding an owner file that names a process on this
    host that has ended, is removed; one with no readable owner file, or a live or foreign owner, is kept.
    """
    removed = []
    for holder in sorted(Path(parent).glob(SOURCE_PREFIX + "*")):
        if not _SOURCE_NAME.fullmatch(holder.name) or holder.is_symlink() or not holder.is_dir():
            continue
        if owner_alive(holder) is not False:
            continue
        with swallow("removing a stale sample source folder"):
            _remove_holder(holder)
            removed.append(holder)
    return removed


def _remove_holder(holder: Path) -> None:
    source = holder / "source"
    if source.is_dir():
        safe_rmtree(source, inside=holder)
    (holder / OWNER_FILE).unlink(missing_ok=True)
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
