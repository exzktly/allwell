"""Spatial's ``Distances`` choice: whether a whole-volume dataset's cells are placed in space (X, Y, Z in µm) or in
their field's plane (X, Y in pixels), and what the page may say about it.

Qt-free. The one reader of "is this dataset a volume run, and is it calibrated" for the Spatial page: the control's
visibility and its disabled reason (``controls``), the collector's positions (``collect``) and the controller's
payloads all ask :func:`dataset_distances`, so the three cannot disagree.

* A **volume dataset** is one whose ``pipeline_info.json`` ``z`` block says ``handling == "volume"``. Any other
  dataset is not offered the choice and is analysed exactly as before (positions in pixels or, for a nanowell run,
  µm in the well frame).
* **3-D needs a scale in every axis**: the Z step (the run's ``z`` block, the one its ``centroid_z_um`` column was
  written with) and the XY pixel size (the acquisition record's, per axis, else the one the run stated in its ``z``
  block). Without both the choice is disabled with the reason and the page is analysed in 2-D; nothing is ever
  computed from a Z in µm beside an X in pixels.
"""

from __future__ import annotations

from dataclasses import dataclass

DISTANCES_2D = "2d"
DISTANCES_3D = "3d"
DISTANCES = (DISTANCES_2D, DISTANCES_3D)

NO_Z_STEP = "3-D distances need the Z step, which is not recorded."
NO_PIXEL_SIZE = "3-D distances need the pixel size, which is not recorded."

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
    from util.acquisition_record import dataset_pixel_size_um

    data_dir = getattr(dataset, "data_dir", None)
    record = read_acquisition_record(data_dir)[0] if data_dir is not None else None
    recorded = dataset_pixel_size_um(record)
    stated = _positive(block.get("pixel_size_um"))
    x_um, y_um = recorded["x"] or stated, recorded["y"] or stated
    reasons = []
    if _positive(block.get("z_step_um")) is None:
        reasons.append(NO_Z_STEP)
    if x_um is None or y_um is None:
        reasons.append(NO_PIXEL_SIZE)
    calibration = None if x_um is None or y_um is None else Calibration(x_um, y_um)
    return DatasetDistances(True, " ".join(reasons) or None, calibration)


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
