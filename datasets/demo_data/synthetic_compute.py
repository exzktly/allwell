"""The offline sample plate, drawn on demand, with its answers written beside it.  Qt-free, numpy and scipy only.

:func:`render_synthetic_plate` writes ``<dest>/in/<well>.zip`` (members ``synthetic_<channel>_<well>_f<n>_t<n>.tif``,
``ZYX`` stacks, stored uncompressed), ``<dest>/in/acquisition.json`` and ``<dest>/demo.json``: four wells of two
fields at two timepoints, four nuclei per field, so **16 cells per well**.

* **DAPI** (five planes): radius-6 discs, sharp at the focal plane (3 or 4) and Gaussian-blurred elsewhere.
* **GFP** (five planes): a flat radius-16 disc at each nucleus, wider than any mask a segmenter draws from the DAPI,
  of value ``g * f(k)`` with ``f = (1, 3, 7, 4, 2)`` on plane ``k``.  Under a maximum-intensity projection every
  nucleus's mean GFP is therefore exactly ``7 g``, whatever its mask's edge.  ``g = 4001 + 7 i`` for nucleus ``i``
  of the plate, so every nucleus has its own value.

The expected values hold for a run that measures the maximum projection of every plane with no flat-field
correction.  Those are the settings the answer key's ``requires`` lists (:data:`REQUIRES`): each was measured to
change the GFP means (a mean or best-focus projection, a Z range or a plane step that leaves out the peak plane,
a Gaussian or BaSiC flat-field), while every background method and the top-hat switches were measured to leave
them exact, because the GFP disc is flat and wider than any mask.  The test suite has a generator of its own
(``tests/fixtures/zstack_plate.py``), which does not ship and imports no app code; this is a second renderer for a
different purpose, and ``tests/test_demo_synthetic.py`` holds the two pixel for pixel.
"""
from __future__ import annotations

import io
import zipfile
from pathlib import Path

import numpy as np

# scipy and scikit-image are imported where they are used, not here: this module is imported when the app
# launches, and their ~90 compiled extensions are each a DLL load that Windows scans on every launch
# (tests/test_launch_loads_no_analysis_library.py).

from datasets.demo_data.check_compute import ANSWER_KEY_NAME, write_answer_key
from domain.unfinished_dataset import SAMPLE
from pipeline.zstack import write_stack
from util import acquisition_record
from util.aw_safe import swallow
from util.zip_write import atomic_zip

RENDERER_VERSION = 1
SAMPLE_ID = "synthetic"
WELLS = ("A01", "A02", "B01", "B02")
FIELDS = 2
TIMEPOINTS = 2
SIZE = 96
DEPTH = 5
EXPERIMENT = "synthetic"
NUCLEAR_CHANNEL, MEASURED_CHANNEL = "DAPI", "GFP"
Z_STEP_UM, PIXEL_SIZE_UM = 0.5, 0.65

GFP_PROFILE = (1, 3, 7, 4, 2)
G0, G_STEP = 4001, 7
NUCLEUS_RADIUS, GFP_RADIUS = 6, 16
DAPI_BG, DAPI_PEAK, GFP_BG = 80.0, 3000.0, 10
#: How far, in image pixels, a detection may lie from where its nucleus was drawn.
MATCH_RADIUS = 3
MEAN_RTOL = 1e-6
#: The run settings the answers hold for, as ``execution_options`` records them; a run with another value is not
#: checked.  ``None`` is the option left unset: every plane is considered.  Each label is the Analyze form's own.
REQUIRES = (
    {"option": "z_handling", "value": "max", "label": "Measure on"},
    {"option": "z_range_index", "value": None, "label": "Planes"},
    {"option": "z_step_every", "value": None, "label": "Use every nth plane"},
    {"option": "flatfield", "value": "none", "label": "Flat-field correction"},
)


def nucleus_centres() -> tuple[tuple[int, int], ...]:
    """``(y, x)`` of the four nuclei of every field, on a 2 x 2 grid."""
    lo, hi = SIZE // 4, 3 * SIZE // 4
    return ((lo, lo), (lo, hi), (hi, lo), (hi, hi))


def focal_plane(well_index: int, field: int, timepoint: int) -> int:
    return 3 + (well_index + field + timepoint) % 2


def nucleus_values(well_index: int, field: int, timepoint: int) -> tuple[int, ...]:
    """``g`` of each nucleus of one field at one timepoint."""
    first = ((well_index * FIELDS + field) * TIMEPOINTS + timepoint) * len(nucleus_centres())
    return tuple(G0 + G_STEP * (first + n) for n in range(len(nucleus_centres())))


def _disc(cy: int, cx: int, radius: int) -> np.ndarray:
    yy, xx = np.mgrid[0:SIZE, 0:SIZE]
    return (yy - cy) ** 2 + (xx - cx) ** 2 <= radius ** 2


