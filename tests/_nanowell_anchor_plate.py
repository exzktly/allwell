"""Painted nanowell wells whose central square is hard to find, run through the real pipeline.

:class:`Look` says how one (well, timepoint) looks: where the square is, what lies over it, and what else could be taken
for it. The painter knows the truth (:attr:`Built.truth`), in the well frame an anchor is stated in. Used by the tests of
the tools that show an array and set its anchor, and by the measurement of how often a reader of the picture finds the
square (tracker AG61). These are paintings: a real phase image has halos, uneven rims and cells no painter thought of.
"""

from __future__ import annotations

import sys
import zipfile
from dataclasses import dataclass, field, replace
from pathlib import Path

import numpy as np
from scipy import ndimage

from tests._nanowell_run_fixture import record_for, threshold_segmenter
from tests._nanowell_synth import _FLOOR, _NANOWELL, TilePlan, render_tiles

PIXEL_UM, PITCH, DIAMETER = 1.3, 172.0, 100.0
SEGMENTER = {"level": 1.17, "smooth": 0.6, "min_px": 12}


@dataclass(frozen=True)
class Look:
    rotation: float = 4.0
    shift_um: tuple = (0.0, 0.0)            # the array's centre from the montage's
    square_at: tuple | None = (0, 0)        # the square's address in the painter's roster; None: no square anywhere
    turned: float = 0.0                     # how far the square is turned against the lattice
    contrast: float = 1.0
    blur_px: float = 1.0
    noise: float = 0.03
    cells: int = 0                          # painted in every nanowell, at random places
    clump: float = 0.0                      # share of the square covered by a clump of cells, from one side
    rounded: float = 0.0                    # how far the square's corners are worn round: 0 sharp, 1 a circle
    decoy: tuple | None = None              # a round nanowell with debris at its four corners
    rows: int = 2
    cols: int = 2
    radius_um: float = 620.0
    seed: int = 1


@dataclass
class Built:
    folder: Path
    truth: dict = field(default_factory=dict)       # (well, timepoint) -> the square's centre, well frame, or None
    sites: dict = field(default_factory=dict)       # (well, timepoint) -> (addresses, centres)

    @property
    def inp(self) -> Path:
        return self.folder / "in"

    @property
    def out(self) -> Path:
        return self.folder / "out"


def _paint_over(rendered, at, reach_um: float, draw) -> None:
    """``draw(patch, dx, dy)`` on every tile's pixels within *reach_um* of *at*; *dx*, *dy* are their offsets in um."""
    for name, image in rendered.images.items():
        left, top = rendered.true_left_top_um[name]
        cx, cy = (at[0] - left) / PIXEL_UM, (at[1] - top) / PIXEL_UM
        r = reach_um / PIXEL_UM
        x0, x1 = max(int(cx - r), 0), min(int(cx + r) + 1, image.shape[1])
        y0, y1 = max(int(cy - r), 0), min(int(cy + r) + 1, image.shape[0])
        if x0 < x1 and y0 < y1:
            yy, xx = np.mgrid[y0:y1, x0:x1]
            image[y0:y1, x0:x1] = draw(image[y0:y1, x0:x1], (xx + 0.5 - cx) * PIXEL_UM, (yy + 0.5 - cy) * PIXEL_UM)


def _turned(dx, dy, degrees):
    a = np.radians(degrees)
    return dx * np.cos(a) - dy * np.sin(a), dx * np.sin(a) + dy * np.cos(a)


def _square(look: Look):
    def draw(patch, dx, dy):
        u, v = _turned(dx, dy, look.rotation + look.turned)
        corner = look.rounded * DIAMETER / 2
        flat = DIAMETER / 2 - corner
        beyond = np.hypot(np.maximum(np.abs(u) - flat, 0), np.maximum(np.abs(v) - flat, 0))
        edge = beyond - corner if corner else np.maximum(np.abs(u), np.abs(v)) - DIAMETER / 2
        inside = 1 / (1 + np.exp(np.clip(edge / PIXEL_UM, -50, 50)))
        return np.where(np.hypot(dx, dy) < PITCH * 0.55, _FLOOR + (_NANOWELL - _FLOOR) * inside, patch).astype(patch.dtype)
    return draw


def _corner_chips(look: Look):
    """Four bits of debris at a round nanowell's corners, parted from it by a dark ring. The eye sees a circle with bits round
    it; the run's squareness score, which reads how the outline repeats every quarter turn, sees a square."""
    def draw(patch, dx, dy):
        u, v = _turned(dx, dy, look.rotation)
        r = np.hypot(dx, dy)
        chip = (r > 52) & (r < 72) & (np.maximum(np.abs(u), np.abs(v)) < 50)
        return np.where(chip, _FLOOR + (_NANOWELL - _FLOOR) * 0.95, patch).astype(patch.dtype)
    return draw


def _clump(look: Look, rng):
    spots = rng.uniform(-DIAMETER * 0.75, DIAMETER * 0.75, (330, 2))
    spots = spots[np.hypot(*spots.T) < DIAMETER * (0.68 + 0.07 * np.sin(5 * np.arctan2(spots[:, 1], spots[:, 0])))]
    spots = spots[spots[:, 0] < DIAMETER * (1.5 * look.clump - 0.75)]

    def draw(patch, dx, dy):
        out = patch.copy()
        for x, y in spots:
            r = np.hypot(dx - x, dy - y)
            out = np.where(r < 11, 0.42, out)
            out = np.where(r < 6, 0.62, out)
        return out.astype(patch.dtype)
    return draw


