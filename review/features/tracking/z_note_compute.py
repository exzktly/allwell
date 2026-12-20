"""What image of a stack Tracking's frames are, in the words the other Review viewers use (no widget, no pixel read).

**A run that measured one image per field** (``max``, ``mean``, ``plane``, ``best_focus``): Tracking has no Z control. The
track, its outlines and its masks belong to the image the run measured, so every frame it draws is that image
(``TRACKING_Z``, whose view is ``ZView.MEASURED``, passed by the film loader and the editor's reader). :func:`measured_z_note`
is :func:`review.data.frame_load.field_chip` for that view, the call the Z bar's chip is made by, so a dataset cut by a Subset
or a stride reads against the planes acquired (``plane 7 of 11``, not ``plane 3 of 5``) and a stack dataset from before Z
handling reads ``As measured · plane 1 of N``.

**A whole-volume run** has no single measured image: a cell is one object through its planes. The film and the editor then
follow the app's one Z view (``ctx.state.image_view.z_view``, the view Segmentation's bar and Tracking's bars share), which
opens on a plane, the middle measured plane (:func:`review.data.volume_mask.open_on_plane`). :func:`track_z` resolves it once,
on the GUI thread, into a :class:`TrackZ` a worker then reads with: the acquisition plane a plane view names, or the projection
(maximum or mean) a projection view names. A plane is the measured data (solid outlines, editable); a projection is look-only
(footprints dashed, the mask tools disabled, §6.14).
"""

from __future__ import annotations

import weakref
from collections.abc import Callable
from dataclasses import dataclass

import shiboken6

from review.data.frame_load import dataset_depth, field_chip
from review.data.volume_mask import is_volume, open_on_plane, shown_plane
from review.domain.z_view import ZRead, ZView

#: The sentence the mask tools are disabled with in a projection of a volume (§6.13): a projection has no mask of its own.
PROJECTION_EDIT = "Edit masks on a plane, in Image Browser \u25b8 Segmentation."

#: Tracking has no Z control for a run that measured one image per field: every frame it draws is the image the run measured
#: (§6.4 rule 6), whatever the shared Z view says.
TRACKING_Z_VIEW = ZView.MEASURED


@dataclass(frozen=True)
class TrackZ:
    """Which image of its stack Tracking reads and draws: the run's own (``volume`` false, ``view`` ``ZView.MEASURED``), or,
    for a whole-volume run, the shared Z view's plane or projection."""

    volume: bool = False
    view: ZView = ZView.MEASURED
    #: The **acquisition plane index** a plane view of a volume names (the page the view holds, found through the file's own
    #: numbering), ``None`` for a projection and for a run of one image per field.
    plane: int | None = None
    #: The planes the files hold and the acquisition's number of each page and total, for the bar's readout.
    depth: int = 0
    numbers: tuple[int, ...] | None = None
    total: int | None = None

    @property
    def projection(self) -> bool:
        """Whether the view is a projection of a volume, which is look-only: no mask of its own, its footprints drawn dashed."""
        return self.volume and self.view.kind in ("max", "mean")


#: Every run of one image per field: no plane, no projection, the run's own image.
TRACKING_Z = TrackZ()


def track_z(ctx) -> TrackZ:
    """What Tracking's frames are now: :data:`TRACKING_Z` for a run of one image per field, else the shared view of a whole
    volume, opened on the middle measured plane when nothing was chosen (the shared view then reads *As measured*, which a
    volume has none of). Reads no file; call it on the GUI thread, since the opening sets the shared view."""
    if not is_volume(ctx):
        return TRACKING_Z
    from review.data.dataset_dims import source_numbering

    z_block = (getattr(ctx.state.dataset, "pipeline_info", None) or {}).get("z") or {}
    depth = dataset_depth(ctx, z_block)
    numbers, total = source_numbering(ctx, depth) if depth > 1 else (None, None)
    view = ctx.state.image_view.z_view
    if view.kind == "measured":
        view = open_on_plane(ctx, z_block, depth, numbers)
    plane = shown_plane(ZRead("plane", view.plane_index), numbers) if view.kind == "plane" else None
    return TrackZ(True, view, plane, depth, numbers, total)


def follow_z_view(ctx, owner, handler: Callable[[object, ZView], None]) -> None:
    """Call ``handler(owner, view)`` each time the app's Z view changes, for as long as *owner* (a Qt widget) lives: the film and
    the editor read a whole volume at the shared view, so a plane chosen on either bar, or on Segmentation's, is read by both. The
    view state keeps no reference to *owner*; a listener for a widget that is gone does nothing."""
    ref = weakref.ref(owner)

    def heard(view: ZView) -> None:
        target = ref()
        if target is not None and shiboken6.isValid(target):
            handler(target, view)

    image_view = getattr(ctx.state, "image_view", None)
    if image_view is not None:
        image_view.add_z_view_listener(heard)


def measured_z_note(ctx, well: str, fov: str, timepoint: str, channel: str, z: TrackZ = TRACKING_Z) -> str:
    """What the frame of *well*, *fov*, *timepoint* in *channel* is: ``As measured · max of 11 planes``, or for a volume the
    plane or projection shown (``Plane 6 of 11 · measured as a whole volume``).

    :func:`review.data.frame_load.field_chip` for *z*'s view, given no member (Tracking reads the film's frames elsewhere), so
    the depth is the dataset's (``frame_load.dataset_depth``). Empty for a 2-D dataset (its text is unchanged), and empty, with the
    reason logged once, for a block the other viewers draw no chip for either (a ``plane`` run with no plane): never
    ``As measured`` over frames that cannot be drawn. Reads no image; it is the run's ``z`` block, the field's quality record and
    the acquisition record.
    """
    return field_chip(ctx, z.view, well=well, fov=fov, tp=timepoint, channel=channel)
