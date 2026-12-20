"""Spatial's ``Distances`` choice: whether a whole-volume dataset's cells are placed in space (X, Y, Z in µm) or in
their field's plane (X, Y in pixels), and what the page may say about it.

Qt-free. The one reader of "is this dataset a volume run, and is it calibrated" for the Spatial page: the control's
visibility and its disabled reason (``controls``), the collector's positions (``collect``) and the controller's
payloads all ask :func:`dataset_distances`, so the three cannot disagree.

* A **volume dataset** is one whose ``pipeline_info.json`` ``z`` block says ``handling == "volume"``. Any other
  dataset is not offered the choice and is analysed exactly as before (positions in pixels or, for a nanowell run,
  µm in the well frame).
* **3-D needs a scale in every axis**: the Z step and the XY pixel size. The Z step is micrometres per original plane
  index, :func:`util.acquisition_record.um_per_plane_index` of the record (its acquired step always wins, so a stack a
  converter cut to planes that are not evenly spaced, such as planes 1, 2 and 5, is still placed in micrometres: the
  cell table's ``centroid_z_um`` is that times the plane index) with the ``z`` block's ``z_step_um`` as the typed step
  it falls back to when the record states none, the same function the cell table and the tracking record use. The pixel size is the acquisition record's, per axis, unless the run
  was told a pixel size that contradicts the record's X (:func:`util.acquisition_record.scales_differ`): the run's
  volumes were built with the entered one, so it stands for both axes. Without both scales the choice is disabled with
  the reason and the page is analysed in 2-D; nothing is ever computed from a Z in µm beside an X in pixels. A well
  with no Z positions of its own (an earlier version measured it at page 0) is named, never reported as having no
  cells (:data:`NO_Z_POSITIONS`).
"""

from __future__ import annotations

from dataclasses import dataclass

# the sentences and the rule that picks them are shared with the tracking step, which records them for a well
from util.distances_3d_reason import NO_PIXEL_SIZE, NO_SCALE, NO_Z_STEP, reason_3d  # noqa: F401

DISTANCES_2D = "2d"
DISTANCES_3D = "3d"
DISTANCES = (DISTANCES_2D, DISTANCES_3D)

#: A well whose table has no ``centroid_z_um`` (an earlier version measured it at page 0) while the dataset is in 3-D.
NO_Z_POSITIONS = "This well has no Z positions; set Distances to 2-D to analyse it."

#: What the page says of the planar statistics when distances are 3-D, and why.
PLANAR_SENTENCE = "Ripley, colony area and the radial profile are measured in X and Y."


@dataclass(frozen=True)
class Calibration:
    """Micrometres per pixel along X and along Y: what scales a field's centroid columns into the same unit as
    ``centroid_z_um``."""

    x_um: float
    y_um: float


@dataclass(frozen=True)
class DatasetDistances:
    """What the open dataset allows of the ``Distances`` choice.

    *offered*: a whole-volume dataset, so the choice is shown. *reason*: why 3-D cannot be used (``None`` when it
    can); only meaningful when *offered*. *calibration*: the pixel size, ``None`` when unknown."""

    offered: bool
    reason: str | None
    calibration: Calibration | None

    @property
    def available(self) -> bool:
        return self.offered and self.reason is None


NOT_A_VOLUME = DatasetDistances(False, None, None)


def _positive(value) -> float | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0:
        return float(value)
    return None


def dataset_distances(ctx) -> DatasetDistances:
    """The open dataset's :class:`DatasetDistances`: read from ``ctx.state.dataset.pipeline_info`` (the ``z`` block)
    and the dataset folder's acquisition record, nothing else."""
    dataset = ctx.state.dataset
    block = (getattr(dataset, "pipeline_info", None) or {}).get("z")
    if not isinstance(block, dict) or block.get("handling") != "volume":
        return NOT_A_VOLUME
    from review.domain.acquisition_time import read_acquisition_record
    from util.acquisition_record import dataset_pixel_size_um, recorded_pixel_size_um, scales_differ, um_per_plane_index

    data_dir = getattr(dataset, "data_dir", None)
    record = read_acquisition_record(data_dir)[0] if data_dir is not None else None
    recorded = {**dataset_pixel_size_um(record), "x": recorded_pixel_size_um(record)}
    stated = _positive(block.get("pixel_size_um"))
    if stated is not None and scales_differ(stated, recorded["x"]):
        x_um = y_um = stated           # entered, contradicting the record: the one the run's volumes were built with
    else:
        x_um, y_um = recorded["x"] or stated, recorded["y"] or stated
    no_step = um_per_plane_index(record, _positive(block.get("z_step_um"))) is None
    no_pixel = x_um is None or y_um is None
    calibration = None if no_pixel else Calibration(x_um, y_um)
    return DatasetDistances(True, reason_3d(no_step=no_step, no_pixel=no_pixel), calibration)


def effective_mode(found: DatasetDistances, chosen: str) -> str | None:
    """The mode a computation runs in: ``None`` for a dataset that is not a volume run (no mode is stated), else the
    *chosen* one, which falls back to 2-D where 3-D is unavailable."""
    if not found.offered:
        return None
    return DISTANCES_3D if chosen == DISTANCES_3D and found.available else DISTANCES_2D


def calibration_in_force(found: DatasetDistances, chosen: str) -> Calibration | None:
    """The scale the collector places cells with: set exactly when the computation is 3-D."""
    return found.calibration if effective_mode(found, chosen) == DISTANCES_3D else None


def note(mode: str | None) -> str:
    """The sentence the page states for the mode in force; ``""`` for a dataset with no mode (not a volume run)."""
    if mode == DISTANCES_3D:
        return f"3-D distances, µm. {PLANAR_SENTENCE}"
    if mode == DISTANCES_2D:
        return "2-D distances, px."
    return ""
