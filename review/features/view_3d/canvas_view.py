"""The 3-D view's drawing surface: the only module of the app that imports vispy.

``window_view`` imports this module inside a function, and only once the graphics check (``_gl_probe``, in a process of its
own) has passed; ``tests/test_vispy_is_imported_in_one_place.py`` holds both halves of that rule. The canvas only uploads what
``collect.prepare`` computed and reports clicks and frame times back; every limit and sentence is decided elsewhere.
"""

from __future__ import annotations

import time

import numpy as np
from PySide6.QtWidgets import QApplication
import vispy
from vispy import scene
from vispy.color import Colormap
from vispy.visuals.filters import ShadingFilter
from vispy.visuals.transforms import STTransform

from review.features.view_3d import volume_compute as vc

vispy.use("pyside6")

#: How bright the image is drawn under the surfaces in *Image and masks*: a maximum projection hides the surfaces it is drawn
#: over, so it is drawn faint there (R18's build measurement, §1.2).
FAINT = 0.35


def _rgba(colour) -> tuple[float, float, float, float]:
    from PySide6.QtGui import QColor

    c = QColor(colour)
    return c.redF(), c.greenF(), c.blueF(), 1.0


class VolumeCanvas:
    """A vispy ``SceneCanvas`` holding the field's image as a maximum-projection ``Volume`` and the cells' surfaces as one
    ``Mesh``, under one scale transform and a turntable camera. ``native`` is the Qt widget to lay out. *on_pick* is called with
    the cell a click landed on (or ``None``); *on_frame* with each frame's time in milliseconds."""

    def __init__(self, parent, *, on_pick, on_frame, cell_colour, focus_colour) -> None:
        self._canvas = scene.SceneCanvas(keys=None, show=False, bgcolor="black", parent=parent)
        self.native = self._canvas.native
        self._view = self._canvas.central_widget.add_view()
        self._view.camera = scene.TurntableCamera(fov=45)
        self._on_pick = on_pick
        self._on_frame = on_frame
        self._cell = _rgba(cell_colour)
        self._focus = _rgba(focus_colour)
        self._volume = None
        self._mesh = None
        self._labels = None
        self._drawn = frozenset()
        self._face_label = None
        self._press = None
        self._t0 = None
        self._tint = (1.0, 1.0, 1.0)
        self._show = vc.BOTH
        self._canvas.events.draw.connect(self._draw_started, position="first")
        self._canvas.events.draw.connect(self._draw_ended, position="last")
        self._canvas.events.mouse_press.connect(self._pressed)
        self._canvas.events.mouse_release.connect(self._released)
        # A headlight: the surfaces are lit from the eye whichever way the view is turned (vispy's own mesh-shading example),
        # so no side of a cell turns away into the dark.
        self._shading = None
        self._light = self._view.camera.transform.imap(np.array([0.0, 0.0, -1.0, 0.0]))
        self._view.scene.transform.changed.connect(self._follow_light)

    # ── data ─────────────────────────────────────────────────────────────────────────────────────────────────────

    def set_data(self, prepared, *, tint, scale, focused: int | None, show: str, keep_angle: bool = False) -> None:
        """Upload one field: the shrunk image, its surfaces (if any) and the scale, then fit the camera to it, at the default angle
        or, with *keep_angle* (the field already on show, read again), at the angle the user turned to."""
        self.clear()
        self._tint = tuple(float(t) / 255.0 for t in tint[:3])
        self._volume = scene.visuals.Volume(prepared.image, parent=self._view.scene, method="mip", clim=prepared.clim,
                                            cmap=self._colormap(1.0))
        # Drawn after the surfaces and added to them: an opaque maximum projection paints its whole box, black included, over
        # every surface inside it, so in *Image and masks* the cells would vanish. Added on a black background, the projection
        # alone looks the same as drawn opaque.
        self._volume.order = 1
        self._volume.set_gl_state("additive", depth_test=False)
        meshes = prepared.meshes
        if meshes is not None and len(meshes.faces):
            self._face_label = meshes.face_label
            self._mesh = scene.visuals.Mesh(vertices=meshes.vertices, faces=meshes.faces,
                                            face_colors=vc.face_colours(meshes.face_label, focused, self._cell, self._focus),
                                            parent=self._view.scene)
            self._shading = ShadingFilter(shininess=10)
            self._mesh.attach(self._shading)
            self._follow_light()
        self._labels = prepared.labels
        self._drawn = frozenset(meshes.drawn) if meshes is not None else frozenset()
        self.set_scale(scale)
        self.set_show(show)
        if keep_angle:
            self.fit_view()
        else:
            self.reset_view()

    def clear(self) -> None:
        """Drop every array and visual (closing the window, or before the next field)."""
        for visual in (self._volume, self._mesh):
            if visual is not None:
                visual.parent = None
        self._volume = self._mesh = self._shading = None
        self._labels = self._face_label = None
        self._drawn = frozenset()

    def _follow_light(self, _event=None) -> None:
        if self._shading is not None:
            self._shading.light_dir = self._view.camera.transform.map(self._light)[:3]

    def _colormap(self, gain: float) -> Colormap:
        r, g, b = (c * gain for c in self._tint)
        return Colormap([(0.0, 0.0, 0.0, 1.0), (r, g, b, 1.0)])

    def set_scale(self, scale) -> None:
        tr = STTransform(scale=tuple(float(s) for s in scale))
        for visual in (self._volume, self._mesh):
            if visual is not None:
                visual.transform = tr
        self._canvas.update()

    def set_show(self, show: str) -> None:
        self._show = show
        if self._volume is not None:
            self._volume.visible = show in (vc.IMAGE, vc.BOTH)
            self._volume.cmap = self._colormap(FAINT if (show == vc.BOTH and self._mesh is not None) else 1.0)
        if self._mesh is not None:
            self._mesh.visible = show in (vc.MASKS, vc.BOTH)
        self._canvas.update()

    def recolour(self, focused: int | None) -> None:
        """Paint the *focused* cell's faces in the accent colour and every other cell's in the outline colour: the mesh's face-colour
        array is replaced and flagged changed, so the next draw re-uploads colours only (``MeshData.set_data`` would rebuild the
        whole mesh, 0.29 s at 250,000 vertices)."""
        if self._mesh is None or self._face_label is None:
            return
        self._mesh.mesh_data.set_face_colors(vc.face_colours(self._face_label, focused, self._cell, self._focus))
        self._mesh.mesh_data_changed()
        self._canvas.update()

    def face_colours(self) -> np.ndarray | None:
        """The face colours uploaded now (for the GL lane's check of a recolour)."""
        if self._mesh is None:
            return None
        return self._mesh.mesh_data.get_face_colors()

    def fit_view(self) -> None:
        """Fit the camera to what is drawn, keeping the angle the user turned to (a new Z stretch changes the box, not the view)."""
        self._view.camera.set_range()
        self._canvas.update()

    def reset_view(self) -> None:
        self.fit_view()
        self.turn(30.0, 30.0)

    def turn(self, azimuth: float, elevation: float) -> None:
        """Look at the field from this side, in degrees. The fit is the same from every side."""
        self._view.camera.azimuth, self._view.camera.elevation = azimuth, elevation
        self._canvas.update()

    def render(self) -> np.ndarray:
        """One frame as an RGBA array (for the GL lane and an agent's still)."""
        return self._canvas.render()

    def close(self) -> None:
        self.clear()
        self._canvas.close()

    # ── frame time and picking ───────────────────────────────────────────────────────────────────────────────────

    def _draw_started(self, _event) -> None:
        self._t0 = time.perf_counter()

    def _draw_ended(self, _event) -> None:
        if self._t0 is not None:
            self._on_frame((time.perf_counter() - self._t0) * 1000.0)
            self._t0 = None

    def _pressed(self, event) -> None:
        self._press = tuple(event.pos[:2])

    def _released(self, event) -> None:
        start, self._press = self._press, None
        if start is None or event.button != 1:
            return
        x, y = event.pos[:2]
        if not vc.is_click(start, (x, y), QApplication.startDragDistance()):
            return                                      # a drag turned the view
        self._on_pick(self.pick(x, y))

    def pick(self, x: float, y: float) -> int | None:
        """The cell under canvas pixel (*x*, *y*): a ray from the eye through it, cast through the label volume on the CPU
        (``volume_compute.first_label_along``), nearest the eye first, through the cells whose surfaces are drawn only: a cell
        gating left out or the face budget had no room for is not on the screen, so a click passes through it. ``None`` with no
        label volume, or when it meets no drawn cell."""
        if self._labels is None or self._volume is None:
            return None
        tr = self._volume.get_transform(map_from="canvas", map_to="visual")
        near = tr.map([x, y, -1.0, 1.0])
        far = tr.map([x, y, 1.0, 1.0])
        return vc.first_label_along(self._labels, near[:3] / near[3], far[:3] / far[3], allowed=self._drawn)

    def project(self, point) -> tuple[float, float]:
        """Canvas pixel of voxel *point* ``(x, y, z)`` (for the GL lane's synthesised click)."""
        tr = self._volume.get_transform(map_from="visual", map_to="canvas")
        p = tr.map([*point, 1.0])
        return float(p[0] / p[3]), float(p[1] / p[3])