def render(look: Look):
    plan = TilePlan(look.rows, look.cols, (600, 600), 0.1, PIXEL_UM)
    rendered = render_tiles(plan, pitch_um=PITCH, diameter_um=DIAMETER, radius_um=look.radius_um,
                            rotation_deg=look.rotation, noise_sigma=0.0, blur_px=1e-3, seed=look.seed,
                            array_shift_um=look.shift_um, square_centre=False)
    rng = np.random.default_rng(1000 + look.seed)
    places = dict(zip(rendered.array.addresses, rendered.sites_um))
    truth = places[look.square_at] if look.square_at is not None else None
    if truth is not None:
        _paint_over(rendered, truth, PITCH * 0.6, _square(look))
    if look.decoy is not None:
        _paint_over(rendered, places[look.decoy], PITCH * 0.6, _corner_chips(look))
    for site in rendered.sites_um:
        for _ in range(look.cells):
            r, a = 34 * np.sqrt(rng.random()), rng.uniform(0, 2 * np.pi)
            _paint_over(rendered, site + (r * np.cos(a), r * np.sin(a)), 9, lambda p, dx, dy: np.where(
                np.hypot(dx, dy) < 5, p + 0.3, p).astype(p.dtype))
    if truth is not None and look.clump:
        _paint_over(rendered, truth, PITCH * 0.6, _clump(look, rng))
    for name, image in rendered.images.items():
        image = ndimage.gaussian_filter(image, look.blur_px)
        image = 0.35 + (image - 0.35) * look.contrast + rng.normal(0, look.noise, image.shape)
        rendered.images[name] = image.astype(np.float32)
    return rendered, truth


def write_plate(folder: Path, looks: dict[tuple[str, str], Look], *, prepare=None) -> Built:
    """``in/`` of the wells and timepoints in *looks*. *prepare* ``(well, timepoint, rendered)`` may paint more."""
    from tifffile import imwrite

    from util.acquisition_record import write_record_file

    built = Built(folder)
    built.inp.mkdir(parents=True)
    record, tif = None, folder / "frame.tif"
    for well in sorted({w for w, _tp in looks}):
        with zipfile.ZipFile(built.inp / f"{well}.zip", "w") as zf:
            for (w, tp), look in looks.items():
                if w != well:
                    continue
                rendered, truth = render(replace(look, seed=look.seed + 100 * len(built.truth)))
                if prepare is not None:
                    prepare(well, tp, rendered)
                built.truth[well, tp] = None if truth is None else (float(truth[0]), float(truth[1]))
                built.sites[well, tp] = (rendered.array.addresses, rendered.sites_um)
                rec = record_for(rendered, well=well, timepoint=tp)
                if record is None:
                    record = rec
                else:
                    record["timepoints"].update(rec["timepoints"])
                    record["tiles"] += rec["tiles"]
                for fov, image in rendered.images.items():
                    for channel, frame in (("PHASE", image * 10000), ("GFP", image * 0 + 200.0)):
                        imwrite(str(tif), np.clip(frame, 0, 65535).astype("uint16"))
                        zf.write(tif, f"exp_{channel}_{well}_{fov}_{tp}.tif")
    tif.unlink()
    write_record_file(built.inp / "acquisition.json", record)
    return built


def run(built: Built, monkeypatch, *flags: str) -> Path:
    """``process_microscopy.main`` over the plate, in this process, with the suite's stand-in for Cellpose."""
    import pipeline.suspend as suspend
    import process_microscopy as pm
    from pipeline import nanowell_measure as nm

    def serial(*, well_zips, output_dir, shared_kwargs_template, nuclear_token, fluor_tokens, csv_prefix, schema, sep,
               incremental, incremental_prior_dir, settings_key, force, force_wells=None, **_ignored):
        for label, path in well_zips:
            pm.process_well_zip_task(label, path, output_dir, shared_kwargs_template, nuclear_token, fluor_tokens,
                                     csv_prefix, schema, sep, incremental, incremental_prior_dir, settings_key,
                                     force or label in (force_wells or ()))
        return []

    with monkeypatch.context() as m:
        m.setattr(pm, "process_well_zips", serial)
        m.setattr(nm, "cellpose_segmenter", lambda *a, **k: threshold_segmenter(**SEGMENTER))
        m.setattr(suspend, "install_handlers", lambda **k: None)
        m.setattr(suspend, "watch_parent", lambda *a, **k: None)
        m.setattr(sys, "argv", ["process_microscopy.py", "--input_dir", str(built.inp), "--output_dir", str(built.out),
                                "--phase_token", "PHASE", "--fluor_tokens", "PHASE", "GFP", "--filename_schema",
                                "experiment:channel:well:fov:timepoint", "--workers", "1", "--background", "none",
                                "--flatfield", "none", "--no_auto_threshold", "--nanowell_format", "100um", *flags])
        pm.main()
    return built.out
