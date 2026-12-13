"""Load the frames of one field group the way the run's Z handling says (Qt-free).

:func:`pipeline.io.load_2d_reduced` reduces one member. A field group is several
members of one field, and three rules span them, so they live here and not in
the orchestrator:

* **Best focus is chosen once, on the segmentation channel, and every other
  channel follows it.** A plane picked per channel would put the nucleus mask and
  the readout on different planes of the same cell.
* **A phase or brightfield channel takes its own best-focus plane** under
  ``max``, ``mean`` and ``best_focus`` (a projection of brightfield is not an
  image anyone reads), and the named plane under ``plane``. The plane it took is
  recorded, so a reader of ``--phase_output reference`` can take the same one.
* **Saturation is read per plane, before the reduction**, except under ``max``, where it is the projection's own
  (see :class:`pipeline.io.ReducedFrame`).

With no handling asked every frame is page 0, exactly as the pipeline always read it.
"""

from __future__ import annotations

from pipeline import field_quality as _field_quality
from pathlib import Path

from pipeline.io import PlaneRequestError, ReducedFrame, load_2d_reduced
from pipeline.output_images import is_phase_token


class GroupLoader:
    """Loads one field group's members under a ``ZSpec`` and remembers what was chosen on the way."""

    def __init__(self, z_spec=None, phase_token: str = "") -> None:
        self.z_spec = z_spec
        self.phase_token = phase_token
        self.handling = getattr(z_spec, "handling", None)
        self.focus_index: int | None = None
        self.planes_total: int | None = None
        self.phase_plane_index: int | None = None
        self.segmentation_name = ""
        #: The acquisition index of each page of the segmentation member, ``None`` when it holds every plane.
        self.kept: tuple[int, ...] | None = None

    def load(self, source, token: str = "", *, segmentation: bool = False) -> ReducedFrame:
        """One member of the group. The segmentation channel is loaded first: under ``best_focus`` it sets the plane."""
        phase = is_phase_token(token, self.phase_token)
        frame = load_2d_reduced(source, self.z_spec, phase=phase,
                                focus_index=None if segmentation else self.focus_index)
        if self.handling is None:
            return frame
        member = Path(str(getattr(source, "name", source))).name
        if segmentation:
            self.segmentation_name = member
            self.planes_total = frame.planes_total
            self.kept = frame.kept
            if self.handling == "best_focus":
                self.focus_index = frame.plane_index
        elif (self.handling == "best_focus" and not phase and self.planes_total == 1
              and frame.planes_total > 1):
            raise PlaneRequestError(
                f"The best-focus plane is chosen on the segmentation channel, which has one plane "
                f"({self.segmentation_name}); {member} has {frame.planes_total}.")
        if phase:
            self.phase_plane_index = frame.plane_index if frame.plane_index is not None else 0
        return frame

    def acquisition(self, nuclear: ReducedFrame) -> dict:
        """The pre-correction acquisition metrics of the group, read off the segmentation channel."""
        sat = None if self.handling is None else nuclear.sat_frac_planes
        if sat is None:       # no handling, or a member with no planes to read apart (a colour image)
            sat = _field_quality.saturated_fraction(nuclear.image, dtype_max=nuclear.ceiling)
        return {"sat_frac": sat, "dyn_range": _field_quality.dynamic_range(nuclear.image)}

    def spec(self):
        """The run's ``ZSpec`` as it applies to the segmentation member (its own kept planes), for the end-plane flag."""
        return self.z_spec if self.z_spec is None or self.kept is None else self.z_spec.with_kept(self.kept)

    def planes_record(self) -> dict:
        """Which planes the group was measured on (empty with no handling); complete once every channel is loaded."""
        if self.handling is None:
            return {}
        record: dict = {"z_planes": self.planes_total}
        if self.focus_index is not None:
            record["best_focus_plane_index"] = self.focus_index
        if self.phase_plane_index is not None:
            record["phase_plane_index"] = self.phase_plane_index
        return record
