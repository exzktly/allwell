"""The 3-D view window's controls, as specs (``ui.controls``): *Channel*, *Show* and *Z stretch*.

The window renders them into its controls row (``window_view.View3dWindow``) and keeps them on its store, which reads and writes
``view_3d.show`` and ``view_3d.stretch`` on ``View3dState`` and ``view_3d.channel`` on the window (the channel the window was asked
to draw: a channel change re-reads the field, and a channel with no stack here stays chosen while the window says so). Qt-free.
"""

from __future__ import annotations

from review.features.view_3d import volume_compute as vc
from ui.controls import spec as k
from ui.controls.spec import ControlSpec, Option, Placement

#: The window's own body (a non-modal window of the app, not a page with a band).
_BODY = Placement(k.DIALOG_BODY)


def _channel_options(store) -> list[Option]:
    return [Option(name, name) for name in store.read("view_3d.channels") or ()]


def _stretch_label(factor: int) -> str:
    return "×1 (true scale)" if factor == 1 else f"×{factor}"


CHANNEL = ControlSpec(id="channel", kind=k.CHOICE, label="Channel", place=_BODY, bind="view_3d.channel",
                      options=_channel_options, tooltip="The image channel drawn, in this field.")
SHOW = ControlSpec(id="show", kind=k.CHOICE, label="Show", place=_BODY, bind="view_3d.show",
                   options=tuple(Option(key, text) for key, text in vc.SHOW_CHOICES),
                   tooltip="Draw the image, the cells' surfaces, or both.")
STRETCH = ControlSpec(id="stretch", kind=k.CHOICE, label="Z stretch", place=_BODY, bind="view_3d.stretch",
                      options=tuple(Option(factor, _stretch_label(factor)) for factor in vc.Z_STRETCHES),
                      tooltip="Stretch the depth to read thin stacks; ×1 is true scale.")

SPECS = (CHANNEL, SHOW, STRETCH)
