"""The connected bright *region* each nucleus sits in, and its area (Qt-free).

``qc_region_area`` is what lets the post-run QC gate reject debris that a segmenter shattered into many small labels: per-cell
size cannot (each fragment is small), but every fragment of a blob shares one large connected region. The region is the
Otsu-bright foreground **unioned with the cells' own pixels**, morphologically closed so densely packed fragments re-merge,
and a cell's region is the component that holds most of its pixels.

:func:`compute_region_areas` does that for a 2-D label image. A whole-volume run reads the maximum projection of the
corrected nuclear stack instead, anchored by the union of the cells' footprints (:func:`region_components` with that anchor)
and assigns each cell by its own footprint (:func:`dominant_component_areas`); ``pipeline.zstack_quantify`` does that, so the
bright-foreground rule, the closing and the majority assignment are written once, here.
"""

from __future__ import annotations

import numpy as np

from util.aw_safe import swallowed


def region_components(image: np.ndarray, anchor: np.ndarray, *, close_radius: int = 2) -> tuple[np.ndarray, np.ndarray]:
    """``(components, areas)`` of the bright regions of 2-D *image*: its Otsu-bright foreground unioned with the boolean
    *anchor* (the cells' pixels), closed by a disk of *close_radius*, the anchor unioned in again (closing can erode its
    pixels at the image border, and every cell must anchor a component at least its own size), and labelled.
    ``areas[c]`` is the pixel count of component ``c`` (``areas[0]`` is the background)."""
    from skimage.measure import label as _cc_label

    img = np.asarray(image, dtype=np.float32)
    fg = np.asarray(anchor, dtype=bool)
    finite = img[np.isfinite(img)]
    if finite.size and float(finite.max()) > float(finite.min()):
        try:
            from skimage.filters import threshold_otsu
            fg = fg | (img > float(threshold_otsu(finite)))
        except Exception:
            swallowed()  # was: pass (silent except)
    if close_radius and close_radius > 0:
        try:
            from scipy.ndimage import binary_closing as _binary_closing
            from skimage.morphology import disk
            fg = _binary_closing(fg, structure=disk(int(close_radius)))
        except Exception:
            swallowed()  # was: pass (silent except)
    fg = np.asarray(fg, dtype=bool) | np.asarray(anchor, dtype=bool)
    comp = _cc_label(fg)
    return comp, np.bincount(comp.ravel())


def dominant_component_areas(cell_ids: np.ndarray, components: np.ndarray, areas: np.ndarray) -> dict[int, float]:
    """``{cell id: area of the component holding most of its pixels}`` from one entry per labelled pixel: *cell_ids* and the
    *components* those pixels lie in. A cell none of whose pixels is in a component is absent (never ``0.0``); a tie goes to
    the component with the smaller number."""
    out: dict[int, float] = {}
    if len(cell_ids) == 0:
        return out
    ncomp = int(areas.size)
    keyed = np.asarray(cell_ids).astype(np.int64) * ncomp + np.asarray(components).astype(np.int64)
    ukey, ucount = np.unique(keyed, return_counts=True)
    best_count: dict[int, int] = {}
    for k, cnt in zip(ukey.tolist(), ucount.tolist()):
        l, c = divmod(k, ncomp)
        if c == 0:
            continue
        if cnt > best_count.get(l, 0):
            best_count[l] = cnt
            out[int(l)] = float(areas[c])
    return out


def compute_region_areas(
    image: np.ndarray,
    labels: np.ndarray,
    *,
    close_radius: int = 2,
) -> dict[int, float]:
    """Per-label area (px) of the connected bright *region* each nucleus sits in.

    StarDist mis-segments a bright debris blob into many small star-convex
    labels, so per-cell size can't reject it (each fragment is small). This
    reconstructs the image-level region the fragments belong to: the Otsu-bright
    foreground **unioned with the label mask**, morphologically closed so the
    densely-packed fragments (or a solid bright blob) re-merge into one connected
    component. A normal isolated nucleus sits in a small component (≈ its own
    size); every fragment of a debris blob shares the same *large* component.

    Returns ``{label_id: region_area_px}`` so a post-run "max region area" gate
    rejects the whole blob at once. Pure numpy / skimage — unit-tested without
    the app. An area that could not be computed is ``NaN``, never ``0.0``: every
    label's when the image is unusable (empty, or not the labels' shape). The
    gate keeps a ``NaN`` cell.
    """
    lab = np.asarray(labels)
    ids = np.unique(lab)
    ids = ids[ids != 0]
    out: dict[int, float] = {int(n): float("nan") for n in ids}
    if not out:
        return out
    img = np.asarray(image, dtype=np.float32)
    if img.shape != lab.shape or img.size == 0:
        return out
    comp, comp_area = region_components(img, lab > 0, close_radius=close_radius)
    sel = lab > 0
    out.update(dominant_component_areas(lab[sel], comp[sel], comp_area))
    return out
