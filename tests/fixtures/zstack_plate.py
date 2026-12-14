"""A rendered multi-well, multi-field, multi-channel Z time lapse whose every answer is known in advance.

No public dataset is multi-field, multi-channel, a Z stack and a time lapse at once, so this plate stands in for
the combination (``_Docs/Markdowns/Z_STACK_TRACKER.md`` §4a, §8 Q11).  :func:`render_plate` writes
``<dest>/in/<well>.zip`` — one archive per well, ``ZIP_STORED``, members named
``exp_<channel>_<well>_f<fov>_t<tp>.tif`` holding minisblack ``ZYX`` stacks — and the plate's acquisition record
``<dest>/in/acquisition.json``, and returns a :class:`PlateAnswers` stating what a correct run must measure.

What each channel holds (96 px square by default):

* **Four nuclei per field** at known centres on a 2 x 2 grid, radius 6 px, far apart.
* **DAPI** (the nuclear channel, five planes) is sharp at the focal plane ``z0`` and Gaussian-blurred at
  ``sigma = 0.5 + 1.5 * |k - z0|`` on every other plane ``k``.  ``z0`` is 3 or 4 and differs between the two
  fields of a well *and* moves by one plane between the two timepoints, so the best focus of a *well* (wrong,
  §8 Q10) and of a *field at a timepoint* (right) are different planes.
* **GFP** (five planes) is a flat disc of radius 16 px at each nucleus — wider than any nuclear mask the
  classical segmenter draws from any plane of the DAPI stack or any reduction of it (measured with its Li
  threshold: at most 12.2 px from the centre, on the most blurred plane; it was 12 px wide when the threshold
  was Otsu's, whose masks reached 10.6) — of value ``g_cell * f(k)`` with ``f = (1, 3, 7, 4, 2)``.
  Because the disc is flat and covers the mask, each cell's mean GFP is exact whatever the mask's edge: maximum
  ``7 g``, mean ``3.4 g`` (not a whole number for most nuclei), plane *j* ``f(j) g``, best focus ``f(z0) g``,
  page 0 ``1 g``.  ``g_cell`` is ``4001 + 7 i`` for nucleus *i* of the plate, different for every nucleus;
  ``17 g`` exceeds 65535 while ``7 g`` fits uint16, so a mean cast back to the integer dtype and a mean summed
  in a uint16 accumulator both give wrong numbers (``tests/test_zstack_fixtures.py`` checks that the answers
  reject them).
* **Tolerance.** A measured mean is held to the answer at relative ``1e-6`` (:data:`TOLERANCE_REL`, the
  pipeline's float32 arithmetic): compare with :func:`close`.
* **BF** (three planes, ragged against the other two) is phase-like: dark cells with a bright rim on a bright
  field, blurred away from its own sharp plane, which is *not* DAPI's ``z0`` (and for a three-plane stack could
  not be), so a phase channel taking its own best-focus plane (§8 Q9) has something to act on.

The answers are written down here from the numbers above with numpy, never by running ``pipeline`` or
``review``.  They hold for a run that leaves the measured intensity raw::

    --background none --flatfield none --no_tophat_fluor --no_tophat_nir

(``process_microscopy.process_image_group`` skips background subtraction for a channel whose top-hat flag is off,
and ``--background none`` and ``--flatfield none`` are the other two ways the raw image is changed; a top-hat of
radius 100 on a 96 px image is not a no-op, which is why the flags are named).

``f`` has a peak at plane index 2 and ``z0`` is never 2, and the plane the "one plane" handling uses
(:data:`PLANE_INDEX`, plane number 2) has ``f = 3``: the five numbers of each nucleus — page 0, that plane, the
maximum, the mean and the best focus — are pairwise different, in every field.  The price of that is that with
five planes and this ``f`` the only non-colliding ``z0`` are 3 and 4, so the best focus of one timepoint of every
field is the last plane.

This module's import guard (``tests/test_zstack_fixtures.py``) checks direct imports only: it cannot see an
application module reached through ``tests.fixtures`` or ``util``.
"""

from __future__ import annotations

import zipfile
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from scipy import ndimage

from tests.fixtures.zstack_stacks import well_archive
from util import acquisition_record

HANDLINGS = ("page0", "plane", "max", "mean", "best_focus")
#: Flags under which :class:`PlateAnswers` hold: the measured intensity is the raw one.
RUN_FLAGS = ("--background", "none", "--flatfield", "none", "--no_tophat_fluor", "--no_tophat_nir")
#: The plane index the ``plane`` handling is asked for: plane number 2.
PLANE_INDEX = 1
#: The GFP profile across its five planes.
GFP_PROFILE = (1, 3, 7, 4, 2)
#: ``g_cell`` of nucleus number *i* of the plate is ``GFP_G0 + GFP_G_STEP * i``.  Chosen so that the plate can
#: reject a wrong mean: most ``17 g / 5`` are not whole numbers (a mean cast back to the integer dtype is wrong),
#: and ``17 g`` exceeds 65535 while ``7 g`` stays inside uint16 (a mean summed in a uint16 accumulator wraps).
GFP_G0, GFP_G_STEP = 4001, 7
#: Relative tolerance a measured mean is held to: the pipeline's float32 arithmetic.
TOLERANCE_REL = 1e-6


