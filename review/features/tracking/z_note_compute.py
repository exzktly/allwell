"""What image of a stack Tracking's frames are, in the words the other Review viewers use (no widget, no pixel read).

Tracking has no Z control: the track, its outlines and its masks belong to the image the run measured, so every frame
it draws is that image (``TRACKING_Z_VIEW``, passed by the film loader and the editor's reader). This module says so:
:func:`measured_z_note` is :func:`review.data.frame_load.field_chip` for ``ZView.MEASURED``, the call the Z
bar's chip is made by, so a dataset cut by a Subset or a stride reads against the planes acquired (``plane 7 of 11``,
not ``plane 3 of 5``) and a stack dataset from before Z handling reads ``As measured · plane 1 of N``.
"""

from __future__ import annotations

from review.data.frame_load import field_chip
from review.domain.z_view import ZView

#: Tracking has no Z control: every frame it draws is the image the run measured (§6.4 rule 6), whatever the shared Z
#: view says.
TRACKING_Z_VIEW = ZView.MEASURED


def measured_z_note(ctx, well: str, fov: str, timepoint: str, channel: str) -> str:
    """What the frame of *well*, *fov*, *timepoint* in *channel* is: ``As measured · max of 11 planes``.

    :func:`review.data.frame_load.field_chip` for ``ZView.MEASURED``, given no member (Tracking reads the film's frames
    elsewhere), so the depth is the dataset's (``frame_load.dataset_depth``). Empty for a 2-D dataset (its text is unchanged), and
    empty, with the reason logged once, for a block the other viewers draw no chip for either (a whole-volume run, a ``plane``
    run with no plane): never ``As measured`` over frames that cannot be drawn. Reads no image; it is the run's ``z`` block, the
    field's quality record and the acquisition record.
    """
    return field_chip(ctx, TRACKING_Z_VIEW, well=well, fov=fov, tp=timepoint, channel=channel)
