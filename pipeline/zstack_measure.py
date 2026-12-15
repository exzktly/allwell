"""The Z-stack measurements that need a GPU: run on a remote host, from Manage remote servers.

The Z-stack plan (``_Docs/Markdowns/Z_STACK_TRACKER.md`` §4) rests on four questions that only a host with a GPU
and the Cellpose environment can answer. This file asks them and prints what it found; it decides nothing.

``m2``   Does the installed Cellpose segment a ``(Z, Y, X)`` stack in 3-D, how long does it take, and how much GPU
         and host memory does it hold? What does it do with a stack and no 3-D flag?
``m6``   Does the installed Trackastra link ``(T, Z, Y, X)`` input, with which model, at what cost?
``m8``   What does segmenting the crops of one nanowell well cost when each crop is a volume?
``m10``  How well does Cellpose count cells in a label-free phase crop that is a volume, against one plane of it?

**It runs alone.** It imports nothing from this repository, because the Remotes dialog sends this one file to the
host and runs it there (``services.zstack_measure``): a host whose synced code is older than the app would otherwise
answer for another version. ``numpy`` is the only import at module scope; ``torch``, ``cellpose``, ``trackastra``,
``tifffile`` and ``scipy`` are imported where they are used, and a missing one is a recorded answer, not a crash.

**Every case reports, whatever happens.** A case that raises is recorded with its exception: "Trackastra refuses
4-D input, and says this" is exactly what ``m6`` is for. Each record is printed as one ``[zmeasure] {json}`` line as
it lands, so a run that is cancelled or killed has still reported what it finished, and all of them are written to
``results.json`` in the output directory at the end.

**What the data is.** ``m2`` and ``m6`` use the Cell Tracking Challenge's ``Fluo-N3DH-CHO`` training set when the
host can download it and decode it, and rendered volumes when it cannot; each record says which (``data``). ``m8``
and ``m10`` always use rendered volumes. A rendered phase crop is a weak stand-in for a real one: ``m10``'s numbers
say whether the 3-D path works at all on that kind of image, not how accurate it is on a plate.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import platform
import re
import sys
import time
import traceback
import zipfile
from collections.abc import Callable
from types import ModuleType

import numpy as np

#: Every line this file wants read back starts with this; everything else on stdout is a library talking.
PREFIX = "[zmeasure] "

#: The measurements, in the order they run, each with the sentence the dialog shows beside its tick box.
MEASUREMENTS: dict[str, str] = {
    "m2": "Cellpose on a stack in 3-D: does it run, how long, how much memory",
    "m6": "Trackastra on (T, Z, Y, X) input: does it link, with which model",
    "m8": "One nanowell well as volumes: time and GPU memory per crop",
    "m10": "Cellpose on label-free phase crops as volumes (rendered images)",
}

CHO_URL = "https://data.celltrackingchallenge.net/training-datasets/Fluo-N3DH-CHO.zip"
CHO_BYTES = 108_592_002
CHO_SHA256 = "48d7e32b6408dddd04f1b6e4153e91f19181b405f4c75610629a25e05d40fe77"
#: Z step over pixel size of that dataset (1.0 µm over 0.202 µm), as the challenge describes it. An input to the
#: 3-D cases, never a result.
CHO_ANISOTROPY = 4.95
#: The Trackastra models asked about. ``general_2d`` is the one the tracking step uses today.
TRACKASTRA_MODELS = ("general_2d", "ctc")

RECORDS: list[dict] = []


def emit(kind: str, **fields) -> None:
    print(PREFIX + json.dumps({"kind": kind, **fields}, sort_keys=True, default=str), flush=True)


def say(text: str) -> None:
    """A line for the person watching the log."""
    emit("note", text=text)


# ── what the host is ─────────────────────────────────────────────────────────────────────────────────────────────

def _version(dist: str) -> str:
    from importlib.metadata import PackageNotFoundError, version
    try:
        return version(dist)
    except PackageNotFoundError:
        return "not installed"


def _torch() -> ModuleType | None:
    """``torch``, or ``None`` when this environment has none."""
    try:
        import torch
    except ImportError:
        return None
    return torch


def host_facts() -> dict:
    torch = _torch()
    cuda = bool(torch is not None and torch.cuda.is_available())
    facts = {
        "node": platform.node(), "python": platform.python_version(),
        "slurm_job_id": os.environ.get("SLURM_JOB_ID", ""),
        "cuda": cuda,
        "gpu": torch.cuda.get_device_name(0) if cuda else "",
        "gpu_total_mb": round(torch.cuda.get_device_properties(0).total_memory / 2**20) if cuda else 0,
    }
    for dist in ("numpy", "scipy", "torch", "cellpose", "trackastra", "motile", "tifffile", "imagecodecs"):
        facts[dist] = _version(dist)
    return facts


def _rss_peak_mb() -> float:
    """The most memory this process has held so far. It only ever rises, so a case's figure includes the cases
    before it: read it as a ceiling."""
    import resource
    return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)


def measured(measurement: str, case: str, fn: Callable[[], dict | None], **facts) -> dict:
    """Run one case and record it: its facts, what *fn* returned, the seconds, the peak GPU memory of this case and
    the peak host memory so far; or the exception, when it raised."""
    torch = _torch()
    cuda = bool(torch is not None and torch.cuda.is_available())
    if cuda:
        torch.cuda.empty_cache()
        torch.cuda.reset_peak_memory_stats()
    record = {"measurement": measurement, "case": case, **facts}
    start = time.perf_counter()
    try:
        record.update(fn() or {})
        record["ok"] = True
    except Exception as exc:  # the exception is the answer (module docstring); it is recorded, never dropped
        record["ok"] = False
        record["error"] = f"{type(exc).__name__}: {exc}"[:600]
        record["traceback"] = traceback.format_exc(limit=8)[-2000:]
    record["seconds"] = round(time.perf_counter() - start, 2)
    record["gpu_peak_mb"] = round(torch.cuda.max_memory_allocated() / 2**20) if cuda else None
    record["rss_peak_mb"] = _rss_peak_mb()
    RECORDS.append(record)
    emit("case", **record)
    return record


# ── data ─────────────────────────────────────────────────────────────────────────────────────────────────────────

def render_cells(timepoints: int, planes: int, side: int, cells: int, *, seed: int = 0,
                 radius: float = 9.0, anisotropy: float = 3.0) -> tuple[np.ndarray, np.ndarray]:
    """``(images, labels)``, each ``(T, Z, Y, X)``: bright ellipsoids on a dim noisy field, drifting a pixel or two a
    frame. The labels are the truth the images were drawn from.

    Each cell is flat-topped with a soft edge whose half-brightness contour is the ellipsoid's surface, where its label
    ends, so a segmenter that outlines what it sees is scored against the boundary it can see. (A Gaussian cell whose
    label ran out to where it had faded to an eighth of its peak scored every Cellpose case 0: the masks covered the
    bright core, about a quarter of the label, so no overlap reached 0.5.)"""
    rng = np.random.default_rng(seed)
    images = np.empty((timepoints, planes, side, side), np.float32)
    labels = np.zeros((timepoints, planes, side, side), np.int32)
    margin = radius + 2
    centres = np.column_stack([rng.uniform(0, planes - 1, cells),
                               rng.uniform(margin, side - margin, cells),
                               rng.uniform(margin, side - margin, cells)])
    reach = int(np.ceil(1.5 * radius)) + 1  # the soft edge has faded into the noise by 1.5 radii
    zz = np.arange(planes, dtype=np.float32)[:, None, None]
    for t in range(timepoints):
        frame = rng.normal(100.0, 8.0, (planes, side, side)).astype(np.float32)
        for i, (cz, cy, cx) in enumerate(centres, start=1):
            y0, y1 = max(0, int(cy) - reach), min(side, int(cy) + reach + 1)
            x0, x1 = max(0, int(cx) - reach), min(side, int(cx) + reach + 1)
            yy = np.arange(y0, y1, dtype=np.float32)[None, :, None]
            xx = np.arange(x0, x1, dtype=np.float32)[None, None, :]
            d2 = ((zz - cz) * anisotropy / radius) ** 2 + ((yy - cy) / radius) ** 2 + ((xx - cx) / radius) ** 2
            frame[:, y0:y1, x0:x1] += 600.0 / (1.0 + np.exp(8.0 * (np.sqrt(d2) - 1.0)))
            inside = d2 <= 1.0
            labels[t, :, y0:y1, x0:x1][inside] = i
        images[t] = frame
        centres[:, 1:] = np.clip(centres[:, 1:] + rng.normal(0, 1.2, (cells, 2)), margin, side - margin)
    return images, labels


def _download(url: str, dest: str) -> None:
    import urllib.request
    part = dest + ".part"
    with urllib.request.urlopen(url, timeout=120) as response, open(part, "wb") as fh:  # noqa: S310 - a fixed https URL
        while chunk := response.read(1 << 20):
            fh.write(chunk)
    os.replace(part, dest)


def _sha256(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        while chunk := fh.read(1 << 20):
            digest.update(chunk)
    return digest.hexdigest()


def load_cho(data_dir: str, timepoints: int) -> tuple[np.ndarray, np.ndarray | None]:
    """The first *timepoints* frames of sequence ``01`` of ``Fluo-N3DH-CHO`` as ``(T, Z, Y, X)``, and its reference
    segmentation where every one of those frames has one. Downloads the archive once into *data_dir* and checks it
    against the recorded SHA-256. Raises with the reason when the host cannot download or decode it."""
    import tifffile
    os.makedirs(data_dir, exist_ok=True)
    archive = os.path.join(data_dir, "Fluo-N3DH-CHO.zip")
    if not os.path.isfile(archive) or os.path.getsize(archive) != CHO_BYTES:
        say(f"downloading {CHO_URL} ({CHO_BYTES / 1e6:.0f} MB)")
        _download(CHO_URL, archive)
    found = _sha256(archive)
    if found != CHO_SHA256:
        raise ValueError(f"{archive} has SHA-256 {found}, not the recorded {CHO_SHA256}")
    with zipfile.ZipFile(archive) as zf:
        names = zf.namelist()
        frames = sorted(n for n in names if re.search(r"/01/t\d+\.tif$", n))[:timepoints]
        if len(frames) < timepoints:
            raise ValueError(f"the archive holds {len(frames)} frame(s) of sequence 01; {timepoints} were asked for")
        images = np.stack([tifffile.imread(io.BytesIO(zf.read(n))) for n in frames])
        wanted = [re.sub(r"/01/t(\d+)\.tif$", r"/01_ST/SEG/man_seg\1.tif", n) for n in frames]
        labels = (np.stack([tifffile.imread(io.BytesIO(zf.read(n))) for n in wanted])
                  if all(n in names for n in wanted) else None)
    if images.ndim != 4:
        raise ValueError(f"expected (T, Z, Y, X) frames, read an array of shape {images.shape}")
    return images, labels


def stack_data(data_dir: str, timepoints: int, *, synthetic: bool) -> tuple[np.ndarray, np.ndarray | None, str, float]:
    """``(images, labels, what the data is, anisotropy)`` for ``m2`` and ``m6``: the public set, or rendered volumes
    when it cannot be had, with the reason said once."""
    if not synthetic:
        try:
            images, labels = load_cho(data_dir, timepoints)
            return images, labels, "Fluo-N3DH-CHO", CHO_ANISOTROPY
        except Exception as exc:  # recorded as a note; the rendered volumes below stand in, and each record says so
            say(f"the public dataset could not be used ({type(exc).__name__}: {exc}); using rendered volumes")
    images, labels = render_cells(timepoints, 5, 384, 40)
    return images, labels, "rendered", 3.0


# ── scoring ──────────────────────────────────────────────────────────────────────────────────────────────────────

def match_f1(found: np.ndarray, truth: np.ndarray, iou: float = 0.5) -> dict:
    """How well two label images of one shape agree: a truth object is matched when a found object overlaps it at
    more than *iou* (above 0.5 at most one can). ``f1`` is ``2·matched / (found + truth)``."""
    if found.shape != truth.shape:
        raise ValueError(f"label shapes differ: {found.shape} and {truth.shape}")
    found, truth = found.astype(np.int64).ravel(), truth.astype(np.int64).ravel()
    n_found, n_truth = len(np.unique(found[found > 0])), len(np.unique(truth[truth > 0]))
    both = (found > 0) & (truth > 0)
    base = int(truth.max()) + 1
    pairs, inter = np.unique(found[both] * base + truth[both], return_counts=True)
    size_found, size_truth = np.bincount(found), np.bincount(truth)
    union = size_found[pairs // base] + size_truth[pairs % base] - inter
    matched = int(np.count_nonzero(inter / union > iou))
    total = n_found + n_truth
    return {"objects": n_found, "truth_objects": n_truth, "matched": matched,
            "f1": round(2 * matched / total, 3) if total else None}


# ── m2, m8, m10: Cellpose ────────────────────────────────────────────────────────────────────────────────────────

_MODEL: list = []


def cellpose_model():
    """The installed Cellpose's default model, built once, on the GPU when there is one."""
    if not _MODEL:
        from cellpose import models
        torch = _torch()
        _MODEL.append(models.CellposeModel(gpu=bool(torch is not None and torch.cuda.is_available())))
    return _MODEL[0]