def close(measured, expected) -> bool:
    """Whether *measured* equals *expected* within :data:`TOLERANCE_REL` (relative, no absolute slack).  Every
    row that compares a run's per-cell GFP mean with :class:`PlateAnswers` goes through this."""
    return bool(np.all(np.isclose(np.asarray(measured, dtype=np.float64),
                                  np.asarray(expected, dtype=np.float64), rtol=TOLERANCE_REL, atol=0.0)))

NUCLEUS_RADIUS = 6
GFP_RADIUS = 16
DAPI_BG, DAPI_PEAK = 80.0, 3000.0
GFP_BG = 10
BF_BG, BF_CELL, BF_RIM = 2200.0, 700.0, 2800.0
BF_CELL_RADIUS, BF_RIM_RADIUS = 12, 14
DEFAULT_DEPTHS = {"DAPI": 5, "GFP": 5, "BF": 3}


def _sigma(k: int, focus: int) -> float:
    return 0.5 + 1.5 * abs(k - focus)


def nucleus_centres(size: int) -> tuple[tuple[int, int], ...]:
    """Four centres, ``(y, x)``, on a 2 x 2 grid a quarter and three quarters of the way across."""
    lo, hi = size // 4, 3 * size // 4
    return ((lo, lo), (lo, hi), (hi, lo), (hi, hi))


def dapi_focus(well_index: int, fov: int, timepoint: int) -> int:
    """The DAPI focal plane index of one field at one timepoint: 3 or 4, alternating."""
    return 3 + (well_index + fov + timepoint) % 2


def bf_focus(well_index: int, fov: int, timepoint: int, depth: int) -> int:
    return (well_index + 2 * fov + timepoint) % depth


@dataclass(frozen=True)
class NucleusAnswer:
    centre: tuple[int, int]  # (y, x)
    g_cell: int  # GFP_G0 + GFP_G_STEP * i, different for every nucleus of the plate


@dataclass(frozen=True)
class FieldAnswer:
    """What a correct run must find in one field at one timepoint."""

    well: str
    fov: int
    timepoint: int
    z0: int  # DAPI's sharp plane
    bf_plane: int  # BF's own sharp plane
    nuclei: tuple[NucleusAnswer, ...]
    sigmas: tuple[float, ...]  # DAPI's blur per plane

    @property
    def best_focus_index(self) -> int:
        """The sharpest DAPI plane: the one with the least blur."""
        return int(np.argmin(np.array(self.sigmas)))

    def gfp_values(self) -> np.ndarray:
        """``(planes, nuclei)``: the GFP value of every nucleus at every plane, ``g_cell * f(k)``."""
        g = np.array([n.g_cell for n in self.nuclei], dtype=np.float64)
        return np.array(GFP_PROFILE, dtype=np.float64)[:, None] * g[None, :]

    def gfp_means(self, handling: str, plane_index: int = PLANE_INDEX) -> tuple[float, ...]:
        """Each nucleus's expected mean GFP under *handling* (one of :data:`HANDLINGS`)."""
        v = self.gfp_values()
        if handling == "page0":
            out = v[0]
        elif handling == "plane":
            out = v[plane_index]
        elif handling == "max":
            out = v.max(axis=0)
        elif handling == "mean":
            out = v.mean(axis=0)
        elif handling == "best_focus":
            out = v[self.best_focus_index]
        else:
            raise ValueError(f"handling must be one of {HANDLINGS}, not {handling!r}")
        return tuple(float(x) for x in out)


@dataclass(frozen=True)
class PlateAnswers:
    """The rendered plate and its answers.  Hold under :data:`RUN_FLAGS`."""

    root: Path
    wells: tuple[str, ...]
    fovs: int
    timepoints: int
    depths: dict
    size: int
    z_step_um: float
    fields: dict  # (well, fov, timepoint) -> FieldAnswer

    def field(self, well: str, fov: int, timepoint: int) -> FieldAnswer:
        return self.fields[(well, fov, timepoint)]

    def member_name(self, channel: str, well: str, fov: int, timepoint: int) -> str:
        return f"exp_{channel}_{well}_f{fov}_t{timepoint}.tif"

    def archive(self, well: str) -> Path:
        return self.root / "in" / f"{well}.zip"


def _disc_image(size, centres, radius, bg, value) -> np.ndarray:
    yy, xx = np.mgrid[0:size, 0:size]
    img = np.full((size, size), float(bg))
    for cy, cx in centres:
        img[(yy - cy) ** 2 + (xx - cx) ** 2 <= radius ** 2] = value
    return img


def _u16(a: np.ndarray) -> np.ndarray:
    return np.rint(a).astype(np.uint16)


