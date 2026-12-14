"""Stack files that carry the mess real ones do, each stating what tifffile must report about it.

A stack fixture is a trap as often as it is a convenience.  ``tifffile.imwrite`` stores a ``(3, H, W)`` or
``(4, H, W)`` array as **one planar-RGB page** unless it is told ``photometric="minisblack"`` — and
``metadata={"axes": "ZYX"}`` does not stop it — so a three-plane fixture written the obvious way is a colour
image, and every test built on it silently tests colour.  A file written with ``metadata=None`` carries no shape
description, and tifffile reports its axes as ``IYX`` (the Cell Tracking Challenge files are like this).  Each
builder here returns a frozen :class:`StackFile` stating the pages, axes and photometric interpretation that
tifffile itself must report for the file it wrote; ``tests/test_zstack_fixtures.py`` checks those statements
against tifffile and never against the application, so a fixture cannot agree with the app by construction.

Plane *k* of every stack holds ``10 * (k + 1)`` inside a centred disc and ``k`` outside it, so that page 0, any
wrong plane, a maximum and a mean all give different numbers *and* so that the background differs from plane to
plane too (otherwise the mean and the middle plane coincide at the background).

This module imports no application code: it is one of the two places a plane's value is written down, and the
other is the test that reads the file back.
"""

from __future__ import annotations

import io
import zipfile
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import tifffile

DTYPES = ("uint8", "uint16", "float32")
DEFAULT_SIZE = (16, 24)  # (height, width)

# What tifffile calls the two photometric interpretations the traps use, spelled as ``PHOTOMETRIC.<name>.name``.
MINISBLACK = "MINISBLACK"
RGB = "RGB"


@dataclass(frozen=True)
class StackFile:
    """A fixture file and what tifffile must report about it.

    ``plane_values[i]`` is ``(centre, corner)``: the value at the image's centre pixel and at pixel (0, 0) of
    plane *i* — or, for a colour page, of channel *i*.  ``shape`` is the shape of the array the file was written
    from; ``axes_reported`` is the series axes tifffile reports on reading it back.
    """

    path: Path
    pages: int
    shape: tuple[int, ...]
    dtype: str
    axes_reported: str
    photometric: str
    plane_values: tuple[tuple[int, int], ...]


def centre_pixel(size=DEFAULT_SIZE) -> tuple[int, int]:
    return size[0] // 2, size[1] // 2


def plane_values_for(depth: int) -> tuple[tuple[int, int], ...]:
    """``(centre, corner)`` for each of *depth* planes: ``(10 * (k + 1), k)``."""
    return tuple((10 * (k + 1), k) for k in range(depth))


def _check_dtype(dtype: str, depth: int) -> np.dtype:
    if dtype not in DTYPES:
        raise ValueError(f"dtype must be one of {DTYPES}, not {dtype!r}")
    if dtype == "uint8" and 10 * depth > 255:
        raise ValueError(f"{depth} planes do not fit uint8: plane values reach {10 * depth}")
    return np.dtype(dtype)