def _masks(result) -> np.ndarray:
    """The label array of an ``eval`` result (its first element, in every Cellpose release so far)."""
    return np.asarray(result[0] if isinstance(result, (tuple, list)) else result)


def _score(masks: np.ndarray, truth: np.ndarray | None) -> dict:
    out = {"mask_shape": list(masks.shape), "objects": int(len(np.unique(masks[masks > 0])))}
    if truth is not None and masks.shape == truth.shape:
        out.update(match_f1(masks, truth))
    return out


def stack_cases(measurement: str, stack: np.ndarray, truth: np.ndarray | None, anisotropy: float, **facts) -> None:
    """The three ways a ``(Z, Y, X)`` stack can be given to Cellpose, each its own record."""
    facts = {"stack_shape": list(stack.shape), "anisotropy": anisotropy, **facts}
    measured(measurement, "3-D (do_3D)", lambda: _score(_masks(cellpose_model().eval(
        stack, z_axis=0, do_3D=True, anisotropy=anisotropy)), truth), **facts)
    measured(measurement, "each plane, stitched (stitch_threshold=0.5)", lambda: _score(_masks(cellpose_model().eval(
        stack, z_axis=0, stitch_threshold=0.5)), truth), **facts)
    measured(measurement, "the stack with no 3-D flag", lambda: _score(_masks(cellpose_model().eval(stack)), truth),
             **facts)