def dapi_stack(focus: int) -> np.ndarray:
    from scipy import ndimage

    base = np.full((SIZE, SIZE), DAPI_BG)
    for cy, cx in nucleus_centres():
        base[_disc(cy, cx, NUCLEUS_RADIUS)] = DAPI_PEAK
    return np.stack([np.rint(ndimage.gaussian_filter(base, 0.5 + 1.5 * abs(k - focus))).astype(np.uint16)
                     for k in range(DEPTH)])


def gfp_stack(values: tuple[int, ...]) -> np.ndarray:
    out = np.full((DEPTH, SIZE, SIZE), GFP_BG, dtype=np.uint16)
    for (cy, cx), g in zip(nucleus_centres(), values):
        disc = _disc(cy, cx, GFP_RADIUS)
        for k, factor in enumerate(GFP_PROFILE):
            out[k][disc] = g * factor
    return out


def member_name(channel: str, well: str, field: int, timepoint: int) -> str:
    return f"{EXPERIMENT}_{channel}_{well}_f{field}_t{timepoint}.tif"


def render_synthetic_plate(dest: str | Path) -> Path:
    """Draw the plate into the new dataset folder *dest* and return the answer key's path.

    Raises :class:`FileExistsError` when *dest* already holds input or an answer key: a plate is only ever written
    whole into a folder of its own.  A failure part way removes what this call wrote.
    """
    dest = Path(dest)
    in_dir = dest / "in"
    if (dest / ANSWER_KEY_NAME).exists() or (in_dir.exists() and any(in_dir.iterdir())):
        raise FileExistsError(f"{dest} already holds a dataset")
    made_dirs = [d for d in (in_dir, dest) if not d.exists()]
    in_dir.mkdir(parents=True, exist_ok=True)
    written = [in_dir / f"{well}.zip" for well in WELLS]
    marker = dest / SAMPLE
    try:
        marker.write_text("")
        for wi, (well, path) in enumerate(zip(WELLS, written)):
            _write_well(path, wi, well)
        written.append(acquisition_record.record_path(dest))
        _write_record(dest)
        key = write_answer_key(dest, sample=SAMPLE_ID, renderer_version=RENDERER_VERSION,
                               expected=expected_answers())
        marker.unlink()
        return key
    except BaseException:
        _take_back([*written, marker], made_dirs)
        raise


def _take_back(files: list[Path], folders: list[Path]) -> None:
    """Remove the files a failed render wrote, then the folders it made, which are empty by then."""
    for path in files:
        with swallow("removing a half-drawn sample file"):
            path.unlink(missing_ok=True)
    for folder in folders:
        with swallow("removing a half-drawn sample folder"):
            folder.rmdir()


def _write_well(path: Path, well_index: int, well: str) -> None:
    with atomic_zip(path, compression=zipfile.ZIP_STORED) as archive:
        for field in range(FIELDS):
            for tp in range(TIMEPOINTS):
                stacks = {NUCLEAR_CHANNEL: dapi_stack(focal_plane(well_index, field, tp)),
                          MEASURED_CHANNEL: gfp_stack(nucleus_values(well_index, field, tp))}
                for channel, stack in stacks.items():
                    buffer = io.BytesIO()
                    write_stack(buffer, stack, z_step_um=Z_STEP_UM)
                    archive.writestr(member_name(channel, well, field, tp), buffer.getvalue())


def _write_record(dest: Path) -> None:
    record = acquisition_record.new_record()
    for tp in range(TIMEPOINTS):
        meta = acquisition_record.new_timepoint(started_at=f"2026-01-01T00:{30 * tp:02d}:00")
        meta.update(pixel_size_um={"x": PIXEL_SIZE_UM, "y": PIXEL_SIZE_UM}, tile_size_px={"x": SIZE, "y": SIZE},
                    z_import="kept", z_planes=DEPTH, z_step_um=Z_STEP_UM)
        record["timepoints"][f"t{tp}"] = meta
    record["tiles"] = [{"well": well, "field": f"f{field}", "timepoint": f"t{tp}", "mosaic_xy_px": [0, 0],
                        "stage_xy_um": None}
                       for well in WELLS for field in range(FIELDS) for tp in range(TIMEPOINTS)]
    acquisition_record.write_record(dest, record)


def expected_answers() -> dict:
    """The answer key's ``expected`` member: every nucleus, where it was drawn and its mean GFP, ``7 g``."""
    peak = max(GFP_PROFILE)
    fields = [{"well": well, "field": f"f{field}", "timepoint": f"t{tp}",
               "nuclei": [{"y": y, "x": x, "mean": peak * g}
                          for (y, x), g in zip(nucleus_centres(), nucleus_values(wi, field, tp))]}
              for wi, well in enumerate(WELLS) for field in range(FIELDS) for tp in range(TIMEPOINTS)]
    return {"csv_prefix": "measurements", "match_radius_px": MATCH_RADIUS, "mean_channel": MEASURED_CHANNEL,
            "mean_rtol": MEAN_RTOL, "requires": [dict(need) for need in REQUIRES], "fields": fields}