def dapi_stack(size, centres, depth, z0) -> np.ndarray:
    base = _disc_image(size, centres, NUCLEUS_RADIUS, DAPI_BG, DAPI_PEAK)
    return np.stack([_u16(ndimage.gaussian_filter(base, _sigma(k, z0))) for k in range(depth)])


def gfp_stack(size, centres, gs) -> np.ndarray:
    yy, xx = np.mgrid[0:size, 0:size]
    out = np.full((len(GFP_PROFILE), size, size), GFP_BG, dtype=np.uint16)
    for (cy, cx), g in zip(centres, gs):
        disc = (yy - cy) ** 2 + (xx - cx) ** 2 <= GFP_RADIUS ** 2
        for k, f in enumerate(GFP_PROFILE):
            out[k][disc] = g * f
    return out


def bf_stack(size, centres, depth, focus) -> np.ndarray:
    yy, xx = np.mgrid[0:size, 0:size]
    base = np.full((size, size), BF_BG)
    for cy, cx in centres:
        r2 = (yy - cy) ** 2 + (xx - cx) ** 2
        base[r2 <= BF_RIM_RADIUS ** 2] = BF_RIM
        base[r2 <= BF_CELL_RADIUS ** 2] = BF_CELL
    return np.stack([_u16(ndimage.gaussian_filter(base, _sigma(k, focus))) for k in range(depth)])


def render_plate(dest, *, wells=("A01", "B02"), fovs=2, timepoints=2, depths=None, size=96,
                 z_step_um=0.5) -> PlateAnswers:
    """Write the plate under *dest* and return what a correct run must measure on it."""
    depths = dict(DEFAULT_DEPTHS if depths is None else depths)
    if depths.get("GFP") != len(GFP_PROFILE):
        raise ValueError(f"GFP needs {len(GFP_PROFILE)} planes, the length of its profile")
    if depths.get("DAPI", 0) < 5:
        raise ValueError("DAPI needs at least five planes so its focal plane can be 3 or 4")
    if depths.get("BF", 0) < 1:
        raise ValueError("BF needs at least one plane")
    if not (1 <= fovs <= 2 and 1 <= timepoints <= 2):
        raise ValueError("the focal-plane pattern is designed for at most two fields and two timepoints")
    if size < 64:
        raise ValueError("size must be at least 64 so the nuclei and their discs stay apart")
    dest = Path(dest)
    centres = nucleus_centres(size)
    fields: dict = {}
    for wi, well in enumerate(wells):
        members = {}
        for fov in range(fovs):
            for tp in range(timepoints):
                z0 = dapi_focus(wi, fov, tp)
                bz = bf_focus(wi, fov, tp, depths["BF"])
                index = ((wi * fovs + fov) * timepoints + tp) * len(centres)
                nuclei = tuple(NucleusAnswer(c, GFP_G0 + GFP_G_STEP * (index + n)) for n, c in enumerate(centres))
                sigmas = tuple(_sigma(k, z0) for k in range(depths["DAPI"]))
                fields[(well, fov, tp)] = FieldAnswer(well, fov, tp, z0, bz, nuclei, sigmas)
                stem = f"_{well}_f{fov}_t{tp}.tif"
                members["exp_DAPI" + stem] = dapi_stack(size, centres, depths["DAPI"], z0)
                members["exp_GFP" + stem] = gfp_stack(size, centres, [n.g_cell for n in nuclei])
                members["exp_BF" + stem] = bf_stack(size, centres, depths["BF"], bz)
        well_archive(dest / "in" / f"{well}.zip", members, compression=zipfile.ZIP_STORED, junk=False)
    _write_record(dest, wells, fovs, timepoints, depths, size, z_step_um)
    return PlateAnswers(dest, tuple(wells), fovs, timepoints, depths, size, z_step_um, fields)


def _write_record(dest, wells, fovs, timepoints, depths, size, z_step_um) -> None:
    """The plate's acquisition record.  Any Z key the record's writer defines (``z_import``, ``z_planes``,
    ``z_step_um``) is filled; a writer that does not have them yet is written without."""
    record = acquisition_record.new_record()
    for tp in range(timepoints):
        meta = acquisition_record.new_timepoint(started_at=f"2026-01-01T00:{30 * tp:02d}:00")
        meta["pixel_size_um"] = {"x": 0.65, "y": 0.65}
        meta["tile_size_px"] = {"x": size, "y": size}
        for key, value in (("z_import", "kept"), ("z_planes", max(depths.values())), ("z_step_um", z_step_um)):
            if key in meta:
                meta[key] = value
        record["timepoints"][f"t{tp}"] = meta
    for well in wells:
        for fov in range(fovs):
            for tp in range(timepoints):
                record["tiles"].append({"well": well, "field": f"f{fov}", "timepoint": f"t{tp}",
                                        "mosaic_xy_px": [0, 0], "stage_xy_um": None})
    acquisition_record.write_record(dest, record)
