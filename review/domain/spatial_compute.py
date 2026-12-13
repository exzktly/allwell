"""Pure-math engine for the Spatial (per-cell physical-space) analysis feature.

Every numeric algorithm the Spatial tab needs lives here, deliberately Qt-free
and matplotlib-free so the pure-Python pytest suite exercises it with no GUI
(mirrors :mod:`review.domain.multivariate_compute`).

Scope
-----
Cells are points: ``(N, 2)`` in a plane (pixels, or µm in a well frame), or
``(N, 3)`` in micrometres in space — X, Y and Z, which a whole-volume run's
cells have (``shape_centroid_col`` / ``shape_centroid_row`` scaled by the pixel
size and ``centroid_z_um``). Everything here consumes such an array of centroids
and returns plain numpy arrays or the small dataclasses declared below.

The dimension rule (tracker V7): the neighbour metrics (:func:`nearest_neighbour_distance`,
:func:`knn_mean_distance`), :func:`local_density` and colony detection are
defined in any dimension and use every column they are given; local density
changes its formula and its unit with the dimension. What is planar in its
definition — Ripley's L, colony hull areas and packing density, distance to the
hull edge, intra-colony geometry and the radial profile — is **always measured
in X and Y**: handed ``(N, 3)`` points each drops the Z column itself
(:func:`_planar`), with its reason written at the function, so a caller cannot
mix a plane's statistic with a volume's points. All the points of one call share
one unit; the caller scales pixels to µm before a 3-D call, never inside it. Colony detection is
parameter-driven (method + ``eps`` + ``min_samples``) so the same points can
be re-labelled cheaply on the Review side without touching the pipeline CSV.

Dependency policy
-----------------
numpy + scipy only. ``scipy.spatial`` (cKDTree, ConvexHull) and
``scipy.cluster.hierarchy`` are already pinned via multivariate/segmentation
transitively; no new third-party dep.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np


# ─────────────────────────────────────────────────────────────────────────────
# Per-cell neighbour metrics
# ─────────────────────────────────────────────────────────────────────────────


def _as_points(points) -> np.ndarray:
    """Coerce *points* to an ``(N, 2)`` or ``(N, 3)`` float array (a plane's centroids, or X, Y, Z in one unit)."""
    arr = np.asarray(points, dtype=float)
    if arr.ndim != 2 or arr.shape[1] not in (2, 3):
        raise ValueError("spatial_compute expects an (N, 2) or (N, 3) array of centroids")
    return arr


def _planar(points) -> np.ndarray:
    """The X and Y columns of *points*: what a statistic that is planar by definition is computed on. A 2-D array
    comes back as it is."""
    return _as_points(points)[:, :2]


def field_groups(n: int, fields) -> list[np.ndarray]:
    """The row indices of each field of view, as one index array per field.

    *fields* names the field each of the *n* cells was imaged in, and is given
    when the positions are in each field's own pixels: two cells in different
    fields then share coordinates without being anywhere near each other, so a
    neighbour is only ever looked for inside a cell's own field. ``None`` (the
    positions share one frame) or a single distinct value is one group holding
    every row.
    """
    everything = [np.arange(n)]
    if fields is None or n == 0:
        return everything
    ids = np.asarray(fields).astype(str)
    if ids.shape != (n,):
        raise ValueError("fields must name one field per point")
    uniq, inverse = np.unique(ids, return_inverse=True)
    if uniq.size <= 1:
        return everything
    return [np.flatnonzero(inverse == i) for i in range(uniq.size)]


def _per_field(fn, pts: np.ndarray, fields) -> np.ndarray | None:
    """*fn* applied inside each field and scattered back to the cells' order;
    ``None`` when the points are one field, for the caller to compute directly."""
    groups = field_groups(pts.shape[0], fields)
    if len(groups) == 1:
        return None
    out = np.full(pts.shape[0], np.nan, dtype=float)
    for idx in groups:
        out[idx] = fn(pts[idx])
    return out


def nearest_neighbour_distance(points: np.ndarray, fields=None) -> np.ndarray:
    """Distance from every cell to its single nearest other cell.

    Returns an ``(N,)`` float array; ``NaN`` where a cell has no neighbour
    (N < 2). Uses ``scipy.spatial.cKDTree`` — O(N log N) for the whole array.
    With *fields* (see :func:`field_groups`) the neighbour is the nearest cell
    of the same field.
    """
    pts = _as_points(points)
    split = _per_field(nearest_neighbour_distance, pts, fields)
    if split is not None:
        return split
    n = pts.shape[0]
    out = np.full(n, np.nan, dtype=float)
    if n < 2:
        return out
    from scipy.spatial import cKDTree
    tree = cKDTree(pts)
    # k=2 → returns [self (0.0), nearest other]. Slice column 1.
    dists, _ = tree.query(pts, k=2)
    out[:] = dists[:, 1]
    return out


def knn_mean_distance(points: np.ndarray, k: int = 5, fields=None) -> np.ndarray:
    """Mean distance to the *k* nearest neighbours of each cell.

    Robust local-density surrogate (less noisy than NND). ``NaN`` when N ≤ k
    (per field, with *fields*).
    """
    pts = _as_points(points)
    split = _per_field(lambda block: knn_mean_distance(block, k), pts, fields)
    if split is not None:
        return split
    n = pts.shape[0]
    out = np.full(n, np.nan, dtype=float)
    if n <= k:
        return out
    from scipy.spatial import cKDTree
    tree = cKDTree(pts)
    dists, _ = tree.query(pts, k=k + 1)
    out[:] = dists[:, 1:].mean(axis=1)
    return out


def local_density(points: np.ndarray, k: int = 5, fields=None) -> np.ndarray:
    """Local cell density estimate from the distance ``d_k`` to the k-th nearest neighbour.

    For ``(N, 2)`` points ``k / (π · d_k²)``, in cells per unit area (cells per
    pixel², or per µm² in a well frame). For ``(N, 3)`` points ``k / (4/3 · π · d_k³)``,
    in cells per unit volume (cells per µm³ when the columns are in µm).

    Derivation: the k nearest other cells all lie within the ball (disc in a
    plane) of radius ``d_k`` about the cell, so ``k`` cells per that ball's
    measure estimates the density. A disc of radius ``d`` measures ``π d²``; a
    sphere measures ``4/3 · π d³``. The same convention in both, so a 2-D and a 3-D
    answer differ only by the dimension, never by the estimator. Matches the
    intuitive Ripley scaling and is robust to isolated outliers. ``NaN`` when
    N ≤ k. With *fields* the neighbours are the cell's own field's, so the
    density is the field's and not that of several fields laid over each other.
    """
    pts = _as_points(points)
    split = _per_field(lambda block: local_density(block, k), pts, fields)
    if split is not None:
        return split
    n = pts.shape[0]
    out = np.full(n, np.nan, dtype=float)
    if n <= k:
        return out
    from scipy.spatial import cKDTree
    tree = cKDTree(pts)
    dists, _ = tree.query(pts, k=k + 1)
    dk = dists[:, k]
    with np.errstate(divide="ignore", invalid="ignore"):
        if pts.shape[1] == 3:
            density = k / ((4.0 / 3.0) * np.pi * dk * dk * dk)
        else:
            density = k / (np.pi * dk * dk)
    density[~np.isfinite(density)] = np.nan
    out[:] = density
    return out


# ─────────────────────────────────────────────────────────────────────────────
# Ripley's L(r) − r
# ─────────────────────────────────────────────────────────────────────────────


@dataclass
class RipleyResult:
    """Population summary of Ripley's L(r) − r."""

    r: np.ndarray                 # radii (pixels)
    L_minus_r: np.ndarray         # sample L(r) − r at each radius
    csr_lo: np.ndarray            # lower envelope (from N random draws)
    csr_hi: np.ndarray            # upper envelope
    n_points: int


def _weighted_median(values, weights) -> float:
    """The weighted median of *values*: the smallest value at which the cumulative weight reaches half the total."""
    order = np.argsort(np.asarray(values, dtype=float), kind="stable")
    vals = np.asarray(values, dtype=float)[order]
    cum = np.cumsum(np.asarray(weights, dtype=float)[order])
    return float(vals[int(np.searchsorted(cum, 0.5 * cum[-1]))])


def ripley_l(
    points: np.ndarray,
    *,
    fields=None,
    r_max: float | None = None,
    n_r: int = 40,
    n_sims: int = 20,
    envelope: tuple[float, float] = (0.025, 0.975),
    seed: int = 0,
) -> RipleyResult:
    """Ripley's L(r) − r with a CSR envelope of *n_sims* random point patterns.

    Uses the axis-aligned bounding box of *points* as the study window (the
    ordinary edge correction is skipped — for a rough clustered-vs-dispersed
    read the envelope absorbs the bias). ``L(r) - r > 0`` reads as
    *clustered*, ``< 0`` as *dispersed*; the envelope shows the range
    consistent with complete spatial randomness at the same N.

    With *fields* (see :func:`field_groups`) each field is its own pattern in
    its own window: K(r) is estimated per field and pooled as the mean weighted
    by each field's cell count, and every simulated pattern is drawn and pooled
    the same way. Pairs are never counted across fields, whose coordinates do
    not share a frame. A field with fewer than two cells contributes nothing.
    The default *r_max* is a quarter of the window's shorter side — for several
    fields, of the cell-count-weighted median field's, so a sparse field of two
    or three cells close together (a window a few pixels across) cannot shrink
    the radii read for the whole well to that size.

    Always in X and Y, whatever the points' dimension: the estimator is for a
    plane (an area window and ``K(r) = area · pairs / N²``), and a volume would
    need a volume window and a slab edge correction for a stack a few planes
    deep — new statistics, not a port. ``(N, 3)`` points are read as their X and
    Y columns.
    """
    pts = _planar(points)
    n = pts.shape[0]
    blocks = [pts[idx] for idx in field_groups(n, fields)]
    blocks = [b for b in blocks if b.shape[0] >= 2]
    if not blocks:
        # Not zeros. A zero L(r) - r curve inside a zero-width CSR envelope
        # reads as a frame measured to be *perfectly* random with no
        # uncertainty at all — the strongest claim this function can make,
        # produced from one cell or none. NaN draws nothing, which is what
        # "there was not enough here to say" should look like.
        r = np.linspace(0.0, 1.0 if r_max is None else float(r_max), max(2, n_r))
        undefined = np.full_like(r, np.nan)
        return RipleyResult(r=r, L_minus_r=undefined,
                            csr_lo=undefined, csr_hi=undefined, n_points=n)

    lows = [b.min(axis=0) for b in blocks]
    highs = [b.max(axis=0) for b in blocks]
    sides = [(max(hi[0] - lo[0], 1e-9), max(hi[1] - lo[1], 1e-9))
             for lo, hi in zip(lows, highs)]
    areas = [w * h for w, h in sides]
    sizes = [b.shape[0] for b in blocks]
    if r_max is None:
        r_max = 0.25 * _weighted_median([min(w, h) for w, h in sides], sizes)
    r_max = max(float(r_max), 1e-9)
    r = np.linspace(r_max / n_r, r_max, n_r)

    def _k(pattern: np.ndarray, area: float) -> np.ndarray:
        from scipy.spatial import cKDTree
        tree = cKDTree(pattern)
        # ``count_neighbors`` returns pairs within r (self-pairs included);
        # subtract N per radius to remove them.
        pairs = tree.count_neighbors(tree, r=r)
        counts = pairs.astype(float) - pattern.shape[0]
        return area * counts / (pattern.shape[0] * (pattern.shape[0] - 1))

    def _l_minus_r(patterns: list) -> np.ndarray:
        pooled = sum(m * _k(pattern, area)
                     for pattern, area, m in zip(patterns, areas, sizes)) / float(sum(sizes))
        with np.errstate(divide="ignore", invalid="ignore"):
            return np.sqrt(pooled / np.pi) - r

    sample = _l_minus_r(blocks)

    rng = np.random.default_rng(seed)
    sim_L = np.empty((n_sims, n_r), dtype=float)
    for i in range(n_sims):
        sim_L[i] = _l_minus_r([
            rng.uniform(low=tuple(lo), high=tuple(hi), size=(m, 2))
            for lo, hi, m in zip(lows, highs, sizes)])
    lo_q, hi_q = envelope
    csr_lo = np.quantile(sim_L, lo_q, axis=0)
    csr_hi = np.quantile(sim_L, hi_q, axis=0)

    return RipleyResult(r=r, L_minus_r=sample, csr_lo=csr_lo, csr_hi=csr_hi,
                        n_points=n)


# ─────────────────────────────────────────────────────────────────────────────
# Colony detection
# ─────────────────────────────────────────────────────────────────────────────

METHOD_DBSCAN = "dbscan"
METHOD_SINGLE_LINKAGE = "single_linkage"


def _dbscan(points: np.ndarray, eps: float, min_samples: int) -> np.ndarray:
    """Minimal DBSCAN — labels in [0, n_clusters); -1 for noise. cKDTree-backed."""
    from scipy.spatial import cKDTree
    pts = _as_points(points)
    n = pts.shape[0]
    labels = np.full(n, -1, dtype=int)
    if n == 0:
        return labels
    tree = cKDTree(pts)
    neighbours = tree.query_ball_point(pts, r=eps)
    visited = np.zeros(n, dtype=bool)
    cluster_id = 0
    for i in range(n):
        if visited[i]:
            continue
        visited[i] = True
        nbrs = list(neighbours[i])
        if len(nbrs) < min_samples:
            continue
        labels[i] = cluster_id
        # ``seen`` mirrors ``nbrs`` and is maintained as the frontier grows.
        # It used to be rebuilt with ``set(nbrs)`` inside the loop, once per
        # core point expanded, which walks the whole accumulated frontier every
        # time and makes the expansion quadratic in cluster size. Colony
        # detection runs inline on the GUI thread, so a confluent well froze
        # Review: 4 000 cells took 0.26 s, 8 000 took 1.99 s and 16 000 took
        # 10.69 s, per redraw. The set built here is the same set the rebuild
        # produced — everything appended to ``nbrs`` so far — so the labels are
        # unchanged.
        seen = set(nbrs)
        j = 0
        while j < len(nbrs):
            q = nbrs[j]
            if not visited[q]:
                visited[q] = True
                q_nbrs = neighbours[q]
                if len(q_nbrs) >= min_samples:
                    for x in q_nbrs:
                        if x not in seen:
                            nbrs.append(x)
                            seen.add(x)
            if labels[q] == -1:
                labels[q] = cluster_id
            j += 1
        cluster_id += 1
    return labels


def _single_linkage_cut(points: np.ndarray, eps: float) -> np.ndarray:
    """Single-linkage hierarchical clustering, cut at height ``eps``.

    Every point ends up in a cluster (no noise concept — a singleton is its
    own cluster).
    """
    pts = _as_points(points)
    n = pts.shape[0]
    if n == 0:
        return np.array([], dtype=int)
    if n == 1:
        return np.zeros(1, dtype=int)
    from scipy.cluster.hierarchy import fcluster, linkage
    from scipy.spatial.distance import pdist
    Z = linkage(pdist(pts), method="single")
    labels = fcluster(Z, t=max(float(eps), 1e-9), criterion="distance")
    return (labels.astype(int) - 1)  # 0-indexed


@dataclass
class ColonyLabels:
    """Result of a colony-detection pass."""

    labels: np.ndarray                     # (N,) int; -1 = noise (DBSCAN only)
    method: str
    eps: float
    min_samples: int
    n_colonies: int


def detect_colonies(
    points: np.ndarray,
    *,
    method: str = METHOD_DBSCAN,
    eps: float | None = None,
    eps_mult: float = 3.0,
    min_samples: int = 4,
    fields=None,
) -> ColonyLabels:
    """Cluster centroids in physical space into colonies.

    ``eps`` defaults to ``eps_mult · median(NND)`` — the self-scaling ε that
    adapts to whatever density the dataset happens to have. ``min_samples``
    is ignored by ``METHOD_SINGLE_LINKAGE``.

    With *fields* (see :func:`field_groups`) a colony never spans two fields:
    each field is clustered on its own with the one ε of the frame (from the
    within-field nearest-neighbour distances), and the colony ids run on from
    one field to the next so each is unique in the frame.
    """
    pts = _as_points(points)
    n = pts.shape[0]
    if eps is None or eps <= 0:
        nnd = nearest_neighbour_distance(pts, fields)
        finite = nnd[np.isfinite(nnd)]
        median = float(np.median(finite)) if finite.size else 1.0
        eps = float(eps_mult) * max(median, 1e-9)
    if n == 0:
        return ColonyLabels(labels=np.array([], dtype=int), method=method,
                            eps=float(eps), min_samples=int(min_samples),
                            n_colonies=0)
    groups = field_groups(n, fields)
    if len(groups) > 1:
        labels = np.full(n, -1, dtype=int)
        next_id = 0
        for idx in groups:
            block = detect_colonies(pts[idx], method=method, eps=eps,
                                    min_samples=min_samples).labels
            found = block >= 0
            labels[idx[found]] = block[found] + next_id
            if found.any():
                next_id += int(block.max()) + 1
        unique = {int(v) for v in labels if int(v) >= 0}
        return ColonyLabels(labels=labels, method=method, eps=float(eps),
                            min_samples=int(min_samples), n_colonies=len(unique))
    if method == METHOD_SINGLE_LINKAGE:
        labels = _single_linkage_cut(pts, eps)
    else:
        labels = _dbscan(pts, eps=float(eps), min_samples=int(min_samples))
    unique = {int(v) for v in labels if int(v) >= 0}
    return ColonyLabels(labels=labels, method=method, eps=float(eps),
                        min_samples=int(min_samples), n_colonies=len(unique))


# ─────────────────────────────────────────────────────────────────────────────
# Colony aggregates
# ─────────────────────────────────────────────────────────────────────────────


@dataclass
class ColonyStats:
    """Per-colony aggregates.

    Every array is parallel: element ``i`` describes colony ``ids[i]``.
    """

    ids: np.ndarray                # (K,) int
    size: np.ndarray               # (K,) int — cell count
    hull_area: np.ndarray          # (K,) float — pixels²; NaN where the colony has no hull
    packing_density: np.ndarray    # (K,) float — cells / hull_area (NaN for tiny)
    eccentricity: np.ndarray       # (K,) float — √(1 - λ_min/λ_max) of covariance
    orientation: np.ndarray        # (K,) float — angle of dominant eigenvector (rad)
    centroid: np.ndarray           # (K, 2) float — mean of member points


def _hull_area(points: np.ndarray) -> float:
    """The convex hull's area, or ``NaN`` for a colony that has no hull: one of
    fewer than three cells, or of collinear ones. Not ``0.0`` — an area of zero
    is a measurement, and under single linkage most colonies are one or two
    cells, so their zeros were the median of the frame's hull areas."""
    if points.shape[0] < 3:
        return float("nan")
    try:
        from scipy.spatial import ConvexHull
    except ImportError:  # pragma: no cover
        return float("nan")
    try:
        area = float(ConvexHull(points).volume)  # ``volume`` = 2-D area
    except Exception:  # pragma: no cover — degenerate (collinear)
        return float("nan")
    return area if area > 0 else float("nan")


def _cov_shape(points: np.ndarray) -> tuple[float, float]:
    """Return ``(eccentricity, orientation_rad)`` of the point covariance ellipse."""
    if points.shape[0] < 2:
        return 0.0, 0.0
    c = points - points.mean(axis=0)
    cov = np.cov(c, rowvar=False)
    if not np.all(np.isfinite(cov)):
        return 0.0, 0.0
    vals, vecs = np.linalg.eigh(cov)
    lam_min = float(vals[0])
    lam_max = float(vals[1])
    if lam_max <= 0:
        return 0.0, 0.0
    ecc = float(np.sqrt(max(0.0, 1.0 - lam_min / lam_max)))
    v = vecs[:, 1]
    return ecc, float(np.arctan2(v[1], v[0]))


def colony_stats(points: np.ndarray, labels: np.ndarray) -> ColonyStats:
    """Aggregate per-colony statistics from centroids + colony assignment.

    Hull area, packing density, eccentricity and orientation are planar: a convex hull of 3-D points measures a
    volume, and these are named and reported as areas. Computed on the X and Y columns of ``(N, 3)`` points
    (the colony's membership may come from a 3-D detection; its footprint is its projection)."""
    pts = _planar(points)
    labels = np.asarray(labels, dtype=int)
    ids = np.array(sorted({int(v) for v in labels if int(v) >= 0}), dtype=int)
    if ids.size == 0:
        return ColonyStats(
            ids=ids,
            size=np.array([], dtype=int),
            hull_area=np.array([], dtype=float),
            packing_density=np.array([], dtype=float),
            eccentricity=np.array([], dtype=float),
            orientation=np.array([], dtype=float),
            centroid=np.empty((0, 2), dtype=float),
        )
    size = np.zeros(ids.size, dtype=int)
    hull = np.full(ids.size, np.nan, dtype=float)
    density = np.full(ids.size, np.nan, dtype=float)
    ecc = np.zeros(ids.size, dtype=float)
    orient = np.zeros(ids.size, dtype=float)
    centroid = np.zeros((ids.size, 2), dtype=float)
    for i, cid in enumerate(ids):
        mask = labels == int(cid)
        block = pts[mask]
        size[i] = int(mask.sum())
        centroid[i] = block.mean(axis=0)
        area = _hull_area(block)
        hull[i] = area
        if np.isfinite(area):
            density[i] = size[i] / area
        ecc[i], orient[i] = _cov_shape(block)
    return ColonyStats(ids=ids, size=size, hull_area=hull,
                       packing_density=density, eccentricity=ecc,
                       orientation=orient, centroid=centroid)


# ─────────────────────────────────────────────────────────────────────────────
# Intra-colony geometry
# ─────────────────────────────────────────────────────────────────────────────


@dataclass
class IntraColonyGeometry:
    """Per-cell intra-colony geometry.

    Every array is length N (parallel with the input *points*). Cells whose
    label is ``-1`` (noise) get ``NaN`` everywhere.
    """

    d_centroid: np.ndarray         # (N,) distance from cell to its colony centroid
    d_edge: np.ndarray             # (N,) distance to hull edge (positive = interior)
    r_over_R: np.ndarray           # (N,) normalized radial position [0, 1]
    is_boundary: np.ndarray        # (N,) bool — d_edge below boundary_pct percentile


def _point_to_segment_distance(px, py, ax, ay, bx, by) -> np.ndarray:
    """Distance from a batch of points to the segment (A, B). Vectorised."""
    apx, apy = px - ax, py - ay
    abx, aby = bx - ax, by - ay
    ab2 = abx * abx + aby * aby
    if ab2 <= 0:
        return np.hypot(apx, apy)
    t = np.clip((apx * abx + apy * aby) / ab2, 0.0, 1.0)
    dx = apx - t * abx
    dy = apy - t * aby
    return np.hypot(dx, dy)


def _distance_to_hull_edge(points: np.ndarray) -> np.ndarray:
    """Minimum distance from each point to the convex-hull boundary.

    Positive for interior points; 0 on the boundary. Points outside the hull
    would give a negative value in a signed formulation, but since the hull
    is built from the same points there are no external points here.
    """
    if points.shape[0] < 3:
        return np.zeros(points.shape[0], dtype=float)
    try:
        from scipy.spatial import ConvexHull
    except ImportError:  # pragma: no cover
        return np.zeros(points.shape[0], dtype=float)
    try:
        hull = ConvexHull(points)
    except Exception:  # pragma: no cover
        return np.zeros(points.shape[0], dtype=float)
    verts = points[hull.vertices]
    n_pts = points.shape[0]
    out = np.full(n_pts, np.inf, dtype=float)
    for a, b in zip(verts, np.roll(verts, -1, axis=0)):
        d = _point_to_segment_distance(
            points[:, 0], points[:, 1], a[0], a[1], b[0], b[1])
        out = np.minimum(out, d)
    return out


def intra_colony_geometry(
    points: np.ndarray,
    labels: np.ndarray,
    *,
    boundary_pct: float = 20.0,
) -> IntraColonyGeometry:
    """Per-cell distance-to-centroid / distance-to-edge / normalized radius.

    Boundary cells are the bottom ``boundary_pct``% of ``d_edge`` inside each
    colony (per-colony percentile, so an edge is edge regardless of colony
    size).

    Planar by definition (distance to a hull edge, a radius normalised to the colony's outermost cell in the
    plane): computed on the X and Y columns of ``(N, 3)`` points, for the reason :func:`colony_stats` gives.
    """
    pts = _planar(points)
    labels = np.asarray(labels, dtype=int)
    n = pts.shape[0]
    d_cent = np.full(n, np.nan, dtype=float)
    d_edge = np.full(n, np.nan, dtype=float)
    r_norm = np.full(n, np.nan, dtype=float)
    is_bnd = np.zeros(n, dtype=bool)
    if n == 0:
        return IntraColonyGeometry(d_centroid=d_cent, d_edge=d_edge,
                                    r_over_R=r_norm, is_boundary=is_bnd)
    for cid in {int(v) for v in labels if int(v) >= 0}:
        idx = np.flatnonzero(labels == cid)
        block = pts[idx]
        centre = block.mean(axis=0)
        dc = np.linalg.norm(block - centre, axis=1)
        d_cent[idx] = dc
        R = float(dc.max()) if dc.size else 0.0
        r_norm[idx] = (dc / R) if R > 0 else 0.0
        d_edge[idx] = _distance_to_hull_edge(block)
        thresh = float(np.percentile(d_edge[idx], boundary_pct)) \
            if idx.size else 0.0
        is_bnd[idx] = d_edge[idx] <= thresh
    return IntraColonyGeometry(d_centroid=d_cent, d_edge=d_edge,
                                r_over_R=r_norm, is_boundary=is_bnd)


# ─────────────────────────────────────────────────────────────────────────────
# Radial metric profile
# ─────────────────────────────────────────────────────────────────────────────


@dataclass
class VarianceDecomposition:
    """One-way ANOVA decomposition of a per-cell metric by colony label.

    ``sigma2_between`` is the variance among per-colony means (weighted by
    colony size), ``sigma2_within`` is the pooled within-colony variance,
    and ``sigma2_total`` = between + within by construction (population
    variance decomposition — no Bessel correction on the totals).

    ``icc`` is the intraclass correlation ICC(1), from the one-way ANOVA mean
    squares: ``(MSB - MSW) / (MSB + (n0 - 1) * MSW)``, with ``n0`` the
    unbalanced design's effective colony size. 1.0 means every colony is
    perfectly homogeneous; about 0 means colony identity carries no information
    about the signal, and it can be slightly negative by chance. It is **not**
    ``sigma2_between / sigma2_total``: that ratio (eta squared) is fixed by the
    colony sizes on pure noise — it equals ``(K - 1) / (N - 1)`` in
    expectation, 0.8 when colonies average 1.3 cells — so it reported a strong
    colony effect wherever the colonies were small. ``nan`` when it is not
    defined: fewer than two colonies, or no colony with two cells.
    Noise-labelled cells (``-1``) are dropped.
    """

    sigma2_between: float
    sigma2_within: float
    sigma2_total: float
    icc: float
    n_colonies: int
    n_cells: int


def _icc1(ss_between: float, ss_within: float, sizes: list[int]) -> float:
    """ICC(1) from one-way ANOVA sums of squares over colonies of *sizes* cells; ``nan`` when undefined."""
    k, n = len(sizes), int(sum(sizes))
    if k < 2 or n <= k:
        return float("nan")                    # no between, or no within, degrees of freedom
    msb, msw = ss_between / (k - 1), ss_within / (n - k)
    n0 = (n - sum(size * size for size in sizes) / n) / (k - 1)
    denominator = msb + (n0 - 1.0) * msw
    if denominator <= 0.0:
        return float("nan")                    # every cell identical: nothing to apportion
    return float((msb - msw) / denominator)


def variance_decomposition(
    metric: np.ndarray,
    labels: np.ndarray,
) -> VarianceDecomposition:
    """Split ``var(metric)`` into inter-colony and intra-colony components.

    ``labels`` is the per-cell colony assignment (``-1`` = noise). Cells with
    non-finite metric or noise labels are excluded. Colonies with a single
    cell contribute to the between-mean but not to the within-variance.
    """
    m = np.asarray(metric, dtype=float)
    l = np.asarray(labels, dtype=int)
    if m.shape != l.shape:
        raise ValueError("metric and labels must have the same shape")
    keep = np.isfinite(m) & (l >= 0)
    m = m[keep]
    l = l[keep]
    if m.size == 0:
        return VarianceDecomposition(0.0, 0.0, 0.0, 0.0, 0, 0)
    grand_mean = float(m.mean())
    ids = np.unique(l)
    ss_between = 0.0
    ss_within = 0.0
    for cid in ids:
        block = m[l == int(cid)]
        n = block.size
        colony_mean = float(block.mean())
        ss_between += n * (colony_mean - grand_mean) ** 2
        ss_within += float(((block - colony_mean) ** 2).sum())
    n_total = int(m.size)
    sigma2_between = ss_between / n_total
    sigma2_within = ss_within / n_total
    sigma2_total = float(m.var())  # population variance = between + within
    icc = _icc1(ss_between, ss_within, [int((l == int(cid)).sum()) for cid in ids])
    return VarianceDecomposition(
        sigma2_between=sigma2_between,
        sigma2_within=sigma2_within,
        sigma2_total=sigma2_total,
        icc=float(icc),
        n_colonies=int(ids.size),
        n_cells=n_total,
    )


@dataclass
class RadialProfile:
    """Metric aggregated by normalized radial position (r/R)."""

    bin_centres: np.ndarray        # (B,) mid-point of each r/R bin
    mean: np.ndarray               # (B,) metric mean per bin
    sem: np.ndarray                # (B,) standard error per bin
    n_per_bin: np.ndarray          # (B,) cell count per bin


def radial_profile(
    r_over_R: np.ndarray,
    metric: np.ndarray,
    *,
    n_bins: int = 10,
) -> RadialProfile:
    """Bin *metric* by *r_over_R* and return per-bin mean ± SEM.

    Bins span ``[0, 1]`` inclusive; NaN cells are dropped. *r_over_R* is
    :func:`intra_colony_geometry`'s, which is planar, so this profile is a profile
    in X and Y whatever the dimension of the points the colonies were found in.
    """
    r = np.asarray(r_over_R, dtype=float)
    m = np.asarray(metric, dtype=float)
    if r.shape != m.shape:
        raise ValueError("r_over_R and metric must have the same shape")
    mask = np.isfinite(r) & np.isfinite(m)
    r = r[mask]
    m = m[mask]
    edges = np.linspace(0.0, 1.0, n_bins + 1)
    centres = 0.5 * (edges[:-1] + edges[1:])
    means = np.full(n_bins, np.nan, dtype=float)
    sems = np.full(n_bins, np.nan, dtype=float)
    counts = np.zeros(n_bins, dtype=int)
    if r.size == 0:
        return RadialProfile(bin_centres=centres, mean=means, sem=sems,
                             n_per_bin=counts)
    which = np.clip(np.digitize(r, edges) - 1, 0, n_bins - 1)
    for b in range(n_bins):
        block = m[which == b]
        counts[b] = block.size
        if block.size:
            means[b] = float(np.mean(block))
            if block.size > 1:
                sems[b] = float(np.std(block, ddof=1) / np.sqrt(block.size))
            # A single-cell bin is left at NaN, like an empty one. One value has
            # no spread; that is not the same fact as several values agreeing
            # exactly, and 0.0 is how the two became indistinguishable — the
            # misleading case being the one drawn as data, with a mean and no
            # error band, beside bins whose bands were measured.
    return RadialProfile(bin_centres=centres, mean=means, sem=sems,
                          n_per_bin=counts)


# ─────────────────────────────────────────────────────────────────────────────
# Frame-level summary (one scalar-per-summary per (well, timepoint))
# ─────────────────────────────────────────────────────────────────────────────


@dataclass
class FrameSummary:
    """One-scalar-per-metric summary of a single (well, timepoint) frame.

    Every field is a plain ``float`` (``nan`` when the frame lacks enough
    cells for that summary — e.g. ``nnd_median`` is ``nan`` for ``n_cells < 2``,
    ``icc`` is ``nan`` when no metric was supplied or colonies collapsed to
    noise). The Summary-panel viz stacks these into a per-(well, timepoint)
    matrix and the CSV export writes one row per frame.
    """

    n_cells: int
    n_colonies: int
    #: Colonies the two hull medians below are over: those of three or more
    #: cells that are not collinear. The rest have no hull and are left out.
    n_colonies_with_hull: int
    nnd_median: float
    knn5_mean_median: float
    local_density_median: float
    colony_size_mean: float
    hull_area_median: float
    packing_density_median: float
    icc: float


def _finite_median(arr: np.ndarray) -> float:
    finite = arr[np.isfinite(arr)] if arr is not None else np.array([])
    if finite.size == 0:
        return float("nan")
    return float(np.median(finite))


def summarise_frame(
    points: np.ndarray,
    metric: np.ndarray | None = None,
    *,
    colony_method: str = METHOD_DBSCAN,
    eps_mult: float = 3.0,
    min_samples: int = 4,
    knn_k: int = 5,
    fields=None,
) -> FrameSummary:
    """Compute the per-frame scalar summaries of a single (well, timepoint).

    Runs the same colony detection the tab uses at Colony / Intra-colony
    level, so the Summary-panel matrix agrees with what the user sees when
    they scrub through the well/timepoint pickers. *fields* names each cell's
    field of view when the positions are per-field (see
    :func:`field_groups`); every neighbour statistic and the colony detection
    then stay inside a field. With ``(N, 3)`` points the neighbour statistics,
    the local density (per volume) and the colony detection are 3-D; the colony
    hull area and packing density are measured in X and Y (:func:`colony_stats`).
    """
    pts = _as_points(points) if points is not None and len(points) else np.empty((0, 2))
    n_cells = int(pts.shape[0])
    if n_cells == 0:
        return FrameSummary(
            n_cells=0, n_colonies=0, n_colonies_with_hull=0,
            nnd_median=float("nan"), knn5_mean_median=float("nan"),
            local_density_median=float("nan"), colony_size_mean=float("nan"),
            hull_area_median=float("nan"), packing_density_median=float("nan"),
            icc=float("nan"),
        )

    nnd = nearest_neighbour_distance(pts, fields)
    knn = knn_mean_distance(pts, k=knn_k, fields=fields)
    dens = local_density(pts, k=knn_k, fields=fields)

    colonies = detect_colonies(
        pts, method=colony_method, eps_mult=eps_mult, min_samples=min_samples,
        fields=fields,
    )
    n_colonies = colonies.n_colonies
    n_with_hull = 0
    if n_colonies:
        stats = colony_stats(pts, colonies.labels)
        n_with_hull = int(np.isfinite(stats.hull_area).sum())
        colony_size_mean = float(np.mean(stats.size)) if stats.size.size else float("nan")
        hull_area_median = _finite_median(stats.hull_area)
        packing_density_median = _finite_median(stats.packing_density)
    else:
        colony_size_mean = float("nan")
        hull_area_median = float("nan")
        packing_density_median = float("nan")

    if metric is not None and n_colonies:
        metric_arr = np.asarray(metric, dtype=float)
        if metric_arr.shape == (n_cells,):
            decomp = variance_decomposition(metric_arr, colonies.labels)
            icc = float(decomp.icc) if decomp.n_cells > 0 else float("nan")
        else:
            icc = float("nan")
    else:
        icc = float("nan")

    return FrameSummary(
        n_cells=n_cells,
        n_colonies=n_colonies,
        n_colonies_with_hull=n_with_hull,
        nnd_median=_finite_median(nnd),
        knn5_mean_median=_finite_median(knn),
        local_density_median=_finite_median(dens),
        colony_size_mean=colony_size_mean,
        hull_area_median=hull_area_median,
        packing_density_median=packing_density_median,
        icc=icc,
    )


#: Ordered display list of the Summary-panel's selectable summary metrics.
#: Keys match ``FrameSummary`` field names; values are ``(label, units)``. Lengths are written in ``px``, which a
#: caller replaces with the positions' own unit; a unit that changes with the points' dimension is :func:`summary_units`'s.
SUMMARY_METRICS: tuple[tuple[str, str, str], ...] = (
    ("n_cells",                 "Cell count",              ""),
    ("n_colonies",              "Colony count",            ""),
    ("n_colonies_with_hull",    "Colonies with a hull",    ""),
    ("nnd_median",              "Median NND",              "px"),
    ("knn5_mean_median",        "Median k-NN mean (k=5)",   "px"),
    ("local_density_median",    "Median local density",     "cells/px²"),
    ("colony_size_mean",        "Mean colony size",         "cells"),
    ("hull_area_median",        "Median hull area",         "px²"),
    ("packing_density_median",  "Median packing density",   "cells/px²"),
    ("icc",                     "ICC (metric)",             ""),
)


#: The units that are not the catalogue's when the points are ``(N, 3)``: the local density is per volume. Hull area
#: and packing density stay per area in 3-D (they are measured in X and Y), so they are not here.
_UNITS_IN_3D = {"local_density_median": "cells/px³"}


def summary_units(key: str, units: str, dims: int = 2) -> str:
    """The catalogue's *units* for summary field *key*, as they read for points of *dims* columns (2 or 3)."""
    return _UNITS_IN_3D.get(key, units) if dims == 3 else units


__all__ = [
    "METHOD_DBSCAN",
    "METHOD_SINGLE_LINKAGE",
    "RipleyResult",
    "ColonyLabels",
    "ColonyStats",
    "IntraColonyGeometry",
    "RadialProfile",
    "VarianceDecomposition",
    "FrameSummary",
    "SUMMARY_METRICS",
    "field_groups",
    "nearest_neighbour_distance",
    "knn_mean_distance",
    "local_density",
    "ripley_l",
    "detect_colonies",
    "colony_stats",
    "intra_colony_geometry",
    "radial_profile",
    "variance_decomposition",
    "summarise_frame",
    "summary_units",
]