def run_m2(args) -> None:
    measured("m2", "load the model", lambda: {"model": type(cellpose_model()).__name__})
    images, labels, data, anisotropy = stack_data(args.data, 1, synthetic=args.synthetic)
    stack_cases("m2", images[0], None if labels is None else labels[0], anisotropy, data=data)
    if not args.quick:
        # What a plate's field looks like: 11 planes of 2048 x 2048.
        big, truth = render_cells(1, 11, 2048, 900, seed=1)
        stack_cases("m2", big[0], truth[0], 3.0, data="rendered, plate-sized")


#: The order m8 measures its plane counts in. The first 5 is measured again after the 11 so a start-up cost that only
#: the first volume case pays (cuDNN's workspaces, the first allocations of the caching allocator) shows as the
#: difference between the two 5-plane rows rather than being read as what 5 planes cost.
M8_ORDER = (5, 11, 5)


def run_m8(args) -> None:
    crops = 4 if args.quick else args.crops
    measured("m8", "load the model", lambda: {"model": type(cellpose_model()).__name__})
    seen: set[int] = set()
    for planes in M8_ORDER:
        again = planes in seen
        seen.add(planes)
        images, labels = render_cells(crops, planes, args.crop_px, 6, seed=planes)

        def volumes(images=images, labels=labels):
            scores = [_score(_masks(cellpose_model().eval(crop, z_axis=0, do_3D=True, anisotropy=3.0)), truth)
                      for crop, truth in zip(images, labels)]
            return {"f1_mean": _mean([s.get("f1") for s in scores])}

        record = measured("m8", f"{planes} planes, each crop a volume (do_3D)" + (", again" if again else ""), volumes,
                          data="rendered", crops=crops, crop_px=args.crop_px, planes=planes)
        record["seconds_per_crop"] = round(record["seconds"] / crops, 3)
        emit("derived", measurement="m8", case=record["case"], seconds_per_crop=record["seconds_per_crop"])
        if again:
            continue

        def one_plane(images=images):
            middle = [crop[crop.shape[0] // 2] for crop in images]
            cellpose_model().eval(middle, batch_size=32)

        record = measured("m8", f"{planes} planes, one plane of each crop (today's 2-D path)", one_plane,
                          data="rendered", crops=crops, crop_px=args.crop_px, planes=planes)
        record["seconds_per_crop"] = round(record["seconds"] / crops, 3)
        emit("derived", measurement="m8", case=record["case"], seconds_per_crop=record["seconds_per_crop"])


def _mean(values) -> float | None:
    values = [v for v in values if v is not None]
    return round(float(np.mean(values)), 3) if values else None


def render_phase_crop(planes: int, side: int, cells: int, seed: int) -> tuple[np.ndarray, int]:
    """One label-free crop as ``(Z, Y, X)``: each cell a dark disc with a bright rim, sharp on its own plane and
    blurred away from it, on a flat noisy field. Returns it with the number of cells drawn."""
    from scipy import ndimage
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[:side, :side].astype(np.float32)
    crop = np.empty((planes, side, side), np.float32)
    drawn = [(rng.uniform(0, planes - 1), rng.uniform(14, side - 14), rng.uniform(14, side - 14),
              rng.uniform(6.0, 9.0)) for _ in range(cells)]
    for z in range(planes):
        plane = np.zeros((side, side), np.float32)
        for cz, cy, cx, radius in drawn:
            r = np.hypot(yy - cy, xx - cx)
            cell = -0.25 * (r < radius) + 0.5 * np.exp(-((r - radius) ** 2) / 2.0)
            plane += ndimage.gaussian_filter(cell, 0.6 + 1.5 * abs(z - cz))
        crop[z] = 0.5 + plane + rng.normal(0, 0.02, plane.shape)
    return crop, cells


def _sharpest_plane(crop: np.ndarray) -> np.ndarray:
    from scipy import ndimage
    return crop[int(np.argmax([ndimage.laplace(plane).var() for plane in crop]))]


def run_m10(args) -> None:
    crops = 6 if args.quick else 24
    drawn = [render_phase_crop(5, args.crop_px, 1 + i % 5, seed=i) for i in range(crops)]
    truth = [n for _crop, n in drawn]

    def counted(segment) -> dict:
        found = [int(len(np.unique(m[m > 0]))) for m in (segment(crop) for crop, _n in drawn)]
        errors = np.abs(np.array(found) - np.array(truth))
        return {"true_counts": truth, "found_counts": found, "exact_fraction": round(float(np.mean(errors == 0)), 3),
                "mean_abs_error": round(float(errors.mean()), 3)}

    facts = {"data": "rendered phase", "crops": crops, "crop_px": args.crop_px, "planes": 5}
    measured("m10", "each crop a volume (do_3D)", lambda: counted(
        lambda crop: _masks(cellpose_model().eval(crop, z_axis=0, do_3D=True, anisotropy=3.0))), **facts)
    measured("m10", "the sharpest plane of each crop (2-D)", lambda: counted(
        lambda crop: _masks(cellpose_model().eval(_sharpest_plane(crop)))), **facts)
    measured("m10", "the mean projection of each crop (2-D)", lambda: counted(
        lambda crop: _masks(cellpose_model().eval(crop.mean(axis=0)))), **facts)


# ── m6: Trackastra ───────────────────────────────────────────────────────────────────────────────────────────────

def _link(model_name: str, images: np.ndarray, labels: np.ndarray, weights: str) -> dict:
    from trackastra.model import Trackastra
    torch = _torch()
    device = "cuda" if torch is not None and torch.cuda.is_available() else "cpu"
    model = Trackastra.from_pretrained(model_name, device=device, download_dir=weights)
    result = model.track(images, labels, mode="greedy")
    graph = result[0] if isinstance(result, (tuple, list)) else result
    return {"device": device, "nodes": int(graph.number_of_nodes()), "edges": int(graph.number_of_edges()),
            "input_shape": list(images.shape)}


def z_separation_case() -> tuple[np.ndarray, np.ndarray, list]:
    """Two discs with one XY footprint, one on planes 1-4 and one on planes 8-11 of twelve, whose labels swap at every
    frame. A model that reads Z pairs each disc with itself, so its links run across the labels; a model that ignores
    Z cannot tell them apart. Returns ``(images, labels, expected)``, *expected* the ``(t, label, t + 1, label)`` links a
    model that reads Z returns."""
    rows, cols = np.mgrid[0:64, 0:64]
    disc = (rows - 32) ** 2 + (cols - 32) ** 2 <= 8 ** 2
    labels = np.zeros((3, 12, 64, 64), np.int32)
    for t in range(3):
        low, high = (1, 2) if t % 2 == 0 else (2, 1)
        labels[t, 1:5][:, disc] = low
        labels[t, 8:12][:, disc] = high
    images = np.where(labels > 0, 1000.0, 100.0).astype(np.float32)
    return images, labels, [(0, 1, 1, 2), (0, 2, 1, 1), (1, 1, 2, 2), (1, 2, 2, 1)]


def _z_separation(model_name: str, weights: str) -> dict:
    """Link :func:`z_separation_case` with *model_name* and say whether the links follow Z."""
    from trackastra.model import Trackastra
    torch = _torch()
    device = "cuda" if torch is not None and torch.cuda.is_available() else "cpu"
    images, labels, expected = z_separation_case()
    model = Trackastra.from_pretrained(model_name, device=device, download_dir=weights)
    result = model.track(images, labels, mode="greedy")
    graph = result[0] if isinstance(result, (tuple, list)) else result
    nodes = graph.nodes
    def key(n):
        attrs = nodes[n]
        return int(attrs.get("time", attrs.get("t", -1))), int(attrs.get("label", -1))
    found = sorted((*key(a), *key(b)) for a, b in graph.edges)
    return {"device": device, "links": [list(edge) for edge in found], "expected": [list(edge) for edge in expected],
            "z_used": found == expected, "node_attributes": sorted(nodes[next(iter(nodes))].keys()) if len(nodes) else []}


def run_m6(args) -> None:
    timepoints = 4 if args.quick else 12
    images, labels, data, _anisotropy = stack_data(args.data, timepoints, synthetic=args.synthetic)
    if labels is None:
        say("the public dataset has no reference segmentation for these frames; using rendered volumes")
        images, labels = render_cells(timepoints, 5, 384, 40)
        data = "rendered"
    weights = os.path.expanduser(args.weights)
    os.makedirs(weights, exist_ok=True)
    flat_images, flat_labels = images.max(axis=1), labels.max(axis=1)
    for name in TRACKASTRA_MODELS:
        # The projection first: a model that cannot link (T, Y, X) here is broken, not refusing a third axis.
        measured("m6", f"{name} on the max projection (T, Y, X)",
                 lambda name=name: _link(name, flat_images, flat_labels, weights), data=data, model=name)
        measured("m6", f"{name} on the volumes (T, Z, Y, X)",
                 lambda name=name: _link(name, images, labels, weights), data=data, model=name)
    # Equal counts on a projection and a volume do not show a model reads Z: two cells apart only in Z settle it.
    measured("m6", "ctc keeps two cells apart in Z (same XY, labels swapped each frame)",
             lambda: _z_separation("ctc", weights), data="rendered", model="ctc")


# ── entry ────────────────────────────────────────────────────────────────────────────────────────────────────────

RUNNERS: dict[str, Callable] = {"m2": run_m2, "m6": run_m6, "m8": run_m8, "m10": run_m10}


def parse_which(text: str) -> list[str]:
    """The measurements named in *text* (``m2,m6``), in :data:`MEASUREMENTS` order; an unknown name is refused."""
    asked = [part.strip().lower() for part in text.split(",") if part.strip()]
    unknown = [name for name in asked if name not in MEASUREMENTS]
    if unknown:
        raise ValueError(f"unknown measurement(s): {', '.join(unknown)}; choose from {', '.join(MEASUREMENTS)}")
    return [name for name in MEASUREMENTS if name in asked]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--which", default=",".join(MEASUREMENTS), help="comma-separated: " + ", ".join(MEASUREMENTS))
    parser.add_argument("--out", default="~/.allwell-staging/zstack_measure", help="where results.json is written")
    parser.add_argument("--data", default="~/.allwell-staging/zstack_measure/data", help="where the public set is kept")
    parser.add_argument("--weights", default="~/.allwell-models/trackastra", help="Trackastra's weights folder")
    parser.add_argument("--crop_px", type=int, default=160, help="side of a rendered nanowell crop, in pixels")
    parser.add_argument("--crops", type=int, default=32, help="rendered crops per m8 case")
    parser.add_argument("--quick", action="store_true", help="fewer and smaller cases: checks the launch, not the cost")
    parser.add_argument("--synthetic", action="store_true", help="never download: rendered volumes throughout")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        which = parse_which(args.which)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    args.out, args.data = os.path.expanduser(args.out), os.path.expanduser(args.data)
    os.makedirs(args.out, exist_ok=True)
    facts = host_facts()
    emit("host", **facts)
    for name in which:
        say(f"{name}: {MEASUREMENTS[name]}")
        try:
            RUNNERS[name](args)
        except Exception as exc:  # outside any case (the data, a model that will not load): recorded as one
            measured(name, "could not start", lambda exc=exc: (_ for _ in ()).throw(exc))
    path = os.path.join(args.out, "results.json")
    # Written beside the destination and renamed onto it, so a run stopped mid-write never leaves a truncated
    # results file. The script is self-contained (it is sent to a host alone), so it cannot use util.json_write.
    staging = path + ".partial"
    with open(staging, "w", encoding="utf-8") as fh:
        json.dump({"host": facts, "which": which, "quick": args.quick, "records": RECORDS}, fh, indent=1, default=str)
    os.replace(staging, path)
    emit("done", out=path, cases=len(RECORDS), failed=sum(1 for r in RECORDS if not r["ok"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
