"""The 3-D view's state: the session's graphics verdict and the window's choices. Qt-free; a dataclass only."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class View3dState:
    """``verdict`` is the graphics check's :class:`~review.features.view_3d.probe_compute.GlVerdict` for this session (``None``
    until it has run; *Check again* runs it again; never saved, because drivers and displays change between sessions).
    ``checking`` is whether a check is running. ``show`` is the *Show* choice and ``stretch`` the Z stretch (true scale first,
    Q173). ``window`` is the one open window (``None`` when closed). ``max_3d_override`` replaces the context's 3-D texture
    limit, for the GL lane's test of the shrinking (``None``: the context's own). ``bridges`` holds the worker bridges of the
    reads and checks under way (``core.worker_bridge.run_off_thread``: a bridge nobody holds never delivers)."""

    verdict: object = None
    checking: bool = False
    show: str = "both"
    stretch: int = 1
    window: object = None
    max_3d_override: int | None = None
    bridges: list = field(default_factory=list)