def stack_array(depth: int, *, dtype: str = "uint16", size=DEFAULT_SIZE) -> np.ndarray:
    """``(depth, H, W)``: plane *k* is ``10 * (k + 1)`` inside the centred disc and ``k`` outside it."""
    dt = _check_dtype(dtype, depth)
    h, w = size
    yy, xx = np.mgrid[0:h, 0:w]
    cy, cx = centre_pixel(size)
    disc = (yy - cy) ** 2 + (xx - cx) ** 2 <= (min(h, w) // 4) ** 2
    out = np.empty((depth, h, w), dtype=dt)
    for k in range(depth):
        out[k] = k
        out[k][disc] = 10 * (k + 1)
    return out


def _stack_file(path, array, axes, declared, depth, **write) -> StackFile:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tifffile.imwrite(path, array, **write)
    pages = 1 if declared == RGB else (1 if array.ndim == 2 else array.shape[0])
    return StackFile(path, pages, tuple(array.shape), str(array.dtype), axes, declared, plane_values_for(depth))


def minisblack_stack(path, depth, *, dtype="uint16", size=DEFAULT_SIZE) -> StackFile:
    """A ``ZYX`` stack, one minisblack page per plane, with ``axes="ZYX"`` in its metadata."""
    a = stack_array(depth, dtype=dtype, size=size)
    return _stack_file(path, a, "ZYX", MINISBLACK, depth, photometric="minisblack", metadata={"axes": "ZYX"})


def bare_stack(path, depth, *, dtype="uint16", size=DEFAULT_SIZE) -> StackFile:
    """A multi-page file with no shape description at all: tifffile reports ``IYX``, as for the CHO files."""
    if depth < 2:
        raise ValueError("a bare stack needs at least two planes; one page reports YX")
    a = stack_array(depth, dtype=dtype, size=size)
    return _stack_file(path, a, "IYX", MINISBLACK, depth, photometric="minisblack", metadata=None)


def imagej_hyperstack(path, depth, *, z_step_um=0.5, dtype="uint16", size=DEFAULT_SIZE) -> StackFile:
    """An ImageJ hyperstack carrying its Z spacing (``spacing`` and ``unit``) in the ImageJ description."""
    if depth < 2:
        raise ValueError("an ImageJ hyperstack here needs at least two planes")
    if dtype == "uint8" and depth > 25:
        raise ValueError("too deep for uint8")
    a = stack_array(depth, dtype=dtype, size=size)
    return _stack_file(path, a, "ZYX", MINISBLACK, depth, photometric="minisblack", imagej=True,
                       metadata={"axes": "ZYX", "spacing": z_step_um, "unit": "um"})


def ome_stack(path, depth, *, z_step_um=0.5, dtype="uint16", size=DEFAULT_SIZE) -> StackFile:
    """An OME-TIFF with ``PhysicalSizeZ``, axes ``ZYX``."""
    if depth < 2:
        raise ValueError("an OME stack here needs at least two planes")
    a = stack_array(depth, dtype=dtype, size=size)
    return _stack_file(path, a, "ZYX", MINISBLACK, depth, photometric="minisblack", ome=True,
                       metadata={"axes": "ZYX", "PhysicalSizeZ": z_step_um, "PhysicalSizeZUnit": "µm"})


def lzw_bare_stack(path, depth, *, dtype="uint16", size=DEFAULT_SIZE) -> StackFile:
    """:func:`bare_stack` with LZW compression, which needs ``imagecodecs`` to read."""
    if depth < 2:
        raise ValueError("a bare stack needs at least two planes")
    a = stack_array(depth, dtype=dtype, size=size)
    return _stack_file(path, a, "IYX", MINISBLACK, depth, photometric="minisblack", metadata=None,
                       compression="lzw")


# --- the colour traps: shapes that look like a stack, and stacks that look like colour --------------------------

def rgb_interleaved(path, *, dtype="uint16", size=DEFAULT_SIZE) -> StackFile:
    """A colour image ``(H, W, 3)``, one page, ``photometric="rgb"``.  Channel *c* follows the plane pattern."""
    a = np.moveaxis(stack_array(3, dtype=dtype, size=size), 0, -1).copy()
    return _stack_file(path, a, "YXS", RGB, 3, photometric="rgb")


def rgb_planar(path, *, dtype="uint16", size=DEFAULT_SIZE) -> StackFile:
    """A colour image ``(3, H, W)``, one page, ``photometric="rgb"`` with separate planes: it looks like a
    three-plane stack by shape and is not one."""
    a = stack_array(3, dtype=dtype, size=size)
    return _stack_file(path, a, "SYX", RGB, 3, photometric="rgb", planarconfig="separate")


def three_plane_stack(path, *, dtype="uint16", size=DEFAULT_SIZE) -> StackFile:
    """Three planes, minisblack: a stack that looks like colour by shape."""
    return minisblack_stack(path, 3, dtype=dtype, size=size)


def four_plane_stack(path, *, dtype="uint16", size=DEFAULT_SIZE) -> StackFile:
    """Four planes, minisblack: a stack that looks like RGBA by shape."""
    return minisblack_stack(path, 4, dtype=dtype, size=size)


def one_page(path, *, dtype="uint16", size=DEFAULT_SIZE) -> StackFile:
    """An ordinary 2-D image, ``YX``, one page."""
    a = stack_array(1, dtype=dtype, size=size)[0]
    return _stack_file(path, a, "YX", MINISBLACK, 1, photometric="minisblack")


def one_plane_stack(path, *, dtype="uint16", size=DEFAULT_SIZE) -> StackFile:
    """A one-plane stack ``(1, H, W)`` with ``axes="ZYX"``: one page, but a series that says ``Z``."""
    return minisblack_stack(path, 1, dtype=dtype, size=size)


# --- an archive, and loose per-plane files, as they arrive -------------------------------------------------------

def archive_junk_names(first_member: str) -> tuple[str, ...]:
    """The four entries a real archive carries that are not images: a directory entry, ``.DS_Store``, the
    AppleDouble sidecar of the first member under ``__MACOSX/``, and a text note."""
    return ("exp_folder/", ".DS_Store", f"__MACOSX/._{first_member}", "notes.txt")


def tiff_bytes(array: np.ndarray) -> bytes:
    """*array* as TIFF bytes: a 2-D array is one page, a 3-D array is one minisblack page per plane."""
    buf = io.BytesIO()
    if array.ndim == 2:
        tifffile.imwrite(buf, array, photometric="minisblack")
    else:
        tifffile.imwrite(buf, array, photometric="minisblack", metadata={"axes": "ZYX"})
    return buf.getvalue()


def well_archive(path, members: dict[str, np.ndarray], *, compression=zipfile.ZIP_STORED,
                 junk: bool = True) -> Path:
    """A well zip of image members.  Each value is ``(Z, H, W)`` (a stack) or ``(H, W)`` (one page); the caller
    gives each channel its own depth, so ragged depth across channels is just two members of different depth.
    With ``junk`` the archive also holds :func:`archive_junk_names`."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    names = list(members)
    with zipfile.ZipFile(path, "w", compression=compression) as zf:
        for name in names:
            zf.writestr(name, tiff_bytes(np.asarray(members[name])))
        if junk and names:
            folder, ds_store, sidecar, note = archive_junk_names(names[0])
            zf.writestr(zipfile.ZipInfo(folder), b"")
            zf.writestr(ds_store, b"\x00\x00\x00\x01Bud1")
            zf.writestr(sidecar, b"\x00\x05\x16\x07\x00\x02\x00\x00Mac OS X        ")
            zf.writestr(note, "acquired on the left scope\n")
    return path


def per_plane_files(folder, *, wells: Sequence[str] = ("A01",), channels: Sequence[str] = ("GFP",),
                    fovs: Iterable[int] = (0,), timepoints: Iterable[int] = (0,), depth: int = 3,
                    pad: bool = False, missing: Iterable[int] = (), dtype="uint16",
                    size=DEFAULT_SIZE) -> list[Path]:
    """Loose single-page files ``exp_<ch>_<well>_f<fov>_t<tp>_z<n>.tif``, *n* = plane index + 1.

    ``pad`` zero-pads *n* to the width of *depth*; unpadded (the default) ``z10`` sorts before ``z2``.
    ``missing`` is a collection of plane **numbers** left out of every group, which makes a short stack.
    Plane *k*'s page is the plane pattern of :func:`stack_array`.  Returns the files written, sorted."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    planes = stack_array(depth, dtype=dtype, size=size)
    skip = set(missing)
    width = len(str(depth)) if pad else 0
    out = []
    for well in wells:
        for ch in channels:
            for fov in list(fovs):
                for tp in list(timepoints):
                    for k in range(depth):
                        if k + 1 in skip:
                            continue
                        p = folder / f"exp_{ch}_{well}_f{fov}_t{tp}_z{k + 1:0{width}d}.tif"
                        tifffile.imwrite(p, planes[k], photometric="minisblack")
                        out.append(p)
    return sorted(out)
